/**
 * CH2b (ADR-0023): the pure geometry of the drawings core. A `drawing/1` (time/price anchors) plus the chart's
 * converters becomes a list of plain shapes in pane pixels; `primitives.ts` paints them. Nothing here touches a chart
 * library, a canvas or an order, so every kind is unit-tested without a browser.
 *
 * Every number in a label comes from the anchors (prices, ratios), never from pixels.
 */
import type { DrawingV1 } from "./drawings";
import type { LayerBand, LayerData, LayerLabel, LayerMark, LayerSegment } from "./engine";
import { formatNumber } from "../ui/format";
import { WAVE_POINTS, isWaveKind, waveLabel } from "./waves";

/** Pane coordinates for one paint: `x` maps an anchor time (epoch seconds), `y` a price; null = cannot place it. */
export interface Converters {
  x(timeSec: number): number | null;
  y(price: number): number | null;
  width: number;
  height: number;
  /** M75 W-1: pane rectangles a layer label must never sit on (the floating view controls, the chip / legend row). */
  avoid?: readonly Rect[];
  /** M75 W-1: a label's real width in pixels (the canvas's `measureText` at the paint); left out, it is estimated.
   * AMW P13: `font` (a canvas font, `canvasFont`) measures in that font instead of the band label's. */
  measure?: (text: string, font?: string) => number;
  /** M78 (F1 / F2): how band labels are drawn - the chart's axis-label font size, the chip colour (the chart
   * background token) and the fallback ink (the chart text token). Left out: the 12 px default, no chip, band colour. */
  labelStyle?: BandLabelStyle;
  /** M98 F1: the pane x span of the chart bars one candle of [t, end) covers (`barSpan`), from the left edge of the
   * first bar to the right edge of the last (half a bar spacing each side). Left out: x(t) give or take 3 px. */
  span?: (t: number, end: number) => { x1: number; x2: number } | null;
  /** M98 F3: the visible candles' body rectangles in pane pixels - a time-anchored band's label keeps clear of them. */
  bodies?: () => readonly Rect[];
  /** G0 round 6 fix 5: the visible candles' whole high-low rectangles (wicks included) in pane pixels - a right-edge
   * level label (Next, area, Invalid) keeps clear of them. Left out: `bodies`. */
  ranges?: () => readonly Rect[];
  /** M98-P1 Q3: labels other layers paint on this pane (the candle-box names of a tap's highlight, `markLabelRects`):
   * a band label keeps clear of them, so the box names and the zone labels never overlap. */
  labelBlocks?: readonly Rect[];
}

/** M98 F1: which chart bars (first and last index into the ascending bar start times) a candle of [t, end) covers: the
 * bars whose start lies in it - one bar on the same timeframe, every lower-timeframe bar inside a higher-timeframe
 * candle. None (a lower-timeframe candle on a higher-timeframe chart, or a stamp inside a bar): the bar holding t, the
 * last one starting at or before it. Null before the first bar. Pure. */
export function barSpan(times: readonly number[], t: number, end: number): [number, number] | null {
  const n = times.length;
  if (!n || !Number.isFinite(t)) return null;
  let lo = 0, hi = n;                                        // first index with times[i] >= t
  while (lo < hi) { const mid = (lo + hi) >> 1; if (times[mid] < t) lo = mid + 1; else hi = mid; }
  const first = lo;
  let last = first - 1;
  while (last + 1 < n && times[last + 1] < end) last += 1;
  if (last >= first) return [first, last];
  return first > 0 ? [first - 1, first - 1] : null;           // the bar holding t (none before the first bar)
}

/** M78: a band label's look, all from the chart tokens (ChartCore passes them; the v1 chart keeps the defaults). */
export interface BandLabelStyle { fontPx: number; chip: string | null; ink: string | null }

/** An axis-aligned rectangle in pane pixels. */
export interface Rect { x: number; y: number; w: number; h: number }

export type Dash = "solid" | "dashed" | "dotted";
export type Shape =
  | { type: "segment"; x1: number; y1: number; x2: number; y2: number; color: string; width: number; dash: Dash }
  | { type: "rect"; x: number; y: number; w: number; h: number; fill: string; stroke?: string;
      /** the outline's width and dash (left out: 1 px solid) */ strokeWidth?: number; dash?: Dash; /** M98 F1: painted above the series */ top?: true }
  | { type: "polygon"; points: [number, number][]; fill: string }
  | { type: "text"; x: number; y: number; text: string; color: string; align: "left" | "right" | "center"; baseline: "top" | "middle" | "bottom";
      /** M78: painted above the series (a band label), in this font size. */ top?: true; size?: number;
      /** AMW P13: bold text (a count label). */ bold?: true;
      /** CH-EW: a ring painted around the label (a circled wave degree). */ ring?: true }
  /** M78 (F1): a band label's rounded background chip, painted above the series under the label's text; `band`: the
   * band it names (its prices for the tooltip, F5). An empty `fill` paints nothing (the box still counts). */
  | { type: "chip"; x: number; y: number; w: number; h: number; r: number; fill: string; top: true; band: BandRef };

