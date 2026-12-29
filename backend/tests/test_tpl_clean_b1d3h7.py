"""TPL-CLEAN Step 1b, group B (owner order docs/owner-orders/ATP_ORDER_TPL_CLEAN.md, APPROVED 14 Dec):
B1 <- B3, B4, B5 (the level kind), D3 <- D9 (the trend read on a higher timeframe), H7 <- E5 (the held count off + a
trend filter). The Step 1a mechanism (`merged_into` / `merged_settings`): the merged templates keep their files and keep
resolving for the strategies adopted from them; they have no card and cannot be adopted again.

Two proofs per target, each on every timeframe and every switch value of the old template:

1. Version 2 with its new settings at their defaults compiles to version 1's recipe (version 1 is archived word for word,
   `templates/archive/<id>.v1.json`, so every id adopted before keeps running version 1).
2. The merged template with each of its own choices compiles to the target with `merged_settings` (+ the same choice)
   to the same recipe - every compiled part, the setup's kind / expiry, the context, the lookback and the flags.

The only text difference allowed is a SETTING NAME: the target holds the merged template's setting under another name
because the name is taken (D9 `trend_period` / `pullback_period` = D3 `slow` / `fast`; B5 `n` = B1 `range_n`, B5's and
B4's `invalidation` = B1's `donchian_invalidation` / `line_invalidation`). Each such setting is renamed in the old recipe's
text AND its value carried under the new name before the comparison, so the two recipes read the same functions of the
same values: a rename cannot change a signal."""
from typing import Any

import pytest

from app.strategy_templates import compile as C
from app.strategy_templates import ids, library

V2 = {"B1": ("level_kind", "touches", "line_invalidation", "donchian_invalidation", "swing_degree", "exit_n"),
      "D3": ("trend_on", "trend_by", "context_timeframe", "swing_degree"),
      "H7": ("held_check", "use_trend", "context_timeframe", "ma_type", "trend_period")}
# merged id -> (target, setting renames old -> new, the old template's switch choices to walk)
MERGES: dict[str, tuple[str, dict[str, str], list[dict[str, Any]]]] = {
    "B3": ("B1", {}, [{"invalidation": i} for i in ("stop_level_atr", "stop_base", "stop_midpoint")]),
    "B4": ("B1", {"invalidation": "line_invalidation"}, [{"invalidation": i} for i in ("stop_level_atr", "stop_base")]),
    "B5": ("B1", {"n": "range_n", "invalidation": "donchian_invalidation"}, [{"invalidation": i} for i in ("stop_midpoint", "swing")]),
    "D9": ("D3", {"trend_period": "slow", "pullback_period": "fast"},
           [{"trend_by": t, "exit_rule": e} for t in ("average", "structure") for e in ("none", "pullback_average")]),
    "E5": ("H7", {}, [{"use_trend": u} for u in (True, False)]),
}
# a choice of the merged template whose value is named differently on the target
CHOICE = {("D9", "exit_rule", "pullback_average"): "fast_average"}


def _recipe(template, tf: str, params: dict[str, Any]):
    return C.compile_recipe(template, C.resolve_settings(template, tf, sides="both", params=params))


def _shape(recipe, rename: dict[str, str] | None = None, drop: tuple[str, ...] = ()) -> dict[str, Any]:
    rename = rename or {}

    def text(t: str) -> str:
        for old, new in rename.items():
            t = t.replace(f"${old},", f"${new},").replace(f"${old})", f"${new})")
        return t

    parts = {k: (text(p.text), {rename.get(a, a): b for a, b in sorted(p.params.items()) if a not in drop}, p.kind)
             for k, p in recipe.parts.items() if not k[0].startswith("evidence")}
    return {"parts": parts, "expiry": recipe.expiry_bars, "context": (recipe.context_on, recipe.context_timeframe),
            "has_trigger": recipe.has_trigger, "since_setup": recipe.invalidation_since_setup,
            "setup": recipe.chosen_setup.model_dump(exclude={"long", "short"}), "flags": recipe.required_flags,
            "lookback": recipe.lookback}


def _switch_choices(template, keys: tuple[str, ...]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{}]
    for key in keys:
        spec = template.param(key)
        out = [{**o, key: c} for o in out for c in (spec.choices if spec.type == "enum" else (spec.default,))]
    return out


OWN_SWITCHES = {"B1": ("range_mode", "invalidation"), "D3": ("trigger_bar", "exit_rule"), "H7": ("invalidation",)}


@pytest.mark.parametrize("tid", sorted(V2))
def test_version_two_with_its_new_settings_at_their_defaults_is_version_one(tid):
    v1, v2 = library.get_version(tid, 1), library.get_version(tid, 2)        # TPL-SCR-2: version 3 is the merged card
    assert (v1.version, v2.version) == (1, 2)
    assert [p.key for p in v2.params][:len(v1.params)] == [p.key for p in v1.params]        # the new settings at the end
    assert [p.key for p in v2.params][len(v1.params):] == list(V2[tid])
    assert set(v1.allowed_timeframes) <= set(v2.allowed_timeframes)
    checked = 0
    for tf in v1.allowed_timeframes:
        for params in _switch_choices(v1, OWN_SWITCHES[tid]):
            try:
                a = _recipe(v1, tf, params)
            except C.TemplateError:
                continue
            assert _shape(a) == _shape(_recipe(v2, tf, params), drop=V2[tid]), (tid, tf, params)
            checked += 1
    assert checked >= len(v1.allowed_timeframes)


