"""AMW-SCN S3 / S5: the scenario set of a plan (A primary, B same count deeper, C alternate count) watched by code, no AI.
The active scenario is BROKEN by a closed bar of its timeframe (default 15m) beyond its SL against its side, or by the
session open beyond it; the next scenario whose own activation is met becomes active at once - ONE Telegram card with
Approve and the BREAK read within the owner's break cap; no scenario left -> "No active plan - re-read running". The chart
layer carries the active / broken scenario ids. Made-up numbers; the private package and Telegram are fakes."""
from __future__ import annotations

from app.amw_vision import chart_layer as CL
from app.amw_vision import live as L
from app.amw_vision import live_store as S
from app.amw_vision import watcher as W
from tests.test_amw_vision_breaks import _market
from tests.test_amw_vision_live import _clean, _run, bars, ist  # noqa: F401
from tests.test_auth_api import _session_factory


def scn(sid, side, low, high, sl, t1, t2, when="now", price=None, tf="15m", none=None):
    act = {"when": when, "price": price, "tf": tf} if when else None
    return {"id": sid, "side": side, "low": low, "high": high, "sl": sl, "t1": t1, "t2": t2,
            "trigger": "5m close back inside the area" if not none else None, "activation": act,
            "members": f"Area {low}-{high} = 0.618 of 1 + 1.0 of 4 (+ zone)" if not none else None, "none": none}


A = scn("A", "buy", 118.0, 120.0, 116.0, 130.0, 135.0)
B = scn("B", "buy", 108.0, 110.0, 105.0, 120.0, 125.0, when="close_below", price=116.0)
C = scn("C", "sell", 112.0, 114.0, 117.0, 100.0, 95.0, when="close_below", price=105.0)
C_NONE = {"id": "C", "side": None, "low": None, "high": None, "sl": None, "t1": None, "t2": None, "trigger": None,
          "activation": None, "members": None, "none": "the alternate count has no area the method supports"}


def levels(*scs, active="A"):
    areas = [{"plan": i, "side": x["side"], "low": x["low"], "high": x["high"]} for i, x in enumerate(scs) if x["low"]]
    return {"areas": areas, "invalidation": 106.0, "deciding": None, "projections": [{"plan": 0, "price": 130.0}],
            "plan_inval": [], "levels": sorted({106.0, 130.0, *(a[k] for a in areas for k in ("low", "high"))}),
            "trigger": None, "scenarios": list(scs), "active": active}


def plan(lv, **kw):
    return {"id": "p1", "levels": lv, "ref_close": 125.0, "created_at": ist(15, 40, day=7).isoformat(), "fired": [],
            "status": S.NOT_REVIEWED, **kw}


DOWN = [121.0] * 15 + [115.0] * 15 + [104.0] * 15           # 9:15 bar 121, 9:30 bar 115 (< A's SL), 9:45 bar 104


# ------------------------------------------------------------------ the watcher (pure)
def test_a_close_beyond_the_sl_switches_a_to_b_then_b_to_c():
    sw = W.scenario_switches(plan(levels(A, B, C)), bars_1m=bars((9, 15), DOWN, day=8, spread=0.5), now=ist(10, 1, day=8))
    assert [(x["broken"], x["active"], x["price"]) for x in sw] == [("A", "B", 115.0), ("B", "C", 104.0)]
    assert sw[0]["why"] == "closed 15m bar 115 beyond the SL 116" and sw[0]["at"] == ist(9, 45, day=8).isoformat()
    assert sw[1]["why"] == "closed 15m bar 104 beyond the SL 105"


def test_no_remaining_scenario_leaves_no_active_plan():
    lv = levels(A, B, C_NONE)
    sw = W.scenario_switches(plan(lv), bars_1m=bars((9, 15), DOWN, day=8, spread=0.5), now=ist(10, 1, day=8))
    assert [(x["broken"], x["active"]) for x in sw] == [("A", "B"), ("B", None)]
    state = {"active": None, "scenarios_broken": [{"id": "A"}, {"id": "B"}]}
    assert W.scenarios_left(lv, state) == []


