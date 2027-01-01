import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import chartsSource from "./ChartsPageV2.tsx?raw";
import type { Converters, Rect, Shape } from "../charting/geometry";
import { MENU_ITEMS, isOn, offKey, onCount, toggle } from "./indicatorsModel";
import {
  LABEL_PAD, VISION_PLAN_LAYER_ID, VisionPlanStrip, isNiftySymbol, madeAt, placeLineLabels, planNotToday, stripText, visionDrawing, visionLayerData, visionShapes,
  type VisionPlanReply,
} from "./visionPlanLayer";

// Made-up prices only.
const PALETTE = { zone_demand: "rgb(0, 200, 0)", zone_supply: "rgb(200, 0, 0)", invalid: "rgb(250, 0, 0)", key: "rgb(150, 150, 150)", next: "rgb(250, 200, 0)" };
const SAME_DAY = Date.parse("2030-01-07T18:00:00+05:30");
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

  it("every label is right-aligned in the right-edge column, on its own line, inside the pane, none overlapping", () => {
    const d = visionDrawing(PLAN, PALETTE)!;
    const bodies: Rect[] = Array.from({ length: 20 }, (_, i) => ({ x: 200 + i * 10, y: 60 + (i % 5) * 30, w: 6, h: 40 }));
    const c = conv({ bodies: () => bodies });
    const placed = placeLineLabels(d.lines, c);
    expect(placed).toHaveLength(4);
    for (const p of placed) {
      expect(p.rect.x + p.rect.w).toBe(400 - LABEL_PAD);                                     // the right-edge column
      expect(p.rect.y).toBeGreaterThanOrEqual(0);
      expect(p.rect.y + p.rect.h).toBeLessThanOrEqual(300);
      const y = c.y(p.line.price)!;
      expect(p.rect.y + p.rect.h).toBe(y - 1);                                                 // just above its own line
      expect(p.leader).toBeNull();
    }
    for (let i = 0; i < placed.length; i += 1) for (let j = i + 1; j < placed.length; j += 1) expect(overlaps(placed[i].rect, placed[j].rect)).toBe(false);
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

  it("two labels that would collide: both stay at the right edge, the later stacked by one row with a leader", () => {
    // Invalid 990 and Next 992 are 4 px apart
    const d = visionDrawing({ ...PLAN, areas: [], deciding: null, next: [{ plan: 0, price: 992 }] }, PALETTE)!;
    const c = conv({ bodies: () => [{ x: 0, y: 0, w: 400, h: 300 }] });                       // candles everywhere: ignored
    const [inv, next] = placeLineLabels(d.lines, c);
    expect(inv.line.text).toBe("Invalid 990");
    expect(inv.leader).toBeNull();
    expect(overlaps(inv.rect, next.rect)).toBe(false);
    for (const p of [inv, next]) expect(p.rect.x + p.rect.w).toBe(400 - LABEL_PAD);
    expect(Math.abs(next.rect.y - inv.rect.y)).toBe(inv.rect.h);                               // the smallest shift: one row
    expect(next.leader).toMatchObject({ y2: c.y(992) });
  });

  it("a level off the pane draws no line and no label", () => {
    const d = visionDrawing({ ...PLAN, next: [{ plan: 0, price: 5000 }] }, PALETTE)!;
    expect(placeLineLabels(d.lines, conv()).map((p) => p.line.text)).not.toContain("Next 5,000");
  });
});

