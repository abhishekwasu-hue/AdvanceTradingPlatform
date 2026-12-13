"""Z10-a (U3 G2): every shipped bar function registered in the no-look-ahead harness (app/quality/lookahead.py).

What is registered:

* indicator  - every public function of the app.indicators modules;
* operand    - every Strategy Builder indicator (`declarative.Operand`, the code the scanner, the strategies and the
  screener's Supertrend / Bollinger / VWAP / session levels share), on the base timeframe and on a higher one;
* pattern    - every candlestick pattern, as the vectorised masks and as the bar-by-bar detectors;
* swing      - the causal swing engine per degree (zigzag and fractal modes) and the fractal swings;
* structure  - market-structure events (BOS / CHoCH), the S/R engine;
* zone       - order blocks, demand / supply zones, overnight gaps, the reversal markers drawn on charts, the zone table;
* screenql   - every function of the ScreenQL registry through the runtime, on the screen's timeframe and through
  `@` higher timeframes (the close-time alignment), plus the fields.

How to add a case (the coverage test, tests/test_z10a_no_lookahead.py, fails until you do, and its message names the
exact line to add):

* a new ScreenQL registry function `Foo` that gives one value per bar: add `"Foo": ["Foo(<typical args>)"]` to
  SCREENQL_SERIES below (add an `@1h` variant when it is timeframed). Each expression must call `Foo` itself.
* a function answered for the last bar only (`timeframed=False`, not varargs - registry.LAST_BAR_ONLY): add it to
  SCREENQL_LAST_BAR, or to SCREENQL_EXEMPT with the reason when it reads no bars (option chain, reference data).
* a new function in an app.indicators module: `register("indicator.<name>_<params>", lambda f: ..., group="indicator")`
  in `_register_indicators`.
* a new Operand indicator or candlestick pattern: nothing to add by hand - `_register_operands` / `_register_patterns`
  loop over the Literal and over registry.PATTERN_NAMES (give an Operand a period in `periods` if 14 is wrong for it).
* anything else that turns bars into a signal, a level or a zone: `register(name, fn, kind=SERIES | EVENTS | LAST_BAR,
  ...)` in the matching `_register_*` - EVENTS needs `known_at` (the bar a record became known at).

Then run `python -m pytest tests/test_z10a_no_lookahead.py -k <name>`: a case must also produce values (non-vacuity).
"""
from __future__ import annotations

import typing
from functools import partial
from typing import Any, Callable, Dict, List, Optional, cast

import numpy as np
import pandas as pd

from app.quality.lookahead import EVENTS, LAST_BAR, REGISTRY, register

BASE_TF = "5m"

# ScreenQL registry functions that read no bars - nothing to look ahead into. They answer "now" (the option chain
# snapshot, reference data as of the run date, a rank across the universe on its last bars) and the validator keeps
# them out of functions that read a history (`registry.LAST_BAR_ONLY`).
SCREENQL_EXEMPT: Dict[str, str] = {
    "Rank": "cross-sectional: the universe's last bars, run through run_screen only (not a per-symbol series)",
    "PercentileRank": "cross-sectional: the universe's last bars, run through run_screen only (not a per-symbol series)",
    "RankScore": ("cross-sectional: a ranking system over the universe's last bars, run through run_screen only; each factor is a "
                  "daily ScreenQL number with its own causal cases, and tests/test_n3_s7a_rankings.py checks the rank at each date "
                  "equals a run on bars cut there (no look-ahead)"),
    "PCR": "the supplied option-chain snapshot, not bars",
    "ChainBias": "the supplied option-chain snapshot, not bars",
    "MaxPainDistancePct": "the supplied option-chain snapshot, not bars",
    "FuturesOI": ("FN2-e: the near-month future's OI in the stored option-chain snapshot read at or before the bar's close, not "
                  "bars (tests/test_fn2e_chain_run.py: a snapshot read after the bar is never used)"),
    "BandDistancePct": ("M94 PR-3: the day's price band in the user's broker quote, read now, not bars (last bar only; "
                        "tests/test_m94_bands.py)"),
    "Sector": "reference data as of the run date, not bars",
    "Industry": "reference data as of the run date, not bars",
    "McapBucket": "reference data as of the run date, not bars",
    "IndexMember": "reference data as of the run date, not bars",
    "IsFnO": "reference data as of the run date, not bars",
}

_SD_LOOSE = "leg_mult=1, out_mult=1, leg_body_pct=50, base_body_pct=90, base_mult=0.9"   # M97: zones on the synthetic walk

