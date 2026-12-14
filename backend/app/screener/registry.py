"""S1a (ADR-0021 §2): the field and function registry - the only list of what a screen may use.

Each entry is a Factor (a number with a unit), a Filter (true/false) or a Classifier (a category). The validator
types a screen against these signatures; the S1b runtime attaches an implementation to each name (and a fixture test
per entry). Nothing outside this registry can appear in a screen, so user text never reaches code.

Units keep comparisons honest: `close > RSI(14)` (a price against an oscillator) is refused; a bare literal or a
parameter takes the unit of the other side. `same` means the unit of the first argument.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple

NUM, BOOL, CAT, STR = "num", "bool", "cat", "str"
MAX_WINDOW = 500


@dataclass(frozen=True)
class Arg:
    name: str
    type: str                       # num / bool / str / window (a whole number of bars, literal or parameter)
    default: Optional[object] = None
    required: bool = True
    choices: Tuple[object, ...] = ()  # S5-A: the only values allowed (a literal or a parameter); empty = any
    literal_only: bool = False      # Z10-a: a setting read once (a literal or a $parameter), never an expression per bar
    bounds: Optional[Tuple[float, float]] = None   # U6 BK1: inclusive range of a number (checked at validation)
    pattern: Optional[str] = None   # AMW-3: a text argument's required form (a regular expression it must match in full)


@dataclass(frozen=True)
class Spec:
    name: str
    kind: str                       # factor / filter / classifier
    returns: str                    # num / bool / cat
    unit: Optional[str]             # price / volume / contracts / pct / index / ratio / count / same / None
    args: Tuple[Arg, ...] = ()
    kwargs: Tuple[Arg, ...] = ()
    varargs: bool = False           # Greatest(a, b, ...): every positional argument is the first Arg's type
    cost: float = 1.0
    timeframed: bool = True         # accepts [offset] and @timeframe
    cross_sectional: bool = False   # needs the whole universe at once (Rank, PercentileRank)
    doc: str = ""
    same_unit_args: Tuple[int, ...] = field(default=())     # positions whose units must agree (CrossAbove(a, b))
    extra_bars: int = 0             # bars needed beyond the window (CrossAbove compares with the bar before)
    min_bars: int = 0               # S5-A: a floor on the bars needed (swings need history before the first pivot)
    values: Tuple[str, ...] = ()    # S5-A: a classifier's only values (a literal outside them is refused); empty = open
    price_args: Tuple[int, ...] = ()  # S5-A2: positions that must be prices (a level), not an oscillator or a count
    needs: Tuple[str, ...] = ()       # U5 D2: data beyond bars - "reference" (sector, index, F&O lists) or "option_chain"
    degree_min_bars: Tuple[int, ...] = ()  # S5-A4: min_bars by the `degree` argument (swings need more history per degree)
    flag: Optional[str] = None             # U6 BK1: an operator flag that must be on for a screen to use it (API layer)
    also_flags: Tuple[str, ...] = ()       # U6 BK3: further operator flags that must be on too (the family flag stays `flag`)
    timeframes: Tuple[str, ...] = ()       # U6 BK1: the only timeframes it runs on (empty = any)
    window_bars: Tuple[Tuple[str, int], ...] = ()   # U6 BK1: bars per window unit by timeframe (weeks -> 5 daily bars)
    window_sum: bool = False               # U6 BK1: the window arguments add up (ATR warm-up + percentile lookback)
    min_sessions: int = 0                  # U6 BK2: whole sessions of history it needs (intraday; on top of min_bars)
    sessions_arg: Optional[str] = None     # U6 BK2: the argument that sets min_sessions (prior sessions + the current one)
    tf_multiple_args: Tuple[str, ...] = ()  # U6 BK2: minute arguments that must be a whole number of the timeframe's bars
    fetch_degree_bars: Tuple[int, ...] = ()  # U6 BK1: bars to FETCH by degree (fetch sizing only; min_bars decides refusal)
    # AMW-3: further bars needed when an argument takes a value - (argument, value, bars), added to min_bars
    # (Pattern: a v2 candle reads ATR(14); a confirmation status reads the bar after the pattern)
    choice_extra_bars: Tuple[Tuple[str, object, int], ...] = ()
    # TPL-1: argument pairs (a, b) where a must be below b (MACD fast < slow; PSAR start <= max is ("start", "max", True))
    # - checked at validation on the literal / parameter / default values; the third item allows equality
    ordered_args: Tuple[Tuple[str, str, bool], ...] = ()
    # Strategy templates step 5 (C2): (named argument, bars by its swing degree) - a named swing degree needs that history
    # too (RetestEntry's own `degree` is the wave degree; `swing=` is the swing breakout's degree)
    kwarg_degree_bars: Tuple[Tuple[str, Tuple[int, ...]], ...] = ()
    # FN2-a: the window argument counts this many times (StochRSI(n): n bars of RSI warm-up, then n RSI values)
    window_mult: int = 1


def _wave_values(name: str) -> Tuple[str, ...]:
    """The wave counter's labels (app/price_action/waves/counter.py), so the registry and the counter never drift."""
    from app.price_action.waves import counter
    return tuple(getattr(counter, name))


def _wave_choices(name: str) -> Tuple[str, ...]:
    """The wave level module's choices (app/price_action/waves/levels.py): wave names, base waves, lines."""
    from app.price_action.waves import levels
    return tuple(getattr(levels, name))


FIELDS: Dict[str, Spec] = {s.name: s for s in (
    Spec("open", "factor", NUM, "price", doc="bar open"),
    Spec("high", "factor", NUM, "price", doc="bar high"),
    Spec("low", "factor", NUM, "price", doc="bar low"),
    Spec("close", "factor", NUM, "price", doc="bar close"),
    Spec("volume", "factor", NUM, "volume", doc="bar volume"),
    Spec("oi", "factor", NUM, "contracts", doc="open interest (derivatives)"),
)}

# S5-A: names map to app/price_action/candlestick_patterns.py detectors (with a direction where the detector has two)
PATTERN_NAMES: Tuple[str, ...] = (
    "doji", "hammer", "shooting_star", "bullish_engulfing", "bearish_engulfing", "morning_star", "evening_star",
    "bullish_pin_bar", "bearish_pin_bar", "inside_bar", "bullish_outside_bar", "bearish_outside_bar",
    "bullish_rejection", "bearish_rejection",
)
# AMW-3 (flag `screenql_amw_functions`): candle v2 names (candlestick_patterns.pattern_masks_v2) and the next-bar status
PATTERN_NAMES_V2: Tuple[str, ...] = ("bullish_strong_body", "bearish_strong_body", "bullish_gap_reversal", "bearish_gap_reversal")
NEUTRAL_PATTERNS: Tuple[str, ...] = ("doji", "inside_bar")         # no direction, so no confirmation status
CONFIRM_STATES: Tuple[str, ...] = ("any", "confirmed", "failed", "unconfirmed")
PATTERN_V2_EXTRA_BARS = 12                                        # min_bars 3 + 12 = 15: ATR(14) has its first value on bar 14
AMW_FLAG = "screenql_amw_functions"
SWING_DEGREES: Tuple[int, ...] = (0, 1, 2, 3)     # D0 smallest .. D3 largest threshold (app/price_action/pa_settings.py)
# IDEA-14: how many swings of its kind before the latest one PriorSwingHigh / PriorSwingLow read, as words (a structure
# position, not a value: the idea library's scans carry no fixed number)
PRIOR_SWING_BACK: Tuple[str, ...] = ("one", "two", "three")
SWING_MIN_BARS = 100                              # ATR warm-up plus room for a few confirmed pivots
# S5-A4: history by swing degree. ZigZag pivots are path-dependent: with less history the last pivot can differ from the
# one a longer history gives. Measured on session-shaped samples (left-truncated vs full): D0 agrees from 100 bars, D1
# from 250, D2 from 600; D3 is given 1200 and is still documented as fetch-dependent (SC-14).
SWING_DEGREE_MIN_BARS: Tuple[int, ...] = (100, 250, 600, 1200)
REVERSAL_MIN_BARS = 25                            # the median range of 20 bars before a window of up to 4 candles
BREAK_EXTRA_BARS = 21                             # RealBreak: the median range (20 bars) before the earliest candidate, plus one

_DEGREE = Arg("degree", NUM, 0, False, choices=SWING_DEGREES)
_DEGREE1 = Arg("degree", NUM, 1, False, choices=SWING_DEGREES)
_SIDE = Arg("side", STR, choices=("up", "down"))


# M55 T5: every number of the ported level gate as a named setting, by type. No default here (left out: the ported default,
# app/price_action/level_gate/settings.py), so the registry never loads the gate; tests/test_m55_t5_pullback_area.py checks
# these names and types against app/strategy_templates/area_gate.SETTING_KEYS.
GATE_BOOL_ARGS: tuple[str, ...] = ("wait_next_candle", "allow_parent_correction", "break_displacement_confirm")
GATE_TEXT_ARGS: dict[str, tuple[str, ...]] = {"power_a_rule": ("relative", "strict3"), "commit_beyond": ("close", "extreme")}
GATE_NUM_ARGS: tuple[str, ...] = (
    "min_rr", "max_armed_bars", "mr_n", "approach_bars", "approach_wide_mr", "approach_close_frac", "approach_min_wide", "sl_buffer_mr",
    "power_shift_min", "commit_dom_mult", "study_min_bars", "pattern_eq_mr", "power_overlap", "commit_body", "pin_wick_min",
    "star_body_max", "tweezer_tol", "commit_close_frac", "candle_avg_n", "doji_body_max", "power_fallback_bars",
    "median_range_n", "break_buffer_mr", "break_close_loc", "strength_min", "break_no_reclaim_bars", "break_accept_closes")


def _gate_kwargs() -> tuple[Arg, ...]:
    return (tuple(Arg(k, NUM, None, False, literal_only=True) for k in GATE_NUM_ARGS)
            + tuple(Arg(k, BOOL, None, False) for k in GATE_BOOL_ARGS)
            + tuple(Arg(k, STR, None, False, choices=c) for k, c in GATE_TEXT_ARGS.items()))


_GATE_KWARGS = _gate_kwargs()
_GATE_TFS = ("5m", "15m")              # the scan Then runner's confirmation timeframes (app/screener/then/templates.py)
_GATE_SESSIONS = 31                    # the Daily trend reads 30 Daily candles before the day (daily_trend.context.MIN_DAILY_BARS)
_GATE_DOC = ("the ported level gate (scan Then): true on the commitment candle after a pullback into a live market zone"
             " (demand area for up, supply area for down) on the side the Daily trend allows; the visit, the commitment, the"
             " handover study, the approach check, the real break of the far edge and the room to the next area are the gate's"
             " own rules with its settings (named; left out: the ported defaults). Closed bars; areas and trend known before"
             " the day began")
_CONFIRM = Arg("confirm", STR, "any", False, choices=CONFIRM_STATES)
_CONFIRM_BARS = tuple(("confirm", state, 1) for state in CONFIRM_STATES[1:])
_HHMM = r"([01][0-9]|2[0-3]):[0-5][0-9]"
_RSI_PERIOD = Arg("period", "window", 14, False)          # strategy templates E2: the RSI period of a divergence
# wave templates companions: the divergence's kind (left out: regular, so every older call is byte-identical)
RSI_DIVERGENCE_KINDS: Tuple[str, ...] = ("regular", "hidden")
_RSI_KIND = Arg("kind", STR, "regular", False, choices=RSI_DIVERGENCE_KINDS)
RSI_DIVERGENCE_REF_WHATS: Tuple[str, ...] = ("extreme", "confirm_bar")
BREAKOUT_FLAG = "screener_breakouts"
BREAKOUT_BK3_FLAG = "screener_breakouts_bk3"        # U6 BK3: VCP + indicator breakouts, on top of `screener_breakouts`
BREAKOUT_BK4_FLAG = "screener_breakouts_bk4"        # U6 BK4: trendline / pattern / gap / retest, on top of `screener_breakouts`
INTRADAY_FLAG = "intraday_pack"                     # M94: the intraday pack's session functions, on top of `screener_breakouts`


def _bk(name: str, arg: str, type_: str, required: bool = False, choices: Tuple[object, ...] = ()) -> Arg:
    """A breakout argument whose default and range are the breakout parameter's (app/screener/breakouts/params.py)."""
    from app.screener.breakouts.params import BY_NAME
    p = BY_NAME[name]
    bounds = (float(p.low), float(p.high)) if p.low is not None and p.high is not None else None
    # a NUM setting is read once for the whole series (Z10-a literal_only): a literal or a $parameter, never an expression
    return Arg(arg, type_, None if required else p.default, required, choices=choices or p.choices, bounds=bounds,
               literal_only=type_ == NUM)


BREAKOUT_MIN_BARS = 50                            # ATR warm-up plus a leg pivot before the first signal
# U6 BK2: the intraday screens read the same time of day in the previous `tod_sessions` sessions (20) plus the current one
INTRADAY_SCREEN_TFS = ("1m", "3m", "5m", "15m")
INTRADAY_SERIES_TFS = ("1m", "3m", "5m", "15m", "30m", "1h")
TOD_SESSIONS = 20
_V_TOD = _bk("tod_vol_mult", "v", NUM)
_VWAP = _bk("vwap_agree", "vwap", BOOL)
_SKIP = _bk("skip_first_min", "skip", NUM)
_K = _bk("min_break_atr", "k", NUM)
# M94 (docs/design/M94_INTRADAY_PACK.md section 2): the B6 flag / pennant settings as named arguments of PatternBreakout /
# PatternBreakoutRef - each one left out keeps the breakout parameter's default, so every older call is byte-identical.
# Using one needs the `intraday_pack` flag too (app/screener/breakouts/gate.py).
PATTERN_SHAPE_KWARGS: dict[str, str] = {"pole": "pole_min_atr", "pole_bars": "pole_max_bars", "flag_min": "flag_min_bars",
                                        "flag_max": "flag_max_bars", "retrace": "flag_max_retrace"}
_PATTERN_SHAPE = (_bk("pole_min_atr", "pole", NUM), _bk("pole_max_bars", "pole_bars", "window"), _bk("flag_min_bars", "flag_min", "window"),
                  _bk("flag_max_bars", "flag_max", "window"), _bk("flag_max_retrace", "retrace", NUM))
PATTERN_SHAPE_DOC = ("; named arguments (flag / pennant only): pole= the pole's least rise in ATRs, pole_bars= the pole's most bars,"
                     " flag_min= / flag_max= the consolidation's fewest / most bars, retrace= the most of the pole the consolidation"
                     " gives back (left out: the breakout parameters' defaults)")
_INTRADAY = (INTRADAY_FLAG,)
_LEVEL_NAMES = ("PDC", "PDH", "PDL", "PREOPEN_HIGH", "PREOPEN_LOW", "SESSION_HIGH", "SESSION_LOW")   # level_grade.LEVEL_TIERS
_LEVEL_WHATS = ("grade", "touches", "bars_since", "source", "round", "confluence")
_SESSION_NOTE = (" - on the exchange calendar's session (pre-open bars left out); missing on a pre-open bar and outside the"
                 " session")
_PREOPEN_NOTE = (" - the bars of the session's date before its open, known from the session's first bar on; missing (never 0) when"
                 " the data has no pre-open bars, and the result then says pre-open data is not available")
_X = Arg("x", NUM)
_N = Arg("n", "window")
# U6 BK3 history: the trend template reads a year of sessions (tt_year_bars 250) and the slow SMA's rise (200 + 21 bars);
# the MA breakout reads the slope / consolidation window behind the average (10 + 1 bars); the regime breakout the RSI /
# ADX warm-up (ADX settles after about 2 x 14 bars) behind its window.
_BK3 = (BREAKOUT_BK3_FLAG,)
_BK4 = (BREAKOUT_BK4_FLAG,)
# U6 BK4 history: a trendline's first anchor may be tl_max_bars (120) back with its swing window before it; a retest of a
# swing break reads the D1 swings (250 bars, SWING_DEGREE_MIN_BARS); a gap reads the previous session (intraday: whole sessions)
LINE_MIN_BARS = 125
RETEST_MIN_BARS = 250
RETEST_DOC = ("B9: after a range / swing / Donchian / trendline / channel breakout, price left the level and came back within `bars` bars to"
              " hold it - a logical reversal at the level (reversal) or a touch - closing at or beyond it; once per breakout")
RETEST_WAVE_DOC = ("; wave_line (flag screener_waves): after the first close beyond the wave line `line` of the degree-`degree` count"
                   " by k ATR, the retest of that broken line (its value at the retest bar); wave_end: the same after a close beyond"
                   " the end of wave `wave`")
