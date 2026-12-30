"""CX / SX (owner, 24 Oct): combined exits - one stop-loss and / or target over a group of the user's own open positions.

What a combined exit is (`GroupExitRecord`):
* the legs: any set of the user's open positions (CX1: all open, a ticked set, or one spread group), frozen when it is set;
* the measure (CX2): the group's ₹ MTM (a loss and / or a profit in rupees), its net premium (sold premium minus bought
  premium, per unit of the smallest leg), or the underlying's spot level (T-D2, the default for spreads). A level's side
  (ABOVE / BELOW) is read from the value when the exit is set, so the user only types the number;
* the check (CX3): TOUCH (every reading) or CLOSE (a closed candle of a chosen timeframe; the spot level today);
* optional trailing (CX2 / SX2, owner): LOCK - once the gain reaches A, the stop moves to keep B; TRAIL - every X of
  favourable move, the stop moves by Y; LOCK_TRAIL (SX2) - lock B at A, then every further X moves it by Y; BREAK_EVEN
  (SX2) - once the gain reaches A, the stop moves to where the exit was set (₹ MTM: zero). Every number is the user's own (no default). The stop only ever moves in the
  trade's favour; `best_value`, `current_sl` and `locked_at` are stored on the row, so a restart continues from them.

Firing (app/execution/trigger_engine.py): ARMED -> FIRING exactly once, then every leg still open is closed through
`position_monitor.close_group` - short legs first, then the hedges; a short that does not close keeps its hedges open
and is tried first again on the next pass. A FIRING exit is never given up: each pass closes what is still open until
nothing is (DONE). Never blocked by a limit, approval mode or the kill switch (ADR-0004); AI never sets or changes one
(ADR-0006); the numbers are the user's own (no suggested value). PAPER and LIVE use the same row, the same values and the
same close path; a LIVE leg still needs the owner's LIVE switches and the position's own broker session.
"""
from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import GroupExitRecord, TradeRecord, User

logger = logging.getLogger(__name__)

ARMED, FIRING, DONE, CANCELLED = "ARMED", "FIRING", "DONE", "CANCELLED"
LIVE_STATUSES = (ARMED, FIRING)
MTM_INR, NET_PREMIUM, SPOT = "MTM_INR", "NET_PREMIUM", "SPOT"
MEASURES = (MTM_INR, NET_PREMIUM, SPOT)
TOUCH, CLOSE = "TOUCH", "CLOSE"
ABOVE, BELOW = "ABOVE", "BELOW"
SL, TARGET = "SL", "TARGET"
SCOPES = ("SELECTED", "ALL_OPEN", "GROUP")
TRAIL_NONE, TRAIL, LOCK = "NONE", "TRAIL", "LOCK"
LOCK_TRAIL, BREAK_EVEN = "LOCK_TRAIL", "BREAK_EVEN"          # SX2 (owner): lock and trail; trail to break-even
TRAIL_KINDS = (TRAIL_NONE, TRAIL, LOCK, LOCK_TRAIL, BREAK_EVEN)
LOCKING = (LOCK, LOCK_TRAIL, BREAK_EVEN)                     # a stop that appears once a gain is reached: no stop-loss needed
STUCK_ALERT_PASSES = 5          # a short still open after this many passes while FIRING: one CRITICAL notice (it keeps trying)


class GroupExitError(ValueError):
    """A combined exit that cannot be set, in plain words for the user."""


@dataclass
class GroupExitAsk:
    """What the user asked for (the routes / the ticket build it; nothing here suggests a number)."""
    client_ref: str
    trade_ids: list[int]
    measure: str
    sl_value: float | None = None
    target_value: float | None = None
    spot_symbol: str | None = None
    spot_exchange: str | None = None
    check_mode: str | None = None                # M68 PR-3 (TS1-031): the ask's own, else his setting (resolve_check_mode)
    timeframe_minutes: int | None = None
    scope: str = "SELECTED"
    origin: str = "CX"
    basket_ref: str | None = None
    trail_kind: str = TRAIL_NONE
    trail: dict[str, float] | None = None     # LOCK {after, lock}; TRAIL {step, by}; LOCK_TRAIL {after, lock, step, by};
    #                                               BREAK_EVEN {after} - the user's numbers
    errors: list[str] = field(default_factory=list)


CHECK_NEEDED = ("Needs your setting: Combined exit checked - choose when the spot level counts as reached (every price, or a "
                "closed candle), here or in Settings › Trade settings › Exits")


def resolve_check_mode(ask: GroupExitAsk, saved: str | None) -> GroupExitAsk:
    """M68 PR-3 (TS1-031): the check the ask names, else the user's own Trade settings > Exits > Combined exit checked. A
    ₹ or net-premium exit is checked on every price - the only check those measures have (a closed candle works on the
    spot level only), so it is not a choice there. A spot exit with neither stays None and `ask_errors` asks for it."""
    if ask.check_mode is None:
        ask.check_mode = TOUCH if ask.measure != SPOT else saved
    return ask


def _now(now: datetime | None) -> datetime:
    """Stored times are UTC (a naive read-back never shifts an IST time by 5:30)."""
    at = now or datetime.now(UTC)
    return (at if at.tzinfo else at.replace(tzinfo=UTC)).astimezone(UTC)


def is_short(leg: Any) -> bool:
    """A sold leg: its structure role when it has one, else its own direction (a hand-picked position)."""
    role = getattr(leg, "leg_role", None) or getattr(leg, "role", None)
    if role:
        return str(role).upper() == "SHORT"
    return str(getattr(leg, "direction", None) or getattr(leg, "side", "")).upper() == "SHORT"


def leg_view(trade: TradeRecord, venue: str | None = None) -> dict[str, Any]:
    """One frozen leg: what the measure needs, read once when the exit is set (`venue`: the exit paths' own
    `position_monitor.venue_for`, so a legacy row without an exchange is priced where it trades)."""
    return {"trade_id": trade.id, "symbol": trade.symbol, "exchange": venue or trade.exchange or "",
            "direction": trade.direction,
            "role": "SHORT" if is_short(trade) else "LONG", "quantity": float(trade.quantity),
            "entry_price": float(trade.entry_price), "mode": trade.mode}