# ScreenQL expressions per registry function (base timeframe 5m). Every function appears at least once; the `@`
# variants exercise the higher-timeframe alignment (a 1h / 1d value is visible only after that bar has closed).
SCREENQL_SERIES: Dict[str, List[str]] = {
    "SMA": ["SMA(close, 10)", "SMA(close, 10)@1h"],
    "EMA": ["EMA(close, 20)", "EMA(close, 5)@1d"],
    "RSI": ["RSI(14)", "RSI(14)@1h"],
    "ADX": ["ADX(14)"],
    "PlusDI": ["PlusDI(14)"],
    "MinusDI": ["MinusDI(14)"],
    "ATR": ["ATR(14)", "ATR(5)@1d"],
    "VWAP": ["VWAP()"],
    "Max": ["Max(high, 20)", "Max(high, 5)@1h"],
    "Min": ["Min(low, 20)"],
    "Greatest": ["Greatest(open, close)"],
    "Least": ["Least(open, close, low)"],
    # U9 TX2: the watch-then-trigger transition (`library.transition_ast`) - the ready condition on the bar before
    "Count": ["Count(10, close > open)", "Count(1, close > EMA(close, 20))[1]"],
    "CountStreak": ["CountStreak(close > open)"],
    "CrossAbove": ["CrossAbove(close, SMA(close, 10))"],
    "CrossBelow": ["CrossBelow(close, EMA(close, 10))"],
    "PctChange": ["PctChange(close, 5)"],
    "PctBelowHigh": ["PctBelowHigh(20)", "PctBelowHigh(5)@1h"],
    "ZScore": ["ZScore(close, 20)"],
    "Lag": ["Lag(close, 3)"],
    # FN2-c: the math functions read only the bar they are on
    "Abs": ["Abs(close - open)", "Abs(close - open)@1h"], "Round": ["Round(close, 1)", "Round(close)@1h"],
    "Floor": ["Floor(close)", "Floor(close)@1h"], "Ceil": ["Ceil(close)", "Ceil(close)@1h"],
    "Sqrt": ["Sqrt(volume)", "Sqrt(volume)@1h"],
    "Supertrend": ["Supertrend(10, 3)", "Supertrend(10, 3)@1h"],
    # TPL-1: the add-indicator work
    "SupertrendDir": ["SupertrendDir(10, 3)", "SupertrendDir(7, 2)@1h"],
    "MACD": ["MACD(12, 26, 9)", "MACD(5, 13, 4)@1h"],
    "MACDSignal": ["MACDSignal(12, 26, 9)"],
    "MACDHist": ["MACDHist(12, 26, 9)"],
    "WMA": ["WMA(close, 10)", "WMA(close, 5)@1h"],
    "HMA": ["HMA(close, 16)"],
    # Strategy templates step 2: one moving average whose type is a setting
    "MA": ['MA(close, 10, "EMA")', 'MA(close, 10, "SMA")@1h', 'MA(close, 8, "WMA")', 'MA(close, 16, "HMA")'],
    "StochK": ["StochK(14, 3)", "StochK(5, 1)@1h"],
    "StochD": ["StochD(14, 3, 3)"],
    "PSAR": ["PSAR(0.02, 0.02, 0.2)", "PSAR()@1h"],
    "PSARDir": ["PSARDir(0.02, 0.02, 0.2)"],
    # FN2-a: CCI, MFI, Williams %R, OBV and the Aroon lines
    "CCI": ["CCI(20)", "CCI(14)@1h"],
    "MFI": ["MFI(14)", "MFI(10)@1h"],
    "WilliamsR": ["WilliamsR(14)", "WilliamsR(10)@1h"],
    "OBV": ["OBV()", "OBV()@1h", "OBV() - SMA(OBV(), 20)"],
    "AroonUp": ["AroonUp(25)", "AroonUp(14)@1h"],
    "AroonDown": ["AroonDown(25)", "AroonDown(14)@1h"],
    "BBUpper": ["BBUpper(20, 2)"],
    "BBMid": ["BBMid(20, 2)"],
    "BBLower": ["BBLower(20, 2)"],
    # FN2-a (part 2): Keltner, stochastic RSI, TMA, Ichimoku (the leading spans as computed `shift` bars before)
    "KeltnerUpper": ["KeltnerUpper(20, 2)", "KeltnerUpper(10, 1.5)@1h"],
    "KeltnerMid": ["KeltnerMid(20, 2)", "KeltnerMid(10, 2)@1h"],
    "KeltnerLower": ["KeltnerLower(20, 2)", "KeltnerLower(10, 1.5)@1h"],
    "StochRSI": ["StochRSI(14)", "StochRSI(5)@1h"],
    "TMA": ["TMA(close, 10)", "TMA(close, 7)@1h"],
    "IchimokuTenkan": ["IchimokuTenkan(9)", "IchimokuTenkan(9)@1h"],
    "IchimokuKijun": ["IchimokuKijun(26)", "IchimokuKijun(10)@1h"],
    "IchimokuSpanA": ["IchimokuSpanA(9, 26, 26)", "IchimokuSpanA(3, 6, 5)@1h"],
    "IchimokuSpanB": ["IchimokuSpanB(52, 26)", "IchimokuSpanB(8, 5)@1h"],
    "DayOpen": ["DayOpen()"],
    "FirstInSession": ["FirstInSession(close > ORHigh(30))", "FirstInSession(close > open)@15m"],
    "PDH": ["PDH()"],
    "PDL": ["PDL()"],
    "PDC": ["PDC()"],
    "ORHigh": ["ORHigh(30)"],
    "ORLow": ["ORLow(15)"],
    "Pattern": ['Pattern("hammer")', 'Pattern("bullish_engulfing")', 'Pattern("morning_star")', 'Pattern("inside_bar")@1h',
                # AMW-3: the v2 candles (ATR(14) of the bars so far) and the status known on the bar after the pattern
                'Pattern("bullish_strong_body")', 'Pattern("bearish_strong_body")', 'Pattern("bearish_gap_reversal")',
                'Pattern("bearish_pin_bar", "confirmed")', 'Pattern("bullish_engulfing", "failed")', 'Pattern("hammer", "unconfirmed")',
                'Pattern("bullish_strong_body", "confirmed")@15m'],
    "SwingHigh": ["SwingHigh(0)", "SwingHigh(1)", "SwingHigh(2)", "SwingHigh(3)"],
    "SwingLow": ["SwingLow(0)", "SwingLow(1)"],
    "SwingDirection": ["SwingDirection(0)", "SwingDirection(1)@1h"],
    # idea library IDEA-14: the swings before the latest one (head and shoulders)
    "PriorSwingHigh": ['PriorSwingHigh(0)', 'PriorSwingHigh(0, "two")', 'PriorSwingHigh(1, "one")@1h'],
    "PriorSwingLow": ['PriorSwingLow(0)', 'PriorSwingLow(1, "three")'],
    "SwingZoneStrength": ['SwingZoneStrength("low", 0)', 'SwingZoneStrength("high", 1)'],
    "SwingZoneDistance": ['SwingZoneDistance("low", 0)', 'SwingZoneDistance("high", 0)'],
    # wave templates companions (flag screener_waves): the far side of the smaller swing zone's area
    "SwingZoneEdge": ['SwingZoneEdge("low", 0, 1)', 'SwingZoneEdge("high", 1, 0.5)', 'SwingZoneEdge("low", 0, 0)@15m'],
    "ReversalAt": ['ReversalAt(SwingLow(0), "bullish")', 'ReversalAt(SMA(close, 20), "bearish")'],
    "RealBreak": ['RealBreak(SwingHigh(0), "above", 20)', 'RealBreak(PDL(), "below")'],
    "MedianRange": ["MedianRange(20)", "MedianRange(10)@1h"],
    # M99 B1-a (flag m99_primitives): the per-bar classifier (app/price_action/bar_class.py)
    "RelRange": ["RelRange(20)", "RelRange(5)@1h"],
    "SpreadClass": ["SpreadClass(20)", "SpreadClass(10, narrow=0.9, wide=1.1, ultra=1.5)", "SpreadClass(5)@1h"],
    "ClosePosition": ["ClosePosition()", "ClosePosition(part=0.25)", "ClosePosition()@1h"],
    "BarDirection": ["BarDirection()", "BarDirection()@1h"],
    "VolumeClass": ["VolumeClass(20)", "VolumeClass(10, low=0.9, high=1.1, ultra=1.5)", "VolumeClass(5)@1h"],
    # M99 P3 (flag vsa_pack): the volume spread detectors (app/price_action/vsa.py) - the background, the two-bar readings
    # (stopping volume closing low, shake-out) and the next-bar confirmation are all read from closed bars only
    "VSA": ['VSA("no_demand")', 'VSA("shake_out", confirm=TRUE)', 'VSA("stopping_volume", background=FALSE)',
            'VSA("effort_vs_result", "strength", n=10, trend_bars=5)', 'VSA("test")@1h'],
    # M99 P4 (flag wyckoff_pack): the Wyckoff range reader (app/price_action/wyckoff.py) - every event is known on its
    # confirming bar, phases and levels as known at each close
    "Wyckoff": ['Wyckoff("in_range")', 'Wyckoff("shake", "strength", b_vs_a=0.5)', 'Wyckoff("phase_c")', 'Wyckoff("bias", "strength")',
                'Wyckoff("significant_bar")@1h'],
    # the first case is read against the close: a range level is flat inside a range, so "level > level[1]" (the S6 sweep's
    # default condition for a factor) would almost never hold
    "WyckoffLevel": ['WyckoffLevel("range_top") - close', 'WyckoffLevel("range_bottom", k_back=2)', 'WyckoffLevel("range_top", pivot=2)'],
    # M99 P6 (flag pa_pack): the price-action pattern pack (app/price_action/pa_pack.py) - confirmed swings, the watched
    # patterns' levels and the candles are all read from closed bars only
    "PricePattern": ['PricePattern("fault")', 'PricePattern("climax", "up", degree=1)', 'PricePattern("missing_link")',
                     'PricePattern("baston", entry="touch")', 'PricePattern("trigger_candle", trigger="tail")',
                     'PricePattern("head_shoulders")', 'PricePattern("cup_handle", rim_tol=0.3)', 'PricePattern("hammer")@1h',
                     'PricePattern("two_bar_reversal", tall_k=1)'],
    "PricePatternLevel": ['PricePatternLevel("neckline")', 'PricePatternLevel("cup_rim")', 'PricePatternLevel("baston_zone_high")',
                          'PricePatternLevel("trigger_level")@1h'],
    # AMW-3 (flag screenql_amw_functions): population stdev, RSI divergence and swing labels from CONFIRMED swings, the
    # session-time window (a bar's own start time)
    "StDev": ["StDev(close, 20)", "StDev(close, 5)@1h", "StDev(RSI(14), 10)"],
    "RsiDivergence": ['RsiDivergence("bullish", 30)', 'RsiDivergence("bearish", 30)', 'RsiDivergence("bullish", 60, 1)',
                      'RsiDivergence("bullish", 40)@15m',
                      # strategy templates E2 (TPL-7): the RSI period as a named argument, and the divergence's prices
                      'RsiDivergence("bullish", 30, 0, period=7)', 'RsiDivergence("bearish", 40, 0, period=21)',
                      # wave templates companions: the hidden divergence as a named argument
                      'RsiDivergence("bullish", 30, 0, kind="hidden")', 'RsiDivergence("bearish", 40, 1, period=9, kind="hidden")',
                      'RsiDivergence("bearish", 30, 0, kind="regular")@15m'],
    "RsiDivergenceRef": ['RsiDivergenceRef("extreme", "bullish")', 'RsiDivergenceRef("confirm_bar", "bearish", 0, period=9)',
                         'RsiDivergenceRef("extreme", "bullish", 0, period=7)@15m',
                         'RsiDivergenceRef("extreme", "bearish", 0, kind="hidden")', 'RsiDivergenceRef("confirm_bar", "bullish", 0, kind="hidden")'],
    "SwingLabel": ['SwingLabel("high")', 'SwingLabel("low", 1)', 'SwingLabel("high", 0)@15m'],
    "TimeOfDay": ['TimeOfDay("09:30", "14:45")', 'TimeOfDay("15:00", "09:30")', 'TimeOfDay("10:15", "13:15")@1h'],
    # Wave templates W1 (flag screener_waves): the causal wave count from CONFIRMED swings, recomputed on new swings only
    "WaveState": ["WaveState(1)", "WaveState(2)", "WaveState(1)@15m", 'WaveState(1) == "IMP_3"'],
    "WaveType": ["WaveType(1)", "WaveType(3)"],
    "WaveAlt": ["WaveAlt(1)", "WaveAlt(2)"],
    "WaveClarity": ["WaveClarity(1)", "WaveClarity(1)@15m"],
    # Wave templates W2-W4 (same flag): the main count's levels, ratios and anchored lines, the line break and its retest
    "WaveOrigin": ["WaveOrigin(1)", "WaveOrigin(2)", "WaveOrigin(1)@15m"],
    "WaveEnd": ['WaveEnd(1, "current")', 'WaveEnd(1, "A")', 'WaveEnd(1, "2")', 'WaveEnd(2, "A")', 'WaveEnd(1, "B")@15m'],
    "WaveInvalidation": ["WaveInvalidation(1)", "WaveInvalidation(2)", "WaveInvalidation(1)@15m"],
    # the synthetic bars hold no fifth wave with a short wave three: the cap is counted (tests/test_wave3_levels_lines.py
    # checks it by truncation on a hand-made fifth wave)
    "WaveCap": ["Count(20, WaveCap(1) > 0)", "Count(20, WaveCap(2) > 0)"],
    "WaveBeyondOrigin": ["WaveBeyondOrigin(1)", "WaveBeyondOrigin(1) AND close > open"],
    "WaveRetrace": ["WaveRetrace(1, 0.5)", "WaveRetrace(2, 0.618)@15m"],
    "WaveProjection": ['WaveProjection(1, "previous", 1)', 'WaveProjection(1, "A", 1.618)'],
    "WaveRatio": ["WaveRatio(1)", 'WaveRatio(1, "A")', "WaveRatio(2)@15m"],
    "WaveLineLevel": ['WaveLineLevel(1, "channel_current")', 'WaveLineLevel(1, "zero_two")', 'WaveLineLevel(1, "channel_B")',
                      'WaveLineLevel(2, "two_four")'],
    "WaveVolumeLower": ['WaveVolumeLower(1, "current")', 'WaveVolumeLower(1, "B", "A")', 'WaveVolumeLower(1, "2", "1")',
                        'WaveVolumeLower(2, "current", "previous")@15m'],
    "WaveLineBreak": ['WaveLineBreak(1, "channel_current", "up", 0)', 'WaveLineBreak(1, "zero_two", "down", 0)',
                      'WaveLineBreak(1, "channel_B", "down", 0)'],
    # U6 BK1 breakout screens (one signal per leg) and their factors; volume and distance conditions off so they fire
    "RangeBreakout": ['RangeBreakout("up", 20, 0, 0)', 'RangeBreakout("down", 10, 0.1, 0, "auto")', 'RangeBreakout("up", 10, 0, 0)@1h'],
    "SwingBreakout": ['SwingBreakout("up", 0, 0)', 'SwingBreakout("down", 0, 0)@1h'],
    "SwingBreakType": ['SwingBreakType("up", 0, 0)', 'SwingBreakType("down", 0, 0)'],
    "NRBreakout": ['NRBreakout("up", "nr7", 0, 0)', 'NRBreakout("down", "inside", 0, 0)', 'NRBreakout("up", "nr4", 0, 0)@1h'],
    "NewHighBreakout": ['NewHighBreakout("down", 1, 0, 0)'],          # Daily / Weekly in screens; daily cases below
    "RangeExpansion": ['RangeExpansion("up", 1.5, 0)', 'RangeExpansion("down", 1.5, 0)@1h'],
    "VolumeBreakout": ['VolumeBreakout("up", 1.5)', 'VolumeBreakout("down", 1.5, 10)'],
    # Strategy templates step 2 (owner order R2): the breakout level companions (prices on signal bars; held_level forward)
    "RangeBreakoutRef": ['RangeBreakoutRef("level", "up", 20, 0, 0)', 'RangeBreakoutRef("stop_base", "down", 10, 0.1, 0, "auto")',
                         'RangeBreakoutRef("held_level", "up", 10, 0, 0, "fixed")', 'RangeBreakoutRef("stop_level_atr", "up", 10, 0, 0)@1h'],
    "LineBreakoutRef": ['LineBreakoutRef("level", "up", "line", 2, 0)', 'LineBreakoutRef("stop_midpoint", "down", "channel", 2, 0)',
                        'LineBreakoutRef("held_level", "up", "line", 2, 0)'],
    # Strategy templates step 4 (R2 for the other breakout families): the companions of the swing, inside / NR, volume,
    # Donchian, moving-average, pattern and VCP breakouts (prices on signal bars; held_level forward)
    "SwingBreakoutRef": ['SwingBreakoutRef("level", "up", 0, 0)', 'SwingBreakoutRef("stop_level_atr", "down", 0, 0, 1)',
                         'SwingBreakoutRef("held_level", "up", 0, 0)'],
    "NRBreakoutRef": ['NRBreakoutRef("fail_level", "up", "nr7", 0, 0)', 'NRBreakoutRef("stop_base", "down", "inside", 0, 0)',
                      'NRBreakoutRef("held_level", "up", "nr4", 0, 0)@1h'],
    "VolumeBreakoutRef": ['VolumeBreakoutRef("stop_level_atr", "up", 1.5)', 'VolumeBreakoutRef("level", "down", 1.5, 10)',
                          'VolumeBreakoutRef("held_level", "up", 1.5)'],
    "DonchianBreakoutRef": ['DonchianBreakoutRef("stop_midpoint", "up", 20, 0)', 'DonchianBreakoutRef("base_low", "down", 10, 0.1)',
                            'DonchianBreakoutRef("held_level", "up", 10, 0)@1h'],
    "MABreakoutRef": ['MABreakoutRef("stop_level_atr", "up", 20, "sma", 0)', 'MABreakoutRef("level", "down", 20, "ema", 0)',
                      'MABreakoutRef("held_level", "up", 10, "sma", 0)'],
    "PatternBreakoutRef": ['PatternBreakoutRef("stop_base", "up", "triangle", 0, 0)', 'PatternBreakoutRef("level", "down", "flag", 0, 0)',
                           'PatternBreakoutRef("held_level", "up", "triangle", 0, 0)',
                           'PatternBreakoutRef("base_low", "up", "flag", 0, 0, pole=2, flag_min=3, flag_max=10, retrace=0.6)'],
    # M93-Q2: the up pivot is the base high - a random walk almost never rallies from the last low past the first high without
    # a swing high on the way, so the up side's look-ahead cases run on the VCP fixture (tests/test_z7_bk3_breakouts.py)
    "VCPBreakoutRef": ['VCPBreakoutRef("level", "down", 2, 1, 0, 0, FALSE, FALSE)', 'VCPBreakoutRef("stop_base", "down", 2, 1, 0, 0, FALSE, FALSE)'],
    "RelVolume": ["RelVolume(20)", "RelVolume(10)@1h"],
    "ATRPercentile": ["ATRPercentile(14, 50)", "ATRPercentile(14, 20)@1h"],
    "DowTrend": ["DowTrend(0)", "DowTrend(0)@15m"],                    # @1h: 50 bars here, too few confirmed swings to read
    # M99 B1-c (flag m99_primitives): the structure tracker's per-bar BOS / CHoCH and regime (one bar at a time)
    "StructureEventSeries": ["StructureEventSeries()", "StructureEventSeries(pivot_n=3, swing_k=1)", "StructureEventSeries()@15m",
                             'Count(50, StructureEventSeries() != "")'],
    "RegimeTag": ["RegimeTag()", "RegimeTag(range_width=4, range_swings=4)", "RegimeTag(swing_k=1)@15m"],
    # U6 BK2 intraday session functions (the session clock, VWAP from the open, time-of-day volume from prior sessions)
    "ORBreakout": ['ORBreakout("up", 15, 0, FALSE, 15, 0)', 'ORBreakout("down", 30, 0, FALSE, 0, 0)@15m'],
    "DayLevelBreak": ['DayLevelBreak("up", "prev_day", 0, FALSE, 15, 0)', 'DayLevelBreak("down", "first_hour", 0, FALSE, 0, 0)',
                      'DayLevelBreak("up", "first_candle", 0, FALSE, 0, 0)@15m'],
    "DayExtremeBreak": ['DayExtremeBreak("up", 0, FALSE, 15, 0)', 'DayExtremeBreak("down", 0, FALSE, 0, 0)@15m'],
    "RelVolumeTOD": ["RelVolumeTOD(5)", 'RelVolumeTOD(3, "cumulative")@1h'],
    "SessionVWAP": ["SessionVWAP()", "SessionVWAP()@1h"],
    # M94 PR-1: the session's running values (this bar included) and the pre-open levels - the PreOpen cases run on the
    # synthetic sessions with each date's first bar moved before the open (SCREENQL_PREOPEN: the data then has pre-open bars)
    "SessionHigh": ["SessionHigh()", "SessionHigh()@1h"],
    "SessionLow": ["SessionLow()", "SessionLow()@15m"],
    "SessionVolume": ["SessionVolume()", "SessionVolume()@1h"],
    "SessionCount": ["SessionCount(close > open)", "SessionCount(close > SessionVWAP())@15m"],
    "PreOpenHigh": ["PreOpenHigh()", "PreOpenHigh()@15m"],
    "PreOpenLow": ["PreOpenLow()"],
    "PreOpenVolume": ["PreOpenVolume()", "PreOpenVolume()@1h"],
    # M99 P2: the key-level grade (the previous session's levels and the session's own; a band of half an ATR)
    "LevelGrade": ['LevelGrade("PDH", "grade", 0.5, 50)', 'LevelGrade("SESSION_LOW", "touches", 0.5)@1h'],
    # U6 BK3: VCP (Daily in screens; daily cases below) and the indicator breakouts; volume and distance conditions off
    "VCPBreakout": ['VCPBreakout("down", 2, 1, 0, 0, FALSE, FALSE)'],                       # up side: M93-Q2 note above
    "VCPReady": ['VCPReady("up", 2, 1, 5, FALSE)', 'VCPReady("down", 2, 1, 10, FALSE, FALSE)'],
    "DeliveryPct": ["DeliveryPct()", "SMA(DeliveryPct(), 5)", "DeliveryPct() > SMA(DeliveryPct(), 20)"],    # INV-A item 2: daily only
    "Trades": ["Trades()", "Trades() < SMA(Trades(), 20)"],
    "DonchianBreakout": ['DonchianBreakout("up", 20, 0)', 'DonchianBreakout("down", 55, 0.1)', 'DonchianBreakout("up", 10, 0)@1h'],
    "SqueezeBreakout": ['SqueezeBreakout("up", "bollinger", 20, 50, 0)', 'SqueezeBreakout("down", "ttm", 20, 50, 0)',
                        'SqueezeBreakout("up", "ttm", 10, 20, 0)@1h'],
    "MABreakout": ['MABreakout("up", 50, "sma", 0)', 'MABreakout("down", 20, "ema", 0)', 'MABreakout("up", 10, "sma", 0)@1h'],
    "RegimeBreakout": ['RegimeBreakout("up", 15, 10, 30, 0)', 'RegimeBreakout("down", 15, 10, 30, 0)', 'RegimeBreakout("down", 20, 10, 35, 0)@1h'],
    # U6 BK4: trendline / pattern / gap / retest breakouts; volume and distance conditions off so they fire
    "TrendlineBreakout": ['TrendlineBreakout("up", "line", 2, 0)', 'TrendlineBreakout("down", "channel", 2, 0)',
                          'TrendlineBreakout("up", "line", 2, 0)@1h'],
    # idea library IDEA-12: the B5 channel's trend-side line on every bar
    "ChannelLine": ['ChannelLine("up")', 'ChannelLine("down", 2, 2)', 'ChannelLine("down")@1h'],
    "PatternBreakout": ['PatternBreakout("up", "triangle", 0, 0)', 'PatternBreakout("down", "flag", 0, 0)', 'PatternBreakout("up", "triangle", 0, 0)@1h',
                        # M94: the named flag / pennant settings
                        'PatternBreakout("up", "flag", 0, 0, pole=2, pole_bars=12, flag_min=3, flag_max=10, retrace=0.6)'],
    # the synthetic 5m sessions open where the previous one closed or with a gap: only some sessions gap (down here)
    "GapBreakout": ['GapBreakout("down", "prev_day", 15)', 'GapBreakout("down", "prev_day", 5)', 'GapBreakout("down", "prev_day", 60)@15m'],
    "GapType": ['GapType("down", "prev_day", 15)', 'GapType("up", "prev_day", 30)@15m'],
    # strategy templates TPL-8 (R2 for the gap family): the gap's prices on its signal bars (held_level forward)
    "GapBreakoutRef": ['GapBreakoutRef("level", "down", "prev_day", 15)', 'GapBreakoutRef("stop_level_atr", "down", "prev_day", 5, 1)',
                       'GapBreakoutRef("held_level", "down", "prev_day", 15)@15m'],
    "RetestEntry": ['RetestEntry("down", "trendline", 20, FALSE)', 'RetestEntry("down", "donchian", 20, FALSE)', 'RetestEntry("up", "trendline", 20, TRUE)',
                    # wave templates R7: the retest of a broken wave line / wave end
                    'RetestEntry("up", "wave_line", 20, FALSE, 1, "channel_current", "A", 0)',
                    'RetestEntry("down", "wave_end", 20, FALSE, 1, "channel_B", "B", 0)',
                    # strategy templates R7: a channel retest (the edge projected), the base breakout's settings forwarded
                    'RetestEntry("up", "channel", 20, FALSE, k=0)', 'RetestEntry("down", "range", 20, FALSE, k=0, n=10, v=0, mode="auto")',
                    'RetestEntry("up", "swing", 20, FALSE, k=0, swing=0)',
                    # owner decision TPL-Q18 (C4): the trendline retest with the line projected to the retest bar
                    'RetestEntry("down", "trendline_projected", 20, FALSE, k=0)', 'RetestEntry("up", "trendline_projected", 20, FALSE, k=0, touches=3)'],
    "RetestEntryRef": ['RetestEntryRef("held_level", "up", "channel", 20, FALSE, k=0)',
                       'RetestEntryRef("retest_low", "down", "range", 20, FALSE, k=0, v=0)',
                       'RetestEntryRef("stop_level_atr", "up", "trendline", 20, FALSE, 1, k=0)',
                       'RetestEntryRef("retest_low", "down", "swing", 20, FALSE, k=0, swing=0)',
                       'RetestEntryRef("held_level", "down", "trendline_projected", 20, FALSE, k=0)'],
    # M55 T5: the ported level gate as a series (strategy template A1), on 15-minute bars long enough for the Daily trend
    # (AREA_GATE_CASE: 60 sessions, where the gate fires on the short side; tests/test_m55_t5_pullback_area.py checks both sides)
    "AreaGate": ['AreaGate("down")', 'AreaGate("down", min_rr=1, max_armed_bars=12)'],
    "AreaGateRef": ['AreaGateRef("invalidation", "down")', 'AreaGateRef("invalidation", "down", sl_buffer_mr=0.5)'],
    # M97 PR-1 (flag sd_pack): the generic Supply & Demand zones; the synthetic walk has few candles that pass the reference
    # body tests, so most cases loosen them (_SD_LOOSE) to make zones form, get visited and get violated
    "SDZoneDistancePct": [f'SDZoneDistancePct("demand", "any", {_SD_LOOSE})', f'SDZoneDistancePct("supply", "tested", {_SD_LOOSE})',
                          f'SDZoneDistancePct("demand", "fresh", {_SD_LOOSE})@15m', 'SDZoneDistancePct("demand", leg_body_pct=50, base_body_pct=90)'],
    "SDZoneEnter": [f'SDZoneEnter("demand", {_SD_LOOSE})', f'SDZoneEnter("supply", {_SD_LOOSE}, edge="body")'],
    "SDZoneFormed": [f'SDZoneFormed("any", {_SD_LOOSE})', f'SDZoneFormed("DBD", {_SD_LOOSE}, out_ref="atr")',
                     f'SDZoneFormed("demand", {_SD_LOOSE})@15m'],
    "SDZoneViolated": [f'SDZoneViolated("demand", {_SD_LOOSE})', f'SDZoneViolated("supply", {_SD_LOOSE})'],
    "SDZoneEdge": [f'SDZoneEdge("demand", "proximal", {_SD_LOOSE})', f'SDZoneEdge("supply", "distal", {_SD_LOOSE}, edge="body")',
                   f'SDZoneEdge("supply", "proximal", {_SD_LOOSE})@15m'],
    # M99 P1 (flag sd_pack): the swing-extreme / engulfing zones, the swap level, the entry types, the odds score,
    # compression and the higher-timeframe tag (its zones from the 1h bars closed by each 5m bar's close)
    "SDZoneEntry": [f'SDZoneEntry("demand", "touch", {_SD_LOOSE}, kind="both")', f'SDZoneEntry("supply", "confirm", {_SD_LOOSE}, confirm_body_pct=0)',
                    f'SDZoneEntry("demand", "break_retest", {_SD_LOOSE}, swap=TRUE, swap_mult=0)',
                    f'SDZoneEntry("supply", "touch", {_SD_LOOSE}, kind="swing", swing_left=3)@15m'],
    "SDZoneEntryRef": [f'SDZoneEntryRef("demand", "distal", "touch", {_SD_LOOSE}, kind="swing", swing_left=3)',
                       f'SDZoneEntryRef("supply", "proximal", "break_retest", {_SD_LOOSE}, swap=TRUE, swap_mult=0)'],
    "SDZoneEntryScore": [f'SDZoneEntryScore("demand", "touch", {_SD_LOOSE}, htf="1h")',
                         f'SDZoneEntryScore("supply", "confirm", {_SD_LOOSE}, confirm_body_pct=0, kind="both")'],
    "SDZoneScore": [f'SDZoneScore("demand", "any", {_SD_LOOSE})', f'SDZoneScore("supply", "fresh", {_SD_LOOSE}, kind="both", htf="1h")',
                    f'SDZoneScore("demand", "tested", {_SD_LOOSE}, comp_bars=4, comp_steps=2, comp_mult=3)@15m'],
    "SDZoneCompression": [f'SDZoneCompression("supply", {_SD_LOOSE}, comp_bars=4, comp_steps=2, comp_mult=3)',
                          f'SDZoneCompression("demand", {_SD_LOOSE}, kind="both", comp_bars=3, comp_steps=1, comp_mult=5)'],
    "SDZoneHtfWith": [f'SDZoneHtfWith("demand", "any", {_SD_LOOSE}, htf="1h")', f'SDZoneHtfWith("supply", "any", {_SD_LOOSE}, kind="both", htf="15m")'],
    # Z7a-3: market zones from stored snapshots - the case builds a causal snapshot timeline from the bars (_zone_timeline)
    "NearZone": ['NearZone("demand", 0.5)', "NearZone()@1h", 'NearZone("supply", 1.0, "zones")'],
    "ZoneRole": ["ZoneRole(0.5)", "ZoneRole(1.0)@1h"],
    "ZoneState": ['ZoneState("any", 1.0)', 'ZoneState("demand", 0.8, "levels")@1h'],
    "ZoneStrength": ['ZoneStrength("any", 1.0)', 'ZoneStrength("supply", 2.0)@1h'],
    # N3 S8a: ownership and events - the case builds a causal timeline of patterns and events from the bars (_ownership_timeline)
    "Holding": ['Holding("promoter")', 'Holding("pledge")@1h', 'Holding("fii")[2]'],
    "HoldingChange": ['HoldingChange("promoter", 1)', 'HoldingChange("dii", 2)@1h'],
    "DaysToEvent": ['DaysToEvent("results")', 'DaysToEvent("any")@1h', 'DaysToEvent("ex_date") <= 5'],
    # U7 LG3: point-in-time fundamentals - the case builds a causal timeline of reports from the bars (_fundamentals_timeline)
    "EPSGrowthYoY": ["EPSGrowthYoY()", "EPSGrowthYoY()@1h"],
    "SalesGrowthYoY": ["SalesGrowthYoY()"],
    "EarningsYield": ["EarningsYield()", "EarningsYield()[3]"],
    "ReturnOnCapital": ["ReturnOnCapital()"],
    "GrahamNumber": ["GrahamNumber()", "close > GrahamNumber()"],
    "NCAVPerShare": ["NCAVPerShare()"],
    # M99 B1-b (flag m99_primitives): Fibonacci levels of the CONFIRMED swings and the nearest price cluster
    "FibLevel": ['FibLevel("retrace", 0.618)', 'FibLevel("extend", 1.618, 1)', 'FibLevel("golden", 0.382)', 'FibLevel("retrace", 0.5)@1h'],
    "FibDistancePct": ['FibDistancePct("retrace", 0.5)', 'FibDistancePct("extend", 1, 0)@15m'],
    "ClusterDistancePct": ['ClusterDistancePct(0.3)', 'ClusterDistancePct(0.5, "atr")', 'ClusterDistancePct(0.5, "pct", 1)@15m'],
    # M99 P5 (flag fib_ew_pack): the Fibonacci + Elliott pack (app/price_action/fib_ew.py) - every reading on the bar it
    # becomes known, every level as known at each close
    "FibEw": ['FibEw("cluster_touch")', 'FibEw("wave3_entry", "up")', 'FibEw("zigzag_c_entry", "any", zz_trigger="wave_b")',
              'FibEw("count_void", "down", void_on="wick")', 'FibEw("impulse_complete")', 'FibEw("diagonal_complete", "any", degree=2)',
              'FibEw("cluster_touch", "up", band=1, band_mode="pct")@1h'],
    "FibEwLevel": ['FibEwLevel("invalidation") - close', 'FibEwLevel("invalidation")', 'FibEwLevel("thrust")', 'FibEwLevel("cluster_low")', 'FibEwLevel("wave3_trigger")',
                   'FibEwLevel("cluster_high", band=1, band_mode="pct")'],
}
# M94: the expressions that read the pre-open bars run on bars that have them (`with_preopen`)
SCREENQL_PREOPEN = frozenset(text for name in ("PreOpenHigh", "PreOpenLow", "PreOpenVolume") for text in SCREENQL_SERIES[name])
PREOPEN_SHIFT = pd.Timedelta(minutes=10)


