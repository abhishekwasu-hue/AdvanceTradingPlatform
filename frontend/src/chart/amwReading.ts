/**
 * AMW P13 (TD1 / TD2 / TD3, owner-approved layout): the AMW A1 engine's READING of this chart (the answer's `reading`)
 * drawn as a decluttered layer - the wave count as bold coloured text without boxes, one invalidation line, at most two
 * "Next" lines, the deciding level when the count is AMBIGUOUS, the important highs / lows as small dots with their
 * price, the nearest live zone above and below the last price, the last BOS / CHoCH and the latest RSI divergence. The
 * rest (structure text, zone history, sweeps, the alternate count, channels, Fibonacci, setups, trade lines) only when
 * the trader turns it on, and never beyond the label budget.
 *
 * The terminal never computes swings or counts of its own: everything drawn comes from the answer. All functions here
 * are pure (data in, plan / shapes out) so the budget, the collisions and the clamping are unit-tested at any width.
 * Words: structure words only - "Invalid", "Next", "Decides" (never buy / sell / target / stop-loss wording).
 */
import { BAND_LABEL_FONT_PX, canvasFont, overlaps, type Converters, type Rect, type Shape } from "../charting/geometry";
import { formatNumber } from "../ui/format";
import { withAlpha } from "./chartTheme";
import type { AmwConcept, AmwDrawable, AmwPalette } from "./amwLayer";
import type { ChartBar } from "./timeframes";

// --- the answer's reading (backend app/amw_a1/chart.py `reading_json`) ------------------------------------------------

export interface AmwCountLabel { at: string; price: number; label: string; degree: number;
  /** REV-DRAW (owner 16 Dec): a degree-1 label on a degree-0 label's bar is written beside that label (its text). */
  beside?: string | null;
  /** AMW-MAP: "inner" - a sub-wave label of a completed leg (degree 1); "provisional" - a degree-0 label counted after
   * a last wave that may be complete or still extending ("1?"). Absent / null: an ordinary count label. */
  kind?: "inner" | "provisional" | null }
/** AMW-MAP: a support / resistance level and how many times price touched it. */
export interface AmwSRLevel { kind: "support" | "resistance"; price: number; touches: number;
  /** AMW-CHECK: short words on the level ("was resistance", "with the area"). */
  note?: string | null }
/** AMW-CHECK (CHK-Q1): one checklist item ("C1".."C28"): passed, failed or not applicable, with one line of evidence. */
export interface AmwCheckItem { id: string; state: "pass" | "fail" | "na"; text: string }
/** AMW-CHECK (CHK-Q3): plan B - the counter-trend plan from a book setup, its own READY / WAIT, never mixed with plan A. */
export interface AmwPlanB { setup: string; side: "up" | "down"; state: "READY" | "WAIT"; trigger: number | null;
  invalidation: number | null; projections: number[]; missing: string[] }
/** AMW-MAP: a trend line through two points, drawn extended to the right edge (valid: 3+ touches - solid, else dashed). */
export interface AmwTrendLine { kind: "up" | "down" | "channel_upper" | "channel_lower"; at1: string; price1: number; at2: string;
  price2: number; touches: number; valid: boolean }
/** AMW-MAP: one step of the trade map (Trend, Wave, Side, Area, Weakening, Commitment, Decision): met / not met / open. */
export interface AmwTradeStep { step: string; ok: boolean | null; text: string | null }
export interface AmwKeyPoint { at: string; price: number }
/** TG-GRADE (order 14): the plan of record on the decision chart (GET /api/charts/layers/amw-a1 `reading.grade`). */
export interface AmwGrade {
  side: "up" | "down" | null; state: string | null;
  area: { low: number; high: number; line: string | null } | null;
  trigger: { price: number | null; rule: string | null; planned: boolean } | null;
  sl: { price: number | null; points: number | null } | null;
  invalid: number | null;
  targets: { name: string; price: number; points: number | null }[];
  missing?: string[];
}
/** TG-GRADE: one fresh zone of this chart (the engine's nearest a side). */
export interface AmwGradeZone { kind: "demand" | "supply"; low: number; high: number; strength?: string | null }
export interface AmwReading {
  status: "PRIMARY" | "AMBIGUOUS" | "NONE" | "UNVERIFIED";
  /** Q1 from the larger structure (owner G0 round 4 fix 1): "range" when the larger structures are corrective. */
  trend: "up" | "down" | "range" | null;
  larger: { pattern: string | null; direction: string | null; timeframe: string | null } | null;
  wave: { label: string | null; state: string | null; pattern: string | null; b_pct: number | null } | null;
  labels: AmwCountLabel[];
  invalidation: number | null;
  next: number[];
  deciding_level: number | null;
  alternate: { pattern: string | null; b_pct: number | null } | null;
  reasons: string[];
  key_highs: AmwKeyPoint[];
  key_lows: AmwKeyPoint[];
  context: { timeframe: string | null; pattern: string | null; leg: string | null } | null;
  pending: string | null;
  /** Why `next` is empty: every projection already passed, or the count gives none (owner G0 round 2b fix 5). */
  next_note?: "passed" | "none" | null;
  /** TG-GRADE: the one count tree ("D: 4? of ... · 1h: (y)? of 4 · 15m: c? of (y)"). */
  tree_line?: string | null;
  /** TG-GRADE: the plan of record (decision chart only; null elsewhere). */
  grade?: AmwGrade | null;
  /** TG-GRADE: the nearest fresh zone a side on this chart (replaces the older zone pick when present). */
  zones?: AmwGradeZone[];
  /** The action area on the trend side, from at least two measurements (owner G0 round 3 fix 4); null: none qualifies. */
  area?: { side: "demand" | "supply"; low: number; high: number } | null;
  /** The largest structure whose legs could not all be read - named in Details, not drawn (owner G0 round 4 fix 2). */
  unresolved?: { pattern: string | null; direction: string | null; legs: string[] } | null;
  /** Owner G0 round 5 fix 1: with the trade-side plan, `invalidation` is the plan's; this is the corrective count's own. */
  count_invalidation?: number | null;
  /** Owner G0 round 5 fix 2: the move counted from the correction's end - its forming wave (Q2) and each leg (PR / TR). */
  move?: { direction: string | null; wave: string | null; pattern: string | null; timeframe: string | null; legs: string[] } | null;
  /** Owner G0 round 6 fix 2: the new move's pivots on this chart (current degree), drawn whole or not at all. */
  move_points?: { at: string; price: number; label: string }[];
  /** AMW-SELFREVIEW: the engine's own review of this reading ("Review: PASS" / "Review: FIX - ..."). */
  review_note?: string | null;
  count_note?: string | null;
  /** AMW-MAP: at most 3 support / resistance levels, 4 trend lines and the 7 steps of the trade map. */
  sr_levels?: AmwSRLevel[];
  trend_lines?: AmwTrendLine[];
  trade_map?: AmwTradeStep[];
  /** AMW-CHECK: the engine's checklist and plan B (absent from older engines). */
  checklist?: AmwCheckItem[];
  plan_b?: AmwPlanB | null;
}

export function isAmwReading(x: unknown): x is AmwReading {
  const r = x as Partial<AmwReading> | null;
  return !!r && typeof r.status === "string" && Array.isArray(r.labels) && Array.isArray(r.next)
    && Array.isArray(r.key_highs) && Array.isArray(r.key_lows);
}

// --- the policy (TD3: one settings object; layout values, not a reading) ------------------------------------------------

