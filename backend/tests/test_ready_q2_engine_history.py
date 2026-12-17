"""READY-Q2 (owner 17 Dec): the AMW A1 engine read of record gets at least AMW_ENGINE_DAILY_BARS Daily bars and
AMW_ENGINE_HOURLY_BARS 1 hour bars (operational settings). Before, the chart read path (`amw_a1.chart.build`, used by the
chart layer, the vision fallback and `atp.sh engine-proof`) handed in only the `days` window (400 calendar days = 273 Daily
bars, 10 days = 71 hourly bars), and the engine's top count flipped with the history length. Now the frame reaches back
into the stored history like the runner does, and a short history is said in the note ("daily history 273 bars (< 500)").
A synthetic double only - nothing here reads the engine, places, blocks or changes an order."""
import asyncio
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.amw_a1 import chart as AC
from app.core import config
from app.engine_provider import frames as F


def _req(**bars):
    return SimpleNamespace(frames={tf: SimpleNamespace(bars=tuple(range(n))) for tf, n in bars.items()})


def test_the_minimum_bars_are_settings_with_the_owners_defaults():
    assert config.AMW_ENGINE_DAILY_BARS == 500 and config.AMW_ENGINE_HOURLY_BARS == 1000
    assert AC.min_bars("1d") == 500 and AC.min_bars("1h") == 1000 and AC.min_bars("15m") == 0 and AC.min_bars("5m") == 0


def test_the_calendar_days_back_hold_the_minimum_bars():
    # 500 sessions at 5 a week = 700 calendar days, plus a tenth for holidays
    assert AC.min_history_days("1d") >= 770
    # 1000 hourly bars at 7 a session = 143 sessions = 200 calendar days, plus a tenth
    assert AC.min_history_days("1h") >= 220
    assert AC.min_history_days("15m") == 0


def test_a_short_history_is_said_in_plain_words():
    assert AC.history_note(_req(**{"1d": 273, "1h": 71, "15m": 1538})) == \
        "daily history 273 bars (< 500); 1 hour history 71 bars (< 1000)"
    assert AC.history_note(_req(**{"1d": 500, "1h": 1000})) is None
    assert AC.history_note(_req(**{"15m": 10})) is None                  # a read without Daily / 1 hour says nothing
    assert AC.history_note(SimpleNamespace()) is None


def test_the_note_follows_the_setting(monkeypatch):
    monkeypatch.setattr(config, "AMW_ENGINE_DAILY_BARS", 300)
    assert AC.history_note(_req(**{"1d": 273})) == "daily history 273 bars (< 300)"
    monkeypatch.setattr(config, "AMW_ENGINE_DAILY_BARS", 250)
    assert AC.history_note(_req(**{"1d": 273})) is None


def test_the_chart_read_reaches_back_the_minimum_bars(monkeypatch):
    """The build asks the source for the Daily / 1 hour frames from at least the minimum's calendar days back (not the
    400-day window only); the blocking window stays the `days` window (`required`)."""
    from app.engine_provider import sources as S
    from app.market_lake import own_bars
    from app.workers import engine_runner as R
    seen = {}
    due = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)

    async def load_calendar(session, exchange, first, last, early=()):
        seen["first"] = first
        return F.market_calendar(exchange, set(), first, last, ())

    async def collect(session, **kw):
        seen["starts"], seen["required"] = kw["starts"], kw.get("required")
        raise RuntimeError("stop here")

    async def scope_for(session, user, key):
        return None

    async def store_on(session, tenant_id):
        return False
    monkeypatch.setattr(S, "load_calendar", load_calendar)
    monkeypatch.setattr(S, "collect", collect)
    monkeypatch.setattr(own_bars, "scope_for", scope_for)
    monkeypatch.setattr(R, "store_on", store_on)
    monkeypatch.setattr(R, "due_bar", lambda cal, tf, now, delay: due)
    cfg = R.RunnerSettings(tenant_id=1, user_id=1, symbols=(), windows={})          # no stored history windows at all
    watch = R.Watch(key="NSE_INDEX:NIFTY50", exchange="NSE", broker_symbol="NIFTY 50", name="NIFTY 50")
    with pytest.raises(RuntimeError):
        asyncio.run(AC.build(None, SimpleNamespace(tenant_id=1, id=1), cfg, watch, ("1d", "1h", "15m", "5m"), "15m", due))
    day = due.astimezone(F.IST).date()
    assert seen["starts"]["1d"].date() <= day - timedelta(days=AC.min_history_days("1d"))
    assert seen["starts"]["1h"].date() <= day - timedelta(days=AC.min_history_days("1h"))
    assert seen["starts"]["15m"].date() == day - timedelta(days=cfg.intraday_days)    # no minimum: its own window
    assert seen["required"]["1d"].date() == day - timedelta(days=cfg.daily_days)      # the gaps that block: the days window
    assert seen["first"] <= day - timedelta(days=AC.min_history_days("1d"))
    assert isinstance(seen["first"], date)
