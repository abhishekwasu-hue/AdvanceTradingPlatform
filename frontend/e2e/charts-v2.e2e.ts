import { expect, test, type Locator, type Page } from "@playwright/test";
import { api, mockCharts, type ChartsCalls, type ChartsMocks } from "./chartsMocks";
import { mockApi } from "./mockApi";
import { readCards, textBudgetProblems, visibleWords } from "./textBudget";
import { expectPhoneLayout } from "./phoneLayout";
import { warnOnManySolidBrand } from "./solidBrand";
import { comboOptions, expectComboValue, pickOption, choose } from "./combobox";

// Chart + colour order Part 3 (CC-8): a warning annotation, never a failure, when a screen shows more than one solid
// brand button (the one main action per screen).
test.afterEach(async ({ page }, testInfo) => { await warnOnManySolidBrand(page, testInfo); });

/**
 * UI2-4b2 (UI v2 proposal §6, Charts page plan §3): the v2 Charts page with the `ui_v2` flag on.
 * - Baselines `charts-v2-<width>-<theme>.png` at 1440 and 390, and (M86) the no-broker chart on D `charts-v2-gate-1440-light.png`.
 *   The old pages' baselines are untouched: with the flag off nothing changes (the last test, and mobile.e2e.ts).
 * - Every timeframe loads, full screen enters and leaves, no grid by default, the gate with no broker, the chart theme
 *   saved on the server and read back after a reload, and the chart built once (React wiring).
 * - WL1: the read-only system lists (groups `charts-v2-watchlist-system-1440-light.png`, phone sheet
 *   `charts-v2-390-sheet-system-light.png`): a first open shows Indices, search, sort, Copy to my list. Without system
 *   lists (every older test: the route answers 404) the panel is as before, so the UI2-4c baselines are unchanged.
 * - UI2-4c: the watchlist (column `charts-v2-watchlist-1440-<theme>.png`, phone sheet `charts-v2-390-sheet-light.png`),
 *   versioned saves, the batch quotes, the drawing rail (a new drawing sends its timeframe; Delete all asks first) and
 *   the phone's drawing menu. The watchlist only with the `watchlists` flag on.
 * - UI2-4d: the Multi-chart tab (`charts-v2-multi-1440-<theme>.png`, `charts-v2-multi-390-<theme>.png`) - only with
 *   `chart_workspace` on, two charts for a new trader, grids, link groups, a saved layout's PUT read back, "Open in
 *   Chart tab", old `?workspace=1` links, the shared reads (one per symbol and timeframe) and the reads a hidden tab or
 *   an off-screen cell does not make.
 * - UI2-4e: an old `?chart=` window link opens the Chart tab under `ui_v2` (its timeframe and exchange; unchanged with
 *   the flag off), and the "Live" / "Price delayed" chip on the Chart tab and the Multi-chart cells (page.clock).
 * - Owner 21 Nov: the selected drawing's bar (`charts-v2-drawing-bar-1440-<theme>.png`, `charts-v2-drawing-bar-390-<theme>.png`,
 *   the chart area only): restyle, delete without a question, Undo; docked low on a phone. DRAW_SHOTS=<dir> also writes
 *   full-page screenshots for the comparison page.
 * Every reply is made-up data (e2e/chartsMocks.ts): no real account, price or id.
 * After an intended change: `npx playwright test --project=phone e2e/charts-v2.e2e.ts --update-snapshots`, check the
 * new images, commit.
 */

const CONNECTED = [{ broker_name: "upstox", account_label: "primary", token_status: "VALID", token_expires_at: null, last_verified_at: null,
  needs_login: false, oauth_supported: true, oauth_callback_url: null, login_url_supported: false, code_param: null }];

interface Setup extends ChartsMocks {
  flag?: boolean; brokers?: unknown[]; path?: string; intro?: boolean;
  /** UI2-4c: the `watchlists` flag on as well. */
  watch?: boolean;
  /** UI2-4d: the `chart_workspace` flag (default on). */
  workspace?: boolean;
  /** More localStorage for the first load (e.g. this user's recent symbols). */
  storage?: Record<string, string>;
  /** More routes, registered after the mocks so they answer first. */
  before?: (page: Page) => Promise<void>;
  /** Wait for the network to settle after loading (off when a test holds a reply). */
  settle?: boolean;
}

async function open(page: Page, theme: "dark" | "light", setup: Setup = {}): Promise<ChartsCalls> {
  const { flag = true, brokers = CONNECTED, path = "/charts", intro = false, storage = {}, before, settle = true, watch = false, workspace = true, ...mocks } = setup;
  await page.clock.install({ time: new Date("2026-10-19T11:00:00+05:30") });
  await page.addInitScript(([t, intro, storage]) => {
    try {
      // Only on the first load of a test: a reload keeps what the page itself stored.
      if (sessionStorage.getItem("e2e_seeded")) return;
      sessionStorage.setItem("e2e_seeded", "1");
      localStorage.setItem("atp_appearance", JSON.stringify({ theme: t }));
      localStorage.setItem("atp_install_dismissed", "1");
      if (!intro) localStorage.setItem("atp_page_intro_dismissed:2", JSON.stringify(["charts"]));
      for (const [k, v] of Object.entries(storage)) localStorage.setItem(k, v);
    } catch { /* storage unavailable */ }
  }, [theme, intro, storage] as const);
  await page.route(/fonts\.(googleapis|gstatic)\.com/, (r) => r.abort());
  await mockApi(page, { features: flag ? { ui_v2: true, chart_workspace: workspace, ...(watch ? { watchlists: true } : {}) } : undefined, brokers });
  const calls = await mockCharts(page, mocks);
  await before?.(page);
  await page.goto(path);
  await page.addStyleTag({ content: "*, *::before, *::after { font-family: 'DejaVu Sans', sans-serif !important; caret-color: transparent !important; }" });
  if (settle) await page.waitForLoadState("networkidle");
  return calls;
}

/** The first read a mounted chart page sends: the Chart tab's bars, or the Multi-chart tab's saved layouts. */
const CANDLES_READ = { method: "POST", path: /\/market-data\/candles$/ };
const LAYOUTS_READ = { method: "GET", path: /\/charts\/layouts$/ };
type Read = typeof CANDLES_READ;
/** Resolves once the page has sent `read` and its answer came. Call it before the navigation that causes the read. */
function answered(page: Page, read: Read) {
  return page.waitForResponse((r) => r.request().method() === read.method && read.path.test(new URL(r.url()).pathname));
}

/**
 * A reload boots the whole app again (sign-in, flags, the shell and its reads, the page's own chunk) before the page
 * mounts. open() waits for the first load; a bare reload did not, so the 5 s checks after it raced the boot under CI
 * load. The page sends its own first read only once it is mounted: that answer is the readiness signal.
 */
async function reloadMounted(page: Page, read: Read) {
  const mounted = answered(page, read);
  await page.reload();
  await mounted;
}

/** The chart is drawn: the library's canvas is there and the bars came. */
async function chartReady(page: Page) {
  await expect(page.locator("[data-page='charts-v2'] .tv-lightweight-charts canvas").first()).toBeVisible();
  await expect(page.getByText("Loading prices…")).toHaveCount(0);
}

/** Distinct opaque colours in a band of the price pane's canvases, `rows` px from the top (no candles reach there). */
async function bandColours(page: Page): Promise<number> {
  return page.evaluate(() => {
    const cell = document.querySelector("[data-page='charts-v2'] .tv-lightweight-charts table tr td:nth-child(2)");
    const seen = new Set<string>();
    for (const c of cell ? [...cell.querySelectorAll("canvas")] : []) {
      const ctx = c.getContext("2d");
      if (!ctx || !c.width) continue;
      const { data } = ctx.getImageData(0, 4, c.width, 6);
      for (let i = 0; i < data.length; i += 4) if (data[i + 3] > 200) seen.add(`${data[i]},${data[i + 1]},${data[i + 2]}`);
    }
    return seen.size;
  });
}

const THEMES = ["light", "dark"] as const;

/** Made-up lists (UI2-4c): index names with spaces and their exchange, and a second list. */
const LISTS = [
  { id: 1, name: "Indices", items: [{ symbol: "NIFTY 50", exchange: "NSE" }, { symbol: "NIFTY BANK", exchange: "NSE" }, { symbol: "FINNIFTY", exchange: "NSE" }, { symbol: "SENSEX", exchange: "BSE" }] },
  { id: 2, name: "Banks", items: [{ symbol: "HDFCBANK", exchange: "NSE" }, { symbol: "ICICIBANK", exchange: "NSE" }] },
];
const WATCH: Setup = { watch: true, watchlists: LISTS };

/** WL1: made-up system lists (read-only), as `GET /watchlists/system` and `/watchlists/system/{key}` answer them. */
const sysList = (key: string, group: string, label: string, name: string, items: { symbol: string; exchange: string; name: string }[]) =>
  ({ key, group, group_label: label, name, count: items.length, read_only: true, refreshed_at: "2026-10-18T13:00:00Z", items });
const SYS_LISTS = [
  sysList("indices", "INDICES", "Indices", "Indices", [{ symbol: "NIFTY 50", exchange: "NSE", name: "NIFTY 50" },
    { symbol: "NIFTY BANK", exchange: "NSE", name: "NIFTY BANK" }, { symbol: "SENSEX", exchange: "BSE", name: "SENSEX" }]),
  sysList("index-niftybank", "INDEX_STOCKS", "Index stocks", "NIFTY BANK stocks (3)", [{ symbol: "HDFCBANK", exchange: "NSE", name: "Made-up Bank A" },
    { symbol: "ICICIBANK", exchange: "NSE", name: "Made-up Bank B" }, { symbol: "AXISBANK", exchange: "NSE", name: "Made-up Bank C" }]),
  sysList("sector-banking", "SECTORS", "Sectors", "Banking", [{ symbol: "AXISBANK", exchange: "NSE", name: "Made-up Bank C" },
    { symbol: "HDFCBANK", exchange: "NSE", name: "Made-up Bank A" }, { symbol: "ICICIBANK", exchange: "NSE", name: "Made-up Bank B" },
    { symbol: "SBIN", exchange: "NSE", name: "Made-up Bank D" }]),
  sysList("sector-it", "SECTORS", "Sectors", "IT", [{ symbol: "INFY", exchange: "NSE", name: "Made-up Software A" },
    { symbol: "TCS", exchange: "NSE", name: "Made-up Software B" }]),
];
const SYSTEM = {
  groups: ["INDICES", "INDEX_STOCKS", "SECTORS"].map((g) => {
    const lists = SYS_LISTS.filter((l) => l.group === g);
    return { group: g, label: lists[0].group_label, lists: lists.map(({ items, ...summary }) => ({ ...summary, count: items.length })) };
  }),
  lists: Object.fromEntries(SYS_LISTS.map((l) => [l.key, l])),
};
const symbols = (body: Record<string, unknown> | null) => (body?.items as { symbol: string }[]).map((i) => i.symbol);

/** The watchlist's rows, as shown. */
const rows = (page: Page) => page.getByRole("list", { name: /^Symbols in / }).locator("[data-row]");
const SHOT = { animations: "disabled" as const, maxDiffPixelRatio: 0.02, timeout: 15_000 };

/** CT-1 L1: on a phone the watchlist is a row under the toolbar's More. */
async function openWatchlistSheet(page: Page) {
  await page.getByRole("button", { name: "More chart controls" }).click();
  await page.getByRole("dialog", { name: "More chart controls" }).getByRole("button", { name: "Watchlist", exact: true }).click();
}

