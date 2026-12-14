"""SCR-CLEAN F3: the gallery's "Evidence chart" / "Fitness" chips follow the real state (the flags and what each screen
is), never the stale `evidence_ready` / `fitness_available` tags, which stay in the data file untouched."""
import pytest

from app.screener import gallery_state as gs
from app.screener import library as lib
from app.screener import taxonomy as tx
from tests.test_auth_api import client  # noqa: F401 - fixture
from tests.test_phase_l_ai import _owner
from tests.test_z8_tx1_taxonomy import _set_flags

ALL_ON = {f: True for f in gs.FLAGS}


def _annotated(on):
    import app.main  # noqa: F401 - registers every template source
    t = tx.load()
    return {r["id"]: r for r in gs.annotate(tx.payload(t), t, on)["screens"]}, t


def test_the_stored_tags_are_left_in_place():
    import app.main  # noqa: F401
    t = tx.load()
    assert all(not s.evidence_ready and not s.fitness_available for s in t.screens)   # the data file is not edited here


def test_flags_off_add_nothing():
    import app.main  # noqa: F401
    t = tx.load()
    assert gs.annotate(tx.payload(t), t, {}) == tx.payload(t)


def test_evidence_follows_the_flag_and_runnable_screens():
    rows, t = _annotated({gs.EVIDENCE_FLAG: True})
    for s in t.screens:
        resolved, _ = lib.resolve(s)
        assert rows[s.id].get("has_evidence_chart", False) is (resolved is not None)
        assert "has_fitness" not in rows[s.id]


def test_fitness_is_daily_screens_with_history_or_fitness_breakouts():
    from app.screener.breakouts.fitness_job import eod_templates
    rows, t = _annotated({gs.HISTORY_FLAG: True})
    for s in t.screens:
        resolved, _ = lib.resolve(s)
        assert rows[s.id].get("has_fitness", False) is (resolved is not None and resolved.base_tf == "1d")
    rows, t = _annotated({gs.BREAKOUT_FITNESS_FLAG: True})
    eod = {x.id for x in eod_templates()}
    for s in t.screens:
        want = s.source in lib.BREAKOUT_SOURCES and s.id.split(".", 1)[1] in eod
        assert rows[s.id].get("has_fitness", False) is want
    assert any(r.get("has_fitness") for r in rows.values())


def test_chips_pure():
    assert gs.chips("x.y", "pa", (False, None), ALL_ON) == {"has_evidence_chart": False, "has_fitness": False}
    assert gs.chips("x.y", "pa", (True, "1h"), ALL_ON) == {"has_evidence_chart": True, "has_fitness": False}
    assert gs.chips("x.y", "pa", (True, "1d"), {}) == {"has_evidence_chart": False, "has_fitness": False}


@pytest.fixture
def flags():
    _set_flags(screener_v2=True, screener_gallery=True)
    yield
    _set_flags(evidence_charts=False, screener_history=False)


def test_the_route_sends_the_derived_chips(flags):
    headers, _ = _owner("scr-clean-f3@example.com")
    off = client.get("/api/screener/taxonomy", headers=headers).json()
    assert off["screens"] and all("has_evidence_chart" not in s and "has_fitness" not in s for s in off["screens"])
    _set_flags(evidence_charts=True, screener_history=True)
    on = client.get("/api/screener/taxonomy", headers=headers).json()
    starters = [s for s in on["screens"] if s["source"] == "starter"]
    assert starters and all(s["has_evidence_chart"] for s in starters)
    assert {s["id"] for s in starters if s.get("has_fitness")} == {"starter.daily_trend", "starter.momentum", "starter.oversold"} & {
        s.id for s in tx.load().screens if s.source == "starter" and lib.resolve(s)[0].base_tf == "1d"}