export const AMW_POLICY = {
  /** TD3.1: the label budget - labels per 100 px of plot width; a phone (plot narrower than phoneWidth) the stricter value. */
  labelsPer100px: 1.5,
  phoneLabelsPer100px: 1,
  phoneWidth: 480,
  /** TD3.2: no label text longer than this. */
  maxLabelChars: 18,
  /** Owner G0 round 6 fix 4: a level's text keeps its price ("Invalid / Decides 22,180"). */
  maxLevelChars: 26,
  /** The count's font: degree 0 a little larger than the chart's label size, degree 1 a little smaller. */
  degree0Scale: 1.15,
  degree1Scale: 0.92,
  /** Pixels between a pivot and its label, between labels, and from the pane edges. */
  gap: 6,
  margin: 2,
  pad: 4,
  /** How many label heights a label may move away from its pivot before it is dropped (a leader line then joins it). */
  nudgeSteps: 6,
  /** A right-edge label may also move left along its line by up to this many label widths before it is stacked. */
  edgeShifts: 3,
  dotRadius: 3,
  /** Default zoom: bars shown before the first degree-0 label. */
  zoomPadBars: 5,
  /** The last BOS / CHoCH drawn as a short line of this many bars when the engine gives one point. */
  breakBars: 8,
  /** A live zone's fill; history layers are faded to this share of their colour. */
  zoneAlpha: 0.14,
  /** TG-GRADE: the area of record band - a little stronger than a zone (it is the plan's area). */
  recordAlpha: 0.22,
  historyAlpha: 0.45,
  degree1Alpha: 0.75,
  leaderAlpha: 0.6,
  /** AMW-MAP: the inner (sub-wave) labels - smaller and dimmer than the forming leg's degree-1 labels; a provisional
   * label ("1?") dimmer than a counted one. */
  innerScale: 0.8,
  innerAlpha: 0.55,
  provisionalAlpha: 0.6,
  /** AMW-MAP: a valid trend line (3+ touches) is drawn this wide; a tentative one dashed at width 1. */
  validLineWidth: 1.5,
} as const;
export type AmwPolicy = typeof AMW_POLICY;

/** TD3.1 drop order: the lower tier goes first; degree-0 wave labels (and the chart's own last price) never. */
export const TIER = { inner: -2, provisional: -1, extra: 0, history: 0, sweep: 1, structure: 2, degree1: 3, lines: 3.2, key: 3.5,
  core: 4, degree0: 5 } as const;
/** Owner G0 round 6 fix 2: the key high / low tags go before the degree-1 tier on every screen - the new move's labels
 * (degree 1) are part of the count and stay on the chart while it fits. */
export const DROP_ORDER: readonly number[] = [TIER.history, TIER.sweep, TIER.structure, TIER.key, TIER.lines,
  TIER.provisional, TIER.inner, TIER.degree1];
/** Owner G0 round 5 fix 4 (Q104): a phone keeps the degree-1 tier - the key high / low tags and the other secondary
 * text go first; a pattern stays whole or out (R9). */
export const PHONE_DROP_ORDER: readonly number[] = [TIER.history, TIER.sweep, TIER.structure, TIER.key, TIER.lines,
  TIER.provisional, TIER.inner];
// AMW-MAP (owner 16 Dec: "ABC correction mark kelele nahi" - the inner waves are the point of MAP-Q1): under the budget
// the text tags go first (history, sweeps, structure, key high / low, then the S/R and trend-line tags - their lines
// stay drawn), then the provisional labels ("1?"), then the inner (sub-wave) labels, the count's own labels last.

// --- TD2: the layer toggles (persisted per user in the chart prefs, `amw_layers`) ---------------------------------------

export const AMW_READING_TOGGLES = [
  { key: "waves", label: "Waves" }, { key: "inner", label: "Inner waves" }, { key: "keys", label: "Key highs / lows" },
  { key: "live", label: "Live zones" }, { key: "next", label: "Next levels" }, { key: "sr", label: "Support / resistance" },
  { key: "lines", label: "Trend lines" }, { key: "structure", label: "Structure labels" }, { key: "history", label: "Zone history" },
  { key: "sweeps", label: "Sweeps" }, { key: "alt", label: "Alternate count" }, { key: "fib", label: "Fibonacci" },
  { key: "channels", label: "Channels" }, { key: "triangle", label: "Triangle thrust" }, { key: "setups", label: "Setups" },
  { key: "trade", label: "Trade lines" }, { key: "plan", label: "Plan levels" },
] as const;
export type AmwLayerKey = (typeof AMW_READING_TOGGLES)[number]["key"];
export type AmwLayers = Record<AmwLayerKey, boolean>;
export const DEFAULT_AMW_LAYERS: AmwLayers = {
  waves: true, inner: true, keys: true, live: true, next: true, sr: true, lines: true, structure: false, history: false, sweeps: false,
  alt: false, fib: false, channels: false, triangle: false, setups: false, trade: false, plan: true,
};

/** Any stored value as valid toggles: a key that is missing or not a boolean takes its default. */
export function cleanAmwLayers(raw: unknown): AmwLayers {
  const v = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const out = { ...DEFAULT_AMW_LAYERS };
  for (const k of Object.keys(out) as AmwLayerKey[]) if (typeof v[k] === "boolean") out[k] = v[k] as boolean;
  return out;
}

/** Which toggle the extra concepts belong to (drawn only when it is on). */
const EXTRA_OF: Partial<Record<AmwConcept, AmwLayerKey>> = {
  wave_alt: "alt", fib: "fib", channel: "channels", triangle: "triangle", setup: "setups",
  trade_entry: "trade", trade_stop: "trade", trade_target: "trade",
};

// --- words and numbers -----------------------------------------------------------------------------------------------------

/** A price in the app's Indian grouping: an index without decimals, anything else with up to two. */
export function levelText(price: number, index: boolean): string {
  return index ? formatNumber(price, 0) : formatNumber(price, 2, { trim: true });
}
export type PriceText = (price: number) => string;

const TF_WORDS: Record<string, string> = { "1m": "1 min", "3m": "3 min", "5m": "5 min", "15m": "15 min", "30m": "30 min",
  "1h": "1 hour", "4h": "4 hours", "1d": "1 day", "1w": "1 week" };
const tfWords = (tf: string | null | undefined) => (tf ? TF_WORDS[tf] ?? tf : null);
const short = (text: string, policy: AmwPolicy = AMW_POLICY) => text.slice(0, policy.maxLabelChars);
const seconds = (iso: string) => Math.floor(Date.parse(iso) / 1000);

// --- TD1.3: the zones ------------------------------------------------------------------------------------------------------

const ENDED = /swap|dead|broken/i;
const SWEEP = /sweep/i;

export interface AmwZone { side: "S" | "D"; low: number; high: number; start: string; end: string; drawable?: AmwDrawable }

const isZone = (d: AmwDrawable) => (d.concept === "zone_demand" || d.concept === "zone_supply") && d.kind === "box" && d.points.length > 0;
/** An ended zone: faded by the engine, or its label names a swap / dead / broken state. */
export const isEndedZone = (d: AmwDrawable) => isZone(d) && (d.style === "light" || ENDED.test(d.label ?? ""));

/** A live zone: fresh or tested - not faded, and its label names no swap / dead / broken state. */
export const isLiveZone = (d: AmwDrawable) => isZone(d) && d.style !== "light" && !ENDED.test(d.label ?? "");

function zoneOf(d: AmwDrawable): AmwZone {
  const prices = d.points.map((p) => p.price);
  const times = d.points.map((p) => p.at).sort((a, b) => Date.parse(a) - Date.parse(b));
  return { side: d.concept === "zone_supply" ? "S" : "D", low: Math.min(...prices), high: Math.max(...prices), start: times[0],
           end: times[times.length - 1], drawable: d };
}

/** ZONE-LTP (owner 16 Dec, "demand blocks shown above the LTP"): a demand area lying wholly above the last price, or a
 * supply area wholly below it, is no longer that area and is never drawn or named as one. An area holding the price stays.
 * Display only: the engine's areas and states are not changed. */
export function onOwnSide(side: "S" | "D", low: number, high: number, last: number | null | undefined): boolean {
  if (last == null || !Number.isFinite(last)) return true;
  return side === "D" ? low <= last : high >= last;
}

/** TD1.3: the nearest live zone above and the nearest below the last price (a zone holding the price goes by its middle).
 * Owner G0 round 2 ("Default yes"): a zone beyond the count's invalidation (on its far side from the price) is not offered -
 * by the time the price reached it, the count would already be void. */
