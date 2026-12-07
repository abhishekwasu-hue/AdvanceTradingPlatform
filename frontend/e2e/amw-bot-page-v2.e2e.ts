import { expect, test, type Page } from "@playwright/test";
import { mockApi } from "./mockApi";
import { expectPhoneLayout } from "./phoneLayout";

/**
 * AMW-BOT B6: the AMW A1 bot page at /deployments/amw-a1 (`ui_v2` + `amw_a1_bot`). Status first (On, Paper, the bot
 * software installed, the symbols, what his settings still lack), his bot settings (nothing pre-chosen; Live refused with
 * the server's reason; one change sends one value), the bot's recent signals with its outcome, its paper trades; the row
 * on the Trading bot page opens it. Not open for the organisation: the plain reason only.
 * - Baselines (NEW): `amw-bot-page-v2-{1440,390,360}-{light,dark}.png` (the page's content).
 * Every reply is made up (no real account or price). After an intended change:
 * `npx playwright test --project=phone e2e/amw-bot-page-v2.e2e.ts --update-snapshots`.
 * AMW_BOT_PROOF_DIR (optional): full-page screenshots there.
 */
const SHOT = { animations: "disabled" as const, maxDiffPixelRatio: 0.02, timeout: 15_000 };
const NOW = "2026-11-20T11:00:00+05:30";
type Theme = "light" | "dark";

const NEEDS = "Needs your setting: Instrument - its future or an option (AMW A1 bot settings)";
const PAGE = {
  available: true,
  status: { state: "on", reason: "On: each new signal is handled once, from your own settings.", flag_on: true, bot_on: true,
    engine_installed: true, symbols: ["NIFTY", "BANKNIFTY"], needs: [NEEDS] },
  settings: { on: true, mode: "PAPER", instrument: null, lots: null, expiry_rule: null, option_position: null, strike_rule: null,
    strike_offset: null, premium_stop_pct: null, chart_exit: false },
  choices: {
    mode: [["PAPER", "Paper"], ["LIVE", "Live"]], instrument: [["FUTURE", "Future"], ["OPTION", "Option"], ["STRUCTURE", "Option structure (you approve each one)"]],
    expiry_rule: [["NEAREST", "Nearest"], ["NEXT", "Next"], ["MONTHLY", "Monthly"]],
    option_position: [["BUY", "Bought"], ["WRITE", "Written (sold)"]],
    strike_rule: [["ATM", "At the money (ATM)"], ["ITM", "In the money"], ["OTM", "Out of the money"]],
  },
  can_edit: true,
  live_refusal: "Live trading is switched off by the admin, so only paper orders can be placed now. Exits always run.",
  signals: [
    { id: 12, symbol: "NIFTY", side: "buyer", timeframe: "5-minute", bar_end: "2026-11-20T10:35:00+05:30",
      text: "NIFTY 5-minute: Buyer area: 99–100, pullback reached the area.", status: "no_entry", reason: NEEDS, handled_at: null, mode: null },
    { id: 11, symbol: "BANKNIFTY", side: "seller", timeframe: "5-minute", bar_end: "2026-11-20T10:05:00+05:30",
      text: "BANKNIFTY 5-minute: Seller area: 210–212, breakout retest.", status: "entered", reason: null, handled_at: null, mode: "PAPER" },
  ],
  trades: [
    { id: 3, mode: "PAPER", symbol: "MADEUP26NOVFUT", direction: "SHORT", entry_time: "2026-11-20T10:06:00+05:30", entry_price: 211.5,
      quantity: 70, exit_time: null, exit_price: null, exit_reason: null, pnl: 420, instrument_kind: "FUTURE", lot_size: 35, expiry: null,
      option_position: null, underlying_symbol: "BANKNIFTY" },
    { id: 2, mode: "PAPER", symbol: "MADEUP26NOVFUT", direction: "LONG", entry_time: "2026-11-19T13:10:00+05:30", entry_price: 99.2,
      quantity: 75, exit_time: "2026-11-19T14:40:00+05:30", exit_price: 98.4, exit_reason: "Exit", pnl: -60, instrument_kind: "FUTURE",
      lot_size: 75, expiry: null, option_position: null, underlying_symbol: "NIFTY" },
  ],
};
const CLOSED = { ...PAGE, available: false, signals: [], trades: [], can_edit: false, live_refusal: null,
  status: { ...PAGE.status, state: "unavailable", reason: "The AMW A1 bot is not open for your organisation.", needs: [], symbols: [], bot_on: null } };

async function open(page: Page, o: { theme?: Theme; answer?: unknown; path?: string } = {}) {
  const saved: unknown[] = [];
  await page.clock.install({ time: new Date(NOW) });
  await page.addInitScript((t) => {
    try {
      localStorage.setItem("atp_appearance", JSON.stringify({ theme: t }));
      localStorage.setItem("atp_install_dismissed", "1");
      localStorage.setItem("atp_push_dismissed", "1");
    } catch { /* intentional: storage unavailable */ }
  }, o.theme ?? "light");
  await page.route(/fonts\.(googleapis|gstatic)\.com/, (r) => r.abort());
  await mockApi(page, { features: { ui_v2: true, amw_a1_bot: true }, brokers: [] });
  let answer = o.answer ?? PAGE;
  await page.route(/\/api(?:\/v1)?\/amw-a1-bot(\/settings)?$/, async (r) => {
    if (r.request().method() === "PUT") {
      const body = r.request().postDataJSON() as { values: Record<string, unknown> };
      saved.push(body);
      answer = { ...PAGE, settings: { ...PAGE.settings, ...body.values } };
    }
    return r.fulfill({ json: answer });
  });
  await page.goto(o.path ?? "/deployments/amw-a1");
  await expect(page.locator("[data-page='amw-bot'], [data-amw-bot-link]").first()).toBeVisible();
  await page.waitForLoadState("networkidle");
  return saved;
}

