"""SCR-CLEAN Step 1 (docs/owner-orders/ATP_ORDER_SCR_CLEAN.md, owner APPROVED): one screen per idea in the library.

* **Side twins (F1, F7).** A long screen and its short twin that differ by side only (the same detector, the side
  argument the one difference) are ONE screen: the long id, direction "both", with a Side setting (long / short /
  both). Side long runs the long screen's own text, side short the short twin's own text, side both the two joined by
  OR - so each side gives exactly the matches its old screen gave. The VSA "pairs" read different rules and stay
  separate screens. (The intraday top / bottom reversals were kept apart here too as "different rules"; TPL-SCR-2
  Step 0 found that not so - the bottom reversal's text is generated from the top reversal's by `mirror.mirror` and
  the six candle masks are reflections of each other - so they are a twin now.)
* **Exact merges.** Screens that differ only by a timeframe, range length, channel length, gap kind or mode are ONE
  screen with that setting; each option runs the old screen's own definition, so an old id and the merged screen with
  its option give identical matches.
* **TPL-SCR-2 Step 2 (owner order TPL-SCR-2, the merges its Step 0 found exact).** The intraday top / bottom reversals
  and the VWAP break are Side twins (the bottom reversal's and the VWAP break's short text are generated from the other
  side by `mirror.mirror`, the same rules on reflected prices). A screen can carry more than one setting: the five-waves
  screen has Side and a wave-form setting (`KINDS`: impulse, diagonal or either - the default, impulse, keeps its own
  matches), and the day-extreme breakout template has Side, timeframe and higher-timeframe-trend settings that set the
  template's own parameters (`TEMPLATE_OPTIONS`) - the 1-minute screen with the trend check off is the old Turbo
  screen, so the Turbo ids fold into it. A fold may cross sources (an intraday id into a breakout screen); every old id
  still resolves in one lookup to the merged screen and the settings that give its old matches.
* **Old ids keep working.** `ALIASES` maps every folded id (and a twin's `<long id>.short`) to the merged screen and its
  settings; the library, the builder's `/stages` and the confluence view resolve them. No table stores a library id
  (breakout fitness runs store the breakout template id, which stays in the breakout templates).

Pure data and functions (no app imports), so the taxonomy loader can read it. Research only (ADR-0006).
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

MIRROR_SUFFIX = ".short"


@dataclass(frozen=True)
class Setting:
    """A library-level choice on a merged screen: which of its definitions runs (not a ScreenQL `$parameter`)."""
    key: str
    label: str
    options: tuple[tuple[str, str], ...]          # (value, label)
    default: str

    def values(self) -> tuple[str, ...]:
        return tuple(v for v, _ in self.options)

    def as_dict(self) -> dict[str, Any]:
        return {"key": self.key, "label": self.label, "options": [{"value": v, "label": lab} for v, lab in self.options],
                "default": self.default}


SIDE = Setting("side", "Side", (("long", "Long"), ("short", "Short"), ("both", "Both")), "both")

# (long id, short id): the twins that differ by side only (SCR-CLEAN Step 0 B: wyckoff 5, supply & demand 1, Fibonacci +
# Elliott 5, price patterns 12, intraday 1; TPL-SCR-2: intraday 2 more). The Fibonacci + Elliott "done" pairs are
# reversals: five waves down complete reads the up side (long), five waves up complete the down side (short). The
# diagonal pair is a twin too, but it is filed inside the five-waves screen (`KINDS`), not as a screen of its own.
TWINS: tuple[tuple[str, str], ...] = (
    ("wyckoff.spring", "wyckoff.utad"),
    ("wyckoff.spring_test", "wyckoff.utad_test"),
    ("wyckoff.lps_inside", "wyckoff.lpsy_inside"),
    ("wyckoff.sos", "wyckoff.sow"),
    ("wyckoff.back_up_sos", "wyckoff.back_up_sow"),
    ("supply_demand.demand_enter", "supply_demand.supply_enter"),
    ("fib_ew.zigzag_c_up", "fib_ew.zigzag_c_down"),
    ("fib_ew.wave3_up", "fib_ew.wave3_down"),
    ("fib_ew.cluster_up", "fib_ew.cluster_down"),
    ("fib_ew.impulse_down_done", "fib_ew.impulse_up_done"),
    ("fib_ew.diagonal_down_done", "fib_ew.diagonal_up_done"),
    ("pa.fault_low", "pa.fault_high"),
    ("pa.double_low", "pa.double_high"),
    ("pa.trap_low", "pa.trap_high"),
    ("pa.climax_low", "pa.climax_high"),
    ("pa.missing_link_up", "pa.missing_link_down"),
    ("pa.baston_up", "pa.baston_down"),
    ("pa.trigger_up", "pa.trigger_down"),
    ("pa.outside_up", "pa.outside_down"),
    ("pa.hammer", "pa.shooting_star"),
    ("pa.two_bar_up", "pa.two_bar_down"),
    ("pa.inverse_head_shoulders", "pa.head_shoulders"),
    ("pa.cup_handle", "pa.inverted_cup"),
    ("intraday.new_day_high", "intraday.new_day_low"),
    # TPL-SCR-2: the bottom reversal's text is the top reversal's through mirror.mirror (intraday.py S5), so the two are
    # one screen; the filed id is the long side's. The VWAP break's short side is generated the same way.
    ("intraday.bottom_reversal", "intraday.top_reversal"),
    ("intraday.vwap_break", "intraday.vwap_break_down"),
)
SHORT_OF: dict[str, str] = dict(TWINS)


@dataclass(frozen=True)
class Variants:
    """A merged screen whose setting picks one of the old screens' own definitions (option value -> old screen id)."""
    setting: Setting
    ids: tuple[tuple[str, str], ...]               # (option value, the old screen id that option runs)

    def id_for(self, value: str) -> str:
        return dict(self.ids)[value]


