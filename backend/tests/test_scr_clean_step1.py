"""SCR-CLEAN Step 1 (docs/owner-orders/ATP_ORDER_SCR_CLEAN.md, owner APPROVED): one screen per idea in the Find setups
library (app/screener/merged.py).

* The 25 side-only twins are one screen each (direction "both", a Side setting); the 7 exact merges are one screen each
  with a timeframe / range / length / mode / gap setting. 134 filed screens -> 101. TPL-SCR-2 Step 2 then folded more
  (top / bottom reversal and the VWAP break as twins, Turbo into the day-extreme screen, the diagonal five waves into
  the impulse one) and took the starters out: 95 - tests/test_tpl_scr2_step2_screens.py checks those folds against the
  ids as they resolved before; this file keeps the SCR-CLEAN checks for the twins and variants still filed.
* Every old id (each short twin, each folded variant, and a twin's `<long id>.short`) resolves to the merged screen with
  the settings that give its old matches: the same definition, and on the same bars the same series (parity).
* Side both = long OR short on the same bars; Side short on reflected bars = Side long on the bars (the side mirror).
* No generated mirror line without a text (no developer reason on a card); no generated mirror for a twin screen.
* Nothing hidden: RSI Extreme with Wilder's 70 / 30, the RSI / ADX regime filed, Circuit Watch with its F&O-list note.
"""
from __future__ import annotations

import warnings
from typing import Any

import numpy as np
import pandas as pd
import pytest

import app.main  # noqa: F401 - registers every template source
from app.quality.lookahead import synthetic_bars
from app.screener import intraday as itd
from app.screener import library as lib
from app.screener import merged as mg
from app.screener import nodes as n
from app.screener import stages as st
from app.screener import taxonomy as tx
from app.screener.parser import parse
from app.screener.runtime import SymbolData, evaluate, resample

TAX = tx.load()
FILED = {s.id: s for s in TAX.screens}
# TPL-SCR-2: the cross folds (mg.FOLDS) are checked against the recorded ids in test_tpl_scr2_step2_screens.py
OLD_IDS = sorted(mg.FOLDED - set(mg.FOLDS))
ALL_ALIASES = sorted(set(mg.ALIASES) - set(mg.FOLDS))
FILED_TWINS = [p for p in mg.TWINS if p[0] in FILED]


def _source(ident: str) -> str:
    return ident.split(".", 1)[0]


def _old(ident: str) -> tuple[str, str, dict[str, Any]]:
    """The old screen's own definition, as the library read it before the merge (text, timeframe, parameters)."""
    one, why = lib._one(_source(ident), ident)
    assert one is not None, why
    return one


# ------------------------------------------------------------------------------------------------------------ counts
def test_the_library_is_one_screen_per_idea():
    assert len(TAX.screens) == 95             # 134 - 25 twins - 8 folded variants = 101; TPL-SCR-2: - 3 starters - 3 folds
    assert len(mg.TWINS) == 26 and len(FILED_TWINS) == 25 and len(OLD_IDS) == 32 and len(mg.FOLDED) == 37   # 24 short twins + 8 variants
    assert not set(FILED) & mg.FOLDED
    assert tx.lint() == [] and tx.coverage_problems() == []
    for long_id, _ in FILED_TWINS:
        assert FILED[long_id].tags["direction"] == "both"
        assert mg.settings_for(long_id)[0] == mg.SIDE
    for merged in mg.VARIANTS:
        assert merged in FILED and len(mg.settings_for(merged)) == 1


