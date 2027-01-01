import { useEffect, useMemo, useState, type ReactNode } from "react";
import { request } from "../api/client";
import type { LayerData } from "../charting/engine";
import type { LightweightEngine } from "../charting/lightweight";
import { BAND_LABEL_FONT_PX, overlaps, type Converters, type Rect, type Shape } from "../charting/geometry";
import { cx } from "../components/primitives/cx";
import { formatDateIST, formatTimeIST } from "../ui/format";
import { readAmwPalette, type AmwPalette } from "./amwLayer";
import { AMW_POLICY, TIER, levelText, onOwnSide, readingShapes, type AmwPlan, type PlanLabel, type PlanLine, type PlanRect } from "./amwReading";
import { withAlpha } from "./chartTheme";
import type { ChartBar, TimeframeId } from "./timeframes";

/**
 * Owner decision 8 Dec (flag `amw_vision`, ui_v2): the "Vision plan" layer - the CURRENT plan the vision analyst already
 * stored for NIFTY (GET /api/charts/layers/vision-plan), drawn as it is. No new read, display only, it touches no order.
 * - each plan area a translucent band (buyer side in the demand colour, seller side in the supply colour);
 * - one "Invalid <price>" line and one "Decides <price>" line (the same price: ONE "Invalid / Decides <price>" line);
 * - a dashed "Next <price>" line per plan (its first projection);
 * - the labels right-aligned at the plot's right edge on their own lines (stacked with a leader when two meet); colours
 *   only from the chart tokens (`--chart-amw-*`).
 * A small strip above the chart: "Vision plan · Not reviewed|Approved|Broken · <IST time it was made>".
 * ON by default on NIFTY where the flag is on; the trader can turn it off in Indicators (stored as `vision_plan:off`).
 * Order "terminal waves": on 5m / 15m / 1h / D the layer draws what the read's Telegram chart of that timeframe drew
 * (`draw` of the reply): bold wave labels at the candle's high / low coloured by degree (larger / current / forming,
 * `--chart-vision-*`), a higher timeframe's labels on the candle that holds them, book wave lines from their two pivots
 * extended right, zones from their base candle to the right edge, short right-aligned tags (SL, T1-T3, Invalid, Decides,
 * Exp. open) - all placed by the AMW reading renderer (no label on another, on a pivot candle or under a chart control).
 */
export const VISION_PLAN_LAYER_ID = "vision_plan";
export const VISION_PLAN_LABEL = "Vision plan";
export const BAND_ALPHA = 0.12;
export const REFRESH_MS = 3 * 60_000;
const NIFTY = new Set(["NIFTY", "NIFTY 50", "NIFTY50"]);

export type VisionStatus = "NOT_REVIEWED" | "APPROVED" | "BROKEN";
export interface VisionArea { plan: number | string | null; side: "buyer" | "seller" | null; low: number; high: number;
  /** AMW-SCN S5: the scenario whose area this is (a plan with a scenario set only). */
  scenario?: string | null }
export interface VisionPrice { plan: number | string | null; price: number }
export interface VisionDrawLabel { time: string; end?: string; at: "high" | "low"; text: string; degree: string; price: number; tf?: string }
/** Prompt v2.9 (owner 11 Dec): an Elliott wave line or a classic trend / channel line (kept apart; a line that is both is
 * drawn once with both names). Older replies carry no family = an Elliott line. */
export type VisionLineFamily = "elliott" | "trendline" | "channel_upper" | "channel_lower";
export interface VisionDrawLine { t1: string; p1: number; t2: string; p2: number; extend: boolean; kind: string; value_at_last_bar: number | null;
  family?: VisionLineFamily; touches?: number | null; valid?: boolean }
export interface VisionDrawZone { kind: "plan_area" | "demand" | "supply" | "rez"; proximal: number; distal: number; from_time: string | null; role: "demand" | "supply" | null;
  scenario?: string | null }
/** AMW-SCN S5: the scenario live now (its area, SL, T1, T2). */
export interface VisionLiveScenario { id: string; side: "buyer" | "seller" | null; low: number | null; high: number | null; sl: number | null; t1: number | null; t2: number | null }
export type VisionLevelKind = "sl" | "t1" | "t2" | "t3" | "invalid" | "decides" | "exp_open" | "level" | "support" | "resistance"
  | "trigger";                                     // TG-GRADE: the plan of record's trigger
