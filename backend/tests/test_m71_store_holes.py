"""Holes BETWEEN stored 1-minute rows (owner 16 Dec: the AMW A1 read showed "15 min: 25 bars missing" while a later bar
was stored, so the store-first read never fetched the missing session). `market_store.reader.top_up` now finds whole
sessions and runs of missing minutes between the first and the last stored bar (`stored_holes`), fetches those within
TOPUP_MAX_DAYS by REST (one fetch, the reader's own session), queues older ones, and reports what is still missing as a
HOLE gap - never a silently complete answer. Weekends and holidays are never a hole. Synthetic bars and a spy broker
only - no database, no network.
"""
import asyncio
import itertools
import time as clock
from datetime import UTC, date, datetime, time, timedelta

import pytest

from app.core.models import OHLCVBar
from app.market_data import api_budget
from app.market_data.calendar import IST
from app.market_store import models as M
from app.market_store import reader as R

DAY = date(2026, 10, 28)                                  # a Wednesday
MIN = timedelta(minutes=1)
_IDS = itertools.count(8_300_000 + (int(datetime.now(UTC).timestamp()) % 100_000) * 10)


@pytest.fixture(autouse=True)
def _no_queue(monkeypatch):
    """The gap-fill queue is never reached from these tests (a test that checks queuing sets its own)."""
    monkeypatch.setattr(R, "_gap_fill", lambda: None)
    R.reset_cache()


def at(day: date, hh: int, mm: int) -> datetime:
    return datetime.combine(day, time(hh, mm), IST).astimezone(UTC)


def session(day: date, frm: tuple[int, int] = (9, 15), to: tuple[int, int] = (15, 30), base: float = 1000.0) -> list[OHLCVBar]:
    """START-stamped 1-minute bars of `day` from `frm` (inclusive) to `to` (exclusive)."""
    out, ts, end, i = [], at(day, *frm), at(day, *to), 0
    while ts < end:
        out.append(OHLCVBar(timestamp=ts, open=base + i, high=base + i + 2, low=base + i - 2, close=base + i + 1, volume=10.0))
        ts += MIN
        i += 1
    return out


class Spy:
    """A broker adapter: 1-minute bars at 2000 + minute index for every weekday asked (minus `lacks`), counting calls."""

    def __init__(self, lacks: set[date] | None = None):
        self.history: list[tuple[datetime, datetime]] = []
        self.intraday = 0
        self.lacks = lacks or set()
        self.today = DAY

    @property
    def taken(self) -> int:
        return len(self.history) + self.intraday

    def _day(self, d: date) -> list[OHLCVBar]:
        return [] if d in self.lacks or d.weekday() >= 5 else session(d, base=2000.0)

    async def get_historical_data(self, symbol, exchange, interval, start, end):
        self.history.append((start, end))
        out, d = [], start.astimezone(IST).date()
        while d <= end.astimezone(IST).date():
            out += self._day(d)
            d += timedelta(days=1)
        return out

    async def get_intraday_candles(self, symbol, exchange, interval):
        self.intraday += 1
        return self._day(self.today)


def stored(bars: list[OHLCVBar], start: datetime, end: datetime, interval: str = "15m", sym: str = "HOLES") -> R._Stored:
    out = R._Stored(sym, "NSE", interval)
    out.start, out.end, out.minutes = start, end, bars
    return out


def read(bars, now, *, spy=None, holidays=frozenset(), days=3, interval="15m", budgeted=None, sym="HOLES"):
    rest = None if spy is None else M.RestSource(adapter=spy, record_id=next(_IDS), broker="upstox")
    st = stored(bars, now - timedelta(days=days), now, interval, sym)
    return asyncio.run(R.top_up(st, rest=rest, budgeted=budgeted if budgeted is not None else spy, now=now, holidays=set(holidays)))


def day_starts(frame, day: date) -> list[time]:
    return [t.tz_convert(IST).time() for t in frame.index if t.tz_convert(IST).date() == day]


