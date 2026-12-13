/**
 * CH1/CH2 (ADR-0023): `ChartEngine` over the lightweight-charts v5 chart that ProChart already draws.
 *
 * ProChart keeps rendering its candles, indicators, price lines, zones and markers exactly as before (no visible
 * change); this adapter adds what sits above the interface:
 * - drawings: `hline` as a price line (it keeps its axis label); every other `drawing/1` kind as a v5 series primitive
 *   (CH2b, `primitives.ts` + `geometry.ts`), placed by time/price so it follows scroll, zoom and timeframe changes;
 * - layers: their lines as price lines; their bands (Z7a-3 market zones), segments and labels (CH3 price action) as one
 *   series primitive under the drawings (markers stay ProChart's job);
 * - events: crosshair, click, visible range.
 * Studies are recorded in the layout; ProChart draws its own until CH6 moves them onto ScreenQL.
 */
import { DEFAULT_INTERACTION, interactionOptions, type InteractionOptions } from "../chart/chartOptions";
import { ANCHOR_RULES, type DrawingKind, type DrawingV1 } from "./drawings";
import type { BandRole, ChartEngine, EngineBar, EngineEvent, EngineLayout, LayerBand, LayerData, LayerLabel, LayerMark, LayerSegment, StudyLine, StudySpec } from "./engine";
import { DEFAULT_COLOR, bandLeft, barSpan, layerShapes, markLabelRects, timeToLogical, type BandLabelStyle, type BandRef, type Converters, type Rect } from "./geometry";
import { DrawingPrimitive, LayerPrimitive, SelectionPrimitive } from "./primitives";
import { logicalToTime, type DataPoint } from "./tools";

// The slice of the lightweight-charts API this adapter uses (structural, so tests can pass a fake).
type PriceLineLike = object;
interface PriceLineOptionsLike { price: number; color: string; lineWidth: 1 | 2 | 3 | 4; lineStyle: number; axisLabelVisible: boolean; title: string }
export interface CandleSeriesLike {
  setData(data: unknown[]): void;
  update(bar: unknown): void;
  createPriceLine(options: PriceLineOptionsLike): PriceLineLike;
  removePriceLine(line: PriceLineLike): void;
  priceToCoordinate(price: number): number | null;
  coordinateToPrice(coordinate: number): number | null;
  data(): readonly { time: unknown }[];
  subscribeDataChanged(handler: () => void): void;
  unsubscribeDataChanged(handler: () => void): void;
  attachPrimitive(primitive: DrawingPrimitive | LayerPrimitive | SelectionPrimitive): void;
  detachPrimitive(primitive: DrawingPrimitive | LayerPrimitive | SelectionPrimitive): void;
}
interface MouseParamsLike { time?: unknown; point?: { x: number; y: number }; sourceEvent?: unknown }
export interface ChartLike {
  /** CH-EW screenshot: the chart's panes, axes and primitives as one canvas (lightweight-charts `takeScreenshot`). */
  takeScreenshot?(addTopLayer?: boolean, includeCrosshair?: boolean): HTMLCanvasElement;
  // R4: the gesture options are written as full objects (chart/chartOptions), never as the booleans the library expands.
  applyOptions(options: Partial<InteractionOptions>): void;
  // CH5 crosshair link (optional in the structural slice: test fakes without them simply are not followed).
  setCrosshairPosition?(price: number, time: never, series: never): void;
  clearCrosshairPosition?(): void;
  paneSize(): { width: number; height: number };
  // UI2-4b1: v5 native panes (optional: a chart of one pane, or a test fake, has no panes below the price pane).
  panes?(): readonly { getHeight(): number }[];
  priceScale(id: string): { width(): number };
  subscribeCrosshairMove(handler: (p: MouseParamsLike) => void): void;
  unsubscribeCrosshairMove(handler: (p: MouseParamsLike) => void): void;
  subscribeClick(handler: (p: MouseParamsLike) => void): void;
  unsubscribeClick(handler: (p: MouseParamsLike) => void): void;
  timeScale(): {
    subscribeVisibleTimeRangeChange(handler: (r: { from: unknown; to: unknown } | null) => void): void;
    unsubscribeVisibleTimeRangeChange(handler: (r: { from: unknown; to: unknown } | null) => void): void;
    logicalToCoordinate(logical: number): number | null;
    coordinateToLogical(x: number): number | null;
    // CEPE-1: the time range sync of two charts side by side (optional: test fakes without it are simply not moved).
    setVisibleRange?(range: { from: never; to: never }): void;
  };
}

