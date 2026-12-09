"""OPT-FIT P1: option_fit from synthetic readings (order OPT-FIT v2 section 6; order 16 points 6-8). Pure: no database,
clock or network. Prices come from the platform's Black-Scholes on a synthetic chain (no market data)."""
from __future__ import annotations

import math
from datetime import UTC, date, datetime

import pytest

from app.core.config import RISK_FREE_RATE
from app.option_chain.greeks import BSInputs, black_scholes
from app.option_chain.models import OptionType
from app.option_fit import method as M
from app.option_fit.check import cross_check
from app.option_fit.fit import FitInput, FitSettings, ReadLevels, View, decide_view, dte_bucket, fit, settings_from
from app.option_fit.vision import fit_input, pick_plan, scale, side_of
from app.options_builder import catalog
from app.options_builder import model as OB


# The method's full catalogue, listed as the owner's own allowed structures for every DTE bucket: these tests cover the
# whole method; the default (nothing listed) is the owner's hedged net-credit set, tested in test_option_fit_hedged.py.
ALL = {b: [s.name for s in M.METHOD] for b in ("0", "1", "2+")}


def _S(**k):
    return FitSettings(**{"allowed_structures": ALL, **k})

AS_OF = datetime(2030, 1, 7, 5, 0, tzinfo=UTC)          # a Monday morning IST
EXPIRY = date(2030, 1, 17)
SPOT = 1000.0
SIGMA = 0.30
LOT = 50


def _chain(sessions=3, spot=SPOT, iv=SIGMA, step=10.0, n=20, quoted_iv=True):
    t = OB.years_left(EXPIRY, AS_OF)
    rows = []
    for i in range(-n, n + 1):
        k = spot + i * step
        side = {}
        for right, ot in (("call", OptionType.CALL), ("put", OptionType.PUT)):
            p = round(black_scholes(BSInputs(spot, k, t, RISK_FREE_RATE, iv, ot)).theoretical_price, 2)
            p = max(p, 0.5)
            side[right] = {"bid": round(p - 0.25, 2), "ask": round(p + 0.25, 2), "ltp": p, "iv": iv * 100 if quoted_iv else None}
        rows.append({"strike": k, **side})
    return {"underlying_ltp": spot, "expiry": EXPIRY.isoformat(), "lot_size": LOT, "sessions_to_expiry": sessions, "rows": rows}


def _inp(side=M.UP, pct=70.0, sessions=3, event=False, settings=None, levels=None, ready=True, prim=None, alt=None):
    lv = levels or ReadLevels(invalidation=955.0, area_low=960.0, area_high=975.0, projection=1040.0,
                              range_low=965.0, range_high=1035.0)
    return FitInput(view=View(side=side, ready=ready, primary_dir=prim, alternate_dir=alt), levels=lv,
                    chain=_chain(sessions), vol={"atm_iv": 14.0, "atm_iv_percentile": pct, "hv": 12.0, "iv_minus_hv": 2.0,
                                                 "skew": 1.5, "india_vix": 13.0},
                    event_before_expiry=event, settings=settings or _S(lots=2, spread_width=20.0), as_of=AS_OF)


def names(res):
    return [s["structure"] for s in res["structures"]]


