/**
 * UI2-4b2 (UI v2 proposal §6, Charts page plan §3): what the Indicators menu lists and what a choice changes, free of
 * React. Three groups:
 * - "On this chart": the volume and RSI panes (on by default, CHP-13); turning one off removes its pane;
 * - "Popular": price lines drawn over the candles, each with a glossary "?";
 * - "Layers": extra information from other features, each listed only while its flag is on (§9 rule 9).
 * The search matches the name and a few plain words ("average", "momentum").
 */
import { DEFAULT_SETTINGS } from "../utils/indicators";
import type { GlossaryKey } from "../ui/glossary";
import { OVERLAY_LABELS_V2 as L, type OverlayId, type PaneChoice } from "./chartCore";

export type MenuGroup = "chart" | "popular" | "layers";
export type PaneId = keyof PaneChoice;

export interface MenuItem {
  id: PaneId | OverlayId | string;
  group: MenuGroup;
  label: string;
  /** The glossary "?" next to the name. */
  term?: GlossaryKey;
  /** One plain line under the name (layers). */
  note?: string;
  /** A layer's feature flag. */
  flag?: string;
  /** A layer that is on until the trader turns it off (stored in the view as `<id>:off`; owner 8 Dec: the Vision plan). */
  defaultOn?: boolean;
  keywords: string;
}

export const GROUP_TITLES: Record<MenuGroup, string> = { chart: "On this chart", popular: "Popular", layers: "Layers" };

export const MENU_ITEMS: readonly MenuItem[] = [
  { id: "volume", group: "chart", label: "Volume", term: "volume", keywords: "volume bars traded" },
  { id: "rsi", group: "chart", label: `RSI ${DEFAULT_SETTINGS.rsiPeriod}`, term: "rsi", keywords: "rsi relative strength momentum oscillator" },
  { id: "ema_fast", group: "popular", label: L.ema_fast, term: "ema", keywords: "ema exponential moving average fast" },
  { id: "ema_slow", group: "popular", label: L.ema_slow, term: "ema", keywords: "ema exponential moving average slow" },
  { id: "sma", group: "popular", label: L.sma, term: "sma", keywords: "sma simple moving average" },
  { id: "vwap", group: "popular", label: L.vwap, term: "vwap", keywords: "vwap volume weighted average price" },
  { id: "trades", group: "layers", label: "My trades", note: "Your paper trades, where they were entered and closed.", flag: "chart_trades_layer",
    keywords: "my trades paper entries exits orders" },
  // M99 P3: the volume spread readings (no demand, no supply, test, climaxes, up-thrust ...) with a Why? for each mark.
  { id: "vsa", group: "layers", label: "Volume spread", note: "Readings of each bar's spread, volume and close, with a Why? for each mark.",
    flag: "vsa_pack", keywords: "volume spread vsa no demand no supply test climax up-thrust shake-out absorption effort" },
  // M99 P4: the Wyckoff trading ranges - a box per range, the phases A-E and each event with a Why?.
  { id: "wyckoff", group: "layers", label: "Wyckoff", note: "Trading ranges read in phases A-E, with springs, upthrusts, breaks and back-ups, each with a Why?.",
    flag: "wyckoff_pack", keywords: "wyckoff range phase spring upthrust utad sign of strength weakness back-up accumulation distribution" },
  // M97 PR-4: supply / demand zones on the chosen timeframes (the chart's own and higher ones), off until turned on.
  { id: "sd_zones", group: "layers", label: "Supply & Demand zones", note: "Bases between two strong candles, drawn from where they formed.",
    flag: "sd_pack", keywords: "supply demand zones dbr rbr rbd dbd base proximal distal" },
  // M99 P5: the Fibonacci tool, clusters and the wave count with its rules and invalidation lines, each reading with a Why?.
  { id: "fib_ew", group: "layers", label: "Fibonacci + Elliott", note: "Fibonacci levels and clusters of the latest swings, the wave count with its rule checks and invalidation lines, each reading with a Why?.",
    flag: "fib_ew_pack", keywords: "fibonacci fib retracement extension golden cluster elliott wave count impulse zigzag triangle diagonal" },
  // M99 P6: the price patterns (swing extremes, missing link, pullback after an acceleration, trigger candles, candles, head and
  // shoulders, cup and handle) with a Why? for each mark.
  { id: "price_patterns", group: "layers", label: "Price patterns", note: "Patterns of the swings and bars, with a Why? for each mark.",
    flag: "pa_pack", keywords: "price patterns fault double trap climax missing link pullback trigger inside outside hammer two-bar head shoulders cup handle" },
  // AMW-BOT B3 (flag amw_a1_bot): the AMW A1 strategy layer. Owner 8 Dec: off until the trader turns it on (opt-in, stored
  // as `amw_a1` in the view) - the code-drawn count stays off by default until the engine passes a blind holdout.
  { id: "amw_a1", group: "layers", label: "AMW A1", flag: "amw_a1_bot",
    keywords: "amw a1 elliott wave fibonacci channel triangle setup demand supply structure rsi divergence" },
  // Owner 8 Dec (flag amw_vision): the vision analyst's stored NIFTY plan - on by default, off when the trader turns it off.
  { id: "vision_plan", group: "layers", label: "Vision plan", note: "The current NIFTY plan: its areas, the invalid and deciding levels and the next levels.",
    flag: "amw_vision", defaultOn: true, keywords: "vision plan nifty areas invalid decides next levels" },
  // VP-OI (owner 13 Dec, from the Trade chart): horizontal bars by price - volume from the left, open interest from the right.
  { id: "volume_profile", group: "layers", label: "Volume profile", note: "Volume traded at each price over the loaded bars.",
    flag: "ui_v2", keywords: "volume profile price histogram point of control vpvr" },
  { id: "oi_profile", group: "layers", label: "OI profile", note: "Open interest at each price over the loaded bars.",
    flag: "ui_v2", keywords: "oi open interest profile price histogram futures options" },
  // M96 N1: the expected move the nearest expiry's option prices imply (ATM straddle and ATM IV), off until turned on.
  { id: "options_expected_move", group: "layers", label: "Expected move (from the option prices)",
    note: "The range the nearest expiry's ATM straddle and ATM IV imply around the spot.", flag: "ui_v2", keywords: "expected move straddle iv option range" },
];

