import { expect, test, type Locator, type Page, type Route } from "@playwright/test";
import { readFileSync } from "node:fs";
import { api, madeUpBars, mockCharts } from "./chartsMocks";
import { mockApi } from "./mockApi";

/**
 * Owner order LIVE-CHART (docs/owner-orders/ATP_ORDER_LIVE_CHART.md, build items 1-3), on made-up answers only (no real
 * account, price or id):
 * - the Terminal's chart and the Charts page never wait silently: a candle read with no answer shows the reason in plain
 *   words with Try again after CANDLE_WAIT_MS (10 s); a refused read (409, no broker session) shows the server's reason;
 * - the chart's chip: "Delayed <age>" while the price is polled, "Live" while the live stream carries the symbol, and
 *   "Delayed <age>" once that stream goes quiet;
 * - the live stream's ticks move the forming 5m candle and open the next one at 11:00 IST.
 * LIVECHART_SHOTS=<dir>: also writes the proof screenshots (phone 360 px at deviceScaleFactor 2, desktop 1440) and the
 * frames of the tick-by-tick recording (`frame-NN.png`); no baseline is kept.
 */

const SHOTS = process.env.LIVECHART_SHOTS;
const DATA = JSON.parse(readFileSync(new URL("./fixtures/option_chain_v2.json", import.meta.url), "utf8")) as { expiries: unknown; live: Record<string, unknown> };
const CONNECTED = [{ broker_name: "upstox", account_label: "primary", token_status: "VALID", token_expires_at: null, last_verified_at: null,
  needs_login: false, oauth_supported: true, oauth_callback_url: null, login_url_supported: false, code_param: null }];
const STATUS = {
  today: { mtm: 0, booked: 0, note: "" }, open: { count: 0, priced: 0, mtm: 0, as_of: "2026-10-27T05:00:00Z" },
  funds: { balance: 1_000_000, available: 1_000_000, source: "practice", note: "" }, margin: { used: 0, estimated: true, not_estimated: 0, note: "" },
  mode: { mode: "PAPER", live_allowed: false, message: "Practice mode: no real order is sent and no money moves." },
  feed: { state: "live", message: "Live prices from Upstox.", broker_name: "Upstox" },
  kill_switch: { engaged: false, scope: null, message: "New orders are allowed." }, as_of: "2026-10-27T05:00:00Z",
};
const HUB = { state: "live", broker: "upstox", broker_name: "Upstox", account_label: "primary", message: "Live prices from Upstox.",
  since: "2026-10-19T05:30:00+00:00", retry_seconds: null };
const NO_SESSION = "Broker 'upstox' has no valid session token today. Log in to it on the Broker page.";
const WAIT_TEXT = "Prices are delayed: your broker has not sent them in 10 seconds. Try again in a moment.";

interface Setup {
  path?: string;
  /** "hang": candle reads get no answer until `release()`; "refused": a 409 with the server's reason. */
  candles?: "ok" | "hang" | "refused";
  /** The live stream with the push on: each connection sends `ready` and the next of these ticks (ltp, IST time). */
  ticks?: { ltp: number; at: string }[];
  time?: string;
  timeframe?: string;
  pause?: boolean;   // time moves only with page.clock.runFor (a slow runner cannot pass the 10 s by itself)
}

