import { readFileSync } from "node:fs";
import { expect, test, type Page, type Route } from "@playwright/test";
import { fixtureStatus } from "../src/chartAnalyze/fixtures";
import { fixtureAbhiResult, fixtureStrategies } from "../src/chartReader/fixtures";
import { mockCopilotNumbers } from "./copilotMocks";
import { mockApi, type MockOptions } from "./mockApi";
import { expectPhoneLayout } from "./phoneLayout";

/**
 * Owner decision AI-KEY: the platform AI key is never available to users; every user uses their own AI key. With no key,
 * each AI button says plainly "Connect your own AI key" with the link to Settings › AI - never a silent rules answer.
 * MOCKED answers with made-up values (public repository). 360 x 780 phone, device pixel ratio 2.
 * AIKEY_SHOTS=<dir> saves the proof shots (not committed).
 */

const CONNECT = "Connect your own AI key";
const NO_KEY = { code: "ai_not_connected", message: `${CONNECT} in Settings › AI to use this. Paste one key and every AI feature works.`, settings: "/settings/ai" };
const READER: MockOptions["features"] = { ui_v2: true, ai_copilot: true, ai_one_key: true, chart_analyze: true, chart_reader: true };
const F = JSON.parse(readFileSync(new URL("./fixtures/copilot_chat_v2.json", import.meta.url), "utf8")) as { home: Record<string, unknown> };
const OC = JSON.parse(readFileSync(new URL("./fixtures/option_chain_v2.json", import.meta.url), "utf8")) as {
  expiries: Record<string, unknown>; live: Record<string, unknown>;
};
const STRATEGIST = JSON.parse(readFileSync(new URL("./fixtures/strategist_no_key.json", import.meta.url), "utf8")) as Record<string, unknown>;

const CONNECTED = [{ broker_name: "upstox", account_label: "primary", token_status: "VALID", token_expires_at: null, last_verified_at: null,
  needs_login: false, oauth_supported: true, oauth_callback_url: null, login_url_supported: false, code_param: null }];

async function base(page: Page, features: MockOptions["features"], brokers: MockOptions["brokers"] = []) {
  await page.clock.install({ time: new Date("2026-10-20T10:30:00+05:30") });
  await page.addInitScript(() => {
    try {
      localStorage.setItem("atp_appearance", JSON.stringify({ theme: "light" }));
      localStorage.setItem("atp_install_dismissed", "1");
    } catch { /* storage unavailable */ }
  });
  await page.route(/fonts\.(googleapis|gstatic)\.com/, (r) => r.abort());
  await mockApi(page, { features, brokers });
}

async function reader(page: Page, connected: boolean, readAnswer: "ok" | "no_key" = "ok") {
  await base(page, READER);
  await page.route(/\/api(?:\/v1)?\/chart-analyze\/.*/, (route: Route) => {
    const path = new URL(route.request().url()).pathname.replace(/^\/api(?:\/v1)?\/chart-analyze/, "");
    return route.fulfill({ json: path === "/status" ? fixtureStatus() : { items: [] } });
  });
  const list = connected ? fixtureStrategies()
    : fixtureStrategies({ available: false, message: NO_KEY.message, strategies: [], default: null, own_method: false });
  await page.route(/\/api(?:\/v1)?\/chart-reader\/strategies$/, (route: Route) =>
    route.fulfill({ json: { ...list, installed: true, connected } }));
  await page.route(/\/api(?:\/v1)?\/chart-reader\/read$/, (route: Route) => readAnswer === "no_key"
    ? route.fulfill({ status: 503, json: { detail: { code: "not_connected", message: NO_KEY.message, settings: NO_KEY.settings } } })
    : route.fulfill({ json: fixtureAbhiResult() }));
}

async function shot(page: Page, name: string) {
  const dir = process.env.AIKEY_SHOTS;
  if (!dir) return;
  await page.addStyleTag({ content: "*, *::before, *::after { font-family: 'DejaVu Sans', sans-serif !important; caret-color: transparent !important; }" });
  await page.screenshot({ path: `${dir}/${name}`, fullPage: false });
}

async function expectConnectLine(page: Page) {
  const note = page.getByTestId("connect-own-key").first();
  await expect(note).toBeVisible();
  await expect(note).toContainText(CONNECT);
  await expect(note.getByTestId("connect-own-key-link")).toHaveAttribute("href", "/settings/ai");
}

