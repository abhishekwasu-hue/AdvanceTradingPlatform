import { expect, test, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { api, madeUpBars, mockCharts } from "./chartsMocks";
import { mockApi } from "./mockApi";

/**
 * Owner 8 Dec: the "Vision plan" layer on the v2 Charts page and the Terminal's chart (flag `amw_vision`) - the vision
 * analyst's stored NIFTY plan, display only: area bands, the Invalid / Decides lines, a dashed Next line per plan, and a
 * small strip above the chart ("Vision plan · Not reviewed · <IST time>"). On by default on NIFTY; another symbol or the
 * flag off reads nothing. The AMW A1 layer is off by default now (the bot on, nothing read until turned on).
 * The plan is made up (prices near the made-up bars of e2e/chartsMocks.ts): no real account, price, id or method output.
 * VP_SHOTS (optional): the proof images there (1440 dark, 390 light).
 */

const CONNECTED = [{ broker_name: "upstox", account_label: "primary", token_status: "VALID", token_expires_at: null, last_verified_at: null,
  needs_login: false, oauth_supported: true, oauth_callback_url: null, login_url_supported: false, code_param: null }];
const SHOTS = process.env.VP_SHOTS ?? "";

/** A made-up stored plan (read today, 19 Oct 2026, 08:20 IST: LIVE-CHART (4) shows an older one as "No plan today"). */
export const PLAN = {
  on: true, reason: null, status: "NOT_REVIEWED", approved: false, created_at: "2026-10-19T02:50:00+00:00", mode: "FULL",
  areas: [{ plan: 0, side: "buyer", low: 24_300, high: 24_360 }, { plan: 1, side: "seller", low: 24_760, high: 24_820 }],
  invalidation: 24_180, deciding: 24_600,
  next: [{ plan: 0, price: 24_900 }, { plan: 1, price: 24_050 }],
  plan_inval: [{ plan: 0, price: 24_180 }, { plan: 1, price: 24_880 }],
};

/** Order "terminal waves": a made-up drawing of the 5m chart on the made-up 5m bars - five current-degree labels at the
 * swing highs / lows of the last 80 bars, one larger-degree label, a demand zone from its base candle, a wave line, tags. */
export function madeUpDraw() {
  const bars = madeUpBars("5min");
  const n = bars.length, from = n - 80, seg = 16;
  const labels = [0, 1, 2, 3, 4].map((k) => {
    const part = bars.slice(from + k * seg, from + (k + 1) * seg);
    const high = k % 2 === 0;
    const b = part.reduce((a, c) => ((high ? c.high > a.high : c.low < a.low) ? c : a));
    return { time: b.timestamp, at: high ? "high" : "low", text: String(k + 1), degree: "current", price: high ? b.high : b.low };
  });
  const top = bars.slice(from - 60, from).reduce((a, c) => (c.high > a.high ? c : a));
  const l2 = labels[1], l4 = labels[3];
  return {
    tf: "5m", last_time: bars[n - 1].timestamp,
    labels: [...labels, { time: top.timestamp, at: "high", text: "(3)", degree: "larger", price: top.high, tf: "1h" }],
    lines: [{ t1: l2.time, p1: l2.price, t2: l4.time, p2: l4.price, extend: true, kind: "wave_line", value_at_last_bar: null }],
    zones: [{ kind: "demand", proximal: l4.price + 40, distal: l4.price, from_time: l4.time, role: "demand" }],
    levels: [{ kind: "sl", price: Math.round(l4.price - 60) }, { kind: "t1", price: Math.round(labels[4].price + 150) },
             { kind: "decides", price: Math.round(labels[2].price) }, { kind: "exp_open", price: Math.round(bars[n - 1].close + 35) }],
  };
}

interface Opened { asks: string[]; amwAsks: number; tfs: (string | null)[] }

async function open(page: Page, o: { width: number; theme: "dark" | "light"; vision?: boolean; path?: string; reply?: unknown; terminal?: boolean }): Promise<Opened> {
  const { width, theme, vision = true, path = "/charts?tf=5min", reply = PLAN, terminal = false } = o;
  await page.setViewportSize({ width, height: width < 600 ? 844 : 900 });
  await page.clock.install({ time: new Date("2026-10-19T11:00:00+05:30") });
  await page.addInitScript((t) => {
    try {
      if (sessionStorage.getItem("e2e_seeded")) return;
      sessionStorage.setItem("e2e_seeded", "1");
      localStorage.setItem("atp_appearance", JSON.stringify({ theme: t }));
      localStorage.setItem("atp_install_dismissed", "1");
      localStorage.setItem("atp_page_intro_dismissed:2", JSON.stringify(["charts", "terminal"]));
    } catch { /* storage unavailable */ }
  }, theme);
  await page.route(/fonts\.(googleapis|gstatic)\.com/, (r) => r.abort());
  await mockApi(page, { features: { ui_v2: true, amw_a1_bot: true, amw_vision: vision, ...(terminal ? { terminal: true, paper_account: true } : {}) }, brokers: CONNECTED });
  await mockCharts(page, { market: "closed", prefs: { theme, indicators: { volume: false, rsi: false } } });
  const out: Opened = { asks: [], amwAsks: 0, tfs: [] };
  await page.route(api("/charts/layers/amw-a1"), (r) => { out.amwAsks += 1; return r.fulfill({ json: { on: false, reason: "AMW A1 is off", timeframe: "5m", as_of: null, rsi_period: null, timeframes: [], drawables: [] } }); });
  await page.route(api("/charts/layers/amw-a1/timeframes"), (r) => { out.amwAsks += 1; return r.fulfill({ json: { on: false, timeframes: [], text: "AMW A1 is off" } }); });
  await page.route(api("/charts/layers/vision-plan"), (r) => {
    out.asks.push(new URL(r.request().url()).searchParams.get("symbol") ?? "");
    out.tfs.push(new URL(r.request().url()).searchParams.get("tf"));
    return r.fulfill({ json: reply });
  });
  await page.goto(terminal ? "/terminal" : path);
  await page.addStyleTag({ content: "*, *::before, *::after { font-family: 'DejaVu Sans', sans-serif !important; caret-color: transparent !important; }" });
  await page.waitForLoadState("networkidle");
  await expect(page.locator(".tv-lightweight-charts canvas").first()).toBeVisible();
  return out;
}

async function shot(page: Page, name: string, terminal = false) {
  if (!SHOTS) return;
  mkdirSync(SHOTS, { recursive: true });
  await page.waitForTimeout(500);
  await page.locator(terminal ? "[data-panel-body='chart']" : "[data-page='charts-v2']").first().screenshot({ path: `${SHOTS}/${name}.png` });
}

const noOverflow = async (page: Page) =>
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);

