"""SCR-CLEAN F3: what the gallery's "Evidence chart" / "Fitness" chips show, derived from the REAL state.

The taxonomy rows' `evidence_ready` / `fitness_available` tags were written before the evidence charts (U8 EV1) and the
screen fitness (N3 S6a, U6 BK5) shipped and were never updated (all false). They stay in the data file untouched; the
chips read the two fields below instead, worked out per request from the flags and from what each screen actually is:

* `has_evidence_chart` - the flag `evidence_charts` is on and the screen runs as ScreenQL (the run stores an evidence
  pack for every matched symbol of any screen run, no tag check: routes.py run -> evidence_store.py).
* `has_fitness` - the flag `screener_history` is on and the screen's base timeframe is daily (screen history / fitness
  runs daily screens only, history_routes.py), or the flag `screener_breakouts_fitness` is on and the screen is a
  breakout template the daily fitness pass computes (breakouts/fitness_job.py `eod_templates`).

Pure apart from the flag values the route passes in. Informational only; nothing here ranks or recommends a screen.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any

from app.screener import taxonomy as tx

EVIDENCE_FLAG = "evidence_charts"
HISTORY_FLAG = "screener_history"
BREAKOUT_FITNESS_FLAG = "screener_breakouts_fitness"
FLAGS = (EVIDENCE_FLAG, HISTORY_FLAG, BREAKOUT_FITNESS_FLAG)
DAILY = "1d"   # screen history's base timeframe (history.BASE_TF)


_SHAPES: dict[tuple[str, str], tuple[bool, str | None]] = {}


def _shape(version: str, screen: tx.Screen) -> tuple[bool, str | None]:
    """(runs as ScreenQL, its base timeframe) of one taxonomy screen, cached per data-file version and screen id."""
    key = (version, screen.id)
    if key not in _SHAPES:
        from app.screener import library as lib
        try:
            resolved, _why = lib.resolve(screen)
        except Exception:  # noqa: BLE001 - one source's problem shows no chip for that screen, never fails the gallery
            resolved = None
        _SHAPES[key] = (resolved is not None, resolved.base_tf if resolved is not None else None)
    return _SHAPES[key]


@lru_cache(maxsize=1)
def _fitness_templates() -> frozenset:
    """The breakout template ids the daily fitness pass computes."""
    from app.screener.breakouts.fitness_job import eod_templates
    return frozenset(t.id for t in eod_templates())


def chips(screen_id: str, source: str, shape: tuple[bool, str | None], on: dict[str, bool]) -> dict[str, bool]:
    """The two chip values of one screen given its (runnable, base_tf) and the flag values."""
    from app.screener.library import BREAKOUT_SOURCES
    runnable, base_tf = shape
    evidence = bool(on.get(EVIDENCE_FLAG)) and runnable
    history = bool(on.get(HISTORY_FLAG)) and runnable and base_tf == DAILY
    breakout = (bool(on.get(BREAKOUT_FITNESS_FLAG)) and source in BREAKOUT_SOURCES
                and screen_id.split(".", 1)[-1] in _fitness_templates())
    return {"has_evidence_chart": evidence, "has_fitness": history or breakout}


def annotate(payload: dict[str, Any], taxonomy: tx.Taxonomy, on: dict[str, bool]) -> dict[str, Any]:
    """Add `has_evidence_chart` / `has_fitness` to each screen of a taxonomy payload where true (in place; returned for
    chaining). An absent field means false, so with the three flags off the payload is byte-identical to before."""
    if not any(on.get(f) for f in FLAGS):
        return payload
    by_id = {s.id: s for s in taxonomy.screens}
    for row in payload.get("screens", []):
        screen = by_id.get(row["id"])
        shape = _shape(taxonomy.version, screen) if screen is not None else (False, None)
        row.update({k: v for k, v in chips(row["id"], row["source"], shape, on).items() if v})
    return payload


__all__ = ["BREAKOUT_FITNESS_FLAG", "EVIDENCE_FLAG", "FLAGS", "HISTORY_FLAG", "annotate", "chips"]
