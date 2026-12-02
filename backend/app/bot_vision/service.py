"""BOT-VISION V3 / V4: the Vision button's AI step and its Telegram message (docs/plans/BOT-VISION-PLAN.md, steps 3-6).

`enqueue` (POST /api/deployments/{id}/vision): one `vision_reports` row, subject `bot_view`, for the user who pressed the
button, keyed by the bot and its last closed bar - pressing again on the same bar returns the same row (one AI call per
bar, never two). No network here.

`audit` (the trading worker's Vision drain, app/ai/vision_audit.drain): the bot's drawables on its own closed bars ->
the server chart with numbered swings -> ONE call on HIS key (the same gate as every Vision call: Vision on, his key,
his caps) -> the parsed reading (app/bot_vision/ai.py) -> the chart redrawn with the AI's cancel levels -> the report in
the app and, with his Telegram channel on and his private chat linked, the photo + caption on Telegram. Without a key or
with Vision off: the row is `skipped` with the plain reason, no call is made. Nothing here places, blocks or changes an
order (ADR-0006).
"""
from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import vision_audit as VA
from app.db.models import StrategyDeploymentRecord, TradeRecord, User, UserVisionPrefsRecord, VisionReportRecord

STALE_AFTER_MINUTES = 30            # a press not audited within this is closed (the chart has moved on)
EST_INPUT_TOKENS, EST_OUTPUT_TOKENS = 2400, 700


def subject_key(deployment_id: int, as_of: str | None) -> str:
    return f"bot:{deployment_id}:{as_of or 'none'}"[:80]


def trade_of(row: VisionReportRecord) -> int | None:
    """V6: the trade a watchman (`watch:<trade>:<bar>`) or review (`review:<trade>`) row is about."""
    parts = str(row.subject_key or "").split(":")
    return int(parts[1]) if len(parts) >= 2 and parts[0] in ("watch", "review") and parts[1].isdigit() else None


def deployment_of(row: VisionReportRecord) -> int | None:
    parts = str(row.subject_key or "").split(":")
    return int(parts[1]) if len(parts) >= 2 and parts[0] == "bot" and parts[1].isdigit() else None


def view(row: VisionReportRecord) -> dict[str, Any]:
    """What the Bot view shows: the row's state, its report and the Telegram outcome."""
    return {"id": row.id, "status": row.status, "reason": row.reason, "report": row.report_text,
            "telegram": row.telegram_status, "provider": row.provider, "model": row.model,
            "created_at": row.created_at.isoformat() if row.created_at else None}


async def enqueue(session: AsyncSession, user: User, record: StrategyDeploymentRecord, as_of: str | None) -> VisionReportRecord:
    key = subject_key(record.id, as_of)
    found = await session.scalar(select(VisionReportRecord).where(VisionReportRecord.user_id == user.id,
                                                                   VisionReportRecord.subject_key == key))
    if found is not None:
        return found
    row = VisionReportRecord(tenant_id=user.tenant_id, user_id=user.id, subject_kind=VA.KIND_BOT_VIEW, subject_key=key,
                             symbol=record.symbol, exchange=record.exchange, timeframe=str(record.timeframe)[:10],
                             status=VA.STATUS_PENDING)
    session.add(row)
    await session.flush()
    return row


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