export interface VisionDrawLevel { kind: VisionLevelKind; price: number; touches?: number }
export interface VisionDraw { tf: string; labels: VisionDrawLabel[]; lines: VisionDrawLine[]; zones: VisionDrawZone[]; levels: VisionDrawLevel[]; last_time: string | null }
export interface VisionPlanReply {
  on: boolean; reason?: string | null; plan?: null;
  status?: VisionStatus; approved?: boolean; created_at?: string | null; mode?: string | null;
  areas?: VisionArea[]; invalidation?: number | null; deciding?: number | null; next?: VisionPrice[]; plan_inval?: VisionPrice[];
  /** Order "terminal waves": what the read drew on this timeframe's Telegram chart (null: no drawing of it). */
  draw?: VisionDraw | null;
  /** AMW-FALLBACK: "engine" while the AI read is not available (the engine read of record), with its tag. */
  source?: "vision" | "engine"; tag?: string | null;
  /** AMW-SCN S5 (a plan with a scenario set only): the active scenario id (null = no active plan), the broken ones, and the
   * active scenario's levels. */
  active?: string | null; broken?: string[]; live?: VisionLiveScenario | null;
}

/** AMW-SCN S5: the scenario view of a reply, or null when the plan has no scenario set (drawn as before). */
export interface ScenarioView { active: string | null; broken: ReadonlySet<string>; live: VisionLiveScenario | null }
export function scenarioView(r: VisionPlanReply | null): ScenarioView | null {
  if (!r || !Array.isArray(r.broken)) return null;
  return { active: r.active ?? null, broken: new Set(r.broken), live: r.live ?? null };
}
/** A scenario area that is not the live one: broken (muted, tag + " broken") or waiting (muted). Never a live area. */
export function scenarioMuted(sid: string | null | undefined, v: ScenarioView | null): "broken" | "waiting" | null {
  if (!v || !sid) return null;
  if (v.broken.has(sid)) return "broken";
  return sid === v.active ? null : "waiting";
}
export const BROKEN_WORD = " broken";
export const MUTED_ALPHA_SHARE = 0.5;

/** AMW-FALLBACK: the tag of the engine read of record (the server sends the same words). */
export const ENGINE_TAG = "ENGINE READ (AI unavailable)";
export const isEngineRead = (r: VisionPlanReply | null) => !!r && r.source === "engine";

export const isNiftySymbol = (symbol: string) => NIFTY.has(symbol.trim().toUpperCase());

export function isVisionPlanReply(x: unknown): x is VisionPlanReply {
  const r = x as Partial<VisionPlanReply> | null;
  return !!r && typeof r.on === "boolean";
}

/** A reply that carries a plan to draw. */
export const hasPlan = (r: VisionPlanReply | null): r is VisionPlanReply & { status: VisionStatus } =>
  !!r && r.on && r.plan !== null && typeof r.status === "string";

/** The read's timeframe of a chart timeframe (null: the read draws no chart of it - the plan levels only). */
export function visionTimeframe(tf: TimeframeId | undefined): string | null {
  const map: Partial<Record<TimeframeId, string>> = { "5min": "5m", "15min": "15m", "60min": "1h", day: "1d" };
  return (tf && map[tf]) ?? null;
}

export const visionPlanApi = {
  layer: (symbol: string, tf?: string | null) =>
    request<VisionPlanReply>(`/charts/layers/vision-plan?${new URLSearchParams(tf ? { symbol, tf } : { symbol }).toString()}`),
};

export const STATUS_WORDS: Record<VisionStatus, string> = { NOT_REVIEWED: "Not reviewed", APPROVED: "Approved", BROKEN: "Broken" };

/** Owner order LIVE-CHART (4): the stored plan was not read today (IST) - the daily read did not run. */
export const NO_PLAN_TODAY = "No plan today";

/** The IST calendar day of an instant (days since 1970-01-01 in IST); null when not a time. Pure. */
const istDay = (ms: number) => Math.floor((ms + 19_800_000) / 86_400_000);

/** True when the stored plan was made (its last read) on an earlier IST day than `nowMs`. A plan with no time is old. Pure. */
export function planNotToday(r: VisionPlanReply, nowMs: number): boolean {
  const made = r.created_at ? Date.parse(r.created_at) : NaN;
  return !Number.isFinite(made) || istDay(made) < istDay(nowMs);
}

/** "Vision plan · Approved · 8 Dec, 15:42 IST"; a plan not read today: "Vision plan · No plan today · last 10 Dec,
 * 08:20 IST" (its old status is not shown as if current); null: nothing to say. */
