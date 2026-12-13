"""Phase D3: retention jobs and personal-data erasure.

`run_retention` deletes rows past their policy age, one bounded batch per table per run (so a
first run against years of backlog never holds a long transaction - the worker calls it daily
and catches up over a few days), and records what it did as one `retention_run` audit row.
`preview_retention` reports the same counts without deleting, for the admin console.

`erase_user` is the DPDP-style account erasure: it does not delete the `users` row (every trade,
order and audit row must stay attributed to a stable user id for the regulatory period) but
replaces the personal data on it - email, password, MFA secret - with inert values, ends every
session, and rewrites the email on that user's login attempts. The audit trail keeps the old
email only inside earlier rows' hash-chained `detail` text, which cannot be edited without
breaking the chain; the erasure row itself records the user id, not the email.

P3-4-B9 (erasure completeness): the member's own journal (entries, tags, outside-AiAlgoDesk trades, images, settings), their
own Telegram link and their own entries inside the organisation's shared alert channels (phones, signed webhooks,
Telegram approver) go too. When they are the only member left (every other member already erased), the organisation's
own personal data goes with them: its alert channels, its broker credentials, and its name (sign-up sets it to the
e-mail) becomes "Erased organisation <id>". A name that is the erased e-mail is replaced in any organisation. Trades,
orders, broker accounts and audit rows are never touched here: they follow the regulatory retention period.

P3-4 (Copilot memory): the Copilot conversation (sessions and turns), the Copilot memory and every other `user_prefs`
row of the member go with the account, as do their own AI provider keys. A broker credential (e.g. an Upstox Analytics
Token) belongs to the organisation and goes only with the last member (above).
"""
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Dict, Optional

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.log import write_audit_log
from app.auth.sessions import revoke_all_sessions
from app.db.models import (
    AiCandidateRecord,
    AlertChannelRecord,
    AlertDeliveryRecord,
    BrokerAccountRecord,
    BrokerCredentialRecord,
    FeedbackRecord,
    JournalAttachmentRecord,
    JournalBrokerFillRecord,
    JournalCheckinRecord,
    JournalEntryRecord,
    JournalManualTradeRecord,
    JournalPlanRecord,
    JournalProofRecord,
    JournalReflectionRecord,
    JournalSettingsRecord,
    JournalSnapshotRecord,
    JournalTagRecord,
    LlmCallRecord,
    LoginEventRecord,
    MarketSnapshotRecord,
    MdTenantChainSnapshotRecord,
    MfaBackupCodeRecord,
    NewsEventRecord,
    NotificationLinkRecord,
    NotificationRecord,
    OIAlertLogRecord,
    OIBannerStateRecord,
    OIDayBaselineRecord,
    OISnapshotRecord,
    OptionChainSnapshotRecord,
    PasswordResetRecord,
    ScreenEvidenceRecord,
    StrikeOISnapshotRecord,
    Tenant,
    TenantInviteRecord,
    User,
    UserAiKeyRecord,
    UserPrefsRecord,
    UserSessionRecord,
    UserVisionPrefsRecord,
    VisionReportRecord,
)
from app.retention.policy import RetentionPolicy, load_policy

logger = logging.getLogger(__name__)

ERASED_EMAIL_DOMAIN = "erased.invalid"
ERASED_TENANT_NAME = "Erased organisation {id}"
# P3-4-B9: shared organisation channels that hold one entry per member (`user_id`): the list key in their config.
_PER_MEMBER_CHANNEL_LISTS = {"FCM": "devices", "SIGNED_WEBHOOK": "endpoints", "TELEGRAM": "approvers"}
SCRUB_MARKERS = ("[erased]", "[expired]")       # H-C1 e: llm_calls text replaced by erasure / by age


@dataclass
class RetentionReport:
    started_at: datetime
    dry_run: bool
    deleted: Dict[str, int] = field(default_factory=dict)
    errors: list = field(default_factory=list)

    @property
    def total(self) -> int:
        return sum(self.deleted.values())


def _cutoff(now: datetime, days: int) -> datetime:
    return now - timedelta(days=days)