# The exact merges (Step 0 B rows 1, 4-9). Crabel ORB / NR7, Turtle, Williams, the Legends spring, key levels, gappers,
# volume surge and the new day high / low stay their own screens (owner default 1; TPL-SCR-2 Step 0 re-checked them: still
# not exact, OPEN_QUESTIONS TPL-Q4). Turbo folds into the day-extreme screen (TEMPLATE_OPTIONS below).
VARIANTS: dict[str, Variants] = {
    "breakouts.intraday_5m_orb15": Variants(
        Setting("range", "Opening range", (("15m", "15 minutes (5m bars)"), ("30m", "30 minutes (15m bars)"),
                                           ("60m", "First hour (15m bars)")), "15m"),
        (("15m", "breakouts.intraday_5m_orb15"), ("30m", "breakouts.intraday_15m_orb30"), ("60m", "breakouts.intraday_15m_first_hour"))),
    "breakouts.daily_52w_high": Variants(
        Setting("timeframe", "Timeframe", (("1d", "Daily"), ("1w", "Weekly")), "1d"),
        (("1d", "breakouts.daily_52w_high"), ("1w", "breakouts.weekly_52w_high"))),
    "breakouts_bk3.daily_donchian_20": Variants(
        Setting("length", "Channel length", (("20", "20 days"), ("55", "55 days")), "20"),
        (("20", "breakouts_bk3.daily_donchian_20"), ("55", "breakouts_bk3.daily_donchian_55"))),
    # Keltner mode = the TTM squeeze (Carter, Mastering the Trade, ch. 11: Bollinger Bands inside the Keltner channel)
    "breakouts_bk3.daily_bb_squeeze": Variants(
        Setting("mode", "Squeeze", (("bollinger", "Bollinger (daily)"), ("keltner", "Keltner - TTM (15m)")), "bollinger"),
        (("bollinger", "breakouts_bk3.daily_bb_squeeze"), ("keltner", "breakouts_bk3.intraday_15m_ttm_squeeze"))),
    "breakouts_bk3.daily_vcp": Variants(
        Setting("mode", "Show", (("breakout", "Breakouts"), ("watchlist", "Ready, not yet broken")), "breakout"),
        (("breakout", "breakouts_bk3.daily_vcp"), ("watchlist", "breakouts_bk3.daily_vcp_watchlist"))),
    "breakouts_bk4.daily_range_retest": Variants(
        Setting("timeframe", "Timeframe", (("1d", "Daily"), ("1h", "1 hour")), "1d"),
        (("1d", "breakouts_bk4.daily_range_retest"), ("1h", "breakouts_bk4.swing_1h_range_retest"))),
    "breakouts_bk4.intraday_5m_gap_and_go": Variants(
        Setting("gap", "Gap", (("prev_day", "Beyond the previous day's high or low (5m)"), ("base", "Above a 20-day base (daily)")),
                "prev_day"),
        (("prev_day", "breakouts_bk4.intraday_5m_gap_and_go"), ("base", "breakouts_bk4.daily_gap_base"))),
}


