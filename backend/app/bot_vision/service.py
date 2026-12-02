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
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import vision_audit as VA
from app.db.models import StrategyDeploymentRecord, User, VisionReportRecord

STALE_AFTER_MINUTES = 30            # a press not audited within this is closed (the chart has moved on)
EST_INPUT_TOKENS, EST_OUTPUT_TOKENS = 2400, 700


def subject_key(deployment_id: int, as_of: str | None) -> str:
    return f"bot:{deployment_id}:{as_of or 'none'}"[:80]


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
    """One `bot_view` row. `frame` (tests) replaces the store read of the bot's bars."""
    from app.ai import byok, pricing
    from app.bot_vision import ai as AI
    from app.bot_vision import chart as C
    from app.bot_vision import learning as L
    from app.bot_vision.drawables import for_deployment
    now = now or datetime.now(UTC)
    owner = await session.get(User, row.user_id)
    dep_id = deployment_of(row)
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
        bot = drawables.get("bot") or {}
        chart_key = (str(bot.get("symbol") or record.symbol), str(bot.get("timeframe") or ""))
        lessons = await L.recall(session, owner.id, *chart_key)
        examples = await L.examples(session, owner.id, *chart_key)
        text, error, cost = await VA._call_provider(session, row, owner, provider, model, None, png, client=client, now=now,
                                                    system=AI.SYSTEM, user_text=AI.context_text(drawables, sw, lessons, examples),
                                                    max_tokens=AI.MAX_TOKENS, prompt_version=AI.PROMPT_VERSION)
        row.cost_usd = float(cost or 0.0)
        parsed = AI.parse(text, sw) if error is None else None
        if error is not None:
            VA._finish(row, VA.STATUS_FAILED, reason=error)
        elif parsed is None:
            VA._finish(row, VA.STATUS_FAILED, reason="the provider's answer could not be read")
        else:
            png = C.render(drawables, sw=sw, ai_levels=AI.ai_levels(parsed), title=title)      # the AI-annotated chart
            VA._finish(row, VA.STATUS_OK, report=AI.report(parsed, drawables, provider, model))
            L.save(session, row, drawables, parsed, record.id)                  # T7.1: kept for the market's verdict
    row.image_sha256 = hashlib.sha256(png).hexdigest()           # what was drawn; the image itself is not kept
    if reason == byok.REASON_VISION_OFF:
        return
    caption = (row.report_text or "")[:VA.CAPTION_MAX]
    await VA._deliver_telegram(session, row, owner, prefs, png, caption, telegram)