/** N4 CH6: how the engine adds study lines (ProChart passes the real `addSeries(LineSeries, ..., pane)`; tests a fake). */
export interface LineSeriesLike { setData(data: { time: number; value: number }[]): void }
export interface LineFactory { add(pane: number, color: string, title: string, group?: string): LineSeriesLike; remove(line: LineSeriesLike): void }
/** The pane every "own"-pane study shares, under the candles (pane 0). */
export const STUDY_PANE = 1;

const LINE_STYLE = { solid: 0, dotted: 1, dashed: 2 } as const;
const SUPPORTED: ReadonlySet<DrawingKind> = new Set(Object.keys(ANCHOR_RULES) as DrawingKind[]);
const timeSec = (t: unknown): number => (typeof t === "number" ? t : typeof t === "string" ? Math.floor(Date.parse(t) / 1000) : NaN);

type Rendered = { kind: "priceLine"; line: PriceLineLike } | { kind: "primitive"; primitive: DrawingPrimitive } | { kind: "none" };

export class LightweightEngine implements ChartEngine {
  readonly name = "lightweight-v5";
  private symbol: string | null = null;
  private timeframe: string | null = null;
  private studies = new Map<string, StudySpec>();
  private drawings = new Map<string, DrawingV1>();
  private rendered = new Map<string, Rendered>();
  private layers = new Map<string, { lines: PriceLineLike[]; bands: LayerPrimitive | null; data: LayerBand[]; marks: LayerMark[] }>();
  private studyLines = new Map<string, { line: LineSeriesLike; pane: number; color: string; group?: string }>();
  private listeners = new Set<(e: EngineEvent) => void>();
  private unsubs: (() => void)[] = [];
  private disposed = false;
  private barTimes: number[] | null = null;                    // the candles' times (epoch s), rebuilt when the data changes
  private defaultColor: string | null = null;                  // UI2-4b1: the chart theme's colour for a default-coloured drawing
  private zoneColors: Partial<Record<BandRole, string>> = {};  // M75 W-1: the chart theme's buyer / seller area colours
  private labelAvoid: readonly Rect[] = [];                    // M75 W-1: pane rectangles layer labels keep clear of
  private labelStyle: BandLabelStyle | undefined;              // M78: band labels' font size, chip and fallback ink (chart tokens)
  private selectedId: string | null = null;                    // the drawing whose anchor handles are shown
  private selection: SelectionPrimitive | null = null;

  /** `panning` (R4): the owner of the gesture options (the v2 `ChartCore`), asked to suspend / resume them. Without
   * one (ProChart) the engine writes the default gesture options itself, as full objects. */
  constructor(private readonly chart: ChartLike, private readonly candles: CandleSeriesLike, private readonly priceOf?: (y: number) => number | null,
              private readonly lines?: LineFactory, private readonly panning?: (enabled: boolean) => void) {
    // CH5: a move with a point but no pointer event behind it was not the user's (a programmatic crosshair); leaving the
    // pane (no point) counts as the user's, so linked charts let go too.
    const cross = (p: MouseParamsLike) => this.emit({ type: "crosshair", time: typeof p.time === "number" ? p.time : null, price: this.price(p),
                                                       user: p.point == null || p.sourceEvent != null });
    const click = (p: MouseParamsLike) => this.emit({ type: "click", time: typeof p.time === "number" ? p.time : null, price: this.price(p) });
    const range = (r: { from: unknown; to: unknown } | null) => {
      if (r && typeof r.from === "number" && typeof r.to === "number") this.emit({ type: "visibleRangeChanged", from: r.from, to: r.to });
    };
    const dataChanged = () => { this.barTimes = null; };
    candles.subscribeDataChanged(dataChanged);
    this.unsubs.push(() => candles.unsubscribeDataChanged(dataChanged));
    chart.subscribeCrosshairMove(cross);
    chart.subscribeClick(click);
    chart.timeScale().subscribeVisibleTimeRangeChange(range);
    this.unsubs.push(() => chart.unsubscribeCrosshairMove(cross), () => chart.unsubscribeClick(click),
                     () => chart.timeScale().unsubscribeVisibleTimeRangeChange(range));
  }

