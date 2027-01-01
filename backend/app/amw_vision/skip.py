"""VISION LIVE addendum 5 (owner): the 08:00 FULL read is skipped while the current plan still holds - a code decision,
no AI. Pure functions only (the caller fetches the prices, the holidays, the drawing and the expiries).

ALL of these must hold for a skip (any one false -> the FULL read runs and the line names it):
1. the plan is not BROKEN (the watcher marks it: a closed 15m bar or the open beyond a drawn zone's distal line, a drawn
   line, the plan invalidation or the deciding level since the plan was made);
2. the previous close AND the GIFT implied open lie inside the plan's levels: no plan level, zone distal line or drawn line
   (at its value now) lies between the plan's reference price and either of them (GIFT not available: the close alone);
   AMW-SCN S2: and never a skip when GIFT is available but its implied open is not known ("no snapshot"), or when the GIFT
   move (its last price against its own previous close) is larger than the owner's `preopen_gap_points` (0 = provisional:
   the distance from the previous close to the nearest plan level, zone distal line or drawn line);
3. T1 (the first projection) not reached;
4. no plan's own bar window (plans[].bar_window) has passed;
5. the plan's age in sessions, today's included, <= the owner's max age;
6. today is not the first session after an expiry of a traded instrument (owner default: always a FULL read then).

Bar numbers are the read's own (bar n = row n of that timeframe's table, from 0); the read's drawing (`layer`) gives each
timeframe's bar start times, so a window's last bar is found by counting the bars of that timeframe after the read's last
bar. Nothing here decides a trade or touches an order.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any

from app.market_data.calendar import MARKET_CLOSE, MARKET_OPEN, is_trading_day

from . import watcher as W

DEFAULT_MAX_AGE = 3                 # owner: max age 3 sessions (his setting)
TF_MINUTES = {"5m": 5, "15m": 15, "1h": 60, "1d": 1440}
_TF_WORDS = {"5m": "5m", "5min": "5m", "15m": "15m", "15min": "15m", "1h": "1h", "60m": "1h", "1d": "1d", "daily": "1d"}
# "<tf> [bars] A-B" or "<tf> [bars] A": the window of the read's own bar numbers on that timeframe
_WINDOW = re.compile(r"\b(5\s?min|5m|15\s?min|15m|1h|60m|1d|daily)\s*(?:bars?|bar\s+numbers?)?\s*(\d{1,5})"
                     r"(?:\s*(?:-|–|to)\s*(\d{1,5}))?\b", re.IGNORECASE)
_OR_RANGE = re.compile(r"\bor\s+(\d{1,5})\s*(?:-|–|to)\s*(\d{1,5})\b", re.IGNORECASE)


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def window_of(text: Any) -> tuple[str, int] | None:
    """(timeframe, last bar number) of a plan's bar window text, e.g. "5m bars 300-310" -> ("5m", 310); None when the text
    names no timeframe with absolute bar numbers (e.g. "20-53 5m bars after the trigger"). Alternatives on the first named
    timeframe ("1h 315-319 or 327-335") end at the later one."""
    if isinstance(text, (list, tuple)) or not isinstance(text, str):
        return None
    found = [(_TF_WORDS.get(re.sub(r"\s", "", m.group(1)).lower()), int(m.group(3) or m.group(2)))
             for m in _WINDOW.finditer(text)]
    found = [(tf, end) for tf, end in found if tf]
    if not found:
        return None
    tf = found[0][0]                    # the first timeframe named; "A-B or C-D" on it: the window ends at the later one
    alt = [int(m.group(2)) for m in _OR_RANGE.finditer(text)]
    return tf, max([end for t, end in found if t == tf] + alt)


def bars_after(last_start: datetime, minutes: int, now: datetime, holidays: Iterable[date] = ()) -> int:
    """The bars of a `minutes` timeframe that start after `last_start` and are complete at `now` (sessions of trading days
    only; intraday buckets from the session open, the last one cut at the close; daily = one bar per session)."""
    hol = set(holidays)
    last, now = W.ist(last_start), W.ist(now)
    n, d = 0, last.date()
    while d <= now.date():
        if is_trading_day(d, hol):
            open_at = datetime.combine(d, MARKET_OPEN, tzinfo=last.tzinfo)
            close_at = datetime.combine(d, MARKET_CLOSE, tzinfo=last.tzinfo)
            if minutes >= 1440:
                n += int(d > last.date() and close_at <= now)
            else:
                start = open_at
                while start < close_at:
                    end = min(start + timedelta(minutes=minutes), close_at)
                    n += int(start > last and end <= now)
                    start = end
        d += timedelta(days=1)
    return n


def sessions_age(created_at: Any, today: date, holidays: Iterable[date] = ()) -> int:
    """The sessions a plan is used in, today's included: the trading days from the plan's day (counted only when it was
    made before the close) to today."""
    hol = set(holidays)
    made = W.ist(created_at)
    d = made.date() if made.time() < MARKET_CLOSE else made.date() + timedelta(days=1)
    n = 0
    while d <= today:
        n += int(is_trading_day(d, hol))
        d += timedelta(days=1)
    return max(n, 1)


def previous_session(today: date, holidays: Iterable[date] = ()) -> date:
    hol, d = set(holidays), today - timedelta(days=1)
    while not is_trading_day(d, hol):
        d -= timedelta(days=1)
    return d


def _items(levels: Mapping[str, Any], now: datetime, holidays: Iterable[date]) -> list[tuple[float, str]]:
    """Every plan level, zone distal line and drawn line (its value now) with its name."""
    out = [(x, f"plan level {W._num(x)}") for x in (_f(v) for v in levels.get("levels") or []) if x is not None]
    for z in levels.get("zones") or []:
        d = _f(z.get("distal"))
        if d is not None:
            out.append((d, f"{z.get('kind')} zone distal {W._num(d)}"))
    for z in levels.get("rez") or []:                    # addendum 6: the refined entry zone's distal line
        d = _f(z.get("distal"))
        if d is not None:
            out.append((d, f"REZ distal {W._num(d)}"))
    for ln in levels.get("lines") or []:
        v, slope, mins = _f(ln.get("value_last")), _f(ln.get("slope")), ln.get("tf_minutes")
        if v is None or slope is None or not isinstance(mins, int) or mins <= 0 or not ln.get("last_t"):
            continue
        x = round(v + slope * bars_after(W.ist(ln["last_t"]), mins, now, holidays), 2)
        out.append((x, f"{ln.get('kind')} line {W._num(x)}"))
    return out


def _crossed_item(fired: Sequence[Any]) -> str | None:
    """The first drawn zone / REZ distal or line the watcher saw crossed (its fired item), in words; None if none."""
    for it in fired:
        parts = str(it).split(":")
        if parts[0] == "rez" and len(parts) == 2:
            return f"REZ distal {parts[1]}"
        if parts[0] == "zone" and len(parts) == 3:
            return f"{parts[1]} zone distal {parts[2]}"
        if parts[0] == "line" and len(parts) >= 3:
            return f"{parts[2]} line"
    return None


def decide(plan: Mapping[str, Any] | None, layer: Mapping[str, Any] | None, *, now: datetime, holidays: Iterable[date],
           prev_close: float | None, implied_open: float | None, max_age: int, after_expiry: bool,
           expiry_yesterday: bool, gift_available: bool = False, gift_change: float | None = None,
           gap_points: int = 0) -> dict:
    """{"skip": bool, "failed": the first condition that does not hold (None on a skip), "age": n, "max": max_age}.
    `gift_available`: a GIFT quote was obtained; `gift_change`: GIFT last - its own previous close (None = not known);
    `gap_points`: the owner's pre-open gap (0 = the distance from the previous close to the nearest plan level)."""
    hol = list(holidays)
    out = {"skip": False, "failed": None, "age": None, "max": max_age}

    def fail(why: str) -> dict:
        return {**out, "failed": why}
    if not plan or not plan.get("id"):
        return fail("no plan yet")
    lv = plan.get("levels") or {}
    if plan.get("status") == "BROKEN":                                                                  # 1
        b = plan.get("broken") or {}
        lvl = _f(b.get("level"))
        return fail(f"plan broken ({b.get('kind') or 'level'}{f' {W._num(lvl)}' if lvl is not None else ''})")
    crossed = _crossed_item(plan.get("fired") or [])
    if crossed:                                     # a drawn zone / REZ distal or a wave line crossed (a note was sent)
        return fail(f"plan broken ({crossed})")
    ref = _f(plan.get("ref_close"))                                                                     # 2
    if ref is None:
        return fail("the plan has no reference price")
    if prev_close is None:
        return fail("previous close not known")
    items = _items(lv, now, hol)
    for name, p in (("previous close", prev_close), ("GIFT implied open", implied_open)):
        if p is None:
            continue
        lo, hi = min(ref, p), max(ref, p)
        hit = next((what for x, what in sorted(items, key=lambda it: abs(it[0] - ref)) if lo < x < hi), None)
        if hit:
            return fail(f"{name} {W._num(p)} is beyond the {hit}")
    if gift_available and implied_open is None:                                          # 2 (AMW-SCN S2 a)
        return fail("GIFT implied open not known (no snapshot)")
    if gift_change is not None:                                                          # 2 (AMW-SCN S2 b)
        owner = gap_points > 0
        near = min((abs(x - prev_close) for x, _ in items), default=None)
        limit = float(gap_points) if owner else near
        if limit is None:
            return fail(f"GIFT move {W._num(round(gift_change, 2))} points: the pre-open gap is not known (no plan level)")
        if abs(gift_change) > limit:
            what = "" if owner else " (the previous close to the nearest plan level)"
            return fail(f"GIFT move {W._num(round(gift_change, 2))} points is larger than the pre-open gap "
                        f"{W._num(round(limit, 2))}{what}")
    if "c" in (plan.get("fired") or []):                                                                # 3
        return fail("T1 reached")
    q = ((plan.get("json") or {}).get("q") or {}) if isinstance(plan.get("json"), Mapping) else {}       # 4
    tfs = (layer or {}).get("tfs") or {}
    for i, p in enumerate(q.get("plans") or []):
        if not isinstance(p, Mapping):
            continue
        w = window_of(p.get("bar_window"))
        if w is None:
            return fail(f"plan {i + 1} bar window not readable")
        tf, end = w
        bars = (tfs.get(tf) or {}).get("bars") or []
        if not bars:
            return fail(f"plan {i + 1} bar window: no {tf} bars of the read")
        now_bar = len(bars) - 1 + bars_after(W.ist(bars[-1][0]), TF_MINUTES[tf], now, hol)
        if now_bar >= end:
            return fail(f"plan {i + 1} bar window passed ({tf} bar {end})")
    age = sessions_age(plan.get("created_at") or now, W.ist(now).date(), hol)                          # 5
    out["age"] = age
    if age > max_age:
        return fail(f"plan age {age}/{max_age} sessions")
    if after_expiry and expiry_yesterday:                                                               # 6
        return fail("first session after an expiry")
    return {**out, "skip": True}


