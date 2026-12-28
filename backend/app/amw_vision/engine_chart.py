"""AMW-FALLBACK charts (owner 15 Dec: "Is this the AMW A1 engine? Can even you make out what is drawn on the chart?"): what
the engine read of record shows on its Telegram charts and on the plan layer - only what a trader needs to read it, per
timeframe, readable on a phone. Presentation only: the engine, its reading and its areas are never changed, merged or
re-judged here.

Drawn (one source for the Telegram PNG and the plan layer, so the two agree):
- the reading of record's own count: its labels at their swings (`reading.labels`; one count - never the engine's
  alternate, conditional, setup or debug guides) and its wave lines (the count's own swings joined in order);
- the LIVE areas only, each as the engine drew it (never merged): a demand / supply box whose engine state is an active one
  (LIVE_STATES: the plugin's fresh / tested / spring-back-inside zones, `market.zone_lifecycle` active = no violation).
  Never drawn: a dead or broken area (the engine's grey "light" style: "dead", "broken, awaiting return") and a swap level
  (the engine's own words: "used only as an opposing level for clearance and targets, never as a setup zone"). An area is
  drawn when its range lies on the chart's price span (the shown bars and the two levels), and the live buyer area nearest
  below and the live seller area nearest above the last close are always drawn (the note names them);
- the invalidation and deciding level lines of the reading, each with a short plain label.
Not drawn: market-structure marks (BOS / CHoCH / MSS / sweep / swing tags), Fibonacci and channel guides, setup guides
(ARMED / trigger), the alternate count, wave boxes and their ratio text.

The PNG: labels never overprint each other or the candles - a label that has no free spot is moved, else left out; the
level and area labels sit in a gutter right of the candles. A timeframe with nothing to draw says so in one plain line.

AMW-PARITY (owner decisions PAR-D1 / D4 / D5): a frame read with the engine setting {"drawables": "plan"} (`plan` True)
is drawn from the engine's plan drawables only - its count labels (wave "label" items), its plan area per timeframe (a
zone box, shown with the item's own label, e.g. "Demand area" or "REZ") and its two levels (wave "level" items "Invalid" /
"Decides"); the engine already left out structure tags, dead / swap zones, guides and levels outside the plan's relevance.
A point before the first shown bar is clipped to that bar (an area or a level never vanishes because it starts earlier).

AMW-TG (owner decisions MAP-Q10 / MAP-Q11): a count label is drawn only on a shown candle that holds its price (that
candle's high or low); one no candle holds is left out, never moved to a price where no candle is. The AMW-MAP layers of
the reading are drawn with the Terminal's meaning: support / resistance levels as horizontal lines (only those within the
shown bars' low / high span - a far level never stretches the chart) with a gutter tag; the valid trend lines as straight
lines through their two points, extended to the last bar (as the Terminal extends them to the right edge), clipped to the
shown bars and the chart's price span; the inner (sub-wave) labels smaller and lighter, the provisional ("?") labels
lighter. The count's own labels are placed first, then the inner, then the provisional ones (the Terminal's drop order),
each by the same no-overlap rule - a label with no free spot is left out.

TG-READ (owner): the Daily frame's UNFILLED price gaps (`price_gaps`: the zones detector's gap between two consecutive
bars, at least the zones setting `gap_min_pct`, on the closed bars up to the read's as_of) are drawn as a neutral "Gap"
band from the gap's bar to the right edge, its unfilled remainder only (later bars that traded into it shrink it; one
traded through is gone). The gutter labels are placed in price order (top line first) and a crowded label is only
pushed down, away from the one above it, so the labels read in the same order as their lines.
"""
from __future__ import annotations

import io
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

ZONES = {"zone_demand": "buyer", "zone_supply": "seller"}
LIVE_STATES = ("fresh", "tested", "spring")       # the engine's own active zone states (auto_chart.STATE_TEXT)
DEAD_STYLE = "light"                              # the engine's grey "no longer live" style (dead / broken)
LEVEL_WORDS = {"invalidation": "Invalidation", "deciding": "Deciding level"}
PLAN_LEVELS = {"invalid": "invalidation", "decides": "deciding"}     # the engine's plan level labels (PAR-D1)
SIDE_WORDS = {"buyer": "Buyer area", "seller": "Seller area"}
GAP_WORDS = "Gap"
GAP_TIMEFRAME = "1d"                              # TG-READ: gaps are marked on the Daily frame only
NOTHING = "the engine has no drawing on this timeframe"
# display geometry only (pixels); never a trading value
PNG_W, PNG_H, HEAD_H, AXIS_H, GUTTER_W = 1080, 1350, 110, 52, 290   # portrait: fills a phone screen
TITLE_PX, LINE_PX, LABEL_PX, SMALL_PX = 34, 28, 30, 26
PAD, LEVEL_WIDTH, WAVE_WIDTH = 6, 3, 3
INNER_PX, SR_WIDTH, TREND_WIDTH = 22, 2, 2
SR_WORDS = {"support": "Support", "resistance": "Resistance"}
LOW_LINES = ("up", "channel_lower")               # the Terminal's support-coloured trend lines; the others: resistance
LABEL_STROKE = 1                                  # ENG-COUNT R5: the wave labels' bold weight (pixels of outline)
KIND_ORDER = (None, "inner", "provisional")       # label placement order: the count first (the Terminal's DROP_ORDER)
_IST = timezone(timedelta(hours=5, minutes=30))


