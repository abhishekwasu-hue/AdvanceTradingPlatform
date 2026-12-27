import { expect, test, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { api, madeUpBars, mockCharts } from "./chartsMocks";
import { mockApi } from "./mockApi";

/**
 * AMW-BOT B3 / B4: the "AMW A1" strategy layer on the v2 Charts page (flag `amw_a1_bot`).
 * - Owner 8 Dec: OFF by default - with the bot on, nothing is read or shown until the trader turns "AMW A1" on in
 *   Indicators (stored as `amw_a1` in his chart view); then the page reads `/charts/layers/amw-a1` for the chart's
 *   timeframe and draws the answer; the sub-toggles sit under the chart. The bot off: no read, no bar.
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

/** AMW P13: the same made-up answer with the engine's reading of the chart (a made-up count on the walk's turning points). */
export function withReading(status: "PRIMARY" | "AMBIGUOUS" = "PRIMARY") {
  const base = fixture();
  const bars = madeUpBars("5min");
  const last = bars[bars.length - 1];
  const turns = base.drawables.filter((d) => d.concept === "wave" && d.kind === "label") as unknown as { points: P[]; label: string }[];
  const pts = turns.map((t) => t.points[0]);
  const highs = [...pts].sort((a, b) => b.price - a.price).slice(0, 2), lows = [...pts].sort((a, b) => a.price - b.price).slice(0, 2);
  const span = Math.max(...pts.map((q) => q.price)) - Math.min(...pts.map((q) => q.price));
  return {
    ...base,
    reading: {
      status, trend: "down", larger: { pattern: "zigzag", direction: "down", timeframe: "1h" },
      wave: { label: "C", state: "forming", pattern: "zigzag", b_pct: 84 },
      labels: [...pts.map((q, n) => ({ ...q, label: ["(0)", "A", "B", "C", "D"][n] ?? "E", degree: n < 4 ? 0 : 1 }))],
      invalidation: Math.max(...pts.map((q) => q.price)) + span * 0.1, next: [last.close - span * 0.3, last.close - span * 0.35],
      deciding_level: status === "AMBIGUOUS" ? last.close + span * 0.1 : null,
      alternate: status === "AMBIGUOUS" ? { pattern: "flat", b_pct: 96 } : null, reasons: ["margin"],
      key_highs: highs, key_lows: lows, context: { timeframe: "1d", pattern: "zigzag", leg: "B" }, pending: "a close beyond the deciding level",
    },
  };
}

/** Owner 8 Dec: the layer is opt-in - the trader's chart view (user 2 of the mock) with "AMW A1" turned on. */
const VIEW_ON = JSON.stringify({ timeframe: "5min", type: "candles", overlays: [], layers: ["amw_a1"] });

async function open(page: Page, width: number, theme: "dark" | "light", bot: boolean, answer: () => unknown = fixture, optIn = true) {
  await page.setViewportSize({ width, height: width < 600 ? 844 : 900 });
  await page.clock.install({ time: new Date("2026-10-19T11:00:00+05:30") });
  await page.addInitScript(([t, view]) => {
    try {
      if (sessionStorage.getItem("e2e_seeded")) return;
      sessionStorage.setItem("e2e_seeded", "1");
      localStorage.setItem("atp_appearance", JSON.stringify({ theme: t }));
      localStorage.setItem("atp_install_dismissed", "1");
      localStorage.setItem("atp_page_intro_dismissed:2", JSON.stringify(["charts"]));
      if (view) localStorage.setItem("atp_charts_view:2", view);
    } catch { /* storage unavailable */ }
  }, [theme, optIn ? VIEW_ON : ""] as const);
  await page.route(/fonts\.(googleapis|gstatic)\.com/, (r) => r.abort());
  await mockApi(page, { features: { ui_v2: true, amw_a1_bot: bot }, brokers: CONNECTED });
  const calls = await mockCharts(page, { market: "closed", prefs: { theme, indicators: { volume: false, rsi: false } } });
  const asks: URLSearchParams[] = [];
  await page.route(api("/charts/layers/amw-a1"), (r) => {
    asks.push(new URL(r.request().url()).searchParams);
    return r.fulfill({ json: answer() });
  });
  await page.route(api("/charts/layers/amw-a1/timeframes"), (r) =>          // registered last: wins over the layer route
    r.fulfill({ json: { on: true, timeframes: ["1h", "15m", "5m"], text: "AMW A1 counts on 1 hour, 15 min and 5 min" } }));
  await page.goto("/charts?tf=5min");
  await page.addStyleTag({ content: "*, *::before, *::after { font-family: 'DejaVu Sans', sans-serif !important; caret-color: transparent !important; }" });
  await page.waitForLoadState("networkidle");
  await expect(page.locator("[data-page='charts-v2'] .tv-lightweight-charts canvas").first()).toBeVisible();
  return Object.assign(asks, { calls });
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

  test(`AMW A1 layer ${width} ${theme}: off by default (owner 8 Dec) - nothing read until turned on in Indicators`, async ({ page }) => {
    const asks = await open(page, width, theme, true, fixture, false);
    await expect(page.getByTestId("amw-bar")).toHaveCount(0);
    expect(asks).toHaveLength(0);
    await page.getByRole("button", { name: /^Indicators/ }).click();
    const item = page.getByRole("dialog", { name: "Indicators" }).getByRole("switch", { name: /^AMW A1/ });
    await expect(item).toHaveAttribute("aria-checked", "false");
    await item.click();
    await expect(item).toHaveAttribute("aria-checked", "true");
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("amw-bar")).toBeVisible();
    expect(asks.length).toBeGreaterThan(0);
  });

  test(`AMW A1 layer ${width} ${theme}: turned on, drawn from the answer, sub-toggles under the chart`, async ({ page }) => {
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

/** AMW P13 (TD1-TD4): an answer with the engine's reading draws the approved layout - one strip line under the chart, the
 * AMBIGUOUS chip, details and data notes collapsed, the TD2 toggles saved in the user's chart settings. */
for (const [width, theme] of [[390, "dark"], [1440, "light"]] as const) {
  test(`AMW A1 reading ${width} ${theme}: the strip, the TD2 toggles saved per user, nothing wider than the screen`, async ({ page }) => {
    const asks = await open(page, width, theme, true, () => withReading());
    const bar = page.getByTestId("amw-bar");
    await expect(page.getByTestId("amw-strip")).toContainText("Trend down · Wave C forming (B 84%)");
    await expect(page.getByTestId("amw-strip")).toContainText("Invalid ");
    await expect(page.getByTestId("amw-chip")).toHaveCount(0);
    await expect(bar.locator("[data-amw-toggle]")).toHaveCount(0);
    await expect(bar.locator("[data-amw-layer]")).toHaveCount(17);
    for (const [label, on] of [["Waves", "true"], ["Key highs / lows", "true"], ["Live zones", "true"], ["Next levels", "true"], ["Plan levels", "true"],
      ["Structure labels", "false"], ["Zone history", "false"], ["Sweeps", "false"]] as const) {
      await expect(bar.getByRole("button", { name: label, exact: true })).toHaveAttribute("aria-pressed", on);
    }
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(0);
    expect((await bar.innerText()).toLowerCase()).not.toMatch(/\b(buy|sell|target|stop|engine|flag)\b/);
    await proof(page, `amw-reading-${width}-${theme}`);
    await bar.getByRole("button", { name: "Structure labels", exact: true }).click();
    await expect(bar.getByRole("button", { name: "Structure labels", exact: true })).toHaveAttribute("aria-pressed", "true");
    await expect.poll(() => asks.calls.prefsPuts.at(-1)?.body).toMatchObject({ amw_layers: { structure: true, waves: true } });
  });

  test(`AMW A1 reading ${width} ${theme}: AMBIGUOUS shows the chip and the deciding level`, async ({ page }) => {
    await open(page, width, theme, true, () => withReading("AMBIGUOUS"));
    await expect(page.getByTestId("amw-chip")).toHaveText("zigzag or flat");
    await expect(page.getByTestId("amw-strip")).toContainText("AMBIGUOUS · Trend down");
    await expect(page.getByTestId("amw-strip")).toContainText("Decides ");
  });
}

/** Owner 4 Dec ("Terminal chart var pan AMW dakhav"; "every Charts tab feature on the Terminal's chart, as it is"): the
 * Terminal's chart is the Charts page itself, so the same layer (owner 8 Dec: off until turned on), with the AMW A1 bar
 * under the chart. */
async function openTerminal(page: Page, width: number, theme: "dark" | "light", bot: boolean, optIn = true) {
  await page.setViewportSize({ width, height: width < 600 ? 844 : 900 });
  await page.clock.install({ time: new Date("2026-10-19T11:00:00+05:30") });
  await page.addInitScript(([t, view]) => {
    try {
      localStorage.setItem("atp_appearance", JSON.stringify({ theme: t }));
      localStorage.setItem("atp_install_dismissed", "1");
      localStorage.setItem("atp_page_intro_dismissed:2", JSON.stringify(["terminal"]));
      if (view) localStorage.setItem("atp_charts_view:2", view);
    } catch { /* storage unavailable */ }
  }, [theme, optIn ? VIEW_ON : ""] as const);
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

  test(`AMW A1 on the Terminal chart ${width} ${theme}: the bot on but the layer not turned on - nothing (owner 8 Dec)`, async ({ page }) => {
    const { asks, chart } = await openTerminal(page, width, theme, true, false);
    await expect(chart.getByTestId("amw-bar")).toHaveCount(0);
    expect(asks).toHaveLength(0);
  });

  test(`AMW A1 on the Terminal chart ${width} ${theme}: turned on, the bar under the chart`, async ({ page }) => {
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

/** AMW-MAP: the same made-up reading with the inner (sub-wave) labels of each completed leg, a provisional label after the
 * last wave, support / resistance, a trend line and a channel's lower line, and the trade map. Made-up values only. */
export function withMap() {
  const base = withReading();
  const bars = madeUpBars("5min");
  const r = base.reading;
  const idx = (at: string) => bars.findIndex((b) => close(b.timestamp) === at);
  const deg0 = r.labels.filter((l) => l.degree === 0);
  const inner: { at: string; price: number; label: string; degree: number; kind: string; beside?: string }[] = [];
  for (let n = 1; n < deg0.length; n++) {                     // a b c inside each completed leg; c sits beside the leg's end
    const i0 = idx(deg0[n - 1].at), i1 = idx(deg0[n].at);
    if (i0 < 0 || i1 - i0 < 6) continue;
    if (n < deg0.length - 1) { inner.push({ ...deg0[n], label: "c", degree: 1, kind: "inner", beside: deg0[n].label }); continue; }
    const up = deg0[n].price > deg0[n - 1].price;
    const ia = i0 + Math.round((i1 - i0) * 0.4), ib = i0 + Math.round((i1 - i0) * 0.65);
    inner.push({ at: close(bars[ia].timestamp), price: up ? bars[ia].high : bars[ia].low, label: "a", degree: 1, kind: "inner" },
               { at: close(bars[ib].timestamp), price: up ? bars[ib].low : bars[ib].high, label: "b", degree: 1, kind: "inner" },
               { ...deg0[n], label: "c", degree: 1, kind: "inner", beside: deg0[n].label });
  }
  const tail = bars.slice(-80);
  const lastC = deg0[deg0.length - 1], iC = idx(lastC.at);
  const after = bars.slice(iC + 1);
  const turn = after.length > 3 ? after.reduce((a, b) => (b.high > a.high ? b : a)) : null;
  const provisional = turn ? [{ at: close(turn.timestamp), price: turn.high, label: "1?", degree: 0, kind: "provisional" }] : [];
  // a down line through the A and C highs (with the (0) high near it: 3 touches); a channel's lower line through B, parallel
  const [, A, B, C] = deg0;
  const slope = (C.price - A.price) / (idx(C.at) - idx(A.at));
  const shifted = (pt: { at: string; price: number }, k: number) => ({ at: close(bars[idx(pt.at) + k].timestamp), price: Math.round((pt.price + k * slope) * 100) / 100 });
  const tl = (kind: string, a: { at: string; price: number }, b: { at: string; price: number }, touches: number, valid: boolean) =>
    ({ kind, at1: a.at, price1: a.price, at2: b.at, price2: b.price, touches, valid });
  return {
    ...base,
    reading: {
      ...r,
      labels: [...r.labels, ...inner, ...provisional],
      sr_levels: [{ kind: "support", price: Math.round(Math.min(...tail.map((b) => b.low))), touches: 3 },
                  { kind: "resistance", price: Math.round(Math.max(...tail.map((b) => b.high))), touches: 2 }],
      trend_lines: [tl("down", A, C, 3, true), tl("channel_lower", B, shifted(B, 10), 1, false)],
      trade_map: [
        { step: "Trend", ok: true, text: "Trend down on 1 hour and 5 min" },
        { step: "Wave", ok: true, text: "Wave C forming (zigzag)" },
        { step: "Side", ok: true, text: "Seller side, with the larger structure" },
        { step: "Area", ok: false, text: "Price not yet back in the seller area" },
        { step: "Weakening", ok: null, text: "Waiting for a correction that weakens" },
        { step: "Commitment", ok: null, text: "Waiting for a commitment candle" },
        { step: "Decision", ok: null, text: "WAIT: area visit, weakening, commitment" },
      ],
    },
  };
}

/** AMW-MAP: before (today's reading answer) and after (inner / provisional labels, S/R, trend lines, the trade map) at a
 * desktop and a phone width - nothing wider than the screen, the trade map one line with its texts behind it. */
for (const [width, theme] of [[390, "dark"], [1280, "dark"]] as const) {
  test(`AMW-MAP ${width} ${theme}: S/R, trend lines, inner waves and the trade map`, async ({ page }) => {
    await open(page, width, theme, true, () => withReading());
    await expect(page.getByTestId("amw-strip")).toBeVisible();
    await proof(page, `amw-map-before-${width}`);
    await page.close();
  });

  test(`AMW-MAP ${width} ${theme}: after`, async ({ page }) => {
    await open(page, width, theme, true, () => withMap());
    const bar = page.getByTestId("amw-bar");
    await expect(page.getByTestId("amw-map-row")).toHaveText(/^Trend \u2705 · Wave \u2705 · Side \u2705 · Area \u274C · Weakening \u2022/);
    for (const label of ["Inner waves", "Support / resistance", "Trend lines"]) {
      await expect(bar.getByRole("button", { name: label, exact: true })).toHaveAttribute("aria-pressed", "true");
    }
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(0);
    expect((await bar.innerText()).toLowerCase()).not.toMatch(/\b(buy|sell|target|stop|engine|flag)\b/);
    await proof(page, `amw-map-after-${width}`);
    await page.getByTestId("amw-map").locator("summary").click();
    await expect(page.getByTestId("amw-map")).toContainText("Waiting for a commitment candle");
    await proof(page, `amw-map-after-${width}-map-open`);
    // the inner (sub-wave) labels go first under the label budget: with the other price tags off they show
    for (const label of ["Key highs / lows", "Live zones", "Next levels", "Support / resistance", "Trend lines"]) {
      await bar.getByRole("button", { name: label, exact: true }).click();
    }
    await page.getByTestId("amw-map").locator("summary").click();
    await proof(page, `amw-map-after-${width}-inner`);
  });
}

/** AMW-CHECK (owner DECISIONS CHK-Q1..Q3): the AMW-MAP reading with the engine's checklist C1-C28 and plan B (the
 * counter-trend plan from a book setup). Made-up values only. */
export function withCheck() {
  const base = withMap();
  const fail: Record<string, string> = { C14: "No weakening into the area yet", C15: "No commitment candle yet" };
  const na: Record<string, string> = { C21: "No horizon in the settings", C24: "No retest of a level yet" };
  const checklist = Array.from({ length: 28 }, (_, i) => {
    const id = `C${i + 1}`;
    return fail[id] ? { id, state: "fail", text: fail[id] } : na[id] ? { id, state: "na", text: na[id] }
      : { id, state: "pass", text: `${id} checked on the read` };
  });
  const r = base.reading;
  return {
    ...base,
    reading: { ...r, checklist,
      plan_b: { setup: "S6", side: "up", state: "WAIT", trigger: null, invalidation: r.invalidation, projections: [],
                missing: ["weakening", "commitment candle"] } },
  };
}

/** AMW-CHECK: before (the AMW-MAP answer) and after (the Checklist section and the plan B line) at a desktop and a phone
 * width - nothing wider than the screen, the checklist collapsed with its summary visible. */
for (const width of [390, 1280] as const) {
  test(`AMW-CHECK ${width}: before`, async ({ page }) => {
    await open(page, width, "dark", true, () => withMap());
    await expect(page.getByTestId("amw-map-row")).toBeVisible();
    await expect(page.getByTestId("amw-checklist")).toHaveCount(0);
    await proof(page, `amw-check-before-${width}`);
  });

  test(`AMW-CHECK ${width}: after`, async ({ page }) => {
    await open(page, width, "dark", true, () => withCheck());
    const bar = page.getByTestId("amw-bar");
    await expect(page.getByTestId("amw-checklist-summary")).toHaveText("Checklist: 24 of 26 pass");
    await expect(page.getByTestId("amw-plan-b")).toContainText("Counter-trend (book setup S6): WAIT - weakening, commitment candle");
    await expect(page.getByTestId("amw-checklist").locator("[data-check]").first()).toBeHidden();
    await page.getByTestId("amw-checklist").locator("summary").click();
    await expect(page.getByTestId("amw-checklist").locator("[data-check]")).toHaveCount(28);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(0);
    expect((await bar.innerText()).toLowerCase()).not.toMatch(/\b(buy|sell|target|stop)\b/);
    await proof(page, `amw-check-after-${width}`);
  });
}
