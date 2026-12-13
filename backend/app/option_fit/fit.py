"""option_fit: FitInput -> FitResult (order OPT-FIT v2 section 4; order 16 points 6-8). Pure: no database, clock or network.

- Direction view: the reading's plan side; "no direction" when the reading is a range, or when the plan is not READY and
  the primary and the main alternate count point opposite ways. No side given -> no view, nothing is suggested.
- IV state: the ATM IV percentile vs the owner's threshold (OF-Q2 default 50). Not given -> the IV view is unknown and
  both IV states of the direction stay in (the IV view then never counts as matched).
- Days to expiry: bucket 0 / 1 / 2+ from the chain's sessions to expiry; the owner's allowed structures per bucket
  (empty = all fitting) decide what may be suggested.
- Ranking only by how many views match (direction, IV, DTE / event); ties keep the method's order. No hidden score.
- Lots only from the owner's setting; no stop, target or R:R of option_fit's own. Margin is the broker's, filled by the
  caller (None here).
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from app.core.config import RISK_FREE_RATE
from app.option_chain.models import OptionType
from app.option_fit import method as M
from app.options_builder import model as OB
from app.options_builder.chain import option_iv

DTE_BUCKETS = ("0", "1", "2+")


@dataclass(frozen=True)
class View:
    side: str | None = None            # up | down | none (a range) | None (not given)
    ready: bool | None = None          # the plan's Q4 status is READY
    primary_dir: str | None = None     # up | down of the primary count, when the reading states it
    alternate_dir: str | None = None   # up | down of the main alternate count, when the reading states it
    source: str = "the plan's side"       # which field of the reading gave the side


@dataclass(frozen=True)
class ReadLevels:
    invalidation: float | None = None
    area_low: float | None = None
    area_high: float | None = None
    projection: float | None = None    # the first projection
    range_low: float | None = None
    range_high: float | None = None


@dataclass(frozen=True)
class FitSettings:
    lots: int | None = None                                  # the owner's lots; never chosen here
    iv_high_threshold: float = M.DEFAULT_IV_HIGH_PCT
    strike_rule: str = M.DEFAULT_STRIKE_RULE
    spread_width: float | None = None                        # points
    allowed_structures: Mapping[str, Sequence[str]] = field(default_factory=dict)   # "0" | "1" | "2+" -> names
    top_n: int | None = None


@dataclass(frozen=True)
class FitInput:
    view: View
    levels: ReadLevels
    chain: Mapping[str, Any]          # {underlying_ltp, expiry, lot_size, sessions_to_expiry, rows: [{strike, call, put}]}
    vol: Mapping[str, Any]            # {atm_iv (pct), atm_iv_percentile, hv, iv_minus_hv, skew, india_vix}
    event_before_expiry: bool | None
    settings: FitSettings
    as_of: datetime


def settings_from(raw: Mapping[str, Any] | None) -> FitSettings:
    """FitSettings from the owner's stored values (the vision supply's names); an unset value keeps the order's default
    for the IV threshold and strike rule (OF-Q2 / OF-Q3) and None for everything else."""
    r = dict(raw or {})
    lots = r.get("lots")
    thr = r.get("iv_high_threshold")
    rule = str(r.get("strike_rule") or "").strip().lower().replace(" ", "_").replace("-", "_")
    width = r.get("spread_width")
    raw_allowed = r.get("allowed_structures")
    allowed: Mapping[Any, Any] = raw_allowed if isinstance(raw_allowed, Mapping) else {}
    per_bucket: dict[str, list] = {}
    for k, v in allowed.items():
        b = _bucket_key(k)
        if b:
            per_bucket[b] = list(v or [])
    top = r.get("top_n")
    return FitSettings(
        lots=int(lots) if isinstance(lots, (int, float)) and lots > 0 else None,
        iv_high_threshold=float(thr) if isinstance(thr, (int, float)) else M.DEFAULT_IV_HIGH_PCT,
        strike_rule=rule if rule in M.STRIKE_RULES else M.DEFAULT_STRIKE_RULE,
        spread_width=float(width) if isinstance(width, (int, float)) and width > 0 else None,
        allowed_structures=per_bucket,
        top_n=int(top) if isinstance(top, (int, float)) and top > 0 else None)


def _bucket_key(k: Any) -> str | None:
    s = str(k).strip().replace(" ", "").upper().replace("DTE", "")
    return {"0": "0", "1": "1", "2": "2+", "2+": "2+"}.get(s)


def dte_bucket(sessions: int | None) -> str | None:
    if not isinstance(sessions, int) or sessions < 0:
        return None
    return "0" if sessions == 0 else "1" if sessions == 1 else "2+"


def decide_view(v: View) -> tuple[str | None, str]:
    """(direction up | down | none | None, the line that says which field decided it)."""
    if v.side == M.NONE:
        return M.NONE, "no direction: the reading is a range"
    if v.side in (M.UP, M.DOWN):
        opposite = {v.primary_dir, v.alternate_dir} == {M.UP, M.DOWN}
        if v.ready is False and opposite:
            return M.NONE, "no direction: the plan is not READY and the primary and main alternate counts point opposite ways"
        return v.side, f"direction {v.side}: from {v.source}"
    return None, "no direction view: the reading gives no plan side"


def _f(x: Any) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else None


def _quote(row: Mapping[str, Any], right: str, action: str) -> float | None:
    """Bid for a leg sold, ask for a leg bought; the LTP when that side is not quoted."""
    q = row.get("call" if right == "CE" else "put") or {}
    first = q.get("bid") if action == "SELL" else q.get("ask")
    for v in (first, q.get("ltp")):
        x = _f(v)
        if x is not None and x > 0:
            return x
    return None


def _as_date(v: Any) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def price_legs(specs: Sequence[M.LegSpec], chain: Mapping[str, Any], *, lot_size: int, t: float | None) -> list[dict]:
    """The builder's leg dicts (direction, option_type, strike, premium, lots, lot_size, expiry, iv) priced from the chain.
    Raises NotBuilt when a strike has no price."""
    rows = {float(r["strike"]): r for r in chain.get("rows") or []}
    spot = float(chain["underlying_ltp"])
    out = []
    for s in specs:
        row = rows.get(float(s.strike))
        px = _quote(row, s.right, s.action) if row else None
        if row is None or px is None:
            raise M.NotBuilt(f"no price for {s.action} {s.right} {s.strike:g}")
        q = (row.get("call" if s.right == "CE" else "put") or {})
        sigma = None
        if t:
            sigma = option_iv(_f(q.get("iv")), _f(q.get("ltp")) or px, spot, float(s.strike), t, RISK_FREE_RATE,
                              OptionType.CALL if s.right == "CE" else OptionType.PUT)
        out.append({"direction": s.action, "option_type": s.right, "strike": float(s.strike), "premium": px,
                    "lots": s.ratio, "lot_size": lot_size, "expiry": chain.get("expiry"), "iv": sigma, "role": s.role})
    return out


def _r2(x: float | None) -> float | None:
    return None if x is None else round(float(x), 2)


def metrics(legs: Sequence[Mapping[str, Any]], *, spot: float, as_of: datetime, t: float | None,
            atm_iv_pct: float | None, invalidation: float | None, lots: int | None) -> dict:
    """Per lot of the structure (rupees, credit positive), and the totals at the owner's lots (None when not set)."""
    lot_size = float(legs[0]["lot_size"])
    net = sum((g["premium"] if g["direction"] == "SELL" else -g["premium"]) * g["lots"] for g in legs) * lot_size
    ext = OB.payoff_extremes(legs)
    be = [round(b, 2) for iv in OB.profitable_intervals(legs) for b in iv if 0 < b < math.inf]
    sold = [g for g in legs if g["direction"] == "SELL"]
    prob = {f"{g['option_type']} {g['strike']:g}": _r2(OB.prob_itm(g["option_type"], g["strike"], spot, g["iv"], t))
            for g in sold} if t else {}
    greeks = None
    if t and all(g.get("iv") for g in legs):
        gk = OB.net_greeks(legs, spot, as_of)
        greeks = {k: round(v, 4) for k, v in gk.items()}
    em = OB.expected_move(spot, atm_iv_pct / 100.0, t) if (atm_iv_pct and t) else None
    dist = {f"{g['option_type']} {g['strike']:g}": {"from_price": round(g["strike"] - spot, 2),
                                                     "from_invalidation": None if invalidation is None else round(g["strike"] - invalidation, 2)}
            for g in sold}
    mp = None if ext["unbounded_profit"] else ext["max_profit"]
    ml = None if ext["unbounded_loss"] else ext["max_loss"]
    n = lots if lots else None
    return {
        "net_per_lot": round(net, 2), "max_profit_per_lot": _r2(mp), "max_loss_per_lot": _r2(ml),
        "unlimited_profit": ext["unbounded_profit"], "unlimited_loss": ext["unbounded_loss"], "breakevens": be,
        "prob_itm_sold": prob, "greeks_per_lot": greeks, "expected_move": _r2(em), "sold_distance": dist,
        "lots": n, "net_total": None if n is None else round(net * n, 2),
        "max_profit_total": None if (n is None or mp is None) else round(mp * n, 2),
        "max_loss_total": None if (n is None or ml is None) else round(ml * n, 2),
        "margin": None,
    }


