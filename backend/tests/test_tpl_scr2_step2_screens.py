"""TPL-SCR-2 Step 2 (screens): the merges the Step 0 audit found exact, applied to the Find setups library.

* Top / bottom reversal = one two-sided screen (the bottom side's text is the top side's through `mirror.mirror`); the
  VWAP break is two-sided (its short side is generated the same way); the Turbo ids fold into the day-extreme breakout
  screen on 1-minute bars with the higher-timeframe trend check off; the diagonal "five waves complete" ids fold into
  the impulse screen with a wave-form setting whose default (impulse) keeps its own matches.
* 15 two-sided screens renamed; the starters are builder examples, out of the library; the value screens have their
  own setup group. 101 filed screens -> 95.
* Every id the library resolved before (fixtures/tpl_scr2_screens_before.json, recorded on origin/main) resolves to the
  same text (parameters inlined), timeframe, direction and the same matches on the same bars, in the confluence view
  (`library.resolve_ref`) and in the builder (`stages.library_source`).
"""
from __future__ import annotations

import hashlib
import json
import warnings
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

import app.main  # noqa: F401 - registers every template source
from app.quality.lookahead import synthetic_bars
from app.screener import fib_ew_scanners as fes
from app.screener import intraday as itd
from app.screener import library as lib
from app.screener import merged as mg
from app.screener import nodes as n
from app.screener import pa_scanners as pas
from app.screener import stages as st
from app.screener import taxonomy as tx
from app.screener.mirror import mirror
from app.screener.parser import parse
from app.screener.runtime import SymbolData, evaluate, resample

TAX = tx.load()
FILED = {s.id: s for s in TAX.screens}
BEFORE: dict[str, Any] = json.loads((Path(__file__).parent / "fixtures" / "tpl_scr2_screens_before.json").read_text(encoding="utf-8"))["ids"]
DAY_EXTREME = "breakouts.intraday_5m_day_extreme"
FIVE_WAVES = "fib_ew.impulse_down_done"
# The two screens whose default became Side both (SCR-CLEAN-Q3: Side long gives the old long screen's result)
NOW_BOTH = ("intraday.bottom_reversal", "intraday.vwap_break")
RENAMED = ("fib_ew.zigzag_c_up", "fib_ew.wave3_up", "fib_ew.cluster_up", "fib_ew.impulse_down_done", "pa.fault_low", "pa.double_low",
           "pa.trap_low", "pa.climax_low", "pa.missing_link_up", "pa.baston_up", "pa.trigger_up", "pa.outside_up", "pa.hammer",
           "pa.two_bar_up", "pa.inverse_head_shoulders")


def _bars(tf: str, seed: int) -> SymbolData:
    if tf == "1d":
        return SymbolData("S", {"1d": synthetic_bars(700, tf="1d", seed=seed)})
    if tf == "1w":
        daily = synthetic_bars(2400, tf="1d", seed=seed)
        return SymbolData("S", {"1d": daily, "1w": resample(daily, "1d", "1w")})
    minutes = {"1m": 1, "5m": 5, "15m": 15, "1h": 60}[tf]
    return SymbolData("S", {tf: synthetic_bars(4000 if minutes < 15 else 2000, tf=f"{minutes}m", seed=seed)})


def _param_names(node: Any) -> list[str]:
    if isinstance(node, dict):
        return ([node["name"]] if node.get("k") == "Param" else []) + [p for v in node.values() for p in _param_names(v)]
    if isinstance(node, list):
        return [p for v in node for p in _param_names(v)]
    return []


def _matches(text: str, tf: str, params: dict[str, Any], seed: int) -> str:
    """The fixture's form: "count:sha256 prefix" of the match array (or the error class)."""
    ast = parse(text)
    values = {**params, **{u: 1.0 for u in set(_param_names(n.to_json(ast))) - set(params)}}   # a Not set value: 1, as recorded
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            got = evaluate(ast, _bars(tf, seed), base_tf=tf, params=values)
    except Exception as exc:  # noqa: BLE001 - the same failure before and after is parity too
        return type(exc).__name__
    if not isinstance(got, pd.Series):
        return repr(got)
    a = got.fillna(0).astype(bool).to_numpy()
    return f"{int(a.sum())}:{hashlib.sha256(a.tobytes()).hexdigest()[:16]}"


def _inlined(text: str, params: dict[str, Any]) -> str:
    return n.to_text(lib.inline_params(parse(text), params))


