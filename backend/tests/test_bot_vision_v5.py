"""BOT-VISION V5 (R6 / T6 / T7): each AI reading is kept, the market judges it on the bars AFTER it (no look-ahead), a wrong
reading gets a trial lesson that is used in later calls only after his "Use", and the scorecard shows his own numbers."""
from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pandas as pd

from app.ai import vision_audit
from app.bot_vision import ai as AI
from app.bot_vision import drawables as D
from app.bot_vision import learning as L
from tests.test_auth_api import _session_factory, client
from tests.test_bot_vision_v3 import _frame, _vision_flags
from tests.test_byok_v2 import A_KEY, Vision
from tests.test_byok_v3 import _run, _setup
from tests.test_trading_worker import _deploy, _tenant


def _rec(**kw):
    base = {"primary_cancel": 110.0, "primary_kind": "high", "alternate_cancel": 90.0, "alternate_kind": "low",
            "bar_t": "2026-09-01T04:00:00+00:00"}
    return SimpleNamespace(**{**base, **kw})


def _bars(closes, start="2026-09-01 03:59"):
    idx = pd.date_range(start, periods=len(closes), freq="1min", tz="UTC")
    c = np.array(closes, dtype=float)
    return pd.DataFrame({"open": c, "high": c, "low": c, "close": c, "volume": 1.0}, index=idx)


def test_verdict_uses_only_bars_after_the_reading():
    # the bar AT the reading closes beyond the primary's cancel swing: it is not used (no look-ahead)
    assert L.verdict(_rec(), _bars([111, 100, 89])) == "right"      # alternate's cancel (90, a low) crossed first
    assert L.verdict(_rec(), _bars([100, 105, 111, 80])) == "wrong"  # primary's cancel (110, a high) crossed first
    assert L.verdict(_rec(), _bars([100, 101])) == "open"            # not decided yet
    assert L.verdict(_rec(), _bars([100] * (L.JUDGE_MAX_BARS + 2))) == "undecided"
    assert L.verdict(_rec(alternate_cancel=None), _bars([100, 50])) == "undecided"


def test_lesson_has_no_numbers_and_names_the_chart():
    text = L.lesson_for(SimpleNamespace(trend="up", pattern="a flat correction", symbol="NIFTY", timeframe="15m"))
    assert "trend as up" in text and "NIFTY 15m" in text and not any(ch.isdigit() for ch in text.replace("15m", ""))


def test_lessons_go_into_the_context_only_when_given():
    d = {"bot": {"name": "b", "symbol": "NIFTY", "timeframe": "1m"}, "markers": [], "zones": []}
    sw = [{"id": "S1", "kind": "high", "price": 1.0}]
    assert "lessons" not in AI.context_text(d, sw)
    assert "I read the trend as up" in AI.context_text(d, sw, ["I read the trend as up with x"])
    assert "marked right" in AI.context_text(d, sw, examples=["trend up; a flat"])


def _answer(sw):
    hi = next(s["id"] for s in sw if s["kind"] == "high")
    lo = next(s["id"] for s in sw if s["kind"] == "low")
    return json.dumps({"reading": {"trend": "down", "area": "a seller area", "pattern": "a pullback", "commitment": "none yet"},
                       "compare": {"verdict": "agree", "why": "same area"},
                       "scenarios": [{"name": "primary", "text": "the fall resumes", "cancel_swing": hi},
                                     {"name": "alternate", "text": "a deeper pullback", "cancel_swing": lo}],
                       "plan": {}})


def test_reading_saved_judged_feedback_lesson_and_recall(monkeypatch):
    t = _tenant("bv5-e2e@example.com")
    dep_id = _deploy(t)
    _vision_flags(True)
    frame = _frame()
    try:
        async def load(*a, **k):
            return frame, None
        monkeypatch.setattr(D, "load_frame", load)
        _run(_setup(t["user_id"], key=A_KEY, scan=False))
        from app.bot_vision import chart as C
        sw = C.swings(D.bars_of(frame.iloc[-D.MAX_BARS:]))
        vision = Vision(answer=lambda key: _answer(sw)).install(monkeypatch)
        req = client.post(f"/api/deployments/{dep_id}/vision", headers=t["headers"]).json()

        async def drain():
            async with _session_factory() as session:
                return await vision_audit.drain(session, limit=10)
        _run(drain())
        got = client.get(f"/api/deployments/{dep_id}/vision/{req['id']}", headers=t["headers"]).json()
        assert got["status"] == "ok" and got["reading"]["outcome"] == "open", got
        rid = got["reading"]["id"]

        # the market moves on: a close above the primary's cancel swing (a high) comes first -> wrong, a trial lesson
        hi = max(s["price"] for s in sw if s["id"] == json.loads(_answer(sw))["scenarios"][0]["cancel_swing"])
        later = _bars([hi + 50.0], start=str(frame.index[-1] + pd.Timedelta(minutes=1)))
        frame = pd.concat([frame, later])
        card = client.get("/api/bot-vision/scorecard", headers=t["headers"])
        assert card.status_code == 200, card.text
        week = card.json()["week"]
        assert week["calls"] == 1 and week["agree"] == 1 and week["wrong"] == 1 and week["cost_usd"] >= 0
        lesson = card.json()["lessons"][0]
        assert lesson["state"] == "trial" and lesson["id"] == rid

        async def examples():
            async with _session_factory() as session:
                return await L.examples(session, t["user_id"], lesson["symbol"], lesson["timeframe"])
        assert _run(examples()) == []
        fb = client.post(f"/api/bot-vision/readings/{rid}/feedback", json={"verdict": "agree"}, headers=t["headers"])
        assert fb.status_code == 200 and fb.json()["feedback"] == "agree"
        assert _run(examples()) == ["trend down; a pullback; compared with the bot: agree"]      # T3: his ✅ reading
        fb = client.post(f"/api/bot-vision/readings/{rid}/feedback", json={"verdict": "disagree"}, headers=t["headers"])
        assert fb.status_code == 200 and fb.json()["feedback"] == "disagree"
        assert _run(examples()) == []
        assert client.post(f"/api/bot-vision/readings/{rid}/feedback", json={"verdict": "maybe"}, headers=t["headers"]).status_code == 422

        # a trial lesson is NOT used; after "Use" the next call carries it
        async def recall():
            async with _session_factory() as session:
                return await L.recall(session, t["user_id"], lesson["symbol"], lesson["timeframe"])
        assert _run(recall()) == []
        used = client.post(f"/api/bot-vision/readings/{rid}/lesson", json={"action": "use"}, headers=t["headers"])
        assert used.status_code == 200 and used.json()["lesson_state"] == "live"
        assert _run(recall()) == [lesson["text"]]

        other = _tenant("bv5-other@example.com")
        assert client.post(f"/api/bot-vision/readings/{rid}/lesson", json={"action": "remove"},
                           headers=other["headers"]).status_code == 404
        removed = client.post(f"/api/bot-vision/readings/{rid}/lesson", json={"action": "remove"}, headers=t["headers"])
        assert removed.json()["lesson_state"] == "removed"
        assert vision.seen and len(vision.seen) == 1
    finally:
        _vision_flags(False)


def test_routes_are_off_without_the_flags():
    t = _tenant("bv5-off@example.com")
    _vision_flags(False)
    assert client.get("/api/bot-vision/scorecard", headers=t["headers"]).status_code == 404