  // Assumes the candles carry every time point of the main chart's time scale (true in ProChart: all main-chart series
  // share the candle times, gaps as whitespace), so an index into the candle data is the chart's logical index.
  private times(): number[] {
    if (!this.barTimes) this.barTimes = this.candles.data().map((b) => timeSec(b.time)).filter(Number.isFinite);
    return this.barTimes;
  }

  /** Converters for one paint: anchor time -> fractional bar index -> x; price -> y on the candle scale. */
  private converters(width: number, height: number): Converters | null {
    const times = this.times();
    if (times.length === 0) return null;
    const scale = this.chart.timeScale();
    // M98 F1 / F3: half a bar's spacing (from two neighbouring bars' x), for a candle's box and a body's width
    const half = () => {
      const a = scale.logicalToCoordinate(0), b = scale.logicalToCoordinate(1);
      return a == null || b == null ? 3 : Math.max(1, Math.abs(b - a) / 2);
    };
    return {
      x: (t) => {
        const logical = timeToLogical(times, t);
        return logical == null ? null : scale.logicalToCoordinate(logical);
      },
      y: (p) => this.candles.priceToCoordinate(p),
      width, height,
      span: (t, end) => {
        const bars = barSpan(times, t, end);
        if (!bars) return null;
        const x1 = scale.logicalToCoordinate(bars[0]), x2 = scale.logicalToCoordinate(bars[1]);
        if (x1 == null || x2 == null) return null;
        const h = half();
        return { x1: x1 - h, x2: x2 + h };
      },
      bodies: () => this.bodies(width, half()),
      ranges: () => this.ranges(width, half()),
    };
  }

  /** M98 F3: the candle bodies on the pane (pixels) - 80 % of the bar spacing wide, at least 1 px tall. */
  private bodies(width: number, half: number): Rect[] {
    const scale = this.chart.timeScale();
    const data = this.candles.data() as readonly { open?: number; close?: number; value?: number }[];
    const from = Math.max(0, Math.floor(scale.coordinateToLogical(0) ?? 0));
    const to = Math.min(data.length - 1, Math.ceil(scale.coordinateToLogical(width) ?? data.length - 1));
    const out: Rect[] = [];
    for (let i = from; i <= to; i += 1) {
      const d = data[i];
      const o = d?.open ?? d?.value, c = d?.close ?? d?.value;
      if (o == null || c == null) continue;
      const x = scale.logicalToCoordinate(i), y1 = this.candles.priceToCoordinate(Math.max(o, c)), y2 = this.candles.priceToCoordinate(Math.min(o, c));
      if (x == null || y1 == null || y2 == null) continue;
      const w = Math.max(1, half * 1.6);
      out.push({ x: x - w / 2, y: Math.min(y1, y2), w, h: Math.max(1, Math.abs(y2 - y1)) });
    }
    return out;
  }

