"""VISION LIVE addendum 5 (owner): the 08:00 FULL read is skipped while the current plan still holds (code, no AI); any
condition false -> the FULL read runs and the line names it; the weekly reads / cost / time report."""
from __future__ import annotations

from app.amw_vision import live as L
from app.amw_vision import live_store as S
from app.amw_vision import skip as SK
from tests.test_amw_vision_live import LEVELS, _clean, _owner, _run, fake_private, ist  # noqa: F401 - _clean: autouse
from tests.test_auth_api import _session_factory

# 2030-01-07 is a Monday. The plan: made at 08:00 Tuesday (day 8), reference 125, levels 90 / 100 / 110 / 140 / 160.


def _plan(**over):
    p = {"id": "p1", "levels": LEVELS, "ref_close": 125.0, "fired": [], "created_at": ist(8, 0, day=8).isoformat(),
         "status": S.NOT_REVIEWED, "json": {"q": {"plans": [{"bar_window": "5m bars 300-400"}]}}}
    return {**p, **over}


def _layer(n=300, last=ist(15, 25, day=7)):
    return {"plan_id": "p1", "tfs": {"5m": {"bars": [[last.isoformat(), 1, 1]] * n}}}


def _decide(plan=None, layer=None, **kw):
    args = {"now": ist(8, 0, day=9), "holidays": [], "prev_close": 128.0, "implied_open": 131.0, "max_age": 3,
            "after_expiry": True, "expiry_yesterday": False}
    return SK.decide(_plan() if plan is None else plan, _layer() if layer is None else layer, **{**args, **kw})


def test_bar_window_texts():
    assert SK.window_of("5m bars 300-310 (1.0 x the 53-bar wave 1 from bar 252)") == ("5m", 310)
    assert SK.window_of("Area expected in daily bars 272-298") == ("1d", 298)
    assert SK.window_of("Wave 4 end: 1h 315-319 (deep) or 327-335 (sideways) = 5m 47") == ("1h", 335)
    assert SK.window_of("About 20-53 5m bars after the trigger") is None          # relative: not readable
    assert SK.window_of([5, 50]) is None and SK.window_of(None) is None


def test_bars_after_counts_closed_bars_of_trading_sessions():
    last = ist(15, 25, day=7)                                                    # the Monday's last 5m bar
    assert SK.bars_after(last, 5, ist(8, 0, day=8)) == 0                         # nothing new before the open
    assert SK.bars_after(last, 5, ist(10, 0, day=8)) == 9                        # 09:15 ... 09:55
    assert SK.bars_after(ist(15, 15, day=7), 60, ist(8, 0, day=9)) == 7          # one full session of 1h bars
    assert SK.bars_after(ist(9, 15, day=7), 1440, ist(8, 0, day=9)) == 1         # Tuesday's daily bar
    assert SK.bars_after(ist(15, 25, day=11), 5, ist(8, 0, day=14)) == 0         # the weekend has no bars


def test_age_counts_today_and_only_sessions():
    assert SK.sessions_age(ist(8, 0, day=8), ist(8, 0, day=9).date()) == 2
    assert SK.sessions_age(ist(15, 40, day=7), ist(8, 0, day=8).date()) == 1     # made after the close: from the next one
    assert SK.sessions_age(ist(8, 0, day=11), ist(8, 0, day=14).date()) == 2     # Friday -> Monday


def test_all_true_skips():
    d = _decide()
    assert d == {"skip": True, "failed": None, "age": 2, "max": 3}
    assert SK.skip_line(d) == "FULL skipped - price inside the plan (age 2/3). Watching triggers."