RETEST_WAVE_OF: Tuple[str, ...] = ("wave_line", "wave_end")
# owner decision TPL-Q18: `trendline_projected` is a new choice (the broken trendline read at the retest bar; C4) - the
# `trendline` choice keeps its level frozen at the breakout bar, byte-identical
RETEST_OF_CHOICES: Tuple[str, ...] = ("range", "swing", "donchian", "trendline", "channel", "trendline_projected") + RETEST_WAVE_OF
# Strategy templates R7 (owner order section 0): RetestEntry forwards the base breakout's own settings, so a breakout +
# retest template (family C) runs on the user's settings of the matching breakout template; `channel` follows the B5
# channel breakout and reads the broken edge projected to each bar. Left out, each takes the breakout parameter's default:
# the older calls run exactly as before.
RETEST_FORWARD_DOC = ("; channel: the far edge of a rising (up) / falling (down) channel, read along the line at each bar after the"
                      " breakout; trendline_projected: the trendline breakout's broken line, read along the line at each bar"
                      " after the breakout (trendline: its value at the breakout bar). Named arguments (the base breakout's"
                      " own settings): k= the break distance in ATRs (or the eighth positional argument), n= range bars (range) / channel bars (donchian), v= / mode= the"
                      " range breakout's volume expansion and range mode, touches= the trendline / channel touches, swing= the"
                      " swing breakout's swing degree (swing; the `degree` argument stays the wave degree)")
_RETEST_FORWARD = (_K, _bk("range_n", "n", "window"), _bk("vol_mult", "v", NUM), _bk("range_mode", "mode", STR),
                   _bk("tl_min_touches", "touches", NUM), _bk("swing_degree", "swing", NUM))
RETEST_REF_OF: Tuple[str, ...] = ("range", "swing", "donchian", "trendline", "channel", "trendline_projected")
RETEST_REF_WHATS: Tuple[str, ...] = ("level", "retest_low", "base_high", "base_low", "held_level", "stop_level_atr", "stop_base",
                                     "stop_midpoint")
GAP_TFS = ("1m", "3m", "5m", "15m", "1d")
GAP_CLASSES = ("GAP_AND_GO", "GAP_HOLD", "GAP_FILL")
_TT_ARG = _bk("tt_filter", "template", BOOL)
_DRY_ARG = _bk("vcp_vol_dryup", "dryup", BOOL)
VCP_MIN_BARS = 251
MA_EXTRA_BARS = 11
REGIME_EXTRA_BARS = 30
# Z7a-3: market-zone functions (app/screener/zones.py) - the stored zone snapshots, behind the `market_zones` flag
ZONES_FLAG = "market_zones"
FUNDAMENTALS_FLAG = "screener_fundamentals"   # U7 LG3: point-in-time fundamentals functions (app/screener/fundamentals.py)
_FDOC = (" - point in time: the reported figures known by the bar's close (published, never a later restatement);"
         " NaN when missing or older than a year and a quarter")
RANKINGS_FLAG = "screener_rankings"   # N3 S7a: RankScore (app/screener/ranking.py)
OWNERSHIP_FLAG = "screener_ownership"  # N3 S8a: ownership and event functions (app/screener/ownership.py)
_ODOC = (" - point in time: the rows known by the bar's close (from the day after their cited publication, else from when"
         " they were stored); NaN when none is known")
_HOLDER = Arg("holder", STR, "promoter", False, choices=("promoter", "pledge", "fii", "dii", "public"))
_ZROLE = Arg("role", STR, "any", False, choices=("any", "demand", "supply"))
_ZTOL = Arg("tolerance_pct", NUM, 0.5, False)
_ZFAMILY = Arg("family", STR, "all", False, choices=("all", "zones", "levels"))
_ZDOC = (" - the live zone nearest to the close within tolerance_pct % of it (role by the close: demand below, supply above;"
         " family zones = order blocks / demand-supply bases / gaps, levels = S/R lines), from the stored snapshot as of this"
         " bar's close")

# Wave templates W1 (docs/design/WAVE_TEMPLATES_REVIEW.md, flag `screener_waves`, off by default): the causal wave count
# (app/price_action/waves) - degrees 1-3 only (degree 0 has no lower degree to read a wave's inner structure, WB12); the
# count changes only on a bar that confirmed a new swing of the degree. Close-only in alerts (a forming bar can confirm a
# swing and take it back, WB13). Degrees 2 and 3 are fetch-dependent like the swings they read.
WAVES_FLAG = "screener_waves"
# M99 B1-c (flag `m99_primitives`, off by default): the structure tracker (app/price_action/structure_series.py over
# structure_tracker.py) as per-bar series - BOS / CHoCH on the bar the close made them known, the trend-or-range regime
# at each bar's close. Every number a named setting (left out: the tracker's reference values by timeframe).
M99_FLAG = "m99_primitives"
_STRUCT_KWARGS: tuple[Arg, ...] = (Arg("pivot_n", NUM, None, False, literal_only=True, bounds=(1, 20)),
                                   Arg("swing_k", NUM, None, False, literal_only=True, bounds=(0.0, 20.0)))
_REGIME_KWARGS: tuple[Arg, ...] = _STRUCT_KWARGS + (Arg("range_width", NUM, None, False, literal_only=True, bounds=(0.0, 100.0)),
                                                    Arg("range_swings", NUM, None, False, literal_only=True, bounds=(2, 20)))
_SDOC = (" - the structure tracker fed one closed bar at a time (a swing counts from its confirm bar, pivot_n bars after its"
         " own; swings at least swing_k median ranges apart; named settings, left out: the reference values by timeframe)")
# M99 B1-b (owner order M99, flag `m99_primitives`, off by default): the shared Fibonacci / price-cluster primitives as
# per-bar series from CONFIRMED swings (app/price_action/fib_causal.py). A ratio and a band are always the caller's
# setting (a literal or a $parameter read once); the functions hold none of their own.
FIB_KINDS: tuple[str, ...] = ("retrace", "extend", "golden")
CLUSTER_BAND_MODES: tuple[str, ...] = ("pct", "atr")
_FIB_KIND = Arg("kind", STR, choices=FIB_KINDS)
_FIB_RATIO = Arg("ratio", NUM, None, True, literal_only=True, bounds=(0.0, 10.0))
_FIB_DOC = (" - from the pivots CONFIRMED by the bar (P1 the latest): retrace = P1 - ratio x (P1 - P2); extend = P1 + ratio x"
            " (P2 - P3), the swing before laid from P1; golden = P2 + (P1 - P2) / ratio, the end of the move from P2 when P1"
            " sits at that share of it; missing until enough pivots are confirmed (evidence, not a target)")
# M99 P5 (flag `fib_ew_pack`, off by default): the Fibonacci + Elliott pack (app/price_action/fib_ew.py) - one function
# for its readings, one for its levels; every setting a named argument read once (a literal or a $parameter) within its
# bounds, the reference value when left out ("reference - edit before use"; tests/test_m99_p5_fib_ew.py checks them
# against fib_ew.SETTINGS_TABLE). Closed bars only; every count is an interpretation.
FIB_EW_FLAG = "fib_ew_pack"


def _fib_ew_kwargs() -> tuple[Arg, ...]:
    from app.price_action.fib_ew import SETTINGS_TABLE
    out: list[Arg] = []
    for name, kind, ref, rule, _ in SETTINGS_TABLE:
        if kind == "flag":
            out.append(Arg(name, BOOL, ref, False))
        elif kind == "choice":
            out.append(Arg(name, STR, ref, False, choices=tuple(rule)))
        else:
            out.append(Arg(name, NUM, ref, False, literal_only=True, bounds=(float(rule[0]), float(rule[1]))))
    return tuple(out)


def _fib_ew_values(name: str) -> tuple[str, ...]:
    from app.price_action import fib_ew
    return tuple(getattr(fib_ew, name))


WAVE_DEGREE_CHOICES: Tuple[int, ...] = (1, 2, 3)
_WDEGREE = Arg("degree", NUM, 1, False, choices=WAVE_DEGREE_CHOICES)
_WDOC = (" - from CONFIRMED swings of that degree (the last wave still running); the count is recomputed only when a new"
         " swing is confirmed and never rewrites an earlier bar; missing before the first count")
# Wave templates W2-W4 (same flag): the main count's levels, ratios and anchored lines as per-bar series - NaN where they do
# not apply (the engine treats them as sparse, WB4). A ratio is always the caller's setting (a literal or a $parameter read
# once, never an expression per bar); the functions hold no ratio of their own.
_WDEGREE_REQ = Arg("degree", NUM, None, True, choices=WAVE_DEGREE_CHOICES)
_WRATIO = Arg("ratio", NUM, None, True, literal_only=True, bounds=(0.0, 10.0))
_WLDOC = (" - read from the main count known at the bar (the alternate is evidence only) and the bars up to it; NaN where it"
          " does not apply")


# M97 PR-1 (docs/design/M97_SUPPLY_DEMAND.md, flag `sd_pack`, off by default): the generic Supply & Demand zones
# (app/price_action/sd_zones.py - a separate detector; Z7a, A1 and the AreaGate are unchanged). Every detector number is a
# named setting read once (a literal or a $parameter) within its bounds; left out, the reference value (M97-Q2,
# "reference - edit before use"; tests/test_m97_sd_zones.py checks these against sd_zones.SETTINGS_TABLE). Close-only in
# alerts: a zone forms, is visited or is violated at a bar's close.
SD_FLAG = "sd_pack"
SD_SIDES: tuple[str, ...] = ("demand", "supply")
SD_STATES: tuple[str, ...] = ("fresh", "tested", "any")
SD_FORMATIONS: tuple[str, ...] = ("DBR", "RBR", "RBD", "DBD", "SWING", "ENGULF", "SWAP", "demand", "supply", "any")
SD_MIN_BARS = 100                       # the average range (up to 200 candles by avg_n) plus room for a few zones
SD_KWARGS: tuple[Arg, ...] = (
    Arg("avg_n", "window", 20, False, bounds=(5, 200)),
    Arg("leg_mult", NUM, 1.0, False, literal_only=True, bounds=(1.0, 5.0)),
    Arg("base_mult", NUM, 0.7, False, literal_only=True, bounds=(0.1, 1.0)),
    Arg("out_mult", NUM, 1.5, False, literal_only=True, bounds=(1.0, 5.0)),
    Arg("leg_body_pct", NUM, 50.0, False, literal_only=True, bounds=(50.0, 100.0)),
    Arg("base_body_pct", NUM, 50.0, False, literal_only=True, bounds=(5.0, 90.0)),
    Arg("base_max", "window", 5, False, bounds=(1, 10)),
    Arg("out_ref", STR, "average", False, choices=("average", "atr")),
    Arg("edge", STR, "wick", False, choices=("wick", "body")),
    Arg("skip_flat_bars", BOOL, True, False),
    # M99 P1: the zone kinds (base / swing extreme / both), the swing's confirmation, the two-candle engulfing zone and
    # the swap level (sd_zones.SETTINGS_TABLE)
    Arg("kind", STR, "base", False, choices=("base", "swing", "both")),
    Arg("swing_left", "window", 10, False, bounds=(1, 100)),
    Arg("confirm_within", "window", 10, False, bounds=(1, 100)),
    Arg("engulf", BOOL, True, False),
    Arg("swap", BOOL, False, False),
    Arg("swap_mult", NUM, 1.5, False, literal_only=True, bounds=(0.0, 5.0)),
)
# M99 P1 (app/price_action/sd_odds.py ODDS_TABLE): the entry types' confirmation, the compression test and the score's
# parts, each a named setting with its reference value; `htf` the higher timeframe ("none": no higher-timeframe part)
SD_HTF_CHOICES: tuple[str, ...] = ("none", "3m", "5m", "10m", "15m", "30m", "1h", "2h", "1d", "1w", "1M")
SD_ENTRY_TYPES: tuple[str, ...] = ("touch", "confirm", "break_retest")
SD_ODDS_KWARGS: tuple[Arg, ...] = (
    Arg("confirm_bars", "window", 3, False, bounds=(1, 20)),
    Arg("confirm_body_pct", NUM, 50.0, False, literal_only=True, bounds=(0.0, 100.0)),
    Arg("comp_bars", "window", 5, False, bounds=(2, 50)),
    Arg("comp_steps", "window", 3, False, bounds=(1, 50)),
    Arg("comp_mult", NUM, 1.0, False, literal_only=True, bounds=(0.1, 5.0)),
    Arg("strong_out_mult", NUM, 3.0, False, literal_only=True, bounds=(1.0, 10.0)),
    Arg("w_fresh", NUM, 1.0, False, literal_only=True, bounds=(0.0, 10.0)),
    Arg("w_leg_out", NUM, 1.0, False, literal_only=True, bounds=(0.0, 10.0)),
    Arg("w_base_time", NUM, 1.0, False, literal_only=True, bounds=(0.0, 10.0)),
    Arg("w_htf", NUM, 1.0, False, literal_only=True, bounds=(0.0, 10.0)),
    Arg("w_compression", NUM, 1.0, False, literal_only=True, bounds=(0.0, 10.0)),
    Arg("htf", STR, "none", False, choices=SD_HTF_CHOICES),
)
SD_ALL_KWARGS: tuple[Arg, ...] = SD_KWARGS + SD_ODDS_KWARGS
_SD_SIDE = Arg("side", STR, choices=SD_SIDES)
_SD_ORDER: tuple[tuple[str, str, bool], ...] = (("base_mult", "leg_mult", False), ("base_mult", "out_mult", False))
_SD_DOC = (" - zones from a base of 1..base_max small candles between a leg-in candle and an explosive leg-out candle,"
           " known from the leg-out candle's close; settings (reference values, edit before use): avg_n, leg_mult, base_mult,"
           " out_mult, leg_body_pct, base_body_pct, base_max, out_ref (average / atr), edge (wick / body), skip_flat_bars (TRUE:"
           " a flat candle, high = low, is never a base candle); kind (base / swing / both: the swing-extreme zone, known on the"
           " first later candle that does not touch it within confirm_within candles, beyond the swing_left candles before it;"
           " engulf TRUE: a two-candle zone when the extreme candle engulfs the one before), swap (TRUE: a zone violated by a"
           " candle of at least swap_mult average ranges leaves its box as a zone of the other side)")
_SD_ODDS_DOC = (" - odds settings (reference values, edit before use): confirm_bars, confirm_body_pct (the confirmation"
                " candle), comp_bars, comp_steps, comp_mult (compression), strong_out_mult and the weights w_fresh, w_leg_out,"
                " w_base_time, w_htf, w_compression of the score's parts, htf (a higher timeframe, closed bars only; none)")

# TPL-1: the add-indicator work's arguments. Windows are whole bars (1..MAX_WINDOW by the validator); the acceleration
# factors of the parabolic SAR are read once for the whole series (literal_only) within their bounds.
SUPERTREND_K_BOUNDS = (0.1, 20.0)
_MACD_ARGS = (Arg("fast", "window", 12, False), Arg("slow", "window", 26, False), Arg("signal", "window", 9, False))
_STOCH_ARGS = (Arg("n", "window", 14, False), Arg("smooth", "window", 3, False), Arg("d", "window", 3, False))
_PSAR_ARGS = (Arg("start", NUM, 0.02, False, literal_only=True, bounds=(0.001, 1.0)),
              Arg("step", NUM, 0.02, False, literal_only=True, bounds=(0.001, 1.0)),
              Arg("max", NUM, 0.2, False, literal_only=True, bounds=(0.001, 1.0)))

# Strategy templates step 2: the kinds MA(x, n, type) computes, and the R2 level companions' outputs (owner order R2:
# BreakoutLevel / BreakoutFailLevel / BreakoutBaseHigh / BreakoutBaseLow / BreakoutStopRef as `what` values of one function
# per breakout family, so every argument keeps its breakout parameter's own bounds and choices).
MA_KINDS: Tuple[str, ...] = ("EMA", "SMA", "WMA", "HMA")
BREAKOUT_REF_WHATS: Tuple[str, ...] = ("level", "fail_level", "base_high", "base_low", "held_level", "stop_level_atr", "stop_base",
                                       "stop_midpoint")
_WHAT = Arg("what", STR, choices=BREAKOUT_REF_WHATS)
_STOP_MULT = _bk("stop_atr_mult", "stop_mult", NUM)
_REF_DOC = (" - the same breakout as {fn} with the same arguments (one per leg, closed bars): what = level / fail_level / base_high"
            " / base_low on its signal bars (missing elsewhere), held_level (the latest signal's level, held until the next"
            " one), stop_level_atr / stop_base / stop_midpoint (the breakout stop reference on its signal bars: the level less"
            " stop_mult ATRs of the bar before, the base's far side, or the base's middle)")

