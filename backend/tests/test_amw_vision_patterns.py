"""VISION LIVE addendum 7: the 5m candle patterns (Nison) the entry watch finds by code. Made-up OHLC only."""
from __future__ import annotations

from app.amw_vision import patterns as PT


def bar(o, h, lo, c):
    return {"open": o, "high": h, "low": lo, "close": c}


DECLINE = [bar(120, 121, 117, 118), bar(118, 119, 115, 116), bar(116, 117, 113, 114), bar(114, 115, 111, 112)]
RISE = [bar(100, 103, 99, 102), bar(102, 105, 101, 104), bar(104, 107, 103, 106), bar(106, 109, 105, 108)]


def names(bars, side, t=None):
    return [p["pattern"] for p in PT.found(bars, len(bars) - 1, side, t)]


def test_hammer_after_a_decline_and_the_shooting_star_after_a_rise():
    assert names([*DECLINE, bar(111.0, 111.6, 107.0, 111.5)], "buy") == ["hammer"]       # body .5, lower shadow 4
    assert names([*RISE, bar(108.5, 113.0, 108.0, 108.2)], "sell") == ["shooting star"]
    assert names([*RISE, bar(111.0, 111.6, 107.0, 111.5)], "buy") == []                   # no decline before it
    assert names([*DECLINE, bar(111.0, 111.6, 107.0, 111.5)], "sell") == []               # only the plan's side


def test_a_long_upper_shadow_is_not_a_hammer():
    assert names([*DECLINE, bar(111.0, 112.5, 107.0, 111.5)], "buy") == []                # opposite shadow 1 of 5.5


def test_engulfing_piercing_and_dark_cloud():
    assert "bullish engulfing" in names([*DECLINE, bar(112, 112.5, 109.5, 110), bar(109.8, 113, 109.5, 112.5)], "buy")
    assert "bearish engulfing" in names([*RISE, bar(108, 110.5, 107.5, 110), bar(110.2, 110.5, 107, 107.5)], "sell")
    pierce = names([*DECLINE, bar(112, 112.2, 108, 108.2), bar(108, 111.5, 107.8, 110.6)], "buy")
    assert pierce == ["piercing pattern"]                                                   # 2.4 of 3.8 = 63 % into
    assert names([*DECLINE, bar(112, 112.2, 108, 108.2), bar(108, 110, 107.8, 109.5)], "buy") == []   # 34 %: not enough
    assert names([*RISE, bar(108, 112, 107.8, 111.8), bar(112, 112.4, 109, 109.4)], "sell") == ["dark cloud cover"]


def test_morning_star_doji_star_and_evening_star():
    a, b = bar(113, 113.2, 109.8, 110), bar(110.6, 111.8, 108.6, 110.8)   # long black, then the rising close
    star, doji = bar(109.6, 110, 108.8, 109.2), bar(109.4, 109.9, 108.9, 109.42)
    assert names([*DECLINE, a, star, bar(109.4, 112.6, 109.2, 112.4)], "buy")[-1] == "morning star"
    assert names([*DECLINE, a, doji, bar(109.4, 112.6, 109.2, 112.4)], "buy")[-1] == "morning doji star"
    up = bar(107, 110.2, 106.8, 110)
    assert names([*RISE, up, bar(110.4, 111.0, 110.2, 110.6), bar(110.5, 110.7, 107.2, 107.5)], "sell")[-1] == "evening star"
    assert b and names([*DECLINE, a, star, bar(109.4, 110.2, 109.2, 110.1)], "buy") == []  # closes only 3 % into the first


def test_tweezers():
    assert "tweezer bottom" in names([*DECLINE, bar(112, 112.2, 109, 109.5), bar(109.6, 111, 109.01, 110.8)], "buy")
    assert "tweezer top" in names([*RISE, bar(108, 111, 107.8, 110.6), bar(110.4, 110.99, 109, 109.2)], "sell")
    assert "tweezer bottom" not in names([*DECLINE, bar(112, 112.2, 109, 109.5), bar(109.6, 111, 108.5, 110.8)], "buy")


def test_thresholds_are_owner_settings():
    t = PT.Thresholds.of({"shadow_ratio": 10, "pierce_pct": "x", "trend_bars": 2})
    assert (t.shadow_ratio, t.pierce_pct, t.trend_bars) == (10.0, 50.0, 2)
    assert names([*DECLINE, bar(111.0, 111.6, 107.0, 111.5)], "buy", t) == []               # 4 < 10 x .5


def test_inside_means_a_bar_reaches_the_zone():
    bars = [bar(110, 111, 108, 109), bar(109, 110, 104, 106)]
    assert PT.touches(bars, [1], 105, 108) and PT.touches(bars, [0], 108, 105) and not PT.touches(bars, [0], 100, 107)
