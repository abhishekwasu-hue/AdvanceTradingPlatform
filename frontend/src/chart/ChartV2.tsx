import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useDrawingTools } from "../charting/DrawingToolbar";
import type { LayerBand } from "../charting/engine";
import type { BandRef } from "../charting/geometry";
import { formatNumber } from "../ui/format";
import type { ChartMarker } from "../charting/markers";
import { venueZone } from "../charting/chartTypes";
import type { LightweightEngine } from "../charting/lightweight";
import { THEME_EVENT, useAppearance } from "../theme";
import type { LtpResponse } from "../types";
import { ChartCore, OVERLAYS_V2, OVERLAY_LABELS_V2, type ChartTypeV2, type LevelLine, type OverlayId, type PlotInsets } from "./chartCore";
import { ViewMemory } from "./viewMemory";
import { ChartReadout, ChartViewControls } from "./ChartViewControls";
import { INITIAL_VIEW, type Readout, type ViewState } from "./gestures";
import { DrawingSelectionBar } from "./DrawingSelectionBar";
import { LiveChip } from "./LiveChip";
import { readChartPalette, resolveChartTheme } from "./chartTheme";
import { foldLive, type ChartBar, type TimeframeId } from "./timeframes";
import { DEFAULT_CHART_PREFS, type ChartPrefs } from "./useChartPrefs";

/**
 * UI2-4b1 (Charts page plan §3): the one v2 chart component - the Chart tab, the Multi-chart cells and the charts on
 * other pages use it under `ui_v2` (UI2-4b2 onward); ProChart stays as it is for the pages without the flag.
 *
 * It draws what it is given: bars (no sample data), the trader's chart settings (`useChartPrefs`) and an optional live
 * price. The chart theme sits on the root as `data-chart-theme`, so the chart tokens resolve for it even when it
 * differs from the app theme. The chart is built once; theme, grid, panes, type and overlays change in place, so the
 * zoom and the drawings stay. The toolbar, the Indicators menu and the drawing rail are the page's (UI2-4b2, UI2-4c):
 * they reach the drawing tools through `onTools`.
 */
export interface ChartV2Props {
  candles: ChartBar[];
  timeframe: TimeframeId;
  symbol?: string;
  exchange?: string;
  chartType?: ChartTypeV2;
  /** The trader's chart settings (theme, grid, candle colours, the volume and RSI panes). */
  prefs?: ChartPrefs;
  overlays?: readonly OverlayId[];
  /** The last price: the forming bar moves (day / week / month: only a bar the server marked forming). */
  live?: (Pick<LtpResponse, "ltp" | "timestamp" | "fetched_at"> & Partial<Pick<LtpResponse, "stale" | "age_seconds">>) | null;
  /** UI2-4e: the market state of this chart's venue (null: not known). Given, the chart shows the "Live" / "Price
   * delayed" chip while it has a live price and the market is not closed; left out, no chip. */
  marketOpen?: boolean | null;
  /** AUD-G2.2 (flag `live_push`): the chip reads the age of this symbol's last pushed tick while the push is live. */
  livePush?: boolean;
  /** Owner order LIVE-CHART (2): the broker-like "Live" / "Delayed <age>" chip (the Charts page and the Terminal's
   * chart). Left out: the chip as before. */
  brokerLive?: boolean;
  /** UI2-4e: levels to mark (a signal's entry, stop and target). */
  levels?: readonly LevelLine[];
  /** M75 W-1: areas (a Copilot answer's nearest area) as filled bands with their label inside or beside them. */
  areas?: readonly LayerBand[];
  /** Review PR 3: markers on the bars (a backtest's entries and exits); each snaps to the bar at or before its time. */
  markers?: readonly ChartMarker[];
  /** Scrolled back to the oldest bars: load the page before them. */
  onLoadOlder?: () => void;
  /** The volume pane's name (UI2-4b2: where an index's volume comes from). */
  volumeLabel?: string;
  /** Shown over an empty chart (no bars yet for this symbol and timeframe). */
  emptyText?: string;
  /** The drawing tools (saved per user and symbol); on for a chart of a symbol. Off: the drawings are not drawn at all
   * (UI2-4c "Hide all"). A new drawing records this chart's timeframe (UI2-4a1). */
  drawingTools?: boolean;
  onEngine?: (engine: LightweightEngine | null) => void;
  onTools?: (tools: ReturnType<typeof useDrawingTools>) => void;
  /** Owner 21 Nov: the selected drawing's bar shows the controller's message (locked, not saved) under it; off where
   * the page shows that message itself (the Charts page's status line). */
  drawingMessage?: boolean;
  /** M97 PR-4: the band whose tooltip opened (null when it closed) - a layer highlights what the band is made of. */
  onBandTip?: (band: BandRef | null) => void;
  /** PR 2: the floating Auto / Reset / Latest controls (default on; a Multi-chart cell shows them while it is active). */
  viewControls?: boolean;
  /** PR 2: a one-finger vertical drag moves the chart instead of the page (the Charts page in full screen). Off, a
   * vertical swipe scrolls the page, as before; a mouse drag moves the price either way. */
  captureTouch?: boolean;
  /** P1-4 (2.5): the signed-in user whose zoom per symbol, exchange and timeframe is remembered on this device and
   * restored on open ("Reset" forgets it). Left out (an embedded preview, a backtest): nothing is remembered. */
  rememberViewFor?: number | string | null;
  className?: string;
}

