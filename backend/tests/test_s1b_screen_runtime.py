"""S1b (ADR-0021 §2, §4): the ScreenQL runtime - one fixture test per registry entry (hand-computed values on small
deterministic bars), the higher-timeframe look-ahead guard, cross-sectional ranks, and run_screen over a universe."""
import numpy as np
import pandas as pd
import pytest

from app.screener import compile_screen, parse
from app.screener.registry import FIELDS, FUNCTIONS
from app.screener.runtime import ScreenRuntimeError, SymbolData, evaluate, resample, run_screen

COVERED = set()


def _bars(closes, start="2026-03-02 03:45", freq="5min", vol=None):
    idx = pd.date_range(start, periods=len(closes), freq=freq, tz="UTC")
    c = np.asarray(closes, dtype=float)
    return pd.DataFrame({"open": c - 0.5, "high": c + 1.0, "low": c - 1.0, "close": c,
                         "volume": np.asarray(vol if vol is not None else [100.0] * len(c), dtype=float)}, index=idx)


def _ev(text, data, base_tf="5m", **params):
    for name in set(FUNCTIONS) | set(FIELDS):
        if name in text:
            COVERED.add(name)
    return evaluate(parse(text), data, base_tf=base_tf, params=params)


def _sym(closes, **kw):
    return SymbolData("S", {"5m": _bars(closes, **{k: v for k, v in kw.items() if k in ("vol", "freq", "start")})},
                      **{k: v for k, v in kw.items() if k not in ("vol", "freq", "start")})


def test_fields_and_offsets():
    d = _sym([10, 11, 12, 13], vol=[1, 2, 3, 4])
    for name, expected in (("open", 12.5), ("high", 14.0), ("low", 12.0), ("close", 13.0), ("volume", 4.0)):
        assert _ev(name, d).iloc[-1] == expected
    assert _ev("close[1]", d).iloc[-1] == 12.0 and np.isnan(_ev("close[4]", d).iloc[-1])
    assert _ev("oi", d).isna().all()                                                        # no OI column: NaN, never a match


def test_moving_windows():
    d = _sym([1, 2, 3, 4, 5, 6])
    assert _ev("SMA(close, 3)", d).iloc[-1] == 5.0 and np.isnan(_ev("SMA(close, 3)", d).iloc[1])
    ema = _ev("EMA(close, 3)", d)
    assert np.isnan(ema.iloc[1]) and round(ema.iloc[-1], 4) == round(pd.Series([1, 2, 3, 4, 5, 6.0]).ewm(span=3, adjust=False).mean().iloc[-1], 4)
    assert _ev("Max(high, 3)", d).iloc[-1] == 7.0 and _ev("Min(low, 3)", d).iloc[-1] == 3.0
    assert _ev("Lag(close, 2)", d).iloc[-1] == 4.0
    assert round(_ev("PctChange(close, 2)", d).iloc[-1], 6) == round((6 - 4) / 4 * 100, 6)
    z = _ev("ZScore(close, 3)", d).iloc[-1]
    assert round(z, 6) == round((6 - 5) / pd.Series([4, 5, 6.0]).std(), 6)
    assert np.isnan(_ev("ZScore(close, 3)", _sym([5, 5, 5])).iloc[-1])                      # zero spread: NaN, not inf


def test_math_functions_per_bar():
    """FN2-c: Abs / Round / Floor / Ceil / Sqrt per bar; a missing value stays missing; Sqrt of a negative is missing."""
    d = _sym([10.26, 9.74, 12.5, 11.0])
    assert list(_ev("Abs(close - open)", d)) == [0.5, 0.5, 0.5, 0.5]
    assert list(_ev("Abs(open - close)", d)) == [0.5, 0.5, 0.5, 0.5]
    assert list(_ev("Round(close, 1)", d)) == [10.3, 9.7, 12.5, 11.0]
    assert list(_ev("Round(close)", d)) == [10.0, 10.0, 12.0, 11.0]                # half to even, as numpy and pandas
    assert list(_ev("Floor(close)", d)) == [10.0, 9.0, 12.0, 11.0]
    assert list(_ev("Ceil(close)", d)) == [11.0, 10.0, 13.0, 11.0]
    assert list(_ev("Sqrt(volume)", d)) == [10.0, 10.0, 10.0, 10.0]
    neg = _ev("Sqrt(close - 11)", d)
    assert np.isnan(neg.iloc[1]) and round(neg.iloc[2], 6) == round(1.5 ** 0.5, 6)
    assert np.isnan(_ev("Abs(Lag(close, 1))", d).iloc[0])                           # missing stays missing


def test_math_functions_are_in_the_vectorised_engine():
    """FN2-c: the panel engine (app/screener/panel.py) runs them too (its parity fuzz compares it with this runtime)."""
    from app.screener import panel
    assert {"Abs", "Round", "Floor", "Ceil", "Sqrt"} <= panel.FUNCTIONS


def test_oscillators_and_vwap_match_the_indicator_library():
    from app.indicators.directional import adx
    from app.indicators.momentum import rsi
    from app.indicators.volatility import atr
    from app.indicators.vwap import session_vwap
    closes = [100 + np.sin(i / 2) * 3 + i * 0.1 for i in range(60)]
    d = _sym(closes, vol=[100 + i for i in range(60)])
    f = d.frames["5m"]
    assert _ev("RSI(14)", d).iloc[-1] == rsi(f["close"], 14).iloc[-1] and _ev("RSI()", d).iloc[-1] == rsi(f["close"], 14).iloc[-1]
    assert _ev("ADX(10)", d).iloc[-1] == adx(f, 10)["adx"].iloc[-1]
    assert _ev("ATR(5)", d).iloc[-1] == atr(f, 5).iloc[-1]
    assert _ev("VWAP()", d).iloc[-1] == session_vwap(f).iloc[-1]


def test_greatest_least_count_streak_and_crosses():
    d = _sym([5, 4, 6, 7, 8, 3])
    assert _ev("Greatest(open, close)", d).iloc[-1] == 3.0 and _ev("Least(open, close)", d).iloc[-1] == 2.5
    assert _ev("Count(4, close > close[1])", d).iloc[-1] == 3.0
    assert list(_ev("CountStreak(close > close[1])", d)) == [0, 0, 1, 2, 3, 0]
    a = _sym([1, 2, 3, 4, 5, 6])
    up = _ev("CrossAbove(close, 3.5)", a)
    assert list(up) == [False, False, False, True, False, False]
    assert list(_ev("CrossBelow(close, 3.5)", _sym([6, 5, 4, 3, 2]))) == [False, False, False, True, False]
    assert not _ev("CrossAbove(close, SMA(close, 50))", a).any()                           # not enough history: never a cross


def test_classifiers_and_filters():
    d = _sym([1, 2], sector="IT", industry="Software", mcap_bucket="LARGE", is_fno=True, indices={"NIFTY 50", "NIFTY 200"})
    assert _ev("Sector()", d) == "IT" and _ev("Industry()", d) == "Software" and _ev("McapBucket()", d) == "LARGE"
    assert _ev("IsFnO()", d) is True and _ev('IndexMember("NIFTY 200")', d) is True and _ev('IndexMember("NIFTY BANK")', d) is False
    unknown = _sym([1, 2])
    assert _ev('Sector() == "IT"', unknown) is False and _ev("IsFnO()", unknown) is False   # missing reference data never matches


def test_operators_nan_and_division():
    d = _sym([10, 20, 30])
    assert list(_ev("close BETWEEN 15 AND 30", d)) == [False, True, True]
    assert list(_ev("close / (close - close) > 1", d)) == [False, False, False]              # x/0 -> NaN -> no match
    assert list(_ev("NOT close > 15", d)) == [True, False, False]
    assert list(_ev("close > 15 OR volume > 1000", d)) == [False, True, True]
    assert list(_ev("close IN (10, 30)", d)) == [True, False, True]
    assert list(_ev("-close < -15", d)) == [False, True, True]
    assert _ev("close > $x", d, x=25).iloc[-1]