export function stripText(r: VisionPlanReply | null, nowMs: number = Date.now()): string | null {
  if (!r) return null;
  if (!hasPlan(r)) return r.on && r.reason ? `${VISION_PLAN_LABEL} · ${r.reason}` : null;
  const when = madeAt(r.created_at);
  if (planNotToday(r, nowMs)) return [VISION_PLAN_LABEL, NO_PLAN_TODAY, when ? `last ${when}` : null].filter(Boolean).join(" · ");
  return [VISION_PLAN_LABEL, isEngineRead(r) ? r.tag || ENGINE_TAG : null, STATUS_WORDS[r.status] ?? STATUS_WORDS.NOT_REVIEWED, when]
    .filter(Boolean).join(" · ");
}

/** When the plan was made, in IST ("8 Dec, 15:42 IST"); null when not known. */
export function madeAt(iso: string | null | undefined): string | null {
  return iso && Number.isFinite(Date.parse(iso)) ? `${formatDateIST(iso, { year: false })}, ${formatTimeIST(iso)}` : null;
}

// --- the plan in data coordinates (pure) ------------------------------------------------------------------------------------

export interface PlanBand { low: number; high: number; color: string; side: "buyer" | "seller" | null; muted?: "broken" | "waiting" }
export interface PlanLevelLine { price: number; color: string; dash: "solid" | "dashed"; text: string; kind: "invalid" | "decides" | "both" | "next" }
export interface VisionDrawing { bands: PlanBand[]; lines: PlanLevelLine[] }

export function visionDrawing(r: VisionPlanReply | null, palette: Pick<AmwPalette, "zone_demand" | "zone_supply" | "invalid" | "key" | "next">,
  price: (p: number) => string = (p) => levelText(p, true)): VisionDrawing | null {
  if (!hasPlan(r)) return null;
  const ok = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
  const view = scenarioView(r);
  const bands = (r.areas ?? []).filter((a) => ok(a.low) && ok(a.high)).map((a) => {
    const muted = scenarioMuted(a.scenario, view);                   // AMW-SCN S5: only the active scenario's area is live
    return { low: Math.min(a.low, a.high), high: Math.max(a.low, a.high), side: a.side, ...(muted ? { muted } : {}),
      color: muted ? palette.key : a.side === "seller" ? palette.zone_supply : a.side === "buyer" ? palette.zone_demand : palette.key };
  });
  const lines: PlanLevelLine[] = [];
  const inv = ok(r.invalidation) ? r.invalidation : null, dec = ok(r.deciding) ? r.deciding : null;
  if (inv !== null && dec !== null && inv === dec) {
    lines.push({ price: inv, color: palette.invalid, dash: "solid", text: `Invalid / Decides ${price(inv)}`, kind: "both" });
  } else {
    if (inv !== null) lines.push({ price: inv, color: palette.invalid, dash: "solid", text: `Invalid ${price(inv)}`, kind: "invalid" });
    if (dec !== null) lines.push({ price: dec, color: palette.key, dash: "solid", text: `Decides ${price(dec)}`, kind: "decides" });
  }
  const seen = new Set<string>();
  for (const n of r.next ?? []) {
    const key = String(n.plan);
    if (!ok(n.price) || seen.has(key)) continue;                    // the first projection of each plan
    seen.add(key);
    lines.push({ price: n.price, color: palette.next, dash: "dashed", text: `Next ${price(n.price)}`, kind: "next" });
  }
  return bands.length || lines.length ? { bands, lines } : null;
}

// --- pane pixels (pure; run at every paint) ----------------------------------------------------------------------------------

export const LABEL_PAD = 4;
export const LEADER_ALPHA = 0.6;
export interface PlacedLineLabel { line: PlanLevelLine; rect: Rect; leader: { x: number; y1: number; y2: number } | null }
const charPx = (size: number) => size * 0.62;

/** Owner rule (G0 round 6 fix 5: text never over candles): every label is right-aligned in the plot's right-edge column,
 * ON its own price line (just above it). Two labels that would collide both stay in that column: the later one is
 * stacked directly above / below the earlier (the smallest shift), with a thin leader back to its line - never moved left
 * into the candles. Core lines first (Invalid / Decides keep their own line). Pure. */