def _f(x: Any) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else None


def _when(x: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(x).replace("Z", "+00:00"))
    except ValueError:
        return None


def bar_index(bars: Sequence[Any], at: datetime) -> int | None:
    """The bar a point belongs to: the bar closing at `at`, else the bar holding it."""
    for i, b in enumerate(bars):
        if b.end == at:
            return i
    for i, b in enumerate(bars):
        if b.start <= at < b.end:
            return i
    return None


def clip_index(bars: Sequence[Any], at: datetime | None) -> int | None:
    """The bar a start point is drawn from: its own bar; a point before the first shown bar -> that first bar, one after
    the last shown bar -> the last bar (clipped, never dropped); None only when there are no bars or no time."""
    if not bars or at is None:
        return None
    got = bar_index(bars, at)
    if got is not None:
        return got
    if at < bars[0].end:
        return 0
    if at >= bars[-1].end:
        return len(bars) - 1
    return next((i for i, b in enumerate(bars) if at < b.end), len(bars) - 1)   # in a gap between two bars: the next one


# ------------------------------------------------------------------ what is drawn (pure)
def live_area(d: Mapping[str, Any]) -> dict | None:
    """A drawable that is one LIVE area as the engine drew it ({side, low, high, at}); None for anything else (a dead or
    broken area, a swap level, a spring mark, any non-area drawable)."""
    side = ZONES.get(str(d.get("concept") or ""))
    if side is None or d.get("kind") != "box" or d.get("style") == DEAD_STYLE:
        return None
    words = str(d.get("label") or "").lower().split()
    if len(words) < 2 or words[0] not in ("demand", "supply") or words[1] not in LIVE_STATES:
        return None
    prices = [p for p in (_f((x or {}).get("price")) for x in d.get("points") or []) if p is not None]
    if len(prices) < 2 or max(prices) <= min(prices):
        return None
    return {"side": side, "low": min(prices), "high": max(prices), "at": _when((d.get("points") or [{}])[0].get("at")),
            "label": None}


def plan_area(d: Mapping[str, Any]) -> dict | None:
    """A plan drawable that is the engine's plan area of its timeframe ({side, low, high, at, label}: a zone box that is
    not grey); None for anything else. The label is the item's own (e.g. "Demand area", "REZ")."""
    side = ZONES.get(str(d.get("concept") or ""))
    if side is None or d.get("kind") != "box" or d.get("style") == DEAD_STYLE:
        return None
    prices = [p for p in (_f((x or {}).get("price")) for x in d.get("points") or []) if p is not None]
    if len(prices) < 2 or max(prices) <= min(prices):
        return None
    label = str(d.get("label") or "").strip()
    return {"side": side, "low": min(prices), "high": max(prices), "at": _when((d.get("points") or [{}])[0].get("at")),
            "label": label or None}


def plan_areas(drawables: Sequence[Mapping[str, Any]]) -> list[dict]:
    return [a for a in (plan_area(d) for d in drawables or []) if a is not None]


def plan_levels(drawables: Sequence[Mapping[str, Any]]) -> list[dict]:
    """The plan's level items ("Invalid" / "Decides" wave levels) as {kind, price, at}: one each, in that order."""
    got: dict[str, dict] = {}
    for d in drawables or []:
        kind = PLAN_LEVELS.get(str(d.get("label") or "").strip().lower())
        pts = d.get("points") or []
        price = _f((pts[0] if pts else {}).get("price"))
        if d.get("concept") == "wave" and d.get("kind") == "level" and kind and price is not None and kind not in got:
            got[kind] = {"kind": kind, "price": price, "at": _when(pts[0].get("at"))}
    return [got[k] for k in ("invalidation", "deciding") if k in got]


def plan_reading(drawables: Sequence[Mapping[str, Any]], reading: Mapping[str, Any] | None) -> dict:
    """The plan drawables' count labels in the reading's label shape; each keeps the reading's degree and kind (inner /
    provisional) where the reading has the same label at the same time and price (else the current degree, no kind)."""
    known = {(str(x.get("at")), _f(x.get("price")), str(x.get("label") or "").strip()): (x.get("degree"), x.get("kind"))
             for x in (reading or {}).get("labels") or []}
    out = []
    for d in drawables or []:
        pts = d.get("points") or []
        if d.get("concept") != "wave" or d.get("kind") != "label" or not pts:
            continue
        at, price, text = _when(pts[0].get("at")), _f(pts[0].get("price")), str(d.get("label") or "").strip()
        if at is None or price is None or not text:
            continue
        degree, kind = next((g for (t, p, x), g in known.items() if _when(t) == at and p is not None and _same(p, price)
                             and x == text), (1, None))
        out.append({"at": at.isoformat(), "price": price, "label": text, "degree": degree, "kind": kind})
    return {"labels": out}


def live_areas(drawables: Sequence[Mapping[str, Any]]) -> list[dict]:
    return [a for a in (live_area(d) for d in drawables or []) if a is not None]


def nearest(areas: Sequence[Mapping[str, Any]], close: float | None) -> tuple[dict | None, dict | None]:
    """(the live buyer area nearest below the last close, the live seller area nearest above it); an area holding the
    close counts as nearest."""
    if close is None:
        return None, None
    below = [a for a in areas if a["side"] == "buyer" and a["low"] <= close]
    above = [a for a in areas if a["side"] == "seller" and a["high"] >= close]
    return (max(below, key=lambda a: a["high"], default=None), min(above, key=lambda a: a["low"], default=None))