test.describe("v2 Charts 1440 desktop", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  for (const theme of THEMES) {
    test(`looks the same (${theme})`, async ({ page }) => {
      await open(page, theme);
      await chartReady(page);
      await page.mouse.move(0, 0);
      await expect(page).toHaveScreenshot(`charts-v2-1440-${theme}.png`, SHOT);
    });
  }

  test("no broker stored (M86): the chart on D from NSE's end-of-day files under one line, never the gate", async ({ page }) => {
    const calls = await open(page, "light", { brokers: [] });
    await expect(page.locator("[data-broker-gate]")).toHaveCount(0);
    await expect(page.locator("[data-no-broker='page']")).toContainText("last close from NSE's end-of-day files");
    await expect(page.locator("[data-page='charts-v2']")).toBeVisible();
    // Without a broker an intraday chart has no bars: the chart opens on D (the saved view is not changed).
    await expect.poll(() => calls.candles.map((c) => c.timeframe)).toContain("day");
    expect(calls.candles.at(-1)?.timeframe).toBe("day");
    await expect(page.getByText(/sample/i)).toHaveCount(0);
    await expect(page).toHaveScreenshot("charts-v2-gate-1440-light.png", SHOT);
  });

  test("every timeframe button loads its own history; day, week and month ask for the forming bar", async ({ page }) => {
    const calls = await open(page, "light");
    await chartReady(page);
    const group = page.getByRole("group", { name: "Timeframe" });
    // TF-1: the starred favourites (default 5m, 15m, 1H, D) beside one dropdown that holds every timeframe.
    await expect(group.getByRole("button")).toHaveText(["5m", "15m", "1H", "D", ""]);
    await expect(group.getByRole("button", { name: "5 min", exact: true })).toHaveAttribute("aria-pressed", "true");
    const ids: Record<string, string> = { "1 min": "1min", "3 min": "3min", "5 min": "5min", "15 min": "15min", "30 min": "30min", "1 hour": "60min", Daily: "day", Weekly: "week",
      Monthly: "month" };
    for (const [label, tf] of Object.entries(ids)) {
      const inRow = group.getByRole("button", { name: label, exact: true });
      const starred = (await inRow.count()) > 0;
      if (starred) await inRow.click();
      else {
        await group.getByRole("button", { name: /^Timeframe: / }).click();
        await page.getByRole("menu", { name: "Timeframes" }).getByRole("menuitemradio", { name: label, exact: true }).click();
      }
      if (starred) await expect(inRow).toHaveAttribute("aria-pressed", "true");
      else await expect(group.getByRole("button", { name: `Timeframe: ${label}`, exact: true })).toBeVisible();
      await expect.poll(() => calls.candles.some((c) => c.timeframe === tf && !c.before)).toBe(true);
      await chartReady(page);
      const first = calls.candles.find((c) => c.timeframe === tf && !c.before)!;
      expect(first.forming, tf).toBe(["day", "week", "month"].includes(tf));
      expect(first.volume_from_future).toBe(true);
    }
    const lookback = Object.fromEntries(calls.candles.filter((c) => !c.before).map((c) => [c.timeframe, c.lookback_days]));
    expect(lookback).toMatchObject({ "1min": 5, "5min": 10, "60min": 30, day: 730, week: 1826, month: 7300 });
  });

  test("week and month are offered only when the server supports them", async ({ page }) => {
    await open(page, "light", { timeframes: ["1min", "3min", "5min", "15min", "30min", "60min", "day"] });
    await chartReady(page);
    await expect(page.getByRole("group", { name: "Timeframe" }).getByRole("button")).toHaveText(["5m", "15m", "1H", "D", ""]);
    await page.getByRole("group", { name: "Timeframe" }).getByRole("button", { name: /^Timeframe: / }).click();
    await expect(page.getByRole("menuitemradio")).toHaveText(["1 min", "3 min", "5 min", "15 min", "30 min", "1 hour", "Daily"]);
  });

  test("older history: scrolling back asks once, and not again after the broker had none", async ({ page }) => {
    const calls = await open(page, "light");
    await chartReady(page);
    const plot = page.locator("[data-page='charts-v2'] .tv-lightweight-charts").first();
    const box = (await plot.boundingBox())!;
    for (let i = 0; i < 6; i += 1) {
      await page.mouse.move(box.x + box.width / 2, box.y + box.height / 3);
      await page.mouse.wheel(0, 400);                                          // zoom out: the oldest bars come near
    }
    const older = () => calls.candles.filter((c) => c.before).length;
    await expect.poll(older).toBe(1);
    const status = page.getByText("Loading older bars…");
    await expect(status).toHaveCount(0);                                       // answered: the broker has nothing older
    for (let i = 0; i < 4; i += 1) await page.mouse.wheel(0, 400);              // still at the oldest bar, still asking
    // Two frames: the chart has handled the scroll; a request let out would show "Loading older bars…" at once.
    await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(null)))));
    await expect(status).toHaveCount(0);
    expect(older()).toBe(1);
  });

  test("CHART-FS (owner 16 Dec): in the browser's own full screen the screenshot panel opens on top and the drawing rail is there", async ({ page }) => {
    await open(page, "dark");
    await chartReady(page);
    const root = page.locator("[data-page='charts-v2']");
    await page.getByRole("button", { name: "Full screen", exact: true }).click();
    await expect(root).toHaveAttribute("data-fullscreen", "on");
    const native = await page.evaluate(() => document.fullscreenElement?.getAttribute("data-page") ?? null);
    if (process.env.CHART_FS_SHOTS) {                     // the proof: the screenshot panel opened in full screen
      await page.getByRole("button", { name: "Screenshot", exact: true }).click();
      await page.waitForTimeout(400);
      await page.screenshot({ path: `${process.env.CHART_FS_SHOTS}/${process.env.CHART_FS_TAG ?? "after"}-fullscreen.png`, animations: "disabled" });
      await page.keyboard.press("Escape");
      await expect(root).toHaveAttribute("data-fullscreen", "on");
    }
    await expect(page.getByRole("button", { name: "More drawing tools" })).toBeVisible();
    await expect(page.getByRole("button", { name: "More drawing tools" })).toHaveAttribute("title", /Fib retracement, Fib extension, Parallel channel, Vertical line/);
    await page.getByRole("button", { name: "Screenshot", exact: true }).click();
    const panel = page.getByRole("dialog", { name: "Chart screenshot" });
    await expect(panel).toBeVisible();
    // inside the full-screen element, where the browser shows it (outside it nothing is painted)
    if (native) expect(await panel.evaluate((el) => !!document.fullscreenElement?.contains(el))).toBe(true);
    await page.keyboard.press("Escape");
    await expect(panel).toHaveCount(0);
  });

  test("full screen: the button and F enter, Escape leaves; F in the symbol field types an F", async ({ page }) => {
    await open(page, "light");
    await chartReady(page);
    const root = page.locator("[data-page='charts-v2']");
    await expect(root).toHaveAttribute("data-fullscreen", "off");
    await page.getByRole("button", { name: "Full screen", exact: true }).click();
    await expect(root).toHaveAttribute("data-fullscreen", "on");
    await expect(page.getByRole("toolbar", { name: "Chart controls" })).toBeVisible();          // the top bar comes along
    await page.keyboard.press("Escape");
    await expect(root).toHaveAttribute("data-fullscreen", "off");
    await page.locator("body").click({ position: { x: 5, y: 5 } });
    await page.keyboard.press("f");
    await expect(root).toHaveAttribute("data-fullscreen", "on");
    await page.keyboard.press("f");
    await expect(root).toHaveAttribute("data-fullscreen", "off");
    await page.getByRole("combobox", { name: "Symbol" }).click();
    await page.keyboard.press("f");
    await expect(root).toHaveAttribute("data-fullscreen", "off");
    await expect(page.getByRole("combobox", { name: "Symbol" })).toHaveValue(/^f$/i);
  });

  test("no grid by default; the grid switch draws it in place", async ({ page }) => {
    await open(page, "dark");
    await chartReady(page);
    await page.mouse.move(0, 0);
    await expect(page.locator("[data-chart-grid]")).toHaveAttribute("data-chart-grid", "off");
    expect(await bandColours(page)).toBe(1);                                   // the solid background only
    await page.getByRole("button", { name: "Chart settings" }).click();
    await page.getByRole("switch", { name: "Grid lines" }).check();
    await expect(page.locator("[data-chart-grid]")).toHaveAttribute("data-chart-grid", "on");
    await expect.poll(() => bandColours(page)).toBeGreaterThan(1);
  });

  test("the chart theme is saved on the server and read back after a reload", async ({ page }) => {
    const calls = await open(page, "light");
    await chartReady(page);
    await expect(page.locator("[data-chart-theme]")).toHaveAttribute("data-chart-theme", "light");
    await page.getByRole("button", { name: "Chart settings" }).click();
    await page.getByRole("radio", { name: "Dark" }).click();
    await expect(page.locator("[data-chart-theme]")).toHaveAttribute("data-chart-theme", "dark");
    await expect.poll(() => calls.prefsPuts.length).toBe(1);
    expect(calls.prefsPuts[0]).toMatchObject({ version: "1", body: { theme: "dark", grid: false, indicators: { volume: true, rsi: true } } });
    // Not this browser's copy: the server's answer decides after the reload.
    await page.evaluate(() => { for (const k of Object.keys(localStorage)) if (k.startsWith("atp_chart_prefs:")) localStorage.removeItem(k); });
    await reloadMounted(page, CANDLES_READ);
    await chartReady(page);
    await expect(page.locator("[data-chart-theme]")).toHaveAttribute("data-chart-theme", "dark");
    await expect(page.locator("html")).not.toHaveAttribute("data-theme", "dark");          // the app stays light
  });

  test("React wiring: the chart is built once, a theme change and a pane change apply in place, leaving the page removes it", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.addInitScript(() => {
      const w = window as unknown as { __charts: number };
      w.__charts = 0;
      new MutationObserver((records) => {
        for (const r of records) for (const n of r.addedNodes) if (n instanceof HTMLElement && n.classList.contains("tv-lightweight-charts")) w.__charts += 1;
      }).observe(document, { childList: true, subtree: true });
    });
    await open(page, "light");
    await chartReady(page);
    const built = () => page.evaluate(() => (window as unknown as { __charts: number }).__charts);
    expect(await built()).toBe(1);
    await page.locator("[data-page='charts-v2'] .tv-lightweight-charts").evaluate((e) => { (e as HTMLElement).dataset.probe = "same"; });
    await page.getByRole("button", { name: "Chart settings" }).click();
    await page.getByRole("radio", { name: "Dark" }).click();
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: /^Indicators/ }).click();
    await page.getByRole("switch", { name: /RSI/ }).click();
    await page.getByRole("switch", { name: /EMA 9/ }).click();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("list", { name: "Price lines" })).toContainText("EMA 9");
    await page.getByRole("group", { name: "Timeframe" }).getByRole("button", { name: "15 min", exact: true }).click();
    await chartReady(page);
    expect(await built()).toBe(1);
    await expect(page.locator("[data-page='charts-v2'] .tv-lightweight-charts")).toHaveAttribute("data-probe", "same");
    await page.getByRole("navigation").getByRole("link", { name: "Signals" }).first().click();
    await expect(page).toHaveURL(/\/signals$/);
    await expect(page.locator(".tv-lightweight-charts")).toHaveCount(0);
    expect(errors).toEqual([]);
  });

  test("the Indicators menu: three groups, search, a removed pane is gone and stays gone after a reload", async ({ page }) => {
    const calls = await open(page, "light");
    await chartReady(page);
    await page.getByRole("button", { name: /^Indicators/ }).click();
    const menu = page.getByRole("dialog", { name: "Indicators" });
    // M96 N1: the one layer of the v2 chart (ui_v2) - the expected move from the option prices; flagged layers stay hidden
    await expect(menu.locator("section")).toHaveCount(3);
    await expect(menu.getByRole("region")).toHaveText([/On this chart/, /Popular/, /Layers/]);
    await expect(menu.getByRole("switch", { name: /Expected move \(from the option prices\)/ })).toHaveAttribute("aria-checked", "false");
    await expect(menu.getByRole("button", { name: "What is VWAP?" })).toBeVisible();
    await menu.getByRole("textbox", { name: "Search indicators" }).fill("average");
    await expect(menu.getByRole("switch")).toHaveText(["EMA 9", "EMA 21", "SMA 50", "VWAP"]);
    await menu.getByRole("textbox", { name: "Search indicators" }).fill("");
    await menu.getByRole("switch", { name: "Volume", exact: true }).click();
    await expect(menu.getByRole("switch", { name: "Volume", exact: true })).toHaveAttribute("aria-checked", "false");
    await expect.poll(() => calls.prefsPuts.at(-1)?.body).toMatchObject({ indicators: { volume: false, rsi: true } });
    await page.keyboard.press("Escape");                                       // closes, focus back on the button
    await expect(menu).toHaveCount(0);
    await expect(page.getByRole("button", { name: /^Indicators/ })).toBeFocused();
    await expect(page.getByRole("button", { name: /^Indicators/ })).toHaveAttribute("aria-haspopup", "dialog");
    await page.getByRole("button", { name: "Chart settings" }).click();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("button", { name: "Chart settings" })).toBeFocused();
    await reloadMounted(page, CANDLES_READ);
    await chartReady(page);
    await page.getByRole("button", { name: /^Indicators/ }).click();
    await expect(page.getByRole("switch", { name: "Volume", exact: true })).toHaveAttribute("aria-checked", "false");
  });

  test("the market state chip and the symbol picker", async ({ page }) => {
    await open(page, "light", { market: "closed" });
    await chartReady(page);
    await expect(page.locator("[data-market]")).toHaveText("Closed · opens Tue 09:15");
    await page.getByRole("combobox", { name: "Symbol" }).fill("bank");
    const list = page.getByRole("listbox", { name: "Matching symbols" });
    await expect(list.getByRole("option")).toHaveCount(2);
    await expect(list.getByRole("option").first()).toContainText("NSE");                    // the exchange chip
    await list.getByRole("option", { name: /NIFTY BANK/ }).click();
    await expect(page).toHaveURL(/\/charts\/NIFTY%20BANK$/);
    await chartReady(page);
  });

  test("review: Enter right after typing opens the typed symbol, never a recent or earlier row", async ({ page }) => {
    // The search is held until after Enter, so Enter lands before any answer however slow the runner is.
    let release: () => void = () => undefined;
    const held = new Promise<void>((r) => { release = r; });
    await open(page, "light", {
      storage: { "atp_recent_symbols:2": JSON.stringify([{ symbol: "TCS", exchange: "NSE" }]) },
      before: (p) => p.route(/\/api(?:\/v1)?\/instrument-master\/search/, async (r) => {
        await held;
        await r.fulfill({ json: [{ tradingsymbol: "NIFTY BANK", exchange: "NSE", name: "Nifty Bank", instrument_type: "INDEX" }] });
      }),
    });
    await chartReady(page);
    const field = page.getByRole("combobox", { name: "Symbol" });
    await field.click();
    await expect(page.getByRole("listbox", { name: "Recent symbols" }).getByRole("option")).toHaveText([/TCS/]);
    await field.press("Enter");                                                // unchanged field: stays on NIFTY 50
    await expect(page).toHaveURL(/\/charts$/);
    await field.click();
    await field.fill("reliance");
    await expect(page.getByRole("listbox")).toHaveCount(0);                    // the recent rows are not shown as matches
    await field.press("Enter");                                                // before the search answers
    await expect(page).toHaveURL(/\/charts\/RELIANCE$/);
    release();
  });

  test("review: leaving the symbol field closes its list, so F works again", async ({ page }) => {
    await open(page, "light");
    await chartReady(page);
    await page.getByRole("combobox", { name: "Symbol" }).click();
    await expect(page.getByRole("listbox")).toHaveCount(0);                    // no recent symbols yet for this user
    await page.getByRole("combobox", { name: "Symbol" }).fill("bank");
    await expect(page.getByRole("listbox", { name: "Matching symbols" })).toBeVisible();
    await page.keyboard.press("Tab");
    await expect(page.getByRole("listbox")).toHaveCount(0);
    await expect(page.getByRole("combobox", { name: "Symbol" })).toHaveValue("NIFTY 50");
    await page.keyboard.press("f");
    await expect(page.locator("[data-page='charts-v2']")).toHaveAttribute("data-fullscreen", "on");
  });

  test("review: a stored week waits for the server's timeframes instead of loading 5m first", async ({ page }) => {
    let release: () => void = () => undefined;
    const held = new Promise<void>((r) => { release = r; });
    const calls = await open(page, "light", {
      storage: { "atp_charts_view:2": JSON.stringify({ timeframe: "week", type: "candles", overlays: [], layers: [] }) },
      settle: false,
      before: (p) => p.route(/\/api(?:\/v1)?\/market-data\/sources$/, async (r) => {
        await held;
        await r.fulfill({ json: { sources: [], usable: true, timeframes: ["1min", "3min", "5min", "15min", "30min", "60min", "day", "week", "month"] } });
      }),
    });
    await expect(page.getByText("Loading prices…")).toBeVisible();
    expect(calls.candles).toEqual([]);
    release();
    await chartReady(page);
    expect(calls.candles.filter((c) => !c.before).map((c) => c.timeframe)).toEqual(["week"]);
    await expect(page.getByRole("group", { name: "Timeframe" }).getByRole("button", { name: "Timeframe: Weekly", exact: true })).toBeVisible();
  });

  test("the chart theme light on a dark app", async ({ page }) => {
    await open(page, "dark", { prefs: { theme: "light" } });
    await chartReady(page);
    await expect(page.locator("[data-chart-theme]")).toHaveAttribute("data-chart-theme", "light");
    await page.mouse.move(0, 0);
    await expect(page).toHaveScreenshot("charts-v2-chartlight-on-dark-1440.png", SHOT);
  });
});