async def audit(session: AsyncSession, row: VisionReportRecord, *, client: Any = None, telegram: Any = None,
                now: datetime | None = None, frame: Any = None) -> None:
    """One `bot_view`, `bot_watch` or `bot_review` row. `frame` (tests) replaces the store read of the bot's bars."""
    from app.ai import byok, pricing
    from app.bot_vision import ai as AI
    from app.bot_vision import chart as C
    from app.bot_vision import learning as L
    from app.bot_vision.drawables import for_deployment
    now = now or datetime.now(UTC)
    owner = await session.get(User, row.user_id)
    kind = row.subject_kind
    trade: TradeRecord | None = None
    if kind == VA.KIND_BOT_VIEW:
        dep_id = deployment_of(row)
    else:
        tid = trade_of(row)
        trade = await session.get(TradeRecord, tid) if tid is not None else None
        dep_id = trade.deployment_id if trade is not None and trade.user_id == row.user_id else None
    record = await session.get(StrategyDeploymentRecord, dep_id) if dep_id is not None else None
    if owner is None or record is None or owner.tenant_id != row.tenant_id or record.tenant_id != row.tenant_id:
        VA._finish(row, VA.STATUS_SKIPPED, reason="bot not available")
        return
    if (now - _utc(row.created_at)).total_seconds() > STALE_AFTER_MINUTES * 60:
        VA._finish(row, VA.STATUS_SKIPPED, reason="request too old")
        return
    prefs = await byok.get_prefs(session, owner)
    keys = await byok.list_keys(session, owner)
    provider = byok.active_provider(prefs, keys)
    model = byok.effective_model(next((k for k in keys if k.provider == provider), None), provider) if provider else ""
    row.provider, row.model = provider, (model or None)
    drawables = await for_deployment(session, owner, record, now=now, frame=frame)
    if not drawables.get("available") or not drawables.get("bars"):
        VA._finish(row, VA.STATUS_SKIPPED, reason=drawables.get("reason") or "no chart data")
        return
    sw = C.swings(drawables["bars"])
    name = (drawables.get("bot") or {}).get("name") or record.strategy_id
    title = f"{name} · {record.symbol} {(drawables.get('bot') or {}).get('timeframe')} · Vision"
    png = C.render(drawables, sw=sw, title=title)
    estimate = (pricing.cost_usd(provider, model, input_tokens=EST_INPUT_TOKENS, output_tokens=EST_OUTPUT_TOKENS).amount
                if provider else 0.0)
    allowed, reason = await byok.byok_allowed(session, owner.id, provider, now=now, estimate_usd=estimate)
    if not allowed:
        VA._finish(row, VA.STATUS_SKIPPED, reason=reason)
    elif provider is None:
        VA._finish(row, VA.STATUS_SKIPPED, reason=byok.REASON_NO_KEY)
    else:
        if kind == VA.KIND_BOT_VIEW:
            bot = drawables.get("bot") or {}
            chart_key = (str(bot.get("symbol") or record.symbol), str(bot.get("timeframe") or ""))
            lessons = await L.recall(session, owner.id, *chart_key)
            examples = await L.examples(session, owner.id, *chart_key)
            call = (AI.SYSTEM, AI.context_text(drawables, sw, lessons, examples), AI.MAX_TOKENS, AI.PROMPT_VERSION)
        elif kind == VA.KIND_BOT_WATCH:
            call = (AI.SYSTEM_WATCH, AI.trade_text(drawables, sw, trade), AUTO_MAX_TOKENS, AI.PROMPT_VERSION_WATCH)
        else:
            call = (AI.SYSTEM_REVIEW, AI.trade_text(drawables, sw, trade), AUTO_MAX_TOKENS, AI.PROMPT_VERSION_REVIEW)
        text, error, cost = await VA._call_provider(session, row, owner, provider, model, None, png, client=client, now=now,
                                                    system=call[0], user_text=call[1], max_tokens=call[2], prompt_version=call[3])
        row.cost_usd = float(cost or 0.0)
        parse = {VA.KIND_BOT_WATCH: AI.parse_watch, VA.KIND_BOT_REVIEW: AI.parse_review}.get(kind)
        parsed = None if error is not None else parse(text) if parse else AI.parse(text, sw)
        if error is not None:
            VA._finish(row, VA.STATUS_FAILED, reason=error)
        elif parsed is None:
            VA._finish(row, VA.STATUS_FAILED, reason="the provider's answer could not be read")
        elif kind == VA.KIND_BOT_WATCH:
            VA._finish(row, VA.STATUS_OK, report=AI.report_watch(parsed, drawables, provider, model))
            if parsed["state"] == await _last_watch_state(session, row):
                return                                   # the same state as last bar: in the app only, no Telegram message
        elif kind == VA.KIND_BOT_REVIEW:
            VA._finish(row, VA.STATUS_OK, report=AI.report_review(parsed, drawables, provider, model))
        else:
            png = C.render(drawables, sw=sw, ai_levels=AI.ai_levels(parsed), title=title)      # the AI-annotated chart
            VA._finish(row, VA.STATUS_OK, report=AI.report(parsed, drawables, provider, model))
            L.save(session, row, drawables, parsed, record.id)                  # T7.1: kept for the market's verdict
    row.image_sha256 = hashlib.sha256(png).hexdigest()           # what was drawn; the image itself is not kept
    if reason == byok.REASON_VISION_OFF:
        return
    caption = (row.report_text or "")[:VA.CAPTION_MAX]
    await VA._deliver_telegram(session, row, owner, prefs, png, caption, telegram)


# --- V6: R4 watchman and R5 post-trade review, queued by the trading worker (his opt-in switches) --------------------

AUTO_MAX_TOKENS = 250
REVIEW_WITHIN = timedelta(hours=6)    # a closed bot trade is reviewed when the worker sees it within this time
TF_MINUTES = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30, "1h": 60}


async def _last_watch_state(session: AsyncSession, row: VisionReportRecord) -> str | None:
    from app.bot_vision.ai import watch_state
    prev = await session.scalar(select(VisionReportRecord.report_text).where(
        VisionReportRecord.user_id == row.user_id, VisionReportRecord.subject_kind == VA.KIND_BOT_WATCH,
        VisionReportRecord.subject_key.like(f"watch:{trade_of(row)}:%"), VisionReportRecord.status == VA.STATUS_OK,
        VisionReportRecord.id != row.id).order_by(VisionReportRecord.id.desc()).limit(1))
    return watch_state(prev)