/** M78 (F5): the band a label or a hit belongs to - its bottom / top prices and its label. M97 PR-4: its own id and
 * tooltip rows, when the layer gave them. */
export interface BandRef { low: number; high: number; label: string; id?: string; tip?: readonly (readonly [string, string])[] }

export const DEFAULT_COLOR = "#2962ff";
export const FIB_RETRACEMENT_LEVELS = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];
export const FIB_EXTENSION_LEVELS = [0, 0.618, 1, 1.618, 2.618];
const PROFIT = "#16a34a";
const LOSS = "#dc2626";

const toSec = (iso: string | undefined) => (iso ? Math.floor(Date.parse(iso) / 1000) : NaN);

/** A colour with a fill alpha (`#rrggbb` -> `#rrggbbaa`, `rgb(r, g, b)` -> `rgba(r, g, b, a)` - the chart tokens
 * come as rgb); anything else is returned unchanged. */
export function withAlpha(color: string, alpha: number): string {
  const a = Math.min(1, Math.max(0, alpha));
  const rgb = /^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,[^)]*)?\)$/.exec(color);
  if (rgb) return `rgba(${rgb[1]}, ${rgb[2]}, ${rgb[3]}, ${a})`;
  if (!/^#[0-9a-fA-F]{6}$/.test(color)) return color;
  return color + Math.round(a * 255).toString(16).padStart(2, "0");
}

/**
 * The fractional bar index (lightweight-charts "logical") of a time, from the ascending bar times on the chart.
 * Between two bars it interpolates, so an anchor drawn on another timeframe lands where it belongs; beyond either
 * end it extrapolates with the nearest bar spacing, so a future anchor (a target) still has a place.
 */
export function timeToLogical(times: readonly number[], t: number): number | null {
  const n = times.length;
  if (!Number.isFinite(t) || n === 0) return null;
  if (n === 1) return t === times[0] ? 0 : null;
  if (t <= times[0]) return (t - times[0]) / (times[1] - times[0] || 1);
  if (t >= times[n - 1]) return n - 1 + (t - times[n - 1]) / (times[n - 1] - times[n - 2] || 1);
  let lo = 0;
  let hi = n - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (times[mid] <= t) lo = mid; else hi = mid;
  }
  return lo + (t - times[lo]) / (times[hi] - times[lo] || 1);
}

/** Fibonacci levels with their prices. Retracement: level 0 at the second anchor, 1 at the first (a pullback from
 * the move's end). Extension: the first move (anchor 1 -> 2) projected from the third anchor. */
export function fibLevels(d: DrawingV1): { level: number; price: number }[] {
  const p = d.anchors.map((a) => a.p ?? NaN);
  if (d.kind === "fib_retracement" && p.length === 2) {
    return (d.levels ?? FIB_RETRACEMENT_LEVELS).map((level) => ({ level, price: p[1] - (p[1] - p[0]) * level }));
  }
  if (d.kind === "fib_extension" && p.length === 3) {
    return (d.levels ?? FIB_EXTENSION_LEVELS).map((level) => ({ level, price: p[2] + (p[1] - p[0]) * level }));
  }
  return [];
}

export interface PositionStats { entry: number; stop: number; target: number; risk: number; reward: number; rr: number | null; problem: string | null }

/** Entry/stop/target arithmetic for the position tools (anchors: entry, stop, target). A stop or target on the wrong
 * side of the entry is reported, not silently flipped. */
export function positionStats(d: DrawingV1): PositionStats | null {
  if (d.kind !== "long_position" && d.kind !== "short_position") return null;
  const [entry, stop, target] = d.anchors.map((a) => a.p ?? NaN);
  if (![entry, stop, target].every(Number.isFinite)) return null;
  const long = d.kind === "long_position";
  const risk = long ? entry - stop : stop - entry;
  const reward = long ? target - entry : entry - target;
  let problem: string | null = null;
  if (risk <= 0) problem = long ? "stop must be below the entry" : "stop must be above the entry";
  else if (reward <= 0) problem = long ? "target must be above the entry" : "target must be below the entry";
  return { entry, stop, target, risk, reward, rr: problem ? null : reward / risk, problem };
}

const fmt = (v: number) => formatNumber(v, Math.abs(v) >= 1000 ? 1 : 2);
const pct = (v: number, base: number) => `${v >= 0 ? "+" : ""}${formatNumber((v / base) * 100, 2)}%`;

/** A segment through two points, extended to the pane's left and/or right edge. */
export function extendSegment(x1: number, y1: number, x2: number, y2: number, width: number, extend: "none" | "left" | "right" | "both") {
  if (extend === "none" || x1 === x2) return { x1, y1, x2, y2 };
  const slope = (y2 - y1) / (x2 - x1);
  const [lx, ly, rx, ry] = x1 < x2 ? [x1, y1, x2, y2] : [x2, y2, x1, y1];
  const left = extend === "left" || extend === "both";
  const right = extend === "right" || extend === "both";
  return {
    x1: left ? 0 : lx, y1: left ? ly - slope * lx : ly,
    x2: right ? width : rx, y2: right ? ry + slope * (width - rx) : ry,
  };
}