# ------------------------------------------------------------------ the method table: direction x IV
@pytest.mark.parametrize("side,pct,want", [
    (M.UP, 70, ["Short Put", "Bull Put Spread", "Call Spread vs Put", "Bullish Risk Reversal", "Put Ratio Spread", "Put Ladder"]),
    (M.UP, 30, ["Long Call", "Bull Call Spread", "Bull Put Spread"]),
    (M.DOWN, 70, ["Short Call", "Bear Call Spread", "Put Spread vs Call", "Bearish Risk Reversal", "Call Ratio Spread", "Call Ladder"]),
    (M.DOWN, 30, ["Long Put", "Bear Put Spread", "Bear Call Spread"]),
    (M.NONE, 70, ["Short Straddle", "Short Strangle", "Iron Condor", "Iron Butterfly", "Butterfly"]),
    (M.NONE, 30, ["Long Straddle", "Long Strangle", "Iron Condor", "Iron Butterfly"]),
])
def test_direction_x_iv_gives_the_method_cell(side, pct, want):
    lv = None
    if side == M.DOWN:       # a down reading: invalidation and the seller area above price, projection below
        lv = ReadLevels(invalidation=1045.0, area_low=1025.0, area_high=1040.0, projection=960.0)
    res = fit(_inp(side=side, pct=pct, levels=lv))
    assert names(res) == want, res["left_out"]
    hedged = set(M.HEDGED_CREDIT)          # owner rule: IV changes their credit, never removes them; the IV view is not matched
    assert all(s["matches"] == (2 if s["structure"] in hedged and pct < 50 else 3) and s["views"] == 3 for s in res["structures"])
    other = {s.name for s in M.METHOD if s.direction == side} - set(want)
    assert {x["structure"] for x in res["left_out"]} == other           # the other IV state, each with its reason
    assert all("suits IV" in x["reason"] for x in res["left_out"])


def test_iv_threshold_is_the_owners_setting_and_unknown_iv_keeps_both():
    assert fit(_inp(pct=55, settings=_S(spread_width=20.0, iv_high_threshold=60)))["iv_state"]["high"] is False
    assert fit(_inp(pct=50, settings=_S(spread_width=20.0)))["iv_state"]["high"] is True       # OF-Q2: >= 50
    res = fit(_inp(pct=None))
    assert res["iv_state"]["high"] is None and "not given" in res["iv_state"]["line"]
    assert set(names(res)) == {s.name for s in M.METHOD if s.direction == M.UP}
    assert all(s["matches"] == 2 for s in res["structures"])          # the IV view never counts as matched


# ------------------------------------------------------------------ direction view
def test_view_rules():
    assert decide_view(View(side=M.UP))[0] == M.UP
    assert decide_view(View(side=M.NONE))[0] == M.NONE
    d, why = decide_view(View(side=M.UP, ready=False, primary_dir=M.UP, alternate_dir=M.DOWN))
    assert d == M.NONE and "opposite" in why
    assert decide_view(View(side=M.UP, ready=True, primary_dir=M.UP, alternate_dir=M.DOWN))[0] == M.UP
    assert decide_view(View(side=M.UP, ready=False, primary_dir=M.UP, alternate_dir=M.UP))[0] == M.UP
    res = fit(_inp(side=None))
    assert res["view"]["direction"] is None and res["structures"] == []
    assert res["left_out"] == [{"structure": "all", "reason": "no direction view: the reading gives no plan side"}]
    res = fit(_inp(side=M.UP, ready=False, prim=M.UP, alt=M.DOWN, pct=70))
    assert res["view"]["direction"] == M.NONE and "Short Straddle" in names(res)


# ------------------------------------------------------------------ strikes from the reading's levels
def _legs(res, name):
    s = next(x for x in res["structures"] if x["structure"] == name)
    return [(g["direction"], g["option_type"], g["strike"], g["lots"]) for g in s["legs"]]