export function placeLineLabels(lines: readonly PlanLevelLine[], c: Converters): PlacedLineLabel[] {
  const size = c.labelStyle?.fontPx ?? BAND_LABEL_FONT_PX;
  const h = size + 4;
  const taken: Rect[] = [...(c.avoid ?? [])];                          // never under a chart control (Auto / Reset)
  const out: PlacedLineLabel[] = [];
  const order = [...lines].sort((a, b) => Number(a.kind === "next") - Number(b.kind === "next"));
  const clampY = (y: number) => Math.min(Math.max(y, 0), Math.max(0, c.height - h));
  for (const line of order) {
    const y = c.y(line.price);
    if (y == null || y < 0 || y > c.height) continue;
    const w = Math.ceil(c.measure ? c.measure(line.text) : line.text.length * charPx(size)) + 2 * LABEL_PAD;
    const x = Math.max(0, c.width - LABEL_PAD - w);                       // the right-edge column, always
    const home = clampY(y - 1 - h);                                       // on its line (just above it)
    let rect: Rect = { x, y: home, w, h };
    if (taken.some((t) => overlaps(rect, t))) {
      // stacked directly above / below a label already placed: the free spot with the smallest shift from its line
      const spots = taken.flatMap((t) => [t.y - h, t.y + t.h]).map(clampY).map((yy) => ({ x, y: yy, w, h }))
        .filter((r) => !taken.some((t) => overlaps(r, t))).sort((a, b) => Math.abs(a.y - home) - Math.abs(b.y - home));
      if (spots.length) rect = spots[0];
    }
    taken.push(rect);
    const gap = rect.y > y ? rect.y - y : y - (rect.y + rect.h);
    out.push({ line, rect, leader: gap > 2 ? { x: rect.x + rect.w - LABEL_PAD, y1: rect.y > y ? rect.y : rect.y + rect.h, y2: y } : null });
  }
  return out;
}

/** The drawing as pane shapes: bands and lines under the candles, the labels (on a chip of the chart background) on top. */
export function visionShapes(d: VisionDrawing, c: Converters): Shape[] {
  const out: Shape[] = [];
  for (const b of d.bands) {
    const yh = c.y(b.high), yl = c.y(b.low);
    if (yh == null || yl == null) continue;
    const top = Math.min(yh, yl), height = Math.max(1, Math.abs(yl - yh));
    const a = b.muted ? MUTED_ALPHA_SHARE : 1;
    out.push({ type: "rect", x: 0, y: top, w: c.width, h: height, fill: withAlpha(b.color, BAND_ALPHA * a), stroke: withAlpha(b.color, 0.45 * a) });
  }
  for (const l of d.lines) {
    const y = c.y(l.price);
    if (y == null || y < 0 || y > c.height) continue;
    out.push({ type: "segment", x1: 0, y1: y, x2: c.width, y2: y, color: l.color, width: l.kind === "next" ? 1 : 2, dash: l.dash });
  }
  const size = c.labelStyle?.fontPx ?? BAND_LABEL_FONT_PX;
  const chip = c.labelStyle?.chip ? withAlpha(c.labelStyle.chip, 0.85) : "";
  for (const { line, rect, leader } of placeLineLabels(d.lines, c)) {
    if (leader) out.push({ type: "segment", x1: leader.x, y1: leader.y1, x2: leader.x, y2: leader.y2, color: withAlpha(line.color, LEADER_ALPHA), width: 1, dash: "solid" });
    if (chip) out.push({ type: "rect", ...rect, fill: chip, top: true });
    out.push({ type: "text", x: rect.x + rect.w - LABEL_PAD, y: rect.y + rect.h / 2, text: line.text, color: line.color, align: "right",
               baseline: "middle", top: true, size });
  }
  return out;
}

export function visionLayerData(d: VisionDrawing | null): LayerData | null {
  return d ? { paint: (c) => visionShapes(d, c) } : null;
}

// --- order "terminal waves": the read's own drawing (pure) ------------------------------------------------------------------

export type VisionPalette = AmwPalette & { larger: string; current: string; forming: string };
const DEGREE_TOKENS = { larger: ["chart-vision-larger", "255 213 79"], current: ["chart-vision-current", "206 147 216"],
                        forming: ["chart-vision-forming", "129 212 250"] } as const;

export function readVisionPalette(root: Element | null): VisionPalette {
  const style = root && typeof getComputedStyle === "function" ? getComputedStyle(root) : null;
  const read = ([name, fallback]: readonly [string, string]) =>
    `rgb(${(style?.getPropertyValue(`--${name}`).trim() || fallback).split(/\s+/).join(", ")})`;
  return { ...readAmwPalette(root), larger: read(DEGREE_TOKENS.larger), current: read(DEGREE_TOKENS.current), forming: read(DEGREE_TOKENS.forming) };
}

/** The label's degree as the Telegram charts colour it: larger (yellow), current (violet), forming (light blue). */
export function degreeOf(degree: string): "larger" | "current" | "forming" {
  const d = String(degree ?? "").trim().toLowerCase();
  if (["0", "larger", "large", "higher"].includes(d) || d.startsWith("larg")) return "larger";
  if (["2", "forming", "sub", "minor"].includes(d) || d.startsWith("form")) return "forming";
  return "current";
}