def with_preopen(f: pd.DataFrame) -> pd.DataFrame:
    """M94: the same bars with each date's first bar stamped PREOPEN_SHIFT earlier (09:05 instead of 09:15 IST on the
    synthetic sessions), so every session has one pre-open bar before its open. Row by row and in place of the stamp
    only: a cut or a changed future gives the same rows up to t."""
    if not len(f):
        return f
    days = pd.DatetimeIndex(f.index).tz_convert("Asia/Kolkata").normalize()
    first = np.r_[True, days[1:] != days[:-1]]
    out = f.copy()
    out.index = pd.DatetimeIndex([t - PREOPEN_SHIFT if k else t for t, k in zip(f.index, first)])
    return out


SCREENQL_FIELDS: List[str] = ["close", "volume", "close@1h", "high@1d[1]", "low[2]"]
# A daily screen: weekly and monthly bars built from the daily ones (W-MON / month-start buckets, close-time alignment).
# Functions the exchange prints once per session (registry timeframes=("1d",) and a per-session data family): their
# SCREENQL_SERIES cases run on daily bars only (an intraday bar would read its session's figure before the close).
SCREENQL_DAILY_ONLY = frozenset({"DeliveryPct", "Trades"})

SCREENQL_DAILY: List[str] = ["close@1w", "SMA(close, 5)@1w", "RSI(14)@1w", "close@1M[1]", "Max(high, 3)@1M", "PDH()",
                             'NewHighBreakout("up", 4, 0, 0)', 'NewHighBreakout("down", 26, 0, 0)', "DowTrend(0)@1w",   # U6 BK1
                             'VCPBreakout("down", 2, 1, 0, 0, FALSE)',                                                  # U6 BK3 (up: M93-Q2)
                             'VCPReady("up", 2, 1, 10, FALSE)', 'DonchianBreakout("up", 55, 0)', 'SqueezeBreakout("up", "bollinger", 20, 125, 0)',
                             'SqueezeBreakout("down", "ttm")', 'MABreakout("down", 50, "sma", 0)', 'RegimeBreakout("up", 15, 10, 30, 0)',
                             'TrendlineBreakout("down", "line", 2, 0)', 'PatternBreakout("down", "flag", 0, 0)',      # U6 BK4
                             'RetestEntry("up", "trendline", 20, FALSE)', 'RetestEntry("down", "donchian", 20, FALSE)',   # daily synthetic bars open at the last close: no gaps
                             'VCPBreakoutRef("stop_base", "down", 2, 1, 0, 0, FALSE, FALSE)', 'DonchianBreakoutRef("held_level", "down", 55, 0)',   # TPL-4
                             "StDev(close, 10)@1w", 'RsiDivergence("bullish", 40)', 'SwingLabel("low", 0)@1w',                     # AMW-3
                             "WaveState(1)", "WaveClarity(2)",                                                                    # waves W1
                             'Pattern("bullish_strong_body", "unconfirmed")']
