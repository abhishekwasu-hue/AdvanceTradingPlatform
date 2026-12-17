import { Info } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { request } from "../api/client";
import type { BandRole, LayerBand, LayerData, LayerLabel, LayerMark, LayerSegment, StudyLine } from "../charting/engine";
import type { LightweightEngine } from "../charting/lightweight";
import { cx } from "../components/primitives/cx";
import { rsi } from "../utils/indicators";
import { AMW_READING_TOGGLES, DEFAULT_AMW_LAYERS, defaultZoom, isAmwReading, levelText, readingPlan, readingZones, readingShapes,
         stripOf, type AmwLayers, type AmwReading, type AmwStrip } from "./amwReading";
import { AmwChecklist, AmwPlanBLine } from "./AmwChecklist";
import { withAlpha } from "./chartTheme";
import type { ChartBar, TimeframeId } from "./timeframes";
import { onCandles } from "./watchScreen";

/**
 * AMW-BOT B3 / B4 (flag `amw_a1_bot`, ui_v2): the "AMW A1" strategy layer - the AMW A1 engine's own drawing of this
 * chart (GET /api/charts/layers/amw-a1: the server reads the engine as of the last closed bar, once per closed bar, and
 * hands back only this timeframe's shapes). Drawn as given: projections dashed, faded from `light_from`, labels as
 * given; colours only from the `--chart-amw-*` tokens. B4: the only indicator it adds is the RSI pane with the owner's
 * own RSI period (from his AMW A1 settings; none set = no pane) and the engine's divergence lines on it.
 * Owner 8 Dec: OFF by default - shown only when the trader turns it on in Indicators (stored as `amw_a1` in the view).
 * A description of closed bars: it places, proposes and changes nothing.
 */
export const AMW_LAYER_ID = "amw_a1";
export const AMW_LABEL = "AMW A1";
export const AMW_RSI_GROUP = "amw_rsi";
export const LIGHT_ALPHA = 0.45;
export const BOX_ALPHA = 0.14;

export const AMW_CONCEPTS = ["wave", "wave_alt", "fib", "channel", "triangle", "setup", "zone_demand", "zone_supply", "structure",
  "trade_entry", "trade_stop", "trade_target", "divergence"] as const;
export type AmwConcept = (typeof AMW_CONCEPTS)[number];
export type AmwKind = "polyline" | "line" | "box" | "level" | "label" | "marker";

export interface AmwPoint { at: string; price: number }
export interface AmwDrawable {
  concept: AmwConcept; kind: AmwKind; timeframe: string; style: "solid" | "dashed" | "light"; light_from: number | null;
  label: string | null; points: AmwPoint[];
}
export interface AmwReply {
  schema?: string; on: boolean; reason: string | null; timeframe: string; as_of: string | null; rsi_period: number | null;
  timeframes: string[]; drawables: AmwDrawable[];
  /** Missing bars said in plain words beside the drawing - never a block (owner 5 Dec). */
  note?: string | null;
  /** The timeframes the read drew on (owner 5 Dec: a 15 min chart said "Nothing drawn yet" while it drew on 1 hour and 5 min). */
  drawn_on?: string[];
  /** AMW P13: the engine's reading of this timeframe (null / absent: an older answer - drawn as before). */
  reading?: AmwReading | null;
}
/** The timeframes AMW A1 counts on with the organisation's settings ("AMW A1 counts on 1 hour, 15 min and 5 min"). */
export interface AmwCounts { on: boolean; timeframes: string[]; text: string }

/** The sub-toggles, in the order the owner listed them. */
export const AMW_TOGGLES = [
  { key: "ew", label: "Elliott Wave" }, { key: "alt", label: "Alternate count" }, { key: "fib", label: "Fibonacci" },
  { key: "channels", label: "Channels" }, { key: "triangle", label: "Triangle thrust" }, { key: "setups", label: "Setups" },
  { key: "zones", label: "Demand-Supply" }, { key: "structure", label: "Market structure" }, { key: "trade", label: "Trade" },
] as const;
export type AmwToggle = (typeof AMW_TOGGLES)[number]["key"];
export type AmwShow = Record<AmwToggle, boolean>;
export const DEFAULT_AMW_SHOW: AmwShow = { ew: true, alt: true, fib: true, channels: true, triangle: true, setups: true, zones: true, structure: true, trade: true };