def test_no_look_ahead_an_open_bar_and_bars_before_the_plan_do_not_count():
    b = bars((9, 15), DOWN, day=8, spread=0.5)
    assert W.scenario_switches(plan(levels(A, B, C)), bars_1m=b[:29], now=ist(9, 44, day=8)) == []   # 9:30 bar still open
    late = plan(levels(A, B, C), created_at=ist(9, 50, day=8).isoformat())           # made after both bars closed
    assert W.scenario_switches(late, bars_1m=b[:30], now=ist(9, 50, day=8)) == []
    done = plan(levels(A, B, C), active="B", scenarios_broken=[{"id": "A"}], scenario_at=ist(9, 45, day=8).isoformat())
    assert [(x["broken"], x["active"]) for x in W.scenario_switches(done, bars_1m=b, now=ist(10, 1, day=8))] == [("B", "C")]


def test_the_gap_open_beyond_the_sl_breaks_a_and_the_first_close_activates_b():
    b = bars((9, 15), [110.0] * 15, day=8, spread=0.5)                              # opens 110, under A's SL 116
    at_open = W.scenario_switches(plan(levels(A, B, C)), bars_1m=b[:1], now=ist(9, 16, day=8), session_open=110.0)
    assert [(x["broken"], x["active"], x["why"]) for x in at_open] == [("A", None, "the open 110 beyond the SL 116")]
    after = plan(levels(A, B, C), active=None, scenarios_broken=[{"id": "A"}], scenario_at=at_open[0]["at"])
    sw = W.scenario_switches(after, bars_1m=b, now=ist(9, 31, day=8), session_open=110.0)
    assert [(x["broken"], x["active"]) for x in sw] == [(None, "B")] and "met scenario B's activation" in sw[0]["why"]
    gap_b = scn("B", "buy", 108.0, 110.0, 105.0, 120.0, 125.0, when="open_below", price=116.0)
    sw = W.scenario_switches(plan(levels(A, gap_b, C)), bars_1m=b[:1], now=ist(9, 16, day=8), session_open=110.0)
    assert [(x["broken"], x["active"]) for x in sw] == [("A", "B")]                  # open_* is met by the open itself


def test_now_never_activates_a_later_scenario_and_no_set_is_no_switch():
    b_now = scn("B", "buy", 108.0, 110.0, 105.0, 120.0, 125.0)                        # "now": never auto-activated later
    sw = W.scenario_switches(plan(levels(A, b_now)), bars_1m=bars((9, 15), DOWN, day=8, spread=0.5), now=ist(10, 1, day=8))
    assert [(x["broken"], x["active"]) for x in sw] == [("A", None)]
    assert W.scenario_switch({"areas": []}, plan({}), {"close": 1.0}, "15m") is None
    assert W.scenario_switches(plan({"areas": []}), bars_1m=bars((9, 15), DOWN, day=8), now=ist(10, 1, day=8)) == []
    sell = scn("S", "", 130.0, 132.0, 134.0, 120.0, 115.0)                           # no side: SL above the area = sell
    assert W.scenario_side(sell) == "sell" and W.scenario_side(A) == "buy"


# ------------------------------------------------------------------ the tick: plan row, card, break read
def _ticks(monkeypatch, lv, at, closes=DOWN, stored=None, approved=False, switch_html=None, used_breaks=0):
    P = _market(monkeypatch, closes, stored)
    if switch_html is not None:
        P.tg.switch_html = switch_html

    async def go():
        async with _session_factory() as s:
            p = await S.save_plan(s, obj={}, mode="FULL", levels=lv, ref_close=125.0, now=ist(15, 40, day=7))
            if approved:
                await S.approve(s, p["id"], ist(15, 45, day=7))
            for _ in range(used_breaks):
                await S.count_read(s, ist(9, 0, day=8).date(), S.BREAK, 0.0)
            await s.commit()
        did = [await L.tick(_session_factory, ist(h, m, day=8)) for h, m in at]
        async with _session_factory() as s:
            return did, await S.current_plan(s), [v for _, v in await S.rows(s, "q:")]
    return P, *_run(go())