export function pickZones(drawables: readonly AmwDrawable[], last: number | null, invalidation: number | null = null): { above: AmwZone | null; below: AmwZone | null } {
  if (last == null || !Number.isFinite(last)) return { above: null, below: null };
  const mid = (z: AmwZone) => (z.low + z.high) / 2;
  const beyond = (z: AmwZone) => invalidation != null && Number.isFinite(invalidation) && (mid(z) - invalidation) * (last - invalidation) < 0;
  const live = drawables.filter(isLiveZone).map(zoneOf).filter((z) => !beyond(z) && onOwnSide(z.side, z.low, z.high, last));
  const above = live.filter((z) => mid(z) > last).sort((a, b) => Math.max(0, a.low - last) - Math.max(0, b.low - last) || a.low - b.low)[0] ?? null;
  const below = live.filter((z) => mid(z) <= last).sort((a, b) => Math.max(0, last - a.high) - Math.max(0, last - b.high) || b.high - a.high)[0] ?? null;
  return { above, below };
}

export const zoneText = (z: AmwZone, price: PriceText) => `${z.side} ${price(z.low)}-${price(z.high)}`;

/** Owner G0 round 3 fix 4: with a reading, the area shown is the reading's own action area (trend side only) - never the
 * nearest zones on both sides. It goes above or below by its middle against the last price. `start`: where it is drawn from. */
export function readingZones(r: AmwReading, last: number | null, start: string): { above: AmwZone | null; below: AmwZone | null } {
  // TG-GRADE (order 14, section 8): the engine's fresh zones of this chart - the nearest one above and below the last
  // price, never a far zone (F10); without them the action area as before
  const fresh = (r.zones ?? []).filter((x) => Number.isFinite(x.low) && Number.isFinite(x.high) && x.low < x.high)
    .map((x): AmwZone => ({ side: x.kind === "supply" ? "S" : "D", low: x.low, high: x.high, start, end: start }))
    .filter((x) => onOwnSide(x.side, x.low, x.high, last));
  if (fresh.length) {
    const mid = (x: AmwZone) => (x.low + x.high) / 2;
    const ref = last != null && Number.isFinite(last) ? last : null;
    const up = fresh.filter((x) => ref != null && mid(x) > ref).sort((x, y) => mid(x) - mid(y))[0] ?? null;
    const down = fresh.filter((x) => ref == null || mid(x) <= ref).sort((x, y) => mid(y) - mid(x))[0] ?? null;
    return { above: up, below: down };
  }
  const a = r.area;
  if (!a || !(a.low < a.high)) return { above: null, below: null };
  const z: AmwZone = { side: a.side === "supply" ? "S" : "D", low: a.low, high: a.high, start, end: start };
  if (!onOwnSide(z.side, z.low, z.high, last)) return { above: null, below: null };      // ZONE-LTP
  return last != null && Number.isFinite(last) && (a.low + a.high) / 2 > last ? { above: z, below: null } : { above: null, below: z };
}

/** TG-GRADE: plan states drawn solid (section 8 D8; engine_chart.SOLID_STATES) - planned levels stay dashed. */
export const GRADE_SOLID = new Set(["READY", "IN TRADE", "DONE"]);

/** TG-GRADE: the reading's plan of record when it carries one (null: none, or not a plan shape). */
export function gradeOf(r: AmwReading): AmwGrade | null {
  const g = r.grade;
  return g && typeof g === "object" && Array.isArray(g.targets) ? g : null;
}

/** Where the action area is drawn from: the latest larger-degree count label, else the first bar. */
export const areaStart = (r: AmwReading, first: string) =>
  r.labels.filter((l) => l.degree === 0).reduce<string | null>((t, l) => (t == null || Date.parse(l.at) > Date.parse(t) ? l.at : t), null) ?? first;

const UNVERIFIED_WHY: Record<string, string> = { origin_not_visible: "origin not visible", leg_unchecked: "a leg not checked" };

// --- TD4: the one-line summary strip ---------------------------------------------------------------------------------------

export interface AmwStrip {
  /** "Trend down · Wave C forming (B 84%) · Area S 23,165-23,245 / D 22,522-22,588 · WAIT: ... · Invalid 23,593 · Next 22,853-22,821" */
  text: string;
  /** AMBIGUOUS: "<primary pattern> or <alternate pattern>". */
  chip: string | null;
  /** Details (collapsed): "Larger: down zigzag (1 hour)", "Context: leg B of 1 day zigzag". */
  details: string[];
  /** AMW-MAP: the trade map in one line ("Trend ✅ · Wave ✅ · Area ❌ · Commitment •"), null without one. */
  map: string | null;
  /** AMW-MAP: each step's full text ("✅ Trend: ..."), behind the map's expand. */
  mapSteps: string[];
  /** AMW-CHECK: "Checklist: N of M pass" (M: the items that apply) and every item, collapsed; null without a checklist. */
  check?: AmwCheck | null;
  /** AMW-CHECK: plan B on its own line ("Counter-trend (book setup S6): WAIT - weakening"), null without one. */
  planB?: string | null;
}
export interface AmwCheck { summary: string; items: AmwCheckItem[] }

const CHECK_STATES = ["pass", "fail", "na"] as const;
/** AMW-CHECK: an item's short state mark. */
export const CHECK_MARK = { pass: "pass", fail: "fail", na: "n/a" } as const;

/** AMW-CHECK (CHK-Q1): the checklist as the card shows it - the summary (passed of the items that apply) and each item. */
export function checkOf(items: AmwCheckItem[] | null | undefined): AmwCheck | null {
  const got = (items ?? []).filter((x) => typeof x?.id === "string" && x.id && (CHECK_STATES as readonly string[]).includes(x.state));
  if (!got.length) return null;
  const applies = got.filter((x) => x.state !== "na");
  const passed = applies.filter((x) => x.state === "pass").length;
  return { summary: `Checklist: ${passed} of ${applies.length} pass`, items: got.map((x) => ({ ...x, text: x.text ?? "" })) };
}

/** AMW-CHECK (CHK-Q3): plan B in one line, its levels written as plan A's are ("Invalid", "Next"); null without one. */
export function planBText(b: AmwPlanB | null | undefined, price: PriceText): string | null {
  if (!b || (b.state !== "READY" && b.state !== "WAIT")) return null;
  const parts = [`Counter-trend (book setup${b.setup ? ` ${b.setup}` : ""}): ${b.state}`
    + (b.state === "WAIT" && b.missing?.length ? ` - ${b.missing.join(", ")}` : "")];
  if (b.invalidation != null && Number.isFinite(b.invalidation)) parts.push(`Invalid ${price(b.invalidation)}`);
  const next = (b.projections ?? []).filter((x) => Number.isFinite(x));
  if (next.length) parts.push(`Next ${next.slice(0, 2).map(price).join("-")}`);
  return parts.join(" · ");
}

export function waveText(w: AmwReading["wave"]): string | null {
  if (!w?.label) return null;
  const s = w.state === "forming" ? `${w.label} forming` : w.state === "complete" ? `after ${w.label}`
    : w.state === "complete_or_extending" ? `${w.label} complete or extending` : w.label;
  return `Wave ${s}` + (w.b_pct != null && Number.isFinite(w.b_pct) ? ` (B ${Math.round(w.b_pct)}%)` : "");
}

const NEXT_NOTE = { passed: "Next: every projection passed", none: "Next: none from this count" } as const;

/** AMW-SELFREVIEW: the engine's review line in user words - "Review: PASS" or "Review: FIX (n fixed)" (no item ids). */
export function reviewWords(note: string | null | undefined): string | null {
  if (note === "Review: PASS" || note === "Review: PASS (note reworded)") return note;   // REV-Q2: a fix that only reworded a note
  if (!note?.startsWith("Review: FIX")) return null;
  const items = (note.split(" - ").slice(1).join(" - ")).split(";").filter((x) => x.trim());
  return items.length ? `Review: FIX (${items.length} fixed)` : "Review: FIX";
}

/** AMW-PARITY: a pending text that already holds the plan's own status word (READY / WAIT / NO TRADE, e.g. "Trend: EW up;
 * WAIT: no area"). */
export const PLAN_WORD = /\b(READY|WAIT|NO[ _]TRADE)\s*:/;