/** Which sub-toggle a concept belongs to (divergence: the layer itself - it goes with the RSI pane). */
export const TOGGLE_OF: Record<AmwConcept, AmwToggle | null> = {
  wave: "ew", wave_alt: "alt", fib: "fib", channel: "channels", triangle: "triangle", setup: "setups", zone_demand: "zones",
  zone_supply: "zones", structure: "structure", trade_entry: "trade", trade_stop: "trade", trade_target: "trade", divergence: null,
};

/** The colour token of each concept (styles/tokens.css, light / dark / colour-blind). */
export const AMW_TOKEN: Record<AmwConcept, string> = Object.fromEntries(
  AMW_CONCEPTS.map((k) => [k, `chart-amw-${k.replace("_", "-")}`])) as Record<AmwConcept, string>;
const ROLE: Partial<Record<AmwConcept, BandRole>> = { zone_demand: "demand", zone_supply: "supply" };

// The dark values, used when the stylesheet has not loaded (unit tests); tokens.css is the source.
const FALLBACK: Record<AmwConcept, string> = {
  wave: "129 140 248", wave_alt: "148 163 184", fib: "251 191 36", channel: "45 212 191", triangle: "244 114 182",
  setup: "192 132 252", zone_demand: "74 222 128", zone_supply: "248 113 113", structure: "203 213 225",
  trade_entry: "56 189 248", trade_stop: "251 146 60", trade_target: "163 230 53", divergence: "232 121 249",
};
/** AMW P13: the reading's own colours - the invalidation line (red), the "Next" lines (amber), the deciding level and
 * the key highs / lows (grey); AMW-MAP: support, up trend lines and a channel's lower line (green), resistance, down
 * trend lines and a channel's upper line (red). */
export const AMW_READING_COLOURS = ["invalid", "next", "key", "support", "resistance"] as const;
export type AmwReadingColour = (typeof AMW_READING_COLOURS)[number];
const FALLBACK_READING: Record<AmwReadingColour, string> = { invalid: "248 113 113", next: "251 191 36", key: "148 163 184",
  support: "74 222 128", resistance: "248 113 113" };   // AMW-MAP
export type AmwPalette = Record<AmwConcept | AmwReadingColour, string>;

export function readAmwPalette(root: Element | null): AmwPalette {
  const style = root && typeof getComputedStyle === "function" ? getComputedStyle(root) : null;
  const out = {} as AmwPalette;
  const read = (name: string, fallback: string) => {
    const triple = style?.getPropertyValue(`--${name}`).trim() || fallback;
    return `rgb(${triple.split(/\s+/).join(", ")})`;
  };
  for (const k of AMW_CONCEPTS) out[k] = read(AMW_TOKEN[k], FALLBACK[k]);
  for (const k of AMW_READING_COLOURS) out[k] = read(`chart-amw-${k}`, FALLBACK_READING[k]);
  return out;
}

export function isAmwReply(x: unknown): x is AmwReply {
  const r = x as Partial<AmwReply> | null;
  return !!r && typeof r.on === "boolean" && Array.isArray(r.drawables);
}

/** The server timeframe of a chart timeframe (null: the layer does not read it). */
export function amwTimeframe(tf: TimeframeId): string | null {
  const map: Partial<Record<TimeframeId, string>> = { "1min": "1m", "3min": "3m", "5min": "5m", "15min": "15m", "30min": "30m", "60min": "1h", day: "1d" };
  return map[tf] ?? null;
}

export const amwApi = {
  layer: (q: { symbol: string; exchange: string; timeframe: string }) =>
    request<AmwReply>(`/charts/layers/amw-a1?${new URLSearchParams({ symbol: q.symbol, exchange: q.exchange, timeframe: q.timeframe }).toString()}`),
  timeframes: () => request<AmwCounts>("/charts/layers/amw-a1/timeframes"),
};

