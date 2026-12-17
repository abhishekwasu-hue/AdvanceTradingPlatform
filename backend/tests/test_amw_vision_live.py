"""VISION LIVE (app/amw_vision/live.py, live_store.py, watcher.py, inbound.py): made-up numbers; the private package and
Telegram are fakes. Covers: the settings defaults; the watcher events a-d (no look-ahead: only closed 15m bars for b);
each event once per plan; the plan store (approve, broken, CAS); one-time HMAC buttons; the read queue and the caps; the
worker tick (market hours, the one FULL after the close); the read runner (FULL / CHECK, caps, cost line, keyboards);
the Telegram inbound (Approve, Correct -> text / photo -> REVISE, voice, /vision, other chats)."""
from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS

import pytest

from app.amw_vision import inbound as I
from app.amw_vision import live as L
from app.amw_vision import live_store as S
from app.amw_vision import watcher as W
from app.market_data.calendar import IST
from tests.test_auth_api import _session_factory

TID = 424242


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _clean():
    async def wipe():
        from sqlalchemy import delete

        from app.db.models import RuntimeCounterRecord
        async with _session_factory() as s:
            await s.execute(delete(RuntimeCounterRecord).where(RuntimeCounterRecord.name == S.NAME))
            await s.commit()
    _run(wipe())
    yield
    _run(wipe())


def ist(h, m, day=7):
    return datetime(2030, 1, day, h, m, tzinfo=IST)


def bars(start, closes, *, day=7, spread=2.0):
    """1-minute bars from `start` (h, m) with the given closes (open = previous close)."""
    t0, out, prev = ist(*start, day=day), [], closes[0]
    for i, c in enumerate(closes):
        out.append({"t": t0 + timedelta(minutes=i), "open": prev, "high": max(prev, c) + spread, "low": min(prev, c) - spread,
                    "close": c})
        prev = c
    return out


LEVELS = {"areas": [{"plan": 0, "side": "buy", "low": 100.0, "high": 110.0}], "invalidation": 90.0, "deciding": 140.0,
          "projections": [{"plan": 0, "price": 160.0}], "plan_inval": [{"plan": 0, "price": 90.0}],
          "levels": [90.0, 100.0, 110.0, 140.0, 160.0]}


def plan(ref=125.0, fired=(), created=None):
    return {"id": "p1", "levels": LEVELS, "ref_close": ref, "fired": list(fired),
            "created_at": (created or ist(9, 0)).isoformat(), "status": S.NOT_REVIEWED}


# ------------------------------------------------------------------ settings
def test_live_settings_defaults_and_owner_values():
    d = S.parse_live({})
    assert dict(d.caps) == {"FULL": 1, "REVISE": 3, "CHECK": 4} and d.typical_move == "100-200" and d.effort_check is None
    v = S.parse_live({"vision": {"caps": {"full": 2, "check": "6", "revise": -1, "other": 9}, "typical_move": "80-150",
                                 "effort_check": "LOW", "correct_window_minutes": "10"}})
    assert dict(v.caps) == {"FULL": 2, "REVISE": 3, "CHECK": 6} and v.typical_move == "80-150"
    assert v.effort_check == "low" and v.correct_window_minutes == 10
    assert S.parse_live({"vision": {"effort_check": "turbo", "caps": "x"}}).effort_check is None
    assert d.caps_on is True and S.parse_live({"vision": {"caps_on": "off"}}).caps_on is False   # owner 9 Dec: ON by default
    assert S.parse_live({"vision": {"caps_on": False}}).caps_on is False and S.parse_live({"vision": {"caps_on": "on"}}).caps_on


def test_caps_off_count_but_never_stop_a_read():
    off, on = S.parse_live({"vision": {"caps_on": False}}), S.parse_live({})
    used = {"FULL": 5, "REVISE": 9, "CHECK": 9}
    assert not any(S.capped(off, used, m) for m in S.MODES) and all(S.capped(on, used, m) for m in S.MODES)
    assert S.caps_line(used, S.shown_caps(off)) == "FULL 5/∞ REVISE 9/∞ CHECK 9/∞"
    assert S.caps_line(used, S.shown_caps(on)) == "FULL 5/1 REVISE 9/3 CHECK 9/4"


# ------------------------------------------------------------------ watcher (pure)
def test_closed_15m_bars_only_no_look_ahead():
    b = bars((9, 15), [100 + i for i in range(20)])                    # 09:15 .. 09:34
    assert W.closed_15m(b, ist(9, 30)) == []                           # 09:15-09:30 not counted before the grace minute
    got = W.closed_15m(b, ist(9, 31))
    assert len(got) == 1 and got[0]["t"] == ist(9, 15) and got[0]["close"] == 114   # 09:30 bar (in progress) left out


