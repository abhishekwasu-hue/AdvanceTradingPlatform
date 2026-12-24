"""AMW-FALLBACK (owner 15 Dec): while the AI read is not available the engine read is the read of record - drawn on the
chart (plan layer, source engine, tagged), sent to Telegram (one tagged album + one note + the plan buttons), one alert
per outage, one "AI read is back"; corrections are saved and their REVISE waits for the AI; trading continues PAPER only
on the engine's own signal through the vision auto-trade's gates. Made-up numbers; the private package, the engine and
Telegram are fakes (the chart renderer is the real one)."""
from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import select

from app.amw_vision import auto as A
from app.amw_vision import chart_layer as CL
from app.amw_vision import fallback as FB
from app.amw_vision import inbound as I
from app.amw_vision import live as L
from app.amw_vision import live_store as S
from app.signals.language import is_clean
from tests.test_amw_vision_live import _clean, _runner, fake_private  # noqa: F401 - the vision store is wiped around each test
from tests.test_auth_api import _session_factory

CREDIT = {"ok": False, "note": "AMW vision NIFTY: model call failed (BadRequestError).", "calls": 0, "cost_usd": 0.0,
          "log": ["attempt 1: model call failed: BadRequestError 400: Your credit balance is too low to access the API."]}
BUSY = {"ok": False, "note": "AMW vision NIFTY: model call failed (RateLimitError).", "calls": 0, "cost_usd": 0.0,
        "log": ["attempt 1: model call failed: RateLimitError 429: rate limited"]}
OK = {"ok": True, "json": {"q": {"plans": []}}, "calls": 1, "cost_usd": 1.0, "charts": []}



def _note(*a, **k):
    """TG-READ: the note's lines without their colour / step marks (what each line says)."""
    return "\n".join(FB.unmarked(x) for x in FB.note_text(*a, **k).splitlines())

def _run(coro):
    return asyncio.run(coro)


# ------------------------------------------------------------------ detect
@pytest.mark.parametrize(("res", "kind"), [
    (CREDIT, "no_credit"),
    (BUSY, "rate"),
    ({"ok": False, "note": "AMW vision NIFTY: model call failed (AuthenticationError)."}, "auth"),
    ({"ok": False, "note": "x", "log": ["attempt 1: model call failed: APIConnectionError: Connection error."]}, "unreachable"),
    ({"ok": False, "note": "x", "log": ["attempt 1: model call failed: InternalServerError 529: Overloaded"]}, "rate"),
    ({"ok": False, "note": "x", "log": ["attempt 1: model call failed: NotFoundError 404: model: x"]}, "model"),
    ({"ok": False, "note": "AMW vision NIFTY: the model output could not be read twice."}, None),   # answered: no outage
    ({"ok": False, "note": "AMW vision NIFTY: the model declined the read."}, None),
    (OK, None),
])
def test_the_error_kind_of_a_failed_read(res, kind):
    assert FB.error_kind(res) == kind
    if kind:
        assert FB.plain(kind) in FB.alert_text(kind) and is_clean(FB.alert_text(kind))
    assert FB.TAG == CL.ENGINE_TAG == A.ENGINE_TAG


# ------------------------------------------------------------------ fakes: the engine and Telegram
T0 = datetime(2030, 1, 8, 4, 0, tzinfo=UTC)


def _bars(n, minutes, step=1.0):
    out = []
    for i in range(n):
        start = T0 - timedelta(minutes=minutes * (n - i))
        c = 100.0 + step * i
        out.append(NS(start=start, end=start + timedelta(minutes=minutes), open=c - 0.5, high=c + 1.0, low=c - 1.0, close=c))
    return tuple(out)


READING = {"status": "PRIMARY", "trend": "up", "area": {"side": "demand", "low": 100.0, "high": 110.0}, "invalidation": 90.0,
           "next": [160.0, 175.0], "deciding_level": 140.0, "labels": []}


def _frames(*, signal_side=None, reading=READING, model=FB.PLAN_MODEL, plan_reading=None):
    out = []
    for tf, minutes in (("1d", 1440), ("1h", 60), ("15m", 15), ("5m", 5)):
        bars = _bars(30, minutes)
        r = dict(reading, labels=[{"at": bars[5].end.isoformat(), "price": bars[5].low, "label": "2", "degree": 1},
                                  {"at": bars[10].end.isoformat(), "price": bars[10].high, "label": "3", "degree": 1}])
        draw = [{"concept": "wave", "kind": "polyline", "timeframe": tf, "style": "solid", "label": None, "light_from": None,
                 "points": [{"at": bars[5].end.isoformat(), "price": 104.0}, {"at": bars[10].end.isoformat(), "price": 111.0}]},
                {"concept": "zone_demand", "kind": "box", "timeframe": tf, "style": "solid", "label": "Demand fresh RBR", "light_from": None,
                 "points": [{"at": bars[3].end.isoformat(), "price": 110.0}, {"at": bars[-1].end.isoformat(), "price": 100.0}]}]
        if plan_reading is not None and tf == FB.PLAN_TF:
            r = dict(plan_reading, labels=r["labels"])
        sig = (NS(model_id=model, side=signal_side, bar_end=bars[-1].end, timeframe=tf),) if signal_side and tf == "5m" else ()
        out.append(FB.EngineFrame(tf=tf, bars=bars, as_of=bars[-1].end, drawables=draw, reading=r, signals=sig))
    return out