# M99 B1-a (flag `m99_primitives`, off by default): the per-bar classifier (app/price_action/bar_class.py) - relative
# range, spread class, close position, bar direction and volume class on closed bars. Every number is a setting read once
# (a literal or a $parameter) within the classifier's own bounds; left out, the reference value ("reference - edit before
# use"; tests/test_m99_b1a_bar_class.py checks these against bar_class.SETTINGS_TABLE). Close-only in alerts.
M99_FLAG = "m99_primitives"


def _bc(setting: str, arg: str) -> Arg:
    """A classifier setting as a named argument: its reference value and bounds are bar_class.SETTINGS_TABLE's."""
    from app.price_action.bar_class import SETTINGS_TABLE
    _, kind, ref, bounds = next(row for row in SETTINGS_TABLE if row[0] == setting)
    if kind == "bars":
        return Arg(arg, "window", ref, False)
    return Arg(arg, NUM, ref, False, literal_only=True, bounds=bounds)


def _bc_values(name: str) -> tuple[str, ...]:
    from app.price_action import bar_class
    return tuple(getattr(bar_class, name))


_BC_N = _bc("avg_n", "n")
BAR_CLASS_KWARGS: dict[str, tuple[tuple[str, str], ...]] = {      # function -> (named argument, classifier setting)
    "SpreadClass": (("narrow", "narrow"), ("wide", "wide"), ("ultra", "ultra_wide")),
    "VolumeClass": (("low", "vol_low"), ("high", "vol_high"), ("ultra", "vol_ultra")),
    "ClosePosition": (("part", "close_part"),),
}
_BC_ORDER: tuple[tuple[str, str, bool], ...] = (("narrow", "wide", False), ("wide", "ultra", False))
_BC_VORDER: tuple[tuple[str, str, bool], ...] = (("low", "high", False), ("high", "ultra", False))
_BC_DOC = " (closed bars; settings are reference values - edit before use)"


def _bc_kwargs(fn: str) -> tuple[Arg, ...]:
    return tuple(_bc(setting, arg) for arg, setting in BAR_CLASS_KWARGS[fn])


# M99 P3 (flag `vsa_pack`, off by default): the volume spread detectors (app/price_action/vsa.py) - one function, the
# detector by name, its side, and every setting as a named argument read once (a literal or a $parameter) within its
# bounds; left out, the reference value ("reference - edit before use"; tests/test_m99_p3_vsa.py checks them against
# vsa.SETTINGS_TABLE). Closed bars only; close-only in alerts; no volume data -> no value ("not checked").
VSA_FLAG = "vsa_pack"
VSA_KWARGS: dict[str, str] = {"n": "avg_n", "narrow": "narrow", "wide": "wide", "ultra": "ultra_wide", "vol_low": "vol_low",
                              "vol_high": "vol_high", "vol_ultra": "vol_ultra", "part": "close_part", "prev": "prev_bars",
                              "new_bars": "new_bars", "trend_bars": "trend_bars", "bg_bars": "bg_bars", "area_bars": "area_bars",
                              "area_tol": "area_tol", "shake_bars": "shake_bars", "background": "background", "confirm": "confirm"}


def _vsa_arg(arg: str, setting: str) -> Arg:
    """A volume spread setting as a named argument: its reference value and bounds are vsa.SETTINGS_TABLE's."""
    from app.price_action.vsa import SETTINGS_TABLE
    _, kind, ref, bounds = next(row for row in SETTINGS_TABLE if row[0] == setting)
    if kind == "bars":
        return Arg(arg, "window", ref, False, bounds=bounds)
    if kind == "flag":
        return Arg(arg, BOOL, ref, False)
    return Arg(arg, NUM, ref, False, literal_only=True, bounds=bounds)


def _vsa_values(name: str) -> Tuple[str, ...]:
    from app.price_action import vsa
    return tuple(getattr(vsa, name))


# History a VSA(...) call needs: three times its largest window setting (the structure reads two windows, the
# background one more) plus VSA_EXTRA_BARS (the largest shake-out window and the two-bar readings) - never less than
# vsa.VsaSettings.warmup() for any settings within their bounds (tests/test_m99_p3_vsa.py checks it).
VSA_WINDOW_MULT = 3
VSA_EXTRA_BARS = 52


def _vsa_min_bars() -> int:
    from app.price_action.vsa import OWN_SETTINGS, VsaSettings
    windows = [VsaSettings().avg_n] + [ref for name, kind, ref, _ in OWN_SETTINGS if kind == "bars" and name != "prev_bars"]
    return VSA_WINDOW_MULT * max(windows)


_VSA_ORDER: tuple[tuple[str, str, bool], ...] = (("narrow", "wide", False), ("wide", "ultra", False), ("vol_low", "vol_high", False),
                                                  ("vol_high", "vol_ultra", False))


# M99 P4 (flag `wyckoff_pack`, off by default): the Wyckoff range reader (app/price_action/wyckoff.py) - one function for
# the events and phases, one for the range's own levels; every setting a named argument read once (a literal or a
# $parameter) within its bounds, the reference value when left out ("reference - edit before use"; tests/
# test_m99_p4_wyckoff.py checks them against wyckoff.SETTINGS_TABLE). Closed bars only; no volume data -> no value
# (only the bias, read from the structure, needs no volume).
WYCKOFF_FLAG = "wyckoff_pack"
WYCKOFF_KWARGS: dict[str, str] = {**{k: v for k, v in VSA_KWARGS.items() if v in ("avg_n", "narrow", "wide", "ultra_wide", "vol_low",
                                                                                 "vol_high", "vol_ultra", "close_part", "prev_bars",
                                                                                 "new_bars", "trend_bars", "bg_bars", "area_bars",
                                                                                 "area_tol", "background")},
                                  "pivot": "pivot_n", "swing_k": "swing_k", "a_bars": "a_bars", "st_below": "st_below",
                                  "b_vs_a": "b_vs_a", "k_back": "k_back", "deep": "deep", "test_bars": "test_bars",
                                  "test_zone": "test_zone", "mid_share": "mid_share", "bu_bars": "bu_bars", "bu_zone": "bu_zone",
                                  "sig_vol": "sig_vol"}
# History a Wyckoff(...) call needs before its first answer: the volume spread warm-up (the climax reads it), and a named
# window plus VSA_EXTRA_BARS when one is given - never less than WyckoffSettings.warmup() (tested). The reader is causal
# and needs no further warm-up: a range is read from the bars there are (more history shows more ranges).
WYCKOFF_WINDOW_MULT = 1


def _wyckoff_arg(arg: str, setting: str) -> Arg:
    """A Wyckoff setting as a named argument: its reference value and bounds are wyckoff.SETTINGS_TABLE's."""
    from app.price_action.wyckoff import SETTINGS_TABLE
    _, kind, ref, bounds = next(row for row in SETTINGS_TABLE if row[0] == setting)
    if kind == "bars":
        return Arg(arg, "window", ref, False, bounds=bounds)
    if kind == "flag":
        return Arg(arg, BOOL, ref, False)
    return Arg(arg, NUM, ref, False, literal_only=True, bounds=bounds)


def _wyckoff_values(name: str) -> tuple[str, ...]:
    from app.price_action import wyckoff
    return tuple(getattr(wyckoff, name))


def _wyckoff_min_bars() -> int:
    from app.price_action.wyckoff import WyckoffSettings
    return WyckoffSettings().warmup()


# M99 P6 (flag `pa_pack`, off by default): the price-action pattern pack (app/price_action/pa_pack.py) - one function for
# its readings, one for its levels; every setting a named argument read once (a literal or a $parameter) within its
# bounds, the reference value when left out ("reference - edit before use"; tests/test_m99_p6_pa.py checks them against
# pa_pack.SETTINGS_TABLE). Closed bars only; the swings are the screener's own (SwingHigh / SwingLow) at the degree set.
PA_FLAG = "pa_pack"


def _pa_kwargs() -> tuple[Arg, ...]:
    from app.price_action.pa_pack import SETTINGS_TABLE
    out: list[Arg] = []
    for name, kind, ref, rule, _ in SETTINGS_TABLE:
        if kind == "flag":
            out.append(Arg(name, BOOL, ref, False))
        elif kind == "choice":
            out.append(Arg(name, STR, ref, False, choices=tuple(rule)))
        else:
            out.append(Arg(name, NUM, ref, False, literal_only=True, bounds=(float(rule[0]), float(rule[1]))))
    return tuple(out)


def _pa_values(name: str) -> tuple[str, ...]:
    from app.price_action import pa_pack
    return tuple(getattr(pa_pack, name))


_PA_DOC = (" Every reading is on the bar it becomes known (closed bars; the swings count from the bar that confirmed them);"
           " settings are reference values - edit before use")


