import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { mockCharts } from "./chartsMocks";
import { F, api, mockDashboard } from "./dashboardMocks";
import { mockApi } from "./mockApi";

/**
 * PNL-MODE (owner 3 Dec, "Pnl creates confusion"): on made-up figures only, the day's Paper and Live money stand on their
 * own rows - Today's P&L and the Booked-today tile on the Today page, "Paper today" beside "Live today" in the Terminal -
 * never added into one sum. PNL_SHOTS=<dir>: also writes the 390 dark screenshots (PNL_PHASE before / after).
 */

const SHOTS = process.env.PNL_SHOTS;
const PHASE = process.env.PNL_PHASE ?? "after";
const BOTH = { PAPER: 20938.54, LIVE: -10365.31 };
const EXPOSURE = { ...(F.exposure as object), open_positions: 0, unrealised_pnl: 0, realised_today: 10573.23, by_symbol: [],
  priced_symbols: [], by_mode: {}, realised_today_by_mode: BOTH, unrealised_by_mode: {} };
const STATUS = {
  today: { mtm: 20938.54, booked: 20938.54, note: "" }, open: { count: 0, priced: 0, mtm: 0, as_of: "2026-10-27T05:00:00Z" },
  live_today: { mtm: -10365.31, booked: -10365.31, open: 0, note: "" },
  funds: { balance: 975600, available: 975600, source: "practice", note: "" }, margin: { used: 0, estimated: true, not_estimated: 0, note: "" },
  mode: { mode: "PAPER", live_allowed: true, message: "" },
  feed: { state: "live", message: "Live prices from Upstox.", broker_name: "Upstox" },
  kill_switch: { engaged: false, scope: null, message: "New orders are allowed." }, as_of: "2026-10-27T05:00:00Z",
};
const DATA = JSON.parse(readFileSync(new URL("./fixtures/option_chain_v2.json", import.meta.url), "utf8")) as { expiries: unknown; live: Record<string, unknown> };

async function setup(page: Page) {
  await page.clock.install({ time: new Date("2026-10-19T17:21:00+05:30") });
  await page.addInitScript(() => {
    try {
      localStorage.setItem("atp_appearance", JSON.stringify({ theme: "dark" }));
      localStorage.setItem("atp_install_dismissed", "1");
    } catch { /* storage unavailable */ }
  });
  await page.route(/fonts\.(googleapis|gstatic)\.com/, (r) => r.abort());
}

async function shot(page: Page, name: string) {
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/${PHASE}-${name}-390.png`, animations: "disabled" });
}

test.describe("PNL-MODE 390", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("Today page: Paper and Live on their own rows, no combined total", async ({ page }) => {
    await setup(page);
    await mockApi(page, { features: F.features as Record<string, boolean>, brokers: F.token_status as unknown[] });
    await mockDashboard(page, { state: "connected", me: true });
    await page.route(api("/portfolio/exposure"), (r) => r.fulfill({ json: EXPOSURE }));
    await page.goto("/");
    await page.waitForLoadState("networkidle");
    const pnl = page.locator("[data-block='strip'] [data-pnl]");
    await shot(page, "today");
    if (PHASE === "before") return;
    await expect(pnl.locator("[data-pnl-mode='Paper']")).toContainText("20,939");
    await expect(pnl.locator("[data-pnl-mode='Live']")).toContainText("10,365");
    await expect(pnl).not.toContainText("10,573");
    const box = (await pnl.boundingBox())!;
    expect(box.x + box.width).toBeLessThanOrEqual(390);
  });

  test("Terminal: Paper today beside Live today", async ({ page }) => {
    await setup(page);
    await mockApi(page, { features: { ui_v2: true, terminal: true, paper_account: true, watchlists: true }, brokers: F.token_status as unknown[] });
    await mockCharts(page);
    await page.route(api("/terminal/status$"), (r) => r.fulfill({ json: STATUS }));
    await page.route(api("/positions\\?mine=true$"), (r) => r.fulfill({ json: [] }));
    await page.route(api("/orders\\?mine=true"), (r) => r.fulfill({ json: [] }));
    await page.route(/\/api(?:\/v1)?\/option-chain\/([^/]+)\/(expiries|live)/, (route) => (
      new URL(route.request().url()).pathname.endsWith("/expiries") ? route.fulfill({ json: DATA.expiries }) : route.fulfill({ json: { ...DATA.live, market_open: false } })));
    await page.route(api("/option-chain/analyses"), (r) => r.fulfill({ status: 404, json: { detail: "Not found" } }));
    await page.route(api("/paper/fno/"), (r) => r.fulfill({ json: [] }));
    await page.route(api("/trading/incomplete$"), (r) => r.fulfill({ json: { items: [], as_of: "2026-10-27T05:00:00Z" } }));
    await page.goto("/terminal");
    await page.waitForLoadState("networkidle");
    await shot(page, "terminal");
    if (PHASE === "before") return;
    const bar = page.locator("[data-block='terminal-status']");
    await expect(bar.locator("[data-status='today']")).toContainText("Paper today");
    await expect(bar.locator("[data-status='live-today']")).toContainText("10,365");
  });
});
