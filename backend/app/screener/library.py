"""U9 TX2 (docs/specs/ATP_SCREENER_TAXONOMY_ADDENDUM.md §3, §4 "TX2"): the library's confluence view, mirror screens
and watch-then-trigger lists - behind the `screener_tx2` flag (off by default), on top of `screener_v2` and
`screener_gallery`.

* **Pre-built screens as ScreenQL.** `resolve()` turns a filed screen id (taxonomy.json) into its text, timeframe and
  parameters: the U5 starters (`STARTERS`, the same text the funnel builds - frontend/src/screener/starters.json carries
  it too and both sides test it), the U7 Legends cards (their source with the default parameters) and the U6 breakout
  templates (`templates.screenql`).
* **Mirror screens.** Every long pre-built screen gets its short / breakdown mirror (`<id>.short`), generated, never
  maintained by hand: the breakout templates' mirror is the template's own down side (the breakout engine defines it);
  every other screen goes through `mirror.mirror` (the same rules on reflected prices). SCR-CLEAN: a long screen with a
  short twin is one screen with a Side setting (`merged.py`) and has no generated mirror; a screen whose rules cannot be
  mirrored has no entry (the reason is developer text, never shown on a card).
* **Confluence.** `confluence()` ranks symbols by how many different methods (taxonomy axis 1) flag them, then by how
  many screens, then by symbol - a count of agreement with each screen's result as its evidence, never a score, a pick
  or a recommendation.
* **Watch-then-trigger lists.** A list is a "ready" condition and a "trigger" condition. On the last closed bar, a
  symbol is *triggered* when the trigger holds and the ready condition held on the bar before (`transition_ast`:
  `Count(1, ready)[1] >= 1 AND trigger`), and *ready* when the ready condition holds and it has not triggered. The
  transition is itself a screen, so the existing screen alert rules give the alert on the transition (save it, then
  alert on it) - no second alert engine. Both read closed bars only (no look-ahead; Z10-a case in causal_cases).

Research only (ADR-0006): nothing here places, changes or blocks an order.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from app.screener import merged as mg
from app.screener import mirror as mr
from app.screener import nodes as n
from app.screener import taxonomy as tx
from app.screener.parser import parse

FLAG = "screener_tx2"
MIRROR_SUFFIX = ".short"
MAX_CONFLUENCE_SCREENS = 6
MIN_CONFLUENCE_SCREENS = 2
SAVED_PREFIX = "saved:"
CONFLUENCE_NOTE = ("Agreement is a count of the screens and methods whose filters held on the data shown. It is not a score or "
                   "a ranking of quality, and it does not say what to trade.")
WATCH_NOTE = ("Ready: the ready condition holds on the last closed bar. Triggered: the trigger holds on the last closed bar "
              "and the ready condition held on the bar before. Save the trigger screen to get an alert on the transition.")
MIRROR_NOTE = ("A mirror is the same rules on reflected prices (highs and lows swap, a rise becomes a fall). It is generated "
               "from the long screen, never edited by hand.")
# The U5 starters (frontend/src/screener/starters.json "text": what FunnelCanvas STARTER_BUILDS print; tested both sides).
STARTERS: Dict[str, Tuple[str, str]] = {
    "starter.momentum": ("RSI(14) > 60 AND close > EMA(close, 20)", "1d"),
    "starter.oversold": ("RSI(14) <= 30", "1d"),
    "starter.daily_trend": ("close@1d > EMA(close, 50)@1d", "1d"),
}


@dataclass(frozen=True)
class Resolved:
    """A runnable screen of the library: a filed pre-built screen, its mirror or a saved screen of the organisation."""
    ref: str
    name: str
    method: str
    setup: str
    direction: str
    source: str
    text: str
    base_tf: str
    params: Dict[str, Any] = field(default_factory=dict)
    mirror_of: Optional[str] = None
    settings: dict[str, str] = field(default_factory=dict)      # SCR-CLEAN: a merged screen's settings (Side, timeframe, ...)

    def as_dict(self) -> Dict[str, Any]:
        out = {"ref": self.ref, "name": self.name, "method": self.method, "setup": self.setup, "direction": self.direction,
               "source": self.source, "text": self.text, "base_tf": self.base_tf, "params": dict(self.params),
               "mirror_of": self.mirror_of}
        if self.settings:
            out["settings"] = dict(self.settings)
        return out


# The breakout template sources: BK1/BK2's, BK3's and BK4's (registered separately so each keeps its own flag).
BREAKOUT_SOURCES = frozenset({"breakouts", "breakouts_bk3", "breakouts_bk4"})


def _breakout_text(screen_id: str, direction: Optional[str] = None,
                   options: Optional[Dict[str, str]] = None) -> Tuple[Optional[str], str, Optional[str]]:
    """A breakout template's text; `options` (TPL-SCR-2, `merged.template_overrides`) sets template parameters and the
    timeframe it reads ("signal_tf")."""
    from app.screener.breakouts.templates import BY_ID, screenql, template_params
    template = BY_ID.get(screen_id.split(".", 1)[1])
    if template is None:
        return None, "1d", "no such breakout template"
    overrides: Dict[str, Any] = dict(options or {})
    signal_tf = str(overrides.pop("signal_tf", template.signal_tf))
    if direction:
        overrides["direction"] = direction
    text, why = screenql(template.screen, signal_tf, template_params(template, overrides or None))
    return text, signal_tf, why


def _one(source: str, ident: str, options: Optional[Dict[str, str]] = None) -> tuple[tuple[str, str, dict[str, Any]] | None, str | None]:
    """One filed (or folded, SCR-CLEAN) screen id's own definition -> ((text, base_tf, params), None) or (None, why).
    `options`: a breakout screen's template settings (TPL-SCR-2)."""
    params: Dict[str, Any] = {}
    if source == "starter":
        if ident not in STARTERS:
            return None, "no text for this starter"
        text, base_tf = STARTERS[ident]
    elif source == "legends":
        from app.screener import legends as lg
        card = lg.load().card(ident)
        if card is None:
            return None, "no such Legends card"
        text, base_tf, params = card.source, card.base_tf, card.defaults()
    elif source in BREAKOUT_SOURCES:
        found_text, base_tf, why = _breakout_text(ident, options=options)
        if found_text is None:
            return None, why
        text = found_text
    elif source == "intraday":
        from app.screener import intraday as itd
        scanner = itd.scanner(ident)
        if scanner is None:
            return None, "no such intraday scanner"
        # M94: the set values only - a Not set parameter stays a $parameter, so a run asks for it (M94-Q2)
        text, base_tf, params = scanner.text, scanner.base_tf, scanner.defaults()
    elif source == "vsa":
        from app.screener import vsa_scanners as vss
        found = vss.scanner(ident)
        if found is None:
            return None, "no such volume spread scanner"
        text, base_tf, params = found.text, found.base_tf, found.defaults()      # M99 P3: every value a reference value
    elif source == "wyckoff":
        from app.screener import wyckoff_scanners as wys
        found_wy = wys.scanner(ident)
        if found_wy is None:
            return None, "no such Wyckoff scanner"
        text, base_tf, params = found_wy.text, found_wy.base_tf, found_wy.defaults()   # M99 P4: every value a reference value
    elif source == "supply_demand":
        from app.screener import sd_scanners as sds
        found = sds.scanner(ident)
        if found is None:
            return None, "no such Supply & Demand scanner"
        # M97 PR-2: as the intraday source - the set values only; a Not set parameter stays a $parameter
        text, base_tf, params = found.text, found.base_tf, found.defaults()
    elif source == "fib_ew":
        from app.screener import fib_ew_scanners as fes
        found = fes.scanner(ident)
        if found is None:
            return None, "no such Fibonacci + Elliott scanner"
        text, base_tf, params = found.text, found.base_tf, found.defaults()      # M99 P5: every value a reference value
    elif source == "pa":
        from app.screener import pa_scanners as pas
        found = pas.scanner(ident)
        if found is None:
            return None, "no such price pattern scanner"
        text, base_tf, params = found.text, found.base_tf, found.defaults()       # M99 P6: every value a reference value
    else:
        return None, f"the {source!r} source has no ScreenQL text"
    return (text, base_tf, params), None


