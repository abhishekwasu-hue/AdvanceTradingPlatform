"""AMW-BOT A3: the optional `EngineResult.drawables` (interface 1 unchanged; a package that leaves them empty still follows it)."""
from datetime import UTC, datetime

import pytest

from app.engine_provider.contract import (
    DRAW_CONCEPTS,
    INTERFACE_VERSION,
    ContractViolation,
    Drawable,
    DrawPoint,
    EngineResult,
)

T0 = datetime(2026, 11, 2, 4, 0, tzinfo=UTC)
T1 = datetime(2026, 11, 2, 5, 0, tzinfo=UTC)


def _pts(*prices):
    return tuple(DrawPoint(at=T0 if i == 0 else T1, price=p) for i, p in enumerate(prices))


def test_interface_stays_one_and_drawables_default_empty():
    assert INTERFACE_VERSION == 1
    assert EngineResult(interface=1, version="x").drawables == ()


def test_a_valid_wave_polyline_with_a_light_projection():
    d = Drawable(concept="wave", kind="polyline", timeframe="60", points=_pts(100.0, 110.0, 105.0), label="3?", light_from=1)
    r = EngineResult(interface=1, version="x", drawables=(d,))
    assert r.drawables[0].label == "3?" and r.drawables[0].style == "solid"


@pytest.mark.parametrize("kw, why", [
    ({"concept": "rsi_line"}, "concept"),
    ({"kind": "circle"}, "kind"),
    ({"style": "dotted"}, "style"),
    ({"kind": "box", "points": _pts(100.0)}, "point"),
    ({"light_from": 5}, "light_from"),
])
def test_a_drawable_outside_the_contract_is_refused(kw, why):
    base = {"concept": "channel", "kind": "line", "timeframe": "15", "points": _pts(100.0, 101.0)}
    with pytest.raises(ContractViolation, match=why):
        Drawable(**{**base, **kw})


def test_a_naive_time_is_refused():
    with pytest.raises(ContractViolation):
        DrawPoint(at=datetime(2026, 11, 2, 4, 0), price=1.0)


def test_the_concepts_are_generic_shape_names_only():
    # every concept maps to a chart colour token in the frontend; no method rule or number lives in a concept name
    assert all(c.replace("_", "").isalpha() for c in DRAW_CONCEPTS)