const TF_SECONDS: Record<string, number> = { "1m": 60, "3m": 180, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "1d": 86_400 };
const seconds = (iso: string) => Math.floor(Date.parse(iso) / 1000);

/** A drawable's time (the close of its bar, or a projected time) as the chart stamps that bar: the bar's start, put on
 * the nearest candle; a projected time past the last candle stays where it is (the chart extrapolates). */
export function snapper(candles: readonly Pick<ChartBar, "timestamp">[], tf: string): (iso: string) => number {
  const step = (TF_SECONDS[tf] ?? 0) * 1000;
  const starts = candles.map((c) => Date.parse(c.timestamp)).filter(Number.isFinite).sort((a, b) => a - b);
  return (iso: string) => {
    const x = Date.parse(iso);
    // the bar that closes at `iso`: the latest bar starting before it, at most one bar length earlier (a daily bar
    // closes hours after its start, and the day before a Monday holds no bar - stepping back a whole bar missed it)
    let lo = 0, hi = starts.length;
    while (lo < hi) { const mid = (lo + hi) >> 1; if (starts[mid] < x) lo = mid + 1; else hi = mid; }
    if (lo > 0 && x - starts[lo - 1] <= step) return Math.floor(starts[lo - 1] / 1000);
    const start = new Date(x - step).toISOString();
    return seconds(onCandles([start], candles, tf)[0]);
  };
}

const LABEL_GAP = 0.02;   // a share of the drawn price span (layout only, not a reading)

const shown = (d: AmwDrawable, show: AmwShow) => { const t = TOGGLE_OF[d.concept]; return t === null || show[t]; };

/** The drawables as layer data on the price pane (pure). */
export function amwLayerData(reply: AmwReply | null, candles: readonly Pick<ChartBar, "timestamp">[], palette: AmwPalette,
  show: AmwShow = DEFAULT_AMW_SHOW): LayerData | null {
  if (!reply?.on || !reply.drawables.length || !candles.length) return null;
  const at = snapper(candles, reply.timeframe);
  const last = seconds(candles[candles.length - 1].timestamp);
  const segments: LayerSegment[] = [];
  const labels: LayerLabel[] = [];
  const bands: LayerBand[] = [];
  const marks: LayerMark[] = [];
  // Level labels closer than LABEL_GAP of the drawn price span overlap on a phone: the first one keeps its label, the
  // line of the next is still drawn (the shape is never dropped, only its crowded text).
  const prices = reply.drawables.flatMap((d) => d.points.map((p) => p.price)).filter(Number.isFinite);
  const span = prices.length ? Math.max(...prices) - Math.min(...prices) : 0;
  const levelLabelAt: number[] = [];
  const roomFor = (price: number) => {
    if (span <= 0 || levelLabelAt.every((q) => Math.abs(q - price) >= span * LABEL_GAP)) { levelLabelAt.push(price); return true; }
    return false;
  };
  for (const d of reply.drawables) {
    if (!shown(d, show) || !d.points.length) continue;
    const full = palette[d.concept];
    const faded = withAlpha(full, LIGHT_ALPHA);
    const colour = d.style === "light" ? faded : full;
    const line = d.style === "dashed" ? "dashed" : "solid";
    const pts = d.points.map((p) => ({ t: at(p.at), p: p.price })).filter((p) => Number.isFinite(p.t) && Number.isFinite(p.p));
    if (!pts.length) continue;
    const label = d.label ?? undefined;
    const role = ROLE[d.concept];
    if (d.kind === "polyline" || d.kind === "line") {
      pts.forEach((p, i) => {
        if (i === 0) return;
        const light = d.light_from !== null && i - 1 >= d.light_from;
        segments.push({ t1: pts[i - 1].t, p1: pts[i - 1].p, t2: p.t, p2: p.p, color: light ? faded : colour, width: 2,
          style: light ? "dashed" : line });
      });
      const end = pts[pts.length - 1];
      if (label && pts.length > 1) labels.push({ time: end.t, price: end.p, text: label, color: colour, position: end.p >= pts[pts.length - 2].p ? "above" : "below" });
    } else if (d.kind === "level") {
      const from = pts[0];
      const to = pts.length > 1 ? pts[pts.length - 1].t : last;
      segments.push({ t1: from.t, p1: from.p, t2: to, p2: from.p, color: colour, style: line, label: label && roomFor(from.p) ? label : undefined });
    } else if (d.kind === "box") {
      const [a, b] = [pts[0], pts[pts.length - 1]];
      const low = Math.min(a.p, b.p), high = Math.max(a.p, b.p);
      if (Math.max(a.t, b.t) >= last) {
        bands.push({ low, high, start: Math.min(a.t, b.t), color: colour, role, opacity: d.style === "light" ? BOX_ALPHA / 2 : BOX_ALPHA,
          style: line, label });
      } else {
        marks.push({ time: Math.min(a.t, b.t), end: Math.max(a.t, b.t), low, high, text: label, color: colour, role });
      }
    } else {
      const p = pts[0];
      labels.push({ time: p.t, price: p.p, text: label ?? (d.kind === "marker" ? "●" : ""), color: colour, position: "above" });
    }
  }
  const out: LayerData = {};
  if (segments.length) out.segments = segments;
  if (labels.length) out.labels = labels.filter((l) => l.text);
  if (bands.length) out.bands = bands;
  if (marks.length) out.marks = marks;
  return Object.keys(out).length ? out : null;
}