def test_event_b_on_a_closed_15m_bar_beyond_invalidation_only():
    closes = [95.0] * 14 + [85.0]                                      # the 15th minute closes beyond 90 (below ref 125)
    b = bars((9, 15), closes)
    assert W.events(plan(), bars_1m=b, ltp=85.0, now=ist(9, 29)) == []        # the bar is not closed yet: no b
    ev = W.events(plan(), bars_1m=b, ltp=85.0, now=ist(9, 31))
    assert [e["event"] for e in ev] == ["b"] and ev[0]["kind"] == "invalidation" and ev[0]["level"] == 90.0
    # a wick beyond the level with a close back inside is not a b
    b2 = bars((9, 15), [95.0] * 15, spread=10.0)
    assert "b" not in [e["event"] for e in W.events(plan(), bars_1m=b2, ltp=95.0, now=ist(9, 31))]
    # addendum 7: the deciding level (15m degree) above the reference price is a suspected "v" item, not a b
    up = bars((9, 15), [130.0] * 14 + [145.0], spread=0.5)
    ev = W.events(plan(), bars_1m=up, ltp=145.0, now=ist(9, 31))
    assert [(e["event"], e["kind"], e["item"]) for e in ev] == [("v", "deciding", "level:deciding:140")]


def test_event_a_entering_from_outside_and_c_projection():
    b = bars((9, 15), [120.0, 115.0, 108.0], spread=0.5)
    assert [e["event"] for e in W.events(plan(), bars_1m=b, ltp=108.0, now=ist(9, 18))] == ["a"]
    # made with the price inside the area: it has to leave and come back
    inside = plan(ref=105.0)
    assert W.events(inside, bars_1m=bars((9, 15), [106.0, 107.0], spread=0.5), ltp=107.0, now=ist(9, 17)) == []
    back = bars((9, 15), [106.0, 115.0, 116.0, 109.0], spread=0.5)            # leaves above 110, then comes back
    assert [e["event"] for e in W.events(inside, bars_1m=back, ltp=109.0, now=ist(9, 19))] == ["a"]
    c = W.events(plan(), bars_1m=bars((9, 15), [130.0, 150.0, 159.8], spread=0.5), ltp=159.0, now=ist(9, 18))
    assert [e["event"] for e in c] == ["c"] and c[0]["level"] == 160.0


def test_each_event_once_per_plan_and_bars_before_the_plan_are_not_read():
    b = bars((9, 15), [120.0, 108.0], spread=0.5)
    assert W.events(plan(fired=["a"]), bars_1m=b, ltp=108.0, now=ist(9, 17)) == []
    later = plan(ref=125.0, created=ist(9, 20))
    assert W.events(later, bars_1m=b, ltp=125.0, now=ist(9, 21)) == []           # the touch was before the plan


def test_event_d_gap_beyond_a_level_on_the_first_tick_only():
    b = bars((9, 15), [150.0], spread=0.5)
    ev = W.events(plan(), bars_1m=b, ltp=150.0, now=ist(9, 16), prev_close=135.0, first_tick=True)
    # addendum 7: a gap beyond the deciding level (15m degree) is judged by the first bar's close; the projection 160 is not
    # crossed (open 150) - no gap event
    assert [e["event"] for e in ev] == []
    ev = W.events(plan(), bars_1m=b, ltp=150.0, now=ist(9, 16), prev_close=85.0, first_tick=True)
    assert [e["event"] for e in ev] == ["d"] and ev[0]["level"] == 90.0 and ev[0]["kind"] == "invalidation"
    assert "d" not in [e["event"] for e in W.events(plan(), bars_1m=b, ltp=150.0, now=ist(9, 16), prev_close=135.0)]
    assert W.gap_level([140.0], 135.0, 139.0) is None


# ------------------------------------------------------------------ store
def test_plan_approve_broken_and_fired():
    async def go():
        async with _session_factory() as s:
            p = await S.save_plan(s, obj={"q": {}}, mode="FULL", levels=LEVELS, ref_close=125.0, now=ist(15, 40))
            assert p["status"] == S.NOT_REVIEWED and S.check_status(p) == S.NOT_REVIEWED
            assert await S.approve(s, "other", ist(15, 41)) == "This plan is no longer the current one - nothing changed."
            assert await S.approve(s, p["id"], ist(15, 41)) == "Plan approved."
            assert await S.mark_fired(s, p["id"], "a") is True and await S.mark_fired(s, p["id"], "a") is False
            assert await S.mark_broken(s, p["id"], "b", "invalidation", 90.0, ist(15, 42)) is True
            cur = await S.current_plan(s)
            assert cur["status"] == S.BROKEN and cur["fired"] == ["a", "b"] and S.check_status(cur) == S.APPROVED
            assert (await S.approve(s, p["id"], ist(15, 43))).startswith("This plan is already broken")
            await s.commit()
    _run(go())


def test_buttons_are_one_time_signed_and_bound_to_their_chat():
    async def go():
        now = ist(10, 0)
        async with _session_factory() as s:
            data = await S.mint_button(s, TID, "approve", "p1", "111", now)
            assert data.startswith("av:") and len(data.encode()) <= 64
            assert (await S.claim_button(s, TID, data, "222", now))[1] == "This button belongs to another chat."
            assert (await S.claim_button(s, TID + 1, data, "111", now))[1] == "This button is not valid here."
            row, why = await S.claim_button(s, TID, data, "111", now)
            assert why == "" and row["kind"] == "approve" and row["plan_id"] == "p1"
            assert (await S.claim_button(s, TID, data, "111", now))[1] == "This button was already used."
            old = await S.mint_button(s, TID, "vision", None, "111", now)
            assert (await S.claim_button(s, TID, old, "111", now + timedelta(days=4)))[1] == "This button has expired."
            forged = await S.mint_button(s, TID, "vision", None, "111", now)
            v = await S.get(s, "cb:" + forged[3:])
            await S.put(s, "cb:" + forged[3:], {**v, "kind": "reread"})
            assert (await S.claim_button(s, TID, forged, "111", now))[1] == "This button is not valid here."
            await s.commit()
    _run(go())


