"""AMW-BOT B7 (owner 4 Dec: "AI copilot mdhe pn to ghay"): the Copilot's AMW A1 chart reading.

* `get_amw_a1_read` is the chart layer's own read (`amw_a1.chart.layer`) in public words: areas and setup boxes as price
  ranges, the wave labels, counts of the other parts;
* the entry / stop / target shapes never reach the model, nor any single price (signals, not advice);
* offered only with the flag `amw_a1_bot` on and the private package installed; the chart wording guard covers it.
"""
from __future__ import annotations

import asyncio
import json
import uuid

import pytest

from app.ai import chart_answer, tools
from app.ai.tools import ToolContext, amw_read
from app.amw_a1 import chart, loader
from tests.test_auth_api import _session_factory, client  # noqa: F401 - fixture
from tests.test_m72_pr1a_safety import _org
from tests.test_m72_pr1c_planner import _flag


def _run(coro):
    return asyncio.run(coro)


def _d(concept, prices, label=None, kind="box", at="2026-12-03T09:"):
    return {"concept": concept, "kind": kind, "timeframe": "15m", "style": None, "light_from": None, "label": label,
            "points": [{"at": f"{at}{15 + i:02d}:00Z", "price": p} for i, p in enumerate(prices)]}


LAYER = {
    "schema": chart.SCHEMA, "on": True, "reason": None, "timeframe": "15m", "as_of": "2026-12-03T09:45:00Z",
    "rsi_period": 14, "timeframes": ["15m", "1h"],
    "drawables": [
        _d("zone_demand", [24010.0, 24055.5], "Demand", at="2026-12-02T09:"),
        _d("zone_supply", [24410.0, 24460.25], "Supply"),
        _d("setup", [24100.0, 24180.0], "Setup"),
        _d("zone_demand", [24000.0, 24000.0], "Demand"),                 # one price only: not a range, left out
        _d("trade_entry", [24120.0], "Entry", kind="level"),
        _d("trade_stop", [24020.0], "Stop", kind="level"),
        _d("trade_target", [24400.0], "Target", kind="level"),
        _d("wave", [24000.0], "1", kind="label"), _d("wave", [24300.0], "2", kind="label"),
        _d("wave", [24100.0], "3?", kind="label"),
        _d("wave_alt", [24050.0], "alt 3", kind="label"),
        _d("fib", [24123.4], "0.618", kind="level"),
        _d("channel", [24000.0, 24300.0], None, kind="line"),
        _d("divergence", [24000.0, 24100.0], "Bullish divergence", kind="line"),
    ],
}


def test_public_reading_keeps_ranges_and_labels_and_drops_the_trade_shapes():
    out = amw_read.public_reading(LAYER, symbol="NIFTY")
    assert out["areas"] == [
        {"kind": "area", "side": "seller", "low": 24410.0, "high": 24460.25, "label": "Supply"},
        {"kind": "setup", "side": None, "low": 24100.0, "high": 24180.0, "label": "Setup"},
        {"kind": "area", "side": "buyer", "low": 24010.0, "high": 24055.5, "label": "Demand"},
    ]                                                                       # newest first; the one-price area left out
    assert out["wave_labels"] == ["1", "2", "3?"] and out["alternate_count_drawn"] is True
    assert out["fibonacci_labels"] == ["0.618"] and out["channels_drawn"] == 1 and out["triangles_drawn"] == 0
    assert out["divergence_labels"] == ["Bullish divergence"]
    assert out["symbol"] == "NIFTY" and out["timeframe"] == "15m" and out["last_closed_bar"] == LAYER["as_of"]
    text = json.dumps(out)
    for word in ("Entry", "Stop", "Target", "points", "rsi_period"):
        assert word not in text, word
    for single in (24120.0, 24020.0, 24400.0, 24123.4, 24000.0, 24300.0):  # no single price reaches the model
        assert str(single) not in text, single


@pytest.fixture
def ctx(monkeypatch):
    tenant, owner, _ = _org(f"amwread-{uuid.uuid4().hex[:8]}")
    calls = []

    async def fake_layer(session, user, symbol, exchange, tf, now=None):
        calls.append((symbol, exchange, tf))
        return dict(LAYER, timeframe=tf)

    monkeypatch.setattr(chart, "layer", fake_layer)

    async def make():
        from app.db.models import User
        session = _session_factory()
        s = await session.__aenter__()
        return s, ToolContext(session=s, tenant_id=tenant, user=await s.get(User, owner))
    session, context = _run(make())
    yield context, calls, tenant
    _run(session.close())
    loader.reset_for_tests()


def test_the_tool_answers_from_the_chart_layer_and_is_gated(ctx):
    context, calls, tenant = ctx
    _run(_flag("amw_a1_bot", True, [tenant]))
    loader.set_for_tests(object())
    assert amw_read.NAME in _run(tools.available(context, [amw_read.NAME]))
    res = _run(tools.run_tool(amw_read.NAME, {"symbol": " nifty ", "timeframe": "15m"}, context))
    assert res.ok and res.data["areas"] and res.as_of == LAYER["as_of"] and calls == [("NIFTY", "NSE", "15m")]

    loader.set_for_tests(None)                                              # package absent: not offered, not run
    assert _run(tools.available(context, [amw_read.NAME])) == []
    assert not _run(tools.run_tool(amw_read.NAME, {"symbol": "NIFTY"}, context)).ok
    loader.set_for_tests(object())
    _run(_flag("amw_a1_bot", False, []))                                    # flag off: not offered
    assert _run(tools.available(context, [amw_read.NAME])) == []
    _run(_flag("amw_a1_bot", True, []))


def test_no_reading_and_other_timeframes_are_plain_errors(ctx, monkeypatch):
    context, _, _ = ctx

    async def not_read(session, user, symbol, exchange, tf, now=None):
        return chart.answer(on=True, tf=tf, reason=chart.NOT_READ, timeframes=("15m", "1h"))

    monkeypatch.setattr(chart, "layer", not_read)
    res = _run(amw_read.get_amw_a1_read(context, amw_read._AmwArgs(symbol="NIFTY", timeframe="5m")))
    assert not res.ok and "15m, 1h" in res.error

    async def waiting(session, user, symbol, exchange, tf, now=None):
        return chart.answer(on=True, tf=tf, reason=chart.NO_BARS)

    monkeypatch.setattr(chart, "layer", waiting)
    res = _run(amw_read.get_amw_a1_read(context, amw_read._AmwArgs(symbol="NIFTY")))
    assert not res.ok and "waiting for closed bars" in res.error and "get_chart_structure" in res.error


def test_the_chart_wording_guard_names_the_tool_and_the_planner_prompt_is_unchanged():
    from app.ai import agent
    assert amw_read.NAME in chart_answer.CHART_TOOLS
    assert amw_read.NAME not in agent.SYSTEM                                # the tool's own text says when to use it
    assert "AMW A1" in tools.registry()[amw_read.NAME].description
    tool = tools.registry()[amw_read.NAME]
    assert tool.kind == "read" and tool.flag == "amw_a1_bot" and tool.ready is amw_read.amw_ready