export function stripOf(r: AmwReading, zones: { above: AmwZone | null; below: AmwZone | null }, price: PriceText): AmwStrip {
  const ambiguous = r.status === "AMBIGUOUS";
  const parts: string[] = [];
  if (ambiguous) parts.push("AMBIGUOUS");
  if (r.status === "UNVERIFIED") {                                                 // owner G0 round 3 fixes 2-3
    const why = r.reasons.map((x) => UNVERIFIED_WHY[x]).filter(Boolean);
    parts.push(why.length ? `UNVERIFIED (${why.join(", ")})` : "UNVERIFIED");
  }
  // owner G0 round 6 fix 3: a corrective new move after the completed correction - both directions stay open
  const corrective = r.reasons.includes("new_move_corrective") && (r.trend === "up" || r.trend === "down");
  parts.push(r.status === "NONE" || !r.trend ? "Trend unclear" : r.trend === "range" ? "Range"
    : corrective ? `Trend ${r.trend} or ${r.trend === "up" ? "down" : "up"} (new move corrective)` : `Trend ${r.trend}`);
  // TG-GRADE (order 14, section 8 "panel line"): the one count tree replaces the wave words when the engine gives it
  const tree = typeof r.tree_line === "string" && r.tree_line.trim() ? r.tree_line.trim() : null;
  const wave = tree ? null : waveText(r.wave);
  if (tree) parts.push(tree);
  if (wave) parts.push(wave);
  // the decision chart: the plan's state, its missing step and the trigger price
  const g = gradeOf(r);
  if (g?.state) {
    const trig = g.trigger?.price;
    parts.push([`${g.state}${g.missing?.[0] ? `: ${g.missing[0]}` : ""}`,
                trig != null && Number.isFinite(trig) ? `Trigger ${g.side === "down" ? "<" : ">"}${price(trig)}` : null].filter(Boolean).join(" · "));
  }
  if (r.move?.direction && r.reasons.includes("new_move_unreadable")) parts.push(`New ${r.move.direction} move not yet readable`);
  else if (r.move?.wave && r.move.direction) parts.push(`New ${r.move.direction} move: wave ${r.move.wave}`);   // round 5 fix 2
  const area = [zones.above, zones.below].filter((z): z is AmwZone => !!z).map((z) => zoneText(z, price));
  if (area.length) parts.push(`Area ${area.join(" / ")}`);
  // owner G0 round 2b fix 4: "WAIT: zone visit" only when a zone is shown
  // AMW-PARITY: the engine's plan text already carries its own READY / WAIT / NO TRADE word - shown as it is, never "WAIT: WAIT"
  if (r.pending && (area.length || !/zone/i.test(r.pending))) parts.push(PLAN_WORD.test(r.pending) ? r.pending : `WAIT: ${r.pending}`);
  // owner G0 round 6 fix 4: one "Invalid / Decides" when the plan invalidation is the deciding level
  const same = ambiguous && r.invalidation != null && r.deciding_level != null && price(r.invalidation) === price(r.deciding_level);
  if (r.invalidation != null) parts.push(`${same ? "Invalid / Decides" : "Invalid"} ${price(r.invalidation)}`);
  if (ambiguous && r.deciding_level != null && !same) parts.push(`Decides ${price(r.deciding_level)}`);
  if (r.next.length) parts.push(`Next ${r.next.slice(0, 2).map(price).join("-")}`);
  else if (r.status !== "NONE" && r.trend) parts.push(NEXT_NOTE[r.next_note ?? "none"]);     // owner G0 round 2b fix 5
  const primary = r.wave?.pattern ?? r.larger?.pattern ?? null;
  const chip = ambiguous ? [primary, r.alternate?.pattern ?? null].filter(Boolean).join(" or ") || null : null;
  const details: string[] = [];
  if (r.larger && (r.larger.pattern || r.larger.direction)) {
    const tf = tfWords(r.larger.timeframe);
    details.push(`Larger: ${[r.larger.direction, r.larger.pattern].filter(Boolean).join(" ")}${tf ? ` (${tf})` : ""}`);
  }
  if (r.unresolved && r.unresolved.legs?.length) {                                 // owner G0 round 4 fix 2
    const what = [r.unresolved.direction, r.unresolved.pattern].filter(Boolean).join(" ");
    details.push(`Largest not resolved${what ? ` (${what})` : ""}: ${r.unresolved.legs.join("; ")}`);
  }
  if (r.count_invalidation != null) {                                              // owner G0 round 5 fix 1
    const own = [r.wave?.pattern, r.wave?.label ? `wave ${r.wave.label}` : null].filter(Boolean).join(", ");
    details.push(`Invalid of the count${own ? ` (${own})` : ""}: ${price(r.count_invalidation)}`);
  }
  if (r.move?.wave && r.move.legs?.length) {                                       // owner G0 round 5 fix 2
    const of = [r.move.pattern, tfWords(r.move.timeframe)].filter(Boolean).join(", ");
    const legs = r.move.legs.map((l) => l.replace(/(?<=\bat )\d+(?:\.\d+)?/g, (m) => price(Number(m))));
    details.push(`New ${r.move.direction} move${of ? ` (${of})` : ""}: ${legs.join("; ")}`);
  }
  if (r.context && (r.context.leg || r.context.pattern)) {
    const of = [tfWords(r.context.timeframe), r.context.pattern].filter(Boolean).join(" ");
    details.push(`Context: ${r.context.leg ? `leg ${r.context.leg}` : ""}${r.context.leg && of ? " of " : ""}${of}`);
  }
  const review = reviewWords(r.review_note);                         // AMW-SELFREVIEW: the engine's own review line
  if (review) parts.push(review);
  if (r.count_note?.startsWith("Count: ")) details.push(r.count_note);  // ENG-COUNT: the drawn count's rule check
  const steps = (r.trade_map ?? []).filter((s) => typeof s?.step === "string" && s.step);
  const map = steps.length ? steps.map((s) => `${s.step} ${STEP_MARK[stepState(s.ok)]}`).join(" · ") : null;
  const mapSteps = steps.filter((s) => s.text).map((s) => `${STEP_MARK[stepState(s.ok)]} ${s.step}: ${s.text}`);
  return { text: parts.join(" · "), chip, details, map, mapSteps, check: checkOf(r.checklist), planB: planBText(r.plan_b, price) };
}

/** AMW-MAP: a trade-map step's mark - met, not met, not decided yet. */
export const STEP_MARK = { yes: "\u2705", no: "\u274C", open: "\u2022" } as const;
const stepState = (ok: boolean | null | undefined) => (ok === true ? "yes" : ok === false ? "no" : "open");

// --- the plan (data coordinates; built once per answer) ---------------------------------------------------------------------

export type Edge = "edge";
export interface PlanLine { t1: number; p1: number; t2: number | Edge; p2: number; color: string; width: number; dash: "solid" | "dashed";
  /** AMW-MAP: drawn on past (t2, p2) to the pane's right edge (a trend line). */
  extend?: boolean }
/** A horizontal line across the pane with its label at the right edge (dashed unless `dash` says otherwise). */
export interface PlanLevel { price: number; color: string; text: string; tier: number; dash?: "solid" | "dashed" }
export interface PlanRect { t1: number; t2: number | Edge; low: number; high: number; color: string; alpha: number }
export interface PlanDot { time: number; price: number; color: string }
/** A text at a point (above / below it), or at the right edge at a price (`edge`). */
export interface PlanLabel {
  text: string; tier: number; kind: "point" | "edge"; time: number; price: number; position: "above" | "below"; color: string;
  scale: number; bold: boolean;
  /** The pivot candle the label belongs to (no label may sit on it). */
  pivot?: { time: number; high: number; low: number };
}
export interface AmwPlan { lines: PlanLine[]; levels: PlanLevel[]; rects: PlanRect[]; dots: PlanDot[]; labels: PlanLabel[] }

type Candle = Pick<ChartBar, "timestamp" | "high" | "low" | "close">;