def test_credit_strike_rule_and_hedge_width():
    beyond = fit(_inp())                                                  # OF-Q3 default: first listed strike below 955
    assert _legs(beyond, "Bull Put Spread") == [("SELL", "PE", 950.0, 1), ("BUY", "PE", 930.0, 1)]
    at = fit(_inp(settings=_S(spread_width=20.0, strike_rule="invalidation")))
    assert _legs(at, "Short Put") == [("SELL", "PE", 950.0, 1)]          # 950 and 960 equally near 955: the lower one
    dn = fit(_inp(side=M.DOWN, settings=_S(spread_width=20.0, strike_rule="invalidation"),
                  levels=ReadLevels(invalidation=1045.0, area_low=1025.0, area_high=1040.0, projection=960.0)))
    assert _legs(dn, "Short Call") == [("SELL", "CE", 1050.0, 1)]       # a tie for a sold call: the higher one
    edge = fit(_inp(settings=_S(spread_width=30.0, strike_rule="area_edge")))
    assert _legs(edge, "Bull Put Spread") == [("SELL", "PE", 960.0, 1), ("BUY", "PE", 930.0, 1)]
    assert _legs(beyond, "Put Ratio Spread") == [("BUY", "PE", 970.0, 1), ("SELL", "PE", 950.0, 2)]
    assert _legs(beyond, "Put Ladder") == [("BUY", "PE", 970.0, 1), ("SELL", "PE", 950.0, 1), ("SELL", "PE", 930.0, 1)]
    why = next(x for x in beyond["structures"] if x["structure"] == "Bull Put Spread")["why"]
    assert any("first listed strike below the invalidation 955" in w for w in why)
    assert any("20 points below 950 (your spread width)" in w for w in why)


def test_debit_strikes_at_area_and_projection_and_range_edges():
    low = fit(_inp(pct=30))
    # the area edge nearer the price is 975; 970 and 980 are equally near: the lower one
    assert _legs(low, "Bull Call Spread") == [("BUY", "CE", 970.0, 1), ("SELL", "CE", 1040.0, 1)]
    assert _legs(low, "Long Call") == [("BUY", "CE", 970.0, 1)]
    rng = fit(_inp(side=M.NONE, pct=70))
    # range 965-1035: ties go to the strike further from the price (960, 1040)
    assert _legs(rng, "Short Strangle") == [("SELL", "CE", 1040.0, 1), ("SELL", "PE", 960.0, 1)]
    assert _legs(rng, "Iron Condor") == [("SELL", "CE", 1040.0, 1), ("SELL", "PE", 960.0, 1),
                                          ("BUY", "CE", 1060.0, 1), ("BUY", "PE", 940.0, 1)]
    assert _legs(rng, "Butterfly") == [("BUY", "CE", 980.0, 1), ("SELL", "CE", 1000.0, 2), ("BUY", "CE", 1020.0, 1)]


def test_missing_levels_and_settings_are_left_out_with_the_reason():
    res = fit(_inp(settings=_S(lots=2)))                       # no spread width
    reasons = {x["structure"]: x["reason"] for x in res["left_out"]}
    assert reasons["Bull Put Spread"] == "the spread width (your setting) not given"
    assert "Short Put" in names(res)
    res = fit(_inp(pct=30, levels=ReadLevels(area_low=960.0, area_high=975.0)))
    assert {x["structure"]: x["reason"] for x in res["left_out"]}["Bull Call Spread"] == "a projection not given"
    res = fit(_inp(levels=ReadLevels(invalidation=1010.0, area_low=960.0, area_high=975.0)))
    assert "is not below the price" in {x["structure"]: x["reason"] for x in res["left_out"]}["Short Put"]
    res = fit(_inp(side=M.NONE, levels=ReadLevels()))
    assert {x["structure"]: x["reason"] for x in res["left_out"]}["Short Strangle"] == "the range edges not given"
    assert "Short Straddle" in names(res)
    no_chain = _inp()
    no_chain = FitInput(**{**no_chain.__dict__, "chain": {}})
    assert fit(no_chain)["left_out"][0]["reason"].startswith("the option chain")