def test_queue_dedupe_claim_caps_and_corrections():
    async def go():
        now = ist(10, 0)
        async with _session_factory() as s:
            assert await S.enqueue(s, "CHECK", trigger="a", event="a", plan_id="p1", now=now)
            assert await S.enqueue(s, "CHECK", trigger="e", event="e", plan_id="p1", now=now) is None
            k1 = await S.save_correction(s, plan_id="p1", text="wave 4 ends lower", image=None, media_type=None, now=now)
            assert await S.enqueue(s, "REVISE", trigger="c", event=None, plan_id="p1", now=now, correction_key=k1)
            assert await S.enqueue(s, "REVISE", trigger="c", event=None, plan_id="p1", now=now, correction_key=k1)
            key, job = await S.claim_next(s)
            assert job["mode"] == "CHECK" and job["status"] == "running"
            await S.finish(s, key, "done")
            for i in range(5):
                await S.save_correction(s, plan_id="p1", text=None, image=b"png%d" % i, media_type="image/png",
                                        now=now + timedelta(seconds=i + 1))
            images = [v for _, v in await S.rows(s, "corr:") if v.get("image_b64")]
            assert len(images) == S.IMAGES_KEPT
            hist = await S.history(s)
            assert hist[0]["text"] == "wave 4 ends lower" and hist[-1]["text"] == "(chart image)" and len(hist) == 6
            got = await S.correction(s, k1)
            assert got == {"text": "wave 4 ends lower", "image": None, "media_type": None}
            d = await S.count_read(s, now.date(), "CHECK", 0.4)
            d = await S.count_read(s, now.date(), "CHECK", 0.5)
            assert d["used"]["CHECK"] == 2 and d["cost"] == 0.9 and not S.over_cap(d["used"], S.DEFAULT_CAPS, "CHECK")
            assert S.caps_line(d["used"], S.DEFAULT_CAPS) == "FULL 0/1 REVISE 0/3 CHECK 2/4"
            await s.commit()
    _run(go())


# ------------------------------------------------------------------ fakes for the worker side
class FakeTG:
    def __init__(self):
        self.calls = []

    def _rec(self, name):
        def f(http, *a, **kw):
            self.calls.append((name, a, kw))
            return {"ok": True, "message_ids": [1]}
        return f

    def __getattr__(self, name):
        if name in ("send_read", "send_check", "send_note"):
            return self._rec(name)
        raise AttributeError(name)

    @staticmethod
    def broken_text(kind, level, close, label="VISION LIVE TEST"):
        return f"{label}: plan broken ({kind} {level}, {close})"

    @staticmethod
    def cost_text(cost, total, used, caps):
        return f"cost ${cost:.2f} · today ${total:.2f} · " + S.caps_line(used, caps)


def fake_private(read_result=None, reads=None):
    tg = FakeTG()

    def read(inst, candles, as_of, **kw):
        if reads is not None:
            reads.append((inst, kw))
        return read_result or {"ok": True, "json": {"q": {"plans": []}}, "calls": 1, "cost_usd": 1.25, "charts": []}

    run = NS(read=read, Settings=lambda: NS(effort="high"))
    live = NS(plan_levels=lambda obj: LEVELS)
    return NS(run=run, live=live, tg=tg)


def _owner(monkeypatch, P, *, target=("tok", "111")):
    async def owner(s):
        return (TID, NS(id=1, tenant_id=TID))

    async def tgt(s, tid):
        return target

    async def stored(s, tid):
        return {}
    monkeypatch.setattr(L, "owner", owner)
    monkeypatch.setattr(L, "telegram_target", tgt)
    monkeypatch.setattr(L, "private", lambda: P)
    monkeypatch.setattr("app.amw_a1.chart.stored_settings", stored)


# ------------------------------------------------------------------ tick
def test_tick_in_market_b_breaks_the_plan_and_starts_a_break_read(monkeypatch):
    P = fake_private()
    _owner(monkeypatch, P)

    async def hol(s, ex="NSE", year=None):
        return set()

    class Adapter:
        async def get_intraday_candles(self, sym, ex, interval):
            assert (sym, ex, interval) == ("NIFTY 50", "NSE", "1min")
            return [NS(timestamp=b["t"], open=b["open"], high=b["high"], low=b["low"], close=b["close"])
                    for b in bars((9, 15), [120.0] + [95.0] * 13 + [85.0], day=8)]

        async def get_ltp_for_symbol(self, sym, ex):
            return 85.0

    async def adapter(s, tid, now):
        return Adapter()
    monkeypatch.setattr("app.market_data.calendar.family_holidays", hol)
    monkeypatch.setattr(L, "owner_adapter", adapter)

    async def go():
        async with _session_factory() as s:
            await S.save_plan(s, obj={}, mode="FULL", levels=LEVELS, ref_close=125.0, now=ist(15, 40, day=7))
            await s.commit()
        did = await L.tick(_session_factory, ist(9, 31, day=8))
        async with _session_factory() as s:
            return did, await S.current_plan(s), [v for _, v in await S.rows(s, "q:")]
    did, cur, queue = _run(go())
    assert did == "b" and cur["status"] == S.BROKEN and cur["broken"]["kind"] == "invalidation"
    # owner (confirmed breaks): the plan invalidation needs no waiting - a break FULL read is queued at once
    assert [(q["mode"], q["break"]["kind"], q["break"]["level"]) for q in queue] == [("FULL", "invalidation", 90.0)]
    (name, args, kw), = P.tg.calls
    assert name == "send_note" and args[:2] == ("tok", "111")
    assert args[2] == "BREAK: invalidation 90 at 85 - re-reading"