def test_higher_timeframe_values_appear_only_after_their_bar_closes():
    # two IST sessions of 5-minute bars; day 1 closes rise, day 2 starts lower
    day1 = _bars([100 + i for i in range(75)], start="2026-03-02 03:45")
    day2 = _bars([50 + i for i in range(75)], start="2026-03-03 03:45")
    base = pd.concat([day1, day2])
    d = SymbolData("S", {"5m": base})
    daily_close = _ev("close@1d", d)
    first_day = daily_close[daily_close.index < "2026-03-03"]
    assert first_day.iloc[:-1].isna().all()                                                 # day 1 has not closed while it is trading
    assert first_day.iloc[-1] == 174.0                                                      # M93-Q1: its last bar closes at 15:30 = the day's close
    second_day = daily_close[daily_close.index >= "2026-03-03"]
    assert (second_day.iloc[:-1] == 174.0).all()                                           # day 1's close, never day 2's own (still open)
    assert second_day.iloc[-1] == 124.0                                                    # day 2 closed with its 15:25 bar
    assert len(resample(base, "5m", "1d")) == 2                                             # both sessions ended at 15:30
    assert len(resample(base.iloc[:-1], "5m", "1d")) == 1                                   # a session still trading is dropped as incomplete
    prev = _ev("close@1d[1]", d).dropna()
    assert list(prev) == [174.0] and prev.index[0] == base.index[-1]                       # yesterday's close: only once day 2 closed


def test_screen_over_a_universe_with_cross_sectional_ranks():
    def sym(name, closes, sector):
        return SymbolData(name, {"1d": _bars(closes, freq="1D", start="2026-01-01")}, sector=sector)
    universe = [sym("A", [100, 110, 121], "IT"), sym("B", [100, 101, 102], "IT"), sym("C", [100, 90, 80], "BANK"), sym("D", [100, 120, 150], "BANK")]
    ast, v = compile_screen("Rank(PctChange(close, 2)) <= 2", base_tf="1d")
    assert v.ok and v.cross_sectional
    assert [m.symbol for m in run_screen(ast, v, universe, base_tf="1d") if m.matched] == ["A", "D"]
    COVERED.update({"Rank", "PercentileRank"})
    ast2, v2 = compile_screen("PercentileRank(PctChange(close, 2), by=Sector()) == 100", base_tf="1d")
    assert [m.symbol for m in run_screen(ast2, v2, universe, base_tf="1d") if m.matched] == ["A", "D"]   # top of each sector
    short = [sym("E", [100, 101], "IT")]
    ast3, v3 = compile_screen("close > SMA(close, 3)", base_tf="1d")
    res = run_screen(ast3, v3, short, base_tf="1d")
    assert not res[0].matched and "not enough history" in res[0].reason
    with pytest.raises(ScreenRuntimeError):
        run_screen(ast3, compile_screen("close >", base_tf="1d")[1], universe, base_tf="1d")


def test_offset_and_timeframe_in_either_order():
    assert parse("close@1d[1] > 1") == parse("close[1]@1d > 1")
    for bad in ("close[1][2] > 1", "close@1d@1w > 1"):
        with pytest.raises(Exception, match="twice"):
            parse(bad)


def test_strategy_builder_and_scanner_entries_match_their_source():
    from app.brokers.models import OptionChain, OptionChainRow
    from app.option_chain.analysis import analyze_option_chain
    from app.price_action.market_structure import analyze_market_structure
    from app.strategy_engine.declarative import Operand
    rng = np.random.default_rng(5)
    day1 = _bars(list(100 + rng.normal(0, 0.5, 75).cumsum()), start="2026-03-02 03:45")
    day2 = _bars(list(101 + rng.normal(0, 0.5, 75).cumsum()), start="2026-03-03 03:45")
    f = pd.concat([day1, day2])
    rows = [OptionChainRow(strike=s, call_oi=c, put_oi=p) for s, c, p in ((90.0, 50.0, 80.0), (100.0, 60.0, 70.0), (110.0, 90.0, 20.0))]
    chain = OptionChain(underlying="X", expiry="2026-03-26", underlying_ltp=101.0, rows=rows)
    d = SymbolData("S", {"5m": f}, option_chain=chain)

    def op(ind, period=14, mult=3.0):
        return Operand(type="indicator", indicator=ind, period=period, multiplier=mult).series(f)
    pairs = {"PlusDI(10)": op("PLUS_DI", 10), "MinusDI(10)": op("MINUS_DI", 10), "Supertrend(7, 2.5)": op("SUPERTREND", 7, 2.5),
             "BBUpper(20, 2)": op("BB_UPPER", 20, 2.0), "BBMid(20, 2)": op("BB_MID", 20, 2.0), "BBLower(20, 2)": op("BB_LOWER", 20, 2.0),
             "DayOpen()": op("DAY_OPEN"), "PDH()": op("PDH"), "PDL()": op("PDL"), "PDC()": op("PDC"), "ORHigh(15)": op("OR_HIGH", 15),
             "ORLow(15)": op("OR_LOW", 15), "VWAP()": op("VWAP")}
    for text, expected in pairs.items():
        got = _ev(text, d)
        pd.testing.assert_series_equal(got.astype(float), expected.astype(float), check_names=False, obj=text)
    structure = analyze_market_structure(f, window=3)
    assert _ev("Trend(3)", d) == structure.trend.value
    latest = structure.events[-1] if structure.events else None
    assert _ev("StructureEvent(3)", d) == (f"{latest.event}_{latest.direction}".upper() if latest else "")
    assert isinstance(_ev("PatternBullish()", d), bool) and isinstance(_ev("PatternBearish()", d), bool)
    assert isinstance(_ev("NearSupport(0.5)", d), bool) and isinstance(_ev("NearResistance(0.5, 3)", d), bool)
    a = analyze_option_chain(chain)
    assert _ev("PCR()", d) == a.pcr and _ev("ChainBias()", d) == a.bias.value
    assert round(_ev("MaxPainDistancePct()", d), 6) == round(abs(101.0 - a.max_pain) / 101.0 * 100, 6)
    bare = SymbolData("S", {"5m": f})
    assert np.isnan(_ev("PCR()", bare)) and _ev('ChainBias() == "BULLISH"', bare) is False         # no chain: never a match
    assert np.isnan(_ev("FuturesOI()", d))       # FN2-e: a chain supplied as one object carries no near-month future (NaN, never 0)


def test_price_action_series_s5a():
    # deeper checks (detector parity, confirmation bar, truncation invariance) are in tests/test_s5a_price_action.py
    closes = [100 + 3 * np.sin(i / 6) for i in range(160)]
    data = _sym(closes)
    assert _ev('Pattern("doji")', data).dtype == bool
    hi, lo = _ev("SwingHigh()", data), _ev("SwingLow(0)", data)
    assert hi.notna().any() and lo.notna().any() and (hi.dropna() > lo.dropna().min()).all()
    assert set(_ev("SwingDirection()", data).dropna().unique()) <= {"UP", "DOWN"}
    assert _ev("MedianRange(5)", data).iloc[-1] == pytest.approx(2.0)          # high - low is 2 on every bar
    assert _ev('ReversalAt(SwingLow(), "bullish")', data).dtype == bool        # S5-A2 (deeper checks: test_s5a2_reversal.py)
    assert _ev('RealBreak(SwingLow(), "below")', data).dtype == bool         # S5-A3 (deeper checks: test_s5a3_breaks.py)
    zs = _ev('SwingZoneStrength("low")', data)                                  # S5-A4 (test_s5a4_zone_strength.py)
    assert zs.notna().any() and zs.dropna().between(0, 100).all()
    assert _ev('SwingZoneDistance("high")', data).notna().any()
    # idea library IDEA-14 (deeper checks: tests/test_idea_library_channel_swings.py): the swing high / low before the
    # latest one changes only when a new swing of its kind is confirmed, and is the latest one's predecessor
    prior_hi, prior_lo = _ev("PriorSwingHigh()", data), _ev('PriorSwingLow(0, "two")', data)
    assert prior_hi.notna().any() and prior_lo.notna().any()
    changed = hi.ne(hi.shift()) & hi.notna() & hi.shift().notna()
    assert (prior_hi[changed] == hi.shift()[changed]).all()


