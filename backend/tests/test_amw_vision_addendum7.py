"""VISION LIVE addendum 7 (prompt v2.4): a confirmed zone / REZ / line / 15m-degree level break -> a LOCAL read (15m + 5m,
the plan's daily / 1h reading as text); "FULL read needed" -> a FULL read; a REZ touch alone -> one line; a plan-side
candle pattern on the last closed 5m bar inside the REZ -> a CHECK read with the event. Made-up numbers; the private
package and Telegram are fakes."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS

from app.amw_vision import live as L
from app.amw_vision import live_store as S
from app.amw_vision import watcher as W
from tests.test_amw_vision_breaks import _market
from tests.test_amw_vision_live import LEVELS, _clean, _run, _runner, fake_private, ist  # noqa: F401
from tests.test_auth_api import _session_factory

OLD_LAYER = {"1d": {"bars": [], "waves": ["old 1d"]}, "15m": {"bars": [], "waves": ["old 15m"]}}
BRK = {"event": "z", "item": "zone:demand:112", "what": "demand zone distal 112 (15m)", "close": 111.0,
       "text": "BREAK confirmed: demand zone distal 112 (15m) (close 111)"}


def _local(monkeypatch, *, full_needed=None, has_local=True, result=None):
    reads = []
    P = fake_private()

    def read(inst, candles, as_of, *, mode="FULL", plan=None, plan_status=None, break_event=None, effort=None, **kw):
        reads.append({"mode": mode, "plan": plan, "status": plan_status, "break_event": break_event, "effort": effort})
        return result or {"ok": True, "json": {"q": {"plans": []}, "decision": {"action": "WAIT"}}, "calls": 1,
                          "cost_usd": 0.5, "seconds": 90.0, "charts": [], "layer": {"15m": {"bars": [], "waves": ["new"]},
                                                                                     "5m": {"bars": [], "waves": ["new 5m"]}}}
    P.run.read = read
    live = {"plan_levels": lambda obj: {"deciding": 141.0, "zones": []}}
    if has_local:
        live["full_needed"] = lambda obj: full_needed
    P.live = NS(**live)
    _runner(monkeypatch, P)

    async def go():
        now = datetime.now(UTC)
        async with _session_factory() as s:
            old = await S.save_plan(s, obj={"old": True}, mode="FULL", levels=LEVELS, ref_close=125.0, now=now)
            await S.save_layer(s, old["id"], OLD_LAYER, now)
            await S.enqueue(s, S.LOCAL, trigger="BREAK confirmed: demand zone distal 112 (15m) - re-reading", event="z",
                            plan_id=old["id"], now=now, brk=BRK)
            await s.commit()
        await L.drain(_session_factory)
        async with _session_factory() as s:
            cur = await S.current_plan(s)
            return old, cur, await S.layer_of(s, cur["id"]), await S.day(s, W.ist(now).date()), \
                [v for _, v in await S.rows(s, "q:")]
    return P, reads, *_run(go())


def test_a_local_read_keeps_the_daily_and_1h_degree_and_counts_as_a_break_read(monkeypatch):
    P, reads, old, cur, layer, day, queue = _local(monkeypatch)
    (r,) = reads
    assert r["mode"] == "LOCAL" and r["plan"] == {"old": True} and r["effort"] == "medium" and r["status"] == S.NOT_REVIEWED
    assert r["break_event"]["item"] == "zone:demand:112"
    assert cur["id"] == old["id"] and cur["mode"] == "LOCAL"                 # owner 10 Dec: LOCAL updates the same plan
    assert cur["levels"]["invalidation"] == 90.0 and cur["levels"]["deciding"] == 141.0     # old daily level kept, 15m new
    assert layer["tfs"]["1d"] == OLD_LAYER["1d"] and layer["tfs"]["15m"]["waves"] == ["new"] and "5m" in layer["tfs"]
    assert day["used"]["LOCAL"] == 1 and day["used"]["BREAK"] == 0
    (name, _, kw) = P.tg.calls[0]
    assert name == "send_read" and kw["mode"] == "LOCAL" and kw["cost_line"].endswith(" · LOCAL 1/3 · read 1.5 min")
    assert [q["status"] for q in queue] == ["done"]


def test_full_read_needed_queues_a_full_break_read(monkeypatch):
    P, reads, old, cur, layer, day, queue = _local(monkeypatch, full_needed="FULL read needed: the 1h count changed")
    # the LOCAL answer is not saved; the FULL break read it asked for runs next (the drain takes it too)
    assert [(r["mode"], r["break_event"]["item"]) for r in reads] == [("LOCAL", "zone:demand:112"), ("FULL", "zone:demand:112")]
    assert [(q["mode"], q["status"]) for q in queue] == [("LOCAL", "done"), ("FULL", "done")]
    assert cur["mode"] == "FULL" and day["used"]["LOCAL"] == 1 and day["used"]["BREAK"] == 1
    assert P.tg.calls[0][1][2].startswith("LOCAL read: FULL read needed: the 1h count changed - a FULL read runs.")


def test_an_older_private_package_runs_a_break_full_read(monkeypatch):
    P, reads, old, cur, layer, day, queue = _local(monkeypatch, has_local=False)
    assert [r["mode"] for r in reads] == ["FULL"] and day["used"]["BREAK"] == 1 and cur["mode"] == "FULL"


def test_break_and_local_reads_share_the_break_cap():
    d = S.parse_live({})
    assert S.break_capped(d, {"BREAK": 1, "LOCAL": 2}) and not S.break_capped(d, {"BREAK": 1, "LOCAL": 1})


def test_confirmed_level_items_are_v_and_the_plan_void_is_immediate():
    assert L._immediate({"event": "b"}) and L._immediate({"event": "d", "kind": "invalidation"})
    assert not L._immediate({"event": "d", "kind": "deciding"}) and "v" in L.SUSPECT


# ------------------------------------------------------------------ the entry watch (tick)
REZ = {"invalidation": 90.0, "areas": [{"plan": 0, "side": "buy", "low": 100.0, "high": 112.0}],
       "rez": [{"side": "buy", "proximal": 112.0, "distal": 110.0, "tf": "5m"}], "zones": [], "lines": []}


def five(t, o, h, lo, c):
    """One 5m bar as five 1-minute bars (open o, high h, low lo, close c)."""
    one = lambda k, a, b, x, y: {"t": t + timedelta(minutes=k), "open": a, "high": b, "low": x, "close": y}  # noqa: E731
    return [one(0, o, h, min(o, c), o), one(1, o, o, lo, o), one(2, o, o, o, o), one(3, o, o, o, o),
            one(4, o, max(o, c), min(o, c), c)]


def _pattern_bars():
    t0, out = ist(9, 15, day=8), []
    for k, b in enumerate([(120, 121, 117, 118), (118, 119, 115, 116), (116, 117, 113, 114), (114, 115, 112.5, 113),
                           (113, 113.6, 109.5, 113.4)]):     # a decline, then a hammer reaching into the REZ 110-112
        out += five(t0 + timedelta(minutes=5 * k), *b)
    return out


def _ticks(monkeypatch, at, stored=None):
    P = _market(monkeypatch, [113.4], stored)
    raw = _pattern_bars()

    class Adapter:
        async def get_intraday_candles(self, *a):
            return [NS(timestamp=b["t"], open=b["open"], high=b["high"], low=b["low"], close=b["close"]) for b in raw]

        async def get_ltp_for_symbol(self, *a):
            return raw[-1]["close"]

    async def adapter(s, tid, now):
        return Adapter()
    monkeypatch.setattr(L, "owner_adapter", adapter)

    async def go():
        async with _session_factory() as s:
            await S.save_plan(s, obj={}, mode="FULL", levels=REZ, ref_close=125.0, now=ist(15, 40, day=7))
            await s.commit()
        did = [await L.tick(_session_factory, ist(h, m, day=8)) for h, m in at]
        async with _session_factory() as s:
            return did, await S.current_plan(s), [v for _, v in await S.rows(s, "q:")]
    return P, *_run(go())


def test_a_rez_touch_sends_one_line_and_a_hammer_in_the_rez_starts_a_check(monkeypatch):
    P, did, cur, queue = _ticks(monkeypatch, [(9, 41), (9, 42)])
    texts = [c[1][2] for c in P.tg.calls]
    assert texts[0] == "Price in REZ - watching 5m candles"
    assert texts[1].startswith("Pattern: hammer on the 5m bar 09:35") and texts[1].endswith("inside REZ 112-110 - checking trigger")
    assert len(texts) == 2                                          # the next tick: no second line, no second read
    (q,) = queue
    assert q["mode"] == "CHECK" and q["event"] == "p" and q["pattern"]["pattern"] == "hammer"
    assert "a" in cur["fired"] and f"pat:{ist(9, 35, day=8).isoformat()}" in cur["fired"]
    assert did[0].split(",")[-1] == "p" and did[1] == "watching"


def test_a_pattern_check_carries_the_event_and_is_reported(monkeypatch):
    reads = []
    P = fake_private()

    def read(inst, candles, as_of, *, mode="FULL", break_event=None, **kw):
        reads.append((mode, break_event))
        return {"ok": True, "json": {"decision": {"action": "TRADE_NOW"}}, "calls": 1, "cost_usd": 0.3, "charts": []}
    P.run.read = read
    _runner(monkeypatch, P)

    async def go():
        now = datetime.now(UTC)
        async with _session_factory() as s:
            p = await S.save_plan(s, obj={}, mode="FULL", levels=LEVELS, ref_close=125.0, now=now)
            await S.enqueue(s, "CHECK", trigger="Pattern: hammer ...", event="p", plan_id=p["id"], now=now,
                            pattern={"text": "hammer on the 5m bar", "pattern": "hammer"})
            await s.commit()
        await L.drain(_session_factory)
        async with _session_factory() as s:
            return await S.day(s, W.ist(now).date())
    day = _run(go())
    assert reads == [("CHECK", {"text": "hammer on the 5m bar", "pattern": "hammer"})]
    assert day["patterns"] == [{"pattern": "hammer", "decision": "TRADE_NOW"}]
    assert S.pattern_line(day["patterns"]) == "Patterns: hammer 1 (TRADE_NOW 1)"


def test_pattern_thresholds_are_owner_settings():
    assert S.parse_live({"vision": {"patterns": {"shadow_ratio": 3}}}).patterns == {"shadow_ratio": 3}
    assert S.parse_live({"vision": {"patterns": "x"}}).patterns == {}