/** AMW P13: the reading drawn as the approved layout (TD1-TD3) - a plan in data coordinates, placed and decluttered in
 * pane pixels at every paint (zoom, scroll, resize). Null without a reading or bars (the old drawing is used then). */
export function amwReadingLayer(reply: AmwReply | null, candles: readonly Pick<ChartBar, "timestamp" | "high" | "low" | "close">[],
  palette: AmwPalette, layers: AmwLayers = DEFAULT_AMW_LAYERS, index = true): LayerData | null {
  const reading = reply?.on && isAmwReading(reply.reading) ? reply.reading : null;
  if (!reply || !reading || !candles.length) return null;
  const plan = readingPlan({ reading, drawables: reply.drawables, candles, at: snapper(candles, reply.timeframe), palette, show: layers,
                             price: (p) => levelText(p, index) });
  return { paint: (c) => readingShapes(plan, c) };
}

/** AMW P13: the one-line strip of a reading (null without one). */
export function amwStrip(reply: AmwReply | null, candles: readonly Pick<ChartBar, "close">[], index = true): AmwStrip | null {
  const reading = reply?.on && isAmwReading(reply.reading) ? reply.reading : null;
  if (!reply || !reading) return null;
  const last = candles.length ? candles[candles.length - 1].close : null;
  return stripOf(reading, readingZones(reading, last, reading.labels[0]?.at ?? ""), (p) => levelText(p, index));
}

/** B4: the RSI pane with the owner's own period and the engine's divergence lines on it, as study lines of one pane
 * (pure). No period set: nothing (never a default period). */
export function amwStudies(reply: AmwReply | null, candles: readonly Pick<ChartBar, "timestamp" | "close" | "forming">[],
  palette: { rsi: string; divergence: string }): { id: string; line: StudyLine }[] {
  const period = reply?.on ? reply.rsi_period : null;
  if (!period || !reply) return [];
  const closed = candles.filter((c) => !c.forming);
  if (closed.length <= period) return [];
  const values = rsi(closed.map((c) => c.close), period);
  const times = closed.map((c) => seconds(c.timestamp));
  const index = new Map(times.map((t, i) => [t, i]));
  const data = times.flatMap((time, i) => (values[i] == null || !Number.isFinite(values[i]) ? [] : [{ time, value: values[i] as number }]));
  const out: { id: string; line: StudyLine }[] = [{ id: "amw_rsi", line: { data, color: palette.rsi, pane: "own", group: AMW_RSI_GROUP, title: `RSI ${period}` } }];
  const at = snapper(closed, reply.timeframe);
  reply.drawables.filter((d) => d.concept === "divergence" && d.points.length >= 2).forEach((d, n) => {
    const ends = [d.points[0], d.points[d.points.length - 1]].map((p) => at(p.at));
    const pts = ends.map((t) => { const i = index.get(t); return i === undefined || values[i] == null ? null : { time: t, value: values[i] as number }; });
    if (pts[0] && pts[1] && pts[0].time < pts[1].time) {
      out.push({ id: `amw_div_${n}`, line: { data: [pts[0], pts[1]], color: palette.divergence, pane: "own", group: AMW_RSI_GROUP } });
    }
  });
  return out;
}

