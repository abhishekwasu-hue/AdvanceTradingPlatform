import type { Page } from "@playwright/test";
import { readFileSync } from "node:fs";

/**
 * UI2-9a: the replies My positions, My portfolio and Risk limits read, for the e2e specs (hand-written, made-up data in
 * fixtures/trading_v2.json: no real account, price, order or id). Registered after mockApi() and before page.goto(), so
 * they answer first; a write the specs do not stub falls through to mockApi. Every write is recorded for the asserts.
 */
export type Fixture = Record<string, unknown>;
export const T = JSON.parse(readFileSync(new URL("./fixtures/trading_v2.json", import.meta.url), "utf8")) as Fixture;
const api = (path: string) => new RegExp(`/api(?:/v1)?${path}`);

/** ORD-RANGE: a fixture time (UTC, with or without a zone) as its IST calendar day. */
type MockTrade = { id: number; entry_time: string; exit_time: string | null };
const utcMs = (t: string) => Date.parse(/Z|[+-]\d\d:\d\d$/.test(t) ? t : `${t}Z`);
const istDayOf = (t: string) => new Date(utcMs(t) + 330 * 60_000).toISOString().slice(0, 10);
const tradesOf = () => T.trades as MockTrade[];
const inDays = (t: string | null, r: { from: string; to: string }) => !!t && istDayOf(t) >= r.from && istDayOf(t) <= r.to;
function rangeOf(url: string): { from: string; to: string } | null {
  const q = new URL(url).searchParams;
  const from = q.get("from") ?? q.get("to");
  return from ? { from, to: q.get("to") ?? from } : null;
}
/** Today in IST by the page's clock is not known here: the specs that read /trades/counts send a range. */
const todayRange = () => { const d = istDayOf(new Date().toISOString()); return { from: d, to: d }; };
function tradesInRange(trades: MockTrade[], r: { from: string; to: string }): MockTrade[] {
  const place = (t: MockTrade) => (inDays(t.exit_time, r) ? utcMs(t.exit_time as string) : utcMs(t.entry_time));
  return trades.filter((t) => inDays(t.entry_time, r) || inDays(t.exit_time, r)).sort((a, b) => place(b) - place(a) || b.id - a.id);
}
function fillCounts(trades: MockTrade[], r: { from: string; to: string }) {
  const entries = trades.filter((t) => inDays(t.entry_time, r)).length;
  const exits = trades.filter((t) => inDays(t.exit_time, r)).length;
  return { fills: entries + exits, entries, exits, open_now: trades.filter((t) => t.exit_time === null).length };
}

export interface TradingMocks {
  /** No open positions and no trades. */
  empty?: boolean;
  /** /positions answers 404 (the read fails). */
  positionsFail?: boolean;
  /** /portfolio/exposure answers 500 (no live prices). */
  exposureFail?: boolean;
  /** Answer /paper/account and /paper/ladder (the paper account card with "Pause new PAPER entries"); left out: 404. */
  paperAccount?: boolean;
  /** Replaces fields of the /risk-settings reply. */
  riskSettings?: Record<string, number | string | null>;
  /** CP6-15: replaces fields of the /risk-settings/loss-streak reply (default: not paused, "Pause until the next session"). */
  lossStreak?: Record<string, unknown>;
}

/** CP6-15: the losses-in-a-row pause as the risk engine counts it (made-up). */
export const LOSS_STREAK_CALM = {
  mode: "next_session", mode_label: "Pause until the next session", limit: 3, losses_in_a_row: 1, paused: false, can_resume: false, ends: null,
  resumed_at: null, exits_blocked: false,
};

export interface Writes { calls: { method: string; url: string; body: unknown }[] }

