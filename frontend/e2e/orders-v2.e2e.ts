import { expect, test, type Page } from "@playwright/test";
import { mockApi } from "./mockApi";
import { expectPhoneLayout } from "./phoneLayout";
import { T, mockTrading, type TradingMocks } from "./tradingMocks";

/**
 * UX-10 My trades wave: My trades › Orders with the `ui_v2` flag on (UI audit H5-H: today's fills table was 822 px in a
 * 322 px box at 390; H4-H: browser-locale times).
 * - ORD-RANGE: one period at a time - Today by default (the clock is 19 Oct 11:00 IST: 4 fills today), Yesterday is an
 *   empty day, a custom range comes from the address. `ORDRANGE_PROOF_DIR` (optional) receives the proof screenshots.
 * - Baselines `orders-v2-<width>-<theme>.png` at 390 and 1440. Every reply is hand-written, made-up data
 *   (e2e/fixtures/trading_v2.json). After an intended change:
 *   `npx playwright test --project=phone e2e/orders-v2.e2e.ts --update-snapshots`, check the new images, commit.
 */

const PROOF = process.env.ORDRANGE_PROOF_DIR;

async function open(page: Page, theme: "dark" | "light", mocks: TradingMocks = {}, path = "/positions/orders") {
  await page.clock.install({ time: new Date("2026-10-19T11:00:00+05:30") });
  await page.addInitScript((t) => {
    try {
      localStorage.setItem("atp_appearance", JSON.stringify({ theme: t }));
      localStorage.setItem("atp_install_dismissed", "1");
    } catch { /* storage unavailable */ }
  }, theme);
  await page.route(/fonts\.(googleapis|gstatic)\.com/, (r) => r.abort());
  await mockApi(page, { features: T.features as Record<string, boolean>, brokers: T.token_status as unknown[] });
  await mockTrading(page, mocks);
  await page.goto(path);
  await page.addStyleTag({ content: "*, *::before, *::after { font-family: 'DejaVu Sans', sans-serif !important; caret-color: transparent !important; }" });
  await page.waitForLoadState("networkidle");
  await expect(page.locator("main")).toBeVisible();
  await expect(page.locator("[aria-busy='true']")).toHaveCount(0, { timeout: 15_000 });
}

const THEMES = ["dark", "light"] as const;

test.describe("v2 orders 390 x 844", () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 1 });

  for (const theme of THEMES) {
    test(`looks the same (${theme})`, async ({ page }) => {
      await open(page, theme);
      await expect(page.locator("[data-page='orders-v2']")).toBeVisible();
      await expect(page).toHaveScreenshot(`orders-v2-390-${theme}.png`, { animations: "disabled", maxDiffPixelRatio: 0.02, timeout: 15_000 });
    });
  }

  for (const state of [{ name: "with fills" }, { name: "empty", empty: true }]) {
    test(`${state.name}: no sideways scroll, 44 px targets, nothing hidden behind the bottom bar`, async ({ page }) => {
      await open(page, "dark", state);
      await expect(page.locator("[data-page='orders-v2']")).toBeVisible();
      await expectPhoneLayout(page);
    });
  }

  test("a fill per row with Entry / Exit and an IST time; the filter shows exits only", async ({ page }) => {
    await open(page, "light");
    await expect(page.getByRole("navigation", { name: "My trades" }).getByRole("link", { name: "Orders" })).toHaveAttribute("aria-current", "page");
    const rows = page.locator("[data-fill]");
    expect(await rows.count()).toBeGreaterThan(0);
    await expect(page.locator("[data-page='orders-v2'] table")).toHaveCount(0);
    await expect(rows.first()).not.toContainText(/AM|PM/);
    await page.locator("[data-orders-filter]").getByRole("button", { name: "Exits" }).click();
    const exits = await rows.count();
    for (let i = 0; i < exits; i++) await expect(rows.nth(i)).toContainText("Exit");
    // Owner 15 Dec: a broker's order - the side (a Long's exit sells), Filled, the rate, and the exit's P&L.
    await expect(rows.first()).toContainText("SELL");
    await expect(rows.first()).toContainText("Filled");
    await expect(rows.first().locator("[data-fill-pnl]")).toContainText("660.00");
  });
});

test.describe("v2 orders 1440 desktop", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  for (const theme of THEMES) {
    test(`looks the same (${theme})`, async ({ page }) => {
      await open(page, theme);
      await expect(page.locator("[data-page='orders-v2']")).toBeVisible();
      await expect(page).toHaveScreenshot(`orders-v2-1440-${theme}.png`, { animations: "disabled", maxDiffPixelRatio: 0.02, timeout: 15_000 });
    });
  }
});