const NO_OVERLAYS: readonly OverlayId[] = [];
const NO_LEVELS: readonly LevelLine[] = [];
const NO_MARKERS: readonly ChartMarker[] = [];
const NO_AREAS: readonly LayerBand[] = [];
/** M75 W-1: the clear margin kept around each floating control / chip a band label must not touch. */
const AVOID_PAD = 4;

/** M75 W-1 (W3): the boxes of the floating parts over the canvas (`data-label-avoid`: the view controls, the live chip,
 * the price-line legend) and the library's attribution mark (`#tv-attr-logo`), in the plot's pixels, grown by a small margin - band labels are placed clear of them. The
 * crosshair readout is left out: it shows only while the trader points at the chart. */
export function labelAvoidRects(plot: Element, root: Element): { x: number; y: number; w: number; h: number }[] {
  const at = plot.getBoundingClientRect();
  return [...root.querySelectorAll("[data-label-avoid], #tv-attr-logo")].map((el) => el.getBoundingClientRect())
    .filter((r) => r.width > 0 && r.height > 0)
    .map((r) => ({ x: Math.round(r.left - at.left - AVOID_PAD), y: Math.round(r.top - at.top - AVOID_PAD),
                   w: Math.round(r.width + 2 * AVOID_PAD), h: Math.round(r.height + 2 * AVOID_PAD) }));
}

/** M97 PR-4 / M98 F3: below this chart width (px) a band with rows (a supply / demand zone) opens its details in a
 * small bottom sheet under the chart instead of a tooltip over it. */
const NARROW_TIP = 560;
/** M78 (F5): a tap that moved less than this (px) is a tap, not a pan. */
const TAP_SLOP = 8;
/** M78 (F5): the open band tooltip - the band and the plot point it was asked at. */
interface BandTipState { band: BandRef; x: number; y: number; tapped?: boolean }

/** M98 F3: a band with rows on a narrow chart opens a bottom sheet - only by a tap or a click, and it stays open while
 * the pointer moves on (to its close button) until the close button, a tap elsewhere, a pan or Escape. */
const asSheet = (tip: Pick<BandTipState, "band"> | null, width: number) => !!tip?.band.tip?.length && width < NARROW_TIP;

/** M78 (F5): a band's prices in place - its label, then its top and bottom (formatNumber), next to the point that was
 * tapped (phone) or hovered (desktop), turned towards the middle of the chart so it never runs off it. */
export function BandTip({ tip, width }: { tip: BandTipState; width: number }) {
  const left = tip.x <= width / 2;
  // M97 PR-4: a tooltip with the layer's rows is wider - on a narrow chart (a phone) it spans the chart with a small
  // margin and wraps, so it never runs off the screen
  const rows = !!tip.band.tip?.length;
  const narrow = rows && width < NARROW_TIP;
  const style = { top: Math.max(0, tip.y + 12), boxShadow: "var(--shadow)",
    ...(narrow ? { left: 8, right: 8 } : left ? { left: tip.x + 12 } : { right: Math.max(0, width - tip.x + 12) }) };
  return (
    <div role="tooltip" data-band-tip className={`pointer-events-none absolute z-20 rounded-control border border-border bg-surface-1 px-space-2 py-space-1 text-t12 text-fg tabular-nums ${narrow ? "whitespace-normal" : "whitespace-nowrap"}`} style={style}>
      {tip.band.label && <p className="font-semibold">{tip.band.label}</p>}
      {tip.band.tip?.length ? (
        // M97 PR-4: the layer's own rows (a supply / demand zone: formation, state, its lines, the leg / base numbers)
        <dl className="grid grid-cols-[auto_1fr] gap-x-space-2" data-band-rows>
          {tip.band.tip.map(([k, v]) => <div key={k} className="contents"><dt>{k}</dt><dd className="text-right">{v}</dd></div>)}
        </dl>
      ) : (
        <dl className="grid grid-cols-[auto_auto] gap-x-space-2">
          <dt>Top</dt><dd className="text-right" data-band-top>{formatNumber(tip.band.high, 2)}</dd>
          <dt>Bottom</dt><dd className="text-right" data-band-bottom>{formatNumber(tip.band.low, 2)}</dd>
        </dl>
      )}
    </div>
  );
}