def test_tick_event_a_queues_one_check_the_close_stores_gift_and_08_00_queues_one_full(monkeypatch):
    P = fake_private()
    _owner(monkeypatch, P)

    async def hol(s, ex="NSE", year=None):
        return set()

    class Adapter:
        async def get_intraday_candles(self, *a):
            return bars((9, 15), [120.0, 108.0], day=8, spread=0.5)

        async def get_ltp_for_symbol(self, *a):
            return 108.0

    async def adapter(s, tid, now):
        return Adapter()
    monkeypatch.setattr("app.market_data.calendar.family_holidays", hol)
    monkeypatch.setattr(L, "owner_adapter", adapter)

    async def gift(s, user):
        return 26100.0, "15:31", None
    monkeypatch.setattr("app.amw_vision.supply.gift_price", gift)

    async def go():
        async with _session_factory() as s:
            await S.save_plan(s, obj={}, mode="FULL", levels=LEVELS, ref_close=125.0, now=ist(15, 40, day=7))
            await s.commit()
        a1 = await L.tick(_session_factory, ist(9, 17, day=8))
        a2 = await L.tick(_session_factory, ist(9, 18, day=8))
        c1 = await L.tick(_session_factory, ist(15, 31, day=8))
        c2 = await L.tick(_session_factory, ist(15, 45, day=8))
        early = await L.tick(_session_factory, ist(7, 59, day=9))
        f1 = await L.tick(_session_factory, ist(8, 0, day=9))
        f2 = await L.tick(_session_factory, ist(8, 5, day=9))
        night = await L.tick(_session_factory, ist(10, 0, day=12))          # a Saturday: nothing
        async with _session_factory() as s:
            return ((a1, a2, c1, c2, early, f1, f2, night), [v for _, v in await S.rows(s, "q:")],
                    await S.gift_before(s, ist(8, 0, day=9).date()))
    did, queue, snap = _run(go())
    # owner addendum 4: the day's FULL read runs at 08:00 IST (not after the close); GIFT is stored at the close
    assert did == ("a", "watching", "GIFT snapshot", "idle", "idle", "pre-open FULL queued", "idle", "idle")
    assert [(q["mode"], q["event"], q["then_total"]) for q in queue] == [("CHECK", "a", False), ("FULL", None, True)]
    assert queue[1]["trigger"] == "08:00 pre-open read"
    assert snap["day"] == "2030-01-08" and snap["price"] == 26100.0
    assert queue[0]["trigger"].startswith("a: price entered plan area 100-110")


# ------------------------------------------------------------------ the read runner
def _runner(monkeypatch, P, *, problem=None):
    _owner(monkeypatch, P)

    async def ctx(s, now):
        return NS(id=1, tenant_id=TID), object(), object(), problem

    async def allowed(s, uid, provider, now=None, estimate_usd=0.0):
        return True, "ok"

    async def candles(s, user, adapter, inst, now):
        return {"5m": [{"close": 125.0}]}, "as_of", []

    async def data(s, user, adapter, vs, c, mode, plan, now):
        return {"read_last": 125.0, "settings": {"lots": 1}, "mode_seen": mode}, {"NIFTY": None}

    async def meter(*a, **kw):
        return None

    async def margins(*a, **kw):
        return {}
    monkeypatch.setattr("app.amw_vision.proof._context", ctx)
    monkeypatch.setattr("app.ai.byok.byok_allowed", allowed)
    monkeypatch.setattr("app.amw_vision.supply.candles", candles)
    monkeypatch.setattr(L, "build_data", data)
    monkeypatch.setattr(L, "_meter", meter)
    monkeypatch.setattr(L, "margins_for", margins)


def test_full_read_stores_a_not_reviewed_plan_and_sends_it_with_approve_correct(monkeypatch, caplog):
    caplog.set_level("INFO", logger=L.__name__)
    reads = []
    P = fake_private(reads=reads)
    _runner(monkeypatch, P)

    async def go():
        now = ist(15, 40)
        async with _session_factory() as s:
            key = await S.enqueue(s, "FULL", trigger="after the close", event=None, plan_id=None, now=now, then_total=True)
            await s.commit()
        assert await L.drain(_session_factory) == 1
        async with _session_factory() as s:
            return await S.current_plan(s), await S.day(s, W.ist(datetime.now(UTC)).date()), await S.get(s, key)
    cur, day, job = _run(go())
    assert cur["status"] == S.NOT_REVIEWED and cur["levels"] == LEVELS and cur["ref_close"] == 125.0
    assert day["used"]["FULL"] == 1 and day["cost"] == 1.25 and job["status"] == "done"
    inst, kw = reads[0]
    assert inst == "NIFTY" and kw["mode"] == "FULL" and "plan" not in kw and kw["typical_move"] == "100-200"
    names = [c[0] for c in P.tg.calls]
    assert names == ["send_read", "send_note"]                          # the read, then the day's total line
    _, args, kw = P.tg.calls[0]
    assert kw["mode"] == "FULL" and kw["plan_status"] == S.NOT_REVIEWED and kw["label"] == L.LABEL_TEST
    assert kw["cost_line"] == "cost $1.25 · today $1.25 · FULL 1/1 REVISE 0/3 CHECK 0/4"   # owner 9 Dec: caps ON by default
    assert [b["text"] for b in kw["keyboard"]["inline_keyboard"][0]] == [L.BUTTONS[k] for k in ("details", "approve", "correct")]
    assert P.tg.calls[1][1][2].startswith("Vision today: 1 reads, total $1.25")
    assert any("vision live: FULL read q:" in r.getMessage() and r.getMessage().endswith("-> done") for r in caplog.records)


