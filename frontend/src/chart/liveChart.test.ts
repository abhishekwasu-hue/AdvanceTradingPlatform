/**
 * Owner order LIVE-CHART (docs/owner-orders/ATP_ORDER_LIVE_CHART.md, build items 1-3), on made-up bars only:
 * - a tick moves the forming candle (close, high, low) and the chart sends only that bar to the library (update, no setData);
 * - a new candle opens exactly on NSE's 09:15 IST grid; pre-open and after-close ticks open nothing;
 * - the broker-like chip: Live from a fresh streamed tick, "Delayed <age>" once it is stale, "Delayed" while polling;
 * - a first candle read with no answer says why (with the late answer still taken), and the server's reason is shown;
 * - a visible docked panel is reported on screen even when the observer never answers or says "not intersecting".
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import type { CandlesResponse } from "../types";
import { boxOnScreen, watchOnScreen, type OnScreenEnv } from "../utils/useOnScreen";
import type { ChartBar } from "./timeframes";

vi.mock("lightweight-charts", () => import("./lightweightFake.fixture"));
const fake = await import("./lightweightFake.fixture");
const { ChartCore } = await import("./chartCore");
const { readChartPalette } = await import("./chartTheme");
const { foldLive, foldTick, sessionBarStart } = await import("./timeframes");
const { LIVE_POLL_MS, brokerChipState, brokerChipText } = await import("./liveChip");
const { CANDLE_WAIT_MS, CANDLE_WAIT_TEXT, CandleFeed, candleErrorText } = await import("./useChartCandles");

const ist = (hhmmss: string, day = "2026-10-19") => `${day}T${hhmmss}+05:30`;
const iso = (hhmmss: string, day = "2026-10-19") => new Date(ist(hhmmss, day)).toISOString();
/** 5m bars of a made-up session up to (and including) the bar that starts at `last`. */
function fiveMin(last: string, n = 6): ChartBar[] {
  const end = Date.parse(ist(last));
  return Array.from({ length: n }, (_, i) => {
    const t = end - (n - 1 - i) * 300_000;
    return { timestamp: new Date(t).toISOString(), open: 100 + i, high: 103 + i, low: 98 + i, close: 101 + i, volume: 1_000 + i };
  });
}

describe("LIVE-CHART: the forming candle from ticks", () => {
  it("a tick inside the newest bar moves its close, high and low; earlier bars stay the same objects", () => {
    const bars = fiveMin("10:55");
    const up = foldTick(bars, 120, iso("10:57:30"), "5min");
    expect(up).toHaveLength(bars.length);
    expect(up.slice(-1)[0]).toMatchObject({ timestamp: bars.slice(-1)[0]!.timestamp, open: 105, close: 120, high: 120, low: 103, volume: 1_005 });
    up.slice(0, -1).forEach((b, i) => expect(b).toBe(bars[i]));
    const down = foldTick(up, 90, iso("10:58:00"), "5min");
    expect(down.slice(-1)[0]).toMatchObject({ close: 90, high: 120, low: 90 });
  });

  it("the chart sends a tick as one update of the newest bar: no setData, no refit, the view stays", () => {
    const c = new ChartCore({} as HTMLElement, { palette: readChartPalette(null), grid: false, panes: { volume: true, rsi: true }, type: "candles",
      overlays: ["ema_fast"], zone: "Asia/Kolkata" });
    const chart = fake.made[fake.made.length - 1] as InstanceType<typeof fake.FakeChart>;
    const candles = chart.paneList[0].series[0];
    const bars = fiveMin("10:55", 40);
    c.setData(bars, "NIFTY 50|NSE|5min");
    const sets = candles.sets, fits = chart.calls.filter((x) => x === "fitContent").length;
    const ticked = foldTick(bars, 999, iso("10:58:00"), "5min");
    c.setData(ticked, "NIFTY 50|NSE|5min");
    expect(candles.sets).toBe(sets);                                    // no reload
    expect(candles.updates).toBe(1);
    expect(candles.rows).toHaveLength(40);
    expect(candles.rows.slice(-1)[0]).toMatchObject({ close: 999, high: 999 });
    expect(chart.calls.filter((x) => x === "fitContent")).toHaveLength(fits);
    // the next boundary opens a new bar: one more point, still no setData
    c.setData(foldTick(ticked, 1001, iso("11:00:01"), "5min"), "NIFTY 50|NSE|5min");
    expect(candles.sets).toBe(sets);
    expect(candles.rows).toHaveLength(41);
    expect(candles.rows.slice(-1)[0]).toMatchObject({ time: Date.parse(ist("11:00:00")) / 1000, open: 1001, close: 1001 });
    // another symbol or a refresh that rewrote earlier bars takes the full path
    c.setData(fiveMin("10:55", 40), "NIFTY BANK|NSE|5min");
    expect(candles.sets).toBe(sets + 1);
  });

  it("ChartV2 folds on NSE's grid; other venues keep the old fold", () => {
    const bars = fiveMin("15:25");
    expect(foldLive(bars, 200, iso("15:31:00"), "5min", "NSE")).toBe(bars);          // after the close: nothing opens
    expect(foldLive(bars, 200, iso("15:31:00"), "5min")).toHaveLength(bars.length + 1); // no exchange: as before
  });
});

