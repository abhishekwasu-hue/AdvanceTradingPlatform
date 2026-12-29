"""TPL-CLEAN Step 2 (owner order docs/owner-orders/ATP_ORDER_TPL_CLEAN.md, APPROVED 14 Dec): the book rules.

- B7 version 2: the book's Bollinger rule - contracting bands (the squeeze), then a close outside a band with the band
  width expanding at that close (wider than at the close before).
- D6 version 2: the zero-line setting ON by default, and it reads both lines - a bullish cross counts only with the MACD
  line and its signal line above zero, a bearish one only with both below.
- E4: the cross counts only from beyond 20 / 80 - already the template's rule (tests only).
- B8 retired: no card, cannot be adopted, its id still resolves and runs (the inside bar is a trigger kind of M3).
- J1: the book's short side (No Demand after a buying climax / up-thrust) is already built (tests only).
- M3 version 2: the decks' trigger candles - the inside bar counts on its BREAK, and the climax trigger is added
  (`book_triggers` in the price-action pack; off, the pack reads exactly as before, so M3 version 1 runs unchanged).

Each changed template: must fire / must not fire on synthetic bars, the mirror, the warm-up, no look-ahead (cut bars),
and the earlier version still resolving from its strategy id (templates/archive)."""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from app.price_action import pa_pack as pa
from app.strategy_templates import compile as C
from app.strategy_templates import engine, ids, language, library
from app.strategy_templates.schema import Template
from tests.test_m99_p3_vsa import Bars as VsaBars
from tests.test_m99_p6_pa import LEVEL, add, both, hits
from tests.test_tpl4_templates import bars, both_sides, ev, expect, mirror, signals, whole

CHANGED = {"B7": 2, "D6": 2, "M3": 2}


def run(template: Template, df: pd.DataFrame, tf: str = "15m", **params):
    return engine.compute(C.compile_recipe(template, C.resolve_settings(template, tf, params=params)), {tf: df})


def no_look_ahead(template: Template, df: pd.DataFrame, tf: str = "15m", **params) -> None:
    full = run(template, df, tf, **params)
    marks = sorted(set(full.signal_bars()) | {t + 1 for t in full.signal_bars()} | set(range(full.warmup_bars, len(df), 41)))
    for t in [x for x in marks if x < len(df)]:
        part = run(template, df.iloc[:t + 1], tf, **params)
        np.testing.assert_array_equal(part.direction, full.direction[:t + 1], err_msg=f"t={t}")
        np.testing.assert_allclose(part.invalidation, full.invalidation[:t + 1], equal_nan=True, err_msg=f"t={t}")
        np.testing.assert_array_equal(part.exit_long, full.exit_long[:t + 1], err_msg=f"t={t}")


def warm_up(template: Template, df: pd.DataFrame, tf: str = "15m", **params) -> None:
    s = run(template, df, tf, **params)
    assert s.warmup_bars > 0 and all(t >= s.warmup_bars for t in s.signal_bars())
    assert not run(template, df.iloc[:s.warmup_bars], tf, **params).signal_bars()        # too short: nothing, never a guess


# ======================================================================================== versions and the archive
@pytest.mark.parametrize("tid, version", sorted(CHANGED.items()))
def test_a_changed_template_is_a_new_version_and_the_old_id_still_resolves(tid, version):
    new = library.get_version(tid, version)                                   # TPL-SCR-2: B7 version 3 came later
    old = library.get_version(tid, version - 1)
    assert new.version == version and old.version == version - 1 and library.listed(library.get(tid))
    tf = old.allowed_timeframes[0]
    old_id, settings = ids.adopt(old, tf)
    assert old_id.split(":")[2] == str(version - 1)
    back, back_settings = ids.decode(old_id)
    assert back == old and back_settings == settings                                     # word for word the old version
    new_id, _ = ids.adopt(new, tf)
    assert ids.decode(new_id)[0] == new and new_id != old_id


def test_b8_is_retired_its_card_is_gone_and_its_id_still_runs():
    t = library.get("B8")
    assert t.retired and t.merged_into is None and not library.listed(t)
    assert t not in [x for x in library.templates() if library.listed(x)]
    strategy_id, settings = ids.adopt(t, "15m")
    assert ids.decode(strategy_id) == (t, settings)
    assert run(t, bars(1)).signal_bars()                                                # an adopted B8 keeps running