  /** G0 round 6 fix 5: the candles' high-low rectangles on the pane (pixels, wicks included) - 80 % of the bar spacing wide. */
  private ranges(width: number, half: number): Rect[] {
    const scale = this.chart.timeScale();
    const data = this.candles.data() as readonly { high?: number; low?: number; value?: number }[];
    const from = Math.max(0, Math.floor(scale.coordinateToLogical(0) ?? 0));
    const to = Math.min(data.length - 1, Math.ceil(scale.coordinateToLogical(width) ?? data.length - 1));
    const out: Rect[] = [];
    for (let i = from; i <= to; i += 1) {
      const d = data[i];
      const hi = d?.high ?? d?.value, lo = d?.low ?? d?.value;
      if (hi == null || lo == null) continue;
      const x = scale.logicalToCoordinate(i), y1 = this.candles.priceToCoordinate(hi), y2 = this.candles.priceToCoordinate(lo);
      if (x == null || y1 == null || y2 == null) continue;
      const w = Math.max(1, half * 1.6);
      out.push({ x: x - w / 2, y: Math.min(y1, y2), w, h: Math.max(1, Math.abs(y2 - y1)) });
    }
    return out;
  }

  // CH2c-2: what the drawing tools need from the chart (pointer -> data, hit-test geometry, pan on/off).

  /** The candle times (epoch seconds) the anchors are placed on. */
  candleTimes(): readonly number[] { return this.times(); }

  /** Converters for the current pane, for hit-testing (the same mapping the primitives paint with). */
  paneConverters(): Converters | null {
    const size = this.chart.paneSize();
    return this.converters(size.width, size.height);
  }

  /** Pixels from the chart element's left edge to the pane's (the left price scale, when shown). */
  paneOffsetX(): number { return this.chart.priceScale("left").width(); }

  /** UI2-4b1: the price pane's height when panes sit under it on the same chart (v5 native panes), else null. The
   * drawing tools ignore a pointer below it: y there is a volume or RSI value, not a price. */
  pricePaneHeight(): number | null {
    const panes = this.chart.panes?.() ?? [];
    return panes.length > 1 ? panes[0].getHeight() : null;
  }

  /** UI2-4b1: shows drawings saved with the default colour in the chart theme's colour instead (as shown only; the
   * stored drawing and `serialize` keep the colour it was saved with). null: the default as saved. */
  setDefaultDrawingColor(color: string | null) {
    if (color === this.defaultColor) return;
    this.defaultColor = color;
    for (const [id, d] of [...this.drawings]) { this.removeDrawing(id); this.addDrawing(id, d); }
  }

  /** M75 W-1: the chart theme's colours for bands with a `role` (buyer / seller areas); a band without a role, or an
   * engine never given them (the v1 chart), keeps the band's own colour. Layers repaint in place. */
  setZoneColors(colors: Partial<Record<BandRole, string>>) {
    if (JSON.stringify(colors) === JSON.stringify(this.zoneColors)) return;
    this.zoneColors = { ...colors };
    this.refreshLayers();
  }

  /** M75 W-1 (W3): pane rectangles (the floating view controls, the chip row) no band label may sit on. */
  setLabelAvoid(rects: readonly Rect[]) {
    if (JSON.stringify(rects) === JSON.stringify(this.labelAvoid)) return;
    this.labelAvoid = rects.map((r) => ({ ...r }));
    this.refreshLayers();
  }

  /** M78 (F1 / F2): how band labels look - the chart's axis-label font size, the chip (chart background) and the
   * fallback ink (chart text), from the chart tokens. Layers repaint in place. */
  setLabelStyle(style: BandLabelStyle) {
    if (JSON.stringify(style) === JSON.stringify(this.labelStyle)) return;
    this.labelStyle = { ...style };
    this.refreshLayers();
    this.paintSelection(false);
  }

  /** The drawing tools' selection: round handles at the drawing's anchors, above every drawing, filled with the chart
   * background (the label chip token) and ringed in the drawing's colour as shown. null: no handles. The drawing itself
   * is drawn as it is (its own colour and width). */
  setSelectedDrawing(id: string | null) {
    if (id === this.selectedId) return;
    this.selectedId = id;
    this.paintSelection(true);
  }