test.describe("AI-KEY: every AI button on the user's own key, 360 x 780", () => {
  test.use({ viewport: { width: 360, height: 780 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });

  test("Chart reader without a key: Connect your own AI key, with the link", async ({ page }) => {
    await reader(page, false);
    await page.goto("/chart-analyze");
    await expectConnectLine(page);
    await page.getByTestId("chart-reader").scrollIntoViewIfNeeded();
    await expectPhoneLayout(page);
    await shot(page, "01-chart-reader-no-key-360.png");
  });

  test("My method read refused for no key: the same line on the card", async ({ page }) => {
    await reader(page, true, "no_key");
    await page.goto("/chart-analyze");
    await page.getByTestId("reader-symbol").fill("demo");
    await page.getByTestId("reader-own-read").click();
    await expectConnectLine(page);
    await page.getByTestId("connect-own-key").first().scrollIntoViewIfNeeded();
    await expectPhoneLayout(page);
    await shot(page, "02-my-method-no-key-360.png");
  });

  test("My method with the user's own key (mocked): the read answers", async ({ page }) => {
    await reader(page, true);
    await page.goto("/chart-analyze");
    await page.getByTestId("reader-symbol").fill("demo");
    await page.getByTestId("reader-own-read").click();
    await expect(page.getByTestId("reader-own").getByTestId("own-read")).toBeVisible();
    await expect(page.getByTestId("connect-own-key")).toHaveCount(0);
    await page.getByTestId("reader-own").scrollIntoViewIfNeeded();
    await expectPhoneLayout(page);
    await shot(page, "03-my-method-own-key-360.png");
  });

  test("any AI call answering ai_not_connected (Analyze a chart, Ask AI): the dialog says it and links Settings › AI", async ({ page }) => {
    await base(page, { ui_v2: true, ai_copilot: true, ai_one_key: true });
    await page.goto("/settings/ai");
    await page.waitForLoadState("networkidle");
    await page.evaluate(() => window.dispatchEvent(new Event("atp:connect-ai")));
    const dialog = page.locator("[data-connect-ai-dialog]");
    await expect(dialog.getByRole("heading", { name: CONNECT })).toBeVisible();
    await expect(dialog.getByTestId("connect-own-key-link")).toHaveAttribute("href", "/settings/ai");
    await shot(page, "04-connect-ai-dialog-360.png");
  });

  test("Copilot without a key: the no-key line names the user's own key", async ({ page }) => {
    await base(page, { ui_v2: true, ai_copilot: true, ai_one_key: true });
    await mockCopilotNumbers(page);
    const ai = { ready: false, title: "Connect your own AI key", line: "Connect your own AI key to have the answers worded by AI.",
      settings: "/settings/ai", reason: null, code: "ai_not_connected", own_key: false };
    await page.route(/\/api(?:\/v1)?\/ai\/chat(\/home)?$/, (r) => r.fulfill({ json: { ...F.home, ai } }));
    await page.goto("/copilot");
    await expect(page.locator("[data-no-key]").first()).toContainText(CONNECT);
    // AI-KEY-Q3: only the new message - the old "answers are from rules" line is gone
    await expect(page.locator("main")).not.toContainText(/answers are from rules|AI is off/);
    await expectPhoneLayout(page);
    await shot(page, "05-copilot-no-key-360.png");
  });

  for (const own of [false, true]) {
    test(`Strategist ${own ? "with the user's own key (mocked)" : "without a key"}`, async ({ page }) => {
      await base(page, { ui_v2: true, ai_copilot: true, ai_one_key: true }, CONNECTED);
      await page.route(/\/api(?:\/v1)?\/ai\/strategist\/parse$/, (r) => r.fulfill({ json: { symbol: "DEMO", style: "intraday", direction: "both",
        language: "en", matched: { symbol: "demo", style: "intraday" }, text: "demo intraday" } }));
      await page.route(/\/api(?:\/v1)?\/ai\/strategist\/build$/, (r) => r.fulfill({ json: own
        ? { ...STRATEGIST, provider: "anthropic", ai_key: null } : STRATEGIST }));
      await page.goto("/copilot/strategy-lab");
      await page.getByTestId("lab-idea").locator("input").first().fill("demo intraday");
      const runButton = page.getByTestId("lab-run");
      await expect(runButton).toBeEnabled();
      await runButton.click();
      if (own) {
        await expect(page.getByText(/tested/i).first()).toBeVisible();
        await expect(page.getByTestId("connect-own-key")).toHaveCount(0);
      } else {
        await expectConnectLine(page);
        await page.getByTestId("connect-own-key").scrollIntoViewIfNeeded();
      }
      await shot(page, own ? "07-strategist-own-key-360.png" : "06-strategist-no-key-360.png");
    });
  }

  test("Option-chain Ask AI without a key: Connect your own AI key with the link", async ({ page }) => {
    await page.addInitScript(() => {
      try { localStorage.setItem("atp_page_intro_dismissed:2", JSON.stringify(["option-chain"])); } catch { /* storage unavailable */ }
      Object.defineProperty(Document.prototype, "visibilityState", { configurable: true, get: () => "visible" });
      Object.defineProperty(Document.prototype, "hidden", { configurable: true, get: () => false });
    });
    await base(page, { ui_v2: true, ai_copilot: true, ai_one_key: true }, CONNECTED);
    await page.route(/\/api(?:\/v1)?\/option-chain\/([^/]+)\/(expiries|live)/, (route) => {
      const url = new URL(route.request().url());
      const symbol = decodeURIComponent(/\/option-chain\/([^/]+)\//.exec(url.pathname)![1]);
      return route.fulfill({ json: url.pathname.endsWith("/expiries") ? { ...OC.expiries, underlying: symbol } : { ...OC.live, underlying: symbol } });
    });
    await page.route(/\/api(?:\/v1)?\/option-chain\/ask$/, (route) => route.fulfill({ json: {
      symbol: "NIFTY", expiry: null, state: "ai_off", message: NO_KEY.message, code: "ai_not_connected", spec: null, description: [],
      result: null, closest: null, data: null, disclaimer: "Information only, not advice." } }));
    await page.goto("/option-chain");
    await page.locator("[data-ask-ai-open]").click();
    await page.getByRole("dialog").locator("[data-ask-option='chain']").click();
    const region = page.getByRole("dialog").getByRole("region", { name: "Ask AI about this option chain" });
    await region.locator("input, textarea").first().fill("highest call OI strike");
    await region.getByRole("button", { name: "Ask", exact: true }).click();
    await expect(region.locator("[data-oc-ask-plain='ai_off']")).toContainText(CONNECT);
    await expect(region.locator("[data-oc-ask-add-key]")).toHaveAttribute("href", "/settings/ai");
    await expectPhoneLayout(page);
    await shot(page, "08-option-chain-ask-no-key-360.png");
  });
});