def on_own_side(a: Mapping[str, Any], close: float | None) -> bool:
    """ZONE-LTP (owner 16 Dec, "demand blocks shown above the LTP"): a buyer area lying wholly above the last close, or a
    seller area wholly below it, is no longer that area and is not drawn. An area holding the close stays. Presentation
    only: the engine's areas and states are not changed."""
    if close is None:
        return True
    return a["low"] <= close if a["side"] == "buyer" else a["high"] >= close


def levels(reading: Mapping[str, Any] | None) -> list[dict]:
    r = reading or {}
    return [{"kind": k, "price": float(v)} for k, v in (("invalidation", r.get("invalidation")),
                                                         ("deciding", r.get("deciding_level"))) if _f(v) is not None]


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-6 * max(abs(a), abs(b), 1.0)


def count_labels(reading: Mapping[str, Any] | None, bars: Sequence[Any]) -> list[dict]:
    """The reading of record's count labels on these bars: {bar, text, price, at high|low, degree, kind}, in time order. A
    label of a larger bar (the count's own time is that bar's close) goes on the candle of this chart that holds the same
    high / low, searched back from that close to the previous drawn label's candle. MAP-Q10: a label no shown candle
    holds is left out (never drawn at a price where no candle is). kind: None (the count), "inner", "provisional"."""
    got = []
    # ENG-COUNT R4: the new move after the count (its pivots, current degree) is drawn with the count, as the "?" layer
    moves = [dict(x, kind="provisional", degree=1) for x in (reading or {}).get("move_points") or []]
    for x in list((reading or {}).get("labels") or []) + moves:
        t, price, text = _when(x.get("at")), _f(x.get("price")), str(x.get("label") or "").strip()
        i = bar_index(bars, t) if t is not None else None
        if i is not None and price is not None and text:
            kind = x.get("kind") if x.get("kind") in KIND_ORDER else None
            if kind is None and isinstance(x.get("degree"), int) and x["degree"] >= 2:
                kind = "inner"                       # TG-GRADE: degrees 2 / 3 of the tree in the inner style
            got.append((i, price, text, x.get("degree"), kind))
    out: list[dict] = []
    for i, price, text, degree, kind in sorted(got, key=lambda g: g[0]):
        low = abs(price - bars[i].low) <= abs(price - bars[i].high)
        first = out[-1]["bar"] if out else 0         # back to the previous drawn label's candle (a pivot both share)
        hit = next((k for k in range(i, first - 1, -1) if _same(bars[k].low if low else bars[k].high, price)), None)
        if hit is None:
            continue
        out.append({"bar": hit, "text": text[:8], "price": price, "at": "low" if low else "high",
                    "degree": "larger" if degree == 0 else "current", "kind": kind})
    return out


def count_lines(labels: Sequence[Mapping[str, Any]]) -> list[dict]:
    """The count's wave lines: its own drawn swings joined in order (one degree with the next of the same degree); the
    inner (sub-wave) labels are not joined (as on the Terminal)."""
    out = []
    labels = [x for x in labels if x.get("kind") != "inner"]
    for deg in dict.fromkeys(x["degree"] for x in labels):
        same = [x for x in labels if x["degree"] == deg]
        out += [{"from_bar": a["bar"], "to_bar": b["bar"], "p0": a["price"], "p1": b["price"]}
                for a, b in zip(same, same[1:]) if b["bar"] > a["bar"]]
    return out


def sr_levels(reading: Mapping[str, Any] | None, bars: Sequence[Any]) -> list[dict]:
    """MAP-Q11: the reading's support / resistance levels ({kind, price}) that lie within the shown bars' low / high span
    (a far level is not drawn, so it never stretches the chart)."""
    if not bars:
        return []
    lo, hi = min(b.low for b in bars), max(b.high for b in bars)
    out = []
    for x in (reading or {}).get("sr_levels") or []:
        price = _f(x.get("price")) if isinstance(x, Mapping) else None
        if price is not None and x.get("kind") in SR_WORDS and price is not None and lo <= price <= hi:
            out.append({"kind": x["kind"], "price": price})
    return out


def trend_lines(reading: Mapping[str, Any] | None, bars: Sequence[Any], history: Sequence[Any] | None = None) -> list[dict]:
    """MAP-Q11: the reading's VALID trend lines on the shown bars: {kind, side, from_bar, to_bar, p0, p1} - through its two
    points (bar positions on the frame's bars, `history`: every bar read, the shown bars being its last ones), from its
    first point (clipped to the first shown bar) extended to the last shown bar, as the Terminal extends it to the right
    edge. A line whose points are not on the frame's bars, or whose second point is not after the first, is not drawn."""
    if not bars:
        return []
    every = list(history) if history else list(bars)
    off = len(every) - len(bars)
    last = len(bars) - 1
    out = []
    for x in (reading or {}).get("trend_lines") or []:
        if not isinstance(x, Mapping) or not x.get("valid"):
            continue
        t1, t2, p1, p2 = _when(x.get("at1")), _when(x.get("at2")), _f(x.get("price1")), _f(x.get("price2"))
        if t1 is None or t2 is None or p1 is None or p2 is None:
            continue
        i1, i2 = bar_index(every, t1), bar_index(every, t2)
        if i1 is None or i2 is None or i2 <= i1 or i1 - off > last:
            continue
        j1, slope = i1 - off, (p2 - p1) / (i2 - i1)   # the line on bar positions (the Terminal's own geometry)
        start = max(j1, 0)
        out.append({"kind": x.get("kind"), "side": "buyer" if x.get("kind") in LOW_LINES else "seller",
                    "from_bar": start, "to_bar": last, "p0": p1 + slope * (start - j1), "p1": p1 + slope * (last - j1)})
    return out