def test_each_condition_false_runs_the_full_read_and_names_it():
    broken = _plan(status="BROKEN", broken={"kind": "invalidation", "level": 90.0})
    assert _decide(broken)["failed"] == "plan broken (invalidation 90)"                                    # 1
    assert _decide(prev_close=141.0)["failed"] == "previous close 141 is beyond the plan level 140"        # 2
    assert _decide(implied_open=108.0)["failed"] == "GIFT implied open 108 is beyond the plan level 110"   # 2
    zone = _plan(levels={**LEVELS, "zones": [{"kind": "demand", "distal": 127.0}]})
    assert _decide(zone)["failed"] == "previous close 128 is beyond the demand zone distal 127"
    assert _decide(_plan(fired=["a", "c"]))["failed"] == "T1 reached"                                     # 3
    assert _decide(layer=_layer(n=401))["failed"] == "plan 1 bar window passed (5m bar 400)"               # 4
    vague = _plan(json={"q": {"plans": [{"bar_window": "soon"}]}})
    assert _decide(vague)["failed"] == "plan 1 bar window not readable"
    assert _decide(max_age=1)["failed"] == "plan age 2/1 sessions"                                         # 5
    assert _decide(expiry_yesterday=True)["failed"] == "first session after an expiry"                     # 6
    assert _decide(expiry_yesterday=True, after_expiry=False)["skip"] is True                              # his setting off
    assert _decide(prev_close=None)["failed"] == "previous close not known"
    assert SK.skip_line(_decide(prev_close=141.0)) == "FULL read runs - previous close 141 is beyond the plan level 140."


def test_gift_not_available_uses_the_close_alone():
    assert _decide(implied_open=None)["skip"] is True


def test_a_drawn_line_counts_at_its_value_now():
    line = {"kind": "wave", "value_last": 120.0, "slope": 1.0, "tf_minutes": 60, "last_t": ist(15, 15, day=7).isoformat()}
    held = _plan(levels={**LEVELS, "lines": [line]})                  # 120 + 7 bars of Tuesday = 127 at Wednesday 08:00
    assert _decide(held)["failed"] == "previous close 128 is beyond the wave line 127"
    assert _decide(held, prev_close=126.0, implied_open=126.5)["skip"] is True


def test_week_text_and_counts():
    async def go():
        async with _session_factory() as s:
            await S.count_read(s, ist(8, 0, day=7).date(), "FULL", 1.5, 240.0)
            await S.count_skip(s, ist(8, 0, day=8).date())
            await S.count_read(s, ist(8, 0, day=8).date(), "CHECK", 0.5, 60.0)
            await S.count_read(s, ist(8, 0, day=9).date(), "CHECK", 0.3, 120.0)
            await s.commit()
            return await S.week(s, [ist(0, 0, day=d).date() for d in (7, 8, 9)])
    w = _run(go())
    assert S.week_text("2030-W02", w) == ("Vision week 2030-W02: FULL 1 run / 1 skipped · LOCAL 0 · REVISE 0 · CHECK 2\n"
                                          "Cost: FULL $1.50 · CHECK $0.80 · total $2.30\n"
                                          "Average time: FULL 4.0 min · CHECK 1.5 min")


def test_max_age_and_expiry_settings():
    assert S.parse_live({}).plan_max_age == 3 and S.parse_live({}).full_after_expiry is True
    ls = S.parse_live({"vision": {"plan_max_age": 5, "full_after_expiry": "off"}})
    assert ls.plan_max_age == 5 and ls.full_after_expiry is False
    assert S.parse_live({"vision": {"plan_max_age": 0}}).plan_max_age == 3


def _tick_env(monkeypatch, P, ltp):
    _owner(monkeypatch, P)

    async def hol(s, ex="NSE", year=None):
        return set()

    class Adapter:
        async def get_ltp_for_symbol(self, *a):
            return ltp

    async def adapter(s, tid, now):
        return Adapter()

    async def gift(s, user):
        return None, None, None
    monkeypatch.setattr("app.market_data.calendar.family_holidays", hol)
    monkeypatch.setattr(L, "owner_adapter", adapter)
    monkeypatch.setattr("app.amw_vision.supply.gift_price", gift)


def _tick_at_0800(plan_over):
    async def go():
        async with _session_factory() as s:
            await S.put(s, "plan", _plan(**plan_over))
            await S.put(s, "layer", _layer())
            await s.commit()
        did = await L.tick(_session_factory, ist(8, 0, day=9))
        again = await L.tick(_session_factory, ist(8, 5, day=9))
        async with _session_factory() as s:
            return did, again, [v for _, v in await S.rows(s, "q:")], await S.day(s, ist(8, 0, day=9).date())
    return _run(go())


