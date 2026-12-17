import { afterEach, describe, expect, it, vi } from "vitest";
import { LiveTicksStore, REGISTER_DEBOUNCE_MS } from "../live/liveTicks";
import { heldRows } from "../trading/model";
import type { PortfolioExposure, TradeRecord } from "../types";
import {
  FALLBACK_AFTER_MS, FAST_MS, PositionPriceFeed, SLOWEST_MS, positionTickItems, withLivePrices, type PositionQuotes,
} from "./positionPrices";

/**
 * OPT-LTP (owner: "at least the LTP of the open positions must update every second"): an open option position's LTP and
 * P&L follow its live tick at once (not the 30 s positions read); its key is registered with the hub; with no tick the
 * one positions read runs about once a second, slower on an error or the broker's limit, never slower than 30 s.
 */
const CE = "NIFTY 25600 CE 23 DEC 26";
const PE = "NIFTY 25400 PE 23 DEC 26";
const trade = (id: number, symbol: string, over: Partial<TradeRecord> = {}) =>
  ({ id, symbol, exchange: "NFO", direction: "SHORT", quantity: 75, entry_price: 120, mode: "PAPER", lot_size: 75, strategy_id: "x", entry_time: "",
    stop_loss: 0, target1: null, target2: null, exit_time: null, exit_price: null, exit_reason: null, pnl: null, charges: 0,
    instrument_kind: "OPTION", ...over }) as TradeRecord;
const exposure = (e: Partial<PortfolioExposure>): PortfolioExposure => ({ as_of: "", capital: 1, open_positions: 1, gross_notional: 0, net_notional: 0,
  long_notional: 0, short_notional: 0, gross_pct_of_capital: 0, unrealised_pnl: 0, realised_today: 0, risk_at_stops: 0, risk_pct_of_capital: 0,
  largest_symbol_pct: 0, by_symbol: [], by_strategy: {}, by_mode: {}, warnings: [], price_source: "ltp", priced_symbols: [], ...e });
const tick = (symbol: string, ltp: number) => ({ items: [{ symbol, exchange: "NFO", ltp, ts: "" }] });

afterEach(() => { vi.useRealTimers(); });

function setup(read: () => Promise<PositionQuotes> = async () => ({ items: [] }), fast = true) {
  let now = 1_000_000;
  const store = new LiveTicksStore(async () => ({}), async () => ({ status: null }), () => now);
  const positions = [trade(1, CE)];
  const polled = exposure({ prices: { [CE]: 110 }, priced_symbols: [CE] });       // the 30 s positions read
  const polledAt = now;
  let changes = 0;
  const feed = new PositionPriceFeed(positionTickItems(positions), { store, read, fast, onChange: () => { changes++; }, now: () => now, visible: () => true }).start();
  const rows = () => heldRows(positions, withLivePrices(polled, feed.snapshot(), polledAt));
  return { store, feed, rows, advance: (ms: number) => { now += ms; }, changes: () => changes };
}

describe("open positions' keys (OPT-LTP)", () => {
  it("each open position once, its own exchange (NSE when none), closed ones left out", () => {
    const items = positionTickItems([trade(1, CE), trade(2, CE), trade(3, PE), trade(4, "TCS", { exchange: null }), trade(5, "GONE", { exit_time: "x" })]);
    expect(items.map((i) => `${i.exchange}:${i.symbol}`)).toEqual([`NFO:${CE}`, `NFO:${PE}`, "NSE:TCS"]);
  });

  it("are registered with the hub for this tab (the live stream then carries them)", async () => {
    vi.useFakeTimers();
    const put = vi.fn(async () => ({}));
    const store = new LiveTicksStore(put, async () => ({ status: null }));
    store.register([{ symbol: "NIFTY", exchange: "NSE" }]);                        // the chart's spot
    store.register(positionTickItems([trade(1, CE), trade(2, PE)]));
    await vi.advanceTimersByTimeAsync(REGISTER_DEBOUNCE_MS + 10);
    expect((put.mock.calls[0] as unknown as [{ symbol: string; exchange: string }[]])[0])
      .toEqual([{ symbol: "NIFTY", exchange: "NSE" }, { symbol: CE, exchange: "NFO" }, { symbol: PE, exchange: "NFO" }]);
    store.dispose();
  });
});

