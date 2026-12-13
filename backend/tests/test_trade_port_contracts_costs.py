"""Trade port, part B: the dated NSE expiry calendar / lot sizes (app.instruments.expiry_calendar) and the dated India
cost model (app.execution.india_costs) with its AiAlgoDesk integration (PaperBroker, the option backtester's calendar).

Tests ported from Trade@0df3e09d0aa5942e3352327d5b998c5f6939ac61, tests/test_elliott_e3.py (calendar / choice / DTE /
lot / costs), plus AiAlgoDesk integration tests."""
import datetime as dt

import pandas as pd
import pytest

from app.backtest.options import ExpiryCalendar, lot_size_on
from app.execution import india_costs as CO
from app.execution.paper_broker import PaperBroker
from app.instruments import expiry_calendar as CT
from app.instruments import expiry_data


def weekdays(a, b, minus=()):
    d, out = pd.Timestamp(a).date(), []
    while d <= pd.Timestamp(b).date():
        if d.weekday() < 5 and d not in {pd.Timestamp(x).date() for x in minus}:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def D(x):
    return pd.Timestamp(x).date()


# --- expiry calendar / choice (ported) -----------------------------------------------------------------------------------
def test_rule_expiries_weekday_and_holiday_shift():
    # The rule calendar now serves only underlyings without NSE data (SENSEX: Thursday since Sep 2025).
    cal = CT.TradingCalendar(weekdays("2026-09-01", "2026-11-30", minus=["2026-10-02", "2026-10-22"]))
    ex = dict(CT.rule_expiries(cal, "2026-09-15", "2026-10-31", "SENSEX"))
    assert ex[D("2026-09-24")] == "monthly" and ex[D("2026-10-08")] == "weekly"
    assert D("2026-10-21") in ex and D("2026-10-22") not in ex                     # Thursday holiday -> the trading day before
    assert ex[D("2026-10-29")] == "monthly"


def test_nifty_has_no_rule_and_its_book_reads_the_exchange_dates():
    with pytest.raises(expiry_data.ExpiryDataMissing):                         # data, not a rule
        CT.rule_expiries(CT.TradingCalendar(weekdays("2018-01-01", "2018-12-31")), "2018-03-01", "2018-04-30")
    book = CT.ExpiryBook(CT.TradingCalendar(weekdays("2018-01-01", "2024-12-31")))
    assert book.source == "listed"
    ex = {e: k for e, k, _ in book.items if D("2018-03-01") <= e <= D("2018-04-30")}
    # monthly only before weeklies; March 2018 on Wed 28 - NSE moved it off the Mahavir Jayanti holiday
    assert ex == {D("2018-03-28"): "monthly", D("2018-04-26"): "monthly"}
    ex2 = {e: k for e, k, _ in book.items if e.year == 2024 and e.month == 10}
    assert D("2024-10-03") in ex2 and ex2[D("2024-10-31")] == "monthly" and all(d.weekday() == 3 for d in ex2)


def test_choose_expiry_today_moves_to_the_next():
    cal = CT.TradingCalendar(weekdays("2026-09-01", "2026-11-30", minus=["2026-10-02"]))
    book = CT.ExpiryBook(cal, start="2026-09-01", end="2026-11-30")
    assert book.choose(pd.Timestamp("2026-09-28 10:00"))[0] == D("2026-09-29")
    assert book.choose(pd.Timestamp("2026-09-29 13:00"))[0] == D("2026-10-06")     # expiry today -> the next one
    assert book.choose(pd.Timestamp("2026-10-06 09:45"))[0] == D("2026-10-13")
    assert book.choose(pd.Timestamp("2026-10-05 12:30"))[0] == D("2026-10-06")
    assert book.choose(pd.Timestamp("2026-10-05 12:30"), skip=1)[0] == D("2026-10-13")
    assert book.choose(pd.Timestamp("2026-10-05"), min_dte=2)[0] == D("2026-10-13")


