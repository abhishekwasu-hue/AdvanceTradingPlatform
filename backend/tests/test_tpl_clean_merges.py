"""TPL-CLEAN Step 1 (owner order docs/owner-orders/ATP_ORDER_TPL_CLEAN.md, APPROVED 14 Dec): one template per idea.

A template folded into another (`merged_into`) keeps its file: every strategy adopted from it decodes and runs exactly as
before, but it has no card of its own and cannot be adopted again. Its `merged_settings` / `merged_sides` on the template it
was folded into must give the SAME recipe - every compiled part (context, setup, trigger, invalidation, exit), the setup's
kind and expiry - on every timeframe both allow. The only text differences allowed are named here, each with why it cannot
change a signal:

- G4 -> G3: G3's setup also reads `$a_structure == "any" OR ...` (true for "any") and G3's channel triggers repeat the
  wave-B / early-C state that G3's setup (a state setup: the engine drops it the bar it turns false) already requires.
- G10 -> G9 (version 3): G9's setup reads `($wave_kind == "any" AND <impulse>) OR <diagonal>`; with "diagonal" the first
  branch is false, leaving G10's own `<diagonal>`.

Plus: the wave fixture of G3 gives the same signal through G4 and through G3 with G4's settings, the Library lists no
merged card and refuses to adopt one, the target's card names what it covers, and G9's version 2 stays resolvable."""
import re
import warnings
from typing import Any

import pytest

from app.strategy_templates import compile as C
from app.strategy_templates import ids, library
from app.strategy_templates.compile import TemplateError

MERGED = {"I2": "I1", "H3": "H2", "H5": "H4", "G4": "G3", "G10": "G9"}


def _recipe(template, tf: str, sides: str, params: dict[str, Any]):
    return C.compile_recipe(template, C.resolve_settings(template, tf, sides=sides, params=params))


def _shape(recipe) -> dict[str, Any]:
    parts = {k: (p.text, dict(sorted(p.params.items())), p.kind) for k, p in recipe.parts.items() if not k[0].startswith("evidence")}
    setup = recipe.chosen_setup
    return {"parts": parts, "expiry": recipe.expiry_bars, "context": (recipe.context_on, recipe.context_timeframe),
            "has_trigger": recipe.has_trigger, "since_setup": recipe.invalidation_since_setup,
            "setup": setup.model_dump(exclude={"long", "short"})}