def join_parts(found: Sequence[tuple[str, str, dict[str, Any]]]) -> tuple[tuple[str, str, dict[str, Any]] | None, str | None]:
    """SCR-CLEAN: one definition as it is; a twin's two sides joined by OR (same timeframe, same parameter values - the two
    sides of one detector share them; anything else is refused, never guessed)."""
    if len(found) == 1:
        return found[0], None
    tfs = {tf for _, tf, _ in found}
    params: dict[str, Any] = {}
    for _, _, p in found:
        for k, v in p.items():
            if k in params and params[k] != v:
                return None, f"the two sides set ${k} differently"
            params[k] = v
    if len(tfs) != 1:
        return None, "the two sides read different timeframes"
    ast = n.Logic("ANY", [parse(text) for text, _, _ in found])
    return (n.to_text(ast), found[0][1], params), None


def resolve(screen: tx.Screen, settings: dict[str, Any] | None = None) -> tuple[Resolved | None, str | None]:
    """(the screen as ScreenQL, None) or (None, why it cannot run as text). SCR-CLEAN: a merged screen runs the old
    definition(s) its settings pick (defaults when none are given; `merged.SettingsError` for an unknown setting)."""
    _, chosen = mg.canonical(screen.id, settings)
    found: list[tuple[str, str, dict[str, Any]]] = []
    options = mg.template_overrides(screen.id, chosen)
    for ident in mg.parts(screen.id, chosen):
        one, why = _one(mg.source_of(ident), ident, options)      # TPL-SCR-2: a part is read from its own source
        if one is None:
            return None, why
        found.append(one)
    joined, why = join_parts(found)
    if joined is None:
        return None, why
    text, base_tf, params = joined
    direction = mg.side_direction(screen.id, chosen) or str(screen.tags.get("direction", "long"))
    if screen.id in mg.VARIANTS and screen.source in BREAKOUT_SOURCES:
        from app.screener.breakouts.templates import BY_ID
        template = BY_ID.get(mg.parts(screen.id, chosen)[0].split(".", 1)[1])
        if template is not None:          # the option's own reading: a long-only option ("up") of a two-sided merge
            direction = "long" if template.direction == "up" else ("short" if template.direction == "down" else "both")
    return Resolved(screen.id, screen.name, screen.method, screen.setup, direction, screen.source, text, base_tf, params,
                    settings=chosen), None


