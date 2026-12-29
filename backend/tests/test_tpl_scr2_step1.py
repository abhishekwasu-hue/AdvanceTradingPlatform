"""TPL-SCR-2 Step 1 (owner order 29 Dec; trade-data atp/tpl-scr-2/STEP0_REPORT.md): only the merges Step 0 found EXACT.
A folded template keeps its file (`merged_into`): every strategy adopted from it decodes and runs exactly as before. Its
`merged_settings` on the target give the SAME compiled recipe on every timeframe both allow, and the target's previous
version (archive) gives the same recipe through the new version with the new setting at its default."""
import re

import pytest

from app.strategy_templates import compile as C
from app.strategy_templates import ids, library
from app.strategy_templates.compile import TemplateError
from tests.test_tpl_clean_merges import _recipe, _shape

MERGED = {"K2": "K1", "K3": "K1", "H8": "H7", "H9": "H7", "B2": "B1", "B11": "B7", "E1": "D3"}
RENAMED = {"B11": {"vcp_vol_mult": "vol_mult", "vcp_invalidation": "invalidation"}, "E1": {"rsi_exit_rule": "exit_rule"}}
VERSION_KEPT = {"K1": ({"event": "shake_test"}, 1), "H7": ({"vwap_setup": "false_breakout"}, 2), "B1": ({}, 2), "B7": ({}, 2), "D3": ({}, 2)}


def _cases():
    for old, new in MERGED.items():
        source, target = library.get(old), library.get(new)
        for tf in source.allowed_timeframes:
            if tf in target.allowed_timeframes:
                for sides in ("long", "short", "both"):
                    yield old, new, tf, sides


@pytest.mark.parametrize("old, new, tf, sides", list(_cases()))
def test_the_merged_settings_give_the_same_recipe(old, new, tf, sides):
    source, target = library.get(old), library.get(new)
    _same(lambda: _recipe(source, tf, sides, {}), lambda: _recipe(target, tf, sides, dict(source.merged_settings)), RENAMED.get(old, {}))
    _same_text(source, {}, target, dict(source.merged_settings), tf, sides)


def _same_text(a, pa, b, pb, tf, sides):
    """The same signal words on every side (the merged card keeps each member's own text)."""
    try:
        sa = C.resolve_settings(a, tf, sides, pa)
    except TemplateError:
        return
    sb = C.resolve_settings(b, tf, sides, pb)
    for side in sa.side_list():
        assert library.signal_text(a, sa, side) == library.signal_text(b, sb, side)


def _same(make_a, make_b, renamed=None):
    """Both recipes equal, or both refused the same way (an old template's own defaults that do not run on a timeframe).
    `renamed`: a setting the merged card renamed (new key -> old key; a collision with the card's own setting)."""
    try:
        a = make_a()
    except TemplateError:
        with pytest.raises(TemplateError):          # refused through the card too (the wording may be the card's own)
            make_b()
        return
    sb = _shape(make_b())
    for new, old in (renamed or {}).items():
        sb["parts"] = {k: (re.sub(rf"\${new}\b", f"${old}", text), {old if p == new else p: v for p, v in params.items()}, kind)
                       for k, (text, params, kind) in sb["parts"].items()}
    assert _shape(a) == sb


@pytest.mark.parametrize("tid", list(VERSION_KEPT))
def test_the_previous_version_gives_the_same_recipe_through_the_new_one(tid):
    settings, old_version = VERSION_KEPT[tid]
    old, new = library.get_version(tid, old_version), library.get(tid)
    assert new.version == old_version + 1
    for tf in old.allowed_timeframes:
        for sides in ("long", "short", "both"):
            _same(lambda: _recipe(old, tf, sides, {}), lambda: _recipe(new, tf, sides, settings))
            _same_text(old, {}, new, settings, tf, sides)


def test_merged_templates_resolve_and_are_not_listed():
    listed = {t.id for t in library.templates() if library.listed(t)}
    assert not listed & set(MERGED) and set(MERGED.values()) <= listed
    for old, new in MERGED.items():
        t = library.get(old)
        assert t.merged_into == new and old in {m.id for m in library.merged_from(new)}
        strategy_id, _ = ids.adopt(t, t.allowed_timeframes[0], t.sides_default, {})
        assert ids.decode(strategy_id)[0].id == old              # a strategy adopted before the merge keeps running


def test_two_sided_logic_defaults_to_both_sides():
    assert library.get("K1").sides_default == library.get("H7").sides_default == "both"
    assert library.get("H1").sides_default == "long"          # long only by its book


def test_a_reversal_or_trend_setup_does_not_run_on_30_minutes():
    t = library.get("H7")
    _recipe(t, "30m", "both", {})                                # the false break keeps its 30 minutes
    for mode in ("reversal", "trend"):
        with pytest.raises(TemplateError):
            _recipe(t, "30m", "both", {"vwap_setup": mode})


def test_the_built_in_strategies_are_retired_from_the_list_and_still_resolve():
    from app.strategy_engine.registry import registry
    from tests.test_auth_api import client
    listed = client.get("/api/strategies").json()
    builtin = {s.id for s in registry.list_all()}
    assert len(builtin) == 13 and {s["id"] for s in listed if s["retired"]} == builtin
    for sid in builtin:                                          # a bot already running one still reads its name
        got = client.get(f"/api/strategies/{sid}")
        assert got.status_code == 200 and got.json()["id"] == sid