describe("Vision plan layer: the strip", () => {
  it("names the status and the IST time it was made, in plain words", () => {
    expect(madeAt(PLAN.created_at)).toBe("7 Jan, 15:42 IST");
    expect(stripText(PLAN, SAME_DAY)).toBe("Vision plan · Not reviewed · 7 Jan, 15:42 IST");
    expect(stripText({ ...PLAN, status: "APPROVED", approved: true }, SAME_DAY)).toBe("Vision plan · Approved · 7 Jan, 15:42 IST");
    expect(stripText({ ...PLAN, status: "BROKEN" }, SAME_DAY)).toBe("Vision plan · Broken · 7 Jan, 15:42 IST");
    expect(stripText({ on: true, plan: null, reason: "No vision plan yet - the next FULL read runs after the close." }))
      .toBe("Vision plan · No vision plan yet - the next FULL read runs after the close.");
    expect(stripText({ on: false, reason: "The vision plan covers NIFTY only." })).toBeNull();
  });

  it("renders the strip with the status colour by meaning; nothing when the server says off", () => {
    const html = (reply: VisionPlanReply | null, failed = false) => renderToStaticMarkup(<VisionPlanStrip state={{ reply, loading: false, failed }} now={SAME_DAY} />);
    expect(html(PLAN)).toContain("Not reviewed");
    expect(html(PLAN)).toContain("7 Jan, 15:42 IST");
    expect(html({ ...PLAN, status: "APPROVED" })).toMatch(/data-vision-status="APPROVED" class="[^"]*text-up/);
    expect(html({ ...PLAN, status: "BROKEN" })).toMatch(/data-vision-status="BROKEN" class="[^"]*text-down/);
    expect(html({ on: false, reason: "off" })).toBe("");
    expect(html(null)).toBe("");
    expect(html(null, true)).toContain("Not available now");
    expect(html(PLAN)).not.toMatch(/FULL|NOT_REVIEWED<|"id"/);
  });

  it("AMW-FALLBACK: the engine read of record carries its tag on the strip (warn colour); a vision read has none", () => {
    const engine: VisionPlanReply = { ...PLAN, source: "engine", tag: "ENGINE READ (AI unavailable)" };
    expect(stripText(engine, SAME_DAY)).toBe("Vision plan · ENGINE READ (AI unavailable) · Not reviewed · 7 Jan, 15:42 IST");
    const html = renderToStaticMarkup(<VisionPlanStrip state={{ reply: engine, loading: false, failed: false }} now={SAME_DAY} />);
    expect(html).toMatch(/data-testid="vision-plan-engine-tag" class="[^"]*text-warn[^"]*">ENGINE READ \(AI unavailable\)</);
    const vision = renderToStaticMarkup(<VisionPlanStrip state={{ reply: { ...PLAN, source: "vision", tag: null }, loading: false, failed: false }} now={SAME_DAY} />);
    expect(vision).not.toContain("ENGINE READ");
  });
});

describe("LIVE-CHART (4): a plan not read today is never shown as today's", () => {
  // the owner's case: the stored plan made 10 Dec 08:20 IST and broken on 11 Dec; no read since; seen on 14 Dec
  const OLD: VisionPlanReply = { ...PLAN, status: "BROKEN", created_at: "2026-12-10T02:50:00+00:00" };
  const ON_14_DEC = Date.parse("2026-12-14T11:00:00+05:30");

  it("says No plan today with the last read's date, not the old status", () => {
    expect(planNotToday(OLD, ON_14_DEC)).toBe(true);
    expect(stripText(OLD, ON_14_DEC)).toBe("Vision plan · No plan today · last 10 Dec, 08:20 IST");
    const html = renderToStaticMarkup(<VisionPlanStrip state={{ reply: OLD, loading: false, failed: false }} now={ON_14_DEC} />);
    expect(html).toContain("No plan today");
    expect(html).toContain("last 10 Dec, 08:20 IST");
    expect(html).not.toContain("Broken");
  });

  it("the same IST day keeps the status; IST midnight is the line (not UTC)", () => {
    expect(planNotToday(OLD, Date.parse("2026-12-10T23:59:00+05:30"))).toBe(false);
    expect(planNotToday(OLD, Date.parse("2026-12-11T00:00:00+05:30"))).toBe(true);
    expect(stripText(OLD, Date.parse("2026-12-10T15:00:00+05:30"))).toBe("Vision plan · Broken · 10 Dec, 08:20 IST");
    expect(planNotToday({ ...OLD, created_at: null }, ON_14_DEC)).toBe(true);
  });
});

