"""TPL-CLEAN Step 1b (owner order docs/owner-orders/ATP_ORDER_TPL_CLEAN.md, APPROVED 14 Dec): A5 <- C1-C5 (the level kind).

A5 version 2 adds two level kinds to `retest_of` (trendline_projected for C4, donchian for C5; `range_n` is the N-bar
count, forwarded as `donchian_n`) and two settings at the END of its params: `invalidation` (level - A5 version 1's own
reference, the default / pullback / both, as C1-C5's choices) and `exit_rule` (none - the default, no exit as before /
level - C1-C5's close back through the held level). With the defaults A5 version 2 compiles to version 1's text exactly.
Only the settings the Cn defaults need were added: every non-decimal choice must still fit the 80-character strategy id
(tests/test_tpl3_templates.py). C1-C5's other choices (C2's swing invalidation, the base / midpoint reference) are kept by
the strategies adopted from them and are not offered again. C1-C5 keep their files (`merged_into: "A5"`): every
strategy adopted from them decodes and runs exactly as before; they only lose their own card.

The proof compares every compiled part (setup, invalidation, exit), the setup's kind / expiry / same-bar flag and the trigger
of A5 with each Cn's `merged_settings` against Cn's own recipe on every timeframe Cn allows, after ONE named canonical
form, each step of which cannot change a signal:

- A `$setting` is replaced by its resolved value (A5 reads `$retest_of` and the literal TRUE where a Cn writes the literal
  level kind and `$retest_reversal`, `$breakout_ref`, `$n`).
- A `RetestEntry(...)` / `RetestEntryRef(...)` call is replaced by the settings the runtime actually hands to the B9
  retest (app/screener/runtime.py `retest_entry`, the `RetestEntryRef` entry and `retest_forward`): `retest_forward`
  forwards `n=` only for range / donchian, `v=` / `mode=` only for range, `touches=` only for trendline / channel /
  trendline_projected and `swing=` only for swing, and every left-out setting takes the breakout default (`_bkd`); so A5's
  extra named arguments for another level kind are never read, and an argument equal to the breakout default is the same
  call as leaving it out (C2's `swing=1` is the default swing degree A5 reads). The stop buffer (6th argument of RetestEntryRef) is read only for the `stop_*` references
  (`_retest_ref`), so it is kept only there.

The signal text stays A5's own wording (signal text is never part of a signal). The canonical equality is backed by a
behavioural check: every part's series on synthetic bars is equal for Cn and for A5 with Cn's settings.

C6 (previous-day high / low retest) is NOT merged: its setup is bound to its session (`session_bound`), which the template
schema allows only when every timeframe is intraday, while A5 allows 1d (and A5 1d strategies are adopted). Merging it would
need a schema rule change or dropping A5's 1d - an owner question, not a merge."""
import dataclasses
from typing import Any

import numpy as np
import pytest

from app.quality.lookahead import synthetic_bars
from app.screener import nodes as N
from app.screener.parser import parse
from app.screener.runtime import SymbolData, _bkd, evaluate
from app.strategy_templates import compile as C
from app.strategy_templates import ids, library

MERGED = ("C1", "C2", "C3", "C4", "C5")
_LINES = ("trendline", "channel", "trendline_projected")


def _recipe(template, tf: str, sides: str, params: dict[str, Any]):
    return C.compile_recipe(template, C.resolve_settings(template, tf, sides=sides, params=params))


