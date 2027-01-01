"""VISION LIVE owner addenda 2-3 (prompt v2.1): break events found by code (no AI) - a closed 15m bar beyond a drawn zone's
distal line, a drawn wave line, the plan invalidation / deciding level, or an opening gap beyond any of them - start an
automatic FULL read with the event as input ("BREAK: ... - re-reading" first), at the owner's break effort, within his daily
break cap (then the [Re-read now] note); one read per broken item, never two at once (the newest waits). Made-up numbers;
the private package and Telegram are fakes."""
from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace as NS

from app.amw_vision import live as L
from app.amw_vision import live_store as S
from app.amw_vision import watcher as W
from tests.test_amw_vision_live import LEVELS, _clean, _owner, _run, _runner, bars, fake_private, ist  # noqa: F401
from tests.test_auth_api import _session_factory

ZONES = {**LEVELS, "zones": [{"tf": "15m", "kind": "demand", "proximal": 115.0, "distal": 112.0},
                             {"tf": "1h", "kind": "supply", "proximal": 128.0, "distal": 131.0}], "lines": []}


def line(value_last, slope, tf_minutes=15, tf="15m", last_t=None):
    return {"tf": tf, "tf_minutes": tf_minutes, "kind": "2-4 base", "text": "close below = wave 4 longer",
            "value_last": value_last, "slope": slope, "last_t": (last_t or ist(15, 15, day=7)).isoformat()}


def plan(levels, ref=125.0, fired=()):
    return {"id": "p1", "levels": levels, "ref_close": ref, "created_at": ist(15, 40, day=7).isoformat(),
            "fired": list(fired)}


# ------------------------------------------------------------------ the watcher (pure)
def test_settings_defaults_and_owner_values():
    d = S.parse_live({})
    assert (d.break_cap, d.effort_break, d.relevance_multiplier, d.relevance_pct) == (3, "medium", 1.0, 2.0)
    o = S.parse_live({"vision": {"break_cap": 5, "effort_break": "LOW", "relevance_multiplier": "1.5", "relevance_pct": 2.5}})
    assert (o.break_cap, o.effort_break, o.relevance_multiplier, o.relevance_pct) == (5, "low", 1.5, 2.5)
    bad = S.parse_live({"vision": {"break_cap": -1, "effort_break": "huge", "relevance_multiplier": 0, "relevance_pct": "x"}})
    assert (bad.break_cap, bad.effort_break, bad.relevance_multiplier, bad.relevance_pct) == (3, "medium", 1.0, 2.0)
    assert S.break_capped(d, {"BREAK": 3}) and not S.break_capped(d, {"BREAK": 2})
    assert not S.break_capped(S.parse_live({"vision": {"caps_on": False}}), {"BREAK": 9})


def test_a_closed_15m_bar_beyond_a_zone_distal_is_a_z_event_once():
    b = bars((9, 15), [120.0] * 15 + [111.0] * 15, day=8, spread=0.5)        # 2nd 15m bar closes 111 < distal 112
    ev = W.events(plan(ZONES), bars_1m=b, ltp=111.0, now=ist(9, 46, day=8))
    assert [(e["event"], e["item"], e["level"], e["close"]) for e in ev] == [("z", "zone:demand:112", 112.0, 111.0)]
    assert ev[0]["what"] == "demand zone distal 112 (15m)"
    assert W.events(plan(ZONES, fired=["zone:demand:112"]), bars_1m=b, ltp=111.0, now=ist(9, 46, day=8)) == []
    assert W.events(plan(ZONES), bars_1m=b[:20], ltp=111.0, now=ist(9, 36, day=8)) == []   # the bar is not closed yet


def test_a_close_inside_the_zone_is_not_a_break():
    b = bars((9, 15), [120.0] * 15 + [113.0] * 15, day=8, spread=0.5)        # into the zone, above its distal line
    assert W.events(plan(ZONES), bars_1m=b, ltp=113.0, now=ist(9, 46, day=8)) == []