def _engine(monkeypatch, frames=None, *, seen=None):
    async def ef(s, user, now, tfs=None):
        got = [f for f in (frames if frames is not None else _frames()) if tfs is None or f.tf in tfs]
        if seen is not None:
            seen.append(tuple(tfs or ()))
        return got, (None if got else "no reading"), "5m"

    async def sig_tf(s, tid):
        return "5m"
    monkeypatch.setattr(FB, "engine_frames", ef)
    monkeypatch.setattr(FB, "signal_timeframe", sig_tf)
    monkeypatch.setattr(FB, "RETRY_PAUSE_SECONDS", 0.0)


def _live_plan_levels(P):
    """The private package's plan_levels for the engine answer's shape (q.plans[0], q.plan_invalidation, q.deciding)."""
    def levels(obj):
        q = obj.get("q") or {}
        plans = q.get("plans") or []
        return {"areas": [{"plan": i, "side": p["side"], "low": p["area"]["low"], "high": p["area"]["high"]}
                          for i, p in enumerate(plans)],
                "invalidation": q.get("plan_invalidation"), "deciding": q.get("deciding"),
                "projections": [{"plan": i, "price": p["projections"][0]} for i, p in enumerate(plans) if p.get("projections")],
                "plan_inval": [{"plan": i, "price": p["invalidation"]} for i, p in enumerate(plans)], "levels": [], "trigger": None}
    P.live.plan_levels = levels
    return P


def _albums(monkeypatch):
    posts = []

    class Http:
        def post(self, url, data=None, files=None):
            posts.append((url.rsplit("/", 1)[-1], data, files))
            return type("R", (), {"json": staticmethod(lambda: {"ok": True, "result": []})})()
    real = L._http_send
    monkeypatch.setattr(L, "_http_send", lambda fn, *a, **kw: fn(Http(), *a, **kw) if fn is L._plain_charts else real(fn, *a, **kw))
    return posts


async def _job(mode, **kw):
    async with _session_factory() as s:
        key = await S.enqueue(s, mode, trigger=kw.pop("trigger", "test"), event=kw.pop("event", None), plan_id=None,
                              now=datetime.now(UTC), **kw)
        await s.commit()
    await L.drain(_session_factory)
    return key


def _notes(P):
    return [c[1][2] for c in P.tg.calls if c[0] == "send_note"]


# ------------------------------------------------------------------ credit out -> the engine read of record
def test_credit_out_draws_the_engine_read_sends_one_tagged_album_and_alerts_once(monkeypatch):
    reads = []
    P = _live_plan_levels(fake_private(read_result=CREDIT, reads=reads))
    _runner(monkeypatch, P)
    _engine(monkeypatch)
    posts = _albums(monkeypatch)

    async def go():
        key = await _job("FULL", trigger="08:00 pre-open read")
        async with _session_factory() as s:
            first = (await S.current_plan(s), await FB.state(s), await S.get(s, key))
            lay = await S.layer_of(s, first[0]["id"])
            answer = CL.answer(first[0])
            draw = CL.draw_of(lay["tfs"], "5m")
        await _job("FULL", trigger="owner pressed Re-read now")      # Re-read during the outage reruns the engine read
        async with _session_factory() as s:
            return first, lay, answer, draw, await S.current_plan(s)
    (plan, st, job), lay, answer, draw, again = _run(go())
    assert len(reads) == 2 and all(kw["mode"] == "FULL" for _, kw in reads)   # the AI was tried each time (no cost: calls 0)
    assert plan["source"] == "engine" and plan["json"]["source"] == "engine" and job["status"] == "failed"
    assert st["kind"] == "no_credit" and "credit balance" in st["reason"]
    assert plan["levels"]["areas"] == [{"plan": 0, "side": "buy", "low": 100.0, "high": 110.0}]
    # the chart: the plan layer is tagged, the drawing is the engine's (labels at their bars, wave legs not extended)
    assert answer["source"] == "engine" and answer["tag"] == "ENGINE READ (AI unavailable)"
    assert answer["areas"] == [{"plan": 0, "side": "buyer", "low": 100.0, "high": 110.0}] and answer["invalidation"] == 90.0
    assert set(lay["tfs"]) == {"1d", "1h", "15m", "5m"}
    assert [x["text"] for x in draw["labels"]] == ["2", "3"] and len(draw["lines"]) == 1 and not draw["lines"][0]["extend"]
    assert {z["kind"] for z in draw["zones"]} == {"demand"} and {lv["kind"] for lv in draw["levels"]} == {"invalid", "decides"}
    # Telegram: ONE alert for the outage, then per read one tagged album (4 charts) + one note with the plan buttons
    notes = _notes(P)
    assert sum(n.startswith("AI read not available") for n in notes) == 1
    engine_notes = [n for n in notes if n.startswith(FB.TAG)]
    assert len(engine_notes) == 2 and all(is_clean(n) for n in engine_notes)
    assert "Area (buyer side): 100 - 110" in engine_notes[0] and "Invalidation: 90" in engine_notes[0]
    assert "Next levels: 160 · 175" in engine_notes[0] and "Deciding level: 140" in engine_notes[0]
    assert len(posts) == 2 and all(p[0] == "sendMediaGroup" and len(p[2]) == 4 for p in posts)
    assert json.loads(posts[0][1]["media"])[0]["caption"].startswith(FB.TAG)
    assert all(p[2]["c0"][1][:8] == b"\x89PNG\r\n\x1a\n" for p in posts)          # the real engine chart renderer
    kb = [c[2]["keyboard"] for c in P.tg.calls if c[0] == "send_note" and c[1][2].startswith(FB.TAG)][0]
    assert [b["text"] for b in kb["inline_keyboard"][0]] == [L.BUTTONS[k] for k in ("details", "approve", "correct", "reread")]
    assert again["id"] != plan["id"] and again["source"] == "engine"
    assert not [c for c in P.tg.calls if c[0] == "send_read"]                     # no "read failed" message