  /** `reattach`: put the handles on top again (a new selection, or the selected drawing was drawn anew). */
  private paintSelection(reattach: boolean) {
    const d = this.selectedId != null ? this.drawings.get(this.selectedId) : undefined;
    if (this.selection && (reattach || !d || this.disposed)) {
      this.candles.detachPrimitive(this.selection);
      this.selection = null;
    }
    if (!d || this.disposed) return;
    const shown = this.themed(d);
    const fill = this.labelStyle?.chip ?? null;
    if (this.selection) {
      this.selection.set(shown, fill);
      return;
    }
    this.selection = new SelectionPrimitive(shown, (w, h) => this.converters(w, h), fill);
    this.candles.attachPrimitive(this.selection);
  }

  /** M78 (F5): the band under a pane point - a band label's chip first, then the thinnest band whose price range
   * holds the point (a line: within a few pixels) - with its bottom / top prices; null when there is none, or when the
   * point is outside the price pane as last painted. Every price comes from the layer's data, never from pixels. */
  bandAt(x: number, y: number): BandRef | null {
    for (const layer of this.layers.values()) {
      const hit = layer.bands?.labelAt(x, y);
      if (hit && Number.isFinite(hit.low) && Number.isFinite(hit.high)) return hit;
    }
    let best: { ref: BandRef; span: number } | null = null;
    for (const layer of this.layers.values()) {
      const size = layer.bands?.paneSize();
      if (!size || x < 0 || y < 0 || x > size.width || y > size.height) continue;
      let conv: Converters | null | undefined;
      for (const b of layer.data) {
        if (!Number.isFinite(b.low) || !Number.isFinite(b.high)) continue;
        if (b.start !== undefined) {                                  // M97 PR-4: a time-anchored band starts at its time
          if (conv === undefined) conv = this.paneConverters();
          const left = conv ? bandLeft(b, conv) : null;
          if (left === null || x < left) continue;
        }
        const low = Math.min(b.low, b.high), high = Math.max(b.low, b.high);
        const y1 = this.candles.priceToCoordinate(high), y2 = this.candles.priceToCoordinate(low);
        if (y1 == null || y2 == null) continue;
        const [top, bottom] = [Math.min(y1, y2), Math.max(y1, y2)];
        const slack = bottom - top < 6 ? 3 : 0;                     // a line or a thin band is still easy to hit
        if (y < top - slack || y > bottom + slack) continue;
        if (!best || bottom - top < best.span) {
          const ref: BandRef = { low, high, label: b.label ?? "" };
          if (b.id !== undefined) ref.id = b.id;
          if (b.tip !== undefined) ref.tip = b.tip;
          best = { ref, span: bottom - top };
        }
      }
    }
    return best ? best.ref : null;
  }

  private refreshLayers() {
    for (const layer of this.layers.values()) layer.bands?.refresh();
  }

  private themedBand = (b: LayerBand): LayerBand => {
    const color = b.role ? this.zoneColors[b.role] : undefined;
    return color ? { ...b, color } : b;
  };

  /** M98 F1: a candle mark with a `role` in the theme's buyer / seller colour. */
  private themedMark = (m: LayerMark): LayerMark => {
    const color = m.role ? this.zoneColors[m.role] : undefined;
    return color ? { ...m, color } : m;
  };

  /** M97 PR-4: a segment with a `role` in the theme's buyer / seller colour, as a band's. */
  private themedSegment = (s: LayerSegment): LayerSegment => {
    const color = s.role ? this.zoneColors[s.role] : undefined;
    return color ? { ...s, color } : s;
  };

  /** BT-DRAW 2d: a label with a `role` in the theme's buyer / seller colour, as a segment's. */
  private themedLabel = (l: LayerLabel): LayerLabel => {
    const color = l.role ? this.zoneColors[l.role] : undefined;
    return color ? { ...l, color } : l;
  };

  /** A pane point (pixels) as time and price, or null outside the data's reach. Time comes from the bar under x
   * (interpolated between bars, extrapolated past the last one), so an anchor is exact on any timeframe. */
  toData(x: number, y: number): DataPoint | null {
    const logical = this.chart.timeScale().coordinateToLogical(x);
    const p = this.candles.coordinateToPrice(y);
    const t = logical == null ? null : logicalToTime(this.times(), logical);
    return t == null || p == null || !Number.isFinite(p) ? null : { t, p };
  }

