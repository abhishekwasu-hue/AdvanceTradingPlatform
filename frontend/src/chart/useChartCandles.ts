/**
 * UI2-4b2 (Charts page plan §3): the candles of the v2 chart - the timeframe's history (`timeframes.ts` page sizes,
 * week and month included), today's forming bar for day / week / month (UI2-4a2 `forming`), an index's volume from its
 * near-month future (`volume_from_future`, labelled), a refresh of the newest bars every minute, and older history when
 * the trader scrolls back.
 *
 * The chart asks for older history on every scroll step while it is near its oldest bar, so `OlderGuard` lets one
 * request out at a time, stops for good when the broker has nothing older, and waits a little after a failed request.
 * Errors are plain: what happened, then what to do.
 *
 * UI2-4d (the Multi-chart tab): `paused` holds a chart's reads while it is off screen or the browser tab is hidden
 * (`FeedGate`), and `fetchCandles` lets the tab's cells share one `CandlePool` (chart/multiChart.ts). Left out, the
 * chart reads exactly as before.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, api } from "../api/client";
import { serverReasonOr } from "../api/errors";
import type { CandleVolumeSource, CandlesResponse, OHLCVBar } from "../types";
import { mergeBars, istDate } from "../components/chartHistory";
import { liveTicks } from "../live/liveTicks";
import { candlesWithEod } from "./eodCandles";
import { useBarCloseReload } from "../live/livePush";
import { DAILY_OR_LONGER, historyDaysFor, olderPageDaysFor, timeframeSeconds, type ChartBar, type TimeframeId } from "./timeframes";

/** After a failed "older" request, the next one waits this long (the chart keeps asking while it sits at the edge). */
export const OLDER_RETRY_MS = 30_000;

/** One "older history" request at a time per chart; none after the broker had nothing older. Each `reset` (a new
 * symbol or timeframe, a retry, or switching back to an earlier symbol) starts a new generation, and an answer is taken
 * only by the generation that asked for it. Pure. */
export class OlderGuard {
  private gen = 0;
  private busy = false;
  private done = false;
  private waitUntil = 0;

  constructor(private readonly now: () => number = () => Date.now()) {}

  /** A new chart (or the same one loaded again): everything starts again; answers to earlier requests are dropped. */
  reset(): void { this.gen += 1; this.busy = false; this.done = false; this.waitUntil = 0; }

  get exhausted(): boolean { return this.done; }

  /** A ticket when a request may go out now (it is then in flight), else null. */
  begin(haveBars: boolean): number | null {
    if (!haveBars || this.busy || this.done || this.now() < this.waitUntil) return null;
    this.busy = true;
    return this.gen;
  }

  /** True while `ticket` belongs to the current chart (its answer may be shown). */
  current(ticket: number): boolean { return ticket === this.gen; }

  /** The answer for `ticket`: how many older bars came (0 = the broker has none older), or null when the request
   * failed or the broker could not answer this time (it is asked again after a pause). */
  end(ticket: number, added: number | null): void {
    if (ticket !== this.gen) return;                     // an answer for an earlier chart
    this.busy = false;
    if (added === null) this.waitUntil = this.now() + OLDER_RETRY_MS;
    else if (added === 0) this.done = true;
  }
}

/** Days of the newest bars a refresh reads (merged into what is shown). Week / month read past one whole period. */
export function refreshDaysFor(tf: TimeframeId): number {
  return tf === "month" ? 70 : tf === "week" ? 21 : tf === "day" ? 10 : 2;
}

/** CHART-FS (owner 16 Dec, "chart data missing so auto reload"): what a refresh reads when the newest bar shown is
 * older than the usual refresh window (a laptop asleep, a hidden tab, a paused chart). Reading only the usual newest
 * days would leave the days between empty for good; so the refresh reaches back to the newest bar shown (one day more),
 * and past the first load's whole window it reads that window again and replaces the chart. Calendar days, as the
 * route counts them. Pure. */
export function refreshWindow(tf: TimeframeId, newestMs: number | null, nowMs: number): { days: number; replace: boolean } {
  const usual = refreshDaysFor(tf);
  if (newestMs === null || !Number.isFinite(newestMs)) return { days: usual, replace: false };
  const behind = Math.ceil((nowMs - newestMs) / 86_400_000) + 1;
  if (behind <= usual) return { days: usual, replace: false };
  const whole = historyDaysFor(tf);
  return behind <= whole ? { days: behind, replace: false } : { days: whole, replace: true };
}

/** CHART-FS: the `before` date of an older page. The route answers whole days ending the day BEFORE `before`; the first
 * load's window starts at a clock time, so the oldest shown day can be part-loaded - an intraday page therefore ends
 * WITH the oldest shown day (its missing early bars come in; the bars already shown are filtered out). Pure. */
