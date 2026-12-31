import { ExternalLink, Filter, Layers, LayoutGrid, ListTree, Maximize2, Minimize2, ScanSearch, ScanText, Square, Workflow } from "lucide-react";
import { MAX_STRATEGIES, StrategyLayerV2, StrategyPickerV2, useStrategyList } from "../strategyChart/StrategyOverlay";
import { StrategyBuilderV2 } from "../strategyChart/BuilderV2";
import { strategyChartApi } from "../strategyChart/model";
import type { ChartMarker } from "../charting/markers";
import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import type { BandRef } from "../charting/geometry";
import type { DrawingKind } from "../charting/drawings";
import type { useDrawingTools } from "../charting/DrawingToolbar";
import type { LightweightEngine } from "../charting/lightweight";
import type { DrawingController } from "../charting/tools";
import { LtpHub } from "../charting/ltpHub";
import { livePushOn } from "../live/livePush";
import { liveTicks } from "../live/liveTicks";
import { useLiveLtp } from "../components/chartHelpers";
import { Sheet } from "../components/primitives/Dialog";
import { cx } from "../components/primitives/cx";
import { hubViewOf, readCarry } from "../fno/hubModel";
import { HubTabsView, useHubInfo } from "../fno/SymbolHubTabsV2";
import { pathFor, type PageProps } from "../routes";
import { chartsPath } from "../shell/shellRoutes";
import { analyzeTimeframe, useHasAskAiEntry, useRegisterAskAi } from "../shell/askAiEntry";
import { PageIntro } from "../ui/PageIntro";
import { SubTabs } from "../ui/SubTabs";
import { recentKeyFor, type PickedSymbol } from "../ui/SymbolPicker";
import { useFeatures } from "../ui/useFeatures";
import { useInPlace } from "../inplace/context";
import PageDishV2 from "../growth/PageDishV2";
import { PHONE_QUERY, useMediaQuery } from "../utils/useMediaQuery";
import { ChartToolbar, toolbarIconBtn, type ToolbarAction } from "./ChartToolbar";
import ChartV2 from "./ChartV2";
import { CollapsibleDrawingRail, DrawingRail } from "./DrawingRail";
import { placeHint } from "./drawingRail";
import {
  addressTimeframe, chartTabPath, chartsSymbol, drawingNote, marketChip, toolbarMarketChip, offeredTimeframes, readLastSymbol, readView, saveLastSymbol, saveView, volumeLabelFor,
  type ChartsView,
} from "./chartsPage";
import { offKey, toggle as toggleIndicator } from "./indicatorsModel";
import { CandlePool, START_PARAMS, startChartFrom } from "./multiChart";
import MultiChartV2 from "./MultiChartV2";
import type { LevelLine } from "./chartCore";
import { useChartScreenshot } from "./ScreenshotDialog";
import { DAILY_OR_LONGER, DEFAULT_TIMEFRAME, timeframeLabel, type TimeframeId } from "./timeframes";
import { useNoBroker } from "../ui/noBroker";
import { useChartCandles } from "./useChartCandles";
import { LIVE_POLL_MS } from "./liveChip";
import { useChartPrefs } from "./useChartPrefs";
import { useFullscreen } from "./useFullscreen";
import { useMarketStatus } from "./useMarketStatus";
import { useTradesLayer } from "./useTradesLayer";
import { OI_PROFILE_LAYER_ID, useProfileLayers, VOLUME_PROFILE_LAYER_ID } from "./profileLayer";
import { ReadChartPanel, useReadChart } from "./ReadChartV2";
import { VISION_FLAG, useVisionReadOnPress } from "../chartReader/AmwVisionReadV2";
import { DEFAULT_PA_OPTIONS, PA_LAYER_ID, PaBar, usePaLayer, type PaOptions } from "./paLayer";
import { readTimeframe } from "./readChart";
import { WatchlistPanel } from "./WatchlistPanel";
import { ScreenLegend, useScreenOverlay } from "./ScreenOverlay";
import { OPTIONS_EM_LAYER_ID, useOptionsExpectedMove } from "../optionChain/expectedMoveLayer";
import { SD_LAYER_ID, useSdZones } from "./sdZones";
import { SdZonesBar } from "./SdZonesBar";
import { TemplateLegend, useTemplateOverlay } from "./TemplateOverlay";
import { DEFAULT_VSA_OPTIONS, VSA_LAYER_ID, VsaBar, useVsaLayer, type VsaOptions } from "./vsaLayer";
import { WYCKOFF_LAYER_ID, WyckoffBar, useWyckoffLayer } from "./wyckoffLayer";
import { DEFAULT_FIB_EW_SHOW, FIB_EW_LAYER_ID, FibEwBar, useFibEwLayer, type FibEwShow } from "./fibEwLayer";
import { AMW_LAYER_ID, AmwBar, DEFAULT_AMW_SHOW, useAmwLayer, type AmwShow } from "./amwLayer";
import { VISION_PLAN_LAYER_ID, VisionPlanStrip, useVisionPlanLayer } from "./visionPlanLayer";
import { isIndex } from "../paperbot/model";
import { OVERLAY_PARAM, OVERLAY_TF_PARAM, overlayFromSearch } from "../strategyTemplates/link";
import { SCREEN_PARAM, screenParam, type ScreenFrom } from "./watchScreen";
import type { WatchItem } from "./watchlistsV2";
import { Skeleton } from "../components/primitives";
import ChartTradeBar from "./ChartTradeBar";