def test_listed_book_respects_listing_date():
    cal = CT.TradingCalendar(weekdays("2026-09-01", "2026-11-30"))
    listed = pd.DataFrame({"expiry": [D("2026-10-06"), D("2026-10-13")], "kind": ["weekly", "weekly"],
                           "first_seen": [D("2026-09-01"), D("2026-10-07")]})
    book = CT.ExpiryBook(cal, listed)
    assert book.source == "listed"
    assert book.choose(pd.Timestamp("2026-10-06 10:00")) is None                    # 13 Oct not listed yet (causal)
    assert book.choose(pd.Timestamp("2026-10-07 10:00"))[0] == D("2026-10-13")


def test_dte_days_and_fraction():
    cal = CT.TradingCalendar(weekdays("2026-09-01", "2026-11-30", minus=["2026-10-02"]))
    assert CT.dte_days(cal, D("2026-10-05"), D("2026-10-06")) == 1                  # Monday -> Tuesday
    assert CT.dte_frac(cal, pd.Timestamp("2026-10-05 12:30"), D("2026-10-06")) == pytest.approx((180 + 375) / 375)
    assert CT.dte_frac(cal, pd.Timestamp("2026-10-05 12:30"), D("2026-10-06"), "whole_days") == 1.0
    assert CT.dte_days(cal, D("2026-10-01"), D("2026-10-06")) == 2                  # 2 Oct holiday -> only 5 and 6 Oct
    assert CT.dte_days(cal, D("2026-10-06"), D("2026-10-06")) == 0


def test_lot_size_by_expiry_boundaries_and_listed_override():
    assert CT.lot_size("2019-06-27") == 75 and CT.lot_size("2022-06-30") == 50
    assert CT.lot_size("2024-04-25") == 50 and CT.lot_size("2024-05-02") == 25
    assert CT.lot_size("2024-11-14") == 25 and CT.lot_size("2024-11-21") == 75
    assert CT.lot_size("2025-12-30") == 75 and CT.lot_size("2026-01-06") == 65          # keyed by expiry (from the 6 Jan weekly)
    assert CT.lot_size("2026-10-06", listed_lots={D("2026-10-06"): 75.0}) == 75


def test_calendar_from_spot_drops_muhurat_and_weekend_sessions():
    rows = []
    for d in weekdays("2021-10-25", "2021-11-12", minus=["2021-11-05"]):
        n = 60 if d == D("2021-11-04") else 375                                   # 4 Nov 2021 = Diwali muhurat (one hour)
        rows += [pd.Timestamp(d) + pd.Timedelta(hours=9, minutes=15 + i) for i in range(n)]
    rows += [pd.Timestamp("2021-10-31 18:15") + pd.Timedelta(minutes=i) for i in range(60)]   # a Sunday special session
    cal = CT.TradingCalendar.from_spot(pd.DataFrame({"timestamp": rows}))
    assert not cal.is_trading(D("2021-11-04")) and not cal.is_trading(D("2021-10-31"))
    book = CT.ExpiryBook(cal, start="2021-10-25", end="2021-11-12")
    dates = [e for e, _, _ in book.items]
    assert D("2021-11-03") in dates and D("2021-11-04") not in dates                # the actual expiry was 3 Nov
    assert book.choose(pd.Timestamp("2021-11-03 10:00"))[0] == D("2021-11-11")
    assert CT.dte_days(cal, D("2021-11-01"), D("2021-11-03")) == 2


def test_rule_mode_weekly_not_before_listing():
    cal = CT.TradingCalendar(weekdays("2019-01-01", "2019-03-31"))
    book = CT.ExpiryBook(cal, start="2019-01-01", end="2019-03-31")
    assert book.choose(pd.Timestamp("2019-02-08 10:00"))[0] == D("2019-02-28")     # the 14 Feb weekly was listed on 11 Feb
    assert book.choose(pd.Timestamp("2019-02-12 10:00"))[0] == D("2019-02-14")