# ------------------------------------------------------------------ DTE, events, ranking
def test_allowed_structures_per_dte_bucket_and_top_n():
    assert [dte_bucket(x) for x in (0, 1, 2, 5, None, -1)] == ["0", "1", "2+", "2+", None, None]
    st = _S(spread_width=20.0, allowed_structures={"0": ["Bull Put Spread"], "2+": ["short put", "Iron Condor"]})
    assert names(fit(_inp(sessions=0, settings=st))) == ["Bull Put Spread"]
    assert names(fit(_inp(sessions=4, settings=st))) == ["Short Put"]
    assert names(fit(_inp(sessions=1, settings=st))) == ["Bull Put Spread"]  # nothing set for 1 DTE = the hedged credit set
    left = {x["structure"]: x["reason"] for x in fit(_inp(sessions=0, settings=st))["left_out"]}
    assert left["Short Put"] == "not in your allowed structures for 0 DTE"
    top = fit(_inp(settings=_S(spread_width=20.0, top_n=2)))
    assert names(top) == ["Short Put", "Bull Put Spread"]
    assert {"structure": "Put Ladder", "reason": "beyond your top 2"} in top["left_out"]


def test_event_before_expiry_lowers_short_premium_matches_only():
    res = fit(_inp(side=M.NONE, pct=70, event=True))
    assert all(s["matches"] == 2 for s in res["structures"])            # all short premium
    assert any("short premium should expire before a known event" in w for w in res["structures"][0]["why"])
    res = fit(_inp(pct=30, event=True))
    assert all(s["matches"] == 3 for s in res["structures"] if not s["short_premium"])   # long premium keeps the event
    assert fit(_inp(event=None))["structures"][0]["matches"] == 3
    assert any(w == "event before expiry: not given" for w in fit(_inp(event=None))["structures"][0]["why"])


# ------------------------------------------------------------------ numbers
def test_bull_put_spread_metrics_and_lots_from_settings():
    res = fit(_inp())
    s = next(x for x in res["structures"] if x["structure"] == "Bull Put Spread")
    sold, bought = s["legs"][0]["premium"], s["legs"][1]["premium"]
    rows = {r["strike"]: r for r in _chain()["rows"]}
    assert sold == rows[950.0]["put"]["bid"] and bought == rows[930.0]["put"]["ask"]   # bid sold, ask bought
    m = s["metrics"]
    credit = (sold - bought) * LOT
    assert m["net_per_lot"] == round(credit, 2)
    assert m["max_profit_per_lot"] == pytest.approx(credit, abs=0.01)
    assert m["max_loss_per_lot"] == pytest.approx(credit - 20 * LOT, abs=0.01)
    assert m["breakevens"] == [pytest.approx(950 - (sold - bought), abs=0.01)]
    assert m["lots"] == 2 and m["net_total"] == round(credit * 2, 2)
    t = OB.years_left(EXPIRY, AS_OF)
    d2 = (math.log(SPOT / 950) + (RISK_FREE_RATE - 0.5 * SIGMA ** 2) * t) / (SIGMA * math.sqrt(t))
    assert m["prob_itm_sold"]["PE 950"] == pytest.approx(0.5 * (1 + math.erf(-d2 / math.sqrt(2))), abs=0.01)
    assert m["expected_move"] == pytest.approx(SPOT * 0.14 * math.sqrt(t), abs=0.01)      # from the ATM IV fact (14)
    assert m["sold_distance"]["PE 950"] == {"from_price": -50.0, "from_invalidation": -5.0}
    assert m["greeks_per_lot"]["theta"] > 0 and m["margin"] is None
    short = next(x for x in res["structures"] if x["structure"] == "Short Put")["metrics"]
    assert short["unlimited_loss"] is False and short["max_loss_per_lot"] < 0      # a put's loss stops at 0
    unset = fit(_inp(settings=_S(spread_width=20.0)))["structures"][0]
    assert unset["metrics"]["lots"] is None and unset["metrics"]["net_total"] is None
    assert "lots not set in your settings: totals not shown" in unset["why"]


def test_prob_itm_helper():
    t = 0.05
    assert OB.prob_itm("CE", 1000, 1000, 0.2, t) + OB.prob_itm("PE", 1000, 1000, 0.2, t) == pytest.approx(1.0)
    assert OB.prob_itm("PE", 900, 1000, 0.2, t) < 0.1
    assert OB.prob_itm("CE", 900, 1000, 0.0, t) is None and OB.prob_itm("CE", 900, 1000, 0.2, 0) is None