describe("LIVE-CHART: a new candle opens exactly on the 09:15 IST grid", () => {
  it("the grid of every intraday timeframe starts at 09:15 IST", () => {
    const at = (t: string, tf: Parameters<typeof sessionBarStart>[1]) => new Date(sessionBarStart(Date.parse(ist(t)), tf)!).toISOString();
    expect(at("09:15:00", "15min")).toBe(iso("09:15:00"));
    expect(at("09:29:59", "15min")).toBe(iso("09:15:00"));
    expect(at("09:30:00", "15min")).toBe(iso("09:30:00"));
    expect(at("10:14:59", "60min")).toBe(iso("09:15:00"));
    expect(at("10:15:00", "60min")).toBe(iso("10:15:00"));
    expect(at("15:29:59", "60min")).toBe(iso("15:15:00"));                           // the short last hour, as the server
    expect(at("11:14:00", "120min")).toBe(iso("09:15:00"));
    expect(at("11:15:00", "120min")).toBe(iso("11:15:00"));
    expect(at("09:22:00", "3min")).toBe(iso("09:21:00"));
    expect(sessionBarStart(Date.parse(ist("09:14:59")), "5min")).toBeNull();          // pre-open
    expect(sessionBarStart(Date.parse(ist("15:30:00")), "5min")).toBeNull();          // the close
    expect(sessionBarStart(Date.parse(ist("10:00:00")), "day")).toBeNull();
  });

  it("roll-over: the first tick past the boundary opens the bar at the boundary, never at the tick's own time", () => {
    const bars = fiveMin("10:55");
    const next = foldTick(bars, 111, iso("11:00:07"), "5min");
    expect(next).toHaveLength(bars.length + 1);
    expect(next.slice(-1)[0]).toEqual({ timestamp: iso("11:00:00"), open: 111, high: 111, low: 111, close: 111, volume: 0 });
    // a quiet gap: the tick lands in its own bar on the grid (11:10), not 11:05
    expect(foldTick(bars, 112, iso("11:12:30"), "5min").slice(-1)[0]!.timestamp).toBe(iso("11:10:00"));
    // the next session: yesterday's last bar, today's first tick -> the 09:15 bar
    const yesterday = fiveMin("15:25");
    expect(foldTick(yesterday, 113, iso("09:15:02", "2026-10-20"), "5min").slice(-1)[0]!.timestamp).toBe(iso("09:15:00", "2026-10-20"));
    // pre-open and old ticks change nothing
    expect(foldTick(yesterday, 113, iso("09:08:00", "2026-10-20"), "5min")).toBe(yesterday);
    expect(foldTick(bars, 113, iso("10:40:00"), "5min")).toBe(bars);
  });
});

