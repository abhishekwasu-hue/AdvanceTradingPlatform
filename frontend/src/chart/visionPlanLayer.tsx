import { useEffect, useMemo, useState, type ReactNode } from "react";
import { request } from "../api/client";
import type { LayerData } from "../charting/engine";
import type { LightweightEngine } from "../charting/lightweight";
import { BAND_LABEL_FONT_PX, overlaps, type Converters, type Rect, type Shape } from "../charting/geometry";
import { cx } from "../components/primitives/cx";
import { formatDateIST, formatTimeIST } from "../ui/format";
import { readAmwPalette, type AmwPalette } from "./amwLayer";
import { levelText } from "./amwReading";
import { withAlpha } from "./chartTheme";

/**
 * Owner decision 8 Dec (flag `amw_vision`, ui_v2): the "Vision plan" layer - the CURRENT plan the vision analyst already
 * stored for NIFTY (GET /api/charts/layers/vision-plan), drawn as it is. No new read, display only, it touches no order.
 * - each plan area a translucent band (buyer side in the demand colour, seller side in the supply colour);
 * - one "Invalid <price>" line and one "Decides <price>" line (the same price: ONE "Invalid / Decides <price>" line);
 * - a dashed "Next <price>" line per plan (its first projection);
 * - the labels at the right edge, moved off the candles; colours only from the chart tokens (`--chart-amw-*`).
 * A small strip above the chart: "Vision plan · Not reviewed|Approved|Broken · <IST time it was made>".
 * ON by default on NIFTY where the flag is on; the trader can turn it off in Indicators (stored as `vision_plan:off`).
 */
export const VISION_PLAN_LAYER_ID = "vision_plan";
export const VISION_PLAN_LABEL = "Vision plan";
export const BAND_ALPHA = 0.12;
export const REFRESH_MS = 3 * 60_000;
const NIFTY = new Set(["NIFTY", "NIFTY 50", "NIFTY50"]);

export type VisionStatus = "NOT_REVIEWED" | "APPROVED" | "BROKEN";
export interface VisionArea { plan: number | string | null; side: "buyer" | "seller" | null; low: number; high: number }
export interface VisionPrice { plan: number | string | null; price: number }
export interface VisionPlanReply {
  on: boolean; reason?: string | null; plan?: null;
  status?: VisionStatus; approved?: boolean; created_at?: string | null; mode?: string | null;
  areas?: VisionArea[]; invalidation?: number | null; deciding?: number | null; next?: VisionPrice[]; plan_inval?: VisionPrice[];
}

export const isNiftySymbol = (symbol: string) => NIFTY.has(symbol.trim().toUpperCase());

export function isVisionPlanReply(x: unknown): x is VisionPlanReply {
  const r = x as Partial<VisionPlanReply> | null;
  return !!r && typeof r.on === "boolean";
}

/** A reply that carries a plan to draw. */
export const hasPlan = (r: VisionPlanReply | null): r is VisionPlanReply & { status: VisionStatus } =>
  !!r && r.on && r.plan !== null && typeof r.status === "string";

export const visionPlanApi = {
  layer: (symbol: string) => request<VisionPlanReply>(`/charts/layers/vision-plan?${new URLSearchParams({ symbol }).toString()}`),
};

export const STATUS_WORDS: Record<VisionStatus, string> = { NOT_REVIEWED: "Not reviewed", APPROVED: "Approved", BROKEN: "Broken" };

/** "Vision plan · Approved · 8 Dec, 15:42 IST" (null: nothing to say). */
export function stripText(r: VisionPlanReply | null): string | null {
  if (!r) return null;
  if (!hasPlan(r)) return r.on && r.reason ? `${VISION_PLAN_LABEL} · ${r.reason}` : null;
  return [VISION_PLAN_LABEL, STATUS_WORDS[r.status] ?? STATUS_WORDS.NOT_REVIEWED, madeAt(r.created_at)].filter(Boolean).join(" · ");
}

/** When the plan was made, in IST ("8 Dec, 15:42 IST"); null when not known. */
export function madeAt(iso: string | null | undefined): string | null {
  return iso && Number.isFinite(Date.parse(iso)) ? `${formatDateIST(iso, { year: false })}, ${formatTimeIST(iso)}` : null;
}

// --- the plan in data coordinates (pure) ------------------------------------------------------------------------------------

export interface PlanBand { low: number; high: number; color: string; side: "buyer" | "seller" | null }
export interface PlanLevelLine { price: number; color: string; dash: "solid" | "dashed"; text: string; kind: "invalid" | "decides" | "both" | "next" }
export interface VisionDrawing { bands: PlanBand[]; lines: PlanLevelLine[] }