def test_tick_skips_the_0800_full_read_while_the_plan_holds(monkeypatch):
    P = fake_private()
    _tick_env(monkeypatch, P, 128.0)
    did, again, queue, day = _tick_at_0800({})
    assert (did, again, queue, day["skipped"]) == ("pre-open FULL skipped", "idle", [], 1)
    notes = [c[1][2] for c in P.tg.calls if c[0] == "send_note"]
    assert notes == ["FULL skipped - price inside the plan (age 2/3). Watching triggers. (GIFT not available - checked with the previous close alone.)"]
    assert P.tg.calls[0][2]["keyboard"] is not None                     # Re-read now: he can always force a FULL read


def test_tick_runs_the_0800_full_read_when_a_condition_fails_and_says_which(monkeypatch):
    P = fake_private()
    _tick_env(monkeypatch, P, 141.0)
    did, _, queue, day = _tick_at_0800({})
    assert did == "pre-open FULL queued" and [q["mode"] for q in queue] == ["FULL"] and day["skipped"] == 0
    assert [c[1][2] for c in P.tg.calls if c[0] == "send_note"] == [
        "FULL read runs - previous close 141 is beyond the plan level 140. (GIFT not available - checked with the previous close alone.)"]


def test_the_week_report_goes_once_after_the_weeks_last_session(monkeypatch):
    P = fake_private()
    _tick_env(monkeypatch, P, 128.0)

    async def go():
        async with _session_factory() as s:
            await S.count_read(s, ist(8, 0, day=7).date(), "FULL", 1.5, 240.0)
            await S.put(s, "watch", {"gift_day": ist(0, 0, day=11).isoformat()[:10]})
            await s.commit()
        thu = await L.tick(_session_factory, ist(15, 50, day=10))      # Thursday: not the week's last session
        async with _session_factory() as s:
            await S.put(s, "watch", {"gift_day": "2030-01-11"})
            await s.commit()
        fri = await L.tick(_session_factory, ist(15, 50, day=11))
        fri2 = await L.tick(_session_factory, ist(15, 55, day=11))
        return thu, fri, fri2
    thu, fri, fri2 = _run(go())
    assert (fri, fri2) == ("week report", "idle") and thu != "week report"
    notes = [c[1][2] for c in P.tg.calls if c[0] == "send_note"]
    assert notes[-1].startswith("Vision week 2030-W02: FULL 1 run / 0 skipped")


def test_a_failing_skip_check_never_costs_the_full_read(monkeypatch):
    P = fake_private()
    _tick_env(monkeypatch, P, 128.0)

    async def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(L, "_full_decision", boom)
    did, _, queue, _ = _tick_at_0800({})
    assert did == "pre-open FULL queued" and [q["mode"] for q in queue] == ["FULL"]
    assert [c[1][2] for c in P.tg.calls if c[0] == "send_note"] == ["FULL read runs - the skip check could not run."]


# ------------------------------------------------------------------ owner 9 Dec: nothing stops; a missing piece is told
def test_gift_missing_is_said_in_the_0800_line(monkeypatch):
    P = fake_private()
    _tick_env(monkeypatch, P, 128.0)                                   # gift_price gives nothing
    _tick_at_0800({})
    assert [c[1][2] for c in P.tg.calls if c[0] == "send_note"] == [
        "FULL skipped - price inside the plan (age 2/3). Watching triggers. "
        "(GIFT not available - checked with the previous close alone.)"]


def test_no_broker_session_is_told_once_a_day_and_the_watcher_goes_on(monkeypatch):
    P = fake_private()
    _tick_env(monkeypatch, P, 128.0)

    async def none(s, tid, now):
        return None
    monkeypatch.setattr(L, "owner_adapter", none)

    async def go():
        async with _session_factory() as s:
            await S.put(s, "plan", _plan())
            await s.commit()
        return [await L.tick(_session_factory, ist(h, m, day=9)) for h, m in ((9, 20), (9, 21), (11, 0))]
    assert _run(go()) == ["no broker session"] * 3
    notes = [c[1][2] for c in P.tg.calls if c[0] == "send_note"]
    assert len(notes) == 1 and notes[0].startswith("Vision watcher: no broker session")