FUNCTIONS: Dict[str, Spec] = {s.name: s for s in (
    Spec("SMA", "factor", NUM, "same", (_X, _N), doc="simple moving average of x over n bars"),
    Spec("EMA", "factor", NUM, "same", (_X, _N), doc="exponential moving average"),
    Spec("RSI", "factor", NUM, "index", (Arg("n", "window", 14, False),), doc="RSI of close (0-100)"),
    Spec("ADX", "factor", NUM, "index", (Arg("n", "window", 14, False),), doc="ADX (0-100)"),
    Spec("ATR", "factor", NUM, "price", (Arg("n", "window", 14, False),), doc="average true range"),
    Spec("VWAP", "factor", NUM, "price", (), cost=1.5, doc="session VWAP"),
    Spec("Max", "factor", NUM, "same", (_X, _N), doc="highest x over n bars"),
    Spec("Min", "factor", NUM, "same", (_X, _N), doc="lowest x over n bars"),
    Spec("Greatest", "factor", NUM, "same", (_X,), varargs=True, timeframed=False, doc="largest of the arguments"),
    Spec("Least", "factor", NUM, "same", (_X,), varargs=True, timeframed=False, doc="smallest of the arguments"),
    # FN2-c (Chartink-class math): per bar, on the value of x; a missing x stays missing
    Spec("Abs", "factor", NUM, "same", (_X,), doc="absolute value of x"),
    Spec("Round", "factor", NUM, "same", (_X, Arg("digits", NUM, 0, False, literal_only=True, bounds=(0, 6))),
         doc="x rounded to `digits` decimals (default 0)"),
    Spec("Floor", "factor", NUM, "same", (_X,), doc="the largest whole number not above x"),
    Spec("Ceil", "factor", NUM, "same", (_X,), doc="the smallest whole number not below x"),
    Spec("Sqrt", "factor", NUM, "ratio", (_X,), doc="square root of x (missing where x is negative)"),
    Spec("Count", "factor", NUM, "count", (_N, Arg("cond", BOOL)), doc="bars in the last n where cond held"),
    Spec("CountStreak", "factor", NUM, "count", (Arg("cond", BOOL),), cost=2.0, doc="consecutive bars, up to now, where cond held"),
    Spec("CrossAbove", "filter", BOOL, None, (Arg("a", NUM), Arg("b", NUM)), same_unit_args=(0, 1), extra_bars=1, doc="a crossed above b on this bar"),
    Spec("CrossBelow", "filter", BOOL, None, (Arg("a", NUM), Arg("b", NUM)), same_unit_args=(0, 1), extra_bars=1, doc="a crossed below b on this bar"),
    Spec("PctChange", "factor", NUM, "pct", (_X, _N), doc="% change of x over n bars"),
    Spec("PctBelowHigh", "factor", NUM, "pct", (_N,), doc="% the close is below the highest high of the last n bars (0 at a new high; INV-A)"),
    Spec("ZScore", "factor", NUM, "ratio", (_X, _N), doc="(x - mean) / stdev over n bars"),
    Spec("Lag", "factor", NUM, "same", (_X, _N), doc="x, n bars ago"),
    Spec("Rank", "factor", NUM, "count", (_X,), cost=3.0, cross_sectional=True, timeframed=False, doc="rank of x across the universe (1 = highest)"),
    Spec("PercentileRank", "factor", NUM, "pct", (_X,), (Arg("by", CAT, None, False),), cost=3.0, cross_sectional=True, timeframed=False,
         doc="percentile of x across the universe, optionally within each group of a classifier"),
    # N3 S7a (spec §2.5): a saved or platform ranking system's 0-100 rank of each symbol across the universe (100 = best)
    Spec("RankScore", "factor", NUM, "pct", (Arg("system", STR),), cost=3.0, cross_sectional=True, timeframed=False, timeframes=("1d",),
         needs=("rankings",), flag=RANKINGS_FLAG,
         doc="0-100 rank of the symbol by a ranking system (a saved one by name, or \"platform:Momentum\" etc.), across the universe"),
    # S1c: the Strategy Builder / scanner indicators (same implementation as app/strategy_engine/declarative.py)
    Spec("PlusDI", "factor", NUM, "index", (Arg("n", "window", 14, False),), doc="+DI"),
    Spec("MinusDI", "factor", NUM, "index", (Arg("n", "window", 14, False),), doc="-DI"),
    Spec("Supertrend", "factor", NUM, "price", (Arg("n", "window", 10, False), Arg("k", NUM, 3.0, False, literal_only=True)), doc="Supertrend line"),
    Spec("BBUpper", "factor", NUM, "price", (Arg("n", "window", 20, False), Arg("k", NUM, 2.0, False, literal_only=True)), doc="upper Bollinger band"),
    Spec("BBMid", "factor", NUM, "price", (Arg("n", "window", 20, False), Arg("k", NUM, 2.0, False, literal_only=True)), doc="middle Bollinger band"),
    Spec("BBLower", "factor", NUM, "price", (Arg("n", "window", 20, False), Arg("k", NUM, 2.0, False, literal_only=True)), doc="lower Bollinger band"),
    # TPL-1 (strategy templates, the add-indicator work): true per-bar series on closed bars, causal (app/indicators),
    # each with a fixture, a reference-implementation parity test and a truncation test (tests/test_tpl1_indicators.py)
    Spec("SupertrendDir", "factor", NUM, "sign", (Arg("n", "window", 10, False),
                                                 Arg("k", NUM, 3.0, False, literal_only=True, bounds=SUPERTREND_K_BOUNDS)),
         extra_bars=1, doc="the Supertrend's direction: +1 while the line is below price, -1 while above (missing in the warm-up);"
                           " a change of sign is a flip"),
    Spec("MACD", "factor", NUM, "price_diff", _MACD_ARGS, ordered_args=(("fast", "slow", False),),
         doc="MACD line of close: EMA(fast) - EMA(slow) (fast below slow)"),
    Spec("MACDSignal", "factor", NUM, "price_diff", _MACD_ARGS, window_sum=True, ordered_args=(("fast", "slow", False),),
         doc="MACD signal line: the EMA(signal) of the MACD line"),
    Spec("MACDHist", "factor", NUM, "price_diff", _MACD_ARGS, window_sum=True, ordered_args=(("fast", "slow", False),),
         doc="MACD histogram: the MACD line minus its signal line"),
    Spec("WMA", "factor", NUM, "same", (_X, _N), doc="linearly weighted moving average of x over n bars (the newest weighs n)"),
    Spec("HMA", "factor", NUM, "same", (_X, Arg("n", "window", bounds=(2, MAX_WINDOW))),
         doc="Hull moving average: WMA(2 x WMA(x, n / 2) - WMA(x, n), sqrt(n)), n at least 2"),
    # Strategy templates step 2 (D2): one moving average whose kind is a setting, so a template's "MA type" choice reaches
    # the expression (EMA / SMA / WMA / HMA - the same series as those functions; HMA needs n of at least 2)
    Spec("MA", "factor", NUM, "same", (_X, _N, Arg("type", STR, "EMA", False, choices=MA_KINDS)),
         doc="moving average of x over n bars of the chosen type: EMA, SMA, WMA or HMA (the same values as those functions)"),
    Spec("StochK", "factor", NUM, "index", _STOCH_ARGS[:2], window_sum=True,
         doc="stochastic %K (0-100): the smooth-bar average of 100 x (close - lowest low) / (highest high - lowest low) over n"
             " bars (smooth 1 = the fast stochastic; missing when the n bars have no range)"),
    Spec("StochD", "factor", NUM, "index", _STOCH_ARGS, window_sum=True,
         doc="stochastic %D (0-100): the d-bar average of %K"),
    Spec("PSAR", "factor", NUM, "price", _PSAR_ARGS, min_bars=2, ordered_args=(("start", "max", True), ("step", "max", True)),
         doc="Wilder's parabolic SAR (the steps of TradingView's ta.sar): the trailing level below price in an up move, above in a"
             " down move; start / step / max are the acceleration factor's"),
    Spec("PSARDir", "factor", NUM, "sign", _PSAR_ARGS, min_bars=2, ordered_args=(("start", "max", True), ("step", "max", True)),
         doc="the parabolic SAR's direction: +1 while the SAR is below price, -1 while above; a change of sign is a flip"),
    # FN2-a (Chartink-class indicators, app/indicators/oscillators.py and volume.py): true per-bar series on closed bars
    Spec("CCI", "factor", NUM, "index", (Arg("n", "window", 20, False),),
         doc="commodity channel index of the typical price (high + low + close) / 3: (TP - its n-bar average) / (0.015 x"
             " the mean deviation); unbounded, missing when the n bars have no deviation"),
    Spec("MFI", "factor", NUM, "index", (Arg("n", "window", 14, False),), extra_bars=1,
         doc="money flow index (0-100): the RSI of the typical price weighted by volume over n bars (only rising flow ="
             " 100, no rise and no fall = 50)"),
    Spec("WilliamsR", "factor", NUM, "index", (Arg("n", "window", 14, False),),
         doc="Williams %R (-100 to 0): -100 x (highest high - close) / (highest high - lowest low) over n bars (missing"
             " when the n bars have no range)"),
    Spec("OBV", "factor", NUM, "volume", (),
         doc="on-balance volume: the running total of volume, added on a higher close and subtracted on a lower one; its"
             " level depends on where the bars start, so compare it with itself (its average, its value bars ago)"),
    Spec("AroonUp", "factor", NUM, "index", (Arg("n", "window", 25, False),), extra_bars=1,
         doc="Aroon up (0-100): 100 x (n - bars since the highest high of the last n + 1 bars) / n"),
    Spec("AroonDown", "factor", NUM, "index", (Arg("n", "window", 25, False),), extra_bars=1,
         doc="Aroon down (0-100): 100 x (n - bars since the lowest low of the last n + 1 bars) / n"),
    Spec("DayOpen", "factor", NUM, "price", (), doc="the session's opening price"),
    Spec("PDH", "factor", NUM, "price", (), cost=1.5, doc="previous session high"),
    Spec("PDL", "factor", NUM, "price", (), cost=1.5, doc="previous session low"),
    Spec("PDC", "factor", NUM, "price", (), cost=1.5, doc="previous session close"),
    Spec("ORHigh", "factor", NUM, "price", (Arg("minutes", "window"),), doc="opening-range high, visible once the range is complete"),
    Spec("ORLow", "factor", NUM, "price", (Arg("minutes", "window"),), doc="opening-range low, visible once the range is complete"),
    # SCR-FIX round 2 (Crabel opening-range card): the first bar of the session where cond holds - the session as ORHigh /
    # DayOpen / PDH read it (the bar's exchange trading date); each bar reads only the session's bars up to itself
    Spec("FirstInSession", "filter", BOOL, None, (Arg("cond", BOOL),), cost=1.5, timeframes=INTRADAY_SERIES_TFS,
         doc="cond holds on this bar and on no earlier bar of the same session (the trading date); starts again at each session"),
    # S1c: the scanner's structure and option filters - evaluated on the last closed bar only
    Spec("Trend", "classifier", CAT, None, (Arg("swing", "window", 3, False),), cost=3.0, timeframed=False,
         values=("UPTREND", "DOWNTREND", "RANGE"),
         doc="market-structure trend: UPTREND / DOWNTREND / RANGE"),
    Spec("StructureEvent", "classifier", CAT, None, (Arg("swing", "window", 3, False),), cost=3.0, timeframed=False,
         values=("BOS_BULLISH", "BOS_BEARISH", "CHOCH_BULLISH", "CHOCH_BEARISH", ""),
         doc="latest structure event: BOS_BULLISH / BOS_BEARISH / CHOCH_BULLISH / CHOCH_BEARISH (empty when none)"),
    Spec("PatternBullish", "filter", BOOL, None, (_CONFIRM,), cost=2.0, timeframed=False,
         doc="a bullish candlestick pattern on the last bar (confirm: any; or the status the last bar gave a bullish pattern on the"
             " bar before - confirmed / failed / unconfirmed)"),
    Spec("PatternBearish", "filter", BOOL, None, (_CONFIRM,), cost=2.0, timeframed=False,
         doc="a bearish candlestick pattern on the last bar (confirm: any; or the status the last bar gave a bearish pattern on the"
             " bar before - confirmed / failed / unconfirmed)"),
    Spec("NearSupport", "filter", BOOL, None, (Arg("tolerance_pct", NUM, literal_only=True), Arg("swing", "window", 3, False)), cost=4.0, timeframed=False,
         doc="the close is within tolerance_pct of a support zone edge"),
    Spec("NearResistance", "filter", BOOL, None, (Arg("tolerance_pct", NUM, literal_only=True), Arg("swing", "window", 3, False)), cost=4.0, timeframed=False,
         doc="the close is within tolerance_pct of a resistance zone edge"),
    # S5-A: price action as series (bar by bar, causal), so they work with offsets, @timeframe, Count and alerts
    Spec("Pattern", "filter", BOOL, None, (Arg("name", STR, choices=PATTERN_NAMES + PATTERN_NAMES_V2), _CONFIRM), cost=2.0, min_bars=3,
         choice_extra_bars=tuple(("name", v, PATTERN_V2_EXTRA_BARS) for v in PATTERN_NAMES_V2) + _CONFIRM_BARS,
         doc="the named candlestick pattern on this bar (closed bars only; uses this bar and up to two before it). confirm: any"
             " (the pattern on this bar), or the status this bar gave the pattern on the bar before - confirmed (close beyond its far"
             " side), failed (beyond the other side), unconfirmed (inside its range)"),
    Spec("SwingHigh", "factor", NUM, "price", (_DEGREE,), cost=2.0, min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS,
         doc="the last CONFIRMED swing high: known only once price has come back from it by the degree's threshold"),
    Spec("SwingLow", "factor", NUM, "price", (_DEGREE,), cost=2.0, min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS,
         doc="the last CONFIRMED swing low: known only once price has come back from it by the degree's threshold"),
    # idea library IDEA-14: the swing before the latest one (back one), or further back - a head and shoulders compares them
    Spec("PriorSwingHigh", "factor", NUM, "price", (_DEGREE, Arg("back", STR, "one", False, choices=PRIOR_SWING_BACK)), cost=2.0,
         min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS,
         doc="the CONFIRMED swing high `back` swing highs before the last one (one: the one before SwingHigh; two: the one"
             " before that), from the bar that confirmed the last one; missing until enough swing highs are confirmed"),
    Spec("PriorSwingLow", "factor", NUM, "price", (_DEGREE, Arg("back", STR, "one", False, choices=PRIOR_SWING_BACK)), cost=2.0,
         min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS,
         doc="the CONFIRMED swing low `back` swing lows before the last one (one: the one before SwingLow; two: the one"
             " before that), from the bar that confirmed the last one; missing until enough swing lows are confirmed"),
    Spec("SwingDirection", "classifier", CAT, None, (_DEGREE,), cost=2.0, min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS, values=("UP", "DOWN"),
         doc="UP after a confirmed swing low, DOWN after a confirmed swing high (missing before the first: never matches)"),
    Spec("SwingZoneStrength", "factor", NUM, "index", (Arg("side", STR, choices=("low", "high")), _DEGREE), cost=4.0,
         min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS,
         doc="0-100 strength of the zone at the last confirmed swing low (support) or high (resistance): the trade-port"
             " level_strength score (departure, short base, recency, role reversal) from bars up to this one"),
    Spec("SwingZoneDistance", "factor", NUM, "ratio", (Arg("side", STR, choices=("low", "high")), _DEGREE), cost=4.0,
         min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS,
         doc="close minus the mid of that swing zone, in median ranges (positive above the zone)"),
    Spec("ReversalAt", "filter", BOOL, None, (Arg("level", NUM), Arg("direction", STR, choices=("bullish", "bearish"))), cost=4.0,
         min_bars=REVERSAL_MIN_BARS, price_args=(0,),
         doc="price logically reversed at `level` on this bar (the trade-port reversal rule: touch, reclaim, strength, close"
             " location; hammer / engulfing / star are one rule) - bullish at support, bearish at resistance"),
    Spec("RealBreak", "filter", BOOL, None, (Arg("level", NUM), Arg("side", STR, choices=("above", "below")),
                                             Arg("n", "window", 20, False)), cost=4.0, min_bars=REVERSAL_MIN_BARS, price_args=(0,),
         extra_bars=BREAK_EXTRA_BARS,
         doc="a REAL break of `level` (this bar's value) was confirmed within the last n bars: a close beyond it by a buffer,"
             " then displacement, acceptance (no reclaim) or a failed retest - a wick or a reclaimed close is a false break"),
    # AMW-3 (flag `screenql_amw_functions`): the AMW screener's predicates as series - closed bars, causal
    Spec("StDev", "factor", NUM, "same", (_X, _N), flag=AMW_FLAG,
         doc="population standard deviation of x over n bars (divides by n, like Pine's ta.stdev)"),
    # strategy templates E2 (TPL-7): the named argument period= is the RSI's period (left out: 14, so every older call is
    # byte-identical)
    Spec("RsiDivergence", "filter", BOOL, None, (Arg("side", STR, choices=("bullish", "bearish")), Arg("lookback", "window", 15, False), _DEGREE),
         kwargs=(_RSI_PERIOD, _RSI_KIND), cost=3.0, min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS, flag=AMW_FLAG,
         doc="regular RSI(14) divergence between the last two CONFIRMED swing lows (bullish: a lower low with a higher RSI) or"
             " highs (bearish: a higher high with a lower RSI), the latest swing's extreme at most `lookback` bars before this bar"
             " (named: period= the RSI's period, default 14; kind= regular (default) or hidden - bullish: a higher low with a"
             " lower RSI, bearish: a lower high with a higher RSI)"),
    # strategy templates E2 (TPL-7, owner order R2 style): the divergence's prices as a series - the same divergences as
    # RsiDivergence with the same degree and period
    Spec("RsiDivergenceRef", "factor", NUM, "price", (Arg("what", STR, choices=RSI_DIVERGENCE_REF_WHATS),
                                                      Arg("side", STR, choices=("bullish", "bearish")), _DEGREE),
         kwargs=(_RSI_PERIOD, _RSI_KIND), cost=3.0, min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS, flag=AMW_FLAG,
         doc="the latest RSI divergence's prices (the same divergences as RsiDivergence with the same degree, period= and"
             " kind=), held from the bar that confirmed its swing until the next divergence of that side is confirmed"
             " (missing before the first one): extreme (the divergent swing's own low - bullish - or high - bearish),"
             " confirm_bar (the far side of the bar that confirmed that swing: its high - bullish - or its low - bearish)"),
    Spec("SwingLabel", "classifier", CAT, None, (Arg("kind", STR, choices=("high", "low")), _DEGREE), cost=2.0, min_bars=SWING_MIN_BARS,
         degree_min_bars=SWING_DEGREE_MIN_BARS, values=("HH", "LH", "HL", "LL"), flag=AMW_FLAG,
         doc="HH / LH (kind high) or HL / LL (kind low): the last CONFIRMED swing of that kind against the one before it (an equal"
             " price does not extend the structure: an equal high reads LH, an equal low HL); missing before the second swing of that kind"),
    Spec("TimeOfDay", "filter", BOOL, None, (Arg("start", STR, pattern=_HHMM), Arg("end", STR, pattern=_HHMM)), cost=0.5,
         timeframes=INTRADAY_SERIES_TFS, flag=AMW_FLAG,
         doc="the bar starts between start and end (HH:MM, exchange time, both included; start after end wraps past midnight)"),
    Spec("MedianRange", "factor", NUM, "price", (Arg("n", "window", 20, False),), extra_bars=1,
         doc="median (high - low) of the n bars before this one (this bar excluded): the market's own noise"),
    Spec("PCR", "factor", NUM, "ratio", (), cost=2.0, timeframed=False, doc="put-call OI ratio of the supplied option chain", needs=("option_chain",)),
    Spec("ChainBias", "classifier", CAT, None, (), cost=2.0, timeframed=False,
         values=("BULLISH", "BEARISH", "NEUTRAL", "CONFLICTING"), doc="option-chain bias: BULLISH / BEARISH / NEUTRAL / CONFLICTING", needs=("option_chain",)),
    Spec("MaxPainDistancePct", "factor", NUM, "pct", (), cost=2.0, timeframed=False, doc="|underlying - max pain| as % of the underlying", needs=("option_chain",)),
    # FN2-e: the near-month future's open interest stored with the same chain snapshot (the OI collector's reading)
    Spec("FuturesOI", "factor", NUM, "contracts", (), cost=2.0, timeframed=False, needs=("option_chain",),
         doc="open interest of the underlying's near-month future, from the stored option-chain snapshot read at or before"
             " the bar's close (not evaluated when that snapshot has none)"),
    # M94 PR-3 (S9 Circuit Watch): the day's price band from the user's own broker quote - known now only (no band history
    # is stored), so the last bar only (LAST_BAR_ONLY: never read back in time, never a template or backtest input)
    Spec("BandDistancePct", "factor", NUM, "pct", (Arg("side", STR, choices=("upper", "lower")),), cost=2.0, timeframed=False,
         needs=("price_band",),
         doc="% distance of the last price to the day's upper (or lower) price band in your broker's quote: (upper band -"
             " last price) / last price x 100, or (last price - lower band) / last price x 100; the last bar only; not"
             " checked when the quote has no band"),
    Spec("Sector", "classifier", CAT, None, (), timeframed=False, doc="NSE sector (as of the run date)", needs=("reference",)),
    Spec("Industry", "classifier", CAT, None, (), timeframed=False, doc="NSE industry (as of the run date)", needs=("reference",)),
    Spec("McapBucket", "classifier", CAT, None, (), timeframed=False, doc="AMFI large / mid / small", needs=("reference",)),
    Spec("IndexMember", "filter", BOOL, None, (Arg("index", STR),), timeframed=False, doc="member of the index on the run date", needs=("reference",)),
    Spec("IsFnO", "filter", BOOL, None, (), timeframed=False, doc="in the F&O segment on the run date", needs=("reference",)),
    # U6 BK1: breakout screens (app/screener/breakouts) - one signal per leg, closed bars only; behind `screener_breakouts`.
    # The defaults below are the breakout parameters' defaults (app/screener/breakouts/params.py, tested equal).
    Spec("RangeBreakout", "filter", BOOL, None, (_SIDE, _bk("range_n", "n", "window"), _bk("min_break_atr", "k", NUM), _bk("vol_mult", "v", NUM),
                                                 _bk("range_mode", "mode", STR)),
         cost=4.0, min_bars=BREAKOUT_MIN_BARS, flag=BREAKOUT_FLAG,
         doc="B1: close beyond the n-bar range (mode auto: the consolidation before the bar) by k ATR on volume >= v x average"),
    Spec("SwingBreakout", "filter", BOOL, None, (_SIDE, _DEGREE1, _bk("min_break_atr", "k", NUM)), cost=4.0, min_bars=SWING_MIN_BARS,
         degree_min_bars=SWING_DEGREE_MIN_BARS, flag=BREAKOUT_FLAG,
         doc="B2: close beyond the last CONFIRMED swing high (up) / low (down) of the degree by k ATR"),
    Spec("SwingBreakType", "classifier", CAT, None, (_SIDE, _DEGREE1, _bk("min_break_atr", "k", NUM)), cost=4.0, min_bars=SWING_MIN_BARS,
         degree_min_bars=SWING_DEGREE_MIN_BARS, values=("BOS", "CHOCH", "BREAK", ""), flag=BREAKOUT_FLAG,
         doc="B2: on a SwingBreakout bar, BOS (with the swing trend), CHOCH (against it) or BREAK (range / no trend yet); empty on"
             " other bars"),
    Spec("NRBreakout", "filter", BOOL, None, (_SIDE, _bk("nr_setup", "setup", STR), _bk("vol_mult", "v", NUM), _bk("min_break_atr", "k", NUM)),
         cost=3.0, min_bars=BREAKOUT_MIN_BARS, flag=BREAKOUT_FLAG,
         doc="B4: the bar after an inside / NR4 / NR7 bar closes beyond it by k ATR on volume >= v x average"),
    Spec("NewHighBreakout", "filter", BOOL, None, (_SIDE, _bk("high_weeks", "weeks", "window"), _bk("vol_mult", "v", NUM), _bk("min_break_atr", "k", NUM)),
         cost=3.0, min_bars=BREAKOUT_MIN_BARS, flag=BREAKOUT_FLAG, timeframes=("1d", "1w"), window_bars=(("1d", 5), ("1w", 1)),
         doc="B7 (Daily / Weekly): close beyond the high (up) / low (down) of the previous N calendar weeks by k ATR on volume >= v x"
             " average; no match until the history covers the N weeks"),
    Spec("RangeExpansion", "filter", BOOL, None, (_SIDE, _bk("expansion_k", "k", NUM), _bk("vol_mult", "v", NUM)), cost=3.0,
         min_bars=BREAKOUT_MIN_BARS, flag=BREAKOUT_FLAG,
         doc="B13: bar range >= k x ATR with the close in the top (up) / bottom (down) third, volume >= v x average"),
    Spec("VolumeBreakout", "filter", BOOL, None, (_SIDE, _bk("shock_mult", "v", NUM), _bk("range_n", "n", "window")), cost=3.0,
         min_bars=BREAKOUT_MIN_BARS, flag=BREAKOUT_FLAG,
         doc="B14: volume >= v x average with a directional candle at or through the n-bar high (up) / low (down)"),
    # Strategy templates step 2 (owner order R2): the level companions of B1 and B5 - prices, NaN off the signal bars
    Spec("RangeBreakoutRef", "factor", NUM, "price", (_WHAT, _SIDE, _bk("range_n", "n", "window"), _bk("min_break_atr", "k", NUM),
                                                      _bk("vol_mult", "v", NUM), _bk("range_mode", "mode", STR), _STOP_MULT),
         cost=4.0, min_bars=BREAKOUT_MIN_BARS, flag=BREAKOUT_FLAG, doc="B1 range breakout's prices" + _REF_DOC.format(fn="RangeBreakout")),
    Spec("LineBreakoutRef", "factor", NUM, "price", (_WHAT, _SIDE, _bk("tl_mode", "mode", STR), _bk("tl_min_touches", "touches", NUM), _K,
                                                     _STOP_MULT),
         cost=4.0, min_bars=LINE_MIN_BARS, flag=BREAKOUT_FLAG, also_flags=_BK4,
         doc="B5 trendline / channel breakout's prices (base_high: the broken edge; base_low: the line's other side)"
             + _REF_DOC.format(fn="TrendlineBreakout")),
    # Strategy templates step 4 (owner order R2 for the other breakout families, TPL-Q13): the level companions of B2 swing,
    # B4 inside / NR, B14 volume, B10 Donchian, B12 moving-average, B6 pattern and B3 VCP breakouts - the same breakout with
    # the same arguments and bounds, its prices on its signal bars only (one function per family, as RangeBreakoutRef)
    Spec("SwingBreakoutRef", "factor", NUM, "price", (_WHAT, _SIDE, _DEGREE1, _K, _STOP_MULT), cost=4.0, min_bars=SWING_MIN_BARS,
         degree_min_bars=SWING_DEGREE_MIN_BARS, flag=BREAKOUT_FLAG,
         doc="B2 swing breakout's prices (level: the broken swing; base_low: the lowest low since that swing)"
             + _REF_DOC.format(fn="SwingBreakout")),
    Spec("NRBreakoutRef", "factor", NUM, "price", (_WHAT, _SIDE, _bk("nr_setup", "setup", STR), _bk("vol_mult", "v", NUM), _K, _STOP_MULT),
         cost=3.0, min_bars=BREAKOUT_MIN_BARS, flag=BREAKOUT_FLAG,
         doc="B4 inside / NR breakout's prices (level: the setup bar's high; fail_level and base_low: the mother bar's opposite"
             " extreme)" + _REF_DOC.format(fn="NRBreakout")),
    Spec("VolumeBreakoutRef", "factor", NUM, "price", (_WHAT, _SIDE, _bk("shock_mult", "v", NUM), _bk("range_n", "n", "window"), _STOP_MULT),
         cost=3.0, min_bars=BREAKOUT_MIN_BARS, flag=BREAKOUT_FLAG,
         doc="B14 volume breakout's prices (level: the n-bar edge when the close went through it, else the shock bar's own low)"
             + _REF_DOC.format(fn="VolumeBreakout")),
    Spec("DonchianBreakoutRef", "factor", NUM, "price", (_WHAT, _SIDE, _bk("donchian_n", "n", "window"), _K, _STOP_MULT), cost=3.0,
         min_bars=BREAKOUT_MIN_BARS, flag=BREAKOUT_FLAG, also_flags=_BK3,
         doc="B10 Donchian breakout's prices (base_high / base_low: the channel of the n bars before; stop_midpoint: its middle)"
             + _REF_DOC.format(fn="DonchianBreakout")),
    Spec("MABreakoutRef", "factor", NUM, "price", (_WHAT, _SIDE, _bk("ma_n", "n", "window"), _bk("ma_type", "type", STR), _K, _STOP_MULT),
         cost=3.0, min_bars=BREAKOUT_MIN_BARS, extra_bars=MA_EXTRA_BARS, flag=BREAKOUT_FLAG, also_flags=_BK3,
         doc="B12 moving-average breakout's prices (level: the average on the signal bar)" + _REF_DOC.format(fn="MABreakout")),
    Spec("PatternBreakoutRef", "factor", NUM, "price", (_WHAT, _SIDE, _bk("pattern", "pattern", STR), _bk("vol_mult", "v", NUM), _K, _STOP_MULT),
         kwargs=_PATTERN_SHAPE, cost=4.0, min_bars=LINE_MIN_BARS, flag=BREAKOUT_FLAG, also_flags=_BK4,
         ordered_args=(("flag_min", "flag_max", True),),
         doc="B6 flag / pennant / triangle breakout's prices (base_low: the low of the flag, or the triangle's support at the signal"
             " bar)" + _REF_DOC.format(fn="PatternBreakout") + PATTERN_SHAPE_DOC),
    Spec("VCPBreakoutRef", "factor", NUM, "price", (_WHAT, _SIDE, _bk("vcp_min_contractions", "contractions", NUM), _bk("vcp_ratio", "ratio", NUM),
                                                    _bk("vol_mult", "v", NUM), _K, _TT_ARG, _DRY_ARG, _STOP_MULT),
         cost=4.0, min_bars=VCP_MIN_BARS, timeframes=("1d",), flag=BREAKOUT_FLAG, also_flags=_BK3,
         doc="B3 VCP breakout's prices (level: the pivot; base_low: the last contraction's low)" + _REF_DOC.format(fn="VCPBreakout")),
    Spec("RelVolume", "factor", NUM, "ratio", (_bk("vol_avg_n", "n", "window"),), extra_bars=1, flag=BREAKOUT_FLAG,
         doc="volume / the mean volume of the n bars before this one"),
    Spec("ATRPercentile", "factor", NUM, "pct", (_bk("atr_n", "n", "window"), _bk("atr_pct_lookback", "lookback", "window")), cost=2.0,
         window_sum=True, flag=BREAKOUT_FLAG,
         doc="percentile (0-100) of the previous bar's ATR / close among the last `lookback` bars (needs n + lookback bars)"),
    # Refusal vs fetch: min_bars 1 - a context frame shorter than the trend's warm-up (dow_min_bars, 40 at D0) reads as
    # missing (unknown), which `DowTrend(0)@tf != "DOWN"` treats as not passing (cautious); the fetch is sized for the
    # swing history (100 / 250 / 600 / 1200 bars by degree) so the trend can be read.
    Spec("DowTrend", "classifier", CAT, None, (_DEGREE,), cost=2.0, min_bars=1, fetch_degree_bars=SWING_DEGREE_MIN_BARS,
         values=("UP", "DOWN", "RANGE"), flag=BREAKOUT_FLAG,
         doc="Dow trend from CONFIRMED swings: UP (higher high + higher low), DOWN (lower high + lower low), RANGE (an equal high"
             " is not higher, an equal low not lower); missing before"
             " both are labelled and on the frame's first 40 (dow_min_bars) / 250 / 600 / 1200 bars (by degree). With @tf it is the higher"
             " timeframe's trend from its closed bars"),
    # M99 B1-c (flag m99_primitives): the tracker's BOS / CHoCH per bar and its regime - templates and backtests can read them
    Spec("StructureEventSeries", "classifier", CAT, None, (), kwargs=_STRUCT_KWARGS, cost=3.0, min_bars=SWING_MIN_BARS,
         values=("BOS_BULLISH", "BOS_BEARISH", "CHOCH_BULLISH", "CHOCH_BEARISH", ""), flag=M99_FLAG,
         doc="the structure event on this bar: BOS_BULLISH / BOS_BEARISH (a close beyond the last swing in the trend's"
             " direction), CHOCH_BEARISH / CHOCH_BULLISH (a close beyond the protected swing of an up / down trend); empty on"
             " other bars" + _SDOC),
    Spec("RegimeTag", "classifier", CAT, None, (), kwargs=_REGIME_KWARGS, cost=3.0, min_bars=SWING_MIN_BARS,
         values=("UP", "DOWN", "UP_WEAK", "DOWN_WEAK", "RANGE"), flag=M99_FLAG,
         doc="the structure regime at the bar's close: UP / DOWN (a trend, its pullbacks included), UP_WEAK / DOWN_WEAK (the"
             " protected swing broken, nothing decided yet), RANGE; with range_width also RANGE while the last range_swings"
             " swings span at most range_width median ranges; missing before the first trend or range is read" + _SDOC),
    # U6 BK2: intraday breakouts on the exchange session (app/screener/breakouts/intraday.py, session.py) - closed bars, one
    # signal per leg; the session clock comes from the exchange calendar. Defaults = the breakout parameters' defaults.
    Spec("ORBreakout", "filter", BOOL, None, (_SIDE, _bk("or_minutes", "minutes", NUM), _V_TOD, _VWAP, _SKIP, _K), cost=3.0,
         min_bars=BREAKOUT_MIN_BARS, min_sessions=TOD_SESSIONS + 1, timeframes=INTRADAY_SCREEN_TFS, flag=BREAKOUT_FLAG,
         tf_multiple_args=("minutes",),
         doc="B16: the first close beyond the high (up) / low (down) of the session's first `minutes` by k ATR, with relative volume"
             " by time of day >= v and the close on the breakout side of the session VWAP (vwap); no signal in the first `skip`"
             " minutes; once per side per session"),
    Spec("DayLevelBreak", "filter", BOOL, None, (_SIDE, _bk("day_level", "level", STR),
                                                 _V_TOD, _VWAP, _SKIP, _K), cost=3.0,
         min_bars=BREAKOUT_MIN_BARS, min_sessions=TOD_SESSIONS + 1, timeframes=INTRADAY_SCREEN_TFS, flag=BREAKOUT_FLAG,
         doc="B17: the first close beyond the first hour's, the previous session's, the first candle's or the pre-open bars' high (up)"
             " / low (down) by k ATR, confirmed like ORBreakout"),
    Spec("DayExtremeBreak", "filter", BOOL, None, (_SIDE, _V_TOD, _VWAP, _SKIP, _K), cost=3.0,
         min_bars=BREAKOUT_MIN_BARS, min_sessions=TOD_SESSIONS + 1, timeframes=INTRADAY_SCREEN_TFS, flag=BREAKOUT_FLAG,
         doc="B18: a close beyond the session's high (up) / low (down) so far by k ATR, with relative volume by time of day >= v and"
             " VWAP agreement; once per leg"),
    Spec("RelVolumeTOD", "factor", NUM, "ratio", (_bk("tod_sessions", "sessions", "window"), _bk("tod_mode", "mode", STR)),
         cost=2.0, sessions_arg="sessions", timeframes=INTRADAY_SERIES_TFS, flag=BREAKOUT_FLAG,
         doc="volume (mode cumulative: the session's volume so far) / the mean of the same time of day in the previous `sessions`"
             " sessions (prior sessions only; at least 5)"),
    Spec("SessionVWAP", "factor", NUM, "price", (), cost=1.5, timeframes=INTRADAY_SERIES_TFS, flag=BREAKOUT_FLAG,
         doc="VWAP from the session open on the exchange calendar (pre-open bars left out); equals VWAP on regular-session bars"),
    # M94 PR-1 (docs/design/M94_INTRADAY_PACK.md section 2): the session's running values and the pre-open bars' levels
    # (app/screener/breakouts/session.py) - closed bars, each value read from the bars up to and including its own bar;
    # behind `screener_breakouts` AND `intraday_pack`.
    Spec("SessionHigh", "factor", NUM, "price", (), cost=1.5, timeframes=INTRADAY_SERIES_TFS, flag=BREAKOUT_FLAG, also_flags=_INTRADAY,
         doc="the highest high of the session's bars up to and including this bar" + _SESSION_NOTE),
    Spec("SessionLow", "factor", NUM, "price", (), cost=1.5, timeframes=INTRADAY_SERIES_TFS, flag=BREAKOUT_FLAG, also_flags=_INTRADAY,
         doc="the lowest low of the session's bars up to and including this bar" + _SESSION_NOTE),
    Spec("SessionVolume", "factor", NUM, "volume", (), cost=1.5, timeframes=INTRADAY_SERIES_TFS, flag=BREAKOUT_FLAG, also_flags=_INTRADAY,
         doc="the volume of the session's bars up to and including this bar" + _SESSION_NOTE),
    Spec("SessionCount", "factor", NUM, "count", (Arg("cond", BOOL),), cost=1.5, timeframes=INTRADAY_SERIES_TFS, flag=BREAKOUT_FLAG,
         also_flags=_INTRADAY,
         doc="the bars of this session so far (this bar included) where cond held; starts again at each session" + _SESSION_NOTE),
    Spec("PreOpenHigh", "factor", NUM, "price", (), cost=1.5, timeframes=INTRADAY_SERIES_TFS, flag=BREAKOUT_FLAG, also_flags=_INTRADAY,
         doc="the high of the pre-open bars" + _PREOPEN_NOTE),
    Spec("PreOpenLow", "factor", NUM, "price", (), cost=1.5, timeframes=INTRADAY_SERIES_TFS, flag=BREAKOUT_FLAG, also_flags=_INTRADAY,
         doc="the low of the pre-open bars" + _PREOPEN_NOTE),
    Spec("PreOpenVolume", "factor", NUM, "volume", (), cost=1.5, timeframes=INTRADAY_SERIES_TFS, flag=BREAKOUT_FLAG, also_flags=_INTRADAY,
         doc="the volume of the pre-open bars" + _PREOPEN_NOTE),
    # M99 P2 (app/screener/level_grade.py): the information grade of a key level - a count of qualities, never a gate
    Spec("LevelGrade", "factor", NUM, "count",
         (Arg("level", STR, choices=_LEVEL_NAMES), Arg("what", STR, "grade", False, choices=_LEVEL_WHATS),
          Arg("near", NUM, 0.0, False, literal_only=True, bounds=(0.0, 5.0)), Arg("look", "window", 400, False),
          Arg("touches", NUM, 2, False, literal_only=True, bounds=(1.0, 50.0)), Arg("recent", "window", 200, False),
          Arg("tier", NUM, 2, False, choices=(1, 2, 3)), Arg("step", NUM, 0.0, False, literal_only=True, bounds=(0.0, 1_000_000.0))),
         cost=2.0, timeframes=INTRADAY_SERIES_TFS, flag=BREAKOUT_FLAG, also_flags=_INTRADAY,
         doc="the information grade (0-5) of a key level as of each bar - one point each for: at least `touches` separate visits"
             " of its band (near x ATR either side; 0 = the level itself) in the last `look` bars; the last visit within `recent`"
             " bars; its kind at or above `tier` (1 previous close, 2 previous high / low, 3 pre-open and session high / low); a"
             " round number in the band (multiples of `step`; 0 = the symbol's own round steps); another key level in the band."
             " `what` returns one part instead: touches / bars_since / source / round / confluence. Information only"),
    # U6 BK3: B3 VCP and the indicator breakouts B10 / B11 / B12 / B15 (app/screener/breakouts/vcp.py, indicator_breaks.py) -
    # closed bars, one signal per leg (VCPReady: a state); behind `screener_breakouts` AND `screener_breakouts_bk3`.
    Spec("VCPBreakout", "filter", BOOL, None, (_SIDE, _bk("vcp_min_contractions", "contractions", NUM), _bk("vcp_ratio", "ratio", NUM),
                                               _bk("vol_mult", "v", NUM), _K, _TT_ARG, _DRY_ARG), cost=4.0, min_bars=VCP_MIN_BARS, timeframes=("1d",),
         flag=BREAKOUT_FLAG, also_flags=_BK3,
         doc="B3 (Daily): the first close above the pivot (the last contraction's high) by k ATR on volume >= v x average, after at"
             " least `contractions` successive contractions each shallower than ratio x the one before, volume drying up through the"
             " base (dryup; indices without volume need FALSE and v 0) and the trend template holding (template)"),
    Spec("VCPReady", "filter", BOOL, None, (_SIDE, _bk("vcp_min_contractions", "contractions", NUM), _bk("vcp_ratio", "ratio", NUM),
                                            _bk("vcp_ready_pct", "pct", NUM), _TT_ARG, _DRY_ARG), cost=4.0, min_bars=VCP_MIN_BARS, timeframes=("1d",),
         flag=BREAKOUT_FLAG, also_flags=_BK3,
         doc="B3 Watchlist (Daily): true on every bar a VCP base is ready - the rules of VCPBreakout hold, the close is at most pct %"
             " under the pivot and has not closed above it since the last contraction's low"),
    Spec("DonchianBreakout", "filter", BOOL, None, (_SIDE, _bk("donchian_n", "n", "window"), _K), cost=3.0, min_bars=BREAKOUT_MIN_BARS,
         flag=BREAKOUT_FLAG, also_flags=_BK3,
         doc="B10: close beyond the highest high (up) / lowest low (down) of the previous n bars by k ATR (Donchian / Turtle 20 or 55)"),
    Spec("SqueezeBreakout", "filter", BOOL, None, (_SIDE, _bk("squeeze_mode", "mode", STR), _bk("bb_n", "n", "window"),
                                                   _bk("squeeze_lookback", "lookback", "window"), _bk("vol_mult", "v", NUM)),
         cost=4.0, min_bars=BREAKOUT_MIN_BARS, window_sum=True, flag=BREAKOUT_FLAG, also_flags=_BK3,
         doc="B11: mode bollinger - a close outside the n-bar Bollinger band on volume >= v x average within a few bars of the band"
             " width's lowest of `lookback` bars; mode ttm - the release of the TTM squeeze (bands back outside the Keltner channel)"
             " with momentum on the breakout side (lookback and v are read in bollinger mode only)"),
    Spec("MABreakout", "filter", BOOL, None, (_SIDE, _bk("ma_n", "n", "window"), _bk("ma_type", "type", STR), _K), cost=3.0,
         min_bars=BREAKOUT_MIN_BARS, extra_bars=MA_EXTRA_BARS, flag=BREAKOUT_FLAG, also_flags=_BK3,
         doc="B12: a close above (up) / below (down) a flat or rising (falling) n-bar moving average by k ATR and beyond every close of"
             " the consolidation around it (the 10 bars before, within 1 ATR of the line); once per leg"),
    Spec("RegimeBreakout", "filter", BOOL, None, (_SIDE, _bk("rsi_band", "band", NUM), _bk("regime_n", "n", "window"),
                                                  _bk("adx_low", "adx", NUM), _K), cost=3.0, min_bars=BREAKOUT_MIN_BARS,
         extra_bars=REGIME_EXTRA_BARS, flag=BREAKOUT_FLAG, also_flags=_BK3,
         doc="B15: RSI leaves the 50 +/- band it held for n bars, ADX rises from at or below adx with the DI of the side leading, and"
             " the close clears the n-bar high (up) / low (down) by k ATR"),
    # U6 BK4: trendline / channel (B5), flag / pennant / triangle (B6), gap (B8) and retest (B9) breakouts
    # (app/screener/breakouts/lines.py, gaps.py, retest.py); behind `screener_breakouts` AND `screener_breakouts_bk4`.
    Spec("TrendlineBreakout", "filter", BOOL, None, (_SIDE, _bk("tl_mode", "mode", STR), _bk("tl_min_touches", "touches", NUM), _K), cost=4.0,
         min_bars=LINE_MIN_BARS, flag=BREAKOUT_FLAG, also_flags=_BK4,
         doc="B5: mode line - the first close above the falling resistance (up) / below the rising support (down) trendline with at least"
             " `touches` swings, by k ATR; mode channel - beyond the far edge of a rising (up) / falling (down) channel"),
    # idea library IDEA-12: the trend-side line of the B5 channel on every bar (T6 reads a rejection at it)
    Spec("ChannelLine", "factor", NUM, "price", (_SIDE, _bk("tl_min_touches", "touches", NUM),
                                                 Arg("edge_touches", NUM, 0, False, bounds=(0.0, 10.0), literal_only=True)),
         cost=4.0, min_bars=LINE_MIN_BARS, flag=BREAKOUT_FLAG, also_flags=_BK4,
         doc="B5 channel's trend-side line at this bar: the rising support of a rising channel (up) / the falling resistance of a"
             " falling channel (down), with at least `touches` swings on it, read from the bars before this one and projected"
             " here; missing when there is no channel or it already closed beyond its far edge. edge_touches (0: not"
             " checked) also needs that many swings on the far edge"),
    Spec("PatternBreakout", "filter", BOOL, None, (_SIDE, _bk("pattern", "pattern", STR), _bk("vol_mult", "v", NUM), _K), cost=4.0,
         kwargs=_PATTERN_SHAPE, min_bars=LINE_MIN_BARS, flag=BREAKOUT_FLAG, also_flags=_BK4, ordered_args=(("flag_min", "flag_max", True),),
         doc="B6: a close above (up) / below (down) a flag, a pennant or a converging triangle by k ATR on volume >= v x average"
             + PATTERN_SHAPE_DOC),
    Spec("GapBreakout", "filter", BOOL, None, (_SIDE, _bk("gap_level", "level", STR), _bk("gap_hold_min", "hold", NUM)), cost=3.0,
         min_bars=BREAKOUT_MIN_BARS, min_sessions=2, timeframes=GAP_TFS, tf_multiple_args=("hold",), flag=BREAKOUT_FLAG, also_flags=_BK4,
         doc="B8: the session opened beyond the previous session's high (up) / low (down) - level base: the last 20 sessions' - and every"
             " close of its first `hold` minutes stayed beyond it (Daily: the day's close; hold has no effect there); true on the bar that ends the window"),
    Spec("GapType", "classifier", CAT, None, (_SIDE, _bk("gap_level", "level", STR), _bk("gap_hold_min", "hold", NUM)), cost=3.0,
         min_bars=BREAKOUT_MIN_BARS, min_sessions=2, timeframes=GAP_TFS, tf_multiple_args=("hold",), values=GAP_CLASSES + ("",),
         flag=BREAKOUT_FLAG, also_flags=_BK4,
         doc="B8: on the bar that ends a gap's hold window, GAP_AND_GO (held, close at or beyond the open), GAP_HOLD (held, faded"
             " toward the level) or GAP_FILL (a close back inside the level); empty on other bars"),
    # Strategy templates TPL-8 (owner order R2 for the gap family, B10 gap and go): the B8 gap's prices, on the same session
    # clock as GapBreakout (the exchange calendar's sessions; the bar that ends the hold window) with the same arguments
    Spec("GapBreakoutRef", "factor", NUM, "price", (_WHAT, _SIDE, _bk("gap_level", "level", STR), _bk("gap_hold_min", "hold", NUM), _STOP_MULT),
         cost=3.0, min_bars=BREAKOUT_MIN_BARS, min_sessions=2, timeframes=GAP_TFS, tf_multiple_args=("hold",), flag=BREAKOUT_FLAG,
         also_flags=_BK4,
         doc="B8 gap breakout's prices (level and fail_level: the level the gap cleared; base_low / base_high: the other side of"
             " the session(s) the level came from)" + _REF_DOC.format(fn="GapBreakout")),
    # R7 (wave templates, flag screener_waves for the wave choices): `of` also takes wave_line / wave_end, with the wave
    # degree, the line, the wave and the break's k; the older choices read none of them and run exactly as before
    Spec("RetestEntry", "filter", BOOL, None, (_SIDE, _bk("retest_of", "of", STR, choices=RETEST_OF_CHOICES), _bk("retest_max_bars", "bars", NUM),
                                               _bk("retest_reversal", "reversal", BOOL), _WDEGREE,
                                               Arg("line", STR, "channel_B", False, choices=_wave_choices("LINES")),
                                               Arg("wave", STR, "A", False, choices=_wave_choices("FIXED_END_CHOICES")), _K),
         kwargs=_RETEST_FORWARD, kwarg_degree_bars=(("swing", SWING_DEGREE_MIN_BARS),),
         cost=4.0, min_bars=RETEST_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS, flag=BREAKOUT_FLAG, also_flags=_BK4,
         doc=RETEST_DOC + RETEST_WAVE_DOC + RETEST_FORWARD_DOC),
    # Strategy templates R7 / R2: the retest's prices as a series (the same retest as RetestEntry with the same settings)
    Spec("RetestEntryRef", "factor", NUM, "price", (Arg("what", STR, choices=RETEST_REF_WHATS), _SIDE,
                                                    _bk("retest_of", "of", STR, choices=RETEST_REF_OF), _bk("retest_max_bars", "bars", NUM),
                                                    _bk("retest_reversal", "reversal", BOOL), _STOP_MULT),
         kwargs=_RETEST_FORWARD, kwarg_degree_bars=(("swing", SWING_DEGREE_MIN_BARS),), cost=4.0, min_bars=RETEST_MIN_BARS,
         flag=BREAKOUT_FLAG, also_flags=_BK4,
         doc="B9 retest's prices - the same retest as RetestEntry with the same arguments (named: k=, n=, v=, mode=, touches=, swing=),"
             " on its retest bars (missing elsewhere):"
             " level (the broken level at the retest bar; a channel edge or a trendline_projected line projected there),"
             " retest_low (the low of the pullback"
             " from the bar after the breakout to the retest bar; the high for the down side), base_high / base_low (the"
             " breakout's base), held_level (the latest retest's level, held - a channel edge or projected line along its"
             " line - until the next"
             " retest), stop_level_atr / stop_base / stop_midpoint (the breakout stop reference at the retest bar: the level"
             " less stop_mult ATRs of the bar before, the base's far side, or the base's middle)"),
    # Z7a-3: market zones (demand / supply, order blocks, S/R, gaps with their lifecycle) - research only, places no orders
    # U7 LG3: point-in-time fundamentals (flag screener_fundamentals, off by default)
    Spec("EPSGrowthYoY", "factor", NUM, "pct", (), cost=2.0, min_bars=1, needs=("fundamentals",), flag=FUNDAMENTALS_FLAG,
         doc="latest quarter's EPS vs the same quarter a year before, %" + _FDOC),
    Spec("SalesGrowthYoY", "factor", NUM, "pct", (), cost=2.0, min_bars=1, needs=("fundamentals",), flag=FUNDAMENTALS_FLAG,
         doc="latest quarter's revenue vs the same quarter a year before, %" + _FDOC),
    Spec("EarningsYield", "factor", NUM, "pct", (), cost=2.0, min_bars=1, needs=("fundamentals",), flag=FUNDAMENTALS_FLAG,
         doc="trailing EBIT / enterprise value (close x shares + debt - cash), %" + _FDOC),
    Spec("ReturnOnCapital", "factor", NUM, "pct", (), cost=2.0, min_bars=1, needs=("fundamentals",), flag=FUNDAMENTALS_FLAG,
         doc="trailing EBIT / (total assets - current liabilities - cash), %" + _FDOC),
    Spec("GrahamNumber", "factor", NUM, "price", (), cost=2.0, min_bars=1, needs=("fundamentals",), flag=FUNDAMENTALS_FLAG,
         doc="sqrt(22.5 x trailing EPS x book value per share)" + _FDOC),
    Spec("NCAVPerShare", "factor", NUM, "price", (), cost=2.0, min_bars=1, needs=("fundamentals",), flag=FUNDAMENTALS_FLAG,
         doc="net current asset value per share: (current assets - total liabilities) / shares" + _FDOC),
    Spec("NearZone", "filter", BOOL, None, (_ZROLE, _ZTOL, _ZFAMILY), cost=3.0, min_bars=1, needs=("zones",), flag=ZONES_FLAG,
         doc="true when there is a zone of that role" + _ZDOC),
    Spec("ZoneRole", "classifier", CAT, None, (_ZTOL, _ZFAMILY), cost=3.0, min_bars=1, values=("DEMAND", "SUPPLY"), needs=("zones",),
         flag=ZONES_FLAG, doc="DEMAND or SUPPLY: the role of that zone (missing when there is none)" + _ZDOC),
    Spec("ZoneState", "classifier", CAT, None, (_ZROLE, _ZTOL, _ZFAMILY), cost=3.0, min_bars=1, values=("FRESH", "TESTED", "FLIPPED"),
         needs=("zones",), flag=ZONES_FLAG, doc="FRESH / TESTED / FLIPPED: that zone's lifecycle state (missing when there is none)" + _ZDOC),
    Spec("ZoneStrength", "factor", NUM, "index", (_ZROLE, _ZTOL, _ZFAMILY), cost=3.0, min_bars=1, needs=("zones",), flag=ZONES_FLAG,
         doc="0-100 strength of that zone (family, timeframe, state, touches; NaN when there is none)" + _ZDOC),
    # Wave templates W1: the wave count as categorical series (flag screener_waves)
    Spec("WaveState", "classifier", CAT, None, (_WDEGREE,), cost=4.0, min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS,
         values=_wave_values("STATES"), flag=WAVES_FLAG,
         doc="the running wave of the main count: IMP_1-IMP_5 in an impulse, COR_A-COR_E in a correction (D / E only in a"
             " triangle), UNCLEAR when two readings tie" + _WDOC),
    Spec("WaveType", "classifier", CAT, None, (_WDEGREE,), cost=4.0, min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS,
         values=_wave_values("TYPES"), flag=WAVES_FLAG,
         doc="the main count's type: IMPULSE, DIAGONAL, ZIGZAG, FLAT, EXPANDED_FLAT, TRIANGLE, DOUBLE (W-X-Y read as A-B-C);"
             " UNCLEAR while only wave A has started or when the state is UNCLEAR" + _WDOC),
    Spec("WaveAlt", "classifier", CAT, None, (_WDEGREE,), cost=4.0, min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS,
         values=_wave_values("STATES")[:-1], flag=WAVES_FLAG,
         doc="the alternate count's running wave (evidence only); missing when there is no second reading" + _WDOC),
    Spec("WaveClarity", "classifier", CAT, None, (_WDEGREE,), cost=4.0, min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS,
         values=_wave_values("CLARITY"), flag=WAVES_FLAG,
         doc="CLEAR (every finished wave's inner structure reads and fits, no other reading), ALT_AGREES / ALT_DISAGREES (an"
             " alternate implying the same / the opposite larger direction), UNCLEAR (a tie, or a finished wave with no inner"
             " swings)" + _WDOC),
    # Wave templates W2 / W3 / W4: levels, ratios and anchored lines of the main count (flag screener_waves)
    Spec("WaveOrigin", "factor", NUM, "price", (_WDEGREE,), cost=4.0, min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS,
         flag=WAVES_FLAG, doc="the start of the current impulse, or of wave A (of W in a double three)" + _WLDOC),
    Spec("WaveEnd", "factor", NUM, "price", (_WDEGREE_REQ, Arg("wave", STR, choices=_wave_choices("END_CHOICES"))), cost=4.0,
         min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS, flag=WAVES_FLAG,
         doc="the end of a finished wave (1-4 in an impulse, A-D in a correction; NaN while that wave runs or in the other"
             " family); current = the running wave's extreme as known at the bar" + _WLDOC),
    Spec("WaveInvalidation", "factor", NUM, "price", (_WDEGREE,), cost=4.0, min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS,
         flag=WAVES_FLAG,
         doc="the hard-rule level of the count: wave two - the start of wave one; wave three - the start of wave one, then"
             " the end of wave two once it passed the end of wave one; wave four - the end of wave one (a diagonal: of wave"
             " two); the fifth wave - the end of wave four; zigzag B - the start of A; a flat B has none; C - the end of B;"
             " triangle D / E - the end of B / C" + _WLDOC),
    Spec("WaveCap", "factor", NUM, "price", (_WDEGREE,), cost=4.0, min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS,
         flag=WAVES_FLAG,
         doc="evidence, not an invalidation: the fifth wave of an impulse whose wave three is shorter than wave one ends"
             " at most wave three's length beyond the end of wave four (wave three is never the shortest)" + _WLDOC),
    Spec("WaveBeyondOrigin", "filter", BOOL, None, (_WDEGREE,), cost=4.0, min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS,
         flag=WAVES_FLAG,
         doc="true while a wave against the first one (two / four, B / D) has gone beyond the count's start - e.g. a flat"
             " B beyond the start of A, before C decides whether the flat is expanded" + _WLDOC),
    Spec("WaveRetrace", "factor", NUM, "price", (_WDEGREE_REQ, _WRATIO), cost=4.0, min_bars=SWING_MIN_BARS,
         degree_min_bars=SWING_DEGREE_MIN_BARS, flag=WAVES_FLAG,
         doc="the price `ratio` of the previous finished wave back from its end (a $setting)" + _WLDOC),
    Spec("WaveProjection", "factor", NUM, "price", (_WDEGREE_REQ, Arg("base_wave", STR, choices=_wave_choices("BASE_CHOICES")), _WRATIO),
         cost=4.0, min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS, flag=WAVES_FLAG,
         doc="the running wave's start plus `ratio` x the finished base wave's length, in the running wave's direction"
             " (C = A x ratio, wave three = wave one x ratio; a $setting)" + _WLDOC),
    Spec("WaveRatio", "factor", NUM, "ratio", (_WDEGREE, Arg("base_wave", STR, "previous", False, choices=_wave_choices("BASE_CHOICES"))),
         cost=4.0, min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS, flag=WAVES_FLAG,
         doc="the running wave's length so far / the finished base wave's length: the retracement (previous) or the"
             " extension (e.g. 1, A) as a value to compare with a setting" + _WLDOC),
    Spec("WaveLineLevel", "factor", NUM, "price", (_WDEGREE_REQ, Arg("line", STR, choices=_wave_choices("LINES"))), cost=4.0,
         min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS, flag=WAVES_FLAG,
         doc="a line anchored to the count's own pivots, projected to the bar: zero_two / one_three / two_four (through"
             " those wave ends: the 0-2 and 2-4 lines, a zigzag's 0-B base, a triangle's A-C / B-D sides, flat sides"
             " included) or channel_<wave> (the wave's start-side line through its lower-degree swings: the corrective"
             " channel)" + _WLDOC),
    # Wave templates companions (same flag): the corrective wave's volume, and the far side of the smaller swing zone's area
    Spec("WaveVolumeLower", "filter", BOOL, None, (_WDEGREE_REQ, Arg("wave", STR, choices=_wave_choices("VOLUME_WAVES")),
                                                   Arg("base_wave", STR, "previous", False, choices=_wave_choices("VOLUME_BASES"))),
         cost=4.0, min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS, flag=WAVES_FLAG,
         doc="true when the mean volume of `wave` (finished, or the running one before this bar; current = the running wave) is below"
             " the mean volume of the finished base wave (previous = the wave before it): a comparison, no number; false"
             " where either wave is not known or a bar has no volume (an index: leave the volume confirmation off)" + _WLDOC),
    Spec("SwingZoneEdge", "factor", NUM, "price", (Arg("side", STR, choices=("low", "high")), Arg("degree", NUM, None, True, choices=SWING_DEGREES),
                                                   Arg("width", NUM, None, True, literal_only=True, bounds=(0.0, 10.0))),
         cost=4.0, min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS, flag=WAVES_FLAG,
         doc="the far side of the area around the last CONFIRMED swing zone (the band SwingZoneDistance(side, degree) reads"
             " within +/- width): low - the zone's mid less width median ranges, high - its mid plus width median ranges;"
             " missing where SwingZoneDistance is"),
    Spec("WaveLineBreak", "filter", BOOL, None, (_WDEGREE_REQ, Arg("line", STR, choices=_wave_choices("LINES")), _SIDE, _K), cost=4.0,
         min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS, flag=WAVES_FLAG,
         doc="the first close above (up) / below (down) that wave line by k ATR (ATR of the bars before), once per line;"
             " a line first known beyond the close waits for a close back on its near side; no volume requirement" + _WLDOC),
    # N3 S8a: ownership and events (category E; flag screener_ownership, off by default) - research only, places no orders
    Spec("Holding", "factor", NUM, "pct", (_HOLDER,), cost=2.0, min_bars=1, needs=("ownership",), flag=OWNERSHIP_FLAG,
         doc="the holder's stake in the latest shareholding pattern, % (pledge: % of promoter shares pledged; stale after 200 days)" + _ODOC),
    Spec("HoldingChange", "factor", NUM, "pct", (_HOLDER, Arg("quarters", NUM, 1, False, literal_only=True, bounds=(1, 8))), cost=2.0,
         min_bars=1, needs=("ownership",), flag=OWNERSHIP_FLAG,
         doc="the holder's stake now minus `quarters` patterns before, percentage points" + _ODOC),
    Spec("DaysToEvent", "factor", NUM, "count",
         (Arg("kind", STR, choices=("results", "board_meeting", "agm", "buyback", "dividend", "ex_date", "any")),), cost=2.0, min_bars=1,
         needs=("ownership",), flag=OWNERSHIP_FLAG,
         doc="calendar days from the bar's date to the next known event of that kind (0 = that day); ex_date from the lake's"
             " corporate actions" + _ODOC),
    # INV-A item 2 (owner 12 Dec): the exchange's delivery figures per daily bar (app/screener/delivery.py) - research only
    Spec("DeliveryPct", "factor", NUM, "pct", (), cost=1.5, min_bars=1, needs=("delivery",), timeframes=("1d",),
         doc="delivery % of the bar's session from the exchange's full bhavcopy (NaN where not held); Daily only"),
    Spec("Trades", "factor", NUM, "count", (), cost=1.5, min_bars=1, needs=("delivery",), timeframes=("1d",),
         doc="number of trades in the bar's session from the exchange's full bhavcopy (NaN where not held); Daily only"),
    # FN2-a (part 2): Keltner channel, stochastic RSI, triangular MA and Ichimoku - per-bar series on closed bars, causal
    # (app/indicators; tests/test_fn2a2_indicators.py). Ichimoku's leading spans are the values computed `shift` bars
    # before (the cloud the chart draws over the bar), never a later bar's; the lagging span (a future close) is left out.
    # Span A's history need adds its three windows (window_sum): tenkan more than the max(tenkan, kijun) + shift it reads.
    Spec("KeltnerUpper", "factor", NUM, "price", (Arg("n", "window", 20, False), Arg("k", NUM, 2.0, False, literal_only=True)),
         doc="upper Keltner channel: EMA(close, n) + k x the n-bar EMA of the true range (TradingView ta.kc)"),
    Spec("KeltnerMid", "factor", NUM, "price", (Arg("n", "window", 20, False), Arg("k", NUM, 2.0, False, literal_only=True)),
         doc="middle Keltner line: EMA(close, n) (k does not change it)"),
    Spec("KeltnerLower", "factor", NUM, "price", (Arg("n", "window", 20, False), Arg("k", NUM, 2.0, False, literal_only=True)),
         doc="lower Keltner channel: EMA(close, n) - k x the n-bar EMA of the true range (TradingView ta.kc)"),
    Spec("StochRSI", "factor", NUM, "index", (Arg("n", "window", 14, False),), window_mult=2,
         doc="stochastic RSI %K (0-100), unsmoothed: 100 x (RSI(n) - its lowest over n bars) / (its highest - its lowest)"
             " (missing when the RSI did not move; SMA(StochRSI(n), 3) is the smoothed line; needs 2 x n bars)"),
    Spec("TMA", "factor", NUM, "same", (_X, _N), doc="triangular moving average of x over n bars: SMA(SMA(x, (n + 1) / 2), n / 2 + 1)"
                                                     " (whole halves), weights 1, 2, .., 2, 1"),
    Spec("IchimokuTenkan", "factor", NUM, "price", (Arg("n", "window", 9, False),),
         doc="Ichimoku conversion line (tenkan-sen): (highest high + lowest low) / 2 over n bars"),
    Spec("IchimokuKijun", "factor", NUM, "price", (Arg("n", "window", 26, False),),
         doc="Ichimoku base line (kijun-sen): (highest high + lowest low) / 2 over n bars"),
    Spec("IchimokuSpanA", "factor", NUM, "price", (Arg("tenkan", "window", 9, False), Arg("kijun", "window", 26, False),
                                                   Arg("shift", "window", 26, False)), window_sum=True,
         doc="Ichimoku leading span A: (tenkan line + kijun line) / 2 computed `shift` bars before - the cloud edge drawn over"
             " this bar (never a later bar's value)"),
    Spec("IchimokuSpanB", "factor", NUM, "price", (Arg("n", "window", 52, False), Arg("shift", "window", 26, False)), window_sum=True,
         doc="Ichimoku leading span B: (highest high + lowest low) / 2 over n bars, computed `shift` bars before - the cloud"
             " edge drawn over this bar (never a later bar's value)"),
    # M55 T5: the ported level gate (scan Then, app/price_action/level_gate) as a causal series - strategy template A1
    Spec("AreaGate", "filter", BOOL, None, (_SIDE,), kwargs=_GATE_KWARGS, cost=6.0, min_bars=1, min_sessions=_GATE_SESSIONS,
         timeframes=_GATE_TFS, doc=_GATE_DOC),
    Spec("AreaGateRef", "factor", NUM, "price", (Arg("what", STR, choices=("invalidation",)), _SIDE), kwargs=_GATE_KWARGS, cost=6.0,
         min_bars=1, min_sessions=_GATE_SESSIONS, timeframes=_GATE_TFS,
         doc="the level gate's invalidation on its entry candles (missing elsewhere): beyond the area's far edge (and the lowest"
             " low / highest high since the visit) by sl_buffer_mr median ranges - the same entries as AreaGate with the same"
             " settings"),
    # M97 PR-1 (flag sd_pack): the generic Supply & Demand zones as causal per-bar series (app/price_action/sd_zones.py)
    Spec("SDZoneDistancePct", "factor", NUM, "pct", (_SD_SIDE, Arg("state", STR, "any", False, choices=SD_STATES)), kwargs=SD_KWARGS,
         cost=4.0, min_bars=SD_MIN_BARS, flag=SD_FLAG, ordered_args=_SD_ORDER,
         doc="% distance from the close to the proximal line of the nearest live zone of that side and state (fresh / tested"
             " / any; a violated zone is never read): positive while the close is outside the zone, negative inside it;"
             " missing when there is none" + _SD_DOC),
    Spec("SDZoneEnter", "filter", BOOL, None, (_SD_SIDE,), kwargs=SD_KWARGS, cost=4.0, min_bars=SD_MIN_BARS, flag=SD_FLAG,
         ordered_args=_SD_ORDER,
         doc="true on the bar whose wick first touches the proximal line of a FRESH zone of that side (its first visit)" + _SD_DOC),
    Spec("SDZoneFormed", "filter", BOOL, None, (Arg("formation", STR, choices=SD_FORMATIONS),), kwargs=SD_KWARGS, cost=4.0,
         min_bars=SD_MIN_BARS, flag=SD_FLAG, ordered_args=_SD_ORDER,
         doc="true on the leg-out bar of a new zone of that formation (DBR / RBR demand, RBD / DBD supply; or demand / supply /"
             " any)" + _SD_DOC),
    Spec("SDZoneViolated", "filter", BOOL, None, (_SD_SIDE,), kwargs=SD_KWARGS, cost=4.0, min_bars=SD_MIN_BARS, flag=SD_FLAG,
         ordered_args=_SD_ORDER,
         doc="true on the bar whose close goes beyond the distal line of a zone of that side (the zone is then violated)" + _SD_DOC),
    Spec("SDZoneEdge", "factor", NUM, "price", (_SD_SIDE, Arg("line", STR, choices=("proximal", "distal"))), kwargs=SD_KWARGS,
         cost=4.0, min_bars=SD_MIN_BARS, flag=SD_FLAG, ordered_args=_SD_ORDER,
         doc="the proximal or distal line of the nearest FRESH zone of that side (for a stop or target the user sets); missing"
             " when there is none" + _SD_DOC),
    # M99 P1 (flag sd_pack): entry types, the score, compression and the higher-timeframe tag (app/price_action/sd_odds.py)
    Spec("SDZoneEntry", "filter", BOOL, None, (_SD_SIDE, Arg("entry", STR, "touch", False, choices=SD_ENTRY_TYPES)),
         kwargs=SD_ALL_KWARGS, cost=5.0, min_bars=SD_MIN_BARS, flag=SD_FLAG, ordered_args=_SD_ORDER,
         doc="true on an entry bar of a zone of that side: touch (the first touch of a fresh zone), confirm (the first candle"
             " in the zone's direction with a body of at least confirm_body_pct % closing back outside the near line, within"
             " confirm_bars candles of the first touch) or break_retest (the first return to a swap zone; needs swap=TRUE)"
             + _SD_DOC + _SD_ODDS_DOC),
    Spec("SDZoneEntryRef", "factor", NUM, "price", (_SD_SIDE, Arg("line", STR, choices=("proximal", "distal")),
                                                   Arg("entry", STR, "touch", False, choices=SD_ENTRY_TYPES)),
         kwargs=SD_ALL_KWARGS, cost=5.0, min_bars=SD_MIN_BARS, flag=SD_FLAG, ordered_args=_SD_ORDER,
         doc="on SDZoneEntry's bars, the entered zone's proximal or distal line (for the stop the user sets beyond it);"
             " missing elsewhere" + _SD_DOC + _SD_ODDS_DOC),
    Spec("SDZoneEntryScore", "factor", NUM, None, (_SD_SIDE, Arg("entry", STR, "touch", False, choices=SD_ENTRY_TYPES)),
         kwargs=SD_ALL_KWARGS, cost=5.0, min_bars=SD_MIN_BARS, flag=SD_FLAG, ordered_args=_SD_ORDER,
         doc="on SDZoneEntry's bars, the entered zone's odds score (0-100, information only); missing elsewhere" + _SD_DOC
             + _SD_ODDS_DOC),
    Spec("SDZoneScore", "factor", NUM, None, (_SD_SIDE, Arg("state", STR, "any", False, choices=SD_STATES)),
         kwargs=SD_ALL_KWARGS, cost=5.0, min_bars=SD_MIN_BARS, flag=SD_FLAG, ordered_args=_SD_ORDER,
         doc="the odds score (0-100, information only) of the nearest live zone of that side and state: the weighted parts"
             " fresh (1 / (1 + tests)), leg-out strength, time in the base, the higher-timeframe tag and compression; missing"
             " when there is none" + _SD_DOC + _SD_ODDS_DOC),
    Spec("SDZoneCompression", "filter", BOOL, None, (_SD_SIDE,), kwargs=SD_ALL_KWARGS, cost=5.0, min_bars=SD_MIN_BARS,
         flag=SD_FLAG, ordered_args=_SD_ORDER,
         doc="true on a bar that starts a visit of a live zone of that side after a compressed approach: of the comp_bars"
             " candles before it, at least comp_steps stepped towards the zone (higher lows into supply, lower highs into"
             " demand), none wider than comp_mult average ranges, none touching the zone" + _SD_DOC + _SD_ODDS_DOC),
    Spec("SDZoneHtfWith", "filter", BOOL, None, (_SD_SIDE, Arg("state", STR, "any", False, choices=SD_STATES)),
         kwargs=SD_ALL_KWARGS, cost=6.0, min_bars=SD_MIN_BARS, flag=SD_FLAG, ordered_args=_SD_ORDER,
         doc="true while the nearest live zone of that side and state overlaps a live zone of the same side on the higher"
             " timeframe htf (its closed candles only; the zones are never merged); false with htf none" + _SD_DOC + _SD_ODDS_DOC),
    # M99 B1-b (flag m99_primitives): Fibonacci levels of the confirmed swings and the nearest price cluster
    Spec("FibLevel", "factor", NUM, "price", (_FIB_KIND, _FIB_RATIO, _DEGREE), cost=3.0, min_bars=SWING_MIN_BARS,
         degree_min_bars=SWING_DEGREE_MIN_BARS, flag=M99_FLAG, doc="the Fibonacci level of `kind` at `ratio` (a $setting)" + _FIB_DOC),
    Spec("FibDistancePct", "factor", NUM, "pct", (_FIB_KIND, _FIB_RATIO, _DEGREE), cost=3.0, min_bars=SWING_MIN_BARS,
         degree_min_bars=SWING_DEGREE_MIN_BARS, flag=M99_FLAG,
         doc="(close - FibLevel(kind, ratio, degree)) / that level x 100: positive above the level" + _FIB_DOC),
    Spec("ClusterDistancePct", "factor", NUM, "pct", (Arg("band", NUM, None, True, literal_only=True, bounds=(0.0, 10.0)),
                                                      Arg("mode", STR, "pct", False, choices=CLUSTER_BAND_MODES), _DEGREE),
         cost=4.0, min_bars=SWING_MIN_BARS, degree_min_bars=SWING_DEGREE_MIN_BARS, flag=M99_FLAG,
         doc="(close - the centre of the nearest price cluster) / that centre x 100. The levels: the retracements of the last"
             " confirmed swing and of the swing before it, the extensions of the swing before from the latest pivot, the golden"
             " projections of the last swing (reference ratios) and the two latest swing prices; in price order a level joins"
             " a cluster when within `band` of its last member (mode pct: band % of that price; atr: band x ATR as known at the"
             " bar); two or more levels make a cluster. Missing where there is none (evidence, not a target)"),
    # M99 B1-a (flag m99_primitives): the per-bar classifier (app/price_action/bar_class.py)
    Spec("RelRange", "factor", NUM, "ratio", (_BC_N,), extra_bars=1, flag=M99_FLAG,
         doc="(high - low) / the mean (high - low) of the n bars before this one; missing until those bars exist" + _BC_DOC),
    Spec("SpreadClass", "classifier", CAT, None, (_BC_N,), kwargs=_bc_kwargs("SpreadClass"), extra_bars=1, flag=M99_FLAG,
         values=_bc_values("SPREAD_CLASSES"), ordered_args=_BC_ORDER,
         doc="NARROW (RelRange(n) below narrow) / WIDE (above wide) / ULTRA_WIDE (above ultra) / AVERAGE; a value on a limit takes"
             " the lower class; missing until n bars exist" + _BC_DOC),
    Spec("ClosePosition", "classifier", CAT, None, (), kwargs=_bc_kwargs("ClosePosition"), flag=M99_FLAG,
         values=_bc_values("CLOSE_POSITIONS"),
         doc="where the close sits in the bar's own range, (close - low) / (high - low): LOW (below part) / HIGH (above 1 - part)"
             " / MIDDLE (part 1/3: thirds); missing on a bar with no range" + _BC_DOC),
    Spec("BarDirection", "classifier", CAT, None, (), extra_bars=1, flag=M99_FLAG, values=_bc_values("DIRECTIONS"),
         doc="UP / DOWN / LEVEL: the close against the previous bar's close; missing on the first bar (closed bars)"),
    Spec("VolumeClass", "classifier", CAT, None, (_BC_N,), kwargs=_bc_kwargs("VolumeClass"), extra_bars=1, flag=M99_FLAG,
         values=_bc_values("VOLUME_CLASSES"), ordered_args=_BC_VORDER,
         doc="LOW (volume / the mean volume of the n bars before below low) / HIGH (above high) / ULTRA (above ultra) / AVERAGE;"
             " NO_VOLUME where the bar's volume is missing or 0 (an index without its future's volume); missing where the"
             " average cannot be read (a bar without volume data in the n bars before)" + _BC_DOC),
    # M99 P3 (flag vsa_pack): the volume spread detectors (app/price_action/vsa.py)
    Spec("VSA", "filter", BOOL, None, (Arg("name", STR, choices=_vsa_values("DETECTORS")),
                                       Arg("side", STR, "any", False, choices=_vsa_values("SIDE_CHOICES"))),
         kwargs=tuple(_vsa_arg(a, s) for a, s in VSA_KWARGS.items()), cost=3.0, min_bars=_vsa_min_bars(),
         window_mult=VSA_WINDOW_MULT, extra_bars=VSA_EXTRA_BARS, flag=VSA_FLAG, ordered_args=_VSA_ORDER,
         doc="the named volume spread reading on this bar - no_demand, no_supply, test, failed_test, up_thrust, reverse_up_thrust,"
             " stopping_volume, selling_climax, buying_climax, shake_out, falling_pressure, absorption, effort_vs_result -"
             " from the bar's spread, volume and close against the n bars before, with the structure before it (background"
             " on / off) and an optional next-bar confirmation; side any / strength / weakness. Missing where the bars have no"
             " volume data (closed bars; settings are reference values - edit before use)"),
    # M99 P4 (flag wyckoff_pack): the Wyckoff range reader (app/price_action/wyckoff.py)
    Spec("Wyckoff", "filter", BOOL, None, (Arg("name", STR, choices=_wyckoff_values("NAMES_ALL")),
                                           Arg("side", STR, "any", False, choices=_wyckoff_values("SIDE_CHOICES"))),
         kwargs=tuple(_wyckoff_arg(a, s) for a, s in WYCKOFF_KWARGS.items()), cost=4.0, min_bars=_wyckoff_min_bars(),
         window_mult=WYCKOFF_WINDOW_MULT, extra_bars=VSA_EXTRA_BARS, flag=WYCKOFF_FLAG, ordered_args=_VSA_ORDER,
         doc="the named Wyckoff range reading on this bar - events climax, ar, st, edge_test, shake (spring / upthrust after"
             " distribution), shake_test, last_point, break (sign of strength / weakness), back_up, heavy_back_up, failed_break,"
             " significant_bar (each on the bar it is confirmed); states phase_a .. phase_e, in_range; bias / bias_none (the"
             " structure's lean, read without volume) - side any / strength / weakness. Missing where the bars have no volume"
             " data (closed bars; settings are reference values - edit before use)"),
    Spec("WyckoffLevel", "factor", NUM, "price", (Arg("what", STR, choices=_wyckoff_values("LEVELS")),),
         kwargs=tuple(_wyckoff_arg(a, s) for a, s in WYCKOFF_KWARGS.items()), cost=4.0, min_bars=_wyckoff_min_bars(),
         window_mult=WYCKOFF_WINDOW_MULT, extra_bars=VSA_EXTRA_BARS, flag=WYCKOFF_FLAG, ordered_args=_VSA_ORDER,
         doc="a level of the current Wyckoff range on this bar - range_top / range_bottom (from the automatic reaction on),"
             " shake_extreme (Phase C: the shake's furthest price), break_base (Phase D / E: the furthest price back since the"
             " break began); missing where there is none (closed bars; settings are reference values - edit before use)"),
    # M99 P5 (flag fib_ew_pack): the Fibonacci + Elliott pack (app/price_action/fib_ew.py) - the readings and their levels
    Spec("FibEw", "filter", BOOL, None, (Arg("name", STR, choices=_fib_ew_values("NAMES")),
                                         Arg("side", STR, "any", False, choices=_fib_ew_values("SIDE_CHOICES"))),
         kwargs=_fib_ew_kwargs(), cost=4.0, min_bars=SWING_DEGREE_MIN_BARS[1], kwarg_degree_bars=(("degree", SWING_DEGREE_MIN_BARS),),
         flag=FIB_EW_FLAG, ordered_args=(("c_min", "c_max", False), ("w2_min", "w2_max", False)),
         doc="the named Fibonacci / wave reading on this bar (each on the bar it becomes known): zigzag_c_entry (after a zigzag's"
             " wave C went beyond the end of wave A, the first close back beyond the last smaller swing of C or the end of B),"
             " wave3_entry (in wave 2 of an impulse, the first close beyond the last smaller swing of wave 2 or the end of wave"
             " 1), cluster_touch (the open swing first reaches a cluster of Fibonacci levels from different swings),"
             " impulse_complete / diagonal_complete (the swing ending a counted fifth wave is confirmed and the hard rules"
             " hold), count_void (price went through the count's own limit) - side any / up / down. The wave count is an"
             " interpretation (closed bars; settings are reference values - edit before use)"),
    Spec("FibEwLevel", "factor", NUM, "price", (Arg("what", STR, choices=_fib_ew_values("LEVELS")),),
         kwargs=_fib_ew_kwargs(), cost=4.0, min_bars=SWING_DEGREE_MIN_BARS[1], kwarg_degree_bars=(("degree", SWING_DEGREE_MIN_BARS),),
         flag=FIB_EW_FLAG, ordered_args=(("c_min", "c_max", False), ("w2_min", "w2_max", False)),
         doc="a level of the Fibonacci / wave reading on this bar: invalidation (the count's own limit), zigzag_c_trigger /"
             " wave3_trigger (while a setup is watched), zigzag_c_void / wave3_void (on their signal bars: beyond it the idea"
             " is void), cluster_low / cluster_high (the nearest cluster ahead of the open swing) and thrust (a contracting"
             " triangle's thrust from the end of wave E - a projection, never a target); missing where there is none"),
    # M99 P6 (flag pa_pack): the price-action pattern pack (app/price_action/pa_pack.py) - the readings and their levels
    Spec("PricePattern", "filter", BOOL, None, (Arg("name", STR, choices=_pa_values("NAMES")),
                                                Arg("side", STR, "any", False, choices=_pa_values("SIDE_CHOICES"))),
         kwargs=_pa_kwargs(), cost=3.0, min_bars=SWING_DEGREE_MIN_BARS[0], kwarg_degree_bars=(("degree", SWING_DEGREE_MIN_BARS),),
         flag=PA_FLAG,
         doc="the named price pattern on this bar - fault / double / trap / climax (a swing extreme against the one before it),"
             " missing_link (the close through the line after a trend's end), baston (the return to the area after an"
             " acceleration and its pullback), trigger_candle (inside / outside / long-tail bar or a climax at a validated swing level),"
             " inside_bar, outside_bar, hammer (its mirror: the shooting star), two_bar_reversal, head_shoulders (the inverse"
             " as its mirror), cup_handle - side any / up / down (the way the pattern points; a description, not advice)." + _PA_DOC),
    Spec("PricePatternLevel", "factor", NUM, "price", (Arg("what", STR, choices=_pa_values("LEVELS")),),
         kwargs=_pa_kwargs(), cost=3.0, min_bars=SWING_DEGREE_MIN_BARS[0], kwarg_degree_bars=(("degree", SWING_DEGREE_MIN_BARS),),
         flag=PA_FLAG,
         doc="a level of the price patterns on this bar: missing_link_line / baston_zone_low / baston_zone_high / trigger_level"
             " / neckline / cup_rim (while a pattern is watched or on its signal bar), missing_link_void / baston_void /"
             " trigger_void / hs_void / cup_void (on the signal bar: beyond it the pattern's shape is broken) and"
             " hs_projection (the head's height from the break - a projection, never a target); missing where there is none."
             + _PA_DOC),
)}