# ------------------------------------------------------------------------------------------------------------ every old id
@pytest.mark.parametrize("ref", sorted(BEFORE))
def test_every_id_resolves_as_before(ref):
    was = BEFORE[ref]
    settings = {"side": "long"} if ref in NOW_BOTH else None
    got, why = lib.resolve_ref(ref, TAX, settings=settings)
    if was["resolve"] is None:
        assert got is None                                                 # no mirror before, none now (never a new guess)
    else:
        assert got is not None, why
        assert (got.base_tf, _inlined(got.text, got.params), got.direction) == (was["resolve"]["base_tf"], was["resolve"]["text"],
                                                                                 was["resolve"]["direction"])
        assert [_matches(got.text, got.base_tf, got.params, seed) for seed in (1, 2)] == was["resolve"]["matches"]
    found, why = st.library_source(ref, settings)
    if was["stages"] is None:
        # two generated mirrors the builder could not open are now short sides it opens (the same text as the library's)
        assert found is None or ref in ("intraday.bottom_reversal.short", "intraday.vwap_break.short"), ref
        if found is not None:
            assert _inlined(found[0], found[2]) == was["resolve"]["text"] and found[1] == was["resolve"]["base_tf"]
    else:
        assert found is not None, why
        assert (_inlined(found[0], found[2]), found[1]) == (was["stages"]["text"], was["stages"]["base_tf"])


def test_the_fixture_covers_every_old_and_folded_id():
    folded = {"intraday.top_reversal", "intraday.turbo_breakup", "intraday.turbo_breakdown", "fib_ew.diagonal_down_done",
              "fib_ew.diagonal_up_done", "starter.momentum", "starter.oversold", "starter.daily_trend"}
    assert folded <= set(BEFORE)
    assert {a for a in mg.ALIASES if a != "intraday.vwap_break_down"} <= set(BEFORE)     # the one new id is the VWAP short side


# ------------------------------------------------------------------------------------------------------------ counts
def test_library_count_and_filing():
    assert len(TAX.screens) == 95                       # 101 - 3 starters - top reversal, Turbo, diagonal five waves
    assert {s.id for s in TAX.examples} == {"starter.momentum", "starter.oversold", "starter.daily_trend"}
    assert not {s.id for s in TAX.examples} & set(FILED)
    assert tx.lint() == [] and tx.coverage_problems() == []
    for gone in ("intraday.top_reversal", "intraday.turbo_breakup", "fib_ew.diagonal_down_done"):
        assert gone not in FILED and gone in mg.FOLDED
    body = tx.payload(TAX)
    assert body["total"] == 95 and len(body["screens"]) == 95 and len(body["examples"]) == 3
    assert sum(sum(row.values()) for row in body["matrix"].values()) == 95      # examples are not counted anywhere


def test_value_screens_have_their_own_group():
    value = [s.id for s in TAX.screens if s.setup == "value"]
    assert sorted(value) == ["legends.graham_net_net", "legends.graham_number_value", "legends.greenblatt_yield_and_return"]
    assert next(s for s in TAX.setups if s.id == "value").label == "Value (fundamentals)"


def test_two_sided_names():
    for ident in (*RENAMED, *NOW_BOTH):
        assert (FILED[ident].name, FILED[ident].definition) == mg.FILED_AS[ident]
        assert FILED[ident].tags["direction"] == "both"
        assert tx.advice_words(FILED[ident].name + " " + FILED[ident].definition) == []
    # the generated rows of the two sources carry the same names (the filed copy = taxonomy_rows())
    generated = {r["id"]: r for r in (*fes.taxonomy_rows(), *pas.taxonomy_rows())}
    for ident in RENAMED:
        assert generated[ident]["name"] == FILED[ident].name
    # each old screen's own scanner keeps its one-sided name (it reads one side)
    assert pas.scanner("pa.hammer").name == "Hammer after a fall" and fes.scanner(FIVE_WAVES).name == "Five waves down complete (impulse)"
    assert FILED["intraday.bottom_reversal"].name == "Reversal at the day extreme"


