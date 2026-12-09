"""The owner's OPT-FIT method table and the strike placement of every structure (order OPT-FIT v2 sections 3-4).

Structure = direction view x implied-volatility state:
  up + IV high: short put, bull put spread, call spread vs put, bullish risk reversal, put ratio spread / ladder;
  up + IV low: long call, bull call spread;
  down + IV high: short call, bear call spread, put spread vs call, bearish risk reversal, call ratio spread / ladder;
  down + IV low: long put, bear put spread;
  no direction + IV high: short straddle / strangle, iron condor, iron butterfly, butterfly;
  no direction + IV low: long straddle / strangle.

Strike roles (levels from the reading only; every strike is a listed strike):
  P / C  the sold put / call of a credit structure, per the owner's strike rule: at the invalidation, at the area edge
         (the buyer area's low for puts, the seller area's high for calls), or the first listed strike beyond the
         invalidation (OF-Q3 default);
  A      a bought strike "near the area": the listed strike nearest the area edge closer to price (OF-Q7 default);
  T      a debit spread's sold strike: the listed strike nearest the first projection;
  W      the hedge: the listed strike nearest the anchor +- the owner's spread width;
  ATM    the listed strike nearest the price;
  RL/RH  no-direction sold (or bought) strikes at the range edges the reading gives.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

UP, DOWN, NONE = "up", "down", "none"
DIRECTIONS = (UP, DOWN, NONE)
STRIKE_RULES = ("invalidation", "area_edge", "beyond")
DEFAULT_STRIKE_RULE = "beyond"            # OF-Q3 default (order): the first listed strike beyond the invalidation
DEFAULT_IV_HIGH_PCT = 50.0                # OF-Q2 default (order): ATM IV percentile >= 50 = high


@dataclass(frozen=True)
class LegSpec:
    action: str              # BUY | SELL
    right: str               # CE | PE
    strike: float
    ratio: int = 1           # lots per one lot of the structure (ratio structures sell 2)
    role: str = ""           # why this strike: the reading's level it sits on


@dataclass(frozen=True)
class Levels:
    """Everything a structure's strikes may be placed on - all from the reading and the owner's settings."""
    strikes: Sequence[float]                 # the chain's listed strikes, ascending
    spot: float
    invalidation: float | None
    area_low: float | None
    area_high: float | None
    projection: float | None              # the first projection
    range_low: float | None
    range_high: float | None
    strike_rule: str
    width: float | None                   # the owner's spread width, points


class NotBuilt(Exception):
    """A structure cannot be built from what was given; the message is the left-out reason."""


def nearest(strikes: Sequence[float], x: float, *, prefer_high: bool = False) -> float:
    """The listed strike nearest x; of two equally near, the lower one (the higher one with prefer_high) - for a sold
    strike, the one further from the price."""
    return min(strikes, key=lambda k: (abs(k - x), -k if prefer_high else k))


def beyond(strikes: Sequence[float], x: float, below: bool) -> float:
    got = [k for k in strikes if (k < x if below else k > x)]
    if not got:
        raise NotBuilt(f"no listed strike {'below' if below else 'above'} {x:g}")
    return max(got) if below else min(got)


def _need(v: float | None, what: str) -> float:
    if v is None:
        raise NotBuilt(f"{what} not given")
    return float(v)


def sold_put(lv: Levels) -> tuple[float, str]:
    """P: the sold put of a credit structure, below price, per the owner's strike rule."""
    if lv.strike_rule == "area_edge":
        k, role = nearest(lv.strikes, _need(lv.area_low, "the buyer area")), f"at the buyer area's low edge {lv.area_low:g}"
    else:
        inv = _need(lv.invalidation, "the invalidation")
        if lv.strike_rule == "invalidation":
            k, role = nearest(lv.strikes, inv), f"at the invalidation {inv:g}"
        else:
            k, role = beyond(lv.strikes, inv, below=True), f"first listed strike below the invalidation {inv:g}"
    if k >= lv.spot:
        raise NotBuilt(f"the sold put {k:g} is not below the price {lv.spot:g}")
    return k, role


