"""INV-A item 1 (owner 12 Dec): delivery % and the number of trades per NSE cash instrument and day.

Source: the exchange's full bhavcopy `sec_bhavdata_full_<DDMMYYYY>.csv` (columns SYMBOL, SERIES, DATE1, ..., TTL_TRD_QNTY,
TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER). It is the backfill's fourth segment `deliv`
(`app.market_lake.bhavcopy_backfill`): the same polite fetch, state rows, manual upload and nightly catch-up as the
other files. Stored in `md_delivery_daily`, keyed like the daily bars (`NSE:<SYMBOL>`). A cell the exchange prints as
"-" (no delivery figure for that series) is stored as NULL, never as 0. A re-load of a day replaces that day's rows.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Dict, List, Optional, Sequence

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import MdDeliveryDailyRecord
from app.market_lake import bhavcopy
from app.market_lake.bhavcopy import BhavcopyRefused

SEGMENT = "deliv"
FILE_FORMAT = "cm_full"
NEEDED = {"SYMBOL", "SERIES", "DATE1", "NOOFTRADES", "DELIVQTY", "DELIVPER"}
R = MdDeliveryDailyRecord


@dataclass
class DeliveryRow:
    instrument_key: str
    series: str
    traded_qty: Optional[int]
    trades: Optional[int]
    deliv_qty: Optional[int]
    deliv_pct: Optional[float]


@dataclass
class ParsedDelivery:
    trade_date: date
    rows: List[DeliveryRow]
    rows_read: int
    skipped: Dict[str, int]


def url(day: date) -> str:
    return f"{bhavcopy.ARCHIVE}/products/content/sec_bhavdata_full_{day:%d%m%Y}.csv"


def file_name(day: date) -> str:
    return f"sec_bhavdata_full_{day:%d%m%Y}.csv"


def parse(content: bytes, series: Sequence[str] = ("EQ", "BE", "BZ", "SM", "ST", "SZ")) -> ParsedDelivery:
    """One full-bhavcopy file -> its trade date and one row per instrument (the first listed series wins when a
    symbol trades in two, the same rule as the cash bars)."""
    headers, rows = bhavcopy._table(bhavcopy.decode(content))
    missing = NEEDED - set(headers)
    if missing:
        raise BhavcopyRefused(f"not a full bhavcopy with delivery (missing {', '.join(sorted(missing))})")
    day = bhavcopy._one_date([bhavcopy._iso_or_text(r.get("DATE1", "")) for r in rows], "DATE1")
    rank = {s.upper(): i for i, s in enumerate(series)}
    skipped: Dict[str, int] = {}
    seen: Dict[str, DeliveryRow] = {}
    for r in rows:
        symbol, ser = r.get("SYMBOL", "").upper(), r.get("SERIES", "").upper()
        if not symbol:
            skipped["no_symbol"] = skipped.get("no_symbol", 0) + 1
            continue
        if ser not in rank:
            skipped["other_series"] = skipped.get("other_series", 0) + 1
            continue
        key = f"NSE:{symbol}"[: bhavcopy.MAX_KEY]
        pct = bhavcopy._num(r.get("DELIVPER", ""))
        row = DeliveryRow(key, ser, bhavcopy._int(r.get("TTLTRDQNTY", "")), bhavcopy._int(r.get("NOOFTRADES", "")),
                          bhavcopy._int(r.get("DELIVQTY", "")), pct if pct is not None and 0 <= pct <= 100 else None)
        held = seen.get(key)
        if held is None or rank[ser] < rank[held.series]:
            seen[key] = row
    return ParsedDelivery(day, sorted(seen.values(), key=lambda x: x.instrument_key), len(rows), skipped)


async def store(session: AsyncSession, parsed: ParsedDelivery, *, now: datetime) -> int:
    """Replaces the day's rows with the file's. Does not commit."""
    await session.execute(delete(R).where(R.trade_date == parsed.trade_date))
    session.add_all([R(instrument_key=x.instrument_key, series=x.series, trade_date=parsed.trade_date, traded_qty=x.traded_qty,
                       trades=x.trades, deliv_qty=x.deliv_qty, deliv_pct=x.deliv_pct, ingested_at=now) for x in parsed.rows])
    await session.flush()
    return len(parsed.rows)


# --- reading ---------------------------------------------------------------------------------------------------------
async def on_day(session: AsyncSession, keys: Sequence[str], day: date) -> Dict[str, R]:
    """{instrument_key: row} for `day` (missing keys are simply absent)."""
    if not keys:
        return {}
    got = await session.scalars(select(R).where(R.trade_date == day, R.instrument_key.in_(list(keys))))
    return {r.instrument_key: r for r in got}


async def series_of(session: AsyncSession, key: str, start: date, end: date) -> List[R]:
    """One instrument's rows from `start` to `end`, oldest first (no look-ahead: nothing after `end`)."""
    got = await session.scalars(select(R).where(R.instrument_key == key, R.trade_date >= start, R.trade_date <= end)
                                .order_by(R.trade_date))
    return list(got)


async def latest_day(session: AsyncSession, on_or_before: Optional[date] = None) -> Optional[date]:
    from sqlalchemy import func
    q = select(func.max(R.trade_date))
    if on_or_before is not None:
        q = q.where(R.trade_date <= on_or_before)
    return await session.scalar(q)