def test_breakout_series_u6_bk1():
    # deeper checks (fixtures per screen, overlay, parity with the engine) are in tests/test_z7_bk1_breakouts.py
    closes = [100 + 3 * np.sin(i / 6) + i * 0.05 for i in range(200)]
    data = _sym(closes)
    for text in ('RangeBreakout("up")', 'RangeBreakout("down", 10, 0, 0, "auto")', 'SwingBreakout("up", 0)', 'NRBreakout("up", "inside", 0)',
                 'NewHighBreakout("up", 1, 0)', 'RangeExpansion("down", 1, 0)', 'VolumeBreakout("up", 0.5)'):
        assert _ev(text, data).dtype == bool, text
    jump = _sym([100.0] * 60 + [104.0])                                         # closes 3 above the 10-bar high (101)
    assert bool(_ev('RangeBreakout("up", 10, 0, 0)', jump).iloc[-1]) and not _ev('RangeBreakout("up", 10, 0, 0)', jump).iloc[:-1].any()
    assert set(_ev('SwingBreakType("up", 0)', data).unique()) <= {"BOS", "CHOCH", "BREAK", ""}
    assert _ev("RelVolume(5)", data).dropna().eq(1.0).all()                    # constant volume
    assert _ev("ATRPercentile(14, 50)", data).dropna().between(0, 100).all()
    assert set(_ev("DowTrend(0)", data).dropna().unique()) <= {"UP", "DOWN", "RANGE"}
    # M99 B1-c (flag m99_primitives): per-bar structure events and regime (deeper checks: tests/test_m99_b1_structure.py)
    assert set(_ev("StructureEventSeries()", data).unique()) <= {"BOS_BULLISH", "BOS_BEARISH", "CHOCH_BULLISH", "CHOCH_BEARISH", ""}
    assert set(_ev("RegimeTag()", data).dropna().unique()) <= {"UP", "DOWN", "UP_WEAK", "DOWN_WEAK", "RANGE"}


def test_intraday_breakout_series_u6_bk2():
    # deeper checks (fixtures per screen, half days, no look-ahead, parity with the engine) are in tests/test_z7_bk2_intraday.py
    days = pd.bdate_range("2026-03-02", periods=8, tz="UTC")
    frame = pd.concat([_bars([100 + 2 * np.sin(i / 9) for i in range(75)], start=str(d + pd.Timedelta(hours=3, minutes=45)), vol=[1000.0] * 75)
                       for d in days])                                          # eight 09:15-15:30 sessions
    data = SymbolData("S", {"5m": frame})
    for text in ('ORBreakout("up", 15, 0, FALSE, 15, 0)', 'DayLevelBreak("down", "prev_day", 0, FALSE)', 'DayExtremeBreak("up", 0, FALSE, 0, 0)'):
        assert _ev(text, data).dtype == bool, text
    assert _ev("RelVolumeTOD(5)", data).dropna().eq(1.0).all()                # constant volume
    assert _ev("SessionVWAP()", data).notna().any()


def test_vcp_and_indicator_breakout_series_u6_bk3():
    # deeper checks (VCP fixtures, squeeze / MA / regime fixtures, no look-ahead, parity with the engine) are in
    # tests/test_z7_bk3_breakouts.py
    closes = [100 + 3 * np.sin(i / 6) + i * 0.05 for i in range(300)]
    data = _sym(closes)
    for text in ('VCPBreakout("up")', 'VCPReady("up", 2, 1, 5, FALSE, FALSE)', 'DonchianBreakout("down", 55)',
                 'SqueezeBreakout("up", "ttm")', 'MABreakout("up", 20, "ema", 0)', 'RegimeBreakout("down")'):
        assert _ev(text, data).dtype == bool, text
    jump = _sym([100.0] * 60 + [104.0])                                         # closes 3 above the 20-bar high (101)
    assert bool(_ev('DonchianBreakout("up", 20, 0)', jump).iloc[-1]) and not _ev('DonchianBreakout("up", 20, 0)', jump).iloc[:-1].any()


def test_trendline_pattern_gap_and_retest_series_u6_bk4():
    # deeper checks (fixtures per screen, the trendline port parity, no look-ahead, parity with the engine) are in
    # tests/test_z7_bk4_breakouts.py
    closes = [100 + 3 * np.sin(i / 6) + i * 0.05 for i in range(300)]
    data = _sym(closes)
    for text in ('TrendlineBreakout("up")', 'TrendlineBreakout("down", "channel", 2, 0)', 'PatternBreakout("up", "triangle", 0)',
                 'PatternBreakout("down", "flag", 0, 0)', 'GapBreakout("up", "prev_day", 15)', 'RetestEntry("up", "range", 10, FALSE)'):
        assert _ev(text, data).dtype == bool, text
    assert set(_ev('GapType("up", "prev_day", 15)', data).unique()) <= {"GAP_AND_GO", "GAP_HOLD", "GAP_FILL", ""}
    # idea library IDEA-12 (deeper checks: tests/test_idea_library_channel_swings.py): the rising wave is a rising
    # channel, so its lower line is there and under the lows' channel; no falling channel exists in it
    lower = _ev('ChannelLine("up")', data)
    assert lower.notna().sum() > 100 and (lower.dropna().diff().dropna() >= -1e-9).mean() > 0.9
    assert _ev('ChannelLine("down", 2, 1)', data).isna().all()


def test_market_zone_functions_z7a3():
    # deeper checks (as-of per bar, no look-ahead, text vs engine, tenant scope) are in tests/test_zones_chart_screenql.py
    from datetime import datetime, timezone

    from app.price_action.zones.read import Snapshot, ZoneTimeline
    d = _sym([100.0, 100.2, 100.4, 100.6])                                   # 5m bars from 03:45 UTC; the third closes at 04:00
    zone = {"zone_key": "z", "zone_type": "DEMAND_ZONE", "timeframe": "1h", "zone_low": 99.6, "zone_high": 99.9, "state": "tested",
            "touches": 1, "strength": None, "remembered": False}
    seen_from = pd.Timestamp("2026-03-02 04:00", tz="UTC")
    d.zones = ZoneTimeline("NSE:S", np.array([seen_from.value], dtype="int64"),
                           [Snapshot(1, datetime(2026, 3, 2, 4, 0, tzinfo=timezone.utc), "platform", 100.0, [zone])])
    assert _ev('NearZone("demand", 0.5)', d).tolist() == [False, False, True, False]   # not before its as_of; 0.69 % away at 100.6
    assert _ev("ZoneRole(1.0)", d).tolist() == [None, None, "DEMAND", "DEMAND"]
    assert _ev('ZoneState("supply", 1.0)', d).isna().all() and _ev('ZoneState("any", 1.0, "zones")', d).iloc[-1] == "TESTED"
    assert _ev("ZoneStrength()", d).iloc[2] == 60.0 and np.isnan(_ev('ZoneStrength("any", 0.5, "levels")', d).iloc[2])


