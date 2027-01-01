"""VISION LIVE watcher: pure code, no AI and no analysis - it only compares the live NIFTY price with the current plan's
own numbers (`levels` = atp_private.amw_vision.live.plan_levels of the plan, stored with it). Events (each once per plan):

a  the price enters a plan area (from outside it: the plan made with the price inside an area needs it to leave first);
   addendum 6: when the read drew a refined entry zone (REZ), the price touching a REZ proximal line instead
b  a CLOSED 15m bar closes beyond the plan invalidation (the plan void, daily degree; addendum 7: the deciding level and
   a plan's own invalidation are 15m-degree items "v": suspected / confirmed like a zone, then a LOCAL read) (no look-ahead: a 15m bar counts only once
   its 15 minutes are over; it is built from the session's 1-minute bars, buckets from the session open)
c  the first projection of a plan is reached
d  the session opens with a gap beyond a plan level (a level strictly between the previous close and the first open)
z  (addendum 3) a CLOSED 15m bar closes beyond the DISTAL line of a drawn demand / supply zone
l  (addendum 3) a CLOSED 15m bar closes beyond a drawn wave line (its value at that bar: the line's value at the read's last
   bar + its slope per bar x the bars of its own timeframe since then)
z  (addendum 6) also: a CLOSED 5m bar closes beyond the DISTAL line of a refined entry zone (kind "REZ zone")
Owner (confirmed breaks, supersedes VL-Q21): a z / l event is only SUSPECTED; `confirm` judges it on the next closed bars of
its own timeframe: all of `confirm_bars` beyond -> CONFIRMED, a close back inside first -> a FALSE break (the item stays valid
and is looked at again only on later bars). A gap beyond a plan level is a d event (the plan invalidation / deciding level:
kind "invalidation" / "deciding"); a gap beyond a drawn zone / REZ / line is judged by the first bar's close (a z / l).

AMW-SCN S3 (a plan with a scenario set, levels["scenarios"]): `scenario_switches` - the active scenario is BROKEN when a
CLOSED bar of its activation timeframe (default 15m) closes beyond its SL against its side, or the session open is beyond
it; the next scenario whose own activation is met (open_* by the session open, close_* by a closed bar) becomes active.

"Beyond" / "reached" are measured from the plan's reference price (`ref_close`, the last close the read saw): a level
below it is crossed downwards, a level above it upwards. Nothing here decides a trade or touches an order.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

from app.market_data.calendar import IST, MARKET_OPEN

BAR_MINUTES = 15
REZ_MINUTES = 5                          # addendum 6: a REZ is broken by a closed 5m bar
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
    return closed_bars(bars_1m, now, BAR_MINUTES)


def closed_bars(bars_1m: Sequence[Mapping[str, Any]], now: datetime, minutes: int) -> list[dict]:
    """`minutes` bars of the session from its 1-minute bars (buckets from the session open), only the closed ones."""
    now = ist(now)
    out: dict[datetime, dict] = {}
    for b in sorted(bars_1m, key=lambda x: x["t"]):
        t = b["t"]
        open_at = t.replace(hour=MARKET_OPEN.hour, minute=MARKET_OPEN.minute, second=0, microsecond=0)
        if t < open_at:
            continue
        start = open_at + timedelta(minutes=minutes * int((t - open_at).total_seconds() // (minutes * 60)))
        cur = out.get(start)
        if cur is None:
            out[start] = {"t": start, "open": b["open"], "high": b["high"], "low": b["low"], "close": b["close"]}
        else:
            cur["high"], cur["low"], cur["close"] = max(cur["high"], b["high"]), min(cur["low"], b["low"]), b["close"]
    return [v for k, v in sorted(out.items()) if k + timedelta(minutes=minutes) + CLOSE_GRACE <= now]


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


def _bucket(t: datetime, minutes: int) -> tuple:
    """The bar of a `minutes` timeframe that `t` falls in (intraday: from the session open; daily and longer: the date)."""
    t = ist(t)
    if minutes >= 1440:
        return (t.date(),)
    open_at = t.replace(hour=MARKET_OPEN.hour, minute=MARKET_OPEN.minute, second=0, microsecond=0)
    return (t.date(), int((t - open_at).total_seconds() // (minutes * 60)))


def line_at(line: Mapping[str, Any], bars_1m: Sequence[Mapping[str, Any]], until: datetime) -> float | None:
    """A drawn line's value at the bar of its timeframe that holds `until`: value at the read's last bar + slope x the
    new bars of its timeframe (counted from the session's 1-minute bars after that last bar)."""
    v, slope, mins = _f(line.get("value_last")), _f(line.get("slope")), line.get("tf_minutes")
    if v is None or slope is None or not isinstance(mins, int) or mins <= 0 or not line.get("last_t"):
        return None
    last = _bucket(ist(line["last_t"]), mins)
    n = len({k for k in (_bucket(b["t"], mins) for b in bars_1m if b["t"] <= ist(until)) if k > last})
    return v + slope * n


def break_items(levels: Mapping[str, Any], bars_1m: Sequence[Mapping[str, Any]], until: datetime) -> list[dict]:
    """The drawn zones' distal lines and the drawn lines at `until`: [{"item", "event", "kind", "what", "level", "side_of"}];
    `side_of` = the price that tells which side of the read's close the item was on (distal / the line at the read)."""
    out = []
    for z in levels.get("zones") or []:
        d = _f(z.get("distal"))
        if d is not None:
            out.append({"item": f"zone:{z.get('kind')}:{d:g}", "event": "z", "kind": f"{z.get('kind')} zone",
                        "what": f"{z.get('kind')} zone distal {_num(d)} ({z.get('tf')})", "level": d, "side_of": d})
    for name, x in [("deciding", levels.get("deciding")),
                    *(("plan invalidation", p.get("price")) for p in levels.get("plan_inval") or [] if isinstance(p, Mapping))]:
        v = _f(x)                                          # addendum 7: the 15m-degree levels - suspected, confirmed, LOCAL
        if v is not None and v != _f(levels.get("invalidation")):
            out.append({"item": f"level:{name}:{v:g}", "event": "v", "kind": name, "what": f"{name} {_num(v)}",
                        "level": v, "side_of": v})
    for z in levels.get("rez") or []:                     # addendum 6: checked on closed 5m bars (events)
        d = _f(z.get("distal"))
        if d is not None:
            out.append({"item": f"rez:{d:g}", "event": "z", "kind": "REZ zone", "rez": True,
                        "what": f"REZ distal {_num(d)} ({z.get('tf')})", "level": d, "side_of": d})
    for ln in levels.get("lines") or []:
        if not watched_line(ln):
            continue
        v = line_at(ln, bars_1m, until)
        if v is not None:
            fam = str(ln.get("family") or "elliott").lower()
            what = f"{fam} {_num(v)} ({ln.get('tf')})" if fam in SR_FAMILIES else \
                f"{CLASSIC_WORDS.get(fam, str(ln.get('kind')) + ' line')} {_num(v)} ({ln.get('tf')})"
            out.append({"item": f"line:{ln.get('tf')}:{ln.get('kind')}:{ln.get('value_last')}", "event": "l",
                        "kind": "line", "what": what, "level": round(v, 2), "side_of": _f(ln.get("value_last"))})
    return out


CLASSIC_FAMILIES = ("trendline", "channel_upper", "channel_lower")      # prompt v2.9 (8f, owner 11 Dec)
SR_FAMILIES = ("support", "resistance")
CLASSIC_WORDS = {"trendline": "trend line", "channel_upper": "channel upper line", "channel_lower": "channel lower line"}
TOUCH_FAMILIES = {"buy": ("channel_lower", "support"), "sell": ("channel_upper", "resistance")}


def watched_line(ln: Mapping[str, Any]) -> bool:
    """Owner 11 Dec (v2.9): a break is watched for an Elliott wave line (as before), a VALID classic trend / channel line
    (book: 3+ touches; a tentative one is drawn, not watched) and every horizontal S/R level the read drew."""
    fam = str(ln.get("family") or "elliott").lower()
    if fam in CLASSIC_FAMILIES:
        return ln.get("valid") is True
    return True


def touch_zones(lv: Mapping[str, Any], bars_1m: Sequence[Mapping[str, Any]], until: datetime) -> list[tuple]:
    """Owner 11 Dec (v2.9): a channel line / S/R level on the plan's side (buy plan: lower channel line, support; sell plan:
    upper channel line, resistance) whose value at `until` lies inside that plan's area - [(side, value, value, word)], the
    5m pattern watch treats it like a REZ touch."""
    out = []
    for a in lv.get("areas") or []:
        lo, hi, side = _f(a.get("low")), _f(a.get("high")), str(a.get("side") or "").lower()
        key = "buy" if side.startswith(("buy", "long", "demand", "bull")) else \
            "sell" if side.startswith(("sell", "short", "supply", "bear")) else None
        if lo is None or hi is None or key is None:
            continue
        for ln in lv.get("lines") or []:
            fam = str(ln.get("family") or "").lower()
            if fam not in TOUCH_FAMILIES[key]:
                continue
            v = line_at(ln, bars_1m, until)
            if v is not None and min(lo, hi) <= v <= max(lo, hi):
                word = {"channel_lower": "Channel low", "channel_upper": "Channel high", "support": "S",
                        "resistance": "R"}[fam]
                out.append((str(a.get("side") or ""), round(v, 2), round(v, 2), word))
    return out


def _num(x: float) -> str:
    return f"{x:,.2f}".rstrip("0").rstrip(".")


def _break_15m(lv: Mapping[str, Any], since: list, now: datetime, created: datetime | None, ref: float | None,
               fired: set, judged: Mapping[str, datetime] | None = None) -> tuple[datetime, dict] | None:
    """(bar end, event) of the first closed 15m bar beyond the invalidation / deciding level (b) or a drawn zone's
    distal line / a drawn line (z / l); the REZ is left to _break_rez."""
    checks = [("invalidation", _f(lv.get("invalidation")))]      # addendum 7: the plan void (daily degree) only
    for bar in closed_15m(since, now):
        end = bar["t"] + timedelta(minutes=BAR_MINUTES)
        if created is not None and end <= created:
            continue
        hit = next(((k, x) for k, x in checks if x is not None and beyond(x, ref, bar["close"])), None)
        if hit:
            return end, {"event": "b", "kind": hit[0], "level": hit[1], "close": bar["close"],
                         "item": f"level:{hit[0]}:{hit[1]:g}", "what": f"{hit[0]} {_num(hit[1])}",
                         "text": f"b: closed 15m bar {_num(bar['close'])} beyond the {hit[0]} {_num(hit[1])}"}
        for x in break_items(lv, [b for b in since if b["t"] < end], end - timedelta(minutes=1)):
            if x.get("rez") or end <= (judged or {}).get(x["item"], end - timedelta(minutes=1)):
                continue
            ev = _crossed(x, bar["close"], ref, fired, BAR_MINUTES, end)
            if ev is not None:
                return end, ev
    return None


def _break_rez(lv: Mapping[str, Any], since: list, now: datetime, created: datetime | None, ref: float | None,
               fired: set, judged: Mapping[str, datetime] | None = None) -> tuple[datetime, dict] | None:
    """Addendum 6: (bar end, event) of the first closed 5m bar beyond a REZ distal line."""
    items = [x for x in break_items({"rez": lv.get("rez") or []}, [], now) if x.get("rez")]
    if not items:
        return None
    for bar in closed_bars(since, now, REZ_MINUTES):
        end = bar["t"] + timedelta(minutes=REZ_MINUTES)
        if created is not None and end <= created:
            continue
        for x in items:
            if end <= (judged or {}).get(x["item"], end - timedelta(minutes=1)):
                continue
            ev = _crossed(x, bar["close"], ref, fired, REZ_MINUTES, end)
            if ev is not None:
                return end, ev
    return None


def _beyond_item(x: Mapping[str, Any], close: float, ref: float | None) -> bool | None:
    """True when `close` is beyond the item (on the far side from the read's close), None when the side is not known."""
    at_ref = x["side_of"]
    if at_ref is None or ref is None or at_ref == ref:
        return None
    return close < x["level"] if at_ref < ref else close > x["level"]


def _crossed(x: Mapping[str, Any], close: float, ref: float | None, fired: set, minutes: int,
             end: datetime | None = None) -> dict | None:
    if x["item"] in fired or not _beyond_item(x, close, ref):
        return None
    return {"event": x["event"], "kind": x["kind"], "level": x["level"], "close": close, "item": x["item"],
            "what": x["what"], "minutes": minutes, "bar_end": end.isoformat() if end else None,
            "text": f"{x['event']}: closed {minutes}m bar {_num(close)} beyond the {x['what']}"}


def confirm(plan: Mapping[str, Any], *, bars_1m: Sequence[Mapping[str, Any]], now: datetime, confirm_bars: int) -> list[dict]:
    """Owner (confirmed breaks): each SUSPECTED item of `plan["pending"]` ({item: {"minutes", "bar_end", ...}}) judged on
    the closed bars of its own timeframe after its suspected bar: a close back inside -> "false"; `confirm_bars` closes
    beyond in a row -> "confirmed"; else nothing yet. [{"item", "outcome", "what", "level", "close", "bar_end"}]."""
    lv, ref = plan.get("levels") or {}, _f(plan.get("ref_close"))
    out = []
    for item, p in (plan.get("pending") or {}).items():
        minutes, after = int(p.get("minutes") or BAR_MINUTES), ist(p["bar_end"]) if p.get("bar_end") else None
        n = 0
        for bar in closed_bars(bars_1m, now, minutes):
            end = bar["t"] + timedelta(minutes=minutes)
            if after is not None and end <= after:
                continue
            x = next((y for y in break_items(lv, [b for b in bars_1m if b["t"] < end], end - timedelta(minutes=1))
                      if y["item"] == item), None)
            beyond_now = _beyond_item(x, bar["close"], ref) if x is not None else None
            if beyond_now is None:
                break
            res = {"item": item, "what": x["what"], "level": x["level"], "close": bar["close"], "bar_end": end.isoformat()}
            if not beyond_now:
                out.append({**res, "outcome": "false"})
                break
            n += 1
            if n >= max(1, int(confirm_bars)):
                out.append({**res, "outcome": "confirmed"})
                break
    return out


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
    skip = fired | set(plan.get("pending") or {})          # a suspected item waits for `confirm`
    judged = {k: ist(v) for k, v in (plan.get("judged") or {}).items() if v}
    if "d" not in fired and first_tick and bars_1m:
        first = min(bars_1m, key=lambda b: b["t"])
        local = {x["level"] for x in break_items(lv, [], first["t"]) if x["event"] == "v"}   # judged by the first close
        g = gap_level([x for x in lv.get("levels") or [] if _f(x) not in local], prev_close, first["open"])
        if g is not None:
            kind = next((k for k in ("invalidation", "deciding") if _f(lv.get(k)) == g), "gap")
            what = f"{kind} {_num(g)}" if kind != "gap" else f"plan level {_num(g)}"
            out.append({"event": "d", "kind": kind, "level": g, "close": first["open"], "item": f"gap:{g:g}",
                        "what": what, "text": f"d: the open {_num(first['open'])} gapped beyond {what}"})
            return out
    if "b" not in fired:
        hit15 = _break_15m(lv, since, now, created, ref, skip, judged)
        hit5 = _break_rez(lv, since, now, created, ref, skip, judged)
        hits = [h for h in (hit15, hit5) if h is not None]
        if hits:                                   # the earlier bar end first; at the same end the 15m check (b) first
            out.append(min(hits, key=lambda h: h[0])[1])
            return out
    ranges = _ranges(since, ltp)
    if "a" not in fired:
        rez = [z for z in lv.get("rez") or [] if _f(z.get("proximal")) is not None and _f(z.get("distal")) is not None]
        if rez:                                    # addendum 6: the REZ proximal line, not the whole plan area
            z = next((z for z in rez if entered({"low": z["proximal"], "high": z["distal"]}, ref, ranges)), None)
            if z is not None:
                p, d = float(z["proximal"]), float(z["distal"])
                out.append({"event": "a", "kind": "rez", "level": p, "close": ltp,
                            "text": f"a: price touched the REZ proximal {_num(p)} (REZ {_num(p)}-{_num(d)}, {z.get('tf')})"})
        else:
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
    t = trigger_event(lv.get("trigger"), since, now, created, fired)
    if t is not None:
        out.append(t)
    return out


def trigger_event(trig: Any, since: Sequence[Mapping[str, Any]], now: datetime, created: datetime | None,
                  fired: set) -> dict | None:
    """Owner 10 Dec ("Ho"): the read's own trigger (decision.trigger_level {price, close: above | below}) - the first closed
    5m bar since it was set that closed beyond it starts a CHECK read (event "t", once per trigger price: "trig:<price>")."""
    if not isinstance(trig, Mapping):
        return None
    price, side = _f(trig.get("price")), trig.get("close")
    if price is None or side not in ("above", "below") or f"trig:{price:g}" in fired:
        return None
    start = ist(trig["set_at"]) if trig.get("set_at") else created
    for bar in closed_bars(since, now, REZ_MINUTES):
        end = bar["t"] + timedelta(minutes=REZ_MINUTES)
        if start is not None and end <= start:
            continue
        if bar["close"] > price if side == "above" else bar["close"] < price:
            return {"event": "t", "kind": "trigger", "level": price, "close": bar["close"], "item": f"trig:{price:g}",
                    "text": f"t: closed 5m bar {_num(bar['close'])} {side} the trigger {_num(price)}"}
    return None


# ------------------------------------------------------------------ AMW-SCN S3: the scenario set (code, no AI)
SCENARIO_TF = "15m"                                   # contract 3: the default activation / break timeframe
SCENARIO_TF_MINUTES = {"5m": 5, "15m": 15, "1h": 60}  # 1d: the watcher runs in the session; a daily close is not seen here
OPEN_WHEN = ("open_below", "open_above")
CLOSE_WHEN = ("close_below", "close_above")


def scenarios_of(levels: Mapping[str, Any] | None) -> list[dict]:
    """The plan's scenario set (plan_levels "scenarios", order A, B, C); [] = no scenario set (the plan as before)."""
    got = (levels or {}).get("scenarios") if isinstance(levels, Mapping) else None
    return [dict(x) for x in got if isinstance(x, Mapping) and x.get("id")][:3] if isinstance(got, list) else []


def scenario_side(sc: Mapping[str, Any]) -> str | None:
    """"buy" / "sell": the scenario's side; without one, the side of its SL against its area (SL below = buy)."""
    side = str(sc.get("side") or "").strip().lower()
    if side in ("buy", "sell"):
        return side
    sl, lo, hi = _f(sc.get("sl")), _f(sc.get("low")), _f(sc.get("high"))
    if sl is None or lo is None or hi is None:
        return None
    return "buy" if sl < min(lo, hi) else "sell" if sl > max(lo, hi) else None


def _activation(sc: Mapping[str, Any]) -> Mapping[str, Any]:
    a = sc.get("activation")
    return a if isinstance(a, Mapping) else {}


def scenario_tf(sc: Mapping[str, Any]) -> str:
    tf = str(_activation(sc).get("tf") or "")
    return tf if tf in SCENARIO_TF_MINUTES or tf == "1d" else SCENARIO_TF


def active_of(levels: Mapping[str, Any] | None, plan: Mapping[str, Any] | None) -> str | None:
    """The scenario live now: the plan row's own `active` once set (None = no active plan), else the read's levels["active"]."""
    if isinstance(plan, Mapping) and "active" in plan:
        return plan.get("active")
    return (levels or {}).get("active") if isinstance(levels, Mapping) else None


def broken_ids(plan: Mapping[str, Any] | None) -> list[str]:
    return [str(b.get("id")) for b in (plan or {}).get("scenarios_broken") or [] if isinstance(b, Mapping) and b.get("id")]


def _against(side: str | None, sl: float | None, price: float) -> bool:
    """The price is beyond the SL against the side (buy: below it; sell: above it)."""
    if sl is None or side not in ("buy", "sell"):
        return False
    return price < sl if side == "buy" else price > sl


def _activated(sc: Mapping[str, Any], bar: Mapping[str, Any] | None, tf: str | None, session_open: float | None) -> float | None:
    """The price that meets the scenario's own activation (open_* by the session open, close_* by a closed bar of its tf),
    or None. "now" and a missing activation never activate a later scenario."""
    a = _activation(sc)
    when, price = str(a.get("when") or ""), _f(a.get("price"))
    if sc.get("none") or price is None:
        return None
    if when in OPEN_WHEN and session_open is not None:
        return session_open if (session_open < price if when == "open_below" else session_open > price) else None
    if when in CLOSE_WHEN and bar is not None and tf == scenario_tf(sc):
        c = float(bar["close"])
        return c if (c < price if when == "close_below" else c > price) else None
    return None


def scenarios_left(levels: Mapping[str, Any] | None, plan: Mapping[str, Any] | None) -> list[str]:
    """The scenarios that can still become active: not broken, not active, not "none", with a watchable activation."""
    gone, act = set(broken_ids(plan)), active_of(levels, plan)
    out = []
    for sc in scenarios_of(levels):
        a = _activation(sc)
        if sc["id"] in gone or sc["id"] == act or sc.get("none") or _f(a.get("price")) is None \
                or a.get("when") not in (*OPEN_WHEN, *CLOSE_WHEN):
            continue
        out.append(str(sc["id"]))
    return out


def scenario_switch(levels: Mapping[str, Any], plan: Mapping[str, Any], bar: Mapping[str, Any] | None, tf: str | None,
                    session_open: float | None = None) -> dict | None:
    """AMW-SCN S3 (contract 3), one step on one CLOSED bar of `tf` (or the session open alone: bar None): the active
    scenario is BROKEN when the session open or the bar's close is beyond its SL against its side; the next scenario in
    order whose own activation the same bar / open meets becomes active (else None). With no active scenario, a remaining
    scenario whose activation is met becomes active ("broken": None). {"broken", "price", "why", "active", "tf"} or None."""
    scs = scenarios_of(levels)
    if not scs:
        return None
    gone = set(broken_ids(plan))
    act = active_of(levels, plan)
    cur = next((x for x in scs if x["id"] == act and x["id"] not in gone), None)

    def pick(skip: set) -> tuple[str | None, float | None]:
        for x in scs:
            if x["id"] in skip or x.get("none"):
                continue
            p = _activated(x, bar, tf, session_open)
            if p is not None:
                return str(x["id"]), p
        return None, None
    if cur is not None:
        sl, side = _f(cur.get("sl")), scenario_side(cur)
        if session_open is not None and _against(side, sl, session_open):
            price, why = session_open, f"the open {_num(session_open)} beyond the SL {_num(sl or 0.0)}"
        elif bar is not None and tf == scenario_tf(cur) and _against(side, sl, float(bar["close"])):
            price, why = float(bar["close"]), f"closed {tf} bar {_num(float(bar['close']))} beyond the SL {_num(sl or 0.0)}"
        else:
            return None
        nxt, _ = pick(gone | {cur["id"]})
        return {"broken": str(cur["id"]), "price": price, "why": why, "active": nxt, "tf": tf}
    nxt, p = pick(gone | ({act} if act else set()))
    if nxt is None or p is None:
        return None
    src = f"the open {_num(p)}" if bar is None else f"closed {tf} bar {_num(p)}"
    return {"broken": None, "price": p, "why": f"{src} met scenario {nxt}'s activation", "active": nxt, "tf": tf}


def scenario_switches(plan: Mapping[str, Any], *, bars_1m: Sequence[Mapping[str, Any]], now: datetime,
                      session_open: float | None = None) -> list[dict]:
    """Every scenario switch due now on `plan`, in bar order (each applied before the next bar is looked at): the session
    open first (only when given: the open came after the plan), then each CLOSED bar of the scenarios' timeframes that ended
    after the plan was made and after its last switch (`plan["scenario_at"]`). No look-ahead. Each switch + "at" (ISO)."""
    lv = plan.get("levels") or {}
    scs = scenarios_of(lv)
    if not scs:
        return []
    created = ist(plan["created_at"]) if plan.get("created_at") else None
    since = ist(plan["scenario_at"]) if plan.get("scenario_at") else None
    state: dict = {"active": active_of(lv, plan), "scenarios_broken": [{"id": i} for i in broken_ids(plan)]}
    out: list[dict] = []

    def step(bar: Mapping[str, Any] | None, tf: str | None, so: float | None, at: datetime) -> None:
        for _ in range(len(scs) + 1):            # the same bar may break the scenario it just made active
            r = scenario_switch(lv, state, bar, tf, so)
            if r is None:
                return
            out.append({**r, "at": at.isoformat()})
            if r["broken"]:
                state["scenarios_broken"].append({"id": r["broken"]})
            state["active"] = r["active"]
            if r["active"] is None:
                return
    rows = sorted(bars_1m, key=lambda b: b["t"])
    if session_open is not None and rows and (since is None or since < rows[0]["t"]):
        step(None, None, session_open, rows[0]["t"])
    tfs = sorted({scenario_tf(x) for x in scs if scenario_tf(x) in SCENARIO_TF_MINUTES}, key=lambda t: SCENARIO_TF_MINUTES[t])
    due = []
    for tf in tfs:
        m = SCENARIO_TF_MINUTES[tf]
        for b in closed_bars(rows, now, m):
            end = b["t"] + timedelta(minutes=m)
            if (created is not None and end <= created) or (since is not None and end <= since):
                continue
            due.append((end, m, tf, b))
    for end, _m, tf, b in sorted(due, key=lambda x: (x[0], x[1])):
        step(b, tf, None, end)
    return out


__all__ = ["touch_zones", "watched_line", "closed_15m", "closed_bars", "confirm", "pattern_events", "entered", "reached", "beyond", "gap_level", "events", "trigger_event", "bar_dict", "ist", "break_items", "line_at",
           "scenario_switch", "scenario_switches", "scenarios_of", "scenarios_left", "scenario_side", "active_of", "broken_ids"]


def pattern_events(plan: Mapping[str, Any], *, bars_1m: Sequence[Mapping[str, Any]], now: datetime, thresholds: Any = None,
                   minutes: int = REZ_MINUTES) -> list[dict]:
    """Addendum 7, the entry watch: the plan-side candle patterns (app/amw_vision/patterns.py) completed by a CLOSED 5m bar
    after the plan was made, with a bar reaching a REZ (or a plan area when the read drew no REZ). One event per bar
    (fired item "pat:<bar start>"): {"event": "p", "item", "pattern", "bar", "zone", "side", "close", "text"}."""
    from app.amw_vision import patterns as PT
    lv, fired = plan.get("levels") or {}, set(plan.get("fired") or [])
    created = ist(plan["created_at"]) if plan.get("created_at") else None
    rez = [(str(z.get("side") or ""), _f(z.get("proximal")), _f(z.get("distal")), "REZ") for z in lv.get("rez") or []]
    zones = [z for z in rez if z[1] is not None and z[2] is not None] or \
        [(str(a.get("side") or ""), _f(a.get("low")), _f(a.get("high")), "plan area") for a in lv.get("areas") or []
         if _f(a.get("low")) is not None and _f(a.get("high")) is not None]
    bars = closed_bars(bars_1m, now, minutes)
    out = []
    for i, b in enumerate(bars):
        end = b["t"] + timedelta(minutes=minutes)
        item = f"pat:{b['t'].isoformat()}"
        if (created is not None and end <= created) or item in fired:
            continue
        here = zones + touch_zones(lv, [x for x in bars_1m if x["t"] < end], end - timedelta(minutes=1))   # owner 11 Dec
        for side, p, d, word in here:
            hits = [h for h in PT.found(bars, i, side, thresholds) if PT.touches(bars, h["bars"], p, d)]
            if hits:
                h = hits[0]
                zone = f"{word} {_num(p)}" if p == d else f"{word} {_num(p)}-{_num(d)}"
                out.append({"event": "p", "item": item, "pattern": h["pattern"], "bar": b["t"].isoformat(), "zone": zone,
                            "side": side, "close": b["close"], "kind": "pattern",
                            "text": f"{h['pattern']} on the 5m bar {b['t'].strftime('%H:%M')} (close {_num(b['close'])}) "
                                    f"inside {zone}"})
                break
    return out