for (const [width, theme] of [[1440, "dark"], [390, "light"]] as const) {
  test(`Vision plan ${width} ${theme}: on by default on NIFTY - the strip above the chart, AMW A1 off`, async ({ page }) => {
    const o = await open(page, { width, theme });
    const strip = page.getByTestId("vision-plan-strip");
    await expect(strip).toBeVisible();
    await expect(strip).toContainText("Vision plan");
    await expect(strip).toContainText("Not reviewed");
    await expect(strip).toContainText("19 Oct, 08:20 IST");
    expect(o.asks.at(-1)).toBe("NIFTY");
    // the strip sits above the chart
    const s = await strip.boundingBox(), c = await page.locator(".tv-lightweight-charts").first().boundingBox();
    expect(s!.y + s!.height).toBeLessThanOrEqual(c!.y + 1);
    expect((await strip.innerText()).toLowerCase()).not.toMatch(/\b(buy|sell|target|stop|full|not_reviewed)\b/);
    // owner 8 Dec: AMW A1 is off by default - no bar, no read
    await expect(page.getByTestId("amw-bar")).toHaveCount(0);
    expect(o.amwAsks).toBe(0);
    await noOverflow(page);
    await shot(page, `after-charts-${width}-${theme}`);
    // Indicators: the switch is on; turning it off removes the strip
    await page.getByRole("button", { name: /^Indicators/ }).click();
    const menu = page.getByRole("dialog", { name: "Indicators" });
    await expect(menu.getByRole("switch", { name: /^AMW A1/ })).toHaveAttribute("aria-checked", "false");
    const item = menu.getByRole("switch", { name: /^Vision plan/ });
    await expect(item).toHaveAttribute("aria-checked", "true");
    await item.scrollIntoViewIfNeeded();
    await shot(page, `after-indicators-${width}-${theme}`);
    await item.click();
    await expect(item).toHaveAttribute("aria-checked", "false");
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("vision-plan-strip")).toHaveCount(0);
  });
}

test("Vision plan: Approved and Broken in plain words; no plan yet says when the next one comes", async ({ page }) => {
  // read today (19 Oct, 08:20 IST): its status as it is
  await open(page, { width: 1440, theme: "dark", reply: { ...PLAN, status: "BROKEN", approved: true } });
  await expect(page.locator("[data-vision-status]")).toHaveText("Broken");
  await page.unroute(api("/charts/layers/vision-plan"));
  await page.route(api("/charts/layers/vision-plan"), (r) => r.fulfill({ json: { on: true, plan: null, reason: "No vision plan yet - the next FULL read runs after the close." } }));
  await page.reload();
  await expect(page.getByTestId("vision-plan-strip")).toContainText("No vision plan yet");
});