ZONE_FUNCTIONS: Tuple[str, ...] = tuple(name for name, spec in FUNCTIONS.items() if spec.flag == ZONES_FLAG)
BREAKOUT_FUNCTIONS: Tuple[str, ...] = tuple(name for name, spec in FUNCTIONS.items() if spec.flag == BREAKOUT_FLAG)
BREAKOUT_BK3_FUNCTIONS: Tuple[str, ...] = tuple(name for name, spec in FUNCTIONS.items() if BREAKOUT_BK3_FLAG in spec.also_flags)
BREAKOUT_BK4_FUNCTIONS: Tuple[str, ...] = tuple(name for name, spec in FUNCTIONS.items() if BREAKOUT_BK4_FLAG in spec.also_flags)


# Z10-a (U3 G2): functions answered for the LAST bar only - the structure / pattern / zone filters, the option chain,
# reference data as of the run date and the cross-sectional ranks. Read as a series, their single answer would be
# repeated on every earlier bar, so a function that reads a history (READS_HISTORY) would count, average or compare
# today's answer as if it had held all along. The validator refuses that combination.
LAST_BAR_ONLY = frozenset(name for name, spec in FUNCTIONS.items() if not spec.timeframed and not spec.varargs)
READS_HISTORY = frozenset({"SMA", "EMA", "Max", "Min", "Count", "CountStreak", "CrossAbove", "CrossBelow", "PctChange", "ZScore", "Lag", "StDev",
                           "TMA", "SessionCount"})