def test_fundamentals_functions_u7_lg3():
    # deeper checks (the store's known_from rules, restatements, no look-ahead, the cards) are in tests/test_n3_lg3_fundamentals.py
    from datetime import date, datetime, timezone

    from app.fundamentals.pit import Version
    d = _sym([100.0, 100.2, 100.4, 100.6])                                   # the third bar closes at 04:00
    seen = datetime(2026, 3, 2, 4, 0, tzinfo=timezone.utc)
    ends = [date(2024, 12, 31), date(2025, 3, 31), date(2025, 6, 30), date(2025, 9, 30)]
    d.fundamentals = [Version("QUARTER", f"Q{i}", e, 1, {"eps": 10.0, "revenue": 1000.0, "ebit": 200.0}, seen) for i, e in enumerate(ends)]
    d.fundamentals.append(Version("QUARTER", "Q4", date(2025, 12, 31), 1,
                                  {"eps": 12.0, "revenue": 1100.0, "ebit": 220.0, "shares_outstanding": 10.0, "shareholders_equity": 400.0,
                                   "total_assets": 900.0, "current_assets": 600.0, "current_liabilities": 100.0, "cash_and_equivalents": 50.0,
                                   "total_debt": 100.0}, seen))
    assert _ev("EPSGrowthYoY()", d).iloc[:2].isna().all()                    # not before the bar that closes at 04:00
    assert _ev("EPSGrowthYoY()", d).iloc[2:].tolist() == [20.0, 20.0] and np.isnan(_ev("SalesGrowthYoY()", d).iloc[0])
    assert _ev("SalesGrowthYoY()", d).iloc[-1] == pytest.approx(10.0)
    assert _ev("ReturnOnCapital()", d).iloc[-1] == pytest.approx(820 / (900 - 100 - 50) * 100)
    assert _ev("EarningsYield()", d).iloc[-1] == pytest.approx(820 / (100.6 * 10 + 100 - 50) * 100)
    assert _ev("GrahamNumber()", d).iloc[-1] == pytest.approx((22.5 * 42 * 40) ** 0.5)
    assert _ev("NCAVPerShare()", d).iloc[-1] == pytest.approx((600 - (900 - 400)) / 10)


def test_amw3_functions_amw_port():
    # deeper checks (hand-built bars, parity, the flag gate, the vectorised path) are in tests/test_amw3_screenql_functions.py
    d = _sym([1.0, 2.0, 3.0, 4.0])
    assert _ev("StDev(close, 4)", d).iloc[-1] == pytest.approx(np.std([1.0, 2.0, 3.0, 4.0]))            # population (ddof 0)
    assert np.isnan(_ev("StDev(close, 4)", d).iloc[-2])
    on = _ev('TimeOfDay("09:15", "09:20")', d)                                 # 5m bars from 03:45 UTC = 09:15 IST
    assert on.tolist() == [True, True, False, False]
    walk = _sym(list(100 + np.cumsum(np.random.default_rng(4).normal(0, 1, 300))))
    labels = _ev('SwingLabel("high")', walk)
    assert set(labels.dropna()) <= {"HH", "LH"} and labels.notna().any()
    assert _ev('RsiDivergence("bullish", 60)', walk).dtype == bool
    # strategy templates E2 (TPL-7): period= left out is RSI 14; the divergence's prices held from its confirmation bar
    assert _ev('RsiDivergence("bullish", 60)', walk).equals(_ev('RsiDivergence("bullish", 60, 0, period=14)', walk))
    for side in ("bullish", "bearish"):
        ext = _ev(f'RsiDivergenceRef("extreme", "{side}", 0, period=5)', walk)
        far = _ev(f'RsiDivergenceRef("confirm_bar", "{side}", 0, period=5)', walk)
        assert ext.notna().any() and (ext.notna() == far.notna()).all(), side
        rising = _ev(f'RsiDivergence("{side}", 300, 0, period=5)', walk)
        first = int(np.flatnonzero(rising.to_numpy())[0])
        assert ext.iloc[:first].isna().all() and ext.iloc[first:].notna().all(), side



def test_wave_count_functions_w1():
    # deeper checks (per count type, causality, mirror, the flag) are in tests/test_wave2_counter.py / test_wave2_recipe.py
    from app.price_action.waves import counter as wc
    walk = _sym(list(100 + np.cumsum(np.random.default_rng(4).normal(0, 1, 600))))
    state, typ = _ev("WaveState(1)", walk), _ev("WaveType(1)", walk)
    alt, clarity = _ev("WaveAlt(1)", walk), _ev("WaveClarity(1)", walk)
    assert state.notna().any() and set(state.dropna()) <= set(wc.STATES) and set(typ.dropna()) <= set(wc.TYPES)
    assert set(alt.dropna()) <= set(wc.STATES) and set(clarity.dropna()) <= set(wc.CLARITY)


def test_wave_levels_lines_and_retest_w2_w4():
    # deeper checks (per count type, causality, mirror, the flag, RetestEntry identity) are in tests/test_wave3_levels_lines.py
    walk = _sym(list(100 + np.cumsum(np.random.default_rng(4).normal(0, 1, 600))))
    for text in ("WaveOrigin(1)", 'WaveEnd(1, "current")', "WaveInvalidation(1)", "WaveRetrace(1, 0.5)", 'WaveProjection(1, "previous", 1)',
                 "WaveRatio(1)", 'WaveLineLevel(1, "channel_current")'):
        v = _ev(text, walk)
        assert v.dtype == float and v.notna().any(), text
    assert _ev("WaveCap(1)", walk).dtype == float
    for text in ("WaveBeyondOrigin(1)", 'WaveLineBreak(1, "channel_current", "up", 0)',
                 'RetestEntry("up", "wave_line", 20, FALSE, 1, "channel_current", "A", 0)'):
        assert _ev(text, walk).dtype == bool, text
    # the wave companions (deeper checks in tests/test_wave6_companions.py): the volume, the zone edge, the hidden divergence
    assert _ev('WaveVolumeLower(1, "current")', walk).dtype == bool
    edge = _ev('SwingZoneEdge("low", 0, 1)', walk)
    assert edge.dtype == float and edge.notna().any()
    assert _ev('RsiDivergence("bullish", 60, 0, kind="regular")', walk).equals(_ev('RsiDivergence("bullish", 60)', walk))
    assert _ev('RsiDivergence("bullish", 60, 0, kind="hidden")', walk).dtype == bool


def test_rankscore_n3_s7a():
    # deeper checks (scoring, no look-ahead against cut bars, the routes) are in tests/test_n3_s7a_rankings.py
    from app.screener import ranking as RK
    up = SymbolData("UP", {"1d": _bars([100 + i for i in range(30)], start="2026-01-01", freq="1D")})
    down = SymbolData("DOWN", {"1d": _bars([130 - i for i in range(30)], start="2026-01-01", freq="1D")})
    system = RK.parse("t", {"nodes": [{"name": "r", "factor": "PctChange(close, 10)", "weight": 100}]})
    ast, v = compile_screen('RankScore("t") == 100', base_tf="1d")
    assert v.ok
    assert {m.symbol: m.matched for m in RK.within({"t": system}, run_screen, ast, v, [up, down], base_tf="1d")} == {"UP": True, "DOWN": False}
    COVERED.add("RankScore")


