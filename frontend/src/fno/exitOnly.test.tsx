import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";

vi.mock("../api/client", () => ({ request: vi.fn() }));

import { AmwBotBody } from "../amwBot/AmwBotPageV2";
import type { BotPage } from "../amwBot/model";
import deploymentsSource from "../pages/DeploymentsPage.tsx?raw";
import backtestSource from "../pages/BacktestPage.tsx?raw";
import defaultsSource from "../settings/TradingDefaultsV2.tsx?raw";
import previewSource from "../paperbot/ContractPreviewV2.tsx?raw";
import { paperBotRequestWithDefaults } from "../paperbot/model";
import { formPrefill, EMPTY_DEFAULTS, type TradingDefaults } from "../settings/tradingDefaults";
import { readyStrategy, type StrategyInputs } from "./basketModel";
import { setupTrade, type SetupItem } from "./insights";

/**
 * Owner order EXIT-ONLY: no premium floor / ceiling of any kind. No "Premium stop %" field is shown on a single option
 * (deployment, backtest, trading defaults, AMW A1 bot), a saved premium stop % is never sent or prefilled, and a basket's
 * sold leg never gets a stop prefilled from a bot's premium stop % - he types his own. Every number here is made up.
 */
const code = (src: string) => src.replace(/\{\/\*[\s\S]*?\*\/\}/g, "").replace(/\/\/.*$/gm, "");

describe("EXIT-ONLY: no premium stop field", () => {
  it("the deployment, backtest and trading-defaults forms have no premium stop / ceiling input", () => {
    for (const src of [deploymentsSource, backtestSource, defaultsSource]) {
      expect(code(src)).not.toMatch(/premium_stop_pct|setPremiumStop|Premium (stop|ceiling|floor) %/);
    }
    expect(code(previewSource)).not.toContain("\"premium_stop_pct\"");
  });

  it("the AMW A1 bot's option settings show no Premium stop (%)", () => {
    const page = {
      available: true,
      status: { state: "on", reason: "On.", flag_on: true, bot_on: true, engine_installed: true, symbols: ["NIFTY"], needs: [] },
      settings: { on: true, mode: "PAPER", instrument: "OPTION", lots: 1, expiry_rule: null, option_position: null, strike_rule: null,
        strike_offset: null, premium_stop_pct: 30, chart_exit: false },
      choices: { mode: [["PAPER", "Paper"]], instrument: [["OPTION", "Option"]], expiry_rule: [], option_position: [], strike_rule: [] },
      can_edit: true, live_refusal: null, signals: [], trades: [],
    } as unknown as BotPage;
    const html = renderToStaticMarkup(<MemoryRouter><AmwBotBody page={page} failed={false} onSaved={() => {}} /></MemoryRouter>);
    expect(html).toContain("amw-strike_offset");             // the option fields are shown
    expect(html).not.toContain("premium_stop_pct");
    expect(html).not.toContain("Premium stop");
  });

  it("a saved premium stop % default is never sent or prefilled", () => {
    const d: TradingDefaults = { ...EMPTY_DEFAULTS, instrument_kind: "OPTION", option_strategy: "SINGLE", option_position: "BUY", premium_stop_pct: 40 };
    expect(formPrefill(d, false)).not.toHaveProperty("premiumStop");
    const { request, applied } = paperBotRequestWithDefaults("template:F1:2:15m:both:,,,,,,,,,,,", "NIFTY 50",
      { timeframes: ["15m"] }, d, false);
    expect(request).not.toHaveProperty("premium_stop_pct");
    expect(applied.join(" ")).not.toMatch(/premium/i);
  });
});

describe("EXIT-ONLY: no sold-leg stop from a bot's premium stop %", () => {
  const rows = [24300, 24400, 24500].map((strike) => ({
    strike, call: { ltp: 100, iv: 12, bid: 99, ask: 101 }, put: { ltp: 150, iv: 12, bid: 149, ask: 151 },
  }));

  it("a ready strategy's sold leg starts with no stop even when a stop % is set", () => {
    const inputs = { underlying: "NIFTY", expiry: "2031-11-04", rows, around: 24500, settings: { width_steps: 2, lots: 1, stop_pct: 50 } } as unknown as StrategyInputs;
    const legs = readyStrategy("Bull put spread", inputs).legs;
    expect(legs.length).toBe(2);
    expect(legs.every((l) => (l.stopLoss ?? null) === null)).toBe(true);
  });

  it("Trade this setup opens the basket with no sold-leg stop from the deployment's stop %", () => {
    const item = {
      id: 1, settings: "made-up", expiry: "2031-11-04", note: null, lots: 1, stop_pct: 50,
      legs: [{ label: "Main strike", right: "PE", strike: 24500, ratio: 1, role: "short" }, { label: "Wing", right: "PE", strike: 24300, ratio: 1, role: "long" }],
    } as unknown as SetupItem;
    const t = setupTrade(item, "NIFTY", "2031-11-04", rows as never);
    expect(t.kind).toBe("basket");
    if (t.kind !== "basket") return;
    expect(t.legs.every((l) => l.stopLoss === null)).toBe(true);
    expect(t.stopsToSet).toBe(1);
  });
});