/** The shapes of one drawing in pane pixels; [] when an anchor cannot be placed (no bars yet, a bad anchor). */
export function shapes(d: DrawingV1, c: Converters): Shape[] {
  const style = d.style ?? {};
  const color = style.color ?? DEFAULT_COLOR;
  const width = Math.min(4, Math.max(1, style.width ?? 1));
  const dash: Dash = style.line ?? "solid";
  const xs = d.anchors.map((a) => (a.t ? c.x(toSec(a.t)) : null));
  const ys = d.anchors.map((a) => (a.p != null && Number.isFinite(a.p) ? c.y(a.p) : null));
  const placed = (i: number, need: "tp" | "t" | "p") =>
    (need.includes("t") ? xs[i] != null && Number.isFinite(xs[i]) : true) && (need.includes("p") ? ys[i] != null && Number.isFinite(ys[i]) : true);
  const seg = (x1: number, y1: number, x2: number, y2: number, over: Partial<Extract<Shape, { type: "segment" }>> = {}): Shape =>
    ({ type: "segment", x1, y1, x2, y2, color, width, dash, ...over });
  const label = (x: number, y: number, text: string, align: "left" | "right" | "center" = "left", baseline: "top" | "middle" | "bottom" = "bottom", tint = color): Shape =>
    ({ type: "text", x, y, text, color: tint, align, baseline });

  switch (d.kind) {
    case "hline": {
      if (!placed(0, "p")) return [];
      const y = ys[0] as number;
      return [seg(0, y, c.width, y)];
    }
    case "vline": {
      if (!placed(0, "t")) return [];
      const x = xs[0] as number;
      return [seg(x, 0, x, c.height)];
    }
    case "trendline":
    case "ray":
    case "measure": {
      if (!placed(0, "tp") || !placed(1, "tp")) return [];
      const [x1, x2, y1, y2] = [xs[0], xs[1], ys[0], ys[1]] as number[];
      if (d.kind === "ray" && x1 === x2) {                    // a vertical ray runs from its first anchor past the second
        return [seg(x1, y1, x2, y2 === y1 ? y1 : y2 < y1 ? 0 : c.height)];
      }
      // A ray starts at its first anchor and runs through the second, whichever side that is on.
      const mode = d.kind === "ray" ? (x2 > x1 ? "right" : "left") : d.kind === "measure" ? "none" : style.extend ?? "none";
      const s = extendSegment(x1, y1, x2, y2, c.width, mode);
      const out: Shape[] = [seg(s.x1, s.y1, s.x2, s.y2)];
      if (d.kind === "measure") {
        const [p1, p2] = [d.anchors[0].p as number, d.anchors[1].p as number];
        out.push(label(x2, y2 - 4, `${p2 - p1 >= 0 ? "+" : ""}${fmt(p2 - p1)} (${pct(p2 - p1, p1)})`, x2 >= x1 ? "left" : "right"));
      }
      return out;
    }
    case "rectangle": {
      if (!placed(0, "tp") || !placed(1, "tp")) return [];
      const [x1, x2, y1, y2] = [xs[0], xs[1], ys[0], ys[1]] as number[];
      return [{ type: "rect", x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1), h: Math.abs(y2 - y1), fill: withAlpha(color, 0.15), stroke: color,
                ...(width !== 1 ? { strokeWidth: width } : {}), ...(dash !== "solid" ? { dash } : {}) }];
    }
    case "channel": {
      if (![0, 1, 2].every((i) => placed(i, "tp"))) return [];
      const [x1, x2, x3, y1, y2, y3] = [xs[0], xs[1], xs[2], ys[0], ys[1], ys[2]] as number[];
      const baseAtX3 = x1 === x2 ? y1 : y1 + ((y2 - y1) * (x3 - x1)) / (x2 - x1);
      const dy = y3 - baseAtX3;                                  // the third anchor sets the parallel line's offset
      const a = extendSegment(x1, y1, x2, y2, c.width, style.extend ?? "none");
      const b = extendSegment(x1, y1 + dy, x2, y2 + dy, c.width, style.extend ?? "none");
      return [
        { type: "polygon", points: [[a.x1, a.y1], [a.x2, a.y2], [b.x2, b.y2], [b.x1, b.y1]], fill: withAlpha(color, 0.1) },
        seg(a.x1, a.y1, a.x2, a.y2), seg(b.x1, b.y1, b.x2, b.y2),
        seg((a.x1 + b.x1) / 2, (a.y1 + b.y1) / 2, (a.x2 + b.x2) / 2, (a.y2 + b.y2) / 2, { dash: "dashed", width: 1 }),
      ];
    }
    case "fib_retracement":
    case "fib_extension": {
      const n = d.kind === "fib_retracement" ? 2 : 3;
      if (!Array.from({ length: n }, (_, i) => placed(i, "tp")).every(Boolean)) return [];
      const start = d.kind === "fib_retracement" ? Math.min(xs[0] as number, xs[1] as number) : (xs[2] as number);
      const span = Math.abs((xs[1] as number) - (xs[0] as number));
      const right = style.extend === "right" || style.extend === "both" ? c.width
        : d.kind === "fib_retracement" ? Math.max(xs[0] as number, xs[1] as number) : start + span;
      const left = style.extend === "left" || style.extend === "both" ? 0 : start;
      const out: Shape[] = [];
      for (const { level, price } of fibLevels(d)) {
        const y = c.y(price);
        if (y == null || !Number.isFinite(y)) continue;
        // the level lines are thin unless the trader picked a width
        out.push(seg(left, y, right, y, { width: style.width ? width : 1 }), label(start + 2, y - 2, `${level} (${fmt(price)})`));
      }
      return out;
    }
    case "text": {
      if (!placed(0, "tp")) return [];
      return [label(xs[0] as number, ys[0] as number, d.text ?? "", "left", "middle")];
    }
    case "long_position":
    case "short_position": {
      const stats = positionStats(d);
      if (!stats || !placed(0, "tp") || !placed(1, "p") || !placed(2, "p")) return [];
      const [x, yEntry, yStop, yTarget] = [xs[0], ys[0], ys[1], ys[2]] as number[];
      const w = Math.max(0, c.width - x);                       // no end time in drawing/1: the box runs to the edge
      const box = (ya: number, yb: number, tint: string): Shape => ({ type: "rect", x, y: Math.min(ya, yb), w, h: Math.abs(yb - ya), fill: withAlpha(tint, 0.18) });
      const headline = stats.problem ?? `R:R ${formatNumber(stats.rr, 2)}`;
      return [
        box(yEntry, yTarget, PROFIT), box(yEntry, yStop, LOSS), seg(x, yEntry, x + w, yEntry, { width: 1 }),
        label(x + 4, yTarget, `Target ${fmt(stats.target)} (${pct(stats.target - stats.entry, stats.entry)})`, "left", yTarget < yEntry ? "top" : "bottom", PROFIT),
        label(x + 4, yStop, `Stop ${fmt(stats.stop)} (${pct(stats.stop - stats.entry, stats.entry)})`, "left", yStop < yEntry ? "top" : "bottom", LOSS),
        label(x + 4, yEntry - 2, headline, "left", "bottom", stats.problem ? LOSS : color),
      ];
    }
    case "ew_impulse":
    case "ew_correction":
    case "ew_triangle":
    case "ew_double":
    case "ew_triple":
      return waveShapes(d, xs, ys, seg, color);
    default:
      return [];
  }
}