export function olderBefore(oldest: OHLCVBar, tf: TimeframeId): string {
  const day = istDate(oldest);
  if (DAILY_OR_LONGER.has(tf)) return day;
  const d = new Date(`${day}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + 1);
  return d.toISOString().slice(0, 10);
}

/** A refresh's bars to merge: for week / month the first one may be cut by the window's start, so it is left out. */
export function refreshBars<T extends OHLCVBar>(bars: T[], tf: TimeframeId): T[] {
  return tf === "week" || tf === "month" ? bars.slice(1) : bars;
}

/** A symbol the server answered with its own reason instead of bars (`reason` is its raw `error`, maybe unreadable). */
export class SymbolReadError extends Error {
  constructor(readonly reason: string | null) { super("no bars"); this.name = "SymbolReadError"; }
}

/** Plain words for a failed read: what happened, then what to do. */
export function candleErrorText(error: unknown, symbol: string): string {
  // REV-1 M2: a 409 carries the server's reason (with byob on, a plan limit is a 409 too) - shown when readable.
  if (error instanceof ApiError && error.status === 409) {
    return serverReasonOr(error.detail, "Your broker session has ended. Log in to your broker again, then reload this page.");
  }
  if (error instanceof ApiError && (error.status === 401 || error.status === 412)) {
    return "Your broker session has ended. Log in to your broker again, then reload this page.";
  }
  if (error instanceof ApiError && error.status === 429) return "Too many chart requests in a short time. Wait a minute, then try again.";
  if (error instanceof Error && error.message === "budget used") {
    return "Your broker's request limit is used up for the moment. The chart tries again within a minute.";
  }
  // REV-1 M2: the server's own reason for this symbol (a broker failure, an end-of-day-only plan, a lapsed session) -
  // never "check the symbol" for a valid symbol the broker failed on.
  if (error instanceof SymbolReadError) {
    return serverReasonOr(error.reason, `No prices for ${symbol} from your broker. Check the symbol, or pick another one.`);
  }
  if (error instanceof Error && error.message === "no bars") return `No prices for ${symbol} from your broker. Check the symbol, or pick another one.`;
  return "Prices could not be loaded from your broker. Check your connection, then try again.";
}

/** LIVE-CHART (1): the server's lines (`gaps`, backend app/market_store/models.py and reader.py, kind NEWEST) that say the
 * NEWEST bars were not read - no own broker session, the broker's limit, a failed read. Shown with the chart, so a chart
 * of stored bars never looks current while it is not. Older-history lines are left out (they never hide current prices). */
export const NEWEST_GAP_LINES: readonly string[] = [
  "Connect your broker for intraday bars.",
  "The newest bars wait for the broker's limit - run again shortly.",
  "The newest bars could not be read from your broker.",
  "Today's bar could not be read from your broker.",
  "The exchange's daily file for the newest session is not stored yet.",
];

/** The first newest-bars line of a read's `gaps`, or null. Pure. */
export function newestGapLine(gaps: readonly string[] | null | undefined): string | null {
  return gaps?.find((g) => NEWEST_GAP_LINES.includes(g.trim()))?.trim() ?? null;
}

/** C1: the empty state's words - the server's reason when it sent one, else a plain fallback. */
export function emptyCandlesText(reason: string | null | undefined, symbol: string): string {
  return reason?.trim() || `No candles yet for ${symbol}. Your broker sent no data for this period.`;
}

type CandleEntry = CandlesResponse["symbols"][string];

export interface FeedEvents {
  loading: (on: boolean) => void;
  /** The first answer: the whole history (replaces what is shown). */
  replace: (bars: ChartBar[], volume: CandleVolumeSource | null) => void;
  /** A refresh: the newest bars, merged into what is shown. */
  merge: (bars: ChartBar[], volume: CandleVolumeSource | null) => void;
  error: (text: string | null) => void;
  /** C1: the broker sent no candles at all on the first read - the server's plain reason (shown over the empty chart;
   * the chart is never replaced with nothing). null once bars arrive. */
  empty?: (text: string | null) => void;
  /** LIVE-CHART (1): the server's line that the newest bars were not read (newestGapLine), or null. */
  note?: (text: string | null) => void;
}

/** UI2-4d: when a chart's reads may go out. Running, each refresh tick reads; paused (off screen, a hidden tab), nothing
 * is sent and a tick that falls due - the first load included - waits until the chart runs again, once. Pure. */
export class FeedGate {
  private due = false;

  constructor(private readonly tick: () => void, private paused = false) {
    if (paused) this.due = true;
    else tick();
  }

  /** The refresh timer fired. */
  timer(): void {
    if (this.paused) this.due = true;
    else this.tick();
  }

  setPaused(paused: boolean): void {
    this.paused = paused;
    if (!paused && this.due) { this.due = false; this.tick(); }
  }
}

/** The candle read, with an optional last argument: this chart's signal, aborted when it stops (a shared pool then
 * drops a read nobody waits for; the plain API call ignores it). */
export type FetchCandles = (...args: [...Parameters<typeof api.marketDataCandles>, AbortSignal?]) => ReturnType<typeof api.marketDataCandles>;

/** Owner order LIVE-CHART (1): the first read of a chart waits this long; then the chart says why it has no prices (and
 * offers Try again) instead of "Loading prices…" for ever. A late answer is still taken. */
export const CANDLE_WAIT_MS = 10_000;
export const CANDLE_WAIT_TEXT = "Prices are delayed: your broker has not sent them in 10 seconds. Try again in a moment.";

/** One chart's reads: the timeframe's whole history until one read succeeds (a failed first read is retried whole on
 * the next tick, never as a short refresh), then the newest days. After `stop` no answer is used, so a late answer
 * never lands on another chart - even one with the same symbol and timeframe (a retry, or switching back).
 * LIVE-CHART (1): a first read with no answer after `waitMs` says so (CANDLE_WAIT_TEXT) and lets the next tick ask
 * again; its late answer still shows, unless a newer read already did. Pure. */
export class CandleFeed {
  private loaded = false;
  private stopped = false;
  private inFlight = false;

  constructor(private readonly fetchDays: (days: number) => Promise<CandlesResponse>, private readonly symbol: string,
              private readonly timeframe: TimeframeId, private readonly on: FeedEvents, private readonly waitMs = CANDLE_WAIT_MS,
              /** CHART-FS: the newest shown bar's time (ms) - a refresh far behind it reads back to it (`refreshWindow`). */
              private readonly newest: () => number | null = () => null, private readonly now: () => number = Date.now) {}

  async tick(): Promise<void> {
    if (this.stopped || this.inFlight) return;
    this.inFlight = true;
    const first = !this.loaded;
    let waited = false;
    if (first) this.on.loading(true);
    const timer = first && this.waitMs > 0 ? setTimeout(() => {
      if (this.stopped || this.loaded) return;
      waited = true;
      this.inFlight = false;                                       // the next tick (or Try again) may ask again
      this.on.loading(false);
      this.on.error(CANDLE_WAIT_TEXT);
    }, this.waitMs) : null;
    try {
      const win = first ? { days: historyDaysFor(this.timeframe), replace: true } : refreshWindow(this.timeframe, this.newest(), this.now());
      const r = await this.fetchDays(win.days);
      if (this.stopped || (first && this.loaded)) return;          // a newer read already showed the history
      const entry: CandleEntry | undefined = r.symbols[this.symbol];
      if (!entry || entry.error) throw entry?.error === "budget used" ? new Error("budget used") : new SymbolReadError(entry?.error ?? null);
      if (first && entry.bars.length === 0) {
        // C1: an empty answer is a state with its reason, never a silent empty chart; the next tick reads the whole
        // history again (a new contract's first bars then load).
        this.on.empty?.(emptyCandlesText(entry.empty_reason, this.symbol));
        this.on.error(null);
        return;
      }
      if (first || (win.replace && entry.bars.length > 0)) this.on.replace(entry.bars, entry.volume_source ?? null);
      else this.on.merge(refreshBars(entry.bars, this.timeframe), entry.volume_source ?? null);
      this.on.note?.(newestGapLine(entry.gaps));
      this.loaded = true;
      this.on.empty?.(null);
      this.on.error(null);
      if (waited) this.on.loading(false);
    } catch (e) {
      // a failed refresh keeps the chart; a late failure replaces "delayed" with the real reason
      if (!this.stopped && first && !this.loaded) this.on.error(candleErrorText(e, this.symbol));
    } finally {
      if (timer !== null) clearTimeout(timer);
      if (!waited) {
        this.inFlight = false;
        if (!this.stopped && first) this.on.loading(false);
      }
    }
  }

  stop(): void { this.stopped = true; }
}

export interface ChartCandles {
  candles: ChartBar[];
  loading: boolean;
  error: string | null;
  /** C1: why the chart is empty (the broker sent no candles), or null. */
  empty: string | null;
  /** LIVE-CHART (1): why the newest bars are missing (the server's line), or null. */
  note: string | null;
  loadingOlder: boolean;
  exhausted: boolean;
  volumeSource: CandleVolumeSource | null;
  loadOlder: () => void;
  retry: () => void;
}

export function useChartCandles({ enabled, symbol, exchange, timeframe, refreshMs = 60_000, paused = false, fetchCandles = candlesWithEod, livePush = false }: {
  enabled: boolean; symbol: string; exchange: string; timeframe: TimeframeId; refreshMs?: number;
  /** AUD-G2.2 (flag `live_push`): intraday candles are read again when a pushed tick falls in a new bar, and the
   * minute timer makes no request while the symbol has a fresh tick (it stays the fallback). Day / week / month keep
   * the timer (their forming bar's volume moves only on a read). False: exactly as before. */
  livePush?: boolean;
  /** UI2-4d: nothing is read while true (the chart is off screen or its tab hidden); a missed read follows on resume. */
  paused?: boolean;
  /** UI2-4d: the candle read (a Multi-chart cell passes its tab's shared pool). M86: the default falls back to NSE's
   * end-of-day files for a Daily / Weekly chart the route refuses for want of a broker (chart/eodCandles.ts). */
  fetchCandles?: FetchCandles;
}): ChartCandles {
  const [candles, setCandles] = useState<ChartBar[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [empty, setEmpty] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [exhausted, setExhausted] = useState(false);
  const [volumeSource, setVolumeSource] = useState<CandleVolumeSource | null>(null);
  const [nonce, setNonce] = useState(0);
  const sym = symbol.trim().toUpperCase();
  const candlesRef = useRef<ChartBar[]>([]);
  candlesRef.current = candles;
  const guard = useRef(new OlderGuard());
  const fetchRef = useRef(fetchCandles);
  fetchRef.current = fetchCandles;
  const pausedRef = useRef(paused);
  pausedRef.current = paused;
  const gate = useRef<FeedGate | null>(null);
  const stopRef = useRef<AbortController | null>(null);
  const pushed = livePush && !DAILY_OR_LONGER.has(timeframe);
  const pushedRef = useRef(pushed);
  pushedRef.current = pushed;

  useEffect(() => {
    guard.current.reset();
    setCandles([]); setError(null); setEmpty(null); setNote(null); setExhausted(false); setLoadingOlder(false); setVolumeSource(null);
    if (!enabled || !sym) return undefined;
    const v2 = { forming: DAILY_OR_LONGER.has(timeframe), volume_from_future: true };
    const stop = new AbortController();
    stopRef.current = stop;
    const feed = new CandleFeed((days) => fetchRef.current([sym], timeframe, days, exchange, undefined, undefined, v2, stop.signal), sym, timeframe, {
      loading: setLoading,
      replace: (bars, volume) => { setCandles(bars); setVolumeSource(volume); },
      merge: (bars, volume) => { setCandles((prev) => mergeBars(prev, bars)); setVolumeSource(volume); },
      error: setError,
      empty: setEmpty,
      note: setNote,
    }, CANDLE_WAIT_MS, () => {
      const last = candlesRef.current[candlesRef.current.length - 1];
      return last ? Date.parse(last.timestamp) : null;
    });
    const g = new FeedGate(() => void feed.tick(), pausedRef.current);
    gate.current = g;
    const id = window.setInterval(() => { if (!(pushedRef.current && liveTicks().tickFresh(sym, exchange))) g.timer(); }, refreshMs);
    return () => { feed.stop(); stop.abort(); window.clearInterval(id); setLoading(false); if (gate.current === g) gate.current = null; };
  }, [enabled, sym, exchange, timeframe, refreshMs, nonce]);
  useEffect(() => { gate.current?.setPaused(paused); }, [paused]);
  useBarCloseReload(pushed && enabled && !!sym, [{ symbol: sym, exchange }], timeframeSeconds(timeframe) * 1000, () => {
    const last = candlesRef.current[candlesRef.current.length - 1];
    return last ? Date.parse(last.timestamp) : null;
  }, () => gate.current?.timer());

  const loadOlder = useCallback(() => {
    const bars = candlesRef.current;
    const ticket = enabled ? guard.current.begin(bars.length > 0) : null;
    if (ticket === null) return;
    const oldest = Date.parse(bars[0].timestamp);
    setLoadingOlder(true);
    fetchRef.current([sym], timeframe, olderPageDaysFor(timeframe), exchange, undefined, olderBefore(bars[0], timeframe),
                     { forming: false, volume_from_future: true }, stopRef.current?.signal)
      .then((r) => {
        const entry = r.symbols[sym];
        // Only a good answer with nothing older ends the paging; a per-symbol error (budget, a broker hiccup) is retried.
        const older = entry && !entry.error ? entry.bars.filter((b) => Date.parse(b.timestamp) < oldest) : null;
        guard.current.end(ticket, older ? older.length : null);
        if (guard.current.current(ticket) && older?.length) setCandles((prev) => mergeBars(older, prev));
      })
      .catch(() => guard.current.end(ticket, null))
      .finally(() => { if (guard.current.current(ticket)) { setLoadingOlder(false); setExhausted(guard.current.exhausted); } });
  }, [enabled, sym, timeframe, exchange]);

  const retry = useCallback(() => setNonce((n) => n + 1), []);
  return { candles, loading, error, empty, note, loadingOlder, exhausted, volumeSource, loadOlder, retry };
}
