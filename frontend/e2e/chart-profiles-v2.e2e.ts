import { expect, test, type Page } from "@playwright/test";
import { api, madeUpBars, mockCharts } from "./chartsMocks";
import { mockApi } from "./mockApi";
import { expectPhoneLayout } from "./phoneLayout";

/**
 * VP-OI (owner 13 Dec, ported from the Trade chart): the Volume profile and OI profile layers of the v2 Charts page.
 * Both are listed under Indicators -> Layers (ui_v2); volume bars grow from the left, OI bars from the right. A chart
 * whose bars carry no open interest says so in one plain line. Made-up bars only (chartsMocks), no real price or account.
 * PROFILE_SHOTS=<dir> writes the before / after screenshots for the comparison page.
 */
const SHOTS = process.env.PROFILE_SHOTS;
const CONNECTED = [{ broker_name: "upstox", account_label: "primary", token_status: "VALID", token_expires_at: null, last_verified_at: null,
  needs_login: false, oauth_supported: true, oauth_callback_url: null, login_url_supported: false, code_param: null }];

async function open(page: Page, theme: "light" | "dark", withOi: boolean): Promise<void> {
  await page.clock.install({ time: new Date("2026-10-19T11:00:00+05:30") });
  await page.addInitScript((t) => {
    try {
      localStorage.setItem("atp_appearance", JSON.stringify({ theme: t }));
      localStorage.setItem("atp_install_dismissed", "1");
      localStorage.setItem("atp_page_intro_dismissed:2", JSON.stringify(["charts"]));
    } catch { /* storage unavailable */ }
  }, theme);
  await page.route(/fonts\.(googleapis|gstatic)\.com/, (r) => r.abort());
  await mockApi(page, { features: { ui_v2: true, chart_workspace: true }, brokers: CONNECTED });
  await mockCharts(page);
  // Registered after the mocks, so it answers first: the same made-up bars, with a made-up open interest when asked.
  await page.route(api("/market-data/candles$"), (r) => {
    const body = r.request().postDataJSON() as { symbols: string[]; timeframe: string; before: string | null; lookback_days: number };
    const symbol = body.symbols[0];
    const bars = (body.before ? [] : madeUpBars(body.timeframe)).map((b, k) => (withOi ? { ...b, oi: 9_000_000 + 40_000 * Math.sin(k / 7) + k * 900 } : b));
    return r.fulfill({ json: {
      source: { broker: "upstox", account_label: "primary" }, exchange: "NSE", timeframe: body.timeframe, base_interval: "1min",
      lookback_days: body.lookback_days, before: body.before, fetched_at: "2026-10-19T05:30:00Z", warnings: [], note: "",
      symbols: { [symbol]: { bars, count: bars.length, first: bars[0]?.timestamp ?? null, last: bars.at(-1)?.timestamp ?? null, error: null, volume_source: null } },
    } });
  });
  await page.goto("/charts");
  await page.addStyleTag({ content: "*, *::before, *::after { font-family: 'DejaVu Sans', sans-serif !important; caret-color: transparent !important; }" });
  await page.waitForLoadState("networkidle");
  await expect(page.locator("[data-page='charts-v2'] .tv-lightweight-charts canvas").first()).toBeVisible();
  await expect(page.getByText("Loading prices…")).toHaveCount(0);
}

async function turnOn(page: Page, names: RegExp[]): Promise<void> {
  await page.getByRole("button", { name: /^Indicators/ }).click();
  const menu = page.getByRole("dialog", { name: "Indicators" });
  for (const name of names) {
    const sw = menu.getByRole("switch", { name });
    await sw.click();
    await expect(sw).toHaveAttribute("aria-checked", "true");
  }
  await page.keyboard.press("Escape");
  await expect(menu).toHaveCount(0);
}

/** A checksum of the colours in a vertical strip of the price pane's canvases at `share` of the width (top 70 %):
 * it changes when something is painted there. */
async function strip(page: Page, share: number): Promise<number> {
  return page.locator("[data-page='charts-v2'] .tv-lightweight-charts").evaluate((root, at) => {
    let sum = 0;
    for (const c of Array.from(root.querySelectorAll("canvas"))) {
      const ctx = c.getContext("2d");
      if (!ctx || c.height < 200) continue;
      const data = ctx.getImageData(Math.floor(c.width * at), 0, 1, Math.floor(c.height * 0.7)).data;
      for (let i = 0; i < data.length; i += 4) sum += data[i] * 3 + data[i + 1] * 5 + data[i + 2] * 7;
    }
    return sum;
  }, share);
}

for (const size of [{ name: "1440", width: 1440, height: 900, mobile: false }, { name: "390", width: 390, height: 844, mobile: true }]) {
  test.describe(`Chart profiles ${size.name}`, () => {
    test.use({ viewport: { width: size.width, height: size.height }, isMobile: size.mobile, hasTouch: size.mobile, deviceScaleFactor: 1 });

    test("Volume profile and OI profile draw over the candles and the menu lists them", async ({ page }) => {
      await open(page, "light", true);
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/profiles-before-${size.name}.png` });
      const before = { left: await strip(page, 0.01), right: await strip(page, 0.99) };
      await turnOn(page, [/^Volume profile/, /^OI profile/]);
      await expect(page.locator("[data-profile-note]")).toHaveCount(0);
      // the bars are painted: the colours at the left edge (volume) and at the right edge (OI) of the price pane change
      await expect.poll(() => strip(page, 0.01)).not.toBe(before.left);
      await expect.poll(() => strip(page, 0.99)).not.toBe(before.right);
      if (size.mobile) await expectPhoneLayout(page);
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/profiles-after-${size.name}.png` });
    });

    test("bars without open interest: the OI profile says so in one plain line", async ({ page }) => {
      await open(page, "light", false);
      await turnOn(page, [/^OI profile/]);
      await expect(page.locator("[data-profile-note]")).toHaveText("OI profile: no open interest on these bars.");
    });
  });
}
