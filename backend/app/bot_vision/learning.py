"""BOT-VISION R6 / T6 / T7 (owner 2 Dec: "give the AI responsibility", "it saves its own analysis and makes fewer mistakes";
docs/plans/BOT-VISION-PLAN.md).

* `save` (T7.1): every AI reading of a bot's chart is kept with its scenarios' cancel swings (AiAlgoDesk's own prices).
* `judge` (T7.2): the market decides each reading on the closed bars AFTER its own bar (no look-ahead): a close beyond the
  ALTERNATE's cancel swing first proves the primary right, a close beyond the PRIMARY's cancel swing first proves it wrong;
  neither within JUDGE_MAX_BARS bars -> undecided. A reading without both cancel swings stays undecided.
* `lesson_for` (T7.3): a wrong reading gets its own lesson in a fixed form, from its own words; it starts as a TRIAL and is
  used in later calls only after he taps "Use" (T7.6; an automatic exam gate is OPEN_QUESTIONS BOT-VISION-Q6).
* `recall` (T7.4): his live lessons on the same chart (symbol + timeframe) go into the next call, marked as the AI's own.
* `scorecard` (R6): calls, cost on his key, agreement with the bot, the market's verdicts, his ✅ / ❌ and the lessons.
His own rows only. Nothing here places, blocks or changes an order (ADR-0006).
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import BotVisionReadingRecord, User, VisionReportRecord

JUDGE_MAX_BARS = 300                 # a reading the market has not decided within this many closed bars is "undecided"
JUDGE_BATCH = 20
RECALL_MAX = 3
EXAMPLES_MAX = 3
OUTCOMES = ("open", "right", "wrong", "undecided")


def save(session: AsyncSession, row: VisionReportRecord, drawables: dict[str, Any], parsed: dict[str, Any],
         deployment_id: int) -> BotVisionReadingRecord:
    """The reading of one finished bot_view request (added to the session; the caller commits)."""
    by_name = {sc["name"]: sc for sc in parsed.get("scenarios") or []}
    prim, alt = by_name.get("primary") or {}, by_name.get("alternate") or {}
    bot = drawables.get("bot") or {}
    rec = BotVisionReadingRecord(
        tenant_id=row.tenant_id, user_id=row.user_id, report_id=row.id, deployment_id=deployment_id,
        symbol=str(bot.get("symbol") or row.symbol or ""), exchange=str(bot.get("exchange") or row.exchange or "NSE"),
        timeframe=str(bot.get("timeframe") or row.timeframe or ""), bar_t=drawables.get("as_of"),
        trend=(parsed.get("reading") or {}).get("trend"), pattern=((parsed.get("reading") or {}).get("pattern") or "")[:120] or None,
        compare=(parsed.get("compare") or {}).get("verdict"),
        primary_cancel=prim.get("cancel_price"), primary_kind=prim.get("cancel_kind"),
        alternate_cancel=alt.get("cancel_price"), alternate_kind=alt.get("cancel_kind"),
        reading_json=json.dumps(parsed)[:20000], cost_usd=float(row.cost_usd or 0.0))
    session.add(rec)
    return rec


def _beyond(close: float, level: float, kind: str | None) -> bool:
    """A close beyond a swing: above a swing high, below a swing low."""
    return close > level if kind == "high" else close < level if kind == "low" else False


def verdict(rec: BotVisionReadingRecord, frame: pd.DataFrame) -> str:
    """The market's verdict from the closed bars after the reading's own bar (`frame`: the bot's bars, time index)."""
    if rec.primary_cancel is None or rec.alternate_cancel is None or not rec.bar_t:
        return "undecided" if len(frame) else "open"
    start = pd.Timestamp(rec.bar_t)
    after = frame[frame.index > start]
    for close in after["close"].iloc[:JUDGE_MAX_BARS]:
        if _beyond(float(close), rec.primary_cancel, rec.primary_kind):
            return "wrong"
        if _beyond(float(close), rec.alternate_cancel, rec.alternate_kind):
            return "right"
    return "undecided" if len(after) >= JUDGE_MAX_BARS else "open"


def lesson_for(rec: BotVisionReadingRecord) -> str:
    """The AI's own lesson from a reading the market proved wrong (its own words, a fixed form, no numbers)."""
    trend = f"the trend as {rec.trend}" if rec.trend else "the structure"
    pattern = rec.pattern or "the pattern I named"
    return (f"I read {trend} with {pattern}; the market closed beyond my primary cancel swing first. "
            f"Next time on {rec.symbol} {rec.timeframe}: weigh the alternate more when the same structure shows.")[:300]


async def judge(session: AsyncSession, user: User, *, loader: Any = None, now: datetime | None = None) -> int:
    """Decide his open readings that the bars can decide now; a wrong one gets its trial lesson. Returns how many changed."""
    from app.bot_vision.drawables import TF_KEY, load_frame
    now = now or datetime.now(UTC)
    rows = list(await session.scalars(select(BotVisionReadingRecord).where(
        BotVisionReadingRecord.user_id == user.id, BotVisionReadingRecord.outcome == "open")
        .order_by(BotVisionReadingRecord.id).limit(JUDGE_BATCH)))
    changed = 0
    frames: dict[tuple[str, str, str], pd.DataFrame] = {}
    for rec in rows:
        key = (rec.symbol, rec.exchange, TF_KEY.get(rec.timeframe, rec.timeframe))
        if key not in frames:
            frame, _why = await (loader or load_frame)(session, user, key[0], key[1], key[2], now)
            frames[key] = frame
        out = verdict(rec, frames[key])
        if out != "open":
            rec.outcome, rec.judged_at = out, now
            if out == "wrong" and rec.lesson_state == "none":
                rec.lesson, rec.lesson_state = lesson_for(rec), "trial"
            changed += 1
    return changed


async def recall(session: AsyncSession, user_id: int, symbol: str, timeframe: str) -> list[str]:
    """His LIVE lessons on this chart (newest first), for the next call's context."""
    rows = await session.scalars(select(BotVisionReadingRecord.lesson).where(
        BotVisionReadingRecord.user_id == user_id, BotVisionReadingRecord.symbol == symbol,
        BotVisionReadingRecord.timeframe == timeframe, BotVisionReadingRecord.lesson_state == "live")
        .order_by(BotVisionReadingRecord.id.desc()).limit(RECALL_MAX))
    return [str(x) for x in rows if x]


async def examples(session: AsyncSession, user_id: int, symbol: str, timeframe: str, pattern: str | None = None) -> list[str]:
    """T3: up to EXAMPLES_MAX of his own readings on this chart that HE marked right (✅), the same pattern first."""
    rows = list(await session.scalars(select(BotVisionReadingRecord).where(
        BotVisionReadingRecord.user_id == user_id, BotVisionReadingRecord.symbol == symbol,
        BotVisionReadingRecord.timeframe == timeframe, BotVisionReadingRecord.feedback == "agree")
        .order_by(BotVisionReadingRecord.id.desc()).limit(20)))
    rows.sort(key=lambda r: (0 if pattern and r.pattern == pattern else 1))
    out = []
    for r in rows[:EXAMPLES_MAX]:
        parts = [f"trend {r.trend}" if r.trend else "", r.pattern or "", f"compared with the bot: {r.compare}" if r.compare else ""]
        out.append("; ".join(p for p in parts if p))
    return [x for x in out if x]


async def scorecard(session: AsyncSession, user: User, *, days: int = 7, now: datetime | None = None) -> dict[str, Any]:
    """R6: what the AI did for him and what it cost, in the last `days` days and in all."""
    from app.ai import vision_audit as VA
    now = now or datetime.now(UTC)
    since = now - timedelta(days=days)

    async def part(start: datetime | None) -> dict[str, Any]:
        rq = select(VisionReportRecord.status, func.count(), func.coalesce(func.sum(VisionReportRecord.cost_usd), 0.0)).where(
            VisionReportRecord.user_id == user.id, VisionReportRecord.subject_kind == VA.KIND_BOT_VIEW)
        rd = select(BotVisionReadingRecord).where(BotVisionReadingRecord.user_id == user.id)
        if start is not None:
            rq = rq.where(VisionReportRecord.created_at >= start)
            rd = rd.where(BotVisionReadingRecord.created_at >= start)
        calls = {status: (int(n), float(cost)) for status, n, cost in (await session.execute(rq.group_by(VisionReportRecord.status))).all()}
        readings = list(await session.scalars(rd))
        count = lambda attr, value: sum(1 for r in readings if getattr(r, attr) == value)   # noqa: E731
        return {"calls": calls.get("ok", (0, 0.0))[0], "skipped": calls.get("skipped", (0, 0.0))[0] + calls.get("failed", (0, 0.0))[0],
                "cost_usd": round(sum(c for _, c in calls.values()), 4),
                "agree": count("compare", "agree"), "partly": count("compare", "partly"), "disagree": count("compare", "disagree"),
                "right": count("outcome", "right"), "wrong": count("outcome", "wrong"), "open": count("outcome", "open"),
                "undecided": count("outcome", "undecided"),
                "you_agree": count("feedback", "agree"), "you_disagree": count("feedback", "disagree")}
    lessons = list(await session.scalars(select(BotVisionReadingRecord).where(
        BotVisionReadingRecord.user_id == user.id, BotVisionReadingRecord.lesson_state.in_(("trial", "live")))
        .order_by(BotVisionReadingRecord.id.desc()).limit(20)))
    return {"week": await part(since), "all": await part(None), "days": days,
            "lessons": [{"id": r.id, "symbol": r.symbol, "timeframe": r.timeframe, "text": r.lesson, "state": r.lesson_state}
                        for r in lessons]}


def reading_view(rec: BotVisionReadingRecord | None) -> dict[str, Any] | None:
    if rec is None:
        return None
    return {"id": rec.id, "outcome": rec.outcome, "feedback": rec.feedback, "lesson": rec.lesson, "lesson_state": rec.lesson_state}
