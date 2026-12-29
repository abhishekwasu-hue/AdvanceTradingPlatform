import { expect, test, type Locator, type Page } from "@playwright/test";
import { madeUpBars, mockCharts, type ChartsCalls } from "./chartsMocks";
import { mockApi } from "./mockApi";
import { expectPhoneLayout } from "./phoneLayout";

/**
 * CH-EW (owner 8 Dec: "tools to draw Elliott waves - impulse, correction - easy to draw, with their settings, and a way
 * to take a screenshot of the chart"), on made-up answers only (e2e/chartsMocks.ts: no real account, price or id):
 * - 1440: Elliott waves on the rail -> Impulse wave -> six clicks; with the Magnet on (default) every point saved is the
 *   high or the low of its candle; the selected wave's bar offers the degree (Primary saved) and the labels switch; the
 *   camera button shows the picture with Download.
 * - 390: the Draw menu lists the wave tools and the Magnet; a correction is drawn by taps; Screenshot sits under More;
 *   the phone layout check passes with the screenshot dialog open.
 * EW_SHOTS=<dir>: also writes the screenshots for the owner's comparison page; no baseline is kept.
 */

const SHOTS = process.env.EW_SHOTS;
const CONNECTED = [{ broker_name: "upstox", account_label: "primary", token_status: "VALID", token_expires_at: null, last_verified_at: null,
  needs_login: false, oauth_supported: true, oauth_callback_url: null, login_url_supported: false, code_param: null }];

async function open(page: Page, theme: "dark" | "light" = "dark"): Promise<ChartsCalls> {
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
  const calls = await mockCharts(page);
  await page.goto("/charts");
  await page.addStyleTag({ content: "*, *::before, *::after { font-family: 'DejaVu Sans', sans-serif !important; caret-color: transparent !important; }" });
  await page.waitForLoadState("networkidle");
  return calls;
}

/** CHART-FS-2 (owner 29 Dec): a rail menu is really seen - the point at its item's centre belongs to the menu, not to the
 * chart under it (the menus were clipped by the rail's scroll box: open, "visible" to the DOM, and hidden on screen). */
async function expectOnTop(page: Page, item: Locator, menu: string) {
  const box = await item.boundingBox();
  expect(box).not.toBeNull();
  const owner = await page.evaluate(([x, y]) => document.elementFromPoint(x, y)?.closest("[role=dialog]")?.getAttribute("aria-label") ?? null,
    [box!.x + box!.width / 2, box!.y + box!.height / 2]);
  expect(owner).toBe(menu);
}