const LEVEL_WORD: Record<VisionLevelKind, string> = { sl: "SL", t1: "T1", t2: "T2", t3: "T3", invalid: "Invalid", decides: "Decides",
                                                      exp_open: "Exp. open ~", level: "Level", support: "S", resistance: "R",
                                                      trigger: "Trigger" };
const CLASSIC_WORDS = new Set(["line", "trendline", "trend line", "channel", "channel_upper", "channel_lower", "support", "resistance", "tl"]);
/** Owner 11 Dec (8f): support / lower channel line green, resistance / upper line red; a trend line by its slope (an up line is
 * support); an Elliott line keeps the wave-line colour. */
export function classicColor(ln: Pick<VisionDrawLine, "family" | "p1" | "p2">, palette: Pick<AmwPalette, "zone_demand" | "zone_supply">): string | null {
  if (ln.family === "channel_lower") return palette.zone_demand;
  if (ln.family === "channel_upper") return palette.zone_supply;
  if (ln.family === "trendline") return ln.p2 >= ln.p1 ? palette.zone_demand : palette.zone_supply;
  return null;
}
/** "Channel low 25,640", "Channel high 26,120", "TL 25,700 (3)" (+ " · <wave name>" when the line is also an Elliott line). */
export function classicTag(ln: Pick<VisionDrawLine, "family" | "kind" | "touches">, value: number,
  price: (p: number) => string = (p) => levelText(p, true)): string | null {
  const also = ln.kind && !CLASSIC_WORDS.has(ln.kind.trim().toLowerCase()) ? ` · ${ln.kind.trim()}` : "";
  if (ln.family === "channel_lower") return `Channel low ${price(value)}${also}`;
  if (ln.family === "channel_upper") return `Channel high ${price(value)}${also}`;
  if (ln.family === "trendline") return `TL ${price(value)}${ln.touches ? ` (${ln.touches})` : ""}${also}`;
  return null;
}
/** Owner 16 Dec (TD1.3 / PAR-D3 "at most the nearest zone above / below", "no crowded tags"): of the read's demand / supply
 * zones only the nearest demand at or below the last close and the nearest supply at or above it are drawn (one holding
 * the price counts as nearest); a plan area and a refined entry zone (REZ) always stay. Without a last close: all of them. */
export function nearestZones(zones: readonly VisionDrawZone[], last: number): VisionDrawZone[] {
  if (!Number.isFinite(last)) return [...zones];
  const edges = (z: VisionDrawZone) => [Math.min(z.proximal, z.distal), Math.max(z.proximal, z.distal)] as const;
  const demand = zones.filter((z) => z.kind === "demand" && edges(z)[0] <= last);
  const supply = zones.filter((z) => z.kind === "supply" && edges(z)[1] >= last);
  const d = demand.reduce<VisionDrawZone | null>((a, z) => (a == null || edges(z)[1] > edges(a)[1] ? z : a), null);
  const s = supply.reduce<VisionDrawZone | null>((a, z) => (a == null || edges(z)[0] < edges(a)[0] ? z : a), null);
  return zones.filter((z) => (z.kind !== "demand" && z.kind !== "supply") || z === d || z === s);
}

export const EXTEND_BARS = 40;                       // a wave line runs on this many bars past the last candle (off the pane)
const secs = (iso: string | null | undefined) => (iso ? Math.floor(Date.parse(iso) / 1000) : NaN);
const near = (a: number, b: number) => Math.abs(a - b) <= Math.max(1e-6 * Math.max(Math.abs(a), Math.abs(b)), 1e-9);

type Bar = Pick<ChartBar, "timestamp" | "high" | "low">;

