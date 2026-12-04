// Owner 4 Dec ("Smjle nahi, and make it attractive and colourfull, dynamic pay off"): the Terminal's live payoff.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { PositionsPayoff } from "../fno/api";
import type { PosLeg } from "../fno/positionInsights";
import panelSource from "./PanelsV2.tsx?raw";
import { LivePayoffViewV2 } from "./PayoffLiveV2";
import { dayLabel, daysLeft, payoffAsk, zones, zoneText } from "./payoffLive";

const EXPIRY = "2026-12-08";
const prices = Array.from({ length: 241 }, (_, i) => 23900 + i * 14);
// A put credit spread: the most loss below 25,400, the most profit above 25,600, breakeven at 25,554.
const expiryCurve = prices.map((x) => Math.max(-33897.5, Math.min(14852.5, (x - 25554.3) * 300)));
const out = (marked: boolean): Extract<PositionsPayoff, { ok: true }> => ({
  prices, at_expiry: expiryCurve, today: expiryCurve.map((v) => v * 0.6 + 2000), on_date: expiryCurve.map((v) => v * 0.6 + 2000),
  days_forward: 0, iv_shift: 0, single_expiry: true,
  extremes: { max_profit: 14852.5, max_loss: -33897.5, unbounded_profit: false, unbounded_loss: false }, profitable: [[25554.3, null]], breakevens: [25554.3],
  summary: { expiry: EXPIRY, t_years: 0.01, sigma: 0.15, pop: 0.6, expected_move: 300, expected_pnl: 100,
    greeks: { delta: 1, gamma: 0, theta: 1, vega: 1, rho: 1 }, method: "", model: "bs" },
  legs: [], disclaimer: "Model estimates.", net_premium: 14852.5, reward_to_risk: 0.4,
  margin: { value: null, estimated: true, basis: "", note: "" },
  costs: { to_open: { stt: 0, exch: 0, sebi: 0, stamp: 0, brokerage: 0, tax: 0, total: 0, other: 0 }, round_trip: 0, brokerage_per_order: 0, orders: 2, as_of: "", note: "" },
  ok: true, errors: [], marked,
  open: [{ trade_id: 1, label: "NIFTY 8 DEC 25700 PE", side: "SELL", lots: 4, price: 120 }, { trade_id: 2, label: "NIFTY 8 DEC 25400 PE", side: "BUY", lots: 4, price: 40 }],
  open_legs: [
    { id: "open-1", direction: "SELL", option_type: "PE", strike: 25700, premium: 120, lots: 4, lot_size: 75, expiry: EXPIRY, iv: null },
    { id: "open-2", direction: "BUY", option_type: "PE", strike: 25400, premium: 40, lots: 4, lot_size: 75, expiry: EXPIRY, iv: null },
  ],
});
const NOW = new Date("2026-12-04T09:45:00Z");

const leg = (symbol: string): PosLeg => ({ id: 1, label: symbol, symbol, exchange: "NFO", underlying: "NIFTY", spotSymbol: "NIFTY 50", spotExchange: "NSE",
  expiry: EXPIRY, strike: 25700, right: "PE", side: "SELL", units: 300, lotSize: 75, entry: 120, ltp: null, exitLevel: null, profitLevel: null });

describe("the live payoff's pure parts", () => {
  it("asks with his live prices by trading symbol and the day he looks at", () => {
    expect(payoffAsk("NIFTY", EXPIRY, [leg("NIFTY25D0825700PE")], 25741.5, { NIFTY25D0825700PE: 84.5 }, 2)).toEqual({
      underlying: "NIFTY", expiry: EXPIRY, spot: 25741.5, marks: { NIFTY25D0825700PE: 84.5 }, days_forward: 2 });
    expect(payoffAsk("NIFTY", EXPIRY, [leg("X")], 25741.5, null, 0)?.marks).toEqual({});
    expect(payoffAsk("NIFTY", null, [leg("X")], 25741.5, null, 0)).toBeNull();
    expect(payoffAsk("NIFTY", EXPIRY, [], 25741.5, null, 0)).toBeNull();
    expect(payoffAsk("NIFTY", EXPIRY, [leg("X")], null, null, 0)).toBeNull();
  });

  it("counts the days to the expiry's close and names the day", () => {
    expect(daysLeft(EXPIRY, NOW)).toBe(4);
    expect(daysLeft("2026-12-04", NOW)).toBe(0);
    expect(daysLeft("2026-12-01", NOW)).toBe(0);
    expect(dayLabel(0, NOW)).toBe("Today");
    expect(dayLabel(2, NOW)).toBe("In 2 days · 6 Dec");
  });

  it("splits the expiry payoff into a loss zone and a profit zone at the breakeven", () => {
    const z = zones(prices, expiryCurve);
    expect(z.map((x) => x.profit)).toEqual([false, true]);
    expect(z[0].to).toBeCloseTo(25554.3, 0);
    expect(z.map(zoneText)).toEqual(["Below 25,554", "Above 25,554"]);
    expect(zoneText({ from: 25000, to: 25500, profit: true })).toBe("25,000 – 25,500");
    expect(zones(prices, null)).toEqual([]);
  });
});

describe("the live payoff panel", () => {
  it("shows the numbers first in colour, the zones, the canvas and the day slider", () => {
    const html = renderToStaticMarkup(<LivePayoffViewV2 out={out(true)} spot={25741.5} underlying="NIFTY" expiry={EXPIRY} days={0} max={4} onDays={() => undefined} now={NOW} />);
    expect(html).toContain('data-payoff-card="now"');
    expect(html).toMatch(/data-payoff-card="max-profit" class="[^"]*bg-up-tint/);
    expect(html).toMatch(/data-payoff-card="max-loss" class="[^"]*bg-down-tint/);
    expect(html).toContain("25,554");
    expect(html).toContain('data-zone="loss"');
    expect(html).toContain('data-zone="profit"');
    expect(html).toContain("Below 25,554");
    expect(html).toContain("Above 25,554");
    expect(html).toContain('data-testid="curve-expiry"');
    expect(html).toContain('data-testid="strike-mark"');
    expect(html).not.toContain('data-testid="strike-handle"');            // his own positions: the strikes never move
    expect(html).not.toContain("Drag a strike");
    expect(html).toContain('type="range"');
    expect(html).not.toContain('data-payoff="unmarked"');
  });

  it("without every live price: no P&L-now card, and it says the line uses the entry prices", () => {
    const html = renderToStaticMarkup(<LivePayoffViewV2 out={out(false)} spot={25741.5} underlying="NIFTY" expiry={EXPIRY} days={0} max={0} onDays={() => undefined} now={NOW} />);
    expect(html).not.toContain('data-payoff-card="now"');
    expect(html).toContain('data-payoff="unmarked"');
    expect(html).not.toContain('type="range"');                           // expiry day: no later day to show
  });

  it("the Terminal's Payoff panel puts his positions on the live payoff, the basket comparison below", () => {
    expect(panelSource).toContain("<LivePayoffV2 ");
    expect(panelSource).toContain("Compare with your basket");
  });
});