@dataclass(frozen=True)
class Kinds:
    """TPL-SCR-2: a twin screen that also runs other twins: a second setting whose option picks which twins' own
    definitions run (option value -> their long ids; Side then picks the side of each)."""
    setting: Setting
    longs: tuple[tuple[str, tuple[str, ...]], ...]

    def ids_for(self, value: str) -> tuple[str, ...]:
        return dict(self.longs)[value]


# Five waves complete: one detector block ends a counted fifth wave as an impulse or a diagonal (never both for one
# count, app/price_action/fib_ew.py), so "either" is the two readings joined by OR. Default impulse = the screen's own.
KINDS: dict[str, Kinds] = {
    "fib_ew.impulse_down_done": Kinds(
        Setting("form", "Wave form", (("impulse", "Impulse"), ("diagonal", "Diagonal"), ("either", "Impulse or diagonal")), "impulse"),
        (("impulse", ("fib_ew.impulse_down_done",)), ("diagonal", ("fib_ew.diagonal_down_done",)),
         ("either", ("fib_ew.impulse_down_done", "fib_ew.diagonal_down_done")))),
}


@dataclass(frozen=True)
class TemplateOptions:
    """TPL-SCR-2: a breakout template screen whose settings set the template's own parameters (setting key -> option
    value -> parameter overrides; "signal_tf" names the timeframe the template reads). Each default is the template's
    own value, so the screen with its defaults gives exactly what it gave before."""
    settings: tuple[Setting, ...]
    overrides: tuple[tuple[str, tuple[tuple[str, tuple[tuple[str, str], ...]], ...]], ...]

    def params_for(self, settings: Mapping[str, str]) -> dict[str, str]:
        out: dict[str, str] = {}
        table = {key: {value: dict(pairs) for value, pairs in options} for key, options in self.overrides}
        for s in self.settings:
            out.update(table[s.key][settings.get(s.key, s.default)])
        return out


TIMEFRAME_1M = Setting("timeframe", "Timeframe", (("5m", "5 minutes"), ("1m", "1 minute")), "5m")
HTF_TREND = Setting("trend", "Higher-timeframe trend", (("not_against", "Not against the move"), ("off", "Not checked")), "not_against")
TEMPLATE_OPTIONS: dict[str, TemplateOptions] = {
    # B18: the old Turbo screen = this template on 1-minute bars with no higher-timeframe trend items (the same
    # DayExtremeBreak call with the same four values, TPL-SCR-2 Step 0 3.5)
    "breakouts.intraday_5m_day_extreme": TemplateOptions(
        (SIDE, TIMEFRAME_1M, HTF_TREND),
        (("side", (("long", (("direction", "up"),)), ("short", (("direction", "down"),)), ("both", (("direction", "both"),)))),
         ("timeframe", (("5m", (("signal_tf", "5m"),)), ("1m", (("signal_tf", "1m"),)))),
         ("trend", (("not_against", ()), ("off", (("htf_filter", "off"),)))))),
}