def price_gaps(bars: Sequence[Any], as_of: datetime | None = None, settings: Any = None) -> list[dict]:
    """The unfilled price gaps of these bars ({kind "up" / "down", low, high, at}): the zones detector's gaps
    (`find_overnight_gaps`, size at least the zones setting `gap_min_pct`) on the closed bars up to `as_of` only (no
    look-ahead), each cut to the part no later bar has traded into; a gap a later bar traded through is left out."""
    import pandas as pd

    from app.price_action.zones.detect import UP_GAP, find_overnight_gaps
    shown = [b for b in bars if as_of is None or b.end <= as_of]
    if len(shown) < 2:
        return []
    df = pd.DataFrame({"timestamp": [b.start for b in shown], "open": [b.open for b in shown],
                       "high": [b.high for b in shown], "low": [b.low for b in shown], "close": [b.close for b in shown]})
    out = []
    for g in find_overnight_gaps(df, settings):
        i, lo, hi = int(g["formed_bar"]), float(g["zone_low"]), float(g["zone_high"])
        later = shown[i + 1:]
        if g["zone_type"] == UP_GAP:                    # below the price: later lows eat it from the top
            hi = min([hi] + [b.low for b in later])
        else:                                           # above the price: later highs eat it from the bottom
            lo = max([lo] + [b.high for b in later])
        if hi > lo:
            out.append({"kind": "up" if g["zone_type"] == UP_GAP else "down", "low": lo, "high": hi,
                        "at": shown[i].start})
    return out


@dataclass
class Drawing:
    """One timeframe's drawing on its shown bars."""
    bars: list
    labels: list
    lines: list
    areas: list
    levels: list
    lo: float
    hi: float
    sr: list = field(default_factory=list)          # MAP-Q11: support / resistance within the shown bars' span
    trends: list = field(default_factory=list)      # MAP-Q11: the valid trend lines
    gaps: list = field(default_factory=list)        # TG-READ: the Daily frame's unfilled price gaps on the price span
    grade: list = field(default_factory=list)       # TG-GRADE section 8: the plan's levels (Trigger, Risk, T1, T2, Invalid)

    @property
    def empty(self) -> bool:
        return not (self.labels or self.areas or self.levels or self.sr or self.trends or self.gaps or self.grade)


def drawing(bars: Sequence[Any], drawables: Sequence[Mapping[str, Any]], reading: Mapping[str, Any] | None,
            plan: bool = False, history: Sequence[Any] | None = None, gaps: Sequence[Mapping[str, Any]] | None = None
            ) -> Drawing:
    """What is drawn on these shown bars (see the module text). `plan`: the frame was read with the plan drawables.
    `history`: every bar of the frame (the shown bars are its last ones), for the trend lines' points. `gaps`: the
    frame's unfilled price gaps (`price_gaps`); those whose range lies on the chart's price span are drawn."""
    bars = list(bars)
    dr = _plan_drawing(bars, drawables, reading) if plan else _live_drawing(bars, drawables, reading)
    dr.sr, dr.trends = sr_levels(reading, bars), trend_lines(reading, bars, history)
    if bars and isinstance(reading, Mapping) and (reading.get("grade") or reading.get("zones") or reading.get("tree_line")):
        _grade_drawing(dr, bars, reading)
    if bars:
        lo, hi = min([dr.lo] + [b.low for b in bars]), max([dr.hi] + [b.high for b in bars])
        dr.gaps = sorted((dict(g) for g in gaps or [] if g["high"] >= lo and g["low"] <= hi), key=lambda g: -g["high"])
    return dr


GRADE_WORDS = {"trigger": "Trigger", "risk": "Risk", "t1": "T1", "t2": "T2", "invalid": "Invalid"}
ZONE_WORDS = {"demand": "Demand zone", "supply": "Supply zone"}
SOLID_STATES = ("READY", "IN TRADE", "DONE")       # section 8 D8: planned levels dashed (WATCH / ARMED), real ones solid


def grade_levels(g: Mapping[str, Any]) -> list[dict]:
    """TG-GRADE section 8: the plan of record's levels - {kind, price, text, solid}. The trigger carries its side
    (">" above for an up plan); planned levels are dashed until the plan is READY."""
    solid = str(g.get("state") or "") in SOLID_STATES
    up = g.get("side") == "up"
    out = []
    trig = g.get("trigger") or {}
    if _f(trig.get("price")) is not None:
        out.append({"kind": "trigger", "price": float(trig["price"]), "solid": solid and not trig.get("planned"),
                    "text": f"Trigger {'>' if up else '<'}{_price(float(trig['price']))}"})
    risk = g.get("sl") or {}
    if _f(risk.get("price")) is not None:
        out.append({"kind": "risk", "price": float(risk["price"]), "solid": solid, "text": f"Risk {_price(float(risk['price']))}"})
    for t in (g.get("targets") or [])[:2]:
        out.append({"kind": t["name"].lower(), "price": float(t["price"]), "solid": solid,
                    "text": f"{t['name']} {_price(float(t['price']))}"})
    if _f(g.get("invalid")) is not None:
        out.append({"kind": "invalid", "price": float(g["invalid"]), "solid": True,
                    "text": f"Invalid {_price(float(g['invalid']))}"})
    return out