/**
 * UI2-4b2 (UI v2 proposal §6, Charts page plan §3): the Charts page at `/charts` and `/charts/:symbol`, v2 only.
 * - Tab "Chart" (default): one large v2 chart (ChartV2) and one top bar - symbol, market state, timeframe, chart type,
 *   Indicators, undo / redo for drawings, chart settings, full screen (button, F, Escape).
 * - CT-1 C1: the top bar is the one ChartToolbar (full mode; src/chart/ChartToolbar.tsx). CT-1 L1: on a phone it is one
 *   line (Symbol · Timeframe · Indicators · Draw · More) and the page has one tab row (the hub tabs); Multi-chart is
 *   then a More item, and the Multi-chart view has a "One chart" button back. From 768 px nothing changed.
 * - Tab "Multi-chart" (only while `chart_workspace` is on): UI2-4d, the CH5 workspace with a v2 chart per cell
 *   (MultiChartV2). Each tab reads nothing while the other shows; both keep their bars, and the cells' shared reads
 *   (one candle pool, one last-price hub) belong to the page, so switching tabs does not read everything again.
 * The v2 shell puts the broker gate in front of this page (src/ui/dataPages.ts): signed out, with no broker or before
 * the day's broker login the trader sees the gate card, never candles or sample data. Candles, the live price and the
 * drawings all come from the trader's own broker session and account.
 *
 * UI2-4c: the drawing rail left of the chart (a "Draw" menu on a phone) and, while `watchlists` is on, the watchlist -
 * a right column from 1024 px (it can be hidden), a bottom sheet below. A watchlist row opens its symbol and keeps the
 * timeframe, chart type, indicators and whether the drawings are hidden.
 *
 * FNO-3: the symbol hub's tab row "Chart | Option chain | Futures | Overview" on top (src/fno/SymbolHubTabsV2.tsx;
 * Option chain and Futures only when the symbol has F&O). Futures (`?hub=futures`) and Overview (`?hub=overview`) show
 * here in place of the chart, which then reads nothing; the expiry and the timeframe carry across the tabs.
 *
 * M91 C1 (flag `watchlist_screen`): a stock opened from a watchlist with a screen chosen carries it in the address
 * (`?wscreen=`); the chart then draws that screen (src/chart/ScreenOverlay.tsx) with its legend below, and the toolbar's
 * "Screen overlay" hides it. A symbol picked any other way opens without it: nothing is drawn.
 * M94 F16 (flag `intraday_pack`): a strategy template's "Show on a chart" opens the chart with `?tpl=H6&tpltf=5m`; the
 * toolbar's "Template overlay" then draws the template's conditions (src/chart/TemplateOverlay.tsx) only when pressed,
 * with its legend below. The address keeps it while another symbol is picked.
 */
type Tools = ReturnType<typeof useDrawingTools>;

// FNO-3: the symbol hub's Futures and Overview tabs, each its own lazy chunk (read only when one is opened).
const FuturesChainV2 = lazy(() => import("../fno/FuturesChainV2"));
const OverviewV2 = lazy(() => import("../fno/OverviewV2"));

const focus = "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand";

/** The market sessions (the app's one shared status read, every minute; UI2-4e) and the server's timeframes (read
 * once; a failed read offers the timeframes every server has, so the page never waits on it). */
function useChartsContext() {
  const { status, at } = useMarketStatus();
  const [timeframes, setTimeframes] = useState<string[] | null>(null);
  useEffect(() => {
    let live = true;
    api.marketDataSources().then((s) => { if (live) setTimeframes(Array.isArray(s.timeframes) ? s.timeframes : []); }).catch(() => { if (live) setTimeframes([]); });
    return () => { live = false; };
  }, []);
  return { status, timeframes, now: at || Date.now() };
}

/** Owner 4 Dec ("every Charts tab feature on the Terminal's chart, as it is - no half here, half there"): the Terminal's
 * chart panel IS this page (as its chain is the Option chain page) - one component, every layer, menu, reading and tool.
 * Embedded: the host's symbol (his picks go back to the host), the host's levels, the timeframe reported to the host; the
 * page-level parts (intro, hub tabs, Multi-chart, watchlist, the page's own order bar and Ask AI hand-over) stay on the
 * Charts tab. The saved view (layers, overlays, timeframe) is the Charts tab's own, so both show the same chart. */
export interface ChartsEmbed {
  symbol: string;
  exchange?: string;
  onSymbol?: (symbol: string | null) => void;
  onTimeframe?: (tf: TimeframeId) => void;
  levels?: readonly LevelLine[];
  screenId?: number | null;
}