def sold_call(lv: Levels) -> tuple[float, str]:
    """C: the sold call of a credit structure, above price, per the owner's strike rule."""
    if lv.strike_rule == "area_edge":
        k, role = (nearest(lv.strikes, _need(lv.area_high, "the seller area"), prefer_high=True),
                   f"at the seller area's high edge {lv.area_high:g}")
    else:
        inv = _need(lv.invalidation, "the invalidation")
        if lv.strike_rule == "invalidation":
            k, role = nearest(lv.strikes, inv, prefer_high=True), f"at the invalidation {inv:g}"
        else:
            k, role = beyond(lv.strikes, inv, below=False), f"first listed strike above the invalidation {inv:g}"
    if k <= lv.spot:
        raise NotBuilt(f"the sold call {k:g} is not above the price {lv.spot:g}")
    return k, role


def near_area(lv: Levels) -> tuple[float, str]:
    """A: the bought strike near the area - the listed strike nearest the area edge closer to price."""
    lo, hi = _need(lv.area_low, "the area"), _need(lv.area_high, "the area")
    edge = hi if abs(hi - lv.spot) <= abs(lo - lv.spot) else lo
    return nearest(lv.strikes, edge), f"near the area edge {edge:g}"


def at_projection(lv: Levels) -> tuple[float, str]:
    proj = _need(lv.projection, "a projection")
    return nearest(lv.strikes, proj), f"at the first projection {proj:g}"


def hedge(lv: Levels, anchor: float, up: bool) -> tuple[float, str]:
    w = _need(lv.width, "the spread width (your setting)")
    k = nearest(lv.strikes, anchor + w if up else anchor - w)
    if k == anchor or (k > anchor) != up:
        raise NotBuilt(f"no listed strike {w:g} points {'above' if up else 'below'} {anchor:g}")
    return k, f"{w:g} points {'above' if up else 'below'} {anchor:g} (your spread width)"


def atm(lv: Levels) -> tuple[float, str]:
    return nearest(lv.strikes, lv.spot), f"nearest the price {lv.spot:g}"


def range_edge(lv: Levels, high: bool) -> tuple[float, str]:
    edge = _need(lv.range_high if high else lv.range_low, "the range edges")
    k = nearest(lv.strikes, edge, prefer_high=high)
    if (k <= lv.spot) if high else (k >= lv.spot):
        raise NotBuilt(f"the range edge {edge:g} is not {'above' if high else 'below'} the price {lv.spot:g}")
    return k, f"at the range {'high' if high else 'low'} {edge:g}"


def L(action: str, right: str, kr: tuple[float, str], ratio: int = 1) -> LegSpec:
    return LegSpec(action, right, kr[0], ratio, kr[1])


# --------------------------------------------------------------------------------------------------- the structures
def _short_put(lv):
    return [L("SELL", "PE", sold_put(lv))]


def _bull_put_spread(lv):
    p = sold_put(lv)
    return [L("SELL", "PE", p), L("BUY", "PE", hedge(lv, p[0], up=False))]


def _call_spread_vs_put(lv):
    a, t = near_area(lv), at_projection(lv)
    if t[0] <= a[0]:
        raise NotBuilt(f"the projection strike {t[0]:g} is not above the bought call {a[0]:g}")
    return [L("BUY", "CE", a), L("SELL", "CE", t), L("SELL", "PE", sold_put(lv))]


def _bullish_risk_reversal(lv):
    return [L("BUY", "CE", near_area(lv)), L("SELL", "PE", sold_put(lv))]


def _put_ratio_spread(lv):
    p = sold_put(lv)
    return [L("BUY", "PE", hedge(lv, p[0], up=True)), L("SELL", "PE", p, 2)]


