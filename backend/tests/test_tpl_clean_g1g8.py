"""TPL-CLEAN Step 1b, wave group (owner order docs/owner-orders/ATP_ORDER_TPL_CLEAN.md, APPROVED 14 Dec): G1 <- L2, G8 <- L1.

L1 (zigzag wave C complete) and L2 (wave 3 from the end of wave 2) read the waves through ONE function, `FibEw`, on the
signal chart; G1 / G8 read them through the Wave* functions on the wave timeframe with a trigger style. Step 0 (report
corrections 12-13) found no G trigger that is L's rule, so version 3 of G1 and G8 adds the setting `reading`: "waves" (the
default, every part exactly as version 2) or "fib_ew" (L's own setup and invalidation, word for word, no trigger, no higher
trend, no exit). L's settings follow it, with L's keys and defaults, so a default version 3 id leaves them out (family G ids
omit trailing defaults). The Step 0 "B extreme / iv-of-C" triggers are L1's `zz_trigger` choices and come with it.

Proved here, with no text difference allowed anywhere:
- each L template with its `merged_settings` on G8 / G1 compiles to the same recipe (every part's text and settings, setup
  kind / expiry, context, lookback, flags) and the same signal sentence, for every L timeframe and every L choice;
- version 3 with its defaults compiles to version 2 on every timeframe and trigger style (version 2 stays in the archive);
- L1 / L2 keep resolving (strategies adopted from them run as before) but are no longer listed."""
from typing import Any

import pytest

from app.strategy_templates import compile as C
from app.strategy_templates import ids, library
from app.strategy_templates.compile import TemplateError

PAIRS = {"L1": "G8", "L2": "G1"}


def _recipe(template, tf: str, sides: str, params: dict[str, Any]):
    return C.compile_recipe(template, C.resolve_settings(template, tf, sides=sides, params=params))


def _shape(recipe) -> dict[str, Any]:
    parts = {k: (p.text, dict(sorted(p.params.items())), p.kind) for k, p in recipe.parts.items()}
    return {"parts": parts, "expiry": recipe.expiry_bars, "context": (recipe.context_on, recipe.context_timeframe),
            "has_trigger": recipe.has_trigger, "since_setup": recipe.invalidation_since_setup,
            "setup": recipe.chosen_setup.model_dump(exclude={"long", "short"}), "lookback": recipe.lookback,
            "fetch": recipe.fetch_lookback, "flags": recipe.required_flags}


def _l_choices(template) -> list[dict[str, Any]]:
    """The L template's defaults, then each enum / yes-no setting flipped to each other value in turn."""
    out: list[dict[str, Any]] = [{}]
    for p in template.params:
        if p.type == "enum":
            out += [{p.key: c} for c in p.choices if c != p.default]
        elif p.type == "bool":
            out.append({p.key: not p.default})
    return out


@pytest.mark.parametrize("old", sorted(PAIRS))
def test_each_l_template_is_its_g_target_with_the_fib_ew_reading(old):
    source, target = library.get(old), library.get(PAIRS[old])
    assert source.merged_into == target.id and source.merged_settings["reading"] == "fib_ew"
    checked = 0
    for tf in source.allowed_timeframes:
        assert tf in target.allowed_timeframes
        for own in _l_choices(source):
            for sides in ("both", "long", "short"):
                a = _recipe(source, tf, sides, own)
                b = _recipe(target, tf, sides, {**source.merged_settings, **own})
                assert _shape(a) == _shape(b), (old, tf, own, sides)
                if sides != "both":
                    assert (library.signal_text(source, a.settings, sides)
                            == library.signal_text(target, b.settings, sides)), (old, tf, own, sides)
                checked += 1
    assert checked >= 4 * 3 * 3


@pytest.mark.parametrize("tid", ["G1", "G8"])
def test_version_three_with_its_defaults_compiles_to_version_two(tid):
    v2, v3 = library.get_version(tid, 2), library.get(tid)
    assert (v2.version, v3.version) == (2, 3) and next(p for p in v3.params if p.key == "reading").default == "waves"
    assert [p.key for p in v3.params][:len(v2.params)] == [p.key for p in v2.params]          # the new settings at the end
    styles = next(p for p in v2.params if p.key == "entry_style").choices
    for tf in v2.allowed_timeframes:
        for style in styles:
            for extra in ({}, {"trend_relation": "any"}, {"window": "every"}, {"exit_signal": "choch"}):
                own = {"entry_style": style, **extra}
                try:
                    a = _recipe(v2, tf, "both", own)
                except TemplateError:
                    continue
                b = _recipe(v3, tf, "both", own)
                assert _shape(a) == _shape(b), (tid, tf, own)
                for side in ("long", "short"):
                    assert library.signal_text(v2, a.settings, side) == library.signal_text(v3, b.settings, side)


def test_a_default_version_three_id_is_as_short_as_version_two():
    for tid in ("G1", "G8"):
        v2, v3 = library.get_version(tid, 2), library.get(tid)
        assert ids.adopt(v3, "15m")[0] == ids.adopt(v2, "15m")[0].replace(f":{tid}:2:", f":{tid}:3:")
        sid, settings = ids.adopt(v3, "15m", "both", {"reading": "fib_ew"})
        assert len(sid) <= ids.MAX_LENGTH and ids.decode(sid) == (v3, settings)


def test_the_l_templates_still_resolve_but_are_not_listed():
    for old, new in PAIRS.items():
        t = library.get(old)
        assert not library.listed(t) and old in {m.id for m in library.merged_from(new)}
        sid, _ = ids.adopt(t, "1h")
        assert ids.decode(sid)[0].id == old                    # an L strategy adopted before the merge keeps running