def _grade_drawing(dr: Drawing, bars: list, reading: Mapping[str, Any]) -> None:
    """TG-GRADE (order 14, section 8): with the one count tree the chart shows the area of record and this chart's
    nearest fresh zone a side, never a far zone (F10): an area outside the shown candles' price span is left off the
    chart (the note names the context area). The plan's levels are drawn; one beyond the span is pinned at the edge
    with an arrow (the 15m chart is not squeezed to fit a far T2)."""
    lo, hi = min(b.low for b in bars), max(b.high for b in bars)
    g = reading.get("grade") if isinstance(reading.get("grade"), Mapping) else None
    # Owner 27 Dec ("Not satisfactory"): with the count tree the chart's areas come from the grade only (the area of
    # record and this chart's fresh zones, stage C: no taller than their base). The older engine's area boxes are not
    # drawn next to them (a 5 min box hundreds of points tall; a Daily box other than the note's context area).
    areas = [] if reading.get("tree_line") else [a for a in dr.areas if a["high"] >= lo and a["low"] <= hi]
    if g and isinstance(g.get("area"), Mapping):
        a = g["area"]
        side = "buyer" if g.get("side") == "up" else "seller"
        areas = [x for x in areas if not (x["low"] <= a["high"] and x["high"] >= a["low"])]   # the record area replaces it
        areas.append({"side": side, "low": float(a["low"]), "high": float(a["high"]), "at": bars[0].start,
                      "label": "Area"})
    for z in reading.get("zones") or []:
        if z["high"] >= lo - (hi - lo) and z["low"] <= hi + (hi - lo):
            areas.append({"side": "buyer" if z["kind"] == "demand" else "seller", "low": float(z["low"]),
                          "high": float(z["high"]), "at": bars[0].start, "label": ZONE_WORDS[z["kind"]]})
    dr.areas = sorted(areas, key=lambda a: -a["high"])
    prices = [lo, hi] + [a["low"] for a in dr.areas] + [a["high"] for a in dr.areas]
    near_lo, near_hi = min(prices), max(prices)
    dr.levels = [x for x in dr.levels if near_lo - (hi - lo) <= x["price"] <= near_hi + (hi - lo)]
    prices += [x["price"] for x in dr.levels]
    if g:
        room = hi - lo
        for lv in grade_levels(g):
            inside = near_lo - room / 2 <= lv["price"] <= near_hi + room / 2
            dr.grade.append({**lv, "edge": None if inside else ("top" if lv["price"] > near_hi else "bottom")})
            if inside:
                prices.append(lv["price"])
    dr.lo, dr.hi = min(prices), max(prices)


def _live_drawing(bars: list, drawables: Sequence[Mapping[str, Any]], reading: Mapping[str, Any] | None) -> Drawing:
    labels = count_labels(reading, bars)
    lv = levels(reading)
    if not bars:
        return Drawing(bars, [], [], [], lv, 0.0, 0.0)
    lo = min([b.low for b in bars] + [x["price"] for x in lv])
    hi = max([b.high for b in bars] + [x["price"] for x in lv])
    every = live_areas(drawables)
    keep = [a for a in nearest(every, bars[-1].close) if a is not None]
    areas = [a for a in every if (any(a is k for k in keep) or (a["high"] >= lo and a["low"] <= hi))
             and on_own_side(a, bars[-1].close)]
    if areas:
        lo, hi = min([lo] + [a["low"] for a in areas]), max([hi] + [a["high"] for a in areas])
    return Drawing(bars, labels, count_lines(labels), sorted(areas, key=lambda a: -a["high"]), lv, lo, hi)


def _plan_drawing(bars: list, drawables: Sequence[Mapping[str, Any]], reading: Mapping[str, Any] | None) -> Drawing:
    """PAR-D1: the plan drawables only - count labels, every plan area, the two levels; start points clipped."""
    lv = [{**x, "from_bar": clip_index(bars, x["at"]) or 0} for x in plan_levels(drawables)]
    areas = sorted(plan_areas(drawables), key=lambda a: -a["high"])
    if not bars:
        return Drawing(bars, [], [], areas, lv, 0.0, 0.0)
    areas = [a for a in areas if on_own_side(a, bars[-1].close)]
    own = plan_reading(drawables, reading)["labels"]
    seen = {(_when(x["at"]), x["label"]) for x in own}
    extra = [x for x in (reading or {}).get("labels") or [] if x.get("kind") in KIND_ORDER[1:]
             and (_when(x.get("at")), str(x.get("label") or "").strip()) not in seen]
    labels = count_labels({"labels": own + extra,          # MAP-Q11: the plan
                           "move_points": (reading or {}).get("move_points") or []}, bars)
    # items carry the count only (the engine leaves the inner / "?" labels for this app to draw from the reading)
    prices = [b.low for b in bars] + [b.high for b in bars] + [x["price"] for x in lv]
    prices += [a["low"] for a in areas] + [a["high"] for a in areas]
    return Drawing(bars, labels, count_lines(labels), areas, lv, min(prices), max(prices))