# TPL-SCR-2 (owner order section B "rename" / "mirror" / "both"): a two-sided screen's name and definition say both sides
# (the filed row's; each old screen's own scanner keeps its one-sided name). The outside-bar and trigger screens keep their
# reading (a doji outside bar counts on the down side only, OPEN_QUESTIONS SCR-CLEAN-Q1) - renamed only.
FILED_AS: dict[str, tuple[str, str]] = {
    "fib_ew.zigzag_c_up": ("Zigzag wave C complete",
                           "Wave C of a zigzag went beyond the end of wave A, then a close came back over (falling C) or under (rising C) "
                           "its last smaller swing."),
    "fib_ew.wave3_up": ("Wave 3 may be starting",
                        "In wave 2 of an impulse, a close beyond the last smaller swing of wave 2, in the impulse's direction."),
    "fib_ew.cluster_up": ("Swing reaches a Fibonacci cluster",
                          "A swing first reaches a cluster of Fibonacci levels from different swings in its path."),
    "fib_ew.impulse_down_done": ("Five waves complete",
                                 "The swing ending a counted fifth wave is confirmed and the impulse (or, by the wave form setting, the "
                                 "diagonal) rules hold."),
    "pa.fault_low": ("Fault at a swing high / low", "A new swing high or low ended short of the one before it."),
    "pa.double_low": ("Double top / bottom", "A new swing high or low reached the one before it, within the tolerance."),
    "pa.trap_low": ("Trap beyond a swing high / low",
                    "A swing went just beyond the swing high or low before it, then a close came back inside it."),
    "pa.climax_low": ("Climax at a swing high / low",
                      "The leg that made a swing high or low was given back in full, about as fast as it came."),
    "pa.missing_link_up": ("Missing link line break",
                           "After a trend ended in a fault, double, trap or climax, a close beyond the line from that extreme."),
    "pa.baston_up": ("Pullback after an acceleration",
                     "A run broke the last swing, paused shallowly, went on; then price came back to the area and turned the run's way."),
    "pa.trigger_up": ("Trigger candle at a level", "At a recent swing level, an inside, outside or long-tail bar after the arrival."),
    "pa.outside_up": ("Outside bar",
                      "The bar's range covered the bar before; it closed above its open (long side) or not above it (short side) "
                      "(context)."),
    "pa.hammer": ("Hammer / shooting star",
                  "A small body at one end of the bar and a long shadow at the other: a hammer after a fall, a shooting star after a rise."),
    "pa.two_bar_up": ("Two-bar reversal",
                      "A bar from one end of its range to the other, then a bar from that close back to its own opposite end."),
    "pa.inverse_head_shoulders": ("Head and shoulders (both)",
                                  "After a move, three swing extremes with the middle one furthest; a close beyond the line of the two "
                                  "swings between."),
    "intraday.bottom_reversal": ("Reversal at the day extreme",
                                 "A large move from the session's open, then a reversal candle at or near the session's high or low."),
    "intraday.vwap_break": ("VWAP break (both sides)",
                            "The close crosses the session VWAP, upward or downward, on high volume for the time of day."),
}

# TPL-SCR-2: ids folded into a screen of another twin pair or another source (old id -> the merged screen and the
# settings that give its old matches; a setting left out stays the user's choice, as the old screen's Side was).
FOLDS: dict[str, tuple[str, dict[str, str]]] = {
    "fib_ew.impulse_up_done": ("fib_ew.impulse_down_done", {"side": "short", "form": "impulse"}),
    "fib_ew.impulse_down_done" + MIRROR_SUFFIX: ("fib_ew.impulse_down_done", {"side": "short", "form": "impulse"}),
    "fib_ew.diagonal_down_done": ("fib_ew.impulse_down_done", {"form": "diagonal"}),
    "fib_ew.diagonal_up_done": ("fib_ew.impulse_down_done", {"side": "short", "form": "diagonal"}),
    "fib_ew.diagonal_down_done" + MIRROR_SUFFIX: ("fib_ew.impulse_down_done", {"side": "short", "form": "diagonal"}),
    "intraday.turbo_breakup": ("breakouts.intraday_5m_day_extreme", {"timeframe": "1m", "trend": "off"}),
    "intraday.turbo_breakdown": ("breakouts.intraday_5m_day_extreme", {"side": "short", "timeframe": "1m", "trend": "off"}),
    "intraday.turbo_breakup" + MIRROR_SUFFIX: ("breakouts.intraday_5m_day_extreme", {"side": "short", "timeframe": "1m", "trend": "off"}),
}


def _aliases() -> dict[str, tuple[str, dict[str, str]]]:
    out: dict[str, tuple[str, dict[str, str]]] = {}
    for long_id, short_id in TWINS:
        out[short_id] = (long_id, {"side": "short"})
        out[long_id + MIRROR_SUFFIX] = (long_id, {"side": "short"})
    for merged, v in VARIANTS.items():
        for value, old in v.ids:
            if old != merged:
                out[old] = (merged, {v.setting.key: value})
    out.update(FOLDS)                                   # one lookup: a fold names its final screen, never another alias
    return out


# Every folded id -> (the merged screen, the settings that give its old matches).
ALIASES: dict[str, tuple[str, dict[str, str]]] = _aliases()
FOLDED: frozenset[str] = frozenset(k for k in ALIASES if not k.endswith(MIRROR_SUFFIX))


class SettingsError(ValueError):
    """A setting the screen does not have, or a value it does not offer."""