def test_a_busy_ai_gets_one_retry_then_the_read_goes_on(monkeypatch):
    seq = [BUSY, OK]
    reads = []
    P = _live_plan_levels(fake_private(reads=reads))
    P.run.read = lambda inst, c, a, **kw: (reads.append(kw), seq.pop(0))[1]
    _runner(monkeypatch, P)
    _engine(monkeypatch)

    async def go():
        await _job("FULL")
        async with _session_factory() as s:
            return await S.current_plan(s), await FB.state(s)
    plan, st = _run(go())
    assert len(reads) == 2 and st is None and "source" not in plan                # the vision read, no outage
    assert [c[0] for c in P.tg.calls] == ["send_read"]


def test_a_busy_ai_twice_falls_back_to_the_engine_read(monkeypatch):
    reads = []
    P = _live_plan_levels(fake_private(read_result=BUSY, reads=reads))
    _runner(monkeypatch, P)
    _engine(monkeypatch)
    _albums(monkeypatch)

    async def go():
        await _job("FULL")
        async with _session_factory() as s:
            return await S.current_plan(s), await FB.state(s)
    plan, st = _run(go())
    assert len(reads) == 2 and plan["source"] == "engine" and st["kind"] == "rate"


def test_no_ai_key_is_an_outage_too(monkeypatch):
    reads = []
    P = _live_plan_levels(fake_private(reads=reads))
    _runner(monkeypatch, P)

    async def ctx(s, now):
        return NS(id=1, tenant_id=424242), object(), None, "the owner has no Anthropic key connected (AI settings)"
    monkeypatch.setattr("app.amw_vision.proof._context", ctx)
    _engine(monkeypatch)
    _albums(monkeypatch)

    async def go():
        await _job("FULL")
        async with _session_factory() as s:
            return await S.current_plan(s), await FB.state(s)
    plan, st = _run(go())
    assert reads == [] and plan["source"] == "engine" and st["kind"] == "auth"


# ------------------------------------------------------------------ during the outage / recovery
async def _outage(kind="no_credit", **extra):
    async with _session_factory() as s:
        await FB.begin(s, kind, "credit balance is too low", datetime.now(UTC))
        if extra:
            await S.put(s, FB.STATE_KEY, {**await FB.state(s), **extra})
        await s.commit()


def test_during_the_outage_revise_and_local_try_a_full_read_and_check_uses_the_engine(monkeypatch):
    reads, checks = [], []
    P = _live_plan_levels(fake_private(read_result=CREDIT, reads=reads))
    _runner(monkeypatch, P)
    _engine(monkeypatch)
    _albums(monkeypatch)

    async def check(s, P_, **kw):
        checks.append(kw["job"]["mode"])
        await S.finish(s, kw["key"], "done")
        await s.commit()
        return "done"
    monkeypatch.setattr(FB, "engine_check", check)

    async def go():
        await _outage()
        async with _session_factory() as s:
            await S.save_plan(s, obj={}, mode="FULL", levels={}, ref_close=None, now=datetime.now(UTC), source="engine")
            await s.commit()
        await _job("CHECK", event="e")
        await _job("REVISE", correction_key="corr:1")
        async with _session_factory() as s:
            return await FB.state(s)
    st = _run(go())
    assert checks == ["CHECK"]                                   # no AI call for the entry check
    assert [kw["mode"] for _, kw in reads] == ["FULL"]          # D3: the REVISE became a FULL read of the AI
    assert st["revise"] == "corr:1"                              # its correction waits for the AI
    assert sum(n.startswith("AI read not available") for n in _notes(P)) == 0   # the outage was already told