@pytest.mark.parametrize("old", sorted(MERGES))
def test_the_merged_settings_give_the_same_recipe(old):
    target_id, rename, choices = MERGES[old]
    source, target = library.get(old), library.get(target_id)
    assert source.merged_into == target_id and set(source.allowed_timeframes) <= set(target.allowed_timeframes)
    checked = 0
    for tf in source.allowed_timeframes:
        for own in choices:
            try:
                a = _recipe(source, tf, own)
            except C.TemplateError:
                continue
            mapped = {rename.get(k, k): CHOICE.get((old, k, v), v) for k, v in own.items()}
            b = _recipe(target, tf, {**source.merged_settings, **mapped})
            assert _shape(a, rename) == _shape(b), (old, tf, own)
            checked += 1
    assert checked >= len(source.allowed_timeframes)


def test_the_merged_defaults_are_the_old_templates_defaults():
    """The settings a merged template's card used to start from are the ones its merged settings give on the target."""
    for old, (target_id, rename, _) in MERGES.items():
        source, target = library.get(old), library.get(target_id)
        tf = source.allowed_timeframes[0]
        mine = C.resolve_settings(source, tf).params
        theirs = C.resolve_settings(target, tf, params=dict(source.merged_settings)).params
        for key, value in mine.items():
            assert theirs[rename.get(key, key)] == CHOICE.get((old, key, value), value), (old, key)


def test_merged_templates_resolve_but_are_not_listed_and_old_ids_decode():
    for old, (target_id, _, _) in MERGES.items():
        t = library.get(old)
        assert not library.listed(t) and old in {m.id for m in library.merged_from(target_id)}
        sid, _ = ids.adopt(t, t.allowed_timeframes[0], "both", {})
        assert ids.decode(sid)[0].id == old
    for tid in V2:
        old_sid, _ = ids.adopt(library.get_version(tid, 1), library.get_version(tid, 1).allowed_timeframes[0], "both", {})
        assert old_sid.startswith(f"template:{tid}:1:") and ids.decode(old_sid)[0].version == 1      # adopted before: version 1


def test_the_library_lists_the_targets_and_names_what_they_cover():
    from tests.test_auth_api import client
    from tests.test_tpl2_routes import FLAG, _org
    org = _org("merges-b", FLAG, "intraday_pack", "screener_breakouts", "screener_breakouts_bk4", "screener_breakouts_b5")
    cards = {c["id"]: c for c in client.get("/api/strategy-templates", headers=org["headers"]).json()["templates"]}
    assert not set(cards) & set(MERGES) and {"B1", "D3", "H7"} <= set(cards)
    assert {c["name"] for c in cards["B1"]["covers"]} == {library.get(t).name for t in ("B2", "B3", "B4", "B5")}   # TPL-SCR-2: B2
    assert next(c for c in cards["D3"]["covers"] if c["name"] == library.get("D9").name)["settings"]["trend_on"] == "higher"
    assert {"name": library.get("E5").name, "settings": {"held_check": "off", "use_trend": True}, "sides": "both"} in cards["H7"]["covers"]
    assert client.post("/api/strategy-templates/B5/adopt", headers=org["headers"], json={"timeframe": "15m"}).status_code == 404


# The settings each B1 level kind reads (the other kinds' settings stay at their defaults - an empty field in the id).
B1_KIND_KEYS = {
    "range": ("range_mode", "range_n", "k", "vol_mult", "invalidation", "stop_mult"),
    "channel": ("range_n", "k", "vol_mult", "invalidation", "stop_mult", "touches", "swing_degree"),
    "trendline": ("range_n", "k", "vol_mult", "stop_mult", "touches", "line_invalidation", "swing_degree"),
    "donchian": ("range_n", "k", "vol_mult", "stop_mult", "donchian_invalidation", "exit_n"),
}


@pytest.mark.parametrize("kind", list(B1_KIND_KEYS))
def test_b1_ids_fit_for_each_level_kind_at_the_settings_own_steps(kind):
    """B1 v2 has 12 settings: its longest id for one level kind (the kind's own settings at their longest, floats on the
    template's 0.05 / 0.1 steps) stays within the shortest strategy_id column; a 6-decimal float is refused as before."""
    t = library.get("B1")
    worst = {"level_kind": kind}
    for p in t.params:
        if p.key not in B1_KIND_KEYS[kind]:
            continue
        if p.type == "float":
            worst[p.key] = round(p.max - 1 / 3, 2)
        elif p.type == "int":
            worst[p.key] = int(p.max) if p.max != p.default else int(p.min)
        else:
            worst[p.key] = max((c for c in p.choices if c != p.default), key=len, default=p.default)
    for tf in t.allowed_timeframes:
        sid, settings = ids.adopt(t, tf, "short", worst)
        assert len(sid) <= ids.MAX_LENGTH and ids.decode(sid) == (t, settings)