def test_kept_apart_pairs_stay_separate_screens():
    # TPL-SCR-2 Step 0: still not exact (OPEN_QUESTIONS TPL-Q4); top / bottom reversal, Turbo and the day-extreme screen
    # are merged there (tests/test_tpl_scr2_step2_screens.py)
    for ident in ("vsa.no_supply", "vsa.no_demand", "vsa.up_thrust", "vsa.reverse_up_thrust", "vsa.selling_climax", "vsa.buying_climax",
                  "legends.crabel_opening_range_breakout", "legends.crabel_nr7",
                  "legends.turtle_channel_breakout", "legends.williams_volatility_breakout", "legends.wyckoff_range_spring",
                  "intraday.key_levels", "intraday.gappers", "intraday.volume_surge", "intraday.new_day_high", "intraday.graded_levels",
                  "supply_demand.demand_enter", "supply_demand.zone_reached", "breakouts_bk4.intraday_5m_gap_and_go",
                  "breakouts.intraday_15m_nr7", "breakouts.intraday_5m_volume"):
        assert ident in FILED, ident
        assert mg.settings_for(ident) == ([mg.SIDE] if ident in mg.SHORT_OF else [mg.VARIANTS[ident].setting] if ident in mg.VARIANTS else [])


def test_fib_ew_done_pairs_follow_the_one_screen():
    """F7: the impulse / diagonal "done" readings were tagged both while each read one side; now one screen with a Side
    (TPL-SCR-2: and a wave-form setting - the diagonal pair is its "diagonal" option)."""
    assert FILED["fib_ew.impulse_down_done"].tags["direction"] == "both"
    assert not {"fib_ew.impulse_up_done", "fib_ew.diagonal_down_done", "fib_ew.diagonal_up_done"} & set(FILED)
    assert mg.canonical("fib_ew.impulse_up_done") == ("fib_ew.impulse_down_done", {"side": "short", "form": "impulse"})
    assert mg.canonical("fib_ew.diagonal_up_done") == ("fib_ew.impulse_down_done", {"side": "short", "form": "diagonal"})


# ------------------------------------------------------------------------------------------------------------ aliases
@pytest.mark.parametrize("ref", ALL_ALIASES)
def test_every_old_id_resolves_to_its_own_definition(ref):
    """Library (confluence), builder (/stages) and the alias map agree: an old id runs exactly its old definition."""
    target, settings = mg.ALIASES[ref]
    old_id = mg.SHORT_OF[ref[:-len(mg.MIRROR_SUFFIX)]] if ref.endswith(mg.MIRROR_SUFFIX) else ref
    text, tf, params = _old(old_id)
    resolved, why = lib.resolve_ref(ref, TAX)
    assert resolved is not None, why
    assert (resolved.text, resolved.base_tf, resolved.params) == (text, tf, params)
    assert resolved.ref == ref and resolved.settings == mg.canonical(target, settings)[1]
    found, why = st.library_source(ref)
    assert found is not None, why
    assert found[:3] == (text, tf, params)
    assert mg.canonical(target, settings) == (target, resolved.settings)   # the merged screen with those settings = the same


@pytest.mark.parametrize("long_id,short_id", FILED_TWINS)
def test_side_settings_pick_each_old_screen(long_id, short_id):
    screen = FILED[long_id]
    for side, want in (("long", _old(long_id)), ("short", _old(short_id))):
        got, _ = lib.resolve(screen, {"side": side})
        assert got is not None and (got.text, got.base_tf, got.params) == want and got.direction == side
    both, _ = lib.resolve(screen)
    assert both is not None and both.direction == "both" and both.settings["side"] == "both"
    assert both.text == n.to_text(n.Logic("ANY", [parse(_old(long_id)[0]), parse(_old(short_id)[0])]))


def test_unknown_settings_are_refused():
    with pytest.raises(mg.SettingsError):
        mg.canonical("pa.fault_low", {"side": "sideways"})
    with pytest.raises(mg.SettingsError):
        mg.canonical("pa.inside_bar", {"side": "long"})
    resolved, why = lib.resolve_ref("pa.fault_low", TAX, settings={"length": "20"})
    assert resolved is None and "no setting length" in why


def test_breakout_bk3_and_bk4_open_in_the_builder():
    """The found bug: BK3 / BK4 screens could not be opened (`/stages` read only `breakouts.` ids)."""
    for ident in ("breakouts_bk3.daily_donchian_20", "breakouts_bk3.daily_rsi_adx_regime", "breakouts_bk4.daily_flag"):
        found, why = st.library_source(ident)
        assert found is not None, why


