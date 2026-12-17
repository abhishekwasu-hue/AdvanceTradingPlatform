import { useEffect, useMemo, useRef, useState } from "react";
import { request } from "../api/client";
import { pricedInRupees } from "../dashboard/model";
import { liveTicks, tickKey, type LiveTicksStore, type TickItem } from "../live/liveTicks";
import type { PortfolioExposure, TradeRecord } from "../types";

/**
 * OPT-LTP (owner: "the option's LTP does not update every second" / "at least the LTP of the positions that are open
 * must update every second"): the Terminal's open positions follow their own live price, not the 30 s positions read.
 *
 * - Live ticks (flag `data_hub`): the page registers every open position's (symbol, exchange) with the tab's live
 *   store (`PUT /api/live/ticks`), so the hub streams them even when no chart or chain shows them, and each tick moves
 *   that position's LTP and P&L at once (the server sends at most one per symbol per second).
 * - Fallback, while a position has had no tick for FALLBACK_AFTER_MS (push off, stream down or quiet) and the market is
 *   open: ONE read of his own positions' prices about once a second (`GET /api/market-data/position-quotes`: ticks,
 *   then the shared 8 s quote cache, then one multi-quote call per credential - never a broker call per symbol per
 *   second). An error or "slowed by broker limit" doubles the wait up to the positions' own 30 s, never faster.
 * - The newest read wins per symbol (by when this browser got it): a stopped stream's last tick gives way to the next
 *   positions read, an older read never replaces a newer tick.
 * Prices only: nothing here places, blocks or changes an order (ADR-0006); every Exit stays where it is (ADR-0004).
 */
export const FAST_MS = 1_000;
export const SLOWEST_MS = 30_000;
/** A position whose tick this tab heard within this long needs no fallback read. */
export const FALLBACK_AFTER_MS = 3_000;

export interface LivePrice { ltp: number; at: number }
export interface PositionItem extends TickItem { /** the position's own symbol (the key of the exposure's prices) */ own: string }
interface QuoteRow { symbol: string; exchange: string; ltp: number | null; missing?: boolean; stale?: boolean | null }
export interface PositionQuotes { items: QuoteRow[]; slowed?: boolean }

export const readPositionQuotes = (): Promise<PositionQuotes> => request<PositionQuotes>("/market-data/position-quotes");

/** The server's symbol rule for a quote (spaces collapsed, upper case). Pure. */
const norm = (s: string): string => s.trim().split(/\s+/).join(" ").toUpperCase();

/** Each open position's (symbol, exchange) once, in the list's order (the server's default exchange NSE). Pure. */
export function positionTickItems(positions: readonly TradeRecord[]): PositionItem[] {
  const seen = new Set<string>();
  const out: PositionItem[] = [];
  for (const p of positions) {
    if (!p.symbol || p.exit_time) continue;
    const exchange = (p.exchange || "NSE").trim().toUpperCase();
    const key = tickKey(p.symbol, exchange);
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({ symbol: p.symbol.trim().toUpperCase(), exchange, own: p.symbol });
  }
  return out;
}

/** The exposure with each position's live price on top where that price is newer than the exposure read (`exposureAt`,
 * this browser's clock). Unchanged (the same object) when nothing is newer, or when the exposure is not in rupees. */
export function withLivePrices(exposure: PortfolioExposure | null, live: ReadonlyMap<string, LivePrice>, exposureAt: number): PortfolioExposure | null {
  if (!exposure || live.size === 0) return exposure;
  const source = exposure.price_source === "entry" ? "ltp" : exposure.price_source;
  if (!pricedInRupees({ ...exposure, price_source: source })) return exposure;
  const prices = { ...(exposure.prices ?? {}) };
  const priced = new Set(exposure.priced_symbols ?? []);
  const marks = { ...(exposure.marks ?? {}) };
  let changed = false;
  for (const [symbol, p] of live) {
    if (!(p.at > exposureAt) || !(Number.isFinite(p.ltp) && p.ltp > 0)) continue;
    if (prices[symbol] === p.ltp && priced.has(symbol) && !(symbol in marks)) continue;
    prices[symbol] = p.ltp;
    priced.add(symbol);
    delete marks[symbol];                 // a live price now, not the last stored mark
    changed = true;
  }
  if (!changed) return exposure;
  return { ...exposure, prices, priced_symbols: [...priced].sort(), marks, price_source: source };
}

/** The live prices of a list of positions: its ticks (store) and, where those are not coming, the fallback read. */
export class PositionPriceFeed {
  private prices = new Map<string, LivePrice>();
  private offs: (() => void)[] = [];
  private timer: ReturnType<typeof setTimeout> | null = null;
  private stopped = false;
  delayMs = FAST_MS;