def _drop(params: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {k: v for k, v in params.items() if k not in keys}


def _value(v: Any) -> Any:
    if isinstance(v, bool) or isinstance(v, str):
        return v
    return float(v)


def _forward(of: str, kw: dict[str, Any], k: Any) -> dict[str, Any]:
    """runtime.retest_forward with every left-out setting at the breakout default."""
    out: dict[str, Any] = {"min_break_atr": float(kw.get("k", k if k is not None else _bkd("min_break_atr")))}
    if of == "range":
        out["range_n"] = int(kw.get("n", _bkd("range_n")))
        out["vol_mult"] = float(kw.get("v", _bkd("vol_mult")))
        out["range_mode"] = str(kw.get("mode", _bkd("range_mode")))
    if of == "donchian":
        out["donchian_n"] = int(kw.get("n", _bkd("donchian_n")))
    if of in _LINES:
        out["tl_min_touches"] = float(kw.get("touches", _bkd("tl_min_touches")))
    if of == "swing":
        out["swing_degree"] = int(kw.get("swing", _bkd("swing_degree")))
    return out


def _canon(node: Any, params: dict[str, Any]) -> Any:
    if isinstance(node, N.Param):
        return ("value", _value(params[node.name]))
    if isinstance(node, (N.Num, N.Str, N.Bool)):
        return ("value", _value(node.value))
    if isinstance(node, list):
        return tuple(_canon(x, params) for x in node)
    if isinstance(node, N.Call) and node.name in ("RetestEntry", "RetestEntryRef"):
        a = [_canon(x, params)[1] for x in node.args]
        kw = {name: _canon(x, params)[1] for name, x in node.kwargs.items()}
        at = lambda i, default: a[i] if len(a) > i else default        # noqa: E731
        if node.name == "RetestEntry":
            of = at(1, _bkd("retest_of"))
            eff = {"side": a[0], "retest_of": of, "retest_max_bars": float(at(2, _bkd("retest_max_bars"))),
                   "retest_reversal": bool(at(3, _bkd("retest_reversal"))), **_forward(of, kw, at(7, None))}
        else:
            what, of = at(0, "level"), at(2, _bkd("retest_of"))
            eff = {"what": what, "side": a[1], "retest_of": of, "retest_max_bars": float(at(3, _bkd("retest_max_bars"))),
                   "retest_reversal": bool(at(4, _bkd("retest_reversal"))), **_forward(of, kw, None)}
            if what.startswith("stop_"):
                eff["stop_mult"] = float(at(5, _bkd("stop_atr_mult")))
        return (node.name, node.offset, node.tf, tuple(sorted(eff.items())))
    if dataclasses.is_dataclass(node):
        return (type(node).__name__,) + tuple(_canon(getattr(node, f.name), params) for f in dataclasses.fields(node)
                                               if f.name != "pos")
    if isinstance(node, dict):
        return tuple(sorted((k, _canon(v, params)) for k, v in node.items()))
    return node


def _shape(recipe) -> dict[str, Any]:
    parts = {k: (_canon(parse(p.text), p.params), p.kind) for k, p in recipe.parts.items()}
    setup = recipe.chosen_setup
    return {"parts": parts, "expiry": recipe.expiry_bars, "has_trigger": recipe.has_trigger,
            "since_setup": recipe.invalidation_since_setup, "context": (recipe.context_on, recipe.context_timeframe),
            "setup": setup.model_dump(exclude={"long", "short"})}


def _cases():
    for old in MERGED:
        for tf in library.get(old).allowed_timeframes:
            yield old, tf


@pytest.mark.parametrize("old, tf", list(_cases()))
def test_a5_with_the_merged_settings_gives_the_same_recipe(old, tf):
    source, target = library.get(old), library.get("A5")
    assert source.merged_into == "A5" and tf in target.allowed_timeframes
    a = _recipe(source, tf, source.sides_default, {})
    b = _recipe(target, tf, source.sides_default, dict(source.merged_settings))
    assert set(a.parts) == set(b.parts)
    assert _shape(a) == _shape(b)


@pytest.mark.parametrize("old", MERGED)
def test_the_merged_settings_give_the_same_series_on_synthetic_bars(old):
    source, target = library.get(old), library.get("A5")
    fired = 0
    for tf, seed, n in (("15m", 1, 1500), ("15m", 2, 1500), ("1d", 7, 600)):
        bars = synthetic_bars(n, tf=tf, seed=seed)
        a = _recipe(source, tf, "both", {})
        b = _recipe(target, tf, "both", dict(source.merged_settings))
        for key, part in a.parts.items():
            sa = evaluate(part.ast, SymbolData("S", {tf: bars}), base_tf=tf, params=part.params)
            sb = evaluate(b.parts[key].ast, SymbolData("S", {tf: bars}), base_tf=tf, params=b.parts[key].params)
            va, vb = np.asarray(sa, dtype=float), np.asarray(sb, dtype=float)
            np.testing.assert_array_equal(va, vb, err_msg=f"{old} {tf} {key}")
            if key[0] == "setup":
                fired += int(np.nansum(va))
    assert fired > 0                                             # the bars do reach a retest: the check is not vacuous


@pytest.mark.parametrize("tf", ["5m", "15m", "30m", "1h", "1d"])
@pytest.mark.parametrize("retest_of", ["swing", "range", "trendline", "channel"])
def test_a5_version_two_defaults_are_version_one_text_for_text(tf, retest_of):
    v1, v2 = library.get_version("A5", 1), library.get("A5")
    assert (v1.version, v2.version) == (1, 2)
    assert [p.key for p in v2.params] == [p.key for p in v1.params] + ["invalidation", "exit_rule"]
    for side in ("long", "short", "both"):
        a = _recipe(v1, tf, side, {"retest_of": retest_of})
        b = _recipe(v2, tf, side, {"retest_of": retest_of})
        assert {k: (p.text, p.params, p.kind) for k, p in a.parts.items()} == \
            {k: (p.text, _drop(p.params, "invalidation", "exit_rule"), p.kind) for k, p in b.parts.items()}
        assert _shape(a) == _shape(b) and b.part("exit_signal", "long") is None


def test_a_version_one_a5_strategy_still_decodes_to_version_one():
    v1 = library.get_version("A5", 1)
    strategy_id, _ = ids.adopt(v1, "1d", "both", {})
    back, _ = ids.decode(strategy_id)
    assert (back.id, back.version) == ("A5", 1)


def test_c1_to_c5_are_resolvable_but_not_listed_and_c6_stays():
    listed = {t.id for t in library.templates() if library.listed(t)}
    assert not listed & set(MERGED) and {"A5", "C6"} <= listed
    assert {t.id for t in library.merged_from("A5")} == set(MERGED)
    assert library.get("C6").merged_into is None
    for old in MERGED:
        t = library.get(old)
        strategy_id, _ = ids.adopt(t, t.allowed_timeframes[0], t.sides_default, {})
        back, _ = ids.decode(strategy_id)                        # a strategy adopted before the merge keeps running
        assert back.id == old
