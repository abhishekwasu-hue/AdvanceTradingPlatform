import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { mockApi } from "./mockApi";

/**
 * SCR-CLEAN F8: Find setups at 360 px with the Copilot chat bubble on. The Conditions header's "Show" button and its
 * empty line ("Pick a scan above, or add your first condition.") keep the bubble's width free at their right on a phone,
 * so the bubble never covers them at any scroll; at the page's end both are clear of the bubble and the Run bar.
 * Mocked API only. F8_SHOTS=<dir> (and F8_TAG) writes the proof shots.
 */
const read = (path: string): unknown => JSON.parse(readFileSync(new URL(path, import.meta.url), "utf8"));
const registry = (read("../src/screener/builderTexts.json") as { registry: unknown }).registry;
const SHOTS = process.env.F8_SHOTS;
const TAG = process.env.F8_TAG ?? "after";
const EMPTY = "Pick a scan above, or add your first condition.";

test.use({ viewport: { width: 360, height: 740 }, isMobile: true, hasTouch: true, deviceScaleFactor: SHOTS ? 2 : 1 });

type Box = { top: number; bottom: number; left: number; right: number };
const overlaps = (a: Box, b: Box) => a.top < b.bottom && a.bottom > b.top && a.left < b.right && a.right > b.left;

async function boxes(page: Page) {
  return page.evaluate((empty) => {
    const box = (e: Element | null | undefined) => { const b = e!.getBoundingClientRect(); return { top: b.top, bottom: b.bottom, left: b.left, right: b.right }; };
    // the empty line's text itself (a Range), not its padded box
    const p = [...document.querySelectorAll("p")].find((x) => x.textContent === empty)!;
    const range = document.createRange();
    range.selectNodeContents(p);
    const lines = [...range.getClientRects()].map((r) => ({ top: r.top, bottom: r.bottom, left: r.left, right: r.right }));
    return { bubble: box(document.querySelector("[data-chat-bubble]")), show: box(document.querySelector("[data-testid='conditions-toggle']")),
      lines, bar: box(document.querySelector("[data-testid='screener-bottom-bar']")) };
  }, EMPTY);
}

async function settle(page: Page) {
  await expect.poll(() => page.evaluate(() => {
    const b = document.querySelector("[data-chat-bubble]");
    return !!b && !b.hasAttribute("data-scrolling") && getComputedStyle(b).opacity === "1";
  })).toBe(true);
}

test("the chat bubble never covers the Conditions header's Show button or its empty line", async ({ page }) => {
  await page.addInitScript(() => {
    try {
      localStorage.setItem("atp_appearance", JSON.stringify({ theme: "dark" }));
      localStorage.setItem("atp_install_dismissed", "1");
      localStorage.setItem("atp_page_intro_dismissed:2", JSON.stringify(["screener", "copilot-chat"]));
    } catch { /* storage unavailable */ }
  });
  await page.route(/fonts\.(googleapis|gstatic)\.com/, (r) => r.abort());
  await mockApi(page, { features: { ui_v2: true, screener_v2: true, screener_gallery: true, screener_builder_u2: true, ai_copilot: true },
    brokers: [{ broker_name: "upstox", account_label: "primary", token_status: "VALID", token_expires_at: null, last_verified_at: null,
      needs_login: false, oauth_supported: true, oauth_callback_url: null, login_url_supported: false, code_param: null }] });
  await page.route(/\/api(\/v1)?\/screener\//, async (route) => {
    const url = route.request().url();
    if (/\/registry$/.test(url)) return route.fulfill({ json: { version: "screenql/1", timeframes: [], entries: registry } });
    if (/\/validate$/.test(url)) return route.fulfill({ json: { ok: true, problems: [], text: "", plan: { cost: 1, lookback: {} } } });
    return route.fulfill({ status: 503, headers: { "X-Feature-Disabled": "screener_legends" }, json: { detail: "disabled" } });
  });
  await page.goto("/screener");
  await page.addStyleTag({ content: "*, *::before, *::after { font-family: 'DejaVu Sans', sans-serif !important; caret-color: transparent !important; }" });
  await expect(page.getByTestId("start-scan")).toBeVisible();
  await expect(page.locator("[data-chat-bubble]")).toBeVisible();
  await expect(page.getByText(EMPTY)).toBeAttached();

  // Scroll the header, then the empty line, through the bubble's band just above the Run bar.
  const first = await boxes(page);
  for (const [label, target] of [["show-in-band", first.show], ["text-in-band", first.lines[0]]] as const) {
    await page.evaluate((dy) => window.scrollBy(0, dy), Math.round(target.bottom - (first.bubble.bottom - 4)));
    await settle(page);
    const now = await boxes(page);
    expect(overlaps(now.show, now.bubble), `${label}: the bubble covers Show`).toBe(false);
    for (const line of now.lines) expect(overlaps(line, now.bubble), `${label}: the bubble covers the empty line`).toBe(false);
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/f8-${TAG}-${label}.png` });
  }
  // At the end of the page both sit clear of the bubble and of the Run bar.
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  await settle(page);
  const end = await boxes(page);
  for (const b of [end.show, ...end.lines]) {
    expect(overlaps(b, end.bubble)).toBe(false);
    expect(b.bottom).toBeLessThanOrEqual(end.bar.top);
  }
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/f8-${TAG}-end.png` });
});
