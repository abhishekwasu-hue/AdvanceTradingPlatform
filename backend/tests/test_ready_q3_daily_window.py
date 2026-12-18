"""READY-Q3 (owner 18 Dec "500 Daily bars setting"): the AMW A1 engine always reads the last AMW_ENGINE_DAILY_BARS Daily
bars (app.amw_a1.loader.DailyWindow), whatever longer history a source holds; other frames and a shorter history are
handed in unchanged."""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone

from app.amw_a1 import loader
from app.core import config
from app.engine_provider import contract as C

IST = timezone(timedelta(hours=5, minutes=30))
T0 = datetime(2020, 1, 1, 9, 15, tzinfo=IST)


def _frame(tf, n, step, volume=False):
    bars = tuple(C.Bar(start=T0 + k * step, end=T0 + k * step + step, open=10, high=12, low=9, close=11) for k in range(n))
    return C.Frame(timeframe=tf, bars=bars, futures_volume=tuple(float(k) for k in range(n)) if volume else None)


def _request(daily):
    cal = C.MarketCalendar(timezone="Asia/Kolkata", regular_open=time(9, 15), regular_close=time(15, 30))
    frames = {"1d": daily, "15m": _frame("15m", 3000, timedelta(minutes=15))}
    return C.EngineRequest(symbol="NSE:NIFTY 50", as_of=T0 + timedelta(days=4000), frames=frames, calendar=cal)


class _Engine:
    name, version, interface, timeframes, tag = "amw", "0", C.INTERFACE_VERSION, ("1d", "15m"), "t"

    def __init__(self):
        self.seen = None

    def read(self, request):
        self.seen = request
        return "result"


def test_a_long_daily_history_is_cut_to_the_setting(monkeypatch):
    monkeypatch.setattr(config, "AMW_ENGINE_DAILY_BARS", 500)
    daily = _frame("1d", 1972, timedelta(days=1), volume=True)
    engine = _Engine()
    wrapped = loader.DailyWindow(engine)
    assert wrapped.read(_request(daily)) == "result"
    got = engine.seen.frames["1d"]
    assert len(got.bars) == 500 and got.bars == daily.bars[-500:]
    assert got.futures_volume == daily.futures_volume[-500:]
    assert len(engine.seen.frames["15m"].bars) == 3000                 # other frames untouched
    assert wrapped.name == "amw" and wrapped.timeframes == ("1d", "15m")  # the engine's own attributes
    assert isinstance(wrapped, C.TradeEngineProvider)


def test_the_same_last_bars_whatever_history_the_source_holds(monkeypatch):
    monkeypatch.setattr(config, "AMW_ENGINE_DAILY_BARS", 500)
    long_, short = _frame("1d", 1972, timedelta(days=1)), _frame("1d", 1234, timedelta(days=1))
    short = C.Frame(timeframe="1d", bars=long_.bars[-1234:])
    a, b = loader.daily_window(_request(long_)), loader.daily_window(_request(short))
    assert a.frames["1d"].bars == b.frames["1d"].bars


def test_a_shorter_history_is_handed_in_as_it_is(monkeypatch):
    monkeypatch.setattr(config, "AMW_ENGINE_DAILY_BARS", 500)
    request = _request(_frame("1d", 273, timedelta(days=1)))
    assert loader.daily_window(request) is request