FULL_15M = [(datetime.combine(DAY, time(9, 15)) + k * timedelta(minutes=15)).time() for k in range(25)]


# --- detection ------------------------------------------------------------------------------------------------------------

def test_weekends_holidays_and_short_skips_are_never_holes():
    fri, mon, tue = DAY - timedelta(days=5), DAY - timedelta(days=2), DAY - timedelta(days=1)
    bars = session(fri) + session(mon) + session(DAY)                         # Tue missing
    assert R.stored_holes(bars, {tue}) == []                                  # Tue a holiday, Sat / Sun a weekend
    assert R.stored_holes(bars, set()) == [(at(tue, 9, 15), at(tue, 15, 30))]   # Tue a trading day: its session
    thin = [b for b in session(DAY) if not at(DAY, 11, 0) <= b.timestamp < at(DAY, 11, 0) + (R.HOLE_MIN_MINUTES - 1) * MIN]
    assert R.stored_holes(thin, set()) == []                                  # fewer than HOLE_MIN_MINUTES missing


def test_a_partial_session_is_a_hole_even_when_a_later_bar_is_stored():
    """The owner's case: the session's bars from the open to 15:15 missing while the 15:29 minute (END 15:30) is stored."""
    prev = DAY - timedelta(days=1)
    bars = session(prev) + session(DAY, (15, 29), (15, 30))
    assert R.stored_holes(bars, set()) == [(at(DAY, 9, 15), at(DAY, 15, 29))]


# --- top-up: fetch, queue, report -----------------------------------------------------------------------------------------

def test_a_hole_in_the_middle_is_fetched_once_and_filled():
    prev = DAY - timedelta(days=1)
    now = datetime.combine(DAY, time(16, 0), IST)
    bars = session(prev) + session(DAY, (15, 29), (15, 30))                    # the 16 Dec screenshot: only the last minute
    spy = Spy()
    got = read(bars, now, spy=spy)
    assert spy.history == [] and spy.intraday == 1 and got.rest_calls == 1    # the hole is in today's session: one call
    assert day_starts(got.frame, DAY) == FULL_15M and day_starts(got.frame, prev) == FULL_15M
    assert not [g for g in got.gaps if g.kind == M.HOLE]
    assert got.source == "lake:intraday+broker:upstox" and got.topped_up_bars == 374
    assert got.frame.loc[at(DAY, 9, 15)].open == 2000.0                       # the broker's bar fills the hole
    assert got.frame.loc[at(prev, 9, 15)].open == 1000.0                      # the store's own bars win where both exist


def test_a_filled_hole_is_kept_and_a_second_read_makes_no_call():
    tue, mon = DAY - timedelta(days=1), DAY - timedelta(days=2)
    now = datetime.combine(DAY, time(16, 0), IST)
    bars = session(mon) + session(DAY)                                        # a whole session (Tue) missing
    spy = Spy()
    rest = M.RestSource(adapter=spy, record_id=next(_IDS), broker="upstox")
    st = stored(bars, now - timedelta(days=3), now)
    got = asyncio.run(R.top_up(st, rest=rest, budgeted=spy, now=now, holidays=set()))
    assert len(spy.history) == 1 and spy.intraday == 0                       # the hole ends before today: history only
    assert day_starts(got.frame, tue) == FULL_15M and not [g for g in got.gaps if g.kind == M.HOLE]
    again = asyncio.run(R.top_up(st, rest=rest, budgeted=spy, now=now, holidays=set()))
    assert spy.taken == 1 and again.rest_calls == 0 and again.frame.equals(got.frame)