def test_ownership_functions_n3_s8a():
    # deeper checks (point in time, corrections, staleness, cut bars, the store, the routes) are in tests/test_n3_s8a_ownership.py
    from datetime import date, datetime, timezone

    from app.screener.ownership import Event, Ownership, Pattern
    d = _sym([100.0, 100.2, 100.4, 100.6])                                   # 5m bars from 03:45 UTC; the second closes at 03:55
    seen = datetime(2026, 3, 2, 3, 55, tzinfo=timezone.utc)
    stakes = {"promoter": 50.0, "pledge": 2.0, "fii": 20.0, "dii": 10.0, "public": 20.0}
    d.ownership = Ownership([Pattern(date(2025, 12, 31), datetime(2026, 1, 20, tzinfo=timezone.utc), stakes),
                             Pattern(date(2026, 3, 1), seen, {**stakes, "promoter": 52.5})], [Event("results", date(2026, 3, 5), seen)])
    assert _ev('Holding("promoter")', d).tolist() == [50.0, 52.5, 52.5, 52.5]
    assert np.isnan(_ev('HoldingChange("promoter", 1)', d).iloc[0]) and _ev('HoldingChange("promoter", 1)', d).iloc[1] == 2.5
    assert np.isnan(_ev('DaysToEvent("results")', d).iloc[0]) and _ev('DaysToEvent("any")', d).iloc[-1] == 3.0


def test_tpl1_indicator_functions():
    # deeper checks (reference parity, truncation, bounds, the argument order) are in tests/test_tpl1_indicators.py
    d = _sym([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])                      # high = close + 1, low = close - 1
    assert np.isnan(_ev("WMA(close, 3)", d).iloc[1]) and _ev("WMA(close, 3)", d).iloc[2] == pytest.approx(14 / 6)
    hull = _ev("HMA(close, 4)", d)                                 # a straight line: the Hull average has no lag
    assert hull.iloc[:4].isna().all() and hull.iloc[4:].tolist() == pytest.approx([5.0, 6.0])
    flat = _sym([10.0] * 8)
    assert _ev("MACD(2, 3, 2)", flat).iloc[2:].tolist() == [0.0] * 6 and np.isnan(_ev("MACDSignal(2, 3, 2)", flat).iloc[2])
    assert _ev("MACDHist(2, 3, 2)", flat).iloc[3:].tolist() == [0.0] * 5
    s = _sym([10.0, 11.0, 12.0, 13.0])
    assert _ev("StochK(3, 1)", s).iloc[2:].tolist() == [75.0, 75.0] and _ev("StochD(3, 1, 2)", s).iloc[-1] == 75.0
    assert _ev("PSAR(0.02, 0.02, 0.2)", s).iloc[1:].tolist() == pytest.approx([9.0, 9.0, 9.16])
    assert _ev("PSARDir()", s).iloc[1:].tolist() == [1.0, 1.0, 1.0] and np.isnan(_ev("PSARDir()", s).iloc[0])
    up = _ev("SupertrendDir(3, 1)", d)
    assert up.iloc[:3].isna().all() and up.iloc[3:].tolist() == [1.0, 1.0, 1.0]


def test_fn2a1_indicator_functions():
    # deeper checks (reference parity, truncation, edge cases, units) are in tests/test_fn2a1_indicators.py
    d = _sym([1.0, 2.0, 3.0, 4.0, 5.0, 6.0], vol=[10.0, 20.0, 30.0, 40.0, 50.0, 60.0])   # high = close + 1, low = close - 1
    up_line = _ev("CCI(3)", d)                                     # a straight line: TP - mean = 1, mean deviation 2/3
    assert up_line.iloc[:2].isna().all() and up_line.iloc[2:].tolist() == pytest.approx([100.0] * 4)
    assert _ev("CCI()", d).isna().all()                            # 20 bars of warm-up
    assert _ev("WilliamsR(3)", d).iloc[2:].tolist() == pytest.approx([-25.0] * 4) and np.isnan(_ev("WilliamsR(3)", d).iloc[1])
    assert _ev("MFI(2)", d).iloc[2:].tolist() == [100.0] * 4 and _ev("MFI(2)", d).iloc[:2].isna().all()   # only rising flow
    assert _ev("OBV()", d).tolist() == [0.0, 20.0, 50.0, 90.0, 140.0, 200.0]
    assert _ev("AroonUp(3)", d).iloc[3:].tolist() == [100.0] * 3 and _ev("AroonDown(3)", d).iloc[3:].tolist() == [0.0] * 3
    assert np.isnan(_ev("AroonUp(3)", d).iloc[2])                  # n + 1 bars
    down = _sym([6.0, 5.0, 4.0, 3.0], vol=[10.0, 20.0, 30.0, 40.0])
    assert _ev("OBV()", down).tolist() == [0.0, -20.0, -50.0, -90.0] and _ev("MFI(2)", down).iloc[-1] == 0.0
    assert _ev("CCI(3)", down).iloc[-1] == pytest.approx(-100.0) and _ev("WilliamsR(3)", down).iloc[-1] == pytest.approx(-75.0)


def test_fn2a1_indicators_are_in_the_vectorised_engine():
    from app.screener import panel
    assert {"CCI", "MFI", "WilliamsR", "OBV", "AroonUp", "AroonDown"} <= panel.FUNCTIONS

def test_fn2a2_keltner_stoch_rsi_tma_ichimoku():
    # deeper checks (plain-Python references, truncation, the spans' no-look-ahead, history needs) are in
    # tests/test_fn2a2_indicators.py
    flat = _sym([10.0] * 8)                                        # high 11, low 9: true range 2 on every bar
    assert np.isnan(_ev("KeltnerUpper(3, 2)", flat).iloc[1]) and _ev("KeltnerUpper(3, 2)", flat).iloc[2:].tolist() == [14.0] * 6
    assert _ev("KeltnerMid(3, 2)", flat).iloc[-1] == 10.0 and _ev("KeltnerLower(3, 2)", flat).iloc[-1] == 6.0
    d = _sym([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])                      # high = close + 1, low = close - 1
    tma = _ev("TMA(close, 3)", d)                                  # weights 1, 2, 1
    assert np.isnan(tma.iloc[1]) and tma.iloc[2] == 2.0 and tma.iloc[-1] == 5.0
    assert _ev("IchimokuTenkan(3)", d).iloc[-1] == 5.0 and _ev("IchimokuKijun(2)", d).iloc[-1] == 5.5
    span_a = _ev("IchimokuSpanA(2, 3, 2)", d)                      # bar 5 reads bar 3: ((5 + 2) / 2 + (5 + 1) / 2) / 2
    assert span_a.iloc[:4].isna().all() and span_a.iloc[-1] == 3.25
    span_b = _ev("IchimokuSpanB(3, 2)", d)
    assert span_b.iloc[:4].isna().all() and span_b.iloc[-1] == 3.0
    assert _ev("StochRSI(3)", d).isna().all()                      # only gains: the RSI has no range
    z = _sym([10.0, 11.0, 10.5, 12.0, 11.0, 13.0, 12.5, 12.0, 14.0, 13.0])
    from app.indicators.momentum import rsi
    r = rsi(z.frames["5m"]["close"], 3)
    lo, hi = r.rolling(3).min(), r.rolling(3).max()
    want = 100 * ((r - lo) / (hi - lo))
    got = _ev("StochRSI(3)", z)
    assert got.iloc[:5].isna().all() and got.iloc[5:].tolist() == pytest.approx(want.iloc[5:].tolist())