// --- order "terminal waves": the read's own drawing ----------------------------------------------------------------------------
import { readingShapes } from "./amwReading";
import { EXTEND_BARS, clearTagLines, degreeOf, nearestZones, visionPlan, visionTimeframe, type VisionDraw, type VisionPalette } from "./visionPlanLayer";

const VP = { ...PALETTE, larger: "rgb(255, 213, 79)", current: "rgb(206, 147, 216)", forming: "rgb(129, 212, 250)",
             structure: "rgb(220, 220, 220)", trade_stop: "rgb(250, 140, 0)", trade_entry: "rgb(0, 150, 250)" } as unknown as VisionPalette;
const T0 = Date.UTC(2030, 0, 8, 4, 0) / 1000;
const iso = (i: number) => new Date((T0 + i * 900) * 1000).toISOString();
// 12 candles of 15 minutes, high = 1000 + 10 i, low = 990 + 10 i (bar 5 holds high 1050)
const CANDLES = Array.from({ length: 12 }, (_, i) => ({ timestamp: iso(i), high: 1000 + 10 * i, low: 990 + 10 * i, close: 995 + 10 * i }));
const DRAW: VisionDraw = {
  tf: "15m", last_time: iso(11),
  labels: [
    { time: iso(5), at: "high", text: "3", degree: "current", price: 1050 },
    { time: iso(2), at: "low", text: "(2)", degree: "larger", price: 1010, tf: "1h" },
    { time: iso(4), end: iso(8), at: "high", text: "(3)", degree: "larger", price: 1060, tf: "1h" },     // held by bar 6
    { time: iso(8), at: "low", text: "iv", degree: "forming", price: 1070 },
  ],
  lines: [{ t1: iso(2), p1: 1000, t2: iso(6), p2: 1040, extend: true, kind: "wave_line", value_at_last_bar: 1070 }],   // the read ended 2 bars back
  zones: [{ kind: "demand", proximal: 1030, distal: 1020, from_time: iso(3), role: "demand" },
          { kind: "plan_area", proximal: 1012, distal: 1005, from_time: null, role: "demand" }],
  levels: [{ kind: "sl", price: 1000 }, { kind: "t1", price: 1150 }, { kind: "decides", price: 1080 }, { kind: "exp_open", price: 1105 }],
};
const sec = (i: number) => T0 + i * 900;

