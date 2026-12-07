"""VISION LIVE watcher: pure code, no AI and no analysis - it only compares the live NIFTY price with the current plan's
own numbers (`levels` = atp_private.amw_vision.live.plan_levels of the plan, stored with it). Events (each once per plan):

a  the price enters a plan area (from outside it: the plan made with the price inside an area needs it to leave first)
b  a CLOSED 15m bar closes beyond the plan invalidation or the deciding level (no look-ahead: a 15m bar counts only once
   its 15 minutes are over; it is built from the session's 1-minute bars, buckets from the session open)
c  the first projection of a plan is reached
d  the session opens with a gap beyond a plan level (a level strictly between the previous close and the first open)

"Beyond" / "reached" are measured from the plan's reference price (`ref_close`, the last close the read saw): a level
below it is crossed downwards, a level above it upwards. Nothing here decides a trade or touches an order.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

from app.market_data.calendar import IST, MARKET_OPEN

BAR_MINUTES = 15
CLOSE_GRACE = timedelta(seconds=60)      # the bar's last 1-minute bar has arrived before it counts as closed


def ist(t: Any) -> datetime:
    if isinstance(t, str):
        t = datetime.fromisoformat(t)
    return t.replace(tzinfo=IST) if t.tzinfo is None else t.astimezone(IST)


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def bar_dict(b: Any) -> dict:
    """An OHLCVBar (or a dict with timestamp / t) -> {"t" (IST), "open", "high", "low", "close"}."""
    g = (lambda k: b.get(k)) if isinstance(b, Mapping) else (lambda k: getattr(b, k, None))
    return {"t": ist(g("timestamp") or g("t")), "open": float(g("open")), "high": float(g("high")), "low": float(g("low")),
            "close": float(g("close"))}


def closed_15m(bars_1m: Sequence[Mapping[str, Any]], now: datetime) -> list[dict]:
    """15m bars of the session from its 1-minute bars, only those whose 15 minutes (+ CLOSE_GRACE) are over at `now`."""
    now = ist(now)
    out: dict[datetime, dict] = {}
    for b in sorted(bars_1m, key=lambda x: x["t"]):
        t = b["t"]
        open_at = t.replace(hour=MARKET_OPEN.hour, minute=MARKET_OPEN.minute, second=0, microsecond=0)
        if t < open_at:
            continue
        start = open_at + timedelta(minutes=BAR_MINUTES * int((t - open_at).total_seconds() // (BAR_MINUTES * 60)))
        cur = out.get(start)
        if cur is None:
            out[start] = {"t": start, "open": b["open"], "high": b["high"], "low": b["low"], "close": b["close"]}
        else:
            cur["high"], cur["low"], cur["close"] = max(cur["high"], b["high"]), min(cur["low"], b["low"]), b["close"]
    return [v for k, v in sorted(out.items()) if k + timedelta(minutes=BAR_MINUTES) + CLOSE_GRACE <= now]


def _ranges(bars: Sequence[Mapping[str, Any]], ltp: float | None) -> list[tuple[float, float]]:
    r = [(float(b["low"]), float(b["high"])) for b in bars]
    if ltp is not None:
        r.append((ltp, ltp))
    return r


def entered(area: Mapping[str, Any], ref: float | None, ranges: Sequence[tuple[float, float]]) -> bool:
    lo, hi = _f(area.get("low")), _f(area.get("high"))
    if lo is None or hi is None:
        return False
    lo, hi = min(lo, hi), max(lo, hi)
    inside = ref is not None and lo <= ref <= hi
    for a, b in ranges:
        touch = b >= lo and a <= hi
        if touch and not inside:
            return True
        inside = touch
    return False


def reached(price: float, ref: float | None, ranges: Sequence[tuple[float, float]]) -> bool:
    if ref is None or price == ref:
        return False
    return any((b >= price) if price > ref else (a <= price) for a, b in ranges)


def beyond(level: float, ref: float | None, close: float) -> bool:
    if ref is None or level == ref:
        return False
    return close < level if level < ref else close > level


def gap_level(levels: Sequence[Any], prev_close: float | None, first_open: float | None) -> float | None:
    """The plan level nearest to the previous close that the open jumped over, or None."""
    if prev_close is None or first_open is None:
        return None
    lo, hi = min(prev_close, first_open), max(prev_close, first_open)
    jumped = [x for x in (_f(v) for v in levels) if x is not None and lo < x < hi]
    return min(jumped, key=lambda x: abs(x - prev_close)) if jumped else None


def _num(x: float) -> str:
    return f"{x:,.2f}".rstrip("0").rstrip(".")


def events(plan: Mapping[str, Any], *, bars_1m: Sequence[Mapping[str, Any]], ltp: float | None, now: datetime,
           prev_close: float | None = None, first_tick: bool = False) -> list[dict]:
    """The events due now on `plan`, in order d, b, a, c; each event once per plan (`plan["fired"]`). After a b / d the
    plan is broken, so a / c are not looked at. Each event: {"event", "kind", "level", "close", "text"}."""
    lv = plan.get("levels") or {}
    fired = set(plan.get("fired") or [])
    ref = _f(plan.get("ref_close"))
    created = ist(plan["created_at"]) if plan.get("created_at") else None
    since = [b for b in bars_1m if created is None or b["t"] >= created]
    out: list[dict] = []
    if "d" not in fired and first_tick and bars_1m:
        first = min(bars_1m, key=lambda b: b["t"])
        g = gap_level(lv.get("levels") or [], prev_close, first["open"])
        if g is not None:
            out.append({"event": "d", "kind": "gap", "level": g, "close": first["open"],
                        "text": f"d: the open {_num(first['open'])} gapped beyond plan level {_num(g)}"})
            return out
    if "b" not in fired:
        checks = [("invalidation", _f(lv.get("invalidation"))), ("deciding", _f(lv.get("deciding")))]
        for bar in closed_15m(since, now):
            if created is not None and bar["t"] + timedelta(minutes=BAR_MINUTES) <= created:
                continue
            hit = next(((k, x) for k, x in checks if x is not None and beyond(x, ref, bar["close"])), None)
            if hit:
                out.append({"event": "b", "kind": hit[0], "level": hit[1], "close": bar["close"],
                            "text": f"b: closed 15m bar {_num(bar['close'])} beyond the {hit[0]} {_num(hit[1])}"})
                return out
    ranges = _ranges(since, ltp)
    if "a" not in fired:
        area = next((a for a in lv.get("areas") or [] if entered(a, ref, ranges)), None)
        if area is not None:
            out.append({"event": "a", "kind": "area", "level": None, "close": ltp,
                        "text": f"a: price entered plan area {_num(float(area['low']))}-{_num(float(area['high']))}"})
    if "c" not in fired:
        proj = next((p for p in lv.get("projections") or [] if _f(p.get("price")) is not None
                     and reached(float(p["price"]), ref, ranges)), None)
        if proj is not None:
            out.append({"event": "c", "kind": "projection", "level": float(proj["price"]), "close": ltp,
                        "text": f"c: first projection {_num(float(proj['price']))} reached"})
    return out


__all__ = ["closed_15m", "entered", "reached", "beyond", "gap_level", "events", "bar_dict", "ist"]