def test_a_crashed_read_is_told_and_the_queue_goes_on(monkeypatch):
    P = fake_private()
    _tick_env(monkeypatch, P, 128.0)
    ran = []

    async def job(sf, key, j, now=None):
        ran.append(j["mode"])
        if j["mode"] == "CHECK":
            raise RuntimeError("x")
        return "done"
    monkeypatch.setattr(L, "run_job", job)

    async def go():
        async with _session_factory() as s:
            await S.enqueue(s, "CHECK", trigger="t", event="a", plan_id="p1", now=ist(9, 30, day=9))
            await S.enqueue(s, "FULL", trigger="t", event=None, plan_id="p1", now=ist(9, 31, day=9))
            await s.commit()
        return await L.drain(_session_factory)
    assert _run(go()) == 2 and ran == ["CHECK", "FULL"]
    notes = [c[1][2] for c in P.tg.calls if c[0] == "send_note"]
    assert notes == ["Vision CHECK read stopped (RuntimeError) - the current plan and the watcher go on. Tap Re-read now "
                     "for a new read."]


# ------------------------------------------------------------------ AMW-SCN S2: the pre-open GIFT review
def test_gift_available_without_an_implied_open_never_skips():
    d = _decide(implied_open=None, gift_available=True)
    assert d["failed"] == "GIFT implied open not known (no snapshot)"
    assert SK.skip_line(d) == "FULL read runs - GIFT implied open not known (no snapshot)."
    assert _decide(implied_open=None, gift_available=False)["skip"] is True          # no GIFT at all: the close alone
    assert _decide(prev_close=141.0, implied_open=None, gift_available=True)["failed"].startswith("previous close 141")


def test_a_gift_move_bigger_than_the_pre_open_gap_never_skips():
    # provisional (setting 0): the previous close 128 to the nearest plan level 140 = 12 points
    assert _decide(gift_available=True, gift_change=-12.0)["skip"] is True
    d = _decide(gift_available=True, gift_change=-12.5)
    assert d["failed"] == ("GIFT move -12.5 points is larger than the pre-open gap 12 (the previous close to the nearest "
                           "plan level)")
    assert _decide(gift_available=True, gift_change=13.0)["skip"] is False
    # the owner's setting replaces the provisional distance
    assert _decide(gift_available=True, gift_change=-40.0, gap_points=50)["skip"] is True
    assert _decide(gift_available=True, gift_change=-60.0, gap_points=50)["failed"] == (
        "GIFT move -60 points is larger than the pre-open gap 50")
    # the move not known: not checked (the caller says so on Telegram)
    assert _decide(gift_available=True, gift_change=None)["skip"] is True
    # a plan with no level at all: the provisional gap is not known -> the FULL read runs
    bare = _plan(levels={})
    assert _decide(bare, gift_available=True, gift_change=1.0)["failed"] == (
        "GIFT move 1 points: the pre-open gap is not known (no plan level)")


def test_the_new_rules_sit_after_condition_2_and_before_3():
    assert _decide(_plan(fired=["c"]), gift_available=True, gift_change=-99.0)["failed"].startswith("GIFT move")
    assert _decide(prev_close=141.0, gift_available=True, gift_change=-99.0)["failed"].startswith("previous close")


def test_preopen_gap_setting_parse():
    assert S.parse_live({}).preopen_gap_points == 0
    assert S.parse_live({"vision": {"preopen_gap_points": 80}}).preopen_gap_points == 80
    assert S.parse_live({"vision": {"preopen_gap_points": "120"}}).preopen_gap_points == 120
    for bad in (-1, 5001, 12.5, True, "x", None):
        assert S.parse_live({"vision": {"preopen_gap_points": bad}}).preopen_gap_points == 0


