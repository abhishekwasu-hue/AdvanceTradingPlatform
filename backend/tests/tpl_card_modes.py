"""TPL-SCR-2: the settings one setup of a merged card reads (a card with a setup setting holds several old templates, each
reading its own settings). Used by the id-length tests: each setup's own settings at their longest must fit the 80
characters; a mix with settings another setup reads (and this one ignores) may not (OPEN_QUESTIONS TPL-Q5)."""
import re
from typing import Any, Dict, Set

from app.strategy_templates.schema import SignalTextSwitch, Template

SETUP_SETTING = {"K1": "event", "H7": "vwap_setup", "B7": "base_kind", "D3": "pullback_by"}


def _walk(node: Any, params: Dict[str, Any], out: Set[str]) -> None:
    if node is None:
        return
    by = getattr(node, "by", None)
    variants = getattr(node, "variants", None)
    if isinstance(by, str) and isinstance(variants, dict):
        out.add(by)
        _walk(variants[str(params[by])], params, out)
        for key in ("timeframe_param", "enabled_by"):
            if getattr(node, key, None):
                out.add(getattr(node, key))
        return
    data = node.model_dump() if hasattr(node, "model_dump") else node
    out.update(re.findall(r"\$(\w+)", str(data)))
    for key in ("timeframe_param", "enabled_by", "when"):
        if isinstance(data, dict) and data.get(key):
            out.add(data[key])


def read_settings(template: Template, params: Dict[str, Any]) -> Set[str]:
    """The settings the setup chosen by `params` (defaults for the rest) reads."""
    full = {p.key: p.default for p in template.params} | params
    out: Set[str] = set()
    for part in (template.context, template.setup, template.trigger, template.invalidation, template.exit_signal):
        _walk(part, full, out)
    texts: Any = template.signal_text
    while isinstance(texts, SignalTextSwitch):
        out.add(texts.by)
        texts = texts.variants[str(full[texts.by])]
    out.update(p.when for p in (*texts.long, *texts.short) if p.when)
    for c in template.constraints:
        for side in (c.left, c.right):
            if isinstance(side, str) and side in full and {c.left, c.right} & out:
                out.add(side)
    return out


def per_setup(template: Template, worst: Dict[str, Any]):
    """(setup choice, the worst settings that setup reads) for each choice of the card's setup setting; one pair (None,
    worst) for a card without one."""
    key = SETUP_SETTING.get(template.id)
    if key is None:
        yield None, worst
        return
    for choice in template.param(key).choices:
        chosen = worst | {key: choice}
        keys = read_settings(template, chosen)
        yield choice, {k: v for k, v in chosen.items() if k in keys}


def timeframe(template: Template, params: Dict[str, Any], wanted: str) -> str:
    """`wanted` when the chosen setup runs on it, else the setup's first allowed timeframe (B7's contraction: Daily)."""
    by = template.timeframes_by
    if by is None or str(params.get(by.by, template.param(by.by).default)) not in by.allowed:
        return wanted
    allowed = by.allowed[str(params.get(by.by, template.param(by.by).default))]
    return wanted if wanted in allowed else allowed[0]
