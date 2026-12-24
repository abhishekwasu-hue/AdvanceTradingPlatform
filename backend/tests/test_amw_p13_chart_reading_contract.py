"""AMW P13: the optional ChartReading of the engine contract (interface 1 unchanged).

* CountLabel / KeyPoint / ChartReading are frozen and refuse bad values (ContractViolation), like Drawable.
* EngineResult.chart_readings is optional (empty by default) so an existing provider is unaffected.
Made-up values only.
"""
import dataclasses
from datetime import UTC, datetime, timedelta

import pytest

from app.engine_provider import contract as c

T0 = datetime(2030, 1, 7, 4, 0, tzinfo=UTC)


def _label(**kw):
    return c.CountLabel(**{"at": T0, "price": 100.0, "label": "C", "degree": 0, **kw})


def _reading(**kw):
    return c.ChartReading(**{"timeframe": "5m", "status": "PRIMARY", **kw})


def test_a_full_reading_is_accepted_and_frozen():
    r = _reading(trend="down", larger_pattern="zigzag", larger_direction="down", larger_timeframe="1h", wave_label="C",
                 wave_state="forming", wave_pattern="zigzag", b_pct=84.0,
                 labels=(_label(), _label(label="(iv)", degree=1, at=T0 + timedelta(minutes=5))), invalidation=110.0,
                 next_levels=(95.0, 94.5), deciding_level=104.0, alternate_pattern="flat", alternate_b_pct=96.0,
                 reasons=("margin", "inval_side"), key_highs=(c.KeyPoint(T0, 110.0),), key_lows=(c.KeyPoint(T0, 90.0),) * 2,
                 context_timeframe="1d", context_pattern="zigzag", context_leg="B", pending="close below 95")
    assert r.labels[1].degree == 1 and r.next_levels == (95.0, 94.5)
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.status = "NONE"  # type: ignore[misc]


def test_the_result_field_is_optional():
    assert c.EngineResult(interface=1, version="x").chart_readings == ()
    assert c.INTERFACE_VERSION == 1
    res = c.EngineResult(interface=1, version="x", chart_readings=(_reading(status="NONE"),))
    assert res.chart_readings[0].status == "NONE"


@pytest.mark.parametrize("kw", [
    {"at": datetime(2030, 1, 7, 4, 0)},                         # naive time
    {"degree": 4}, {"degree": True}, {"label": ""}, {"label": "x" * 19}, {"price": float("nan")}, {"price": "100"},
])
def test_a_bad_count_label_is_refused(kw):
    with pytest.raises(c.ContractViolation):
        _label(**kw)


def test_a_label_of_18_characters_is_the_limit():
    assert _label(label="x" * 18).label == "x" * 18


def test_a_bad_key_point_is_refused():
    with pytest.raises(c.ContractViolation):
        c.KeyPoint(datetime(2030, 1, 7), 1.0)
    with pytest.raises(c.ContractViolation):
        c.KeyPoint(T0, float("inf"))


@pytest.mark.parametrize("kw", [
    {"status": "MAYBE"}, {"trend": "sideways"}, {"larger_direction": "flat"}, {"wave_state": "done"},
    {"next_levels": (1.0, 2.0, 3.0)}, {"next_levels": (float("nan"),)}, {"reasons": ("margin", "gut_feeling")},
    {"key_highs": (c.KeyPoint(T0, 1.0),) * 3}, {"key_lows": (1.0,)}, {"labels": ("C",)}, {"invalidation": "x"},
    {"b_pct": float("nan")}, {"timeframe": ""}, {"pending": ""}, {"next_note": "gone"},
    {"area_side": "middle", "area_low": 1.0, "area_high": 2.0}, {"area_side": "demand", "area_low": 2.0, "area_high": 1.0},
    {"area_side": "supply", "area_low": 1.0}, {"area_low": 1.0, "area_high": 2.0},
    {"area_side": "demand", "area_low": float("nan"), "area_high": 2.0},
])
def test_a_bad_reading_is_refused(kw):
    with pytest.raises(c.ContractViolation):
        _reading(**kw)