def _drop(params: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {k: v for k, v in params.items() if k not in keys}


def _g3_as_g4(key: tuple[str, str], text: str, params: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    name, side = key
    if name == "setup":
        text = re.sub(r'\(\$a_structure == "any" OR DowTrend\(\$wave_degree\)@\w+ != "(UP|DOWN)"\) AND ', "", text)
        return text, _drop(params, "a_structure")
    if name == "trigger":
        gate = r'^\(WaveState\(\$wave_degree\)@\w+ == "COR_B" OR \(WaveState\(\$wave_degree\)@\w+ == "COR_C" AND WaveEnd\(\$wave_degree, "current"\)@\w+ [<>]= WaveEnd\(\$wave_degree, "A"\)@\w+\)\) AND '
        return re.sub(gate, "", text), params
    return text, params


def _g9_as_g10(key: tuple[str, str], text: str, params: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    if key[0] != "setup":
        return text, params
    text = re.sub(r'\(\(\$wave_kind == "any" AND WaveType\(\$wave_degree\)@(\w+) == "IMPULSE"\) OR (WaveType\(\$wave_degree\)@\w+ == "DIAGONAL")\)',
                  r"\2", text)
    return text, _drop(params, "wave_kind")


NORMALISE = {"G4": _g3_as_g4, "G10": _g9_as_g10}


def _cases():
    for old, new in MERGED.items():
        source, target = library.get(old), library.get(new)
        styles = [None]
        style = next((p for p in source.params if p.key == "entry_style"), None)
        if style is not None:
            styles = list(style.choices)
        for tf in source.allowed_timeframes:
            if tf in target.allowed_timeframes:
                for s in styles:
                    yield old, new, tf, s


@pytest.mark.parametrize("old, new, tf, style", list(_cases()))
def test_the_merged_settings_give_the_same_recipe(old, new, tf, style):
    source, target = library.get(old), library.get(new)
    sides = source.merged_sides or source.sides_default
    own = {} if style is None else {"entry_style": style}
    try:
        a = _recipe(source, tf, sides, own)
    except TemplateError:
        return                                   # the old template's own defaults do not run on this timeframe
    b = _recipe(target, tf, sides, {**source.merged_settings, **own})
    sa, sb = _shape(a), _shape(b)
    norm = NORMALISE.get(old)
    if norm is not None:
        sb["parts"] = {k: (*norm(k, text, params), kind) for k, (text, params, kind) in sb["parts"].items()}
    assert sa == sb


def test_g3_with_g4s_settings_gives_g4s_signal_on_the_wave_fixture():
    from tests import test_wave4_templates as W
    warnings.filterwarnings("ignore")
    g3, bars, params, bar, side = W.fixture("G3", "breakout")
    g4 = library.get("G4")
    own = {k: v for k, v in params.items() if k in {p.key for p in g4.params}}
    through_g4 = W.signals(W.run(g4, bars, **own))
    through_g3 = W.signals(W.run(g3, bars, **{**own, **g4.merged_settings}))
    assert through_g4 == through_g3 == {bar: side}


def test_merged_templates_are_resolvable_but_not_listed():
    listed = {t.id for t in library.templates() if library.listed(t)}
    assert not listed & set(MERGED) and set(MERGED.values()) <= listed
    for old, new in MERGED.items():
        t = library.get(old)
        assert t.merged_into == new and not library.listed(t)
        assert old in {m.id for m in library.merged_from(new)}
        strategy_id, _ = ids.adopt(t, t.allowed_timeframes[0], t.merged_sides or t.sides_default, {})
        back, _ = ids.decode(strategy_id)                       # a strategy adopted before the merge keeps running
        assert back.id == old


def test_the_mirror_targets_now_carry_both_sides():
    for tid in ("I1", "H2", "H4"):
        assert library.get(tid).sides_default == "both"
    assert {library.get(t).merged_sides for t in ("I2", "H3", "H5")} == {"short"}


def test_g9_version_two_stays_resolvable_and_version_three_defaults_to_it():
    v2, v3 = library.get_version("G9", 2), library.get("G9")
    assert v3.version == 3 and v2.version == 2
    assert next(p for p in v3.params if p.key == "wave_kind").default == "any"
    for tf in ("5m", "15m", "1h"):
        a, b = _shape(_recipe(v2, tf, "both", {})), _shape(_recipe(v3, tf, "both", {}))
        b["parts"] = {k: (text.replace('(($wave_kind == "any" AND WaveType', "(WaveType").replace('== "IMPULSE") OR', '== "IMPULSE" OR'),
                          _drop(params, "wave_kind"), kind) for k, (text, params, kind) in b["parts"].items()}
        assert a == b


def test_a_merge_must_name_a_listed_template():
    bad = library.get("I2").model_copy(update={"merged_into": "I2"})
    with pytest.raises(ValueError):
        type(bad).model_validate(bad.model_dump(by_alias=True))
    assert all(library.get(t.merged_into).merged_into is None for t in library.templates() if t.merged_into)


def test_the_library_route_hides_merged_cards_and_names_what_they_cover():
    from tests.test_auth_api import client
    from tests.test_tpl2_routes import FLAG, _org
    org = _org("merges", FLAG, "intraday_pack", "sd_pack", "screener_waves")
    cards = {c["id"]: c for c in client.get("/api/strategy-templates", headers=org["headers"]).json()["templates"]}
    assert not set(cards) & set(MERGED)
    assert {"I1", "H2", "H4", "G3", "G9"} <= set(cards)
    assert cards["I1"]["covers"] == [{"name": "Supply zone short", "settings": {}, "sides": "short"}]
    assert cards["G9"]["covers"] == [{"name": library.get("G10").name, "settings": {"entry_style": "breakout", "wave_kind": "diagonal"},
                                      "sides": "both"}]
    refused = client.post("/api/strategy-templates/I2/adopt", headers=org["headers"], json={"timeframe": "15m"})
    assert refused.status_code == 404
    assert client.post("/api/strategy-templates/I1/adopt", headers=org["headers"],
                       json={"timeframe": "15m", "sides": "short"}).status_code == 200