  constructor(private readonly items: readonly PositionItem[], private readonly opts: {
    store: LiveTicksStore | null; read: () => Promise<PositionQuotes>; fast: boolean; onChange: () => void;
    now?: () => number; visible?: () => boolean;
  }) {}

  private now(): number { return (this.opts.now ?? Date.now)(); }

  private set(own: string, ltp: number, at: number) {
    const before = this.prices.get(own);
    if (before && before.at > at) return;            // on the same instant the later call (the newer read) wins
    this.prices.set(own, { ltp, at });
    if (!before || before.ltp !== ltp) this.opts.onChange();
  }

  start(): this {
    const { store } = this.opts;
    if (store) {
      for (const i of this.items) {
        this.offs.push(store.onTick(i.symbol, i.exchange, (t) => this.set(i.own, t.ltp, store.tickSeenAt(i.symbol, i.exchange) ?? this.now())));
      }
    }
    if (this.opts.fast && this.items.length) this.schedule();
    return this;
  }

  /** The positions with no tick heard within FALLBACK_AFTER_MS. */
  quiet(): PositionItem[] {
    const { store } = this.opts;
    const now = this.now();
    return this.items.filter((i) => {
      const at = store?.tickSeenAt(i.symbol, i.exchange);
      return at === undefined || now - at > FALLBACK_AFTER_MS;
    });
  }

  private schedule() {
    if (this.stopped) return;
    this.timer = setTimeout(() => { void this.poll(); }, this.delayMs);
  }

  async poll(): Promise<void> {
    this.timer = null;
    const quiet = this.quiet();
    const visible = this.opts.visible ? this.opts.visible() : typeof document === "undefined" || document.visibilityState !== "hidden";
    if (quiet.length && visible) {
      try {
        const reply = await this.opts.read();
        if (this.stopped) return;
        const at = this.now();
        const wanted = new Map(quiet.map((i) => [`${i.exchange}:${norm(i.symbol)}`, i.own]));
        for (const r of reply?.items ?? []) {
          const own = wanted.get(`${String(r.exchange).toUpperCase()}:${norm(String(r.symbol))}`);
          if (own && !r.missing && !r.stale && typeof r.ltp === "number" && r.ltp > 0) this.set(own, r.ltp, at);
        }
        this.delayMs = reply?.slowed ? Math.min(SLOWEST_MS, this.delayMs * 2) : FAST_MS;
      } catch {
        this.delayMs = Math.min(SLOWEST_MS, this.delayMs * 2);      // 429 / broker trouble: slower, never failing
      }
    }
    this.schedule();
  }

  snapshot(): ReadonlyMap<string, LivePrice> { return this.prices; }

  stop() {
    this.stopped = true;
    this.offs.forEach((off) => off());
    this.offs = [];
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
  }
}

/** Registers the open positions' keys with the tab's live store while `enabled` (the `data_hub` flag), whatever panel is
 * shown, so their ticks are already flowing when the positions are looked at. */
export function useRegisterPositionKeys(positions: readonly TradeRecord[] | null, enabled: boolean): void {
  const items = useMemo(() => positionTickItems(positions ?? []), [positions]);
  const key = items.map((i) => tickKey(i.symbol, i.exchange)).join(",");
  useEffect(() => {
    if (!enabled || !key) return undefined;
    const list = key.split(",").map((k) => { const [exchange, ...rest] = k.split(":"); return { exchange, symbol: rest.join(":") }; });
    return liveTicks().register(list).release;
  }, [enabled, key]);
}

/** The exposure with the open positions' live prices on top (see the module note). `hub`: the `data_hub` flag;
 * `fast`: the fallback read may run (signed in, the market open). */
export function usePositionPrices(positions: readonly TradeRecord[] | null, exposure: PortfolioExposure | null,
  { hub, fast, read = readPositionQuotes }: { hub: boolean; fast: boolean; read?: () => Promise<PositionQuotes> }): PortfolioExposure | null {
  const items = useMemo(() => positionTickItems(positions ?? []), [positions]);
  const key = items.map((i) => `${i.own}@${i.exchange}`).join(",");
  const [version, bump] = useState(0);
  const feed = useRef<PositionPriceFeed | null>(null);
  useEffect(() => {
    if (!items.length) { feed.current = null; return undefined; }
    const f = new PositionPriceFeed(items, { store: hub ? liveTicks() : null, read, fast, onChange: () => bump((v) => v + 1) }).start();
    feed.current = f;
    return () => f.stop();
    // `items` follows `key` (a new list object with the same positions does not restart the feed).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, hub, fast, read]);
  // When this browser got the exposure: a live price from before it does not replace it.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const exposureAt = useMemo(() => Date.now(), [exposure]);
  return useMemo(() => withLivePrices(exposure, feed.current?.snapshot() ?? new Map(), exposureAt),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [exposure, exposureAt, version, key]);
}
