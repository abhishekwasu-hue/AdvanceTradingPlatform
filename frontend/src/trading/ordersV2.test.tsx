import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import routesSource from "../routes.ts?raw";
import { PAGE_COMPONENTS_V2 } from "../shell/pagesV2";
import { exitPnl, orderAction, orderFillRows, orderTiles } from "./model";
import ordersSource from "./OrdersV2.tsx?raw";
import { OrderRowV2, OrdersRangeV2 } from "./OrdersV2";
import {
  inRange, isDay, loadPickedRange, parseRange, periodWords, presetRange, rangeFillRows, rangeKeyOf, savePickedRange,
} from "./ordersRange";
import { trade } from "./trading.fixture";

/** UX-10 My trades wave: My trades › Orders in the v2 shell - one fill per row, IST times, plain words, read-only. */

const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/&amp;/g, "&").replace(/\s+/g, " ");
const closed = trade({ id: 2, symbol: "DEMO B", direction: "SHORT", exit_time: "2026-10-09T05:30:00Z", exit_price: 90, exit_reason: "TARGET1", pnl: 1_500 });
const open = trade({ id: 1, entry_time: "2026-10-08T04:00:00Z" });

describe("Orders fills", () => {
  it("an entry per trade and an exit once closed, newest first", () => {
    const rows = orderFillRows([open, closed]);
    expect(rows.map((r) => r.key)).toEqual(["2-exit", "1-entry", "2-entry"]);
    expect(rows[0]).toMatchObject({ kind: "Exit", symbol: "DEMO B", side: "Short", mode: "Paper", price: "90.00", reason: "Target1" });
    expect(rows[1]).toMatchObject({ kind: "Entry", reason: null, size: "2 lots (150)" });
  });

  it("times in IST (en-IN), never the browser locale", () => {
    const [row] = orderFillRows([open]);
    expect(row.when).toContain("09:30");
    expect(row.when).not.toMatch(/AM|PM|\d+\/\d+\/\d{4}/);
  });

  it("tiles: fills, entries, exits, still open", () => {
    expect(orderTiles(orderFillRows([open, closed]))).toEqual({ fills: 3, entries: 2, exits: 1, open: 1 });
    expect(orderTiles([])).toEqual({ fills: 0, entries: 0, exits: 0, open: 0 });
  });

  it("a row shows the symbol, Entry / Exit, the side, size, price and time on two short lines", () => {
    const html = renderToStaticMarkup(<ul><OrderRowV2 row={orderFillRows([closed])[0]} /></ul>);
    const t = text(html);
    expect(t).toContain("DEMO B");
    expect(t).toContain("Exit");
    expect(t).toContain("Rate 90.00");
    expect(html).not.toContain("<table");
  });

  it("owner 15 Dec: the broker's side - a Long's entry and a Short's exit BUY, a Short's entry and a Long's exit SELL", () => {
    expect(orderAction("Entry", "Long")).toBe("BUY");
    expect(orderAction("Exit", "Short")).toBe("BUY");
    expect(orderAction("Entry", "Short")).toBe("SELL");
    expect(orderAction("Exit", "Long")).toBe("SELL");
    const long = trade({ id: 3, direction: "LONG", exit_time: "2026-10-09T06:00:00Z", exit_price: 110, pnl: -250.5 });
    expect(orderFillRows([long, closed]).map((r) => [r.key, r.action])).toEqual(
      [["3-exit", "SELL"], ["2-exit", "BUY"], ["3-entry", "BUY"], ["2-entry", "SELL"]]);
  });

  it("owner 15 Dec: an Exit shows price difference x quantity by side, before charges; an Entry none", () => {
    expect(exitPnl("SHORT", 100, 80, 150)).toBe(3_000);          // his example: short 100 -> 80 = +20 x quantity
    expect(exitPnl("SHORT", 100, 120, 150)).toBe(-3_000);
    expect(exitPnl("LONG", 100, 90, 75)).toBe(-750);             // a long that falls is a loss
    expect(exitPnl("LONG", 100, 110.5, 75)).toBe(787.5);
    const short = trade({ id: 4, direction: "SHORT", entry_price: 100, exit_time: "2026-10-09T06:00:00Z", exit_price: 80, quantity: 150, pnl: 2_940, charges: 60 });
    const fall = trade({ id: 5, direction: "LONG", entry_price: 100, exit_time: "2026-10-09T06:00:00Z", exit_price: 90, quantity: 75, pnl: -790, charges: 40 });
    const rows = orderFillRows([short, fall]);
    expect(rows.find((r) => r.key === "4-exit")?.pnl).toBe(3_000);          // gross, not the stored net 2,940
    expect(rows.find((r) => r.key === "5-exit")?.pnl).toBe(-750);
    expect(rows.filter((r) => r.kind === "Entry").every((r) => r.pnl === null)).toBe(true);
  });

  it("a row reads like a broker's order: BUY green / SELL red, Filled, the rate, and P&L green up / red down on exits only", () => {
    const [exit, entry] = orderFillRows([closed]);
    const up = renderToStaticMarkup(<ul><OrderRowV2 row={exit} /></ul>);
    expect(text(up)).toMatch(/BUY .*Exit .*DEMO B/);
    expect(up).toMatch(/data-chip="order-side"[^>]*class="[^"]*text-up|class="[^"]*text-up[^"]*"[^>]*>BUY/);
    expect(text(up)).toContain("Filled");
    expect(up).toContain("data-fill-pnl");
    expect(up).toContain('data-signed="up"');
    const down = renderToStaticMarkup(<ul><OrderRowV2 row={{ ...exit, pnl: -420 }} /></ul>);
    expect(down).toContain('data-signed="down"');
    const sell = renderToStaticMarkup(<ul><OrderRowV2 row={entry} /></ul>);
    expect(text(sell)).toContain("SELL");
    expect(sell).toMatch(/text-down[^"]*"[^>]*>SELL|data-chip="order-side"[^>]*class="[^"]*text-down/);
    expect(sell).not.toContain("data-fill-pnl");
    expect(text(sell)).not.toContain("P&L");
  });
});

