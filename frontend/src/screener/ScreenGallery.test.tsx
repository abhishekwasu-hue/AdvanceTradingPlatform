import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ScreenGallery, atDefaults } from "./ScreenGallery";
import sample from "./taxonomySample.json";
import type { Taxonomy } from "./taxonomy";
import { examplesAsScreens } from "./taxonomyTestData";

const tax = examplesAsScreens(sample as unknown as Taxonomy);
const render = (initial = {}, canOpen = () => true) =>
  renderToStaticMarkup(<ScreenGallery taxonomy={tax} canOpen={canOpen} onOpen={() => undefined} initial={initial} />);
const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

describe("ScreenGallery (U9 TX1)", () => {
  it("renders the method rail, the setup chips (with counts, zeros included) and a card per filed screen", () => {
    const html = render();
    expect(html).toContain('aria-label="Method"');
    expect(html).toContain('role="group" aria-label="Setup type"');
    for (const m of tax.methods) expect(html).toContain(m.label);
    for (const s of tax.setups) expect(html).toContain(s.label);
    expect(html.match(/data-screen-id=/g)).toHaveLength(tax.screens.length);
    expect(html).toContain("(none)");                                         // empty chips and rail rows say so
    expect(text(html)).toContain(`${tax.total} screens · All methods → All setups`);
    expect(html).toContain('aria-pressed="true"');                           // "All methods" and "All setups"
  });

  it("filters to one cell and shows an empty cell honestly", () => {
    const one = render({ method: "indicator", setup: "momentum" });
    expect(one.match(/data-screen-id=/g)).toHaveLength(1);
    expect(one).toContain('data-screen-id="starter.momentum"');
    const empty = render({ method: "price_action", setup: "breakout" });
    expect(empty).not.toContain("data-screen-id=");
    expect(text(empty)).toContain("No screens are filed under Price action → Breakout / breakdown yet.");
    expect(text(empty)).toContain("0 screens · Price action → Breakout / breakdown");
  });

  it("filters by search", () => {
    const html = render({ query: "EMA" });
    const expected = tax.screens.filter((s) => `${s.name} ${s.definition}`.toLowerCase().includes("ema")).length;
    expect(expected).toBeGreaterThanOrEqual(2);                              // two starters and the Raschke-style card (U7 LG1)
    expect(html.match(/data-screen-id=/g)).toHaveLength(expected);
  });

  it("names each Open button and disables it when the page cannot load the screen", () => {
    const html = render({}, () => false);
    expect(html).toContain('aria-label="Open Momentum in the builder"');
    expect(html.match(/disabled=""/g)?.length).toBe(tax.screens.length);
  });

  it("draws the full method × setup matrix with row and column headers; empty cells read as none", () => {
    const html = render();
    expect(html).toContain("<caption");
    expect(html.match(/scope="row"/g)).toHaveLength(tax.methods.length);
    expect(html.match(/scope="col"/g)).toHaveLength(tax.setups.length + 1);
    const cells = tax.methods.length * tax.setups.length;
    const filled = Object.values(tax.matrix).flatMap((r) => Object.values(r)).filter((n) => n > 0).length;
    expect(html.match(/data-empty-cell/g)).toHaveLength(cells - filled);
  });

  it("uses no advice wording and no Devanagari", () => {
    const words = text(render()).toLowerCase();
    for (const w of [" buy ", " sell ", "recommend", " target", " best ", "guarantee"]) expect(words).not.toContain(w);
    expect(/[\u0900-\u097f]/.test(words)).toBe(false);
  });

  it("SCR-CLEAN: a merged screen is one card with its settings as chips; the default option is picked", () => {
    const merged: Taxonomy = {
      ...tax,
      screens: [{ ...tax.screens[0], id: "pa.fault_low", source: "pa", settings: [
        { key: "side", label: "Side", default: "both", options: [{ value: "long", label: "Long" }, { value: "short", label: "Short" }, { value: "both", label: "Both" }] },
      ] }],
    };
    const html = renderToStaticMarkup(<ScreenGallery taxonomy={merged} canOpen={() => true} onOpen={() => undefined} />);
    expect(html.match(/data-screen-id=/g)).toHaveLength(1);
    expect(html).toContain('data-setting="side"');
    expect(html).toMatch(/aria-pressed="true"[^>]*data-value="both"/);
    expect(html).toMatch(/aria-pressed="false"[^>]*data-value="long"/);
    expect(text(html)).toContain("Side Long Short Both");
    expect(render()).not.toContain('data-testid="screen-setting"');          // a screen with one definition has none
  });

  it("SCR-CLEAN: Circuit Watch says no price band applies only when the picked list is F&O stocks only", () => {
    const one: Taxonomy = { ...tax, screens: [{ ...tax.screens[0], id: "intraday.circuit_watch", source: "intraday" }] };
    const scanner = { id: "intraday.circuit_watch", name: "Circuit Watch", definition: "", text: "", base_tf: "5m", params: [], unset: [],
      mirror_of: null, footer: "", fo_only_note: "Stocks with futures and options have no daily price band." };
    const on = renderToStaticMarkup(<ScreenGallery taxonomy={one} canOpen={() => true} onOpen={() => undefined}
                                                  intraday={{ "intraday.circuit_watch": scanner }} foOnly />);
    expect(on).toContain('data-testid="screen-fo-note"');
    expect(text(on)).toContain("no daily price band");
    const off = renderToStaticMarkup(<ScreenGallery taxonomy={one} canOpen={() => true} onOpen={() => undefined}
                                                   intraday={{ "intraday.circuit_watch": scanner }} />);
    expect(off).not.toContain('data-testid="screen-fo-note"');
  });
});

describe("TPL-SCR-2 Step 5: Deploy as a bot on a screen that has a card", () => {
  const first = tax.screens[0];
  const card = { template: "B1", name: "Made-up range break", settings: { level_kind: "donchian" }, sides: "both" as const, timeframe: "1d" };
  it("links the screen's card with its matching choice and timeframe (a pre-fill, nothing starts)", () => {
    const html = renderToStaticMarkup(<ScreenGallery taxonomy={tax} canOpen={() => true} onOpen={() => undefined} cards={{ [first.id]: card }} />);
    const one = html.split(`data-screen-id="${first.id}"`)[1].split("</article>")[0];
    expect(one).toContain('href="/deployments?template=B1&amp;timeframe=1d&amp;set.level_kind=donchian"');
    expect(one).toContain("Deploy as a bot");
    expect(html.match(/data-testid="screen-deploy"/g)?.length).toBe(1);   // only the screen that has a card
  });
  it("no card map, no button", () => {
    expect(renderToStaticMarkup(<ScreenGallery taxonomy={tax} canOpen={() => true} onOpen={() => undefined} />)).not.toContain("screen-deploy");
  });
  it("a picked setting other than the Side changes the detector: the link waits for the defaults", () => {
    const screen = { settings: [{ key: "side", label: "Side", options: [], default: "both" }, { key: "length", label: "Length", options: [], default: "20" }] };
    expect(atDefaults(screen as never, undefined)).toBe(true);
    expect(atDefaults(screen as never, { side: "short", length: "20" })).toBe(true);
    expect(atDefaults(screen as never, { side: "both", length: "55" })).toBe(false);
  });
});