test.describe("TF-1: one timeframe control (favourites + grouped dropdown)", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  // TF1_SHOTS=<dir>: the open dropdown for the owner's comparison page (desktop + phone, light + dark); no baselines kept.
  for (const theme of THEMES) for (const [w, h] of [[1440, 900], [390, 844]] as const) {
    test(`the open dropdown (${w}, ${theme})`, async ({ page }) => {
      test.skip(!process.env.TF1_SHOTS, "TF1_SHOTS only");
      await page.setViewportSize({ width: w, height: h });
      await open(page, theme);
      await chartReady(page);
      await page.getByRole("group", { name: "Timeframe" }).getByRole("button", { name: /^Timeframe: / }).click();
      await expect(page.getByRole("menu", { name: "Timeframes" })).toBeVisible();
      await page.screenshot({ path: `${process.env.TF1_SHOTS}/tf1-dropdown-${w}-${theme}.png`, animations: "disabled" });
    });
  }

  test("the dropdown button never says More: a timeframe icon while the pick is a starred button (desktop)", async ({ page }) => {
    await open(page, "light");
    await chartReady(page);
    const button = page.getByRole("group", { name: "Timeframe" }).getByRole("button", { name: /^Timeframe: / });
    await expect(button.locator("[data-timeframe-icon]")).toBeVisible();
    await expect(button).not.toContainText("More");
  });

  test("phone: the list is a bottom sheet above the bottom nav that scrolls inside to the last group", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await open(page, "light");
    await chartReady(page);
    const button = page.getByRole("group", { name: "Timeframe" }).getByRole("button", { name: /^Timeframe: / });
    await expect(button).not.toContainText("More");
    await button.click();
    const menu = page.getByRole("menu", { name: "Timeframes" });
    await expect(menu).toHaveAttribute("data-sheet", "true");
    const sheet = (await menu.boundingBox())!;
    const nav = (await page.locator(".bottom-nav").boundingBox())!;
    expect(sheet.x).toBe(0);
    expect(sheet.width).toBe(390);
    expect(sheet.y + sheet.height).toBeLessThanOrEqual(nav.y + 1);   // sits on top of the bottom nav, never under it
    const last = menu.locator('[data-timeframe-group="Months"]');
    await last.scrollIntoViewIfNeeded();
    await expect(last).toBeInViewport();
    await page.locator("[data-timeframe-backdrop]").click({ position: { x: 20, y: 20 } });
    await expect(menu).toBeHidden();
  });

  test("star a timeframe, add a custom interval, refuse one that cannot be shown, and open the box by typing a digit", async ({ page }) => {
    const calls = await open(page, "light");
    await chartReady(page);
    const group = page.getByRole("group", { name: "Timeframe" });
    await group.getByRole("button", { name: /^Timeframe: / }).click();
    const menu = page.getByRole("menu", { name: "Timeframes" });
    await expect(menu.getByRole("group")).toHaveCount(5);
    await expect(menu.getByRole("menuitemradio", { name: "5 min", exact: true })).toBeFocused();
    await page.keyboard.press("ArrowDown");
    await expect(menu.getByRole("menuitemradio", { name: "15 min", exact: true })).toBeFocused();
    await menu.getByRole("button", { name: "Add 3 min to favourites" }).click();
    await expect.poll(() => calls.prefsPuts.at(-1)?.body).toMatchObject({ timeframe_favourites: ["3min", "5min", "15min", "60min", "day"] });
    await expect(group.getByRole("button", { name: "3 min", exact: true })).toBeVisible();
    await menu.getByRole("menuitem", { name: "Add custom interval" }).click();
    await page.getByLabel("Interval length").fill("2");
    await choose(page, page.getByLabel("Interval unit"), "hours");
    await menu.getByRole("button", { name: "Add", exact: true }).click();
    await expect(menu.getByRole("alert")).toHaveText(/A 2 hours chart is not available yet/);
    await choose(page, page.getByLabel("Interval unit"), "minutes");
    await page.getByLabel("Interval length").fill("30");
    await menu.getByRole("button", { name: "Add", exact: true }).click();
    await expect(menu).toHaveCount(0);
    await expect(group.getByRole("button", { name: "30 min", exact: true })).toHaveAttribute("aria-pressed", "true");
    await expect.poll(() => calls.candles.some((c) => c.timeframe === "30min" && !c.before)).toBe(true);
    await page.locator("[data-page='charts-v2'] .tv-lightweight-charts").first().click();
    await page.keyboard.press("6");
    await expect(page.getByLabel("Interval length")).toHaveValue("6");
  });
});

