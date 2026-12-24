"""M66 EN-1: the typed interface between AiAlgoDesk and the signal engine of the private package.

Generic by design: the names say what a value IS (a bar, an area, a swing, a signal), never how the engine decides.
The engine's rules, numbers and vocabulary stay in the private package (see loader.py); this file holds none of them.

Direction of the data:

    AiAlgoDesk  --EngineRequest-->  engine.read()  --EngineResult-->  AiAlgoDesk

Rules every value here follows (CLAUDE.md sections 3-5):
- Closed bars only, oldest first; a bar that is still running is never handed in. Times are timezone-aware.
- Missing data stays missing (`None`), it is never substituted (a zero volume is a real zero). The engine reports
  what it lacked in `EngineResult.data_problems`.
- No order field anywhere: no lots, quantity, order type, target or exit. Those come only from the user's own
  deployment settings. Nothing here places, blocks or changes an order (ADR-0004 / ADR-0006).
- No free text from the engine reaches a screen: the card is token ids (`app.signals.language.SignalStructure`) that
  AiAlgoDesk turns into words with `format_signal`; a token without a public phrase is refused there.
- A single price is never shown in signal text. `Signal.invalidation` is an internal reference only.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Any, Literal, Optional, Protocol, runtime_checkable

from app.chart_analyze.contract import AREA_SIDES, SWING_LABELS, TREND_SIDES
from app.signals.language import SignalStructure

# The interface number. The package states the number it implements (`TradeEngineProvider.interface`); the loader
# accepts only this one. A change here is a public PR that keeps the previous number working until the package follows.
# M75 W-3 added optional fields only (Area.tests, EngineResult.trends / events / divergences, all empty by default), so a
# package that does not fill them still follows interface 1 and the number stays.
INTERFACE_VERSION = 1

AreaSide = Literal["buyer", "seller"]
SwingLabel = Literal["HH", "HL", "LH", "LL"]
TrendSide = Literal["up", "down", "sideways", "unclear"]
STRUCTURE_EVENT_KINDS = ("BOS", "CHOCH")


class ContractViolation(ValueError):
    """A value that breaks the interface (raised while building it; the loader treats it as 'no result')."""


def _aware(value: datetime, what: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ContractViolation(f"{what} must be timezone-aware")


# --- inputs ----------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Bar:
    """One closed bar.

    start / end: the bar's open time and close time (timezone-aware; AiAlgoDesk passes India time).
    open / high / low / close: the bar's prices.
    volume: the bar's own traded volume; None when the source has none (an index has none of its own).
    closing_auction: True when the bar lies in the exchange's closing-auction stretch; None when AiAlgoDesk did not mark it
        (the engine may then mark it itself from the bar times and the calendar).
    extended_session: for a daily bar - True when its range includes the closing-auction stretch; None = not marked.
    """
    start: datetime
    end: datetime
    open: float
    high: float
    low: float
    close: float
    volume: Optional[float] = None
    closing_auction: Optional[bool] = None
    extended_session: Optional[bool] = None

    def __post_init__(self) -> None:
        _aware(self.start, "Bar.start")
        _aware(self.end, "Bar.end")
        if self.end <= self.start:
            raise ContractViolation("Bar.end must be after Bar.start")
        if not (self.low <= min(self.open, self.close) and max(self.open, self.close) <= self.high):
            raise ContractViolation("Bar prices must satisfy low <= open, close <= high")


@dataclass(frozen=True)
class Frame:
    """The closed bars of one timeframe, oldest first.

    timeframe: AiAlgoDesk's timeframe key ("5m", "15m", "1h", "1d", ...).
    bars: the bars, oldest first, each starting after the previous one.
    futures_volume: for an index only - the near-month future's volume on the same bar times, one value per bar
        (None for a bar the source does not have; never filled with a guess). None = no futures volume was handed in.
    """
    timeframe: str
    bars: tuple[Bar, ...]
    futures_volume: Optional[tuple[Optional[float], ...]] = None

    def __post_init__(self) -> None:
        for earlier, later in zip(self.bars, self.bars[1:]):
            if later.start <= earlier.start:
                raise ContractViolation(f"Frame {self.timeframe}: bars must be oldest first, without repeats")
        if self.futures_volume is not None and len(self.futures_volume) != len(self.bars):
            raise ContractViolation(f"Frame {self.timeframe}: futures_volume needs one value per bar")


@dataclass(frozen=True)
class EarlyClose:
    """A trading day that closes before the regular close time."""
    day: date
    close: time


@dataclass(frozen=True)
class MarketCalendar:
    """The exchange calendar the bars come from (operational data, not a reading rule).

    timezone: the IANA name of the exchange's time zone.
    regular_open / regular_close: the regular session's open and close time.
    holidays: the exchange holidays in the window of the bars.
    early_closes: the days in the window that close early, with their close time.
    """
    timezone: str
    regular_open: time
    regular_close: time
    holidays: tuple[date, ...] = ()
    early_closes: tuple[EarlyClose, ...] = ()


@dataclass(frozen=True)
class EngineRequest:
    """One read of one instrument as of the close of its last closed bar.

    symbol: AiAlgoDesk's instrument key; the engine never fetches data itself.
    as_of: the close time of the last closed bar of the signal timeframe; no bar handed in ends after it.
    frames: {timeframe: Frame} for every timeframe the engine asks for (`TradeEngineProvider.timeframes`).
    calendar: the exchange calendar of the window.
    settings: the user's own settings for his engine deployment, name -> value (validated by the package).
    """
    symbol: str
    as_of: datetime
    frames: Mapping[str, Frame]
    calendar: MarketCalendar
    settings: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _aware(self.as_of, "EngineRequest.as_of")
        for key, frame in self.frames.items():
            if key != frame.timeframe:
                raise ContractViolation(f"frames[{key!r}] holds a {frame.timeframe!r} frame")
            if frame.bars and frame.bars[-1].end > self.as_of:
                raise ContractViolation(f"Frame {key}: a bar ends after as_of (only closed bars may be handed in)")


# --- outputs ---------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class PriceRange:
    """A price band: low <= high (an area's edges, an entry zone)."""
    low: float
    high: float

    def __post_init__(self) -> None:
        if self.low > self.high:
            raise ContractViolation("PriceRange.low must not exceed PriceRange.high")


@dataclass(frozen=True)
class Area:
    """A price area the engine tracks.

    area_id: a stable id of the area within one result (signals refer to it).
    side: "buyer" or "seller" (`app.chart_analyze.contract.AREA_SIDES`).
    state: the area's state as a token id of the package (AiAlgoDesk shows only states it has a public phrase for).
    band: the area's edges.
    timeframe: the timeframe the area belongs to.
    formed_at: the close time of the bar the area was formed on.
    tests: optional (M75 W-3) - how many times price came back to the area; None = not given.
    """
    area_id: str
    side: AreaSide
    state: str
    band: PriceRange
    timeframe: str
    formed_at: datetime
    tests: int | None = None

    def __post_init__(self) -> None:
        if self.side not in AREA_SIDES:
            raise ContractViolation(f"Area.side must be one of {AREA_SIDES}")
        _aware(self.formed_at, "Area.formed_at")
        if self.tests is not None and (isinstance(self.tests, bool) or not isinstance(self.tests, int) or self.tests < 0):
            raise ContractViolation("Area.tests must be a whole number >= 0 or None")


@dataclass(frozen=True)
class Swing:
    """A swing point: its label (`SWING_LABELS`), the bar it is on, its price and timeframe."""
    label: SwingLabel
    at: datetime
    price: float
    timeframe: str

    def __post_init__(self) -> None:
        if self.label not in SWING_LABELS:
            raise ContractViolation(f"Swing.label must be one of {SWING_LABELS}")
        _aware(self.at, "Swing.at")


@dataclass(frozen=True)
class HigherTimeframeSide:
    """The side of the higher timeframe the engine reads (`TREND_SIDES`), and that timeframe."""
    side: TrendSide
    timeframe: str

    def __post_init__(self) -> None:
        if self.side not in TREND_SIDES:
            raise ContractViolation(f"HigherTimeframeSide.side must be one of {TREND_SIDES}")


@dataclass(frozen=True)
class TimeframeTrend:
    """Optional (M75 W-3): the trend side (`TREND_SIDES`) the engine reads on one timeframe."""
    side: TrendSide
    timeframe: str

    def __post_init__(self) -> None:
        if self.side not in TREND_SIDES:
            raise ContractViolation(f"TimeframeTrend.side must be one of {TREND_SIDES}")


@dataclass(frozen=True)
class StructureEvent:
    """Optional (M75 W-3): a break of structure ("BOS") or change of character ("CHOCH") on a timeframe: its direction,
    the close time of the bar that confirmed it and the level it broke."""
    kind: Literal["BOS", "CHOCH"]
    direction: Literal["up", "down"]
    at: datetime
    level: float
    timeframe: str

    def __post_init__(self) -> None:
        if self.kind not in STRUCTURE_EVENT_KINDS:
            raise ContractViolation(f"StructureEvent.kind must be one of {STRUCTURE_EVENT_KINDS}")
        if self.direction not in ("up", "down"):
            raise ContractViolation("StructureEvent.direction must be 'up' or 'down'")
        _aware(self.at, "StructureEvent.at")


@dataclass(frozen=True)
class Divergence:
    """Optional (M75 W-3): an RSI divergence between two swings on a timeframe - the side it favours ("buyer" /
    "seller"), and each swing's bar time and price."""
    side: AreaSide
    timeframe: str
    first_at: datetime
    first_price: float
    second_at: datetime
    second_price: float

    def __post_init__(self) -> None:
        if self.side not in AREA_SIDES:
            raise ContractViolation(f"Divergence.side must be one of {AREA_SIDES}")
        _aware(self.first_at, "Divergence.first_at")
        _aware(self.second_at, "Divergence.second_at")
        if self.second_at < self.first_at:
            raise ContractViolation("Divergence.second_at must not be before first_at")


# AMW-BOT A3 (optional, interface 1 unchanged): what the engine draws on a chart. Generic shapes only; the concept key says
# what a shape IS (AiAlgoDesk maps it to a colour token), never how the engine found it.
DRAW_CONCEPTS = ("wave", "wave_alt", "fib", "channel", "triangle", "setup", "zone_demand", "zone_supply", "structure",
                 "trade_entry", "trade_stop", "trade_target", "divergence")
DRAW_KINDS = ("polyline", "line", "box", "level", "label", "marker")
DRAW_STYLES = ("solid", "dashed", "light")


@dataclass(frozen=True)
class DrawPoint:
    """One anchor of a drawing: the close time of a bar (or a projected time) and a price."""
    at: datetime
    price: float

    def __post_init__(self) -> None:
        _aware(self.at, "DrawPoint.at")


@dataclass(frozen=True)
class Drawable:
    """Optional (AMW-BOT A3): one shape the engine draws on its own chart.

    concept: one of DRAW_CONCEPTS (AiAlgoDesk's colour token per concept); kind: one of DRAW_KINDS - "polyline" / "line" join
    the points, "box" spans points[0] (left, one price) to points[1] (right, the other price), "level" is a horizontal
    line from points[0] to points[-1] at points[0].price, "label" / "marker" sit on points[0].
    timeframe: the timeframe the shape belongs to. label: a short structure label (e.g. a wave number); a provisional
    one ends with "?". style: "solid" observed, "dashed" projected, "light" faded. light_from: for a polyline, the
    segment index from which it is drawn light (a projection beyond the last observed point).
    """
    concept: str
    kind: str
    timeframe: str
    points: tuple[DrawPoint, ...]
    label: str | None = None
    style: str = "solid"
    light_from: int | None = None

    def __post_init__(self) -> None:
        if self.concept not in DRAW_CONCEPTS:
            raise ContractViolation(f"Drawable.concept must be one of {DRAW_CONCEPTS}")
        if self.kind not in DRAW_KINDS:
            raise ContractViolation(f"Drawable.kind must be one of {DRAW_KINDS}")
        if self.style not in DRAW_STYLES:
            raise ContractViolation(f"Drawable.style must be one of {DRAW_STYLES}")
        need = 2 if self.kind in ("polyline", "line", "box") else 1
        if len(self.points) < need:
            raise ContractViolation(f"Drawable of kind {self.kind} needs at least {need} point(s)")
        if self.light_from is not None and not 0 <= self.light_from < max(len(self.points) - 1, 1):
            raise ContractViolation("Drawable.light_from must index a segment")


# AMW P13 (optional, interface 1 unchanged): the engine's reading of one timeframe's chart - the count it draws, the
# levels that decide it and the important highs / lows. Plain values only; AiAlgoDesk draws them, it never computes its own.
READING_STATUSES = ("PRIMARY", "AMBIGUOUS", "NONE", "UNVERIFIED")   # G0 round 3: a count drawn but not checked
READING_TRENDS = ("up", "down", "range")   # G0 round 4 fix 1: "range" when the larger structures are corrective
LARGER_DIRECTIONS = ("up", "down")
WAVE_STATES = ("forming", "complete", "complete_or_extending")
READING_REASONS = ("margin", "inval_side", "trend_mismatch", "target_passed", "complete_or_extending", "no_invalidation",
                   "inval_crossed", "y_not_beyond_w",          # G0 round 2b: a W-X-Y whose Y has not passed W
                   "origin_not_visible", "leg_unchecked", "leg_subdivision",   # G0 round 3 fixes 2 and 3
                   "largest_unresolved",                       # G0 round 4 fix 2: the largest structure has a leg unread
                   "new_move_corrective", "new_move_unreadable",   # G0 round 6 fix 3: the new move's form (Q1 check)
                   "trend_disagree")   # G0 round 7 F4: the larger EW structure and the price structure differ (Q112)
READING_AREA_SIDES = ("demand", "supply")   # G0 round 3 fix 4: the action area on the trend side only
NEXT_NOTES = ("passed", "none")             # G0 round 2b fix 5: why there is no next level (every projection passed / none)
# 0 = the larger structure, 1 = the forming leg; TG-GRADE (order 14): 2 = the legs of each degree-1 leg (15m), 3 = the
# forming leaf's legs (5m) - one count tree, one pivot set across the timeframes
COUNT_DEGREES = (0, 1, 2, 3)
MAX_LABEL_CHARS = 18
MAX_NEXT_LEVELS = 2
MAX_KEY_POINTS = 2
MAX_UNRESOLVED_LEGS = 5                     # G0 round 4 fix 2: the unresolved legs named in Details
MAX_LEG_NOTE_CHARS = 60
# AMW-PARITY: the reading's pending text carries the plan's READY / WAIT words with each missing step (the engine's own
# words, e.g. "Trend: ...; WAIT: no area; ...", 161 characters on the 15 Dec read). At 80 every such reading was refused
# whole (labels, levels and area lost with it).
MAX_PENDING_CHARS = 240
MAX_REVIEW_NOTE_CHARS = 160      # AMW-SELFREVIEW: "Review: PASS" / "Review: FIX - <what was fixed>"
MAX_COUNT_NOTE_CHARS = 280       # ENG-COUNT: "Count: <the drawn count's rule check> · removed: ... · forming wave: ..."
MAX_MOVE_LEGS = 5                          # G0 round 5 fix 2: the new move's legs named in Details
MAX_MOVE_POINTS = 6                        # G0 round 6 fix 2: the new move's pivots drawn on the chart
# AMW-MAP (owner: "S/R and trend lines must be drawn"; "which label, which step" must be clear): the count's inner
# (sub-wave) and provisional labels, the support / resistance levels, the trend lines and the step-by-step trade map.
LABEL_KINDS = ("inner", "provisional")     # None: an ordinary count label
SR_KINDS = ("support", "resistance")
TREND_LINE_KINDS = ("up", "down", "channel_upper", "channel_lower")
TRADE_STEPS = ("Trend", "Wave", "Side", "Area", "Weakening", "Commitment", "Decision")
MAX_SR_LEVELS = 3
MAX_TREND_LINES = 4
MAX_TRADE_STEPS = len(TRADE_STEPS)
MAX_TRADE_STEP_CHARS = 120
MAX_SR_NOTE_CHARS = 40
# AMW-CHECK (owner DECISIONS CHK-Q1..Q3): every read carries its checklist C1-C28 (pass / fail / not applicable, one line of
# evidence each) and plan B - the counter-trend plan from book setups only, READY / WAIT on its own, never mixed with plan A.
CHECK_STATES = ("pass", "fail", "na")
CHECK_ID = re.compile(r"^C[1-9][0-9]?$")
MAX_CHECKLIST_ITEMS = 28
MAX_CHECK_TEXT_CHARS = 160
PLAN_B_STATES = ("READY", "WAIT")
MAX_PLAN_B_PROJECTIONS = 3
MAX_PLAN_B_MISSING = len(TRADE_STEPS)
# TG-GRADE (owner order 14): the count as one tree line, the 15m plan of record (area of record, state, trigger, entry,
# SL, T1-T3 with their formula and points - information, never an order), the option block, the review and the settings
# used (provisional when the owner gave none); each chart's nearest fresh zone a side.
GRADE_STATES = ("WATCH", "ARMED", "READY", "IN TRADE", "DONE", "VOID")
GRADE_VERDICTS = ("trade", "context, not a trade")
GRADE_TARGET_NAMES = ("T1", "T2", "T3")
GRADE_ZONE_KINDS = ("demand", "supply")
GRADE_ZONE_STRENGTHS = ("strong", "weaker")
MAX_TREE_LINE_CHARS = 200
MAX_GRADE_TEXT_CHARS = 160
MAX_GRADE_SETTINGS = 14
MAX_GRADE_REVIEW_ITEMS = 6
MAX_GRADE_ZONES = 2
MAX_PIVOT_ID_CHARS = 12


def _price(value: Any, what: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value in (float("inf"), float("-inf")):
        raise ContractViolation(f"{what} must be a finite number")


def _short(value: Any, what: str, size: int = MAX_LABEL_CHARS) -> None:
    if not isinstance(value, str) or not value.strip() or len(value) > size:
        raise ContractViolation(f"{what} must be a non-empty text of at most {size} characters")


@dataclass(frozen=True)
class CountLabel:
    """One label of the count at a pivot: its bar time, price, text (e.g. "C", "(B)") and degree (COUNT_DEGREES)."""
    at: datetime
    price: float
    label: str
    degree: int
    # REV-DRAW (owner 16 Dec): a degree-1 label on the same bar as a degree-0 label is written beside that label (its
    # text); the engine's self-review sets it so neither label is dropped. None: drawn on its own.
    beside: str | None = None
    # AMW-MAP: None | "inner" (a sub-wave label of a completed leg) | "provisional" (e.g. "1?" after a last wave that may
    # be complete or still extending) - LABEL_KINDS.
    kind: str | None = None
    # TG-GRADE: the pivot this label sits on ("p12"); the same id on every chart = the same turn (one pivot set)
    pivot_id: str | None = None

    def __post_init__(self) -> None:
        _aware(self.at, "CountLabel.at")
        if self.pivot_id is not None:
            _short(self.pivot_id, "CountLabel.pivot_id", MAX_PIVOT_ID_CHARS)
        if self.kind is not None and self.kind not in LABEL_KINDS:
            raise ContractViolation(f"CountLabel.kind must be one of {LABEL_KINDS} or None")
        _price(self.price, "CountLabel.price")
        _short(self.label, "CountLabel.label")
        if self.beside is not None:
            _short(self.beside, "CountLabel.beside")
        if isinstance(self.degree, bool) or self.degree not in COUNT_DEGREES:
            raise ContractViolation(f"CountLabel.degree must be one of {COUNT_DEGREES}")


@dataclass(frozen=True)
class KeyPoint:
    """One important high or low of the current structure: its bar time and price."""
    at: datetime
    price: float

    def __post_init__(self) -> None:
        _aware(self.at, "KeyPoint.at")
        _price(self.price, "KeyPoint.price")


def _count(value: Any, what: str, least: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < least:
        raise ContractViolation(f"{what} must be a whole number of at least {least}")


@dataclass(frozen=True)
class SRLevel:
    """AMW-MAP: one support / resistance level (SR_KINDS) at a price, and how many times price touched it (>= 1).
    note: AMW-CHECK - optional short words on the level ("was resistance", "with the area")."""
    kind: str
    price: float
    touches: int
    note: str | None = None

    def __post_init__(self) -> None:
        if self.kind not in SR_KINDS:
            raise ContractViolation(f"SRLevel.kind must be one of {SR_KINDS}")
        _price(self.price, "SRLevel.price")
        _count(self.touches, "SRLevel.touches", 1)
        if self.note is not None:
            _short(self.note, "SRLevel.note", MAX_SR_NOTE_CHARS)


@dataclass(frozen=True)
class TrendLine:
    """AMW-MAP: one trend line (TREND_LINE_KINDS) through two points (bar time, price), drawn extended to the right edge.
    touches: how many pivots it touches (>= 1; a channel's parallel line may have one). valid: the engine's word (3+
    touches) - a valid line is drawn solid, a tentative one dashed."""
    kind: str
    at1: datetime
    price1: float
    at2: datetime
    price2: float
    touches: int
    valid: bool

    def __post_init__(self) -> None:
        if self.kind not in TREND_LINE_KINDS:
            raise ContractViolation(f"TrendLine.kind must be one of {TREND_LINE_KINDS}")
        _aware(self.at1, "TrendLine.at1")
        _aware(self.at2, "TrendLine.at2")
        if not self.at1 < self.at2:
            raise ContractViolation("TrendLine.at1 must be before at2")
        _price(self.price1, "TrendLine.price1")
        _price(self.price2, "TrendLine.price2")
        _count(self.touches, "TrendLine.touches", 1)
        if not isinstance(self.valid, bool):
            raise ContractViolation("TrendLine.valid must be true or false")


@dataclass(frozen=True)
class TradeStep:
    """AMW-MAP: one step of the trade map (TRADE_STEPS, in that order): met (True), not met (False) or not decided yet
    (None), with one line of structure words."""
    step: str
    ok: bool | None
    text: str

    def __post_init__(self) -> None:
        if self.step not in TRADE_STEPS:
            raise ContractViolation(f"TradeStep.step must be one of {TRADE_STEPS}")
        if self.ok is not None and not isinstance(self.ok, bool):
            raise ContractViolation("TradeStep.ok must be true, false or None")
        _short(self.text, "TradeStep.text", MAX_TRADE_STEP_CHARS)


@dataclass(frozen=True)
class ChecklistItem:
    """AMW-CHECK: one item of the engine's checklist ("C1".."C28"): passed, failed or not applicable (CHECK_STATES), with
    one line of evidence."""
    id: str
    state: str
    text: str

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not CHECK_ID.match(self.id):
            raise ContractViolation('ChecklistItem.id must be "C1".."C99"')
        if self.state not in CHECK_STATES:
            raise ContractViolation(f"ChecklistItem.state must be one of {CHECK_STATES}")
        _short(self.text, "ChecklistItem.text", MAX_CHECK_TEXT_CHARS)


@dataclass(frozen=True)
class PlanB:
    """AMW-CHECK: plan B - the counter-trend plan from a book setup (its id, e.g. "S6"), on its own READY / WAIT line
    (PLAN_B_STATES), never mixed with plan A. side: the direction it reads ("up" / "down"). trigger / invalidation: its
    levels (None when not known yet). projections: at most MAX_PLAN_B_PROJECTIONS levels. missing: the steps it still
    waits for, in short plain words."""
    setup: str
    side: str
    state: str
    trigger: float | None = None
    invalidation: float | None = None
    projections: tuple[float, ...] = ()
    missing: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _short(self.setup, "PlanB.setup", 12)
        if self.side not in LARGER_DIRECTIONS:
            raise ContractViolation(f"PlanB.side must be one of {LARGER_DIRECTIONS}")
        if self.state not in PLAN_B_STATES:
            raise ContractViolation(f"PlanB.state must be one of {PLAN_B_STATES}")
        for name in ("trigger", "invalidation"):
            if getattr(self, name) is not None:
                _price(getattr(self, name), f"PlanB.{name}")
        if len(self.projections) > MAX_PLAN_B_PROJECTIONS:
            raise ContractViolation(f"PlanB.projections holds at most {MAX_PLAN_B_PROJECTIONS} levels")
        for v in self.projections:
            _price(v, "PlanB.projections")
        if len(self.missing) > MAX_PLAN_B_MISSING:
            raise ContractViolation(f"PlanB.missing holds at most {MAX_PLAN_B_MISSING} notes")
        for note in self.missing:
            _short(note, "PlanB.missing", MAX_LEG_NOTE_CHARS)


def _opt_price(obj: Any, names: tuple[str, ...], what: str) -> None:
    for name in names:
        if getattr(obj, name) is not None:
            _price(getattr(obj, name), f"{what}.{name}")


@dataclass(frozen=True)
class GradeTarget:
    """TG-GRADE D6: one projection ahead of the plan - its name (GRADE_TARGET_NAMES), book formula ("5 = 1"), price
    and points from the entry (None before an entry price exists). Information only."""
    name: str
    formula: str
    price: float
    points: float | None = None

    def __post_init__(self) -> None:
        if self.name not in GRADE_TARGET_NAMES:
            raise ContractViolation(f"GradeTarget.name must be one of {GRADE_TARGET_NAMES}")
        _short(self.formula, "GradeTarget.formula", 40)
        _opt_price(self, ("price", "points"), "GradeTarget")


@dataclass(frozen=True)
class GradeSetting:
    """TG-GRADE section 2: one owner setting the read used - its name, value as text ("" = not given) and whether the
    value is provisional (the owner has not set it)."""
    name: str
    value: str
    provisional: bool = False

    def __post_init__(self) -> None:
        _short(self.name, "GradeSetting.name", 40)
        if not isinstance(self.value, str) or len(self.value) > 80:
            raise ContractViolation("GradeSetting.value must be a text of at most 80 characters")
        if not isinstance(self.provisional, bool):
            raise ContractViolation("GradeSetting.provisional must be true or false")


@dataclass(frozen=True)
class GradeZone:
    """TG-GRADE C1: this chart's nearest fresh zone on one side - demand / supply, its range and strength."""
    kind: str
    low: float
    high: float
    strength: str

    def __post_init__(self) -> None:
        if self.kind not in GRADE_ZONE_KINDS:
            raise ContractViolation(f"GradeZone.kind must be one of {GRADE_ZONE_KINDS}")
        if self.strength not in GRADE_ZONE_STRENGTHS:
            raise ContractViolation(f"GradeZone.strength must be one of {GRADE_ZONE_STRENGTHS}")
        _opt_price(self, ("low", "high"), "GradeZone")
        if not self.low <= self.high:
            raise ContractViolation("GradeZone.low must not be above high")


@dataclass(frozen=True)
class GradePlan:
    """TG-GRADE (order 14, stage D): the plan of record on the decision chart. side up / down; state GRADE_STATES;
    the area of record (from the forming correction, with the measurements that meet there) and the context area (the
    larger chart's area); trigger (price + rule; planned = drawn dashed until it is real), the entry rule, SL (price +
    points), the level that voids the count; T1-T3; R of T1 (information); the horizon verdict; the option block
    (structure + strikes; credit only with a chain); the missing steps; the review result; the settings used."""
    side: str
    state: str
    area_low: float | None = None
    area_high: float | None = None
    area_line: str | None = None
    context_low: float | None = None
    context_high: float | None = None
    context_timeframe: str | None = None
    trigger_price: float | None = None
    trigger_rule: str | None = None
    trigger_planned: bool = True
    entry_rule: str | None = None
    entry_price: float | None = None
    sl_price: float | None = None
    sl_points: float | None = None
    invalid: float | None = None
    targets: tuple[GradeTarget, ...] = ()
    r_multiple: float | None = None
    horizon_verdict: str | None = None
    horizon_reason: str | None = None
    option_structure: str | None = None
    option_sold_strike: float | None = None
    option_bought_strike: float | None = None
    option_note: str | None = None
    confluence: str | None = None
    missing: tuple[str, ...] = ()
    review_result: str | None = None
    review_items: tuple[str, ...] = ()
    settings: tuple[GradeSetting, ...] = ()
    # B7 / B8: the plan's cases in one line each (e.g. "complete at its low so far ...: T1 ... - 5 = 1", "deeper ...")
    cases: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if len(self.cases) > 2:
            raise ContractViolation("GradePlan.cases holds at most 2 notes")
        for note in self.cases:
            _short(note, "GradePlan.cases", MAX_GRADE_TEXT_CHARS)
        if self.side not in LARGER_DIRECTIONS:
            raise ContractViolation(f"GradePlan.side must be one of {LARGER_DIRECTIONS}")
        if self.state not in GRADE_STATES:
            raise ContractViolation(f"GradePlan.state must be one of {GRADE_STATES}")
        _opt_price(self, ("area_low", "area_high", "context_low", "context_high", "trigger_price", "entry_price",
                          "sl_price", "sl_points", "invalid", "r_multiple", "option_sold_strike",
                          "option_bought_strike"), "GradePlan")
        for lo, hi in (("area_low", "area_high"), ("context_low", "context_high")):
            a, b = getattr(self, lo), getattr(self, hi)
            if (a is None) != (b is None) or (a is not None and not a <= b):
                raise ContractViolation(f"GradePlan.{lo} and {hi} come together, low first")
        if self.horizon_verdict is not None and self.horizon_verdict not in GRADE_VERDICTS:
            raise ContractViolation(f"GradePlan.horizon_verdict must be one of {GRADE_VERDICTS} or None")
        if not isinstance(self.trigger_planned, bool):
            raise ContractViolation("GradePlan.trigger_planned must be true or false")
        if self.context_timeframe is not None:
            _short(self.context_timeframe, "GradePlan.context_timeframe", 4)
        for name in ("area_line", "trigger_rule", "entry_rule", "horizon_reason", "option_note", "confluence",
                     "review_result"):
            if getattr(self, name) is not None:
                _short(getattr(self, name), f"GradePlan.{name}", MAX_GRADE_TEXT_CHARS)
        if self.option_structure is not None:
            _short(self.option_structure, "GradePlan.option_structure", 40)
        names = [t.name for t in self.targets]
        if len(self.targets) > len(GRADE_TARGET_NAMES) or not all(isinstance(t, GradeTarget) for t in self.targets) \
                or len(set(names)) != len(names):
            raise ContractViolation("GradePlan.targets holds T1-T3 once each")
        if len(self.missing) > MAX_TRADE_STEPS or len(self.review_items) > MAX_GRADE_REVIEW_ITEMS:
            raise ContractViolation("GradePlan.missing / review_items hold too many notes")
        for note in self.missing + self.review_items:
            _short(note, "GradePlan note", MAX_GRADE_TEXT_CHARS)
        if len(self.settings) > MAX_GRADE_SETTINGS or not all(isinstance(x, GradeSetting) for x in self.settings):
            raise ContractViolation(f"GradePlan.settings holds at most {MAX_GRADE_SETTINGS} GradeSetting values")


@dataclass(frozen=True)
class ChartReading:
    """Optional (AMW P13): the engine's reading of one timeframe's chart.

    status: one of READING_STATUSES ("AMBIGUOUS": two counts, `deciding_level` tells them apart; "NONE": no count).
    trend: "up" / "down" or None. larger_*: the larger structure's pattern, direction and timeframe.
    wave_*: the forming wave's label, state (WAVE_STATES), pattern and the B wave's retracement in percent.
    labels: the primary count's labels (two degrees at most). invalidation: where the count no longer holds.
    next_levels: at most two price levels the forming leg is read towards. alternate_*: the other count (AMBIGUOUS).
    reasons: ids from READING_REASONS. key_highs / key_lows: at most two each. context_*: the higher timeframe's
    reading this chart sits in. pending: what the reading waits for, in short plain words. next_note: why
    next_levels is empty (NEXT_NOTES). unresolved_*: G0 round 4 fix 2 - the largest structure whose legs could not all be
    read (its form, direction and one plain note per leg, e.g. "Leg B: 5 waves, needs 3"); it is not drawn.
    area_side / area_low / area_high: the action area on the trend side (READING_AREA_SIDES),
    all three or none. status "UNVERIFIED": a count is drawn but its origin or a leg could not be checked (reasons say which).
    move_points: G0 round 6 fix 2 - the new move's pivots on this chart (current degree), drawn whole or not at all.
    count_invalidation: G0 round 5 fix 1 - when the panel shows the trade-side plan (Q1 opposite to a corrective wave),
    `invalidation` is the plan's (the correction's end) and this is the corrective count's own (Details only).
    review_note: AMW-SELFREVIEW - the engine's own review of this reading in one line ("Review: PASS" /
    "Review: FIX - <what it fixed>"); information only.
    count_note: ENG-COUNT (owner 22 Dec) - the drawn count's rule check in one line ("Count: leading diagonal, expanding:
    kept (...)" / "Count: UNVERIFIED - <reason>"), the counts a rule removed and the forming wave's sub-count; information.
    sr_levels / trend_lines / trade_map: AMW-MAP - at most MAX_SR_LEVELS support / resistance levels, MAX_TREND_LINES
    trend lines and MAX_TRADE_STEPS steps of the trade map (Trend -> Decision).
    checklist / plan_b: AMW-CHECK - at most MAX_CHECKLIST_ITEMS checklist items (each id once) and plan B (or None).
    move_*: G0 round 5 fix 2 - the move counted from that correction's end: its direction, forming wave ("4",
    "B", "1 (or A)"), pattern (None for bare legs), the timeframe it was counted on and one note per leg with PR / TR.
    """
    timeframe: str
    status: str
    trend: str | None = None
    larger_pattern: str | None = None
    larger_direction: str | None = None
    larger_timeframe: str | None = None
    wave_label: str | None = None
    wave_state: str | None = None
    wave_pattern: str | None = None
    b_pct: float | None = None
    labels: tuple[CountLabel, ...] = ()
    invalidation: float | None = None
    next_levels: tuple[float, ...] = ()
    deciding_level: float | None = None
    alternate_pattern: str | None = None
    alternate_b_pct: float | None = None
    reasons: tuple[str, ...] = ()
    key_highs: tuple[KeyPoint, ...] = ()
    key_lows: tuple[KeyPoint, ...] = ()
    context_timeframe: str | None = None
    context_pattern: str | None = None
    context_leg: str | None = None
    pending: str | None = None
    next_note: str | None = None
    area_side: str | None = None
    area_low: float | None = None
    area_high: float | None = None
    unresolved_pattern: str | None = None
    unresolved_direction: str | None = None
    unresolved_legs: tuple[str, ...] = ()
    count_invalidation: float | None = None
    move_direction: str | None = None
    move_wave: str | None = None
    move_pattern: str | None = None
    move_timeframe: str | None = None
    move_legs: tuple[str, ...] = ()
    move_points: tuple[CountLabel, ...] = ()
    review_note: str | None = None
    count_note: str | None = None
    sr_levels: tuple[SRLevel, ...] = ()
    trend_lines: tuple[TrendLine, ...] = ()
    trade_map: tuple[TradeStep, ...] = ()
    checklist: tuple[ChecklistItem, ...] = ()
    plan_b: PlanB | None = None
    # TG-GRADE (order 14): the one count tree as a line ("D: 4? of ... · 1h: (y)? of 4 · 15m: c? of (y)"), the plan of
    # record (the decision chart's reading only) and this chart's nearest fresh zone a side.
    tree_line: str | None = None
    grade: GradePlan | None = None
    zones: tuple[GradeZone, ...] = ()

    def __post_init__(self) -> None:
        _short(self.timeframe, "ChartReading.timeframe", 4)
        if self.tree_line is not None:
            _short(self.tree_line, "ChartReading.tree_line", MAX_TREE_LINE_CHARS)
        if self.grade is not None and not isinstance(self.grade, GradePlan):
            raise ContractViolation("ChartReading.grade must be a GradePlan or None")
        if len(self.zones) > MAX_GRADE_ZONES or not all(isinstance(z, GradeZone) for z in self.zones):
            raise ContractViolation(f"ChartReading.zones holds at most {MAX_GRADE_ZONES} GradeZone values")
        for name, cls, cap in (("sr_levels", SRLevel, MAX_SR_LEVELS), ("trend_lines", TrendLine, MAX_TREND_LINES),
                               ("trade_map", TradeStep, MAX_TRADE_STEPS),
                               ("checklist", ChecklistItem, MAX_CHECKLIST_ITEMS)):
            items = getattr(self, name)
            if len(items) > cap or not all(isinstance(x, cls) for x in items):
                raise ContractViolation(f"ChartReading.{name} holds at most {cap} {cls.__name__} values")
        steps = [x.step for x in self.trade_map]
        if len(set(steps)) != len(steps):
            raise ContractViolation("ChartReading.trade_map names each step once")
        ids = [x.id for x in self.checklist]
        if len(set(ids)) != len(ids):
            raise ContractViolation("ChartReading.checklist names each item once")
        if self.plan_b is not None and not isinstance(self.plan_b, PlanB):
            raise ContractViolation("ChartReading.plan_b must be a PlanB or None")
        if self.move_direction is not None and self.move_direction not in LARGER_DIRECTIONS:
            raise ContractViolation(f"ChartReading.move_direction must be one of {LARGER_DIRECTIONS} or None")
        if (self.move_direction is None) != (self.move_wave is None):
            raise ContractViolation("ChartReading.move_direction and move_wave come together")
        for name, cap in (("move_wave", 12), ("move_pattern", 40), ("move_timeframe", 4)):
            if getattr(self, name) is not None:
                _short(getattr(self, name), f"ChartReading.{name}", cap)
        if len(self.move_legs) > MAX_MOVE_LEGS:
            raise ContractViolation(f"ChartReading.move_legs holds at most {MAX_MOVE_LEGS} notes")
        for note in self.move_legs:
            _short(note, "ChartReading.move_legs", MAX_LEG_NOTE_CHARS)
        if len(self.move_points) > MAX_MOVE_POINTS or any(not isinstance(p, CountLabel) for p in self.move_points):
            raise ContractViolation(f"ChartReading.move_points holds at most {MAX_MOVE_POINTS} CountLabel")
        if self.move_points and self.move_wave is None:
            raise ContractViolation("ChartReading.move_points need the move (move_wave)")
        if self.unresolved_pattern is not None:
            _short(self.unresolved_pattern, "ChartReading.unresolved_pattern", 40)
        if self.unresolved_direction is not None and self.unresolved_direction not in LARGER_DIRECTIONS:
            raise ContractViolation(f"ChartReading.unresolved_direction must be one of {LARGER_DIRECTIONS} or None")
        if len(self.unresolved_legs) > MAX_UNRESOLVED_LEGS:
            raise ContractViolation(f"ChartReading.unresolved_legs holds at most {MAX_UNRESOLVED_LEGS} notes")
        for note in self.unresolved_legs:
            _short(note, "ChartReading.unresolved_legs", MAX_LEG_NOTE_CHARS)
        if (self.area_side, self.area_low, self.area_high) != (None, None, None):
            if self.area_side not in READING_AREA_SIDES or self.area_low is None or self.area_high is None:
                raise ContractViolation(f"ChartReading.area_side must be one of {READING_AREA_SIDES} with area_low and area_high")
            _price(self.area_low, "ChartReading.area_low")
            _price(self.area_high, "ChartReading.area_high")
            if not self.area_low < self.area_high:
                raise ContractViolation("ChartReading.area_low must be below area_high")
        if self.next_note is not None and self.next_note not in NEXT_NOTES:
            raise ContractViolation(f"ChartReading.next_note must be one of {NEXT_NOTES} or None")
        if self.status not in READING_STATUSES:
            raise ContractViolation(f"ChartReading.status must be one of {READING_STATUSES}")
        if self.trend is not None and self.trend not in READING_TRENDS:
            raise ContractViolation(f"ChartReading.trend must be one of {READING_TRENDS} or None")
        if self.larger_direction is not None and self.larger_direction not in LARGER_DIRECTIONS:
            raise ContractViolation(f"ChartReading.larger_direction must be one of {LARGER_DIRECTIONS} or None")
        if self.wave_state is not None and self.wave_state not in WAVE_STATES:
            raise ContractViolation(f"ChartReading.wave_state must be one of {WAVE_STATES} or None")
        for name in ("larger_pattern", "larger_timeframe", "wave_label", "wave_pattern", "alternate_pattern",
                     "context_timeframe", "context_pattern", "context_leg"):
            value = getattr(self, name)
            if value is not None:
                _short(value, f"ChartReading.{name}", 40)
        if self.pending is not None:
            _short(self.pending, "ChartReading.pending", MAX_PENDING_CHARS)
        if self.review_note is not None:
            _short(self.review_note, "ChartReading.review_note", MAX_REVIEW_NOTE_CHARS)
            if not self.review_note.startswith("Review: "):
                raise ContractViolation('ChartReading.review_note starts with "Review: "')
        if self.count_note is not None:
            _short(self.count_note, "ChartReading.count_note", MAX_COUNT_NOTE_CHARS)
            if not self.count_note.startswith("Count: "):
                raise ContractViolation('ChartReading.count_note starts with "Count: "')
        for name in ("b_pct", "invalidation", "deciding_level", "alternate_b_pct", "count_invalidation"):
            if getattr(self, name) is not None:
                _price(getattr(self, name), f"ChartReading.{name}")
        if not all(isinstance(x, CountLabel) for x in self.labels):
            raise ContractViolation("ChartReading.labels must be CountLabel values")
        if len(self.next_levels) > MAX_NEXT_LEVELS:
            raise ContractViolation(f"ChartReading.next_levels holds at most {MAX_NEXT_LEVELS}")
        for v in self.next_levels:
            _price(v, "ChartReading.next_levels")
        for name in ("key_highs", "key_lows"):
            points = getattr(self, name)
            if len(points) > MAX_KEY_POINTS or not all(isinstance(x, KeyPoint) for x in points):
                raise ContractViolation(f"ChartReading.{name} holds at most {MAX_KEY_POINTS} KeyPoint values")
        bad = [r for r in self.reasons if r not in READING_REASONS]
        if bad:
            raise ContractViolation(f"ChartReading.reasons must be ids from {READING_REASONS}")


@dataclass(frozen=True)
class Evidence:
    """One item of a signal's evidence list: a token id and whether it is present. Listed, never weighted."""
    token: str
    present: bool


@dataclass(frozen=True)
class Signal:
    """One signal of the engine on a closed bar.

    model_id: the id of the engine model that produced it (a package id; never shown to a user).
    timeframe: the signal timeframe.
    bar_end: the close time of the bar the signal is on.
    side: the side of the area it refers to ("buyer" / "seller").
    area_id: the `Area.area_id` it refers to, if any.
    entry_zone: the price band the signal refers to.
    invalidation: internal reference only - where the reading no longer holds. Used as a stop reference only when the
        user's own exit settings say so; never shown and never in signal text.
    evidence: the evidence list (present / absent).
    card: the card's fields as token ids; AiAlgoDesk renders the words (`app.signals.language.format_signal`).
    instance_id: a stable id of this signal, so a scan, a backtest and a live read can be compared.
    """
    model_id: str
    timeframe: str
    bar_end: datetime
    side: AreaSide
    entry_zone: PriceRange
    card: SignalStructure
    area_id: Optional[str] = None
    invalidation: Optional[float] = None
    evidence: tuple[Evidence, ...] = ()
    instance_id: Optional[str] = None

    def __post_init__(self) -> None:
        if self.side not in AREA_SIDES:
            raise ContractViolation(f"Signal.side must be one of {AREA_SIDES}")
        _aware(self.bar_end, "Signal.bar_end")


@dataclass(frozen=True)
class EngineResult:
    """What one read returns.

    interface: the interface number this result follows (must equal INTERFACE_VERSION).
    version: the engine version that produced it.
    areas / swings: what the engine tracks as of the request's `as_of`.
    higher_side: the higher timeframe's side, if the engine reads one.
    signals: the signals on the last closed bar (usually none or one).
    data_problems: token ids of what was missing or wrong in the input; any one means no signal is acted on.
    trends / events / divergences: optional (M75 W-3; a package that leaves them empty still follows interface 1) - the
        trend per timeframe, the BOS / CHoCH events and the RSI divergences the engine reads.
    drawables: optional (AMW-BOT A3) - the shapes the engine draws on its own chart (empty = nothing drawn).
    chart_readings: optional (AMW P13) - the engine's reading per timeframe (empty = none).
    """
    interface: int
    version: str
    areas: tuple[Area, ...] = ()
    swings: tuple[Swing, ...] = ()
    higher_side: Optional[HigherTimeframeSide] = None
    signals: tuple[Signal, ...] = ()
    data_problems: tuple[str, ...] = ()
    trends: tuple[TimeframeTrend, ...] = ()
    events: tuple[StructureEvent, ...] = ()
    divergences: tuple[Divergence, ...] = ()
    drawables: tuple[Drawable, ...] = ()
    chart_readings: tuple[ChartReading, ...] = ()


# --- the provider ----------------------------------------------------------------------------------------------------

@runtime_checkable
class TradeEngineProvider(Protocol):
    """What the private package's `get_provider()` returns (loader.MODULE).

    name: the engine's name; version: its version; interface: the interface number it implements; timeframes: the
    timeframe keys it needs in `EngineRequest.frames`. Optional: `tag`, the private package's release tag (the loader
    also reads `TAG` / `__version__` from the module when the provider has none).
    `read` must be pure and deterministic: the same request gives the same result, and a read uses only the bars
    handed in (nothing after `as_of`).
    """

    name: str
    version: str
    interface: int
    timeframes: tuple[str, ...]

    def read(self, request: EngineRequest) -> EngineResult: ...