describe("Vision plan layer: the read's drawing (terminal waves)", () => {
  it("maps the chart timeframes the read draws", () => {
    expect([visionTimeframe("5min"), visionTimeframe("15min"), visionTimeframe("60min"), visionTimeframe("day"), visionTimeframe("1min")])
      .toEqual(["5m", "15m", "1h", "1d", null]);
    expect([degreeOf("larger"), degreeOf("0"), degreeOf("current"), degreeOf("1"), degreeOf("forming"), degreeOf("2")])
      .toEqual(["larger", "larger", "current", "current", "forming", "forming"]);
  });

  it("labels sit on their candles by degree colour, a higher timeframe's on the candle holding its high", () => {
    const plan = visionPlan(DRAW, CANDLES, VP)!;
    const pts = plan.labels.filter((l) => l.kind === "point");
    expect(pts.map((l) => [l.text, l.time, l.position, l.color, l.bold])).toEqual([
      ["3", sec(5), "above", VP.current, true], ["(2)", sec(2), "below", VP.larger, true],
      ["(3)", sec(6), "above", VP.larger, true], ["iv", sec(8), "below", VP.forming, true]]);
    expect(pts.every((l) => l.pivot?.time === l.time)).toBe(true);
  });

  it("zones start at their base candle, lines run on past the last candle, levels carry short tags", () => {
    const plan = visionPlan(DRAW, CANDLES, VP)!;
    expect(plan.rects.map((r) => [r.t1, r.t2, r.low, r.high, r.color])).toEqual([
      [sec(3), "edge", 1020, 1030, VP.zone_demand], [sec(0), "edge", 1005, 1012, VP.zone_demand]]);
    const wave = plan.lines[0];
    expect(wave).toMatchObject({ t1: sec(2), p1: 1000, t2: sec(11) + EXTEND_BARS * 900, p2: 1000 + 10 * (11 - 2 + EXTEND_BARS) });
    const tags = plan.labels.filter((l) => l.kind === "edge").map((l) => l.text);
    // owner 10 Dec: the line tag is where the line is at this chart's last candle (1,090), not at the read (1,070)
    expect(tags).toEqual(["D 1,020-1,030", "Area 1,005-1,012", "Line 1,090", "SL 1,000", "T1 1,150", "Decides 1,080", "Exp. open ~1,105"]);
  });

  it("ZONE-LTP (owner 16 Dec): a demand zone above the last close or a supply zone below it is not drawn", () => {
    // last close 1,105: demand 1,110-1,120 sits above it and supply 1,050-1,060 below it - neither is drawn nor tagged
    const z: VisionDraw = { ...DRAW, levels: [], lines: [], zones: [
      { kind: "demand", proximal: 1120, distal: 1110, from_time: iso(3), role: "demand" },
      { kind: "supply", proximal: 1050, distal: 1060, from_time: iso(3), role: "supply" },
      { kind: "rez", proximal: 1130, distal: 1125, from_time: null, role: "demand" },
      { kind: "demand", proximal: 1030, distal: 1020, from_time: iso(3), role: "demand" },
      { kind: "supply", proximal: 1100, distal: 1110, from_time: iso(3), role: "supply" }] };
    const plan = visionPlan(z, CANDLES, VP)!;
    expect(plan.rects.map((r) => [r.low, r.high])).toEqual([[1020, 1030], [1100, 1110]]);
    expect(plan.labels.filter((l) => l.kind === "edge").map((l) => l.text)).toEqual(["D 1,020-1,030", "S 1,100-1,110"]);
  });

  it("owner 16 Dec (TD1.3 / PAR-D3): only the nearest demand below and the nearest supply above are drawn; areas stay", () => {
    // the owner's chart shape: last 25,664; three overlapping supply zones above, four demand zones below
    const Z = (kind: "demand" | "supply" | "plan_area", lo: number, hi: number) =>
      ({ kind, proximal: kind === "supply" ? lo : hi, distal: kind === "supply" ? hi : lo, from_time: null, role: kind === "plan_area" ? "demand" as const : kind });
    const zones = [Z("supply", 25952, 25995), Z("supply", 25925, 25958), Z("supply", 25915, 25932), Z("demand", 25864, 25901),
                   Z("demand", 25571, 25606), Z("demand", 25352, 25402), Z("demand", 25107, 25131), Z("plan_area", 25300, 25320)];
    expect(nearestZones(zones, 25664).map((z) => [z.kind, Math.min(z.proximal, z.distal)]))
      .toEqual([["supply", 25915], ["demand", 25571], ["plan_area", 25300]]);
    expect(nearestZones(zones, NaN)).toHaveLength(zones.length);
    const holding = Z("demand", 25650, 25680);
    expect(nearestZones([...zones, holding], 25664).filter((z) => z.kind === "demand")).toEqual([holding]);
  });

  it("a refined entry zone (REZ) is tagged with its proximal-distal and coloured by its side", () => {
    const rez: VisionDraw = { ...DRAW, zones: [{ kind: "rez", proximal: 1030, distal: 1022, from_time: iso(3), role: "demand" },
                                               { kind: "rez", proximal: 1100, distal: 1108, from_time: null, role: "supply" }] };
    const plan = visionPlan(rez, CANDLES, VP)!;
    expect(plan.rects.map((r) => [r.t1, r.low, r.high, r.color])).toEqual([
      [sec(3), 1022, 1030, VP.zone_demand], [sec(0), 1100, 1108, VP.zone_supply]]);
    const tags = plan.labels.filter((l) => l.kind === "edge").map((l) => l.text);
    expect(tags.slice(0, 2)).toEqual(["REZ 1,030-1,022", "REZ 1,100-1,108"]);
  });

  it("draws the whole pattern, no label on another or under a chart control", () => {
    const plan = visionPlan(DRAW, CANDLES, VP)!;
    const c: Converters = { x: (t) => 20 + ((t - T0) / 900) * 25, y: (p) => 400 - (p - 950) * 1.6, width: 420, height: 400,
                            measure: (t) => t.length * 7, avoid: [{ x: 330, y: 0, w: 90, h: 30 }] };
    const texts = readingShapes(plan, c).filter((s): s is Extract<Shape, { type: "text" }> => s.type === "text");
    expect(texts.map((t) => t.text)).toEqual(expect.arrayContaining(["3", "(2)", "(3)", "iv", "SL 1,000", "Exp. open ~1,105"]));
    expect(texts.length).toBe(plan.labels.length);
    const box = (t: Extract<Shape, { type: "text" }>): Rect => ({ x: t.x - (t.text.length * 7) / 2, y: t.y - 7, w: t.text.length * 7, h: 14 });
    for (const t of texts) expect(overlaps(box(t), c.avoid![0])).toBe(false);
  });

  it("no drawing, no candles: nothing", () => {
    expect(visionPlan(null, CANDLES, VP)).toBeNull();
    expect(visionPlan(DRAW, [], VP)).toBeNull();
  });
});

