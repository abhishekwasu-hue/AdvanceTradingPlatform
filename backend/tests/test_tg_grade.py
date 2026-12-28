"""TG-GRADE (owner order 14): the contract's grade fields, the reading JSON, the Telegram note's eight steps and the
chart's plan levels. Synthetic values only (no market data)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.amw_a1 import chart as C
from app.amw_vision import engine_chart as EC
from app.amw_vision import fallback as FB
from app.engine_provider import contract as K
from app.signals.language import is_clean

T0 = datetime(2030, 1, 7, 4, 0, tzinfo=UTC)


def _plan(**kw):
    base = dict(side="up", state="WATCH", area_low=100.0, area_high=104.0, area_line="Y = 1 W + C = 1.618 A",
                context_low=80.0, context_high=84.0, context_timeframe="1d", trigger_price=104.0,
                trigger_rule="a 15m candle closes beyond the previous candle's high", trigger_planned=True,
                entry_rule="the next bar's open after the trigger", sl_price=100.0, sl_points=4.0, invalid=90.0,
                targets=(K.GradeTarget(name="T1", formula="5 = 1", price=130.0, points=26.0),
                         K.GradeTarget(name="T2", formula="5 = .618 x (1 to 3)", price=150.0, points=46.0)),
                r_multiple=6.5, horizon_verdict="context, not a trade", horizon_reason="T1 is 26 points, beyond 20",
                option_structure="bull put spread", option_sold_strike=95.0, option_note="chain not given",
                missing=("price has not reached the area",), review_result="PASS",
                settings=(K.GradeSetting(name="typical_move_points", value="20", provisional=False),
                          K.GradeSetting(name="sl_buffer_points", value="0", provisional=True)),
                cases=("complete at its extreme so far 106.00 (0.236 retracement of wave 3): T1 132.00 - 5 = 1",))
    base.update(kw)
    return K.GradePlan(**base)


def _reading(**kw):
    return K.ChartReading(timeframe="15m", status="PRIMARY", tree_line="D: 4? of a leading diagonal · 1h: (y)? of 4",
                          labels=(K.CountLabel(at=T0, price=100.0, label="c?", degree=2, pivot_id="p7"),),
                          grade=_plan(), zones=(K.GradeZone(kind="demand", low=101.0, high=103.0, strength="strong"),),
                          **kw)


def test_the_contract_carries_the_tree_the_plan_and_the_zones():
    r = _reading()
    assert r.labels[0].degree == 2 and r.labels[0].pivot_id == "p7"
    assert r.grade.state == "WATCH" and [t.name for t in r.grade.targets] == ["T1", "T2"]


@pytest.mark.parametrize("kw", [{"state": "GO"}, {"side": "long"}, {"area_low": 105.0}, {"area_high": None},
                                {"horizon_verdict": "maybe"}, {"cases": ("a", "b", "c")},
                                {"targets": (K.GradeTarget(name="T1", formula="5 = 1", price=1.0),) * 2}])
def test_a_bad_plan_is_refused(kw):
    with pytest.raises(K.ContractViolation):
        _plan(**kw)


def test_more_than_two_zones_or_a_long_pivot_id_is_refused():
    z = K.GradeZone(kind="supply", low=1.0, high=2.0, strength="weaker")
    with pytest.raises(K.ContractViolation):
        K.ChartReading(timeframe="15m", status="NONE", zones=(z, z, z))
    with pytest.raises(K.ContractViolation):
        K.CountLabel(at=T0, price=1.0, label="a", degree=1, pivot_id="p" * 13)


def test_the_reading_json_carries_the_grade():
    j = C.reading_json(_reading())
    assert j["tree_line"].startswith("D: 4?") and j["labels"][0]["pivot_id"] == "p7"
    g = j["grade"]
    assert g["area"] == {"low": 100.0, "high": 104.0, "line": "Y = 1 W + C = 1.618 A"}
    assert g["trigger"]["planned"] is True and g["targets"][0] == {"name": "T1", "formula": "5 = 1", "price": 130.0,
                                                                   "points": 26.0}
    assert g["option"]["sold"] == 95.0 and g["settings"][1]["provisional"] is True
    assert j["zones"] == [{"kind": "demand", "low": 101.0, "high": 103.0, "strength": "strong"}]


def _frames():
    bars = tuple(K.Bar(start=T0 + timedelta(minutes=15 * i), end=T0 + timedelta(minutes=15 * (i + 1)), open=110.0,
                       high=112.0 + i % 3, low=106.0 - i % 2, close=111.0) for i in range(30))
    reading = C.reading_json(_reading())
    return [FB.EngineFrame(tf="15m", bars=bars, as_of=T0, reading=reading, plan=True, version="0.35.0")]


def test_the_note_has_the_order_sections_with_the_version_and_no_call_words():
    frames = _frames()
    obj = FB.engine_answer(frames[0].reading, tf="15m", as_of=T0, last=111.0)
    text = FB.note_text(obj, frames, label="x", kind=None)
    assert "AMW A1 engine 0.35.0" in text and " · read " in text
    for want in ("Wave count", "D: 4? of a leading diagonal", "Area of record (15 min, buyer side): 100 - 104",
                 "Context area (Daily, not a trade): 80 - 84", "State (15 min): WATCH", "Trigger (planned) >104",
                 "Risk level: 100 (4 pts)", "T1: 130 (26 pts) - 5 = 1", "Horizon: context, not a trade",
                 "bull put spread: short 95", "Review: PASS", "risk-level buffer (points) 0", "Case: complete"):
        assert want in text, want
    assert is_clean(text)
    assert "sl_buffer_points" not in text                 # setting names in plain words
    assert "Count (15 min)" not in text                    # one tree line, not a count line per chart


def test_the_chart_draws_the_plan_levels_dashed_until_ready_and_no_far_zone():
    fr = _frames()[0]
    far = {"type": "zone_demand", "label": "Demand area", "points": [{"at": T0.isoformat(), "price": 10.0},
                                                                     {"at": T0.isoformat(), "price": 12.0}]}
    dr = EC.drawing(list(fr.bars), [far], fr.reading, plan=True)
    kinds = {lv["kind"]: lv for lv in dr.grade}
    assert set(kinds) == {"trigger", "risk", "t1", "t2", "invalid"}
    assert not kinds["trigger"]["solid"] and not kinds["t1"]["solid"]
    assert kinds["t2"]["edge"] == "top"                     # far above: pinned at the edge, the chart not squeezed
    names = [a.get("label") for a in dr.areas]
    assert "Area" in names and "Demand zone" in names and all(a["low"] > 50 for a in dr.areas)
    ready = dict(fr.reading, grade=dict(fr.reading["grade"], state="READY",
                                        trigger=dict(fr.reading["grade"]["trigger"], planned=False)))
    assert all(lv["solid"] for lv in EC.drawing(list(fr.bars), [], ready, plan=True).grade)
    assert EC.render(fr, 30, "t", "15 min")[:4] == b"\x89PNG"


def test_with_the_count_tree_only_the_grade_areas_are_drawn():
    """Owner 27 Dec ("Not satisfactory"): an older engine area box inside the chart's price span is not drawn next to the
    grade's area of record and zones; a reading without the tree (older engine) keeps its areas as before."""
    fr = _frames()[0]
    lo, hi = min(b.low for b in fr.bars), max(b.high for b in fr.bars)
    old = {"type": "zone_demand", "concept": "zone_demand", "kind": "box", "label": "Demand area",
           "points": [{"at": T0.isoformat(), "price": lo - 5}, {"at": T0.isoformat(), "price": hi - 1}]}
    names = [a.get("label") for a in EC.drawing(list(fr.bars), [old], fr.reading, plan=True).areas]
    assert "Demand area" not in names and "Area" in names and "Demand zone" in names
    plain = {k: v for k, v in fr.reading.items() if k not in ("tree_line", "grade", "zones")}
    assert [a.get("label") for a in EC.drawing(list(fr.bars), [old], plain, plan=True).areas] == ["Demand area"]


def test_the_terminal_layer_gets_the_plan_levels_with_their_tags():
    from app.amw_vision import chart_layer as CL
    fr = _frames()[0]
    item = FB.layer_item(fr, 30)
    got = {x["kind"] for x in CL.draw_of({"15m": item}, "15m")["levels"]}
    assert {"trigger", "sl", "t1", "invalid"} <= got


def test_only_the_settings_he_set_are_passed_to_the_engine():
    assert FB.grade_settings({"vision": {"typical_move": "100-200", "caps": {}}}) == {"typical_move_points": "100-200"}
    assert FB.grade_settings({"vision": {}}) == {} and FB.grade_settings(None) == {}