def test_every_reason_id_is_accepted():
    assert _reading(reasons=c.READING_REASONS).reasons == c.READING_REASONS
    assert set(c.READING_REASONS) == {"margin", "inval_side", "trend_mismatch", "target_passed", "complete_or_extending",
                                      "no_invalidation", "inval_crossed", "y_not_beyond_w",
                                      "origin_not_visible", "leg_unchecked", "leg_subdivision", "largest_unresolved",
                                      "new_move_corrective", "new_move_unreadable", "trend_disagree"}


def test_no_next_level_carries_its_reason():
    """Owner G0 round 2b fix 5: an empty next_levels says why (every projection passed / none from this count)."""
    for note in c.NEXT_NOTES:
        assert _reading(next_note=note).next_note == note
    assert _reading().next_note is None


def test_unverified_and_the_trend_side_area():
    """Owner G0 round 3 fixes 2-4: a count whose origin / a leg could not be checked is UNVERIFIED; the action area is
    one side (demand / supply) with low < high, all three values or none."""
    assert _reading(status="UNVERIFIED", reasons=("origin_not_visible",)).status == "UNVERIFIED"
    r = _reading(area_side="supply", area_low=100.0, area_high=101.5)
    assert (r.area_side, r.area_low, r.area_high) == ("supply", 100.0, 101.5)
    assert _reading().area_side is None


def test_range_and_the_unresolved_largest_structure():
    """Owner G0 round 4 fixes 1-2: "range" is a trend word (never a larger structure's direction); the unresolved largest
    structure carries its form, direction and one short note per leg."""
    assert _reading(trend="range").trend == "range"
    with pytest.raises(c.ContractViolation):
        _reading(larger_direction="range")
    r = _reading(reasons=("largest_unresolved",), unresolved_pattern="flat", unresolved_direction="up",
                 unresolved_legs=("Leg B: 5 waves, needs 3", "Leg C: inner waves not readable as 3 or 5"))
    assert (r.unresolved_pattern, r.unresolved_legs[0]) == ("flat", "Leg B: 5 waves, needs 3")
    for bad in ({"unresolved_direction": "range"}, {"unresolved_legs": ("x" * 61,)},
                {"unresolved_legs": ("Leg A: x",) * 6}, {"unresolved_pattern": ""}):
        with pytest.raises(c.ContractViolation):
            _reading(**bad)


def test_the_trade_side_plan_and_the_new_move():
    """Owner G0 round 5 fixes 1-2: the count's own invalidation (Details) next to the plan's; the move from the
    correction's end with its forming wave and one note per leg."""
    r = _reading(invalidation=100.0, count_invalidation=120.0, move_direction="up", move_wave="4",
                 move_pattern="impulse", move_timeframe="1h", move_legs=("1 at 105.00", "2 at 102.00 (PR 0.60 of 1, TR 0.50)"))
    assert (r.invalidation, r.count_invalidation, r.move_wave, len(r.move_legs)) == (100.0, 120.0, "4", 2)
    for bad in ({"move_direction": "range", "move_wave": "4"}, {"move_wave": "4"}, {"move_direction": "up"},
                {"move_direction": "up", "move_wave": "x" * 13}, {"move_legs": ("x",) * 6}, {"move_legs": ("x" * 61,)},
                {"count_invalidation": float("nan")}):
        with pytest.raises(c.ContractViolation):
            _reading(**bad)


def test_the_new_move_points_and_its_reasons():
    """Owner G0 round 6 fixes 2-3: the new move's pivots (current degree) come with the move; its form's reasons."""
    at = datetime(2030, 1, 7, 4, 0, tzinfo=UTC)
    pts = tuple(c.CountLabel(at=at, price=100.0 + k, label=str(k + 1), degree=1) for k in range(3))
    r = _reading(move_direction="up", move_wave="4", move_points=pts, reasons=("new_move_corrective", "new_move_unreadable"))
    assert [p.label for p in r.move_points] == ["1", "2", "3"]
    for bad in ({"move_points": pts}, {"move_direction": "up", "move_wave": "4", "move_points": pts * 3},
                {"move_direction": "up", "move_wave": "4", "move_points": ("1",)}):
        with pytest.raises(c.ContractViolation):
            _reading(**bad)