def test_a_full_read_keeps_its_drawing_for_the_chart_layer(monkeypatch):
    # order "terminal waves": the read's drawing (bar times + elements) is kept beside the plan it belongs to
    lay = {"15m": {"bars": [["2030-01-08T09:15:00+05:30", 1.0, 0.5]], "labels": [], "lines": [], "zones": [], "levels": []}}
    P = fake_private({"ok": True, "json": {"q": {"plans": []}}, "calls": 1, "cost_usd": 1.0, "charts": [], "layer": lay})
    _runner(monkeypatch, P)

    async def go():
        async with _session_factory() as s:
            await S.enqueue(s, "FULL", trigger="08:00 pre-open read", event=None, plan_id=None, now=ist(8, 0))
            await s.commit()
        assert await L.drain(_session_factory) == 1
        async with _session_factory() as s:
            cur = await S.current_plan(s)
            return cur, await S.layer_of(s, cur["id"]), await S.layer_of(s, "other")
    cur, mine, other = _run(go())
    assert mine["tfs"] == lay and mine["plan_id"] == cur["id"] and other is None


def test_caps_are_checked_before_every_read_and_check_carries_the_plan(monkeypatch):
    reads = []
    P = fake_private(reads=reads)
    _runner(monkeypatch, P)

    async def caps_on(s, tid):
        return {"vision": {"caps_on": True}}
    monkeypatch.setattr("app.amw_a1.chart.stored_settings", caps_on)    # the owner turned the caps ON

    async def go():
        now = datetime.now(UTC)
        async with _session_factory() as s:
            p = await S.save_plan(s, obj={"q": 1, "draw": [1], "report_mr": "x"}, mode="FULL", levels=LEVELS, ref_close=125.0, now=now)
            await S.approve(s, p["id"], now)
            d = W.ist(now).date()
            for _ in range(4):
                await S.count_read(s, d, "CHECK", 0.1)
            await S.enqueue(s, "CHECK", trigger="e: owner pressed Vision", event="e", plan_id=p["id"], now=now)
            await s.commit()
        await L.drain(_session_factory)
        capped = list(P.tg.calls)
        P.tg.calls.clear()
        async with _session_factory() as s:
            await S.put(s, f"day:{W.ist(now).date().isoformat()}", {"used": {}, "cost": 0, "reads": 0})
            await S.enqueue(s, "CHECK", trigger="a: price entered plan area 100-110", event="a", plan_id=p["id"], now=now)
            await s.commit()
        await L.drain(_session_factory)
        return capped
    capped = _run(go())
    assert [c[0] for c in capped] == ["send_note"] and capped[0][1][2].startswith("Daily cap reached: CHECK 4/4")
    assert len(reads) == 1 and reads[0][1]["mode"] == "CHECK" and reads[0][1]["plan"] == {"q": 1}
    assert reads[0][1]["plan_status"] == S.APPROVED
    (name, _, kw), = P.tg.calls
    assert name == "send_check" and kw["plan_status"] == S.APPROVED and kw["margins"] == {} and kw["trigger"].startswith("a: price entered")
    # owner 10 Dec: the plan is approved already - no Approve button on its CHECK, Details instead
    assert [b["text"] for b in kw["keyboard"]["inline_keyboard"][0]] == [L.BUTTONS[k] for k in ("details", "correct", "vision")]


def test_a_failed_read_goes_through_send_read_with_the_cost_line(monkeypatch):
    P = fake_private(read_result={"ok": False, "note": "the answer was cut off", "calls": 1, "cost_usd": 0.3})
    _runner(monkeypatch, P)

    async def go():
        async with _session_factory() as s:
            await S.enqueue(s, "FULL", trigger="owner pressed Re-read now", event=None, plan_id=None, now=datetime.now(UTC))
            await s.commit()
        await L.drain(_session_factory)
    _run(go())
    (name, args, kw), = P.tg.calls
    assert name == "send_read" and args[2]["ok"] is False and kw["cost_line"].startswith("cost $0.30")
    assert [b["text"] for b in kw["keyboard"]["inline_keyboard"][0]] == [L.BUTTONS["reread"]]