def test_recovery_sends_one_back_line_and_queues_the_saved_revise(monkeypatch):
    reads = []
    P = _live_plan_levels(fake_private(read_result=dict(OK), reads=reads))
    _runner(monkeypatch, P)

    async def go():
        await _outage(revise="corr:7")
        async with _session_factory() as s:
            await S.save_plan(s, obj={}, mode="FULL", levels={}, ref_close=None, now=datetime.now(UTC), source="engine")
            await s.commit()
        await _job("FULL")
        async with _session_factory() as s:
            return await FB.state(s), await S.current_plan(s), [v for _, v in await S.rows(s, "q:")]
    st, plan, queue = _run(go())
    assert st is None and "source" not in plan                                    # the FULL vision read is of record again
    notes = _notes(P)
    assert sum(n.startswith("AI read is back") for n in notes) == 1
    assert "REVISE read queued" in [n for n in notes if n.startswith("AI read is back")][0]
    assert len(reads) == 2 and reads[1][1]["mode"] == "REVISE"                   # the saved correction ran after it
    assert any(q["mode"] == "REVISE" and q["correction"] == "corr:7" for q in queue)


def test_a_correction_during_the_outage_is_saved_and_its_revise_waits(monkeypatch):
    from tests.test_amw_vision_live import _owner
    P = fake_private()
    _owner(monkeypatch, P)
    sent = []

    async def here(*a, **kw):
        return True

    async def reply(cfg, chat, text, client, parse_mode=None):
        sent.append(text)
    monkeypatch.setattr(I, "_owner_here", here)
    monkeypatch.setattr("app.telegram_inbound.service.reply", reply)

    async def go():
        await _outage()
        now = datetime.now(UTC)
        async with _session_factory() as s:
            await S.put(s, "await", {"plan_id": "p1", "until": (now + timedelta(minutes=5)).isoformat()})
            await s.commit()
        async with _session_factory() as s:
            await I.on_message(s, NS(id=424242), NS(chat_id="111"), {"text": "wave 4 ends lower"}, "111", "9", now=now)
        async with _session_factory() as s:
            return await FB.state(s), [v for _, v in await S.rows(s, "q:")], [v for _, v in await S.rows(s, "corr:")]
    st, queue, corr = _run(go())
    assert corr and corr[0]["text"] == "wave 4 ends lower" and st["revise"]
    assert queue == []                                                            # no REVISE while the AI is out
    assert sent[0].startswith("Correction saved - it will be used by the next AI read")


def test_the_15m_reading_is_the_plan_of_record_with_its_ready_wait_words(monkeypatch):
    pending = "Trend: EW up; WAIT: price has not reached the area; no commitment candle closing up out of the area yet"
    plan15 = {**READING, "area": {"side": "demand", "low": 101.0, "high": 104.0}, "pending": pending}
    P = _live_plan_levels(fake_private(read_result=CREDIT))
    _runner(monkeypatch, P)
    _engine(monkeypatch, _frames(plan_reading=plan15))
    _albums(monkeypatch)

    async def go():
        await _job("FULL", trigger="08:00 pre-open read")
        async with _session_factory() as s:
            return await S.current_plan(s)
    plan = _run(go())
    assert plan["json"]["engine"]["timeframe"] == "15m"
    assert plan["levels"]["areas"] == [{"plan": 0, "side": "buy", "low": 101.0, "high": 104.0}]
    (note,) = ["\n".join(FB.unmarked(x) for x in n.splitlines()) for n in _notes(P) if n.startswith(FB.TAG)]
    assert "Read of record: AMW A1 engine, 15 min" in note and "Plan (15 min): WAIT" in note
    assert "Missing: price has not reached the area\nMissing: no commitment candle closing up out of the area yet" in note
    assert is_clean(note)


def test_details_of_an_engine_plan_is_its_note(monkeypatch):
    async def go():
        async with _session_factory() as s:
            obj = FB.engine_answer(READING, tf="5m", as_of=T0, last=105.0)
            plan = await S.save_plan(s, obj=obj, mode="FULL", levels={}, ref_close=None, now=T0, source="engine")
            await s.commit()
            return await I.details_text(s, plan["id"])
    text = _run(go())
    assert text.startswith(FB.TAG) and "Area (buyer side): 100 - 110" in text


# ------------------------------------------------------------------ the engine entry check
def _check_env(monkeypatch, frames, raw=None):
    P = _live_plan_levels(fake_private())
    _runner(monkeypatch, P)
    seen = []
    _engine(monkeypatch, frames, seen=seen)
    calls = []

    async def on_check(s, user, **kw):
        calls.append(kw)
        return ["ENTRY placed vision trade NIFTY 2030-01-09 (PAPER, ENGINE READ (AI unavailable)): Bull Put Spread"]

    async def expiry(s, now, cutoff):
        return ("NIFTY", date(2030, 1, 9))

    async def adapter(s, tid, now):
        return None

    async def saved(user, s):
        return {}

    async def stored(s, tid):
        return raw or {}
    monkeypatch.setattr(A, "on_check", on_check)
    monkeypatch.setattr(A, "chosen_expiry", expiry)
    monkeypatch.setattr(L, "owner_adapter", adapter)
    monkeypatch.setattr("app.me.trade_settings.saved_values", saved)
    monkeypatch.setattr("app.amw_a1.chart.stored_settings", stored)
    return P, calls, seen