async function proof(page: Page, name: string) {
  const dir = process.env.AMW_BOT_PROOF_DIR;
  if (dir) await page.screenshot({ path: `${dir}/${name}.png`, fullPage: true });
}

async function noSideways(page: Page) {
  const r = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, width: window.innerWidth }));
  expect(r.scroll).toBeLessThanOrEqual(r.width);
}

const SIZES = [
  { name: "1440", width: 1440, height: 900, mobile: false },
  { name: "390", width: 390, height: 844, mobile: true },
  { name: "360", width: 360, height: 780, mobile: true },
];

for (const size of SIZES) {
  test.describe(`AMW A1 bot page ${size.name}`, () => {
    test.use({ viewport: { width: size.width, height: size.height }, isMobile: size.mobile, hasTouch: size.mobile, deviceScaleFactor: 1 });

    for (const theme of ["light", "dark"] as Theme[]) {
      test(`status, settings, signals and trades (${theme})`, async ({ page }) => {
        await open(page, { theme });
        const status = page.locator("[data-card='amw-status']");
        await expect(status.locator("[data-stat='state']")).toContainText("On");
        await expect(status.locator("[data-stat='mode']")).toContainText("PAPER");
        await expect(status.locator("[data-stat='engine']")).toContainText("Installed");
        await expect(status.locator("[data-needs]")).toContainText("Instrument - its future or an option");
        await expect(page.locator("[data-live-refusal]")).toContainText("Live trading is switched off");
        await expect(page.getByRole("radio", { name: "Live" })).toBeDisabled();
        await expect(page.locator("[data-signal]")).toHaveCount(2);
        await expect(page.locator("[data-signal='entered']")).toContainText("Seller area");
        await expect(page.locator("[data-trade='open']")).toContainText("2 lots");
        await noSideways(page);
        if (size.mobile) await expectPhoneLayout(page);
        await proof(page, `${size.name}-${theme}`);
        await expect(page.locator("[data-page='amw-bot']")).toHaveScreenshot(`amw-bot-page-v2-${size.name}-${theme}.png`, SHOT);
      });
    }
  });
}

test.describe("AMW A1 bot page 1440 desktop: actions", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("one change sends one value; the option fields show only for an option", async ({ page }) => {
    const saved = await open(page);
    await expect(page.locator("[data-field='option_position']")).toHaveCount(0);
    await page.locator("#amw-lots").fill("2");
    await page.getByRole("button", { name: "Save (1)" }).click();
    await expect.poll(() => saved.length).toBe(1);
    expect(saved[0]).toEqual({ values: { lots: 2 } });
    await page.locator("#amw-lots").fill("0");
    await expect(page.locator("#amw-lots-hint")).toHaveText("A whole number of 1 or more.");
    await expect(page.getByRole("button", { name: /^Save/ })).toBeDisabled();
  });

  test("the Trading bot page's row opens the bot's page", async ({ page }) => {
    await open(page, { path: "/deployments" });
    const row = page.locator("[data-amw-bot-link]");
    await expect(row).toContainText("AMW A1 bot");
    await expect(row).toContainText("Needs your setting: 1");
    await row.click();
    await expect(page).toHaveURL(/\/deployments\/amw-a1$/);
    await expect(page.locator("[data-card='amw-status']")).toBeVisible();
  });

  test("not open for the organisation: the plain reason, no form, no row on the Trading bot page", async ({ page }) => {
    await open(page, { answer: CLOSED });
    await expect(page.locator("[data-status-reason]")).toHaveText("The AMW A1 bot is not open for your organisation.");
    await expect(page.locator("[data-card='amw-settings']")).toHaveCount(0);
    await page.goto("/deployments");
    await page.waitForLoadState("networkidle");
    await expect(page.locator("[data-amw-bot-link]")).toHaveCount(0);
  });
});

// OPT-FIT P4: "Exit at the reading's levels" shows only for an option structure, fits a phone and saves on / off.
test.describe("AMW A1 bot page: exit at the reading's levels (390)", () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 1 });
  test("only for an option structure; off by default; saved when switched on", async ({ page }) => {
    const saved = await open(page, { theme: "dark", answer: { ...PAGE, settings: { ...PAGE.settings, instrument: "STRUCTURE" } } });
    const row = page.locator("[data-field='chart_exit']");
    await expect(row).toBeVisible();
    await expect(row).toContainText("Exit at the reading's levels");
    await expect(row.getByRole("switch")).toHaveAttribute("aria-checked", "false");
    await row.getByRole("switch").click();
    await noSideways(page);
    await row.scrollIntoViewIfNeeded();
    await proof(page, "chart-exit-390-dark");
    await page.getByRole("button", { name: /^Save/ }).click();
    await expect.poll(() => saved.length).toBe(1);
    expect((saved[0] as { values: Record<string, unknown> }).values).toEqual({ chart_exit: true });
  });

  test("hidden for a future", async ({ page }) => {
    await open(page, { answer: { ...PAGE, settings: { ...PAGE.settings, instrument: "FUTURE" } } });
    await expect(page.locator("[data-field='chart_exit']")).toHaveCount(0);
  });
});
