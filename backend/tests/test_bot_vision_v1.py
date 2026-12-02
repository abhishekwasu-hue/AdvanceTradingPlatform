"""BOT-VISION V1 (owner 2 Dec, docs/plans/BOT-VISION-PLAN.md): GET /api/deployments/{id}/drawables.

- 404 while `bot_vision_button` (or `ui_v2`) is off; the organisation's own bots only;
- the bot's own strategy walked over its own closed bars: one shape for every bot (bars, markers, levels, position);
- no bars -> available false with a plain reason (never a made-up chart);
- an open trade's stop / target are labelled as HIS settings ("Your stop" / "Your target"); v2 plots map to the same shape.
"""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd

from app.bot_vision import drawables as D
from app.core.enums import SignalDirection
from tests.test_auth_api import client
from tests.test_settings_a_connect_ai import _flags
from tests.test_trading_worker import _deploy, _tenant


def _frame(n=400):
    idx = pd.date_range("2026-09-01 03:45", periods=n, freq="1min", tz="UTC")
    base = 100 + np.cumsum(np.sin(np.arange(n) / 9.0))
    return pd.DataFrame({"open": base, "high": base + .5, "low": base - .5, "close": base + .1, "volume": 1000.0}, index=idx)


def test_route_is_flagged_and_tenant_scoped(monkeypatch):
    t = _tenant("bv1-route@example.com")
    dep_id = _deploy(t)
    other = _tenant("bv1-other@example.com")
    _flags(ui_v2=True, bot_vision_button=False)
    try:
        assert client.get(f"/api/deployments/{dep_id}/drawables", headers=t["headers"]).status_code == 404
        _flags(ui_v2=True, bot_vision_button=True)

        async def frame(*a, **k):
            return _frame(), None
        monkeypatch.setattr(D, "load_frame", frame)
        ok = client.get(f"/api/deployments/{dep_id}/drawables", headers=t["headers"])
        assert ok.status_code == 200, ok.text
        body = ok.json()
        assert body["bot"]["id"] == dep_id and body["bot"]["timeframe"] == "1m"
        assert set(body) >= {"series", "markers", "levels", "zones", "position", "last_signal", "bars", "as_of", "available"}
        if body["available"]:
            assert 0 < len(body["bars"]) <= D.MAX_BARS and body["as_of"] == body["bars"][-1]["t"]
        else:
            assert body["reason"]
        assert client.get(f"/api/deployments/{dep_id}/drawables", headers=other["headers"]).status_code == 404
    finally:
        _flags(ui_v2=False, bot_vision_button=False)


def test_no_bars_is_a_plain_reason(monkeypatch):
    t = _tenant("bv1-nobars@example.com")
    dep_id = _deploy(t)
    _flags(ui_v2=True, bot_vision_button=True)
    try:
        async def none(*a, **k):
            return pd.DataFrame(), "No bars are stored for this symbol yet"
        monkeypatch.setattr(D, "load_frame", none)
        body = client.get(f"/api/deployments/{dep_id}/drawables", headers=t["headers"]).json()
        assert body["available"] is False and body["reason"] == "No bars are stored for this symbol yet"
        assert body["bars"] == [] and body["markers"] == []
    finally:
        _flags(ui_v2=False, bot_vision_button=False)


def _trade(entry_min, exit_min=None, reason=None, side=SignalDirection.LONG):
    t0 = datetime(2026, 9, 1, 4, 0, tzinfo=timezone.utc)
    return SimpleNamespace(direction=side, entry_time=t0 + timedelta(minutes=entry_min), entry_price=101.234,
                           exit_time=None if exit_min is None else t0 + timedelta(minutes=exit_min),
                           exit_price=None if exit_min is None else 102.0, exit_reason=reason, stop_loss=99.5, target1=104.0)


def test_trade_marks_entries_exits_and_his_own_levels():
    markers, levels, position = D.trade_marks([_trade(5, 20, "TARGET_HIT"), _trade(30)], first_t=None)
    assert [(m["kind"], m["side"]) for m in markers] == [("entry", "long"), ("exit", "long"), ("entry", "long")]
    assert markers[1]["text"] == "Exit: target hit"
    assert position == {"side": "long", "entry_time": markers[2]["t"], "entry": 101.23, "stop": 99.5, "target": 104.0}
    assert [lv["text"] for lv in levels] == ["Entry", "Your stop", "Your target"]
    # a trade before the drawn bars leaves no marker
    later = datetime(2026, 9, 1, 4, 10, tzinfo=timezone.utc).isoformat()
    m2, _, _ = D.trade_marks([_trade(5, 6, "STOP_HIT")], first_t=later)
    assert m2 == []


def test_v2_plot_maps_to_the_same_shape():
    frame = _frame(50)
    plot = {"series": [{"id": "s1", "label": "EMA(20)", "pane": "price", "points": []}],
            "markers": [{"t": frame.index[-5].isoformat(), "kind": "entry", "side": "short"},
                        {"t": frame.index[-2].isoformat(), "kind": "exit", "side": "short", "rule": "his exit rule"}],
            "levels": [{"value": 70, "label": "RSI 70", "pane": "rsi"}],
            "position": {"side": "short", "entry": 100.0, "stop": 101.0, "target": None},
            "pa": [{"kind": "zone", "label": "Buyer area", "low": 99.0, "high": 99.5}], "last_signal": None}
    out = D.from_plot(plot, frame)
    assert [m["text"] for m in out["markers"]] == ["Entry", "Exit: his exit rule"]
    assert [lv["text"] for lv in out["levels"]] == ["RSI 70", "Entry", "Your stop"]
    assert out["zones"] == [{"text": "Buyer area", "low": 99.0, "high": 99.5}]
    assert out["series"][0]["label"] == "EMA(20)"
