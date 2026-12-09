"""Owner rule (vision prompt v1.9): option_fit offers only hedged, net-credit option-selling structures by default - bull put
spread (up), bear call spread (down), iron condor / iron butterfly (no direction). IV changes the strike distance and the
credit, never the structure. Synthetic chain only (no market data)."""
from __future__ import annotations

import pytest

from app.option_fit import method as M
from app.option_fit.fit import FitSettings, fit
from tests.test_option_fit import _inp, names

DEFAULT = FitSettings(lots=2, spread_width=20.0)          # nothing listed by the owner for any DTE bucket


def _hedged(legs) -> bool:
    """Every sold option has a bought option of the same type further out of the money."""
    for g in legs:
        if g["direction"] != "SELL":
            continue
        put = g["option_type"] in ("PE", "PUT", "put")
        if not any(b["direction"] == "BUY" and b["option_type"] == g["option_type"] and
                   (b["strike"] < g["strike"] if put else b["strike"] > g["strike"]) for b in legs):
            return False
    return True


@pytest.mark.parametrize("side,want", [
    (M.UP, ["Bull Put Spread"]), (M.DOWN, ["Bear Call Spread"]), (M.NONE, ["Iron Condor", "Iron Butterfly"])])
@pytest.mark.parametrize("pct", [70.0, 30.0])
def test_default_set_is_hedged_net_credit_whatever_the_iv(side, want, pct):
    lv = None
    if side == M.DOWN:
        from app.option_fit.fit import ReadLevels
        lv = ReadLevels(invalidation=1045.0, area_low=1025.0, area_high=1040.0, projection=960.0)
    res = fit(_inp(side=side, pct=pct, settings=DEFAULT, levels=lv))
    assert names(res) == want, res["left_out"]
    for s in res["structures"]:
        assert s["metrics"]["net_per_lot"] > 0 and _hedged(s["legs"]), s
        assert s["metrics"]["unlimited_loss"] is False
        if pct < 50:
            assert any("IV changes the credit, not the structure" in w for w in s["why"])
    left = {x["structure"]: x["reason"] for x in res["left_out"]}
    for s in M.METHOD:
        if s.direction == side and s.name not in M.HEDGED_CREDIT:
            assert s.name in left and ("hedged net-credit" in left[s.name] or "suits IV" in left[s.name])


def test_never_naked_debit_ratio_ladder_or_risk_reversal_by_default():
    offered = set()
    for side in M.DIRECTIONS:
        for pct in (70.0, 30.0):
            offered |= set(names(fit(_inp(side=side, pct=pct, settings=DEFAULT))))
    assert offered <= set(M.HEDGED_CREDIT)
    assert not offered & {"Short Put", "Short Call", "Short Straddle", "Short Strangle", "Long Call", "Long Put",
                          "Bull Call Spread", "Bear Put Spread", "Put Ratio Spread", "Call Ratio Spread", "Put Ladder",
                          "Call Ladder", "Bullish Risk Reversal", "Bearish Risk Reversal"}


def test_the_owners_own_list_still_decides_per_bucket():
    st = FitSettings(spread_width=20.0, allowed_structures={"2+": ["Iron Condor"]})
    assert names(fit(_inp(side=M.NONE, sessions=4, settings=st))) == ["Iron Condor"]
    assert names(fit(_inp(side=M.NONE, sessions=1, settings=st))) == ["Iron Condor", "Iron Butterfly"]   # 1 DTE: default


def test_a_hedged_structure_without_net_credit_is_left_out(monkeypatch):
    real = M.BY_NAME["Bull Put Spread"].build
    swapped = M.Structure("Bull Put Spread", M.UP, True, True,
                          lambda lv: [M.LegSpec(**{**g.__dict__, "action": "BUY" if g.action == "SELL" else "SELL"})
                                      for g in real(lv)])
    monkeypatch.setattr(M, "METHOD", tuple(swapped if s.name == "Bull Put Spread" else s for s in M.METHOD))
    res = fit(_inp(settings=DEFAULT))
    assert names(res) == []
    assert {"structure": "Bull Put Spread",
            "reason": "no net credit at these strikes (owner rule: hedged net credit only)"} in res["left_out"]