def _notes(P):
    return [(c[1][2], [b["text"] for b in (c[2].get("keyboard") or {"inline_keyboard": [[]]})["inline_keyboard"][0]])
            for c in P.tg.calls if c[0] == "send_note"]


def test_save_plan_starts_with_the_reads_active_scenario():
    async def go():
        async with _session_factory() as s:
            a = await S.save_plan(s, obj={}, mode="FULL", levels=levels(A, B, C, active="A"), ref_close=1.0, now=ist(9, 0))
            b = await S.save_plan(s, obj={}, mode="FULL", levels={"areas": []}, ref_close=1.0, now=ist(9, 0))
            return a, b
    a, b = _run(go())
    assert a["active"] == "A" and a["scenarios_broken"] == [] and "active" not in b


def test_a_break_switches_at_once_with_one_card_and_a_break_read(monkeypatch):
    P, did, cur, queue = _ticks(monkeypatch, levels(A, B, C), [(9, 46)], approved=True)
    assert did == ["scenario A>B,a"]                       # the fall through A's area is still an "a" event (CHECK)
    queue = [q for q in queue if q["mode"] == "FULL"]
    assert cur["active"] == "B" and cur["status"] == S.APPROVED                   # same side: the approval stays
    assert [(x["id"], x["price"]) for x in cur["scenarios_broken"]] == [("A", 115.0)]
    assert [(q["mode"], q["event"], q["break"]["scenario"]["broken"], q["break"]["scenario"]["active"]) for q in queue] == \
        [("FULL", "s", "A", "B")]
    notes = _notes(P)
    assert len(notes) == 1
    text, keys = notes[0]
    assert "Scenario A broken at 115 (closed 15m bar 115 beyond the SL 116) -> scenario B active: Area 108-110, " \
           "trigger 5m close back inside the area, SL 105, T1 120, T2 125" in text
    assert "Members: Area 108.0-110.0 = 0.618 of 1 + 1.0 of 4 (+ zone)" in text
    assert "Break read queued - it confirms or replaces scenario B." in text
    assert keys == [L.BUTTONS["correct"], L.BUTTONS["vision"]]                    # approved: no Approve (owner 10 Dec)


def test_b_to_c_changes_the_side_so_approval_is_asked_again(monkeypatch):
    P, did, cur, queue = _ticks(monkeypatch, levels(A, B, C), [(9, 46), (10, 1)], approved=True)
    assert did == ["scenario A>B,a", "scenario B>C"]
    queue = [q for q in queue if q["mode"] == "FULL"]
    assert cur["active"] == "C" and cur["status"] == S.NOT_REVIEWED and not cur["approved"]
    assert [x["id"] for x in cur["scenarios_broken"]] == ["A", "B"]
    assert "b" not in cur["fired"]                          # the 104 close under the plan invalidation 106: the switch decides
    assert len(queue) == 1 and queue[0]["break"]["scenario"]["broken"] == "B"    # the newest break read waits
    text, keys = _notes(P)[-1]
    assert "-> scenario C active: Area 112-114" in text and keys[0] == L.BUTTONS["approve"]


def test_no_scenario_left_no_active_plan_re_read_running(monkeypatch):
    P, did, cur, queue = _ticks(monkeypatch, levels(A, B, C_NONE), [(10, 1), (10, 2)])
    assert did == ["scenario A>B,scenario B>none", "no plan to watch"]
    assert cur["status"] == S.BROKEN and cur["active"] is None and cur["broken"]["kind"] == "scenario"
    assert [q["mode"] for q in queue] == ["FULL"]
    text, keys = _notes(P)[0]
    assert text.endswith("Scenario B broken at 104 (closed 15m bar 104 beyond the SL 105) -> No active plan - re-read running")
    assert keys == [L.BUTTONS["vision"]]