# ------------------------------------------------------------------ the PNG
@dataclass(frozen=True)
class Box:
    x: float
    y: float
    w: float
    h: float

    def hits(self, o: Box) -> bool:
        return self.x < o.x + o.w and o.x < self.x + self.w and self.y < o.y + o.h and o.y < self.y + self.h


def _price(x: float) -> str:
    from app.amw_vision.watcher import _num
    return _num(x)


def area_name(a: Mapping[str, Any]) -> str:
    """The area's own label when the engine gave one (a plan item), else the side's plain words."""
    return str(a.get("label") or SIDE_WORDS[a["side"]])


def area_text(a: Mapping[str, Any]) -> str:
    return f"{area_name(a)} {_price(a['low'])} - {_price(a['high'])}"


def level_text(lv: Mapping[str, Any]) -> str:
    return f"{LEVEL_WORDS[lv['kind']]} {_price(lv['price'])}"


def area_lines(a: Mapping[str, Any]) -> tuple[str, str]:
    return area_name(a), f"{_price(a['low'])} - {_price(a['high'])}"


def level_lines(lv: Mapping[str, Any]) -> tuple[str, str]:
    return LEVEL_WORDS[lv["kind"]], _price(lv["price"])


def _free(want: Box, taken: Sequence[Box], top: float, bottom: float, step: float, tries: int, way: int = 0) -> Box | None:
    """`want`, or the nearest spot moved by `step` (at most `tries` steps; `way` -1 only up, 1 only down, 0 both, up
    first) inside [top, bottom] clear of `taken`; None when there is none (the label is then left out)."""
    order = [0] + [s for k in range(1, tries + 1) for s in ((-k, k) if way == 0 else (way * k,))]
    for k in order:
        b = Box(want.x, want.y + k * step, want.w, want.h)
        if b.y >= top and b.y + b.h <= bottom and not any(b.hits(t) for t in taken):
            return b
    return None


def gutter_boxes(want: Sequence[tuple[float, float, float]], x: float, top: float, bottom: float) -> list[Box | None]:
    """The gutter spot of each label (`want`: its line's y, width, height), in the input order: labels are stacked in
    the order of their lines' y (the top line's label on top), each centred on its line where there is room; a label
    that would overlap the one above it is pushed down only, and when the stack runs past the bottom it is pushed back up
    as a whole - so the labels' vertical order always equals their lines' order. A label that still has no room above
    the top edge is left out (None)."""
    order = sorted(range(len(want)), key=lambda k: want[k][0])
    ys: dict[int, float] = {}
    floor = top
    for k in order:                                    # top-down: never above the label over it
        ys[k] = max(want[k][0] - want[k][2] / 2, floor)
        floor = ys[k] + want[k][2]
    ceil = bottom
    for k in reversed(order):                          # bottom-up: never past the bottom or into the label under it
        ys[k] = min(ys[k], ceil - want[k][2])
        ceil = ys[k]
    return [Box(x, ys[k], want[k][1], want[k][2]) if ys[k] >= top else None for k in range(len(want))]