def test_pure_and_repeatable():
    a, b = fit(_inp()), fit(_inp())
    assert a == b
    import inspect

    from app.option_fit import check, method, vision
    from app.option_fit import fit as F
    for mod in (check, F, method, vision):
        src = inspect.getsource(mod)
        assert ".now(" not in src and "today(" not in src and "AsyncSession" not in src and "httpx" not in src


# ------------------------------------------------------------------ catalog additions
def test_catalog_has_the_method_templates():
    assert catalog.CATALOG["Call Spread vs Put"]["legs"] == [("BUY", "CE", 0, 1, 0), ("SELL", "CE", 1, 1, 0), ("SELL", "PE", -1, 1, 0)]
    assert catalog.CATALOG["Put Spread vs Call"]["legs"] == [("BUY", "PE", 0, 1, 0), ("SELL", "PE", -1, 1, 0), ("SELL", "CE", 1, 1, 0)]
    assert len(catalog.CATALOG) == 40


# ------------------------------------------------------------------ the vision decision as input
ANSWER = {
    "last": {"bar": 99, "price": 1000.0},
    "readings": [{"name": "R1", "direction": "up"}, {"name": "R2", "direction": "down"}],
    "decision": {"action": "TRADE_NOW", "plan_ref": "A", "confidence_pct": 60},
    "q": {"Q4": {"status": "READY"}, "plan_invalidation": {"price": 940.0}, "Q6": [{"price": 1050.0}],
          "plans": [
              {"type": "A", "side": "long", "area": {"low": 960.0, "high": 975.0}, "invalidation": {"price": 955.0},
               "projections": [{"price": 1040.0}], "Q4_status": "READY", "option": None},
              {"type": "B", "side": "short", "area": {"low": 1030.0, "high": 1045.0}, "invalidation": 1050.0,
               "projections": [], "Q4_status": "WAIT", "option": None}]},
}


def test_vision_adapter_reads_the_plan_fields():
    assert [side_of(x) for x in ("long", "Bullish", "buyer area", "SELL", "range", "", None, "maybe")] == \
        [M.UP, M.UP, M.UP, M.DOWN, M.NONE, None, None, None]
    assert pick_plan(ANSWER)[0] == 0
    assert pick_plan({**ANSWER, "decision": {"plan_ref": "B"}})[0] == 1
    inp, idx = fit_input(ANSWER, chain=_chain(), settings=_S(spread_width=20.0), as_of=AS_OF)
    assert idx == 0 and inp.view.side == M.UP and inp.view.ready is True
    assert (inp.view.primary_dir, inp.view.alternate_dir) == (M.UP, M.DOWN)
    assert inp.levels == ReadLevels(invalidation=955.0, area_low=960.0, area_high=975.0, projection=1040.0,
                                    range_low=960.0, range_high=1045.0)
    b, _ = fit_input(ANSWER, chain=_chain(), settings=_S(), as_of=AS_OF, plan_index=1)
    assert b.view.side == M.DOWN and b.view.ready is False and b.levels.invalidation == 1050.0
    assert b.levels.projection == 1050.0                                 # no plan projection -> Q6's first
    nothing = {"q": {"plans": []}}
    n, idx = fit_input(nothing, chain=_chain(), settings=_S(), as_of=AS_OF)
    assert idx is None and n.view.side is None and fit(n)["structures"] == []
    ev, _ = fit_input(ANSWER, chain={**_chain(), "events": ["policy"]}, settings=_S(), as_of=AS_OF)
    assert ev.event_before_expiry is True
    assert fit_input(ANSWER, chain={**_chain(), "events": []}, settings=_S(), as_of=AS_OF)[0].event_before_expiry is False
    assert fit_input(ANSWER, chain=_chain(), settings=_S(), as_of=AS_OF)[0].event_before_expiry is None