def settings_for(screen_id: str) -> list[Setting]:
    """The settings a filed screen offers (empty for a screen with one definition)."""
    if screen_id in TEMPLATE_OPTIONS:
        return list(TEMPLATE_OPTIONS[screen_id].settings)
    if screen_id in VARIANTS:
        return [VARIANTS[screen_id].setting]
    out = [SIDE] if screen_id in SHORT_OF else []
    if screen_id in KINDS:
        out.append(KINDS[screen_id].setting)
    return out


def canonical(ref: str, settings: Mapping[str, Any] | None = None) -> tuple[str, dict[str, str]]:
    """An id (an old folded id or a `<twin>.short` included) and the settings asked -> the merged screen's id and its
    full settings (defaults filled in). The alias's own settings win over the ones asked (an old id names one definition)."""
    base, fixed = ALIASES.get(ref, (ref, {}))
    asked = {str(k): str(v) for k, v in (settings or {}).items()}
    known = {s.key: s for s in settings_for(base)}
    unknown = sorted(set(asked) - set(known))
    if unknown:
        raise SettingsError(f"{ref}: no setting {', '.join(unknown)}" + (f" (it has {', '.join(known)})" if known else ""))
    out: dict[str, str] = {}
    for key, s in known.items():
        value = fixed.get(key, asked.get(key, s.default))
        if value not in s.values():
            raise SettingsError(f"{ref}: {s.label} must be one of {', '.join(s.values())}")
        out[key] = value
    return base, out


def parts(screen_id: str, settings: Mapping[str, str]) -> list[str]:
    """The old screen ids whose own definitions the merged screen runs with these settings (two for side both: joined by
    OR). `screen_id` and `settings` as `canonical` returns them."""
    if screen_id in SHORT_OF:
        kind = KINDS.get(screen_id)
        longs = kind.ids_for(settings.get(kind.setting.key, kind.setting.default)) if kind else (screen_id,)
        side = settings.get("side", SIDE.default)
        shorts = [SHORT_OF[ident] for ident in longs]
        return {"long": list(longs), "short": shorts}.get(side, [*longs, *shorts])
    if screen_id in VARIANTS:
        v = VARIANTS[screen_id]
        return [v.id_for(settings.get(v.setting.key, v.setting.default))]
    return [screen_id]


def template_overrides(screen_id: str, settings: Mapping[str, str]) -> dict[str, str] | None:
    """TPL-SCR-2: the template parameters a breakout screen's settings set ("signal_tf": the timeframe it reads); None
    for a screen whose settings do not set template parameters."""
    options = TEMPLATE_OPTIONS.get(screen_id)
    return options.params_for(settings) if options else None


def side_direction(screen_id: str, settings: Mapping[str, str]) -> str | None:
    """The direction a screen with a Side setting reads with these settings (None for a screen without one)."""
    if SIDE not in settings_for(screen_id):
        return None
    return settings.get("side", SIDE.default)


def source_of(screen_id: str) -> str:
    """The source an id comes from: its prefix (the taxonomy lint requires a filed id to start with its source)."""
    return screen_id.split(".", 1)[0]


def fold(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Taxonomy rows (data/taxonomy.json's shape) with every folded id left out and each merged screen's tags covering
    what its settings run: a twin reads both sides; a variant merge carries every option's timeframe families and data
    tiers, and "both" when its options read different sides."""
    by_id = {r["id"]: r for r in rows}
    out: list[dict[str, Any]] = []
    for row in rows:
        ident = row["id"]
        if ident in FOLDED:
            continue
        row = dict(row)
        if ident in FILED_AS:
            row["name"], row["definition"] = FILED_AS[ident]
        if ident in SHORT_OF:
            row["direction"] = "both"
        elif ident in VARIANTS:
            olds = [by_id[o] for _, o in VARIANTS[ident].ids if o in by_id]
            for key in ("timeframe_family", "data_tier"):
                row[key] = list(dict.fromkeys(v for r in olds for v in r[key]))
            if len({r["direction"] for r in olds}) > 1:
                row["direction"] = "both"
        out.append(row)
    return out


__all__ = ["ALIASES", "FILED_AS", "FOLDED", "FOLDS", "KINDS", "MIRROR_SUFFIX", "SIDE", "SHORT_OF", "TEMPLATE_OPTIONS", "TWINS", "VARIANTS",
           "Kinds", "Setting", "SettingsError", "TemplateOptions", "Variants", "canonical", "fold", "parts", "settings_for",
           "side_direction", "source_of", "template_overrides"]