def inline_params(ast: n.Node, params: Dict[str, Any]) -> n.Node:
    """The screen with its $parameters replaced by their values (a self-contained text to save or run)."""
    data = n.to_json(ast)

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
    return n.from_json(walk(data))


def mirror_of(resolved: Resolved) -> Dict[str, Any]:
    """The `<id>.short` entry of a long screen: its text (parameters inlined) or the reason it has none."""
    entry = {"id": resolved.ref + MIRROR_SUFFIX, "mirror_of": resolved.ref, "name": f"{resolved.name} (mirror, down side)",
             "method": resolved.method, "setup": resolved.setup, "direction": "short", "base_tf": resolved.base_tf,
             "source": resolved.source, "text": None, "reason": None, "how": "reflected"}
    if resolved.source in BREAKOUT_SOURCES:
        ident = mg.parts(mg.canonical(resolved.ref)[0], resolved.settings)[0]     # a merged screen: its option's template
        text, _, why = _breakout_text(ident, "down")
        entry.update(text=text, reason=None if text else f"No mirror: {why}.", how="template_down_side")
        return entry
    m = mr.mirror(inline_params(parse(resolved.text), resolved.params))
    entry.update(text=m.text, reason=m.reason)
    return entry


def mirrors(taxonomy: tx.Taxonomy, hidden_sources: Iterable[str] = ()) -> List[Dict[str, Any]]:
    """One entry per visible long pre-built screen that has a generated mirror text. Screens that read both sides need
    none (SCR-CLEAN: a long screen with a short twin is one screen with a Side setting, so it has no generated mirror);
    a long screen whose rules cannot be mirrored gets no entry - the reason is developer text, never a card line."""
    out: List[Dict[str, Any]] = []
    for screen in tx.visible(taxonomy, hidden_sources):
        if screen.tags.get("direction") != "long" or mg.SIDE in mg.settings_for(screen.id):
            continue
        resolved, _ = resolve(screen)
        if resolved is None:
            continue
        entry = mirror_of(resolved)
        if entry["text"]:
            out.append(entry)
    return out


def _labelled(name: str, screen_id: str, settings: dict[str, str]) -> str:
    """A merged screen's name with the options it runs (the confluence rows tell an old id's side or timeframe apart)."""
    picked = [dict(s.options)[settings[s.key]] for s in mg.settings_for(screen_id) if s.key in settings]
    return f"{name} - {', '.join(picked)}" if picked else name