def _bar_start(now: datetime, timeframe: str) -> datetime | None:
    """The start of the bar forming now on this timeframe: the bar before it has just closed (bar counts only)."""
    from app.bot_vision.drawables import TF_KEY
    minutes = TF_MINUTES.get(TF_KEY.get(timeframe, timeframe))
    if minutes is None:
        return None                                   # daily bots: the watchman is not run on them
    epoch = int(now.timestamp() // 60)
    return datetime.fromtimestamp((epoch - epoch % minutes) * 60, tz=UTC)


async def _add(session: AsyncSession, user: User, kind: str, key: str, trade: TradeRecord, timeframe: str, now: datetime) -> bool:
    from sqlalchemy.exc import IntegrityError
    if await session.scalar(select(VisionReportRecord.id).where(VisionReportRecord.user_id == user.id,
                                                               VisionReportRecord.subject_key == key)) is not None:
        return False
    try:
        async with session.begin_nested():
            session.add(VisionReportRecord(tenant_id=user.tenant_id, user_id=user.id, subject_kind=kind, subject_key=key[:80],
                                           symbol=str(trade.symbol)[:50], exchange=None, timeframe=timeframe[:10],
                                           status=VA.STATUS_PENDING, created_at=now))
            await session.flush()
    except IntegrityError:                         # another replica queued it first
        return False
    return True


async def enqueue_auto(session: AsyncSession, now: datetime | None = None) -> int:
    """Rows only, no network: for each user who turned the watchman (R4) and / or the review (R5) on, one row per open
    bot trade per newly closed bar, and one row per bot trade closed within REVIEW_WITHIN. Both flags (`ui_v2`,
    `bot_vision_button`) must be on for his organisation. Returns how many rows it added; commits."""
    from app.bot_vision import FLAG
    from app.platform.controls import flag_enabled
    now = now or datetime.now(UTC)
    added = 0
    prefs_rows = list(await session.scalars(select(UserVisionPrefsRecord).where(
        UserVisionPrefsRecord.enabled.is_(True),
        UserVisionPrefsRecord.audit_bot_watch.is_(True) | UserVisionPrefsRecord.audit_bot_review.is_(True))))
    for prefs in prefs_rows:
        if not (await flag_enabled(session, "ui_v2", prefs.tenant_id) and await flag_enabled(session, FLAG, prefs.tenant_id)):
            continue
        user = await VA._active_member(session, prefs.user_id, prefs.tenant_id)
        if user is None:
            continue
        trades = select(TradeRecord).where(TradeRecord.user_id == user.id, TradeRecord.tenant_id == user.tenant_id,
                                           TradeRecord.deployment_id.is_not(None))
        if VA._wants(prefs, VA.KIND_BOT_WATCH):
            for trade in await session.scalars(trades.where(TradeRecord.exit_time.is_(None))):
                dep = await session.get(StrategyDeploymentRecord, trade.deployment_id)
                start = _bar_start(now, str(dep.timeframe)) if dep is not None else None
                if start is None or _utc(trade.entry_time) >= start:
                    continue                          # its first full bar has not closed yet
                added += await _add(session, user, VA.KIND_BOT_WATCH, f"watch:{trade.id}:{start.isoformat()}", trade,
                                    str(dep.timeframe), now)
        if VA._wants(prefs, VA.KIND_BOT_REVIEW):
            for trade in await session.scalars(trades.where(TradeRecord.exit_time >= now - REVIEW_WITHIN)):
                dep = await session.get(StrategyDeploymentRecord, trade.deployment_id)
                added += await _add(session, user, VA.KIND_BOT_REVIEW, f"review:{trade.id}", trade,
                                    str(dep.timeframe) if dep is not None else "", now)
    await session.commit()
    return added


async def notes_for(session: AsyncSession, user: User, *, deployment_id: int | None = None,
                    trade_id: int | None = None, limit: int = 10) -> list[dict[str, Any]]:
    """His own watchman / review reports for one bot or one trade, newest first."""
    q = select(VisionReportRecord).where(VisionReportRecord.user_id == user.id, VisionReportRecord.tenant_id == user.tenant_id,
                                         VisionReportRecord.subject_kind.in_((VA.KIND_BOT_WATCH, VA.KIND_BOT_REVIEW)))
    if trade_id is not None:
        q = q.where(VisionReportRecord.subject_key.like(f"watch:{trade_id}:%") | (VisionReportRecord.subject_key == f"review:{trade_id}"))
    elif deployment_id is not None:
        ids = [t for t in await session.scalars(select(TradeRecord.id).where(TradeRecord.user_id == user.id,
                                                                           TradeRecord.deployment_id == deployment_id)
                                                .order_by(TradeRecord.id.desc()).limit(50))]
        if not ids:
            return []
        q = q.where(VisionReportRecord.subject_key.in_([f"review:{i}" for i in ids])
                    | VisionReportRecord.subject_key.like("watch:%"))
    rows = list(await session.scalars(q.order_by(VisionReportRecord.id.desc()).limit(limit * 3)))
    if deployment_id is not None and trade_id is None:
        ids_s = {str(i) for i in ids}
        rows = [r for r in rows if str(trade_of(r)) in ids_s]
    return [{**view(r), "kind": r.subject_kind, "trade_id": trade_of(r)} for r in rows[:limit]]