def _put_ladder(lv):
    p = sold_put(lv)
    return [L("BUY", "PE", hedge(lv, p[0], up=True)), L("SELL", "PE", p), L("SELL", "PE", hedge(lv, p[0], up=False))]


def _long_call(lv):
    return [L("BUY", "CE", near_area(lv))]


def _bull_call_spread(lv):
    a, t = near_area(lv), at_projection(lv)
    if t[0] <= a[0]:
        raise NotBuilt(f"the projection strike {t[0]:g} is not above the bought call {a[0]:g}")
    return [L("BUY", "CE", a), L("SELL", "CE", t)]


def _short_call(lv):
    return [L("SELL", "CE", sold_call(lv))]


def _bear_call_spread(lv):
    c = sold_call(lv)
    return [L("SELL", "CE", c), L("BUY", "CE", hedge(lv, c[0], up=True))]


def _put_spread_vs_call(lv):
    a, t = near_area(lv), at_projection(lv)
    if t[0] >= a[0]:
        raise NotBuilt(f"the projection strike {t[0]:g} is not below the bought put {a[0]:g}")
    return [L("BUY", "PE", a), L("SELL", "PE", t), L("SELL", "CE", sold_call(lv))]


def _bearish_risk_reversal(lv):
    return [L("BUY", "PE", near_area(lv)), L("SELL", "CE", sold_call(lv))]


def _call_ratio_spread(lv):
    c = sold_call(lv)
    return [L("BUY", "CE", hedge(lv, c[0], up=False)), L("SELL", "CE", c, 2)]


def _call_ladder(lv):
    c = sold_call(lv)
    return [L("BUY", "CE", hedge(lv, c[0], up=False)), L("SELL", "CE", c), L("SELL", "CE", hedge(lv, c[0], up=True))]


def _long_put(lv):
    return [L("BUY", "PE", near_area(lv))]


def _bear_put_spread(lv):
    a, t = near_area(lv), at_projection(lv)
    if t[0] >= a[0]:
        raise NotBuilt(f"the projection strike {t[0]:g} is not below the bought put {a[0]:g}")
    return [L("BUY", "PE", a), L("SELL", "PE", t)]


def _short_straddle(lv):
    m = atm(lv)
    return [L("SELL", "CE", m), L("SELL", "PE", m)]


def _short_strangle(lv):
    return [L("SELL", "CE", range_edge(lv, True)), L("SELL", "PE", range_edge(lv, False))]


def _iron_condor(lv):
    c, p = range_edge(lv, True), range_edge(lv, False)
    return [L("SELL", "CE", c), L("SELL", "PE", p), L("BUY", "CE", hedge(lv, c[0], up=True)),
            L("BUY", "PE", hedge(lv, p[0], up=False))]


def _iron_butterfly(lv):
    m = atm(lv)
    return [L("SELL", "CE", m), L("SELL", "PE", m), L("BUY", "CE", hedge(lv, m[0], up=True)),
            L("BUY", "PE", hedge(lv, m[0], up=False))]


def _butterfly(lv):
    m = atm(lv)
    return [L("BUY", "CE", hedge(lv, m[0], up=False)), L("SELL", "CE", m, 2), L("BUY", "CE", hedge(lv, m[0], up=True))]


def _long_straddle(lv):
    m = atm(lv)
    return [L("BUY", "CE", m), L("BUY", "PE", m)]


def _long_strangle(lv):
    return [L("BUY", "CE", range_edge(lv, True)), L("BUY", "PE", range_edge(lv, False))]


@dataclass(frozen=True)
class Structure:
    name: str
    direction: str           # up | down | none
    iv_high: bool            # the IV state the method gives it
    short_premium: bool      # sells more premium than it buys (expiry before a known event)
    build: Callable[[Levels], list]


