"""Owner 10 Dec ("Ho"): the read's own trigger (decision.trigger_level) is watched - a closed 5m bar beyond it starts a CHECK
read (once per trigger price); a CHECK read's trigger_level replaces the watched one. Made-up numbers; the private package and
Telegram are fakes."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS

from app.amw_vision import live as L
from app.amw_vision import live_store as S
from app.amw_vision import watcher as W
from tests.test_amw_vision_addendum7 import _pattern_bars
from tests.test_amw_vision_breaks import _market
from tests.test_amw_vision_live import _clean, _run, _runner, fake_private, ist  # noqa: F401
from tests.test_auth_api import _session_factory

BARS = _pattern_bars()                    # 5m closes 118, 116, 114, 113, 113.4 from 09:15 (day 8)


def test_the_first_closed_5m_bar_beyond_the_trigger_is_the_event():
    now = ist(9, 42, day=8)
    ev = W.trigger_event({"price": 113.2, "close": "below"}, BARS, now, ist(15, 40, day=7), set())
    assert ev["event"] == "t" and ev["item"] == "trig:113.2" and ev["close"] == 113.0
    assert ev["text"] == "t: closed 5m bar 113 below the trigger 113.2"
    assert W.trigger_event({"price": 117, "close": "above"}, BARS, now, None, set())["close"] == 118.0
    assert W.trigger_event({"price": 118.5, "close": "above"}, BARS, now, None, set()) is None          # never beyond
    assert W.trigger_event({"price": 113.2, "close": "below"}, BARS, now, None, {"trig:113.2"}) is None  # once per price
    late = {"price": 117, "close": "above", "set_at": ist(9, 20, day=8).isoformat()}                   # bars before it don't count
    assert W.trigger_event(late, BARS, now, None, set()) is None
    assert W.trigger_event({"price": 113.2, "close": "below"}, BARS, ist(9, 34, day=8), None, set()) is None  # bar not closed
    for bad in (None, {"price": 1}, {"price": "x", "close": "above"}, {"price": 1, "close": "up"}):
        assert W.trigger_event(bad, BARS, now, None, set()) is None


def _ticks(monkeypatch, levels, at):
    P = _market(monkeypatch, [113.4], None)

    class Adapter:
        async def get_intraday_candles(self, *a):
            return [NS(timestamp=b["t"], open=b["open"], high=b["high"], low=b["low"], close=b["close"]) for b in BARS]

        async def get_ltp_for_symbol(self, *a):
            return BARS[-1]["close"]

    async def adapter(s, tid, now):
        return Adapter()
    monkeypatch.setattr(L, "owner_adapter", adapter)

    async def go():
        async with _session_factory() as s:
            await S.save_plan(s, obj={}, mode="FULL", levels=levels, ref_close=125.0, now=ist(15, 40, day=7))
            await s.commit()
        did = [await L.tick(_session_factory, ist(h, m, day=8)) for h, m in at]
        async with _session_factory() as s:
            return did, await S.current_plan(s), [v for _, v in await S.rows(s, "q:")]
    return P, *_run(go())


def test_a_5m_close_beyond_the_trigger_starts_one_check_read(monkeypatch):
    levels = {"invalidation": 90.0, "areas": [], "zones": [], "lines": [], "trigger": {"price": 113.2, "close": "below"}}
    P, did, cur, queue = _ticks(monkeypatch, levels, [(9, 41), (9, 42)])
    assert [c[1][2] for c in P.tg.calls] == ["Trigger: closed 5m bar 113 below the trigger 113.2 - checking trigger"]
    (q,) = queue
    assert q["mode"] == "CHECK" and q["event"] == "t" and q["trigger"] == "t: closed 5m bar 113 below the trigger 113.2"
    assert "trig:113.2" in cur["fired"] and did[0] == "t" and did[1] == "watching"


def test_no_trigger_no_read(monkeypatch):
    levels = {"invalidation": 90.0, "areas": [], "zones": [], "lines": [], "trigger": None}
    P, did, cur, queue = _ticks(monkeypatch, levels, [(9, 41)])
    assert P.tg.calls == [] and queue == [] and did == ["watching"]


def test_a_check_read_replaces_the_watched_trigger(monkeypatch):
    P = fake_private()

    def read(inst, candles, as_of, *, mode="FULL", break_event=None, **kw):
        return {"ok": True, "json": {"decision": {"action": "WAIT", "trigger_level": {"price": 25777.3, "close": "above"}}},
                "calls": 1, "cost_usd": 0.3, "charts": []}
    P.run.read = read
    P.live.trigger_of = lambda j: dict(j["decision"]["trigger_level"])
    _runner(monkeypatch, P)

    async def go():
        now = datetime.now(UTC)
        async with _session_factory() as s:
            p = await S.save_plan(s, obj={}, mode="FULL", levels={"trigger": {"price": 1.0, "close": "below"}},
                                  ref_close=125.0, now=now - timedelta(minutes=30))
            await S.enqueue(s, "CHECK", trigger="Pattern: hammer ...", event="p", plan_id=p["id"], now=now)
            await s.commit()
        await L.drain(_session_factory)
        async with _session_factory() as s:
            return (await S.current_plan(s))["levels"]["trigger"]
    t = _run(go())
    assert {k: t[k] for k in ("price", "close")} == {"price": 25777.3, "close": "above"} and t["set_at"]


def test_trigger_met_reads_the_plan_trigger():
    plan = {"levels": {"trigger": {"price": 100.0, "close": "above"}}}
    assert L.trigger_met(plan, 100.5) and not L.trigger_met(plan, 100.0) and not L.trigger_met(plan, 99.0)
    assert L.trigger_met({"levels": {"trigger": {"price": 100.0, "close": "below"}}}, 99.5)
    assert L.trigger_met({"levels": {"trigger": None}}, 1.0) and L.trigger_met({}, 1.0)


def test_a_pattern_whose_close_does_not_meet_the_trigger_starts_no_read(monkeypatch):
    """Owner 10 Dec: the hammer closes 113.4, the read waits for a close below 113 - no AI read, no line."""
    from tests import test_amw_vision_addendum7 as A7
    monkeypatch.setattr(A7, "REZ", {**A7.REZ, "trigger": {"price": 113.0, "close": "below"}})
    P, did, cur, queue = A7._ticks(monkeypatch, [(9, 41), (9, 42)])
    assert [c[1][2] for c in P.tg.calls] == ["Price in REZ - watching 5m candles"]
    assert queue == [] and f"pat:{ist(9, 35, day=8).isoformat()}" in cur["fired"]


def test_a_check_on_a_plan_not_approved_still_offers_approve(monkeypatch):
    P = fake_private()
    P.run.read = lambda *a, **kw: {"ok": True, "json": {"decision": {"action": "WAIT"}}, "calls": 1, "cost_usd": 0.3,
                                   "charts": []}
    _runner(monkeypatch, P)

    async def go():
        now = datetime.now(UTC)
        async with _session_factory() as s:
            p = await S.save_plan(s, obj={}, mode="FULL", levels={}, ref_close=125.0, now=now - timedelta(minutes=30))
            await S.enqueue(s, "CHECK", trigger="a: price entered plan area", event="a", plan_id=p["id"], now=now)
            await s.commit()
        await L.drain(_session_factory)
    _run(go())
    kw = next(c[2] for c in P.tg.calls if c[0] == "send_check")
    assert [b["text"] for b in kw["keyboard"]["inline_keyboard"][0]] == [L.BUTTONS[k] for k in ("approve", "correct", "vision")]


def test_a_check_drawing_replaces_that_timeframe_on_the_terminal(monkeypatch):
    """Owner 10 Dec ("trend line update keli nahi"): the CHECK's 5m drawing replaces the 5m layer; the 1h stays; a timeframe
    the CHECK drew nothing on keeps its drawing."""
    P = fake_private()
    new5 = {"bars": [["t", 2, 1]], "labels": [], "lines": [{"from_bar": 0, "to_bar": 0, "p0": 2, "p1": 2}], "zones": [],
            "levels": []}
    empty15 = {"bars": [["t", 2, 1]], "labels": [], "lines": [], "zones": [], "levels": []}
    P.run.read = lambda *a, **kw: {"ok": True, "json": {"decision": {"action": "WAIT"}}, "calls": 1, "cost_usd": 0.3,
                                   "charts": [], "layer": {"5m": new5, "15m": empty15}}
    _runner(monkeypatch, P)

    async def go():
        now = datetime.now(UTC)
        async with _session_factory() as s:
            p = await S.save_plan(s, obj={}, mode="FULL", levels={}, ref_close=125.0, now=now - timedelta(minutes=30))
            await S.save_layer(s, p["id"], {"1h": {"old": 1}, "15m": {"old": 15}, "5m": {"old": 5}}, now)
            await S.enqueue(s, "CHECK", trigger="a: price entered plan area", event="a", plan_id=p["id"], now=now)
            await s.commit()
        await L.drain(_session_factory)
        async with _session_factory() as s:
            return (await S.layer_of(s, p["id"]))["tfs"]
    tfs = _run(go())
    assert tfs == {"1h": {"old": 1}, "15m": {"old": 15}, "5m": new5}