AMW_FUNCTIONS: Tuple[str, ...] = tuple(name for name, spec in FUNCTIONS.items() if spec.flag == AMW_FLAG)
WAVE_FUNCTIONS: Tuple[str, ...] = tuple(name for name, spec in FUNCTIONS.items() if spec.flag == WAVES_FLAG)
SD_FUNCTIONS: tuple[str, ...] = tuple(name for name, spec in FUNCTIONS.items() if spec.flag == SD_FLAG)
M99_FUNCTIONS: tuple[str, ...] = tuple(name for name, spec in FUNCTIONS.items() if spec.flag == M99_FLAG)
VSA_FUNCTIONS: tuple[str, ...] = tuple(name for name, spec in FUNCTIONS.items() if spec.flag == VSA_FLAG)
WYCKOFF_FUNCTIONS: tuple[str, ...] = tuple(name for name, spec in FUNCTIONS.items() if spec.flag == WYCKOFF_FLAG)
FIB_EW_FUNCTIONS: tuple[str, ...] = tuple(name for name, spec in FUNCTIONS.items() if spec.flag == FIB_EW_FLAG)
FIB_EW_SETTINGS: tuple[str, ...] = tuple(a.name for a in FUNCTIONS["FibEw"].kwargs)     # M99 P5: the named settings
PA_FUNCTIONS: tuple[str, ...] = tuple(name for name, spec in FUNCTIONS.items() if spec.flag == PA_FLAG)
PA_SETTINGS: tuple[str, ...] = tuple(a.name for a in FUNCTIONS["PricePattern"].kwargs)        # M99 P6: the named settings
INTRADAY_FUNCTIONS: tuple[str, ...] = tuple(name for name, spec in FUNCTIONS.items() if INTRADAY_FLAG in spec.also_flags)
PREOPEN_FUNCTIONS: tuple[str, ...] = ("PreOpenHigh", "PreOpenLow", "PreOpenVolume")


