"""CLOSE-MSG (owner order): the message a closed position sends - one per position, never one per leg.

A single-leg close keeps its own message (`notify_leg_closed`). Legs closed together (a combined exit, "Exit the whole
group", a structure's own exit, the emergency exit, the square-off, a vision / plan exit) send ONE message built from the
legs as actually booked (`notify_position_closed`): every leg's side, entry -> exit and P&L, the net credit at entry, the
combined value at exit (and, for a combined exit, the reading and the level it fired on), the net P&L = the sum of the
legs' booked P&L (after charges), the exit time and the mode. Telegram renders the same record (title + message), and its
"Open in app" button links the position (`related_trade_id`).

Severity: a planned close is INFO whatever its P&L sign (profit / loss is the sign of the numbers). WARNING only when the
broker side of a leg's exit is uncertain. A position that is not wholly closed sends NO "closed" summary: the problem keeps
its own alert (close_group's CRITICAL for a short left open, the combined exit's "legs still open"), and the legs that did
close keep their own message.

Notification only: nothing here changes when or how a leg closes, its price, its P&L or any order."""
from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import NotificationSeverity, NotificationType
from app.db.models import TradeRecord
from app.market_data.calendar import IST
from app.notifications.service import notify

logger = logging.getLogger(__name__)

_FIRED_WORDS = {"SL": "stop-loss", "TARGET": "target"}


def _short(leg: TradeRecord) -> bool:
    from app.execution.group_exits import is_short
    return is_short(leg)


def leg_severity(outcome: Any) -> NotificationSeverity:
    """A planned close is INFO, profit or loss; WARNING only when the broker side of the exit is uncertain."""
    return NotificationSeverity.WARNING if getattr(outcome, "broker_uncertain", None) else NotificationSeverity.INFO


async def notify_leg_closed(session: AsyncSession, trade: TradeRecord, outcome: Any, user_id: int | None) -> None:
    """The one-leg message (the wording close_position always sent; only its severity follows the planned-exit rule)."""
    detail = f"{trade.exit_reason} at {trade.exit_price}, P&L {trade.pnl}"
    if outcome.warnings:
        detail += " | " + "; ".join(outcome.warnings)
    await notify(session, trade.tenant_id, NotificationType.EXIT, title=f"{trade.direction} position closed: {trade.symbol}",
                 message=detail, severity=leg_severity(outcome), user_id=user_id, related_trade_id=trade.id)


def structure_name(legs: Sequence[TradeRecord]) -> str:
    """`BULL_PUT_SPREAD` -> `Bull put spread`; a hand-picked set of positions (no one structure) -> `Position`."""
    kinds = {(leg.option_strategy or "").strip().upper() for leg in legs}
    kind = kinds.pop() if len(kinds) == 1 else ""
    if not kind or kind == "SINGLE":
        return "Position"
    if kind == "CUSTOM":
        return "Custom structure"
    text = kind.replace("_", " ").lower()
    return text[:1].upper() + text[1:]


def _net(legs: Sequence[TradeRecord], price_of) -> float | None:
    """Sold premium minus bought premium per unit of the smallest leg - the net value a combined exit watches
    (group_exits.net_premium) - at the given price of each leg."""
    unit = min((abs(float(leg.quantity or 0)) for leg in legs), default=0.0) or 1.0
    total = 0.0
    for leg in legs:
        price = price_of(leg)
        if price is None:
            return None
        total += (1.0 if _short(leg) else -1.0) * float(price) * abs(float(leg.quantity or 0))
    return round(total / unit, 2)


def _money(value: float) -> str:
    return f"{value:+,.2f}"


def _when(value: datetime) -> str:
    stamp = value if value.tzinfo else value.replace(tzinfo=UTC)
    return stamp.astimezone(IST).strftime("%d %b %H:%M IST")


def _fired_line(fired: dict[str, Any]) -> str | None:
    """A ₹ MTM or spot combined exit: the reading it fired on and its level (a net premium exit: folded into the
    "Combined value at exit" line, the same net value)."""
    measure, value, level = fired.get("measure"), fired.get("value"), fired.get("level")
    word = _FIRED_WORDS.get(str(fired.get("kind")), "exit")
    if measure == "MTM_INR":
        reading = f"combined P&L ₹{float(value):+,.2f}" if value is not None else "combined P&L"
        at = f"{word} level ₹{float(level):+,.2f}" if level is not None else word
        return f"Combined exit fired on {reading} ({at})"
    if measure == "SPOT":
        what = f"{fired.get('spot') or 'spot'} spot"
        reading = f"{what} {float(value):,.2f}" if value is not None else what
        at = f"{word} level {float(level):,.2f}" if level is not None else word
        return f"Combined exit fired on {reading} ({at})"
    return None