describe("a position follows its live tick (OPT-LTP)", () => {
  it("the row's LTP and P&L move on the tick, without waiting for the 30 s positions read", () => {
    const { store, feed, rows, advance } = setup();
    expect(rows()[0].ltp).toBe(110);                      // the polled price
    expect(rows()[0].pnl).toBe(750);                      // short 75 at 120, now 110
    advance(400);
    store.handle("ticks", tick(CE, 104.5));
    expect(rows()[0].ltp).toBe(104.5);
    expect(rows()[0].pnl).toBeCloseTo((120 - 104.5) * 75);
    advance(1000);
    store.handle("ticks", tick(CE, 131));
    expect(rows()[0].ltp).toBe(131);
    expect(rows()[0].pnl).toBeCloseTo((120 - 131) * 75);
    feed.stop();
  });

  it("an older live price never replaces a newer positions read; a mark gives way to a live price", () => {
    const polled = exposure({ prices: { [CE]: 110 }, priced_symbols: [CE], marks: { [CE]: "2026-12-17T09:59:00+00:00" }, price_source: "mark" });
    expect(withLivePrices(polled, new Map([[CE, { ltp: 99, at: 10 }]]), 20)).toBe(polled);
    const live = withLivePrices(polled, new Map([[CE, { ltp: 99, at: 30 }]]), 20);
    expect(live?.prices?.[CE]).toBe(99);
    expect(live?.marks).toEqual({});
    expect(withLivePrices(null, new Map([[CE, { ltp: 99, at: 30 }]]), 20)).toBeNull();
    const entry = exposure({ price_source: "entry" });                   // no broker price yet: the tick prices it
    expect(heldRows([trade(1, CE)], withLivePrices(entry, new Map([[CE, { ltp: 100, at: 30 }]]), 20))[0].pnl).toBe(1500);
  });
});

describe("with no tick, one read of his positions' prices about once a second (OPT-LTP)", () => {
  it("reads after a second and moves the row; not while ticks keep coming", async () => {
    vi.useFakeTimers();
    let price = 101;
    const read = vi.fn(async (): Promise<PositionQuotes> => ({ items: [{ symbol: CE, exchange: "NFO", ltp: price, missing: false, stale: false }] }));
    const { store, feed, rows, advance } = setup(read);
    advance(FAST_MS); await vi.advanceTimersByTimeAsync(FAST_MS);
    expect(read).toHaveBeenCalledTimes(1);
    expect(rows()[0].ltp).toBe(101);
    price = 102;
    advance(FAST_MS); await vi.advanceTimersByTimeAsync(FAST_MS);
    expect(rows()[0].ltp).toBe(102);
    store.handle("ticks", tick(CE, 103));                                 // ticks arrive: no read while they are fresh
    const calls = read.mock.calls.length;
    advance(FAST_MS); await vi.advanceTimersByTimeAsync(FAST_MS);
    expect(read.mock.calls.length).toBe(calls);
    expect(rows()[0].ltp).toBe(103);
    advance(FALLBACK_AFTER_MS); await vi.advanceTimersByTimeAsync(FAST_MS);  // the stream went quiet: the read again
    expect(read.mock.calls.length).toBe(calls + 1);
    feed.stop();
  });

  it("an error or the broker's limit slows it (up to 30 s, never failing); a good answer goes back to a second", async () => {
    vi.useFakeTimers();
    let mode: "fail" | "slowed" | "ok" = "fail";
    const read = vi.fn(async (): Promise<PositionQuotes> => {
      if (mode === "fail") throw new Error("429");
      return { items: [], slowed: mode === "slowed" };
    });
    const { feed, advance } = setup(read);
    const step = async () => { advance(feed.delayMs); await vi.advanceTimersByTimeAsync(feed.delayMs); };
    await step();
    expect(feed.delayMs).toBe(2 * FAST_MS);
    for (let i = 0; i < 10; i++) await step();
    expect(feed.delayMs).toBe(SLOWEST_MS);
    mode = "slowed";
    await step();
    expect(feed.delayMs).toBe(SLOWEST_MS);
    mode = "ok";
    await step();
    expect(feed.delayMs).toBe(FAST_MS);
    feed.stop();
  });

  it("push off and market closed (`fast` off): no read at all, the 30 s positions read stays as it is", async () => {
    vi.useFakeTimers();
    const read = vi.fn(async (): Promise<PositionQuotes> => ({ items: [] }));
    const { feed, rows } = setup(read, false);
    await vi.advanceTimersByTimeAsync(10 * FAST_MS);
    expect(read).not.toHaveBeenCalled();
    expect(rows()[0].ltp).toBe(110);
    feed.stop();
  });

  it("a missing or stale quote never moves the row", async () => {
    vi.useFakeTimers();
    const read = vi.fn(async (): Promise<PositionQuotes> => ({ items: [{ symbol: CE, exchange: "NFO", ltp: 90, stale: true }] }));
    const { feed, rows, advance } = setup(read);
    advance(FAST_MS); await vi.advanceTimersByTimeAsync(FAST_MS);
    expect(read).toHaveBeenCalled();
    expect(rows()[0].ltp).toBe(110);
    feed.stop();
  });
});