def test_tpl2_moving_average_and_breakout_companions():
    """Strategy templates step 2: MA(x, n, type) is exactly SMA / EMA / WMA / HMA; RangeBreakoutRef / LineBreakoutRef give
    the breakout's prices on its signal bars only (R2), held_level holds the level forward, the stop references are the
    quality overlay's (level - stop_mult x ATR of the bar before, the base's far side, its middle), mirrored down."""
    d = _sym([10, 11, 13, 12, 15, 14, 16, 18, 17, 19, 21, 20])
    for kind, plain in (("SMA", "SMA(close, 4)"), ("EMA", "EMA(close, 4)"), ("WMA", "WMA(close, 4)"), ("HMA", "HMA(close, 4)")):
        pd.testing.assert_series_equal(_ev(f'MA(close, 4, "{kind}")', d), _ev(plain, d), check_names=False)
    pd.testing.assert_series_equal(_ev("MA(close, 4)", d), _ev("EMA(close, 4)", d), check_names=False)    # EMA when left out
    up = _sym([100.0] * 60 + [110.0, 111.0], vol=[100.0] * 62)          # a flat range (high 101, low 99, ATR 2), then a break
    assert _ev('RangeBreakout("up", 20, 0, 0)', up).iloc[-3:].tolist() == [False, True, False]
    want = {"level": 101.0, "fail_level": 101.0, "base_high": 101.0, "base_low": 99.0, "stop_level_atr": 99.0, "stop_base": 99.0,
            "stop_midpoint": 100.0}
    for what, value in want.items():
        v = _ev(f'RangeBreakoutRef("{what}", "up", 20, 0, 0)', up)
        assert v.iloc[-2] == pytest.approx(value) and v.drop(v.index[-2]).isna().all(), what
    assert _ev('RangeBreakoutRef("stop_level_atr", "up", 20, 0, 0, "fixed", 2)', up).iloc[-2] == pytest.approx(97.0)
    held = _ev('RangeBreakoutRef("held_level", "up", 20, 0, 0)', up)
    assert held.iloc[:-2].isna().all() and held.iloc[-2:].tolist() == [101.0, 101.0]
    down = _sym([100.0] * 60 + [90.0, 89.0], vol=[100.0] * 62)
    for what, value in {"level": 99.0, "stop_level_atr": 101.0, "stop_base": 101.0, "stop_midpoint": 100.0}.items():
        assert _ev(f'RangeBreakoutRef("{what}", "down", 20, 0, 0)', down).iloc[-2] == pytest.approx(value), what
    assert _ev('RangeBreakoutRef("level", "down", 20, 0, 0)', up).isna().all()
    rng = np.random.default_rng(3)
    walk = _sym(list(100 + np.cumsum(rng.normal(0, 1, 400))))
    for side in ("up", "down"):
        fired = _ev(f'TrendlineBreakout("{side}", "channel", 2, 0)', walk)
        level = _ev(f'LineBreakoutRef("level", "{side}", "channel", 2, 0)', walk)
        assert fired.any() and (level.notna() == fired).all(), side
        stop = _ev(f'LineBreakoutRef("stop_level_atr", "{side}", "channel", 2, 0, 0)', walk)
        assert np.allclose(stop[fired], level[fired])                  # no buffer: the broken edge itself


def test_tpl3_retest_companion_and_the_forwarded_breakout_settings():
    """Strategy templates step 3 (R7): RetestEntryRef gives the B9 retest's prices on its retest bars only; RetestEntry and
    RetestEntryRef take the base breakout's own settings as named arguments (left out: the defaults, as before)."""
    from tests.breakout_bk4_fixtures import retest_rows, rows_frame
    f = rows_frame(retest_rows())
    data = SymbolData("S", {"1d": f})
    ev = lambda text: evaluate(parse(text), data, base_tf="1d")  # noqa: E731
    COVERED.update({"RetestEntry", "RetestEntryRef"})
    fired = ev('RetestEntry("up", "range", 10, TRUE)')
    assert fired.tolist()[-1] and fired.sum() == 1
    assert ev('RetestEntry("up", "range", 10, TRUE, k=0.2, n=20, v=1.5, mode="fixed")').equals(fired)   # the defaults, named
    assert not ev('RetestEntry("up", "range", 10, TRUE, v=5)').any()                                     # the breakout's own volume rule
    level = ev('RetestEntryRef("level", "up", "range", 10, TRUE)')
    assert level.notna().sum() == 1 and level.iloc[-1] == pytest.approx(f["high"].iloc[:40].iloc[-20:].max())
    assert ev('RetestEntryRef("retest_low", "up", "range", 10, TRUE)').iloc[-1] == pytest.approx(f["low"].iloc[41:].min())
    assert ev('RetestEntryRef("held_level", "up", "range", 10, TRUE)').iloc[-1] == pytest.approx(level.iloc[-1])
    assert ev('RetestEntryRef("level", "down", "range", 10, TRUE)').isna().all()
    # step 5 (C2): swing= is the swing breakout's degree (the default 1 named = left out; another base ignores it)
    assert ev('RetestEntry("up", "swing", 10, TRUE, swing=1)').equals(ev('RetestEntry("up", "swing", 10, TRUE)'))
    assert ev('RetestEntry("up", "range", 10, TRUE, swing=0)').equals(fired)


def test_tpl4_breakout_family_companions():
    """Strategy templates step 4 (R2 for the other breakout families): each companion gives its breakout's prices on that
    breakout's signal bars only, held_level holds the level forward (tests/test_tpl4_templates.py checks every output
    against the breakout screen's own columns and the stop reference)."""
    from app.quality.lookahead import synthetic_bars
    walk = SymbolData("S", {"5m": synthetic_bars(600, tf="5m", seed=4)})
    for ref, base in (('SwingBreakoutRef("level", "{s}", 0, 0)', 'SwingBreakout("{s}", 0, 0)'),
                      ('NRBreakoutRef("fail_level", "{s}", "nr7", 0, 0)', 'NRBreakout("{s}", "nr7", 0, 0)'),
                      ('VolumeBreakoutRef("level", "{s}", 1.5, 10)', 'VolumeBreakout("{s}", 1.5, 10)'),
                      ('DonchianBreakoutRef("stop_midpoint", "{s}", 20, 0)', 'DonchianBreakout("{s}", 20, 0)'),
                      ('MABreakoutRef("level", "{s}", 10, "sma", 0)', 'MABreakout("{s}", 10, "sma", 0)'),
                      ('PatternBreakoutRef("base_low", "{s}", "triangle", 0, 0)', 'PatternBreakout("{s}", "triangle", 0, 0)')):
        for side in ("up", "down"):
            fired, level = _ev(base.format(s=side), walk), _ev(ref.format(s=side), walk)
            assert (level.notna() == fired).all(), (ref, side)
        assert _ev(base.format(s="up"), walk).any() or _ev(base.format(s="down"), walk).any(), base
    up = _sym([100.0] * 60 + [110.0, 111.0], vol=[100.0] * 62)          # a flat channel (high 101, low 99), then a break
    assert _ev('DonchianBreakoutRef("stop_midpoint", "up", 20, 0)', up).iloc[-2] == pytest.approx(100.0)
    held = _ev('DonchianBreakoutRef("held_level", "up", 20, 0)', up)
    assert held.iloc[:-2].isna().all() and held.iloc[-2:].tolist() == [101.0, 101.0]
    from tests.breakout_bk3_fixtures import vcp
    f = vcp()
    COVERED.add("VCPBreakoutRef")
    v = evaluate(parse('VCPBreakoutRef("stop_base", "up")'), SymbolData("S", {"1d": f}), base_tf="1d")
    assert v.notna().sum() == 1 and v.iloc[-1] < f["close"].iloc[-1]


def test_tpl8_gap_companion():
    """Strategy templates TPL-8 (R2 for the gap family): GapBreakoutRef gives the B8 gap's prices on the gap's signal bars
    only, on the same session clock (tests/test_tpl8_b10_gap.py checks every output against the screen's own columns)."""
    from app.quality.lookahead import synthetic_bars
    walk = SymbolData("S", {"5m": synthetic_bars(3000, tf="5m", seed=1)})
    seen = 0
    for side in ("up", "down"):
        fired = _ev(f'GapBreakout("{side}", "prev_day", 30)', walk)
        level = _ev(f'GapBreakoutRef("level", "{side}", "prev_day", 30)', walk)
        assert (level.notna() == fired).all(), side
        held = _ev(f'GapBreakoutRef("held_level", "{side}", "prev_day", 30)', walk)
        assert held[fired].tolist() == level[fired].tolist()
        seen += int(fired.sum())
    assert seen, "the fixture must carry gaps"


