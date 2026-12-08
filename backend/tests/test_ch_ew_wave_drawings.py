"""CH-EW (owner 8 Dec): Elliott wave drawings on the drawings store - the five kinds and their point counts, the wave
settings (degree, labels) allowed on wave kinds only, the round trip through the API, and the server chart renderer's
port of the wave labels (the same label forms as the Charts tab)."""
import pytest
from pydantic import ValidationError

from app.charts.drawings import ANCHORS, WAVE_KINDS, Drawing
from app.study.chart import WAVE_POINTS, wave_label
from tests.test_auth_api import client
from tests.test_phase_l_ai import _owner


def _points(n, start=100.0):
    return [{"t": f"2026-03-{2 + i:02d}T04:00:00Z", "p": start + (10 if i % 2 else 0) + i} for i in range(n)]


def test_the_five_wave_kinds_take_the_start_plus_one_point_per_wave():
    assert set(WAVE_KINDS) == set(WAVE_POINTS)
    assert {k: len(ANCHORS[k]) for k in WAVE_KINDS} == {k: len(v) + 1 for k, v in WAVE_POINTS.items()}
    assert len(ANCHORS["ew_impulse"]) == 6 and len(ANCHORS["ew_correction"]) == 4
    d = Drawing.model_validate({"kind": "ew_impulse", "anchors": _points(6), "wave": {"degree": "primary", "labels": False}})
    assert d.to_json()["wave"] == {"degree": "primary", "labels": False}
    assert Drawing.model_validate({"kind": "ew_correction", "anchors": _points(4)}).to_json().get("wave") is None
    for bad, words in (({"kind": "ew_impulse", "anchors": _points(5)}, "needs 6 anchor"),
                       ({"kind": "ew_correction", "anchors": _points(4), "wave": {"degree": "huge"}}, "degree"),
                       ({"kind": "trendline", "anchors": _points(2), "wave": {"degree": "minor"}}, "Elliott wave drawings only"),
                       ({"kind": "ew_triple", "anchors": _points(7)}, "at most 6")):
        with pytest.raises(ValidationError, match=words):
            Drawing.model_validate(bad)


def test_a_wave_drawing_round_trips_through_the_api_with_its_settings():
    me, _ = _owner("chew-me@example.com")
    body = {"kind": "ew_triangle", "anchors": _points(6), "wave": {"degree": "minute"}, "style": {"color": "#16a34a", "width": 2}}
    made = client.post("/api/charts/drawings", json={"symbol": "NIFTY 50", "drawing": body, "timeframe": "60min"}, headers=me)
    assert made.status_code == 201, made.text
    row = made.json()
    assert row["kind"] == "ew_triangle" and row["drawing"]["wave"] == {"degree": "minute", "labels": True}
    changed = dict(row["drawing"], wave={"degree": "minute", "labels": False})
    upd = client.put(f"/api/charts/drawings/{row['id']}", json={"version": row["version"], "drawing": changed}, headers=me)
    assert upd.status_code == 200, upd.text
    assert upd.json()["drawing"]["wave"]["labels"] is False


@pytest.mark.parametrize("degree,expected", [
    ("grand_supercycle", ["((I))", "((A))"]), ("supercycle", ["(I)", "(A)"]), ("cycle", ["I", "A"]), ("primary", ["1", "A"]),
    ("intermediate", ["(1)", "(A)"]), ("minor", ["1", "A"]), ("minute", ["i", "a"]), ("minuette", ["(i)", "(a)"]), ("subminuette", ["i", "a"]),
])
def test_label_forms_per_degree_match_the_charts_tab(degree, expected):
    assert [wave_label("1", degree)[0], wave_label("A", degree)[0]] == expected
    assert wave_label("1", degree)[1] is (degree in ("primary", "minute"))      # circled degrees get a ring
    assert wave_label("4", "cycle")[0] == "IV"
