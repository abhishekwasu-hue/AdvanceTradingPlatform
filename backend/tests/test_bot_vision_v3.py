"""BOT-VISION V3 (owner 2 Dec, docs/plans/BOT-VISION-PLAN.md): the Vision button's AI step.

- the answer is cleaned and snapped: a cancel level is one of the chart's own swings (S-id -> AiAlgoDesk's price), an unknown id is
  dropped, digits never pass, a note that instructs is withheld;
- the report: the AI's reading, its view of the bot, the scenarios, the plan on HIS levels (no setup: reading only);
- end to end on a mocked provider: POST queues one request per bot and bar (pressing again returns the same), the drain
  makes ONE call on the user's own key with the chart image, the report is the caller's own; no key -> skipped, no call.
Every key is a fake string; no test reaches a provider or the network.
"""
import json

import numpy as np
import pandas as pd

from app.ai import vision_audit
from app.bot_vision import ai as AI
from app.bot_vision import chart as C
from app.bot_vision import drawables as D
from tests.test_auth_api import _session_factory, client
from tests.test_byok_v2 import A_KEY, Vision
from tests.test_byok_v3 import _flags as _byok_flags
from tests.test_byok_v3 import _run, _setup
from tests.test_settings_a_connect_ai import _flags
from tests.test_trading_worker import _deploy, _tenant

SW = [{"id": "S1", "kind": "high", "t": "2026-12-01T04:00:00+00:00", "price": 24410.5},
      {"id": "S2", "kind": "low", "t": "2026-12-01T05:00:00+00:00", "price": 24102.25}]


def _answer(cancel="S1"):
    return json.dumps({"reading": {"trend": "down", "area": "price at a seller area", "pattern": "pullback losing momentum 3 bars",
                                   "commitment": "a commitment candle closed lower"},
                       "compare": {"verdict": "agree", "why": "the bot read the same seller area"},
                       "scenarios": [{"name": "primary", "text": "the fall resumes from the seller area", "cancel_swing": cancel},
                                     {"name": "alternate", "text": "a deeper pullback first", "cancel_swing": "S9"}],
                       "plan": {"entry": {"verdict": "ok", "note": "entry after the commitment"},
                                "stop": {"verdict": "caution", "note": "place the order now"},
                                "target": {"verdict": "ok", "note": "next buyer area"}, "words": "primary scenario; wait for the retest"}})


def test_parse_snaps_swings_drops_digits_and_withholds_instructions():
    p = AI.parse("Here you go: " + _answer(), SW)
    assert p["reading"]["trend"] == "down" and "3" not in p["reading"]["pattern"]
    prim, alt = p["scenarios"]
    assert (prim["cancel_swing"], prim["cancel_price"]) == ("S1", 24410.5)          # AiAlgoDesk's own price for the named swing
    assert (alt["cancel_swing"], alt["cancel_price"]) == (None, None)              # S9 is not on the chart: dropped
    assert p["plan"]["stop"]["note"] == AI.WITHHELD                                 # "place the order now" instructs
    assert p["compare"]["verdict"] == "agree"
    assert AI.parse("no json here", SW) is None and AI.parse('{"x": 1}', SW) is None
    assert AI.ai_levels(p) == [{"price": 24410.5, "label": "AI: primary cancels beyond S1"}]


def test_report_reads_his_own_levels_or_reading_only():
    p = AI.parse(_answer(), SW)
    d = {"bot": {"name": "ORB", "symbol": "NIFTY 50", "timeframe": "15m"},
         "position": {"side": "short", "entry": 24300.0, "stop": 24420.0, "target": 24120.0}}
    text = AI.report(p, d, "anthropic", "claude-haiku-5-5")
    assert "AI reading: trend down" in text and "✅ agrees with the bot" in text
    assert "cancelled beyond S1 (24,410.50)" in text and "no cancel level given" in text
    assert "Your stop 24,420.00 ⚠️" in text and "Your target 24,120.00 ✅" in text
    assert "never places, blocks or changes an order" in text and len(text.splitlines()) <= 12
    assert "Plan: no setup now - reading only" in AI.report(p, {**d, "position": None}, "anthropic", "m")


def _frame(n=300):
    idx = pd.date_range("2026-09-01 03:45", periods=n, freq="1min", tz="UTC")
    base = 100 + 8 * np.sin(np.arange(n) / 12.0)
    return pd.DataFrame({"open": base, "high": base + .6, "low": base - .6, "close": base + .1, "volume": 1000.0}, index=idx)


def test_chart_has_numbered_swings_and_is_a_png():
    d = D.bars_of(_frame())
    sw = C.swings(d)
    assert sw and sw[0]["id"] == "S1" and {s["kind"] for s in sw} == {"high", "low"}
    png = C.render({"bot": {"timeframe": "1m"}, "bars": d, "levels": [{"price": 101.0, "kind": "stop", "text": "Your stop"}],
                    "zones": [], "markers": []}, sw=sw, ai_levels=[{"price": sw[0]["price"], "label": "AI: primary"}], title="t")
    assert png[:8] == b"\x89PNG\r\n\x1a\n"


def _vision_flags(on: bool):
    _flags(ui_v2=on, bot_vision_button=on)
    _byok_flags(on, False)


def test_request_drain_report_end_to_end(monkeypatch):
    t = _tenant("bv3-e2e@example.com")
    dep_id = _deploy(t)
    _vision_flags(True)
    try:
        async def frame(*a, **k):
            return _frame(), None
        monkeypatch.setattr(D, "load_frame", frame)
        _run(_setup(t["user_id"], key=A_KEY, scan=False))
        vision = Vision(answer=lambda key: _answer("S1")).install(monkeypatch)
        first = client.post(f"/api/deployments/{dep_id}/vision", headers=t["headers"])
        assert first.status_code == 200, first.text
        again = client.post(f"/api/deployments/{dep_id}/vision", headers=t["headers"]).json()
        assert again["id"] == first.json()["id"] and again["status"] == "pending"        # same bar: the same request

        async def drain():
            async with _session_factory() as session:
                return await vision_audit.drain(session, limit=10)
        _run(drain())
        assert [(p, k, img) for p, k, img in vision.seen] == [("anthropic", A_KEY, True)]   # ONE call, his key, the chart image
        got = client.get(f"/api/deployments/{dep_id}/vision/{first.json()['id']}", headers=t["headers"]).json()
        assert got["status"] == "ok", got
        assert "AI reading: trend down" in got["report"] and A_KEY not in got["report"]
        other = _tenant("bv3-other@example.com")
        assert client.get(f"/api/deployments/{dep_id}/vision/{first.json()['id']}", headers=other["headers"]).status_code == 404
    finally:
        _vision_flags(False)


def test_without_a_key_it_is_skipped_and_no_call_is_made(monkeypatch):
    t = _tenant("bv3-nokey@example.com")
    dep_id = _deploy(t)
    _vision_flags(True)
    try:
        async def frame(*a, **k):
            return _frame(), None
        monkeypatch.setattr(D, "load_frame", frame)
        _run(_setup(t["user_id"], key=None, scan=False))
        vision = Vision().install(monkeypatch)
        row = client.post(f"/api/deployments/{dep_id}/vision", headers=t["headers"]).json()

        async def drain():
            async with _session_factory() as session:
                return await vision_audit.drain(session, limit=10)
        _run(drain())
        got = client.get(f"/api/deployments/{dep_id}/vision/{row['id']}", headers=t["headers"]).json()
        assert got["status"] == "skipped" and vision.seen == []
        assert got["report"]                                                              # the plain reason, shown to him
    finally:
        _vision_flags(False)