/** The read's drawing of this timeframe as the AMW reading renderer's plan (data coordinates). Pure. */
export function visionPlan(d: VisionDraw | null | undefined, candles: readonly Bar[], palette: VisionPalette,
  price: (p: number) => string = (p) => levelText(p, true), view: ScenarioView | null = null): AmwPlan | null {
  if (!d) return null;
  const bars = candles.map((c) => ({ t: secs(c.timestamp), high: c.high, low: c.low })).filter((b) => Number.isFinite(b.t))
    .sort((a, b) => a.t - b.t);
  if (!bars.length) return null;
  const times = bars.map((b) => b.t);
  /** The candle holding time t: the latest start at or before it (null: before the first candle). */
  const at = (t: number): number => {
    let lo = 0, hi = times.length;
    while (lo < hi) { const mid = (lo + hi) >> 1; if (times[mid] <= t) lo = mid + 1; else hi = mid; }
    return lo - 1;
  };
  const last = bars.length - 1;
  const lastClose = candles.length ? Number((candles[candles.length - 1] as Partial<ChartBar>).close ?? NaN) : NaN;
  const step = bars.length > 1 ? bars[last].t - bars[last - 1].t : 60;
  const labels: PlanLabel[] = [];
  for (const l of d.labels ?? []) {
    // a higher timeframe's label the server could not place (`end`): the candle in [time, end) holding its high / low
    const t0 = secs(l.time), t1 = secs(l.end);
    const i = l.end ? bars.findIndex((b) => b.t >= t0 && b.t < t1 && near(l.at === "low" ? b.low : b.high, l.price)) : at(t0);
    if (i < 0) continue;
    const deg = degreeOf(l.degree);
    labels.push({ text: l.text, tier: TIER.degree0, kind: "point", time: bars[i].t, price: l.price,
                  position: l.at === "low" ? "below" : "above", color: palette[deg],
                  scale: deg === "larger" ? AMW_POLICY.degree0Scale : deg === "forming" ? AMW_POLICY.degree1Scale : 1, bold: true,
                  pivot: { time: bars[i].t, high: bars[i].high, low: bars[i].low } });
  }
  const rects: PlanRect[] = [];
  // AMW-SCN S5: a broken scenario's area is drawn muted with " broken" (never as a live area), even where ZONE-LTP would
  // hide it; a scenario area that is not the active one is muted; with no active scenario there is no live scenario area
  const shown = nearestZones(d.zones ?? [], lastClose);
  for (const z of d.zones ?? []) if (scenarioMuted(z.scenario, view) === "broken" && !shown.includes(z)) shown.push(z);
  for (const z of shown) {
    const low = Math.min(z.proximal, z.distal), high = Math.max(z.proximal, z.distal);
    const role = z.kind === "demand" || z.kind === "supply" ? z.kind : z.role;
    const muted = scenarioMuted(z.scenario, view);
    // ZONE-LTP: a demand area wholly above the last close, or a supply area wholly below it, is not drawn
    if (!muted && (role === "demand" || role === "supply") && !onOwnSide(role === "demand" ? "D" : "S", low, high, lastClose)) continue;
    const color = muted ? palette.key : role === "supply" ? palette.zone_supply : role === "demand" ? palette.zone_demand : palette.key;
    const i = z.from_time ? at(secs(z.from_time)) : 0;
    rects.push({ t1: bars[Math.max(0, i)].t, t2: "edge", low, high, color,
                 alpha: muted ? AMW_POLICY.zoneAlpha * MUTED_ALPHA_SHARE : AMW_POLICY.zoneAlpha });
    const word = z.kind === "demand" ? "D" : z.kind === "supply" ? "S" : "Area";
    // addendum 6: the refined entry zone keeps the read's own tag "REZ <proximal>-<distal>"
    const tag = (z.kind === "rez" ? `REZ ${price(z.proximal)}-${price(z.distal)}` : `${word} ${price(low)}-${price(high)}`)
      + (muted === "broken" ? BROKEN_WORD : "");
    labels.push({ text: tag, tier: TIER.core, kind: "edge", time: 0, price: (low + high) / 2,
                  position: "above", color, scale: 1, bold: false });
  }
  const lines: PlanLine[] = [];
  for (const ln of d.lines ?? []) {
    const i1 = at(secs(ln.t1)), i2 = at(secs(ln.t2));
    if (i1 < 0 || i2 < 0) continue;
    const classic = classicColor(ln, palette);
    const color = classic ?? palette.structure;
    const dash = classic && ln.valid === false ? "dashed" : "solid";       // 8f: 2 touches = tentative (dashed), 3+ = valid
    if (!ln.extend || i1 === i2) {
      lines.push({ t1: bars[i1].t, p1: ln.p1, t2: bars[i2].t, p2: ln.p2, color, width: 1.5, dash });
      continue;
    }
    const slope = (ln.p2 - ln.p1) / (i2 - i1);                          // per bar, as the read drew it
    const atLast = ln.p1 + slope * (last - i1);
    lines.push({ t1: bars[i1].t, p1: ln.p1, t2: bars[last].t + EXTEND_BARS * step, p2: atLast + slope * EXTEND_BARS, color, width: 1.5, dash });
    // owner 10 Dec: the tag names the price where the line is now on this chart (not where it was at the read)
    labels.push({ text: classicTag(ln, atLast, price) ?? `Line ${price(atLast)}`, tier: TIER.core, kind: "edge", time: 0, price: atLast,
                  position: "above", color, scale: 1, bold: false });
  }
  // AMW-SCN S5: the active scenario's SL / T1 / T2 are the live levels (none while no scenario is active)
  const planLevels = view
    ? [...(d.levels ?? []).filter((lv) => lv.kind !== "sl" && lv.kind !== "t1" && lv.kind !== "t2"),
       ...(["sl", "t1", "t2"] as const).flatMap((k) => {
         const p = view.live?.[k];
         return typeof p === "number" && Number.isFinite(p) ? [{ kind: k, price: p } as VisionDrawLevel] : [];
       })]
    : d.levels ?? [];
  for (const lv of planLevels) {
    const up = Number.isFinite(lastClose) ? lv.price >= lastClose : true;
    const color = lv.kind === "sl" || lv.kind === "invalid" ? palette.invalid : lv.kind === "decides" ? palette.trade_stop
      : lv.kind === "exp_open" || lv.kind === "trigger" ? palette.trade_entry : lv.kind === "level" ? palette.key : up ? palette.zone_demand : palette.zone_supply;
    const word = LEVEL_WORD[lv.kind] ?? LEVEL_WORD.level;
    if (lv.kind === "support" || lv.kind === "resistance") {               // 8f: a horizontal S/R across the window
      const c = lv.kind === "support" ? palette.zone_demand : palette.zone_supply;
      lines.push({ t1: bars[0].t, p1: lv.price, t2: "edge", p2: lv.price, color: c, width: 1.5, dash: "solid" });
      labels.push({ text: `${word} ${price(lv.price)}${lv.touches ? ` (${lv.touches}x)` : ""}`, tier: TIER.core, kind: "edge",
                    time: 0, price: lv.price, position: "above", color: c, scale: 1, bold: false });
      continue;
    }
    lines.push({ t1: bars[last].t, p1: lv.price, t2: "edge", p2: lv.price, color, width: 1.5, dash: "dashed" });
    labels.push({ text: lv.kind === "exp_open" ? `${word}${price(lv.price)}` : `${word} ${price(lv.price)}`, tier: TIER.core, kind: "edge",
                  time: 0, price: lv.price, position: "above", color, scale: 1, bold: false });
  }
  return labels.length || rects.length || lines.length ? { lines, levels: [], rects, dots: [], labels } : null;
}