def test_a_rising_line_moves_one_slope_per_bar_of_its_own_timeframe():
    lv = {**LEVELS, "zones": [], "lines": [line(118.0, 0.5)]}               # below the read's close 125: broken by a close below
    b = bars((9, 15), [120.0] * 30, day=8, spread=0.5)
    # bar 1 (9:15) -> 118.5, bar 2 (9:30) -> 119.0: closes 120 stay above; then a close at 119.2 under 119.5 (bar 3)
    assert W.line_at(lv["lines"][0], b, ist(9, 29, day=8)) == 118.5
    b3 = b + bars((9, 45), [119.2] * 15, day=8, spread=0.1)
    ev = W.events(plan(lv), bars_1m=b3, ltp=119.2, now=ist(10, 1, day=8))
    assert [(e["event"], e["level"], e["close"]) for e in ev] == [("l", 119.5, 119.2)]
    assert ev[0]["what"] == "2-4 base line 119.5 (15m)"
    hour = {**line(118.0, 2.0, tf_minutes=60, tf="1h")}
    assert W.line_at(hour, b3, ist(10, 0, day=8)) == 118.0 + 2.0 * 1          # 9:15-10:14 is one 1h bar
    assert W.line_at(hour, b3, ist(10, 15, day=8)) is not None and W.line_at(hour, b + bars((10, 15), [1.0], day=8),
                                                                              ist(10, 15, day=8)) == 122.0


def test_an_opening_gap_beyond_a_zone_is_judged_by_the_first_bars_close():
    # owner (confirmed breaks): no gap event for a drawn zone; the first 15m bar's close beyond it is a suspected z
    lv = {**ZONES, "levels": []}
    b = bars((9, 15), [110.0] * 15, day=8)                                    # opens 110 from a 125 close: over 112
    first = W.events(plan(lv), bars_1m=b, ltp=110.0, now=ist(9, 16, day=8), prev_close=125.0, first_tick=True)
    assert [e["event"] for e in first] == ["a"]                               # the plan area 100-110; no gap event
    ev = W.events(plan(lv, fired=["a"]), bars_1m=b, ltp=110.0, now=ist(9, 31, day=8), prev_close=125.0)
    assert [(e["event"], e["item"], e["minutes"]) for e in ev] == [("z", "zone:demand:112", 15)]


def test_the_break_line_text():
    assert L.break_line({"what": "demand zone distal 25,802 (15m)", "close": 25780.0}) == \
        "BREAK: demand zone distal 25,802 (15m) at 25,780."


# ------------------------------------------------------------------ the tick: queue, cap, pending
class Adapter:
    def __init__(self, closes):
        self.closes = closes

    async def get_intraday_candles(self, *a):
        return [NS(timestamp=b["t"], open=b["open"], high=b["high"], low=b["low"], close=b["close"])
                for b in bars((9, 15), self.closes, day=8, spread=0.5)]

    async def get_ltp_for_symbol(self, *a):
        return self.closes[-1]


def _market(monkeypatch, closes, stored=None):
    P = fake_private()
    _owner(monkeypatch, P)

    async def hol(s, ex="NSE", year=None):
        return set()

    async def adapter(s, tid, now):
        return Adapter(closes)

    async def st(s, tid):
        return stored or {}
    monkeypatch.setattr("app.market_data.calendar.family_holidays", hol)
    monkeypatch.setattr(L, "owner_adapter", adapter)
    monkeypatch.setattr("app.amw_a1.chart.stored_settings", st)
    return P


def _zone_ticks(monkeypatch, closes, at, stored=None):
    P = _market(monkeypatch, closes, stored)

    async def go():
        async with _session_factory() as s:
            await S.save_plan(s, obj={}, mode="FULL", levels=ZONES, ref_close=125.0, now=ist(15, 40, day=7))
            await s.commit()
        did = [await L.tick(_session_factory, ist(h, m, day=8)) for h, m in at]
        async with _session_factory() as s:
            return did, await S.current_plan(s), [v for _, v in await S.rows(s, "q:")]
    return P, *_run(go())