def test_retired_and_merged_together_is_refused():
    data = json.loads((library.TEMPLATES_DIR / "B8.json").read_text(encoding="utf-8"))
    with pytest.raises(ValueError, match="retired or merged"):
        Template.model_validate_json(json.dumps({**data, "merged_into": "B1"}))


# ============================================================================================================== B7
def _b7(side: str, mode: str = "bollinger") -> str:
    way, cmp, band = ("up", ">", "BBUpper(20)") if side == "up" else ("down", "<", "BBLower(20)")
    return (f'SqueezeBreakout("{way}", "{mode}", 20, 125, 0) AND close {cmp} {band} AND '
            "BBUpper(20) - BBLower(20) > BBUpper(20)[1] - BBLower(20)[1]")


@pytest.mark.parametrize("mode, seed", [("bollinger", 2), ("ttm", 4)])
def test_b7_fires_on_a_close_outside_with_the_bands_widening_after_the_contraction(mode, seed):
    df = bars(seed)
    s = run(library.get("B7"), df, mode=mode)
    expect(s, df, _b7("up", mode), _b7("down", mode), "BBMid(20)", "BBMid(20)")
    assert s.signal_bars()


def test_b7_must_not_fire_while_the_bands_narrow_or_without_a_close_outside():
    hit_narrowing = hit_inside = 0
    for seed in range(1, 9):
        df = bars(seed)
        s = run(library.get("B7"), df)
        got = set(s.signal_bars())
        width = (ev("BBUpper(20)", df) - ev("BBLower(20)", df)).to_numpy()
        squeeze = ev('SqueezeBreakout("up", "ttm", 20, 125, 0)', df).to_numpy(bool)
        close, upper = df["close"].to_numpy(), ev("BBUpper(20)", df).to_numpy()
        for side in ("up", "down"):
            old = ev(f'SqueezeBreakout("{side}", "bollinger", 20, 125, 0)', df).to_numpy(bool)
            narrowing = [t for t in np.flatnonzero(old) if t >= s.warmup_bars and not width[t] > width[t - 1]]
            assert not set(narrowing) & got                                  # the version 1 event, bands narrowing: none
            hit_narrowing += len(narrowing)
        ttm = run(library.get("B7"), df, mode="ttm")
        inside = [t for t in np.flatnonzero(squeeze) if t >= ttm.warmup_bars and not close[t] > upper[t]]
        assert not set(inside) & {t for t, d in signals(ttm).items() if d > 0}  # a TTM fire closing inside the bands: none
        hit_inside += len(inside)
    assert hit_narrowing and hit_inside, "the fixtures must carry the near misses"


@pytest.mark.parametrize("params, seed", [({}, 2), ({"mode": "ttm"}, 4)])
def test_b7_mirror_warm_up_and_no_look_ahead(params, seed):
    t = library.get("B7")
    df = whole(bars(seed))
    s, m = run(t, df, **params), run(t, mirror(df, 0.0), **params)                # band width: mirrored around zero
    assert signals(s) and signals(m) == {k: -d for k, d in signals(s).items()}
    warm_up(t, bars(seed), **params)
    no_look_ahead(t, bars(seed), **params)


# ============================================================================================================== D6
def test_d6_zero_line_is_on_by_default_and_reads_both_lines():
    t = library.get("D6")
    assert t.param("zero_filter").default is True
    s = run(t, bars(2), swing_degree=0)
    want = expect(s, bars(2), "CrossAbove(MACD(12, 26, 9), MACDSignal(12, 26, 9)) AND MACD(12, 26, 9) > 0 AND MACDSignal(12, 26, 9) > 0",
                  "CrossBelow(MACD(12, 26, 9), MACDSignal(12, 26, 9)) AND MACD(12, 26, 9) < 0 AND MACDSignal(12, 26, 9) < 0",
                  "SwingLow(0)", "SwingHigh(0)")
    both_sides(want)
    text = library.signal_text(t, C.resolve_settings(t, "15m"), "long")
    assert "both above zero" in text and language.guard(text) == []


def test_d6_must_not_fire_on_a_cross_on_the_wrong_side_of_zero():
    t = library.get("D6")
    wrong = 0
    for seed in range(1, 6):
        df = bars(seed)
        s = run(t, df, swing_degree=0)
        got = signals(s)
        up = ev("CrossAbove(MACD(12, 26, 9), MACDSignal(12, 26, 9)) AND (MACD(12, 26, 9) <= 0 OR MACDSignal(12, 26, 9) <= 0)", df)
        dn = ev("CrossBelow(MACD(12, 26, 9), MACDSignal(12, 26, 9)) AND (MACD(12, 26, 9) >= 0 OR MACDSignal(12, 26, 9) >= 0)", df)
        bad = [int(i) for i in np.flatnonzero(up.to_numpy(bool))] + [int(i) for i in np.flatnonzero(dn.to_numpy(bool))]
        assert not set(bad) & set(got)
        wrong += len(bad)
        off = signals(run(t, df, swing_degree=0, zero_filter=False))             # off: every cross counts
        assert set(got) <= set(off)
    assert wrong


