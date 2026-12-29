"""TPL-SCR-2 Step 1 (owner order 29 Dec; trade-data atp/tpl-scr-2/STEP0_REPORT.md): only the merges Step 0 found EXACT.
A folded template keeps its file (`merged_into`): every strategy adopted from it decodes and runs exactly as before. Its
`merged_settings` on the target give the SAME compiled recipe on every timeframe both allow, and the target's previous
version (archive) gives the same recipe through the new version with the new setting at its default."""
import pytest

from app.strategy_templates import ids, library
from app.strategy_templates.compile import TemplateError
from tests.test_tpl_clean_merges import _recipe, _shape

MERGED = {"K2": "K1", "K3": "K1"}
VERSION_KEPT = {"K1": ({"event": "shake_test"}, 1)}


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
    _same(lambda: _recipe(source, tf, sides, {}), lambda: _recipe(target, tf, sides, dict(source.merged_settings)))


def _same(make_a, make_b):
    """Both recipes equal, or both refused the same way (an old template's own defaults that do not run on a timeframe)."""
    try:
        a = make_a()
    except TemplateError as exc:
        with pytest.raises(TemplateError) as got:
            make_b()
        assert str(got.value) == str(exc)
        return
    assert _shape(a) == _shape(make_b())


@pytest.mark.parametrize("tid", list(VERSION_KEPT))
def test_the_previous_version_gives_the_same_recipe_through_the_new_one(tid):
    settings, old_version = VERSION_KEPT[tid]
    old, new = library.get_version(tid, old_version), library.get(tid)
    assert new.version == old_version + 1
    for tf in old.allowed_timeframes:
        for sides in ("long", "short", "both"):
            _same(lambda: _recipe(old, tf, sides, {}), lambda: _recipe(new, tf, sides, settings))


def test_merged_templates_resolve_and_are_not_listed():
    listed = {t.id for t in library.templates() if library.listed(t)}
    assert not listed & set(MERGED) and set(MERGED.values()) <= listed
    for old, new in MERGED.items():
        t = library.get(old)
        assert t.merged_into == new and old in {m.id for m in library.merged_from(new)}
        strategy_id, _ = ids.adopt(t, t.allowed_timeframes[0], t.sides_default, {})
        assert ids.decode(strategy_id)[0].id == old              # a strategy adopted before the merge keeps running


def test_two_sided_logic_defaults_to_both_sides():
    assert library.get("K1").sides_default == "both"
    assert library.get("H1").sides_default == "long"          # long only by its book