def test_m55_t5_area_gate_and_its_invalidation():
    """M55 T5: AreaGate is the ported level gate's entry candle; AreaGateRef its invalidation there (NaN elsewhere)."""
    from app.quality.lookahead import synthetic_bars
    f = synthetic_bars(1500, tf="15m", seed=2)
    data = SymbolData("S", {"15m": f})
    COVERED.update({"AreaGate", "AreaGateRef"})
    fired = evaluate(parse('AreaGate("up")'), data, base_tf="15m")
    stop = evaluate(parse('AreaGateRef("invalidation", "up")'), data, base_tf="15m")
    assert list(np.flatnonzero(fired.to_numpy())) == [908]
    assert stop.notna().sum() == 1 and stop.iloc[908] < f["close"].iloc[908]
    assert not evaluate(parse('AreaGate("up", min_rr=10)'), data, base_tf="15m").any()


def test_band_distance_pct_reads_the_supplied_quote_m94():
    from app.brokers.models import Quote
    d = _sym([100.0] * 5, quote=Quote(symbol="S", ltp=108.0, upper_circuit_limit=110.0, lower_circuit_limit=90.0))
    assert _ev('BandDistancePct("upper")', d) == pytest.approx(2.0 / 108.0 * 100.0)
    assert _ev('BandDistancePct("lower")', d) == pytest.approx(18.0 / 108.0 * 100.0)
    with pytest.raises(ScreenRuntimeError, match="price band not available"):          # no quote: not checked, never a value
        _ev('BandDistancePct("upper")', _sym([100.0] * 5))


def test_m94_session_functions():
    """M94 PR-1: the session's running values and the pre-open levels (the full fixtures: tests/test_m94_pr1_functions.py)."""
    pre = _bars([100, 101], start="2026-03-02 03:35", vol=[500, 700])            # 09:05 / 09:10 IST
    day = _bars([102, 104, 103], vol=[1000, 2000, 1500])                        # 09:15 / 09:20 / 09:25 IST
    d = SymbolData("S", {"5m": pd.concat([pre, day])})
    assert _ev("SessionHigh()", d).tolist()[2:] == [103.0, 105.0, 105.0] and np.isnan(_ev("SessionHigh()", d).iloc[1])
    assert _ev("SessionLow()", d).tolist()[2:] == [101.0, 101.0, 101.0]
    assert _ev("SessionVolume()", d).tolist()[2:] == [1000.0, 3000.0, 4500.0]
    assert _ev("SessionCount(close > close[1])", d).tolist()[2:] == [1.0, 2.0, 2.0]
    # SCR-FIX round 2: the first bar of the session (its trading date) where the condition holds (tests/test_scr_fix_round2.py)
    assert _ev("FirstInSession(close > 101.5)", d).astype(bool).tolist() == [False, False, True, False, False]
    assert (_ev("PreOpenHigh()", d).tolist()[2:], _ev("PreOpenLow()", d).tolist()[2:]) == ([102.0] * 3, [99.0] * 3)
    # M99 P2: LevelGrade on the session's own high (tier 3; the full fixtures: tests/test_m99_p2_intraday.py) - one visit so
    # far on each regular bar, the high made on this bar or one bar ago; missing on the pre-open bars
    assert _ev('LevelGrade("SESSION_HIGH", "source")', d).tolist()[2:] == [3.0] * 3
    assert _ev('LevelGrade("SESSION_HIGH", "bars_since")', d).tolist()[2:] == [0.0, 0.0, 1.0]
    assert np.isnan(_ev('LevelGrade("SESSION_HIGH", "grade")', d).iloc[1])
    COVERED.add("LevelGrade")
    assert _ev("PreOpenVolume()", d).tolist()[2:] == [1200.0] * 3
    assert _ev("PreOpenVolume()", SymbolData("S", {"5m": day})).isna().all()    # no pre-open bars: missing, never 0


def test_m97_supply_demand_zone_functions():
    """M97 PR-1: a DBR demand zone (the full fixtures: tests/test_m97_sd_zones.py) - formed on its leg-out bar, entered once
    while fresh, violated by a close below its distal line; the distance and the fresh edge until then."""
    neutral = [(99.4, 101.0, 99.0, 100.6)] * 21                        # range 2, body 60 %: neither leg nor base
    path = [(100.0, 100.2, 96.8, 97.0), (97.0, 97.6, 96.6, 97.3), (97.3, 97.7, 96.9, 97.1), (97.1, 101.0, 97.2, 100.8),
            (100.8, 101.7, 100.5, 101.5), (101.0, 101.2, 97.5, 98.5), (101.0, 101.2, 95.8, 96.0)]
    o, h, lo, c = (np.array(col, dtype=float) for col in zip(*(neutral + path)))
    f = pd.DataFrame({"open": o, "high": h, "low": lo, "close": c, "volume": 100.0},
                     index=pd.date_range("2026-03-02 03:45", periods=len(o), freq="5min", tz="UTC"))
    d, formed = SymbolData("S", {"5m": f}), 24
    assert list(np.flatnonzero(_ev('SDZoneFormed("DBR")', d).to_numpy())) == [formed]
    assert list(np.flatnonzero(_ev('SDZoneEnter("demand")', d).to_numpy())) == [formed + 2]
    assert list(np.flatnonzero(_ev('SDZoneViolated("demand")', d).to_numpy())) == [formed + 3]
    edge = _ev('SDZoneEdge("demand", "proximal")', d)
    assert edge.iloc[formed:formed + 2].tolist() == [97.7, 97.7] and edge.iloc[formed + 2:].isna().all()
    dist = _ev('SDZoneDistancePct("demand")', d)
    assert dist.iloc[formed] == pytest.approx((100.8 - 97.7) / 100.8 * 100) and np.isnan(dist.iloc[-1])
    assert _ev('SDZoneEdge("demand", "proximal", edge="body")', d).iloc[formed] == 97.3
    # M99 P1 (the full fixtures: tests/test_m99_p1_sd.py): the entry types, the entered zone's lines and score, the odds
    # score, compression and the higher-timeframe tag - the same zone through the shared evaluation (sd_odds)
    assert list(np.flatnonzero(_ev('SDZoneEntry("demand", "touch")', d).to_numpy())) == [formed + 2]
    assert not _ev('SDZoneEntry("demand", "confirm")', d).any()                 # violated before a confirmation candle
    ref = _ev('SDZoneEntryRef("demand", "distal", "touch")', d)
    assert ref.iloc[formed + 2] == 96.6 and ref.drop(ref.index[formed + 2]).isna().all()
    score = _ev('SDZoneEntryScore("demand", "touch")', d)
    assert 0 < score.iloc[formed + 2] <= 100 and score.drop(score.index[formed + 2]).isna().all()
    near = _ev('SDZoneScore("demand")', d)
    assert np.isfinite(near.iloc[formed]) and np.isnan(near.iloc[formed - 1]) and np.isnan(near.iloc[-1])
    assert not _ev('SDZoneCompression("demand")', d).any() and not _ev('SDZoneHtfWith("demand", htf="15m")', d).any()