describe("tag lines never run through their own tags", () => {
  it("cuts a horizontal line where a tag sits on it and leaves other shapes alone", () => {
    const c = { x: () => 0, y: () => 0, width: 400, height: 300, measure: (t: string) => t.length * 6 } as unknown as Converters;
    const line: Shape = { type: "segment", x1: 100, y1: 50, x2: 400, y2: 50, color: "#f00", width: 1.5, dash: "dashed" };
    const tag: Shape = { type: "text", x: 370, y: 50, text: "SL 100", color: "#f00", align: "center", baseline: "middle", size: 12 };
    const slope: Shape = { type: "segment", x1: 0, y1: 0, x2: 400, y2: 60, color: "#fff", width: 1, dash: "solid" };
    const out = clearTagLines([line, tag, slope], c);
    const segs = out.filter((s): s is Extract<Shape, { type: "segment" }> => s.type === "segment");
    expect(segs).toHaveLength(3);                                               // the dashed line in two parts + the sloped one
    expect(segs[0]).toMatchObject({ x1: 100, x2: 370 - 18 - 4 });              // stops before the tag
    expect(segs[1]).toMatchObject({ x1: 370 + 18 + 4, x2: 400 });
    expect(segs[2]).toEqual(slope);
  });
});

describe("Vision plan layer: classic trend lines, channels and S/R (prompt v2.9, owner 11 Dec)", () => {
  const classic: VisionDraw = {
    ...DRAW, zones: [], labels: [],
    lines: [
      { t1: iso(2), p1: 1000, t2: iso(6), p2: 1040, extend: true, kind: "channel_lower", value_at_last_bar: null, family: "channel_lower", touches: 3, valid: true },
      { t1: iso(2), p1: 1060, t2: iso(6), p2: 1100, extend: true, kind: "channel_upper", value_at_last_bar: null, family: "channel_upper", touches: 2, valid: false },
      { t1: iso(1), p1: 1200, t2: iso(5), p2: 1160, extend: true, kind: "(4)", value_at_last_bar: null, family: "trendline", touches: 3, valid: true },
    ],
    levels: [{ kind: "support", price: 1010, touches: 3 }, { kind: "resistance", price: 1150 }],
  };

  it("support / lower line green, resistance / upper line red, a falling trend line red; tentative dashed, valid solid", () => {
    const plan = visionPlan(classic, CANDLES, VP)!;
    expect(plan.lines.map((l) => [l.color, l.dash])).toEqual([
      [VP.zone_demand, "solid"], [VP.zone_supply, "dashed"], [VP.zone_supply, "solid"],
      [VP.zone_demand, "solid"], [VP.zone_supply, "solid"]]);
  });

  it("tags: value at this chart's last candle, touches, both names once; S/R across the window", () => {
    const plan = visionPlan(classic, CANDLES, VP)!;
    const tags = plan.labels.filter((l) => l.kind === "edge").map((l) => l.text);
    expect(tags).toEqual(["Channel low 1,090", "Channel high 1,150", "TL 1,100 (3) · (4)", "S 1,010 (3x)", "R 1,150"]);
    expect(plan.lines.slice(3).map((l) => [l.t1, l.t2])).toEqual([[sec(0), "edge"], [sec(0), "edge"]]);
  });

  it("an older reply without a family stays an Elliott line", () => {
    const plan = visionPlan(DRAW, CANDLES, VP)!;
    expect([plan.lines[0].color, plan.lines[0].dash]).toEqual([VP.structure, "solid"]);
  });
});