/** What the menu reads and changes. */
export interface IndicatorState { panes: PaneChoice; overlays: readonly OverlayId[]; layers: readonly string[] }

const isPane = (id: string): id is PaneId => id === "volume" || id === "rsi";

/** The groups to show for a search, in order, each with its items; an empty group is left out. `only` limits the groups
 * (CT-1 C1: an embedded chart offers the price-pane lines alone - it shows no lower panes). */
export function menuGroups(query: string, on: (flag: string) => boolean, only?: readonly MenuGroup[]): { group: MenuGroup; title: string; items: MenuItem[] }[] {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const match = (i: MenuItem) => words.every((w) => `${i.label} ${i.keywords}`.toLowerCase().includes(w));
  return (Object.keys(GROUP_TITLES) as MenuGroup[])
    .filter((group) => !only || only.includes(group))
    .map((group) => ({ group, title: GROUP_TITLES[group], items: MENU_ITEMS.filter((i) => i.group === group && (!i.flag || on(i.flag)) && match(i)) }))
    .filter((g) => g.items.length > 0);
}

/** The view entry that turns a default-on layer off. */
export const offKey = (id: string) => `${id}:off`;
const defaultOn = (id: string) => MENU_ITEMS.some((i) => i.id === id && i.defaultOn);

export function isOn(id: string, s: IndicatorState): boolean {
  if (isPane(id)) return s.panes[id];
  if (defaultOn(id)) return !s.layers.includes(offKey(id));
  return (s.overlays as readonly string[]).includes(id) || s.layers.includes(id);
}

/** What turning `id` on or off changes: a pane goes to the server prefs, a price line or a layer to the view. */
export function toggle(id: string, s: IndicatorState):
  { panes: Partial<PaneChoice> } | { overlays: OverlayId[] } | { layers: string[] } {
  const next = !isOn(id, s);
  if (isPane(id)) return { panes: { [id]: next } };
  const item = MENU_ITEMS.find((i) => i.id === id);
  if (item?.group === "popular") {
    const set = new Set<string>(s.overlays);
    if (next) set.add(id); else set.delete(id);
    return { overlays: MENU_ITEMS.filter((i) => i.group === "popular" && set.has(i.id)).map((i) => i.id as OverlayId) };
  }
  if (defaultOn(id)) return { layers: next ? s.layers.filter((l) => l !== offKey(id)) : [...s.layers, offKey(id)] };
  return { layers: next ? [...s.layers, id] : s.layers.filter((l) => l !== id) };
}

/** How many are on, for the button ("Indicators · 3"). Layers whose flag is off do not count, nor groups not offered. */
export function onCount(s: IndicatorState, on: (flag: string) => boolean, only?: readonly MenuGroup[]): number {
  return MENU_ITEMS.filter((i) => (!only || only.includes(i.group)) && (!i.flag || on(i.flag)) && isOn(i.id, s)).length;
}