def _engine_plan_then(event, now):
    async def go():
        await _outage()
        async with _session_factory() as s:
            obj = FB.engine_answer(READING, tf="5m", as_of=T0, last=105.0)
            await S.save_plan(s, obj=obj, mode="FULL", now=T0, ref_close=105.0, source="engine",
                              levels={"areas": [{"plan": 0, "side": "buy", "low": 100.0, "high": 110.0}]})
            await s.commit()
            key = await S.enqueue(s, "CHECK", trigger="t", event=event, plan_id=None, now=now)
            await s.commit()
        async with _session_factory() as s:
            job = await S.claim_next(s)
            await s.commit()
        return await L.run_job(_session_factory, job[0], job[1], now=now), key
    return go()


def test_the_engine_signal_on_the_plan_side_is_a_paper_trade_now_through_the_auto_trade(monkeypatch):
    P, calls, seen = _check_env(monkeypatch, _frames(signal_side="buyer"))
    status, _ = _run(_engine_plan_then("e", T0 + timedelta(seconds=30)))
    (kw,) = calls
    # PAR-D4: the 5 min read is the trigger only; the answer is the 15 min plan of record read at that moment
    assert status == "done" and seen == [("5m",), ("15m",)] and kw["source"] == "engine"
    assert kw["answer"]["decision"]["action"] == "TRADE_NOW" and kw["answer"]["q"]["plans"][0]["side"] == "buy"
    assert kw["answer"]["q"]["plans"][0]["Q4_status"] == "READY" and kw["choice"] == ("NIFTY", date(2030, 1, 9))
    assert kw["answer"]["engine"]["timeframe"] == "15m"
    (n,) = _notes(P)
    assert n.startswith("ENTRY placed") and "ENGINE READ" in n


def test_the_trade_answer_is_the_15m_plan_not_the_5m_read(monkeypatch):
    plan15 = {**READING, "area": {"side": "demand", "low": 101.0, "high": 104.0}, "invalidation": 95.0, "next": [150.0]}
    P, calls, _ = _check_env(monkeypatch, _frames(signal_side="buyer", plan_reading=plan15))
    _run(_engine_plan_then("e", T0 + timedelta(seconds=30)))
    (kw,) = calls
    p = kw["answer"]["q"]["plans"][0]
    assert (p["area"], p["invalidation"], p["projections"]) == ({"low": 101.0, "high": 104.0}, 95.0, [150.0])


def test_only_the_plan_ready_signal_is_the_trigger(monkeypatch):
    P, calls, seen = _check_env(monkeypatch, _frames(signal_side="buyer", model="amw_a1.setup_confirmed"))
    _run(_engine_plan_then("e", T0 + timedelta(seconds=30)))
    assert calls == [] and seen == [("5m",)]
    assert _notes(P)[0].startswith(f"{FB.TAG}\nCHECK: no engine signal on the plan side on the last closed 5 min bar")


def test_a_ready_signal_whose_15m_plan_turned_side_is_not_traded(monkeypatch):
    turned = {**READING, "area": {"side": "supply", "low": 120.0, "high": 125.0}}
    P, calls, _ = _check_env(monkeypatch, _frames(signal_side="buyer", plan_reading=turned))
    _run(_engine_plan_then("e", T0 + timedelta(seconds=30)))
    assert calls == [] and "15 min engine read changed side" in _notes(P)[0]


@pytest.mark.parametrize("side", [None, "seller"])
def test_no_signal_or_the_other_side_waits_quietly_on_the_tick_and_in_one_line_when_asked(monkeypatch, side):
    P, calls, _ = _check_env(monkeypatch, _frames(signal_side=side))
    _run(_engine_plan_then(FB.ENGINE_EVENT, T0 + timedelta(seconds=30)))
    assert calls == [] and _notes(P) == []                       # the per-bar engine check says nothing on a wait
    _run(_engine_plan_then("e", T0 + timedelta(seconds=30)))
    assert calls == [] and _notes(P)[0].startswith(f"{FB.TAG}\nCHECK: no engine signal on the plan side")


def test_a_late_engine_signal_is_not_traded(monkeypatch):
    P, calls, _ = _check_env(monkeypatch, _frames(signal_side="buyer"))
    _run(_engine_plan_then("e", T0 + timedelta(hours=1)))       # the runner's own grace (delay + grace + slack) passed
    assert calls == []


def test_the_engine_tick_queues_one_check_per_closed_bar_only_during_the_outage(monkeypatch):
    from tests.test_amw_vision_live import bars, ist
    _engine(monkeypatch)

    async def go():
        async with _session_factory() as s:
            plan = await S.save_plan(s, obj={}, mode="FULL", levels={}, ref_close=None, now=T0, source="engine")
            await s.commit()
            b = bars((9, 15), [100.0] * 12, day=8)
            off = await FB.engine_tick(s, 1, plan, b, ist(9, 27, day=8))
            await _outage()
            one = await FB.engine_tick(s, 1, plan, b, ist(9, 27, day=8))
            again = await FB.engine_tick(s, 1, plan, b, ist(9, 27, day=8))
            q = [v for _, v in await S.rows(s, "q:")]
            return off, one, again, q
    off, one, again, q = _run(go())
    assert (off, one, again) == (None, "engine", None)
    assert [(x["mode"], x["event"]) for x in q] == [("CHECK", FB.ENGINE_EVENT)]