describe("LIVE-CHART: the forming intraday candle on the Terminal / Charts chart (owner defect 17 Dec)", () => {
  /** 15m bars of a made-up session up to (and including) the bar that starts at `last` (closed bars, as the server sends). */
  const fifteen = (last: string, n = 8): ChartBar[] => {
    const end = Date.parse(ist(last));
    return Array.from({ length: n }, (_, i) => {
      const t = end - (n - 1 - i) * 900_000;
      return { timestamp: new Date(t).toISOString(), open: 200 + i, high: 205 + i, low: 195 + i, close: 201 + i, volume: 500 + i };
    });
  };

  it("bars up to 11:15 and a price stamped 11:44 IST: the forming 11:30 bar is drawn from the tick", () => {
    const bars = fifteen("11:15");
    const out = foldLive(bars, 25_569.7, iso("11:44:00"), "15min", "NSE", iso("11:44:01"));
    expect(out).toHaveLength(bars.length + 1);
    expect(out.slice(-1)[0]).toEqual({ timestamp: iso("11:30:00"), open: 25_569.7, high: 25_569.7, low: 25_569.7, close: 25_569.7, volume: 0 });
  });

  it("a price whose own stamp lags in the 11:15 bar but was read at 11:44 opens the 11:30 bar (not the 11:15 bar's close)", () => {
    const bars = fifteen("11:15");
    const out = foldLive(bars, 25_569.7, iso("11:27:00"), "15min", "NSE", iso("11:44:00"));
    expect(out).toHaveLength(bars.length + 1);
    expect(out.slice(-1)[0]).toMatchObject({ timestamp: iso("11:30:00"), open: 25_569.7, close: 25_569.7 });
    expect(out[bars.length - 1]).toBe(bars[bars.length - 1]);                       // the closed 11:15 bar is untouched
    // the next read moves the same forming bar
    const moved = foldLive(out, 25_580, iso("11:27:00"), "15min", "NSE", iso("11:44:05"));
    expect(moved).toHaveLength(out.length);
    expect(moved.slice(-1)[0]).toMatchObject({ timestamp: iso("11:30:00"), open: 25_569.7, high: 25_580, close: 25_580 });
  });

  it("a later server refresh with closed bars only keeps the forming bar (the fold runs again on the new bars)", () => {
    const live = { ltp: 25_569.7, at: iso("11:27:00"), readAt: iso("11:44:00") };
    const first = foldLive(fifteen("11:15"), live.ltp, live.at, "15min", "NSE", live.readAt);
    const refreshed = fifteen("11:15").map((b) => ({ ...b }));                        // new objects, still up to 11:15
    const again = foldLive(refreshed, live.ltp, live.at, "15min", "NSE", live.readAt);
    expect(again).toHaveLength(first.length);
    expect(again.slice(-1)[0]).toEqual(first.slice(-1)[0]);
  });

  it("the read moves the bucket only inside today's session: yesterday's price and after-close reads open nothing new", () => {
    const yesterday = fifteen("15:15");
    // yesterday's close read this morning: no bar of today from it
    expect(foldLive(yesterday, 300, ist("15:29:00"), "15min", "NSE", iso("09:20:00", "2026-10-20"))).toHaveLength(yesterday.length);
    // a read after the close: the last bar still takes the closing price by its own stamp
    const closing = foldLive(yesterday, 300, iso("15:29:58"), "15min", "NSE", iso("15:31:00"));
    expect(closing).toHaveLength(yesterday.length);
    expect(closing.slice(-1)[0]).toMatchObject({ timestamp: iso("15:15:00"), close: 300 });
    // no read time given: the stamp alone, as before
    expect(foldTick(fifteen("11:15"), 25_569.7, iso("11:27:00"), "15min").slice(-1)[0]).toMatchObject({ timestamp: iso("11:15:00"), close: 25_569.7 });
  });
});