def resolve_ref(ref: str, taxonomy: tx.Taxonomy, hidden_sources: Iterable[str] = (),
                settings: dict[str, Any] | None = None) -> tuple[Resolved | None, str | None]:
    """A pre-built id or its `.short` mirror -> runnable screen (saved screens are resolved by the route, per tenant).
    SCR-CLEAN: an old folded id (and a twin's `<long id>.short`) resolves to the merged screen with the settings that give
    its old matches."""
    hidden = set(hidden_sources)
    is_mirror = ref.endswith(MIRROR_SUFFIX) and ref not in mg.ALIASES
    base = ref[:-len(MIRROR_SUFFIX)] if is_mirror else ref
    try:
        screen_id, chosen = mg.canonical(base, settings)
    except mg.SettingsError as exc:
        return None, str(exc)
    # TPL-SCR-2: the builder examples (the starters) are out of the library's list but their ids still resolve
    screen = next((s for s in (*taxonomy.screens, *taxonomy.examples) if s.id == screen_id and s.source not in hidden), None)
    if screen is None:
        return None, f"{ref}: no such screen in the library (or its feature is off)"
    if mg.source_of(base) in hidden:                       # TPL-SCR-2: an id folded across sources still needs its own family on
        return None, f"{ref}: no such screen in the library (or its feature is off)"
    resolved, why = resolve(screen, chosen)
    if resolved is None:
        return None, f"{ref}: {why}"
    if not is_mirror:
        return replace(resolved, ref=ref, name=_labelled(resolved.name, screen_id, chosen)), None
    if resolved.direction != "long":
        return None, f"{ref}: only long screens have a mirror"
    entry = mirror_of(resolved)
    if entry["text"] is None:
        return None, f"{ref}: this screen has no mirror"
    return Resolved(ref, entry["name"], resolved.method, resolved.setup, "short", resolved.source, entry["text"], resolved.base_tf,
                    {}, mirror_of=resolved.ref), None


# --- confluence -------------------------------------------------------------------------------------------------------

def confluence(screens: Sequence[Resolved], results: Dict[str, Dict[str, Tuple[bool, Optional[str]]]],
               symbols: Sequence[str]) -> Dict[str, Any]:
    """`results[ref][symbol] = (matched, reason)`. Rows rank symbols by distinct methods, then screens, then symbol; a
    symbol no screen flags is listed apart. Each row carries the screens that flagged it (their result is the evidence)."""
    rows: List[Dict[str, Any]] = []
    quiet: List[str] = []
    not_evaluated: Dict[str, List[Dict[str, str]]] = {}
    for symbol in symbols:
        flagged = [s for s in screens if results.get(s.ref, {}).get(symbol, (False, None))[0]]
        for s in screens:
            matched, reason = results.get(s.ref, {}).get(symbol, (False, "not run"))
            if not matched and reason:
                not_evaluated.setdefault(symbol, []).append({"ref": s.ref, "reason": reason})
        if not flagged:
            quiet.append(symbol)
            continue
        methods = sorted({s.method for s in flagged})
        rows.append({"symbol": symbol, "methods": methods, "method_count": len(methods), "screen_count": len(flagged),
                     "screens": [{"ref": s.ref, "name": s.name, "method": s.method, "setup": s.setup, "text": s.text} for s in flagged]})
    rows.sort(key=lambda r: (-r["method_count"], -r["screen_count"], r["symbol"]))
    return {"rows": rows, "unflagged": quiet, "not_evaluated": not_evaluated, "methods_run": sorted({s.method for s in screens}),
            "note": CONFLUENCE_NOTE}


# --- watch-then-trigger lists --------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class WatchList:
    id: str
    name: str
    definition: str
    method: str
    setup: str
    direction: str
    base_tf: str
    ready: str
    trigger: str
    params: Dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        ast = transition_ast(parse(self.ready), parse(self.trigger))
        return {"id": self.id, "name": self.name, "definition": self.definition, "method": self.method, "setup": self.setup,
                "direction": self.direction, "base_tf": self.base_tf, "ready": self.ready, "trigger": self.trigger,
                "params": dict(self.params), "transition": n.to_text(inline_params(ast, self.params))}