def test_break_cap_used_the_card_says_so_and_names_the_setting(monkeypatch):
    P, did, cur, queue = _ticks(monkeypatch, levels(A, B, C_NONE), [(10, 1)], used_breaks=3)
    assert queue == [] and cur["status"] == S.BROKEN
    text, _ = _notes(P)[0]
    assert "-> No active plan\n" in text and "re-read running" not in text
    assert text.endswith("Break reads for today are used up (setting: Break reads per day).")


def test_the_private_card_is_used_where_the_package_has_one(monkeypatch):
    seen = []

    def switch_html(old, new, price, why, lv):
        seen.append((old, new, price, why, [x["id"] for x in lv["scenarios"]]))
        return f"<b>Scenario {old} broken</b> &rarr; scenario {new} live"
    P, did, cur, queue = _ticks(monkeypatch, levels(A, B, C), [(9, 46)], switch_html=switch_html)
    assert seen == [("A", "B", 115.0, "closed 15m bar 115 beyond the SL 116", ["A", "B", "C"])]
    text, keys = _notes(P)[0]
    assert "Scenario A broken \u2192 scenario B live" in text and "<b>" not in text
    assert text.endswith("Break read queued - it confirms or replaces scenario B.") and keys[0] == L.BUTTONS["approve"]


def test_a_plan_without_scenarios_keeps_the_old_break(monkeypatch):
    lv = {k: v for k, v in levels(A, B, C).items() if k not in ("scenarios", "active")}
    P, did, cur, queue = _ticks(monkeypatch, lv, [(10, 1)])
    assert did == ["b"] and cur["status"] == S.BROKEN and "active" not in cur
    assert [q["break"]["kind"] for q in queue] == ["invalidation"]


# ------------------------------------------------------------------ the chart layer (S5)
def test_the_layer_carries_active_broken_live_and_each_areas_scenario():
    p = plan(levels(A, B, C), active="B", scenarios_broken=[{"id": "A", "at": "x", "price": 115.0, "why": "w"}])
    out = CL.answer(p)
    assert out["active"] == "B" and out["broken"] == ["A"]
    assert out["live"] == {"id": "B", "side": "buyer", "low": 108.0, "high": 110.0, "sl": 105.0, "t1": 120.0, "t2": 125.0}
    assert [a["scenario"] for a in out["areas"]] == ["A", "B", "C"]
    gone = CL.answer(plan(levels(A, B, C_NONE), active=None, scenarios_broken=[{"id": "A"}, {"id": "B"}]))
    assert gone["active"] is None and gone["live"] is None and gone["broken"] == ["A", "B"]
    fresh = CL.answer(plan(levels(A, B, C)))                                       # the read's own active until a switch
    assert fresh["active"] == "A" and fresh["broken"] == []
    old = CL.answer(plan({k: v for k, v in levels(A, B, C).items() if k not in ("scenarios", "active")}))
    assert not {"active", "broken", "live"} & set(old) and "scenario" not in old["areas"][0]


def test_drawn_zones_carry_the_scenario_of_their_range():
    draw = {"zones": [{"kind": "demand", "proximal": 120.0, "distal": 118.0}, {"kind": "demand", "proximal": 90.0,
                                                                               "distal": 88.0}]}
    got = CL.mark_zones(draw, plan(levels(A, B, C)))
    assert [z["scenario"] for z in got["zones"]] == ["A", None]
    plain = {"zones": [{"kind": "demand", "proximal": 120.0, "distal": 118.0}]}
    assert "scenario" not in CL.mark_zones(plain, plan({"areas": []}))["zones"][0]
