/**
 * BSK-TRIG (owner 17 Dec: "the LTP of all three indices must come every second"): NIFTY 50, NIFTY BANK and SENSEX follow
 * the live tick stream (flags ui_v2 + data_hub) - the three index keys are registered with the tab's live tick list, so
 * the price moves on every tick; the polled read (the strip's own GET /api/market/strip) stays the fallback while no
 * fresh tick is heard. A tick is used only while this tab heard it within TICK_FRESH_MS (a stopped stream never freezes
 * the price).
 */
import { useMemo } from "react";
import { freshTick } from "../terminal/spot";
import { useFeatures } from "../ui/useFeatures";
import type { Loadable } from "../dashboard/useDashboardData";
import type { MarketStrip, StripIndex } from "../dashboard/types";
import { liveTicks, tickKey, useLiveTicks, type LiveTick, type TickItem } from "./liveTicks";

export type IndexName = "NIFTY" | "BANKNIFTY" | "SENSEX";
export interface IndexInfo { underlying: IndexName; label: string; symbol: string; exchange: string }

/** The three trigger / strip indices: the broker symbol and exchange of each index's own price. */
export const INDICES: readonly IndexInfo[] = [
  { underlying: "NIFTY", label: "NIFTY 50", symbol: "NIFTY 50", exchange: "NSE" },
  { underlying: "BANKNIFTY", label: "NIFTY BANK", symbol: "NIFTY BANK", exchange: "NSE" },
  { underlying: "SENSEX", label: "SENSEX", symbol: "SENSEX", exchange: "BSE" },
];
export const INDEX_ITEMS: readonly TickItem[] = INDICES.map(({ symbol, exchange }) => ({ symbol, exchange }));

export function indexOf(underlying: string): IndexInfo | undefined {
  return INDICES.find((i) => i.underlying === underlying);
}

/** Pure: each index's fresh tick (heard within TICK_FRESH_MS), by underlying. */
export function freshIndexTicks(ticks: ReadonlyMap<string, LiveTick>, seenAt: (symbol: string, exchange: string) => number | undefined,
  now: number): Partial<Record<IndexName, LiveTick>> {
  const out: Partial<Record<IndexName, LiveTick>> = {};
  for (const i of INDICES) {
    const heard = ticks.get(tickKey(i.symbol, i.exchange));
    const t = heard ? freshTick(heard, seenAt(i.symbol, i.exchange), now) : undefined;
    if (t) out[i.underlying] = t;
  }
  return out;
}

/** The three indices' fresh live ticks (empty while the stream is off or quiet). */
export function useIndexTicks(enabled = true): Partial<Record<IndexName, LiveTick>> {
  const features = useFeatures();
  const hub = enabled && features.on("ui_v2") && features.on("data_hub");
  const ticks = useLiveTicks(INDEX_ITEMS, hub);
  // Re-judged on every render: each tick re-renders, and a stopped stream's last tick goes out after TICK_FRESH_MS.
  return hub ? freshIndexTicks(ticks, (s, e) => liveTicks().tickSeenAt(s, e), Date.now()) : {};
}

/** Pure: one strip index with a newer live tick laid over its polled price (change and % from its previous close). */
export function withTick(index: StripIndex, tick: LiveTick | undefined): StripIndex {
  if (!tick || !(tick.ltp > 0)) return index;
  const tickAt = Date.parse(tick.ts);
  const polledAt = index.as_of ? Date.parse(index.as_of) : NaN;
  if (Number.isFinite(tickAt) && Number.isFinite(polledAt) && tickAt < polledAt) return index;     // the newer read stands
  const prev = index.prev_close;
  const change = prev != null && prev > 0 ? tick.ltp - prev : index.change;
  const pct = prev != null && prev > 0 ? ((tick.ltp - prev) / prev) * 100 : index.change_pct;
  return { ...index, ltp: tick.ltp, change, change_pct: pct, as_of: tick.ts || index.as_of, stale: false };
}

/** Pure: the polled strip with every index's fresh tick laid over it (matched by its broker symbol and exchange). */
export function liveStrip(strip: Loadable<MarketStrip>, ticks: Partial<Record<IndexName, LiveTick>>): Loadable<MarketStrip> {
  if (strip.status !== "ok") return strip;
  const byKey = new Map(INDICES.map((i) => [tickKey(i.symbol, i.exchange), ticks[i.underlying]]));
  const indices = strip.data.indices.map((x) => withTick(x, byKey.get(tickKey(x.symbol, x.exchange))));
  return { status: "ok", data: { ...strip.data, indices } };
}

/** The strip on live ticks while the stream is on (the poll stays the fallback). */
export function useLiveStrip(strip: Loadable<MarketStrip>, enabled = true): Loadable<MarketStrip> {
  const ticks = useIndexTicks(enabled);
  return useMemo(() => liveStrip(strip, ticks), [strip, ticks]);
}