# Answered for the last bar only (not series): causal by construction, kept out of history-reading functions.
SCREENQL_LAST_BAR: Dict[str, List[str]] = {
    "Trend": ["Trend(3)"],
    "StructureEvent": ["StructureEvent(3)"],
    # AMW-3: the next-bar status (PatternBearish("confirmed") on its own data length, SCREENQL_LAST_BAR_LENGTH)
    "PatternBullish": ["PatternBullish()", 'PatternBullish("failed")', 'PatternBullish("unconfirmed")'],
    "PatternBearish": ["PatternBearish()", 'PatternBearish("confirmed")'],
    "NearSupport": ["NearSupport(0.5, 3)"],
    "NearResistance": ["NearResistance(0.5, 3)"],
}

# A last-bar case whose answer is "yes" on none of the default data set's 12 prefixes would fail the non-vacuity test:
# a data length on which it says yes somewhere (the harness then runs the case on that length too).
SCREENQL_LAST_BAR_LENGTH: Dict[str, int] = {'PatternBearish("confirmed")': 540}


def _screenql(text: str, base_tf: str = BASE_TF):
    from app.screener import nodes
    from app.screener.parser import parse
    from app.screener.registry import FUNCTIONS
    from app.screener.runtime import SymbolData, evaluate
    ast = parse(text)
    zones = any(isinstance(node, nodes.Call) and "zones" in getattr(FUNCTIONS.get(node.name), "needs", ())
                for node in nodes.walk(ast))
    if zones:
        return lambda f: evaluate(ast, SymbolData("S", {base_tf: f}, zones=_zone_timeline(f, base_tf)), base_tf=base_tf)
    needs = {need for node in nodes.walk(ast) if isinstance(node, nodes.Call) for need in getattr(FUNCTIONS.get(node.name), "needs", ())}
    if needs & {"ownership", "fundamentals", "delivery"}:
        # N3 S8a / U7 LG3: each data family the expression reads gets its causal timeline built from the bars
        def run(f: pd.DataFrame) -> Any:
            extra: Dict[str, Any] = {}
            if "ownership" in needs:
                extra["ownership"] = _ownership_timeline(f, base_tf)
            if "fundamentals" in needs:
                extra["fundamentals"] = _fundamentals_timeline(f, base_tf)
            if "delivery" in needs:
                extra["delivery"] = _delivery_timeline(f)
            return evaluate(ast, SymbolData("S", {base_tf: f}, **extra), base_tf=base_tf)
        return run
    if text in SCREENQL_PREOPEN:
        return lambda f: evaluate(ast, SymbolData("S", {base_tf: with_preopen(f)}), base_tf=base_tf)
    return lambda f: evaluate(ast, SymbolData("S", {base_tf: f}), base_tf=base_tf)


