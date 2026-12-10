"""Owner 10 Dec: every chart given to Vision ends on the SAME last close - the lower timeframe's last price, never the daily
candle's close from the exchange's closing session."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.amw_vision import supply as D


def _bar(t: datetime, o: float, h: float, lo: float, c: float) -> dict:
    return {"t": t, "open": o, "high": h, "low": lo, "close": c}


T5 = datetime(2030, 1, 8, 9, 55, tzinfo=UTC)          # 15:25 IST: the last 5m bar of the session


def _frames(day_close: float) -> dict:
    return {"1d": [_bar(T5 - timedelta(days=1, hours=6), 90, 101, 89, 100), _bar(datetime(2030, 1, 8, 3, 45, tzinfo=UTC), 100, 110, 99, day_close)],
            "1h": [_bar(datetime(2030, 1, 8, 9, 45, tzinfo=UTC), 104, 106, 103, 105.0)],
            "15m": [_bar(datetime(2030, 1, 8, 9, 45, tzinfo=UTC), 104, 106, 104, 105.0)],
            "5m": [_bar(T5 - timedelta(minutes=5), 104, 105, 104, 104.5), _bar(T5, 104.5, 105.5, 104.5, 105.0)]}


def test_the_daily_candle_takes_the_lower_timeframes_last_close():
    out = D.same_last_close(_frames(day_close=111.5))          # closing-session price above the session high
    assert {tf: b[-1]["close"] for tf, b in out.items()} == {"1d": 105.0, "1h": 105.0, "15m": 105.0, "5m": 105.0}
    assert out["1d"][-1]["high"] == 110 and out["1d"][-1]["low"] == 99        # never narrowed
    assert out["1d"][0]["close"] == 100                                      # earlier bars untouched


def test_the_bar_is_widened_to_hold_the_last_price():
    f = _frames(day_close=100.0)
    f["1d"][-1] = {**f["1d"][-1], "high": 104.0}
    assert D.same_last_close(f)["1d"][-1]["high"] == 105.0


def test_a_larger_bar_from_another_session_is_left_alone():
    f = _frames(day_close=111.5)
    f["1d"] = f["1d"][:1]                                       # the daily frame has no bar for this session yet
    f["1h"] = [_bar(datetime(2030, 1, 8, 7, 45, tzinfo=UTC), 1, 2, 1, 1.5)]    # an earlier hour, not holding the last 5m bar
    out = D.same_last_close(f)
    assert out["1d"][-1]["close"] == 100 and out["1h"][-1]["close"] == 1.5
    assert D.same_last_close({"1d": f["1d"]}) == {"1d": f["1d"]}             # no trading-timeframe bars: unchanged