def test_m99_fib_and_cluster_functions():
    # deeper checks (exact ratios, clusters by band width, confirm-bar use, truncation, the flag) are in tests/test_m99_fib_levels.py
    from app.price_action import fib_causal
    walk = _sym(list(100 + np.cumsum(np.random.default_rng(4).normal(0, 1, 600))))
    bars = walk.frames["5m"]
    close = bars["close"].to_numpy(float)
    for kind, ratio in (("retrace", 0.618), ("extend", 1.0), ("golden", 0.5)):
        level = fib_causal.fib_series(bars, kind, ratio)
        v = _ev(f'FibLevel("{kind}", {ratio})', walk)
        assert v.dtype == float and v.notna().any(), kind
        np.testing.assert_allclose(v.to_numpy(float), level, equal_nan=True)
        d = _ev(f'FibDistancePct("{kind}", {ratio}, 0)', walk)
        np.testing.assert_allclose(d.to_numpy(float), (close - level) / np.abs(level) * 100, equal_nan=True)
    for text, band, mode in (("ClusterDistancePct(0.5)", 0.5, "pct"), ('ClusterDistancePct(1, "atr")', 1.0, "atr")):
        centre = fib_causal.cluster_series(bars, band, mode)["centre"]
        v = _ev(text, walk)
        assert v.dtype == float and v.notna().any(), text
        np.testing.assert_allclose(v.to_numpy(float), (close - centre) / np.abs(centre) * 100, equal_nan=True)


def test_m99_b1_fib_and_p5_fib_ew_functions():
    """M99 B1-b FibLevel / FibDistancePct / ClusterDistancePct and P5 FibEw / FibEwLevel (the full fixtures:
    tests/test_m99_fib_levels.py, tests/test_m99_p5_fib_ew.py) - each reads the bars into a series of the frame's length."""
    from app.quality.lookahead import synthetic_bars
    f = synthetic_bars(400, seed=4)
    d = SymbolData("S", {"15m": f})
    for text in ('FibLevel("retrace", 0.618)', 'FibDistancePct("extend", 1)', "ClusterDistancePct(0.5)", 'FibEw("count_void")',
                 'FibEwLevel("invalidation")'):
        got = _ev(text, d, base_tf="15m")
        assert len(got) == len(f) and np.isfinite(got.to_numpy(float)).any(), text


def test_m99_bar_class_functions():
    """M99 B1-a: the per-bar classifier (the full fixtures: tests/test_m99_b1a_bar_class.py) - a wide, high-volume up bar
    closing in its top third after four equal bars."""
    rows = [(0.0, 2.0, 0.0, 1.0)] * 4 + [(1.0, 3.0, 0.0, 2.9)]
    o, h, lo, c = (np.array(col, dtype=float) for col in zip(*rows))
    f = pd.DataFrame({"open": o, "high": h, "low": lo, "close": c, "volume": [100.0] * 4 + [150.0]},
                     index=pd.date_range("2026-03-02 03:45", periods=5, freq="5min", tz="UTC"))
    d = SymbolData("S", {"5m": f})
    assert _ev("RelRange(4)", d).iloc[-1] == pytest.approx(1.5) and np.isnan(_ev("RelRange(4)", d).iloc[3])
    assert _ev("SpreadClass(4)", d).iloc[-1] == "WIDE" and _ev("SpreadClass(4)", d).iloc[3] is None
    assert _ev("ClosePosition()", d).tolist() == ["MIDDLE"] * 4 + ["HIGH"]
    assert _ev("BarDirection()", d).tolist() == [None, "LEVEL", "LEVEL", "LEVEL", "UP"]
    assert _ev("VolumeClass(4)", d).iloc[-1] == "HIGH" and _ev("VolumeClass(4, high=1.6, ultra=2)", d).iloc[-1] == "AVERAGE"


def test_m99_p3_volume_spread_function():
    """M99 P3: VSA(...) (the full fixtures: tests/test_m99_p3_vsa.py) - an up bar on a narrow spread and lower volume after a
    fall reads as no demand; the same bars without volume data have no value."""
    rows = [(100.0 - 0.5 * k + (0.3 if k % 2 else -0.3)) for k in range(70)]
    f = _bars(rows, freq="1D")
    last = f.iloc[-1]["close"]
    f.loc[f.index[-1], ["open", "high", "low", "close", "volume"]] = [last, last + 0.6, last - 0.2, last + 0.5, 50.0]
    d = SymbolData("S", {"1d": f})
    got = _ev('VSA("no_demand")', d, base_tf="1d")
    assert got.iloc[-1] == 1.0 and np.isnan(got.iloc[0])
    assert np.isnan(_ev('VSA("no_demand")', SymbolData("S", {"1d": f.assign(volume=0.0)}), base_tf="1d").iloc[-1])


def test_m99_p4_wyckoff_functions():
    """M99 P4: Wyckoff(...) / WyckoffLevel(...) (the full fixtures: tests/test_m99_p4_wyckoff.py) - a range shape reads its
    shake and the range's top; the same bars without volume data read no range."""
    from tests.wyckoff_shapes import accumulation
    f, at = accumulation()
    d = SymbolData("S", {"15m": f})
    got = _ev('Wyckoff("shake", "strength")', d, base_tf="15m")
    assert got.iloc[at["shake"]] == 1.0 and np.isnan(got.iloc[0])
    top = _ev('WyckoffLevel("range_top")', d, base_tf="15m")
    assert np.isnan(top.iloc[at["climax"]]) and top.iloc[-1] > f["low"].iloc[at["climax"]]
    assert np.isnan(_ev('Wyckoff("shake")', SymbolData("S", {"15m": f.assign(volume=0.0)}), base_tf="15m").iloc[at["shake"]])


def test_m99_p6_price_pattern_functions():
    """M99 P6 PricePattern / PricePatternLevel (the full fixtures: tests/test_m99_p6_pa.py) - each reads the bars into a
    series of the frame's length; a level is missing where no pattern is watched."""
    from app.quality.lookahead import synthetic_bars
    f = synthetic_bars(400, seed=4)
    d = SymbolData("S", {"15m": f})
    for text in ('PricePattern("fault")', 'PricePattern("hammer", "up", after_move=FALSE)', 'PricePatternLevel("neckline")'):
        got = _ev(text, d, base_tf="15m")
        assert len(got) == len(f) and np.isfinite(got.to_numpy(float)).any(), text
    assert np.nansum(_ev('PricePattern("fault")', d, base_tf="15m").to_numpy(float)) > 0


def test_pct_below_high_and_the_delivery_figures():
    # INV-A item 2: % below the highest high of n bars; the stored delivery % / trades of each daily bar's session
    d = _sym([10, 12, 11, 9, 12])                          # highs are close + 1
    got = _ev("PctBelowHigh(3)", d)
    assert np.isnan(got.iloc[1]) and round(got.iloc[3], 6) == round((13 - 9) / 13 * 100, 6) and round(got.iloc[4], 6) == round(1 / 13 * 100, 6)
    f = _bars([100, 101, 102], start="2026-03-02 10:00", freq="1D")
    from app.screener.delivery import _session_dates
    table = pd.DataFrame({"deliv_pct": [55.0, None, 70.0], "trades": [10.0, 11.0, 12.0]}, index=_session_dates(f.index))
    data = SymbolData("S", {"1d": f}, delivery=table)
    pct, trades = _ev("DeliveryPct()", data, base_tf="1d"), _ev("Trades()", data, base_tf="1d")
    assert pct.iloc[0] == 55.0 and np.isnan(pct.iloc[1]) and pct.iloc[2] == 70.0 and list(trades) == [10.0, 11.0, 12.0]


def test_every_registry_entry_has_a_runtime_test():
    # runs last in this module (pytest keeps file order): every field and function was exercised above
    missing = (set(FUNCTIONS) | set(FIELDS)) - COVERED
    assert missing == set(), f"registry entries without a runtime fixture test: {sorted(missing)}"