def test_the_engine_tick_follows_the_5m_trigger_even_with_a_15m_signal_timeframe(monkeypatch):
    from tests.test_amw_vision_live import bars, ist
    _engine(monkeypatch)

    async def sig_15m(s, tid):
        return "15m"
    monkeypatch.setattr(FB, "signal_timeframe", sig_15m)

    async def go():
        async with _session_factory() as s:
            plan = await S.save_plan(s, obj={}, mode="FULL", levels={}, ref_close=None, now=T0, source="engine")
            await s.commit()
            await _outage()
            b = bars((9, 15), [100.0] * 12, day=8)                  # 9:15-9:26: a 5 min bar closed, no 15 min bar yet
            return await FB.engine_tick(s, 1, plan, b, ist(9, 27, day=8))
    assert _run(go()) == "engine"


# ------------------------------------------------------------------ the auto-trade with source engine: PAPER only
def test_an_engine_trade_now_places_paper_even_with_vision_mode_live(monkeypatch):
    from app.db.models import TradeRecord, User
    from app.option_fit import panel as PN
    from app.option_fit.fit import ReadLevels
    from tests.test_amw_vision_auto import NOW, _fakes
    from tests.test_contract_rules import _load_master
    from tests.test_multileg import _OptionBroker
    from tests.test_trading_worker import _tenant
    _load_master()
    _fakes(monkeypatch, live_switch_on=True)

    async def compute(session, tenant_id, symbol, now, answer=None, expiry=None):
        row = {"structure": "Bull Put Spread", "metrics": {"net_per_lot": 30.0, "max_loss_per_lot": 70.0},
               "legs": [{"direction": "SELL", "premium": 60.0}, {"direction": "BUY", "premium": 30.0}]}
        return PN.Computed(symbol=symbol, result={"view": {"direction": "up"}, "structures": [row], "left_out": []},
                           cross={"method_ok": False, "approve": "option_fit_top", "approve_structure": "Bull Put Spread"},
                           chain={}, stored_at=now, levels=ReadLevels(invalidation=90.0, projection=160.0))
    monkeypatch.setattr(PN, "compute", compute)
    t = _tenant("vision-engine-paper@example.com", with_credentials=False)
    answer = FB.engine_answer(READING, tf="5m", as_of=NOW, last=105.0, trade_now=True)

    async def go():
        async with _session_factory() as s:
            user = await s.get(User, t["user_id"])
            plan = await S.save_plan(s, obj=answer, mode="FULL", levels={}, ref_close=None, now=NOW, source="engine")
            lines = await A.on_check(s, user, answer=answer, plan=plan, raw_settings={"vision": {"auto": {"mode": "LIVE"}}},
                                     choice=("NIFTY", date(2026, 10, 1)), lots=1, now=NOW, quotes=_OptionBroker(),
                                     job_key="q:engine", source="engine")
            await s.commit()
            return lines, list(await s.scalars(select(TradeRecord).where(TradeRecord.tenant_id == t["tenant_id"])))
    lines, trades = _run(go())
    (line,) = lines
    assert line.startswith("ENTRY placed vision trade NIFTY 2026-10-01 (PAPER, ENGINE READ (AI unavailable)): Bull Put Spread"), line
    assert trades and {x.mode for x in trades} == {"PAPER"}                      # never LIVE from an engine read
    assert {json.loads(x.group_meta)["read_source"] for x in trades} == {"engine"}


def test_an_engine_trade_now_without_a_credit_structure_is_refused(monkeypatch):
    from app.db.models import User
    from app.option_fit import panel as PN
    from tests.test_amw_vision_auto import NOW
    from tests.test_trading_worker import _tenant

    async def compute(session, tenant_id, symbol, now, answer=None, expiry=None):
        row = {"structure": "Long Call", "metrics": {"net_per_lot": -40.0}, "legs": [{"direction": "BUY", "premium": 40.0}]}
        return PN.Computed(symbol=symbol, result={"view": {"direction": "up"}, "structures": [row], "left_out": []},
                           cross={"approve_structure": "Long Call"}, chain={}, stored_at=now)
    monkeypatch.setattr(PN, "compute", compute)
    t = _tenant("vision-engine-refused@example.com", with_credentials=False)
    answer = FB.engine_answer(READING, tf="5m", as_of=NOW, last=105.0, trade_now=True)

    async def go():
        async with _session_factory() as s:
            user = await s.get(User, t["user_id"])
            plan = await S.save_plan(s, obj=answer, mode="FULL", levels={}, ref_close=None, now=NOW, source="engine")
            return await A.on_check(s, user, answer=answer, plan=plan, raw_settings={}, choice=("NIFTY", date(2026, 10, 1)),
                                    lots=1, now=NOW, job_key="q:x", source="engine")
    (line,) = _run(go())
    assert line.startswith("REFUSED vision trade NIFTY 2026-10-01 (PAPER, ENGINE READ (AI unavailable)): 'Long Call' is not")


def test_an_engine_reading_without_an_area_has_no_plan_and_no_trade():
    obj = FB.engine_answer({"status": "NONE", "trend": "range"}, tf="5m", as_of=T0, last=100.0, trade_now=True)
    assert obj["q"]["plans"] == [] and obj["decision"]["action"] == "WAIT"
    assert "Area: none on the engine read" in _note(obj, [], label="", kind="no_credit")