def skip_line(d: Mapping[str, Any]) -> str:
    """The one Telegram line of the 08:00 decision."""
    note = f" ({d['note']}.)" if d.get("note") else ""
    if d.get("skip"):
        return f"FULL skipped - price inside the plan (age {d.get('age')}/{d.get('max')}). Watching triggers.{note}"
    return f"FULL read runs - {d.get('failed')}.{note}"


def inputs_text(prev_close: float | None, gift: float | None, implied_open: float | None, gift_change: float | None,
                gap_points: int) -> str:
    """AMW-SCN S2: the 08:00 decision's inputs for the log line (a value not known is said, never made up)."""
    def n(x: float | None, missing: str) -> str:
        return W._num(x) if x is not None else missing
    gift_text = n(gift, "not available")
    implied_text = n(implied_open, "no snapshot" if gift is not None else "not available")
    change = f"{gift_change:+.2f}".rstrip("0").rstrip(".") if gift_change is not None else "not known"
    gap = str(gap_points) if gap_points > 0 else "0 (nearest plan level)"
    return (f"prev close {n(prev_close, 'not known')}, GIFT {gift_text}, implied open {implied_text}, "
            f"GIFT change {change}, pre-open gap {gap}")


def expiry_was(day: date, known: Sequence[Any]) -> bool:
    """`day` is one of the known expiries (ISO texts or dates)."""
    return any((k if isinstance(k, date) else date.fromisoformat(str(k)[:10])) == day for k in known if k)


__all__ = ["decide", "skip_line", "inputs_text", "window_of", "bars_after", "sessions_age", "previous_session", "expiry_was",
           "DEFAULT_MAX_AGE"]