/** The read's drawing as layer data: placed at every paint by the AMW reading renderer. */
/** The labels carry no box, so a horizontal tag line (SL, T1, Decides, Exp. open) would run through its own tag: each such
 * line is cut where a tag sits on it (a gap of LINE_GAP px each side). */
const LINE_GAP = 4;
export function clearTagLines(shapes: Shape[], c: Converters): Shape[] {
  const boxes = shapes.flatMap((s) => {
    if (s.type !== "text") return [];
    const size = s.size ?? BAND_LABEL_FONT_PX, w = c.measure ? c.measure(s.text, `${s.bold ? "700 " : ""}${size}px sans-serif`) : s.text.length * size * 0.68;
    const left = s.align === "right" ? s.x - w : s.align === "center" ? s.x - w / 2 : s.x;
    return [{ x1: left - LINE_GAP, x2: left + w + LINE_GAP, y1: s.y - size / 2, y2: s.y + size / 2 }];
  });
  return shapes.flatMap((s): Shape[] => {
    if (s.type !== "segment" || Math.abs(s.y1 - s.y2) > 0.5) return [s];
    const lo = Math.min(s.x1, s.x2), hi = Math.max(s.x1, s.x2);
    let parts: [number, number][] = [[lo, hi]];
    for (const b of boxes) {
      if (s.y1 < b.y1 || s.y1 > b.y2) continue;
      parts = parts.flatMap(([a, z]): [number, number][] => (b.x2 <= a || b.x1 >= z ? [[a, z]] : [[a, b.x1], [b.x2, z]].filter(([u, v]) => v - u > 1) as [number, number][]));
    }
    return parts.map(([a, z]) => ({ ...s, x1: a, x2: z, y2: s.y1 }));
  });
}

export function visionDrawData(plan: AmwPlan | null): LayerData | null {
  return plan ? { paint: (c) => clearTagLines(readingShapes(plan, c), c) } : null;
}

// --- the hook and the strip -----------------------------------------------------------------------------------------------------

function chartRoot(): Element | null {
  if (typeof document === "undefined") return null;
  return document.querySelector("[data-chart-theme]") ?? document.documentElement;
}

export interface VisionPlanState { reply: VisionPlanReply | null; loading: boolean; failed: boolean }
type Api = typeof visionPlanApi;