def test_engine_frames_reads_each_vision_timeframe_the_engine_counts_on_without_the_bot_switch(monkeypatch):
    from app.amw_a1 import chart as C
    from app.amw_a1 import loader
    from app.engine_provider.contract import INTERFACE_VERSION, EngineResult
    from app.workers import engine_runner as R
    built = []

    class Engine:
        timeframes = ("1d", "15m", "5m")

        def read(self, request):
            return EngineResult(interface=INTERFACE_VERSION, version="t", data_problems=("missing_1h",))

    async def build(s, user, cfg, watch, have, tf, now):
        built.append((watch.name, tf, tuple(have), dict(cfg.engine_settings)))
        bars = _bars(5, 5)
        return NS(as_of=bars[-1].end, frames={tf: NS(bars=bars)}), ()

    async def settings(s, user):
        return R.RunnerSettings(tenant_id=1, user_id=1, symbols=(), signal_timeframe="15m", engine_settings={"rsi_period": 14})

    async def bot_off(s, tid):
        return False                                     # D1: the outage lifts the bot switch for this read
    monkeypatch.setattr(loader, "load", lambda: Engine())
    monkeypatch.setattr(C, "build", build)
    monkeypatch.setattr(C, "runner_settings", settings)
    monkeypatch.setattr(C, "bot_on", bot_off)
    frames, problem, sig = _run(FB.engine_frames(None, NS(id=1, tenant_id=1), T0))
    assert problem is None and sig == "15m" and [f.tf for f in frames] == ["1d", "15m", "5m"]   # 1h: not an engine timeframe
    assert [b[:2] for b in built] == [("NIFTY", "1d"), ("NIFTY", "15m"), ("NIFTY", "5m")]
    assert all(f.signals == () and len(f.bars) == 5 for f in frames)             # a data problem: no signal is acted on
    # PAR-D1 / D5: every engine read asks for the plan drawables and the plan READY signal, his own settings kept
    assert all(b[3] == {"rsi_period": 14, "drawables": "plan", "plan_signals": True} for b in built)
    assert all(f.plan for f in frames)
    monkeypatch.setattr(loader, "load", lambda: None)
    assert _run(FB.engine_frames(None, NS(id=1, tenant_id=1), T0))[1] == "the AMW A1 engine is not installed"


def test_the_engine_note_carries_the_engine_review_line_of_the_read_of_record():
    """AMW-SELFREVIEW: the read of record's own review line is in the note in user words (no item ids), after the plan
    status; none without it."""
    obj = FB.engine_answer({"status": "NONE", "trend": "up", "pending": "WAIT: no area",
                            "review_note": "Review: FIX - R9 trend note 1D; R9 trend note 15m"},
                           tf="15m", as_of=T0, last=100.0)
    lines = _note(obj, [], label="", kind="no_credit").splitlines()
    assert "Review: FIX (2 fixed)" in lines and not any("R9" in x for x in lines)
    assert lines.index("Review: FIX (2 fixed)") > lines.index("Plan (15 min): WAIT")
    assert [FB.review_words(x) for x in ("Review: PASS", "Review: FIX", "Review: not run", None)] == \
        ["Review: PASS", "Review: FIX", None, None]
    # REV-DRAW (owner 16 Dec, REV-Q2): a review whose only fix reworded a note says so
    assert FB.review_words("Review: PASS (note reworded)") == "Review: PASS (note reworded)"
    plain = FB.engine_answer({"status": "NONE", "trend": "up"}, tf="15m", as_of=T0, last=100.0)
    assert not any(x.startswith("Review:") for x in _note(plain, [], label="", kind="no_credit").splitlines())


def test_amw_check_the_engine_note_names_only_the_failing_checklist_items_and_plan_b_on_its_own_line():
    """AMW-CHECK (CHK-Q2..Q3): one checklist line naming only the failing items by short step name, plan B on its own
    READY / WAIT line (never in the plan A lines, PAPER only); nothing without them; a line with a call word is dropped."""
    reading = {"status": "PRIMARY", "trend": "up", "pending": "WAIT: weakening",
               "checklist": [{"id": "C1", "state": "pass", "text": "x"}, {"id": "C14", "state": "fail", "text": ""},
                             {"id": "C15", "state": "fail", "text": "y"}, {"id": "C21", "state": "na", "text": "z"}],
               "plan_b": {"setup": "S6", "side": "down", "state": "WAIT", "trigger": 104.0, "invalidation": 112.0,
                          "projections": [98.0], "missing": ["weakening", "commitment candle"]}}
    obj = FB.engine_answer(reading, tf="15m", as_of=T0, last=100.0)
    assert obj["q"]["plans"] == [] and obj["engine"]["plan_b"]["setup"] == "S6"   # plan B is never plan A
    lines = _note(obj, [], label="", kind="no_credit").splitlines()
    assert "Checklist: 1 of 3 pass · open: C14 weakening, C15 commitment candle" in lines
    b = "Counter-trend (book setup S6): WAIT - missing weakening, commitment candle · Invalidation 112 · Next levels 98 · PAPER only"
    assert b in lines and "104" not in b
    assert FB.plan_b_line({"setup": "S2", "side": "up", "state": "READY", "missing": ["x"]}) == \
        "Counter-trend (book setup S2): READY · PAPER only"
    assert FB.checklist_line([{"id": "C1", "state": "pass"}]) == "Checklist: 1 of 1 pass"
    assert FB.checklist_line(None) is None and FB.plan_b_line(None) is None and FB.plan_b_line({"state": "GO"}) is None
    plain = _note(FB.engine_answer({"status": "NONE", "trend": "up"}, tf="15m", as_of=T0, last=100.0), [], label="",
                         kind="no_credit")
    assert "Checklist" not in plain and "Counter-trend" not in plain
    dirty = FB.engine_answer({**reading, "plan_b": {**reading["plan_b"], "missing": ["sell signal"]}}, tf="15m", as_of=T0,
                             last=100.0)
    assert "Counter-trend" not in _note(dirty, [], label="", kind="no_credit")


