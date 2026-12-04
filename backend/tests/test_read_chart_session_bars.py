"""Owner 4 Dec ("2 ho": the Terminal chart reads his own session's closed bars live).

`read_chart.with_session_bars` adds, after the stored frame's last bar, the closed bars of his own 1-minute store rows
and the newest ones through his OWN broker session (`market_store.read_bars`, flag `market_store_reads`), bucketed
from the session open; a forming bar is never added, nor one that overlaps the stored ones; Daily is unchanged; any
failure keeps the stored frame.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

from app import market_store
from app.charts import price_action_layer as pal
from app.charts import read_chart as RC
from app.market_store import sources
from app.workers import engine_runner as R

IST_OFF = timedelta(hours=5, minutes=30)
NOW = datetime(2026, 12, 4, 4, 31, tzinfo=UTC)                       # 10:01 IST
USER = SimpleNamespace(id=1, tenant_id=1)


def _ist(y, mo, d, h, mi):
    return datetime(y, mo, d, h, mi, tzinfo=UTC) - IST_OFF


def _stored(last_start: datetime, n: int = 4, minutes: int = 15) -> pd.DataFrame:
    starts = [last_start - timedelta(minutes=minutes * i) for i in reversed(range(n))]
    return pd.DataFrame({"timestamp": pd.to_datetime(starts, utc=True), "bar_end": pd.to_datetime([s + timedelta(minutes=minutes) for s in starts], utc=True),
                         "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5, "volume": 0})[pal.FRAME_COLS]


def _minutes(first: datetime, count: int) -> pd.DataFrame:
    idx = pd.date_range(first, periods=count, freq="1min", tz="UTC")
    base = [200.0 + i for i in range(count)]
    return pd.DataFrame({"open": base, "high": [b + 0.5 for b in base], "low": [b - 0.5 for b in base], "close": base, "volume": [float("nan")] * count},
                        index=idx)


@pytest.fixture
def live(monkeypatch):
    seen: dict = {}

    async def on(session, tenant_id):
        return seen.get("on", True)

    async def rest(session, user, symbol, exchange):
        seen["rest"] = (symbol, exchange)
        return "own-session"

    async def bars(session, symbol, interval, start, end, **kw):
        seen["read"] = (symbol, interval, start, end, kw.get("rest"), kw.get("exchange"))
        if seen.get("fail"):
            raise RuntimeError("broker down")
        return SimpleNamespace(frame=seen["frame"])

    monkeypatch.setattr(R, "store_on", on)
    monkeypatch.setattr(sources, "own_rest", rest)
    monkeypatch.setattr(market_store, "read_bars", bars)
    return seen


def _run(frame, tf="15m", key="NSE_INDEX:NIFTY50"):
    return asyncio.run(RC.with_session_bars(None, USER, key, tf, frame, NOW))  # type: ignore[arg-type]


def test_todays_closed_bars_follow_the_stored_ones(live):
    stored = _stored(_ist(2026, 12, 3, 15, 15))                         # ends at the last close (15:30 IST)
    live["frame"] = _minutes(_ist(2026, 12, 4, 9, 15), 46)               # 09:15 .. 10:00 IST
    out = _run(stored)
    added = out.iloc[len(stored):]
    assert list(pd.to_datetime(added["timestamp"], utc=True)) == [pd.Timestamp(_ist(2026, 12, 4, 9, m)) for m in (15, 30, 45)]
    assert list(pd.to_datetime(added["bar_end"], utc=True)) == [pd.Timestamp(_ist(2026, 12, 4, h, m)) for h, m in ((9, 30), (9, 45), (10, 0))]
    first = added.iloc[0]
    assert (first.open, first.high, first.low, first.close, first.volume) == (200.0, 214.5, 199.5, 214.0, 0)   # 09:15..09:29
    assert list(out.columns) == pal.FRAME_COLS and len(out) == len(stored) + 3                   # the 10:00 bar is forming
    assert live["rest"] == ("NIFTY", "NSE") and live["read"][1] == "1m" and live["read"][4] == "own-session"
    assert live["read"][2] == _ist(2026, 12, 3, 0, 0)                     # from the stored last bar's session day


def test_never_a_bar_that_overlaps_the_stored_ones(live):
    stored = _stored(_ist(2026, 12, 4, 9, 15))                          # his own rows already hold 09:15 (ends 09:30)
    live["frame"] = _minutes(_ist(2026, 12, 4, 9, 15), 46)
    out = _run(stored)
    assert list(pd.to_datetime(out.iloc[len(stored):]["timestamp"], utc=True)) == [pd.Timestamp(_ist(2026, 12, 4, 9, m)) for m in (30, 45)]


def test_unchanged_when_off_daily_unknown_or_failing(live):
    stored = _stored(_ist(2026, 12, 3, 15, 15))
    live["frame"] = _minutes(_ist(2026, 12, 4, 9, 15), 46)
    assert len(_run(stored, tf="1d")) == len(stored)
    assert len(_run(stored, key="MCX:CRUDEOIL")) == len(stored)
    live["on"] = False
    assert len(_run(stored)) == len(stored)
    live["on"], live["fail"] = True, True
    assert len(_run(stored)) == len(stored)


def test_the_store_names_of_a_chart_key():
    assert RC.live_symbol("NSE_INDEX:NIFTY50") == ("NIFTY", "NSE")
    assert RC.live_symbol("BSE_INDEX:SENSEX") == ("SENSEX", "BSE")
    assert RC.live_symbol("NSE:RELIANCE") == ("RELIANCE", "NSE")
    assert RC.live_symbol("MCX:CRUDEOIL") is None