export interface AmwState { reply: AmwReply | null; loading: boolean; failed: boolean; unsupported: boolean; counts?: AmwCounts | null;
  /** AMW P13: the reading's one-line strip (null: no reading). */
  strip?: AmwStrip | null }

type AmwApi = Pick<typeof amwApi, "layer"> & Partial<Pick<typeof amwApi, "timeframes">>;

function chartRoot(): Element | null {
  if (typeof document === "undefined") return null;
  return document.querySelector("[data-chart-theme]") ?? document.documentElement;
}

export function useAmwLayer(args: { engine: LightweightEngine | null; symbol: string; exchange: string; timeframe: TimeframeId;
  candles: readonly ChartBar[]; on: boolean; show: AmwShow; theme?: string; layers?: AmwLayers; index?: boolean }, api: AmwApi = amwApi): AmwState {
  const { engine, symbol, exchange, timeframe, candles, on, show, theme, layers = DEFAULT_AMW_LAYERS, index = true } = args;
  const [reply, setReply] = useState<AmwReply | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const [counts, setCounts] = useState<AmwCounts | null>(null);
  const tf = amwTimeframe(timeframe);
  useEffect(() => {                                  // which timeframes it counts on - read once while the layer is on
    if (!on || !api.timeframes) return undefined;
    let live = true;
    api.timeframes().then(
      (r) => { if (live) setCounts(r && Array.isArray(r.timeframes) && typeof r.text === "string" ? r : null); },
      () => { if (live) setCounts(null); },
    );
    return () => { live = false; };
  }, [api, on]);
  const closed = candles.filter((c) => !c.forming);
  const newest = closed.length ? closed[closed.length - 1].timestamp : "";
  useEffect(() => {
    if (!on || !symbol || !tf) { setReply(null); return undefined; }          // nothing is read while the layer is off
    let live = true;
    setLoading(true);
    api.layer({ symbol, exchange: exchange || "NSE", timeframe: tf }).then(
      (r) => { if (live) { setReply(isAmwReply(r) ? r : null); setFailed(!isAmwReply(r)); } },
      () => { if (live) { setReply(null); setFailed(true); } },
    ).finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [api, on, symbol, exchange, tf, newest]);
  const palette = useMemo(() => (engine ? readAmwPalette(chartRoot()) : null), [engine, theme]);  // eslint-disable-line react-hooks/exhaustive-deps
  const rsiColour = useMemo(() => {
    const root = chartRoot();
    const v = root && typeof getComputedStyle === "function" ? getComputedStyle(root).getPropertyValue("--chart-rsi").trim() : "";
    return `rgb(${(v || "56 189 248").split(/\s+/).join(", ")})`;
  }, [engine, theme]);  // eslint-disable-line react-hooks/exhaustive-deps
  const data = useMemo(() => (on && palette ? amwReadingLayer(reply, candles, palette, layers, index) ?? (isAmwReading(reply?.reading) ? null : amwLayerData(reply, candles, palette, show)) : null),
    [on, palette, reply, candles, show, layers, index]);
  const strip = useMemo(() => (on ? amwStrip(reply, closed, index) : null), [on, reply, newest, index]);  // eslint-disable-line react-hooks/exhaustive-deps
  // AMW P13 default zoom: once per chart (symbol, timeframe), frame the counted structure - from just before the first
  // degree-0 label to the last bar - instead of the library default
  const framed = useRef<string | null>(null);
  useEffect(() => {
    const reading = on && reply?.on && isAmwReading(reply.reading) ? reply.reading : null;
    const key = `${symbol}|${tf}`;
    if (!engine || !reading || !candles.length || framed.current === key) return;
    const range = defaultZoom(reading, candles, snapper(candles, reply!.timeframe));
    if (!range) return;
    framed.current = key;
    engine.setVisibleTimeRange(range.from, range.to);
  }, [engine, on, reply, candles, symbol, tf]);
  useEffect(() => {
    if (!engine) return undefined;
    engine.setLayer(AMW_LAYER_ID, data);
    return () => engine.setLayer(AMW_LAYER_ID, null);
  }, [engine, data]);
  const studies = useMemo(() => (on && palette ? amwStudies(reply, closed, { rsi: rsiColour, divergence: palette.divergence }) : []),
    [on, palette, reply, newest, rsiColour]);  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!engine || !studies.length) return undefined;
    for (const s of studies) engine.setStudy(s.id, s.line);
    return () => { for (const s of studies) engine.setStudy(s.id, null); };
  }, [engine, studies]);
  return { reply, loading, failed, unsupported: on && !tf, counts, strip };
}