export default function ChartsPageV2({ embed }: Partial<PageProps> & { embed?: ChartsEmbed }) {
  const { symbol: pathSymbol } = useParams<{ symbol?: string }>();
  const fromPath = embed ? embed.symbol : pathSymbol;
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const { user } = useAuth();
  const userId = user?.id ?? null;
  const features = useFeatures();
  const symbol = chartsSymbol(fromPath?.trim() ? fromPath : null, readLastSymbol(userId));
  const exchange = ((embed ? embed.exchange : params.get("exchange")) ?? "NSE").trim().toUpperCase() || "NSE";
  const multi = !embed && features.on("chart_workspace");
  const watchOn = !embed && features.on("watchlists");
  const hubOn = features.on("data_hub");
  // AUD-G2.2 (flag live_push): the charts follow the live price stream; their timers are only the fallback.
  const pushOn = livePushOn((name) => features.on(name));
  const wide = useMediaQuery("(min-width: 1024px)");
  const phone = useMediaQuery(PHONE_QUERY);
  const [sheet, setSheet] = useState(false);
  const hubView = embed ? null : hubViewOf(params);
  const hubInfo = useHubInfo(symbol);
  const tab = multi && !hubView && params.get("tab") === "multi" ? "multi" : "chart";
  useEffect(() => { if (!embed) saveLastSymbol(userId, symbol); }, [embed, userId, symbol]);

  const { status, timeframes, now } = useChartsContext();
  const offered = useMemo(() => offeredTimeframes(timeframes), [timeframes]);
  const [view, setViewState] = useState<ChartsView>(() => readView(userId));
  // Another user without a remount: that user's own view, so nothing is saved under the wrong key.
  const [viewUser, setViewUser] = useState(userId);
  if (viewUser !== userId) { setViewUser(userId); setViewState(readView(userId)); }
  const setView = useCallback((patch: Partial<ChartsView>) => setViewState((v) => {
    const next = { ...v, ...patch };
    saveView(userId, next);
    return next;
  }), [userId]);
  // UI2-4e: a timeframe in the address (an embedded chart's "Open in Chart tab", an old chart window link) is taken
  // before anything is read, then leaves the address.
  const fromAddress = tab === "chart" && !embed ? addressTimeframe(params) : null;
  if (fromAddress && fromAddress !== view.timeframe) setView({ timeframe: fromAddress });
  useEffect(() => {
    if (fromAddress) setParams((prev) => { const next = new URLSearchParams(prev); next.delete("tf"); return next; }, { replace: true });
  }, [fromAddress, setParams]);
  // A stored week or month waits for the server's timeframes (it may not offer them) instead of loading 5m first.
  const waiting = timeframes === null && (view.timeframe === "week" || view.timeframe === "month");
  const chosen: TimeframeId = waiting || offered.includes(view.timeframe) ? view.timeframe : DEFAULT_TIMEFRAME;
  // M86 D2: without a broker an intraday chart has no bars - the chart opens on D (NSE's end-of-day files) until the
  // trader picks a timeframe himself; his saved view is not changed.
  const noBroker = useNoBroker();
  const [picked, setPicked] = useState(false);
  const timeframe: TimeframeId = noBroker && !picked && !fromAddress && !DAILY_OR_LONGER.has(chosen) ? "day" : chosen;
  const chip = marketChip(status, exchange, now);
  const tellTimeframe = useRef(embed?.onTimeframe);
  tellTimeframe.current = embed?.onTimeframe;
  useEffect(() => { tellTimeframe.current?.(timeframe); }, [timeframe]);

  const prefs = useChartPrefs(userId);
  // While the Multi-chart tab shows, the Chart tab keeps its bars and reads nothing (one refresh when it shows again).
  const data = useChartCandles({ enabled: !waiting, paused: tab !== "chart" || hubView !== null, symbol, exchange, timeframe, livePush: pushOn });
  const last = data.candles[data.candles.length - 1];
  // The live price moves the newest bar: intraday while the market is open (or its state is not known), day / week /
  // month only while the server marks that bar as forming.
  const liveOn = DAILY_OR_LONGER.has(timeframe) ? !!last?.forming : chip?.open !== false;
  // Owner order LIVE-CHART (2): each pushed tick moves the forming candle at once; without the stream the price is read
  // every LIVE_POLL_MS (the chip then says "Delayed").
  const live = useLiveLtp(liveOn && data.candles.length > 0 && tab === "chart" && !hubView, symbol, exchange, undefined, LIVE_POLL_MS, pushOn);
  const shownChip = toolbarMarketChip(chip, live.ltp !== null);

  const [engine, setEngine] = useState<LightweightEngine | null>(null);
  const [tools, setTools] = useState<Tools | null>(null);
  // M91 C1: the screen of the watchlist this stock was opened from (none: nothing drawn), and its one toggle.
  const screenId = embed ? embed.screenId ?? null : watchOn && features.on("watchlist_screen") ? Number(params.get(SCREEN_PARAM)) || null : null;
  const [screenShown, setScreenShown] = useState(true);
  const screen = useScreenOverlay(engine, { screenId, symbol, exchange, timeframe, candles: data.candles,
    on: screenShown && tab === "chart" && !hubView });
  // SFC P1 (flag strategy_chart): his own strategies on the chart - their indicators, signals and trades only. P2: up to
  // MAX_STRATEGIES at once, each keeping the first colour free when it was chosen (removing one never recolours another).
  const strategyOn = features.on("strategy_chart") && tab === "chart" && !hubView;
  // SFC P5: the builder drawer - new or edit; a save redraws the strategy at once (its layer remounts)
  const [builder, setBuilder] = useState<{ open: boolean; editId: number | null }>({ open: false, editId: null });
  const [stratRev, setStratRev] = useState(0);
  const strategies = useStrategyList(strategyOn, strategyChartApi, stratRev);
  const [stratChosen, setStratChosen] = useState<{ id: string; slot: number }[]>([]);
  const [pickerOpen, setPickerOpen] = useState(false);
  const pickStrategy = useCallback((id: string | null) => setStratChosen((cur) => {
    if (id === null) return [];
    if (cur.some((c) => c.id === id)) return cur.filter((c) => c.id !== id);
    if (cur.length >= MAX_STRATEGIES) return cur;
    const used = new Set(cur.map((c) => c.slot));
    const slot = Array.from({ length: MAX_STRATEGIES }, (_, k) => k).find((k) => !used.has(k)) ?? 0;
    return [...cur, { id, slot }];
  }), []);
  const [stratMarks, setStratMarks] = useState<Record<string, ChartMarker[]>>({});
  const [whySlot, setWhySlot] = useState<HTMLDivElement | null>(null);
  const onStratMarkers = useCallback((id: string, marks: ChartMarker[]) => setStratMarks((cur) => {
    if ((cur[id] ?? []) === marks || (!marks.length && !cur[id])) return cur;
    const next = { ...cur };
    if (marks.length) next[id] = marks; else delete next[id];
    return next;
  }), []);
  const stratMarkers = useMemo(() => stratChosen.flatMap((c) => stratMarks[c.id] ?? []), [stratChosen, stratMarks]);
  // M94 F16: the template overlay from the address - read and drawn only on demand (its toolbar button; off at first)
  const tplAsk = features.on("intraday_pack") || features.on("sd_pack") ? overlayFromSearch(`?${params.toString()}`) : null;
  const [tplShown, setTplShown] = useState(false);
  const tpl = useTemplateOverlay({ template: tplAsk?.template ?? null, templateTf: tplAsk?.timeframe ?? null, symbol, exchange, timeframe,
    candles: data.candles, on: tplShown && tplAsk !== null && tab === "chart" && !hubView });
  // M99 P5: the Fibonacci + Elliott layer (flag fib_ew_pack) - the Fibonacci tool, clusters, the count and its rules, marks with "Why?"
  const [fibEwShow, setFibEwShow] = useState<FibEwShow>(DEFAULT_FIB_EW_SHOW);
  const fibEwOn = view.layers.includes(FIB_EW_LAYER_ID) && features.on("fib_ew_pack") && tab === "chart" && !hubView;
  const fibEw = useFibEwLayer({ engine, symbol, exchange, timeframe, candles: data.candles, on: fibEwOn, show: fibEwShow });
  // AMW-BOT B3 / B4 (flag amw_a1_bot): the AMW A1 strategy layer - owner 8 Dec: off until the trader turns it on in
  // Indicators (opt-in until the engine passes a blind holdout); its drawing as of the last closed bar and the RSI pane with
  // the owner's own period; read again when a new bar closes
  const [amwShow, setAmwShow] = useState<AmwShow>(DEFAULT_AMW_SHOW);
  const amwOn = view.layers.includes(AMW_LAYER_ID) && features.on("amw_a1_bot") && tab === "chart" && !hubView;
  // AMW P13 (TD2): the reading's layer toggles, saved per user in the chart settings (`amw_layers`)
  const amw = useAmwLayer({ engine, symbol, exchange, timeframe, candles: data.candles, on: amwOn, show: amwShow,
    layers: prefs.prefs.amw_layers, index: isIndex(symbol) });
  // Owner 8 Dec (flag amw_vision): the vision analyst's stored NIFTY plan - on by default on NIFTY (off only when the trader
  // turned it off); display only, no new read, it touches no order
  const visionOn = !view.layers.includes(offKey(VISION_PLAN_LAYER_ID)) && features.on("amw_vision") && tab === "chart" && !hubView;
  const vision = useVisionPlanLayer({ engine, symbol, on: visionOn, theme: prefs.prefs.theme, timeframe, candles: data.candles });
  // M99 P6: the price pattern readings (flag pa_pack) - read again when a new bar closes; each mark with its "Why?" below
  const [paOptions, setPaOptions] = useState<PaOptions>(DEFAULT_PA_OPTIONS);
  const paOn = view.layers.includes(PA_LAYER_ID) && features.on("pa_pack") && tab === "chart" && !hubView;
  const paLayer = usePaLayer({ symbol, exchange, timeframe, candles: data.candles, on: paOn, options: paOptions });
  const tradesNote = useTradesLayer(engine, `${exchange}:${symbol}`, data.candles, view.layers.includes("trades") && features.on("chart_trades_layer"));
  // M99 P3: the volume spread readings (flag vsa_pack) - read again when a new bar closes; each mark with its "Why?" below
  const [vsaOptions, setVsaOptions] = useState<VsaOptions>(DEFAULT_VSA_OPTIONS);
  const vsaOn = view.layers.includes(VSA_LAYER_ID) && features.on("vsa_pack") && tab === "chart" && !hubView;
  const vsaLayer = useVsaLayer({ symbol, exchange, timeframe, candles: data.candles, on: vsaOn, options: vsaOptions });
  // M99 P4: the Wyckoff ranges, phases and events (flag wyckoff_pack) - boxes and phase letters on the chart, marks with "Why?"
  const wyckoffOn = view.layers.includes(WYCKOFF_LAYER_ID) && features.on("wyckoff_pack") && tab === "chart" && !hubView;
  const wyckoffLayer = useWyckoffLayer({ engine, symbol, exchange, timeframe, candles: data.candles, on: wyckoffOn });
  const chartMarkers = useMemo(() => {
    const extra = [...tpl.markers, ...vsaLayer.markers, ...wyckoffLayer.markers, ...paLayer.markers, ...fibEw.markers, ...stratMarkers];
    return extra.length ? [...screen.markers, ...extra].sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp)) : screen.markers;
  }, [screen.markers, tpl.markers, vsaLayer.markers, wyckoffLayer.markers, paLayer.markers, fibEw.markers, stratMarkers]);
  // M97 PR-4: Supply & Demand zones (flag sd_pack) - read again when a new bar arrives; a tapped zone's candles highlighted
  const [tipBand, setTipBand] = useState<BandRef | null>(null);
  const sdOn = view.layers.includes(SD_LAYER_ID) && features.on("sd_pack") && tab === "chart" && !hubView;
  const sd = useSdZones(engine, `${exchange}:${symbol}`, timeframe, sdOn, last ? Date.parse(last.timestamp) : null, tipBand, prefs.prefs.sd_overlay);
  // VP-OI: the volume and OI profiles over the loaded bars (drawn in the browser from the bars already here)
  const profileNote = useProfileLayers(engine, data.candles, view.layers.includes(VOLUME_PROFILE_LAYER_ID) && features.on("ui_v2") && tab === "chart" && !hubView,
    view.layers.includes(OI_PROFILE_LAYER_ID) && features.on("ui_v2") && tab === "chart" && !hubView);
  const emNote = useOptionsExpectedMove(engine, symbol, view.layers.includes(OPTIONS_EM_LAYER_ID) && tab === "chart" && !hubView, chip ? chip.open : null);   // M96 N1
  // AUD-T5: Read this chart (ui_v2 + read_chart) - the server's reading as of the last closed bar, drawn while it is on.
  const readOn = features.on("read_chart");
  const readTf = readTimeframe(timeframe);
  const [reading, setReading] = useState(false);
  const read = useReadChart(engine, `${exchange}:${symbol}`, readTf, readOn && reading && tab === "chart" && !hubView);
  const visionSaid = useVisionReadOnPress(symbol, readOn && reading && tab === "chart" && !hubView, features.on(VISION_FLAG));   // owner 31 Dec
  // CT-1 C10: inside the shell, Read this chart and Analyze a chart live in the top bar's one Ask AI (src/shell/askAiEntry.tsx);
  // the page hands it the symbol, the timeframe and the reading's switch. Outside the shell the toolbar keeps its buttons.
  const shellAsk = useHasAskAiEntry() && !embed;      // embedded: the toolbar keeps Read this chart (the host owns Ask AI)
  const onChartTab = tab === "chart" && !hubView;
  useRegisterAskAi(shellAsk ? {
    symbol, timeframe: onChartTab ? timeframeLabel(timeframe) : undefined,
    read: readOn && readTf && onChartTab ? { on: reading, toggle: () => setReading((v) => !v) } : undefined,
    analyze: onChartTab && symbol ? { symbol, timeframe: analyzeTimeframe(timeframe) } : undefined,      // AN-1
  } : null);

  // CHP-2: a tool picked and not yet placed stays picked when the symbol (and so the drawing controller) changes.
  const armed = useRef<{ kind: DrawingKind; text?: string; ctl: DrawingController } | null>(null);
  useEffect(() => {
    const ctl = tools?.controller;
    if (view.drawings_hidden) { armed.current = null; return; }          // Hide all puts the tools down
    if (!ctl || !tools?.view) return;
    const last = armed.current;
    if (last && last.ctl !== ctl) {
      armed.current = { ...last, ctl };
      if (!ctl.armed()) ctl.setTool(last.kind, last.text);
      return;
    }
    const now = ctl.armed();
    armed.current = now ? { ...now, ctl } : null;
  }, [tools, view.drawings_hidden]);

  const root = useRef<HTMLDivElement>(null);
  const busy = useCallback(() => !!tools?.controller?.view().tool || !!root.current?.querySelector("[role='dialog'], [role='alertdialog'], [role='listbox']"), [tools]);
  const fs = useFullscreen(root, busy, tab === "chart" && !embed);      // embedded: its button only (the F key belongs to the page)

  const pick = (p: PickedSymbol, from?: ScreenFrom) => {
    if (embed) { if (p.symbol !== symbol) embed.onSymbol?.(p.symbol); return; }
    const base = screenParam(p.exchange && p.exchange !== "NSE" ? `?exchange=${encodeURIComponent(p.exchange)}` : "", from);
    // M94 F16: the template overlay stays with the chart when another symbol is picked
    const keep = tplAsk ? `${OVERLAY_PARAM}=${encodeURIComponent(tplAsk.template)}${tplAsk.timeframe ? `&${OVERLAY_TF_PARAM}=${encodeURIComponent(tplAsk.timeframe)}` : ""}` : "";
    const q = keep ? `${base}${base ? "&" : "?"}${keep}` : base;
    if (p.symbol !== symbol || p.exchange !== exchange || (from?.screenId ?? null) !== screenId) navigate(`${chartsPath(p.symbol)}${q}`);
  };
  const openItem = (item: WatchItem, from?: ScreenFrom) => { setSheet(false); pick(item, from); };
  const toggleWatchlist = () => (wide ? setView({ watchlist_open: !view.watchlist_open }) : setSheet(true));
  const column = watchOn && wide && view.watchlist_open;
  const watchlist = (touch: boolean, onClose?: () => void) => (
    <WatchlistPanel connectButton={false} symbol={symbol} exchange={exchange} onOpen={openItem} listId={view.watchlist_id} onListId={(id) => setView({ watchlist_id: id })}
      systemKey={view.watchlist_system} onSystemKey={(key) => setView({ watchlist_system: key })}
      storageKey={recentKeyFor(userId)} onClose={onClose} touch={touch} className="h-full" liveTicks={hubOn} />
  );
  const setTab = (t: "chart" | "multi") => setParams((prev) => {
    const next = new URLSearchParams(prev);
    if (t === "multi") next.set("tab", "multi"); else next.delete("tab");
    return next;
  }, { replace: true });
  const indicatorState = { panes: prefs.prefs.indicators, overlays: view.overlays, layers: view.layers };
  const onIndicator = (id: string) => {
    const change = toggleIndicator(id, indicatorState);
    if ("panes" in change) prefs.update({ indicators: change.panes });
    else setView(change);
    // M97 PR-5 (Z7): the server knows the overlay is on, so the Copilot's chart answer adds the zones only then
    if (id === SD_LAYER_ID && "layers" in change) prefs.update({ sd_zones: change.layers.includes(SD_LAYER_ID) });
  };

  const drawingText = drawingNote(tools?.view?.message) ?? placeHint(tools?.view?.tool, phone);
  // CT-1 C1: the host's actions in the one ChartToolbar - icon buttons from 768 px, labelled rows under More on a phone.
  // CH-EW (owner 8 Dec): the camera button - the chart with its drawings as a picture to download, copy or share
  const shot = useChartScreenshot({ engine, root: root.current, symbol, timeframe: timeframeLabel(timeframe), controller: tools?.controller ?? null });
  const actions: ToolbarAction[] = [
    ...(strategyOn ? [{ id: "strategy", label: "Strategy", title: stratChosen.length ? "Add, change or remove your strategies" : "Show one of your strategies",
      moreLabel: "Your strategies on the chart", pressed: stratChosen.length > 0, haspopup: "dialog" as const, testId: "strategy-button",
      icon: <Workflow size={16} aria-hidden />, onClick: () => setPickerOpen((v) => !v) }] : []),
    ...(screenId != null ? [{ id: "screen-overlay", label: "Screen overlay", title: screenShown ? "Hide the screen overlay" : "Show the screen overlay",
      moreLabel: screenShown ? "Hide the screen overlay" : "Show the screen overlay", pressed: screenShown, testId: "screen-overlay-button",
      icon: <Filter size={16} aria-hidden />, onClick: () => setScreenShown((v) => !v) }] : []),
    ...(tplAsk ? [{ id: "template-overlay", label: "Template overlay", title: tplShown ? "Hide the template overlay" : "Show the template overlay",
      moreLabel: tplShown ? "Hide the template overlay" : "Show the template overlay", pressed: tplShown, testId: "template-overlay-button",
      icon: <Layers size={16} aria-hidden />, onClick: () => setTplShown((v) => !v) }] : []),
    // Analyze a chart (flag chart_analyze, off by default): a short way from the chart to the reading page.
    ...(!shellAsk && features.on("chart_analyze") && !fs.on ? [{ id: "analyze", label: "Analyze a chart", icon: <ScanSearch size={16} aria-hidden />, to: pathFor("chart-analyze") }] : []),
    ...(!shellAsk && readOn && readTf ? [{ id: "read", label: "Read this chart", title: reading ? "Hide the reading" : "Read this chart", moreLabel: reading ? "Hide the reading" : "Read this chart",
      icon: <ScanText size={16} aria-hidden />, pressed: reading, testId: "read-chart-button", onClick: () => setReading((v) => !v) }] : []),
    shot.action,
  ];
  const inPlace = useInPlace();
  const openTo = chartTabPath(symbol, exchange, chosen);
  const openLabel = inPlace.handles(openTo) ? "Open a larger chart" : "Open in Chart tab";
  const endActions: ToolbarAction[] = [
    { id: "fullscreen", label: fs.on ? "Leave full screen" : "Full screen", title: fs.on ? "Leave full screen (Esc)" : "Full screen (F)", pressed: fs.on,
      icon: fs.on ? <Minimize2 size={16} aria-hidden /> : <Maximize2 size={16} aria-hidden />, onClick: fs.toggle },
    // The sheet is laid over the document, which full screen does not show: no sheet button in full screen.
    ...(watchOn && (wide || !fs.on) ? [{ id: "watchlist", label: "Watchlist", title: wide ? (view.watchlist_open ? "Hide the watchlist" : "Show the watchlist") : "Open the watchlist",
      pressed: wide ? view.watchlist_open : undefined, haspopup: wide ? undefined : "dialog" as const, icon: <ListTree size={16} aria-hidden />, onClick: toggleWatchlist }] : []),
    // CT-1 L1: on a phone Multi-chart is a toolbar item (under More), not a second tab row; from 768 px the tab stays.
    ...(multi && phone && !fs.on ? [{ id: "multi", label: "Multi-chart", icon: <LayoutGrid size={16} aria-hidden />, onClick: () => setTab("multi") }] : []),
    // In the Terminal: the same chart larger (in place), as the Terminal's chart always offered.
    ...(embed ? [{ id: "open", label: openLabel, icon: <ExternalLink size={16} aria-hidden />, to: openTo }] : []),
  ];
  const emptyText = data.loading || waiting ? "Loading prices…" : data.error ? "" : data.empty ?? `No prices for ${symbol} on this timeframe yet.`;
  // UI2-4d: a cell's "Open in Chart tab" - its symbol on the Chart tab, with its timeframe.
  const openChart = (sym: string, exch: string, tf: TimeframeId) => {
    setPicked(true);
    setView({ timeframe: tf });
    navigate(`${chartsPath(sym)}${exch && exch !== "NSE" ? `?exchange=${encodeURIComponent(exch)}` : ""}`);
  };
  // An old workspace link (`/?workspace=1&chart=..`, redirected under v2): its symbol starts the tab, then leaves the address.
  const clearStart = useCallback(() => setParams((prev) => {
    const next = new URLSearchParams(prev);
    for (const k of START_PARAMS) next.delete(k);
    return next;
  }, { replace: true }), [setParams]);
  // Without the Multi-chart tab those parameters mean nothing here: they leave the address.
  const stray = !embed && tab === "chart" && params.has("symbol");
  useEffect(() => { if (stray) clearStart(); }, [stray, clearStart]);
  // The Multi-chart tab's shared reads, for the page's life; the tab itself stays mounted (hidden) after its first visit.
  const pool = useMemo(() => new CandlePool(api.marketDataCandles), [userId]);  // eslint-disable-line react-hooks/exhaustive-deps
  // TM Part 1 (flag data_hub): the charts' last price also moves with the live ticks of the user's own connection.
  const ltpHub = useMemo(() => new LtpHub((s, e) => api.marketDataLtp(s, e), undefined, undefined, hubOn ? liveTicks() : undefined,
    pushOn ? (s, e) => liveTicks().tickFresh(s, e) : undefined),
    [userId, hubOn, pushOn]);  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => ltpHub.dispose(), [ltpHub]);
  const [multiSeen, setMultiSeen] = useState(tab === "multi");
  if (tab === "multi" && !multiSeen) setMultiSeen(true);

  return (
    <div ref={root} data-page={embed ? undefined : "charts-v2"} data-charts-embed={embed ? "terminal" : undefined} data-fullscreen={fs.on ? "on" : "off"}
      // isolate: the chart library's own layers (z 50) stay inside the Terminal's panel, under the page's menus.
      className={cx("flex flex-col gap-space-3", embed && "isolate h-full min-h-0", fs.on && "h-full bg-surface p-space-2 md:p-space-3", fs.fallback && "fixed inset-0 z-[60] overflow-y-auto")}>
      {!fs.on && !embed && <PageIntro id="charts" lines={["Press F for full screen."]} />}

      {!fs.on && !embed && <HubTabsView info={hubInfo} current={hubView ?? "chart"} carry={{ expiry: readCarry(params).expiry, timeframe }} />}

      {hubView && (
        <Suspense fallback={<Skeleton className="h-40" panel label="Loading" />}>
          {hubView === "futures"
            ? <FuturesChainV2 symbol={hubInfo?.underlying ?? symbol} timeframe={timeframe} />
            : <OverviewV2 symbol={symbol} exchange={exchange} info={hubInfo} />}
        </Suspense>
      )}

      {/* CT-1 L1: a phone has ONE tab row (the hub tabs); its Multi-chart is under the toolbar's More. */}
      {multi && !fs.on && !hubView && !phone && (
        <SubTabs label="Charts" value={tab} onChange={setTab} className="sm:w-fit"
          items={[{ key: "chart", label: "Chart" }, { key: "multi", label: "Multi-chart" }] as const} />
      )}

      {/* MO4 slice 4: what this chart shows, in structure words, and what is his on it (ui_v2 + growth_v2); folded at
          first so the chart comes first. */}
      {features.on("growth_v2") && !fs.on && !hubView && tab === "chart" && !embed && (
        <PageDishV2 page="charts" symbol={symbol} exchange={exchange} folded />
      )}

      {tab === "chart" && !hubView && (
        <div className={cx("flex min-h-0 gap-space-3", (fs.on || embed) && "flex-1")}>
          <section aria-label={`Chart of ${symbol}`} data-embedded-chart={embed ? symbol : undefined} className={cx("flex min-h-0 min-w-0 flex-1 flex-col rounded-panel border border-subtle bg-surface-1", embed && "relative")}>
            <ChartToolbar mode="full" label={embed ? `Chart controls for ${symbol}` : "Chart controls"} tour={embed ? undefined : "charts-toolbar"} phone={phone}
              symbol={embed && !embed.onSymbol ? undefined : { value: symbol, exchange, onPick: pick, storageKey: recentKeyFor(userId) }}
              status={shownChip && (
                <span data-market={shownChip.open ? "open" : "closed"} className="inline-flex items-center gap-space-1 whitespace-nowrap rounded-pill border border-subtle px-space-2 py-space-1 text-t12 text-fg-muted">
                  <span aria-hidden className={cx("h-2 w-2 rounded-pill", shownChip.open ? "bg-up" : "bg-fg-muted")} />
                  {shownChip.text}
                </span>
              )}
              timeframe={{ offered, value: timeframe, onChange: (tf) => { setPicked(true); setView({ timeframe: tf }); }, typeToOpen: true, tour: "charts-timeframes",
                favourites: prefs.prefs.timeframe_favourites, onFavourites: (next) => prefs.update({ timeframe_favourites: next }) }}
              chartType={{ id: "charts-type", value: view.type, onChange: (t) => setView({ type: t }) }}
              indicators={{ state: indicatorState, on: features.on, onToggle: onIndicator }}
              drawing={{ tools, symbol, hidden: view.drawings_hidden, onHidden: (h) => setView({ drawings_hidden: h }) }}
              settings={{ prefs: prefs.prefs, onChange: prefs.update, error: prefs.error }}
              actions={actions} endActions={endActions} />
            {shot.dialog}
            {strategyOn && pickerOpen && (
              <div className="relative">
                <StrategyPickerV2 list={strategies} value={stratChosen.map((c) => c.id)} onPick={pickStrategy} onClose={() => setPickerOpen(false)}
                  onNew={() => setBuilder({ open: true, editId: null })} onEdit={(id) => setBuilder({ open: true, editId: id })} />
              </div>
            )}
            {/* CTB-1 (owner 14 Nov): Buy / Sell / Exit on a contract's chart; Buy / Sell on an NSE share's (15 Nov); nothing on an index */}
            {!embed && <ChartTradeBar symbol={symbol} exchange={exchange} ltp={live.ltp?.ltp ?? null} className="border-b border-subtle px-space-3 py-space-1" />}
            {visionOn && !fs.on && <VisionPlanStrip state={vision} />}
            <div data-tour={embed ? undefined : "charts-chart"} className={cx("relative flex min-h-0", (fs.on || embed) && "flex-1")}>
              {/* SFC P3: a marker's "why" floats here, over the price pane's top (clear of the price axis) */}
              <div ref={setWhySlot} data-strategy-why-slot className="pointer-events-none absolute left-space-3 top-space-12 z-20 max-w-[min(30rem,calc(100%-6.5rem))] md:left-space-12" />
              {/* embedded (a Terminal panel): the foldable rail every chart window has (owner 14 Nov), the same tools;
                  in full screen the open rail, as on the Charts page (CHART-FS, owner 16 Dec) */}
              {embed && !fs.on
                ? <CollapsibleDrawingRail tools={tools} symbol={symbol} hidden={view.drawings_hidden} onHidden={(h) => setView({ drawings_hidden: h })} />
                : <DrawingRail tools={tools} symbol={symbol} hidden={view.drawings_hidden} onHidden={(h) => setView({ drawings_hidden: h })} />}
              <ChartV2 candles={data.candles} timeframe={timeframe} symbol={symbol} exchange={exchange} chartType={view.type}
                prefs={prefs.prefs} overlays={view.overlays} live={live.ltp} marketOpen={chip ? chip.open : null} livePush={pushOn} brokerLive onLoadOlder={data.loadOlder} drawingTools={!view.drawings_hidden} drawingMessage={false}
                levels={embed?.levels?.length ? [...embed.levels, ...screen.levels, ...tpl.levels] : tpl.levels.length ? [...screen.levels, ...tpl.levels] : screen.levels}
                markers={chartMarkers}
                volumeLabel={volumeLabelFor(data.volumeSource)} emptyText={emptyText} onEngine={setEngine} onTools={setTools} onBandTip={setTipBand} captureTouch={fs.on} rememberViewFor={userId}
                className={cx("min-w-0 flex-1", fs.on ? "min-h-[240px]" : embed ? "min-h-[16rem]" : "h-[60vh] min-h-[320px] md:h-[calc(100vh-17rem)] md:min-h-[420px]")} />
            </div>
            {strategyOn && stratChosen.map((c) => (
              <StrategyLayerV2 key={`${c.id}:${stratRev}`} engine={engine} strategyId={c.id} slot={c.slot} symbol={symbol} exchange={exchange} timeframe={timeframe}
                candles={data.candles} onMarkers={onStratMarkers} legend={!fs.on} whySlot={whySlot}
                onShowTf={(tf) => { setPicked(true); setView({ timeframe: tf }); }} onClear={() => pickStrategy(c.id)} />
            ))}
            {strategyOn && (
              <StrategyBuilderV2 open={builder.open} editId={builder.editId} onOpenChange={(open) => setBuilder((b) => ({ ...b, open }))}
                onSaved={(saved) => {
                  setStratRev((r) => r + 1);
                  setBuilder({ open: true, editId: saved.record_id });
                  if (!stratChosen.some((c) => c.id === saved.id)) pickStrategy(saved.id);   // shown on the chart at once
                }}
                onDeleted={(id) => { setStratRev((r) => r + 1); if (stratChosen.some((c) => c.id === id)) pickStrategy(id); }} />
            )}
            {screenId != null && screenShown && !fs.on && (
              <ScreenLegend state={screen} onShowTf={(tf) => { setPicked(true); setView({ timeframe: tf }); }} />
            )}
            {tplAsk && tplShown && !fs.on && (
              <TemplateLegend state={tpl} onShowTf={(tf) => { setPicked(true); setView({ timeframe: tf }); }} />
            )}
            {vsaOn && !fs.on && <VsaBar state={vsaLayer} options={vsaOptions} onChange={setVsaOptions} />}
            {wyckoffOn && !fs.on && <WyckoffBar state={wyckoffLayer} />}
            {sdOn && !fs.on && (
              <SdZonesBar chartTf={timeframe} shown={sd.shown} options={prefs.prefs.sd_overlay} onChange={(o) => prefs.update({ sd_overlay: o })} note={sd.note} />
            )}
            {amwOn && !fs.on && <AmwBar state={amw} show={amwShow} onShow={setAmwShow} layers={prefs.prefs.amw_layers}
              onLayers={(next) => prefs.update({ amw_layers: next })} />}
            {fibEwOn && !fs.on && <FibEwBar state={fibEw} show={fibEwShow} onShow={setFibEwShow} />}
            {paOn && !fs.on && <PaBar state={paLayer} options={paOptions} onChange={setPaOptions} />}
            {readOn && readTf && reading && !fs.on && <ReadChartPanel state={read} onHide={shellAsk ? () => setReading(false) : undefined} />}
            {visionSaid && reading && !fs.on && <p className="mt-space-2 break-words text-t12 text-fg-muted" role="status" data-testid="read-chart-vision-said">{visionSaid}</p>}
            {(data.error || data.note || tradesNote || emNote || profileNote || data.loadingOlder || drawingText) && (
              // In the Terminal the panel's height is fixed: the notes lie over the chart's foot, so the chart never shrinks
              // under a drawing being placed (its points would move).
              <div role="status" className={cx("flex flex-wrap items-center gap-x-space-3 gap-y-space-1 border-t border-subtle px-space-3 py-space-2 text-t13 text-fg-muted",
                embed && "absolute inset-x-0 bottom-0 z-20 rounded-b-panel bg-surface-1/95")}>
                {data.error && <span className="text-fg">{data.error}</span>}
                {data.error && <button type="button" onClick={data.retry} className={cx("min-h-11 font-semibold text-brand hover:underline md:min-h-9", focus)}>Try again</button>}
                {!data.error && data.note && <span data-newest-note className="text-fg">{data.note}</span>}
                {data.loadingOlder && <span>Loading older history…</span>}
                {tradesNote && <span>{tradesNote}</span>}
                {emNote && <span data-em-note>{emNote}</span>}
                {profileNote && <span data-profile-note>{profileNote}</span>}
                {drawingText && <span>{drawingText}</span>}
              </div>
            )}
          </section>
          {column && (
            // As tall as the chart's card (the inner box takes no height of its own); its rows scroll inside.
            <aside aria-label="Watchlist column" className="relative w-[300px] shrink-0 rounded-panel border border-subtle bg-surface-1">
              <div className="absolute inset-0 flex flex-col">{watchlist(false, () => setView({ watchlist_open: false }))}</div>
            </aside>
          )}
        </div>
      )}
      {multi && multiSeen && (
        <MultiChartV2 key={String(userId)} shown={tab === "multi"} pool={pool} ltpHub={ltpHub} livePush={pushOn}
          symbol={symbol} exchange={exchange} userId={userId} offered={offered} timeframesKnown={timeframes !== null}
          prefs={prefs.prefs} drawingsHidden={view.drawings_hidden} marketOpen={(ex) => marketChip(status, ex, now)?.open ?? null}
          start={startChartFrom(params)} onStarted={clearStart} onOpenChart={openChart}
          leading={phone ? (
            <button type="button" onClick={() => setTab("chart")} aria-label="Back to one chart" title="Back to one chart"
              className={cx(toolbarIconBtn, "gap-space-1 border border-border px-space-2 text-t13 font-semibold text-fg")}>
              <Square size={14} aria-hidden /> One chart
            </button>
          ) : undefined} />
      )}
      {watchOn && !wide && (
        <Sheet side="bottom" open={sheet} onOpenChange={setSheet} title="Watchlist">
          {watchlist(true)}
        </Sheet>
      )}
    </div>
  );
}