test("LIVE-CHART (4): a plan not read today says No plan today with the last read's date, never its old status", async ({ page }) => {
  await open(page, { width: 1440, theme: "dark", reply: { ...PLAN, status: "BROKEN", created_at: "2026-10-16T10:12:00+00:00" } });   // today is 19 Oct
  const strip = page.getByTestId("vision-plan-strip");
  await expect(strip).toContainText("No plan today");
  await expect(strip).toContainText("last 16 Oct, 15:42 IST");
  await expect(strip).not.toContainText("Broken");
});

test("Vision plan: the flag off reads nothing", async ({ page }) => {
  const off = await open(page, { width: 1440, theme: "dark", vision: false });
  await expect(page.getByTestId("vision-plan-strip")).toHaveCount(0);
  expect(off.asks).toHaveLength(0);
});

test("Vision plan: another symbol reads nothing", async ({ page }) => {
  const other = await open(page, { width: 1440, theme: "dark", path: "/charts/RELIANCE?tf=5min" });
  await expect(page.getByTestId("vision-plan-strip")).toHaveCount(0);
  expect(other.asks).toHaveLength(0);
});

for (const [width, theme] of [[1440, "dark"], [390, "light"]] as const) {
  test(`Vision plan on the Terminal chart ${width} ${theme}: the strip above the chart`, async ({ page }) => {
    const o = await open(page, { width, theme, terminal: true });
    const chart = page.locator("[data-panel-body='chart'] [data-charts-embed]").first();
    await chart.scrollIntoViewIfNeeded();
    await expect(chart.getByTestId("vision-plan-strip")).toContainText("Not reviewed");
    expect(o.asks.length).toBeGreaterThan(0);
    await expect(chart.getByTestId("amw-bar")).toHaveCount(0);
    await noOverflow(page);
    await shot(page, `after-terminal-${width}-${theme}`, true);
  });
}

for (const [width, theme] of [[1440, "dark"], [390, "light"]] as const) {
  test(`Vision plan ${width} ${theme}: the read's own drawing on 5m (labels, line, zone, tags)`, async ({ page }) => {
    const o = await open(page, { width, theme, reply: { ...PLAN, draw: madeUpDraw() } });
    await expect(page.getByTestId("vision-plan-strip")).toContainText("Not reviewed");
    expect(o.tfs.at(-1)).toBe("5m");                                   // the chart asks for its own timeframe
    await noOverflow(page);
    await shot(page, `draw-charts-${width}-${theme}`);
  });
  test(`Vision plan on the Terminal chart ${width} ${theme}: the read's own drawing`, async ({ page }) => {
    const o = await open(page, { width, theme, terminal: true, reply: { ...PLAN, draw: madeUpDraw() } });
    const chart = page.locator("[data-panel-body='chart'] [data-charts-embed]").first();
    await chart.scrollIntoViewIfNeeded();
    await expect(chart.getByTestId("vision-plan-strip")).toContainText("Not reviewed");
    expect(o.tfs.some((t) => t !== null)).toBe(true);
    await noOverflow(page);
    await shot(page, `draw-terminal-${width}-${theme}`, true);
  });
}

/** ZONE-LTP (owner 16 Dec, "demand blocks shown above the LTP"): the read's demand zones that lie wholly above the last
 * close (and its supply zones wholly below it) are not drawn; the ones on their own side stay. VP_SHOTS: the proof image. */
export function zoneLtpDraw() {
  const bars = madeUpBars("5min");
  const n = bars.length, close = bars[n - 1].close, from = bars[n - 60].timestamp;
  const z = (kind: "demand" | "supply", lo: number, hi: number) =>
    ({ kind, proximal: kind === "demand" ? hi : lo, distal: kind === "demand" ? lo : hi, from_time: from, role: kind });
  return {
    tf: "5m", last_time: bars[n - 1].timestamp, labels: [], lines: [], levels: [],
    zones: [z("demand", close + 20, close + 35), z("demand", close + 60, close + 75), z("demand", close + 90, close + 105),
            z("demand", close - 70, close - 55), z("supply", close + 50, close + 62), z("supply", close - 110, close - 95),
            // owner 16 Dec: overlapping supply above and more demand below - only the nearest of each side is drawn
            z("supply", close + 58, close + 80), z("supply", close + 75, close + 98), z("demand", close - 160, close - 140),
            z("demand", close - 260, close - 245)],
  };
}

test("ZONE-LTP 1440 dark: no demand zone above the last price, no supply zone below it, the nearest of each side only", async ({ page }) => {
  await open(page, { width: 1440, theme: "dark", reply: { ...PLAN, areas: [], next: [], plan_inval: [], draw: zoneLtpDraw() } });
  await expect(page.getByTestId("vision-plan-strip")).toContainText("Not reviewed");
  await noOverflow(page);
  await shot(page, "zoneltp-charts-1440-dark");
});