def test_a_failed_full_read_keeps_its_cost_but_not_the_cap_so_re_read_runs(monkeypatch):
    # owner 11 Dec: the 08:00 FULL read failed (model call error, $1.23) and was counted as FULL 1/1, so "Re-read now"
    # answered "Daily cap reached: FULL 1/1 - not queued". A failed read keeps its cost; the cap stays for a real read.
    reads = []
    # (an answered read that could not be used; a failed model call is the AI outage - test_amw_vision_fallback.py)
    result = {"ok": False, "note": "the model output could not be read twice", "calls": 1, "cost_usd": 1.23}
    P = fake_private(read_result=result, reads=reads)
    _runner(monkeypatch, P)

    async def caps_on(s, tid):
        return {"vision": {"caps_on": True}}
    monkeypatch.setattr("app.amw_a1.chart.stored_settings", caps_on)

    async def go():
        now = datetime.now(UTC)
        async with _session_factory() as s:
            await S.enqueue(s, "FULL", trigger="08:00 pre-open read", event=None, plan_id=None, now=now, then_total=True)
            await s.commit()
        await L.drain(_session_factory)
        failed = list(P.tg.calls)
        P.tg.calls.clear()
        result.clear()
        result.update({"ok": True, "json": {"q": {"plans": []}}, "calls": 1, "cost_usd": 1.0, "charts": []})
        async with _session_factory() as s:
            after_fail = await S.day(s, W.ist(now).date())
            await S.enqueue(s, "FULL", trigger="owner pressed Re-read now", event=None, plan_id=None, now=now)
            await s.commit()
        await L.drain(_session_factory)
        async with _session_factory() as s:
            return failed, after_fail, await S.day(s, W.ist(now).date())
    failed, after_fail, final = _run(go())
    assert failed[0][2]["cost_line"] == "cost $1.23 · today $1.23 · FULL 0/1 REVISE 0/3 CHECK 0/4"
    assert after_fail["used"]["FULL"] == 0 and after_fail["cost"] == 1.23 and after_fail["reads"] == 1
    assert len(reads) == 2 and P.tg.calls[0][0] == "send_read" and P.tg.calls[0][1][2]["ok"] is True
    assert final["used"]["FULL"] == 1 and final["cost"] == 2.23 and final["reads"] == 2


def test_a_failed_read_still_sends_its_charts_unmarked_then_the_note(monkeypatch):
    # owner 11 Dec: "4 data was there, the charts should come; a missing piece must not collapse the whole system".
    # The model call failed after the charts were drawn: the album of unmarked charts comes first, then the note.
    clean = [(tf, b"png-" + tf.encode()) for tf in ("1d", "1h", "15m", "5m")]
    P = fake_private(read_result={"ok": False, "note": "AMW vision NIFTY: the model output could not be read twice.", "calls": 1,
                                  "cost_usd": 1.23, "clean": clean})
    _runner(monkeypatch, P)
    posts = []

    class Http:
        def post(self, url, data=None, files=None):
            posts.append((url.rsplit("/", 1)[-1], data, sorted(files or {})))
            return type("R", (), {"json": staticmethod(lambda: {"ok": True, "result": []})})()
    real = L._http_send
    monkeypatch.setattr(L, "_http_send", lambda fn, *a, **kw: fn(Http(), *a, **kw) if fn is L._plain_charts else real(fn, *a, **kw))

    async def go():
        async with _session_factory() as s:
            await S.enqueue(s, "FULL", trigger="08:00 pre-open read", event=None, plan_id=None, now=datetime.now(UTC))
            await s.commit()
        await L.drain(_session_factory)
    _run(go())
    (method, data, files), = posts
    assert method == "sendMediaGroup" and files == ["c0", "c1", "c2", "c3"]
    first = json.loads(data["media"])[0]
    assert first["caption"].endswith("FULL charts - not marked (the read failed)")
    (name, args, _), = P.tg.calls
    assert name == "send_read" and "could not be read twice" in args[2]["note"]
    assert L.failed_read_charts({"clean": clean}, "CHECK") == [("5m", b"png-5m")]
    assert L.failed_read_charts({"clean": []}, "FULL") == [] and L.failed_read_charts({}, "FULL") == []

# ------------------------------------------------------------------ Telegram inbound
class Sent:
    def __init__(self, monkeypatch):
        self.replies, self.answers, self.calls = [], [], []

        async def reply(cfg, chat_id, text, client=None, reply_markup=None, parse_mode="HTML"):
            self.replies.append(text)
            return {"ok": True}

        async def call(cfg, method, payload, client=None):
            self.calls.append((method, payload))
            if method == "getFile":
                return {"ok": True, "result": {"file_path": "photos/a.jpg", "file_size": 10}}
            return {"ok": True}

        async def actor(session, tid, cfg, from_id, chat_id=""):
            return NS(id=1) if from_id == "111" else None

        async def audit(*a, **kw):
            return None
        monkeypatch.setattr("app.telegram_inbound.service.reply", reply)
        monkeypatch.setattr("app.telegram_inbound.service._call", call)
        monkeypatch.setattr("app.telegram_inbound.service.actor_for_sender", actor)
        monkeypatch.setattr("app.platform.live_owner.is_owner", lambda u: u is not None)
        monkeypatch.setattr("app.audit.log.write_audit_log", audit)


CFG = NS(chat_id="111", bot_token="tok", approvers=[], allowed_chat_ids=["222"])
TENANT = NS(id=TID)