/** Default zoom (TD3): from the first degree-0 label (a few bars before it) to the last bar; null without a count. */
export function defaultZoom(reading: AmwReading | null | undefined, candles: readonly Pick<ChartBar, "timestamp">[],
  at: (iso: string) => number, policy: AmwPolicy = AMW_POLICY): { from: number; to: number } | null {
  const first = Math.min(...(reading?.labels ?? []).filter((l) => l.degree === 0).map((l) => at(l.at)).filter(Number.isFinite));
  if (!Number.isFinite(first) || !candles.length) return null;
  const times = candles.map((c) => seconds(c.timestamp));
  let i = times.findIndex((t) => t >= first);
  if (i < 0) i = times.length - 1;
  const from = times[Math.max(0, i - policy.zoomPadBars)], to = times[times.length - 1];
  return from < to ? { from, to } : null;
}

export interface PlanInput {
  reading: AmwReading; drawables: readonly AmwDrawable[]; candles: readonly Candle[]; at: (iso: string) => number;
  palette: AmwPalette; show: AmwLayers; price: PriceText; policy?: AmwPolicy; zones?: { above: AmwZone | null; below: AmwZone | null };
}

/** The layer's plan: what is drawn, in data coordinates, with each label's drop tier (TD1 / TD2). Pure. */
export function readingPlan(input: PlanInput): AmwPlan {
  const { reading: r, drawables, candles, at, palette, show, price } = input;
  const policy = input.policy ?? AMW_POLICY;
  const plan: AmwPlan = { lines: [], levels: [], rects: [], dots: [], labels: [] };
  if (!candles.length) return plan;
  const times = candles.map((c) => seconds(c.timestamp));
  const lastTime = times[times.length - 1];
  const bar = new Map(times.map((t, i) => [t, candles[i]]));
  const pivot = (time: number) => { const c = bar.get(time); return c ? { time, high: c.high, low: c.low } : undefined; };
  const side = (time: number, p: number, fallback: "above" | "below"): "above" | "below" => {
    const c = bar.get(time);
    return c ? (p >= (c.high + c.low) / 2 ? "above" : "below") : fallback;
  };
  const faded = (c: string) => withAlpha(c, policy.historyAlpha);
  const label = (l: Omit<PlanLabel, "text" | "scale" | "bold"> & { text: string; scale?: number; bold?: boolean }) =>
    plan.labels.push({ scale: 1, bold: false, ...l, text: short(l.text, policy) });

  // TD1.1 the count: degree 0 (larger, bold, the wave colour) joined by a thin line in time order; degree 1 smaller, lighter
  if (show.waves) {
    const inner = (l: AmwCountLabel) => l.kind === "inner";
    const before = (l: AmwCountLabel) => Date.parse(l.at) / 1000 < times[0];
    // AMW-MAP: the inner (sub-wave) labels of the completed legs only with "Inner waves"; each leg's set is drawn whole or
    // not at all (none of a leg's when one of them lies before the chart's first loaded bar)
    const outLegs = new Set(r.labels.filter((l) => inner(l) && before(l)).map((l) => legOf(r.labels, l)));
    const all = r.labels.filter((l) => !inner(l) || (show.inner && !outLegs.has(legOf(r.labels, l))))
      .map((l) => ({ ...l, t: at(l.at) })).filter((l) => Number.isFinite(l.t) && Number.isFinite(l.price));
    // owner G0 round 4 fix 3: a degree-1 pattern is drawn whole or not at all - none of it when a leg lies before the
    // chart's first loaded bar (that leg's label could not be shown)
    const cut = r.labels.some((l) => l.degree === 1 && !inner(l) && before(l));
    // REV-DRAW: a degree-1 label the engine wrote beside a degree-0 label on the same bar joins that label's text, so
    // neither is dropped for want of room ("C? (v)")
    const joined = besideJoined(all.filter((l) => !(cut && l.degree === 1 && !inner(l))));
    const pts = joined.sort((a, b) => a.t - b.t);
    const big = pts.filter((l) => l.degree === 0);
    const lastLeg = r.labels.filter((l) => l.degree === 0).length;      // legOf's index of the leg after the last degree-0 label
    // AMW-MAP: the line into a provisional label ("1?") is dashed - that leg may still be extending
    big.forEach((l, i) => { if (i > 0) plan.lines.push({ t1: big[i - 1].t, p1: big[i - 1].price, t2: l.t, p2: l.price, color: palette.wave, width: 1, dash: l.kind === "provisional" ? "dashed" : "solid" }); });
    pts.forEach((l, i) => {
      const prev = pts[i - 1]?.price, next = pts[i + 1]?.price;
      const guess = (prev != null && l.price >= prev) || (next != null && l.price >= next) ? "above" : "below";
      // TG-GRADE (order 14, section 8): with the one count tree, the forming wave's own legs (degree 1 after the last
      // degree-0 label, e.g. "(w) (x) (y)?") are this chart's count - never dropped for the label budget (overlap rules
      // still apply); their inner a-b-c (degree 2 / 3) stay in the inner style
      const forming = !!r.tree_line && l.degree === 1 && inner(l) && legOf(r.labels, l) === lastLeg;
      const deg0 = l.degree === 0, sub = inner(l) && !forming, maybe = l.kind === "provisional";
      const alpha = sub ? policy.innerAlpha : maybe ? policy.provisionalAlpha : deg0 ? 1 : policy.degree1Alpha;
      label({ text: l.label, tier: forming ? TIER.core : sub ? TIER.inner : maybe ? TIER.provisional : deg0 ? TIER.degree0 : TIER.degree1, kind: "point",
              time: l.t, price: l.price, position: side(l.t, l.price, guess), color: alpha === 1 ? palette.wave : withAlpha(palette.wave, alpha),
              scale: sub ? policy.innerScale : deg0 ? policy.degree0Scale : policy.degree1Scale, bold: !sub, pivot: pivot(l.t) });
    });
    // owner G0 round 6 fix 2: the new move's pivots (current degree, plain labels), the whole pattern or none of it
    const mv = (r.move_points ?? []).map((m) => ({ ...m, t: at(m.at) }));
    if (mv.length && mv.every((m) => Number.isFinite(m.t) && Date.parse(m.at) / 1000 >= times[0])) {
      const start = all.filter((l) => l.t <= mv[0].t).sort((a, b) => b.t - a.t)[0]?.price;
      mv.forEach((m, i) => {
        const before = i > 0 ? mv[i - 1].price : start;
        const pos = before != null ? (m.price >= before ? "above" : "below") : side(m.t, m.price, "above");
        label({ text: m.label, tier: TIER.degree1, kind: "point", time: m.t, price: m.price, position: pos,
                color: withAlpha(palette.wave, policy.degree1Alpha), scale: policy.degree1Scale, bold: true, pivot: pivot(m.t) });
      });
    }
    // owner G0 round 6 fix 4: the plan invalidation that is also the deciding level is one line, "Invalid / Decides"
    const same = r.status === "AMBIGUOUS" && r.invalidation != null && r.deciding_level != null
      && price(r.invalidation) === price(r.deciding_level);
    if (r.invalidation != null) plan.levels.push({ price: r.invalidation, color: palette.invalid, text: `${same ? "Invalid / Decides" : "Invalid"} ${price(r.invalidation)}`, tier: TIER.core });
    // AMBIGUOUS: the deciding level only - never the second label set
    if (r.status === "AMBIGUOUS" && r.deciding_level != null && !same) {
      plan.levels.push({ price: r.deciding_level, color: palette.key, text: `Decides ${price(r.deciding_level)}`, tier: TIER.core });
    }
  }
  // TG-GRADE section 8: on the decision chart T1 / T2 are the projections - the "Next" lines are not drawn twice
  if (show.next && !(show.plan && gradeOf(r)?.targets.length)) for (const v of r.next.slice(0, 2)) plan.levels.push({ price: v, color: palette.next, text: `Next ${price(v)}`, tier: TIER.core });

  // TG-GRADE (order 14, section 8): the plan of record on the decision chart - the area of record as a band from the
  // current count's start, and its levels right of the last bar: Trigger, Risk, T1, T2 (dashed while planned, solid once
  // READY) and Invalid. The same levels as the Telegram chart (engine_chart.grade_levels); nothing here is an order.
  const g = show.plan ? gradeOf(r) : null;
  const record = g?.area && g.area.low < g.area.high ? g.area : null;
  if (g) {
    const solid = GRADE_SOLID.has(String(g.state ?? ""));
    const dash = (real: boolean) => (real ? "solid" : "dashed") as "solid" | "dashed";
    const aim = g.side === "down" ? palette.resistance : palette.support;
    if (record) {
      const colour = g.side === "down" ? palette.zone_supply : palette.zone_demand;
      plan.rects.push({ t1: at(areaStart(r, candles[0].timestamp)), t2: "edge", low: record.low, high: record.high, color: colour, alpha: policy.recordAlpha });
      label({ text: `Area ${price(record.low)}-${price(record.high)}`, tier: TIER.core, kind: "edge", time: lastTime,
              price: (record.low + record.high) / 2, position: g.side === "down" ? "above" : "below", color: colour, bold: true });
    }
    const trig = g.trigger?.price;
    if (trig != null && Number.isFinite(trig)) plan.levels.push({ price: trig, color: palette.wave, tier: TIER.core,
      dash: dash(solid && !g.trigger?.planned), text: `Trigger ${g.side === "down" ? "<" : ">"}${price(trig)}` });
    const risk = g.sl?.price;
    if (risk != null && Number.isFinite(risk)) plan.levels.push({ price: risk, color: palette.invalid, tier: TIER.core, dash: dash(solid), text: `Risk ${price(risk)}` });
    for (const t of (g.targets ?? []).slice(0, 2)) {
      if (Number.isFinite(t.price)) plan.levels.push({ price: t.price, color: aim, tier: TIER.core, dash: dash(solid), text: `${t.name} ${price(t.price)}` });
    }
    // the plan's Invalid only when the count's Invalid line above is not the same price
    if (g.invalid != null && Number.isFinite(g.invalid) && !plan.levels.some((x) => x.text.startsWith("Invalid") && price(x.price) === price(g.invalid as number))) {
      plan.levels.push({ price: g.invalid, color: palette.invalid, tier: TIER.core, dash: "solid", text: `Invalid ${price(g.invalid)}` });
    }
  }

  // AMW-MAP: support / resistance - a solid line across the pane, "S 25,350 (3x)" / "R 26,140 (2x)" at the right edge
  if (show.sr) {
    for (const v of (r.sr_levels ?? []).slice(0, 3)) {
      if (!Number.isFinite(v.price)) continue;
      const support = v.kind === "support";
      plan.levels.push({ price: v.price, color: support ? palette.support : palette.resistance, dash: "solid", tier: TIER.lines,
                         text: `${support ? "S" : "R"} ${price(v.price)} (${v.touches}x)` });
    }
  }
  // AMW-MAP: trend lines and a channel's two lines - from the first point through the second, on to the right edge; valid
  // (3+ touches) solid, tentative dashed; up / lower channel green, down / upper channel red. The tag carries the line's
  // value at the last bar: "TL 25,700 (3)", "Channel low 25,640", "Channel high 26,120".
  if (show.lines) {
    const index = new Map(times.map((t, i) => [t, i]));
    for (const l of (r.trend_lines ?? []).slice(0, 4)) {
      const t1 = at(l.at1), t2 = at(l.at2);
      if (!Number.isFinite(t1) || !Number.isFinite(t2) || !(t2 > t1) || !Number.isFinite(l.price1) || !Number.isFinite(l.price2)) continue;
      const i1 = index.get(t1), i2 = index.get(t2);
      const value = i1 != null && i2 != null && i2 > i1
        ? l.price1 + ((l.price2 - l.price1) * (times.length - 1 - i1)) / (i2 - i1)
        : l.price1 + ((l.price2 - l.price1) * (lastTime - t1)) / (t2 - t1);
      const low = l.kind === "up" || l.kind === "channel_lower";
      const colour = low ? palette.support : palette.resistance;
      plan.lines.push({ t1, p1: l.price1, t2, p2: l.price2, color: colour, width: l.valid ? policy.validLineWidth : 1,
                        dash: l.valid ? "solid" : "dashed", extend: true });
      const text = l.kind === "channel_lower" ? `Channel low ${price(value)}` : l.kind === "channel_upper"
        ? `Channel high ${price(value)}` : `TL ${price(value)} (${l.touches})`;
      plan.labels.push({ text: text.slice(0, policy.maxLevelChars), tier: TIER.lines, kind: "edge", time: lastTime, price: value,
                         scale: 1, bold: false, color: colour, position: low ? "below" : "above" });
    }
  }

  // TD1.2 the important highs / lows: a small dot with its price; the last BOS / CHoCH as one short line
  if (show.keys) {
    for (const [list, pos] of [[r.key_highs, "above"], [r.key_lows, "below"]] as const) {
      for (const k of list.slice(0, 2)) {
        // Owner G0 round 2b fix 5: a key point older than the first loaded bar would snap onto the left edge as a stray
        // price tag - it is not on this chart, so it is not drawn.
        if (Date.parse(k.at) / 1000 < times[0]) continue;
        const t = at(k.at);
        if (!Number.isFinite(t)) continue;
        plan.dots.push({ time: t, price: k.price, color: palette.key });
        label({ text: price(k.price), tier: TIER.key, kind: "point", time: t, price: k.price, position: pos, color: palette.key,
                scale: policy.degree1Scale, pivot: pivot(t) });
      }
    }
  }
  // Owner G0 round 2 ("Default yes"): no BOS / CHoCH / MSS text by default; breaks only with Structure labels (TD2).
  // the latest RSI divergence (it goes with the layer, as before)
  const divs = drawables.filter((d) => d.concept === "divergence" && d.points.length >= 2);
  const lastDiv = divs.length ? divs.reduce((a, b) => (at(b.points[b.points.length - 1].at) >= at(a.points[a.points.length - 1].at) ? b : a)) : null;
  if (lastDiv) {
    const [a, b] = [lastDiv.points[0], lastDiv.points[lastDiv.points.length - 1]];
    plan.lines.push({ t1: at(a.at), p1: a.price, t2: at(b.at), p2: b.price, color: palette.divergence, width: 1, dash: lastDiv.style === "dashed" ? "dashed" : "solid" });
  }

  // TD1.3 zones: the nearest live one above / below the last price; the rest only with Zone history (faded)
  const zones = input.zones ?? readingZones(r, candles[candles.length - 1].close, areaStart(r, candles[0].timestamp));
  const picked = new Set([zones.above?.drawable, zones.below?.drawable].filter(Boolean));
  if (show.live) {
    for (const z of [zones.above, zones.below]) {
      if (!z || (record && z.low <= record.high && z.high >= record.low)) continue;     // TG-GRADE: the record area replaces it
      const colour = z.side === "S" ? palette.zone_supply : palette.zone_demand;
      plan.rects.push({ t1: at(z.start), t2: "edge", low: z.low, high: z.high, color: colour, alpha: policy.zoneAlpha });
      label({ text: zoneText(z, price), tier: TIER.core, kind: "edge", time: lastTime, price: (z.low + z.high) / 2,
              position: z.side === "S" ? "above" : "below", color: colour });
    }
  }
  if (show.history) {
    for (const d of drawables.filter((x) => isZone(x) && !picked.has(x))) {
      const z = zoneOf(d), colour = faded(z.side === "S" ? palette.zone_supply : palette.zone_demand);
      const t1 = at(z.start), t2 = at(z.end);
      plan.rects.push({ t1, t2: t2 >= lastTime ? "edge" : t2, low: z.low, high: z.high, color: colour, alpha: policy.zoneAlpha * policy.historyAlpha });
      // Owner 16 Dec ("see how crowded it is, not one is logical"): an ended zone (dead / broken / swap, the engine's own
      // state) keeps its faded box but no price tag - only a live zone's tag can carry a decision.
      // ZONE-LTP: a zone on the wrong side of the last price (demand above it, supply below it) is no tag either
      if (!isEndedZone(d) && onOwnSide(z.side, z.low, z.high, candles[candles.length - 1].close)) label({ text: zoneText(z, price), tier: TIER.history, kind: "point", time: t1, price: z.high, position: "above", color: colour });
    }
  }

  // TD2 the extra layers (off by default): structure text, sweeps, the alternate count, channels, Fibonacci, ...
  for (const d of drawables) {
    if (!d.points.length) continue;
    if (d.concept === "structure") {
      const sweep = SWEEP.test(d.label ?? "");
      if (sweep ? !show.sweeps : !show.structure) continue;
      shapesOf(d, palette.structure, sweep ? TIER.sweep : TIER.structure);
      continue;
    }
    const key = EXTRA_OF[d.concept];
    if (key && show[key]) shapesOf(d, faded(palette[d.concept]), TIER.extra);
  }
  return plan;

  function shapesOf(d: AmwDrawable, colour: string, tier: number) {
    const pts = d.points.map((p) => ({ t: at(p.at), p: p.price })).filter((p) => Number.isFinite(p.t) && Number.isFinite(p.p));
    if (!pts.length) return;
    const dash = d.style === "dashed" ? "dashed" : "solid";
    const text = d.label ?? "";
    if (d.kind === "polyline" || d.kind === "line") {
      pts.forEach((p, i) => { if (i > 0) plan.lines.push({ t1: pts[i - 1].t, p1: pts[i - 1].p, t2: p.t, p2: p.p, color: colour, width: 1, dash }); });
      const end = pts[pts.length - 1];
      if (text && pts.length > 1) label({ text, tier, kind: "point", time: end.t, price: end.p, position: end.p >= pts[pts.length - 2].p ? "above" : "below", color: colour });
    } else if (d.kind === "level") {
      const t2 = pts.length > 1 ? pts[pts.length - 1].t : lastTime;
      plan.lines.push({ t1: pts[0].t, p1: pts[0].p, t2, p2: pts[0].p, color: colour, width: 1, dash });
      if (text) label({ text, tier, kind: "point", time: Math.min(t2, lastTime), price: pts[0].p, position: "above", color: colour });
    } else if (d.kind === "box") {
      const lo = Math.min(...pts.map((p) => p.p)), hi = Math.max(...pts.map((p) => p.p));
      const t1 = Math.min(...pts.map((p) => p.t)), t2 = Math.max(...pts.map((p) => p.t));
      plan.rects.push({ t1, t2: t2 >= lastTime ? "edge" : t2, low: lo, high: hi, color: colour, alpha: policy.zoneAlpha * policy.historyAlpha });
      if (text) label({ text, tier, kind: "point", time: t1, price: hi, position: "above", color: colour });
    } else {
      const p = pts[0];
      if (d.kind === "marker" && !text) plan.dots.push({ time: p.t, price: p.p, color: colour });
      else if (text) label({ text, tier, kind: "point", time: p.t, price: p.p, position: side(p.t, p.p, "above"), color: colour, pivot: pivot(p.t) });
    }
  }
}