/** CH-EW: a wave label's font size, and how far its centre sits above a high / below a low (pixels). */
export const WAVE_LABEL_PX = 13;
export const WAVE_LABEL_GAP = 17;

/** An Elliott wave drawing: one line through its points, each point after the start labelled in the drawing's degree,
 * above a high and below a low. While it is placed, the points not yet clicked all sit at the pointer: they draw once. */
function waveShapes(d: DrawingV1, xs: (number | null)[], ys: (number | null)[],
                    seg: (x1: number, y1: number, x2: number, y2: number) => Shape, color: string): Shape[] {
  if (!isWaveKind(d.kind)) return [];
  const names = WAVE_POINTS[d.kind];
  const pts: { x: number; y: number; p: number; i: number }[] = [];
  for (let i = 0; i < d.anchors.length; i++) {
    const [x, y, p] = [xs[i], ys[i], d.anchors[i].p];
    if (x == null || y == null || p == null || !Number.isFinite(x) || !Number.isFinite(y)) return [];
    const last = pts[pts.length - 1];
    if (last && last.x === x && last.y === y) continue;        // a point not clicked yet (it follows the pointer)
    pts.push({ x, y, p, i });
  }
  const out: Shape[] = [];
  for (let k = 1; k < pts.length; k++) out.push(seg(pts[k - 1].x, pts[k - 1].y, pts[k].x, pts[k].y));
  if (d.wave?.labels === false) return out;
  pts.forEach((pt, k) => {
    if (pt.i === 0) return;                                    // the start carries no label
    const name = names[pt.i - 1];
    if (!name) return;
    const prev = pts[k - 1]?.p;
    const next = pts[k + 1]?.p;
    // a high: at or above the point before it (and the one after, when there is one)
    const high = (prev == null || pt.p >= prev) && (next == null || pt.p >= next);
    const { text, ring } = waveLabel(name, d.wave?.degree);
    out.push({ type: "text", x: pt.x, y: pt.y + (high ? -WAVE_LABEL_GAP : WAVE_LABEL_GAP), text, color, align: "center", baseline: "middle",
               size: WAVE_LABEL_PX, bold: true, ...(ring ? { ring: true as const } : {}) });
  });
  return out;
}

