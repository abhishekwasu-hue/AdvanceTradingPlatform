"""SCR-CLEAN F5 step 1 (test only; no detector or template change): for every strategy template / library screen pair that
calls ONE detector (the "SAME" rows of the engines audit), the template's setup bars equal the library screen's match
bars on the same closed bars.

* Same bars: one deterministic synthetic frame per pair (`quality.lookahead.synthetic_bars`), every bar closed; the
  template's setup part (the engine's own evaluation: `engine._Eval` on the part's AST and parameters) and the library
  screen (its resolved ScreenQL text with its own parameters, `runtime.evaluate`, as a run reads it) on that frame.
* Same settings: the template's parameters are set to the library screen's values wherever the two name or place the
  same detector argument; everything else keeps its own default (a difference there is a finding, not hidden).
* Two checks per pair: (1) the DETECTOR - the library text's own call of the template's setup function, on its own -
  gives the template's setup bars; (2) the whole library screen's matches equal the template's setup bars (both sides
  where the screen is two-sided). Only the setup is compared; a template's trigger, expiry and arming are not.
* No look-ahead: each series on the frame cut at two earlier bars equals the full series up to the cut.

A pair that differs is marked xfail (strict) with the reason, so a change in either side shows up here.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
import pytest

import app.main  # noqa: F401 - registers every template source
from app.quality.lookahead import synthetic_bars
from app.screener import library as lib
from app.screener import nodes as n
from app.screener import taxonomy as tx
from app.screener.parser import parse
from app.screener.runtime import SymbolData, evaluate
from app.strategy_templates import compile as C
from app.strategy_templates import engine
from app.strategy_templates import library as TL

BARS = {"5m": 2400, "15m": 1500, "1d": 700}
SEED = 7


@dataclass(frozen=True)
class Pair:
    ident: str
    template: str
    refs: dict[str, tuple[str, ...]]           # side -> library screen ids whose matches together are that side; "both" = one two-sided screen
    detector_xfail: str | None = None
    screen_xfail: str | None = None
    frame: tuple[int, int] = (SEED, 0)            # (seed, bars; 0 = BARS[tf]): a frame on which the template's setup fires


GATE = "the library screen adds a higher-timeframe DowTrend gate (DowTrend(0)@<tf> != the other way) that the template's setup does not have"
RETEST_ARGS = ("the library text gives RetestEntry only side / of / bars / reversal, so its volume multiplier v (and k, n, mode) are the "
               "function's own defaults, while C1 passes v=0 (no volume confirmation), k=0.2, n=20, mode=auto; with C1's four values "
               "the library call gives C1's bars")
GAP_FUNCTION = ("different detectors: the library's gap-and-go screen calls GapBreakout(side, \"prev_day\", 30), template B10 calls "
                "GapType(side, $gap_level, $hold) == \"GAP_AND_GO\"")
PAIRS: tuple[Pair, ...] = (
    Pair("B16-ORB/H6", "H6", {"both": ("breakouts.intraday_5m_orb15",)}, screen_xfail=GATE),
    Pair("B18-day-extreme/H2", "H2", {"both": ("breakouts.intraday_5m_day_extreme",)}, screen_xfail=GATE),
    Pair("B4-NR7/B8", "B8", {"both": ("breakouts.intraday_15m_nr7",)}, screen_xfail=GATE),
    Pair("B10-Donchian/B5", "B5", {"both": ("breakouts_bk3.daily_donchian_20",)}, screen_xfail=GATE),
    Pair("B3-VCP/B11", "B11", {"long": ("breakouts_bk3.daily_vcp",)}, frame=(18, 700)),
    Pair("B11-squeeze/B7", "B7", {"both": ("breakouts_bk3.daily_bb_squeeze",)}),
    Pair("B7-52w/B12", "B12", {"long": ("breakouts.daily_52w_high",)}, frame=(3, 1200), screen_xfail=GATE),
    Pair("B9-retest/C1", "C1", {"both": ("breakouts_bk4.daily_range_retest",)}, frame=(1, 1200), detector_xfail=RETEST_ARGS,
         screen_xfail=f"{RETEST_ARGS}; and {GATE}"),
    Pair("B8-gap/B10", "B10", {"both": ("breakouts_bk4.intraday_5m_gap_and_go",)}, detector_xfail=GAP_FUNCTION,
         screen_xfail=f"{GAP_FUNCTION}; and {GATE}"),
    Pair("B14-volume/B9", "B9", {"both": ("breakouts.intraday_5m_volume",)}, screen_xfail=GATE),
    Pair("VSA/J1", "J1", {"long": ("vsa.stopping_volume", "vsa.selling_climax"), "short": ("vsa.buying_climax", "vsa.up_thrust")}),
    Pair("Wyckoff/K1", "K1", {"long": ("wyckoff.spring_test",)}, frame=(9, 2400)),
    Pair("FibEw/L1", "L1", {"long": ("fib_ew.zigzag_c_up",), "short": ("fib_ew.zigzag_c_down",)}, frame=(3, 1400)),
    Pair("PA/M1", "M1", {"long": ("pa.missing_link_up",), "short": ("pa.missing_link_down",)}),
    Pair("SD/I1", "I1", {"both": ("supply_demand.zone_reached",)}),
)


# --- helpers -----------------------------------------------------------------------------------------------------------------

def _resolved(ref: str) -> lib.Resolved:
    got, why = lib.resolve_ref(ref, tx.load())
    assert got is not None, f"{ref}: {why}"
    return got


def _calls(node: Any) -> list[n.Call]:
    out: list[n.Call] = []

    def walk(x: Any) -> None:
        if isinstance(x, n.Call):
            out.append(x)
        if hasattr(x, "__dataclass_fields__"):
            for f in x.__dataclass_fields__:
                v = getattr(x, f)
                for item in (v if isinstance(v, list) else v.values() if isinstance(v, dict) else [v]):
                    if hasattr(item, "__dataclass_fields__"):
                        walk(item)
    walk(node)
    return out


def _literal(node: Any) -> Any:
    if isinstance(node, n.Num):
        v = float(node.value)
        return int(v) if v.is_integer() else v
    if isinstance(node, (n.Str, n.Bool)):
        return node.value
    return None


def _setup_calls(template: Any, side: str) -> list[n.Call]:
    """The template's setup detector calls for one side: every call of its setup text to the detector it opens with
    (J1's long side is VSA("stopping_volume") OR VSA("selling_climax"))."""
    text = template.setup.long if side == "long" else template.setup.short
    calls = _calls(parse(text))
    return [c for c in calls if c.name == calls[0].name]


def _key(call: n.Call) -> tuple[str, str | None]:
    """A detector call's identity: its function and its first word (the direction, the reading or the zone side)."""
    first = call.args[0] if call.args else None
    return call.name, first.value if isinstance(first, n.Str) else None


def _library_detectors(resolved: lib.Resolved, keys: list[tuple[str, str | None]]) -> list[n.Call]:
    return [c for c in _calls(parse(resolved.text)) if _key(c) in keys]


def _mapped_params(template: Any, pair: Pair) -> dict[str, Any]:
    """The template's parameters set to the library screen's values wherever both give the same detector argument: a
    positional / keyword argument the template names as $param and the library gives as a literal, or a $param of the
    same name the library resolves."""
    out: dict[str, Any] = {}
    for side, refs in pair.refs.items():
        for s in (("long", "short") if side == "both" else (side,)):
            if not (template.setup.long if s == "long" else template.setup.short):
                continue
            for mine, ref in [(m, r) for m in _setup_calls(template, s) for r in refs]:
                resolved = _resolved(ref)
                for theirs in _library_detectors(resolved, [_key(mine)]):
                    pairs = list(zip(mine.args, theirs.args)) + [(mine.kwargs[k], theirs.kwargs[k]) for k in mine.kwargs if k in theirs.kwargs]
                    for a, b in pairs:
                        if not isinstance(a, n.Param):
                            continue
                        value = _literal(b)
                        if value is None and isinstance(b, n.Param) and b.name in resolved.params:
                            value = resolved.params[b.name]
                        if value is not None:
                            out[a.name] = value
    return out


def _frame_tf(template: Any, pair: Pair) -> str:
    """The library screen's base timeframe when the template allows it and the synthetic bars have it, else the template's."""
    first = next(iter(pair.refs.values()))[0]
    for tf in (_resolved(first).base_tf, C.resolve_settings(template).timeframe, *template.allowed_timeframes):
        if tf in BARS and tf in template.allowed_timeframes:
            return tf
    raise AssertionError(f"{pair.ident}: no timeframe the synthetic bars and the template share")


@dataclass
class Run:
    tf: str
    df: pd.DataFrame
    recipe: Any
    template: Any


_RUNS: dict[str, Run] = {}


def _run(pair: Pair) -> Run:
    if pair.ident not in _RUNS:
        t = TL.get(pair.template)
        tf = _frame_tf(t, pair)
        settings = C.resolve_settings(t, tf, None, _mapped_params(t, pair))
        seed, bars = pair.frame
        _RUNS[pair.ident] = Run(tf, synthetic_bars(bars or BARS[tf], tf=tf, seed=seed), C.compile_recipe(t, settings), t)
    return _RUNS[pair.ident]


def _template_setup(run: Run, side: str, df: pd.DataFrame | None = None) -> np.ndarray:
    frame = run.df if df is None else df
    part = run.recipe.part("setup", side)
    if part is None:
        return np.zeros(len(frame), dtype=bool)
    ev = engine._Eval(SymbolData("S", {run.tf: frame}), run.tf, part.params, {}, memo={})
    return engine._bool(ev.ev(part.ast, run.tf), frame.index)


def _as_bool(value: Any, index: pd.Index) -> np.ndarray:
    if isinstance(value, pd.Series):
        return value.reindex(index).fillna(False).astype(bool).to_numpy()
    return np.full(len(index), bool(value))


def _library(run: Run, refs: tuple[str, ...], df: pd.DataFrame | None = None) -> np.ndarray:
    frame = run.df if df is None else df
    out = np.zeros(len(frame), dtype=bool)
    for ref in refs:
        r = _resolved(ref)
        out |= _as_bool(evaluate(parse(r.text), SymbolData("S", {run.tf: frame}), base_tf=run.tf, params=r.params), frame.index)
    return out


def _library_detector(run: Run, refs: tuple[str, ...], keys: list[tuple[str, str | None]], df: pd.DataFrame | None = None) -> np.ndarray:
    """The library screens' own calls of the template's detector(s), each on its own (no gate around it), OR-ed."""
    frame = run.df if df is None else df
    out = np.zeros(len(frame), dtype=bool)
    found = set()
    for ref in refs:
        r = _resolved(ref)
        for call in _library_detectors(r, keys):
            found.add(_key(call))
            out |= _as_bool(evaluate(call, SymbolData("S", {run.tf: frame}), base_tf=run.tf, params=r.params), frame.index)
    assert found == set(keys), f"the library screen(s) {refs} call {sorted(found, key=str)}, the template {keys}"
    return out


def _sides(pair: Pair, run: Run) -> list[tuple[str, tuple[str, ...]]]:
    """(template side, library refs) per compared side; a two-sided screen is compared against each side's detector."""
    out: list[tuple[str, tuple[str, ...]]] = []
    for side, refs in pair.refs.items():
        for s in (("long", "short") if side == "both" else (side,)):
            if run.recipe.part("setup", s) is not None:
                out.append((s, refs))
    return out


def _diff(a: np.ndarray, b: np.ndarray, index: pd.Index) -> str:
    only_a, only_b = np.flatnonzero(a & ~b), np.flatnonzero(b & ~a)
    return (f"{int(a.sum())} vs {int(b.sum())} bars; only the template: {[str(index[i]) for i in only_a[:3]]}; "
            f"only the library: {[str(index[i]) for i in only_b[:3]]}")


def _cuts(run: Run) -> list[int]:
    size = len(run.df)
    return [size * 2 // 3, size - 37]


def _param(pair: Pair, which: str) -> Any:
    reason = pair.detector_xfail if which == "detector" else pair.screen_xfail
    marks = [pytest.mark.xfail(strict=True, reason=reason)] if reason else []
    return pytest.param(pair, id=pair.ident, marks=marks)


# --- the checks --------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("pair", [_param(p, "detector") for p in PAIRS])
def test_the_library_screen_calls_the_templates_detector_with_the_same_bars(pair: Pair):
    run = _run(pair)
    for side, refs in _sides(pair, run):
        keys = [_key(c) for c in _setup_calls(run.template, side)]
        tpl = _template_setup(run, side)
        got = _library_detector(run, refs, keys)
        assert np.array_equal(tpl, got), f"{pair.ident} {side}: {_diff(tpl, got, run.df.index)}"
        for cut in _cuts(run):                                         # no look-ahead: a later bar changes nothing earlier
            df = run.df.iloc[:cut]
            assert np.array_equal(_template_setup(run, side, df), tpl[:cut])
            assert np.array_equal(_library_detector(run, refs, keys, df), got[:cut])


@pytest.mark.parametrize("pair", [_param(p, "screen") for p in PAIRS])
def test_the_templates_setup_bars_equal_the_library_screens_matches(pair: Pair):
    run = _run(pair)
    if "both" in pair.refs:                                            # a two-sided screen: either side's setup bar
        refs = pair.refs["both"]
        tpl = np.zeros(len(run.df), dtype=bool)
        for side, _ in _sides(pair, run):
            tpl |= _template_setup(run, side)
        got = _library(run, refs)
        assert np.array_equal(tpl, got), f"{pair.ident}: {_diff(tpl, got, run.df.index)}"
        return
    for side, refs in _sides(pair, run):
        tpl = _template_setup(run, side)
        got = _library(run, refs)
        assert np.array_equal(tpl, got), f"{pair.ident} {side}: {_diff(tpl, got, run.df.index)}"
        for cut in _cuts(run):
            assert np.array_equal(_library(run, refs, run.df.iloc[:cut]), got[:cut])


def test_every_pair_fires_somewhere_or_says_so():
    """A parity of two empty series proves nothing: list the pairs whose template setup never fires on the frame."""
    quiet = []
    for pair in PAIRS:
        run = _run(pair)
        if not any(_template_setup(run, side).any() for side, _ in _sides(pair, run)):
            quiet.append(pair.ident)
    assert quiet == QUIET, quiet


QUIET: list[str] = []