  /** CH-EW: the chart as an image - candles, layers and drawings (both canvas layers; the host clears the selection
   * first, so no handles show), the crosshair left out; null on an engine whose chart cannot do it or once removed. */
  screenshot(): HTMLCanvasElement | null {
    if (this.disposed || !this.chart.takeScreenshot) return null;
    return this.chart.takeScreenshot(true, false);
  }

  /** CH-EW Magnet: the point moved to the candle under it (the nearest bar by time) and to the nearer of its high and
   * low; null with no candles or past the last one by more than half a bar. */
  snapToCandle(pt: DataPoint): DataPoint | null {
    return snapToBars(this.candles.data() as readonly CandleLike[], pt);
  }

  /** Scrolling and zooming off while a drawing is dragged, so the chart does not pan under the pointer. R4: the owner
   * of the gesture options does it, so resuming gives back exactly the options before (a vertical swipe still scrolls
   * the page; the axis drag and double-click settings stay). */
  setPanning(enabled: boolean) {
    if (this.disposed) return;                                 // a tool unbinding after the chart was removed (unmount mid-drag)
    if (this.panning) { this.panning(enabled); return; }
    this.chart.applyOptions(interactionOptions({ ...DEFAULT_INTERACTION, suspended: !enabled }));
  }

  private price(p: MouseParamsLike): number | null {
    return p.point && this.priceOf ? this.priceOf(p.point.y) : null;
  }

  private emit(event: EngineEvent) {
    for (const l of this.listeners) l(event);
  }

  setSymbol(symbol: string) { this.symbol = symbol; }
  setTimeframe(timeframe: string) { this.timeframe = timeframe; }
  setBars(bars: EngineBar[]) { this.candles.setData(bars.map((b) => ({ ...b }))); }
  appendBar(bar: EngineBar) { this.candles.update({ ...bar }); }
  addStudy(spec: StudySpec) { this.studies.set(spec.id, spec); }
  removeStudy(id: string) { this.studies.delete(id); }
  supports(kind: DrawingKind) { return SUPPORTED.has(kind); }

  addDrawing(id: string, drawing: DrawingV1) {
    const current = this.rendered.get(id);
    if (current?.kind === "primitive" && drawing.kind !== "hline") {     // same primitive, new anchors: no re-attach
      this.drawings.set(id, drawing);
      current.primitive.setDrawing(this.themed(drawing));
      if (id === this.selectedId) this.paintSelection(false);
      return;
    }
    this.removeDrawing(id);
    this.drawings.set(id, drawing);
    this.rendered.set(id, this.draw(drawing));
    if (id === this.selectedId) this.paintSelection(true);
  }

  updateDrawing(id: string, drawing: DrawingV1) {
    this.addDrawing(id, drawing);
    this.emit({ type: "drawingChanged", id, drawing });
  }

  removeDrawing(id: string) {
    const r = this.rendered.get(id);
    if (r?.kind === "priceLine") this.candles.removePriceLine(r.line);
    if (r?.kind === "primitive") this.candles.detachPrimitive(r.primitive);
    this.rendered.delete(id);
    this.drawings.delete(id);
    if (id === this.selectedId) this.paintSelection(false);
  }

  private themed(d: DrawingV1): DrawingV1 {
    return this.defaultColor && (d.style?.color ?? DEFAULT_COLOR).toLowerCase() === DEFAULT_COLOR.toLowerCase()
      ? { ...d, style: { ...d.style, color: this.defaultColor } } : d;
  }