def describe_spec(spec: Spec) -> Dict[str, object]:
    """One registry entry as data (wave templates R7: the registry endpoint shows RetestEntry without its wave choices
    while `screener_waves` is off - app/screener/waves.py `hide`)."""
    out: Dict[str, object] = {"kind": spec.kind, "returns": spec.returns, "unit": spec.unit, "args": [a.name for a in spec.args],
                              "choices": {a.name: list(a.choices) for a in spec.args if a.choices}, "values": list(spec.values),
                              "defaults": {a.name: a.default for a in spec.args if a.default is not None},
                              "types": {a.name: a.type for a in spec.args}, "cross_sectional": spec.cross_sectional,
                              "literal": [a.name for a in spec.args if a.literal_only],
                              "kwargs": [a.name for a in spec.kwargs], "varargs": spec.varargs, "timeframed": spec.timeframed,
                              "field": spec.name in FIELDS, "needs": list(spec.needs), "doc": spec.doc}
    if spec.timeframes:                                              # U6 BK2: only the entries limited to some timeframes
        out["timeframes"] = list(spec.timeframes)
    if any(a.pattern for a in spec.args):                            # AMW-3: only the entries with a text form (TimeOfDay)
        out["patterns"] = {a.name: a.pattern for a in spec.args if a.pattern}
    return out