def test_sensex_weekday_by_date_and_unknown_underlying():
    assert CT.expiry_weekday("2024-06-03", "SENSEX") == 4 and CT.expiry_weekday("2025-03-03", "SENSEX") == 1
    assert CT.expiry_weekday("2026-10-05", "BSE SENSEX") == 3 and CT.strike_step("NIFTY 50") == 50
    with pytest.raises(KeyError):
        CT.expiry_weekday("2026-10-05", "RELIANCE")


# --- costs (ported + extended) -------------------------------------------------------------------------------------------
def test_stt_dates_and_sides():
    assert CO.rates("2016-05-31")["stt_sell"] == 0.00017 and CO.rates("2016-06-01")["stt_sell"] == 0.0005
    assert CO.rates("2026-03-31")["stt_sell"] == 0.001 and CO.rates("2026-04-01")["stt_sell"] == 0.0015
    sell = CO.leg_cost("2026-10-05", "sell", 40.0, 65)
    buy = CO.leg_cost("2026-10-05", "buy", 40.0, 65)
    assert sell["stt"] == pytest.approx(0.0015 * 40 * 65) and buy["stt"] == 0.0           # Rs 40 x 65 -> ~Rs 3.9
    # M68 PR-7 (TS1-070): no brokerage of AiAlgoDesk's by default; a trader's own ₹20 is passed by the caller
    assert buy["stamp"] > 0 and sell["stamp"] == 0.0 and sell["brokerage"] == 0.0
    assert CO.leg_cost("2026-10-05", "sell", 40.0, 65, brokerage_per_order=20.0)["brokerage"] == 20.0
    o = CO.spread_cost("2026-10-05", 20.0, 12.0, 65, opening=True, brokerage_per_order=20.0)
    assert o["stt"] == pytest.approx(0.0015 * 20 * 65) and o["brokerage"] == 40.0
    c = CO.spread_cost("2026-10-05", 20.0, 12.0, 65, opening=False)
    assert c["stt"] == pytest.approx(0.0015 * 12 * 65)                                     # closing: the long is sold


def test_segment_rates_and_delivery_both_sides():
    assert CO.rates("2026-10-05", "FUTURE")["stt_sell"] == 0.0005 and CO.rates("2025-06-02", "FUTURE")["stt_sell"] == 0.0002
    d_buy = CO.leg_cost("2026-10-05", "buy", 100.0, 10, "EQUITY_DELIVERY")
    i_buy = CO.leg_cost("2026-10-05", "buy", 100.0, 10, "EQUITY_INTRADAY")
    assert d_buy["stt"] == pytest.approx(1.0) and i_buy["stt"] == 0.0
    assert CO.segment_for("UNDERLYING") == "EQUITY_INTRADAY" and CO.segment_for(None, delivery=True) == "EQUITY_DELIVERY"
    assert CO.leg_cost("2017-06-30", "buy", 100.0, 10, "OPTION", 20.0)["tax"] == pytest.approx(0.15 * (20 + 0.5 + 0.001), abs=1e-6)   # service tax 15% before GST
    with pytest.raises(ValueError):
        CO.rates("2026-10-05", "CRYPTO")
    with pytest.raises(ValueError):
        CO.leg_cost("2026-10-05", "short", 1.0, 1)


def test_exercise_stt_by_date():
    assert CO.exercise_cost("2026-04-01", 40.0, 24540.0, 65) == pytest.approx(0.0015 * 40 * 65)
    assert CO.exercise_cost("2025-06-02", 40.0, 24540.0, 65) == pytest.approx(0.00125 * 40 * 65)
    assert CO.exercise_cost("2016-05-31", 40.0, 8000.0, 75) == pytest.approx(0.00125 * 8000 * 75)   # before Jun 2016: on settlement
    assert CO.exercise_cost("2026-04-01", 0.0, 24540.0, 65) == 0.0


# --- sources (TX-1) -------------------------------------------------------------------------------------------------------
def test_every_row_of_every_table_has_a_source_and_nothing_else_does():
    rows = {(name, seg, since) for (name, seg), table in CO.tables().items() for since, _ in table}
    assert rows == set(CO.SOURCES)
    for key, src in CO.SOURCES.items():
        if src.verify:                                                         # what is missing, in words
            assert len(src.verify) > 40, key
        else:                                                                  # settled: a document, its reference and date
            assert src.url.startswith("https://") and src.ref and src.date, key


