"""INV-A item 2 (owner 12 Dec): `DeliveryPct()` / `Trades()` in ScreenQL and the T9 idea card that reads them.

The no-look-ahead cases live in app/quality/causal_cases.py (SCREENQL_SERIES, daily bars only)."""
from datetime import date, datetime

import numpy as np
import pandas as pd

from app.db.models import MdDeliveryDailyRecord as R
from app.idea_library import content
from app.screener import delivery, validator
from app.screener.parser import parse
from app.screener.registry import FUNCTIONS
from app.screener.runtime import SymbolData, evaluate
from tests.test_auth_api import _session_factory, client  # noqa: F401 - the app + its database
from tests.test_hb1_bhavcopy_backfill import _run


def _daily(n: int, start: str = "2026-09-01") -> pd.DataFrame:
    idx = pd.date_range(start, periods=n, freq="B", tz="Asia/Kolkata").tz_convert("UTC")
    close = np.linspace(100.0, 80.0, n)
    return pd.DataFrame({"open": close, "high": close + 1.0, "low": close - 1.0, "close": close, "volume": 1000.0}, index=idx)


def _table(f: pd.DataFrame, pct, trades) -> pd.DataFrame:
    days = delivery._session_dates(f.index)
    return pd.DataFrame({"deliv_pct": pct, "trades": trades}, index=days)


def test_the_functions_are_daily_only_and_need_the_delivery_family():
    for name in ("DeliveryPct", "Trades"):
        spec = FUNCTIONS[name]
        assert spec.needs == ("delivery",) and spec.timeframes == ("1d",)
    assert validator.validate(parse("DeliveryPct() > 60"), base_tf="1d").ok
    assert not validator.validate(parse("DeliveryPct() > 60"), base_tf="15m").ok


def test_each_daily_bar_reads_its_own_session_and_a_missing_day_is_nan():
    f = _daily(5)
    days = delivery._session_dates(f.index)
    table = _table(f.iloc[[0, 1, 3, 4]], [60.0, 61.0, None, 70.0], [100, 110, 120, 130])   # day 2 not held, day 3 printed "-"
    data = SymbolData("AAA", {"1d": f}, delivery=table)
    pct = evaluate(parse("DeliveryPct()"), data, base_tf="1d")
    trades = evaluate(parse("Trades()"), data, base_tf="1d")
    assert list(pct.index) == list(f.index) and days[2] not in set(table.index)
    assert pct.iloc[0] == 60.0 and pct.iloc[1] == 61.0 and np.isnan(pct.iloc[2]) and np.isnan(pct.iloc[3]) and pct.iloc[4] == 70.0
    assert list(trades.iloc[[0, 1, 3, 4]]) == [100.0, 110.0, 120.0, 130.0] and np.isnan(trades.iloc[2])
    empty = evaluate(parse("DeliveryPct()"), SymbolData("AAA", {"1d": f}), base_tf="1d")
    assert empty.isna().all()                                                             # nothing attached: no figure, never 0


def test_attach_reads_the_stored_rows_and_a_non_nse_run_gets_none():
    f = _daily(3, "2026-12-09")
    days = delivery._session_dates(f.index)

    async def go():
        async with _session_factory() as session:
            for i, d in enumerate(days):
                session.add(R(instrument_key="NSE:ZZDELIV", series="EQ", trade_date=d, traded_qty=1000, trades=50 + i, deliv_qty=600,
                              deliv_pct=60.0 + i, ingested_at=datetime(2026, 12, 12)))
            await session.commit()
            nse, bse = SymbolData("zzdeliv", {"1d": f}), SymbolData("ZZDELIV", {"1d": f})
            await delivery.attach(session, [nse], "NSE", "1d")
            await delivery.attach(session, [bse], "BSE", "1d")
            return nse, bse
    nse, bse = _run(go())
    got = evaluate(parse("DeliveryPct()"), nse, base_tf="1d")
    assert list(got) == [60.0, 61.0, 62.0]
    assert list(evaluate(parse("Trades()"), nse, base_tf="1d")) == [50.0, 51.0, 52.0]
    assert evaluate(parse("DeliveryPct()"), bse, base_tf="1d").isna().all()


def test_t9_reads_only_its_settings_validates_on_daily_bars_and_separates_the_two_views():
    lib = content.load()
    t9 = lib.idea("T9")
    assert t9.group == "investing" and {s.id for s in t9.scans} == {"pullback", "deeper_fall"}
    assert all(s.base_tf == "1d" for s in t9.scans)
    defaults = t9.defaults()
    assert defaults == {"high_days": 250, "drop_min_pct": 5, "drop_max_pct": 15, "delivery_days": 15, "delivery_min_pct": 65,
                        "trades_days": 20, "trades_long_days": 100}
    def mine(scan):                                    # each scan gets the settings it reads (the library's run does the same)
        return {k: v for k, v in defaults.items() if f"${k}" in scan.text}
    for scan in t9.scans:
        assert validator.validate(parse(scan.text), base_tf="1d", params=mine(scan)).ok, scan.id

    # a stock 10 % below its high: strong delivery and quiet trades -> the pullback view; busier trades -> neither view
    n = 300                                          # the high look-back (default 250 sessions) needs its bars
    f = _daily(n)
    f["close"] = 100.0
    f["high"], f["low"] = 101.0, 99.0
    f.iloc[-10:, f.columns.get_loc("close")] = 90.9
    f.iloc[-10:, f.columns.get_loc("high")] = 91.0
    f.iloc[-10:, f.columns.get_loc("low")] = 90.0
    quiet = [1000.0] * (n - 1) + [600.0]
    data = SymbolData("AAA", {"1d": f}, delivery=_table(f, [70.0] * n, quiet))
    pullback = next(s for s in t9.scans if s.id == "pullback")
    fall = next(s for s in t9.scans if s.id == "deeper_fall")
    assert bool(evaluate(parse(pullback.text), data, base_tf="1d", params=mine(pullback)).iloc[-1])
    assert not bool(evaluate(parse(fall.text), data, base_tf="1d", params=mine(fall)).iloc[-1])
    busy = SymbolData("AAA", {"1d": f}, delivery=_table(f, [70.0] * n, [1000.0] * (n - 1) + [1500.0]))
    assert not bool(evaluate(parse(pullback.text), busy, base_tf="1d", params=mine(pullback)).iloc[-1])

    # 25 % below the high with the recent trades above their longer average -> the deeper fall view
    g = f.copy()
    g.iloc[-10:, g.columns.get_loc("close")] = 75.0
    g.iloc[-10:, g.columns.get_loc("high")] = 76.0
    g.iloc[-10:, g.columns.get_loc("low")] = 74.0
    rising = [1000.0] * (n - 15) + [2000.0] * 15
    deep = SymbolData("AAA", {"1d": g}, delivery=_table(g, [40.0] * n, rising))
    assert bool(evaluate(parse(fall.text), deep, base_tf="1d", params=mine(fall)).iloc[-1])
    assert not bool(evaluate(parse(pullback.text), deep, base_tf="1d", params=mine(pullback)).iloc[-1])
    assert date(2026, 1, 1) < delivery._session_dates(g.index[-1:])[0]