/** M98 F3: a tapped zone's details on a phone - a small sheet at the bottom of the screen (never over the chart's
 * middle), closed until a zone is tapped, with a close button; the rows in two columns so it stays short. */
export function BandSheet({ band, onClose }: { band: BandRef; onClose: () => void }) {
  return (
    <section role="dialog" aria-modal="false" aria-label={band.label || "Zone details"} data-band-sheet
      className="fixed inset-x-0 bottom-0 z-40 max-h-[35vh] overflow-y-auto rounded-t-panel border-t border-border bg-surface-1 px-space-3 pb-space-3 pt-space-2 text-t12 text-fg tabular-nums"
      style={{ boxShadow: "var(--shadow)" }}>
      <div className="flex items-center justify-between gap-space-2">
        {band.label ? <p className="min-w-0 truncate font-semibold">{band.label}</p> : <span />}
        <button type="button" onClick={onClose} aria-label="Close zone details" data-band-sheet-close
          className="inline-flex h-11 min-w-11 shrink-0 items-center justify-center rounded-control text-t14 text-fg-muted hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand">
          ×
        </button>
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-space-2 gap-y-space-1 sm:grid-cols-[auto_1fr_auto_1fr]" data-band-rows>
        {(band.tip ?? []).map(([k, v]) => <div key={k} className="contents"><dt className="text-fg-muted">{k}</dt><dd className="text-right">{v}</dd></div>)}
      </dl>
    </section>
  );
}