def render(fr: Any, n: int, title: str, tf_words: str) -> bytes:
    """The engine read of one timeframe as a phone-readable PNG (see the module text)."""
    from PIL import Image, ImageDraw

    from app.study import fonts
    from app.study.palette import palette
    pal = palette()
    dr = drawing(list(fr.bars)[-n:], fr.drawables, fr.reading, bool(getattr(fr, "plan", False)), history=list(fr.bars),
                 gaps=getattr(fr, "price_gaps", None))
    img = Image.new("RGB", (PNG_W, PNG_H), pal.background)
    d = ImageDraw.Draw(img, "RGBA")
    title_f, line_f, label_f, small_f, inner_f = (fonts.regular(px) for px in (TITLE_PX, LINE_PX, LABEL_PX, SMALL_PX, INNER_PX))
    d.text((16, 12), title, font=title_f, fill=pal.text)
    if dr.empty:
        d.text((16, 12 + TITLE_PX + 14), f"{tf_words}: {NOTHING}.", font=line_f, fill=pal.text_muted)
    px0, py0 = 0, HEAD_H
    pw, ph = PNG_W - GUTTER_W, PNG_H - HEAD_H - AXIS_H
    d.rectangle((0, py0, PNG_W - 1, py0 + ph), outline=pal.border)
    if not dr.bars:
        return _png(img)
    span = (dr.hi - dr.lo) or max(1.0, abs(dr.hi) * 0.01)
    room = (LABEL_PX + 2 * PAD + 12) / ph                 # head / foot room for a count label above the top / below the low
    pad = span * max(0.06, room / (1 - 2 * room))
    lo, hi = dr.lo - pad, dr.hi + pad
    slot = pw / len(dr.bars)

    def X(i: float) -> float:
        return px0 + (i + 0.5) * slot

    def Y(p: float) -> float:
        return py0 + (hi - p) / (hi - lo) * ph

    def gap_y(g: Mapping[str, Any]) -> tuple[float, float]:   # a gap band's top / bottom, clipped to the plot
        return max(float(py0), Y(g["high"])), min(float(py0 + ph), Y(g["low"]))

    for g in dr.gaps:                                  # TG-READ: an unfilled gap, from its bar to the right edge
        i0 = clip_index(dr.bars, g["at"])
        x0 = X(i0) - slot / 2 if i0 is not None else px0
        top, bot = gap_y(g)
        d.rectangle((x0, top, px0 + pw, bot), fill=(*pal.text_muted, 30), outline=(*pal.text_muted, 170), width=1)
    for a in dr.areas:                                 # each area as the engine drew it, never merged
        i0 = clip_index(dr.bars, a["at"])
        x0 = X(i0) - slot / 2 if i0 is not None else px0
        c = pal.buyer if a["side"] == "buyer" else pal.seller
        d.rectangle((x0, Y(a["high"]), px0 + pw, Y(a["low"])), fill=(*c, 40), outline=(*c, 200), width=2)
    candles: list[Box] = []
    body = max(1.0, slot * 0.7)
    for i, b in enumerate(dr.bars):
        c = pal.buyer if b.close >= b.open else pal.seller
        x = X(i)
        d.line((x, Y(b.high), x, Y(b.low)), fill=c, width=1 if slot < 4 else 2)
        top, bot = sorted((Y(b.open), Y(b.close)))
        d.rectangle((x - body / 2, top, x + body / 2, max(top + 1, bot)), fill=c)
        candles.append(Box(x - max(body, 2) / 2 - 1, Y(b.high), max(body, 2) + 2, Y(b.low) - Y(b.high)))
    level_colour = {"invalidation": pal.warn, "deciding": pal.brand}
    for lv in dr.levels:
        y = Y(lv["price"])
        start = X(lv["from_bar"]) - slot / 2 if lv.get("from_bar") is not None else px0
        for x in range(int(start), int(px0 + pw), 18):
            d.line((x, y, min(x + 10, px0 + pw), y), fill=level_colour[lv["kind"]], width=LEVEL_WIDTH)
    up_plan = any(a.get("label") == "Area" and a["side"] == "buyer" for a in dr.areas)
    grade_colour = {"trigger": pal.brand, "risk": pal.warn, "invalid": pal.warn,
                    "t1": pal.buyer if up_plan else pal.seller, "t2": pal.buyer if up_plan else pal.seller}

    def grade_y(lv: Mapping[str, Any]) -> float:
        return float(py0 + 6) if lv["edge"] == "top" else float(py0 + ph - 6) if lv["edge"] == "bottom" else Y(lv["price"])
    for lv in dr.grade:                                # TG-GRADE section 8: dashed while planned, solid once READY
        y, c = grade_y(lv), grade_colour[lv["kind"]]
        if lv["edge"] is None and lv["solid"]:
            d.line((px0, y, px0 + pw, y), fill=c, width=LEVEL_WIDTH)
        elif lv["edge"] is None:
            for x in range(int(px0), int(px0 + pw), 14):
                d.line((x, y, min(x + 8, px0 + pw), y), fill=c, width=LEVEL_WIDTH)
    side_colour = {"support": pal.buyer, "resistance": pal.seller, "buyer": pal.buyer, "seller": pal.seller}
    for v in dr.sr:                                    # MAP-Q11: support / resistance across the chart (the Terminal: solid)
        d.line((px0, Y(v["price"]), px0 + pw, Y(v["price"])), fill=side_colour[v["kind"]], width=SR_WIDTH)
    for tl in dr.trends:                               # MAP-Q11: a valid trend line, clipped to the chart's price span
        seg = _clip(tl["from_bar"], tl["p0"], tl["to_bar"], tl["p1"], lo, hi)
        if seg is not None:
            d.line((X(seg[0]), Y(seg[1]), X(seg[2]), Y(seg[3])), fill=side_colour[tl["side"]], width=TREND_WIDTH)
    for ln in dr.lines:
        d.line((X(ln["from_bar"]), Y(ln["p0"]), X(ln["to_bar"]), Y(ln["p1"])), fill=pal.text, width=WAVE_WIDTH)
    taken: list[Box] = list(candles)
    order = sorted(dr.labels, key=lambda lab: KIND_ORDER.index(lab.get("kind")))   # the count first, then inner, then "?"
    for lab in order:                                  # above a high / below a low, never on a candle or another label
        inner = lab.get("kind") == "inner"
        # ENG-COUNT R5 (owner 22 Dec): bold coloured text by degree, no boxes - the count's own labels in the count
        # colour, the lower degree (inner waves, the forming wave's sub-count, the "?" count) in the inner colour
        font, colour = (inner_f, pal.wave_inner) if inner else (label_f, pal.wave_count if lab.get("kind") is None
                                                                  else pal.wave_inner)
        lh = (INNER_PX if inner else LABEL_PX) + 2 * PAD
        w = font.getlength(lab["text"]) + 2 * PAD
        x = min(max(px0 + 2, X(lab["bar"]) - w / 2), px0 + pw - w - 2)
        high = lab["at"] == "high"
        under = [c for c in candles if c.x < x + w and x < c.x + c.w] + [Box(x, Y(lab["price"]), w, 0)]
        y = min(c.y for c in under) - lh - 4 if high else max(c.y + c.h for c in under) + 4
        spot = None
        for dx in (0.0, -w, w, -2 * w, 2 * w):          # ENG-COUNT: beside its pivot when the space over it is taken
            xx = min(max(px0 + 2, x + dx), px0 + pw - w - 2)
            spot = _free(Box(xx, y, w, lh), taken, py0 + 2, py0 + ph - 2, lh / 2, 6, -1 if high else 1)
            if spot is not None:
                break
        if spot is None:
            continue
        taken.append(spot)
        d.text((spot.x + PAD, spot.y + lh / 2), lab["text"], font=font, fill=colour, anchor="lm",
               stroke_width=LABEL_STROKE, stroke_fill=colour)      # bold: the glyph outlined in its own colour
    gx = px0 + pw + 10
    items = [(level_lines(lv), Y(lv["price"]), level_colour[lv["kind"]]) for lv in dr.levels]
    items += [(area_lines(a), (Y(a["high"]) + Y(a["low"])) / 2, pal.buyer if a["side"] == "buyer" else pal.seller)
              for a in dr.areas]
    items += [((SR_WORDS[v["kind"]], _price(v["price"])), Y(v["price"]), side_colour[v["kind"]]) for v in dr.sr]
    items += [((GAP_WORDS, f"{_price(g['low'])} - {_price(g['high'])}"), (gap_y(g)[0] + gap_y(g)[1]) / 2, pal.text_muted)
              for g in dr.gaps]
    items += [((lv["text"].split(" ", 1)[0] + {"top": " ↑", "bottom": " ↓"}.get(lv["edge"] or "", ""),
                lv["text"].split(" ", 1)[1]), grade_y(lv), grade_colour[lv["kind"]]) for lv in dr.grade]
    sized = []
    for text, y, colour in items:                      # the name, then the price(s)
        w = max(small_f.getlength(t) for t in text) + 2 * PAD
        if gx + w > PNG_W - 4 and " - " in text[-1]:   # a wide range goes on two lines (low -, high), never left out
            lo_t, hi_t = text[-1].split(" - ", 1)
            text = (*text[:-1], f"{lo_t} -", hi_t)
            w = max(small_f.getlength(t) for t in text) + 2 * PAD
        if gx + w > PNG_W - 4:
            continue
        sized.append((text, y, colour, w, len(text) * SMALL_PX + (len(text) + 1) * PAD))
    gutter = gutter_boxes([(y, w, sh) for _, y, _, w, sh in sized], gx, py0 + 2, py0 + ph - 2)
    for (text, y, colour, _, sh), spot in zip(sized, gutter, strict=True):
        if spot is None:
            continue
        d.line((px0 + pw, y, spot.x, spot.y + sh / 2), fill=colour, width=1)
        for k, t in enumerate(text):
            d.text((spot.x + PAD, spot.y + PAD + k * (SMALL_PX + PAD)), t, font=small_f, fill=colour, anchor="la")
    gutter = [g for g in gutter if g is not None]
    _axes(d, dr, pal, small_f, X, Y, lo, hi, gx, gutter, py0, ph, str(getattr(fr, "tf", "")))
    return _png(img)