# ------------------------------------------------------------------ AMW-TG (MAP-Q9): the trend word and each timeframe's structure
def _kp(prices, minutes=5):
    return [{"at": (T0 - timedelta(minutes=minutes * (10 - k))).isoformat(), "price": p} for k, p in enumerate(prices)]


@pytest.mark.parametrize("highs,lows,words", [
    ((100.0, 104.0), (95.0, 98.0), "higher highs / higher lows"),
    ((104.0, 100.0), (98.0, 95.0), "lower highs / lower lows"),
    ((100.0, 104.0), (98.0, 95.0), "range"),
    ((100.0, 100.0), (95.0, 98.0), "range"),                   # an equal high is not higher: a plain comparison
    ((100.0,), (95.0, 98.0), "no structure yet"),
    ((), (), "no structure yet"),
])
def test_structure_words_come_from_the_last_two_own_highs_and_lows(highs, lows, words):
    assert FB.structure_words({"key_highs": _kp(highs), "key_lows": _kp(lows)}) == words


def test_structure_words_use_the_last_two_in_time_order_and_no_reading_has_none():
    # three highs given out of time order: the last two in time (102 then 99) are lower, the lows too
    first, second, third = _kp((110.0, 102.0, 99.0))
    highs = [third, first, second]
    assert FB.structure_words({"key_highs": highs, "key_lows": _kp((97.0, 96.0, 94.0))}) == "lower highs / lower lows"
    assert FB.structure_words(None) == "no structure yet"


def test_the_note_names_the_top_count_trend_once_and_each_timeframe_own_structure():
    up, down = {"key_highs": _kp((100.0, 104.0)), "key_lows": _kp((95.0, 98.0))}, \
        {"key_highs": _kp((104.0, 100.0)), "key_lows": _kp((98.0, 95.0))}
    r15 = {**READING, "context": {"timeframe": "1d", "pattern": None, "leg": None}, **up}
    frames = [replace(f, reading={**READING, **(down if f.tf == "5m" else up)} if f.tf != "15m" else r15)
              for f in _frames()]
    frames = [replace(f, reading={**f.reading, "key_highs": []}) if f.tf == "1h" else f for f in frames]
    obj = FB.engine_answer(r15, tf="15m", as_of=T0, last=120.0)
    lines = _note(obj, frames, label="", kind="no_credit").splitlines()
    assert "Trend (Daily count): up" in lines and "Trend: up" not in lines
    assert ["Daily: higher highs / higher lows", "1 hour: no structure yet", "15 min: higher highs / higher lows",
            "5 min: lower highs / lower lows"] == [x for x in lines if x.split(":")[0] in ("Daily", "1 hour", "15 min", "5 min")]
    assert not any(x.startswith("Other timeframes") for x in lines)
    own = _note(FB.engine_answer(READING, tf="15m", as_of=T0, last=120.0), frames[:1], label="", kind=None)
    assert "Trend (15 min count): up" in own.splitlines()                     # no context: the frame's own timeframe


def test_the_note_names_each_timeframes_count_and_never_leaves_one_silent():
    """ENG-COUNT R1 / R4: one "Count (<timeframe>): ..." line per timeframe from the engine's count line; a timeframe
    without one says UNVERIFIED (never a silent blank)."""
    frames = [FB.EngineFrame(tf="1d", reading={"count_note": "Count: double three · removed: impulse (R-I3 broken)"}),
              FB.EngineFrame(tf="15m", reading={"count_note": "Count: double three · forming wave: double three (w) (x) (y)"}),
              FB.EngineFrame(tf="5m", reading={})]
    assert FB.count_lines(frames) == ["Count (Daily): double three · removed: impulse (R-I3 broken)",
                                      "Count (15 min): double three · forming wave: double three (w) (x) (y)",
                                      "Count (5 min): UNVERIFIED - no count line from the engine"]
    obj = FB.engine_answer({"status": "PRIMARY", "trend": "up"}, tf="15m", as_of=T0, last=100.0)
    lines = _note(obj, frames, label="", kind="no_credit").splitlines()
    assert "Count (Daily): double three · removed: impulse (R-I3 broken)" in lines
