"""TPL-SCR-2 Step 5 (owner order TPL-SCR-2 v2, 29 Dec: "one engine"): a template card and a pre-built screen meet where
they run THE SAME DETECTOR.

* A card's setup is already a screen: `pages.scanner(template)` compiles the card's own setup part (the part the
  engine evaluates) into screener text with its settings. "Scan for this setup" opens exactly that text in Find setups,
  so the scan and the bot read the same detector call.
* A pre-built screen "has a card" when its detector calls are the card's: the same detector functions with the same
  kind words (the event / pattern / mode a detector is told to find, e.g. `VSA("no_demand")`), on one of the card's
  sides or on both. The card's choices are tried one setting at a time (every value of every choice setting), so a
  screen that finds what one choice of the card finds maps to the card with that choice set. Numbers (lengths,
  multipliers) are left out of the match on purpose: they are the user's settings on both sides; the screen's own
  higher-timeframe trend filter (`DowTrend(...)@tf`) is not part of the detector either.
  "Deploy as a bot" opens the trading bot with that card, its matching choice and the screen's timeframe when the card
  runs on it - a pre-fill the server checks again, never a started bot.
* Nothing here is guessed: a screen whose detector calls no card makes stays without the button.

Research and signals only (ADR-0006): nothing here places, changes or blocks an order.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Dict, FrozenSet, Iterator, List, Optional, Tuple

from app.screener import nodes as n

# Calls that are filters or plumbing around a detector, never the setup itself: the higher-timeframe trend filter a
# pre-built screen adds, and the arithmetic / smoothing helpers every family shares.
NOT_A_DETECTOR: FrozenSet[str] = frozenset({"DowTrend"})
# Direction words: a screen's long half and the card's long side say "up" / "demand" / "long"; folding them lets a
# two-sided screen match a two-sided card and a one-sided screen match one side.
_SIDE_WORDS = {"up": "long", "down": "short", "demand": "long", "supply": "short", "long": "long", "short": "short",
               "bull": "long", "bear": "short", "bullish": "long", "bearish": "short", "strength": "long", "weakness": "short"}

Key = Tuple[str, Tuple[str, ...]]


def _calls(node: Any) -> Iterator[n.Call]:
    if isinstance(node, n.Call):
        yield node
        for a in node.args:
            yield from _calls(a)
        for a in node.kwargs.values():
            yield from _calls(a)
        return
    for value in getattr(node, "__dict__", {}).values():
        if isinstance(value, list):
            for item in value:
                yield from _calls(item)
        elif hasattr(value, "__dataclass_fields__"):
            yield from _calls(value)


def detector_keys(text: str, base_tf: str, params: Dict[str, Any] | None) -> Optional[FrozenSet[Key]]:
    """The detector calls of a screen text: (function, its kind words in order) per call, side words folded to
    long / short; None when the text does not compile (it is then never matched)."""
    from app.screener import compile_screen
    from app.screener.library import inline_params
    ast, validated = compile_screen(text, base_tf=base_tf, params=dict(params or {}))
    if ast is None or not validated.ok:
        return None
    ast = inline_params(ast, dict(params or {}))
    keys = set()
    for call in _calls(ast):
        if call.name in NOT_A_DETECTOR:
            continue
        words = tuple(_SIDE_WORDS.get(a.value, a.value) for a in call.args if isinstance(a, n.Str))
        keys.add((call.name, words))
    return frozenset(keys) or None


@dataclass(frozen=True)
class CardMatch:
    """A card that runs a screen's detector: the template, the one choice setting that makes it so (empty: its
    defaults), the side(s) it runs and the timeframe to open it on (the screen's when the card runs on it)."""
    template: str
    settings: Dict[str, str] = field(default_factory=dict)
    sides: str = "both"
    timeframe: Optional[str] = None


def _choices(template: Any) -> Iterator[Dict[str, str]]:
    yield {}
    for p in template.params:
        if getattr(p, "type", None) == "enum":
            for value in p.choices:
                if value != p.default:
                    yield {p.key: value}


@lru_cache(maxsize=1)
def _card_index() -> Dict[FrozenSet[Key], List[Tuple[str, Dict[str, str], str, Tuple[str, ...]]]]:
    """Every listed card, every single-choice variant, per side and both sides -> its detector keys."""
    from app.strategy_templates import library
    from app.strategy_templates.compile import TemplateError, compile_recipe, resolve_settings
    index: Dict[FrozenSet[Key], List[Tuple[str, Dict[str, str], str, Tuple[str, ...]]]] = {}
    for t in library.templates():
        if t.merged_into:
            continue
        for choice in _choices(t):
            for tf in t.allowed_timeframes:
                try:
                    recipe = compile_recipe(t, resolve_settings(t, tf, params=dict(choice)))
                except TemplateError:
                    continue
                per_side: Dict[str, FrozenSet[Key]] = {}
                for side in recipe.settings.side_list():
                    part = recipe.part("setup", side)
                    if part is None:
                        continue
                    keys = detector_keys(part.text, recipe.settings.timeframe, dict(part.params))
                    if keys:
                        per_side[side] = keys
                for one_side, keys in per_side.items():
                    index.setdefault(keys, []).append((t.id, dict(choice), one_side, tuple(t.allowed_timeframes)))
                if len(per_side) == 2:
                    both = per_side["long"] | per_side["short"]
                    index.setdefault(both, []).append((t.id, dict(choice), "both", tuple(t.allowed_timeframes)))
                break                                   # one compiling timeframe is enough: the detector is the same
    return index


def card_for(text: str, base_tf: str, params: Dict[str, Any] | None) -> Optional[CardMatch]:
    """The card that runs this screen's detector, or None. Ties go to the card with the fewest settings changed, then
    the first card id (stable)."""
    keys = detector_keys(text, base_tf, params)
    if not keys:
        return None
    found = _card_index().get(keys)
    if not found:
        return None
    tid, choice, sides, timeframes = sorted(found, key=lambda f: (len(f[1]), f[0], f[2] != "both"))[0]
    return CardMatch(tid, choice, sides, base_tf if base_tf in timeframes else None)


def cards_by_screen(taxonomy: Any) -> Dict[str, CardMatch]:
    """Every pre-built screen that has a card -> that card (the screens' own resolved text and timeframe)."""
    from app.screener import library as screen_library
    out: Dict[str, CardMatch] = {}
    for screen in taxonomy.screens:
        resolved, _ = screen_library.resolve(screen)
        if resolved is None:
            continue
        match = card_for(resolved.text, resolved.base_tf, resolved.params)
        if match is not None:
            out[screen.id] = match
    return out