const focus = "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand";

/** The short status label under the chart (labels only, PROSE-2), or null when the drawing is shown. */
export function amwStatus(state: AmwState): string | null {
  const { reply, loading, failed, unsupported, counts } = state;
  if (unsupported) return counts?.on && counts.timeframes.length ? countsOn(counts) : "Counts on its own timeframes";
  if (loading && !reply) return "Loading";
  if (failed) return "Not available now";
  if (reply && reply.reason) return reply.reason;
  if (reply && reply.on && !reply.drawables.length && !reply.reading?.labels?.length) {
    return reply.drawn_on?.length ? drawnOn(reply.drawn_on) : "Nothing drawn yet";
  }
  return null;
}

/** The server's timeframe keys in the words the chart uses ("1h" -> "1 hour"). */
const TF_WORDS: Record<string, string> = { "1m": "1 min", "3m": "3 min", "5m": "5 min", "15m": "15 min", "30m": "30 min",
  "1h": "1 hour", "4h": "4 hours", "1d": "Daily", "1w": "Weekly" };

/** "Drawn on 1 hour and 5 min" - where to look when this timeframe has nothing of its own. */
export function drawnOn(timeframes: string[]): string {
  const w = timeframes.map((t) => TF_WORDS[t] ?? t);
  return "Drawn on " + (w.length === 1 ? w[0] : `${w.slice(0, -1).join(", ")} and ${w[w.length - 1]}`);
}

/** "Counts on 1 hour, 15 min and 5 min" - the header already names AMW A1. */
export function countsOn(counts: AmwCounts): string {
  return counts.text.replace(/^AMW A1 counts on/, "Counts on");
}

export function AmwBar({ state, show, onShow, layers = DEFAULT_AMW_LAYERS, onLayers }: { state: AmwState; show: AmwShow; onShow: (next: AmwShow) => void;
  layers?: AmwLayers; onLayers?: (next: AmwLayers) => void }) {
  const raw = amwStatus(state);
  const status = raw ? raw.replace(/^AMW A1 counts on/, "Counts on") : raw;
  const counts = state.counts?.on && state.counts.timeframes.length ? countsOn(state.counts) : null;
  const note = state.reply?.on && !state.reply.reason ? state.reply.note ?? null : null;
  const period = state.reply?.on ? state.reply.rsi_period : null;
  if (state.strip && state.reply?.on && !state.reply.reason) {
    return <AmwReadingBar strip={state.strip} note={note} period={period} counts={counts} status={status} layers={layers} onLayers={onLayers} />;
  }
  return (
    <section aria-label={AMW_LABEL} data-testid="amw-bar" className="border-t border-subtle px-space-3 py-space-2 text-t13">
      <div className="flex flex-wrap items-center gap-x-space-3 gap-y-space-1">
        <h3 className="text-t13 font-semibold text-fg">{AMW_LABEL}</h3>
        {period ? <span data-testid="amw-rsi" className="text-t12 text-fg-muted tabular-nums">RSI {period}</span> : null}
        {counts && counts !== status ? <span data-testid="amw-counts" className="text-t12 text-fg-muted">{counts}</span> : null}
        {status && <span role="status" className="text-t12 text-fg-muted">{status}</span>}
      </div>
      {note ? <p data-testid="amw-note" className="mt-space-1 text-t12 text-fg-muted">{note}</p> : null}
      <div className="mt-space-1 flex flex-wrap gap-space-1" role="group" aria-label="Show">
        {AMW_TOGGLES.map((t) => (
          <button key={t.key} type="button" aria-pressed={show[t.key]} data-amw-toggle={t.key} onClick={() => onShow({ ...show, [t.key]: !show[t.key] })}
            className={cx("min-h-11 rounded-pill border px-space-2 text-t12 md:min-h-8", focus,
              show[t.key] ? "border-brand bg-surface-2 text-fg" : "border-subtle text-fg-muted")}>{t.label}</button>
        ))}
      </div>
    </section>
  );
}