test.describe("v2 Charts 1440: watchlist and drawing rail (UI2-4c)", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  for (const theme of THEMES) {
    test(`the watchlist column looks the same (${theme})`, async ({ page }) => {
      const calls = await open(page, theme, WATCH);
      await chartReady(page);
      await expect(rows(page)).toHaveCount(4);
      await expect(rows(page).first()).toContainText(/\d/);                  // the batch quote came
      expect(calls.quotes[0]).toEqual(LISTS[0].items);
      await page.mouse.move(0, 0);
      await expect(page).toHaveScreenshot(`charts-v2-watchlist-1440-${theme}.png`, SHOT);
    });
  }

  test("a watchlist row opens its symbol; the timeframe and a picked drawing tool stay (CHP-2)", async ({ page }) => {
    const calls = await open(page, "light", WATCH);
    await chartReady(page);
    await page.getByRole("group", { name: "Timeframe" }).getByRole("button", { name: "15 min", exact: true }).click();
    await chartReady(page);
    const hline = page.getByRole("group", { name: "Drawing tools" }).getByRole("button", { name: "Horizontal line" });
    await hline.click();
    await expect(hline).toHaveAttribute("aria-pressed", "true");
    await rows(page).filter({ hasText: "NIFTY BANK" }).getByRole("button", { name: /^NIFTY BANK/ }).click();
    await expect(page).toHaveURL(/\/charts\/NIFTY%20BANK$/);
    await chartReady(page);
    await expect(page.getByRole("group", { name: "Timeframe" }).getByRole("button", { name: "15 min", exact: true })).toHaveAttribute("aria-pressed", "true");
    await expect(rows(page).filter({ hasText: "NIFTY BANK" }).getByRole("button", { name: /^NIFTY BANK/ })).toHaveAttribute("aria-current", "true");
    expect(calls.candles.at(-1)?.timeframe).toBe("15min");
    await expect(hline).toHaveAttribute("aria-pressed", "true");                   // still picked on the new symbol
    const plot = page.locator("[data-page='charts-v2'] .tv-lightweight-charts").first();
    const box = (await plot.boundingBox())!;
    await page.mouse.click(box.x + box.width / 2, box.y + box.height / 4);
    await expect.poll(() => calls.drawingPosts.map((d) => d.symbol)).toEqual(["NIFTY BANK"]);
    // A BSE row opens on its exchange.
    await rows(page).filter({ hasText: "SENSEX" }).getByRole("button", { name: /^SENSEX/ }).click();
    await expect(page).toHaveURL(/\/charts\/SENSEX\?exchange=BSE$/);
  });

  test("add, remove and reorder: each PUT carries the version it was made on; two lists", async ({ page }) => {
    const calls = await open(page, "light", WATCH);
    await chartReady(page);
    const add = page.getByRole("combobox", { name: "Add a symbol to Indices" });
    await add.fill("bank");
    await page.getByRole("listbox", { name: "Matching symbols" }).getByRole("option", { name: /BANKBEES/ }).click();
    await expect(rows(page)).toHaveCount(5);
    await expect(add).toHaveValue("");
    await rows(page).filter({ hasText: "FINNIFTY" }).getByRole("button", { name: "Remove FINNIFTY" }).click();
    await expect(rows(page)).toHaveCount(4);
    await rows(page).filter({ hasText: "SENSEX" }).getByRole("button", { name: "Move SENSEX", exact: true }).press("ArrowUp");
    await expect(rows(page).nth(1)).toContainText("SENSEX");
    await rows(page).filter({ hasText: "BANKBEES" }).getByRole("button", { name: /^BANKBEES/ }).press("Alt+ArrowUp");
    await expect.poll(() => calls.watchlistWrites.length).toBe(4);
    expect(calls.watchlistWrites.map((w) => [w.method, w.id, w.body?.version])).toEqual([["PUT", 1, 1], ["PUT", 1, 2], ["PUT", 1, 3], ["PUT", 1, 4]]);
    expect(symbols(calls.watchlistWrites[0].body)).toEqual(["NIFTY 50", "NIFTY BANK", "FINNIFTY", "SENSEX", "BANKBEES"]);
    expect(symbols(calls.watchlistWrites[1].body)).toEqual(["NIFTY 50", "NIFTY BANK", "SENSEX", "BANKBEES"]);
    expect(symbols(calls.watchlistWrites[2].body)).toEqual(["NIFTY 50", "SENSEX", "NIFTY BANK", "BANKBEES"]);
    expect(symbols(calls.watchlistWrites[3].body)).toEqual(["NIFTY 50", "SENSEX", "BANKBEES", "NIFTY BANK"]);
    // Review: the edits did not each ask for prices again (the route allows 30 a minute; one batch per 10 s).
    expect(calls.quotes).toHaveLength(1);
    // The other list.
    await choose(page, page.getByRole("combobox", { name: "Watchlist" }), { label: "Banks (2)" });
    await expect(rows(page)).toHaveText([/HDFCBANK/, /ICICIBANK/]);
  });

  test("a new list, renamed, then deleted after the question", async ({ page }) => {
    const calls = await open(page, "light", WATCH);
    await chartReady(page);
    await page.getByRole("button", { name: "New list" }).click();
    await page.getByRole("textbox", { name: "Name of the new list" }).fill("Swing ideas");
    await page.getByRole("button", { name: "Create" }).click();
    await expect(page.getByRole("combobox", { name: "Watchlist" })).toHaveValue("100");
    await expect(page.getByText("This list is empty. Search a symbol above to add it.")).toBeVisible();
    await page.getByRole("button", { name: "Rename list" }).click();
    await page.getByRole("textbox", { name: "New name of the list" }).fill("Swing");
    await page.getByRole("button", { name: "Save" }).click();
    await page.getByRole("button", { name: "Delete list" }).click();
    const ask = page.getByRole("alertdialog");
    await expect(ask).toContainText('Delete the list "Swing"?');
    // Review: Escape typed in the add search leaves the question; Escape in it cancels and gives the focus back.
    await page.getByRole("combobox", { name: "Add a symbol to Swing" }).press("Escape");
    await expect(ask).toBeVisible();
    await ask.getByRole("button", { name: "Cancel" }).press("Escape");
    await expect(ask).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Delete list" })).toBeFocused();
    await page.getByRole("button", { name: "Delete list" }).click();
    await expect(ask).toContainText("this cannot be undone");
    await ask.getByRole("button", { name: "Delete list" }).click();
    await expect.poll(() => calls.watchlistWrites.map((w) => w.method)).toEqual(["POST", "PUT", "DELETE"]);
    expect(calls.watchlistWrites[1].body).toMatchObject({ name: "Swing", version: 1 });
    await expect(page.getByRole("combobox", { name: "Watchlist" })).toHaveValue("1");
  });

  test("the watchlist is hidden while the watchlists flag is off: no column, no button, no request", async ({ page }) => {
    const calls = await open(page, "light", { watchlists: LISTS });
    await chartReady(page);
    await expect(page.locator("[data-watchlist]")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Watchlist" })).toHaveCount(0);
    expect(calls.watchlistReads).toBe(0);
    expect(calls.quotes).toEqual([]);
  });

  test("the column hides and comes back; it stays hidden after a reload", async ({ page }) => {
    await open(page, "light", WATCH);
    await chartReady(page);
    await page.getByRole("button", { name: "Hide watchlist" }).click();
    await expect(page.locator("[data-watchlist]")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Watchlist" })).toHaveAttribute("aria-pressed", "false");
    await reloadMounted(page, CANDLES_READ);
    await chartReady(page);
    await expect(page.locator("[data-watchlist]")).toHaveCount(0);
    await page.getByRole("button", { name: "Watchlist" }).click();
    await expect(rows(page)).toHaveCount(4);
  });

  test("the rail: pick the horizontal line, click the chart: the POST carries the timeframe; More holds the other kinds", async ({ page }) => {
    const calls = await open(page, "light");
    await chartReady(page);
    const rail = page.getByRole("group", { name: "Drawing tools" });
    expect(await rail.getByRole("button").evaluateAll((els) => els.map((e) => e.getAttribute("aria-label")))).toEqual([
      "Trend line", "Horizontal line", "Ray", "Rectangle", "Text", "Measure", "Elliott wave tools", "More drawing tools", "Hide all drawings", "Delete all drawings"]);
    await page.getByRole("group", { name: "Timeframe" }).getByRole("button", { name: "15 min", exact: true }).click();
    await chartReady(page);
    await rail.getByRole("button", { name: "Horizontal line" }).click();
    await expect(rail.getByRole("button", { name: "Horizontal line" })).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByText("Click the chart to place the horizontal line. Press Esc to cancel.")).toBeVisible();
    const plot = page.locator("[data-page='charts-v2'] .tv-lightweight-charts").first();
    const box = (await plot.boundingBox())!;
    await page.mouse.click(box.x + box.width / 2, box.y + box.height / 4);
    await expect.poll(() => calls.drawingPosts.length).toBe(1);
    expect(calls.drawingPosts[0]).toMatchObject({ symbol: "NIFTY 50", exchange: "NSE", timeframe: "15min", drawing: { kind: "hline" } });
    await expect(page.getByRole("button", { name: "Undo drawing" })).toBeEnabled();
    await rail.getByRole("button", { name: "More drawing tools" }).click();
    const more = page.getByRole("dialog", { name: "More drawing tools" });
    await expect(more.getByRole("button")).toHaveText(["Fib retracement", "Fib extension", "Parallel channel", "Vertical line", "Long position", "Short position"]);
    await more.getByRole("button", { name: "Vertical line" }).click();
    await expect(more).toHaveCount(0);
    await expect(rail.getByRole("button", { name: "More drawing tools" })).toHaveClass(/ring-brand/);
  });

  test("Delete all asks first, naming what goes; Cancel keeps them; then the existing endpoint with confirm=true", async ({ page }) => {
    const calls = await open(page, "light", { drawings: { "NIFTY 50": [24_100, 24_250, 24_400] }, locked: [24_400] });
    await chartReady(page);
    const rail = page.getByRole("group", { name: "Drawing tools" });
    await rail.getByRole("button", { name: "Delete all drawings" }).click();
    const ask = page.getByRole("alertdialog");
    await expect(ask).toContainText("Delete 2 drawings on NIFTY 50?");
    await expect(ask).toContainText("every timeframe of NIFTY 50, and Undo cannot bring them back. 1 locked drawing stays.");
    await expect(ask.getByRole("button", { name: "Cancel" })).toBeFocused();
    await ask.getByRole("button", { name: "Cancel" }).click();
    await expect(ask).toHaveCount(0);
    expect(calls.deleteAll).toEqual([]);
    await rail.getByRole("button", { name: "Delete all drawings" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Delete all" }).click();
    await expect.poll(() => calls.deleteAll).toEqual(["?symbol=NIFTY%2050&exchange=NSE&confirm=true"]);
    await expect(rail.getByRole("button", { name: "Delete all drawings" })).toBeDisabled();       // only the locked one is left
  });

  test("Hide all: the tools rest until shown again, and it is kept after a reload", async ({ page }) => {
    await open(page, "light", { drawings: { "NIFTY 50": [24_100] } });
    await chartReady(page);
    const rail = page.getByRole("group", { name: "Drawing tools" });
    await expect(rail.getByRole("button", { name: "Delete all drawings" })).toBeEnabled();
    await rail.getByRole("button", { name: "Hide all drawings" }).click();
    await expect(rail.getByRole("button", { name: "Hide all drawings" })).toHaveAttribute("aria-pressed", "true");
    await expect(rail.getByRole("button", { name: "Trend line" })).toBeDisabled();
    await reloadMounted(page, CANDLES_READ);
    await chartReady(page);
    await expect(rail.getByRole("button", { name: "Hide all drawings" })).toHaveAttribute("aria-pressed", "true");
    await rail.getByRole("button", { name: "Hide all drawings" }).click();
    await expect(rail.getByRole("button", { name: "Trend line" })).toBeEnabled();
  });
});

// --- UI2-4d: the Multi-chart tab ---------------------------------------------------------------------------------------

/** A made-up `layout/1` with the given cells (symbol, timeframe, group). */
function layoutOf(cells: [string, string, string | null][], groups: Record<string, unknown> = {}) {
  return { schema: "layout/1", grid: cells.length, active: 0, groups,
           cells: cells.map(([symbol, timeframe, group]) => ({ symbol, exchange: "NSE", timeframe, chart_type: "candles", group })) };
}
const DRAFT = "atp_charts_multi_draft:2";                                       // the made-up user's id is 2
const cells = (page: Page) => page.locator("[data-multi-chart] section[data-cell]");
const cellNames = (page: Page) => cells(page).evaluateAll((els) => els.map((e) => e.getAttribute("aria-label")));

/** Every shown cell has drawn its chart. */
async function cellsReady(page: Page, n: number) {
  await expect(cells(page)).toHaveCount(n);
  await expect(page.locator("[data-multi-chart] .tv-lightweight-charts")).toHaveCount(n);
  await expect(page.getByText("Loading prices…")).toHaveCount(0);
}

test.describe("v2 Charts 1440: system watchlists (WL1)", () => {
  test.use({ viewport: { width: 1440, height: 900 } });
  const chooser = (page: Page) => page.getByRole("button", { name: /^Choose a list\. Shown: / });

  test("a first open with no list of one's own shows the read-only Indices list; the groups open and close", async ({ page }) => {
    const calls = await open(page, "light", { watch: true, watchlists: [], systemLists: SYSTEM });
    await chartReady(page);
    await expect(chooser(page)).toContainText("Indices (3)");
    await expect(page.getByText(/^Read-only list/)).toBeVisible();
    await expect(rows(page)).toHaveText([/NIFTY 50/, /NIFTY BANK/, /SENSEX/]);
    await expect(rows(page).getByRole("button", { name: /^Remove / })).toHaveCount(0);
    await expect(rows(page).getByRole("button", { name: /^Move / })).toHaveCount(0);
    await expect(rows(page).first()).toContainText(/\d/);                           // the batch quote came
    await chooser(page).click();
    const groups = page.locator("[data-list-browser] [data-group]");
    await expect(groups).toHaveCount(4);
    await expect(groups.locator("h3 button")).toHaveText([/Indices/, /Index stocks/, /Sectors/, /My lists/]);
    const sectors = page.getByRole("button", { name: /^Sectors/ });
    await expect(sectors).toHaveAttribute("aria-expanded", "false");
    await sectors.click();
    await expect(sectors).toHaveAttribute("aria-expanded", "true");
    await page.mouse.move(0, 0);
    await expect(page).toHaveScreenshot("charts-v2-watchlist-system-1440-light.png", SHOT);
    await page.getByRole("list", { name: "Sectors lists" }).getByRole("button", { name: /^Banking/ }).click();
    await expect(chooser(page)).toContainText("Banking (4)");
    // Search and sort inside a system list.
    await page.getByRole("searchbox", { name: "Search in Banking" }).fill("made-up bank b");
    await expect(rows(page)).toHaveText([/ICICIBANK/]);
    await page.getByRole("searchbox", { name: "Search in Banking" }).fill("");
    await choose(page, page.getByRole("combobox", { name: "Sort the list" }), { label: "A to Z" });
    await expect(rows(page)).toHaveText([/AXISBANK/, /HDFCBANK/, /ICICIBANK/, /SBIN/]);
    // A list is found by name across the groups.
    await chooser(page).click();
    await page.getByRole("searchbox", { name: "Find a list" }).fill("bank");
    await expect(page.locator("[data-list-browser] li button")).toHaveText([/NIFTY BANK stocks/, /Banking/]);
    await page.getByRole("button", { name: /^NIFTY BANK stocks/ }).click();
    await expect(chooser(page)).toContainText("NIFTY BANK stocks (3)");
    expect(calls.systemCalls).toEqual(["GET", "GET indices", "GET sector-banking", "GET index-niftybank"]);
    expect(calls.watchlistWrites).toEqual([]);                                         // nothing written to a system list
  });

  test("Copy to my list makes a list of one's own, which can then be changed; the choice is kept after a reload", async ({ page }) => {
    const calls = await open(page, "light", { watch: true, watchlists: LISTS, systemLists: SYSTEM });
    await chartReady(page);
    await expect(chooser(page)).toContainText("Indices (4)");                          // the trader's own first list, as before
    await chooser(page).click();
    await page.getByRole("button", { name: /^Index stocks/ }).click();
    await page.getByRole("button", { name: /^NIFTY BANK stocks/ }).click();
    await page.getByRole("button", { name: "Copy to my list" }).click();
    await expect(page.getByRole("status")).toContainText('Copied to your list "NIFTY BANK stocks". You can change it.');
    await expect(chooser(page)).toContainText("NIFTY BANK stocks (3)");
    await expect(rows(page).getByRole("button", { name: /^Remove / })).toHaveCount(3);  // now the trader's own: editable
    await rows(page).filter({ hasText: "AXISBANK" }).getByRole("button", { name: "Remove AXISBANK" }).click();
    await expect.poll(() => calls.watchlistWrites.map((w) => [w.method, w.id])).toEqual([["PUT", 100]]);
    expect(calls.systemCalls).toContain("POST index-niftybank/copy");
    // A system list shown is remembered on this browser.
    await chooser(page).click();
    await page.getByRole("button", { name: /^Sectors/ }).click();
    await page.getByRole("button", { name: /^IT/ }).click();
    await reloadMounted(page, CANDLES_READ);
    await chartReady(page);
    await expect(chooser(page)).toContainText("IT (2)");
  });
});

test.describe("v2 Charts 1440: Multi-chart tab (UI2-4d)", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  for (const theme of THEMES) {
    test(`a new trader's two charts look the same (${theme})`, async ({ page }) => {
      await open(page, theme, { path: "/charts?tab=multi" });
      await cellsReady(page, 2);
      expect(await cellNames(page)).toEqual(["Chart 1: NIFTY 50 5 min", "Chart 2: NIFTY 50 5 min"]);
      await expect(page.getByRole("tab", { name: "Multi-chart" })).toHaveAttribute("aria-selected", "true");
      // One chart theme for every cell (CHP-11).
      await expect(page.locator("[data-multi-chart] [data-chart-theme]")).toHaveCount(2);
      for (const t of await page.locator("[data-multi-chart] [data-chart-theme]").evaluateAll((els) => els.map((e) => e.getAttribute("data-chart-theme")))) expect(t).toBe(theme);
      await page.mouse.move(0, 0);
      await expect(page).toHaveScreenshot(`charts-v2-multi-1440-${theme}.png`, SHOT);
    });
  }

  test("the tab shows only while chart_workspace is on", async ({ page }) => {
    await open(page, "light", { workspace: false, path: "/charts?tab=multi" });
    await chartReady(page);
    await expect(page.getByRole("tablist", { name: "Charts" })).toHaveCount(0);
    await expect(page.locator("[data-multi-chart]")).toHaveCount(0);
    await expect(page.getByText(/not enabled/)).toHaveCount(0);
  });

  test("the Chart tab reads nothing while the Multi-chart tab shows; grids 1, 2, 4, 6 and 8", async ({ page }) => {
    const calls = await open(page, "light");
    await chartReady(page);
    await page.getByRole("tab", { name: "Multi-chart" }).click();
    await expect(page).toHaveURL(/\?tab=multi$/);
    await cellsReady(page, 2);
    const grid = page.getByRole("group", { name: "Charts on screen" });
    await expect(grid.getByRole("button")).toHaveText(["1", "2", "4", "6", "8"]);
    await grid.getByRole("button", { name: "4 charts" }).click();
    await cellsReady(page, 4);
    await grid.getByRole("button", { name: "8 charts" }).click();
    await cellsReady(page, 8);
    // Eight charts of one symbol and timeframe: still one read of their history.
    expect(calls.candles.filter((c) => !c.before && c.timeframe === "5min" && c.lookback_days === 10)).toHaveLength(2);   // the Chart tab's, then the cells' one
    await grid.getByRole("button", { name: "1 chart" }).click();
    await cellsReady(page, 1);
  });

  test("link groups: a symbol change reaches its own group only", async ({ page }) => {
    await open(page, "light", { storage: { [DRAFT]: JSON.stringify(layoutOf([["NIFTY 50", "5min", null], ["NIFTY 50", "5min", null], ["NIFTY 50", "5min", null], ["NIFTY 50", "15min", null]])) },
                                path: "/charts?tab=multi" });
    await cellsReady(page, 4);
    await page.getByRole("button", { name: "Link group of chart 1: none" }).click();
    await page.getByRole("button", { name: "Link group of chart 2: none" }).click();
    await page.getByRole("button", { name: "Link group of chart 3: none" }).click();
    await page.getByRole("button", { name: "Link group of chart 3: A" }).click();
    await expect(page.getByRole("button", { name: "Link group of chart 3: B" })).toBeVisible();
    await expect(page.getByRole("group", { name: "Link group A" }).getByRole("checkbox", { name: "Link symbol" })).toBeChecked();
    await expect(page.getByRole("group", { name: "Link group A" }).getByRole("checkbox", { name: "Link timeframe" })).not.toBeChecked();
    const box = page.getByRole("combobox", { name: "Symbol of chart 1" });
    await box.fill("NIFTY BANK");
    await box.press("Enter");
    await expect.poll(() => cellNames(page)).toEqual(["Chart 1: NIFTY BANK 5 min", "Chart 2: NIFTY BANK 5 min", "Chart 3: NIFTY 50 5 min", "Chart 4: NIFTY 50 15 min"]);
    // A linked timeframe: on for A, then chart 2 moves both of A's charts and no other.
    await page.getByRole("group", { name: "Link group A" }).getByRole("checkbox", { name: "Link timeframe" }).check();
    await page.getByRole("button", { name: /^Timeframe of chart 2: / }).click();
    await page.getByRole("menu", { name: "Timeframes" }).getByRole("menuitemradio", { name: "Weekly", exact: true }).click();
    await expect.poll(() => cellNames(page)).toEqual(["Chart 1: NIFTY BANK Weekly", "Chart 2: NIFTY BANK Weekly", "Chart 3: NIFTY 50 5 min", "Chart 4: NIFTY 50 15 min"]);
    await cellsReady(page, 4);
  });

  test("a saved layout: Save sends a PUT with its version, and it is read back after a reload", async ({ page }) => {
    // The layout used last replaces the first two charts once the list is read (networkidle can come before the tab mounts).
    const listed = answered(page, LAYOUTS_READ);
    const calls = await open(page, "light", { path: "/charts?tab=multi", storage: { atp_workspace_last: "7" },
      layouts: [{ id: 7, name: "Morning", layout: layoutOf([["NIFTY 50", "5min", "A"], ["NIFTY 50", "60min", "A"], ["NIFTY BANK", "day", null], ["NIFTY BANK", "week", null]], { A: { symbol: true, interval: false, crosshair: true } }) }] });
    await listed;
    await cellsReady(page, 4);
    await expectComboValue(page.getByLabel("Saved layouts"), "7");
    expect(await cellNames(page)).toEqual(["Chart 1: NIFTY 50 5 min", "Chart 2: NIFTY 50 1 hour", "Chart 3: NIFTY BANK Daily", "Chart 4: NIFTY BANK Weekly"]);
    await page.getByRole("group", { name: "Charts on screen" }).getByRole("button", { name: "2 charts" }).click();
    await pickOption(page, page.getByLabel("Chart type of chart 2"), "bars");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByText('Saved "Morning".')).toBeVisible();
    expect(calls.layoutWrites).toHaveLength(1);
    expect(calls.layoutWrites[0]).toMatchObject({ method: "PUT", id: 7, body: { version: 1, layout: { grid: 2 } } });
    expect((calls.layoutWrites[0].body?.layout as { cells: { chart_type: string }[] }).cells.map((c) => c.chart_type)).toEqual(["candles", "bars"]);
    // Read back from the server: this browser's draft is cleared first.
    await page.evaluate((k) => localStorage.removeItem(k), DRAFT);
    await reloadMounted(page, LAYOUTS_READ);
    await cellsReady(page, 2);
    await expectComboValue(page.getByLabel("Saved layouts"), "7");
    await expectComboValue(page.getByLabel("Chart type of chart 2"), "bars");
  });

  test("Save as names a new layout (POST); Delete asks first", async ({ page }) => {
    const calls = await open(page, "light", { path: "/charts?tab=multi" });
    await cellsReady(page, 2);
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await page.getByLabel("Name of the layout").fill("Two of NIFTY");
    await page.getByRole("button", { name: "Save layout" }).click();
    await expect(page.getByText('Saved "Two of NIFTY".')).toBeVisible();
    expect(calls.layoutWrites[0]).toMatchObject({ method: "POST", body: { name: "Two of NIFTY", layout: { schema: "layout/1", grid: 2 } } });
    await page.getByRole("button", { name: "Delete this saved layout" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Delete layout" }).click();
    await expect(page.getByText(/Deleted "Two of NIFTY"/)).toBeVisible();
    expect(calls.layoutWrites.at(-1)).toMatchObject({ method: "DELETE" });
    await expect(cells(page)).toHaveCount(2);
  });

  test("Open in Chart tab: the cell's symbol and timeframe on the Chart tab", async ({ page }) => {
    await open(page, "light", { path: "/charts?tab=multi", storage: { [DRAFT]: JSON.stringify(layoutOf([["NIFTY 50", "5min", null], ["NIFTY BANK", "15min", null]])) } });
    await cellsReady(page, 2);
    await page.getByRole("button", { name: "Open chart 2 in the Chart tab" }).click();
    await expect(page).toHaveURL(/\/charts\/NIFTY%20BANK$/);
    await expect(page.getByRole("tab", { name: "Chart", exact: true })).toHaveAttribute("aria-selected", "true");
    await chartReady(page);
    await expect(page.getByRole("group", { name: "Timeframe" }).getByRole("button", { name: "15 min", exact: true })).toHaveAttribute("aria-pressed", "true");
  });

  test("week and month in a cell only while the server lists them", async ({ page }) => {
    await open(page, "light", { path: "/charts?tab=multi", timeframes: ["1min", "3min", "5min", "15min", "30min", "60min", "day"],
                                storage: { [DRAFT]: JSON.stringify(layoutOf([["NIFTY 50", "week", null], ["NIFTY 50", "day", null]])) } });
    await cellsReady(page, 2);
    expect(await cellNames(page)).toEqual(["Chart 1: NIFTY 50 5 min", "Chart 2: NIFTY 50 Daily"]);
    await page.getByRole("button", { name: /^Timeframe of chart 1: / }).click();
    await expect(page.getByRole("menu", { name: "Timeframes" }).getByRole("menuitemradio")).toHaveText(["1 min", "3 min", "5 min", "15 min", "30 min", "1 hour", "Daily"]);
  });

  test("four charts on two symbols: one history read and one price poll per symbol", async ({ page }) => {
    const calls = await open(page, "light", { path: "/charts?tab=multi",
      storage: { [DRAFT]: JSON.stringify(layoutOf([["NIFTY 50", "5min", null], ["NIFTY 50", "5min", null], ["NIFTY BANK", "5min", null], ["NIFTY BANK", "5min", null]])) } });
    await cellsReady(page, 4);
    await expect.poll(() => [...new Set(calls.ltpSymbols)].sort()).toEqual(["NIFTY 50", "NIFTY BANK"]);
    const first = calls.candles.filter((c) => !c.before);
    expect(first.map((c) => c.symbol).sort()).toEqual(["NIFTY 50", "NIFTY BANK"]);
    expect(first.every((c) => c.timeframe === "5min" && c.lookback_days === 10)).toBe(true);
    expect(calls.ltpSymbols).toHaveLength(2);
  });

  test("tab switches keep both tabs' bars: a hidden tab reads nothing, then refreshes once", async ({ page }) => {
    const calls = await open(page, "light", { storage: { [DRAFT]: JSON.stringify(layoutOf([["NIFTY BANK", "15min", null], ["NIFTY BANK", "15min", null]])) } });
    await chartReady(page);
    // Newest-bar reads only (a chart at its oldest bar also asks once for older history: `before`).
    const chartTab = () => calls.candles.filter((c) => c.symbol === "NIFTY 50" && !c.before);
    const cellsRead = () => calls.candles.filter((c) => c.symbol === "NIFTY BANK" && !c.before);
    const bank = () => calls.ltpSymbols.filter((s) => s === "NIFTY BANK").length;
    expect(chartTab().map((c) => c.lookback_days)).toEqual([10]);
    await page.getByRole("tab", { name: "Multi-chart" }).click();
    await cellsReady(page, 2);
    expect(cellsRead().map((c) => c.lookback_days)).toEqual([20]);                         // one history read for two cells
    // Two minutes on the Multi-chart tab: the Chart tab reads nothing.
    await page.clock.runFor(125_000);
    expect(chartTab()).toHaveLength(1);
    // Back on the Chart tab: its bars are still there and one short refresh follows (no history read again).
    const polls = bank();
    await page.getByRole("tab", { name: "Chart", exact: true }).click();
    await chartReady(page);
    await expect(page.locator("[data-multi-chart]")).toBeHidden();                         // kept mounted, never on screen
    await expect.poll(() => chartTab().length).toBe(2);
    expect(chartTab()[1].lookback_days).toBe(2);
    // The hidden Multi-chart tab reads nothing either; switching back and forth reads no history again.
    const cellReads = cellsRead().length;
    await page.clock.runFor(125_000);
    expect(cellsRead()).toHaveLength(cellReads);
    expect(bank()).toBe(polls);
    const chartReads = chartTab().length;                                                   // its own refreshes while shown
    // The page clock holds still while the tabs are switched, so a slow runner's real seconds never count as the
    // price poll's interval (the test is about switches, not about time passing).
    await page.clock.pauseAt(await page.evaluate(() => Date.now() + 1_000));
    for (let i = 0; i < 3; i += 1) {
      await page.getByRole("tab", { name: "Multi-chart" }).click();
      await page.getByRole("tab", { name: "Chart", exact: true }).click();
    }
    await page.clock.resume();
    await page.getByRole("tab", { name: "Multi-chart" }).click();
    await cellsReady(page, 2);
    await expect.poll(() => cellsRead().length).toBe(cellReads + 1);                       // one refresh for both cells
    expect(cellsRead().filter((c) => c.lookback_days === 20)).toHaveLength(1);
    expect(bank() - polls).toBeLessThanOrEqual(1);                                          // one price poll, not one per switch
    expect(chartTab()).toHaveLength(chartReads);                                            // brief visits: no extra reads
  });

  test("an old link with a saved layout used last: an unsaved layout, so Save names a new one (POST)", async ({ page }) => {
    const calls = await open(page, "light", { storage: { atp_workspace_last: "7" },
      layouts: [{ id: 7, name: "Morning", layout: layoutOf([["NIFTY 50", "5min", null], ["NIFTY 50", "60min", null], ["NIFTY 50", "day", null], ["NIFTY 50", "week", null]]) }] });
    await page.goto("/?workspace=1&chart=NIFTY%20BANK&tf=15min");
    await expect(page).toHaveURL(/\/charts\?tab=multi$/);
    await cellsReady(page, 2);
    await expectComboValue(page.getByLabel("Saved layouts"), "");
    await expect(await comboOptions(page, page.getByLabel("Saved layouts"))).toHaveText(["Unsaved layout", "Morning"]);
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await page.getByLabel("Name of the layout").fill("Banks");
    await page.getByRole("button", { name: "Save layout" }).click();
    await expect(page.getByText('Saved "Banks".')).toBeVisible();
    expect(calls.layoutWrites.map((w) => w.method)).toEqual(["POST"]);
    // Escape in the name field closes it and puts the focus back on Save.
    await page.getByRole("button", { name: "Save as…" }).click();
    await page.getByLabel("Name of the layout").press("Escape");
    await expect(page.getByLabel("Name of the layout")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Save", exact: true })).toBeFocused();
  });

  test("a layout changed in another window: Save says so, takes the newest version, and the next Save goes through", async ({ page }) => {
    const calls = await open(page, "light", { path: "/charts?tab=multi", storage: { atp_workspace_last: "7" },
      layouts: [{ id: 7, name: "Morning", layout: layoutOf([["NIFTY 50", "5min", null], ["NIFTY BANK", "5min", null]]) }] });
    await cellsReady(page, 2);
    // Another window saves first (version 1 -> 2).
    await page.evaluate(async (layout) => {
      await fetch("/api/v1/charts/layouts/7", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ version: 1, layout }) });
    }, layoutOf([["NIFTY 50", "5min", null]]));
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByText(/changed in another window/)).toBeVisible();
    expect(await cellNames(page)).toEqual(["Chart 1: NIFTY 50 5 min", "Chart 2: NIFTY BANK 5 min"]);   // the screen stays
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByText('Saved "Morning".')).toBeVisible();
    expect(calls.layoutWrites.map((w) => [w.method, w.body?.version])).toEqual([["PUT", 1], ["PUT", 1], ["PUT", 2]]);
  });
});