/** AMW-MAP: the leg an inner label belongs to - the index of the first degree-0 label at or after it (the leg's end). */
function legOf(labels: readonly AmwCountLabel[], l: AmwCountLabel): number {
  const t = Date.parse(l.at);
  const ends = labels.filter((x) => x.degree === 0).map((x) => Date.parse(x.at)).sort((a, b) => a - b);
  const i = ends.findIndex((e) => e >= t);
  return i < 0 ? ends.length : i;
}

// --- TD3: the declutter (pane pixels; run at every paint) --------------------------------------------------------------------

export interface PlacedLabel { label: PlanLabel; rect: Rect; size: number; leader: { x1: number; y1: number; x2: number; y2: number } | null }

/** REV-DRAW (owner 16 Dec): the labels with each degree-1 label that is `beside` a degree-0 label on the same bar written
 * into that label ("C? (v)"); a `beside` with no such label stays a label of its own. Pure. */
export function besideJoined<L extends { t: number; label: string; degree: number; beside?: string | null }>(labels: readonly L[]): L[] {
  const parentOf = (l: L) => (l.degree === 1 && l.beside
    ? labels.find((p) => p.degree === 0 && p.t === l.t && p.label === l.beside) : undefined);
  const extra = new Map<L, string[]>();
  for (const l of labels) {
    const p = parentOf(l);
    if (p) extra.set(p, [...(extra.get(p) ?? []), l.label]);
  }
  return labels.filter((l) => !parentOf(l)).map((l) => (extra.has(l) ? { ...l, label: [l.label, ...extra.get(l)!].join(" ") } : l));
}