export async function mockTrading(page: Page, { empty = false, positionsFail = false, exposureFail = false, paperAccount = false, riskSettings, lossStreak }: TradingMocks = {}): Promise<Writes> {
  const writes: Writes = { calls: [] };
  const exposure = empty
    ? { ...(T.exposure as object), open_positions: 0, gross_notional: 0, net_notional: 0, long_notional: 0, short_notional: 0, gross_pct_of_capital: 0,
        unrealised_pnl: 0, realised_today: 0, risk_at_stops: 0, risk_pct_of_capital: 0, largest_symbol_pct: 0, by_symbol: [], priced_symbols: [] }
    : T.exposure;
  let events = [...(T.market_events as { id: number }[])];
  let streak: Record<string, unknown> = { ...LOSS_STREAK_CALM, ...lossStreak };
  const gets: [RegExp, () => unknown][] = [
    [api("/auth/me$"), () => T.me],
    [api("/positions$"), () => (empty ? [] : T.positions)],
    [api("/trades(\\?|$)"), () => (empty ? [] : T.trades)],   // REV-1 M3: /trades is read by the page (?limit=)
    [api("/portfolio/exposure"), () => exposure],
    [api("/risk-settings$"), () => ({ ...(T.risk_settings as object), ...riskSettings })],
    [api("/risk-settings/ceilings$"), () => T.ceilings],
    [api("/risk-settings/loss-streak$"), () => streak],
    [api("/risk-guardian/status$"), () => T.guardian],
    [api("/risk-guardian/events(\\?|$)"), () => events],
    [api("/paper/risk$"), () => T.paper_risk],
    [api("/risk/limits$"), () => T.risk_limits],
    [api("/risk/events(\\?|$)"), () => T.risk_events],
    ...(paperAccount ? [[api("/paper/account$"), () => T.paper_account], [api("/paper/ladder$"), () => T.paper_ladder]] as [RegExp, () => unknown][] : []),
  ];
  await page.route(/\/api(?:\/v1)?\//, async (route) => {
    const request = route.request();
    const method = request.method();
    const url = request.url();
    const path = url.replace(/^https?:\/\/[^/]+/, "");
    if (method === "GET") {
      if (positionsFail && api("/positions$").test(path)) return route.fulfill({ status: 404, json: { detail: "Not found" } });
      if (exposureFail && api("/portfolio/exposure").test(path)) return route.fulfill({ status: 500, json: { detail: "Made-up failure" } });
      // ORD-RANGE: GET /trades?from=&to= and GET /trades/counts answer for the IST days asked (as the server does).
      const range = rangeOf(url);
      if (api("/trades/counts(\\?|$)").test(path)) return route.fulfill({ json: fillCounts(empty ? [] : tradesOf(), range ?? todayRange()) });
      if (range && api("/trades\\?").test(path)) return route.fulfill({ json: tradesInRange(empty ? [] : tradesOf(), range) });
      // SLIP-ZERO item 1: the closed positions, one card per position, for the period asked.
      if (api("/positions/closed(\\?|$)").test(path)) return route.fulfill({ json: closedOf(empty ? "none" : new URL(url).searchParams.get("period") ?? "today") });
      const hit = gets.find(([re]) => re.test(path));
      return hit ? route.fulfill({ json: hit[1]() }) : route.fallback();
    }
    let body: unknown = null;
    try { body = request.postDataJSON(); } catch { body = request.postData(); }
    writes.calls.push({ method, url: path.replace(/^\/api(?:\/v1)?/, ""), body });
    if (method === "POST" && /\/positions\/\d+\/exit-now$/.test(path)) return route.fulfill({ json: T.exit_now });
    // TT-8: "Exit this leg" / "Exit the whole group" on the legs of one basket (made-up closes).
    const groupExit = path.match(/\/paper\/fno\/positions\/(\d+)\/exit-(leg|group)$/);
    if (method === "POST" && groupExit) {
      return route.fulfill({ json: { status: "CLOSED", group: "made-up", legs: [{ trade_id: Number(groupExit[1]), symbol: "Made-up leg", closed: true, exit_price: 41, pnl: -300, warnings: [] }] } });
    }
    if (method === "POST" && /\/risk-settings\/loss-streak\/resume$/.test(path)) {
      streak = { ...streak, losses_in_a_row: 0, paused: false, can_resume: false, ends: null, resumed_at: "2026-10-19T05:31:00+00:00" };
      return route.fulfill({ json: streak });
    }
    const del = path.match(/\/risk-guardian\/events\/(\d+)$/);
    if (method === "DELETE" && del) { events = events.filter((e) => e.id !== Number(del[1])); return route.fulfill({ status: 204, body: "" }); }
    return route.fallback();
  });
  return writes;
}

// --- SLIP-ZERO item 1: closed positions (made-up records, the page's clock day 19 Oct 2026) ------------------------------

const closedLeg = (over: Record<string, unknown>) => ({
  trade_id: 0, symbol: "", direction: "SHORT", mode: "PAPER", quantity: 75, lot_size: 75, entry_price: 0, exit_price: 0, gross: 0, charges: 0,
  pnl: 0, exit_reason: "Combined stop-loss", entry_time: "2026-10-19T04:10:00+00:00", exit_time: "2026-10-19T05:02:11.640+00:00",
  sent_at: null, filled_at: "2026-10-19T05:02:11.640+00:00", fill_source: null, reading: null, bid: null, ask: null, own_slippage_pct: null,
  closed_before_fire: false, ...over,
});
const NO_TIMES = { crossed: null, fired: null, crossed_pass: null, fired_pass: null, tick_age: null, before: null, first_sent: null, last_sent: null, last_filled: null };