WATCH_LISTS: Tuple[WatchList, ...] = (
    WatchList("watch.pullback_ema20", "Pullback to the 20 EMA in an uptrend",
              "Ready: above a rising 50 EMA with the low near the 20 EMA. Trigger: a close above the previous bar's high.",
              "indicator", "pullback", "long", "1d",
              "close > EMA(close, 50) AND EMA(close, 20) > EMA(close, 50) AND low <= EMA(close, 20) + $near_atr * ATR(14)",
              "close > high[1]", {"near_atr": 0.25}),
    WatchList("watch.near_20_bar_high", "Close near the 20-bar high",
              "Ready: the close within a fraction of an ATR below the prior 20-bar high. Trigger: a close above that high.",
              "price_action", "breakout", "long", "1d",
              "close >= Max(high, 20)[1] - $near_atr * ATR(14) AND close <= Max(high, 20)[1]",
              "close > Max(high, 20)[1]", {"near_atr": 0.5}),
    WatchList("watch.rsi_oversold_turn", "RSI oversold, then back above 30",
              "Ready: RSI(14) at or below 30. Trigger: RSI(14) crosses back above 30.",
              "indicator", "reversal", "long", "1d",
              "RSI(14) <= 30", "CrossAbove(RSI(14), 30)"),
)
WATCH_BY_ID: Dict[str, WatchList] = {w.id: w for w in WATCH_LISTS}


def transition_ast(ready: n.Node, trigger: n.Node) -> n.Node:
    """The trigger now, the ready condition on the bar before: `Count(1, ready)[1] >= 1 AND trigger` (closed bars only)."""
    was_ready = n.Compare(">=", n.Call("Count", [n.Num(1.0), ready], {}, 1, None), n.Num(1.0))
    return n.Logic("ALL", [was_ready, trigger])


def watch_split(ready: Dict[str, Tuple[bool, Optional[str]]], triggered: Dict[str, Tuple[bool, Optional[str]]],
                symbols: Sequence[str]) -> Dict[str, Any]:
    """Triggered first (a transition this bar); ready = ready now and not triggered; the rest are neither."""
    hit = [s for s in symbols if triggered.get(s, (False, None))[0]]
    waiting = [s for s in symbols if ready.get(s, (False, None))[0] and s not in hit]
    reasons = {s: why for s in symbols for ok, why in (ready.get(s, (False, None)),) if not ok and why}
    return {"triggered": hit, "ready": waiting, "neither": [s for s in symbols if s not in hit and s not in waiting],
            "not_evaluated": reasons, "note": WATCH_NOTE}


def lint() -> List[str]:
    """The library's own lint (spec §3): every watch list filed on both axes, a definition of at most two lines, no
    advice wording, and its conditions parse."""
    taxonomy = tx.load()
    methods, setups = {m.id for m in taxonomy.methods}, {s.id for s in taxonomy.setups}
    problems: List[str] = []
    for w in WATCH_LISTS:
        if w.method not in methods or w.setup not in setups or w.method == "my_screens":
            problems.append(f"{w.id}: not filed on both axes")
        if len(w.definition) > tx.MAX_DEFINITION_CHARS or "\n" in w.definition or len(w.name) > tx.MAX_NAME_CHARS:
            problems.append(f"{w.id}: name or definition too long")
        for text in (w.name, w.definition):
            if tx.advice_words(text):
                problems.append(f"{w.id}: advice wording {tx.advice_words(text)}")
        for text in (w.ready, w.trigger):
            try:
                parse(text)
            except ValueError as exc:
                problems.append(f"{w.id}: {exc}")
    for text in (CONFLUENCE_NOTE, WATCH_NOTE, MIRROR_NOTE):
        if tx.advice_words(text):
            problems.append(f"note: advice wording {tx.advice_words(text)}")
    return problems


__all__ = ["FLAG", "MIRROR_SUFFIX", "SAVED_PREFIX", "STARTERS", "WATCH_LISTS", "WATCH_BY_ID", "Resolved", "WatchList", "confluence",
           "inline_params", "lint", "mirror_of", "mirrors", "resolve", "resolve_ref", "transition_ast", "watch_split",
           "CONFLUENCE_NOTE", "WATCH_NOTE", "MIRROR_NOTE", "MAX_CONFLUENCE_SCREENS", "MIN_CONFLUENCE_SCREENS"]
