"""AMW-BOT B8 (owner 4 Dec: "Amw A1 1day, 1 hr, 15 minute chart telegram war aale pahijet, vision AI, through").

* each new AMW A1 signal queues ONE `amw_charts` row for the bot's user (his Vision + Telegram on), never twice, never
  for an old signal;
* the row sends three charts (Daily, 1H, 15M) with the AMW drawing, each read by Vision on his key; the bot's own entry /
  stop / target shapes are not drawn; the AI's reading drops digits and withholds call words;
* without a key the charts still go, with the plain reason;
* the drain routes the kind to it; nothing here touches an order.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

from app.ai import byok
from app.ai import vision_audit as VA
from app.amw_a1 import chart
from app.amw_a1 import vision as V
from app.db.models import RuntimeCounterRecord, User, VisionReportRecord
from app.workers.amw_a1_bot import DEDUPE
from tests.test_auth_api import _session_factory, client  # noqa: F401 - fixture
from tests.test_m72_pr1a_safety import _org


def _run(coro):
    return asyncio.run(coro)


NOW = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)


def _d(concept, kind, prices, label=None, minutes=(0, 60)):
    return {"concept": concept, "kind": kind, "timeframe": "15m", "style": None, "light_from": None, "label": label,
            "points": [{"at": (NOW - timedelta(hours=5) + timedelta(minutes=m)).isoformat(), "price": p}
                       for m, p in zip(minutes, prices)]}


DRAWABLES = [
    _d("zone_demand", "box", [100.0, 104.0]),
    _d("wave", "polyline", [101.0, 110.0, 105.0], minutes=(0, 30, 60)),
    _d("wave", "label", [110.0], "3?", minutes=(30,)),
    _d("setup", "box", [104.0, 107.0], "Setup"),
    _d("fib", "level", [106.2], "0.618", minutes=(0,)),
    _d("trade_entry", "level", [106.0], "Entry", minutes=(0,)),
    _d("trade_stop", "level", [99.0], "Stop", minutes=(0,)),
    _d("trade_target", "level", [120.0], "Target", minutes=(0,)),
]


def _frame():
    idx = pd.date_range(NOW - timedelta(hours=6), periods=24, freq="15min", tz="UTC")
    base = [100 + (i % 8) for i in range(24)]
    return pd.DataFrame({"open": base, "high": [b + 2 for b in base], "low": [b - 2 for b in base], "close": [b + 1 for b in base],
                         "volume": [0] * 24}, index=idx)


def test_the_drawing_maps_to_the_renderer_without_the_trade_shapes():
    areas, drawings = V.drawings_of(DRAWABLES, None)
    assert areas == [{"low": 100.0, "high": 104.0, "label": "", "role": "demand"}]
    kinds = [d["kind"] for d in drawings]
    assert kinds.count("trendline") == 2 and "rectangle" in kinds and kinds.count("hline") == 1     # the fib level only
    texts = [d["text"] for d in drawings if d["kind"] == "text"]
    assert "3?" in texts and "Setup" in texts and "0.618" in texts
    assert not {"Entry", "Stop", "Target"} & set(texts)
    assert all(d["anchors"][0].get("p") not in (106.0, 99.0, 120.0) for d in drawings if d["kind"] == "hline")


def test_the_chart_is_a_png():
    from app.bot_vision.drawables import bars_of
    png = V.render(bars_of(_frame()), DRAWABLES, tf="15m", title="AMW A1 · NIFTY 15M · Vision")
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 5000


def test_the_answer_keeps_structure_words_only():
    good = V.parse('{"verdict": "agree", "reading": "Wave 3 is extending from the buyer area 24100.", "note": ""}')
    assert good["verdict"] == "✅" and "24100" not in good["reading"] and "Wave" in good["reading"]
    called = V.parse('{"verdict": "unsure", "reading": "Buy near the area.", "note": "target above"}')
    assert called["verdict"] == "⚠️" and called["reading"] == "(withheld)" and called["note"] == "(withheld)"
    assert V.parse("not json") is None and V.parse('{"verdict": "maybe"}') is None
    cap = V.caption("NIFTY", "1h", good, None)
    assert cap.startswith("AMW A1 · NIFTY 1H · Vision ✅") and len(cap) <= VA.CAPTION_MAX
    assert V.caption("NIFTY", "1d", None, byok.REASON_NO_KEY).endswith(byok.REASON_NO_KEY)


@pytest.fixture
def owner():
    tenant, uid, _ = _org(f"amwv-{uuid.uuid4().hex[:8]}")

    async def get():
        async with _session_factory() as s:
            return await s.get(User, uid)
    return _run(get())


def _signal(tenant: int, written: datetime, key: str):
    async def go():
        async with _session_factory() as s:
            row = RuntimeCounterRecord(name=DEDUPE, key=key, value=json.dumps(
                {"tenant_id": tenant, "symbol": "NIFTY", "shown": "NIFTY", "exchange": "NSE", "timeframe": "15m"}))
            s.add(row)
            await s.flush()
            row.updated_at = written
            await s.commit()
    _run(go())


def _rows(uid):
    async def go():
        async with _session_factory() as s:
            from sqlalchemy import select
            return list(await s.scalars(select(VisionReportRecord).where(VisionReportRecord.user_id == uid)))
    return _run(go())


def test_shadow_queues_nothing_for_telegram(owner, monkeypatch):
    """Owner G0 round 2b: the coded engine stays in shadow - stored, not sent."""
    assert V.SHADOW is True

    async def on(session, tenant_id):
        return True

    async def runner(session, tenant_id):
        return owner.id

    async def wants(session, user):
        return True

    monkeypatch.setattr(chart, "bot_on", on)
    monkeypatch.setattr(V, "_runner_user", runner)
    monkeypatch.setattr(V, "wants", wants)
    now = datetime.now(UTC)
    key = f"{uuid.uuid4().hex[:8]}:shadow"
    _signal(owner.tenant_id, now - timedelta(minutes=1), key)

    async def enqueue():
        async with _session_factory() as s:
            return await V.enqueue_signals(s, now)
    assert _run(enqueue()) == 0
    assert V.subject_key(key) not in {r.subject_key for r in _rows(owner.id)}


def test_each_new_signal_queues_one_row_for_the_bot_user(owner, monkeypatch):
    monkeypatch.setattr(V, "SHADOW", False)          # the queueing itself, for the day the owner switches sends on
    async def on(session, tenant_id):
        return tenant_id == owner.tenant_id

    async def runner(session, tenant_id):
        return owner.id

    async def wants(session, user):
        return user.id == owner.id

    monkeypatch.setattr(chart, "bot_on", on)
    monkeypatch.setattr(V, "_runner_user", runner)
    monkeypatch.setattr(V, "wants", wants)
    now = datetime.now(UTC)
    tag = uuid.uuid4().hex[:8]
    _signal(owner.tenant_id, now - timedelta(minutes=2), f"{tag}:new")
    _signal(owner.tenant_id, now - V.FRESH_FOR - timedelta(minutes=5), f"{tag}:old")      # an old signal: never queued

    async def enqueue():
        async with _session_factory() as s:
            return await V.enqueue_signals(s, now)
    assert _run(enqueue()) >= 1
    mine = [r for r in _rows(owner.id) if r.subject_kind == V.KIND]
    assert [r.subject_key for r in mine] == [V.subject_key(f"{tag}:new")] and mine[0].symbol == "NIFTY"
    _run(enqueue())
    assert len([r for r in _rows(owner.id) if r.subject_kind == V.KIND]) == 1             # never twice


def _row(owner, created):
    async def go():
        async with _session_factory() as s:
            row = VisionReportRecord(tenant_id=owner.tenant_id, user_id=owner.id, subject_kind=V.KIND,
                                     subject_key=f"amw:test-{uuid.uuid4().hex[:8]}", symbol="NIFTY", exchange="NSE",
                                     timeframe="1d,1h,15m", status=VA.STATUS_RUNNING)
            s.add(row)
            await s.flush()
            row.created_at = created
            await s.commit()
            return row.id
    return _run(go())


def _audit(owner, monkeypatch, *, provider, answer='{"verdict": "agree", "reading": "Wave 3 extends from the buyer area."}',
           layers=None):
    sent: list[tuple[str, bytes]] = []
    calls: list[str] = []

    async def prefs(session, user):
        return SimpleNamespace(enabled=True, channel_telegram=True)

    async def keys(session, user):
        return []

    async def allowed(session, uid, prov, now=None, estimate_usd=0.0):
        return True, None

    async def call(session, row, user, prov, model, ctx, png, **kw):
        calls.append(kw["user_text"])
        assert kw["system"] == V.SYSTEM and png[:4] == b"\x89PNG"
        return answer, None, 0.01

    async def deliver(session, row, user, p, png, caption, telegram):
        sent.append((caption, png))
        row.telegram_status = "sent"

    monkeypatch.setattr(byok, "get_prefs", prefs)
    monkeypatch.setattr(byok, "list_keys", keys)
    monkeypatch.setattr(byok, "active_provider", lambda p, k: provider)
    monkeypatch.setattr(byok, "effective_model", lambda k, p: "model-x")
    monkeypatch.setattr(byok, "byok_allowed", allowed)
    monkeypatch.setattr(VA, "_call_provider", call)
    monkeypatch.setattr(VA, "_deliver_telegram", deliver)
    rid = _row(owner, datetime.now(UTC))
    layer = chart.answer(on=True, tf="15m", as_of=NOW.isoformat(), drawables=DRAWABLES)

    async def go():
        async with _session_factory() as s:
            row = await s.get(VisionReportRecord, rid)
            await V.audit(s, row, now=datetime.now(UTC), frames={tf: _frame() for tf in V.TIMEFRAMES},
                          layers=layers or {tf: dict(layer, timeframe=tf) for tf in V.TIMEFRAMES})
            await s.commit()
            return row.status, row.report_text, row.telegram_status
    return _run(go()), sent, calls


def test_three_charts_go_through_vision_to_telegram(owner, monkeypatch):
    (status, report, telegram), sent, calls = _audit(owner, monkeypatch, provider="openai")
    assert status == VA.STATUS_OK and telegram == "sent" and len(sent) == 3 and len(calls) == 3
    assert [c.split("\n")[0] for c, _ in sent] == ["AMW A1 · NIFTY Daily · Vision ✅", "AMW A1 · NIFTY 1H · Vision ✅",
                                                   "AMW A1 · NIFTY 15M · Vision ✅"]
    assert all(png[:4] == b"\x89PNG" for _, png in sent)
    assert "Wave labels in drawing order: 3?" in calls[0] and "trade_" not in calls[0]
    for word in ("Entry", "Stop", "Target"):
        assert word not in report


def test_without_a_key_the_charts_still_go_with_the_reason(owner, monkeypatch):
    (status, report, telegram), sent, calls = _audit(owner, monkeypatch, provider=None)
    assert calls == [] and len(sent) == 3 and status == VA.STATUS_SKIPPED and telegram == "sent"
    assert all(byok.REASON_NO_KEY in c for c, _ in sent)


def test_a_timeframe_the_engine_does_not_read_is_said_not_drawn(owner, monkeypatch):
    layer = chart.answer(on=True, tf="15m", as_of=NOW.isoformat(), drawables=DRAWABLES)
    layers = {"1d": chart.answer(on=True, tf="1d", reason=chart.NOT_READ), "1h": dict(layer, timeframe="1h"),
              "15m": dict(layer, timeframe="15m")}
    (status, report, _), sent, _ = _audit(owner, monkeypatch, provider="openai", layers=layers)
    assert len(sent) == 2 and f"Daily: {chart.NOT_READ}" in report and status == VA.STATUS_OK


def test_the_drain_routes_the_kind_and_an_old_row_is_closed(owner, monkeypatch):
    assert VA.KIND_AMW_CHARTS == V.KIND
    rid = _row(owner, datetime.now(UTC) - V.STALE_AFTER - timedelta(minutes=1))

    async def go():
        async with _session_factory() as s:
            row = await s.get(VisionReportRecord, rid)
            await VA._audit(s, row, client=None, telegram=None, loader=None, now=datetime.now(UTC))
            return row.status, row.reason
    assert _run(go()) == (VA.STATUS_SKIPPED, "request too old")