def test_the_plan_pending_text_with_its_missing_steps_fits():
    """AMW-PARITY: the engine's pending carries the plan's READY / WAIT words and each missing step (161 characters on a
    real read); up to MAX_PENDING_CHARS it is accepted, longer is refused."""
    text = ("Trend: EW up, price structure range, decides 26142.05; WAIT: no area; correction pattern not near completion; "
            "no commitment candle closing up out of the area yet")
    assert len(text) == 161 and _reading(pending=text).pending == text
    assert _reading(pending="x" * c.MAX_PENDING_CHARS).pending
    with pytest.raises(c.ContractViolation):
        _reading(pending="x" * (c.MAX_PENDING_CHARS + 1))


def test_the_engine_review_line_is_a_short_review_text():
    """AMW-SELFREVIEW: the engine's own review line ("Review: PASS" / "Review: FIX - ...") is accepted up to
    MAX_REVIEW_NOTE_CHARS; longer, empty or another text is refused; a reading without it stays valid."""
    assert _reading().review_note is None
    assert _reading(review_note="Review: PASS").review_note == "Review: PASS"
    fix = "Review: FIX - R4 pending deciding level aligned"
    assert _reading(review_note=fix).review_note == fix
    assert _reading(review_note="Review: " + "x" * (c.MAX_REVIEW_NOTE_CHARS - 8)).review_note
    for bad in ("Review: " + "x" * (c.MAX_REVIEW_NOTE_CHARS - 7), "", "PASS"):
        with pytest.raises(c.ContractViolation):
            _reading(review_note=bad)


# --- AMW-MAP: inner / provisional labels, support / resistance, trend lines, the trade map ---------------------------

def _line(**kw):
    return c.TrendLine(**{"kind": "up", "at1": T0, "price1": 90.0, "at2": T0 + timedelta(hours=1), "price2": 95.0,
                          "touches": 3, "valid": True, **kw})


def test_amw_map_label_kind_is_none_inner_or_provisional():
    assert _label().kind is None
    assert _label(kind="inner").kind == "inner" and _label(label="1?", kind="provisional").kind == "provisional"
    with pytest.raises(c.ContractViolation):
        _label(kind="sub")


def test_amw_map_sr_levels_trend_lines_and_trade_map_are_accepted_and_frozen():
    r = _reading(sr_levels=(c.SRLevel("support", 95.0, 3), c.SRLevel("resistance", 110.0, 1)),
                 trend_lines=(_line(), _line(kind="channel_upper", touches=1, valid=False)),
                 trade_map=tuple(c.TradeStep(s, None, f"{s} read") for s in c.TRADE_STEPS))
    assert len(r.sr_levels) == 2 and len(r.trend_lines) == 2 and len(r.trade_map) == c.MAX_TRADE_STEPS
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.sr_levels[0].price = 1.0  # type: ignore[misc]
    assert _reading().sr_levels == () and _reading().trend_lines == () and _reading().trade_map == ()


@pytest.mark.parametrize("bad", [
    lambda: c.SRLevel("floor", 95.0, 1), lambda: c.SRLevel("support", float("nan"), 1),
    lambda: c.SRLevel("support", 95.0, 0), lambda: c.SRLevel("support", 95.0, True),
    lambda: _line(kind="side"), lambda: _line(at1=T0.replace(tzinfo=None)), lambda: _line(at2=T0),
    lambda: _line(touches=0), lambda: _line(valid=1), lambda: _line(price2=float("inf")),
    lambda: c.TradeStep("Entry", True, "x"), lambda: c.TradeStep("Trend", 1, "x"),
    lambda: c.TradeStep("Trend", True, ""), lambda: c.TradeStep("Trend", True, "x" * (c.MAX_TRADE_STEP_CHARS + 1)),
    lambda: _reading(sr_levels=(c.SRLevel("support", 95.0, 1),) * (c.MAX_SR_LEVELS + 1)),
    lambda: _reading(trend_lines=(_line(),) * (c.MAX_TREND_LINES + 1)),
    lambda: _reading(trend_lines=(c.SRLevel("support", 95.0, 1),)),
    lambda: _reading(trade_map=(c.TradeStep("Trend", True, "up"), c.TradeStep("Trend", False, "down"))),
])
def test_amw_map_bad_values_are_refused(bad):
    with pytest.raises(c.ContractViolation):
        bad()