def legs_of(row: GroupExitRecord) -> list[dict[str, Any]]:
    try:
        legs = json.loads(row.legs_json or "[]")
    except ValueError:
        return []
    return [leg for leg in legs if isinstance(leg, dict) and "trade_id" in leg]


def trade_ids(row: GroupExitRecord) -> list[int]:
    return [int(leg["trade_id"]) for leg in legs_of(row)]


def mtm(legs: Sequence[dict[str, Any]], prices: dict[int, float]) -> float | None:
    """The group's ₹ MTM before charges: Σ (price - entry) × quantity, negative for a sold leg. Any leg without a price:
    None (no decision on part of a group, never a made-up value)."""
    total = 0.0
    for leg in legs:
        price = prices.get(int(leg["trade_id"]))
        if price is None:
            return None
        sign = -1.0 if leg.get("role") == "SHORT" else 1.0
        total += sign * (float(price) - float(leg["entry_price"])) * float(leg["quantity"])
    return round(total, 2)


def net_premium(legs: Sequence[dict[str, Any]], prices: dict[int, float]) -> float | None:
    """Sold premium minus bought premium, per unit of the smallest leg (a 1:1 spread: short price - long price). Any leg
    without a price: None."""
    if not legs:
        return None
    unit = min(float(leg["quantity"]) for leg in legs) or 1.0
    total = 0.0
    for leg in legs:
        price = prices.get(int(leg["trade_id"]))
        if price is None:
            return None
        sign = 1.0 if leg.get("role") == "SHORT" else -1.0
        total += sign * float(price) * float(leg["quantity"])
    return round(total / unit, 2)


def side_for(level: float, now_value: float) -> str:
    """Which way the value must go to reach `level` from where it is when the exit is set."""
    return ABOVE if level > now_value else BELOW


def reached(level: float | None, side: str | None, value: float) -> bool:
    if level is None or side is None:
        return False
    return value >= level if side == ABOVE else value <= level


def decide(row: GroupExitRecord, value: float) -> str | None:
    """SL / TARGET / None for one reading of the group's measure. The stop is judged before the target (TT-7)."""
    stop = stop_now(row)
    if row.measure == MTM_INR:
        if stop is not None and value <= stop:
            return SL
        if row.target_value is not None and value >= abs(float(row.target_value)):
            return TARGET
        return None
    if reached(stop, stop_side(row) if stop is not None else None, value):
        return SL
    if reached(_float(row.target_value), row.target_side, value):
        return TARGET
    return None


def _float(value: Any) -> float | None:
    return None if value is None else float(value)


# --- trailing (CX2 / SX2): the stop only ever moves in the trade's favour ---------------------------------------------

def trail_spec(row: GroupExitRecord) -> dict[str, Any]:
    """The user's trailing numbers (LOCK {after, lock}; TRAIL {step, by}) plus the candle-close bookmark `seen`."""
    try:
        spec = json.loads(row.trail_json or "{}")
    except ValueError:
        return {}
    return spec if isinstance(spec, dict) else {}


def trailing_on(row: GroupExitRecord) -> bool:
    return (row.trail_kind or TRAIL_NONE) in TRAIL_KINDS[1:]


def favour(row: GroupExitRecord) -> float:
    """+1 when the trade gains as the measure rises, -1 when it gains as it falls. ₹ MTM: always +1. A level: away from
    the stop (a stop BELOW: up), else towards the target."""
    if row.measure == MTM_INR:
        return 1.0
    if row.sl_side:
        return 1.0 if row.sl_side == BELOW else -1.0
    return 1.0 if row.target_side == ABOVE else -1.0


def stop_side(row: GroupExitRecord) -> str | None:
    """Which way a level measure must go to reach the stop (the side read when it was set; a lock-only exit: against
    the trade)."""
    if row.measure == MTM_INR:
        return None
    return row.sl_side or (BELOW if favour(row) > 0 else ABOVE)


def first_stop(row: GroupExitRecord) -> float | None:
    """The stop as the user set it: ₹ MTM as a signed MTM (a loss of ₹X -> -X), a level as typed."""
    if row.sl_value is None:
        return None
    return -abs(float(row.sl_value)) if row.measure == MTM_INR else float(row.sl_value)


def stop_now(row: GroupExitRecord) -> float | None:
    """The stop in force: the trailed one once it moved, else the user's own (₹ MTM signed)."""
    return _float(row.current_sl) if row.current_sl is not None else first_stop(row)


def reference(row: GroupExitRecord) -> float | None:
    """Where the gain is counted from: ₹ MTM - zero (the combined profit itself); a level - its reading when set."""
    return 0.0 if row.measure == MTM_INR else _float(row.basis_value)


def better(a: float | None, b: float | None, fav: float) -> float | None:
    """The more favourable of two stops (None = no stop)."""
    if a is None or b is None:
        return b if a is None else a
    return max(a, b) if fav > 0 else min(a, b)