/** Reads the stored plan while `on` (again every REFRESH_MS: its status can change) and draws it on `engine`. */
export function useVisionPlanLayer(args: { engine: LightweightEngine | null; symbol: string; on: boolean; theme?: string;
  timeframe?: TimeframeId; candles?: readonly ChartBar[] }, api: Api = visionPlanApi): VisionPlanState {
  const { engine, symbol, on, theme, timeframe, candles } = args;
  const tf = visionTimeframe(timeframe);
  const [reply, setReply] = useState<VisionPlanReply | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const [tick, setTick] = useState(0);
  const active = on && isNiftySymbol(symbol);
  useEffect(() => {
    let live = true;
    if (!active) { setReply(null); setFailed(false); return () => { live = false; }; }
    setLoading(true);
    api.layer("NIFTY", tf).then(
      (r) => { if (live) { setReply(isVisionPlanReply(r) ? r : null); setFailed(!isVisionPlanReply(r)); } },
      () => { if (live) { setReply(null); setFailed(true); } },
    ).finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [api, active, tick, tf]);
  useEffect(() => {
    if (!active) return undefined;
    const id = window.setInterval(() => setTick((t) => t + 1), REFRESH_MS);
    return () => window.clearInterval(id);
  }, [active]);
  const palette = useMemo(() => (engine ? readVisionPalette(chartRoot()) : null), [engine, theme]);  // eslint-disable-line react-hooks/exhaustive-deps
  const data = useMemo(() => {
    if (!active || !palette) return null;
    // the read's own drawing where it drew this timeframe; the plan levels otherwise (as before)
    const drawn = hasPlan(reply) && reply.draw
      ? visionDrawData(visionPlan(reply.draw, candles ?? [], palette, undefined, scenarioView(reply))) : null;
    return drawn ?? visionLayerData(visionDrawing(reply, palette));
  }, [active, palette, reply, candles]);
  useEffect(() => {
    if (!engine) return undefined;
    engine.setLayer(VISION_PLAN_LAYER_ID, data);
    return () => engine.setLayer(VISION_PLAN_LAYER_ID, null);
  }, [engine, data]);
  return { reply: active ? reply : null, loading: active && loading, failed: active && failed };
}

const STATUS_CLASS: Record<VisionStatus, string> = { NOT_REVIEWED: "text-fg-muted", APPROVED: "text-up", BROKEN: "text-down" };

/** The small strip above the chart; nothing while the layer has nothing to say (flag off on the server, another symbol). */
export function VisionPlanStrip({ state, now }: { state: VisionPlanState; /** test only: the clock (ms) */ now?: number }) {
  const r = state.reply;
  if (!r || !r.on) return state.failed ? <Strip><span className="text-fg-muted">Not available now</span></Strip> : null;
  if (!hasPlan(r)) return r.reason ? <Strip><span className="text-fg-muted">{r.reason}</span></Strip> : null;
  const when = madeAt(r.created_at);
  if (planNotToday(r, now ?? Date.now())) {
    // LIVE-CHART (4): the daily read did not run today - never an old status shown as if it were today's
    return (
      <Strip>
        <span data-vision-status="NONE_TODAY" className="font-semibold text-fg-muted">{NO_PLAN_TODAY}</span>
        {when ? <><span aria-hidden className="text-fg-muted">·</span><span className="text-fg-muted tabular-nums">last {when}</span></> : null}
      </Strip>
    );
  }
  return (
    <Strip>
      {isEngineRead(r) ? (
        <span data-testid="vision-plan-engine-tag" className="rounded-pill bg-warn-tint px-space-2 py-px text-t12 font-semibold text-warn">
          {r.tag || ENGINE_TAG}
        </span>
      ) : null}
      <span data-vision-status={r.status} className={cx("font-semibold", STATUS_CLASS[r.status] ?? "text-fg-muted")}>{STATUS_WORDS[r.status] ?? STATUS_WORDS.NOT_REVIEWED}</span>
      {when ? <><span aria-hidden className="text-fg-muted">·</span><span className="text-fg-muted tabular-nums">{when}</span></> : null}
    </Strip>
  );
}

function Strip({ children }: { children: ReactNode }) {
  return (
    <div data-testid="vision-plan-strip" role="status" aria-label={VISION_PLAN_LABEL}
      className="flex min-w-0 flex-wrap items-center gap-x-space-2 gap-y-space-1 border-b border-subtle px-space-3 py-space-1 text-t12">
      <span className="font-semibold text-fg">{VISION_PLAN_LABEL}</span>
      <span aria-hidden className="text-fg-muted">·</span>
      {children}
    </div>
  );
}
