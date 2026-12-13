"""INV-A item 4 (owner 12 Dec): each sector of the daily report against the previous stored report."""
from app.daily_report import inputs, pdf


def _rows(spec):
    return [{"kind": "EQ", "missing": False, "sector": sec, "change_pct": ch, "symbol": f"S{i}"} for i, (sec, ch) in enumerate(spec)]


def test_change_against_the_previous_report_and_the_most_improved_sector():
    now = inputs.sectors(_rows([("Bank", 1.0), ("Bank", 2.0), ("Bank", -1.0), ("IT", -1.0), ("IT", 1.0), ("Auto", 0.5)]))
    assert {s["sector"]: s["adv_pct"] for s in now} == {"Bank": 66.7, "IT": 50.0, "Auto": 100.0}
    before = [{"sector": "Bank", "stocks": 3, "avg_change_pct": -0.5, "advances": 1, "declines": 2, "adv_pct": 33.3},
              {"sector": "IT", "stocks": 2, "avg_change_pct": 0.5, "advances": 2, "declines": 0}]          # stored before adv_pct existed
    best = inputs.sector_change(now, before)
    by = {s["sector"]: s for s in now}
    assert (by["Bank"]["prev_adv_pct"], by["Bank"]["adv_pct_change"], by["Bank"]["avg_change_vs_prev"]) == (33.3, 33.4, 1.17)
    assert (by["IT"]["prev_adv_pct"], by["IT"]["adv_pct_change"], by["IT"]["avg_change_vs_prev"]) == (100.0, -50.0, -0.5)
    assert (by["Auto"]["prev_adv_pct"], by["Auto"]["adv_pct_change"]) == (None, None)                     # new sector: no change
    assert best == "Bank"


def test_no_previous_report_or_no_rise_gives_no_most_improved():
    now = inputs.sectors(_rows([("Bank", -1.0)]))
    assert inputs.sector_change(now, None) is None and now[0]["adv_pct_change"] is None
    assert inputs.sector_change(now, [{"sector": "Bank", "stocks": 1, "advances": 1, "avg_change_pct": 1.0, "adv_pct": 100.0}]) is None


def test_the_pdf_draws_the_change_column():
    now = inputs.sectors(_rows([("Bank", 1.0)]))
    inputs.sector_change(now, [{"sector": "Bank", "stocks": 1, "advances": 0, "avg_change_pct": -1.0, "adv_pct": 0.0}])
    report = {"trade_date": "2026-12-11", "info_line": "x", "index": [], "stocks": [], "breadth": {}, "sectors": now,
              "most_improved_sector": "Bank", "previous_trade_date": "2026-12-10", "sections": {}, "leaders": [], "laggards": [], "missing": []}
    data = pdf.report_pdf(report)
    assert data[:4] == b"%PDF" and len(data) > 1000


def test_the_previous_report_is_the_newest_stored_one_before_the_day():
    import json
    from datetime import date

    from sqlalchemy import delete

    from app.daily_report import build
    from app.db.models import SharedDailyReportRecord as Rep
    from tests.test_auth_api import _session_factory, client  # noqa: F401 - the app + its database
    from tests.test_hb1_bhavcopy_backfill import _run

    async def go():
        async with _session_factory() as session:
            await session.execute(delete(Rep))
            session.add_all([Rep(trade_date=date(2026, 12, 8), status="ok", content_json=json.dumps({"sectors": [{"sector": "Old"}]})),
                             Rep(trade_date=date(2026, 12, 9), status="ok", content_json=json.dumps({"sectors": [{"sector": "Bank"}]})),
                             Rep(trade_date=date(2026, 12, 10), status="failed", content_json=None),
                             Rep(trade_date=date(2026, 12, 11), status="ok", content_json=json.dumps({"sectors": [{"sector": "Same day"}]}))])
            await session.commit()
            got = (await build._previous_sectors(session, date(2026, 12, 11)), await build._previous_sectors(session, date(2026, 12, 8)))
            await session.execute(delete(Rep))
            await session.commit()
            return got
    (day, sectors), none = _run(go())
    assert day == "2026-12-09" and sectors == [{"sector": "Bank"}]                 # a failed run and the day itself are skipped
    assert none == (None, None)