def test_a_hole_older_than_the_top_up_window_is_queued_never_fetched(monkeypatch):
    now = datetime.combine(DAY, time(16, 0), IST)
    old = DAY - timedelta(days=13)                                            # Thursday two weeks back
    days = [DAY - timedelta(days=k) for k in range(14, -1, -1)]
    bars = [b for d in days if d.weekday() < 5 and d != old for b in session(d)]
    queued = []
    monkeypatch.setattr(R, "_gap_fill", lambda: (lambda s, i, a, b: queued.append((s, i, a, b))))
    spy = Spy()
    got = read(bars, now, spy=spy, days=15)
    holes = [g for g in got.gaps if g.kind == M.HOLE]
    assert spy.taken == 0 and got.rest_calls == 0                             # nothing in the window to fetch
    assert len(holes) == 1 and holes[0].queued and holes[0].reason == M.HOLE_MISSING
    assert (holes[0].start, holes[0].end) == (at(old, 9, 15), at(old, 15, 30))
    assert ("HOLES", "15m", at(old, 9, 15), at(old, 15, 30)) in queued
    assert day_starts(got.frame, old) == []                                   # never filled with zeros or copies


def test_no_hole_no_extra_fetch():
    now = datetime.combine(DAY, time(16, 0), IST)
    bars = [b for k in (2, 1, 0) for b in session(DAY - timedelta(days=k))]
    spy = Spy()
    got = read(bars, now, spy=spy)
    assert spy.taken == 0 and got.rest_calls == 0 and got.source == "lake:intraday" and not got.gaps


def test_a_hole_on_a_holiday_is_no_hole_and_no_fetch():
    now = datetime.combine(DAY, time(16, 0), IST)
    tue = DAY - timedelta(days=1)
    bars = session(DAY - timedelta(days=2)) + session(DAY)
    spy = Spy()
    got = read(bars, now, spy=spy, holidays={tue})
    assert spy.taken == 0 and not got.gaps


def test_without_an_own_session_or_with_the_budget_used_the_hole_is_a_reported_gap():
    now = datetime.combine(DAY, time(16, 0), IST)
    tue = DAY - timedelta(days=1)
    bars = session(DAY - timedelta(days=2)) + session(DAY)
    nosession = read(bars, now)
    assert [(g.start, g.end, g.reason) for g in nosession.gaps if g.kind == M.HOLE] == [(at(tue, 9, 15), at(tue, 15, 30), M.HOLE_MISSING)]

    class Refused(Spy):
        async def get_historical_data(self, *a, **k):
            raise api_budget.BudgetUsed("budget")
    refused = read(bars, now, spy=Refused())
    assert [g.kind for g in refused.gaps] == [M.HOLE] and refused.served      # the stored bars still serve


def test_a_hole_the_broker_cannot_fill_stays_a_gap_and_is_not_kept_as_complete():
    now = datetime.combine(DAY, time(13, 5), IST)
    tue = DAY - timedelta(days=1)
    bars = session(DAY - timedelta(days=2)) + session(DAY, (9, 15), (13, 0))
    spy = Spy(lacks={tue})
    got = read(bars, now, spy=spy)
    assert len(spy.history) == 1 and [g.kind for g in got.gaps] == [M.HOLE]
    left = [exp - clock.monotonic() for name, (exp, _) in R._LOCAL_CACHE.items() if ":HOLES:" in name]
    assert left and max(left) <= 15 * 60                                      # kept only until the next 15 min bar closes


def test_newest_and_a_hole_are_one_fetch():
    now = datetime.combine(DAY, time(13, 5), IST)
    tue = DAY - timedelta(days=1)
    bars = session(DAY - timedelta(days=2)) + session(DAY, (9, 15), (11, 0))  # Tue missing AND the store behind today
    spy = Spy()
    got = read(bars, now, spy=spy)
    assert len(spy.history) == 1 and spy.intraday == 1                       # one history call from the hole + today's
    assert spy.history[0][0] == at(tue, 9, 15)
    assert day_starts(got.frame, tue) == FULL_15M and not got.gaps
    assert day_starts(got.frame, DAY)[-1] == time(12, 45)                     # the 13:00 bar is still forming at 13:05