/** M75 W-1: the canvas label font is 11 px (primitives.ts); a label's box is estimated from its length (no canvas in
 * the pure geometry), generously, so a real glyph run never comes out wider than the box that was kept clear. */
export const LABEL_FONT_PX = 11;
export const LABEL_CHAR_PX = 7;
export const LABEL_H = 14;
/** M78 (F2): a band label's font size when the chart gives none - the chart's own axis-label size at the Normal text
 * size (theme.ts `chartFontSize`); ChartCore passes the live one (it grows with the trader's text size). */
export const BAND_LABEL_FONT_PX = 12;
/** M78 (F1): the chip around a band label - a few px of padding around the text, rounded corners, the chart
 * background at this opacity (the band and the candles behind it fade out, the text stays sharp). */
export const CHIP_PAD_X = 4;
export const CHIP_PAD_Y = 3;
export const CHIP_RADIUS = 3;
export const CHIP_ALPHA = 0.85;
/** M78 (F2): WCAG AA for normal-size text. */
export const AA_CONTRAST = 4.5;
/** Distance of a band label's chip from the band's edge and from the pane's edges (M78 F4: the text sits
 * LABEL_PAD + CHIP_PAD_X inside the pane; the price axis is the pane's right edge). */
export const LABEL_PAD = 4;

export const textWidth = (text: string) => text.length * LABEL_CHAR_PX;

/** The canvas font a text shape is painted (and measured) in. */
export const canvasFont = (px: number = LABEL_FONT_PX, bold = false) => `${bold ? "bold " : ""}${px}px sans-serif`;

/** The box a text shape takes (its align / baseline read the same way the canvas does). */
export function textRect(s: Extract<Shape, { type: "text" }>, measure: (text: string) => number = textWidth): Rect {
  const w = measure(s.text);
  const h = s.size ? s.size + 2 : LABEL_H;
  const x = s.align === "left" ? s.x : s.align === "right" ? s.x - w : s.x - w / 2;
  const y = s.baseline === "top" ? s.y : s.baseline === "bottom" ? s.y - h : s.y - h / 2;
  return { x, y, w, h };
}

export const overlaps = (a: Rect, b: Rect) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

/** M78 (F2): `#rrggbb`, `rgb(r, g, b)` or `rgba(...)` as [r, g, b]; null for anything else. */
export function parseColor(color: string): [number, number, number] | null {
  const rgb = /^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/.exec(color);
  if (rgb) return [Number(rgb[1]), Number(rgb[2]), Number(rgb[3])];
  const hex = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})(?:[0-9a-f]{2})?$/i.exec(color);
  return hex ? [parseInt(hex[1], 16), parseInt(hex[2], 16), parseInt(hex[3], 16)] : null;
}

const channel = (v: number) => { const c = v / 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; };
const luminance = ([r, g, b]: [number, number, number]) => 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);