OWNERSHIP_EVERY = 30             # bars between the synthetic shareholding patterns
EVENT_EVERY = 12                 # bars between the synthetic event announcements


def _ownership_timeline(f: pd.DataFrame, tf: str) -> Any:
    """N3 S8a: a stand-in for the shareholding patterns and the event calendar - a pattern is published at the close of
    every 30th bar for the "quarter" that ended 21 days before, its stakes built ONLY from the bars up to it; every 3rd
    one also corrects the pattern before (a second row for that quarter, known from its own close). An event of a
    rotating kind is announced at the close of every 12th bar for a day 2-11 days ahead (from that bar's close price).
    Like the store, each row is known from its `known_from` on; the case proves no bar sees a row from after its close."""
    from datetime import timedelta

    from app.screener.ownership import EVENT_KINDS, Event, Ownership, Pattern
    from app.screener.runtime import bar_close
    if not len(f):
        return Ownership([], [])
    closes = pd.DatetimeIndex(bar_close(f.index, tf))
    c = f["close"].astype(float).to_numpy()
    v = f["volume"].astype(float).to_numpy()
    patterns: List[Any] = []
    events: List[Any] = []
    kinds = [k for k in EVENT_KINDS if k != "any"]
    for i in range(len(f)):
        at = pd.Timestamp(closes[i]).to_pydatetime()
        day = pd.Timestamp(closes[i]).tz_convert("Asia/Kolkata").date()
        if (i + 1) % OWNERSHIP_EVERY == 0:
            w = slice(max(0, i - OWNERSHIP_EVERY + 1), i + 1)
            promoter = 40.0 + float(c[w].mean()) % 20.0
            stakes: Dict[str, Optional[float]] = {"promoter": promoter, "pledge": float(v[w].std() % 10.0), "fii": 15.0 + float(c[i]) % 10.0,
                      "dii": 10.0 + float(v[i]) % 7.0, "public": max(0.0, 100.0 - promoter - 30.0)}
            q_end = day - timedelta(days=21)
            patterns.append(Pattern(q_end, at, stakes))
            if len(patterns) % 3 == 0 and len(patterns) >= 2:
                prev = patterns[-2]
                patterns.append(Pattern(prev.quarter_end, at, {**prev.stakes, "promoter": (prev.stakes["promoter"] or 0.0) + 0.5}))
        if (i + 1) % EVENT_EVERY == 0:
            events.append(Event(kinds[(i // EVENT_EVERY) % len(kinds)], day + timedelta(days=2 + int(c[i]) % 10), at))
    return Ownership(patterns, events)



FUND_REPORT_EVERY = 40            # bars between the synthetic quarterly reports


def _fundamentals_timeline(f: pd.DataFrame, tf: str) -> List[Any]:
    """U7 LG3: a stand-in for the point-in-time fundamentals store - a "quarter" ends every 40th bar and is reported at
    the close of the 20th bar after it, its figures built ONLY from the bars up to the report (revenue from the volume,
    earnings from the price change, a balance sheet from the closes). Every 3rd report also restates the previous
    quarter (a later version, known from its own report bar, as the store's rule says). Like the store, each version is
    known from its `known_from` on; the case proves the runtime never shows a bar a report from after its close."""
    from datetime import timedelta

    from app.fundamentals.pit import Version
    from app.screener.runtime import bar_close
    if not len(f):
        return []
    closes = pd.DatetimeIndex(bar_close(f.index, tf))
    c, v = f["close"].astype(float).to_numpy(), f["volume"].astype(float).to_numpy()
    start = pd.Timestamp(closes[0]).date()
    out: List[Any] = []
    for q, end_i in enumerate(range(FUND_REPORT_EVERY - 1, len(f), FUND_REPORT_EVERY)):
        rep = end_i + FUND_REPORT_EVERY // 2
        if rep >= len(f):
            break
        w = slice(max(0, end_i - FUND_REPORT_EVERY + 1), rep + 1)
        rev = float(v[w].sum())
        eps = float(c[rep] - c[w.start]) / 10.0 + 1.0
        figs: Dict[str, Optional[float]] = {"revenue": rev, "eps": eps, "ebit": eps * 1000.0, "shares_outstanding": 1000.0, "shareholders_equity": float(c[w].mean()) * 600.0,
                "total_assets": float(c[w].max()) * 1500.0, "current_assets": float(c[w].mean()) * 900.0, "current_liabilities": float(c[w].min()) * 300.0,
                "cash_and_equivalents": 5000.0, "total_debt": 20000.0}
        period_end = start + timedelta(days=91 * q)                               # quarters 91 days apart, whatever the bars' spacing
        out.append(Version("QUARTERLY", f"Q{q}", period_end, 1, figs,
                           pd.Timestamp(closes[rep]).to_pydatetime()))
        if q % 3 == 2 and len(out) >= 2:
            prev = out[-2]
            out.append(Version(prev.period_type, prev.period_label, prev.period_end, prev.version + 1,
                               {**prev.figures, "eps": (prev.figures["eps"] or 0.0) * 1.1, "revenue": (prev.figures["revenue"] or 0.0) * 0.95},
                               pd.Timestamp(closes[rep]).to_pydatetime()))
    return out


def _delivery_timeline(f: pd.DataFrame) -> pd.DataFrame:
    """INV-A item 2: a stand-in for md_delivery_daily - each daily bar's session gets a delivery % and a trade count
    built ONLY from that bar (where the close sits in its range; the volume), as the exchange prints them after that
    session's close. Every 29th session has no figure (a "-" in the file): NaN, never 0."""
    from app.screener.delivery import _session_dates
    days = _session_dates(f.index)
    rng = (f["high"] - f["low"]).astype(float).replace(0.0, float("nan"))
    pct = ((f["close"] - f["low"]).astype(float) / rng * 100.0).fillna(50.0).to_numpy()
    trades = (f["volume"].astype(float) // 10).to_numpy()
    rows = [(None, None) if i % 29 == 28 else (float(pct[i]), float(trades[i])) for i in range(len(days))]
    return pd.DataFrame(rows, index=days, columns=["deliv_pct", "trades"])


ZONE_SNAPSHOT_EVERY = 25          # bars between the synthetic zone snapshots (plus each session's last bar)


def _zone_timeline(f: pd.DataFrame, tf: str) -> Any:
    """Z7a-3: stored zone snapshots stand-in for the zone functions - a snapshot at the close of every 25th bar and of each
    session's last bar, built ONLY from the bars up to that one (a demand band at the recent low, a supply band at the
    recent high, a support line at the close, their touches in the window). Like the stored snapshots, each is known
    from its as_of on; the case then proves the runtime never shows a bar a snapshot from after its close (the zone
    job's own causality is tested in tests/test_zones_store_job.py)."""
    from app.price_action.zones.read import Snapshot, ZoneTimeline
    from app.screener.runtime import bar_close
    if not len(f):
        return ZoneTimeline("NSE:S")
    closes = bar_close(f.index, tf)
    ist = pd.DatetimeIndex(closes).tz_convert("Asia/Kolkata")
    last_of_day = np.asarray((ist.hour * 60 + ist.minute) >= 15 * 60 + 30)   # by the clock, never by looking at the next bar
    # an empty snapshot from before the first bar: the instrument is followed, nothing is known yet (no bars read)
    times: List[int] = [pd.Timestamp(f.index[0]).value]
    snaps: List[Optional[Snapshot]] = [Snapshot(-1, pd.Timestamp(f.index[0]).to_pydatetime(), "platform", None, [])]
    lo_, hi_, c_ = (f[k].astype(float).to_numpy() for k in ("low", "high", "close"))
    for i in range(len(f)):
        if not (last_of_day[i] or (i + 1) % ZONE_SNAPSHOT_EVERY == 0):
            continue
        w = slice(max(0, i - ZONE_SNAPSHOT_EVERY + 1), i + 1)
        low, high, close = float(lo_[w].min()), float(hi_[w].max()), float(c_[i])
        demand = (low, low * 1.0015)
        supply = (high * 0.9985, high)
        touches_d = int((lo_[w] <= demand[1]).sum()) - 1
        touches_s = int((hi_[w] >= supply[0]).sum()) - 1
        rows: List[Dict[str, Any]] = [{"zone_key": f"d{i}", "zone_type": "DEMAND_ZONE", "timeframe": tf, "zone_low": demand[0], "zone_high": demand[1],
                 "state": "tested" if touches_d > 0 else "fresh", "touches": max(0, touches_d), "strength": None, "remembered": False},
                {"zone_key": f"s{i}", "zone_type": "SUPPLY_ZONE", "timeframe": tf, "zone_low": supply[0], "zone_high": supply[1],
                 "state": "flipped" if i % 2 else "fresh", "touches": max(0, touches_s), "strength": None, "remembered": False},
                {"zone_key": f"l{i}", "zone_type": "SUPPORT", "timeframe": tf, "zone_low": close, "zone_high": close,
                 "state": "fresh", "touches": 0, "strength": 3, "remembered": i % 3 == 0}]
        times.append(pd.Timestamp(closes[i]).value)
        snaps.append(Snapshot(i, pd.Timestamp(closes[i]).to_pydatetime(), "platform", close, rows))
    return ZoneTimeline("NSE:S", np.array(times, dtype="int64"), snaps)


def _zone_frame(f: pd.DataFrame) -> pd.DataFrame:
    """The zone detectors' input shape: a `timestamp` column (exchange time) and a plain row index."""
    out = f.reset_index(names="timestamp")
    out["timestamp"] = out["timestamp"].dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    return out


def _swing_frame(f: pd.DataFrame) -> pd.DataFrame:
    frame = pd.DataFrame({k: f[k].astype(float).to_numpy() for k in ("open", "high", "low", "close")})
    frame["timestamp"] = frame["bar_end"] = f.index
    return frame


def _operand_series(op: Any, f: pd.DataFrame) -> pd.Series:
    return op.series(f, BASE_TF)


def _pattern_mask(name: str, f: pd.DataFrame) -> np.ndarray:
    from app.price_action.candlestick_patterns import pattern_masks, pattern_masks_v2
    from app.screener.registry import PATTERN_NAMES_V2
    return (pattern_masks_v2(f) if name in PATTERN_NAMES_V2 else pattern_masks(f))[name]


def _confirmation_mask(name: str, status: str, f: pd.DataFrame) -> np.ndarray:
    """AMW-3: the next-bar status of a pattern (candlestick_patterns.confirmation_masks), known on the bar after it."""
    from app.price_action.candlestick_patterns import PATTERN_DIRECTION, confirmation_masks
    return confirmation_masks(f, _pattern_mask(name, f), PATTERN_DIRECTION[name])[status]


def _v2_detected(f: pd.DataFrame) -> List[Any]:
    """AMW-3: the v2 candle detectors bar by bar (Strong Body, Gap Reversal), as records known on their own bar."""
    from app.price_action import candlestick_patterns as cp
    atr_values = cp._v2_atr(f)
    out: List[Any] = []
    for i in range(len(f)):
        for detector in cp.V2_DETECTORS:
            m = detector(f, i, atr_values)
            if m is not None:
                out.append((i, m.pattern, m.direction, m.confidence))
    return out


def _degree_pivots(degree: int, s: Dict[str, Any], f: pd.DataFrame) -> List[Any]:
    from app.price_action.causal_swings import degree_pivots
    return degree_pivots(_swing_frame(f), degree, s)


def _on_zone_frame(fn: Callable[[pd.DataFrame], List[Dict[str, Any]]], f: pd.DataFrame) -> List[Dict[str, Any]]:
    return fn(_zone_frame(f))


def _register_indicators() -> None:
    from app.indicators import directional, momentum, oscillators, trend, volatility, volume, vwap
    close = lambda f: f["close"]                                                         # noqa: E731
    for name, fn in {
        "sma_10": lambda f: trend.sma(close(f), 10),
        "ema_20": lambda f: trend.ema(close(f), 20),
        "macd_12_26_9": lambda f: trend.macd(close(f)),
        "rsi_14": lambda f: momentum.rsi(close(f), 14),
        "true_range": lambda f: volatility.true_range(f),
        "atr_14": lambda f: volatility.atr(f, 14),
        "supertrend_10_3": lambda f: volatility.supertrend(f, 10, 3.0),
        "bollinger_20_2": lambda f: volatility.bollinger(close(f), 20, 2.0),
        "adx_14": lambda f: directional.adx(f, 14),
        "session_vwap": lambda f: vwap.session_vwap(f),
        # TPL-1: the add-indicator work
        "wma_10": lambda f: trend.wma(close(f), 10),
        "hma_16": lambda f: trend.hma(close(f), 16),
        "parabolic_sar_default": lambda f: trend.parabolic_sar(f),
        "stochastic_14_3_3": lambda f: momentum.stochastic(f, 14, 3, 3),
        "supertrend_dir_10_3": lambda f: volatility.supertrend_dir(f, 10, 3.0),
        # FN2-a
        "cci_20": lambda f: oscillators.cci(f, 20),
        "williams_r_14": lambda f: oscillators.williams_r(f, 14),
        "aroon_25": lambda f: oscillators.aroon(f, 25),
        "obv": lambda f: volume.obv(f),
        "mfi_14": lambda f: volume.mfi(f, 14),
        # FN2-a (part 2)
        "keltner_20_2": lambda f: volatility.keltner(f, 20, 2.0),
        "stoch_rsi_14": lambda f: momentum.stoch_rsi(close(f), 14),
        "tma_10": lambda f: trend.tma(close(f), 10),
        "ichimoku_default": lambda f: trend.ichimoku(f),
    }.items():
        register(f"indicator.{name}", fn, group="indicator")
    for name, fn in {
        "rsi_14": lambda f: momentum.rsi(close(f), 14),
        "supertrend_10_3": lambda f: volatility.supertrend(f, 10, 3.0),
        "adx_14": lambda f: directional.adx(f, 14),
    }.items():
        register(f"indicator.daily.{name}", fn, group="indicator", bars="1d")


def operand_indicators() -> List[str]:
    from app.strategy_engine.declarative import IndicatorName
    return list(typing.get_args(IndicatorName))


def _register_operands() -> None:
    from app.strategy_engine.declarative import Operand
    periods = {"OR_HIGH": 30, "OR_LOW": 30, "SUPERTREND": 10, "BB_UPPER": 20, "BB_MID": 20, "BB_LOWER": 20}
    for name in operand_indicators():
        for tf in (None, "60m"):
            op = Operand(type="indicator", indicator=cast(Any, name), period=periods.get(name, 14),
                         multiplier=2.0 if name.startswith("BB_") else 3.0, timeframe=tf)
            register(f"operand.{name}{'@' + tf if tf else ''}", partial(_operand_series, op), group="operand")


def _register_patterns() -> None:
    from app.price_action import candlestick_patterns as cp
    from app.screener.registry import PATTERN_NAMES, PATTERN_NAMES_V2
    for name in PATTERN_NAMES + PATTERN_NAMES_V2:
        register(f"pattern.{name}", partial(_pattern_mask, name), group="pattern")
    # AMW-3: the confirmation status of a directional pattern, on the bar after it (one pattern per status and per v2 kind)
    for name, status in (("bearish_pin_bar", "confirmed"), ("bullish_pin_bar", "failed"), ("bearish_rejection", "unconfirmed"),
                         ("bullish_strong_body", "confirmed"), ("bearish_strong_body", "unconfirmed")):
        register(f"pattern.confirm.{name}.{status}", partial(_confirmation_mask, name, status), group="pattern")
    register("pattern.detect_v2", _v2_detected, kind=EVENTS, group="pattern", known_at=lambda r: r[0], samples=12, length=200)

    def detected(f: pd.DataFrame) -> List[Any]:
        pos = {ts: i for i, ts in enumerate(f.index)}
        return [(pos[m.timestamp], m.pattern, m.direction, m.confidence) for m in cp.detect_patterns(f)]
    register("pattern.detect_patterns", detected, kind=EVENTS, group="pattern", known_at=lambda r: r[0], samples=12, length=200)


def _register_swings() -> None:
    from app.price_action import pa_settings
    from app.price_action.swings import find_swings
    for mode, degrees in (("atr", (0, 1, 2, 3)), ("fractal", (0, 1))):
        s = pa_settings.settings(swing_mode=mode) if mode != "atr" else pa_settings.settings()
        for d in degrees:
            register(f"swing.{mode}.degree_{d}", partial(_degree_pivots, d, s), kind=EVENTS, group="swing",
                     known_at=lambda p: int(p.confirmed_idx), key=lambda p: (p.kind, p.bar_idx, p.confirmed_idx, p.price), samples=40)
    for window in (3, 5):
        def fractal(f: pd.DataFrame, window: int = window) -> List[Any]:
            pos = {ts: i for i, ts in enumerate(f.index)}
            return [(pos[s.timestamp] + window, pos[s.timestamp], s.kind, s.price) for s in find_swings(f, window)]
        register(f"swing.fractal_window_{window}", fractal, kind=EVENTS, group="swing", known_at=lambda r: r[0], samples=30, length=300)


def _cluster_centres(band: float, mode: str, f: pd.DataFrame) -> np.ndarray:
    from app.price_action.fib_causal import cluster_series
    return cluster_series(f, band, mode)["centre"]


def _register_primitives() -> None:
    """M99 B1-b: the per-bar Fibonacci levels and the nearest cluster from confirmed swings (app/price_action/fib_causal.py)."""
    from app.price_action.fib_causal import fib_series
    for kind, ratio, degree in (("retrace", 0.618, 0), ("extend", 1.0, 0), ("golden", 0.618, 1)):
        register(f"structure.fib_{kind}_{ratio:g}_degree_{degree}", partial(fib_series, kind=kind, ratio=ratio, degree=degree),
                 group="structure", samples=8)
    for band, mode in ((0.3, "pct"), (0.5, "atr")):
        register(f"structure.cluster_centre_{mode}_{band:g}", partial(_cluster_centres, band, mode), group="structure", samples=6)


def _fib_ew_events(f: pd.DataFrame) -> list[Any]:
    from app.price_action.fib_ew import evaluate
    return [(e.bar, e.name, e.side, e.origin, e.why) for e in evaluate(f).events]


def _fib_ew_level(what: str, f: pd.DataFrame) -> np.ndarray:
    from app.price_action.fib_ew import evaluate
    return evaluate(f).level(what)


def _register_fib_ew() -> None:
    """M99 P5: the Fibonacci + Elliott readings and levels (app/price_action/fib_ew.py)."""
    register("structure.fib_ew_events", _fib_ew_events, kind=EVENTS, group="structure", known_at=lambda r: r[0], samples=12, length=400)
    for what in ("invalidation", "cluster_low", "cluster_high", "wave3_trigger"):
        register(f"structure.fib_ew_{what}", partial(_fib_ew_level, what), group="structure", samples=6, length=400)


def _register_structure() -> None:
    from app.price_action.market_structure import analyze_market_structure
    from app.support_resistance.engine import SupportResistanceEngine
    for window in (3, 5):
        def events(f: pd.DataFrame, window: int = window) -> List[Any]:
            pos = {ts: i for i, ts in enumerate(f.index)}
            return [(pos[e.timestamp], e.event, e.direction, e.level) for e in analyze_market_structure(f, window).events]
        register(f"structure.events_window_{window}", events, kind=EVENTS, group="structure", known_at=lambda r: r[0], samples=30, length=300)
    register("structure.trend", lambda f: analyze_market_structure(f, 3).trend.value, kind=LAST_BAR, group="structure", samples=6)
    # M99 B1-c: the per-bar structure facade (swings from their confirm bar, BOS / CHoCH, state, regime), the causal swing
    # engine's per-bar view, and the trend line / channel facade (chosen from the bars before each bar)
    from app.price_action import lines_helper
    from app.price_action import structure_series as ss

    def facade(f: pd.DataFrame, **kw: Any) -> pd.DataFrame:
        return ss.structure_series(f, "5m", ss.settings(**kw)).frame()
    register("structure.series_facade", facade, group="structure", samples=8)
    register("structure.series_facade_range_width", partial(facade, range_width=4.0, swing_k=1.0), group="structure", samples=6)
    register("structure.causal_pivot_series_d0", lambda f: ss.causal_pivot_series(f, 0).__dict__, group="structure", samples=6)
    for direction in lines_helper.DIRECTIONS:
        register(f"structure.lines_helper_{direction}", partial(lambda f, d: lines_helper.line_series(f, d).frame(f.index), d=direction),
                 group="structure", samples=6)
    register("structure.sr_engine_zones", lambda f: [z.model_dump() for z in SupportResistanceEngine().build_zones(f, "5m")],
             kind=LAST_BAR, group="structure", samples=3)


def _register_zones() -> None:
    from app.price_action import reversal as rv
    from app.price_action.zones import compute, detect
    key = lambda z: (z["zone_type"], z["zone_low"], z["zone_high"], z["formed_bar"], z["confirmed_bar"])   # noqa: E731
    for name, fn in {"order_blocks": detect.detect_order_blocks, "demand_supply": detect.detect_demand_supply_zones,
                     "overnight_gaps": detect.find_overnight_gaps}.items():
        register(f"zone.{name}", partial(_on_zone_frame, fn), kind=EVENTS, group="zone", bars="15m",
                 known_at=lambda z: int(z["confirmed_bar"]), key=key, samples=40)

    def markers(f: pd.DataFrame) -> List[Any]:
        head = f.iloc[:60]                                     # levels known from the first 60 bars (in every prefix checked)
        levels = [float(head["high"].max()), float(head["low"].min()), float(head["close"].median())]
        return rv.scan_markers(f, levels)
    register("zone.reversal_markers", markers, kind=EVENTS, group="zone", min_t=70, samples=10, length=240,
             known_at=lambda m: int(m["index"]), key=lambda m: (m["index"], m["level"], m["bullish"], m["score_pct"], m["label"]))
    register("zone.compute_all_zones", lambda f: compute.compute_all_zones({"15m": _zone_frame(f)}, {"15m": _zone_frame(f)}),
             kind=LAST_BAR, group="zone", bars="15m", samples=4)


AREA_GATE_CASE: dict[str, Any] = {"bars": "15m", "length": 1500, "min_t": 1390, "samples": 3}   # the short entry is bar 1399


def _register_screenql() -> None:
    for name, exprs in SCREENQL_SERIES.items():
        for text in exprs:
            if name in SCREENQL_DAILY_ONLY:
                register(f"screenql.daily.{text}", _screenql(text, "1d"), group="screenql", bars="1d")
                continue
            if text.startswith("AreaGate"):
                register(f"screenql.{text}", _screenql(text, "15m"), group="screenql", **AREA_GATE_CASE)
                continue
            heavy = any(k in text for k in ("SwingZone", "ReversalAt", "RealBreak", "Breakout", "BreakType", "VCPReady", "Gap", "Retest",
                                            "RsiDivergence", "SwingLabel", "Wave", "StructureEventSeries", "RegimeTag", "Fib", "Cluster", "SDZone"))
            register(f"screenql.{text}", _screenql(text), group="screenql", samples=4 if heavy else 8)
    for text in SCREENQL_FIELDS:
        register(f"screenql.{text}", _screenql(text), group="screenql")
    for text in SCREENQL_DAILY:
        register(f"screenql.daily.{text}", _screenql(text, "1d"), group="screenql", bars="1d")
    for exprs in SCREENQL_LAST_BAR.values():
        for text in exprs:
            extra = {"length": SCREENQL_LAST_BAR_LENGTH[text]} if text in SCREENQL_LAST_BAR_LENGTH else {}
            register(f"screenql.{text}", _screenql(text), kind=LAST_BAR, group="screenql", samples=3, **extra)


def register_all() -> None:
    """Registers every case once (idempotent: the test session and a CLI may both call it)."""
    if any(name.startswith("indicator.") for name in REGISTRY):
        return
    _register_indicators()
    _register_operands()
    _register_patterns()
    _register_swings()
    _register_structure()
    _register_primitives()
    _register_fib_ew()
    _register_zones()
    _register_screenql()


def indicator_functions() -> List[str]:
    """Public functions defined in the app.indicators modules (not only `__all__`: macd, bollinger and true_range are
    shipped through their modules)."""
    import inspect

    from app.indicators import directional, momentum, oscillators, trend, volatility, volume, vwap
    return sorted(f"{mod.__name__.rsplit('.', 1)[-1]}.{name}" for mod in (trend, momentum, volatility, directional, vwap, oscillators, volume)
                  for name, fn in inspect.getmembers(mod, inspect.isfunction) if fn.__module__ == mod.__name__ and not name.startswith("_"))


def screenql_case_mismatches() -> List[str]:
    """SCREENQL_SERIES / SCREENQL_LAST_BAR expressions that do not call the function they are listed under."""
    from app.screener import nodes
    from app.screener.parser import parse
    out: List[str] = []
    for table, cases in (("SCREENQL_SERIES", SCREENQL_SERIES), ("SCREENQL_LAST_BAR", SCREENQL_LAST_BAR)):
        for name, exprs in cases.items():
            for text in exprs:
                if not any(isinstance(node, nodes.Call) and node.name == name for node in nodes.walk(parse(text))):
                    out.append(f"{table}[{name!r}] has {text!r}, which does not call {name}")
    return out


def coverage_gaps() -> List[str]:
    """Shipped functions with no case and no exemption, each with the exact thing to add (the coverage test wants this
    empty)."""
    from app.screener.registry import FUNCTIONS, LAST_BAR_ONLY, PATTERN_NAMES, PATTERN_NAMES_V2
    register_all()
    gaps: List[str] = []
    covered_sql = set(SCREENQL_SERIES) | set(SCREENQL_LAST_BAR) | set(SCREENQL_EXEMPT)
    for name in FUNCTIONS:
        if name in covered_sql:
            continue
        if name in LAST_BAR_ONLY:
            gaps.append(f"ScreenQL {name} (last bar only): add SCREENQL_LAST_BAR[{name!r}] = [\"{name}(...)\"] in "
                        f"app/quality/causal_cases.py, or SCREENQL_EXEMPT[{name!r}] = \"<why it reads no bars>\"")
        else:
            gaps.append(f"ScreenQL {name}: add SCREENQL_SERIES[{name!r}] = [\"{name}(...)\"] in app/quality/causal_cases.py "
                        f"(an expression that calls {name}; add an @1h variant if it is timeframed)")
    gaps += screenql_case_mismatches()
    gaps += [f"Operand {name}: no case operand.{name} (_register_operands loops over IndicatorName - is it imported?)"
             for name in operand_indicators() if f"operand.{name}" not in REGISTRY]
    gaps += [f"pattern {name}: no case pattern.{name} (_register_patterns loops over registry.PATTERN_NAMES)"
             for name in PATTERN_NAMES + PATTERN_NAMES_V2 if f"pattern.{name}" not in REGISTRY]
    for qual in indicator_functions():
        name = qual.split(".", 1)[1]
        if not any(n.startswith(f"indicator.{name}") for n in REGISTRY):
            gaps.append(f"indicator app.indicators.{qual}: add register(\"indicator.{name}_<params>\", lambda f: ..., "
                        f"group=\"indicator\") in _register_indicators (app/quality/causal_cases.py)")
    return gaps


def last_bar_answers(case_name: str, prefixes: int = 12) -> List[Any]:
    """A last-bar case's answers on `prefixes` growing prefixes of its data set (non-vacuity: they must not all be
    missing, and a filter must say yes somewhere)."""
    from app.quality.lookahead import _DEFAULT_LENGTH, synthetic_bars
    case = REGISTRY[case_name]
    bars = synthetic_bars(case.length or _DEFAULT_LENGTH.get(case.bars, 600), tf=case.bars, seed=7)
    return [case.fn(bars.iloc[:t + 1]) for t in np.linspace(case.min_t + 40, len(bars) - 1, num=prefixes).astype(int)]


def sample_values(case_name: str) -> int:
    """How many non-missing values a series case produced on its data set (a test that never sees a value proves
    nothing: the coverage test asserts each series case is not empty)."""
    from app.quality.lookahead import _DEFAULT_LENGTH, _parts, _values, synthetic_bars
    case = REGISTRY[case_name]
    out = case.fn(synthetic_bars(case.length or _DEFAULT_LENGTH.get(case.bars, 600), tf=case.bars, seed=7))
    total = 0
    for _, part in _parts(out):
        v = _values(part)
        if v.ndim == 0:
            continue
        if v.dtype == bool:
            total += int(v.sum())
        else:
            total += int(sum(1 for x in v if x is not None and not (isinstance(x, (float, np.floating)) and np.isnan(x))))
    return total


__all__ = ["register_all", "coverage_gaps", "sample_values", "last_bar_answers", "indicator_functions", "screenql_case_mismatches", "SCREENQL_EXEMPT", "SCREENQL_SERIES", "SCREENQL_LAST_BAR", "operand_indicators"]