# ------------------------------------------------------------------------------------------------------------ parity on bars
def _bars(tf: str, seed: int = 3) -> SymbolData:
    if tf == "1d":
        return SymbolData("S", {"1d": synthetic_bars(700, tf="1d", seed=seed)})
    if tf == "1w":
        daily = synthetic_bars(2400, tf="1d", seed=seed)
        return SymbolData("S", {"1d": daily, "1w": resample(daily, "1d", "1w")})
    minutes = {"1m": 1, "5m": 5, "15m": 15, "1h": 60}[tf]
    return SymbolData("S", {tf: synthetic_bars(4000 if minutes < 15 else 2000, tf=f"{minutes}m", seed=seed)})


def _series(text: str, tf: str, params: dict[str, Any], data: SymbolData) -> Any:
    """The full series of a screen on the bars, or the error it raised (parity compares either)."""
    ast = parse(text)
    unset = {p["name"] for p in _params(n.to_json(ast))} - set(params)
    values = {**params, **{u: 1.0 for u in unset}}                    # a Not set value: one value, the same for both sides
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            got = evaluate(ast, data, base_tf=tf, params=values)
    except Exception as exc:  # noqa: BLE001 - the same failure on both sides is parity too
        return f"{type(exc).__name__}: {exc}"
    return got.fillna(0).astype(bool) if isinstance(got, pd.Series) else got


def _params(node: Any) -> list[dict[str, Any]]:
    if isinstance(node, dict):
        return ([node] if node.get("k") == "Param" else []) + [p for v in node.values() for p in _params(v)]
    if isinstance(node, list):
        return [p for v in node for p in _params(v)]
    return []


@pytest.mark.parametrize("old_id", OLD_IDS)
def test_parity_old_id_against_the_merged_screen_on_the_same_bars(old_id):
    target, settings = mg.ALIASES[old_id]
    text, tf, params = _old(old_id)
    merged, _ = lib.resolve(FILED[target], settings)
    assert merged is not None
    assert merged.text == text                                       # the same definition ...
    for seed in (1, 2, 3):                                            # ... and the same matches on the same bars
        data = _bars(tf, seed)
        a, b = _series(text, tf, params, data), _series(merged.text, merged.base_tf, merged.params, data)
        if isinstance(a, pd.Series):
            assert isinstance(b, pd.Series) and a.equals(b)
        else:
            assert a == b


@pytest.mark.parametrize("long_id,short_id", FILED_TWINS)
def test_side_both_is_long_or_short_on_the_same_bars(long_id, short_id):
    lt, tf, lp = _old(long_id)
    stext, _, sp = _old(short_id)
    both, _ = lib.resolve(FILED[long_id])
    data = _bars(tf)
    a, b, c = _series(lt, tf, lp, data), _series(stext, tf, sp, data), _series(both.text, both.base_tf, both.params, data)
    if isinstance(a, pd.Series) and isinstance(b, pd.Series):
        assert isinstance(c, pd.Series) and c.equals(a | b)
    else:
        assert isinstance(c, str)                                      # a side that cannot run here: neither does both


def _reflect(frame: pd.DataFrame, pivot: float) -> pd.DataFrame:
    """Prices reflected around the pivot (highs and lows swap), kept on the 0.05 tick so no float rounding tips a tie."""
    out = frame.copy()
    tick = lambda x: (x * 20).round() / 20                          # noqa: E731
    out["open"], out["close"] = tick(pivot - frame["open"]), tick(pivot - frame["close"])
    out["high"], out["low"] = tick(pivot - frame["low"]), tick(pivot - frame["high"])
    return out