// --- AMW-SCN S5: the scenario set (made-up prices) -------------------------------------------------------------------------------
import { scenarioView } from "./visionPlanLayer";

describe("Vision plan layer: scenarios (AMW-SCN S5)", () => {
  const zones: VisionDraw["zones"] = [
    { kind: "demand", proximal: 1120, distal: 1110, from_time: iso(3), role: "demand", scenario: "A" },   // above the last close
    { kind: "demand", proximal: 1030, distal: 1020, from_time: iso(3), role: "demand", scenario: "B" },
    { kind: "supply", proximal: 1100, distal: 1110, from_time: iso(3), role: "supply", scenario: "C" }];
  const draw: VisionDraw = { ...DRAW, labels: [], lines: [], zones, levels: [{ kind: "sl", price: 1105 }, { kind: "t1", price: 1150 }, { kind: "decides", price: 1080 }] };
  const reply = (active: string | null, broken: string[]): VisionPlanReply => ({ ...PLAN, areas: [], draw, active, broken,
    live: active === "B" ? { id: "B", side: "buyer", low: 1020, high: 1030, sl: 1015, t1: 1060, t2: 1070 } : null });
  const tags = (p: ReturnType<typeof visionPlan>) => p!.labels.filter((l) => l.kind === "edge").map((l) => l.text);

  it("a broken scenario's area is muted with 'broken', never a live area; the active scenario's SL / T1 / T2 are live", () => {
    const plan = visionPlan(draw, CANDLES, VP, undefined, scenarioView(reply("B", ["A"])))!;
    expect(plan.rects.map((r) => [r.low, r.high, r.color, r.alpha])).toEqual([
      [1020, 1030, VP.zone_demand, 0.14], [1100, 1110, VP.key, 0.07], [1110, 1120, VP.key, 0.07]]);
    expect(tags(plan)).toEqual(["D 1,020-1,030", "S 1,100-1,110", "D 1,110-1,120 broken", "Decides 1,080", "SL 1,015", "T1 1,060", "T2 1,070"]);
  });

  it("no active scenario: no live area and no SL / T1 / T2", () => {
    const plan = visionPlan(draw, CANDLES, VP, undefined, scenarioView(reply(null, ["A", "B"])))!;
    expect(plan.rects.every((r) => r.color === VP.key)).toBe(true);
    expect(tags(plan)).toEqual(["D 1,020-1,030 broken", "S 1,100-1,110", "D 1,110-1,120 broken", "Decides 1,080"]);
  });

  it("a plan without a scenario set draws as before", () => {
    expect(scenarioView({ ...PLAN })).toBeNull();
    const plain = visionPlan(draw, CANDLES, VP)!;
    expect(tags(plain)).toEqual(["D 1,020-1,030", "S 1,100-1,110", "SL 1,105", "T1 1,150", "Decides 1,080"]);
  });

  it("the plan-level bands (no drawing): a broken scenario area is muted", () => {
    const d = visionDrawing({ ...PLAN, areas: [{ plan: 0, side: "buyer", low: 1000, high: 1010, scenario: "A" },
      { plan: 1, side: "buyer", low: 980, high: 990, scenario: "B" }], active: "B", broken: ["A"] }, PALETTE)!;
    expect(d.bands.map((b) => [b.color, b.muted ?? null])).toEqual([[PALETTE.key, "broken"], [PALETTE.zone_demand, null]]);
  });
});