def test_d6_mirror_warm_up_and_no_look_ahead():
    t = library.get("D6")
    df = whole(bars(2))
    s, m = run(t, df, swing_degree=0), run(t, mirror(df, 400.0 * 20), swing_degree=0)
    assert signals(s) and signals(m) == {k: -d for k, d in signals(s).items()}
    warm_up(t, bars(2), swing_degree=0)
    no_look_ahead(t, bars(2), swing_degree=0)


# ============================================================================================================== E4
def test_e4_already_counts_a_cross_only_from_beyond_20_and_80():
    t = library.get("E4")
    assert t.version == 1                                                            # no change was needed
    assert (t.param("oversold").default, t.param("overbought").default) == (20.0, 80.0)
    assert "StochK($k_period, $smooth)[1] < $oversold" in t.setup.long
    assert "StochK($k_period, $smooth)[1] > $overbought" in t.setup.short
    df = bars(1)
    s = run(t, df, swing_degree=0)
    k_prev = ev("StochK(14, 3)[1]", df).to_numpy()
    for i, d in signals(s).items():
        assert (k_prev[i] < 20.0) if d > 0 else (k_prev[i] > 80.0)


# ============================================================================================================== J1
def test_j1_already_has_the_books_short_side_no_demand_after_a_buying_climax_or_up_thrust():
    t = library.get("J1")
    assert t.version == 1 and t.sides_default == "both"
    assert '"buying_climax"' in t.setup.short and '"up_thrust"' in t.setup.short and '"no_demand"' in t.trigger.short
    g = VsaBars().side(100).trend(25, 0.5).rel(5.5, 0.5, 2.0, 3000).rel(0.6, 0.6, -0.4).rel(0.6, 0.2, 0.3, 300).frame()
    s = run(t, g, "1d")
    assert signals(s) == {len(g) - 1: -1}
    assert signals(run(t, g.iloc[:-1], "1d")) == {}                                  # the no-demand bar not there yet: none


# ============================================================================================================== M3
INSIDE = [(106, 106.3, 99.9, 100.4), (100.5, 102.0, 100.6, 101.6), (101.6, 103.0, 101.0, 102.5)]


def test_m3_book_inside_trigger_counts_on_the_break_not_on_the_inside_bars_close():
    f = add(LEVEL, INSIDE)
    last = len(f) - 1
    assert both(f, pa.TRIGGER, pa.UP) == [last - 1]                                  # version 1: on the inside bar's close
    assert both(f, pa.TRIGGER, pa.UP, book_triggers=True) == [last]                  # the book: on its break
    e = next(e for e in pa.evaluate(f, pa.settings_from({"book_triggers": True})).events if e.name == pa.TRIGGER)
    assert e.variant == "inside / double" and "its break" in e.why and e.origin == last - 2
    r = pa.evaluate(f, pa.settings_from({"book_triggers": True}))
    assert r.level("trigger_void")[last] == pytest.approx(99.9)                     # the arrival bar's extreme


@pytest.mark.parametrize("after", [
    [(101.6, 101.9, 100.8, 101.2)] * 4,                     # never broken within break_bars
    [(101.6, 101.9, 100.2, 100.5), (100.5, 103.0, 100.4, 102.5)],   # broken the other way first
    [(101.6, 103.0, 100.2, 102.5)],                         # both ways on one bar
])
def test_m3_book_inside_trigger_must_not_fire_without_a_clean_break(after):
    f = add(LEVEL, INSIDE[:2] + after)
    assert both(f, pa.TRIGGER, pa.UP, book_triggers=True, trigger="inside") == []


CLIMAX = [(106, 106.3, 99.9, 100.2), (100.3, 106.5, 100.2, 106.2)]


