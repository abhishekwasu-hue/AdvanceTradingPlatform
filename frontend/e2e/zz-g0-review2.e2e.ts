import { test, type Page } from "@playwright/test";
import { mkdirSync, readFileSync } from "node:fs";
import { api, mockCharts } from "./chartsMocks";
import { mockApi } from "./mockApi";

/**
 * AMW P13 proof screenshots (owner review, round 2) - NOT a CI test: skipped unless G0_DATA is set, and nothing is committed
 * from it. Reads `${G0_DATA}/<NAME>.json` = { as_of, candles: {"5m" | "15m" | "1h" | "1d": [{timestamp, open, high, low, close,
 * volume}]}, drawables: {tf: [...]}, reading: {tf: reading | null}, timeframes: ["1d", "1h", "15m", "5m"] } and writes
 * `${G0_OUT}/${G0_MODE}_${NAME}_${tf}_${screen}.png` (phone 412 x 915 full page, desktop 1366 x 768; dark theme).
 * G0_MODE "before": the answer without `reading` (today's drawing); "after": with it (the approved layout).
 * Run: G0_DATA=... G0_OUT=... G0_MODE=after npx playwright test e2e/zz-g0-review2.e2e.ts --project desktop
 */
const DATA = process.env.G0_DATA ?? "";
const OUT = process.env.G0_OUT ?? "";
const MODE = process.env.G0_MODE === "before" ? "before" : "after";
const CONNECTED = [{ broker_name: "upstox", account_label: "primary", token_status: "VALID", token_expires_at: null, last_verified_at: null,
  needs_login: false, oauth_supported: true, oauth_callback_url: null, login_url_supported: false, code_param: null }];
const TF: Record<string, string> = { "5min": "5m", "15min": "15m", "60min": "1h", day: "1d" };
const ALL_CASES: [string, string][] = [["NIFTY", "5min"], ["NIFTY", "15min"], ["NIFTY", "60min"], ["NIFTY", "day"], ["BANKNIFTY", "15min"], ["SENSEX", "15min"]];
// round 6: G0_FILES="H1,H2,..." - holdout case files (NIFTY), every timeframe of each, the shot named by the file
const FILES = (process.env.G0_FILES ?? "").split(",").filter(Boolean);
const CASES: [string, string][] = FILES.length ? FILES.flatMap((f) => ["day", "60min", "15min", "5min"].map((t) => [f, t] as [string, string]))
  : process.env.G0_CASES ? ALL_CASES.filter(([n, t]) => process.env.G0_CASES!.split(",").includes(`${n}:${t}`)) : ALL_CASES;
const SYMBOL = (file: string) => (FILES.includes(file) ? "NIFTY" : file);
const SCREENS: [string, number, number][] = [["phone", 412, 915], ["desktop", 1366, 768]];
const WORDS: Record<string, string> = { "5m": "5 min", "15m": "15 min", "1h": "1 hour", "1d": "Daily" };

interface Review {
  as_of: string; candles: Record<string, { timestamp: string; close: number }[]>; drawables?: Record<string, unknown[]>;
  reading?: Record<string, unknown>; timeframes?: string[];
}