async function open(page: Page, theme: "light" | "dark", setup: Setup = {}) {
  const { path = "/charts/NIFTY%2050", candles = "ok", ticks, time = "2026-10-19T11:00:00+05:30", timeframe = "15min", pause = false } = setup;
  await page.clock.install({ time: new Date(time) });
  if (pause) await page.clock.pauseAt(new Date(Date.parse(time) + 1));
  await page.addInitScript(([t, tf]) => {
    try {
      localStorage.setItem("atp_appearance", JSON.stringify({ theme: t }));
      localStorage.setItem("atp_install_dismissed", "1");
      localStorage.setItem("atp_page_intro_dismissed:2", JSON.stringify(["terminal", "charts"]));
      localStorage.setItem("atp_chart_embed_hint:1", "seen");
      localStorage.setItem("atp_charts_view:2", JSON.stringify({ timeframe: tf, type: "candles", overlays: [], layers: [] }));
    } catch { /* storage unavailable */ }
  }, [theme, timeframe] as const);
  await page.route(/fonts\.(googleapis|gstatic)\.com/, (r) => r.abort());
  const push = ticks ? { live_push: true, data_hub: true } : {};
  await mockApi(page, { features: { ui_v2: true, terminal: true, paper_account: true, ...push }, brokers: CONNECTED });
  const calls = await mockCharts(page);
  await page.route(api("/terminal/status$"), (r) => r.fulfill({ json: STATUS }));
  await page.route(api("/positions\\?mine=true$"), (r) => r.fulfill({ json: [] }));
  await page.route(api("/orders\\?mine=true"), (r) => r.fulfill({ json: [] }));
  await page.route(api("/market/strip$"), (r) => r.fulfill({ json: { indices: [{ key: "NIFTY 50", label: "NIFTY 50", ltp: 24420, prev_close: 24400 }] } }));
  await page.route(/\/api(?:\/v1)?\/option-chain\/([^/]+)\/(expiries|live)/, (route) => (
    new URL(route.request().url()).pathname.endsWith("/expiries") ? route.fulfill({ json: DATA.expiries }) : route.fulfill({ json: { ...DATA.live, market_open: true } })));
  await page.route(api("/option-chain/analyses"), (r) => r.fulfill({ status: 404, json: { detail: "Not found" } }));
  await page.route(api("/paper/fno/"), (r) => r.fulfill({ json: [] }));
  await page.route(api("/trading/incomplete$"), (r) => r.fulfill({ json: { items: [], as_of: "2026-10-27T05:00:00Z" } }));
  const held: Route[] = [];
  let mode = candles;
  await page.route(api("/market-data/candles$"), (r) => {
    if (mode === "hang") { held.push(r); return undefined; }
    if (mode === "refused") return r.fulfill({ status: 409, json: { detail: NO_SESSION } });
    return r.fallback();
  });
  let sent = 0;
  if (ticks) {
    await page.route(/\/live\/hub$/, (r) => r.fulfill({ json: { status: HUB } }));
    await page.route(/\/live\/ticks$/, (r) => r.fulfill({ json: { accepted: 1, streamed: 1, status: HUB } }));
    await page.route(/\/live\/stream/, (r) => {
      const t = ticks[Math.min(sent, ticks.length - 1)];
      const fresh = sent < ticks.length;
      sent += 1;
      const body = [
        `event: ready\ndata: ${JSON.stringify({ retry_ms: 2000, push: { stale_after_s: 10, beat_s: 15, bar_settle_s: 1 } })}\n\n`,
        fresh ? `event: ticks\ndata: ${JSON.stringify({ items: [{ symbol: "NIFTY 50", exchange: "NSE", ltp: t.ltp, ts: new Date(t.at).toISOString() }] })}\n\n` : "",
      ].join("");
      return r.fulfill({ status: 200, headers: { "content-type": "text/event-stream" }, body });
    });
  }
  await page.goto(path);
  await page.addStyleTag({ content: "*, *::before, *::after { font-family: 'DejaVu Sans', sans-serif !important; caret-color: transparent !important; animation: none !important; }" });
  return {
    calls, held, ticksSent: () => sent,
    release: async () => { mode = "ok"; for (const r of held.splice(0)) await r.fallback(); },
    refuseNoMore: () => { mode = "ok"; },
  };
}

const chip = (scope: Locator) => scope.locator("[data-live-chip]");
const terminalChart = (page: Page) => page.locator("[data-panel-body='chart'] [data-embedded-chart]").first();
const chartsChart = (page: Page) => page.locator("[data-page='charts-v2'] section[aria-label^='Chart of']").first();

async function shot(target: Page | Locator, name: string) {
  if (SHOTS) await target.screenshot({ path: `${SHOTS}/${name}.png`, animations: "disabled" });
}

