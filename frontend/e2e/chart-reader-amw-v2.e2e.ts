import { expect, test, type Page, type Route } from "@playwright/test";
import { fixtureStatus } from "../src/chartAnalyze/fixtures";
import { fixtureStrategies } from "../src/chartReader/fixtures";
import { mockApi, type MockOptions } from "./mockApi";
import { expectPhoneLayout } from "./phoneLayout";

/**
 * CP-AMW (owner 13 Dec, "Aicopilot mdhe chart reader mdhe Amw A1 add kr"): the AMW A1 card in the Copilot's chart reader
 * (Copilot > Analyze a chart), against MOCKED answers with made-up numbers (public repository).
 * - Shown with the Charts AMW A1 layer's rule (flag `amw_a1_bot`); without it: no card, nothing asked.
 * - Nothing read on its own: the press reads each timeframe AMW A1 counts on, larger first, one line each.
 * - A picture source asks for the stored candles; no call words; 390 phone rules; 1440.
 * CP-AMW-AI (owner 13 Dec, "keep both"): the second option, the vision analyst's AI read (flag `amw_vision`, owner only on
 * the server): the stored plan as lines + a press that queues one FULL read (the report goes to Telegram).
 * CP_AMW_SHOTS=<dir> saves the shots (docs/design/cp-amw/ for the PR); CP_AMW_BEFORE=1 names them "before".
 */

const BASE: MockOptions["features"] = { ui_v2: true, ai_copilot: true, chart_analyze: true, chart_reader: true };
const BANNED = /\b(buy|buys|buying|bought|sell|sells|selling|sold|target|targets|stop[\s-]?loss|SL|lots?)\b/i;

const reading = (tf: string) => ({
  status: tf === "15m" ? "AMBIGUOUS" : "PRIMARY", trend: tf === "1d" ? "up" : "down",
  larger: { pattern: "zigzag", direction: "down", timeframe: "1d" },
  wave: { label: tf === "1d" ? "4" : "C", state: "forming", pattern: "zigzag", b_pct: 61.8 },
  labels: [{ at: "2026-10-19T04:00:00Z", price: 1010, label: "A", degree: 0 }],
  invalidation: 1023.4, next: [941.2, 938.7], deciding_level: tf === "15m" ? 1004.6 : null,
  alternate: tf === "15m" ? { pattern: "flat", b_pct: 96 } : null, reasons: tf === "15m" ? ["trend_disagree"] : [],
  key_highs: [], key_lows: [], context: null, pending: "a candle closing back down from the area",
  area: { side: "supply", low: 1008, high: 1012 },
});

const VISION_PLAN = { on: true, reason: null, status: "NOT_REVIEWED", approved: false, created_at: "2026-10-20T02:35:00Z", mode: "FULL",
  areas: [{ plan: 1, side: "buyer", low: 1000, high: 1010 }, { plan: 2, side: "seller", low: 1100, high: 1110 }],
  invalidation: 990, deciding: 990, next: [{ plan: 1, price: 1080 }], plan_inval: [] };

async function open(page: Page, features: MockOptions["features"]): Promise<{ layers: string[]; vision: string[] }> {
  const calls = { layers: [] as string[], vision: [] as string[] };
  await page.clock.install({ time: new Date("2026-10-20T10:30:00+05:30") });
  await page.addInitScript(() => {
    try {
      localStorage.setItem("atp_appearance", JSON.stringify({ theme: "dark" }));
      localStorage.setItem("atp_install_dismissed", "1");
    } catch { /* storage unavailable */ }
  });
  await page.route(/fonts\.(googleapis|gstatic)\.com/, (r) => r.abort());
  await mockApi(page, { features, brokers: [] });
  await page.route(/\/api(?:\/v1)?\/chart-analyze\/.*/, (route: Route) => {
    const path = new URL(route.request().url()).pathname.replace(/^\/api(?:\/v1)?\/chart-analyze/, "");
    return route.fulfill({ json: path === "/status" ? fixtureStatus() : { items: [] } });
  });
  await page.route(/\/api(?:\/v1)?\/chart-reader\/strategies$/, (route: Route) => route.fulfill({ json: fixtureStrategies() }));
  await page.route(/\/api(?:\/v1)?\/charts\/layers\/amw-a1\/timeframes$/, (route: Route) =>
    route.fulfill({ json: { on: true, timeframes: ["5m", "15m", "1h", "1d"], text: "AMW A1 counts on 1 day, 1 hour, 15 min and 5 min." } }));
  await page.route(/\/api(?:\/v1)?\/charts\/layers\/amw-a1\?.*/, (route: Route) => {
    const q = new URL(route.request().url()).searchParams;
    const tf = q.get("timeframe") ?? "";
    calls.layers.push(`${q.get("symbol")}:${tf}`);
    if (tf === "5m") return route.fulfill({ json: { on: true, reason: "No closed 5 min bar to read yet.", timeframe: tf, as_of: null, rsi_period: null, timeframes: [], drawables: [], reading: null } });
    return route.fulfill({ json: { on: true, reason: null, timeframe: tf, as_of: "2026-10-20T04:45:00Z", rsi_period: null, timeframes: [],
      drawables: [], reading: reading(tf), note: tf === "1d" ? "Missing bars: 2 on 1 day." : null } });
  });
  await page.route(/\/api(?:\/v1)?\/charts\/layers\/vision-plan\?.*/, (route: Route) => {
    calls.vision.push(`GET ${new URL(route.request().url()).searchParams.get("symbol")}`);
    return route.fulfill({ json: VISION_PLAN });
  });
  await page.route(/\/api(?:\/v1)?\/copilot\/amw-vision\/read$/, (route: Route) => {
    calls.vision.push(`${route.request().method()} ${route.request().postData() ?? ""}`);
    return route.fulfill({ json: { ok: true, text: "FULL read queued - it takes a few minutes." } });
  });
  return calls;
}