def test_the_1_april_2026_stt_rows_are_cited_to_the_finance_act_2026_circular():
    for table, seg in (("STT_SELL", "OPTION"), ("STT_SELL", "FUTURE"), ("STT_EXERCISE", "")):
        src = CO.source(table, seg, "2026-04-01")
        assert src.verify == "" and "NSE/FATAX/73524" in src.ref and src.date == "2026-03-31"
        assert src.url == "https://nsearchives.nseindia.com/content/circulars/FATAX73524.pdf"
        assert "NSE/FATAX/63809" in CO.source(table, seg, "2026-03-31").ref or table == "STT_EXERCISE"
    assert not [r for r in CO.unverified() if r[0] in ("STT_SELL", "STT_BUY", "STT_EXERCISE", "CTT_SELL_COMMODITY_FUTURE")]


def test_rows_still_marked_verify_are_exactly_the_unsettled_ones():
    assert {(t, s, since.isoformat()) for t, s, since, _ in CO.unverified()} == {
        ("EXCHANGE", "EQUITY_INTRADAY", "2023-04-01"), ("EXCHANGE", "EQUITY_DELIVERY", "2023-04-01"),     # 1 Apr 2024 cash slab
        *{("STAMP_BUY", seg, "2000-01-01") for seg in CO.SEGMENTS},                                      # State rates pre-2020
        ("TAX", "", "2016-06-01"),                                                                       # Krishi Kalyan Cess
        ("SEBI_FEE", "", "2000-01-01"),                                                                  # Rs 10 vs Rs 15 / crore
        ("VDA_TAX", "", "2000-01-01"),                                                                   # Income-tax Act 2025
    }


def test_exchange_charges_on_both_sides_of_each_circular():
    ex = {seg: [CO.rates(day, seg)["exch"] for day in ("2020-12-31", "2021-01-01", "2023-04-01", "2024-04-01", "2024-10-01",
                                                        "2026-02-28", "2026-03-01")] for seg in ("OPTION", "FUTURE", "EQUITY_INTRADAY")}
    assert ex["OPTION"] == [0.0005, 0.00053, 0.0005, 0.000495, 0.0003503, 0.0003503, 0.000355299]
    assert ex["FUTURE"] == [0.000019, 0.00002, 0.000019, 0.0000188, 0.0000173, 0.0000173, 0.000018299]
    assert ex["EQUITY_INTRADAY"] == [0.0000325, 0.0000345, 0.0000325, 0.0000325, 0.0000297, 0.0000297, 0.000030699]
    assert CO.EXCHANGE["EQUITY_DELIVERY"] == CO.EXCHANGE["EQUITY_INTRADAY"]
    # NSE/FA/73061: the charge absorbs the IPFT contribution it drops (Rs 9.99 / 49.99 per crore), total unchanged.
    assert ex["EQUITY_INTRADAY"][-1] * 1e7 == pytest.approx(297 + 9.99)
    assert ex["FUTURE"][-1] * 1e7 == pytest.approx(173 + 9.99) and ex["OPTION"][-1] * 1e7 == pytest.approx(3503 + 49.99)


def test_futures_stt_before_and_after_1_june_2013():
    assert CO.rates("2013-05-31", "FUTURE")["stt_sell"] == 0.00017 and CO.rates("2013-06-01", "FUTURE")["stt_sell"] == 0.0001
    assert CO.rates("2023-03-31", "FUTURE")["stt_sell"] == 0.0001 and CO.rates("2023-04-01", "FUTURE")["stt_sell"] == 0.000125