def describe() -> Dict[str, Dict[str, object]]:
    """The registry as data (for the builder's palette and the docs page)."""
    return {spec.name: describe_spec(spec) for spec in (*FIELDS.values(), *FUNCTIONS.values())}


__all__ = ["FIELDS", "FUNCTIONS", "LAST_BAR_ONLY", "READS_HISTORY", "Spec", "Arg", "describe", "BREAKOUT_FUNCTIONS", "BREAKOUT_FLAG", "ZONE_FUNCTIONS",
           "BREAKOUT_BK3_FLAG", "BREAKOUT_BK3_FUNCTIONS", "M99_FLAG", "M99_FUNCTIONS", "BREAKOUT_BK4_FLAG", "BREAKOUT_BK4_FUNCTIONS", "INTRADAY_FLAG", "INTRADAY_FUNCTIONS", "PREOPEN_FUNCTIONS", "PATTERN_SHAPE_DOC",
           "PATTERN_SHAPE_KWARGS",
           "ZONES_FLAG", "MAX_WINDOW", "AMW_FLAG", "AMW_FUNCTIONS", "PATTERN_NAMES_V2", "NEUTRAL_PATTERNS", "CONFIRM_STATES",
           "PATTERN_NAMES", "SWING_DEGREES", "NUM", "BOOL", "CAT", "STR", "WAVES_FLAG", "WAVE_FUNCTIONS", "WAVE_DEGREE_CHOICES",
           "RETEST_WAVE_OF", "RETEST_OF_CHOICES", "RETEST_REF_OF", "RETEST_REF_WHATS", "RETEST_DOC", "describe_spec",
           "SD_FLAG", "SD_FUNCTIONS", "SD_KWARGS", "SD_SIDES", "SD_STATES", "SD_FORMATIONS",
           "SD_ODDS_KWARGS", "SD_ALL_KWARGS", "SD_HTF_CHOICES", "SD_ENTRY_TYPES",
           "BAR_CLASS_KWARGS", "VSA_FLAG", "VSA_FUNCTIONS", "VSA_KWARGS",
           "WYCKOFF_FLAG", "WYCKOFF_FUNCTIONS", "WYCKOFF_KWARGS",
           "PA_FLAG", "PA_FUNCTIONS", "PA_SETTINGS",
           "FIB_EW_FLAG", "FIB_EW_FUNCTIONS", "FIB_EW_SETTINGS"]