test.describe("LIVE-CHART 1440", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("Terminal: a candle read with no answer shows the reason with Try again after 10 s, never Loading for ever", async ({ page }) => {
    const s = await open(page, "dark", { path: "/terminal", candles: "hang", pause: true });
    const chart = terminalChart(page);
    await expect(chart).toBeVisible();
    await expect.poll(() => s.held.length).toBeGreaterThan(0);            // the docked chart is running: it asked
    await expect(chart.getByText("Loading prices…")).toBeVisible();
    await page.clock.runFor(9_000);
    await expect(chart.getByText("Loading prices…")).toBeVisible();
    await page.clock.runFor(1_500);
    await expect(chart.getByText(WAIT_TEXT)).toBeVisible();
    await expect(chart.getByText("Loading prices…")).toHaveCount(0);
    await page.mouse.move(0, 0);
    await shot(page, "terminal-delayed-reason-1440");
    const asked = s.held.length;
    await chart.getByRole("button", { name: "Try again" }).click();         // a new read goes out at once
    await expect.poll(() => s.held.length).toBeGreaterThan(asked);
    await s.release();                                                       // the broker answers: the chart shows
    await expect(chart.getByText(WAIT_TEXT)).toHaveCount(0);
    await expect(chart.locator(".tv-lightweight-charts canvas").first()).toBeVisible();
    await expect(chart.getByText("Loading prices…")).toHaveCount(0);
  });

  test("Charts page: no broker session - the server's reason with Try again; Try again loads the chart", async ({ page }) => {
    const s = await open(page, "light", { candles: "refused" });
    const chart = chartsChart(page);
    await expect(chart.getByText(NO_SESSION)).toBeVisible();
    await expect(chart.getByText("Loading prices…")).toHaveCount(0);
    await page.mouse.move(0, 0);
    await shot(page, "charts-no-session-1440");
    s.refuseNoMore();
    await chart.getByRole("button", { name: "Try again" }).click();
    await expect(chart.getByText(NO_SESSION)).toHaveCount(0);
    await expect(chip(chart)).toBeVisible();
  });

  test("Charts page without the live stream: the polled price reads Delayed with its age", async ({ page }) => {
    await open(page, "light");
    const chart = chartsChart(page);
    await expect(chip(chart)).toHaveText("Delayed 2 s");
    await expect(chip(chart)).toHaveAttribute("data-live-chip", "delayed");
    await expect(chip(chart)).toHaveAttribute("title", /the price is read every 3 s/);
  });

  test("live stream: Live while ticks come; Delayed with the tick's age once the stream goes quiet", async ({ page }) => {
    const ticks = [{ ltp: 24_431.5, at: "2026-10-19T10:59:41+05:30" }];
    const s = await open(page, "dark", { ticks, time: "2026-10-19T10:59:40+05:30", timeframe: "5min" });
    const chart = chartsChart(page);
    await expect(chip(chart)).toHaveText("Live");
    await page.mouse.move(0, 0);
    await shot(page, "charts-live-1440");
    expect(s.ticksSent()).toBeGreaterThan(0);
    await page.clock.runFor(14_000);                                          // the stream says nothing new
    await expect(chip(chart)).toHaveText(/^Delayed 1\d s$/);
    await expect(chip(chart)).toHaveAttribute("data-live-chip", "delayed");
  });
});

test.describe("LIVE-CHART phone 360", () => {
  test.use({ viewport: { width: 360, height: 780 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true });

  test("the reason and the Delayed chip fit a phone", async ({ page }) => {
    const s = await open(page, "light", { candles: "refused" });
    const chart = chartsChart(page);
    await expect(chart.getByText(NO_SESSION)).toBeVisible();
    await expect(chart.getByRole("button", { name: "Try again" })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
    await shot(page, "charts-no-session-360");
    s.refuseNoMore();
    await chart.getByRole("button", { name: "Try again" }).click();
    await expect(chip(chart)).toHaveText("Delayed 2 s");
    await shot(page, "charts-delayed-chip-360");
  });

  test("the live chip on a phone", async ({ page }) => {
    await open(page, "dark", { ticks: [{ ltp: 24_431.5, at: "2026-10-19T10:59:41+05:30" }], time: "2026-10-19T10:59:40+05:30", timeframe: "5min" });
    const chart = chartsChart(page);
    await expect(chip(chart)).toHaveText("Live");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
    await shot(page, "charts-live-360");
  });
});

test.describe("LIVE-CHART recording", () => {
  test.use({ viewport: { width: 1000, height: 640 } });
  test.skip(!SHOTS, "frames for the proof only (LIVECHART_SHOTS)");

  test("ticks move the forming 5m candle, then open the 11:00 candle on the boundary", async ({ page }) => {
    const last = madeUpBars("5min").at(-1)!;
    const c = last.close;
    const path = [0, 6, 14, 9, 22, 30, 18, 12, -4, -10, 3, 16, 28, 35, 31, 40];
    const start = Date.parse("2026-10-19T10:59:40+05:30");
    const ticks = path.map((d, i) => ({ ltp: Math.round((c + d) * 20) / 20, at: new Date(start + 2_000 * (i + 1)).toISOString() }));
    await open(page, "dark", { ticks, time: "2026-10-19T10:59:40+05:30", timeframe: "5min" });
    const chart = chartsChart(page);
    await expect(chip(chart)).toHaveText("Live");
    // zoom in on the newest candles (the wheel over the plot, near its right edge), so the forming candle is large
    const plot = (await chart.locator(".tv-lightweight-charts").first().boundingBox())!;
    await page.mouse.move(plot.x + plot.width * 0.85, plot.y + plot.height * 0.4);
    for (let k = 0; k < 8; k += 1) await page.mouse.wheel(0, -300);
    const latest = chart.getByRole("button", { name: /Latest/ });
    if (await latest.count()) await latest.first().click();                  // back to the newest bar
    await page.mouse.move(0, 0);
    for (let i = 0; i < ticks.length; i += 1) {
      await page.clock.runFor(2_000);                                         // the stream reconnects: the next tick
      await page.waitForTimeout(150);
      await chart.screenshot({ path: `${SHOTS}/frame-${String(i).padStart(2, "0")}.png`, animations: "disabled" });
    }
  });
});
