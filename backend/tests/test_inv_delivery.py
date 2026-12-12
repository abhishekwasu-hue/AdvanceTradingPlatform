"""INV-A item 1 (owner 12 Dec): delivery % and number of trades from NSE's full bhavcopy into md_delivery_daily.

No network: the archive is the fake fetcher of the HB1 tests."""
from datetime import date

import pytest
from sqlalchemy import select

from app.daily_report import inputs
from app.daily_report.universe import Item
from app.db.models import HistoryBackfillFileRecord as F
from app.db.models import MdDeliveryDailyRecord as R
from app.market_lake import bhavcopy, delivery
from app.market_lake import bhavcopy_backfill as hb1
from app.market_lake.bhavcopy import BhavcopyRefused
from tests.test_auth_api import _session_factory, client  # noqa: F401 - the app + its database
from tests.test_hb1_bhavcopy_backfill import Archive, _flag, _run

DAY = date(2026, 12, 11)
FULL = """SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, LAST_PRICE, CLOSE_PRICE, AVG_PRICE, TTL_TRD_QNTY, TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER
AAA, EQ, 11-Dec-2026, 100.00, 101.00, 103.00, 99.00, 102.00, 102.50, 101.20, 200000, 202.40, 5400, 140000, 70.00
AAA, BE, 11-Dec-2026, 100.00, 101.00, 103.00, 99.00, 102.00, 102.50, 101.20, 10, 0.01, 2, 10, 100.00
BBB, EQ, 11-Dec-2026, 50.00, 50.00, 51.00, 49.00, 50.50, 50.40, 50.10, 90000, 45.09, 1200, -, -
CCC, N1, 11-Dec-2026, 1000.00, 1000.00, 1000.00, 1000.00, 1000.00, 1000.00, 1000.00, 5, 0.05, 1, 5, 100.00
"""


def test_parse_keeps_the_first_series_and_stores_a_dash_as_null():
    p = delivery.parse(FULL.encode())
    assert p.trade_date == DAY and p.rows_read == 4 and p.skipped == {"other_series": 1}
    rows = {r.instrument_key: r for r in p.rows}
    assert set(rows) == {"NSE:AAA", "NSE:BBB"}
    a, b = rows["NSE:AAA"], rows["NSE:BBB"]
    assert (a.series, a.traded_qty, a.trades, a.deliv_qty, a.deliv_pct) == ("EQ", 200000, 5400, 140000, 70.0)
    assert (b.trades, b.deliv_qty, b.deliv_pct) == (1200, None, None)        # "-" is unknown, never 0


def test_a_file_without_delivery_columns_is_refused():
    with pytest.raises(BhavcopyRefused):
        delivery.parse(b"SYMBOL,SERIES,TOTTRDQTY\nAAA,EQ,10\n")


def test_deliv_is_a_backfill_segment_and_reloading_a_day_replaces_its_rows():
    assert "deliv" in hb1.ALL_SEGMENTS and "deliv" not in hb1.SEGMENTS      # nightly / on request, not a default history run
    assert bhavcopy.candidate_files("deliv", DAY) == [(
        "https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_11122026.csv", "sec_bhavdata_full_11122026.csv")]
    _flag(True)
    archive = Archive()
    archive.put("deliv", DAY, FULL)
    s = _run(hb1.run_backfill(_session_factory, start=DAY, end=DAY, segments=["deliv"], fetcher=archive))
    assert (s.done, s.failed, s.refused) == (1, 0, 0)

    async def read():
        async with _session_factory() as session:
            state = await session.scalar(select(F).where(F.segment == "deliv", F.trade_date == DAY))
            rows = list(await session.scalars(select(R).where(R.trade_date == DAY).order_by(R.instrument_key)))
            return state, rows
    state, rows = _run(read())
    assert state.status == "done" and state.file_format == "cm_full" and state.rows_loaded == 2
    assert [(r.instrument_key, r.trades, r.deliv_pct) for r in rows] == [("NSE:AAA", 5400, 70.0), ("NSE:BBB", 1200, None)]

    changed = FULL.replace("5400, 140000, 70.00", "5500, 150000, 75.00")
    out = _run(hb1.ingest_upload(_session_factory, "deliv", DAY, changed.encode(), "sec_bhavdata_full_11122026.csv"))
    assert out["status"] == "done"
    _, rows = _run(read())
    assert [(r.instrument_key, r.trades, r.deliv_pct) for r in rows] == [("NSE:AAA", 5500, 75.0), ("NSE:BBB", 1200, None)]

    async def report_figures():
        async with _session_factory() as session:
            return (await inputs._delivery(session, Item("AAA", "EQ"), DAY), await inputs._delivery(session, Item("BBB", "EQ"), DAY),
                    await inputs._delivery(session, Item("NIFTY 50", "INDEX"), DAY),
                    await inputs._delivery(session, Item("AAA", "EQ"), date(2026, 12, 10)))
    assert _run(report_figures()) == ((75.0, 5500), (None, 1200), (None, None), (None, None))


def test_atp_sh_delivery_backfill_command():
    """The owner fills the delivery figures with ONE command: the deliv segment only, a date range, resumable."""
    from pathlib import Path
    sh = (Path(__file__).resolve().parents[2] / "deploy" / "atp.sh").read_text()
    assert "    delivery-backfill) cmd_delivery_backfill \"$@\" ;;" in sh
    assert "#   /opt/atp/deploy/atp.sh delivery-backfill [DAYS]" in sh
    body = sh[sh.index("cmd_delivery_backfill() {"):]
    body = body[:body.index("\n}\n")]
    assert "python -m app.market_lake.bhavcopy_backfill run --from \"$from\" --to \"$to\" --segments deliv" in body
    assert "run as the deploy user" in body and "DRY_RUN" in body and "-le 1000" in body