# --- AiAlgoDesk integration ------------------------------------------------------------------------------------------------------
def test_paper_broker_stt_on_the_sold_leg_whichever_side_opened():
    """The old AiAlgoDesk equity profile charged STT on both legs; now STT follows the executed sell order."""
    pb = PaperBroker()
    day = {"entry_date": D("2026-10-05"), "exit_date": D("2026-10-05")}
    long_ = pb.estimate_round_trip_costs(100.0, 110.0, 100, **day)
    short = pb.estimate_round_trip_costs(100.0, 110.0, 100, sold_first=True, **day)
    stt_long, stt_short = 0.00025 * 110 * 100, 0.00025 * 100 * 100            # intraday STT on the sell leg only
    stamp_long, stamp_short = 0.00003 * 100 * 100, 0.00003 * 110 * 100
    assert long_ - short == pytest.approx((stt_long + stamp_long) - (stt_short + stamp_short), abs=0.02)
    delivery = pb.estimate_round_trip_costs(100.0, 110.0, 100, delivery=True, **day)
    assert delivery > long_                                                     # delivery STT is on both sides


def test_paper_broker_uses_the_trade_dates():
    pb = PaperBroker()
    before = pb.estimate_round_trip_costs(120.0, 150.0, 65, "OPTION", entry_date=D("2026-03-31"), exit_date=D("2026-03-31"))
    after = pb.estimate_round_trip_costs(120.0, 150.0, 65, "OPTION", entry_date=D("2026-03-31"), exit_date=D("2026-04-01"))
    assert after - before == pytest.approx(0.0005 * 150 * 65, abs=0.02)        # the exit leg pays the rate of its own day
    ist_late = dt.datetime(2026, 3, 31, 19, 0, tzinfo=dt.timezone.utc)          # 00:30 IST on 1 Apr
    assert pb.exercise_charges(40.0, 65, trade_date=ist_late) == pytest.approx(0.0015 * 40 * 65)


def test_option_backtest_calendar_follows_the_weekday_of_each_date():
    nifty = ExpiryCalendar.for_underlying("NIFTY")
    assert nifty.expiries(D("2025-08-18"), 4) == [D("2025-08-21"), D("2025-08-28"), D("2025-09-02"), D("2025-09-09")]
    assert nifty.expiries(D("2026-10-05"), 2) == [D("2026-10-06"), D("2026-10-13")]
    pinned = ExpiryCalendar.for_underlying("NIFTY", weekday=3)                  # a pinned weekday = a what-if rule run
    assert pinned.data_symbol is None and pinned.expiries(D("2026-10-05"), 1) == [D("2026-10-08")]
    holiday = ExpiryCalendar.for_underlying("NIFTY", weekday=3, holidays=[D("2024-10-31")])
    assert D("2024-10-30") in holiday.expiries(D("2024-10-28"), 2)              # what-if: Thursday holiday -> Wednesday
    assert lot_size_on("NIFTY", D("2023-01-02")) == 50 and lot_size_on("BANKNIFTY", D("2026-10-05")) == 35


def test_lot_is_keyed_by_the_contract_expiry_and_explicit_weekly_is_honoured():
    from app.backtest.options import lot_size_for
    assert lot_size_for("NIFTY 50", D("2025-12-31"), D("2026-01-06")) == 65     # the Jan 2026 series, entered in Dec 2025
    assert lot_size_for("NIFTY 50", D("2025-12-31"), D("2025-12-30")) == 75
    assert lot_size_for("BANKNIFTY", D("2026-10-05"), D("2026-10-27")) == lot_size_on("BANKNIFTY", D("2026-10-05"))
    # BANKNIFTY reads NSE's own dates (app.instruments.expiry_data): weeklies where they were listed, and the March 2023
    # monthly on Wed 29 Mar - the exchange moved it off the Ram Navami holiday, which no weekday rule knows.
    listed = ExpiryCalendar.for_underlying("BANKNIFTY", weekly=True)
    assert listed.expiries(D("2023-03-06"), 2) == [D("2023-03-09"), D("2023-03-16")]
    monthly = ExpiryCalendar.for_underlying("BANKNIFTY", weekly=False)
    assert monthly.expiries(D("2023-03-06"), 1) == [D("2023-03-29")]