export default function ChartV2({
  candles, timeframe, symbol, exchange = "NSE", chartType = "candles", prefs = DEFAULT_CHART_PREFS, overlays = NO_OVERLAYS, live,
  marketOpen, livePush = false, brokerLive = false, levels = NO_LEVELS, areas = NO_AREAS, markers = NO_MARKERS, onLoadOlder, volumeLabel = "Volume", emptyText = "Prices for this timeframe load as they arrive.", drawingTools = true, drawingMessage = true, onEngine, onTools, onBandTip, viewControls = true, captureTouch = false, rememberViewFor = null, className = "h-[480px]",
}: ChartV2Props) {
  const rootRef = useRef<HTMLDivElement>(null);
  const plotRef = useRef<HTMLDivElement>(null);
  const [core, setCore] = useState<ChartCore | null>(null);
  const [view, setView] = useState<ViewState>(INITIAL_VIEW);
  const [insets, setInsets] = useState<PlotInsets | null>(null);
  const [readout, setReadout] = useState<Readout | null>(null);
  const [bandTip, setBandTip] = useState<BandTipState | null>(null);
  const [topRow, setTopRow] = useState<HTMLDivElement | null>(null);   // the selected drawing's bar keeps clear of it
  const [, , appTheme] = useAppearance();
  const theme = resolveChartTheme(prefs.theme, appTheme);
  const callbacks = useRef({ onLoadOlder, onEngine, onTools, onBandTip });
  callbacks.current = { onLoadOlder, onEngine, onTools, onBandTip };
  const display = useMemo(() => foldLive(candles, live?.ltp, live?.timestamp ?? live?.fetched_at, timeframe, exchange, live?.fetched_at), [candles, live, timeframe, exchange]);

  // Built once per mount (and per venue: the time axis zone); everything else changes in place below.
  useEffect(() => {
    if (!plotRef.current) return undefined;
    const c = new ChartCore(plotRef.current, {
      palette: readChartPalette(rootRef.current, prefs.candle_colors), grid: prefs.grid, panes: prefs.indicators, type: chartType,
      overlays, zone: venueZone(exchange), timeframe, onLoadOlder: () => callbacks.current.onLoadOlder?.(),
      onView: setView, onInsets: setInsets, onReadout: setReadout,
    });
    setCore(c);
    callbacks.current.onEngine?.(c.engine);
    return () => { callbacks.current.onEngine?.(null); setCore(null); c.remove(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [exchange]);

  // The chart theme, the grid or the candle colours changed, or the app theme / colour-blind option did (THEME_EVENT).
  const { up, down } = prefs.candle_colors ?? {};
  useEffect(() => {
    if (!core) return undefined;
    const apply = () => core.applyTheme(readChartPalette(rootRef.current, up && down ? { up, down } : null), prefs.grid);
    apply();
    window.addEventListener(THEME_EVENT, apply);
    return () => window.removeEventListener(THEME_EVENT, apply);
  }, [core, theme, prefs.grid, up, down]);

  useEffect(() => { core?.setInteraction({ vertTouchDrag: captureTouch }); }, [core, captureTouch]);
  // P1-4 (2.5): before the data effect below, so the first bars already open on the remembered view.
  useEffect(() => { core?.setViewMemory(rememberViewFor === null || rememberViewFor === undefined ? null : new ViewMemory(String(rememberViewFor))); },
            [core, rememberViewFor]);

  const { volume, rsi } = prefs.indicators;
  useEffect(() => { core?.setPanes({ volume, rsi }); }, [core, volume, rsi]);
  useEffect(() => { core?.setType(chartType); }, [core, chartType]);
  useEffect(() => { core?.setTimeframe(timeframe); }, [core, timeframe]);
  useEffect(() => { core?.setVolumeLabel(volumeLabel); }, [core, volumeLabel]);
  const overlayKey = overlays.join(",");
  useEffect(() => { core?.setOverlays(overlays); }, [core, overlayKey]);  // eslint-disable-line react-hooks/exhaustive-deps
  const levelKey = levels.map((l) => `${l.price}|${l.title}|${l.tone}`).join(",");
  useEffect(() => { core?.setLevels(levels); }, [core, levelKey]);  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { core?.setMarkers(markers); }, [core, markers]);
  const areaKey = areas.map((a) => `${a.low}|${a.high}|${a.role ?? ""}|${a.label ?? ""}|${a.color ?? ""}|${a.opacity ?? ""}|${a.style ?? ""}`).join(",");
  useEffect(() => { core?.setAreas(areas); }, [core, areaKey]);  // eslint-disable-line react-hooks/exhaustive-deps
  // M75 W-1: after each render the floating parts may have moved or grown ("Latest" comes and goes, the chip's text
  // changes); the engine repaints only when the boxes really changed.
  useLayoutEffect(() => {
    if (core && plotRef.current && rootRef.current) core.setLabelAvoid(labelAvoidRects(plotRef.current, rootRef.current));
  });
  // ...and when the chart is resized (the controls follow the pane's right edge without a render).
  useEffect(() => {
    const root = rootRef.current, plot = plotRef.current;
    if (!core || !root || !plot || typeof ResizeObserver !== "function") return undefined;
    const ro = new ResizeObserver(() => core.setLabelAvoid(labelAvoidRects(plot, root)));
    ro.observe(root);
    return () => ro.disconnect();
  }, [core]);
  // The chart type is not in the key: setType re-renders the same bars in place, so the trader's zoom stays.
  useEffect(() => { core?.setData(display, `${symbol ?? ""}|${exchange}|${timeframe}`); }, [core, display, symbol, exchange, timeframe]);

  // M78 (F5): a band's prices on hover (mouse) or tap (touch / pen) of the band or its label, in place; a tap elsewhere,
  // a pan, leaving the chart with the mouse or Escape closes it.
  useEffect(() => {
    const root = rootRef.current, plot = plotRef.current;
    if (!core || !root || !plot) return undefined;
    const at = (e: PointerEvent, tapped = false): BandTipState | null => {
      const r = plot.getBoundingClientRect();
      const x = e.clientX - r.left, y = e.clientY - r.top;
      const band = core.bandAt(x, y);
      if (!band) return null;
      // M98 F3: on a narrow chart a hover never opens a zone's sheet (only a tap / click does)
      if (!tapped && asSheet({ band }, plot.clientWidth)) return null;
      return { band, x, y, tapped };
    };
    const keepSheet = (prev: BandTipState | null) => !!prev?.tapped && asSheet(prev, plot.clientWidth);
    let down: { x: number; y: number } | null = null;
    const onDown = (e: PointerEvent) => { down = { x: e.clientX, y: e.clientY }; };
    const onMove = (e: PointerEvent) => {
      if (e.pointerType === "mouse") {
        if (e.buttons === 0) setBandTip((prev) => (keepSheet(prev) ? prev : at(e)));
        else setBandTip(null);
        return;
      }
      if (down && Math.hypot(e.clientX - down.x, e.clientY - down.y) > TAP_SLOP) setBandTip(null);
    };
    const onUp = (e: PointerEvent) => {
      const tap = down && Math.hypot(e.clientX - down.x, e.clientY - down.y) <= TAP_SLOP;
      down = null;
      if (tap && (e.pointerType !== "mouse" || plot.clientWidth < NARROW_TIP)) setBandTip(at(e, true));
    };
    const onLeave = (e: PointerEvent) => { if (e.pointerType === "mouse") setBandTip((prev) => (keepSheet(prev) ? prev : null)); };
    const onOutside = (e: PointerEvent) => { if (!(e.target instanceof Node) || !root.contains(e.target)) setBandTip(null); };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setBandTip(null); };
    plot.addEventListener("pointerdown", onDown);
    plot.addEventListener("pointermove", onMove);
    plot.addEventListener("pointerup", onUp);
    plot.addEventListener("pointerleave", onLeave);
    document.addEventListener("pointerdown", onOutside);
    document.addEventListener("keydown", onKey);
    return () => {
      plot.removeEventListener("pointerdown", onDown);
      plot.removeEventListener("pointermove", onMove);
      plot.removeEventListener("pointerup", onUp);
      plot.removeEventListener("pointerleave", onLeave);
      document.removeEventListener("pointerdown", onOutside);
      document.removeEventListener("keydown", onKey);
    };
  }, [core]);
  // the chart's own areas changed (another answer): an open tooltip would name a band that may be gone
  useEffect(() => { setBandTip(null); }, [areaKey]);
  // M97 PR-4: the page hears which band's tooltip is open (by its band, the same object while it stays open)
  const tipBand = bandTip?.band ?? null;
  useEffect(() => { callbacks.current.onBandTip?.(tipBand); }, [tipBand]);

  const tools = useDrawingTools(core?.engine ?? null, core ? plotRef.current : null, symbol, exchange, drawingTools, timeframe);
  useEffect(() => { callbacks.current.onTools?.(tools); }, [tools.view, tools.controller]);  // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div ref={rootRef} data-chart-theme={theme} data-chart-grid={prefs.grid ? "on" : "off"} data-markers={markers.length} className={`relative w-full ${className}`}
         data-autoscale={view.autoScale ? "on" : "off"} data-latest-visible={view.latestVisible ? "yes" : "no"} data-crosshair={readout ? "on" : "off"}
         style={{ backgroundColor: "rgb(var(--chart-bg))" }}>
      <div ref={plotRef} className="h-full w-full" />
      {(overlays.length > 0 || (marketOpen !== undefined && !!live) || readout) && (
        <div ref={setTopRow} data-chart-top-row className="pointer-events-none absolute left-space-2 top-space-2 z-10 flex flex-wrap items-center gap-x-space-3 gap-y-space-1">
          {marketOpen !== undefined && <span data-label-avoid className="pointer-events-auto empty:hidden"><LiveChip live={live} marketOpen={marketOpen} push={livePush && symbol ? { symbol, exchange } : null} broker={brokerLive} /></span>}
          {overlays.length > 0 && (
            // The price lines' legend (UI2-4b2), in their chart colours; the lower panes name themselves on the canvas.
            <ul aria-label="Price lines" data-chart-legend data-label-avoid className="flex flex-wrap gap-x-space-3 text-t12" style={{ color: "rgb(var(--chart-text))" }}>
              {OVERLAYS_V2.map((id, i) => overlays.includes(id) && (
                <li key={id} className="flex items-center gap-space-1">
                  <span aria-hidden className="inline-block h-0.5 w-3 rounded-pill" style={{ backgroundColor: `rgb(var(--chart-ov-${i + 1}))` }} />
                  {OVERLAY_LABELS_V2[id]}
                </li>
              ))}
            </ul>
          )}
          {readout && core && <ChartReadout readout={readout} format={(p) => core.formatPrice(p)} />}
        </div>
      )}
      {viewControls && core && insets && candles.length > 0 && (
        <ChartViewControls view={view} insets={insets} onAuto={() => core.setAutoScale(!view.autoScale)}
          onReset={() => core.resetView()} onLatest={() => core.scrollToLatest()} />
      )}
      {drawingTools && (
        <DrawingSelectionBar view={tools.view} controller={tools.controller} insets={insets} root={rootRef.current} avoid={topRow} showMessage={drawingMessage} />
      )}
      {bandTip && (asSheet(bandTip, plotRef.current?.clientWidth ?? 0)
        ? <BandSheet band={bandTip.band} onClose={() => setBandTip(null)} />
        : <BandTip tip={bandTip} width={plotRef.current?.clientWidth ?? 0} />)}
      {candles.length === 0 && (
        // C1: above the library's canvases (they stack over an unlayered sibling), so the empty state is never hidden.
        <p data-chart-empty className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center px-space-4 text-center text-t13" style={{ color: "rgb(var(--chart-text))" }}>
          {emptyText}
        </p>
      )}
    </div>
  );
}