def test_approve_and_vision_buttons_and_other_chats(monkeypatch):
    _owner(monkeypatch, fake_private())
    Sent(monkeypatch)

    async def go():
        now = datetime.now(UTC)
        async with _session_factory() as s:
            p = await S.save_plan(s, obj={}, mode="FULL", levels=LEVELS, ref_close=125.0, now=now)
            ap = await S.mint_button(s, TID, "approve", p["id"], "111", now)
            vi = await S.mint_button(s, TID, "vision", p["id"], "111", now)
            gr = await S.mint_button(s, TID, "vision", p["id"], "222", now)
            await s.commit()
        async with _session_factory() as s:
            r1 = await I.on_callback(s, TENANT, CFG, {"id": "c1", "data": ap}, "111", "111", now=now)
            r2 = await I.on_callback(s, TENANT, CFG, {"id": "c2", "data": vi}, "111", "111", now=now)
            r3 = await I.on_callback(s, TENANT, CFG, {"id": "c3", "data": gr}, "222", "999", now=now)
            r4 = await I.on_callback(s, TENANT, CFG, {"id": "c4", "data": ap}, "111", "111", now=now)
            return [r1, r2, r3, r4], await S.current_plan(s), [v for _, v in await S.rows(s, "q:")]
    res, cur, queue = _run(go())
    assert res[0]["reply"] == "Plan approved." and cur["status"] == S.APPROVED
    assert res[1]["reply"] == "CHECK read queued - it takes a few minutes."
    assert [(q["mode"], q["event"]) for q in queue] == [("CHECK", "e")]
    assert res[2]["reply"] is None                                      # a group chat / another sender: refused
    assert res[3]["reply"] == "This button was already used."


def test_correct_then_text_or_photo_queues_revise_voice_and_vision_command(monkeypatch):
    _owner(monkeypatch, fake_private())
    sent = Sent(monkeypatch)

    class Http:
        async def get(self, url):
            assert url.endswith("/filetok/photos/a.jpg") or "bottok/photos/a.jpg" in url
            return NS(status_code=200, content=b"\xff\xd8jpeg")

    async def go():
        now = datetime.now(UTC)
        async with _session_factory() as s:
            p = await S.save_plan(s, obj={}, mode="FULL", levels=LEVELS, ref_close=125.0, now=now)
            c1 = await S.mint_button(s, TID, "correct", p["id"], "111", now)
            c2 = await S.mint_button(s, TID, "correct", p["id"], "111", now)
            await s.commit()
        msg = {"chat": {"id": 111}, "from": {"id": 111}}
        async with _session_factory() as s:
            none = await I.on_message(s, TENANT, CFG, {**msg, "text": "hello"}, "111", "111", now=now)
            voice = await I.on_message(s, TENANT, CFG, {**msg, "voice": {"file_id": "v"}}, "111", "111", now=now)
            await I.on_callback(s, TENANT, CFG, {"id": "c1", "data": c1}, "111", "111", now=now)
            text = await I.on_message(s, TENANT, CFG, {**msg, "text": "the low is wave 4, not wave 2"}, "111", "111", now=now)
            after = await I.on_message(s, TENANT, CFG, {**msg, "text": "thanks"}, "111", "111", now=now)
            await I.on_callback(s, TENANT, CFG, {"id": "c2", "data": c2}, "111", "111", now=now)
            photo = await I.on_message(s, TENANT, CFG, {**msg, "photo": [{"file_id": "s"}, {"file_id": "b"}], "caption": "see"},
                                       "111", "111", client=Http(), now=now)
            vis = await I.on_message(s, TENANT, CFG, {**msg, "text": "/vision"}, "111", "111", now=now)
            stranger = await I.on_message(s, TENANT, CFG, {**msg, "text": "/vision"}, "222", "999", now=now)
            q = [v for _, v in await S.rows(s, "q:")]
            corr = [v for _, v in await S.rows(s, "corr:")]
            return none, voice, text, after, photo, vis, stranger, q, corr
    none, voice, text, after, photo, vis, stranger, q, corr = _run(go())
    assert none is None and after is None and stranger is None
    assert voice["reply"] == I.VOICE_TEXT
    assert text["reply"] == "Correction saved. REVISE read queued - it takes a few minutes."
    assert photo["reply"].startswith("Correction saved.")
    assert vis["reply"] == "CHECK read queued - it takes a few minutes."
    assert [(x["mode"], x["correction"] is not None) for x in q] == [("REVISE", True), ("REVISE", True), ("CHECK", False)]
    assert corr[0]["text"] == "the low is wave 4, not wave 2" and corr[0]["image_b64"] is None
    assert corr[1]["text"] == "see" and corr[1]["media_type"] == "image/jpeg" and corr[1]["image_b64"]
    assert ("getFile", {"file_id": "b"}) in sent.calls                  # the largest photo size


def test_the_flag_is_registered_off_by_default_and_owner_only():
    from app.platform.controls import DEFAULT_ON_FLAGS, FEATURE_FLAGS
    from app.platform.flag_catalog import FLAG_INFO
    assert "amw_vision" in FEATURE_FLAGS and "amw_vision" not in DEFAULT_ON_FLAGS
    assert "owner only" in FLAG_INFO["amw_vision"].plain