def test_m3_climax_trigger_the_arrival_given_back_fast():
    f = add(LEVEL, CLIMAX)
    last = len(f) - 1
    assert both(f, pa.TRIGGER, pa.UP, trigger="climax") == [last]
    assert both(f, pa.TRIGGER, pa.UP, book_triggers=True) == [last]                  # any: the climax counts (the book)
    assert hits(f, pa.TRIGGER) == []                                                 # version 1's any: no climax form
    e = next(e for e in pa.evaluate(f, pa.settings_from({"trigger": "climax"})).events if e.name == pa.TRIGGER)
    assert e.variant == "climax / double" and "(a climax)" in e.why
    slow = add(LEVEL, [CLIMAX[0], (100.3, 103.0, 100.2, 102.8), (102.8, 106.5, 102.6, 106.2)])
    assert hits(slow, pa.TRIGGER, trigger="climax") == [len(slow) - 1]               # two bars: within the reference 2
    assert hits(slow, pa.TRIGGER, trigger="climax", climax_bars=1) == []             # not within one
    half = add(LEVEL, [CLIMAX[0], (100.3, 103.5, 100.2, 103.2)])
    assert hits(half, pa.TRIGGER, trigger="climax") == []                            # half given back: not a climax
    assert hits(half, pa.TRIGGER, trigger="climax", climax_r=0.5) == [len(half) - 1]


def test_m3_far_from_a_level_no_book_trigger():
    f = add(LEVEL, [(106, 106.3, 103.9, 104.4), (104.5, 105.0, 104.6, 104.8), (104.8, 105.5, 104.5, 105.2)])
    assert hits(f, pa.TRIGGER, book_triggers=True) == []


def test_m3_book_triggers_cut_bars_give_the_same_values():
    from app.quality.lookahead import synthetic_bars
    f = synthetic_bars(260, tf="1d", seed=5)
    s = pa.settings_from({"book_triggers": True})
    full = pa.evaluate(f, s)
    assert np.nansum(full.value(pa.TRIGGER)) > 0, "the fixture must carry trigger candles"
    for t in range(20, len(f)):
        part = pa.evaluate(f.iloc[:t + 1], s)
        np.testing.assert_array_equal(part.value(pa.TRIGGER, pa.UP), full.value(pa.TRIGGER, pa.UP)[:t + 1], err_msg=str(t))
        np.testing.assert_array_equal(part.value(pa.TRIGGER, pa.DOWN), full.value(pa.TRIGGER, pa.DOWN)[:t + 1], err_msg=str(t))
        np.testing.assert_array_equal(part.level("trigger_void"), full.level("trigger_void")[:t + 1], err_msg=str(t))


def _m3_pack_settings(t: Template) -> dict:
    settings = C.resolve_settings(t, "1d").params
    keep = {k: v for k, v in settings.items() if k in pa.SETTING_NAMES}
    if t.version >= 2:
        keep["book_triggers"] = True
    return keep


@pytest.mark.parametrize("version", [1, 2])
def test_m3_each_version_signals_on_its_own_reading_mirror_warm_up_and_no_look_ahead(version):
    from app.quality.lookahead import synthetic_bars
    t = library.get_version("M3", version)
    f = synthetic_bars(400, tf="1d", seed=5)
    s = run(t, f, "1d")
    r = pa.evaluate(f, pa.settings_from(_m3_pack_settings(t)))
    sides: dict[int, set[int]] = {}
    for e in r.events:
        if e.name == pa.TRIGGER and e.bar >= s.warmup_bars:
            sides.setdefault(e.bar, set()).add(1 if e.side == pa.UP else -1)
    want = {b: next(iter(d)) for b, d in sides.items() if len(d) == 1}
    assert signals(s) == want and want
    m = run(t, pd.DataFrame({"open": -f["open"], "high": -f["low"], "low": -f["high"], "close": -f["close"],
                             "volume": f["volume"]}, index=f.index), "1d")
    assert signals(m) == {k: -d for k, d in signals(s).items()}
    warm_up(t, f, "1d")
    no_look_ahead(t, f.iloc[:300], "1d")


def test_m3_version_2_differs_from_version_1_and_its_text_passes_the_guard():
    f = __import__("app.quality.lookahead", fromlist=["synthetic_bars"]).synthetic_bars(400, tf="1d", seed=5)
    v1, v2 = library.get_version("M3", 1), library.get("M3")
    assert signals(run(v1, f, "1d")) != signals(run(v2, f, "1d"))
    assert v2.param("trigger").choices == ("any", "inside", "outside", "tail", "climax")
    for side in ("long", "short"):
        text = library.signal_text(v2, C.resolve_settings(v2, "1d"), side)
        assert "climax" in text and language.guard(text) == []