/** TD3.1: how many labels fit the plot width. */
export function labelBudget(width: number, policy: AmwPolicy = AMW_POLICY): number {
  const rate = width < policy.phoneWidth ? policy.phoneLabelsPer100px : policy.labelsPer100px;
  return Math.max(0, Math.floor((width / 100) * rate));
}

/** TD3.1: drop whole tiers in DROP_ORDER while over the budget (zoomed out: degree 0 only); the rest is never dropped here. */
export function withinBudget<T extends { tier: number }>(items: readonly T[], budget: number,
  order: readonly number[] = DROP_ORDER): T[] {
  let kept = [...items];
  for (const tier of order) {
    if (kept.length <= budget) break;
    kept = kept.filter((i) => i.tier !== tier);
  }
  return kept;
}

const fontPx = (c: Converters) => c.labelStyle?.fontPx ?? BAND_LABEL_FONT_PX;
const sizeOf = (l: PlanLabel, c: Converters) => Math.round(fontPx(c) * l.scale);
/** A text's width: the canvas's own measure in its font, else a generous estimate. */
const widthOf = (text: string, size: number, bold: boolean, c: Converters) =>
  Math.ceil(c.measure ? c.measure(text, canvasFont(size, bold)) : text.length * size * (bold ? 0.68 : 0.62));

/** Keeps a box inside the plot (TD3: no label cut off at any width). */
export function clampRect(r: Rect, c: Pick<Converters, "width" | "height">, pad: number): Rect {
  const x = Math.min(Math.max(r.x, pad), Math.max(pad, c.width - pad - r.w));
  const y = Math.min(Math.max(r.y, pad), Math.max(pad, c.height - pad - r.h));
  return { ...r, x, y };
}

const grow = (r: Rect, m: number): Rect => ({ x: r.x - m, y: r.y - m, w: r.w + 2 * m, h: r.h + 2 * m });

/** TD3.1 / TD3.2: the labels on screen within the budget, each placed clear of every other label and of every pivot
 * candle (moved outward from its pivot - a thin leader line then joins them), right-edge labels stacked, every box inside
 * the plot. A label with no free spot is dropped, except a degree-0 wave label (placed at its nearest spot). Pure. */
