"""INV-A item 5 (owner 12 Dec): the saved study's "Results" and "News" sections - read when saved, as known at the
study's time, printed in the PDF and written to the CSV tables; "not available" with a reason otherwise."""
import json
import uuid
from datetime import UTC, date, datetime

from sqlalchemy import delete

from app.db.models import CompanyRecord, FinancialPeriodVersionRecord, NewsEventRecord, User
from app.fundamentals import pit
from app.study import csv_export as CSV
from app.study import research_sections as RS
from app.study import snapshot as S
from tests.test_auth_api import _session_factory
from tests.test_m77_sx5_sections_csv import _snap, _text
from tests.test_n3_lg3_fundamentals import _period, _run

WHEN = datetime(2026, 9, 2, tzinfo=UTC)


def _v(label, end, known, eps, version=1, kind="QUARTER"):
    return pit.Version(kind, label, end, version, {"revenue": 1000.0, "ebitda": 200.0, "pat": 100.0, "eps": eps}, known)


def test_results_part_keeps_what_was_known_at_the_study_time_newest_first():
    versions = [_v("Q4FY26", date(2026, 3, 31), datetime(2026, 5, 11, tzinfo=UTC), 12.0),
                _v("Q1FY27", date(2026, 6, 30), datetime(2026, 8, 10, tzinfo=UTC), 13.0),
                _v("Q1FY27", date(2026, 6, 30), datetime(2026, 8, 20, tzinfo=UTC), 11.0, version=2),       # restated
                _v("Q2FY27", date(2026, 9, 30), datetime(2026, 11, 10, tzinfo=UTC), 99.0),                  # known after: never shown
                _v("FY26", date(2026, 3, 31), datetime(2026, 5, 20, tzinfo=UTC), 50.0, kind="ANNUAL")]
    part = RS.results_part(versions, WHEN)
    assert [(r["period"], r["eps"], r["restated"]) for r in part["quarters"]] == [("Q1FY27", 11.0, True), ("Q4FY26", 12.0, False)]
    assert [r["period"] for r in part["years"]] == ["FY26"]
    assert RS.results_part(versions, datetime(2026, 5, 1, tzinfo=UTC)) == {"reason": RS.NO_RESULTS}


def test_news_part_keeps_only_this_symbol_newest_first():
    rows = [{"id": 1, "at": "2026-09-01T04:00:00+00:00", "headline": "Old item", "symbols": ["AAA"], "source": "Feed X", "unverified": True},
            {"id": 2, "at": "2026-09-02T04:00:00+00:00", "headline": "New item", "symbols": ["aaa", "BBB"], "source": "Cited entry"},
            {"id": 3, "at": "2026-09-02T05:00:00+00:00", "headline": "Other symbol", "symbols": ["BBB"]}]
    part = RS.news_part(rows, "AAA")
    assert [i["headline"] for i in part["items"]] == ["New item", "Old item"] and part["items"][1]["unverified"] is True
    assert RS.news_part(rows, "CCC") == {"reason": RS.NO_NEWS}


def test_the_reads_use_the_stored_rows_of_the_viewer_and_the_shared_ones():
    sym = f"ZZR{uuid.uuid4().hex[:5].upper()}"

    async def go():
        async with _session_factory() as session:
            company = CompanyRecord(symbol=sym, name="Test", sector="Test", industry="Test")
            session.add(company)
            await session.flush()
            await pit.record_version(session, company.id, _period("Q1FY27", date(2026, 6, 30), pub=date(2026, 8, 10), eps=13.0),
                                     tenant_id=None, now=datetime(2026, 8, 10, tzinfo=UTC))
            for tenant, head in ((None, "Shared headline"), (999999, "Another organisation's headline")):
                session.add(NewsEventRecord(tenant_id=tenant, category="RESULTS", headline=head, event_date=date(2026, 9, 1),
                                            affected_symbols_json=json.dumps([sym]), sentiment="NEUTRAL", source_json="{}",
                                            created_at=datetime(2026, 9, 1, tzinfo=UTC), origin="MANUAL"))
            await session.commit()
            viewer = User(id=1, tenant_id=1, email="x@example.invalid", hashed_password="x")
            got = (await RS.results_read(session, viewer, "EQ", sym, WHEN), await RS.results_read(session, viewer, "INDEX", sym, WHEN),
                   await RS.news_read(session, viewer, sym, WHEN), await RS.news_read(session, viewer, sym, datetime(2026, 8, 1, tzinfo=UTC)))
            await session.execute(delete(NewsEventRecord).where(NewsEventRecord.affected_symbols_json == json.dumps([sym])))
            await session.execute(delete(FinancialPeriodVersionRecord).where(FinancialPeriodVersionRecord.company_id == company.id))
            await session.execute(delete(CompanyRecord).where(CompanyRecord.id == company.id))
            await session.commit()
            return got
    eq, index, news, early = _run(go())
    assert [r["eps"] for r in eq["quarters"]] == [13.0]
    assert index == {"reason": RS.NOT_A_COMPANY}
    assert [i["headline"] for i in news["items"]] == ["Shared headline"] and news["items"][0]["source"] == "Cited entry"
    assert early == {"reason": RS.NO_NEWS}                                                    # stored after the study time


def test_the_pdf_and_csv_carry_both_sections_or_say_why_not():
    results = RS.results_part([_v("Q1FY27", date(2026, 6, 30), datetime(2026, 8, 10, tzinfo=UTC), 13.0)], WHEN)
    news = RS.news_part([{"id": 1, "at": "2026-09-01T04:00:00+00:00", "headline": "A plain headline", "symbols": ["NIFTY BANK"],
                          "source": "Feed X", "unverified": True}], "NIFTY BANK")
    snap = _snap(results=results, news=news)
    assert {"results", "news"} <= set(snap["sections"]) and snap["data"]["results"]["quarters"][0]["period"] == "Q1FY27"
    text = _text(snap)
    assert "Results" in text and "Q1FY27" in text and "Profit after tax" in text
    assert "A plain headline" in text and "unverified feed" in text
    tables = CSV.tables(snap)
    assert tables["results"].decode().splitlines()[0].startswith("period_type,period,period_end,restated,revenue,ebitda,pat,eps")
    assert "A plain headline" in tables["news"].decode()
    missing = _snap(results={"reason": RS.NOT_A_COMPANY}, news=None)
    assert missing["not_available"]["results"] == RS.NOT_A_COMPANY and missing["not_available"]["news"] == S.NOT_BUILT["news"]
    assert "results are kept for company shares only" in _text(missing)