async function open(page: Page, file: string, tf: string, w: number, h: number) {
  const d = JSON.parse(readFileSync(`${DATA}/${file}.json`, "utf8")) as Review;
  const name = SYMBOL(file);
  const tfs = d.timeframes ?? ["1d", "1h", "15m", "5m"];
  const bars = d.candles[TF[tf]] ?? [];
  const last = bars[bars.length - 1];
  await page.setViewportSize({ width: w, height: h });
  await page.clock.install({ time: new Date(Date.parse(d.as_of) + 20 * 60_000) });
  await page.addInitScript(() => {
    try {
      localStorage.setItem("atp_appearance", JSON.stringify({ theme: "dark" }));
      localStorage.setItem("atp_install_dismissed", "1");
      localStorage.setItem("atp_page_intro_dismissed:2", JSON.stringify(["charts", "terminal"]));
      localStorage.setItem("atp_charts_view:2", JSON.stringify({ layers: ["amw_a1"] }));   // owner 8 Dec: AMW A1 is opt-in
    } catch { /* storage unavailable */ }
  });
  await page.route(/fonts\.(googleapis|gstatic)\.com/, (r) => r.abort());
  await mockApi(page, { features: { ui_v2: true, amw_a1_bot: true }, brokers: CONNECTED });
  await mockCharts(page, { market: "closed", prefs: { theme: "dark", indicators: { volume: false, rsi: false } } });
  await page.route(api("/market-data/candles$"), (r) => {
    const body = r.request().postDataJSON() as { symbols: string[]; timeframe: string; before?: string; lookback_days: number };
    const b = body.before ? [] : d.candles[TF[body.timeframe] ?? "5m"] ?? [];
    const s = body.symbols[0];
    return r.fulfill({ json: { source: { broker: "upstox", account_label: "primary" }, exchange: "NSE", timeframe: body.timeframe, base_interval: "1min",
      lookback_days: body.lookback_days, before: body.before, fetched_at: d.as_of, warnings: [], note: "",
      symbols: { [s]: { bars: b, count: b.length, first: b[0]?.timestamp ?? null, last: b.at(-1)?.timestamp ?? null, error: null, volume_source: null } } } });
  });
  await page.route(api("/market-data/ltp"), (r) => r.fulfill({ json: { symbol: name, exchange: "NSE", source_broker: "upstox", fetched_at: d.as_of,
    ltp: last?.close ?? null, timestamp: d.as_of, age_seconds: 2, stale: false, stale_reason: null, source: "tick", bid: null, ask: null, volume: null } }));
  await page.route(api("/charts/layers/amw-a1"), (r) => {
    const t = new URL(r.request().url()).searchParams.get("timeframe") ?? "5m";
    const supported = tfs.includes(t);
    const drawn = tfs.filter((x) => (d.drawables?.[x] ?? []).length || (MODE === "after" && d.reading?.[x]));
    return r.fulfill({ json: { schema: "amw-a1-layer/1", on: true, timeframe: t, as_of: d.as_of, rsi_period: null, timeframes: tfs,
      reason: supported ? null : `AMW A1 counts on ${tfs.map((x) => WORDS[x] ?? x).join(", ")}`,
      drawables: supported ? d.drawables?.[t] ?? [] : [], note: null, drawn_on: drawn,
      ...(MODE === "after" ? { reading: supported ? d.reading?.[t] ?? null : null } : {}) } });
  });
  await page.route(api("/charts/layers/amw-a1/timeframes"), (r) =>
    r.fulfill({ json: { on: true, timeframes: tfs, text: `AMW A1 counts on ${tfs.map((x) => WORDS[x] ?? x).join(", ")}` } }));
  await page.goto(`/charts/${name}?tf=${tf}`);
  await page.addStyleTag({ content: "*, *::before, *::after { caret-color: transparent !important; }" });
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(1200);
}

test.describe("G0 review round 2 (owner proof, not CI)", () => {
  test.skip(!DATA, "G0_DATA not set: proof screenshots only");
  for (const [name, tf] of CASES) for (const [screen, w, h] of SCREENS) {
    test(`G0 ${MODE} ${name} ${tf} ${screen}`, async ({ page }) => {
      test.setTimeout(90_000);
      await open(page, name, tf, w, h);
      mkdirSync(OUT, { recursive: true });
      await page.screenshot({ path: `${OUT}/${MODE}_${name}_${TF[tf]}_${screen}.png`, fullPage: screen === "phone" });
      // round 5: G0_DETAILS=1 adds the reading's Details opened (the count's own invalidation, the new move's legs)
      if (process.env.G0_DETAILS && screen === "desktop") {
        const details = page.getByText("Details", { exact: true }).first();
        if (await details.isVisible()) {
          await details.click();
          await page.getByText(/^New (up|down) move \(/).first().scrollIntoViewIfNeeded({ timeout: 2000 }).catch(() => undefined);
          await page.waitForTimeout(300);
          await page.screenshot({ path: `${OUT}/${MODE}_${name}_${TF[tf]}_details.png` });
        }
      }
    });
  }
});