describe("LIVE-CHART: the Live / Delayed chip", () => {
  const quote = { stale: false, age_seconds: 1 };
  const base = { quote, receivedAt: 1_000_000, marketOpen: true, nowMs: 1_000_000, tickAt: null, streamLive: false, staleAfterMs: null };

  it("a fresh streamed tick reads Live; a stale stream reads Delayed with the tick's age", () => {
    const live = brokerChipState({ ...base, tickAt: 1_000_000, streamLive: true, staleAfterMs: 10_000, nowMs: 1_003_000 })!;
    expect(brokerChipText(live)).toEqual({ text: "Live", title: "Live price, updated 3 s ago" });
    const stale = brokerChipState({ ...base, tickAt: 1_000_000, streamLive: true, staleAfterMs: 10_000, nowMs: 1_012_000 })!;
    expect(stale).toMatchObject({ kind: "delayed", polled: false });
    expect(brokerChipText(stale).text).toBe("Delayed 12 s");
  });

  it("polling (no stream, or the stream down) always reads Delayed with the price's age", () => {
    const polled = brokerChipState({ ...base, nowMs: 1_002_000 })!;
    expect(polled).toMatchObject({ kind: "delayed", polled: true });
    expect(brokerChipText(polled)).toEqual({ text: "Delayed 3 s", title: `No live stream for this chart: the price is read every ${LIVE_POLL_MS / 1000} s and is 3 s old.` });
    const down = brokerChipState({ ...base, tickAt: 900_000, streamLive: false, staleAfterMs: 10_000 })!;
    expect(down.polled).toBe(true);
    expect(brokerChipText(brokerChipState({ ...base, quote: { stale: false } })!).text).toBe("Delayed");
  });

  it("nothing while the market is closed or before the first price", () => {
    expect(brokerChipState({ ...base, marketOpen: false })).toBeNull();
    expect(brokerChipState({ ...base, quote: null })).toBeNull();
  });
});

describe("LIVE-CHART: a candle read never waits silently", () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.useRealTimers(); });
  const answer = (n: number): CandlesResponse => ({
    source: { broker: "upstox", account_label: "primary" }, exchange: "NSE", timeframe: "15min", base_interval: "1min", lookback_days: 20,
    fetched_at: "", warnings: [], note: "",
    symbols: { "NIFTY 50": { bars: fiveMin("10:45", n), count: n, first: null, last: null, error: null } },
  });
  const events = () => {
    const log: string[] = [];
    return { log, on: { loading: (v: boolean) => log.push(`loading:${v}`), replace: (b: ChartBar[]) => log.push(`replace:${b.length}`),
      merge: (b: ChartBar[]) => log.push(`merge:${b.length}`), error: (t: string | null) => log.push(t ? `error:${t}` : "ok") } };
  };

  it(`no answer after ${CANDLE_WAIT_MS / 1000} s: the reason in plain words, a new read may go; the late answer still shows`, async () => {
    let answerFirst!: (r: CandlesResponse) => void;
    const replies = [new Promise<CandlesResponse>((r) => { answerFirst = r; }), new Promise<CandlesResponse>(() => undefined)];
    const { log, on } = events();
    const feed = new CandleFeed(() => replies.shift()!, "NIFTY 50", "15min", on);
    const first = feed.tick();
    await vi.advanceTimersByTimeAsync(CANDLE_WAIT_MS - 1);
    expect(log).toEqual(["loading:true"]);                                   // still "Loading prices…"
    await vi.advanceTimersByTimeAsync(1);
    expect(log).toEqual(["loading:true", "loading:false", `error:${CANDLE_WAIT_TEXT}`]);
    void feed.tick();                                                         // the next tick may ask again
    expect(log.slice(-1)[0]).toBe("loading:true");
    answerFirst(answer(5));
    await first;
    expect(log.slice(-3)).toEqual(["replace:5", "ok", "loading:false"]);
  });

  it("the server's own reason is shown: no broker session (409), a symbol it refused", () => {
    const session = new ApiError(409, "Broker 'upstox' has no valid session token today. Log in to it on the Broker page.",
      "Broker 'upstox' has no valid session token today. Log in to it on the Broker page.", "");
    expect(candleErrorText(session, "NIFTY 50")).toBe("Broker 'upstox' has no valid session token today. Log in to it on the Broker page.");
    expect(candleErrorText(new TypeError("Failed to fetch"), "NIFTY 50")).toBe("Prices could not be loaded from your broker. Check your connection, then try again.");
  });
});