const tile = (page: Page, id: string) => page.locator(`[data-tile='${id}']`);
const period = (page: Page) => page.getByRole("group", { name: "Period" });

test.describe("ORD-RANGE: orders by period", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("default Today: exact counts (no +), Open now, only today's fills", async ({ page }) => {
    await open(page, "light");
    await expect(page).toHaveURL(/\/positions\/orders$/);
    await expect(period(page).getByRole("button", { name: "Today" })).toHaveAttribute("aria-pressed", "true");
    await expect(tile(page, "fills")).toContainText("4");
    await expect(tile(page, "entries")).toContainText("3");
    await expect(tile(page, "exits")).toContainText("1");
    await expect(tile(page, "open-now")).toContainText("Open now");
    await expect(tile(page, "open-now")).toContainText("3");
    await expect(page.locator("[data-block='summary']")).not.toContainText("+");
    await expect(page.locator("[data-fill]")).toHaveCount(4);
  });

  test("Yesterday: an empty day in words; the address keeps the range across a reload", async ({ page }) => {
    await open(page, "light");
    await period(page).getByRole("button", { name: "Yesterday" }).click();
    await expect(page).toHaveURL(/\?from=2026-10-18&to=2026-10-18$/);
    await expect(page.locator("main")).toContainText("No orders yesterday.");
    await expect(tile(page, "fills")).toContainText("0");
    await expect(tile(page, "open-now")).toContainText("3");                       // open now is not range-bound
    await page.reload();
    await expect(period(page).getByRole("button", { name: "Yesterday" })).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator("main")).toContainText("No orders yesterday.");
  });

  test("a custom range from a link: the dates, exact counts and only those fills", async ({ page }) => {
    await open(page, "light", {}, "/positions/orders?from=2026-10-13&to=2026-10-19");
    await expect(period(page).getByRole("button", { name: "Custom" })).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator("[data-orders-from]")).toHaveValue("2026-10-13");
    await expect(page.locator("[data-orders-to]")).toHaveValue("2026-10-19");
    await expect(tile(page, "fills")).toContainText("9");
    await expect(tile(page, "entries")).toContainText("6");
    await expect(tile(page, "exits")).toContainText("3");
    await expect(page.locator("[data-fill]")).toHaveCount(9);
    await page.locator("[data-orders-from]").fill("2026-10-16");
    await expect(page).toHaveURL(/\?from=2026-10-16&to=2026-10-19$/);
    await expect(tile(page, "fills")).toContainText("7");
  });

  test("the period stays while moving between My trades' tabs", async ({ page }) => {
    await open(page, "light");
    await period(page).getByRole("button", { name: "This week" }).click();
    const tabs = page.getByRole("navigation", { name: "My trades" });
    await tabs.getByRole("link", { name: "Positions" }).click();
    await expect(page).toHaveURL(/\/positions$/);
    await tabs.getByRole("link", { name: "Orders" }).click();
    await expect(period(page).getByRole("button", { name: "This week" })).toHaveAttribute("aria-pressed", "true");
  });

  test("an empty today offers yesterday", async ({ page }) => {
    await open(page, "dark", { empty: true });
    await expect(page.locator("main")).toContainText("No orders today.");
    await page.getByRole("button", { name: "Show yesterday" }).click();
    await expect(page).toHaveURL(/\?from=2026-10-18&to=2026-10-18$/);
    await expect(page.locator("main")).toContainText("No orders yesterday.");
  });
});

/** Proof for the owner (not baselines): Today, a custom range and an empty day at 360 (x2) and 1440. */
for (const size of [{ width: 360, height: 800, scale: 2 }, { width: 1440, height: 900, scale: 1 }]) {
  test.describe(`ORD-RANGE proof ${size.width}`, () => {
    test.skip(!PROOF, "ORDRANGE_PROOF_DIR not set");
    test.use({ viewport: { width: size.width, height: size.height }, deviceScaleFactor: size.scale, isMobile: size.width < 768, hasTouch: size.width < 768 });
    for (const shot of [
      { name: "today", path: "/positions/orders" },
      { name: "custom", path: "/positions/orders?from=2026-10-13&to=2026-10-19" },
      { name: "empty-day", path: "/positions/orders?from=2026-10-18&to=2026-10-18" },
    ]) {
      test(shot.name, async ({ page }) => {
        await open(page, "dark", {}, shot.path);
        await page.screenshot({ path: `${PROOF}/orders-range-${shot.name}-${size.width}.png`, fullPage: true, animations: "disabled" });
      });
    }
  });
}
