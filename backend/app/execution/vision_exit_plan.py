"""Vision auto-trade exit plan (owner AT-Q4), the one step the shared group exit does not do.

Plan "T1 half, rest T2" (default): when the underlying reaches T1, half the lots close (odd lots: the smaller half; one lot:
none) through the one split function (`trade_split.split_off`) and the one group close (`close_group`, sold legs first); the
rest's stop moves to cost - it closes when the spread's closing cost returns to its entry net credit. T2 and the SL are the
group's own chart exits (`structure_exit_reason`), checked first every cycle - so the SL always applies, before and after T1.
Plan "T2 full": the chart exits close everything at T2 or the SL. Both plans: the owner's profit cap - once the closing cost
is at or below (100 - cap) % of the entry credit (default cap 90), every remaining lot closes at once.

Only groups whose `group_meta` holds `vision_exit_plan` (written by the vision entry) are touched. Nothing here blocks an
exit (ADR-0004): it only closes. Every partial / full exit of a vision group is one Telegram line with its P&L.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from app.db.models import TradeRecord

logger = logging.getLogger(__name__)
KEY = "vision_exit_plan"
VISION_STRATEGY = "amw_vision"


def plan_of(legs: List[TradeRecord]) -> Optional[dict]:
    try:
        meta = json.loads(legs[0].group_meta or "{}") if legs else {}
    except ValueError:
        return None
    got = meta.get(KEY) if isinstance(meta, dict) else None
    return got if isinstance(got, dict) else None


def _weight(meta: dict, leg: TradeRecord) -> float:
    base = float(meta.get("quantity") or 0.0)
    return (float(leg.quantity) / base) if base > 0 and leg.quantity else 1.0


def _short(leg: TradeRecord) -> bool:
    return (leg.leg_role or "").upper() == "SHORT" or (leg.leg_role is None and leg.direction == "SHORT")


def entry_credit(meta: dict, legs: List[TradeRecord]) -> float:
    """The entry net credit per unit from the fills (sold premium minus bought, each leg weighted by its ratio)."""
    return sum((float(l.entry_price) if _short(l) else -float(l.entry_price)) * _weight(meta, l) for l in legs)


def closing_cost(meta: dict, legs: List[TradeRecord], prices: Dict[int, float]) -> float:
    return sum((prices[l.id] if _short(l) else -prices[l.id]) * _weight(meta, l) for l in legs)


def action(step: dict, meta: dict, legs: List[TradeRecord], prices: Dict[int, float], underlying: Optional[float]) -> Optional[str]:
    """Pure: "CAP" (owner profit cap, both plans: the closing cost is at or below (100 - cap) % of the entry credit), "T1"
    (plan T1_HALF: the underlying reached T1, not done yet), "COST" (after T1: the closing cost is back at the entry
    credit), or None."""
    priced = all(l.id in prices for l in legs)
    cap = step.get("cap_pct")
    if priced and isinstance(cap, (int, float)) and cap > 0:
        credit = entry_credit(meta, legs)
        captured = (credit - closing_cost(meta, legs, prices)) * 100     # % of the credit kept, x credit (no float edge at 90)
        if credit > 0 and captured >= float(cap) * credit - 1e-9:
            return "CAP"
    if step.get("plan") != "T1_HALF" or not isinstance(step.get("t1"), (int, float)):
        return None
    if not step.get("t1_done"):
        if underlying is None:
            return None
        t1 = float(step["t1"])
        hit = underlying >= t1 if step.get("side") == "above" else underlying <= t1
        return "T1" if hit else None
    if not priced:
        return None
    return "COST" if closing_cost(meta, legs, prices) >= entry_credit(meta, legs) else None


def half_of(lots: int) -> int:
    return max(int(lots), 0) // 2


def _set_meta(legs: List[TradeRecord], **changes: Any) -> None:
    for leg in legs:
        meta = json.loads(leg.group_meta or "{}")
        step = dict(meta.get(KEY) or {})
        for k, v in changes.items():
            if k in ("lots", "quantity"):
                meta[k] = v
            else:
                step[k] = v
        meta[KEY] = step
        leg.group_meta = json.dumps(meta)


async def step(session: Any, legs: List[TradeRecord], prices: Dict[int, float], underlying: Optional[float], *,
               broker: Any, user_id: Optional[int]) -> list:
    """The T1 half / the stop at cost for one open vision group (after the group exit found nothing). Returns the close
    outcomes (empty when nothing closed)."""
    from app.trading.position_monitor import close_group
    from app.trading.trade_split import SplitError, split_off
    plan = plan_of(legs)
    if plan is None:
        return []
    meta = json.loads(legs[0].group_meta or "{}")
    what = action(plan, meta, legs, prices, underlying)
    if what is None:
        return []
    if what == "CAP":                               # owner profit cap: every remaining lot, whatever T1 / T2 says
        cap = float(plan["cap_pct"])
        reason = f"Vision profit cap: {cap:g}% of the entry credit captured"
        outcomes = await close_group(session, legs, prices, reason, broker=broker, user_id=user_id, underlying_price=underlying)
        await tell(session, legs, reason, outcomes, head=f"EXIT {cap:g}% credit captured")
        return outcomes
    if what == "COST":
        reason = "Vision stop at cost (the spread is back at its entry credit after T1)"
        outcomes = await close_group(session, legs, prices, reason, broker=broker, user_id=user_id, underlying_price=underlying)
        await tell(session, legs, reason, outcomes)
        return outcomes
    lots = int(meta.get("lots") or 0)
    half = half_of(lots)
    if half < 1:                                    # one lot: nothing to close at T1; its stop moves to cost
        _set_meta(legs, t1_done=True)
        await session.commit()
        await tell(session, legs, f"Vision T1 {float(plan['t1']):g} reached: 1 lot - none closed, the stop moves to cost", [])
        return []
    try:
        parts = [await split_off(session, leg, float(leg.quantity) * half / lots, marks={"vision_exit": "T1"}) for leg in legs]
    except SplitError as exc:
        logger.warning("vision T1 split for group %s: %s", legs[0].leg_group_id, exc)
        return []
    for part in parts:                              # the closing part is its own group: a leftover never mixes with the rest
        part.leg_group_id = f"{legs[0].leg_group_id}:t1"
    rest = lots - half
    _set_meta(legs, t1_done=True, lots=rest, quantity=float(meta.get("quantity") or 0.0) * rest / lots)
    _set_meta(parts, t1_done=True, lots=half, quantity=float(meta.get("quantity") or 0.0) * half / lots)
    await session.commit()
    part_prices = {p.id: prices[leg.id] for p, leg in zip(parts, legs) if leg.id in prices}
    reason = f"Vision T1 {float(plan['t1']):g}: {half} of {lots} lots closed, the stop of the rest moves to cost"
    outcomes = await close_group(session, parts, part_prices, reason, broker=broker, user_id=user_id, underlying_price=underlying)
    await tell(session, legs, reason, outcomes)
    return outcomes


async def tell(session: Any, legs: List[TradeRecord], reason: str, outcomes: list, head: str | None = None) -> None:
    """One Telegram line for a vision group's partial / full exit, with its P&L. A send problem never stops an exit."""
    if not legs or legs[0].strategy_id != VISION_STRATEGY:
        return
    pnl = [o.pnl for o in outcomes if getattr(o, "closed", False) and o.pnl is not None]
    closed = sum(1 for o in outcomes if getattr(o, "closed", False))
    if head and outcomes:                             # owner wording, e.g. "EXIT 90% credit captured, P&L +x"
        line = head + (f", P&L {sum(pnl):+.2f}" if pnl else "")
    else:
        line = (f"EXIT vision trade ({reason}): {closed} leg(s) closed" + (f", P&L {sum(pnl):+.2f}" if pnl else "")
                if outcomes else reason)
    try:
        from app.amw_vision.live import _tell
        await _tell(session, int(legs[0].tenant_id), line)
    except Exception:  # noqa: BLE001 - the exit already happened
        logger.exception("vision exit line not sent: %s", line)


__all__ = ["KEY", "action", "closing_cost", "entry_credit", "half_of", "plan_of", "step", "tell"]