test.describe("old workspace links (UI2-4d)", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("under ui_v2 ?workspace=1 opens the Multi-chart tab with its symbol and timeframe", async ({ page }) => {
    await open(page, "light");
    await page.goto("/?workspace=1&chart=NIFTY%20BANK&tf=15min");
    await expect(page).toHaveURL(/\/charts\?tab=multi$/);
    await cellsReady(page, 2);
    expect(await cellNames(page)).toEqual(["Chart 1: NIFTY BANK 15 min", "Chart 2: NIFTY BANK 15 min"]);
  });

  test("under ui_v2 with chart_workspace off: the link's symbol on the Chart tab, with its exchange", async ({ page }) => {
    const calls = await open(page, "light", { workspace: false });
    await chartReady(page);
    await page.goto("/?workspace=1&chart=SBIN&tf=15min&exchange=BSE");
    await expect(page).toHaveURL(/\/charts\/SBIN\?exchange=BSE$/);
    await chartReady(page);
    await expect(page.locator("[data-multi-chart]")).toHaveCount(0);
    expect(calls.candles.at(-1)?.symbol).toBe("SBIN");
  });

  test("with ui_v2 off ?workspace=1 is today's workspace, unchanged", async ({ page }) => {
    await open(page, "dark", { flag: false, path: "/?workspace=1&chart=NIFTY%2050",
      before: (p) => p.route(/\/api(?:\/v1)?\/system\/features$/, (r) => r.fulfill({ json: { chart_workspace: true } })) });
    await expect(page.getByText("Workspace", { exact: true })).toBeVisible();
    await expect(page).toHaveURL(/\/\?workspace=1&chart=NIFTY%2050$/);
    await expect(page.locator("[data-page='charts-v2']")).toHaveCount(0);
    await expect(page.getByRole("group", { name: "Charts on screen" }).getByRole("button")).toHaveText(["1", "2", "4", "6", "8"]);
    await expect(page.getByLabel("Chart type of chart 1").locator("option")).toHaveCount(7);   // no "bars" on the CH5 page
  });
});