def summary(legs: Sequence[TradeRecord], reason: str, fired: dict[str, Any] | None = None) -> tuple[str, str]:
    """(title, message) of the one position message, from the legs as booked (every leg closed)."""
    ordered = sorted(legs, key=lambda l: (0 if _short(l) else 1, l.id))
    lines = [f"{'SELL' if _short(leg) else 'BUY'} {leg.symbol}: {float(leg.entry_price):,.2f} -> {float(leg.exit_price):,.2f}, "
             f"P&L {_money(float(leg.pnl or 0.0))}" for leg in ordered]
    entry = _net(ordered, lambda l: l.entry_price)
    if entry is not None:
        lines.append(f"Net credit at entry: {entry:,.2f}" if entry >= 0 else f"Net debit at entry: {abs(entry):,.2f}")
    exit_value = _net(ordered, lambda l: l.exit_price)
    if exit_value is not None:
        line = f"Combined value at exit: {exit_value:,.2f}"
        if fired and fired.get("measure") not in ("MTM_INR", "SPOT"):
            word = _FIRED_WORDS.get(str(fired.get("kind")), "exit")
            parts = [f"fired at {float(fired['value']):,.2f}"] if fired.get("value") is not None else []
            if fired.get("level") is not None:
                parts.append(f"{word} level {float(fired['level']):,.2f}")
            line += f" ({', '.join(parts)})" if parts else ""
        lines.append(line)
    if fired:
        extra = _fired_line(fired)
        if extra:
            lines.append(extra)
    net = round(sum(float(leg.pnl or 0.0) for leg in ordered), 2)
    lines.append(f"Net P&L (after charges): {_money(net)}")
    times = [leg.exit_time for leg in ordered if leg.exit_time is not None]
    if times:
        lines.append(f"Exit time: {_when(max(t if t.tzinfo else t.replace(tzinfo=UTC) for t in times))}")
    modes = sorted({(leg.mode or "").upper() for leg in ordered if leg.mode})
    lines.append(f"Mode: {' / '.join(modes) or 'PAPER'}")
    return f"{structure_name(ordered)} closed - {reason}", "\n".join(lines)


def wholly_closed(legs: Sequence[TradeRecord], outcomes: Sequence[Any]) -> bool:
    """Every leg booked closed with a price and P&L, and no leg's broker side uncertain."""
    if not legs:
        return False
    if any(getattr(o, "broker_uncertain", None) for o in outcomes):
        return False
    return all(leg.exit_time is not None and leg.exit_price is not None and leg.pnl is not None for leg in legs)


async def notify_position_closed(session: AsyncSession, legs: Sequence[TradeRecord], outcomes: Sequence[Any], reason: str, *,
                                 user_id: int | None, fired: dict[str, Any] | None = None,
                                 metadata: dict[str, Any] | None = None) -> bool:
    """ONE message for legs closed together; True when the summary went out. Not wholly closed: no summary - each leg
    that closed in `outcomes` keeps its own message (the problem has its own alert). One leg: its own message."""
    closed_now = [o for o in outcomes if getattr(o, "closed", False)]
    by_id = {leg.id: leg for leg in legs}
    if len(legs) > 1 and wholly_closed(legs, outcomes):
        title, message = summary(legs, reason, fired)
        ordered = sorted(legs, key=lambda l: (0 if _short(l) else 1, l.id))
        meta = {"legs": [leg.id for leg in ordered], **(metadata or {})}
        await notify(session, ordered[0].tenant_id, NotificationType.EXIT, title=title, message=message,
                     severity=NotificationSeverity.INFO, user_id=user_id, related_trade_id=ordered[0].id,
                     metadata_json=json.dumps(meta))
        return True
    for outcome in closed_now:
        trade = by_id.get(outcome.trade_id)
        if trade is not None:
            await notify_leg_closed(session, trade, outcome, user_id)
    return False


__all__ = ["leg_severity", "notify_leg_closed", "notify_position_closed", "structure_name", "summary", "wholly_closed"]
