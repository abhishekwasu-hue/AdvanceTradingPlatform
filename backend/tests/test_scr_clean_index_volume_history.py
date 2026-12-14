"""SCR-CLEAN F10: screen history / fitness read an index's volume as the live run does (`index_volume`): each session
takes its near-month future's volume (the contract with the first expiry on or after the session), 0 where none is
stored - which a screen reads as "volume not available" (M93-Q3). No look-ahead: a session reads only its own bar."""
from datetime import date, datetime, timedelta
from datetime import time as dtime

import numpy as np
import pytest
from sqlalchemy import delete, or_

from app.db.models import MdCandleRecord
from app.market_data.calendar import IST
from app.market_data.index_volume import near_month_daily_volume, screen_frame
from app.screener import history as H
from tests.test_auth_api import _session_factory
from tests.test_n3_s6_history import UTC, _run, _seed, _sessions

SEEDED = datetime(2011, 1, 1, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _remove_seeded_rows():
    """The index / futures day bars these tests store live in the shared test database; other modules (the market strip's
    end-of-day fallback) read index bars too, so they are removed again after each test."""
    yield

    async def go():
        async with _session_factory() as session:
            await session.execute(delete(MdCandleRecord).where(
                MdCandleRecord.ingested_at == SEEDED,
                or_(MdCandleRecord.instrument_key.in_(("NSE_INDEX:NIFTYBANK", "BSE_INDEX:SENSEX")),
                    MdCandleRecord.instrument_key.like("NFO:BANKNIFTY:FUT:%"))))
            await session.commit()
    _run(go())


def test_the_near_month_contract_on_each_session_and_its_roll():
    d1, d2, d3, d4 = date(2011, 3, 29), date(2011, 3, 31), date(2011, 4, 1), date(2011, 4, 4)
    futures = {date(2011, 3, 31): {d1: 10.0, d2: 20.0, d3: 99.0},       # the March contract (expires d2)
               date(2011, 4, 28): {d1: 1.0, d2: 2.0, d3: 30.0}}          # the April contract
    # d1, d2: March (the expiry day is still the expiring contract's); d3: April; d4: April has no bar -> 0
    assert near_month_daily_volume([d1, d2, d3, d4], futures) == [10.0, 20.0, 30.0, 0.0]
    assert near_month_daily_volume([d1], {}) == [0.0]
    assert near_month_daily_volume([date(2011, 5, 2)], futures) == [0.0]    # no stored contract expires on or after it
    assert near_month_daily_volume([d1], {date(2011, 3, 31): {d1: float("nan")}}) == [0.0]


def test_no_look_ahead_a_later_bar_changes_nothing_earlier():
    days = [date(2011, 3, 28) + timedelta(days=i) for i in range(4)]
    base = {date(2011, 3, 31): {d: float(i + 1) for i, d in enumerate(days)}}
    later = {date(2011, 3, 31): {**base[date(2011, 3, 31)], days[-1]: 999.0}, date(2011, 4, 28): {days[-1]: 5.0}}
    assert near_month_daily_volume(days[:-1], base) == near_month_daily_volume(days[:-1], later)


def _row(key, day, close, volume, source):
    end = datetime.combine(day, dtime(15, 30), IST).astimezone(UTC)
    return MdCandleRecord(instrument_key=key, timeframe="day", ts=end, source=source, version=1, open=close, high=close + 1,
                          low=close - 1, close=close, volume=volume, ingested_at=SEEDED)


def test_the_history_load_gives_an_index_its_futures_volume():
    days = _sessions(30, end=date(2011, 2, 25))
    expiry_a, expiry_b = days[14], date(2011, 3, 31)          # the first contract expires mid-window, then the next
    rows = [_row("NSE_INDEX:NIFTYBANK", d, 1000.0 + i, 0, "nse_bhav:index") for i, d in enumerate(days)]
    rows += [_row(f"NFO:BANKNIFTY:FUT:{expiry_a.isoformat()}", d, 1000.0, 100 + i, "nse_bhav:fo") for i, d in enumerate(days[:15])]
    rows += [_row(f"NFO:BANKNIFTY:FUT:{expiry_b.isoformat()}", d, 1000.0, 5000 + i, "nse_bhav:fo")
             for i, d in enumerate(days) if d != days[20]]           # one session without a bar of the near month
    _seed(*rows)
    from app.screener.history_routes import Universe, load

    async def go():
        async with _session_factory() as session:
            return await load(session, Universe(symbols=["NIFTY BANK"]), days[0], days[-1])
    frames, _, notes = _run(go())
    frame = frames["NIFTY BANK"]
    assert H.session_dates(frame.index) == days
    want = [100.0 + i for i in range(15)] + [0.0 if i == 20 else 5000.0 + i for i in range(15, 30)]
    assert frame["volume"].tolist() == want
    assert not any("Unadjusted" in n and "NIFTY BANK" in n for n in notes)
    screened = screen_frame(frame)                                  # what the screen reads: 0 -> no volume data
    assert np.isnan(screened["volume"].iloc[20]) and screened["volume"].iloc[19] == 5019.0


def test_a_bse_index_has_no_stored_future_so_its_volume_is_not_available():
    days = _sessions(5, end=date(2011, 2, 25))
    _seed(*[_row("BSE_INDEX:SENSEX", d, 20000.0, 0, "bse_bhav:index") for d in days])
    from app.screener.history_routes import Universe, load

    async def go():
        async with _session_factory() as session:
            return await load(session, Universe(symbols=["SENSEX"]), days[0], days[-1])
    frames, _, _ = _run(go())
    frame = frames["SENSEX"]
    assert len(frame) == 5 and screen_frame(frame)["volume"].isna().all()