test.describe("UI2-4e: old chart window links and the live chip", () => {
  test.use({ viewport: { width: 1440, height: 900 } });
  const chip = (page: Page) => page.locator("[data-page='charts-v2'] [data-live-chip]");

  test("under ui_v2 ?chart=NIFTY%2050&tf=15min opens the Chart tab on NIFTY 50 with 15m, and reads nothing first", async ({ page }) => {
    const calls = await open(page, "light", { path: "/?chart=NIFTY%2050&tf=15min" });
    await expect(page).toHaveURL(/\/charts\/NIFTY%2050$/);                               // the timeframe is taken, then leaves the address
    await chartReady(page);
    await expect(page.getByRole("group", { name: "Timeframe" }).getByRole("button", { name: "15 min", exact: true })).toHaveAttribute("aria-pressed", "true");
    expect(calls.candles.filter((c) => !c.before).map((c) => `${c.symbol} ${c.timeframe}`)).toEqual(["NIFTY 50 15min"]);
    await expect(page.getByText(/refreshes every minute|candles via/)).toHaveCount(0);
  });

  test("an old link's exchange stays; its broker name goes", async ({ page }) => {
    const calls = await open(page, "light", { path: "/?chart=SBIN&tf=day&exchange=BSE&broker_name=upstox" });
    await expect(page).toHaveURL(/\/charts\/SBIN\?exchange=BSE$/);
    await chartReady(page);
    await expect(page.getByRole("group", { name: "Timeframe" }).getByRole("button", { name: "Daily", exact: true })).toHaveAttribute("aria-pressed", "true");
    expect(calls.candles.at(-1)?.symbol).toBe("SBIN");
  });

  test("LIVE-CHART: a polled price (no live stream) reads Delayed with its age; the age grows while the broker stops answering", async ({ page }) => {
    await open(page, "light");
    await chartReady(page);
    await expect(chip(page)).toHaveText("Delayed 2 s");
    await expect(chip(page)).toHaveAttribute("title", /^No live stream for this chart: the price is read every 3 s and is 2 s old\.$/);
    await page.route(/\/api(?:\/v1)?\/market-data\/ltp/, (r) => r.fulfill({ status: 503, json: { detail: "unavailable" } }));
    await page.clock.runFor(130_000);
    await expect(chip(page)).toHaveText(/^Delayed 2 min$/);
    await expect(chip(page)).toHaveAttribute("data-live-chip", "delayed");
  });

  test("a quote the server marks stale reads Delayed at once, with its age", async ({ page }) => {
    await open(page, "light", { before: (p) => p.route(/\/api(?:\/v1)?\/market-data\/ltp/, (r) => r.fulfill({ json: {
      symbol: "NIFTY 50", exchange: "NSE", source_broker: "upstox", fetched_at: "2026-10-19T05:30:00Z", ltp: 24_420.5, timestamp: "2026-10-19T05:25:00Z",
      age_seconds: 300, stale: true, stale_reason: "quote stale", source: "quote", bid: null, ask: null, volume: null } })) });
    await chartReady(page);
    await expect(chip(page)).toHaveText("Delayed 5 min");
  });

  test("the market closed: no chip, and no price poll", async ({ page }) => {
    const calls = await open(page, "light", { market: "closed" });
    await chartReady(page);
    await page.clock.runFor(10_000);
    await expect(chip(page)).toHaveCount(0);
    expect(calls.ltp).toBe(0);
  });

  test("a hidden tab stops the chip's clock: shown again the age has not grown, it grows only while shown", async ({ page }) => {
    await open(page, "light");
    await chartReady(page);
    await expect(chip(page)).toHaveText("Delayed 2 s");
    await page.route(/\/api(?:\/v1)?\/market-data\/ltp/, (r) => r.fulfill({ status: 503, json: { detail: "unavailable" } }));
    const show = (state: "hidden" | "visible") => page.evaluate((v) => {
      Object.defineProperty(document, "visibilityState", { configurable: true, get: () => v });
      document.dispatchEvent(new Event("visibilitychange"));
    }, state);
    await show("hidden");
    await page.clock.runFor(150_000);
    await show("visible");
    await expect(chip(page)).toHaveText(/^Delayed \d s$/);
    await page.clock.runFor(125_000);
    await expect(chip(page)).toHaveText("Delayed 2 min");
  });

  test("a Multi-chart cell shows the chip too", async ({ page }) => {
    await open(page, "light", { path: "/charts?tab=multi" });
    await expect(page.locator("[data-cell] [data-live-chip]").first()).toHaveText("Live");
  });
});