def test_trade_instrument_levels_by_the_ratio_of_last_prices():
    lv = ReadLevels(invalidation=955.0, area_low=960.0, area_high=975.0, projection=1040.0)
    s = scale(lv, 1000.0, 3300.0)
    assert (s.invalidation, s.area_low, s.projection, s.range_low) == (3151.5, 3168.0, 3432.0, None)
    assert scale(lv, None, 3300.0) == ReadLevels()


def test_settings_from_stored_values():
    s = settings_from({"lots": 3, "iv_high_threshold": 65, "strike_rule": "Area edge", "spread_width": 100,
                       "allowed_structures": {"0 DTE": ["Iron Condor"], "2": ["Short Put"], "x": ["y"]}})
    assert (s.lots, s.iv_high_threshold, s.strike_rule, s.spread_width) == (3, 65.0, "area_edge", 100.0)
    assert s.allowed_structures == {"0": ["Iron Condor"], "2+": ["Short Put"]}
    d = settings_from(None)
    assert (d.lots, d.iv_high_threshold, d.strike_rule, d.spread_width) == (None, 50.0, "beyond", None)
    assert settings_from({"strike_rule": "weird", "lots": 0}).strike_rule == "beyond"


# ------------------------------------------------------------------ cross-check (order 16 point 7)
def _vision_option(res, name, **over):
    s = next(x for x in res["structures"] if x["structure"] == name)
    m = s["metrics"]
    o = {"structure": name, "legs": [{"action": g["direction"], "type": g["option_type"], "strike": g["strike"],
                                       "price": g["premium"]} for g in s["legs"]],
         "net_per_lot": m["net_per_lot"], "max_profit": m["max_profit_per_lot"], "max_loss": m["max_loss_per_lot"],
         "breakeven": m["breakevens"], "lots": 99}
    o.update(over)
    return o


def test_cross_check_pass_method_mismatch_calc_mismatch():
    res = fit(_inp())
    ok = cross_check(_vision_option(res, "Bull Put Spread"), res)
    assert ok["method_ok"] and ok["calc_ok"] and ok["approve"] == "vision" and ok["approve_structure"] == "Bull Put Spread"
    alias = cross_check(_vision_option(res, "Bull Put Spread", structure="put credit spread"), res)
    assert alias["approve"] == "vision"
    wrong = cross_check({**_vision_option(res, "Bull Put Spread"), "structure": "Long Call"}, res)
    assert not wrong["method_ok"] and "not in option_fit's fitting set" in wrong["method_mismatch"]
    assert wrong["approve"] == "option_fit_top" and wrong["approve_structure"] == "Short Put"
    strikes = _vision_option(res, "Bull Put Spread")
    strikes["legs"][0]["strike"] = 960.0
    s = cross_check(strikes, res)
    assert not s["method_ok"] and "strikes differ" in s["method_mismatch"] and s["approve"] == "option_fit_top"
    calc = cross_check(_vision_option(res, "Bull Put Spread", net_per_lot=123456.0, breakeven=[900.0]), res)
    assert calc["method_ok"] and not calc["calc_ok"] and calc["approve"] == "option_fit_top"
    assert any(x.startswith("net per lot: vision 123456") for x in calc["calc_mismatch"])
    assert any(x.startswith("breakeven:") for x in calc["calc_mismatch"])
    none = cross_check(None, res)
    assert none["method_mismatch"] == "the vision gave no option trade" and none["approve"] == "option_fit_top"
    assert cross_check(None, fit(_inp(side=None)))["approve"] is None


def test_parity_ratio_leg_listed_once():
    res = fit(_inp())
    o = _vision_option(res, "Put Ratio Spread")
    assert len(o["legs"]) == 2 and cross_check(o, res)["method_ok"]