# ------------------------------------------------------------------------------------------------------------ mirrors give both sides
@pytest.mark.parametrize("long_id,short_id", [("intraday.bottom_reversal", "intraday.top_reversal"), ("intraday.vwap_break", "intraday.vwap_break_down")])
def test_new_twins_give_both_sides(long_id, short_id):
    long_sc, short_sc = itd.scanner(long_id), itd.scanner(short_id)
    # one side is the other's text through the mirror rule (never written by hand)
    generated = long_sc if long_sc.mirror_of else short_sc
    other = short_sc if long_sc.mirror_of else long_sc
    assert mirror(parse(other.text)).text == generated.text
    assert long_sc.defaults() == short_sc.defaults() and long_sc.base_tf == short_sc.base_tf
    screen = FILED[long_id]
    assert mg.settings_for(long_id) == [mg.SIDE]
    for side, own in (("long", long_sc), ("short", short_sc)):
        got, _ = lib.resolve(screen, {"side": side})
        assert got is not None and got.direction == side and (got.text, got.params) == (own.text, own.defaults())
    both, _ = lib.resolve(screen)
    assert both is not None and both.direction == "both"
    assert both.text == n.to_text(n.Logic("ANY", [parse(long_sc.text), parse(short_sc.text)]))
    for seed in (1, 2):                                                    # both = long OR short on the same bars
        data = _bars("5m", seed)
        vals = {**long_sc.defaults(), **{u: 1.0 for u in long_sc.unset()}}

        def run(text: str) -> np.ndarray:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                return evaluate(parse(text), data, base_tf="5m", params=vals).fillna(0).astype(bool).to_numpy()
        a, b, c = run(long_sc.text), run(short_sc.text), run(both.text)
        assert np.array_equal(c, a | b) and a.any() and b.any()
    assert mg.canonical(short_id) == (long_id, {"side": "short"})
    assert mg.canonical(long_id + mg.MIRROR_SUFFIX) == (long_id, {"side": "short"})


def test_a_two_sided_screen_has_no_generated_mirror_card():
    ids = {e["mirror_of"] for e in lib.mirrors(TAX)}
    assert not ids & {"intraday.bottom_reversal", "intraday.vwap_break", FIVE_WAVES}


# ------------------------------------------------------------------------------------------------------------ Turbo -> day extreme
def test_day_extreme_settings_keep_its_own_default():
    assert [s.key for s in mg.settings_for(DAY_EXTREME)] == ["side", "timeframe", "trend"]
    plain, _ = lib.resolve(FILED[DAY_EXTREME])
    assert plain is not None and (plain.text, plain.base_tf, plain.direction) == (BEFORE[DAY_EXTREME]["resolve"]["text"], "5m", "both")
    assert "DowTrend" in plain.text


@pytest.mark.parametrize("old,settings", [("intraday.turbo_breakup", {"side": "both", "timeframe": "1m", "trend": "off"}),
                                          ("intraday.turbo_breakdown", {"side": "short", "timeframe": "1m", "trend": "off"}),
                                          ("intraday.turbo_breakup.short", {"side": "short", "timeframe": "1m", "trend": "off"})])
def test_turbo_ids_are_the_day_extreme_screen_on_1m_without_the_trend_check(old, settings):
    assert mg.canonical(old) == (DAY_EXTREME, settings)
    got, why = lib.resolve_ref(old, TAX)
    assert got is not None, why
    assert got.base_tf == "1m" and "DowTrend" not in got.text and got.direction == settings["side"]
    # the old scanner's own text, its four values inlined, is the template's text: the same call, the same values
    own = itd.scanner("intraday.turbo_breakdown" if settings["side"] == "short" else "intraday.turbo_breakup")
    own_text = own.text if settings["side"] == "short" else n.to_text(n.Logic("ANY", [parse(own.text), parse(itd.S8.text)]))
    assert got.text == _inlined(own_text, own.defaults())


def test_turbo_with_side_long_and_new_combinations():
    up, _ = lib.resolve_ref("intraday.turbo_breakup", TAX, settings={"side": "long"})
    assert up is not None and up.text == _inlined(itd.S7.text, itd.S7.defaults()) and up.direction == "long"
    # the old id names its timeframe and trend check: asked otherwise, the alias's settings win
    fixed, _ = lib.resolve_ref("intraday.turbo_breakup", TAX, settings={"timeframe": "5m"})
    assert fixed is not None and fixed.base_tf == "1m"
    # the merged screen offers the combinations to everyone: 1m with the trend check, 5m without it
    with_trend, _ = lib.resolve(FILED[DAY_EXTREME], {"timeframe": "1m"})
    assert with_trend is not None and with_trend.base_tf == "1m" and "DowTrend" in with_trend.text
    no_trend, _ = lib.resolve(FILED[DAY_EXTREME], {"trend": "off", "side": "short"})
    assert no_trend is not None and no_trend.text == 'DayExtremeBreak("down", 1.5, TRUE, 15, 0.2)' and no_trend.base_tf == "5m"


def test_a_folded_id_still_needs_its_own_family():
    """Cross-source: the Turbo ids come from the intraday pack; with that family hidden they do not resolve (as before)."""
    got, why = lib.resolve_ref("intraday.turbo_breakup", TAX, hidden_sources=["intraday"])
    assert got is None and "feature is off" in why
    got, _ = lib.resolve_ref(DAY_EXTREME, TAX, hidden_sources=["intraday"])
    assert got is not None
    got, _ = lib.resolve_ref("intraday.turbo_breakup", TAX, hidden_sources=["breakouts"])
    assert got is None


