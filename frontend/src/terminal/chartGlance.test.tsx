import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ChartGlanceV2, splitAreas } from "./ChartGlanceV2";
import { ConclusionViewV2 } from "./ConclusionPanelV2";
import { callWords } from "../signals/language";
import type { ChartArea, ChartView, Conclusion } from "./conclusion";

const area = (side: "buyer" | "seller", low: number, high: number, where: ChartArea["where"], extra: Partial<ChartArea> = {}): ChartArea => ({
  side, acts_as: side, low, high, range: `${low.toLocaleString("en-IN")}–${high.toLocaleString("en-IN")}`, state: "fresh",
  state_short: "Fresh", state_words: "untouched since it formed", timeframe: "15-minute", where, next: false, commitment: false, ...extra,
});

/** The owner's 2 Dec screenshot (SENSEX, 15-minute), highest first, with the last close between the areas. */
const VIEW: ChartView = {
  tf_words: "15-minute", direction: "up", weak: true, structure_words: "up, weakening", event: "a change of character",
  event_direction: "down", price: 84700, price_text: "84,700", trend: null,
  areas: [
    area("seller", 85724.54, 85724.54, "above"),
    area("seller", 85238.9, 85238.9, "above", { next: true }),
    area("seller", 84536.73, 85110.24, "inside", { acts_as: "buyer", state: "flipped", state_short: "Flipped",
      state_words: "price closed through it and held beyond; it now acts on the other side" }),
    area("buyer", 84258.97, 84258.97, "below", { next: true, commitment: true }),
    area("buyer", 83410.57, 83410.57, "below", { acts_as: "seller", state: "flipped", state_short: "Flipped" }),
    area("buyer", 82868.3, 82868.3, "below"),
  ],
};

describe("owner 2 Dec: the Chart section as a glance", () => {
  it("shows the structure headline, the last event against it, and the price line between the areas", () => {
    const html = renderToStaticMarkup(<ChartGlanceV2 v={VIEW} />);
    expect(html).toContain("15-minute: Up, weakening");
    expect(html).toMatch(/data-event="down"[^>]*border-warn/);
    expect(html).toContain("Price now");
    const order = [...html.matchAll(/data-area-where="(\w+)"|data-price-now/g)].map((m) => m[1] ?? "price");
    expect(order.slice(0, 5)).toEqual(["above", "above", "price", "inside", "below"]);
    expect(html).toContain("Next above");
    expect(html).toContain("Next below");
    expect(html).toContain("Price is here");
    expect(html).toContain("Commitment candle");
    expect(html).toContain("Flipped (was seller)");
  });

  it("shows the nearest two areas on each side and folds the rest under More areas", () => {
    const { shown, more } = splitAreas(VIEW.areas, true);
    expect(shown.map((a) => a.low)).toEqual([85724.54, 85238.9, 84536.73, 84258.97, 83410.57]);
    expect(more.map((a) => a.low)).toEqual([82868.3]);
    expect(renderToStaticMarkup(<ChartGlanceV2 v={VIEW} />)).toContain("More areas (1)");
    expect(splitAreas(VIEW.areas, false).more).toEqual([]);
  });

  it("carries no trade-call words", () => {
    const text = renderToStaticMarkup(<ChartGlanceV2 v={VIEW} />).replace(/<[^>]+>/g, " ");
    expect(callWords(text)).toEqual([]);
  });

  it("replaces the plain lines in the Chart section when the view is there", () => {
    const data = {
      symbol: "SENSEX", expiry: null, tf: "15m", as_of: "2026-12-02T10:00:00+00:00", fingerprint: "f", note: "", readings: [], needs_you: [],
      glance: { lean: { side: "up", count: 1, of: 1, words: "Lean up" }, meter: { up: 1, down: 0, range: 0, none: 0, total: 1 }, agrees: [], conflicts: [], line: "" },
      sections: [{ key: "chart", title: "Chart", status: "ok", source: "c", as_of: null, note: null, view: VIEW,
        lines: [{ text: "Seller area: 85,724.54–85,724.54 (untouched since it formed).", tone: "down", kind: "signal", source: "s", as_of: null }] }],
    } as Conclusion;
    const html = renderToStaticMarkup(<ConclusionViewV2 data={data} state="ok" />);
    expect(html).toContain("data-chart-glance");
    expect(html).not.toContain("(untouched since it formed).");
  });
});
