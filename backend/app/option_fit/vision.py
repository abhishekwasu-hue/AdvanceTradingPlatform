"""The vision decision -> FitInput (order 16 point 6: option_fit's input is the vision decision - plan side, area,
invalidation, projections, range - instead of the coded provider). Reads the answer's fields as they are; nothing is
re-read from the chart and nothing missing is invented (a missing field stays None and option_fit says so).

Field use (prompt v1.5 output):
- the plan: the one `decision.plan_ref` names (its type A / B or its setup_id), else the first plan;
- side -> up / down / none; READY from the plan's Q4_status (else q.Q4.status);
- invalidation: the plan's own, else q.plan_invalidation; area: the plan's area; first projection: the plan's first
  projection, else q.Q6's first;
- range (no-direction structures): the reading's areas below and above the price - the lower one's low and the upper
  one's high (OF-Q8 default);
- primary / alternate direction: a reading's `direction` when the answer states one (else None).
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from app.option_fit import method as M
from app.option_fit.fit import FitInput, FitSettings, ReadLevels, View

UP_WORDS = {"up", "long", "buy", "bull", "bullish", "buyer", "demand", "uptrend"}
DOWN_WORDS = {"down", "short", "sell", "bear", "bearish", "seller", "supply", "downtrend"}
NONE_WORDS = {"range", "none", "sideways", "nodirection", "neutral", "flat"}


def side_of(x: Any) -> str | None:
    k = "".join(ch for ch in str(x or "").lower() if ch.isalnum())
    if not k:
        return None
    if k in NONE_WORDS:
        return M.NONE
    for words, d in ((UP_WORDS, M.UP), (DOWN_WORDS, M.DOWN)):
        if k in words or any(k.startswith(w) for w in words):
            return d
    return None


def price_of(x: Any) -> float | None:
    """A price from a number, {price: ...}, or the first of a list of those."""
    if isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x)
    if isinstance(x, Mapping):
        return price_of(x.get("price"))
    if isinstance(x, (list, tuple)) and x:
        return price_of(x[0])
    return None


def pick_plan(answer: Mapping[str, Any]) -> tuple[int | None, Mapping[str, Any] | None]:
    plans = [p for p in ((answer.get("q") or {}).get("plans") or []) if isinstance(p, Mapping)]
    if not plans:
        return None, None
    ref = str(((answer.get("decision") or {}).get("plan_ref")) or "").strip()
    if ref:
        for i, p in enumerate(plans):
            if ref in (str(p.get("type") or ""), str(p.get("setup_id") or ""), str(i)):
                return i, p
    return 0, plans[0]


def _range(plans: list, last: float | None) -> tuple[float | None, float | None]:
    if last is None:
        return None, None
    lows: list[float] = []
    highs: list[float] = []
    for p in plans:
        lo, hi = price_of((p.get("area") or {}).get("low")), price_of((p.get("area") or {}).get("high"))
        if lo is None or hi is None:
            continue
        if hi < last:
            lows.append(lo)
        elif lo > last:
            highs.append(hi)
    return (max(lows) if lows else None), (min(highs) if highs else None)


def fit_input(answer: Mapping[str, Any], *, chain: Mapping[str, Any], settings: FitSettings, as_of: datetime,
              plan_index: int | None = None) -> tuple[FitInput, int | None]:
    """(FitInput, the plan index used) for the read instrument's chain. A trade instrument (order 16: SENSEX from the
    NIFTY read) maps the read's levels by the ratio of the two last prices before calling this (see `scale`)."""
    q = answer.get("q") or {}
    plans = [p for p in (q.get("plans") or []) if isinstance(p, Mapping)]
    idx: int | None
    got: Mapping[str, Any] | None
    if plan_index is not None and 0 <= plan_index < len(plans):
        idx, got = plan_index, plans[plan_index]
    else:
        idx, got = pick_plan(answer)
    plan: Mapping[str, Any] = got or {}
    status = plan.get("Q4_status") or ((q.get("Q4") or {}).get("status") if isinstance(q.get("Q4"), Mapping) else None)
    readings = [r for r in (answer.get("readings") or []) if isinstance(r, Mapping)]
    prim = side_of(readings[0].get("direction")) if readings else None
    alt = side_of(readings[1].get("direction")) if len(readings) > 1 else None
    view = View(side=side_of(plan.get("side")), ready=None if status is None else str(status).upper() == "READY",
                primary_dir=prim if prim in (M.UP, M.DOWN) else None, alternate_dir=alt if alt in (M.UP, M.DOWN) else None,
                source=f"the plan's side (plan {plan.get('type') or idx})" if plan else "the plan's side")
    area = plan.get("area") or {}
    last = price_of((answer.get("last") or {}).get("price")) or price_of(chain.get("underlying_ltp"))
    rl, rh = _range(plans, last)
    proj = price_of(plan.get("projections")) if plan.get("projections") else price_of(q.get("Q6"))
    lv = ReadLevels(invalidation=price_of(plan.get("invalidation")) or price_of(q.get("plan_invalidation")),
                    area_low=price_of(area.get("low")), area_high=price_of(area.get("high")), projection=proj,
                    range_low=rl, range_high=rh)
    events = chain.get("events")
    event = None if events is None else bool(events)
    return FitInput(view=view, levels=lv, chain=chain, vol=chain.get("vol") or {}, event_before_expiry=event,
                    settings=settings, as_of=as_of), idx


def scale(levels: ReadLevels, read_last: float | None, trade_last: float | None) -> ReadLevels:
    """A trade instrument's levels from the read instrument's by the ratio of the two last prices (order 16 point 3).
    Without both prices nothing can be mapped: every level is None."""
    if not read_last or not trade_last:
        return ReadLevels()
    k = float(trade_last) / float(read_last)

    def m(x):
        return None if x is None else round(x * k, 2)
    return ReadLevels(invalidation=m(levels.invalidation), area_low=m(levels.area_low), area_high=m(levels.area_high),
                      projection=m(levels.projection), range_low=m(levels.range_low), range_high=m(levels.range_high))
