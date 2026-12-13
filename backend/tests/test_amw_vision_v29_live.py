"""VISION LIVE, owner order 11 Dec (prompt v2.9): (A) classic trend lines / channels / S-R in the watcher - a break of a VALID
classic line or of a drawn S/R is a break (LOCAL read), a tentative one is not watched; a channel line / S-R on the plan's
side inside the plan area is a 5m pattern-watch touch. (B) the independent REVIEW before Telegram - the auto entry waits for
it, the review is stored, the settings default to ON. Made-up numbers; the private package is a fake."""
from __future__ import annotations

from app.amw_vision import auto as A
from app.amw_vision import live_store as S
from app.amw_vision import watcher as W
from tests.test_amw_vision_live import _clean, _run, bars, ist  # noqa: F401 - _clean: autouse
from tests.test_auth_api import _session_factory

AREA = {"plan": 0, "side": "buy", "low": 100.0, "high": 110.0}


def line(family, value, *, valid=None, slope=0.0, touches=None):
    return {"tf": "15m", "tf_minutes": 15, "kind": family, "value_last": value, "slope": slope,
            "last_t": ist(9, 15, day=8).isoformat(), "family": family, "touches": touches, "valid": valid}


# ------------------------------------------------------------------ (A) which drawn lines the break watch follows
def test_only_valid_classic_lines_elliott_lines_and_s_r_are_watched_for_a_break():
    lv = {"lines": [line("trendline", 95.0, valid=False, touches=2),          # tentative: drawn dashed, not watched
                    line("channel_lower", 96.0, valid=True, touches=3),
                    line("elliott", 97.0),
                    {**line("x", 98.0), "family": None, "kind": "2-4"},       # an old read without family = Elliott
                    line("support", 99.0, valid=True, touches=2)]}
    b = bars((9, 15), [105.0] * 3, day=8)
    got = W.break_items(lv, b, ist(9, 17, day=8))
    assert [x["what"] for x in got] == ["channel lower line 96 (15m)", "elliott line 97 (15m)", "2-4 line 98 (15m)",
                                        "support 99 (15m)"]
    assert all(x["event"] == "l" and x["kind"] == "line" for x in got)


def test_a_valid_rising_channel_line_is_valued_at_the_bar_from_its_slope():
    lv = {"lines": [line("channel_lower", 100.0, valid=True, slope=2.0, touches=3)]}
    b = bars((9, 15), [105.0] * 31, day=8)                    # 9:30 and 9:45: two new 15m bars after the read's last bar
    (x,) = W.break_items(lv, b, ist(9, 45, day=8))
    assert x["level"] == 104.0 and x["side_of"] == 100.0


# ------------------------------------------------------------------ (A) the plan-side touch for the 5m pattern watch
def test_plan_side_channel_low_and_support_inside_the_area_are_touch_zones():
    lv = {"areas": [AREA], "lines": [line("channel_lower", 104.0, valid=True), line("support", 106.0, valid=True),
                                     line("resistance", 108.0, valid=True),      # the other side of a buy plan
                                     line("channel_upper", 109.0, valid=True),
                                     line("support", 120.0, valid=True)]}       # outside the plan area
    b = bars((9, 15), [105.0] * 3, day=8)
    assert W.touch_zones(lv, b, ist(9, 17, day=8)) == [("buy", 104.0, 104.0, "Channel low"), ("buy", 106.0, 106.0, "S")]


def test_a_sell_plan_takes_the_upper_line_and_resistance():
    lv = {"areas": [{**AREA, "side": "sell"}], "lines": [line("channel_upper", 107.0, valid=False),
                                                         line("resistance", 103.0), line("support", 104.0)]}
    got = W.touch_zones(lv, bars((9, 15), [105.0], day=8), ist(9, 15, day=8))
    assert got == [("sell", 107.0, 107.0, "Channel high"), ("sell", 103.0, 103.0, "R")]