export function visionDrawing(r: VisionPlanReply | null, palette: Pick<AmwPalette, "zone_demand" | "zone_supply" | "invalid" | "key" | "next">,
  price: (p: number) => string = (p) => levelText(p, true)): VisionDrawing | null {
  if (!hasPlan(r)) return null;
  const ok = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
  const bands = (r.areas ?? []).filter((a) => ok(a.low) && ok(a.high)).map((a) => ({
    low: Math.min(a.low, a.high), high: Math.max(a.low, a.high), side: a.side,
    color: a.side === "seller" ? palette.zone_supply : a.side === "buyer" ? palette.zone_demand : palette.key,
  }));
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

/** Each line's label at the right edge, on its line: just above it first, then just below, each moved left as far as
 * needed, then further away (a thin leader then joins it to its line) - the first spot clear of the candle bodies, the
 * view controls and the other labels. With no clear spot it keeps the first one (a level's name is never dropped). Pure. */
export function placeLineLabels(lines: readonly PlanLevelLine[], c: Converters): PlacedLineLabel[] {
  const size = c.labelStyle?.fontPx ?? BAND_LABEL_FONT_PX;
  const h = size + 4;
  const bodies = c.bodies?.() ?? [];
  const taken: Rect[] = [...(c.avoid ?? []), ...(c.labelBlocks ?? [])];
  const out: PlacedLineLabel[] = [];
  // the core lines first (they win the spot on their own line)
  const order = [...lines].sort((a, b) => Number(a.kind === "next") - Number(b.kind === "next"));
  for (const line of order) {
    const y = c.y(line.price);
    if (y == null || y < 0 || y > c.height) continue;
    const w = Math.ceil(c.measure ? c.measure(line.text) : line.text.length * charPx(size)) + 2 * LABEL_PAD;
    const xs: number[] = [];
    for (let x = c.width - LABEL_PAD - w; x >= LABEL_PAD; x -= Math.max(8, Math.round(w / 3))) xs.push(x);
    if (!xs.length) xs.push(LABEL_PAD);
    const ys: number[] = [];
    for (let k = 0; k <= 4; k += 1) ys.push(y - 1 - h - k * h, y + 1 + k * h);
    const fits = (r: Rect) => r.y >= 0 && r.y + r.h <= c.height;
    let rect: Rect | null = null;
    for (const yy of ys) {                                         // nearest its line first, then the rightmost spot
      for (const x of xs) {
        const r = { x, y: yy, w, h };
        if (fits(r) && !taken.some((t) => overlaps(r, t)) && !bodies.some((b) => overlaps(r, b))) { rect = r; break; }
      }
      if (rect) break;
    }
    rect ??= { x: xs[0], y: Math.min(Math.max(ys[0], 0), Math.max(0, c.height - h)), w, h };
    taken.push(rect);
    // a label moved away from its line gets a thin leader back to it (at the label's right end)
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
    out.push({ type: "rect", x: 0, y: top, w: c.width, h: height, fill: withAlpha(b.color, BAND_ALPHA), stroke: withAlpha(b.color, 0.45) });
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

// --- the hook and the strip -----------------------------------------------------------------------------------------------------

function chartRoot(): Element | null {
  if (typeof document === "undefined") return null;
  return document.querySelector("[data-chart-theme]") ?? document.documentElement;
}

export interface VisionPlanState { reply: VisionPlanReply | null; loading: boolean; failed: boolean }
type Api = typeof visionPlanApi;

/** Reads the stored plan while `on` (again every REFRESH_MS: its status can change) and draws it on `engine`. */
export function useVisionPlanLayer(args: { engine: LightweightEngine | null; symbol: string; on: boolean; theme?: string }, api: Api = visionPlanApi): VisionPlanState {
  const { engine, symbol, on, theme } = args;
  const [reply, setReply] = useState<VisionPlanReply | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const [tick, setTick] = useState(0);
  const active = on && isNiftySymbol(symbol);
  useEffect(() => {
    let live = true;
    if (!active) { setReply(null); setFailed(false); return () => { live = false; }; }
    setLoading(true);
    api.layer("NIFTY").then(
      (r) => { if (live) { setReply(isVisionPlanReply(r) ? r : null); setFailed(!isVisionPlanReply(r)); } },
      () => { if (live) { setReply(null); setFailed(true); } },
    ).finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [api, active, tick]);
  useEffect(() => {
    if (!active) return undefined;
    const id = window.setInterval(() => setTick((t) => t + 1), REFRESH_MS);
    return () => window.clearInterval(id);
  }, [active]);
  const palette = useMemo(() => (engine ? readAmwPalette(chartRoot()) : null), [engine, theme]);  // eslint-disable-line react-hooks/exhaustive-deps
  const data = useMemo(() => (active && palette ? visionLayerData(visionDrawing(reply, palette)) : null), [active, palette, reply]);
  useEffect(() => {
    if (!engine) return undefined;
    engine.setLayer(VISION_PLAN_LAYER_ID, data);
    return () => engine.setLayer(VISION_PLAN_LAYER_ID, null);
  }, [engine, data]);
  return { reply: active ? reply : null, loading: active && loading, failed: active && failed };
}

const STATUS_CLASS: Record<VisionStatus, string> = { NOT_REVIEWED: "text-fg-muted", APPROVED: "text-up", BROKEN: "text-down" };

/** The small strip above the chart; nothing while the layer has nothing to say (flag off on the server, another symbol). */
export function VisionPlanStrip({ state }: { state: VisionPlanState }) {
  const r = state.reply;
  if (!r || !r.on) return state.failed ? <Strip><span className="text-fg-muted">Not available now</span></Strip> : null;
  if (!hasPlan(r)) return r.reason ? <Strip><span className="text-fg-muted">{r.reason}</span></Strip> : null;
  const when = madeAt(r.created_at);
  return (
    <Strip>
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
