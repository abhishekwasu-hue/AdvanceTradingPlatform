import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

const registered: { items: unknown; enabled: boolean }[] = [];
vi.mock("../ui/useFeatures", () => ({ useFeatures: () => ({ on: () => true, loaded: true }) }));
vi.mock("./liveTicks", async (orig) => {
  const real = await orig<typeof import("./liveTicks")>();
  return {
    ...real,
    useLiveTicks: (items: unknown, enabled: boolean) => { registered.push({ items, enabled }); return new Map(); },
  };
});

import { INDEX_ITEMS, freshIndexTicks, liveStrip, useIndexTicks, withTick } from "./indexLtp";
import { tickKey } from "./liveTicks";
import type { StripIndex } from "../dashboard/types";

const nifty: StripIndex = {
  key: "NIFTY 50", label: "NIFTY 50", symbol: "NIFTY 50", exchange: "NSE", ltp: 25000, prev_close: 24900, change: 100, change_pct: 0.4,
  as_of: "2026-12-17T05:00:00Z", stale: false, source: null, missing: false,
};

describe("BSK-TRIG: the three index prices on live ticks", () => {
  it("registers NIFTY 50, NIFTY BANK and SENSEX (BSE) with the live tick list", () => {
    function Probe() { useIndexTicks(true); return null; }
    renderToStaticMarkup(<Probe />);
    expect(registered[registered.length - 1]).toEqual({ items: INDEX_ITEMS, enabled: true });
    expect(INDEX_ITEMS.map((i) => tickKey(i.symbol, i.exchange))).toEqual(["NSE:NIFTY 50", "NSE:NIFTY BANK", "BSE:SENSEX"]);
  });

  it("uses only a tick this tab heard recently", () => {
    const ticks = new Map([[tickKey("NIFTY 50", "NSE"), { symbol: "NIFTY 50", exchange: "NSE", ltp: 25010, ts: "" }],
      [tickKey("SENSEX", "BSE"), { symbol: "SENSEX", exchange: "BSE", ltp: 82000, ts: "" }]]);
    const seen = (s: string) => (s === "NIFTY 50" ? 100_000 : 1_000);
    const out = freshIndexTicks(ticks, seen, 110_000);
    expect(out.NIFTY?.ltp).toBe(25010);
    expect(out.SENSEX).toBeUndefined();            // heard 109 s ago: the poll stands
  });

  it("lays a newer tick over the polled price, change from the previous close; an older tick never wins", () => {
    const t = withTick(nifty, { symbol: "NIFTY 50", exchange: "NSE", ltp: 25100, ts: "2026-12-17T05:00:05Z" });
    expect(t.ltp).toBe(25100);
    expect(t.change).toBe(200);
    expect(t.change_pct).toBeCloseTo(0.803, 3);
    expect(withTick(nifty, { symbol: "NIFTY 50", exchange: "NSE", ltp: 1, ts: "2026-12-17T04:59:00Z" }).ltp).toBe(25000);
    expect(withTick(nifty, undefined)).toBe(nifty);
  });

  it("liveStrip matches each strip index by symbol and exchange and leaves the rest", () => {
    const vix: StripIndex = { ...nifty, key: "INDIA VIX", label: "INDIA VIX", symbol: "INDIA VIX", ltp: 13 };
    const out = liveStrip({ status: "ok", data: { indices: [nifty, vix], source: "none", broker: null, market: {} as never, refresh_seconds: 15, fetched_at: "" } },
      { NIFTY: { symbol: "NIFTY 50", exchange: "NSE", ltp: 25050, ts: "2026-12-17T05:00:09Z" } });
    expect(out.status === "ok" && out.data.indices.map((i) => i.ltp)).toEqual([25050, 13]);
    expect(liveStrip({ status: "loading" }, {})).toEqual({ status: "loading" });
  });
});