def test_a_zone_break_is_suspected_then_confirmed_and_re_read(monkeypatch):
    # owner (confirmed breaks): bar 1 beyond -> "BREAK?" and no read; the next closed 15m bar beyond -> a LOCAL read (addendum 7)
    P, did, cur, queue = _zone_ticks(monkeypatch, [120.0] * 15 + [111.0] * 30, [(9, 46), (9, 47), (10, 1), (10, 2)])
    assert did == ["z", "watching", "confirmed", "watching"]
    assert cur["status"] == S.NOT_REVIEWED and "zone:demand:112" in cur["fired"] and cur["pending"] == {}
    assert [(q["mode"], q["break"]["what"]) for q in queue] == [("LOCAL", "demand zone distal 112 (15m)")]
    texts = [c[1][2] for c in P.tg.calls]
    assert texts == ["BREAK? demand zone distal 112 (15m) 111 - waiting for confirmation",
                     "BREAK confirmed: demand zone distal 112 (15m) - re-reading"]


def test_a_close_back_inside_is_a_false_break_and_a_check_read(monkeypatch):
    P, did, cur, queue = _zone_ticks(monkeypatch, [120.0] * 15 + [111.0] * 15 + [113.0] * 15, [(9, 46), (10, 1), (10, 2)])
    assert did == ["z", "false break", "watching"]
    assert "zone:demand:112" not in cur["fired"] and cur["pending"] == {} and "zone:demand:112" in cur["judged"]
    assert [(q["mode"], q["event"]) for q in queue] == [("CHECK", "false_break")]
    assert [c[1][2] for c in P.tg.calls][-1] == "False break: demand zone distal 112 (15m) - checking trigger"


def test_confirm_bars_setting_and_the_break_cap(monkeypatch):
    stored = {"vision": {"break_confirm_bars": 2, "break_cap": 0}}
    P, did, cur, queue = _zone_ticks(monkeypatch, [120.0] * 15 + [111.0] * 45, [(9, 46), (10, 1), (10, 16)], stored)
    assert did == ["z", "watching", "confirmed"]                   # two bars after the suspected one
    assert queue == []                                              # cap 0: no automatic read
    last = P.tg.calls[-1]
    assert last[1][2].startswith("BREAK confirmed: demand zone distal 112 (15m). Daily cap reached: break reads 0/0")
    assert [b["text"] for b in last[2]["keyboard"]["inline_keyboard"][0]] == [L.BUTTONS["vision"]]


def test_a_break_read_runs_at_the_break_effort_counts_as_break_and_reports_latency(monkeypatch):
    reads = []
    P = fake_private(read_result={"ok": True, "json": {"q": {"plans": []}}, "calls": 1, "cost_usd": 0.8, "seconds": 150.0,
                                  "charts": [], "watch": {"zones": [{"tf": "15m", "kind": "supply", "distal": 131.0}],
                                                          "lines": []}}, reads=reads)

    def read(inst, candles, as_of, *, client=None, settings=None, data=None, mode="FULL", history=None, typical_move=None,
             break_event=None, effort=None, **kw):
        reads.append({"mode": mode, "break_event": break_event, "effort": effort})
        return {"ok": True, "json": {"q": {"plans": []}}, "calls": 1, "cost_usd": 0.8, "seconds": 150.0, "charts": [],
                "watch": {"zones": [{"tf": "15m", "kind": "supply", "distal": 131.0}], "lines": []}}
    P.run.read = read
    _runner(monkeypatch, P)

    async def go():
        now = datetime.now(UTC)
        ev = {"event": "z", "item": "zone:demand:112", "what": "demand zone distal 112 (15m)", "close": 111.0,
              "text": "z: closed 15m bar 111 beyond the demand zone distal 112 (15m)"}
        async with _session_factory() as s:
            await S.count_read(s, W.ist(now).date(), "FULL", 1.0)              # the day's FULL is used: a break read still runs
            await S.enqueue(s, "FULL", trigger=ev["text"], event="z", plan_id=None, now=now, brk=ev)
            await s.commit()
        await L.drain(_session_factory)
        async with _session_factory() as s:
            return await S.current_plan(s), await S.day(s, W.ist(now).date())
    cur, day = _run(go())
    (r,) = reads
    assert r["mode"] == "FULL" and r["effort"] == "medium" and r["break_event"]["item"] == "zone:demand:112"
    assert day["used"]["BREAK"] == 1 and day["used"]["FULL"] == 1
    assert cur["levels"]["zones"] == [{"tf": "15m", "kind": "supply", "distal": 131.0}] and cur["levels"]["areas"] == LEVELS["areas"]
    (name, _, kw) = P.tg.calls[0]
    assert name == "send_read" and kw["cost_line"].endswith(" · BREAK 1/3 · read 2.5 min")