# Twins whose detector reads the mirror exactly on any bars (the Side mirror); the others are proven on their own family's
# mirror fixtures (test_m97_pr2_scanners, test_m94_pr2_scanners, test_m99_p4_wyckoff, test_m99_p5_fib_ew).
# Found (not changed here - method code needs the owner's word): a doji outside bar (close == open) is read as "closing down"
# (app/price_action/candlestick_patterns.py `bearish_outside_bar = outside & ~(c > o)`), so the outside-bar side - and the
# trigger candle, which reads it - is not an exact mirror on a doji. Marked strict xfail: it turns green when that is fixed.
_DOJI = pytest.mark.xfail(strict=True, reason="a doji outside bar reads as closing down (candlestick_patterns.py)")
MIRROR_TWINS = [pytest.param(*p, marks=_DOJI) if p[0] in ("pa.outside_up", "pa.trigger_up") else p
                for p in mg.TWINS if _source(p[0]) == "pa"]


@pytest.mark.parametrize("long_id,short_id", MIRROR_TWINS)
def test_side_mirror_short_on_reflected_bars_is_long_on_the_bars(long_id, short_id):
    lt, tf, lp = _old(long_id)
    stext, _, sp = _old(short_id)
    data = _bars(tf, seed=11)
    frame = data.frames[tf]
    pivot = float(round(frame["high"].max() + frame["low"].min()))
    flipped = SymbolData("S", {tf: _reflect(frame, pivot)})
    a, b = _series(lt, tf, lp, data), _series(stext, tf, sp, flipped)
    assert isinstance(a, pd.Series) and isinstance(b, pd.Series)
    assert np.array_equal(a.to_numpy(), b.to_numpy())


# ------------------------------------------------------------------------------------------------------------ mirrors
def test_no_mirror_line_without_a_text_and_none_for_a_twin():
    entries = lib.mirrors(TAX)
    assert entries and all(e["text"] for e in entries)
    assert not any(e["mirror_of"] in mg.SHORT_OF for e in entries)
    assert not any("No mirror" in str(e.get("reason")) or "named arguments" in str(e.get("reason")) for e in entries)
    # a twin's old `.short` id runs the short twin, not a generated mirror
    resolved, _ = lib.resolve_ref("intraday.new_day_high.short", TAX)
    assert resolved is not None and resolved.text == _old("intraday.new_day_low")[0]


# ------------------------------------------------------------------------------------------------------------ nothing hidden
def test_formerly_unsourced_screens_are_filed_with_the_book_values():
    for ident in ("intraday.rsi_extreme", "breakouts_bk3.daily_rsi_adx_regime", "intraday.circuit_watch"):
        assert ident in FILED
    rsi = {p.name: p.value for p in itd.scanner("intraday.rsi_extreme").params}
    assert (rsi["n"], rsi["hi"], rsi["lo"]) == (14, 70, 30)                      # Wilder: RSI 14, 70 / 30
    from app.screener.breakouts import params as bp
    p = bp.settings()
    assert (p["rsi_n"], p["adx_n"]) == (14, 14)                                  # Wilder lengths; ADX strength, DI direction
    text, _ = st.library_source("breakouts_bk3.daily_rsi_adx_regime")
    assert text is not None and "RegimeBreakout" in text[0]
    # TTM = the Keltner mode of the one squeeze screen, visible
    assert mg.canonical("breakouts_bk3.intraday_15m_ttm_squeeze") == ("breakouts_bk3.daily_bb_squeeze", {"mode": "keltner"})
    note = itd.scanner("intraday.circuit_watch").as_dict()["fo_only_note"]
    assert "no daily price band" in note and "F&O" in note
    assert "fo_only_note" not in itd.scanner("intraday.gappers").as_dict()


def test_the_taxonomy_payload_carries_each_merged_screens_settings():
    served = {s["id"]: s for s in tx.payload(TAX)["screens"]}
    assert served["pa.fault_low"]["settings"] == [mg.SIDE.as_dict()]
    assert [o["value"] for o in served["breakouts.intraday_5m_orb15"]["settings"][0]["options"]] == ["15m", "30m", "60m"]
    assert "settings" not in served["pa.inside_bar"]
    assert served["breakouts.daily_52w_high"]["tags"]["timeframe_family"] == ["swing", "positional"]
    assert served["breakouts_bk4.intraday_5m_gap_and_go"]["tags"]["direction"] == "both"