def _rules(now: datetime, policy: RetentionPolicy):
    """(table, model, predicate) for every table the policy covers. Predicates only ever select
    rows that are finished: sent/failed deliveries, expired or revoked sessions, spent tokens."""
    return [
        ("login_events", LoginEventRecord, LoginEventRecord.created_at < _cutoff(now, policy.login_events_days)),
        ("alert_deliveries", AlertDeliveryRecord, (AlertDeliveryRecord.status != "PENDING")
         & (AlertDeliveryRecord.created_at < _cutoff(now, policy.alert_deliveries_days))),
        ("notifications", NotificationRecord, NotificationRecord.created_at < _cutoff(now, policy.notifications_days)),
        ("user_sessions", UserSessionRecord, or_(
            UserSessionRecord.expires_at < _cutoff(now, policy.sessions_days),
            UserSessionRecord.revoked_at < _cutoff(now, policy.sessions_days),
        )),
        ("password_resets", PasswordResetRecord, or_(
            PasswordResetRecord.expires_at < _cutoff(now, policy.password_resets_days),
            PasswordResetRecord.used_at < _cutoff(now, policy.password_resets_days),
        )),
        ("tenant_invites", TenantInviteRecord, or_(
            TenantInviteRecord.expires_at < _cutoff(now, policy.invites_days),
            TenantInviteRecord.accepted_at < _cutoff(now, policy.invites_days),
        )),
        # Phase W: recorded option-chain quotes - bounded history for option backtests.
        ("option_chain_snapshots", OptionChainSnapshotRecord, OptionChainSnapshotRecord.captured_at < _cutoff(now, policy.chain_snapshots_days)),
        # OI Banner O2: strikes first (their slot row is the parent), then the slots, then the day baselines.
        ("strike_oi_snapshots", StrikeOISnapshotRecord, StrikeOISnapshotRecord.snapshot_id.in_(
            select(OISnapshotRecord.id).where(OISnapshotRecord.captured_at < _cutoff(now, policy.oi_snapshots_days)))),
        ("oi_snapshots", OISnapshotRecord, OISnapshotRecord.captured_at < _cutoff(now, policy.oi_snapshots_days)),
        ("oi_day_baselines", OIDayBaselineRecord, OIDayBaselineRecord.first_seen_at < _cutoff(now, policy.oi_snapshots_days)),
        ("oi_banner_states", OIBannerStateRecord, OIBannerStateRecord.created_at < _cutoff(now, policy.oi_snapshots_days)),
        ("oi_alert_log", OIAlertLogRecord, OIAlertLogRecord.created_at < _cutoff(now, policy.oi_snapshots_days)),
        ("market_snapshots", MarketSnapshotRecord, MarketSnapshotRecord.captured_at < _cutoff(now, policy.market_snapshots_days)),
        # Phase BB: feed items age out; a person's cited MANUAL entry never does (it is their claim, kept).
        ("news_events_feed", NewsEventRecord, (NewsEventRecord.origin == "FEED") & (NewsEventRecord.created_at < _cutoff(now, policy.news_feed_days))),
        # P0.8 / A3: candidates nobody adopted age out after they expire; adopted and deployed ones stay as the record of
        # what the person chose from.
        ("ai_candidates_open", AiCandidateRecord, (AiCandidateRecord.status == "OPEN") & (AiCandidateRecord.expires_at < _cutoff(now, policy.ai_candidates_days))),
        # U8 EV1/EV2: evidence packs (market bars and the screen's numbers, not personal data) age out
        ("screen_evidence", ScreenEvidenceRecord, ScreenEvidenceRecord.created_at < _cutoff(now, policy.screen_evidence_days)),
        # BYOK-V3 review LOW-1: skipped Vision rows (no call was made) - only those; audited reports are not touched here
        ("vision_reports_skipped", VisionReportRecord,
         (VisionReportRecord.status == "skipped") & (VisionReportRecord.created_at < _cutoff(now, policy.vision_skipped_days))),
    ] + ([
        # TM 9.4 / TM-8: the owner's chain history only once the owner sets a limit (0 = kept)
        ("md_tenant_chain_snapshots", MdTenantChainSnapshotRecord,
         MdTenantChainSnapshotRecord.captured_at < _cutoff(now, policy.chain_history_days)),
    ] if policy.chain_history_days > 0 else [])


async def preview_retention(session: AsyncSession, now: Optional[datetime] = None, policy: Optional[RetentionPolicy] = None) -> RetentionReport:
    now = now or datetime.now(UTC)
    policy = policy or load_policy()
    report = RetentionReport(started_at=now, dry_run=True)
    for table, model, predicate in _rules(now, policy):
        report.deleted[table] = int(await session.scalar(select(func.count()).select_from(model).where(predicate)) or 0)
    report.deleted["market_zone_runs"] = len(await _zone_run_ids(session, now, policy))
    return report