def test_a_pattern_at_the_channel_low_inside_the_plan_area_is_a_pattern_event(monkeypatch):
    from app.amw_vision import patterns as PT
    lv = {"areas": [AREA], "rez": [{"tf": "5m", "side": "buy", "proximal": 109.0, "distal": 108.5}],
          "lines": [line("channel_lower", 101.0, valid=True)]}
    plan = {"id": "p1", "levels": lv, "created_at": ist(9, 0, day=8).isoformat(), "fired": []}
    b = bars((9, 15), [104.0] * 5 + [101.5] * 5, day=8, spread=0.6)        # reaches 101 (channel low), not the REZ 109
    monkeypatch.setattr(PT, "found", lambda bs, i, side, t=None: [{"pattern": "hammer", "bars": [i]}])
    ev = W.pattern_events(plan, bars_1m=b, now=ist(9, 26, day=8))
    assert [(e["pattern"], e["zone"]) for e in ev] == [("hammer", "Channel low 101")]
    assert ev[0]["text"].endswith("inside Channel low 101")


# ------------------------------------------------------------------ (B) the auto entry waits for the review
def _check(review):
    raw = {"vision": {"auto": {"on": True}}}
    answer = {"decision": {"action": "TRADE_NOW", "plan_ref": "A"}, "q": {"plans": []}}
    return _run(A.on_check(None, None, answer=answer, plan={"id": "p1"}, raw_settings=raw, choice=None, lots=1,
                           now=ist(10, 0), review=review))


def test_a_review_that_did_not_pass_is_one_line_and_no_entry():
    assert _check({"entry_ok": False, "line": "Review: failed (APIStatusError) - no entry"}) == \
        ["NO ENTRY vision trade (PAPER): Review: failed (APIStatusError) - no entry"]
    assert _check({"entry_ok": False}) == ["NO ENTRY vision trade (PAPER): the review did not pass"]


def test_a_passed_review_goes_on_to_the_entry_as_before():
    assert _check({"entry_ok": True, "line": "Review: PASS"})[0].startswith("REFUSED vision trade (PAPER): no NIFTY")
    assert _check(None)[0].startswith("REFUSED vision trade (PAPER): no NIFTY")     # no review: unchanged path


# ------------------------------------------------------------------ (B) settings and the stored review
def test_review_is_on_by_default_and_the_s_r_tolerance_is_a_setting():
    ls = S.parse_live({})
    assert ls.review_on is True and ls.sr_tolerance_pct == S.DEFAULT_SR_TOLERANCE_PCT == 0.1
    ls = S.parse_live({"vision": {"review": False, "sr_tolerance_pct": 0.25}})
    assert ls.review_on is False and ls.sr_tolerance_pct == 0.25


def test_the_review_is_stored_with_the_analyst_answer_findings_and_final_answer():
    async def go():
        async with _session_factory() as s:
            review = {"verdict": "FIX", "findings": [{"id": "R3", "text": "wave 4 overlaps wave 1"}], "fixed": 1, "kept": 0,
                      "line": "Review: 1 fixed", "entry_ok": True, "analyst": {"decision": {"action": "WAIT"}},
                      "cost_usd": 0.4, "review_seconds": 30.0, "fix_seconds": 50.0, "usage": {"ignored": 1}}
            await S.save_review(s, "q:20301208T0800", mode="FULL", review=review, final={"decision": {"action": "WAIT"}},
                                now=ist(8, 10, day=8))
            await s.commit()
            (row,) = await S.reviews(s)
            assert row["verdict"] == "FIX" and row["mode"] == "FULL" and row["findings"][0]["id"] == "R3"
            assert row["analyst"] == {"decision": {"action": "WAIT"}} and row["final"] == {"decision": {"action": "WAIT"}}
            assert "usage" not in row and row["at"].startswith("2030-01-08T02:40")   # stored in UTC
            assert [k for k, _ in await S.rows(s, "rv:")] == ["rv:20301208T0800"]
    _run(go())