describe("LIVE-CHART: a visible docked panel is on screen", () => {
  const box = (top: number, height: number, width = 600) => ({ top, left: 0, bottom: top + height, right: width, width, height });
  function env(answer: ((cb: Parameters<OnScreenEnv["io"]>[0]) => void) | null) {
    let resize: (() => void) | null = null;
    const e: OnScreenEnv = {
      view: () => ({ width: 1440, height: 900 }),
      io: (cb) => ({ observe: () => answer?.(cb), disconnect: () => undefined }),
      ro: (cb) => { resize = cb; return { observe: () => undefined, disconnect: () => undefined }; },
    };
    return { e, resize: () => resize?.() };
  }

  it("the box decides at once: a visible panel runs even when the observer never answers", () => {
    const seen: boolean[] = [];
    watchOnScreen({ getBoundingClientRect: () => box(500, 300) } as unknown as Element, (v) => seen.push(v), 64, env(null).e);
    expect(seen).toEqual([true]);
  });

  it("an observer saying 'not intersecting' for a box in the window does not pause it; off screen and zero size do", () => {
    const seen: boolean[] = [];
    const visible = box(500, 300);
    watchOnScreen({ getBoundingClientRect: () => visible } as unknown as Element, (v) => seen.push(v), 64,
      env((cb) => cb([{ isIntersecting: false, boundingClientRect: visible }])).e);
    expect(seen).toEqual([true, true]);
    expect(boxOnScreen(box(2_000, 300), 1440, 900, 64)).toBe(false);
    expect(boxOnScreen(box(500, 0), 1440, 900, 64)).toBe(false);              // a hidden tab: no size
  });

  it("a panel laid out after the observer started is seen on its first resize", () => {
    const seen: boolean[] = [];
    let current = box(500, 0);
    const { e, resize } = env((cb) => cb([{ isIntersecting: false, boundingClientRect: current }]));
    watchOnScreen({ getBoundingClientRect: () => current } as unknown as Element, (v) => seen.push(v), 64, e);
    expect(seen).toEqual([false, false]);
    current = box(500, 320);
    resize();
    expect(seen.slice(-1)[0]).toBe(true);
  });
});

describe("LIVE-CHART: stored bars whose newest part was not read say why", () => {
  it("the server's newest-bars line is shown; older-history lines are not", async () => {
    const { newestGapLine, NEWEST_GAP_LINES } = await import("./useChartCandles");
    expect(newestGapLine(["Older intraday history is not stored yet.", "Connect your broker for intraday bars."])).toBe("Connect your broker for intraday bars.");
    expect(newestGapLine(["Older intraday history is not stored yet."])).toBeNull();
    expect(newestGapLine(undefined)).toBeNull();
    expect(NEWEST_GAP_LINES).toContain("The newest bars could not be read from your broker.");
  });

  it("a read with bars and a newest-bars line hands the line over with the bars", async () => {
    const log: string[] = [];
    const reply = { source: { broker: "", account_label: "" }, exchange: "NSE", timeframe: "15min", base_interval: "1min", lookback_days: 20,
      fetched_at: "", warnings: [], note: "", symbols: { "NIFTY 50": { bars: fiveMin("10:45", 3), count: 3, first: null, last: null, error: null,
        gaps: ["Connect your broker for intraday bars."] } } } as CandlesResponse;
    const feed = new CandleFeed(async () => reply, "NIFTY 50", "15min", { loading: () => undefined, replace: (b) => log.push(`replace:${b.length}`),
      merge: () => undefined, error: () => undefined, note: (t) => log.push(`note:${t}`) }, 0);
    await feed.tick();
    expect(log).toEqual(["replace:3", "note:Connect your broker for intraday bars."]);
  });
});