  private draw(drawing: DrawingV1): Rendered {
    const d = this.themed(drawing);
    const style = d.style ?? {};
    const color = style.color ?? DEFAULT_COLOR;
    const width = Math.min(4, Math.max(1, style.width ?? 1)) as 1 | 2 | 3 | 4;
    const lineStyle = LINE_STYLE[style.line ?? "solid"];
    if (d.kind === "hline" && d.anchors[0]?.p != null) {
      return { kind: "priceLine", line: this.candles.createPriceLine({ price: d.anchors[0].p, color, lineWidth: width, lineStyle, axisLabelVisible: true, title: d.text ?? "" }) };
    }
    if (d.kind === "hline") return { kind: "none" };
    const primitive = new DrawingPrimitive(d, (w, h) => this.converters(w, h));
    this.candles.attachPrimitive(primitive);
    return { kind: "primitive", primitive };
  }

  setLayer(id: string, data: LayerData | null) {
    const old = this.layers.get(id);
    for (const line of old?.lines ?? []) this.candles.removePriceLine(line);
    if (old?.bands) this.candles.detachPrimitive(old.bands);
    this.layers.delete(id);
    if (!data) {
      if (old?.marks.length) this.refreshLayers();                                // M98-P1 Q3: the others' labels move back
      return;
    }
    const made = (data.lines ?? []).filter((l) => Number.isFinite(l.price)).map((l) => this.candles.createPriceLine({
      price: l.price, color: l.color ?? "#64748b", lineWidth: 1, lineStyle: LINE_STYLE[l.style ?? "dashed"], axisLabelVisible: false, title: l.title ?? "",
    }));
    let bands: LayerPrimitive | null = null;
    if (data.bands?.length || data.segments?.length || data.labels?.length || data.marks?.length || data.paint) {
      const shapes = { bands: [...(data.bands ?? [])], segments: [...(data.segments ?? [])], labels: [...(data.labels ?? [])], marks: [...(data.marks ?? [])] };
      bands = new LayerPrimitive((c) => {
        const cc = { ...c, avoid: [...this.labelAvoid, ...(c.avoid ?? [])], labelStyle: this.labelStyle };
        // M98-P1 Q3: the candle-box names every other layer paints (a tap's highlight) - this layer's band labels keep
        // clear of them, by the same placement those layers paint with
        const names = [...this.layers].flatMap(([key, l]) => (key !== id && l.marks.length ? markLabelRects(l.marks, cc) : []));
        return layerShapes({ ...shapes, bands: shapes.bands.map(this.themedBand), segments: shapes.segments.map(this.themedSegment),
                             labels: shapes.labels.map(this.themedLabel),
                             marks: shapes.marks.map(this.themedMark) }, names.length ? { ...cc, labelBlocks: names } : cc)
          .concat(data.paint ? data.paint(cc) : []);                              // AMW P13: the layer's own placement
      }, (w, h) => this.converters(w, h));
      this.candles.attachPrimitive(bands);
    }
    this.layers.set(id, { lines: made, bands, data: [...(data.bands ?? [])], marks: [...(data.marks ?? [])] });
    if ((old?.marks.length ?? 0) || data.marks?.length) this.refreshLayers();      // M98-P1 Q3: the others' labels move
  }

  /** N4 CH6: one line series per study id, kept while its pane and colour stay (only the data is replaced). */
  setStudy(id: string, line: StudyLine | null) {
    const old = this.studyLines.get(id);
    const pane = line?.pane === "own" ? STUDY_PANE : 0;
    const color = line?.color ?? "#2563eb";
    if (old && (!line || old.pane !== pane || old.color !== color || old.group !== line.group)) {
      this.lines?.remove(old.line);
      this.studyLines.delete(id);
    }
    if (!line || !this.lines) return;
    let cur = this.studyLines.get(id);
    if (!cur) {
      cur = { line: this.lines.add(pane, color, line.title ?? "", line.group), pane, color, group: line.group };
      this.studyLines.set(id, cur);
    }
    cur.line.setData(line.data);
  }

  serialize(): EngineLayout {
    return { engine: this.name, symbol: this.symbol, timeframe: this.timeframe, studies: [...this.studies.values()],
             drawings: Object.fromEntries(this.drawings) };
  }