# ------------------------------------------------------------------------------------------------------------ five waves
def test_five_waves_form_setting():
    assert [s.key for s in mg.settings_for(FIVE_WAVES)] == ["side", "form"]
    own = {i: fes.scanner(i).text for i in ("fib_ew.impulse_down_done", "fib_ew.impulse_up_done", "fib_ew.diagonal_down_done",
                                            "fib_ew.diagonal_up_done")}
    ors = lambda *ids: n.to_text(n.Logic("ANY", [parse(own[i]) for i in ids])) if len(ids) > 1 else own[ids[0]]   # noqa: E731
    cases = {("long", "impulse"): ors("fib_ew.impulse_down_done"), ("short", "impulse"): ors("fib_ew.impulse_up_done"),
             ("both", "impulse"): ors("fib_ew.impulse_down_done", "fib_ew.impulse_up_done"),
             ("long", "diagonal"): ors("fib_ew.diagonal_down_done"),
             ("both", "diagonal"): ors("fib_ew.diagonal_down_done", "fib_ew.diagonal_up_done"),
             ("long", "either"): ors("fib_ew.impulse_down_done", "fib_ew.diagonal_down_done"),
             ("both", "either"): ors("fib_ew.impulse_down_done", "fib_ew.diagonal_down_done", "fib_ew.impulse_up_done", "fib_ew.diagonal_up_done")}
    for (side, form), text in cases.items():
        got, why = lib.resolve(FILED[FIVE_WAVES], {"side": side, "form": form})
        assert got is not None and got.text == text and got.direction == side, (side, form, why)
    default, _ = lib.resolve(FILED[FIVE_WAVES])
    assert default is not None and default.settings == {"side": "both", "form": "impulse"}
    assert default.text == cases[("both", "impulse")]                      # the impulse screen's own matches by default
    assert mg.canonical("fib_ew.diagonal_down_done") == (FIVE_WAVES, {"side": "both", "form": "diagonal"})
    assert mg.canonical("fib_ew.diagonal_up_done") == (FIVE_WAVES, {"side": "short", "form": "diagonal"})
    assert mg.canonical("fib_ew.impulse_up_done", {"form": "either"}) == (FIVE_WAVES, {"side": "short", "form": "impulse"})
    with pytest.raises(mg.SettingsError):
        mg.canonical(FIVE_WAVES, {"form": "triangle"})


def test_either_form_on_bars_is_impulse_or_diagonal():
    data = SymbolData("S", {"1h": synthetic_bars(2000, tf="60m", seed=1)})
    params = fes.scanner(FIVE_WAVES).defaults()

    def run(text: str) -> np.ndarray:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return evaluate(parse(text), data, base_tf="1h", params=params).fillna(0).astype(bool).to_numpy()
    either, _ = lib.resolve(FILED[FIVE_WAVES], {"form": "either"})
    imp, _ = lib.resolve(FILED[FIVE_WAVES])
    diag, _ = lib.resolve(FILED[FIVE_WAVES], {"form": "diagonal"})
    a, b, c = run(imp.text), run(diag.text), run(either.text)
    assert np.array_equal(c, a | b) and b.any()


# ------------------------------------------------------------------------------------------------------------ builder and payload
def test_payload_carries_every_setting():
    served = {s["id"]: s for s in tx.payload(TAX)["screens"]}
    assert [s["key"] for s in served[DAY_EXTREME]["settings"]] == ["side", "timeframe", "trend"]
    assert [s["key"] for s in served[FIVE_WAVES]["settings"]] == ["side", "form"]
    assert [s["key"] for s in served["intraday.vwap_break"]["settings"]] == ["side"]
    assert served["intraday.vwap_break"]["tags"]["direction"] == "both"


def test_the_builder_opens_the_folds():
    found, why = st.library_source(DAY_EXTREME, {"timeframe": "1m", "trend": "off", "side": "long"})
    assert found is not None, why
    assert found[:3] == ('DayExtremeBreak("up", 1.5, TRUE, 15, 0.2)', "1m", {})
    found, why = st.library_source(FIVE_WAVES, {"form": "either", "side": "long"})
    assert found is not None and found[0] == n.to_text(n.Logic("ANY", [parse(fes.scanner(FIVE_WAVES).text),
                                                                      parse(fes.scanner("fib_ew.diagonal_down_done").text)]))
    assert st.library_unset("intraday.top_reversal") == ["move_atr", "near_atr"]          # the Not set values still asked