describe("Orders page wiring and wording", () => {
  it("the v2 shell has it; today's router keeps today's page", () => {
    expect(PAGE_COMPONENTS_V2.orders).toBeDefined();
    expect(routesSource).toContain('orders: () => import("./pages/OrdersPage")');
  });

  it("UX-11 U5: the page's one footer line, as on Positions", () => {
    expect(ordersSource).toContain("<PageFootnote />");   // UI-28 U1.7: no "Phase 0" jargon
  });

  it("read-only, no jargon, no table", () => {
    expect(ordersSource).toContain("api.listNewestTradesInRange");    // REV-1 M3 + ORD-RANGE: the period's page of /trades
    expect(ordersSource).not.toMatch(/api\.(place|cancel|modify|exit|close)/i);
    expect(ordersSource).not.toMatch(/blotter|<table|ENTRY"|EXIT"/);
  });
});

/** ORD-RANGE (owner order ATP_ORDER_ORDERS_RANGE): one period at a time, Today by default, IST days. */
describe("Orders period", () => {
  // 00:30 IST on Monday 19 Oct 2026 - still Sunday 18 Oct in UTC.
  const now = new Date("2026-10-18T19:00:00Z");

  it("presets are IST days: today, yesterday, this week from Monday, this month from the 1st", () => {
    expect(presetRange("today", now)).toEqual({ from: "2026-10-19", to: "2026-10-19" });
    expect(presetRange("yesterday", now)).toEqual({ from: "2026-10-18", to: "2026-10-18" });
    expect(presetRange("week", now)).toEqual({ from: "2026-10-19", to: "2026-10-19" });
    expect(presetRange("week", new Date("2026-10-22T06:00:00Z"))).toEqual({ from: "2026-10-19", to: "2026-10-22" });
    expect(presetRange("month", now)).toEqual({ from: "2026-10-01", to: "2026-10-19" });
    expect(presetRange("custom", now)).toEqual(presetRange("today", now));
  });

  it("a range is named by its preset, else Custom; the empty list names the period", () => {
    expect(rangeKeyOf({ from: "2026-10-19", to: "2026-10-19" }, now)).toBe("today");
    expect(rangeKeyOf({ from: "2026-10-18", to: "2026-10-18" }, now)).toBe("yesterday");
    expect(rangeKeyOf({ from: "2026-10-01", to: "2026-10-19" }, now)).toBe("month");
    expect(rangeKeyOf({ from: "2026-10-13", to: "2026-10-19" }, now)).toBe("custom");
    expect(periodWords("today", presetRange("today", now))).toBe("today");
    expect(periodWords("week", presetRange("week", now))).toBe("this week");
    expect(periodWords("custom", { from: "2026-10-13", to: "2026-10-19" })).toBe("in these dates");
  });

  it("the address keeps the range: ?from=&to=, one end alone is that day, anything malformed is no range", () => {
    expect(parseRange(new URLSearchParams("from=2026-10-13&to=2026-10-19"))).toEqual({ from: "2026-10-13", to: "2026-10-19" });
    expect(parseRange(new URLSearchParams("from=2026-10-13"))).toEqual({ from: "2026-10-13", to: "2026-10-13" });
    expect(parseRange(new URLSearchParams("to=2026-10-13"))).toEqual({ from: "2026-10-13", to: "2026-10-13" });
    expect(parseRange(new URLSearchParams(""))).toBeNull();
    expect(parseRange(new URLSearchParams("from=2026-10-19&to=2026-10-13"))).toBeNull();
    expect(parseRange(new URLSearchParams("from=2026-02-30"))).toBeNull();
    expect(parseRange(new URLSearchParams("from=yesterday&to=2026-10-13"))).toBeNull();
    expect(isDay("2026-10-19")).toBe(true);
    expect(isDay("19-10-2026")).toBe(false);
  });

  it("a fill belongs to the IST day of its own time, across midnight", () => {
    const day19 = { from: "2026-10-19", to: "2026-10-19" };
    expect(inRange("2026-10-18T18:29:00Z", day19)).toBe(false);      // 23:59 IST on the 18th
    expect(inRange("2026-10-18T18:30:00Z", day19)).toBe(true);       // 00:00 IST on the 19th
    expect(inRange("2026-10-19T18:29:59Z", day19)).toBe(true);
    // Entered on the 18th, exited on the 19th: only its exit fill is on the 19th.
    const overnight = trade({ id: 7, entry_time: "2026-10-18T09:00:00Z", exit_time: "2026-10-18T19:00:00Z", exit_price: 101 });
    expect(rangeFillRows([overnight], day19, false).map((r) => r.key)).toEqual(["7-exit"]);
    expect(rangeFillRows([overnight], { from: "2026-10-18", to: "2026-10-18" }, false).map((r) => r.key)).toEqual(["7-entry"]);
  });

  it("while older trades are unread, only fills at or after the last read trade's place are listed", () => {
    const day = { from: "2026-10-19", to: "2026-10-19" };
    const a = trade({ id: 1, entry_time: "2026-10-19T04:00:00Z", exit_time: "2026-10-19T09:00:00Z", exit_price: 101 });  // placed at its exit
    expect(rangeFillRows([a], day, true).map((r) => r.key)).toEqual(["1-exit"]);   // its entry waits: another trade may sit between
    expect(rangeFillRows([a], day, false).map((r) => r.key)).toEqual(["1-exit", "1-entry"]);
  });

  it("the picked range is kept for this tab: presets are worked out again, custom dates stay", () => {
    const store = new Map<string, string>();
    vi.stubGlobal("sessionStorage", { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => store.set(k, v) });
    expect(loadPickedRange(now)).toBeNull();
    savePickedRange("week", { from: "2026-10-12", to: "2026-10-14" });
    expect(loadPickedRange(now)).toEqual({ key: "week", range: presetRange("week", now) });
    savePickedRange("custom", { from: "2026-10-13", to: "2026-10-15" });
    expect(loadPickedRange(now)).toEqual({ key: "custom", range: { from: "2026-10-13", to: "2026-10-15" } });
    store.set("atp_orders_range", "{broken");
    expect(loadPickedRange(now)).toBeNull();
  });
  afterEach(() => { vi.unstubAllGlobals(); });

  it("the period row: Today pressed by default; Custom shows the two dates", () => {
    const today = presetRange("today", now);
    const html = renderToStaticMarkup(<OrdersRangeV2 rangeKey="today" range={today} onPick={() => {}} now={now} />);
    expect(text(html)).toMatch(/Today.*Yesterday.*This week.*This month.*Custom/);
    expect(html).toMatch(/aria-pressed="true"[^>]*data-subtab="today"/);
    expect(html).not.toContain("data-orders-from");
    const custom = renderToStaticMarkup(<OrdersRangeV2 rangeKey="custom" range={{ from: "2026-10-13", to: "2026-10-15" }} onPick={() => {}} now={now} />);
    expect(custom).toContain('value="2026-10-13"');
    expect(custom).toContain('value="2026-10-15"');
    expect(custom).toContain('max="2026-10-19"');
  });

  it("tiles are the server's exact counts (no +) and Open now; the empty list offers yesterday", () => {
    expect(ordersSource).toContain("api.tradeFillCounts(range)");
    expect(ordersSource).toContain('label="Open now"');
    expect(ordersSource).not.toContain("Still open");
    expect(ordersSource).not.toMatch(/\$\{n\}\+/);
    expect(ordersSource).toContain("`No orders ${periodWords(rangeKey, range)}.`");
    expect(ordersSource).toContain('"Show yesterday"');
  });
});