  deserialize(layout: EngineLayout) {
    for (const id of [...this.drawings.keys()]) this.removeDrawing(id);
    this.symbol = layout.symbol;
    this.timeframe = layout.timeframe;
    this.studies = new Map(layout.studies.map((s) => [s.id, s]));
    for (const [id, d] of Object.entries(layout.drawings)) this.addDrawing(id, d);
  }

  /** CH5: the crosshair on this chart's own bar at or before `time` (at that bar's close), or hidden with null. */
  setCrosshair(time: number | null) {
    if (this.disposed) return;
    const times = this.times();
    if (time == null || times.length === 0 || time < times[0]) { this.chart.clearCrosshairPosition?.(); return; }
    let lo = 0, hi = times.length - 1;
    while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (times[mid] <= time) lo = mid; else hi = mid - 1; }
    const bar = this.candles.data()[lo] as { close?: number; value?: number } | undefined;
    const price = bar?.close ?? bar?.value;
    if (price == null || !Number.isFinite(price)) { this.chart.clearCrosshairPosition?.(); return; }
    this.chart.setCrosshairPosition?.(price, times[lo] as never, this.candles as never);
  }

  /** CEPE-1: shows the time range `from`..`to` (seconds), as a linked chart's scroll / zoom; ignored when the chart has
   * no bars yet (the library throws on an empty time scale). */
  setVisibleTimeRange(from: number, to: number) {
    if (this.disposed || this.times().length === 0 || !(from < to)) return;
    try { this.chart.timeScale().setVisibleRange?.({ from: from as never, to: to as never }); }
    catch { /* intentional: a range the library cannot show yet (data still loading) - the next move sets it */ }
  }

  on(listener: (event: EngineEvent) => void) {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  }

  dispose() {
    if (this.disposed) return;
    this.disposed = true;
    for (const u of this.unsubs) u();
    for (const id of [...this.drawings.keys()]) this.removeDrawing(id);
    for (const id of [...this.layers.keys()]) this.setLayer(id, null);
    for (const id of [...this.studyLines.keys()]) this.setStudy(id, null);
    this.listeners.clear();
  }
}

/** A bar of the candle series as the magnet reads it: OHLC bars carry high and low, a line or whitespace bar a value
 * or nothing. */
export interface CandleLike { time: unknown; high?: number; low?: number; value?: number }

/** CH-EW Magnet (pure): the bar nearest in time to `pt` among bars in ascending time, and the nearer of its high and
 * low. A bar without both (whitespace) is skipped; a point more than half a bar's spacing before the first bar or after
 * the last one is not snapped (null), so a point placed in the empty space to the right stays where it is clicked. */
export function snapToBars(bars: readonly CandleLike[], pt: DataPoint): DataPoint | null {
  const rows: { t: number; high: number; low: number }[] = [];
  for (const b of bars) {
    const t = timeSec(b.time);
    const high = b.high ?? b.value;
    const low = b.low ?? b.value;
    if (Number.isFinite(t) && high != null && low != null && Number.isFinite(high) && Number.isFinite(low)) rows.push({ t, high, low });
  }
  const n = rows.length;
  if (!n || !Number.isFinite(pt.t) || !Number.isFinite(pt.p)) return null;
  const gap = n > 1 ? (rows[n - 1].t - rows[0].t) / (n - 1) : 0;
  if (pt.t < rows[0].t - gap / 2 || pt.t > rows[n - 1].t + gap / 2) return null;
  let lo = 0, hi = n - 1;                                   // the last bar starting at or before pt.t
  while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (rows[mid].t <= pt.t) lo = mid; else hi = mid - 1; }
  const a = rows[lo];
  const b = rows[Math.min(n - 1, lo + 1)];
  const bar = Math.abs(b.t - pt.t) < Math.abs(pt.t - a.t) ? b : a;
  return { t: bar.t, p: Math.abs(pt.p - bar.high) <= Math.abs(pt.p - bar.low) ? bar.high : bar.low };
}