METHOD: tuple[Structure, ...] = (
    Structure("Short Put", UP, True, True, _short_put),
    Structure("Bull Put Spread", UP, True, True, _bull_put_spread),
    Structure("Call Spread vs Put", UP, True, True, _call_spread_vs_put),
    Structure("Bullish Risk Reversal", UP, True, True, _bullish_risk_reversal),
    Structure("Put Ratio Spread", UP, True, True, _put_ratio_spread),
    Structure("Put Ladder", UP, True, True, _put_ladder),
    Structure("Long Call", UP, False, False, _long_call),
    Structure("Bull Call Spread", UP, False, False, _bull_call_spread),
    Structure("Short Call", DOWN, True, True, _short_call),
    Structure("Bear Call Spread", DOWN, True, True, _bear_call_spread),
    Structure("Put Spread vs Call", DOWN, True, True, _put_spread_vs_call),
    Structure("Bearish Risk Reversal", DOWN, True, True, _bearish_risk_reversal),
    Structure("Call Ratio Spread", DOWN, True, True, _call_ratio_spread),
    Structure("Call Ladder", DOWN, True, True, _call_ladder),
    Structure("Long Put", DOWN, False, False, _long_put),
    Structure("Bear Put Spread", DOWN, False, False, _bear_put_spread),
    Structure("Short Straddle", NONE, True, True, _short_straddle),
    Structure("Short Strangle", NONE, True, True, _short_strangle),
    Structure("Iron Condor", NONE, True, True, _iron_condor),
    Structure("Iron Butterfly", NONE, True, True, _iron_butterfly),
    Structure("Butterfly", NONE, True, True, _butterfly),
    Structure("Long Straddle", NONE, False, False, _long_straddle),
    Structure("Long Strangle", NONE, False, False, _long_strangle),
)
BY_NAME = {s.name: s for s in METHOD}

# Owner rule (vision prompt v1.9): only hedged, net-credit option-selling structures - every sold option has a bought option
# of the same type further out of the money, and the position receives a net credit. The default allowed set when the owner
# lists none for a DTE bucket; IV changes the strike distance and the credit, never the structure.
HEDGED_CREDIT = ("Bull Put Spread", "Bear Call Spread", "Iron Condor", "Iron Butterfly")

# Other names the vision answer (or a person) may use for the same structure; compared lower-case, letters and digits.
ALIASES = {
    "sellput": "Short Put", "nakedput": "Short Put", "shortputs": "Short Put", "putcreditspread": "Bull Put Spread",
    "creditputspread": "Bull Put Spread", "bullcallspreadvsput": "Call Spread vs Put", "callspreadversusput": "Call Spread vs Put",
    "riskreversal": None, "putratio": "Put Ratio Spread", "ratioputspread": "Put Ratio Spread", "putladder": "Put Ladder",
    "bullputladder": "Put Ladder", "buycall": "Long Call", "debitcallspread": "Bull Call Spread", "callcreditspread": "Bear Call Spread",
    "sellcall": "Short Call", "nakedcall": "Short Call", "creditcallspread": "Bear Call Spread",
    "bearputspreadvscall": "Put Spread vs Call", "putspreadversuscall": "Put Spread vs Call", "callratio": "Call Ratio Spread",
    "ratiocallspread": "Call Ratio Spread", "callladder": "Call Ladder", "bearcallladder": "Call Ladder", "buyput": "Long Put",
    "debitputspread": "Bear Put Spread", "ironfly": "Iron Butterfly", "longbutterfly": "Butterfly",
    "longcallbutterfly": "Butterfly", "callbutterfly": "Butterfly",
}


def _key(name: str) -> str:
    return "".join(ch for ch in str(name).lower() if ch.isalnum())


def canonical(name: str | None) -> str | None:
    """The method's name for a structure name, or None when it is not one of the method's structures."""
    if not name:
        return None
    k = _key(name)
    for s in METHOD:
        if _key(s.name) == k:
            return s.name
    return ALIASES.get(k)