def test_preopen_gap_setting_validation():
    import pytest

    from app.amw_bot import vision_engine as VE
    assert VE.validate({"preopen_gap_points": 0}) == {"preopen_gap_points": 0}
    assert VE.validate({"preopen_gap_points": "5000"}) == {"preopen_gap_points": 5000}
    for bad in (-1, 5001, 2.5, True, "x"):
        with pytest.raises(VE.CardError) as e:
            VE.validate({"preopen_gap_points": bad})
        assert e.value.field == "preopen_gap_points"
    assert VE.shown(S.parse_live({"vision": {"preopen_gap_points": 70}}))["preopen_gap_points"] == 70


def test_inputs_text_names_every_value_or_says_it_is_missing():
    assert SK.inputs_text(128.0, 26100.5, 131.0, -42.0, 0) == (
        "prev close 128, GIFT 26,100.5, implied open 131, GIFT change -42, pre-open gap 0 (nearest plan level)")
    assert SK.inputs_text(128.0, 26100.5, None, None, 80) == (
        "prev close 128, GIFT 26,100.5, implied open no snapshot, GIFT change not known, pre-open gap 80")
    assert SK.inputs_text(None, None, None, None, 0).startswith("prev close not known, GIFT not available, implied open not available")


def _gift_env(monkeypatch, price, broker_prev, snap):
    async def gift(s, user):
        return price, "t", broker_prev

    async def before(s, day):
        return snap
    monkeypatch.setattr("app.amw_vision.supply.gift_price", gift)
    monkeypatch.setattr(S, "gift_before", before)


def test_tick_gift_quote_without_a_snapshot_runs_the_full_read(monkeypatch, caplog):
    import logging
    P = fake_private()
    _tick_env(monkeypatch, P, 128.0)
    _gift_env(monkeypatch, 26000.0, 26050.0, None)                      # a quote, no snapshot at the previous close
    with caplog.at_level(logging.INFO, logger="app.amw_vision.live"):
        did, _, queue, _ = _tick_at_0800({})
    assert did == "pre-open FULL queued" and [q["mode"] for q in queue] == ["FULL"]
    assert [c[1][2] for c in P.tg.calls if c[0] == "send_note"] == [
        "FULL read runs - GIFT implied open not known (no snapshot)."]
    logged = [r.getMessage() for r in caplog.records if "08:00 decision" in r.getMessage()]
    assert logged == ["vision live 08:00 decision: FULL read runs - GIFT implied open not known (no snapshot). "
                      "[prev close 128, GIFT 26,000, implied open no snapshot, GIFT change -50, pre-open gap 0 (nearest plan level)]"]


def test_tick_big_gift_move_runs_the_full_read(monkeypatch):
    P = fake_private()
    _tick_env(monkeypatch, P, 128.0)
    _gift_env(monkeypatch, 26000.0, 26050.0, {"price": 26001.0, "at": "x"})   # implied open 127, move -50 > 12
    did, _, queue, _ = _tick_at_0800({})
    assert did == "pre-open FULL queued"
    assert [c[1][2] for c in P.tg.calls if c[0] == "send_note"] == [
        "FULL read runs - GIFT move -50 points is larger than the pre-open gap 12 (the previous close to the nearest plan level)."]


def test_tick_small_gift_move_skips(monkeypatch):
    P = fake_private()
    _tick_env(monkeypatch, P, 128.0)
    _gift_env(monkeypatch, 26000.0, 25995.0, {"price": 26001.0, "at": "x"})   # move +5 <= 12, implied open 127
    assert _tick_at_0800({})[0] == "pre-open FULL skipped"
    assert [c[1][2] for c in P.tg.calls if c[0] == "send_note"] == [
        "FULL skipped - price inside the plan (age 2/3). Watching triggers."]


def test_tick_gift_previous_close_missing_is_said(monkeypatch):
    P = fake_private()
    _tick_env(monkeypatch, P, 128.0)
    _gift_env(monkeypatch, 26000.0, None, {"price": 26001.0, "at": "x"})
    assert _tick_at_0800({})[0] == "pre-open FULL skipped"
    assert [c[1][2] for c in P.tg.calls if c[0] == "send_note"] == [
        "FULL skipped - price inside the plan (age 2/3). Watching triggers. "
        "(GIFT previous close not known - the GIFT move was not checked.)"]