async def _zone_run_ids(session: AsyncSession, now: datetime, policy: RetentionPolicy, limit: Optional[int] = None) -> list:
    """Z7a-2: market-zone snapshot runs past their keep (nightly for a while, then weekly, then none; idle tenant scopes)."""
    from app.price_action.zones.store import retention_run_ids
    return await retention_run_ids(session, now, daily_days=policy.market_zones_daily_days, weekly_days=policy.market_zones_weekly_days,
                                   tenant_idle_days=policy.market_zones_tenant_idle_days, limit=limit)


async def run_retention(session: AsyncSession, now: Optional[datetime] = None, policy: Optional[RetentionPolicy] = None) -> RetentionReport:
    """Deletes up to `policy.batch_size` eligible rows per table, commits, and audits the run.
    Returns the report even when the policy is disabled (with nothing deleted)."""
    now = now or datetime.now(UTC)
    policy = policy or load_policy()
    report = RetentionReport(started_at=now, dry_run=False)
    if not policy.enabled:
        return report
    for table, model, predicate in _rules(now, policy):
        try:
            ids = list(await session.scalars(select(model.id).where(predicate).order_by(model.id).limit(policy.batch_size)))
            if ids:
                await session.execute(delete(model).where(model.id.in_(ids)))
            report.deleted[table] = len(ids)
        except Exception as exc:  # noqa: BLE001 - one table's problem must not stop the others
            logger.exception("Retention failed for %s", table)
            report.errors.append(f"{table}: {exc}")
            report.deleted[table] = 0
    try:                                            # Z7a-2: market-zone snapshots (their zone rows go with them)
        from app.price_action.zones.store import delete_runs
        report.deleted["market_zone_runs"] = await delete_runs(session, await _zone_run_ids(session, now, policy, limit=policy.batch_size))
    except Exception as exc:  # noqa: BLE001 - one table's problem must not stop the others
        logger.exception("Retention failed for market_zone_runs")
        report.errors.append(f"market_zone_runs: {exc}")
        report.deleted["market_zone_runs"] = 0
    try:                                            # Analyze a chart: images and results past their retention (admin setting)
        from app.chart_analyze.service import purge_expired
        report.deleted["chart_analyses"] = await purge_expired(session, now)
    except Exception as exc:  # noqa: BLE001 - one table's problem must not stop the others
        logger.exception("Retention failed for chart_analyses")
        report.errors.append(f"chart_analyses: {exc}")
        report.deleted["chart_analyses"] = 0
    if policy.llm_text_days > 0:                    # H-C1 e: scrub old LLM texts; the rows themselves are never deleted
        try:
            report.deleted["llm_calls_text_scrubbed"] = await scrub_llm_text(session, LlmCallRecord.created_at < _cutoff(now, policy.llm_text_days),
                                                                             "[expired]", limit=policy.batch_size)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Retention failed for llm_calls text")
            report.errors.append(f"llm_calls text: {exc}")
    if report.total or report.errors:
        detail = ", ".join(f"{k}={v}" for k, v in report.deleted.items() if v) or "nothing eligible"
        if report.errors:
            detail += "; errors: " + "; ".join(report.errors)
        await write_audit_log(session, None, None, "retention_run", detail)
    await session.commit()
    return report


async def scrub_llm_text(session: AsyncSession, predicate, marker: str, *, limit: Optional[int] = None) -> int:
    """H-C1 e: replace the stored prompt/question/answer text of matching `llm_calls` rows with `marker`. The rows, their
    SHA-256 hashes, model, prompt version, tokens and cost stay (the audit record that a call happened is kept)."""
    # A row already scrubbed keeps its first marker: an age scrub never turns an "[erased]" row into "[expired]".
    q = select(LlmCallRecord.id).where(predicate, LlmCallRecord.user_text.notin_(SCRUB_MARKERS)).order_by(LlmCallRecord.id)
    if limit:
        q = q.limit(limit)
    ids = list(await session.scalars(q))
    if ids:
        await session.execute(update(LlmCallRecord).where(LlmCallRecord.id.in_(ids)).values(system_text=marker, user_text=marker, response_text=marker))
    return len(ids)


