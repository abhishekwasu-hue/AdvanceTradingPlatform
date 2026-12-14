"""SCR-CLEAN Step 1 (docs/owner-orders/ATP_ORDER_SCR_CLEAN.md, owner APPROVED): one screen per idea in the library.

* **Side twins (F1, F7).** A long screen and its short twin that differ by side only (the same detector, the side
  argument the one difference) are ONE screen: the long id, direction "both", with a Side setting (long / short /
  both). Side long runs the long screen's own text, side short the short twin's own text, side both the two joined by
  OR - so each side gives exactly the matches its old screen gave. The VSA "pairs" and the intraday top / bottom
  reversals read different rules and stay separate screens.
* **Exact merges.** Screens that differ only by a timeframe, range length, channel length, gap kind or mode are ONE
  screen with that setting; each option runs the old screen's own definition, so an old id and the merged screen with
  its option give identical matches.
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

# (long id, short id): the 25 twins that differ by side only (Step 0 B: wyckoff 5, supply & demand 1, Fibonacci + Elliott 5,
# price patterns 12, intraday 2). The Fibonacci + Elliott "done" pairs are reversals: five waves down complete reads the
# up side (long), five waves up complete the down side (short).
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
    ("intraday.turbo_breakup", "intraday.turbo_breakdown"),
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
# volume surge, turbo and the new day high / low stay their own screens (owner default 1).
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


def _aliases() -> dict[str, tuple[str, dict[str, str]]]:
    out: dict[str, tuple[str, dict[str, str]]] = {}
    for long_id, short_id in TWINS:
        out[short_id] = (long_id, {"side": "short"})
        out[long_id + MIRROR_SUFFIX] = (long_id, {"side": "short"})
    for merged, v in VARIANTS.items():
        for value, old in v.ids:
            if old != merged:
                out[old] = (merged, {v.setting.key: value})
    return out


# Every folded id -> (the merged screen, the settings that give its old matches).
ALIASES: dict[str, tuple[str, dict[str, str]]] = _aliases()
FOLDED: frozenset[str] = frozenset(k for k in ALIASES if not k.endswith(MIRROR_SUFFIX))


class SettingsError(ValueError):
    """A setting the screen does not have, or a value it does not offer."""


def settings_for(screen_id: str) -> list[Setting]:
    """The settings a filed screen offers (empty for a screen with one definition)."""
    if screen_id in SHORT_OF:
        return [SIDE]
    if screen_id in VARIANTS:
        return [VARIANTS[screen_id].setting]
    return []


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
        side = settings.get("side", SIDE.default)
        return {"long": [screen_id], "short": [SHORT_OF[screen_id]]}.get(side, [screen_id, SHORT_OF[screen_id]])
    if screen_id in VARIANTS:
        v = VARIANTS[screen_id]
        return [v.id_for(settings.get(v.setting.key, v.setting.default))]
    return [screen_id]


def side_direction(screen_id: str, settings: Mapping[str, str]) -> str | None:
    """The direction a twin screen reads with these settings (None for a screen without a Side setting)."""
    if screen_id not in SHORT_OF:
        return None
    return settings.get("side", SIDE.default)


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


__all__ = ["ALIASES", "FOLDED", "MIRROR_SUFFIX", "SIDE", "SHORT_OF", "TWINS", "VARIANTS", "Setting", "SettingsError", "Variants",
           "canonical", "fold", "parts", "settings_for", "side_direction"]