test.describe("v2 Charts 390 phone", () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 1 });

  for (const theme of THEMES) {
    test(`looks the same (${theme})`, async ({ page }) => {
      await open(page, theme);
      await chartReady(page);
      await expect(page).toHaveScreenshot(`charts-v2-390-${theme}.png`, SHOT);
    });
  }

  test("C1: an empty broker answer shows the server's reason over the chart, never a blank canvas", async ({ page }) => {
    const reason = "No candles yet for this contract. It may be a new contract, or your broker sent no data for this period up to the last session close (23 Oct, 15:30 IST).";
    await open(page, "light", { market: "closed", before: (p) => p.route(api("/market-data/candles$"), (r) => {
      const body = r.request().postDataJSON() as { symbols: string[]; timeframe: string; lookback_days: number };
      return r.fulfill({ json: { source: { broker: "upstox", account_label: "primary" }, exchange: "NSE", timeframe: body.timeframe,
        base_interval: "1min", lookback_days: body.lookback_days, before: null, fetched_at: "2026-10-24T06:30:00Z", warnings: [], note: "",
        symbols: { [body.symbols[0]]: { bars: [], count: 0, first: null, last: null, error: null, volume_source: null, empty_reason: reason } } } });
    }) });
    await expect(page.getByText("Loading prices…")).toHaveCount(0);
    if (process.env.C1_SHOT) await page.screenshot({ path: process.env.C1_SHOT, fullPage: true });
    await expect(page.getByText(reason)).toBeVisible();
    // Painted on top: the element at the text's centre is the empty state, not the chart's canvas over it.
    const top = await page.locator("[data-chart-empty]").evaluate((el) => {
      const range = document.createRange(); range.selectNodeContents(el); const t = range.getBoundingClientRect();
      (el as HTMLElement).style.pointerEvents = "auto";          // elementFromPoint skips pointer-events: none
      const hit = document.elementFromPoint(t.left + t.width / 2, t.top + t.height / 2);
      (el as HTMLElement).style.pointerEvents = "";
      return hit === el || el.contains(hit) ? "empty-state" : hit?.tagName ?? "none";
    });
    expect(top).toBe("empty-state");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  });

  test("no sideways scroll, 44 px targets, nothing hidden behind the bottom bar", async ({ page }) => {
    await open(page, "dark", { intro: true });
    await chartReady(page);
    await expectPhoneLayout(page);
  });

  test("WL1: the watchlist sheet shows the list groups, collapsible, with 44 px targets", async ({ page }) => {
    await open(page, "light", { watch: true, watchlists: LISTS, systemLists: SYSTEM });
    await chartReady(page);
    await page.evaluate(() => window.scrollTo(0, 0));
    await openWatchlistSheet(page);
    const sheet = page.getByRole("dialog", { name: "Watchlist" });
    await expect(sheet).toBeVisible();
    await sheet.getByRole("button", { name: /^Choose a list\. Shown: / }).click();
    await expect(sheet.locator("[data-group]")).toHaveCount(4);
    await expect(sheet.getByRole("button", { name: /^My lists/ })).toHaveAttribute("aria-expanded", "true");   // the list shown is there
    await expect(sheet.getByRole("button", { name: /^Indices/ }).first()).toHaveAttribute("aria-expanded", "false");
    await sheet.getByRole("button", { name: /^Index stocks/ }).click();
    await expect(sheet.getByRole("button", { name: /^NIFTY BANK stocks/ })).toBeVisible();
    const small = await sheet.locator("button, select, input").evaluateAll((els) => els
      .filter((e) => e.getBoundingClientRect().height > 0 && e.getBoundingClientRect().height < 43.5 && !e.closest("[aria-label='Close']"))
      .map((e) => e.getAttribute("aria-label") ?? e.textContent));
    expect(small).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    await expect(page).toHaveScreenshot("charts-v2-390-sheet-system-light.png", SHOT);
    await sheet.getByRole("button", { name: /^NIFTY BANK stocks/ }).click();
    await expect(sheet.getByText(/^Read-only list/)).toBeVisible();
    await expect(sheet.getByRole("button", { name: "Copy to my list" })).toBeVisible();
  });

  test("UI2-4c: the watchlist sheet - opens from the top bar, a row opens its symbol and closes the sheet", async ({ page }) => {
    await open(page, "light", WATCH);
    await chartReady(page);
    await expect(page.locator("[data-drawing-rail]")).toBeHidden();             // the phone has the Draw menu instead
    await expectPhoneLayout(page);
    await page.evaluate(() => window.scrollTo(0, 0));
    await openWatchlistSheet(page);
    const sheet = page.getByRole("dialog", { name: "Watchlist" });
    await expect(sheet).toBeVisible();
    await expect(rows(page)).toHaveCount(4);
    await expect(rows(page).first()).toContainText(/\d/);
    const small = await sheet.locator("button, select, input").evaluateAll((els) => els
      .filter((e) => e.getBoundingClientRect().height > 0 && e.getBoundingClientRect().height < 43.5 && !e.closest("[aria-label='Close']"))
      .map((e) => e.getAttribute("aria-label") ?? e.textContent));
    expect(small).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    await expect(page).toHaveScreenshot("charts-v2-390-sheet-light.png", SHOT);
    await rows(page).filter({ hasText: "NIFTY BANK" }).getByRole("button", { name: /^NIFTY BANK/ }).click();
    await expect(sheet).toHaveCount(0);
    await expect(page).toHaveURL(/\/charts\/NIFTY%20BANK$/);
  });

  test("UI2-4c: the compact drawing menu - 44 px tools, picking one closes it and says how to place it", async ({ page }) => {
    const calls = await open(page, "light");
    await chartReady(page);
    await page.getByRole("button", { name: "Drawing tools" }).click();
    const menu = page.getByRole("dialog", { name: "Drawing tools" });
    await expect(menu.getByRole("button")).toHaveText(["Trend line", "Horizontal line", "Ray", "Rectangle", "Text", "Measure",
      "Impulse wave", "Correction wave", "Triangle wave", "Double combination", "Triple combination",
      "Fib retracement", "Fib extension", "Parallel channel", "Vertical line", "Long position", "Short position", "Hide all", "Delete all"]);
    for (const h of await menu.getByRole("button").evaluateAll((els) => els.map((e) => e.getBoundingClientRect().height))) expect(h).toBeGreaterThanOrEqual(44);
    const right = await menu.evaluate((e) => e.getBoundingClientRect().right);
    expect(right).toBeLessThanOrEqual(390);
    await menu.getByRole("button", { name: "Horizontal line" }).click();
    await expect(menu).toHaveCount(0);
    await expect(page.getByText("Tap the chart to place the horizontal line.")).toBeVisible();
    const plot = page.locator("[data-page='charts-v2'] .tv-lightweight-charts").first();
    const box = (await plot.boundingBox())!;
    await page.mouse.click(box.x + box.width / 2, box.y + box.height / 4);
    await expect.poll(() => calls.drawingPosts.length).toBe(1);
    expect(calls.drawingPosts[0]).toMatchObject({ timeframe: "5min" });
  });

  test("CT-1 L1: one tab row, one toolbar line (Symbol · Timeframe · Indicators · Draw · More); Multi-chart under More and back", async ({ page }) => {
    await open(page, "light", WATCH);
    await chartReady(page);
    await expect(page.getByRole("tab", { name: "Multi-chart" })).toHaveCount(0);                // no second tab row on a phone
    const bar = page.getByRole("toolbar", { name: "Chart controls" });
    await expect(bar).toHaveAttribute("data-chart-toolbar", "phone");
    const tops = await bar.evaluate((el) => [...el.children].map((c) => c.getBoundingClientRect().top));
    expect(Math.max(...tops) - Math.min(...tops)).toBeLessThan(20);                            // one line
    await expect(bar.getByRole("combobox", { name: "Symbol" })).toBeVisible();
    await expect(bar.getByRole("button", { name: /^Timeframe: / })).toBeVisible();
    await expect(bar.getByRole("button", { name: /^Indicators/ })).toBeVisible();
    await expect(bar.getByRole("button", { name: "Drawing tools" })).toBeVisible();
    for (const gone of ["Chart settings", "Full screen", "Watchlist", "Undo drawing"]) await expect(bar.getByRole("button", { name: gone, exact: true })).toHaveCount(0);
    await bar.getByRole("button", { name: "More chart controls" }).click();
    const more = page.getByRole("dialog", { name: "More chart controls" });
    await expect(more.getByRole("radiogroup", { name: "Chart type" })).toBeVisible();
    for (const h of await more.getByRole("button").evaluateAll((els) => els.map((e) => e.getBoundingClientRect().height))) expect(h).toBeGreaterThanOrEqual(44);
    expect(await more.evaluate((e) => e.getBoundingClientRect().right)).toBeLessThanOrEqual(390);
    await more.getByRole("radio", { name: "Bars" }).click();
    await expect(more.getByRole("radio", { name: "Bars" })).toHaveAttribute("aria-checked", "true");
    await more.getByRole("button", { name: "Multi-chart", exact: true }).click();
    await expect(page).toHaveURL(/tab=multi/);
    await cellsReady(page, 2);
    await page.getByRole("button", { name: "Back to one chart" }).click();
    await expect(page).not.toHaveURL(/tab=multi/);
    await expect(bar).toBeVisible();
  });

  for (const theme of THEMES) test(`UI2-4d: the Multi-chart tab - one or two charts, stacked, no sideways scroll, 44 px targets (${theme})`, async ({ page }) => {
    await open(page, theme, { path: "/charts?tab=multi" });
    await cellsReady(page, 2);
    await expect(page.getByRole("group", { name: "Charts on screen" }).getByRole("button")).toHaveText(["1", "2"]);
    const [a, b] = await cells(page).evaluateAll((els) => els.map((e) => e.getBoundingClientRect()).map((r) => ({ x: r.x, y: r.y, w: r.width })));
    expect(b.y).toBeGreaterThan(a.y);                                                           // stacked
    expect(b.x).toBe(a.x);
    await expectPhoneLayout(page);
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.mouse.move(0, 0);
    await expect(page).toHaveScreenshot(`charts-v2-multi-390-${theme}.png`, SHOT);
  });

  test("UI2-4d: an eight-chart layout on a phone shows its first two and says so", async ({ page }) => {
    await open(page, "light", { path: "/charts?tab=multi",
      storage: { [DRAFT]: JSON.stringify(layoutOf(Array.from({ length: 8 }, (_, i) => [i % 2 ? "NIFTY BANK" : "NIFTY 50", "5min", null] as [string, string, null]))) } });
    await cellsReady(page, 2);
    await expect(page.getByText("This screen shows the first 2 of the layout's 8 charts.")).toBeVisible();
    await expect(page.getByRole("button", { name: "2 charts" })).toHaveAttribute("aria-pressed", "true");
  });
});