async def erase_user(session: AsyncSession, user: User, *, actor_id: Optional[int], reason: str = "") -> str:
    """Replaces the personal data on a deactivated user with inert values (see module docstring).
    Returns the new placeholder email. Does not commit."""
    placeholder = f"erased-{user.id}@{ERASED_EMAIL_DOMAIN}"
    old_email = user.email
    user.email = placeholder
    user.hashed_password = "!erased"  # never a valid bcrypt hash - login is impossible
    user.is_active = False
    user.mfa_enabled = False
    user.mfa_secret_encrypted = None
    user.mfa_enabled_at = None
    await revoke_all_sessions(session, user.id, "account erased")
    await session.execute(delete(MfaBackupCodeRecord).where(MfaBackupCodeRecord.user_id == user.id))
    await session.execute(delete(PasswordResetRecord).where(PasswordResetRecord.user_id == user.id))
    from app.db.models import UserIdentityRecord  # M73 SL-2: their linked sign-in providers go with the account
    await session.execute(delete(UserIdentityRecord).where(UserIdentityRecord.user_id == user.id))
    await session.execute(update(LoginEventRecord).where(LoginEventRecord.email == old_email.lower()).values(email=placeholder))
    await scrub_llm_text(session, LlmCallRecord.user_id == user.id, "[erased]")       # H-C1 e: their AI conversations
    # BYOK-V1: their own AI provider keys and Vision settings go with the account.
    await session.execute(delete(UserAiKeyRecord).where(UserAiKeyRecord.user_id == user.id, UserAiKeyRecord.tenant_id == user.tenant_id))
    await session.execute(delete(UserVisionPrefsRecord).where(UserVisionPrefsRecord.user_id == user.id,
                                                              UserVisionPrefsRecord.tenant_id == user.tenant_id))
    # BYOK-V2: their Vision reports (text and chart hash; no image is ever stored).
    await session.execute(delete(VisionReportRecord).where(VisionReportRecord.user_id == user.id, VisionReportRecord.tenant_id == user.tenant_id))
    # CP-UX CU6: their Copilot conversation (questions and answer cards kept across reloads).
    from app.ai.chat_history import forget as forget_copilot_conversation
    await forget_copilot_conversation(session, user.tenant_id, user.id)
    # P3-4: every other `user_prefs` row of theirs too (chart / AI language / alert and risk settings, internal marks);
    # the Copilot memory is one of them, and `forget` above already removed it.
    await session.execute(delete(UserPrefsRecord).where(UserPrefsRecord.user_id == user.id, UserPrefsRecord.tenant_id == user.tenant_id))
    # Analyze a chart: their chart images (files) and analyses go with the account.
    from app.chart_analyze.service import erase_user as erase_chart_analyses
    await erase_chart_analyses(session, user)
    # M77 SX-2: their saved studies (snapshots with their own notes).
    from app.study.store import erase_user as erase_studies
    await erase_studies(session, user.tenant_id, user.id)
    # P3-4-B10: the nominee they named (a third person's contact) goes with the account.
    from app.db.models import UserNomineeRecord
    await session.execute(delete(UserNomineeRecord).where(UserNomineeRecord.user_id == user.id, UserNomineeRecord.tenant_id == user.tenant_id))
    # PW6: the "Send feedback" messages they wrote (free text) go with the account too.
    # C12: and the support-ticket state of those messages (platform_controls rows keyed by the message id).
    from app.support.desk import forget as forget_tickets
    feedback_ids = list(await session.scalars(select(FeedbackRecord.id).where(FeedbackRecord.user_id == user.id,
                                                                              FeedbackRecord.tenant_id == user.tenant_id)))
    await forget_tickets(session, feedback_ids)
    await session.execute(delete(FeedbackRecord).where(FeedbackRecord.user_id == user.id, FeedbackRecord.tenant_id == user.tenant_id))
    # P3-4-B9: their journal, their own Telegram link and their entries in the organisation's shared channels.
    await _erase_journal(session, user)
    await session.execute(delete(NotificationLinkRecord).where(NotificationLinkRecord.user_id == user.id,
                                                               NotificationLinkRecord.tenant_id == user.tenant_id))
    sole = await _is_sole_member(session, user)
    if sole:
        await _erase_sole_organisation_data(session, user.tenant_id)
    else:
        await _drop_member_from_shared_channels(session, user)
    tenant = await session.get(Tenant, user.tenant_id)
    if tenant is not None and (sole or (tenant.name or "").strip().lower() == (old_email or "").strip().lower()):
        tenant.name = ERASED_TENANT_NAME.format(id=tenant.id)
    await write_audit_log(session, user.tenant_id, actor_id, "user_erased", f"user #{user.id}{(': ' + reason) if reason else ''}")
    return placeholder