def test_the_log_says_when_telegram_refuses_a_part_and_why_a_read_was_skipped(monkeypatch, caplog):
    """Owner 8 Dec: a test read that sent nothing must leave its reason in the worker log (one grep shows it)."""
    caplog.set_level("INFO", logger=L.__name__)

    def refused(http, *a, **kw):
        return {"ok": False, "message_ids": []}
    assert _run(L.send(refused, "tok", "111")) == {"ok": False, "message_ids": []}
    assert any("Telegram refused refused" in r.getMessage() for r in caplog.records)

    async def nobody(s):
        return None
    monkeypatch.setattr(L, "owner", nobody)

    async def go():
        async with _session_factory() as s:
            key = await S.enqueue(s, "FULL", trigger="owner test", event=None, plan_id=None, now=ist(15, 40))
            await s.commit()
        assert await L.drain(_session_factory) == 1
        async with _session_factory() as s:
            return await S.get(s, key)
    job = _run(go())
    assert job["status"] == "skipped" and job["note"] == "flag off / no owner"
    msgs = [r.getMessage() for r in caplog.records]
    assert any(m == "vision live FULL read skipped (owner test): flag off / no owner" for m in msgs)
    assert any(m.startswith("vision live: FULL read q:") and m.endswith("-> skipped") for m in msgs)


def test_own_key_spend_cap_never_stops_a_vision_read(monkeypatch):
    """Owner 8 Dec ("caps only once the whole pipeline works"): the live server skipped a FULL read on the own-key daily
    spend cap. Owner 9 Dec (fix 1, 7): the vision caps FULL 1 / REVISE 3 / CHECK 4 are the limit, so the own-key spend
    cap never stops a vision read, caps ON or OFF (spend still metered). "no key" / "vision off" always stop it."""
    def run(stored, reason):
        P = fake_private()
        _runner(monkeypatch, P)

        async def refuse(s, uid, provider, now=None, estimate_usd=0.0):
            return False, reason

        async def settings(s, tid):
            return stored
        monkeypatch.setattr("app.ai.byok.byok_allowed", refuse)
        monkeypatch.setattr("app.amw_a1.chart.stored_settings", settings)

        async def go():
            async with _session_factory() as s:
                key = await S.enqueue(s, "FULL", trigger="owner test", event=None, plan_id=None, now=ist(15, 40))
                await s.commit()
            await L.drain(_session_factory)
            async with _session_factory() as s:
                return await S.get(s, key)
        return _run(go()), P
    job, P = run({}, "daily cap reached")
    assert job["status"] == "done" and [c[0] for c in P.tg.calls] == ["send_read"]
    job, P = run({"vision": {"caps_on": True, "caps": {"full": 99}}}, "daily cap reached")   # the vision cap itself not reached
    assert job["status"] == "done" and [c[0] for c in P.tg.calls] == ["send_read"]
    job, P = run({"vision": {"caps_on": False}}, "monthly cap reached")
    assert job["status"] == "done"
    job, P = run({"vision": {"caps": {"full": 99}}}, "no key")          # (today's FULL count is used up by the runs above)
    assert job["status"] == "skipped" and job["note"] == "Vision FULL read did not run: no key."


def test_details_button_sends_the_current_plans_details(monkeypatch):
    """Owner fix 1 (6): [Details] answers with the plan's details_mr (the private package's HTML); an older plan: one line."""
    P = fake_private()
    P.tg.details_html = lambda obj: f"<pre>{obj['details_mr']}</pre>"
    _owner(monkeypatch, P)
    Sent(monkeypatch)

    async def go():
        now = datetime.now(UTC)
        async with _session_factory() as s:
            old = await S.save_plan(s, obj={"details_mr": "old"}, mode="FULL", levels=LEVELS, ref_close=1.0, now=now)
            stale = await S.mint_button(s, TID, "details", old["id"], "111", now)
            p = await S.save_plan(s, obj={"details_mr": "| readings | % |"}, mode="FULL", levels=LEVELS, ref_close=1.0, now=now)
            d = await S.mint_button(s, TID, "details", p["id"], "111", now)
            await s.commit()
        async with _session_factory() as s:
            r1 = await I.on_callback(s, TENANT, CFG, {"id": "c1", "data": d}, "111", "111", now=now)
            r2 = await I.on_callback(s, TENANT, CFG, {"id": "c2", "data": stale}, "111", "111", now=now)
            return r1, r2
    r1, r2 = _run(go())
    assert r1["reply"] == "<pre>| readings | % |</pre>"
    assert r2["reply"] == "This plan is no longer the current one - no details."


def test_check_trims_the_plans_texts_and_events_come_from_the_calendar():
    from datetime import date

    from app.amw_vision import supply as D
    from app.db.models import MarketEventRecord
    assert L.trim_plan({"q": 1, "draw": 2, "card_mr": "c", "details_mr": "d", "report_mr": "r"}) == {"q": 1}
    today, expiry = date(2031, 3, 3), date(2031, 3, 6)

    async def go(rows):
        async with _session_factory() as s:
            for r in rows:
                s.add(MarketEventRecord(tenant_id=None, action="BLOCK", **r))
            await s.commit()
            return await D.events_before(s, TID, "NIFTY", today, expiry), await D.events_before(s, TID, "NIFTY", today, None)
    assert _run(go([])) == (None, None)                      # no upcoming event kept at all: "not given"
    got, none = _run(go([{"event_date": date(2031, 3, 4), "kind": "RBI", "description": "policy", "underlying": "INDEX"},
                         {"event_date": date(2031, 3, 5), "kind": "RESULTS", "description": "x", "underlying": "TCS"},
                         {"event_date": date(2031, 3, 9), "kind": "BUDGET", "description": "later", "underlying": None}]))
    assert got == ["2031-03-04 RBI: policy"] and none is None