async function shot(page: Page, name: string) {
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png`, animations: "disabled" });
}

/** Every anchor saved sits on its candle's high or low (the Magnet). The last candle is the live one (the made-up last
 * price moves it), so it is left out. */
function onHighOrLow(calls: ChartsCalls, anchors: { t: string; p: number }[]) {
  const bars = madeUpBars(calls.candles[calls.candles.length - 1].timeframe);
  const last = Date.parse(bars[bars.length - 1].timestamp);
  for (const a of anchors.filter((x) => Date.parse(x.t) !== last)) {
    const bar = bars.find((b) => Date.parse(b.timestamp) === Date.parse(a.t));
    expect(bar, a.t).toBeTruthy();
    expect([bar!.high, bar!.low].some((v) => Math.abs(v - a.p) < 1e-6), `${a.t} ${a.p}`).toBe(true);
  }
}

/** Clicks across the plot: x from 15% to 75%, y alternating low / high like a wave; the lows stay above the floating
 * Auto / Reset buttons at the bottom of the price pane. */
async function placeWave(page: Page, n: number, startLow = true, touch = false) {
  const plot = page.locator("[data-page='charts-v2'] .tv-lightweight-charts").first();
  const box = (await plot.boundingBox())!;
  for (let i = 0; i < n; i++) {
    const x = box.x + box.width * (0.15 + (0.6 * i) / (n - 1));
    const up = (i % 2 === 1) === startLow;
    const y = box.y + box.height * (up ? 0.3 : 0.55);
    await (touch ? page.touchscreen.tap(x, y) : page.mouse.click(x, y));
  }
}

test.describe("Elliott wave tools 1440", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("in full screen both rail menus show every tool (CHART-FS-2)", async ({ page }) => {
    await open(page);
    await page.getByRole("button", { name: "Full screen" }).first().click();
    await expect(page.locator("[data-page='charts-v2']")).toHaveAttribute("data-fullscreen", "on");
    const rail = page.getByRole("group", { name: "Drawing tools" });
    await rail.getByRole("button", { name: "More drawing tools" }).click();
    const more = page.getByRole("dialog", { name: "More drawing tools" });
    for (const tool of ["Fib retracement", "Fib extension", "Parallel channel", "Vertical line", "Long position", "Short position"]) {
      await expectOnTop(page, more.getByRole("button", { name: tool }), "More drawing tools");
    }
    await page.keyboard.press("Escape");
    await rail.getByRole("button", { name: "Elliott wave tools" }).click();
    const waves = page.getByRole("dialog", { name: "Elliott wave tools" });
    await expectOnTop(page, waves.getByRole("button", { name: "Impulse wave" }), "Elliott wave tools");
    await expectOnTop(page, waves.getByRole("switch", { name: /Magnet/ }), "Elliott wave tools");
  });

  test("draw an impulse with the Magnet, set its degree, take a screenshot", async ({ page }) => {
    const calls = await open(page);
    const rail = page.getByRole("group", { name: "Drawing tools" });
    await shot(page, "after-charts-1440-dark");
    await rail.getByRole("button", { name: "Elliott wave tools" }).click();
    const menu = page.getByRole("dialog", { name: "Elliott wave tools" });
    await expect(menu.getByRole("switch", { name: /Magnet/ })).toHaveAttribute("aria-checked", "true");
    await expectOnTop(page, menu.getByRole("button", { name: "Impulse wave" }), "Elliott wave tools");
    await shot(page, "after-elliott-menu-1440-dark");
    await menu.getByRole("button", { name: "Impulse wave" }).click();
    await placeWave(page, 6);
    await expect.poll(() => calls.drawingPosts.length).toBe(1);
    const posted = calls.drawingPosts[0] as { drawing: { kind: string; anchors: { t: string; p: number }[] } };
    expect(posted.drawing.kind).toBe("ew_impulse");
    expect(posted.drawing.anchors).toHaveLength(6);
    onHighOrLow(calls, posted.drawing.anchors);

    const bar = page.getByRole("toolbar", { name: "Impulse wave settings" });
    await expect(bar).toBeVisible();
    await shot(page, "after-impulse-1440-dark");
    await bar.getByRole("button", { name: "Wave degree" }).click();
    const degrees = page.getByRole("radiogroup", { name: "Wave degree" });
    await expect(degrees.getByRole("radio")).toHaveCount(9);
    await shot(page, "after-degree-1440-dark");
    await degrees.getByRole("radio", { name: /Primary/ }).click();
    await expect.poll(() => calls.drawingPuts.length).toBe(1);
    expect((calls.drawingPuts[0].drawing as { wave?: unknown }).wave).toEqual({ degree: "primary" });
    await bar.getByRole("button", { name: "Wave labels" }).click();
    await expect.poll(() => calls.drawingPuts.length).toBe(2);
    expect((calls.drawingPuts[1].drawing as { wave?: unknown }).wave).toEqual({ degree: "primary", labels: false });
    await bar.getByRole("button", { name: "Wave labels" }).click();
    await expect.poll(() => calls.drawingPuts.length).toBe(3);

    await page.getByRole("button", { name: "Screenshot", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "Chart screenshot" });
    await expect(dialog.getByRole("img", { name: /Chart of NIFTY 50/ })).toBeVisible();
    await expect(dialog.getByRole("button", { name: "Download" })).toBeVisible();
    await expect(bar).toBeHidden();                                         // the selection was cleared for the picture
    await shot(page, "after-screenshot-1440-dark");
    const download = page.waitForEvent("download");
    await dialog.getByRole("button", { name: "Download" }).click();
    expect((await download).suggestedFilename()).toMatch(/^NIFTY-50_.+_\d{4}-\d{2}-\d{2}_\d{4}\.png$/);
  });
});

test.describe("Elliott wave tools 390", () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 1 });

  test("the Draw menu lists the wave tools; a correction by taps; Screenshot under More", async ({ page }) => {
    const calls = await open(page, "light");
    await page.getByRole("button", { name: "Drawing tools" }).first().click();
    const menu = page.getByRole("dialog", { name: "Drawing tools" });
    await expect(menu.getByRole("button", { name: "Impulse wave" })).toBeVisible();
    await expect(menu.getByRole("switch", { name: /Magnet/ })).toBeVisible();
    await shot(page, "after-draw-menu-390-light");
    await menu.getByRole("button", { name: "Correction wave" }).click();
    await placeWave(page, 4, false, true);
    await expect.poll(() => calls.drawingPosts.length).toBe(1);
    const posted = calls.drawingPosts[0] as { drawing: { kind: string; anchors: { t: string; p: number }[] } };
    expect(posted.drawing.kind).toBe("ew_correction");
    onHighOrLow(calls, posted.drawing.anchors);
    await shot(page, "after-correction-390-light");

    await page.getByRole("button", { name: "More chart controls" }).click();
    await page.getByRole("dialog", { name: "More chart controls" }).getByRole("button", { name: "Screenshot of the chart" }).click();
    const dialog = page.getByRole("dialog", { name: "Chart screenshot" });
    await expect(dialog.getByRole("img")).toBeVisible();
    await expectPhoneLayout(page);
    await shot(page, "after-screenshot-390-light");
  });
});