def _iv_view(vol: Mapping[str, Any], thr: float) -> tuple[bool | None, str]:
    pct = _f(vol.get("atm_iv_percentile"))
    if pct is None:
        return None, "IV state not known: the ATM IV percentile is not given"
    high = pct >= thr
    return high, f"IV {'high' if high else 'low'}: ATM IV percentile {pct:g} vs your threshold {thr:g}"


def _facts(vol: Mapping[str, Any]) -> str:
    parts = []
    for k, label in (("atm_iv", "ATM IV"), ("hv", "HV"), ("iv_minus_hv", "IV - HV"), ("skew", "skew"), ("india_vix", "India VIX")):
        v = _f(vol.get(k))
        parts.append(f"{label} {v:g}" if v is not None else f"{label} not given")
    return "; ".join(parts)


def fit(inp: FitInput) -> dict:
    """The FitResult: {view, iv_state, dte, event, facts, structures: [...], left_out: [...]} (JSON-ready)."""
    st, ch = inp.settings, inp.chain
    direction, decided_by = decide_view(inp.view)
    iv_high, iv_line = _iv_view(inp.vol, st.iv_high_threshold)
    sessions = ch.get("sessions_to_expiry")
    bucket = dte_bucket(sessions)
    spot = _f(ch.get("underlying_ltp"))
    expiry = _as_date(ch.get("expiry"))
    t = OB.years_left(expiry, inp.as_of) if expiry else None
    event = inp.event_before_expiry
    head = {"view": {"direction": direction, "decided_by": decided_by},
            "iv_state": {"high": iv_high, "percentile": _f(inp.vol.get("atm_iv_percentile")), "threshold": st.iv_high_threshold,
                         "line": iv_line},
            "dte": {"sessions": sessions, "bucket": bucket, "expiry": ch.get("expiry")},
            "event_before_expiry": event, "facts": _facts(inp.vol), "lots": st.lots, "structures": [], "left_out": []}
    if direction is None:
        head["left_out"] = [{"structure": "all", "reason": decided_by}]
        return head
    rows = ch.get("rows") or []
    lot = ch.get("lot_size")
    if spot is None or not rows or not isinstance(lot, int) or lot <= 0:
        head["left_out"] = [{"structure": "all", "reason": "the option chain (price, strikes or lot size) is not given"}]
        return head
    lv = M.Levels(strikes=sorted(float(r["strike"]) for r in rows), spot=spot, invalidation=inp.levels.invalidation,
                  area_low=inp.levels.area_low, area_high=inp.levels.area_high, projection=inp.levels.projection,
                  range_low=inp.levels.range_low, range_high=inp.levels.range_high, strike_rule=st.strike_rule,
                  width=st.spread_width)
    allowed = [M.canonical(n) for n in (st.allowed_structures.get(bucket) or [])] if bucket else []
    allowed = [n for n in allowed if n] or list(M.HEDGED_CREDIT)      # owner rule: hedged net-credit by default
    ranked: list[dict[str, Any]] = []
    left: list[dict[str, Any]] = []
    for s in M.METHOD:
        if s.direction != direction:
            continue
        hedged = s.name in M.HEDGED_CREDIT                  # IV changes the credit, never a hedged credit structure
        if iv_high is not None and s.iv_high != iv_high and not hedged:
            left.append({"structure": s.name, "reason": f"suits IV {'high' if s.iv_high else 'low'}; {iv_line}"})
            continue
        if s.name not in allowed:
            left.append({"structure": s.name, "reason": f"not in your allowed structures for {bucket} DTE" if bucket and
                         st.allowed_structures.get(bucket) else "not a hedged net-credit structure (owner rule)"})
            continue
        try:
            legs = price_legs(s.build(lv), ch, lot_size=lot, t=t)
        except M.NotBuilt as exc:
            left.append({"structure": s.name, "reason": str(exc)})
            continue
        event_fit = not (event is True and s.short_premium)
        iv_fit = iv_high is not None and s.iv_high == iv_high
        matches = 1 + (1 if iv_fit else 0) + (1 if event_fit else 0)
        met = metrics(legs, spot=spot, as_of=inp.as_of, t=t, atm_iv_pct=_f(inp.vol.get("atm_iv")),
                      invalidation=inp.levels.invalidation, lots=st.lots)
        if hedged and met["net_per_lot"] <= 0:
            left.append({"structure": s.name, "reason": "no net credit at these strikes (owner rule: hedged net credit only)"})
            continue
        why = [decided_by]
        for g in legs:
            why.append(f"{g['direction']} {g['option_type']} {g['strike']:g}{' x' + str(g['lots']) if g['lots'] > 1 else ''}: "
                       f"{g['role']}; {g['strike'] - spot:+g} points from price")
        why.append(iv_line + f" ({head['facts']})" + ("; IV changes the credit, not the structure" if hedged and not iv_fit else ""))
        if bucket:
            gk = met["greeks_per_lot"] or {}
            why.append(f"{sessions} session(s) to expiry ({bucket} DTE)" +
                       (f"; theta {gk['theta']:+.2f} / day, gamma {gk['gamma']:+.4f} per lot" if gk else ""))
        why.append("event before expiry: " + ("not given" if event is None else "yes" if event else "no") +
                   ("; short premium should expire before a known event" if not event_fit else ""))
        if met["expected_move"] is not None:
            for name, d in met["sold_distance"].items():
                side = "outside" if abs(d["from_price"]) > met["expected_move"] else "inside"
                why.append(f"sold {name} is {abs(d['from_price']):g} points away; expected move +-{met['expected_move']:g} ({side})")
        if st.lots is None:
            why.append("lots not set in your settings: totals not shown")
        ranked.append({"structure": s.name, "legs": [{k: g[k] for k in ("direction", "option_type", "strike", "premium", "lots", "lot_size", "expiry", "iv")}
                                                      for g in legs],
                       "why": why, "metrics": met, "matches": matches, "views": 3,
                       "short_premium": s.short_premium})
    ranked.sort(key=lambda r: -r["matches"])            # stable: ties keep the method's order
    if st.top_n:
        left += [{"structure": r["structure"], "reason": f"beyond your top {st.top_n}"} for r in ranked[st.top_n:]]
        ranked = ranked[:st.top_n]
    head["structures"], head["left_out"] = ranked, left
    return head