export function placeLabels(labels: readonly PlanLabel[], c: Converters, policy: AmwPolicy = AMW_POLICY): PlacedLabel[] {
  const inX = (x: number) => x >= 0 && x <= c.width, inY = (y: number) => y >= 0 && y <= c.height;
  const onScreen = labels.flatMap((l) => {
    const x = l.kind === "edge" ? c.width : c.x(l.time), y = c.y(l.price);
    return x == null || y == null || !inX(x) || !inY(y) ? [] : [{ l, x, y }];
  });
  const kept = withinBudget(onScreen.map((o) => ({ ...o, tier: o.l.tier })), labelBudget(c.width, policy),
    c.width < policy.phoneWidth ? PHONE_DROP_ORDER : DROP_ORDER);
  const pivots: Rect[] = kept.flatMap(({ l }) => {
    if (!l.pivot) return [];
    const span = c.span?.(l.pivot.time, l.pivot.time + 1);
    const x = c.x(l.pivot.time), yh = c.y(l.pivot.high), yl = c.y(l.pivot.low);
    if (x == null || yh == null || yl == null) return [];
    const [x1, x2] = span ? [span.x1, span.x2] : [x - 3, x + 3];
    return [{ x: x1, y: Math.min(yh, yl), w: Math.max(1, x2 - x1), h: Math.max(1, Math.abs(yl - yh)) }];
  });
  const controls: readonly Rect[] = c.avoid ?? [];
  // owner G0 round 6 fix 5: a right-edge level text (Next, area, Invalid) never sits over a candle (wicks included)
  const candles: readonly Rect[] = c.ranges?.() ?? c.bodies?.() ?? [];
  const taken: Rect[] = [...controls];
  const out: PlacedLabel[] = [];
  /** Spots beyond the usual nudges: up / down on both sides of the pivot, then left of it. */
  const farOut = (x: number, y: number, w: number, h: number, step: number): Rect[] => {
    const spots: Rect[] = [];
    for (let k = policy.nudgeSteps + 1; k <= 4 * policy.nudgeSteps; k += 1) {
      for (const dy of [-(policy.gap + h + k * step), policy.gap + k * step]) spots.push({ x: x - w / 2, y: y + dy, w, h });
    }
    for (let j = 1; j <= 4 * policy.edgeShifts; j += 1) {
      spots.push({ x: x - w / 2 - j * (w + policy.margin), y: y - h / 2, w, h }, { x: x - w / 2 + j * (w + policy.margin), y: y - h / 2, w, h });
    }
    // the nearest spot to the pivot first (owner G0 round 6: a label pushed off by a control stays close to its pivot)
    const d = (r: Rect) => Math.hypot(r.x + r.w / 2 - x, r.y + r.h / 2 - y);
    return spots.map((r) => clampRect(r, c, policy.pad)).sort((a, b) => d(a) - d(b));
  };
  const order = [...kept].sort((a, b) => b.tier - a.tier || (a.l.kind === "edge" ? 1 : 0) - (b.l.kind === "edge" ? 1 : 0) || a.l.time - b.l.time);
  for (const { l, x, y } of order) {
    const size = sizeOf(l, c);
    const w = widthOf(l.text, size, l.bold, c), h = size + 2;
    const step = h + policy.margin;
    const cands: Rect[] = [];
    if (l.kind === "edge") {
      const base = { x: c.width - policy.pad - w, y: y - h / 2, w, h };
      // on its line first (at the edge, else moved left - clear of the view controls), then stacked above / below it
      const away = l.position === "below" ? 1 : -1;
      for (let k = 0; k <= policy.nudgeSteps; k += 1) {
        for (let j = 0; j <= policy.edgeShifts; j += 1) {
          const x = base.x - j * (w + 4 * policy.margin);
          cands.push({ ...base, x, y: base.y + away * k * step }, { ...base, x, y: base.y - away * k * step });
        }
      }
    } else {
      const above = l.position === "above";
      const y0 = above ? y - policy.gap - h : y + policy.gap;
      for (let k = 0; k <= policy.nudgeSteps; k += 1) {
        const yk = above ? y0 - k * step : y0 + k * step;
        cands.push({ x: x - w / 2, y: yk, w, h }, { x: x + policy.margin, y: yk, w, h }, { x: x - w - policy.margin, y: yk, w, h });
      }
    }
    const clear = (r: Rect) => !taken.some((t) => overlaps(grow(r, policy.margin / 2), t)) && !pivots.some((p) => overlaps(r, p))
      && (l.kind !== "edge" || !candles.some((p) => overlaps(r, p)));
    let rect: Rect | null = null;
    for (const cand of cands) {
      const r = clampRect(cand, c, policy.pad);
      if (clear(r)) { rect = r; break; }
    }
    // fix 5: a right-edge text with no spot near its line clear of the candles is left out (its line and the strip
    // still carry the level) - never drawn over candles
    if (!rect && l.kind === "edge") continue;
    if (!rect) {
      // dropped (the budget's order already ran) - except a wave label: owner G0 round 4 fix 3, a pattern is drawn with
      // every leg label, so a degree-0 / degree-1 label takes its nearest spot that is clear of the chart's controls
      // (fix 4: never under Auto / Reset or any other control), farther out when the near ones are all under one
      // (TG-GRADE: the forming wave's legs, core tier, are wave labels too)
      if (l.tier !== TIER.degree0 && l.tier !== TIER.degree1 && l.tier !== TIER.core) continue;
      const free = (r: Rect) => !controls.some((t) => overlaps(r, t));
      rect = cands.map((cand) => clampRect(cand, c, policy.pad)).find(free) ?? farOut(x, y, w, h, step).find(free)
        ?? clampRect(cands[0], c, policy.pad);
    }
    taken.push(rect);
    let leader: PlacedLabel["leader"] = null;
    if (l.kind === "point") {
      const cx = rect.x + rect.w / 2;
      const edgeY = rect.y + rect.h <= y ? rect.y + rect.h : rect.y >= y ? rect.y : null;
      const natural = l.position === "above" ? y - policy.gap - h / 2 : y + policy.gap + h / 2;
      const moved = Math.abs(rect.y + rect.h / 2 - natural) > 1 || Math.abs(cx - x) > rect.w / 2;
      if (moved && edgeY != null) leader = { x1: x, y1: y, x2: Math.min(Math.max(x, rect.x), rect.x + rect.w), y2: edgeY };
    }
    out.push({ label: l, rect, size, leader });
  }
  return out;
}

const dot = (x: number, y: number, r: number): [number, number][] =>
  Array.from({ length: 8 }, (_, i) => [x + r * Math.cos((i * Math.PI) / 4), y + r * Math.sin((i * Math.PI) / 4)] as [number, number]);

/** The plan as pane shapes for one paint: zones and lines under the candles, the labels (bold, no box) above them. */
export function readingShapes(plan: AmwPlan, c: Converters, policy: AmwPolicy = AMW_POLICY): Shape[] {
  const out: Shape[] = [];
  const xOf = (t: number | Edge) => (t === "edge" ? c.width : c.x(t));
  for (const r of plan.rects) {
    const x1 = c.x(r.t1), x2 = xOf(r.t2), yh = c.y(r.high), yl = c.y(r.low);
    if (x2 == null || yh == null || yl == null) continue;
    const left = x1 == null ? 0 : Math.max(0, x1);
    if (left >= c.width || x2 <= left) continue;
    out.push({ type: "rect", x: left, y: Math.min(yh, yl), w: Math.min(c.width, x2) - left, h: Math.max(1, Math.abs(yl - yh)), fill: withAlpha(r.color, r.alpha) });
  }
  for (const s of plan.lines) {
    const x1 = c.x(s.t1), x2 = xOf(s.t2), y1 = c.y(s.p1), y2 = c.y(s.p2);
    if (x1 == null || x2 == null || y1 == null || y2 == null) continue;
    // AMW-MAP: a trend line goes on past its second point to the right edge (the same slope on screen)
    const [xe, ye] = s.extend && x2 > x1 && c.width > x2 ? [c.width, y1 + ((y2 - y1) * (c.width - x1)) / (x2 - x1)] : [x2, y2];
    out.push({ type: "segment", x1, y1, x2: xe, y2: ye, color: s.color, width: s.width, dash: s.dash });
  }
  const levelLabels: PlanLabel[] = [];
  for (const v of plan.levels) {
    const y = c.y(v.price);
    if (y == null || y < 0 || y > c.height) continue;
    out.push({ type: "segment", x1: 0, y1: y, x2: c.width, y2: y, color: v.color, width: 1, dash: v.dash ?? "dashed" });
    // two Next levels closer than one label height share one label ("Next 23,225-23,256", as the strip says): two
    // labels there would each sit on the other's line and read as struck through
    const near = v.text.startsWith("Next ") ? levelLabels.find((l) => l.text.startsWith("Next ") && !l.text.includes("-")
      && Math.abs((c.y(l.price) ?? Infinity) - y) < fontPx(c) + 4) : undefined;
    if (near) { near.text = `${near.text}-${v.text.slice(5)}`; continue; }
    levelLabels.push({ text: v.text.slice(0, policy.maxLevelChars), tier: v.tier, kind: "edge", time: 0, price: v.price, position: "above",
                       color: v.color, scale: 1, bold: false });
  }
  for (const d of plan.dots) {
    const x = c.x(d.time), y = c.y(d.price);
    if (x == null || y == null) continue;
    out.push({ type: "polygon", points: dot(x, y, policy.dotRadius), fill: d.color });
  }
  for (const p of placeLabels([...plan.labels, ...levelLabels], c, policy)) {
    if (p.leader) out.push({ type: "segment", ...p.leader, color: withAlpha(p.label.color, policy.leaderAlpha), width: 1, dash: "solid" });
    out.push({ type: "text", x: p.rect.x + p.rect.w / 2, y: p.rect.y + p.rect.h / 2, text: p.label.text, color: p.label.color,
               align: "center", baseline: "middle", top: true, size: p.size, ...(p.label.bold ? { bold: true as const } : {}) });
  }
  return out;
}