// CT-1 L1: the phone has no Multi-chart sub-tab row any more, so the cells start higher: a shorter screen keeps the second
// chart off screen past the margin.
test.describe("v2 Charts 390x480 phone: off-screen cells (UI2-4d)", () => {
  test.use({ viewport: { width: 390, height: 480 }, isMobile: true, hasTouch: true, deviceScaleFactor: 1 });

  test("the second chart reads its candles only once it is scrolled into view", async ({ page }) => {
    const calls = await open(page, "light", { path: "/charts?tab=multi",
      storage: { [DRAFT]: JSON.stringify(layoutOf([["NIFTY 50", "5min", null], ["NIFTY BANK", "5min", null]])) } });
    await expect(page.locator("[data-multi-chart] .tv-lightweight-charts")).toHaveCount(2);
    await expect.poll(() => calls.candles.filter((c) => c.symbol === "NIFTY 50" && !c.before).length).toBe(1);
    const below = await cells(page).nth(1).evaluate((e) => e.getBoundingClientRect().top - window.innerHeight);
    expect(below).toBeGreaterThan(64);                                                       // off screen, past the margin
    await page.clock.runFor(65_000);
    expect(calls.candles.filter((c) => c.symbol === "NIFTY BANK")).toHaveLength(0);
    expect(calls.ltpSymbols).not.toContain("NIFTY BANK");
    await cells(page).nth(1).scrollIntoViewIfNeeded();
    await expect.poll(() => calls.candles.filter((c) => c.symbol === "NIFTY BANK" && !c.before).length).toBe(1);
    await cellsReady(page, 2);
  });
});

// --- Owner 21 Nov ("selected drawing i cant delete or move so make it like tradingview"): the selected drawing's bar --

const drawingBar = (page: Page) => page.locator("[data-drawing-selection-bar]");
const chartPlot = (page: Page) => page.locator("[data-page='charts-v2'] .tv-lightweight-charts").first();
const SHOTS_DIR = process.env.DRAW_SHOTS;

/** A trend line drawn with the rail (desktop) or the Draw menu (phone), restyled from the bar: the second swatch,
 * width 3. The bar stays open with the drawing selected. */
async function drawRestyled(page: Page, calls: ChartsCalls, phone: boolean) {
  if (phone) {
    await page.getByRole("button", { name: "Drawing tools" }).click();
    await page.getByRole("dialog", { name: "Drawing tools" }).getByRole("button", { name: "Trend line" }).click();
  } else {
    await page.getByRole("group", { name: "Drawing tools" }).getByRole("button", { name: "Trend line" }).click();
  }
  const box = (await chartPlot(page).boundingBox())!;
  await page.mouse.click(box.x + box.width * 0.25, box.y + box.height * 0.55);
  await page.mouse.click(box.x + box.width * 0.6, box.y + box.height * 0.25);
  await expect.poll(() => calls.drawingPosts.length).toBe(1);
  const bar = drawingBar(page);
  await bar.getByRole("button", { name: "Colour" }).click();
  await bar.getByRole("dialog", { name: "Colour" }).locator("[data-swatch]").nth(1).click();
  await expect.poll(() => calls.drawingPuts.length).toBe(1);
  await bar.getByRole("button", { name: "Line width and style" }).click();
  await bar.getByRole("radio", { name: "Width 3" }).click();
  await expect.poll(() => calls.drawingPuts.length).toBe(2);
  await page.keyboard.press("Escape");
  await expect(bar.getByRole("dialog")).toHaveCount(0);
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());      // the resting look for the shot
  await page.mouse.move(0, 0);
  return bar;
}

/** Owner review 21 Nov: the selected drawing's bar never covers the chart's top-left row (the Open / High / Low / Close
 * readout while the crosshair is on the chart). */
async function expectBarClearOfReadout(page: Page, scope: Locator) {
  const readout = scope.locator("[data-chart-readout]").first();
  await expect(readout).toBeVisible();
  const toolbar = scope.locator("[data-drawing-selection-bar] [role='toolbar']");
  await expect.poll(async () => {
    const [r, b] = [(await readout.boundingBox())!, (await toolbar.boundingBox())!];
    return r.x < b.x + b.width && r.x + r.width > b.x && r.y < b.y + b.height && r.y + r.height > b.y;
  }).toBe(false);
}

test.describe("v2 Charts 1440: the selected drawing's bar", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  for (const theme of THEMES) {
    test(`a restyled trend line with its bar looks the same (${theme})`, async ({ page }) => {
      const calls = await open(page, theme);
      await chartReady(page);
      const bar = await drawRestyled(page, calls, false);
      await expect(bar).toBeVisible();
      const box = (await chartPlot(page).boundingBox())!;
      await page.mouse.move(box.x + box.width * 0.45, box.y + box.height * 0.7);
      await expectBarClearOfReadout(page, page.locator("[data-page='charts-v2']"));
      await page.mouse.move(0, 0);
      if (SHOTS_DIR) await page.screenshot({ path: `${SHOTS_DIR}/after-charts-1440-${theme}.png`, animations: "disabled" });
      await expect(page.locator("[data-tour='charts-chart']")).toHaveScreenshot(`charts-v2-drawing-bar-1440-${theme}.png`, SHOT);
    });
  }

  test("a horizontal line: no extension offered; width saves, Delete removes it without asking, Undo brings it back", async ({ page }) => {
    const calls = await open(page, "light");
    await chartReady(page);
    await page.getByRole("group", { name: "Drawing tools" }).getByRole("button", { name: "Horizontal line" }).click();
    const box = (await chartPlot(page).boundingBox())!;
    await page.mouse.click(box.x + box.width / 2, box.y + box.height / 4);
    await expect.poll(() => calls.drawingPosts.length).toBe(1);
    const bar = drawingBar(page);
    const toolbar = bar.getByRole("toolbar", { name: "Horizontal line settings" });
    await expect(toolbar).toBeVisible();                       // the bar renders after the save comes back
    expect(await toolbar.getByRole("button").evaluateAll((els) => els.map((e) => e.getAttribute("aria-label")))).toEqual([
      "Colour", "Line width and style", "Lock", "Duplicate", "Delete", "Close"]);
    await toolbar.getByRole("button", { name: "Line width and style" }).click();
    await bar.getByRole("radio", { name: "Width 2" }).click();
    await expect.poll(() => calls.drawingPuts.length).toBe(1);
    expect(calls.drawingPuts[0]).toMatchObject({ id: 1, drawing: { kind: "hline", style: { width: 2 } } });
    await toolbar.getByRole("button", { name: "Delete" }).click();
    await expect.poll(() => calls.drawingDeletes).toEqual([1]);
    await expect(bar).toHaveCount(0);
    await expect(page.getByRole("alertdialog")).toHaveCount(0);                                   // no question for one drawing
    await page.getByRole("button", { name: "Undo drawing" }).click();
    await expect.poll(() => calls.drawingPosts.length).toBe(2);
    expect(calls.drawingPosts[1]).toMatchObject({ drawing: { kind: "hline", style: { width: 2 } } });
  });
});

test.describe("v2 Charts 390: the selected drawing's bar", () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 1 });

  for (const theme of THEMES) {
    test(`docked low on the chart, 44 px buttons, inside the screen (${theme})`, async ({ page }) => {
      const calls = await open(page, theme);
      await chartReady(page);
      const bar = await drawRestyled(page, calls, true);
      const toolbar = bar.getByRole("toolbar", { name: "Trend line settings" });
      const tb = (await toolbar.boundingBox())!;
      const box = (await chartPlot(page).boundingBox())!;
      expect(tb.y).toBeGreaterThan(box.y + box.height / 2);
      expect(tb.x).toBeGreaterThanOrEqual(0);
      expect(tb.x + tb.width).toBeLessThanOrEqual(390);
      expect(await toolbar.evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(0);   // every button in view
      for (const h of await toolbar.getByRole("button").evaluateAll((els) => els.map((e) => e.getBoundingClientRect().height))) expect(h).toBeGreaterThanOrEqual(44);
      await expectPhoneLayout(page);
      if (SHOTS_DIR) await page.screenshot({ path: `${SHOTS_DIR}/after-charts-390-${theme}.png`, animations: "disabled" });
      await expect(page.locator("[data-tour='charts-chart']")).toHaveScreenshot(`charts-v2-drawing-bar-390-${theme}.png`, SHOT);
    });
  }
});

test.describe("flag off", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  /** Records whether the old chart's "No candles yet ... session token has expired" line ever showed, and whether it did
   * before the first candle read went out (while the window waited for the flags) - UI2-4e review. */
  async function watchEmptyText(page: Page): Promise<{ beforeRead: () => boolean | null }> {
    await page.addInitScript(() => {
      const w = window as unknown as { __emptySeen?: boolean };
      new MutationObserver(() => { if (document.body?.textContent?.includes("No candles yet")) w.__emptySeen = true; })
        .observe(document, { subtree: true, childList: true, characterData: true });
    });
    let seen: boolean | null = null;
    await page.route(/\/api(?:\/v1)?\/market-data\/candles$/, async (r) => {
      if (seen === null) seen = await page.evaluate(() => !!(window as unknown as { __emptySeen?: boolean }).__emptySeen);
      return r.fallback();
    });
    return { beforeRead: () => seen };
  }

  for (const [name, answer] of [["answers 500", "500"], ["never answers", "never"]] as const) {
    test(`the flags read ${name}: the old chart window loads (no redirect), with the placeholder while it waits`, async ({ page }) => {
      const t0 = Date.now();
      let empty: Awaited<ReturnType<typeof watchEmptyText>> | null = null;
      const calls = await open(page, "dark", { flag: false, path: "/?chart=NIFTY%2050&tf=15min", settle: false, before: async (p) => {
        empty = await watchEmptyText(p);
        await p.route(/\/api(?:\/v1)?\/system\/features$/, (r) => (answer === "500" ? r.fulfill({ status: 500, json: { detail: "error" } }) : new Promise<void>(() => undefined)));
      } });
      if (answer === "never") await expect(page.getByRole("status", { name: "Loading the chart" })).toBeVisible();
      await expect(page.getByText("refreshes every minute · live price every 5 s · scroll left for older history")).toBeVisible({ timeout: 6_000 });
      expect(Date.now() - t0, "the shell's 3 s cap, not the 10 s fetch timeout").toBeLessThan(9_000);
      await expect.poll(() => calls.candles.some((c) => c.symbol === "NIFTY 50" && c.timeframe === "15min")).toBe(true);
      expect(empty!.beforeRead(), "the empty-chart line showed while the flags were read").toBe(false);
      await expect(page.getByText(/No candles yet/)).toHaveCount(0);
      expect(await page.evaluate(() => !!(window as unknown as { __emptySeen?: boolean }).__emptySeen), "the empty-chart line showed at all").toBe(false);
      await expect(page).toHaveURL(/\/\?chart=NIFTY%2050&tf=15min$/);
      await expect(page.locator("[data-page='charts-v2']")).toHaveCount(0);
    });
  }

  test("today's pages: no /charts page, and the ?chart= window as before", async ({ page }) => {
    const calls = await open(page, "dark", { flag: false, path: "/?chart=NIFTY%2050&tf=15min" });
    await expect(page.locator("[data-shell='v2']")).toHaveCount(0);
    await expect(page.locator("[data-page='charts-v2']")).toHaveCount(0);
    await expect(page.getByText("NIFTY 50").first()).toBeVisible();
    // UI2-4e: no redirect with the flag off - the window stays, with its own words and timeframe.
    await expect(page).toHaveURL(/\/\?chart=NIFTY%2050&tf=15min$/);
    await expect(page.getByText("refreshes every minute · live price every 5 s · scroll left for older history")).toBeVisible();
    await expect.poll(() => calls.candles.some((c) => c.timeframe === "15min")).toBe(true);
    await expect(page.locator("[data-live-chip]")).toHaveCount(0);
    await page.goto("/charts");
    await expect(page.locator("[data-page='charts-v2']")).toHaveCount(0);
  });
});

/** UX-11 PR 5 (owner, 27 Oct): numbers first - every Charts card / panel passes the text budget (one short visible
 * line, the rest in Details); the visible-word count is printed for the comparison page. */
for (const size of [{ width: 390, height: 844 }, { width: 1440, height: 900 }]) {
  test.describe(`v2 Charts text budget ${size.width}`, () => {
    test.use({ viewport: size });
    test("every card fits the text budget", async ({ page }) => {
      await open(page, "light");
      console.log(`[words] Charts ${size.width}: ${await visibleWords(page)}`);
      console.log(`[cards] ${JSON.stringify(await readCards(page))}`);
      expect(await textBudgetProblems(page)).toEqual([]);
    });
  });
}