def _check(i=1, state="pass", text="Last closed bar read first"):
    return c.ChecklistItem(f"C{i}", state, text)


def test_amw_check_checklist_plan_b_and_sr_note_are_accepted_frozen_and_optional():
    """AMW-CHECK (CHK-Q1..Q3): the checklist C1-C28, plan B and the S/R level's note are optional (older engines work)."""
    plan_b = c.PlanB("S6", "up", "WAIT", trigger=101.0, invalidation=95.0, projections=(104.0, 106.0),
                     missing=("weakening", "commitment candle"))
    r = _reading(checklist=tuple(_check(i, c.CHECK_STATES[i % 3]) for i in range(1, c.MAX_CHECKLIST_ITEMS + 1)),
                 plan_b=plan_b, sr_levels=(c.SRLevel("support", 95.0, 2, note="was resistance"),))
    assert len(r.checklist) == 28 and r.plan_b.state == "WAIT" and r.sr_levels[0].note == "was resistance"
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.plan_b.state = "READY"  # type: ignore[misc]
    assert _reading().checklist == () and _reading().plan_b is None and c.SRLevel("support", 95.0, 1).note is None
    assert c.PlanB("S1", "down", "READY").projections == () and c.INTERFACE_VERSION == 1


@pytest.mark.parametrize("bad", [
    lambda: c.ChecklistItem("X1", "pass", "x"), lambda: c.ChecklistItem("C0", "pass", "x"),
    lambda: c.ChecklistItem("C1", "ok", "x"), lambda: c.ChecklistItem("C1", "pass", ""),
    lambda: c.ChecklistItem("C1", "pass", "x" * (c.MAX_CHECK_TEXT_CHARS + 1)),
    lambda: _reading(checklist=(_check(1), _check(1))),
    lambda: _reading(checklist=tuple(_check(i) for i in range(1, c.MAX_CHECKLIST_ITEMS + 2))),
    lambda: _reading(checklist=(c.TradeStep("Trend", True, "up"),)),
    lambda: _reading(plan_b={"setup": "S6"}),
    lambda: c.PlanB("", "up", "WAIT"), lambda: c.PlanB("S6", "range", "WAIT"), lambda: c.PlanB("S6", "up", "NO TRADE"),
    lambda: c.PlanB("S6", "up", "WAIT", trigger=float("nan")), lambda: c.PlanB("S6", "up", "WAIT", invalidation=True),
    lambda: c.PlanB("S6", "up", "WAIT", projections=(1.0,) * (c.MAX_PLAN_B_PROJECTIONS + 1)),
    lambda: c.PlanB("S6", "up", "WAIT", missing=("",)),
    lambda: c.SRLevel("support", 95.0, 1, note=""), lambda: c.SRLevel("support", 95.0, 1, note="x" * 41),
])
def test_amw_check_bad_values_are_refused(bad):
    with pytest.raises(c.ContractViolation):
        bad()


def test_the_engine_count_line_is_a_short_count_text():
    """ENG-COUNT: the drawn count's rule check line ("Count: ...") is accepted up to MAX_COUNT_NOTE_CHARS; longer, empty
    or another text is refused; a reading without it stays valid."""
    assert _reading().count_note is None
    line = "Count: double three · removed: impulse (R-I3 broken); leading diagonal (R-D1 broken)"
    assert _reading(count_note=line).count_note == line
    assert _reading(count_note="Count: " + "x" * (c.MAX_COUNT_NOTE_CHARS - 7)).count_note
    for bad in ("Count: " + "x" * (c.MAX_COUNT_NOTE_CHARS - 6), "", "double three"):
        with pytest.raises(c.ContractViolation):
            _reading(count_note=bad)
