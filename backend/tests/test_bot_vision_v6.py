"""BOT-VISION V6: R4 the watchman on open bot trades (one call per newly closed bar, Telegram only when the state changes)
and R5 the review of each closed bot trade - both only when he turned them on, on his own key."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.ai import byok, vision_audit
from app.bot_vision import ai as AI
from app.bot_vision import drawables as D
from app.bot_vision import service as S
from app.db.models import TradeRecord, User, VisionReportRecord
from tests.test_auth_api import _session_factory, client
from tests.test_bot_vision_v3 import _frame, _vision_flags
from tests.test_byok_v2 import A_KEY, Vision
from tests.test_byok_v3 import _run
from tests.test_trading_worker import _deploy, _tenant

NOW = datetime(2026, 9, 1, 9, 0, 30, tzinfo=UTC)
ANSWER = json.dumps({"state": "weakening", "why": "price stalls under the seller area 2 times",
                     "entry": "by_method", "market": "a pullback then the fall resumed", "lesson": "wait for the commitment candle"})


def test_parsers_reports_and_the_bar_clock():
    w = AI.parse_watch(ANSWER)
    assert w == {"state": "weakening", "why": "price stalls under the seller area times"}       # digits dropped
    assert AI.watch_state(AI.report_watch(w, {"bot": {"name": "b", "symbol": "N", "timeframe": "1m"}}, "p", "m")) == "weakening"
    assert AI.parse_watch('{"state": "maybe"}') is None and AI.parse_review("nope") is None
    r = AI.report_review(AI.parse_review(ANSWER), {"bot": {"name": "b", "symbol": "N", "timeframe": "1m"}}, "p", "m")
    assert "Entry: ✅ by the method" in r and "Lesson: wait for the commitment candle" in r and "never places" in r
    assert S._bar_start(NOW, "15min") == datetime(2026, 9, 1, 9, 0, tzinfo=UTC)
    assert S._bar_start(NOW, "day") is None


async def _prefs(user_id: int, *, watch=True, review=True):
    from tests.test_byok_v3 import _setup
    await _setup(user_id, key=A_KEY, scan=False)
    async with _session_factory() as session:
        user = await session.get(User, user_id)
        await byok.save_prefs(session, user, enabled=True, provider="anthropic",
                              audit={"proposals": False, "bot_watch": watch, "bot_review": review},
                              channels={"telegram": False, "in_app": True})


async def _trade(t, dep_id, *, entry, exit_at=None):
    async with _session_factory() as session:
        tr = TradeRecord(tenant_id=t["tenant_id"], user_id=t["user_id"], deployment_id=dep_id, symbol="RELIANCE",
                         strategy_id="ema_crossover", mode="PAPER", direction="LONG", entry_time=entry, entry_price=100.0,
                         quantity=1, stop_loss=95.0, target1=110.0)
        if exit_at is not None:
            tr.exit_time, tr.exit_price, tr.exit_reason, tr.pnl = exit_at, 104.0, "TARGET", 4.0
        session.add(tr)
        await session.commit()
        return tr.id


async def _enqueue(now):
    async with _session_factory() as session:
        return await S.enqueue_auto(session, now)


def test_watchman_and_review_queue_once_call_his_key_and_show_in_the_app(monkeypatch):
    t = _tenant("bv6-e2e@example.com")
    dep_id = _deploy(t)
    _vision_flags(True)
    try:
        async def load(*a, **k):
            return _frame(), None
        monkeypatch.setattr(D, "load_frame", load)
        _run(_prefs(t["user_id"]))
        open_id = _run(_trade(t, dep_id, entry=NOW - timedelta(minutes=5)))
        closed_id = _run(_trade(t, dep_id, entry=NOW - timedelta(minutes=50), exit_at=NOW - timedelta(minutes=2)))
        _run(_trade(t, dep_id, entry=NOW - timedelta(days=3), exit_at=NOW - timedelta(days=2)))        # too old to review
        assert _run(_enqueue(NOW)) == 2                         # one watch (this bar) + one review
        assert _run(_enqueue(NOW + timedelta(seconds=20))) == 0  # the same bar: nothing new
        vision = Vision(answer=lambda key: ANSWER).install(monkeypatch)

        async def drain(now):
            async with _session_factory() as session:
                return await vision_audit.drain(session, limit=10, now=now)
        _run(drain(NOW))
        assert len(vision.seen) == 2 and all(k == A_KEY for _, k, _ in vision.seen)

        got = client.get(f"/api/bot-vision/notes?trade_id={open_id}", headers=t["headers"]).json()["notes"]
        assert [n["kind"] for n in got] == ["bot_watch"] and "structure ⚠️ weakening" in got[0]["report"]
        rev = client.get(f"/api/bot-vision/notes?trade_id={closed_id}", headers=t["headers"]).json()["notes"]
        assert rev[0]["kind"] == "bot_review" and "Lesson:" in rev[0]["report"]
        by_bot = client.get(f"/api/bot-vision/notes?deployment_id={dep_id}", headers=t["headers"]).json()["notes"]
        assert {n["kind"] for n in by_bot} == {"bot_watch", "bot_review"}
        other = _tenant("bv6-other@example.com")
        assert client.get(f"/api/bot-vision/notes?trade_id={open_id}", headers=other["headers"]).json() == {"notes": []}   # his rows only

        # next bar: the same state -> in the app, the previous state is what decides whether Telegram would be sent
        assert _run(_enqueue(NOW + timedelta(minutes=1))) == 1
        _run(drain(NOW + timedelta(minutes=1)))

        async def watch_rows():
            async with _session_factory() as session:
                return list(await session.scalars(select(VisionReportRecord).where(
                    VisionReportRecord.user_id == t["user_id"], VisionReportRecord.subject_kind == "bot_watch")
                    .order_by(VisionReportRecord.id)))
        rows = _run(watch_rows())
        assert [r.status for r in rows] == ["ok", "ok"] and rows[1].image_sha256 is None     # unchanged: no chart for Telegram
    finally:
        _vision_flags(False)


def test_nothing_is_queued_without_his_switches_or_the_flags():
    t = _tenant("bv6-off@example.com")
    dep_id = _deploy(t)
    _run(_trade(t, dep_id, entry=NOW - timedelta(minutes=5)))
    _vision_flags(True)
    try:
        _run(_prefs(t["user_id"], watch=False, review=False))
        assert _run(_enqueue(NOW)) == 0
    finally:
        _vision_flags(False)
    _run(_prefs(t["user_id"], watch=True, review=True))
    assert _run(_enqueue(NOW)) == 0                             # flags off