/** A strategy exit with the engine's full record: stop ₹1,500, crossed and fired on one live tick. */
export const CLOSED_RECORDED = {
  key: "exit-41", kind: "combined", origin: "SX", mode: "PAPER", title: "Strategy exit", exit_reason: "Combined stop-loss", fired_kind: "SL",
  stop: { measure: "MTM_INR", set: 1500, in_force: -1500, trailed: false, target: null, check: "TOUCH", spot_symbol: null },
  fired_value: -1560, net_pnl: -1640.5, gross: -1575, charges: 65.5,
  slippage: { recorded: true, unit: "INR", stop: -1500, first_cross: -1560, fired: -1560, booked_gross: -1575, charges: 65.5, net: -1640.5,
    market: -60, software: 0, fill: -15, slippage: -140.5, fill_label: "fill model" },
  times: { ...NO_TIMES, crossed: "2026-10-19T05:02:11.200+00:00", fired: "2026-10-19T05:02:11.200+00:00", crossed_pass: "tick", fired_pass: "tick",
    tick_age: 0.3, first_sent: "2026-10-19T05:02:11.230+00:00", last_sent: "2026-10-19T05:02:11.250+00:00", last_filled: "2026-10-19T05:02:11.640+00:00" },
  closed_at: "2026-10-19T05:02:11.640+00:00",
  legs: [
    closedLeg({ trade_id: 301, symbol: "NIFTY 24900 CE 23 OCT 26", entry_price: 82.4, exit_price: 104.2, gross: -1635, charges: 34.1, pnl: -1669.1,
      sent_at: "2026-10-19T05:02:11.230+00:00", fill_source: "ASK", reading: 104.1, bid: 104.0, ask: 104.2 }),
    closedLeg({ trade_id: 302, symbol: "NIFTY 25100 CE 23 OCT 26", direction: "LONG", entry_price: 31.6, exit_price: 32.4, gross: 60, charges: 31.4,
      pnl: 28.6, sent_at: "2026-10-19T05:02:11.250+00:00", fill_source: "BID", reading: 32.5, bid: 32.4, ask: 32.6 }),
  ],
};
/** An exit fired before the record existed (earlier this week): only what its row and its legs hold. */
const CLOSED_OLD = {
  ...CLOSED_RECORDED, key: "exit-38", fired_value: -2210, net_pnl: -2301.2, gross: -2235, charges: 66.2,
  slippage: { recorded: false, unit: "INR", stop: -1500, first_cross: null, fired: -2210, booked_gross: -2235, charges: 66.2, net: -2301.2,
    market: null, software: null, fill: null, slippage: -801.2, fill_label: "fill model" },
  times: { ...NO_TIMES, fired: "2026-10-16T08:12:53.258+00:00", last_filled: "2026-10-16T08:12:53.990+00:00" },
  closed_at: "2026-10-16T08:12:53.990+00:00",
  legs: CLOSED_RECORDED.legs.map((l) => ({ ...l, trade_id: l.trade_id - 20, sent_at: null, fill_source: null, exit_time: "2026-10-16T08:12:53.990+00:00",
    filled_at: "2026-10-16T08:12:53.990+00:00" })),
};
/** One position of its own, no stop set (stored 0). */
const CLOSED_SINGLE = {
  key: "trade-190", kind: "single", origin: null, mode: "PAPER", title: null, exit_reason: "Exit now", fired_kind: null,
  stop: { measure: "PRICE", set: null, in_force: null, trailed: false, target: null, check: null, spot_symbol: null },
  fired_value: null, net_pnl: 812.4, gross: 850, charges: 37.6,
  slippage: { recorded: false, unit: null, stop: null, first_cross: null, fired: null, booked_gross: 850, charges: 37.6, net: 812.4,
    market: null, software: null, fill: null, slippage: null, fill_label: "fill model" },
  times: { ...NO_TIMES, last_filled: "2026-10-19T04:40:00+00:00" }, closed_at: "2026-10-19T04:40:00+00:00",
  legs: [closedLeg({ trade_id: 190, symbol: "HDFCBANK", direction: "LONG", quantity: 50, lot_size: null, entry_price: 1650, exit_price: 1667,
    gross: 850, charges: 37.6, pnl: 812.4, exit_reason: "Exit now", exit_time: "2026-10-19T04:40:00+00:00", filled_at: "2026-10-19T04:40:00+00:00" })],
};

function closedOf(period: string) {
  const cards = period === "none" ? [] : period === "today" ? [CLOSED_RECORDED, CLOSED_SINGLE] : [CLOSED_RECORDED, CLOSED_SINGLE, CLOSED_OLD];
  return { period, since: null, capped: false, cards };
}
