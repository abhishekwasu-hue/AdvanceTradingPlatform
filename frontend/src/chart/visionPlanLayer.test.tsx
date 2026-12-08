import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import chartsSource from "./ChartsPageV2.tsx?raw";
import type { Converters, Rect, Shape } from "../charting/geometry";
import { MENU_ITEMS, isOn, offKey, onCount, toggle } from "./indicatorsModel";
import {
  VISION_PLAN_LAYER_ID, VisionPlanStrip, isNiftySymbol, madeAt, placeLineLabels, stripText, visionDrawing, visionLayerData, visionShapes,
  type VisionPlanReply,
} from "./visionPlanLayer";

// Made-up prices only.
const PALETTE = { zone_demand: "rgb(0, 200, 0)", zone_supply: "rgb(200, 0, 0)", invalid: "rgb(250, 0, 0)", key: "rgb(150, 150, 150)", next: "rgb(250, 200, 0)" };
const PLAN: VisionPlanReply = {
  on: true, reason: null, status: "NOT_REVIEWED", approved: false, created_at: "2030-01-07T10:12:00+00:00", mode: "FULL",
  areas: [{ plan: 0, side: "buyer", low: 1000, high: 1010 }, { plan: 1, side: "seller", low: 1060, high: 1070 }],
  invalidation: 990, deciding: 1040, next: [{ plan: 0, price: 1080 }, { plan: 0, price: 1090 }, { plan: 1, price: 960 }],
  plan_inval: [{ plan: 0, price: 990 }],
};
// a pane 400 x 300 px for prices 950 (bottom) - 1100 (top)
const conv = (extra: Partial<Converters> = {}): Converters => ({
  x: (t) => t, y: (p) => 300 - ((p - 950) / 150) * 300, width: 400, height: 300, measure: (t) => t.length * 7, ...extra,
});
const overlaps = (a: Rect, b: Rect) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

describe("Vision plan layer: Indicators", () => {
  const s = (layers: string[]) => ({ panes: { volume: true, rsi: true }, overlays: [] as never[], layers });
  it("is on by default behind amw_vision, off when the trader turns it off, and back on", () => {
    const item = MENU_ITEMS.find((i) => i.id === VISION_PLAN_LAYER_ID)!;
    expect(item).toMatchObject({ group: "layers", label: "Vision plan", flag: "amw_vision", defaultOn: true });
    expect(isOn(VISION_PLAN_LAYER_ID, s([]))).toBe(true);
    expect(toggle(VISION_PLAN_LAYER_ID, s([]))).toEqual({ layers: [offKey(VISION_PLAN_LAYER_ID)] });
    expect(isOn(VISION_PLAN_LAYER_ID, s([offKey(VISION_PLAN_LAYER_ID)]))).toBe(false);
    expect(toggle(VISION_PLAN_LAYER_ID, s([offKey(VISION_PLAN_LAYER_ID)]))).toEqual({ layers: [] });
    expect(onCount(s([]), (f) => f === "amw_vision", ["layers"])).toBe(1);
    expect(onCount(s([]), () => false, ["layers"])).toBe(0);
  });

  it("the page wires it behind its flag, on unless turned off, with the strip above the chart", () => {
    expect(chartsSource).toContain('features.on("amw_vision")');
    expect(chartsSource).toContain("!view.layers.includes(offKey(VISION_PLAN_LAYER_ID))");
    expect(chartsSource.indexOf("<VisionPlanStrip")).toBeLessThan(chartsSource.indexOf("<ChartV2 "));
  });

  it("NIFTY only", () => {
    for (const s of ["NIFTY 50", "NIFTY", "nifty50"]) expect(isNiftySymbol(s)).toBe(true);
    for (const s of ["BANKNIFTY", "NIFTY BANK", "RELIANCE"]) expect(isNiftySymbol(s)).toBe(false);
  });
});