async def _is_sole_member(session: AsyncSession, user: User) -> bool:
    """P3-4-B9: no other member of the organisation is left whose personal data is not already erased."""
    others = await session.scalar(select(func.count()).select_from(User).where(
        User.tenant_id == user.tenant_id, User.id != user.id, User.email.notlike(f"%@{ERASED_EMAIL_DOMAIN}")))
    return not others


async def _erase_journal(session: AsyncSession, user: User) -> None:
    """P3-4-B9: the member's own journal - entries, tags, outside-AiAlgoDesk trades, attached images (files too) and settings.
    The trades the entries describe stay (regulatory retention)."""
    from app.chart_analyze import storage
    mine = {"user_id": user.id, "tenant_id": user.tenant_id}
    paths = list(await session.scalars(select(JournalAttachmentRecord.image_path).filter_by(**mine)))
    paths += list(await session.scalars(select(JournalSnapshotRecord.image_path).filter_by(**mine)))   # P2-8 J1-2 pictures
    for model in (JournalAttachmentRecord, JournalSnapshotRecord, JournalBrokerFillRecord, JournalCheckinRecord,
                  JournalReflectionRecord, JournalProofRecord, JournalPlanRecord, JournalTagRecord, JournalEntryRecord, JournalManualTradeRecord, JournalSettingsRecord):
        await session.execute(delete(model).filter_by(**mine))
    for path in paths:
        storage.delete(path)


async def _erase_sole_organisation_data(session: AsyncSession, tenant_id: int) -> None:
    """P3-4-B9: the last member leaves - the organisation's alert channels (chat ids, addresses, phones, bot tokens) and
    broker credentials (keys, tokens) go. Broker accounts stay (orders point at them); only their link to the deleted
    credential is cleared, as the foreign key's ON DELETE SET NULL does."""
    channel_ids = list(await session.scalars(select(AlertChannelRecord.id).where(AlertChannelRecord.tenant_id == tenant_id)))
    if channel_ids:
        await session.execute(delete(AlertDeliveryRecord).where(AlertDeliveryRecord.channel_id.in_(channel_ids)))
        await session.execute(delete(AlertChannelRecord).where(AlertChannelRecord.id.in_(channel_ids)))
    credential_ids = list(await session.scalars(select(BrokerCredentialRecord.id).where(BrokerCredentialRecord.tenant_id == tenant_id)))
    if credential_ids:
        await session.execute(update(BrokerAccountRecord).where(BrokerAccountRecord.credential_id.in_(credential_ids)).values(credential_id=None))
        await session.execute(delete(BrokerCredentialRecord).where(BrokerCredentialRecord.id.in_(credential_ids)))


async def _drop_member_from_shared_channels(session: AsyncSession, user: User) -> None:
    """P3-4-B9: other members remain - the organisation keeps its channels, but this member's own phones, signed
    webhooks and Telegram approver entry are taken out of them."""
    import json

    from app.alerts.channels import decrypt_raw
    from app.secrets_store.encryption import encrypt_text
    from app.secrets_store.envelope import PURPOSE_ALERT_CHANNEL, ensure_tenant_key
    records = list(await session.scalars(select(AlertChannelRecord).where(
        AlertChannelRecord.tenant_id == user.tenant_id, AlertChannelRecord.channel_type.in_(list(_PER_MEMBER_CHANNEL_LISTS)))))
    if not records:
        return
    await ensure_tenant_key(session, user.tenant_id)
    for record in records:
        raw = decrypt_raw(record)       # a config that cannot be read fails the erasure (retried) rather than keep the data
        key = _PER_MEMBER_CHANNEL_LISTS[record.channel_type]
        entries = raw.get(key) or []
        kept = [e for e in entries if not (isinstance(e, dict) and e.get("user_id") == user.id)]
        if len(kept) != len(entries):
            raw[key] = kept
            record.encrypted_config = encrypt_text(json.dumps(raw), record.tenant_id, PURPOSE_ALERT_CHANNEL)