def trailed_stop(row: GroupExitRecord, best: float) -> float | None:
    """The stop the trailing asks for after the best reading `best` (None: not yet). Pure: LOCK - once the gain from the
    reference reaches A, the stop keeps B; TRAIL - every full X of gain moves the user's own stop by Y."""
    ref = reference(row)
    spec = trail_spec(row)
    if ref is None or not trailing_on(row):
        return None
    fav = favour(row)
    gain = (best - ref) * fav
    if row.trail_kind == BREAK_EVEN:
        after = _float(spec.get("after"))
        return None if after is None or gain < after else round(ref, 4)
    if row.trail_kind in (LOCK, LOCK_TRAIL):
        after, keep = _float(spec.get("after")), _float(spec.get("lock"))
        if after is None or keep is None or gain < after:
            return None
        if row.trail_kind == LOCK_TRAIL:            # SX2: lock B at A, then every full X beyond A moves it by Y
            step, by = _float(spec.get("step")), _float(spec.get("by"))
            if step is not None and by is not None and step > 0:
                keep += int((gain - after) // step) * by
        return round(ref + fav * keep, 4)
    step, by, start = _float(spec.get("step")), _float(spec.get("by")), first_stop(row)
    if step is None or by is None or step <= 0 or start is None or gain < step:
        return None
    return round(start + fav * int(gain // step) * by, 4)


def apply_trail(row: GroupExitRecord, value: float, now: datetime | None = None) -> bool:
    """One reading of the measure: keeps the best reading and moves the stop when the trailing asks - only ever in the
    trade's favour (never back). A LOCK is logged once (`locked_at`). True when the stop moved."""
    if not trailing_on(row):
        return False
    fav = favour(row)
    best = better(_float(row.best_value), float(value), fav)
    row.best_value = best
    wanted = trailed_stop(row, float(best)) if best is not None else None
    held = stop_now(row)
    if wanted is None or (held is not None and better(held, wanted, fav) == held):
        return False
    row.current_sl = wanted
    if row.trail_kind in LOCKING and row.locked_at is None:      # the lock fires once (logged once)
        row.locked_at = _now(now)
        where = "break-even" if row.trail_kind == BREAK_EVEN else _level_words(row, wanted)
        add_log(row, ARMED, f"Gain reached - the stop moved to {where}", now)
    elif row.trail_kind != LOCK:
        add_log(row, ARMED, f"The stop moved to {_level_words(row, wanted)}", now)
    return True


def _level_words(row: GroupExitRecord, level: float) -> str:
    if row.measure == MTM_INR:
        return f"a combined profit of ₹{level:,.0f}" if level >= 0 else f"a combined loss of ₹{abs(level):,.0f}"
    return f"{level:,.2f}"


def trail_words(row: GroupExitRecord) -> str:
    """The trailing in plain words (empty when there is none); the numbers are the user's own."""
    if not trailing_on(row):
        return ""
    spec = trail_spec(row)
    if row.trail_kind in (LOCK_TRAIL, BREAK_EVEN):
        return _sx_trail_words(row, spec)
    if row.measure == MTM_INR:
        if row.trail_kind == LOCK:
            return (f"Once the combined profit reaches ₹{float(spec.get('after', 0)):,.0f}, the stop moves to keep "
                    f"₹{float(spec.get('lock', 0)):,.0f}.")
        return (f"For every ₹{float(spec.get('step', 0)):,.0f} the combined profit rises, the stop moves up "
                f"₹{float(spec.get('by', 0)):,.0f}.")
    what = f"{row.spot_symbol} spot" if row.measure == SPOT else "net premium"
    base = f" from {float(row.basis_value):,.2f}" if row.basis_value is not None else ""
    if row.trail_kind == LOCK:
        return (f"Once the {what} moves {float(spec.get('after', 0)):,.2f} points your way{base}, the stop moves to keep "
                f"{float(spec.get('lock', 0)):,.2f} points.")
    return (f"For every {float(spec.get('step', 0)):,.2f} points the {what} moves your way, the stop moves "
            f"{float(spec.get('by', 0)):,.2f} points with it.")


def _sx_trail_words(row: GroupExitRecord, spec: dict[str, Any]) -> str:
    """SX2 lock-and-trail / break-even in plain words (the user's own numbers)."""
    def g(key: str) -> float:
        return float(spec.get(key, 0))
    if row.measure == MTM_INR:
        if row.trail_kind == BREAK_EVEN:
            return f"Once the combined profit reaches ₹{g('after'):,.0f}, the stop moves to break-even (no loss)."
        return (f"Once the combined profit reaches ₹{g('after'):,.0f}, the stop moves to keep ₹{g('lock'):,.0f}; then for "
                f"every further ₹{g('step'):,.0f}, it moves up ₹{g('by'):,.0f}.")
    what = f"{row.spot_symbol} spot" if row.measure == SPOT else "net premium"
    base = f" from {float(row.basis_value):,.2f}" if row.basis_value is not None else ""
    if row.trail_kind == BREAK_EVEN:
        return f"Once the {what} moves {g('after'):,.2f} points your way{base}, the stop moves to break-even."
    return (f"Once the {what} moves {g('after'):,.2f} points your way{base}, the stop moves to keep {g('lock'):,.2f} "
            f"points; then for every further {g('step'):,.2f} points, it moves {g('by'):,.2f} points with it.")


def trail_errors(kind: str, spec: dict[str, Any] | None, sl_value: float | None) -> list[str]:
    """Plain-word reasons the trailing cannot be set. Only the user's numbers; nothing is filled in for him."""
    if kind == TRAIL_NONE:
        return []
    if kind not in TRAIL_KINDS:
        return ["Choose how the stop trails: lock a gain, trail step by step, lock and trail, or move to break-even"]
    spec = spec or {}
    errors: list[str] = []
    if kind == BREAK_EVEN:
        after = _float(spec.get("after"))
        if after is None or after <= 0:
            errors.append("Enter the gain after which the stop moves to break-even (more than zero)")
        return errors
    if kind == LOCK_TRAIL:
        errors.extend(trail_errors(LOCK, spec, sl_value))
        step, by = _float(spec.get("step")), _float(spec.get("by"))
        if step is None or step <= 0:
            errors.append("Enter the further move that shifts the stop (more than zero)")
        if by is None or by <= 0:
            errors.append("Enter how far the stop shifts each time (more than zero)")
        if step is not None and by is not None and step > 0 and by > step:
            errors.append("The stop cannot shift further than the move itself")
        return errors
    if kind == LOCK:
        after, keep = _float(spec.get("after")), _float(spec.get("lock"))
        if after is None or after <= 0:
            errors.append("Enter the gain after which the stop moves (more than zero)")
        if keep is None or keep < 0:
            errors.append("Enter how much of the gain to keep (zero or more)")
        if after is not None and keep is not None and after > 0 and keep >= after:
            errors.append("The gain kept must be less than the gain that moves the stop")
        return errors
    step, by = _float(spec.get("step")), _float(spec.get("by"))
    if sl_value is None:
        errors.append("A trailing stop needs a stop-loss to start from")
    if step is None or step <= 0:
        errors.append("Enter the move that shifts the stop (more than zero)")
    if by is None or by <= 0:
        errors.append("Enter how far the stop shifts each time (more than zero)")
    if step is not None and by is not None and step > 0 and by > step:
        errors.append("The stop cannot shift further than the move itself")
    return errors


def trail_json_of(kind: str, spec: dict[str, Any] | None) -> str | None:
    """The stored trailing numbers (only the keys of its kind)."""
    spec = spec or {}
    if kind == LOCK:
        return json.dumps({"after": float(spec["after"]), "lock": float(spec["lock"])})
    if kind == TRAIL:
        return json.dumps({"step": float(spec["step"]), "by": float(spec["by"])})
    if kind == LOCK_TRAIL:
        return json.dumps({k: float(spec[k]) for k in ("after", "lock", "step", "by")})
    if kind == BREAK_EVEN:
        return json.dumps({"after": float(spec["after"])})
    return None


def trail_seen(row: GroupExitRecord) -> datetime | None:
    """CLOSE check: the end of the last closed candle the trailing has read (a restart never reads one twice)."""
    raw = trail_spec(row).get("seen")
    if not raw:
        return None
    at = datetime.fromisoformat(str(raw))
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def mark_seen(row: GroupExitRecord, end: datetime) -> None:
    spec = trail_spec(row)
    spec["seen"] = _now(end).isoformat()
    row.trail_json = json.dumps(spec)


def add_log(row: GroupExitRecord, status: str, note: str, now: datetime | None = None) -> None:
    log = trail(row)
    log.append({"at": _now(now).isoformat(), "status": status, "note": note[:300]})
    row.trail_log = json.dumps(log[-50:])
    row.status_note = note[:500]


def trail(row: GroupExitRecord) -> list[dict[str, Any]]:
    try:
        log = json.loads(row.trail_log or "[]")
    except ValueError:
        return []
    return log if isinstance(log, list) else []


def last_traded(trade: TradeRecord) -> tuple[float, datetime | None]:
    """CX-F1: a leg's last traded price when no fresh quote came this pass - the monitor's last price (`mark_price`),
    else its entry price - with when it was seen (None for the entry)."""
    if trade.mark_price is not None:
        return float(trade.mark_price), trade.mark_time
    return float(trade.entry_price), None


def stale_state(row: GroupExitRecord) -> dict[str, Any]:
    try:
        state = json.loads(row.stale_json or "{}")
    except ValueError:
        return {}
    return state if isinstance(state, dict) else {}


def mark_stale(row: GroupExitRecord, legs: list[dict[str, Any]], now: datetime) -> None:
    """Record which legs had no fresh price this pass - SLIP-ZERO 2a: the exit was NOT judged on that reading; each
    leg's last traded price is kept as labelled display data only (cleared when every leg is fresh again; the time of
    the last notice is kept so a leg that flaps is not told about every second)."""
    state = stale_state(row)
    if not legs:
        told = state.get("notified_at")
        row.stale_json = json.dumps({"notified_at": told}) if told else None
        return
    since = state.get("since") if state.get("legs") else None
    row.stale_json = json.dumps({"since": since or _now(now).isoformat(), "legs": legs, "notified": bool(state.get("notified")),
                                 "notified_at": state.get("notified_at"), "judged": False,
                                 "closed": bool(state.get("closed")) and bool(since)})


def stale_notice_due(row: GroupExitRecord, now: datetime, *, market_open: bool = True) -> bool:
    """SLIP-ZERO 2a + owner 30 Dec: a leg with no fresh price is never judged (no silent judging on an old price), and the
    user is told once the price has been missing STALE_NOTICE_AFTER_SECONDS, then again only after
    EXIT_ALERT_COOLDOWN_SECONDS while it lasts (marks it told). While the leg's market is closed no fresh price is
    expected: nothing is told, and the wait starts again from the next open."""
    from app.core.config import EXIT_ALERT_COOLDOWN_SECONDS, STALE_NOTICE_AFTER_SECONDS
    state = stale_state(row)
    if not state.get("legs"):
        return False
    if not market_open or state.get("closed"):
        state["since"], state["closed"] = _now(now).isoformat(), not market_open   # the wait starts at the open
        row.stale_json = json.dumps(state)
        return False
    if (_now(now) - _at(state.get("since"), now)).total_seconds() < STALE_NOTICE_AFTER_SECONDS:
        return False
    told = state.get("notified_at")
    if told and (_now(now) - _at(told, now)).total_seconds() < EXIT_ALERT_COOLDOWN_SECONDS:
        return False
    state["notified"], state["notified_at"] = True, _now(now).isoformat()
    row.stale_json = json.dumps(state)
    return True


def _at(value: Any, now: datetime) -> datetime:
    if not value:
        return _now(now)
    at = datetime.fromisoformat(str(value))
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def stale_minutes(row: GroupExitRecord, now: datetime) -> int:
    """Whole minutes the price has been missing (for the notice text)."""
    return max(1, int((_now(now) - _at(stale_state(row).get("since"), now)).total_seconds() // 60))


def stale_words(row: GroupExitRecord) -> str:
    legs = stale_state(row).get("legs") or []
    parts = [f"{leg['symbol']} (last traded {float(leg['price']):,.2f})" if leg.get("price") is not None
             else f"{leg['symbol']} (no price)" for leg in legs]
    return ("No fresh price for " + ", ".join(parts) + ".") if parts else ""


# --- SLIP-ZERO item 1 / 4: what the exit fired on, how each leg filled, and the slippage split ---------------------------

def slip_state(row: GroupExitRecord) -> dict[str, Any]:
    """The exit's record (`slip_json`): {"stop", "before", "first_cross", "fired", "legs": {trade id: ...}}."""
    try:
        state = json.loads(getattr(row, "slip_json", None) or "{}")
    except ValueError:
        return {}
    return state if isinstance(state, dict) else {}


def _r(value: Any, digits: int = 2) -> float | None:
    number = _float(value)
    return round(number, digits) if number is not None else None


def _ts(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        at = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def slip_split(row: GroupExitRecord) -> dict[str, Any] | None:
    """The realised result against the stop the user set, split (owner order SLIP-ZERO item 1 / 4), once every leg is
    booked. Sign: realised minus set - a negative part cost the user. For a ₹ MTM measure (`unit` INR):

        gross = stop + market + software + fill      (slippage = gross - stop; owner 24 Dec: charges are not slippage)
        net   = gross - charges
        market   = value at first crossing - stop        (the move before the engine's first reading beyond it)
        software = value at fire - value at first crossing   (AiAlgoDesk's own reading delay)
        fill     = booked gross - value at fire            (PAPER: the fill model - bid / ask and his own slippage;
                                                            LIVE: "broker / market" - spread, queue, partial fills)
        charges  = booked gross - net (the legs' charges as booked: statutory + his own brokerage) - shown with the net
                   P&L (Gross / Charges), never as a part of the slippage

    For a net-premium or spot measure the stop is not in rupees: `software` is in the measure's own unit, `fill` is in
    rupees against the ₹ MTM of the legs' fire readings, and `market` / `slippage` are None (not computable)."""
    slip = slip_state(row)
    legs = slip.get("legs") or {}
    if not legs or any(leg.get("booked_at") is None for leg in legs.values()):
        return None
    gross = round(sum(float(leg.get("gross") or 0.0) for leg in legs.values()), 2)
    net = round(sum(float(leg.get("pnl") or 0.0) for leg in legs.values()), 2)
    charges = round(gross - net, 2)          # what the booking charged (each leg's P&L is its gross less its charges)
    stop = _float((slip.get("stop") or {}).get("value"))
    cross = _float((slip.get("first_cross") or {}).get("value"))
    fired = slip.get("fired") or {}
    fired_value = _float(fired.get("value"))
    fired_mtm = _float(fired.get("mtm"))
    live = row.mode == "LIVE"
    out: dict[str, Any] = {"unit": "INR" if row.measure == MTM_INR else row.measure, "stop": _r(stop),
                           "first_cross": _r(cross), "fired": _r(fired_value), "booked_gross": _r(gross),
                           "charges": _r(charges), "net": _r(net), "fill_label": "broker / market" if live else "fill model",
                           "market": None, "software": None, "fill": None, "slippage": None}
    if cross is not None and fired_value is not None:
        out["software"] = _r(fired_value - cross)
    if row.measure == MTM_INR:
        if fired_value is not None:
            out["fill"] = _r(gross - fired_value)
        if stop is not None and cross is not None:
            out["market"] = _r(cross - stop)
        if stop is not None:
            out["slippage"] = _r(gross - stop)       # owner 24 Dec: realised before charges - stop (charges apart)
    elif fired_mtm is not None:
        out["fill"] = _r(gross - fired_mtm)
    return out


def closed_card(row: GroupExitRecord) -> dict[str, Any] | None:
    """What a later "Closed today" card shows for a finished combined exit (one card per structure): each leg entry ->
    exit with its fill source, the exit reason, the stop the user set (measure + value), the value it fired at, the
    realised NET P&L, the slippage split and the times crossed / fired / sent / filled. None until it fired."""
    slip = slip_state(row)
    if not slip.get("fired"):
        return None
    legs = slip.get("legs") or {}
    stop = slip.get("stop") or {}
    sent = [t for t in (_ts(leg.get("sent_at")) for leg in legs.values()) if t is not None]
    booked = [t for t in (_ts(leg.get("booked_at")) for leg in legs.values()) if t is not None]
    split = slip_split(row)
    return {
        "id": row.id, "mode": row.mode, "status": row.status, "measure": row.measure,
        "exit_reason": "Combined stop-loss" if row.fired_kind == SL else "Combined target" if row.fired_kind == TARGET else None,
        "stop_set": {"kind": stop.get("kind"), "measure": row.measure, "value": _float(stop.get("set_value")),
                     "in_force": _float(stop.get("value")), "check_mode": row.check_mode, "trailed": bool(stop.get("trailed"))},
        "fired_value": _float((slip.get("fired") or {}).get("value")),
        "net_pnl": split["net"] if split else None,
        "slippage": split,
        "times": {"before": slip.get("before"), "first_cross": slip.get("first_cross"), "fired": slip.get("fired"),
                  "first_sent": min(sent).isoformat() if sent else None, "last_sent": max(sent).isoformat() if sent else None,
                  "last_filled": max(booked).isoformat() if booked else None},
        "legs": [legs[k] | {"trade_id": int(k)} for k in sorted(legs, key=lambda k: (legs[k].get("order_index") or 0, int(k)))],
    }


def exit_short_action(trade: TradeRecord) -> dict[str, Any]:
    """CX-F2: the one-tap "Exit short now" the CRITICAL notice carries - it opens the position's own exit with its
    confirm step in the app (`POST /api/paper/fno/positions/{id}/exit-leg`, never blocked); the link is for Telegram."""
    from app.core.config import FRONTEND_URL
    base = FRONTEND_URL.rstrip("/") if FRONTEND_URL.startswith("http") else ""
    return {"kind": "exit_short", "label": "Exit short now", "trade_id": trade.id, "symbol": trade.symbol,
            "confirm": True, "path": f"/positions?exit={trade.id}", "url": f"{base}/positions?exit={trade.id}"}


def describe(row: GroupExitRecord) -> str:
    """The exit in plain words (CX6 / SX5): numbers are the user's own."""
    n = len(legs_of(row))
    legs = f"{n} leg{'s' if n != 1 else ''}"
    order = " - sold legs first" if any(leg.get("role") == "SHORT" for leg in legs_of(row)) else ""
    parts: list[str] = []
    if row.measure == MTM_INR:
        if row.sl_value is not None:
            parts.append(f"combined loss reaches ₹{abs(float(row.sl_value)):,.0f}")
        if row.target_value is not None:
            parts.append(f"combined profit reaches ₹{abs(float(row.target_value)):,.0f}")
    else:
        what = f"{row.spot_symbol} spot" if row.measure == SPOT else "net premium"
        word = {ABOVE: "rises to", BELOW: "falls to"}
        if row.sl_value is not None:
            parts.append(f"{what} {word.get(row.sl_side or '', 'reaches')} {float(row.sl_value):,.2f} (stop-loss)")
        if row.target_value is not None:
            parts.append(f"{what} {word.get(row.target_side or '', 'reaches')} {float(row.target_value):,.2f} (target)")
    if not parts and trailing_on(row):
        parts.append("the trailing stop is reached")
    when = " on a closed candle" if row.check_mode == CLOSE else ""
    extra = trail_words(row)
    tail = f" {extra} The stop only moves your way." if extra else ""
    return f"If {' or '.join(parts)}{when}, these {legs} exit{order}.{tail}"


def distance(row: GroupExitRecord, value: float | None = None) -> dict[str, float | None]:
    """How far the group's measure still has to move to reach each level, from `value` (default: the last reading);
    never negative (0 = reached). For ₹ MTM in rupees; for a level in its own unit (points of premium or spot)."""
    now_v = _float(value if value is not None else row.last_value)
    out: dict[str, float | None] = {"sl": None, "target": None}
    if now_v is None:
        return out
    if row.measure == MTM_INR:
        stop = stop_now(row)
        if stop is not None:
            out["sl"] = round(max(0.0, now_v - stop), 2)
        if row.target_value is not None:
            out["target"] = round(max(0.0, abs(float(row.target_value)) - now_v), 2)
        return out
    sl = stop_now(row)
    for key, level, side in (("sl", sl, stop_side(row) if sl is not None else None),
                             ("target", row.target_value, row.target_side)):
        if level is not None and side:
            gap = float(level) - now_v if side == ABOVE else now_v - float(level)
            out[key] = round(max(0.0, gap), 2)
    return out


def view(row: GroupExitRecord) -> dict[str, Any]:
    return {"id": row.id, "client_ref": row.client_ref, "mode": row.mode, "origin": row.origin, "scope": row.scope,
            "measure": row.measure, "sl_value": _float(row.sl_value), "target_value": _float(row.target_value),
            "sl_side": row.sl_side, "target_side": row.target_side, "spot_symbol": row.spot_symbol,
            "check_mode": row.check_mode, "timeframe_minutes": row.timeframe_minutes, "status": row.status,
            "fired_kind": row.fired_kind, "last_value": _float(row.last_value), "distance": distance(row),
            "version": row.version, "legs": legs_of(row), "words": describe(row), "note": row.status_note,
            "stale": stale_state(row).get("legs") or [], "trail": trail(row),
            "trail_kind": row.trail_kind or TRAIL_NONE,
            "trailing": {k: v for k, v in trail_spec(row).items() if k != "seen"} if trailing_on(row) else None,
            "stop_now": stop_now(row), "stop_moved": row.current_sl is not None, "best_value": _float(row.best_value),
            "locked": row.locked_at is not None,
            "closed": closed_card(row)}


def ask_errors(ask: GroupExitAsk, trades: Sequence[TradeRecord]) -> list[str]:
    """Plain-word reasons the exit cannot be set (nothing is stored when there is one)."""
    errors: list[str] = []
    if ask.measure not in MEASURES:
        errors.append("Choose what the exit watches: combined ₹ profit / loss, net premium, or the spot level")
    if ask.sl_value is None and ask.target_value is None and ask.trail_kind not in LOCKING:
        errors.append("Enter a stop-loss, a target, or both")
    if (ask.measure in (SPOT, NET_PREMIUM) and ask.sl_value is None and ask.target_value is None
            and ask.trail_kind in LOCKING):
        errors.append("A spot or premium lock needs a stop-loss or a target too, so the exit knows which way is yours")
    errors.extend(trail_errors(ask.trail_kind, ask.trail, ask.sl_value))
    for name, value in (("stop-loss", ask.sl_value), ("target", ask.target_value)):
        if value is not None and float(value) <= 0:
            errors.append(f"The {name} must be more than zero")
    if not ask.trade_ids:
        errors.append("Tick at least one open position")
    if len(trades) != len(set(ask.trade_ids)):
        errors.append("Some of the ticked positions are not your open positions any more")
    if any(t.exit_time is not None for t in trades):
        errors.append("A ticked position is already closed")
    if len({t.mode for t in trades}) > 1:
        errors.append("PAPER and LIVE positions cannot share one combined exit")
    if ask.measure == SPOT and not (ask.spot_symbol and ask.spot_exchange):
        errors.append("Choose the underlying whose spot level the exit watches")
    if ask.measure in (SPOT, NET_PREMIUM) and len({(t.underlying_symbol or "") for t in trades}) > 1:
        errors.append("A spot or net-premium exit needs positions on one underlying; use the ₹ profit / loss for a mix")
    if ask.check_mode is None and ask.measure == SPOT:
        errors.append(CHECK_NEEDED)
    elif ask.check_mode not in (TOUCH, CLOSE):
        errors.append("Check on every price or on a closed candle")
    if ask.check_mode == CLOSE:
        if ask.measure != SPOT:
            errors.append("A closed-candle check works on the spot level today; use every price for ₹ or premium")
        if not ask.timeframe_minutes or int(ask.timeframe_minutes) <= 0:
            errors.append("Choose the candle timeframe for the closed-candle check")
    if ask.scope not in SCOPES:
        errors.append("Choose all open positions, a ticked set, or one spread")
    return errors


async def by_ref(session: AsyncSession, tenant_id: int, user_id: int, client_ref: str) -> GroupExitRecord | None:
    return (await session.scalars(select(GroupExitRecord).where(
        GroupExitRecord.tenant_id == tenant_id, GroupExitRecord.user_id == user_id,
        GroupExitRecord.client_ref == client_ref))).first()


async def own_open_trades(session: AsyncSession, user: User, ids: Iterable[int]) -> list[TradeRecord]:
    wanted = sorted({int(i) for i in ids})
    if not wanted:
        return []
    rows = await session.scalars(select(TradeRecord).where(
        TradeRecord.tenant_id == user.tenant_id, TradeRecord.user_id == user.id, TradeRecord.id.in_(wanted)))
    return sorted(rows, key=lambda t: t.id)


async def create(session: AsyncSession, user: User, ask: GroupExitAsk, *, now_value: float | None = None,
                 now: datetime | None = None) -> GroupExitRecord:
    """Store one combined exit (idempotent on `client_ref`: the same tap never sets two). `now_value` is the group's
    measure when it is set (a level's side is read from it); without it a level exit cannot be set."""
    existing = await by_ref(session, user.tenant_id, user.id, ask.client_ref)
    if existing is not None:
        return existing
    trades = await own_open_trades(session, user, ask.trade_ids)
    if ask.check_mode is None:                     # M68 PR-3 (TS1-031): the ask's own, else his own setting, else asked
        from app.execution import exit_settings
        resolve_check_mode(ask, (await exit_settings.load(session, user)).combined_check_mode)
    errors = ask_errors(ask, trades)
    if ask.measure in (SPOT, NET_PREMIUM) and now_value is None and not errors:
        errors.append("No live price for the group right now - try again in a moment")
    if ask.measure in (SPOT, NET_PREMIUM) and now_value is not None:
        for name, level in (("stop-loss", ask.sl_value), ("target", ask.target_value)):
            if level is not None and float(level) == float(now_value):
                errors.append(f"The {name} equals the value now - it would fire at once")
    if errors:
        raise GroupExitError("; ".join(errors))
    from app.trading.position_monitor import venue_for
    at = _now(now)
    row = GroupExitRecord(
        tenant_id=user.tenant_id, user_id=user.id, client_ref=ask.client_ref, mode=trades[0].mode, origin=ask.origin,
        scope=ask.scope, basket_ref=ask.basket_ref, legs_json=json.dumps([leg_view(t, await venue_for(session, t)) for t in trades]),
        measure=ask.measure, spot_symbol=(ask.spot_symbol or None), spot_exchange=(ask.spot_exchange or None),
        sl_value=ask.sl_value, target_value=ask.target_value, basis_value=now_value, check_mode=ask.check_mode,
        timeframe_minutes=ask.timeframe_minutes if ask.check_mode == CLOSE else None, status=ARMED, version=1,
        passes_firing=0, trail_kind=ask.trail_kind, trail_json=trail_json_of(ask.trail_kind, ask.trail),
        created_at=at, updated_at=at)
    if ask.measure != MTM_INR and now_value is not None:
        row.sl_side = side_for(float(ask.sl_value), now_value) if ask.sl_value is not None else None
        row.target_side = side_for(float(ask.target_value), now_value) if ask.target_value is not None else None
    add_log(row, ARMED, describe(row), at)
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


async def all_open_ids(session: AsyncSession, user: User, mode: str | None = None) -> list[int]:
    """CX1 "all open positions": the user's own open positions now, PAPER and LIVE alike (M55 S3, A17) - `mode` narrows it
    to one mode; the browser never sends one, the positions decide. One combined exit never mixes the two: a mix is
    refused in plain words (`ask_errors`). Frozen into the exit when it is set; a position opened later is not covered
    until the exit is set again (CXQ-4)."""
    if mode is not None and mode.upper() not in ("PAPER", "LIVE"):
        raise GroupExitError("Choose practice (PAPER) or live (LIVE) positions")
    query = select(TradeRecord.id).where(
        TradeRecord.tenant_id == user.tenant_id, TradeRecord.user_id == user.id, TradeRecord.exit_time.is_(None))
    if mode is not None:
        query = query.where(TradeRecord.mode == mode.upper())
    rows = await session.scalars(query)
    return sorted(int(i) for i in rows)


async def current_value(session: AsyncSession, measure: str, trades: Sequence[TradeRecord], lookup: Any, *,
                        spot_symbol: str | None = None, spot_exchange: str | None = None) -> float | None:
    """The group's measure now, read the way "Exit now" prices a leg (`lookup`: the person's own live price, from the
    route's `price_lookup_for_user`; else the recent last price; never a typed one) - for the preview, the level's side
    and the distance. None when any leg has no price."""
    from app.execution.approval import exit_price
    if measure == SPOT:
        if lookup is None or not spot_symbol or not spot_exchange:
            return None
        try:
            return float(await lookup(spot_symbol, spot_exchange))
        except Exception:  # noqa: BLE001 - no spot price now: no preview value
            return None
    prices: dict[int, float] = {}
    for trade in trades:
        try:
            prices[trade.id], _ = await exit_price(session, trade, lookup)
        except ValueError:
            return None
    legs = [leg_view(t) for t in trades]
    return mtm(legs, prices) if measure == MTM_INR else net_premium(legs, prices)


async def edit(session: AsyncSession, user: User, row_id: int, *, version: int, sl_value: float | None,
               target_value: float | None, check_mode: str | None = None, timeframe_minutes: int | None = None,
               now_value: float | None = None, now: datetime | None = None,
               trailing: tuple[str, dict[str, Any] | None] | None = None) -> GroupExitRecord:
    """The user changes his own armed exit's levels (CX5 / SX6): only while ARMED and only on the version he saw (an edit
    from another device in between is refused with plain words). The legs stay as set; to change them, remove the exit
    and set a new one. A level's side is read again from the value now. `trailing` (kind, numbers) replaces the trailing;
    None keeps it. An edit starts the trailing again from the reading now (the user's own new levels)."""
    row = await session.get(GroupExitRecord, row_id)
    if row is None or row.tenant_id != user.tenant_id or row.user_id != user.id:
        raise GroupExitError("Combined exit not found")
    if row.status == FIRING:
        raise GroupExitError("Already exiting - the legs are being closed")
    if row.status != ARMED:
        raise GroupExitError("This combined exit has ended - set a new one")
    if int(row.version) != int(version):
        raise GroupExitError("Changed on another screen - reload and try again")
    mode = check_mode or row.check_mode
    tf = timeframe_minutes if timeframe_minutes is not None else row.timeframe_minutes
    kind, spec = trailing if trailing is not None else (row.trail_kind or TRAIL_NONE, trail_spec(row))
    probe = GroupExitAsk(client_ref=row.client_ref, trade_ids=trade_ids(row), measure=row.measure, sl_value=sl_value,
                         target_value=target_value, spot_symbol=row.spot_symbol, spot_exchange=row.spot_exchange,
                         check_mode=mode, timeframe_minutes=tf, scope=row.scope, trail_kind=kind, trail=spec)
    errors = [e for e in ask_errors(probe, await own_open_trades(session, user, trade_ids(row)))
              if not e.startswith(("Some of the ticked", "A ticked position is already closed"))]
    if row.measure != MTM_INR:
        if now_value is None:
            errors.append("No live price for the group right now - try again in a moment")
        else:
            for name, level in (("stop-loss", sl_value), ("target", target_value)):
                if level is not None and float(level) == float(now_value):
                    errors.append(f"The {name} equals the value now - it would fire at once")
    if errors:
        raise GroupExitError("; ".join(errors))
    at = _now(now)
    values: dict[str, Any] = {"sl_value": sl_value, "target_value": target_value, "check_mode": mode,
                              "timeframe_minutes": tf if mode == CLOSE else None, "current_sl": None,
                              "best_value": None, "locked_at": None, "trail_kind": kind,
                              "trail_json": trail_json_of(kind, spec), "version": int(row.version) + 1, "updated_at": at}
    if row.measure != MTM_INR and now_value is not None:
        values["basis_value"] = now_value
    if row.measure != MTM_INR and now_value is not None:
        values["sl_side"] = side_for(float(sl_value), now_value) if sl_value is not None else None
        values["target_side"] = side_for(float(target_value), now_value) if target_value is not None else None
    done = await session.execute(update(GroupExitRecord).where(
        GroupExitRecord.id == row.id, GroupExitRecord.status == ARMED, GroupExitRecord.version == row.version).values(
        **values).execution_options(synchronize_session=False))
    if getattr(done, "rowcount", 0) != 1:
        await session.rollback()
        raise GroupExitError("Changed or fired meanwhile - reload and try again")
    await session.refresh(row)
    add_log(row, ARMED, f"Changed by you: {describe(row)}", at)
    await session.commit()
    return row


async def list_for_user(session: AsyncSession, user: User, *, include_final: bool = False) -> list[GroupExitRecord]:
    query = select(GroupExitRecord).where(GroupExitRecord.tenant_id == user.tenant_id, GroupExitRecord.user_id == user.id)
    if not include_final:
        query = query.where(GroupExitRecord.status.in_(LIVE_STATUSES))
    return list(await session.scalars(query.order_by(GroupExitRecord.id.desc()).limit(100)))


async def cancel(session: AsyncSession, user: User, row_id: int, now: datetime | None = None) -> GroupExitRecord:
    """The user removes his own armed exit at any time; one already exiting cannot be cancelled (it is closing the legs)."""
    row = await session.get(GroupExitRecord, row_id)
    if row is None or row.tenant_id != user.tenant_id or row.user_id != user.id:
        raise GroupExitError("Combined exit not found")
    if row.status == FIRING:
        raise GroupExitError("Already exiting - the legs are being closed")
    if row.status != ARMED:
        return row
    at = _now(now)
    done = await session.execute(update(GroupExitRecord).where(
        GroupExitRecord.id == row.id, GroupExitRecord.status == ARMED).values(
        status=CANCELLED, updated_at=at).execution_options(synchronize_session=False))
    if getattr(done, "rowcount", 0) != 1:
        await session.rollback()
        await session.refresh(row)
        raise GroupExitError("Already exiting - the legs are being closed")
    await session.refresh(row)
    add_log(row, CANCELLED, "Removed by you", at)
    await session.commit()
    return row


__all__ = ["ARMED", "FIRING", "DONE", "CANCELLED", "MTM_INR", "NET_PREMIUM", "SPOT", "TOUCH", "CLOSE", "ABOVE", "BELOW",
           "SL", "TARGET", "GroupExitAsk", "GroupExitError", "is_short", "leg_view", "legs_of", "trade_ids", "mtm",
           "net_premium", "side_for", "reached", "decide", "describe", "view", "ask_errors", "create", "cancel",
           "list_for_user", "by_ref", "add_log", "trail", "STUCK_ALERT_PASSES", "distance", "all_open_ids",
           "current_value", "edit", "last_traded", "mark_stale", "stale_minutes", "stale_notice_due", "stale_words",
           "exit_short_action", "stale_state", "TRAIL_NONE", "TRAIL", "LOCK", "LOCK_TRAIL", "BREAK_EVEN", "LOCKING", "TRAIL_KINDS", "trail_spec", "trailing_on",
           "favour", "stop_side", "first_stop", "stop_now", "trailed_stop", "apply_trail", "trail_words", "trail_errors",
           "trail_json_of", "trail_seen", "mark_seen", "better"]