/** M78 (F2): the WCAG 2 contrast ratio of two opaque colours (1 to 21); null when either cannot be read. */
export function contrastRatio(a: string, b: string): number | null {
  const ca = parseColor(a), cb = parseColor(b);
  if (!ca || !cb) return null;
  const [la, lb] = [luminance(ca), luminance(cb)];
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

/** M78 (F2): a band label's text colour - the band's own colour (its buyer / seller token) when it reads at WCAG AA
 * on the chip; otherwise (a trader's own candle colours that are too light / dark for the chart background) the
 * chart's text token, which is AA on it. No chip or no fallback: the band's colour. */
export function labelInk(color: string, style: BandLabelStyle | undefined): string {
  if (!style?.chip || !style.ink) return color;
  const ratio = contrastRatio(color, style.chip);
  return ratio != null && ratio >= AA_CONTRAST ? color : style.ink;
}

/** M78 (F1): the height of a band label's chip at a font size. */
export const chipHeight = (fontPx: number) => fontPx + 2 * CHIP_PAD_Y;

/** `left` (M97 PR-4): a time-anchored band's left edge in pane pixels - its label is tried just inside that edge first. */
export interface BandLabelItem { top: number; bottom: number; text: string; color: string; band?: BandRef; left?: number;
  /** M98 F3: keep the chip off the candle bodies (`Converters.bodies`), inside the band first. */
  clearOfCandles?: boolean }

/** M75 W-1 (W3) + M78 (F1, F4): where each band's label goes, as a chip (a box the text's width plus padding) with
 * the text inside it. Tried in order at the left of the pane - inside the band (when the band is tall enough), on a
 * thin band's own line, just above it, just below it, just above / below a reserved box that sits on the band (within
 * two chip heights of it) - then the same spots at the right, then just left of each reserved rectangle; the first
 * spot whose chip stays inside the pane with LABEL_PAD to spare on the left and right (never over the price axis,
 * which is outside the pane's right edge), clear of the reserved rectangles (`avoid`: the view controls, the chip
 * row, the attribution mark) and of the chips already placed wins. A label with no free spot is left out (its band
 * is still drawn), so labels never pile up on each other. Both shapes are painted above the series. */
export function placeBandLabels(items: readonly BandLabelItem[], c: Converters): Shape[] {
  const avoid = c.avoid ?? [];
  const taken: Rect[] = [...avoid, ...(c.labelBlocks ?? [])];          // M98-P1 Q3: the box names are taken first
  const style = c.labelStyle;
  const fontPx = style?.fontPx ?? BAND_LABEL_FONT_PX;
  const measure = c.measure ?? ((text: string) => text.length * Math.ceil((fontPx * LABEL_CHAR_PX) / LABEL_FONT_PX));
  const h = chipHeight(fontPx);
  const near = 2 * h;
  const out: Shape[] = [];
  for (const it of items) {
    const w = Math.ceil(measure(it.text)) + 2 * CHIP_PAD_X;
    if (w + 2 * LABEL_PAD > c.width) continue;
    const clear = it.clearOfCandles && c.bodies ? clearSpot(it, w, h, c, taken) : null;
    if (clear) {
      taken.push(clear);
      out.push(...chipShapes(it, clear, h, fontPx, style));
      continue;
    }
    const ys: number[] = [];
    const shownTop = Math.max(it.top, 0);                                      // a band taller than the pane: its visible top
    if (it.bottom - shownTop >= h + 2 * 2) ys.push(shownTop + 2);              // inside, top-left
    else ys.push((it.top + it.bottom) / 2 - h / 2);                            // a thin band: on its own line
    ys.push(it.top - 2 - h, it.bottom + 2);                                    // just above, just below
    // a reserved box beside the band (the view controls over a low band): just above / below that box, still near
    for (const a of avoid) {
      for (const y of [a.y - 2 - h, a.y + a.h + 2]) {
        if (Math.max(it.top - (y + h), y - it.bottom) <= near) ys.push(y);
      }
    }
    const inside = it.left !== undefined && it.left > 0 ? [it.left + LABEL_PAD] : [];
    const xs = [...inside, LABEL_PAD, c.width - LABEL_PAD - w, ...avoid.map((a) => a.x - LABEL_PAD - w)];
    let spot: Rect | null = null;
    for (const x of xs) {
      for (const y of ys) {
        const r = { x, y, w, h };
        if (y < 0 || y + h > c.height || x < LABEL_PAD - 0.5 || x + w > c.width - LABEL_PAD + 0.5) continue;
        if (taken.some((t) => overlaps(r, t))) continue;
        spot = r;
        break;
      }
      if (spot) break;
    }
    if (!spot) continue;
    taken.push(spot);
    out.push(...chipShapes(it, spot, h, fontPx, style));
  }
  return out;
}

function chipShapes(it: BandLabelItem, spot: Rect, h: number, fontPx: number, style: BandLabelStyle | undefined): Shape[] {
  const band = it.band ?? { low: NaN, high: NaN, label: it.text };
  return [{ type: "chip", ...spot, r: CHIP_RADIUS, fill: style?.chip ? withAlpha(style.chip, CHIP_ALPHA) : "", top: true, band },
          { type: "text", x: spot.x + CHIP_PAD_X, y: spot.y + h / 2, text: it.text, color: labelInk(it.color, style), align: "left",
            baseline: "middle", top: true, size: fontPx }];
}

/** M98 F3: a time-anchored band's label spot clear of the candle bodies, the reserved boxes and the labels already
 * placed - inside the band first (top, middle, bottom rows; from its left edge to the pane's right edge in small steps),
 * then just above / below it. Null when every such spot touches a candle (the caller then uses the usual spots). */
function clearSpot(it: BandLabelItem, w: number, h: number, c: Converters, taken: readonly Rect[]): Rect | null {
  const top = Math.max(it.top, 0), bottom = Math.min(it.bottom, c.height);
  const ys: number[] = [];
  if (bottom - top >= h + 4) ys.push(top + 2, (top + bottom) / 2 - h / 2, bottom - 2 - h);
  ys.push(it.top - 2 - h, it.bottom + 2);
  const near = (b: Rect) => b.y < it.bottom + h + 4 && b.y + b.h > it.top - h - 4;
  const blocks = [...taken, ...(c.bodies?.() ?? []).filter(near)];
  const x0 = Math.max(LABEL_PAD, (it.left ?? 0) + LABEL_PAD);
  const xMax = c.width - LABEL_PAD - w;
  const step = Math.max(4, Math.round(w / 6));
  for (const y of ys) {
    if (y < 0 || y + h > c.height) continue;
    for (let x = x0; x <= xMax + 0.5; x += step) {
      const r = { x, y, w, h };
      if (!blocks.some((b) => overlaps(r, b))) return r;
    }
  }
  return null;
}

/** M78 (F3): the one text of an area band on every band layer (the Charts tab reading, the Copilot answer chart):
 * "Seller area · 15m · fresh" - the side, then the area's own timeframe and state when the data has them (a part the
 * data lacks is dropped, never guessed). A side that is not known: "Area". */
export function areaLabelText(a: { role?: string | null; timeframe?: string | null; state?: string | null }): string {
  const side = a.role === "supply" ? "Seller area" : a.role === "demand" ? "Buyer area" : "Area";
  return [side, a.timeframe, a.state].filter((p): p is string => typeof p === "string" && p.trim() !== "").map((p) => p.trim()).join(" · ");
}

/** M97 PR-4: where a band starts in pane pixels - 0 for a full-width band; a time-anchored band from its start time
 * (clamped to the pane's left edge when it began before the first bar shown); null when it cannot be placed (no bars
 * yet) or starts past the right edge. */
export function bandLeft(b: Pick<LayerBand, "start">, c: Pick<Converters, "x" | "width">): number | null {
  if (b.start === undefined) return 0;
  if (!Number.isFinite(b.start)) return null;
  const x = c.x(b.start);
  if (x == null || !Number.isFinite(x) || x >= c.width) return null;
  return Math.max(0, x);
}

/** Z7a-3: layer bands as shapes - a filled, translucent rectangle across the pane (a line when low == high, or when
 * the band is thinner than a pixel), then every label on top, placed by `placeBandLabels`. Bands off the price scale
 * are skipped. M97 PR-4: a band with a `start` time begins there and runs to the right edge (its label just inside
 * its left edge); a band without one is drawn exactly as before. */
export function bandShapes(bands: readonly LayerBand[], c: Converters): Shape[] {
  const out: Shape[] = [];
  const labels: BandLabelItem[] = [];
  for (const b of bands) {
    if (!Number.isFinite(b.low) || !Number.isFinite(b.high)) continue;
    const yHigh = c.y(Math.max(b.low, b.high));
    const yLow = c.y(Math.min(b.low, b.high));
    if (yHigh == null || yLow == null) continue;
    const left = bandLeft(b, c);
    if (left === null) continue;
    const color = b.color ?? DEFAULT_COLOR;
    const top = Math.min(yHigh, yLow);
    const height = Math.abs(yLow - yHigh);
    if (b.low === b.high || height < 1) {
      out.push({ type: "segment", x1: left, y1: top, x2: c.width, y2: top, color, width: 1, dash: b.style ?? "solid" });
    } else {
      out.push({ type: "rect", x: left, y: top, w: c.width - left, h: height, fill: withAlpha(color, b.opacity ?? 0.15), stroke: withAlpha(color, 0.5) });
    }
    if (b.label) {
      const band: BandRef = { low: Math.min(b.low, b.high), high: Math.max(b.low, b.high), label: b.label };
      if (b.id !== undefined) band.id = b.id;
      if (b.tip !== undefined) band.tip = b.tip;
      labels.push({ top, bottom: top + height, text: b.label, color, band, ...(b.start !== undefined ? { left, clearOfCandles: true } : {}) });
    }
  }
  return [...out, ...placeBandLabels(labels, c)];
}

/** CH3: layer segments (legs) between two data points; one end that cannot be placed drops the segment. */
export function segmentShapes(segments: readonly LayerSegment[], c: Converters): Shape[] {
  const out: Shape[] = [];
  for (const s of segments) {
    const x1 = c.x(s.t1), y1 = c.y(s.p1), y2 = c.y(s.p2);
    // M97 PR-4: `extend: "right"` - a horizontal line from its start on to the right edge (the start clamped to the left edge)
    const x2 = s.extend === "right" ? c.width : c.x(s.t2);
    if (x1 == null || y1 == null || x2 == null || y2 == null) continue;
    if (s.extend === "right" && x1 >= c.width) continue;
    const color = s.color ?? DEFAULT_COLOR;
    out.push({ type: "segment", x1: s.extend === "right" ? Math.max(0, x1) : x1, y1, x2, y2: s.extend === "right" ? y1 : y2, color,
               width: Math.min(4, Math.max(1, s.width ?? 1)), dash: s.style ?? "solid" });
    if (s.label) out.push({ type: "text", x: (x1 + x2) / 2, y: (y1 + y2) / 2 - 3, text: s.label, color, align: "center", baseline: "bottom" });
  }
  return out;
}

const LABEL_GAP = 6;

/** CH3: texts at data points (swing labels, breaks), a few pixels above or below the point. */
export function labelShapes(labels: readonly LayerLabel[], c: Converters): Shape[] {
  const out: Shape[] = [];
  for (const l of labels) {
    const x = c.x(l.time), y = c.y(l.price);
    if (x == null || y == null || !l.text) continue;
    if (l.inside && (x < 0 || x > c.width)) continue;
    const below = l.position === "below";
    out.push({ type: "text", x, y: below ? y + LABEL_GAP : y - LABEL_GAP, text: l.text, color: l.color ?? DEFAULT_COLOR, align: "center",
               baseline: below ? "top" : "bottom" });
  }
  return out;
}

/** M98 F1 + M98-P1 Q3: one candle mark as placed - its box (pane pixels) and its name's chip (null: no name, or no
 * free spot for it). */
interface PlacedMark { mark: LayerMark; box: Rect; label: Rect | null }

/** M98-P1 Q3: the one placement of the candle-box names, shared by `markShapes` (what is painted) and `markLabelRects`
 * (what a band label must keep clear of, on this layer and on every other layer of the pane). Per mark with a name: the
 * side asked for, else the other side, else one and then two more chip heights further out on either side; the first
 * spot inside the pane that is clear of the reserved boxes (`avoid`, the view controls) and of the names already placed
 * wins. A name with no free spot is left out (its box is still drawn), so the names never pile up on each other. */
function placeMarks(marks: readonly LayerMark[], c: Converters): PlacedMark[] {
  const out: PlacedMark[] = [];
  const taken: Rect[] = [...(c.avoid ?? [])];
  const size = c.labelStyle?.fontPx ?? BAND_LABEL_FONT_PX;
  const h = chipHeight(size);
  for (const m of marks) {
    const yHigh = c.y(m.high), yLow = c.y(m.low);
    if (yHigh == null || yLow == null) continue;
    const span = c.span ? c.span(m.time, m.end ?? m.time + 1) : (() => { const x = c.x(m.time); return x == null ? null : { x1: x - 3, x2: x + 3 }; })();
    if (!span || span.x2 < 0 || span.x1 > c.width) continue;
    const top = Math.min(yHigh, yLow) - MARK_PAD, bottom = Math.max(yHigh, yLow) + MARK_PAD;
    const box = { x: span.x1, y: top, w: Math.max(2, span.x2 - span.x1), h: bottom - top };
    let label: Rect | null = null;
    if (m.text) {
      const w = Math.ceil((c.measure ?? ((t: string) => t.length * LABEL_CHAR_PX))(m.text)) + 2 * CHIP_PAD_X;
      const cx = Math.min(Math.max((span.x1 + span.x2) / 2, w / 2), c.width - w / 2);
      const above = (k: number) => top - 2 - h - k * (h + 2), below = (k: number) => bottom + 2 + k * (h + 2);
      const asked = m.position === "above" ? above : below, other = m.position === "above" ? below : above;
      for (const y of [asked(0), other(0), asked(1), other(1), asked(2), other(2)]) {
        const r = { x: cx - w / 2, y, w, h };
        if (y < 0 || y + h > c.height || taken.some((t) => overlaps(r, t))) continue;
        label = r;
        break;
      }
      if (label) taken.push(label);
    }
    out.push({ mark: m, box, label });
  }
  return out;
}

/** M98-P1 Q3: the name chips the candle marks take on the pane (the rectangles `markShapes` paints them in). */
export function markLabelRects(marks: readonly LayerMark[], c: Converters): Rect[] {
  return placeMarks(marks, c).flatMap((p) => (p.label ? [p.label] : []));
}

/** M98 F1: candle marks - per mark an outlined box around exactly the chart bars of its candle (`Converters.span`),
 * from the candle's low to its high (a little padding), and its name centred above or below the box on a chip of the
 * chart background (so it reads over neighbouring candles on a phone), painted above the series (`placeMarks`). A mark
 * whose candle is not on the pane is left out. */
export function markShapes(marks: readonly LayerMark[], c: Converters): Shape[] {
  const out: Shape[] = [];
  const size = c.labelStyle?.fontPx ?? BAND_LABEL_FONT_PX;
  for (const { mark: m, box, label } of placeMarks(marks, c)) {
    const color = m.color ?? DEFAULT_COLOR;
    out.push({ type: "rect", ...box, fill: withAlpha(color, 0.12), stroke: color });
    if (!m.text || !label) continue;
    if (c.labelStyle?.chip) out.push({ type: "rect", ...label, fill: withAlpha(c.labelStyle.chip, CHIP_ALPHA), top: true });
    out.push({ type: "text", x: label.x + label.w / 2, y: label.y + label.h / 2, text: m.text, color: labelInk(color, c.labelStyle),
               align: "center", baseline: "middle", top: true, size });
  }
  return out;
}
const MARK_PAD = 2;

/** Everything a layer paints as one primitive: bands first (underneath), then segments, then labels on top. M98-P1 Q3:
 * the candle-box names are placed first and the band labels keep clear of them (and of `labelBlocks`, the names other
 * layers of the pane paint), one collision check for both. */
export function layerShapes(data: Pick<LayerData, "bands" | "segments" | "labels" | "marks">, c: Converters): Shape[] {
  const marks = data.marks ?? [];
  const names = marks.length ? markLabelRects(marks, c) : [];
  const bc = names.length ? { ...c, labelBlocks: [...(c.labelBlocks ?? []), ...names] } : c;
  return [...bandShapes(data.bands ?? [], bc), ...segmentShapes(data.segments ?? [], c), ...markShapes(marks, c),
          ...labelShapes(data.labels ?? [], c)];
}