def _clip(i0: float, p0: float, i1: float, p1: float, lo: float, hi: float) -> tuple[float, float, float, float] | None:
    """The part of the straight line (i0, p0) - (i1, p1) inside the price span [lo, hi]; None when none of it is."""
    if i1 <= i0:
        return None
    if p1 == p0:
        return (i0, p0, i1, p1) if lo <= p0 <= hi else None

    def where(p: float) -> float:                      # the bar position where the line is at price p
        return i0 + (p - p0) * (i1 - i0) / (p1 - p0)
    e0, e1 = sorted((where(lo), where(hi)))
    a, b = max(i0, e0), min(i1, e1)
    if b <= a:
        return None
    return a, p0 + (p1 - p0) * (a - i0) / (i1 - i0), b, p0 + (p1 - p0) * (b - i0) / (i1 - i0)


def _axes(d: Any, dr: Drawing, pal: Any, font: Any, X: Any, Y: Any, lo: float, hi: float, gx: float, gutter: list,
          py0: float, ph: float, tf: str) -> None:
    from app.study.chart import nice_step
    step = nice_step(hi - lo)
    tick = math.ceil(lo / step) * step
    sh = SMALL_PX + 2 * PAD
    while tick <= hi:                                  # price ticks only where no level / area label sits
        box = Box(gx, Y(tick) - sh / 2, font.getlength(_price(tick)) + 2 * PAD, sh)
        if box.y >= py0 and box.y + box.h <= py0 + ph and not any(box.hits(g) for g in gutter):
            d.text((gx + PAD, Y(tick)), _price(tick), font=font, fill=pal.text_muted, anchor="lm")
        tick += step
    n = len(dr.bars)
    for k in range(4):
        i = round(k * (n - 1) / 3) if n > 1 else 0
        when = dr.bars[i].start.astimezone(_IST) if dr.bars[i].start.tzinfo else dr.bars[i].start.replace(tzinfo=UTC)
        text = when.strftime("%d %b %Y") if tf == "1d" else when.strftime("%d %b %H:%M")
        d.text((X(i), py0 + ph + 8), text, font=font, fill=pal.text_muted, anchor="la" if k == 0 else "ra" if k == 3 else "ma")


def _png(img: Any) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", compress_level=9, optimize=False)
    return buf.getvalue()


__all__ = ["LIVE_STATES", "on_own_side", "NOTHING", "live_area", "live_areas", "nearest", "levels", "count_labels", "count_lines", "drawing",
           "Drawing", "area_text", "level_text", "render", "clip_index", "plan_area", "plan_areas", "plan_levels",
           "plan_reading", "area_name", "sr_levels", "trend_lines", "price_gaps", "gutter_boxes", "GAP_WORDS",
           "GAP_TIMEFRAME"]
