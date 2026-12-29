"""U2 remaining blocks (SCREENER_SPEC §3 builder, SC-16; Phase 0 scope: the blocks the shipped screens use): a screen's
text -> the funnel's stages, so a pre-built Legends or breakout screen - offsets (`[1]`), arithmetic
(`0.9 * Max(high, 250)`), a range of a bar (`high - low`) - opens in the builder. Behind `screener_builder_u2` (off).

`split()` returns the top-level conjuncts the run path already counts as funnel stages (`runtime.stage_survivors`), each
as its canonical text and its AST (JSON). The builder maps a conjunct onto one of its block forms when the block writes
back exactly the same text, and keeps every other conjunct as a **formula** block - ScreenQL text edited in place and
checked by `/validate` like the rest of the screen. Parameters are inlined (a formula block holds literal values).
Nothing runs here: parse, validate, split.
"""
from __future__ import annotations

from typing import Any, Dict, List

from app.screener import nodes as n

FLAG = "screener_builder_u2"
AND_PREC = n._PREC["AND"] + 1          # how a conjunct prints inside a top-level AND (parenthesised when it is an OR / AND)


def inline(ast: n.Node, params: Dict[str, Any]) -> n.Node:
    """The screen with its $parameters replaced by their values."""
    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            if node.get("k") == "Param" and node.get("name") in params:
                value = params[node["name"]]
                if isinstance(value, bool):
                    return {"k": "Bool", "v": value}
                if isinstance(value, str):
                    return {"k": "Str", "v": value}
                return {"k": "Num", "v": float(value)}
            return {k: walk(v) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node
    return n.from_json(walk(n.to_json(ast)))


def split(ast: n.Node) -> List[Dict[str, Any]]:
    """The top-level conjuncts: {text (canonical), wrapped (as it prints inside the AND), ast (JSON)}."""
    items = list(ast.items) if isinstance(ast, n.Logic) and ast.op == "ALL" else [ast]
    return [{"text": n.to_text(i), "wrapped": n._wrap(i, AND_PREC), "ast": n.to_json(i)} for i in items]


def library_source(screen_id: str, settings: dict[str, Any] | None = None
                   ) -> tuple[tuple[str, str, dict[str, Any], str] | None, str | None]:
    """A pre-built screen -> ((text, base_tf, params, name), None) or (None, why). SCR-CLEAN: an old folded id (or a twin's
    `<long id>.short`) opens the merged screen with the settings that give its old matches; a merged screen runs the old
    definition(s) its settings pick (side both: the two sides joined by OR). `merged.SettingsError` for a setting the
    screen does not have."""
    from app.screener import library as lib
    from app.screener import merged as mg
    merged_id, chosen = mg.canonical(screen_id, settings)
    found: list[tuple[str, str, dict[str, Any]]] = []
    name: str | None = None
    options = mg.template_overrides(merged_id, chosen)          # TPL-SCR-2: a breakout screen's template settings
    for ident in mg.parts(merged_id, chosen):
        one, why = _one_source(ident, options)
        if one is None:
            return None, why
        text, base_tf, params, own_name = one
        found.append((text, base_tf, params))
        name = name or own_name
    joined, why = lib.join_parts(found)
    if joined is None:
        return None, why
    return (*joined, name or merged_id), None


def library_unset(screen_id: str, settings: dict[str, Any] | None = None) -> list[str]:
    """The Not set parameters (M94-Q2) of what `library_source` opens: an intraday or Supply & Demand scanner's, both sides'."""
    from app.screener import intraday as itd
    from app.screener import merged as mg
    from app.screener import sd_scanners as sds
    merged_id, chosen = mg.canonical(screen_id, settings)
    out: list[str] = []
    for ident in mg.parts(merged_id, chosen):
        scanner = itd.scanner(ident) or sds.scanner(ident)
        out += [u for u in (scanner.unset() if scanner is not None else []) if u not in out]
    return out


def _one_source(screen_id: str, options: dict[str, str] | None = None
                ) -> tuple[tuple[str, str, dict[str, Any], str] | None, str | None]:
    """One pre-built Legends, breakout, (M94) intraday or (M97) Supply & Demand screen id's own definition -> ((text,
    base_tf, params, name), None) or (None, why). An intraday or Supply & Demand scanner's Not set parameters are left
    out of `params` (M94-Q2). `options`: a breakout screen's template settings (TPL-SCR-2, "signal_tf" the timeframe)."""
    if screen_id.startswith("legends."):
        from app.screener import legends as lg
        card = lg.load().card(screen_id)
        if card is None:
            return None, "no such Legends card"
        return (card.source, card.base_tf, card.defaults(), card.name), None
    if screen_id.split(".", 1)[0] in ("breakouts", "breakouts_bk3", "breakouts_bk4"):      # SCR-CLEAN: BK3 / BK4 open too
        from app.screener.breakouts.templates import BY_ID, screenql, template_params
        template = BY_ID.get(screen_id.split(".", 1)[1])
        if template is None:
            return None, "no such breakout template"
        overrides: dict[str, Any] = dict(options or {})
        signal_tf = str(overrides.pop("signal_tf", template.signal_tf))
        text, why = screenql(template.screen, signal_tf, template_params(template, overrides or None))
        if text is None:
            return None, why
        return (text, signal_tf, {}, template.name), None
    if screen_id.startswith("intraday."):
        from app.screener import intraday as itd
        scanner = itd.scanner(screen_id)
        if scanner is None:
            return None, "no such intraday scanner"
        return (scanner.text, scanner.base_tf, scanner.defaults(), scanner.name), None
    if screen_id.startswith("supply_demand."):
        from app.screener import sd_scanners as sds
        found = sds.scanner(screen_id)
        if found is None:
            return None, "no such Supply & Demand scanner"
        return (found.text, found.base_tf, found.defaults(), found.name), None
    if screen_id.startswith("vsa."):
        from app.screener import vsa_scanners as vss
        found = vss.scanner(screen_id)
        if found is None:
            return None, "no such volume spread scanner"
        return (found.text, found.base_tf, found.defaults(), found.name), None          # M99 P3
    if screen_id.startswith("wyckoff."):
        from app.screener import wyckoff_scanners as wys
        found_wy = wys.scanner(screen_id)
        if found_wy is None:
            return None, "no such Wyckoff scanner"
        return (found_wy.text, found_wy.base_tf, found_wy.defaults(), found_wy.name), None   # M99 P4
    if screen_id.startswith("pa."):
        from app.screener import pa_scanners as pas
        found = pas.scanner(screen_id)
        if found is None:
            return None, "no such price pattern scanner"
        return (found.text, found.base_tf, found.defaults(), found.name), None          # M99 P6
    if screen_id.startswith("fib_ew."):
        from app.screener import fib_ew_scanners as fes
        found = fes.scanner(screen_id)
        if found is None:
            return None, "no such Fibonacci + Elliott scanner"
        return (found.text, found.base_tf, found.defaults(), found.name), None                # M99 P5
    return None, ("only Legends, breakout, intraday, Supply & Demand, volume spread, Wyckoff, price pattern and Fibonacci + Elliott"
                  " screens are opened from the server (the starters are built in the page)")


__all__ = ["FLAG", "inline", "split", "library_source", "library_unset"]
