import { expect, test, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { api, madeUpBars, mockCharts } from "./chartsMocks";
import { mockApi } from "./mockApi";

/**
 * AMW-BOT B3 / B4: the "AMW A1" strategy layer on the v2 Charts page (flag `amw_a1_bot`).
 * - On by default where the bot is on: the page reads `/charts/layers/amw-a1` for the chart's timeframe and draws the
 *   answer; the sub-toggles sit under the chart. The bot off: no read, no bar.
 * - The drawables are a made-up fixture built from the same made-up bars the chart shows (e2e/chartsMocks.ts), so every
 *   shape sits on the candles on screen. No real account, price, id or method output.
 * - Proof images (before / after, phone 390 dark and desktop 1440 light) are written only with AMW_PROOF_DIR set; no
 *   baselines are kept.
 */

const CONNECTED = [{ broker_name: "upstox", account_label: "primary", token_status: "VALID", token_expires_at: null, last_verified_at: null,
  needs_login: false, oauth_supported: true, oauth_callback_url: null, login_url_supported: false, code_param: null }];
const PROOF_DIR = process.env.AMW_PROOF_DIR ?? "";
const STEP_MS = 300_000;

type P = { at: string; price: number };
const close = (iso: string, k = 1) => new Date(Date.parse(iso) + k * STEP_MS).toISOString();

/** Made-up drawables on the made-up 5m bars: turning points of the walk joined as a count, levels from its last leg. */
export function fixture() {
  const bars = madeUpBars("5min");
  const last = bars.length - 1;
  const turns: { i: number; price: number; high: boolean }[] = [];
  for (let i = 4; i <= last - 4; i++) {
    const win = bars.slice(i - 4, i + 5);
    if (bars[i].high === Math.max(...win.map((b) => b.high))) turns.push({ i, price: bars[i].high, high: true });
    else if (bars[i].low === Math.min(...win.map((b) => b.low))) turns.push({ i, price: bars[i].low, high: false });
  }
  const alt: typeof turns = [];
  for (const t of turns) { if (alt.length && alt[alt.length - 1].high === t.high) { if ((t.high ? t.price > alt[alt.length - 1].price : t.price < alt[alt.length - 1].price)) alt[alt.length - 1] = t; } else alt.push(t); }
  const pick = alt.slice(-6);
  const pt = (t: { i: number; price: number }): P => ({ at: close(bars[t.i].timestamp), price: Math.round(t.price * 100) / 100 });
  const a = pick[pick.length - 2], b = pick[pick.length - 1];
  const leg = b.price - a.price;
  const projected: P = { at: close(bars[last].timestamp, 12), price: Math.round((b.price - leg * 0.618) * 100) / 100 };
  const lows = pick.filter((t) => !t.high), highs = pick.filter((t) => t.high);
  const D = (d: Record<string, unknown>) => ({ timeframe: "5m", style: "solid", light_from: null, label: null, ...d });
  const labels = ["1", "2", "3", "4", "5"];
  return {
    schema: "amw-a1-layer/1", on: true, reason: null, timeframe: "5m", as_of: close(bars[last - 1].timestamp), rsi_period: 9,
    timeframes: ["1h", "15m", "5m"],
    drawables: [
      D({ concept: "wave", kind: "polyline", points: [...pick.map(pt), projected], light_from: pick.length - 1, label: "?" }),
      ...pick.slice(1).map((t, n) => D({ concept: "wave", kind: "label", points: [pt(t)], label: labels[n] ?? "" })),
      D({ concept: "wave_alt", kind: "polyline", style: "light", points: [pt(pick[0]), pt(pick[3]), pt(pick[5])], label: "(a)?" }),
      ...[0.382, 0.5, 0.618].map((r) => {
        const lv = Math.round((b.price - leg * r) * 100) / 100;
        return D({ concept: "fib", kind: "level", style: "dashed", label: String(r), points: [{ at: pt(a).at, price: lv }, { at: projected.at, price: lv }] });
      }),
      D({ concept: "channel", kind: "line", points: [pt(lows[0]), pt(lows[lows.length - 1])] }),
      D({ concept: "channel", kind: "line", style: "dashed", points: [pt(highs[0]), pt(highs[highs.length - 1])] }),
      D({ concept: "zone_demand", kind: "box", points: [{ at: pt(lows[lows.length - 1]).at, price: lows[lows.length - 1].price },
        { at: close(bars[last].timestamp), price: lows[lows.length - 1].price + 25 }] }),
      D({ concept: "zone_supply", kind: "box", points: [{ at: pt(highs[0]).at, price: highs[0].price - 25 }, { at: pt(pick[pick.length - 2]).at, price: highs[0].price }] }),
      D({ concept: "structure", kind: "label", label: "BOS", points: [pt(pick[2])] }),
      D({ concept: "setup", kind: "level", style: "dashed", points: [pt(b), { at: projected.at, price: b.price }] }),
      D({ concept: "triangle", kind: "level", style: "dashed", label: "Thrust", points: [{ at: close(bars[last].timestamp), price: projected.price - 40 }, { at: projected.at, price: projected.price - 40 }] }),
      D({ concept: "trade_entry", kind: "level", points: [{ at: pt(b).at, price: b.price - leg * 0.25 }, { at: projected.at, price: b.price - leg * 0.25 }] }),
      D({ concept: "trade_stop", kind: "level", style: "dashed", points: [{ at: pt(b).at, price: b.price + 20 }, { at: projected.at, price: b.price + 20 }] }),
      D({ concept: "trade_target", kind: "level", style: "dashed", points: [{ at: pt(b).at, price: a.price }, { at: projected.at, price: a.price }] }),
      D({ concept: "divergence", kind: "line", points: [pt(lows[lows.length - 2]), pt(lows[lows.length - 1])] }),
    ],
  };
}

async function open(page: Page, width: number, theme: "dark" | "light", bot: boolean) {
  await page.setViewportSize({ width, height: width < 600 ? 844 : 900 });
  await page.clock.install({ time: new Date("2026-10-19T11:00:00+05:30") });
  await page.addInitScript((t) => {
    try {
      if (sessionStorage.getItem("e2e_seeded")) return;
      sessionStorage.setItem("e2e_seeded", "1");
      localStorage.setItem("atp_appearance", JSON.stringify({ theme: t }));
      localStorage.setItem("atp_install_dismissed", "1");
      localStorage.setItem("atp_page_intro_dismissed:2", JSON.stringify(["charts"]));
    } catch { /* storage unavailable */ }
  }, theme);
  await page.route(/fonts\.(googleapis|gstatic)\.com/, (r) => r.abort());
  await mockApi(page, { features: { ui_v2: true, amw_a1_bot: bot }, brokers: CONNECTED });
  await mockCharts(page, { market: "closed", prefs: { theme, indicators: { volume: false, rsi: false } } });
  const asks: URLSearchParams[] = [];
  await page.route(api("/charts/layers/amw-a1"), (r) => {
    asks.push(new URL(r.request().url()).searchParams);
    return r.fulfill({ json: fixture() });
  });
  await page.route(api("/charts/layers/amw-a1/timeframes"), (r) =>          // registered last: wins over the layer route
    r.fulfill({ json: { on: true, timeframes: ["1h", "15m", "5m"], text: "AMW A1 counts on 1 hour, 15 min and 5 min" } }));
  await page.goto("/charts?tf=5min");
  await page.addStyleTag({ content: "*, *::before, *::after { font-family: 'DejaVu Sans', sans-serif !important; caret-color: transparent !important; }" });
  await page.waitForLoadState("networkidle");
  await expect(page.locator("[data-page='charts-v2'] .tv-lightweight-charts canvas").first()).toBeVisible();
  return asks;
}

async function proof(page: Page, name: string) {
  if (!PROOF_DIR) return;
  mkdirSync(PROOF_DIR, { recursive: true });
  await page.waitForTimeout(400);
  await page.locator("[data-page='charts-v2']").first().screenshot({ path: `${PROOF_DIR}/${name}.png` });
}

for (const [width, theme] of [[390, "dark"], [1440, "light"]] as const) {
  test(`AMW A1 layer ${width} ${theme}: the bot off reads and shows nothing`, async ({ page }) => {
    const asks = await open(page, width, theme, false);
    await expect(page.getByTestId("amw-bar")).toHaveCount(0);
    expect(asks).toHaveLength(0);
    await proof(page, `amw-before-${width}-${theme}`);
  });

  test(`AMW A1 layer ${width} ${theme}: on by default, drawn from the answer, sub-toggles under the chart`, async ({ page }) => {
    const asks = await open(page, width, theme, true);
    const bar = page.getByTestId("amw-bar");
    await expect(bar).toBeVisible();
    expect(asks.at(-1)?.get("timeframe")).toBe("5m");
    await expect(bar.getByRole("heading", { name: "AMW A1" })).toBeVisible();
    await expect(page.getByTestId("amw-rsi")).toHaveText("RSI 9");
    await expect(page.getByTestId("amw-counts")).toHaveText("Counts on 1 hour, 15 min and 5 min");   // owner 5 Dec
    const toggles = bar.locator("[data-amw-toggle]");
    await expect(toggles).toHaveCount(9);
    for (const label of ["Elliott Wave", "Alternate count", "Fibonacci", "Channels", "Triangle thrust", "Setups", "Demand-Supply", "Market structure", "Trade"]) {
      await expect(bar.getByRole("button", { name: label })).toHaveAttribute("aria-pressed", "true");
    }
    // nothing on the page wider than the screen (phone)
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(0);
    const text = (await bar.innerText()).toLowerCase();
    expect(text).not.toMatch(/\b(buy|sell|target|stop|engine|flag)\b/);
    await proof(page, `amw-after-${width}-${theme}`);
    await bar.getByRole("button", { name: "Alternate count" }).click();
    await expect(bar.getByRole("button", { name: "Alternate count" })).toHaveAttribute("aria-pressed", "false");
  });
}

/** Owner 4 Dec ("Terminal chart var pan AMW dakhav"; "every Charts tab feature on the Terminal's chart, as it is"): the
 * Terminal's chart is the Charts page itself, so the same layer, on by default, with the AMW A1 bar under the chart. */
async function openTerminal(page: Page, width: number, theme: "dark" | "light", bot: boolean) {
  await page.setViewportSize({ width, height: width < 600 ? 844 : 900 });
  await page.clock.install({ time: new Date("2026-10-19T11:00:00+05:30") });
  await page.addInitScript((t) => {
    try {
      localStorage.setItem("atp_appearance", JSON.stringify({ theme: t }));
      localStorage.setItem("atp_install_dismissed", "1");
      localStorage.setItem("atp_page_intro_dismissed:2", JSON.stringify(["terminal"]));
    } catch { /* storage unavailable */ }
  }, theme);
  await page.route(/fonts\.(googleapis|gstatic)\.com/, (r) => r.abort());
  await mockApi(page, { features: { ui_v2: true, terminal: true, paper_account: true, amw_a1_bot: bot }, brokers: CONNECTED });
  await mockCharts(page, { market: "closed", prefs: { theme, indicators: { volume: false, rsi: false } } });
  const asks: URLSearchParams[] = [];
  await page.route(api("/charts/layers/amw-a1"), (r) => {
    const q = new URL(r.request().url()).searchParams;
    asks.push(q);
    const tf = q.get("timeframe") ?? "5m";
    const f = fixture();
    return r.fulfill({ json: { ...f, timeframe: tf, timeframes: [...new Set([...f.timeframes, tf])], drawables: f.drawables.map((d) => ({ ...d, timeframe: tf })) } });
  });
  await page.route(api("/charts/layers/amw-a1/timeframes"), (r) =>          // registered last: wins over the layer route
    r.fulfill({ json: { on: true, timeframes: ["1h", "15m", "5m"], text: "AMW A1 counts on 1 hour, 15 min and 5 min" } }));
  await page.goto("/terminal");
  await page.addStyleTag({ content: "*, *::before, *::after { font-family: 'DejaVu Sans', sans-serif !important; caret-color: transparent !important; }" });
  await page.waitForLoadState("networkidle");
  const chart = page.locator("[data-panel-body='chart'] [data-charts-embed]").first();
  await chart.scrollIntoViewIfNeeded();
  await expect(chart.locator(".tv-lightweight-charts canvas").first()).toBeVisible();
  return { asks, chart };
}

async function terminalProof(page: Page, name: string) {
  if (!PROOF_DIR) return;
  mkdirSync(PROOF_DIR, { recursive: true });
  await page.waitForTimeout(400);
  await page.locator("[data-panel-body='chart']").first().screenshot({ path: `${PROOF_DIR}/${name}.png` });
}

for (const [width, theme] of [[390, "dark"], [1440, "light"]] as const) {
  test(`AMW A1 on the Terminal chart ${width} ${theme}: the bot off - nothing`, async ({ page }) => {
    const { asks, chart } = await openTerminal(page, width, theme, false);
    await expect(chart.getByTestId("amw-bar")).toHaveCount(0);
    expect(asks).toHaveLength(0);
    await terminalProof(page, `terminal-amw-before-${width}-${theme}`);
  });

  test(`AMW A1 on the Terminal chart ${width} ${theme}: on by default, the bar under the chart`, async ({ page }) => {
    const { asks, chart } = await openTerminal(page, width, theme, true);
    const bar = chart.getByTestId("amw-bar");
    await expect(bar).toBeVisible();
    expect(asks.length).toBeGreaterThan(0);
    await expect(bar.getByRole("heading", { name: "AMW A1" })).toBeVisible();
    await expect(bar.locator("[data-amw-toggle]")).toHaveCount(9);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(0);
    await terminalProof(page, `terminal-amw-after-${width}-${theme}`);
  });
}
