import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { mockApi } from "./mockApi";
import { screenerTool } from "./screenerTools";

/**
 * U9 TX1: the screen gallery on the Screener page - the method rail, the setup chips, an empty cell said out loud, and
 * the starters opened from the empty canvas (TPL-SCR-2: builder examples, not library cards; the library is browsed
 * with the intraday pack's sample, src/screener/taxonomyIntradaySample.json). The registry is the builder contract's
 * (src/screener/builderTexts.json) and the taxonomy is the server's own sample (src/screener/taxonomySample.json, checked against the data file by the
 * backend tests). With the flag off the taxonomy call fails and there is no "Browse screens" button.
 *
 * U7 LG1: the Legends cards (src/screener/legendsSample.json, the server's own payload) - the library header, a card's
 * disclaimer and its full card opened from "About", with focus on its heading and a way back.
 */
const read = (path: string): unknown => JSON.parse(readFileSync(new URL(path, import.meta.url), "utf8"));
const registry = (read("../src/screener/builderTexts.json") as { registry: unknown }).registry;
const taxonomy = read("../src/screener/taxonomySample.json") as { screens: { id: string; source: string }[] };
const taxonomyLegends = read("../src/screener/taxonomyLegendsSample.json");   // the taxonomy with `screener_legends` on
const taxonomyIntraday = read("../src/screener/taxonomyIntradaySample.json") as { screens: { id: string }[] };   // M94 pack on
const legends = read("../src/screener/legendsSample.json") as { header: string; cards: { id: string; name: string; disclaimer: string }[] };

async function screener(page: Page, galleryOn: boolean, legendsOn = false, served: unknown = null) {
  await page.addInitScript(() => { try { localStorage.setItem("atp_install_dismissed", "1"); } catch { /* storage unavailable */ } });
  await mockApi(page);
  await page.route(/\/api(\/v1)?\/screener\//, async (route) => {
    const url = route.request().url();
    if (/\/registry$/.test(url)) return route.fulfill({ json: { version: "screenql/1", timeframes: [], entries: registry } });
    if (/\/taxonomy$/.test(url)) {
      return galleryOn ? route.fulfill({ json: served ?? (legendsOn ? taxonomyLegends : taxonomy) })
        : route.fulfill({ status: 503, headers: { "X-Feature-Disabled": "screener_gallery" }, json: { detail: "disabled" } });
    }
    if (/\/legends$/.test(url)) {
      return legendsOn ? route.fulfill({ json: legends })
        : route.fulfill({ status: 503, headers: { "X-Feature-Disabled": "screener_legends" }, json: { detail: "disabled" } });
    }
    if (/\/validate$/.test(url)) return route.fulfill({ json: { ok: true, problems: [], text: "", plan: { cost: 1, lookback: {} } } });
    return route.fulfill({ status: 404, json: { detail: "Not found" } });
  });
  await page.goto("/screener");
  await expect(page.getByText("Start with a template or add your first condition.")).toBeVisible();
}

test("flag off: the page has no gallery button", async ({ page }) => {
  await screener(page, false);
  await expect(page.getByTestId("browse-screens")).toHaveCount(0);
});

test("no family on: the library lists no screen; the starters stay builder examples on the empty canvas", async ({ page }) => {
  // TPL-SCR-2: the starters are builder examples, not library cards - the server's default sample lists no screen
  expect(taxonomy.screens).toHaveLength(0);
  await screener(page, true);
  await screenerTool(page, "browse-screens");
  const dialog = page.getByRole("dialog", { name: "Screen library" });
  await expect(dialog.locator("[data-screen-id]")).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await page.getByRole("button", { name: "Oversold", exact: true }).click();
  await expect(page.getByRole("list", { name: "Stages - every one must pass" }).locator("li")).not.toHaveCount(0);
});

test("browse by method and setup and see an empty cell (a family on)", async ({ page }) => {
  await screener(page, true, false, taxonomyIntraday);
  await screenerTool(page, "browse-screens");
  const dialog = page.getByRole("dialog", { name: "Screen library" });
  await expect(dialog).toBeVisible();
  const rail = dialog.getByRole("navigation", { name: "Method" });
  const chips = dialog.getByRole("group", { name: "Setup type" });
  await expect(dialog.locator("[data-screen-id]")).toHaveCount(taxonomyIntraday.screens.length);

  await rail.getByRole("button", { name: /^Indicator \(/ }).click();
  await expect(rail.getByRole("button", { name: /^Indicator \(/ })).toHaveAttribute("aria-pressed", "true");
  await chips.getByRole("button", { name: /^Pullback \/ continuation/ }).click();
  await expect(dialog.getByTestId("gallery-empty")).toHaveText("No screens are filed under Indicator → Pullback / continuation yet.");

  await chips.getByRole("button", { name: /^Reversal/ }).click();
  await expect(dialog.locator("[data-screen-id]")).toHaveCount(1);
  await expect(dialog.getByTestId("gallery-count")).toContainText("1 screen · Indicator → Reversal");
  await expect(dialog.locator('[data-screen-id="intraday.rsi_extreme"]')).toBeVisible();
});

test("Legends: the library header, a card's disclaimer, its full card from About and back", async ({ page }) => {
  await screener(page, true, true);
  await screenerTool(page, "browse-screens");
  const dialog = page.getByRole("dialog", { name: "Screen library" });
  await dialog.getByRole("navigation", { name: "Method" }).getByRole("button", { name: /^Legends \(/ }).click();
  await expect(dialog.locator("[data-screen-id]")).toHaveCount(legends.cards.length);
  await expect(dialog.getByTestId("legends-header")).toHaveText(legends.header);

  const card = legends.cards.find((c) => c.id === "legends.darvas_box_breakout")!;
  await dialog.getByRole("button", { name: `About ${card.name}: the method, its sources and the screen` }).click();
  const article = dialog.getByRole("article", { name: card.name });
  await expect(article).toBeVisible();
  await expect(article.getByRole("heading", { name: card.name })).toBeFocused();
  await expect(article.getByTestId("legend-disclaimer")).toHaveText(card.disclaimer);
  await expect(article.getByRole("table")).toBeVisible();
  await expect(article.getByRole("button", { name: `Open ${card.name} in the builder` })).toBeDisabled();
  await article.getByRole("button", { name: "Back to screens" }).click();
  await expect(dialog.locator("[data-screen-id]")).toHaveCount(legends.cards.length);
});