async function shot(page: Page, name: string) {
  const dir = process.env.CP_AMW_SHOTS;
  if (!dir) return;
  await page.addStyleTag({ content: "*, *::before, *::after { font-family: 'DejaVu Sans', sans-serif !important; caret-color: transparent !important; }" });
  await page.getByTestId("chart-reader").first().scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${dir}/${process.env.CP_AMW_BEFORE ? "before" : "after"}-${name}`, fullPage: true });
}

for (const size of [{ width: 390, height: 844, phone: true }, { width: 1440, height: 900, phone: false }]) {
  test.describe(`CP-AMW chart reader, ${size.width} x ${size.height}`, () => {
    test.use(size.phone ? { viewport: { width: size.width, height: size.height }, isMobile: true, hasTouch: true, deviceScaleFactor: 1 }
      : { viewport: { width: size.width, height: size.height } });

    test("the AMW A1 card reads every timeframe on the press, larger first", async ({ page }) => {
      const calls = await open(page, { ...BASE, amw_a1_bot: true });
      await page.goto("/copilot/analyze");
      const card = page.getByTestId("reader-amw");
      await expect(card).toBeVisible();
      await expect(card.getByTestId("reader-amw-counts")).toHaveText("AMW A1 counts on 1 day, 1 hour, 15 min and 5 min.");
      expect(calls.layers).toEqual([]);                                             // nothing read on its own
      await page.getByTestId("reader-symbol").fill("nifty 50");
      await card.getByTestId("reader-amw-read").click();
      await expect(card.locator("[data-amw-tf]")).toHaveCount(4);
      expect([...calls.layers].sort()).toEqual(["NIFTY:15m", "NIFTY:1d", "NIFTY:1h", "NIFTY:5m"]);
      expect(await card.locator("[data-amw-tf]").evaluateAll((els) => els.map((e) => e.getAttribute("data-amw-tf")))).toEqual(["1d", "1h", "15m", "5m"]);
      await expect(card.locator('[data-amw-tf="1h"] [data-amw-strip]')).toContainText("Trend down · Wave C forming (B 62%)");
      await expect(card.locator('[data-amw-tf="15m"]')).toContainText("AMBIGUOUS");
      await expect(card.locator('[data-amw-tf="5m"]')).toContainText("No closed 5 min bar to read yet.");
      await card.locator('[data-amw-tf="15m"] summary').click();
      await expect(card.locator('[data-amw-tf="15m"]')).toContainText("Larger wave structure and price structure differ");
      const text = await page.locator("main").innerText();
      expect(text.match(BANNED)?.[0] ?? null, "a call word in the rendered text").toBeNull();
      if (size.phone) await expectPhoneLayout(page);
      await shot(page, `${size.width}.png`);
    });

    test("a picture source asks for the stored candles; the flag off shows no card and asks nothing", async ({ page }) => {
      const calls = await open(page, BASE);
      await page.goto("/copilot/analyze");
      await expect(page.getByTestId("reader-books")).toBeVisible();
      await expect(page.getByTestId("reader-amw")).toHaveCount(0);
      if (process.env.CP_AMW_BEFORE) await shot(page, `${size.width}.png`);
      expect(calls.layers).toEqual([]);
      await expect(page.getByTestId("reader-amw-vision")).toHaveCount(0);
      expect(calls.vision).toEqual([]);                                               // flag off: the plan is not even asked
    });

    test("the AI read option shows the stored vision plan and queues one FULL read on the press", async ({ page }) => {
      const calls = await open(page, { ...BASE, amw_a1_bot: true, amw_vision: true });
      await page.goto("/copilot/analyze");
      const card = page.getByTestId("reader-amw-vision");
      await expect(card).toBeVisible();
      await expect(page.getByTestId("reader-amw")).toBeVisible();                    // both options side by side
      expect(calls.vision).toEqual(["GET NIFTY"]);
      await expect(card.getByTestId("reader-vision-made")).toContainText("NIFTY · FULL read");
      const lines = card.getByTestId("reader-vision-lines");
      await expect(lines).toContainText("Buyer area");
      await expect(lines).toContainText("Seller area");
      await expect(lines).toContainText("Invalid / Decides");
      await card.getByTestId("reader-vision-read").click();
      await expect(card.getByTestId("reader-vision-said")).toHaveText("FULL read queued - it takes a few minutes.");
      expect(calls.vision.filter((c) => c.startsWith("POST"))).toEqual(['POST {"symbol":"NIFTY"}']);
      const text = await page.locator("main").innerText();
      expect(text.match(BANNED)?.[0] ?? null, "a call word in the rendered text").toBeNull();
      if (size.phone) await expectPhoneLayout(page);
      if (process.env.CP_AMW_SHOTS) {
        await page.addStyleTag({ content: "*, *::before, *::after { font-family: 'DejaVu Sans', sans-serif !important; caret-color: transparent !important; }" });
        await card.scrollIntoViewIfNeeded();
        await card.screenshot({ path: `${process.env.CP_AMW_SHOTS}/ai-${size.width}.png` });
      }
    });
  });
}