describe("Vision plan layer: the drawing", () => {
  it("bands by side, Invalid and Decides lines, one dashed Next per plan (its first)", () => {
    const d = visionDrawing(PLAN, PALETTE)!;
    expect(d.bands).toEqual([
      { low: 1000, high: 1010, side: "buyer", color: PALETTE.zone_demand },
      { low: 1060, high: 1070, side: "seller", color: PALETTE.zone_supply },
    ]);
    expect(d.lines.map((l) => [l.text, l.dash, l.color])).toEqual([
      ["Invalid 990", "solid", PALETTE.invalid], ["Decides 1,040", "solid", PALETTE.key],
      ["Next 1,080", "dashed", PALETTE.next], ["Next 960", "dashed", PALETTE.next],
    ]);
  });

  it("invalidation == deciding: ONE line Invalid / Decides", () => {
    const d = visionDrawing({ ...PLAN, deciding: 990 }, PALETTE)!;
    expect(d.lines.filter((l) => l.dash === "solid").map((l) => l.text)).toEqual(["Invalid / Decides 990"]);
  });

  it("no plan, flag off or nothing to draw: nothing", () => {
    expect(visionDrawing(null, PALETTE)).toBeNull();
    expect(visionDrawing({ on: false, reason: "x" }, PALETTE)).toBeNull();
    expect(visionDrawing({ on: true, plan: null, reason: "No vision plan yet" }, PALETTE)).toBeNull();
    expect(visionDrawing({ ...PLAN, areas: [], invalidation: null, deciding: null, next: [] }, PALETTE)).toBeNull();
    expect(visionLayerData(null)).toBeNull();
  });

  it("labels sit at the right edge, clear of the candle bodies and of each other, inside the pane", () => {
    const d = visionDrawing(PLAN, PALETTE)!;
    // candles over the right part of the pane around every level
    const bodies: Rect[] = Array.from({ length: 20 }, (_, i) => ({ x: 200 + i * 10, y: 60 + (i % 5) * 30, w: 6, h: 40 }));
    const c = conv({ bodies: () => bodies });
    const placed = placeLineLabels(d.lines, c);
    expect(placed).toHaveLength(4);
    for (const p of placed) {
      expect(p.rect.x).toBeGreaterThanOrEqual(0);
      expect(p.rect.x + p.rect.w).toBeLessThanOrEqual(400);
      expect(p.rect.y).toBeGreaterThanOrEqual(0);
      expect(p.rect.y + p.rect.h).toBeLessThanOrEqual(300);
      expect(bodies.some((b) => overlaps(p.rect, b))).toBe(false);
      // a label moved off its line is joined to it by a leader; one beside its line has none
      const y = c.y(p.line.price)!;
      const gap = p.rect.y > y ? p.rect.y - y : y - (p.rect.y + p.rect.h);
      if (gap > 2) expect(p.leader).toMatchObject({ y2: y });
      else expect(p.leader).toBeNull();
    }
    expect(visionShapes(d, c).filter((s) => s.type === "segment").length).toBeGreaterThanOrEqual(4);
    for (let i = 0; i < placed.length; i += 1) for (let j = i + 1; j < placed.length; j += 1) expect(overlaps(placed[i].rect, placed[j].rect)).toBe(false);
    // with nothing in the way, each label is at the right edge
    for (const p of placeLineLabels(d.lines, conv())) expect(p.rect.x + p.rect.w).toBeGreaterThan(390);
  });

  it("shapes: bands and lines under, the labels on top; Next dashed; no ids or trade words", () => {
    const shapes: Shape[] = visionShapes(visionDrawing(PLAN, PALETTE)!, conv({ labelStyle: { fontPx: 12, chip: "rgb(0, 0, 0)", ink: null } }));
    expect(shapes.filter((s) => s.type === "rect" && !("top" in s && s.top))).toHaveLength(2);
    const segs = shapes.filter((s): s is Extract<Shape, { type: "segment" }> => s.type === "segment");
    expect(segs.map((s) => s.dash)).toEqual(["solid", "solid", "dashed", "dashed"]);
    const texts = shapes.filter((s): s is Extract<Shape, { type: "text" }> => s.type === "text");
    expect(texts.map((t) => t.text).sort()).toEqual(["Decides 1,040", "Invalid 990", "Next 1,080", "Next 960"]);
    expect(texts.every((t) => t.top && t.align === "right")).toBe(true);
    expect(texts.map((t) => t.text).join(" ")).not.toMatch(/\b(buy|sell|target|stop|plan_\w*|id)\b/i);
  });

  it("candles all along a line: its label moves just clear of them with a leader back to the line", () => {
    const d = visionDrawing({ ...PLAN, areas: [], deciding: null, next: [] }, PALETTE)!;       // Invalid 990 alone, at y 220
    const c = conv({ bodies: () => [{ x: 0, y: 190, w: 400, h: 50 }] });                     // a wall of candles 190-240 px
    const [p] = placeLineLabels(d.lines, c);
    expect(p.rect.y + p.rect.h <= 190 || p.rect.y >= 240).toBe(true);
    expect(p.leader).toMatchObject({ y2: 220 });
    expect(p.rect.x + p.rect.w).toBeGreaterThan(390);                                         // still on the right
  });

  it("a level off the pane draws no line and no label", () => {
    const d = visionDrawing({ ...PLAN, next: [{ plan: 0, price: 5000 }] }, PALETTE)!;
    expect(placeLineLabels(d.lines, conv()).map((p) => p.line.text)).not.toContain("Next 5,000");
  });
});

describe("Vision plan layer: the strip", () => {
  it("names the status and the IST time it was made, in plain words", () => {
    expect(madeAt(PLAN.created_at)).toBe("7 Jan, 15:42 IST");
    expect(stripText(PLAN)).toBe("Vision plan · Not reviewed · 7 Jan, 15:42 IST");
    expect(stripText({ ...PLAN, status: "APPROVED", approved: true })).toBe("Vision plan · Approved · 7 Jan, 15:42 IST");
    expect(stripText({ ...PLAN, status: "BROKEN" })).toBe("Vision plan · Broken · 7 Jan, 15:42 IST");
    expect(stripText({ on: true, plan: null, reason: "No vision plan yet - the next FULL read runs after the close." }))
      .toBe("Vision plan · No vision plan yet - the next FULL read runs after the close.");
    expect(stripText({ on: false, reason: "The vision plan covers NIFTY only." })).toBeNull();
  });

  it("renders the strip with the status colour by meaning; nothing when the server says off", () => {
    const html = (reply: VisionPlanReply | null, failed = false) => renderToStaticMarkup(<VisionPlanStrip state={{ reply, loading: false, failed }} />);
    expect(html(PLAN)).toContain("Not reviewed");
    expect(html(PLAN)).toContain("7 Jan, 15:42 IST");
    expect(html({ ...PLAN, status: "APPROVED" })).toMatch(/data-vision-status="APPROVED" class="[^"]*text-up/);
    expect(html({ ...PLAN, status: "BROKEN" })).toMatch(/data-vision-status="BROKEN" class="[^"]*text-down/);
    expect(html({ on: false, reason: "off" })).toBe("");
    expect(html(null)).toBe("");
    expect(html(null, true)).toContain("Not available now");
    expect(html(PLAN)).not.toMatch(/FULL|NOT_REVIEWED<|"id"/);
  });
});