def test_relevance_settings_reach_the_model_settings(monkeypatch):
    from app.amw_vision import supply as D
    got = {}

    async def saved(user, s):
        return {}

    async def stored(s, tid):
        return {"vision": {"relevance_pct": 2.0}}

    async def track(s, inst):
        return []
    monkeypatch.setattr("app.me.trade_settings.saved_values", saved)
    monkeypatch.setattr("app.amw_a1.chart.stored_settings", stored)
    monkeypatch.setattr(D, "track_items", track)

    async def go():
        vs = D.parse_vision({})
        data, _ = await L.build_data(None, NS(tenant_id=1), None, vs, {D.TRADING_TF: [{"close": 100.0}]}, "FULL", None,
                                     ist(11, 0))   # in the session: never the pre-open GIFT read (a clock-free test)
        got.update(data["settings"])
    _run(go())
    assert (got["relevance_multiplier"], got["relevance_pct"]) == (1.0, 2.0)


def test_only_the_newest_break_read_waits():
    async def go():
        async with _session_factory() as s:
            now = ist(10, 0, day=8)
            k1 = await S.enqueue(s, "FULL", trigger="BREAK confirmed: A", event="z", plan_id="p1", now=now, brk={"what": "A"})
            k2 = await S.enqueue(s, "FULL", trigger="BREAK confirmed: B", event="z", plan_id="p1", now=now, brk={"what": "B"})
            rows = [v for _, v in await S.rows(s, "q:")]
            await s.commit()
            return k1, k2, rows
    k1, k2, rows = _run(go())
    assert k1 == k2 and [(r["trigger"], r["break"]["what"]) for r in rows] == [("BREAK confirmed: B", "B")]


def test_amw_scn_a_scenario_break_read_starts_from_the_stored_plan(monkeypatch):
    reads = []
    P = fake_private(read_result={"ok": True, "json": {"q": {"plans": []}}, "calls": 1, "cost_usd": 0.0, "seconds": 1.0,
                                  "charts": []}, reads=reads)

    def read(inst, candles, as_of, *, mode="FULL", break_event=None, plan=None, **kw):
        reads.append({"mode": mode, "break_event": break_event, "plan": plan})
        return {"ok": True, "json": {"q": {"plans": []}}, "calls": 1, "cost_usd": 0.0, "seconds": 1.0, "charts": []}
    P.run.read = read
    _runner(monkeypatch, P)

    async def go():
        now = datetime.now(UTC)
        async with _session_factory() as s:
            await S.save_plan(s, obj={"q": {"plans": [{"scenario": "A"}]}}, mode="FULL", levels=ZONES, ref_close=125.0,
                              now=now)
            await s.commit()
            held = await S.current_plan(s)
            for brk in ({"event": "s", "text": "Scenario A broken", "scenario": {"broken": "A", "active": "B"}},
                        {"event": "z", "text": "z: a zone break"}):
                await S.enqueue(s, "FULL", trigger=brk["text"], event=brk["event"], plan_id=None, now=now, brk=brk)
                await s.commit()
                await L.drain(_session_factory)
            return held
    held = _run(go())
    assert [r["break_event"].get("scenario", {}).get("broken") for r in reads] == ["A", None]
    assert reads[0]["plan"] == held["json"] and reads[1]["plan"] is None