/** AMW P13 (TD4): the reading's one-line strip under the chart - the AMBIGUOUS chip first, the larger context and the
 * data notes collapsed (the notes behind an info icon, never the first line), then the TD2 layer toggles. */
function AmwReadingBar({ strip, note, period, counts, status, layers, onLayers }: { strip: AmwStrip; note: string | null; period: number | null;
  counts: string | null; status: string | null; layers: AmwLayers; onLayers?: (next: AmwLayers) => void }) {
  return (
    <section aria-label={AMW_LABEL} data-testid="amw-bar" className="border-t border-subtle px-space-3 py-space-2 text-t13">
      <div className="flex flex-wrap items-center gap-x-space-2 gap-y-space-1">
        <h3 className="text-t13 font-semibold text-fg">{AMW_LABEL}</h3>
        {strip.chip ? <span data-testid="amw-chip" className="rounded-pill border border-subtle px-space-2 text-t12 text-fg">{strip.chip}</span> : null}
        <p data-testid="amw-strip" className="min-w-0 text-t12 text-fg tabular-nums">{strip.text}</p>
        {note ? (
          <details data-testid="amw-note" className="text-t12 text-fg-muted">
            <summary aria-label="Data notes" className={cx("inline-flex min-h-8 cursor-pointer list-none items-center", focus)}>
              <Info aria-hidden className="size-4" />
            </summary>
            <p className="mt-space-1">{note}</p>
          </details>
        ) : null}
      </div>
      {strip.map ? (                                                    // AMW-MAP: the trade map, one line; each step's text behind it
        <details data-testid="amw-map" className="mt-space-1 text-t12 text-fg-muted">
          <summary className={cx("cursor-pointer", focus)}><span data-testid="amw-map-row" className="text-fg">{strip.map}</span></summary>
          {strip.mapSteps.length ? (
            <ul className="mt-space-1 flex flex-col gap-space-1">{strip.mapSteps.map((t) => <li key={t}>{t}</li>)}</ul>
          ) : null}
        </details>
      ) : null}
      {strip.planB ? <AmwPlanBLine text={strip.planB} className="mt-space-1" /> : null}
      {strip.check ? <AmwChecklist check={strip.check} className="mt-space-1" /> : null}
      {strip.details.length || period || counts || status ? (
        <details data-testid="amw-details" className="mt-space-1 text-t12 text-fg-muted">
          <summary className={cx("cursor-pointer", focus)}>Details</summary>
          <ul className="mt-space-1 flex flex-col gap-space-1">
            {strip.details.map((d) => <li key={d}>{d}</li>)}
            {period ? <li data-testid="amw-rsi" className="tabular-nums">RSI {period}</li> : null}
            {counts ? <li data-testid="amw-counts">{counts}</li> : null}
            {status ? <li role="status">{status}</li> : null}
          </ul>
        </details>
      ) : null}
      <div className="mt-space-1 flex flex-wrap gap-space-1" role="group" aria-label="Show">
        {AMW_READING_TOGGLES.map((t) => (
          <button key={t.key} type="button" aria-pressed={layers[t.key]} data-amw-layer={t.key} disabled={!onLayers}
            onClick={() => onLayers?.({ ...layers, [t.key]: !layers[t.key] })}
            className={cx("min-h-11 rounded-pill border px-space-2 text-t12 md:min-h-8", focus,
              layers[t.key] ? "border-brand bg-surface-2 text-fg" : "border-subtle text-fg-muted")}>{t.label}</button>
        ))}
      </div>
    </section>
  );
}
