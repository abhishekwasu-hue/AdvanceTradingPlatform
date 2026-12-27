import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { overlaps, type Converters, type Rect, type Shape } from "../charting/geometry";
import { AmwBar, DEFAULT_AMW_SHOW, amwLayerData, amwReadingLayer, amwStatus, amwStrip, readAmwPalette, snapper, type AmwDrawable,
         type AmwReply, type AmwState } from "./amwLayer";
import { AMW_POLICY, GRADE_SOLID, gradeOf, type AmwGrade, AMW_READING_TOGGLES, reviewWords, DEFAULT_AMW_LAYERS, DROP_ORDER, PHONE_DROP_ORDER, TIER, clampRect, cleanAmwLayers, defaultZoom, labelBudget,
         besideJoined, levelText, onOwnSide, PLAN_WORD, pickZones, placeLabels, readingPlan, readingZones, readingShapes, stripOf, waveText, checkOf, planBText, withinBudget, type AmwReading,
         type PlanLabel } from "./amwReading";

/** AMW P13 (TD1-TD3): the AMW A1 reading drawn as the approved layout. Made-up bars and a hand-made reading only. */
const STEP = 300;                                                                     // 5m
const START = Date.UTC(2030, 0, 7, 3, 45) / 1000;
const N = 120;
const T = (i: number) => new Date((START + i * STEP) * 1000).toISOString();          // a bar's START (the chart's stamp)
const E = (i: number) => T(i + 1);                                                    // its CLOSE (the server's time)
const S = (i: number) => START + i * STEP;
const px = (i: number) => 1000 + 40 * Math.sin(i / 9) - i * 0.5;                    // a made-up wave around 1,000
const CANDLES = Array.from({ length: N }, (_, i) => ({ timestamp: T(i), open: px(i), high: px(i) + 3, low: px(i) - 3, close: px(i), volume: 0, forming: false }));
const LAST = CANDLES[N - 1].close;
const PALETTE = readAmwPalette(null);
const D = (d: Partial<AmwDrawable> & Pick<AmwDrawable, "concept" | "kind" | "points">): AmwDrawable =>
  ({ timeframe: "5m", style: "solid", light_from: null, label: null, ...d });
const box = (concept: "zone_demand" | "zone_supply", from: number, low: number, high: number, extra: Partial<AmwDrawable> = {}) =>
  D({ concept, kind: "box", points: [{ at: E(from), price: low }, { at: E(N - 1), price: high }], ...extra });

const DRAWABLES: AmwDrawable[] = [
  box("zone_supply", 10, LAST + 30, LAST + 36, { label: "Supply tested" }),
  box("zone_supply", 12, LAST + 8, LAST + 12, { label: "Supply fresh" }),                   // the nearest live one above
  box("zone_supply", 14, LAST + 4, LAST + 6, { label: "Supply broken, awaiting return" }),  // ended: never live
  box("zone_demand", 20, LAST - 15, LAST - 10, { label: "Demand fresh" }),                  // the nearest live one below
  box("zone_demand", 22, LAST - 40, LAST - 35, { label: "Demand tested" }),
  box("zone_demand", 24, LAST - 5, LAST - 2, { style: "light", label: "Demand dead" }),     // faded: never live
  box("zone_demand", 26, LAST - 8, LAST - 7, { label: "Swap level (was Supply)" }),
  ...["HH", "HL", "LH", "LL", "EQH"].map((l, k) => D({ concept: "structure", kind: "label", label: l, points: [{ at: E(30 + k * 5), price: px(30 + k * 5) }] })),
  D({ concept: "structure", kind: "label", label: "sweep", points: [{ at: E(60), price: px(60) }] }),
  D({ concept: "structure", kind: "label", label: "BOS", points: [{ at: E(70), price: px(70) }] }),
  D({ concept: "structure", kind: "label", label: "CHoCH", points: [{ at: E(90), price: px(90) }] }),
  D({ concept: "wave_alt", kind: "polyline", label: "alt C?", points: [{ at: E(40), price: px(40) }, { at: E(100), price: px(100) }] }),
  D({ concept: "divergence", kind: "line", points: [{ at: E(80), price: px(80) }, { at: E(95), price: px(95) }] }),
];

const READING: AmwReading = {
  status: "PRIMARY", trend: "down", larger: { pattern: "zigzag", direction: "down", timeframe: "1h" },
  wave: { label: "C", state: "forming", pattern: "zigzag", b_pct: 84.4 },
  labels: [
    { at: E(20), price: px(20), label: "(0)", degree: 0 }, { at: E(50), price: px(50), label: "A", degree: 0 },
    { at: E(75), price: px(75), label: "B", degree: 0 }, { at: E(100), price: px(100), label: "C", degree: 0 },
    { at: E(80), price: px(80), label: "i", degree: 1 }, { at: E(85), price: px(85), label: "ii", degree: 1 },
    { at: E(90), price: px(90), label: "iii", degree: 1 }, { at: E(95), price: px(95), label: "iv", degree: 1 },
  ],
  invalidation: 1023.4, next: [941.2, 938.7], deciding_level: null, alternate: null, reasons: ["margin"],
  key_highs: [{ at: E(20), price: px(20) }, { at: E(75), price: px(75) }], key_lows: [{ at: E(50), price: px(50) }, { at: E(100), price: px(100) }],
  context: { timeframe: "1d", pattern: "zigzag", leg: "B" }, pending: "close beyond the deciding level",
  area: { side: "supply", low: LAST + 8, high: LAST + 12 },
};
const AMBIGUOUS: AmwReading = { ...READING, status: "AMBIGUOUS", deciding_level: 1004.6, alternate: { pattern: "flat", b_pct: 96 } };
const REPLY: AmwReply = { on: true, reason: null, timeframe: "5m", as_of: E(N - 1), rsi_period: null, timeframes: ["1h", "15m", "5m"],
                          drawables: DRAWABLES, reading: READING };
const price = (p: number) => levelText(p, true);
const at = snapper(CANDLES, "5m");

/** Converters of a pane `width` x `height` showing bars [from, to] and the prices [lo, hi] (no canvas: estimated widths). */
function pane(width: number, height = 420, from = 0, to = N - 1, lo = 900, hi = 1060): Converters {
  const per = width / (to - from + 1);
  return {
    width, height,
    x: (t) => ((t - S(from)) / STEP) * per + per / 2,
    y: (p) => ((hi - p) / (hi - lo)) * height,
  };
}
const plan = (r: AmwReading = READING, show = DEFAULT_AMW_LAYERS) =>
  readingPlan({ reading: r, drawables: DRAWABLES, candles: CANDLES, at, palette: PALETTE, show, price });
const texts = (shapes: Shape[]) => shapes.flatMap((s) => (s.type === "text" ? [s.text] : []));
const textRects = (shapes: Shape[]) => shapes.flatMap((s) => (s.type === "text" ? [s] : []));

describe("AMW P13: zones, strip and words", () => {
  it("owner G0 round 3: a daily bar's close time lands on that bar - Mondays too (no stray mark at the left edge)", () => {
    const days = ["2026-07-30", "2026-07-31", "2026-08-03", "2026-08-04"].map((d) => ({ timestamp: `${d}T03:45:00Z` }));
    const snap = snapper(days, "1d");
    expect(snap("2026-08-03T10:00:00Z")).toBe(Date.parse("2026-08-03T03:45:00Z") / 1000);    // Monday
    expect(snap("2026-07-31T10:00:00Z")).toBe(Date.parse("2026-07-31T03:45:00Z") / 1000);
    expect(at(E(10))).toBe(S(10));                                                             // 5 min: its own bar
  });

  it("keeps only the nearest live zone above and below the last price (fresh / tested, never broken / dead / swap)", () => {
    const { above, below } = pickZones(DRAWABLES, LAST);
    expect(above?.drawable!.label).toBe("Supply fresh");
    expect(below?.drawable!.label).toBe("Demand fresh");
    expect(pickZones(DRAWABLES, null)).toEqual({ above: null, below: null });
    expect(pickZones(DRAWABLES.filter((d) => !/fresh|tested/i.test(d.label ?? "")), LAST)).toEqual({ above: null, below: null });
  });

  it("ZONE-LTP (owner 16 Dec): a demand zone above the last price or a supply zone below it is never offered", () => {
    const wrong = [box("zone_demand", 12, LAST + 3, LAST + 5, { label: "Demand fresh" }),        // demand above the price
                   box("zone_supply", 12, LAST - 5, LAST - 3, { label: "Supply fresh" })];       // supply below the price
    expect(pickZones(wrong, LAST)).toEqual({ above: null, below: null });
    const holding = box("zone_demand", 12, LAST - 2, LAST + 6, { label: "Demand tested" });      // holds the price: stays
    expect(pickZones([...wrong, holding], LAST).above?.drawable).toBe(holding);
    expect(readingZones({ ...READING, trend: "up", area: { side: "demand", low: LAST + 3, high: LAST + 5 } }, LAST, E(100)))
      .toEqual({ above: null, below: null });
    expect([onOwnSide("D", 10, 12, 11), onOwnSide("D", 10, 12, 9), onOwnSide("S", 10, 12, 13), onOwnSide("S", 10, 12, 11), onOwnSide("D", 10, 12, null)])
      .toEqual([true, false, false, true, true]);
  });

  it("owner G0 round 2: a zone beyond the invalidation is not offered (the count would be void there)", () => {
    const below = pickZones(DRAWABLES, LAST, LAST - 12);           // invalidation under the price, above "Demand fresh"'s middle
    expect(below.below).toBeNull();                                 // both live demand zones lie beyond it
    expect(below.above?.drawable!.label).toBe("Supply fresh");
    const above = pickZones(DRAWABLES, LAST, LAST + 9);            // invalidation over the price: no supply beyond it
    expect(above.above).toBeNull();
    expect(above.below?.drawable!.label).toBe("Demand fresh");
  });

  it("owner G0 round 4 fix 3: a degree-1 pattern with a leg before the first loaded bar is not drawn at all", () => {
    const labels = READING.labels.map((l) => (l.label === "i" ? { ...l, at: T(-40) } : l));
    const shown = plan({ ...READING, labels }).labels.map((l) => l.text);
    expect(shown).not.toEqual(expect.arrayContaining(["ii"]));
    expect(shown.filter((t) => ["i", "ii", "iii", "iv"].includes(t))).toEqual([]);
    expect(shown).toEqual(expect.arrayContaining(["A", "B", "C"]));
    expect(plan().labels.map((l) => l.text)).toEqual(expect.arrayContaining(["i", "ii", "iii", "iv"]));
  });

  it("owner G0 round 2b: a key point older than the first loaded bar is not drawn at the left edge", () => {
    const old = { ...READING, key_highs: [{ at: T(-40), price: 1234 }, ...READING.key_highs.slice(1)] };
    const p = plan(old);
    expect(p.dots).toHaveLength(3);
    expect(p.labels.map((l) => l.text)).not.toContain(price(1234));
  });

  it("prices in Indian grouping, an index without decimals", () => {
    expect(levelText(23593.4, true)).toBe("23,593");
    expect(levelText(123456.75, true)).toBe("1,23,457");
    expect(levelText(512.3, false)).toBe("512.3");
  });

  it("one strip line: trend, wave (B %), the action area, WAIT, invalid, next", () => {
    const s = stripOf(READING, readingZones(READING, LAST, E(100)), price);
    expect(s.text).toBe(`Trend down · Wave C forming (B 84%) · Area S ${price(LAST + 8)}-${price(LAST + 12)}`
      + " · WAIT: close beyond the deciding level · Invalid 1,023 · Next 941-939");
    expect(s.chip).toBeNull();
    expect(s.details).toEqual(["Larger: down zigzag (1 hour)", "Context: leg B of 1 day zigzag"]);
    expect(s.text).not.toMatch(/\b(buy|sell|target|stop[\s-]?loss|SL)\b/i);
  });

  it("wave words and an unclear trend", () => {
    expect(waveText({ label: "C", state: "complete", pattern: null, b_pct: null })).toBe("Wave after C");
    expect(waveText({ label: "C", state: "complete_or_extending", pattern: null, b_pct: null })).toBe("Wave C complete or extending");
    expect(waveText(null)).toBeNull();
    const none = stripOf({ ...READING, status: "NONE", trend: null, wave: null, invalidation: null, next: [], pending: null }, { above: null, below: null }, price);
    expect(none.text).toBe("Trend unclear");
    expect(stripOf({ ...READING, trend: null }, { above: null, below: null }, price).text.startsWith("Trend unclear")).toBe(true);
  });

  it("AMW-PARITY: a pending text with its own READY / WAIT / NO TRADE word is shown once, never 'WAIT: WAIT'", () => {
    const plan = "Trend: EW up, price structure range, decides 26142.05; WAIT: no area; correction pattern not near completion; "
      + "no commitment candle closing up out of the area yet";                       // the engine's 161-character text
    const s = stripOf({ ...READING, pending: plan }, { above: null, below: null }, price).text;
    expect(s).toContain(` · ${plan} · `);
    expect(s).not.toContain("WAIT: Trend");
    expect(s.match(/WAIT/g)).toHaveLength(1);
    for (const p of ["READY: commitment candle closed up out of the area", "WAIT: no area", "NO TRADE: a close beyond the rule level",
      "NO_TRADE: a close beyond the rule level"]) {
      const t = stripOf({ ...READING, pending: p }, { above: null, below: null }, price).text;
      expect(t).toContain(` · ${p} · `);
      expect(t).not.toContain(`WAIT: ${p}`);
    }
    expect(PLAN_WORD.test("close beyond the deciding level")).toBe(false);
    expect(stripOf(READING, { above: null, below: null }, price).text).toContain("WAIT: close beyond the deciding level");
  });

  it("AMW-SELFREVIEW: the engine's own review line ends the strip in user words (no item ids); none without it", () => {
    const fix = "Review: FIX - R9 trend note 1D; R9 trend note 1H";
    const s = stripOf({ ...READING, review_note: fix }, { above: null, below: null }, price).text;
    expect(s.endsWith(" · Review: FIX (2 fixed)")).toBe(true);
    expect(s).not.toContain("R9");
    expect(stripOf({ ...READING, review_note: "Review: PASS" }, { above: null, below: null }, price).text).toContain(" · Review: PASS");
    expect(stripOf(READING, { above: null, below: null }, price).text).not.toContain("Review:");
  });
  it("ENG-COUNT: the engine's count line goes in the details (never the strip); none without it", () => {
    const note = "Count: double three · removed: impulse (R-I3 broken)";
    const got = stripOf({ ...READING, count_note: note }, { above: null, below: null }, price);
    expect(got.details).toContain(note);
    expect(got.text).not.toContain("Count:");
    expect(stripOf(READING, { above: null, below: null }, price).details.some((d) => d.startsWith("Count:"))).toBe(false);
  });
  it("owner G0 round 2b: 'WAIT: zone visit' only with a zone shown; no next level says why", () => {
    const visit = { ...READING, pending: "zone visit" };
    expect(stripOf(visit, { above: null, below: null }, price).text).not.toContain("WAIT");
    expect(stripOf(visit, readingZones(visit, LAST, E(100)), price).text).toContain("WAIT: zone visit");
    expect(stripOf({ ...READING, next: [], next_note: "passed" }, { above: null, below: null }, price).text)
      .toContain("Next: every projection passed");
    expect(stripOf({ ...READING, next: [] }, { above: null, below: null }, price).text).toContain("Next: none from this count");
  });

  it("owner G0 round 3 fix 4: the area is the reading's own (trend side only), above or below by its middle; none without one", () => {
    expect(readingZones(READING, LAST, E(100))).toEqual({ above: { side: "S", low: LAST + 8, high: LAST + 12, start: E(100), end: E(100) }, below: null });
    const up = readingZones({ ...READING, trend: "up", area: { side: "demand", low: LAST - 15, high: LAST - 10 } }, LAST, E(100));
    expect(up.above).toBeNull();
    expect(up.below?.side).toBe("D");
    expect(readingZones({ ...READING, area: null }, LAST, E(100))).toEqual({ above: null, below: null });
    expect(readingZones({ ...READING, area: undefined }, LAST, E(100))).toEqual({ above: null, below: null });
    expect(stripOf({ ...READING, area: null }, readingZones({ ...READING, area: null }, LAST, E(100)), price).text).not.toContain("Area");
  });

  it("owner G0 round 3 fixes 2-3: UNVERIFIED says why", () => {
    const u = (reasons: string[]) => stripOf({ ...READING, status: "UNVERIFIED", reasons }, { above: null, below: null }, price).text;
    expect(u(["origin_not_visible"]).startsWith("UNVERIFIED (origin not visible) · Trend down")).toBe(true);
    expect(u(["origin_not_visible", "leg_unchecked"])).toContain("UNVERIFIED (origin not visible, a leg not checked)");
    expect(u([]).startsWith("UNVERIFIED · Trend down")).toBe(true);
  });

  it("owner G0 round 4 fixes 1-2: 'Range' as the trend word; the unresolved largest structure named in Details", () => {
    const s = stripOf({ ...READING, trend: "range", unresolved: { pattern: "flat", direction: "up",
      legs: ["Leg B: 5 waves, needs 3", "Leg C: inner waves not readable as 3 or 5"] } }, { above: null, below: null }, price);
    expect(s.text.startsWith("Range ·")).toBe(true);
    expect(s.details).toContain("Largest not resolved (up flat): Leg B: 5 waves, needs 3; Leg C: inner waves not readable as 3 or 5");
  });

  it("owner G0 round 5 fixes 1-2: the plan's invalidation on the strip, the count's own and the new move in Details", () => {
    const r: AmwReading = { ...READING, trend: "up", invalidation: 900, count_invalidation: 1023.4,
      wave: { label: "Y", state: "complete_or_extending", pattern: "double_three", b_pct: null },
      move: { direction: "up", wave: "4", pattern: "impulse", timeframe: "1h",
              legs: ["1 at 950.50", "2 at 920.00 (PR 0.60 of 1, TR 0.50)"] } };
    const s = stripOf(r, { above: null, below: null }, price);
    expect(s.text).toContain("Wave Y complete or extending · New up move: wave 4");
    expect(s.text).toContain(`Invalid ${price(900)}`);
    expect(s.text).not.toContain(price(1023.4));
    expect(s.details).toContain(`Invalid of the count (double_three, wave Y): ${price(1023.4)}`);
    expect(s.details.find((d) => d.startsWith("New up move"))).toBe(
      `New up move (impulse, 1 hour): 1 at ${price(950.5)}; 2 at ${price(920)} (PR 0.60 of 1, TR 0.50)`);
  });

  it("owner G0 round 6 fixes 3-4: a corrective new move keeps both directions; one Invalid / Decides; a short move unreadable", () => {
    const base: AmwReading = { ...READING, status: "AMBIGUOUS", trend: "up", invalidation: 900, deciding_level: 900,
      wave: { label: "Y", state: "complete_or_extending", pattern: "double_three", b_pct: null },
      move: { direction: "up", wave: "Y", pattern: "double_three", timeframe: "1h", legs: ["W at 950.00"] } };
    const s = stripOf({ ...base, reasons: ["new_move_corrective"] }, { above: null, below: null }, price);
    expect(s.text).toContain("Trend up or down (new move corrective)");
    expect(s.text).toContain(`Invalid / Decides ${price(900)}`);
    expect(s.text).not.toContain("· Decides");
    const levels = plan({ ...base, reasons: ["new_move_corrective"] }).levels.map((l) => l.text);
    expect(levels.filter((t) => t.includes(price(900)))).toEqual([`Invalid / Decides ${price(900)}`]);
    // apart: two lines, as before
    expect(plan({ ...base, deciding_level: 950 }).levels.map((l) => l.text)).toEqual(
      expect.arrayContaining([`Invalid ${price(900)}`, `Decides ${price(950)}`]));
    const short = stripOf({ ...base, status: "PRIMARY", reasons: ["new_move_unreadable"],
      move: { direction: "up", wave: "2 (or B)", pattern: null, timeframe: "1h", legs: ["1 at 950.00"] } }, { above: null, below: null }, price);
    expect(short.text).toContain("Trend up · Wave Y complete or extending · New up move not yet readable");
  });

  it("owner G0 round 6 fix 2: the new move's pivots are drawn (current degree), the whole pattern or none", () => {
    const mv = [{ at: E(104), price: px(104) + 20, label: "1" }, { at: E(108), price: px(108) + 5, label: "2" },
                { at: E(114), price: px(114) + 30, label: "3" }];
    const r: AmwReading = { ...READING, move: { direction: "up", wave: "4", pattern: "impulse", timeframe: "1h", legs: [] }, move_points: mv };
    const got = plan(r).labels.filter((l) => ["1", "2", "3"].includes(l.text));
    expect(got.map((l) => [l.text, l.position, l.tier])).toEqual([["1", "above", TIER.degree1], ["2", "below", TIER.degree1],
                                                                ["3", "above", TIER.degree1]]);
    // a pivot before the chart's first bar: none of the pattern
    const cut = plan({ ...r, move_points: [{ at: new Date((START - 3600) * 1000).toISOString(), price: 990, label: "1" }, ...mv.slice(1)] });
    expect(cut.labels.some((l) => ["1", "2", "3"].includes(l.text))).toBe(false);
  });

  it("owner G0 round 6 fix 5: a right-edge level text never sits over a candle (wicks included)", () => {
    const c = pane(300);
    const y = c.y(941.2)!;
    // a candle range across the right part of the pane at the Next line and its near neighbourhood
    const wall = { x: c.width - 140, y: y - 30, w: 140, h: 60 };
    const level: PlanLabel = { text: "Next 941", tier: TIER.core, kind: "edge", time: 0, price: 941.2, position: "above",
      color: "#000", scale: 1, bold: false };
    const placed = placeLabels([level], { ...c, ranges: () => [wall] });
    expect(placed).toHaveLength(1);
    expect(overlaps(placed[0].rect, wall)).toBe(false);
    // no clear spot near its line: the text is left out rather than drawn over the candles
    expect(placeLabels([level], { ...c, ranges: () => [{ x: 0, y: 0, w: c.width, h: c.height }] })).toEqual([]);
  });

  it("two Next levels closer than one label height share one label; apart, each has its own", () => {
    const close = texts(readingShapes(plan({ ...READING, next: [941.2, 941.0] }), pane(1300)));
    expect(close).toContain(`Next ${price(941.2)}-${price(941.0)}`);
    expect(close.filter((t) => t.startsWith("Next"))).toHaveLength(1);
    const apart = texts(readingShapes(plan({ ...READING, next: [941.2, 920.0] }), pane(1300)));
    expect(apart.filter((t) => t.startsWith("Next"))).toEqual([`Next ${price(941.2)}`, `Next ${price(920)}`]);
  });

  it("owner G0 round 5 fix 4: a phone keeps the degree-1 tier; key high / low tags go first", () => {
    const items = [TIER.history, TIER.sweep, TIER.structure, TIER.key, TIER.degree1, TIER.degree1, TIER.core, TIER.degree0]
      .map((tier) => ({ tier }));
    expect(PHONE_DROP_ORDER).toEqual([TIER.history, TIER.sweep, TIER.structure, TIER.key, TIER.lines, TIER.provisional, TIER.inner]);
    expect(withinBudget(items, 2, PHONE_DROP_ORDER).map((i) => i.tier)).toEqual([TIER.degree1, TIER.degree1, TIER.core, TIER.degree0]);
    // desktop (round 6 fix 2): the key tags go before degree 1 too; over budget degree 1 follows
    expect(withinBudget(items, 4).map((i) => i.tier)).toEqual([TIER.degree1, TIER.degree1, TIER.core, TIER.degree0]);
    expect(withinBudget(items, 2).map((i) => i.tier)).toEqual([TIER.core, TIER.degree0]);
    const phone = placeLabels(plan().labels, pane(300));
    expect(phone.map((p) => p.label.text)).toEqual(expect.arrayContaining(["i", "ii", "iii", "iv"]));
    expect(phone.some((p) => p.label.tier === TIER.key)).toBe(false);
  });

  it("owner G0 round 4 fixes 3-4: a wave label is never dropped and never placed under a chart control", () => {
    const c = pane(400, 200);
    const x = c.x(S(60))!, y = c.y(1000)!;
    // the control covers the label's whole near neighbourhood; three other labels crowd the same pivot
    const control = { x: x - 60, y: y - 40, w: 120, h: 80 };
    const wave = (text: string, tier: number): PlanLabel => ({ text, tier, kind: "point", time: S(60), price: 1000, position: "below",
      color: "#000", scale: 1, bold: true });
    const placed = placeLabels([wave("Y?", TIER.degree0), wave("(c)", TIER.degree1), wave("(b)", TIER.degree1)], { ...c, avoid: [control] });
    expect(placed.map((p) => p.label.text).sort()).toEqual(["(b)", "(c)", "Y?"]);
    for (const p of placed) {
      const r = p.rect;
      expect(r.x + r.w <= control.x || r.x >= control.x + control.w || r.y + r.h <= control.y || r.y >= control.y + control.h).toBe(true);
    }
  });

  it("AMBIGUOUS: the prefix, the chip with both counts' names and the deciding level", () => {
    const s = stripOf(AMBIGUOUS, { above: null, below: null }, price);
    expect(s.text.startsWith("AMBIGUOUS · Trend down")).toBe(true);
    expect(s.text).toContain("Decides 1,005");
    expect(s.chip).toBe("zigzag or flat");
  });
});

describe("AMW P13: what is drawn by default (TD1 / TD2)", () => {
  it("the count, the invalidation, two Next lines, key prices, the trend-side area - no HH / HL / LH / LL / BOS / CHoCH / MSS text", () => {
    const p = plan();
    const words = p.labels.map((l) => l.text);
    expect(words).toEqual(expect.arrayContaining(["(0)", "A", "B", "C", "i", "ii", "iii", "iv"]));
    expect(words).not.toEqual(expect.arrayContaining(["HH"]));
    for (const w of ["HH", "HL", "LH", "LL", "EQH", "sweep", "BOS", "CHoCH", "MSS", "alt C?"]) expect(words).not.toContain(w);   // owner G0 round 2
    expect(p.levels.map((l) => l.text)).toEqual(["Invalid 1,023", "Next 941", "Next 939"]);
    expect(p.levels[0].color).toBe(PALETTE.invalid);
    expect(p.levels[1].color).toBe(PALETTE.next);
    expect(p.dots).toHaveLength(4);
    expect(p.rects).toHaveLength(1);                                         // owner G0 round 3 fix 4: the trend-side area only
    const edge = p.labels.filter((l) => l.kind === "edge").map((l) => l.text);
    expect(edge).toHaveLength(1);
    expect(edge[0]).toMatch(/^S \d/);
    expect(p.labels.every((l) => l.text.length <= AMW_POLICY.maxLabelChars)).toBe(true);
    // degree 0 bold and larger; degree 1 smaller and lighter
    const big = p.labels.find((l) => l.text === "A")!, small = p.labels.find((l) => l.text === "ii")!;
    expect(big).toMatchObject({ bold: true, tier: TIER.degree0, color: PALETTE.wave });
    expect(small.scale).toBeLessThan(big.scale);
    expect(small.color).not.toBe(PALETTE.wave);
    // a thin line through the degree-0 labels in time order
    expect(p.lines.filter((l) => l.color === PALETTE.wave).map((l) => [l.t1, l.t2])).toEqual([[S(20), S(50)], [S(50), S(75)], [S(75), S(100)]]);
  });

  it("AMBIGUOUS: one label set and the deciding level as one grey line", () => {
    const p = plan(AMBIGUOUS);
    expect(p.labels.filter((l) => l.text === "A")).toHaveLength(1);
    expect(p.labels.filter((l) => l.tier === TIER.degree0)).toHaveLength(4);
    expect(p.levels.find((l) => l.text === "Decides 1,005")).toMatchObject({ color: PALETTE.key });
    expect(plan().levels.some((l) => l.text.startsWith("Decides"))).toBe(false);
  });

  it("each toggle adds only its own parts; history is faded", () => {
    const on = (k: keyof typeof DEFAULT_AMW_LAYERS) => plan(READING, { ...DEFAULT_AMW_LAYERS, [k]: true });
    expect(on("structure").labels.map((l) => l.text)).toEqual(expect.arrayContaining(["HH", "HL", "LH", "LL", "EQH", "BOS"]));
    expect(on("structure").labels.map((l) => l.text)).not.toContain("sweep");
    expect(on("sweeps").labels.filter((l) => l.text === "sweep")).toHaveLength(1);
    const hist = on("history");
    expect(hist.rects.length).toBe(1 + 7);                                                   // the area + every zone, faded
    expect(hist.labels.filter((l) => l.tier === TIER.history).every((l) => l.color.includes(`${AMW_POLICY.historyAlpha})`))).toBe(true);
    // Owner 16 Dec (crowding): ended zones (broken / dead / swap) keep a faded box but carry no price tag - only the two
    // 4 live zones are tagged; the 3 ended ones (broken, dead, swap) are boxes only.
    expect(hist.labels.filter((l) => l.tier === TIER.history)).toHaveLength(4);
    expect(on("alt").labels.map((l) => l.text)).toContain("alt C?");
    const off = plan(READING, { ...DEFAULT_AMW_LAYERS, waves: false, next: false, keys: false, live: false });
    expect(off.labels).toEqual([]);
    expect(off.levels).toEqual([]);
    expect(cleanAmwLayers({ waves: false, bogus: true, fib: "yes" })).toEqual({ ...DEFAULT_AMW_LAYERS, waves: false });
    expect(AMW_READING_TOGGLES.map((t) => t.label).slice(0, 10)).toEqual(["Waves", "Inner waves", "Key highs / lows", "Live zones",
      "Next levels", "Support / resistance", "Trend lines", "Structure labels", "Zone history", "Sweeps"]);
  });

  it("an old answer (no reading) keeps today's drawing; a reading replaces it", () => {
    const old = { ...REPLY, reading: null };
    expect(amwReadingLayer(old, CANDLES, PALETTE)).toBeNull();
    expect(amwLayerData(old, CANDLES, PALETTE, DEFAULT_AMW_SHOW)?.labels?.map((l) => l.text)).toContain("HH");
    const layer = amwReadingLayer(REPLY, CANDLES, PALETTE)!;
    expect(Object.keys(layer)).toEqual(["paint"]);
    const shapes = layer.paint!(pane(1100, 500));
    expect(texts(shapes)).not.toContain("HH");
    expect(texts(shapes)).toContain("C");
    expect(amwStrip(old, CANDLES)).toBeNull();
    expect(amwStrip(REPLY, CANDLES)?.text.startsWith("Trend down")).toBe(true);
  });
});

describe("AMW P13: the declutter (TD3)", () => {
  it("budget: 1.5 labels per 100 px, 1 on a phone", () => {
    expect(labelBudget(1100)).toBe(16);
    expect(labelBudget(479)).toBe(4);
    expect(labelBudget(350)).toBe(3);
  });

  it("drops whole tiers in order: zone history, sweeps, structure, key tags, degree-1; degree 0 and the core never", () => {
    const items = [TIER.history, TIER.sweep, TIER.structure, TIER.degree1, TIER.core, TIER.degree0].map((tier) => ({ tier }));
    expect(DROP_ORDER).toEqual([TIER.history, TIER.sweep, TIER.structure, TIER.key, TIER.lines, TIER.provisional, TIER.inner, TIER.degree1]);
    expect(withinBudget(items, 6).map((i) => i.tier)).toEqual(items.map((i) => i.tier));
    expect(withinBudget(items, 5).map((i) => i.tier)).toEqual([TIER.sweep, TIER.structure, TIER.degree1, TIER.core, TIER.degree0]);
    expect(withinBudget(items, 3).map((i) => i.tier)).toEqual([TIER.degree1, TIER.core, TIER.degree0]);
    expect(withinBudget(items, 0).map((i) => i.tier)).toEqual([TIER.core, TIER.degree0]);
  });

  it("a phone keeps both degrees and drops the secondary text (round 5 Q104); zoomed in, the sub-count too", () => {
    const all = { ...DEFAULT_AMW_LAYERS, structure: true, sweeps: true, history: true };
    const wide = texts(readingShapes(plan(READING, all), pane(380)));                       // a phone: the whole series
    expect(wide).toEqual(expect.arrayContaining(["(0)", "A", "B", "C", "i", "ii", "iii", "iv"]));
    for (const w of ["HH", "sweep"]) expect(wide).not.toContain(w);
    const zoomed = texts(readingShapes(plan(), pane(1300, 600, 70, 119)));                  // a desktop, the last 50 bars
    expect(zoomed).toEqual(expect.arrayContaining(["B", "C", "i", "ii", "iii", "iv"]));
  });

  it("no label overlaps another or a pivot candle; every label inside the plot at 412 px and at 1366 px", () => {
    const all = { ...DEFAULT_AMW_LAYERS, structure: true, sweeps: true, history: true, alt: true };
    for (const c of [pane(412 - 50, 600), pane(1366 - 70, 640), pane(412 - 50, 300, 60, 119), pane(1366 - 70, 640, 90, 119)]) {
      const p = plan(READING, all);
      const placed = placeLabels([...p.labels, ...p.levels.map((v): PlanLabel => ({ text: v.text, tier: v.tier, kind: "edge", time: 0,
        price: v.price, position: "above", color: v.color, scale: 1, bold: false }))], c);
      const rects = placed.map((q) => q.rect);
      rects.forEach((a, i) => rects.slice(i + 1).forEach((b) => expect(overlaps(a, b), `${placed[i].label.text}`).toBe(false)));
      for (const r of rects) {
        expect(r.x).toBeGreaterThanOrEqual(0);
        expect(r.y).toBeGreaterThanOrEqual(0);
        expect(r.x + r.w).toBeLessThanOrEqual(c.width);
        expect(r.y + r.h).toBeLessThanOrEqual(c.height);
      }
      const pivots: Rect[] = placed.flatMap((q) => {
        const v = q.label.pivot;
        if (!v) return [];
        const x = c.x(v.time)!, yh = c.y(v.high)!, yl = c.y(v.low)!;
        return [{ x: x - 3, y: yh, w: 6, h: yl - yh }];
      });
      for (const r of rects) for (const v of pivots) expect(overlaps(r, v)).toBe(false);
      expect(placed.length).toBeGreaterThan(0);
      expect(placed.filter((q) => q.label.tier === TIER.history || q.label.tier === TIER.sweep || q.label.tier === TIER.structure
        || q.label.tier === TIER.degree1).length + placed.length).toBeGreaterThan(0);
    }
  });

  it("a crowded label moves away from its pivot with a thin leader line; right-edge labels stack inside the pane", () => {
    const c = pane(360, 400);
    const mk = (text: string, tier: number, i: number, p = 1000): PlanLabel => ({ text, tier, kind: "point", time: S(i), price: p,
      position: "above", color: "rgb(1, 2, 3)", scale: 1, bold: true });
    const placed = placeLabels([mk("A", TIER.degree0, 60), mk("B", TIER.degree0, 60), mk("C", TIER.degree0, 60)], c);
    expect(placed).toHaveLength(3);
    expect(placed.filter((q) => q.leader).length).toBeGreaterThan(0);
    const edge = (text: string): PlanLabel => ({ text, tier: TIER.core, kind: "edge", time: 0, price: 1000, position: "above",
      color: "rgb(1, 2, 3)", scale: 1, bold: false });
    const stack = placeLabels([edge("Invalid 1,000"), edge("Next 1,000"), edge("S 999-1,001")], c);
    expect(stack).toHaveLength(3);
    stack.forEach((a, i) => stack.slice(i + 1).forEach((b) => expect(overlaps(a.rect, b.rect)).toBe(false)));
    for (const q of stack) expect(q.rect.x + q.rect.w).toBeLessThanOrEqual(c.width - AMW_POLICY.pad);
    // the view controls' corner is kept clear: a label on that line moves left along it
    const blocked = placeLabels([edge("Invalid 1,000")], { ...c, avoid: [{ x: c.width - 80, y: 0, w: 80, h: c.height }] });
    expect(blocked[0].rect.x + blocked[0].rect.w).toBeLessThanOrEqual(c.width - 80);
    expect(blocked[0].rect.y + blocked[0].rect.h / 2).toBeCloseTo(c.y(1000)!, 0);
  });

  it("clamps a box inside the plot", () => {
    expect(clampRect({ x: 400, y: -5, w: 60, h: 14 }, { width: 412, height: 300 }, 4)).toEqual({ x: 348, y: 4, w: 60, h: 14 });
    expect(clampRect({ x: -20, y: 295, w: 60, h: 14 }, { width: 412, height: 300 }, 4)).toEqual({ x: 4, y: 282, w: 60, h: 14 });
  });

  it("the labels are bold text without a box; levels are dashed lines", () => {
    const shapes = readingShapes(plan(), pane(1100, 500));
    expect(shapes.some((s) => s.type === "chip")).toBe(false);
    const c = textRects(shapes).find((s) => s.text === "C")!;
    expect(c).toMatchObject({ bold: true, top: true });
    expect(shapes.filter((s) => s.type === "segment" && s.dash === "dashed" && s.x1 === 0).length).toBe(3);
  });
});

describe("AMW P13: default zoom", () => {
  it("frames the counted structure: a few bars before the first degree-0 label to the last bar", () => {
    expect(defaultZoom(READING, CANDLES, at)).toEqual({ from: S(20 - AMW_POLICY.zoomPadBars), to: S(N - 1) });
    const early = { ...READING, labels: [{ at: E(1), price: 1, label: "A", degree: 0 }] };
    expect(defaultZoom(early, CANDLES, at)).toEqual({ from: S(0), to: S(N - 1) });
    expect(defaultZoom({ ...READING, labels: READING.labels.filter((l) => l.degree === 1) }, CANDLES, at)).toBeNull();
    expect(defaultZoom(null, CANDLES, at)).toBeNull();
    expect(defaultZoom(READING, [], at)).toBeNull();
  });
});

describe("AMW P13: the bar", () => {
  const st = (extra: Partial<AmwState> = {}): AmwState => ({ reply: REPLY, loading: false, failed: false, unsupported: false,
    strip: amwStrip(REPLY, CANDLES), ...extra });

  it("the strip first, details and data notes collapsed, the TD2 toggles", () => {
    const note = "Some bars are missing: 5 min: futures volume missing on 40 bars.";
    const html = renderToStaticMarkup(<AmwBar state={st({ reply: { ...REPLY, note } })} show={DEFAULT_AMW_SHOW} onShow={() => undefined}
      layers={DEFAULT_AMW_LAYERS} onLayers={() => undefined} />);
    expect(html).toContain('data-testid="amw-strip"');
    expect(html.indexOf("amw-strip")).toBeLessThan(html.indexOf("amw-note"));
    expect(html).toContain("Trend down · Wave C forming (B 84%)");
    expect(html).not.toMatch(/<details[^>]*open/);
    expect(html).toContain("Larger: down zigzag (1 hour)");
    for (const t of AMW_READING_TOGGLES) expect(html).toContain(`data-amw-layer="${t.key}"`);
    expect(html).toContain('data-amw-layer="structure"');
    expect(html).toMatch(/aria-pressed="false"[^>]*data-amw-layer="structure"/);
    expect(html).toMatch(/aria-pressed="true"[^>]*data-amw-layer="waves"/);
    expect(html).not.toContain("amw-chip");
    const words = html.replace(/<[^>]+>/g, " ");
    expect(words).not.toMatch(/\b(buy|sell|target|stop[\s-]?loss|SL|engine|flag|tenant)\b/i);
    const amb = { ...REPLY, reading: AMBIGUOUS };
    const ambHtml = renderToStaticMarkup(<AmwBar state={st({ reply: amb, strip: amwStrip(amb, CANDLES) })} show={DEFAULT_AMW_SHOW}
      onShow={() => undefined} />);
    expect(ambHtml).toContain("zigzag or flat");
    expect(ambHtml).toContain("AMBIGUOUS · ");
  });

  it("a reading with labels is not 'Nothing drawn yet' even without drawables", () => {
    expect(amwStatus(st({ reply: { ...REPLY, drawables: [] } }))).toBeNull();
    expect(amwStatus(st({ reply: { ...REPLY, drawables: [], reading: null } }))).toBe("Nothing drawn yet");
  });
});

describe("REV-DRAW: a label written beside another", () => {
  it("joins a degree-1 label into the degree-0 label it sits beside on the same bar; others stay their own", () => {
    const ls = [{ t: 1, label: "C?", degree: 0 }, { t: 1, label: "(v)", degree: 1, beside: "C?" },
                { t: 2, label: "iv", degree: 1, beside: "B" }, { t: 3, label: "B", degree: 0 }];
    expect(besideJoined(ls).map((l) => l.label)).toEqual(["C? (v)", "iv", "B"]);
    expect(besideJoined(ls.slice(0, 1))).toEqual(ls.slice(0, 1));
  });
  it("the chart shows the joined text once, not two labels on one bar", () => {
    const labels = [...READING.labels, { at: E(100), price: px(100), label: "v", degree: 1, beside: "C" }];
    const shown = plan({ ...READING, labels }).labels.map((l) => l.text);
    expect(shown.some((t) => t.startsWith("C") && t.endsWith(" v"))).toBe(true);
    expect(shown).not.toContain("v");
  });
});

describe("REV-Q2: the review line", () => {
  it("a review whose only fix reworded a note reads PASS with that word; a drawn fix still counts", () => {
    expect(reviewWords("Review: PASS (note reworded)")).toBe("Review: PASS (note reworded)");
    expect(reviewWords("Review: FIX - R2 label (v) 15m; R9 labels (v) / C? 5m")).toBe("Review: FIX (2 fixed)");
    expect(reviewWords("Review: not run")).toBeNull();
  });
});

describe("AMW-MAP: inner / provisional labels, support / resistance, trend lines, the trade map", () => {
  const MAP: AmwReading = {
    ...READING,
    labels: [...READING.labels,
      { at: E(30), price: px(30), label: "a", degree: 1, kind: "inner" }, { at: E(40), price: px(40), label: "b", degree: 1, kind: "inner" },
      { at: E(50), price: px(50), label: "c", degree: 1, kind: "inner", beside: "A" },
      { at: E(110), price: px(110), label: "1?", degree: 0, kind: "provisional" }],
    sr_levels: [{ kind: "support", price: 950, touches: 3 }, { kind: "resistance", price: 1040, touches: 2 }],
    trend_lines: [{ kind: "down", at1: E(20), price1: 1030, at2: E(75), price2: 1010, touches: 3, valid: true },
                  { kind: "channel_lower", at1: E(50), price1: 960, at2: E(100), price2: 945, touches: 1, valid: false }],
    trade_map: [{ step: "Trend", ok: true, text: "Trend down on 5 min" }, { step: "Area", ok: false, text: "No seller area yet" },
                { step: "Commitment", ok: null, text: "Waiting for a commitment candle" }, { step: "Decision", ok: null, text: null }],
  };

  it("draws S/R as solid lines across the pane with S / R tags, support green and resistance red", () => {
    const p = plan(MAP);
    const sr = p.levels.filter((l) => l.dash === "solid");
    expect(sr.map((l) => l.text)).toEqual(["S 950 (3x)", "R 1,040 (2x)"]);
    expect(sr.map((l) => l.color)).toEqual([PALETTE.support, PALETTE.resistance]);
    const shapes = readingShapes(p, pane(1100, 500));
    expect(shapes.some((s) => s.type === "segment" && s.x1 === 0 && s.x2 === 1100 && s.dash === "solid")).toBe(true);
    expect(plan(MAP, { ...DEFAULT_AMW_LAYERS, sr: false }).levels.some((l) => l.dash === "solid")).toBe(false);
  });

  it("draws trend lines through both points extended to the right edge; valid solid, tentative dashed; tags at the last bar", () => {
    const p = plan(MAP);
    const lines = p.lines.filter((l) => l.extend);
    expect(lines).toHaveLength(2);
    expect(lines.map((l) => [l.dash, l.color])).toEqual([["solid", PALETTE.resistance], ["dashed", PALETTE.support]]);
    const c = pane(1100, 500);
    const seg = readingShapes(p, c).find((s) => s.type === "segment" && s.color === PALETTE.resistance && s.width === AMW_POLICY.validLineWidth);
    expect(seg && seg.type === "segment" && seg.x2).toBe(1100);
    if (seg?.type === "segment") {                                      // the same slope as the two points, carried on
      const slope = (c.y(1010)! - c.y(1030)!) / (c.x(S(75))! - c.x(S(20))!);
      expect((seg.y2 - seg.y1) / (seg.x2 - seg.x1)).toBeCloseTo(slope, 6);
    }
    const tags = p.labels.filter((l) => l.tier === TIER.lines).map((l) => l.text);
    // down line: 1030 at bar 20, -20 per 55 bars -> bar 119: 1030 - 20 * 99 / 55 = 994; lower channel: 960 - 15 * 69 / 50 = 939.3
    expect(tags).toEqual(["TL 994 (3)", "Channel low 939"]);
    expect(plan(MAP, { ...DEFAULT_AMW_LAYERS, lines: false }).lines.some((l) => l.extend)).toBe(false);
  });

  it("inner labels are smaller and dimmer, go first under the budget, and the toggle off hides them", () => {
    const p = plan(MAP);
    const inner = p.labels.filter((l) => l.tier === TIER.inner);
    expect(inner.map((l) => l.text)).toEqual(["a", "b"]);
    expect(inner.every((l) => l.scale === AMW_POLICY.innerScale && !l.bold && l.color.includes(`${AMW_POLICY.innerAlpha})`))).toBe(true);
    expect(p.labels.map((l) => l.text)).toContain("A c");                        // the leg's end label written beside "A"
    const off = plan(MAP, { ...DEFAULT_AMW_LAYERS, inner: false }).labels.map((l) => l.text);
    expect(off).not.toEqual(expect.arrayContaining(["a"]));
    expect(off).not.toContain("b");
    expect(off).toContain("A");
    expect(off).toContain("i");                                                    // the forming leg's degree-1 stays
    const items = [TIER.inner, TIER.provisional, TIER.degree1, TIER.degree0].map((tier) => ({ tier }));
    expect(withinBudget(items, 3).map((i) => i.tier)).toEqual([TIER.inner, TIER.degree1, TIER.degree0]);
    expect(withinBudget(items, 2).map((i) => i.tier)).toEqual([TIER.degree1, TIER.degree0]);
    // the text tags (key high / low, S/R and trend-line tags) go before the inner waves on every screen
    const tags = [TIER.key, TIER.lines, TIER.inner, TIER.inner, TIER.degree0].map((tier) => ({ tier }));
    expect(withinBudget(tags, 3).map((i) => i.tier)).toEqual([TIER.inner, TIER.inner, TIER.degree0]);
    expect(withinBudget(tags, 3, PHONE_DROP_ORDER).map((i) => i.tier)).toEqual([TIER.inner, TIER.inner, TIER.degree0]);
  });

  it("a provisional label keeps its text, dimmer, with a dashed line into it", () => {
    const p = plan(MAP);
    const one = p.labels.find((l) => l.text === "1?")!;
    expect(one.tier).toBe(TIER.provisional);
    expect(one.color).toContain(`${AMW_POLICY.provisionalAlpha})`);
    expect(p.lines.some((l) => l.t2 === at(E(110)) && l.dash === "dashed" && l.color === PALETTE.wave)).toBe(true);
  });

  it("the trade map: one row of marks, the texts behind an expand", () => {
    const strip = stripOf(MAP, { above: null, below: null }, price);
    expect(strip.map).toBe("Trend ✅ · Area ❌ · Commitment • · Decision •");
    expect(strip.mapSteps).toEqual(["✅ Trend: Trend down on 5 min", "❌ Area: No seller area yet",
      "• Commitment: Waiting for a commitment candle"]);
    expect(stripOf(READING, { above: null, below: null }, price).map).toBeNull();
    const reply = { ...REPLY, reading: MAP };
    const html = renderToStaticMarkup(<AmwBar state={{ reply, loading: false, failed: false, unsupported: false, strip: amwStrip(reply, CANDLES) }}
      show={DEFAULT_AMW_SHOW} onShow={() => undefined} layers={DEFAULT_AMW_LAYERS} onLayers={() => undefined} />);
    expect(html).toContain('data-testid="amw-map-row"');
    expect(html).toMatch(/<details[^>]*data-testid="amw-map"/);
    expect(html).toContain("Waiting for a commitment candle");
    expect(html.replace(/<[^>]+>/g, " ")).not.toMatch(/\b(buy|sell|target|stop[\s-]?loss|SL)\b/i);
  });
});

describe("AMW-CHECK: the checklist and plan B", () => {
  const CHECKED: AmwReading = {
    ...READING,
    checklist: [{ id: "C1", state: "pass", text: "Last closed bar read first" }, { id: "C14", state: "fail", text: "No divergence yet" },
                { id: "C21", state: "na", text: "No horizon set" }, { id: "C15", state: "fail", text: "" }],
    plan_b: { setup: "S6", side: "up", state: "WAIT", trigger: 1001, invalidation: 940, projections: [1010, 1020, 1030],
              missing: ["weakening", "commitment candle"] },
  };

  it("summarises the items that apply and keeps every item; plan B is its own line without its trigger", () => {
    const strip = stripOf(CHECKED, { above: null, below: null }, price);
    expect(strip.check?.summary).toBe("Checklist: 1 of 3 pass");
    expect(strip.check?.items.map((x) => x.id)).toEqual(["C1", "C14", "C21", "C15"]);
    expect(strip.planB).toBe("Counter-trend (book setup S6): WAIT - weakening, commitment candle · Invalid 940 · Next 1,010-1,020");
    expect(strip.text).not.toContain("Counter-trend");                                 // never mixed with plan A
    expect(planBText({ ...CHECKED.plan_b!, state: "READY", invalidation: null, projections: [] }, price))
      .toBe("Counter-trend (book setup S6): READY");
    expect(checkOf([])).toBeNull();
    const old = stripOf(READING, { above: null, below: null }, price);
    expect([old.check, old.planB]).toEqual([null, null]);                            // an older engine: nothing shown
  });

  it("renders a collapsed Checklist with coloured states and the plan B line on the Terminal card", () => {
    const reply = { ...REPLY, reading: CHECKED };
    const html = renderToStaticMarkup(<AmwBar state={{ reply, loading: false, failed: false, unsupported: false, strip: amwStrip(reply, CANDLES) }}
      show={DEFAULT_AMW_SHOW} onShow={() => undefined} layers={DEFAULT_AMW_LAYERS} onLayers={() => undefined} />);
    expect(html).toMatch(/<details[^>]*data-testid="amw-checklist"(?![^>]*open)/);
    expect(html).toContain("Checklist: 1 of 3 pass");
    expect(html).toMatch(/data-check="C1" data-state="pass"[^]*?text-up[^>]*>pass</);
    expect(html).toMatch(/data-check="C14" data-state="fail"[^]*?text-down[^>]*>fail</);
    expect(html).toMatch(/data-check="C21" data-state="na"[^]*?text-fg-muted[^>]*>n\/a</);
    expect(html).toContain('data-testid="amw-plan-b"');
    expect(html.replace(/<[^>]+>/g, " ")).not.toMatch(/\b(buy|sell|target|stop[\s-]?loss|SL)\b/i);
  });
});

describe("TG-GRADE (order 14, section 8): the terminal draws the plan of record, the one count tree and the fresh zones", () => {
  const GRADE: AmwGrade = { side: "down", state: "WATCH", area: { low: LAST + 8, high: LAST + 12, line: null },
    trigger: { price: LAST + 2, rule: "close below the area", planned: true }, sl: { price: LAST + 14, points: 12 }, invalid: LAST + 20,
    targets: [{ name: "T1", price: LAST - 20, points: 22 }, { name: "T2", price: LAST - 30, points: 32 }], missing: ["price has not reached the area"] };
  const TREE = "D: C? of zigzag · 1h: (y)? of C · 15m: c? of (y)";
  const TG: AmwReading = { ...READING, tree_line: TREE, grade: GRADE,
    zones: [{ kind: "supply", low: LAST + 3, high: LAST + 5 }, { kind: "supply", low: LAST + 30, high: LAST + 32 }, { kind: "demand", low: LAST - 6, high: LAST - 4 }],
    labels: [...READING.labels.filter((l) => l.degree === 0), { at: E(102), price: px(102), label: "(w)", degree: 1, kind: "inner" },
             { at: E(104), price: px(104), label: "(x)", degree: 1, kind: "inner" }, { at: E(106), price: px(106), label: "a", degree: 2, kind: "inner" }] };
  const levels = (p: ReturnType<typeof plan>) => Object.fromEntries(p.levels.map((l) => [l.text.split(" ")[0], l]));

  it("draws Trigger / Risk / T1 / T2 / Invalid - dashed while planned, solid once READY - and the area of record band", () => {
    const watch = levels(plan(TG));
    expect(watch.Trigger.text).toBe(`Trigger <${price(LAST + 2)}`);
    expect([watch.Trigger.dash, watch.Risk.dash, watch.T1.dash, watch.T2.dash]).toEqual(["dashed", "dashed", "dashed", "dashed"]);
    expect(watch.T1.color).toBe(PALETTE.resistance);                                     // a down plan's projections in red
    const ready = levels(plan({ ...TG, grade: { ...GRADE, state: "READY", trigger: { ...GRADE.trigger!, planned: false } } }));
    expect([ready.Trigger.dash, ready.Risk.dash, ready.T1.dash]).toEqual(["solid", "solid", "solid"]);
    expect(GRADE_SOLID.has("READY") && !GRADE_SOLID.has("WATCH")).toBe(true);
    const p = plan(TG);
    expect(p.labels.some((l) => l.text === `Area ${price(LAST + 8)}-${price(LAST + 12)}`)).toBe(true);
    expect(p.rects.some((r) => r.low === LAST + 8 && r.high === LAST + 12 && r.alpha === AMW_POLICY.recordAlpha)).toBe(true);
    // T1 / T2 are the projections on the decision chart: the "Next" lines are not drawn twice
    expect(p.levels.some((l) => l.text.startsWith("Next"))).toBe(false);
  });

  it("the plan's levels go with the Plan levels toggle, and a reading without a plan draws as before", () => {
    const off = plan(TG, { ...DEFAULT_AMW_LAYERS, plan: false });
    expect(off.levels.some((l) => /^(Trigger|Risk|T1|T2) /.test(l.text))).toBe(false);
    expect(off.levels.some((l) => l.text.startsWith("Next"))).toBe(true);
    expect(plan(READING).levels.map((l) => l.text)).toEqual(plan({ ...READING, tree_line: null, grade: null }).levels.map((l) => l.text));
    expect(gradeOf({ ...READING, grade: { side: "up" } as unknown as AmwGrade })).toBeNull();          // not a plan shape
    expect(cleanAmwLayers({}).plan).toBe(true);
  });

  it("the fresh zones replace the older pick: the nearest one above and below, never a far one; the record area wins its overlap", () => {
    const z = readingZones(TG, LAST, E(0));
    expect([z.above?.low, z.below?.low]).toEqual([LAST + 3, LAST - 6]);
    expect(readingZones({ ...TG, zones: [] }, LAST, E(0)).above?.low).toBe(LAST + 8);            // none: the action area as before
    const overlap = plan({ ...TG, zones: [{ kind: "supply", low: LAST + 9, high: LAST + 11 }] });
    expect(overlap.labels.some((l) => l.text.startsWith("S "))).toBe(false);
  });

  it("the strip carries the count tree in place of the wave words, then the plan's state, its missing step and the trigger", () => {
    const s = stripOf(TG, readingZones(TG, LAST, E(0)), price);
    expect(s.text).toContain(TREE);
    expect(s.text).not.toContain(waveText(READING.wave)!);
    expect(s.text).toContain(`WATCH: price has not reached the area · Trigger <${price(LAST + 2)}`);
    expect(stripOf(READING, readingZones(READING, LAST, E(0)), price).text).toContain(waveText(READING.wave)!);
  });

  it("the forming wave's own legs are this chart's count: never dropped for the budget; their inner a-b-c stay inner", () => {
    const p = plan(TG);
    const tier = (t: string) => p.labels.find((l) => l.text === t)?.tier;
    expect([tier("(w)"), tier("(x)"), tier("a")]).toEqual([TIER.core, TIER.core, TIER.inner]);
    expect(plan({ ...TG, tree_line: null }).labels.find((l) => l.text === "(w)")?.tier).toBe(TIER.inner);   // older engine: as before
    expect(DROP_ORDER.includes(TIER.core) || PHONE_DROP_ORDER.includes(TIER.core)).toBe(false);
  });
});

describe("TG-GRADE live parity (owner 27 Dec): the terminal draws the plan levels the Telegram chart draws", () => {
  // e2e/fixtures/tg_grade_parity.json is checked by backend tests/test_tg_grade_parity.py against engine_chart.grade_levels
  const shared = JSON.parse(readFileSync(new URL("../../e2e/fixtures/tg_grade_parity.json", import.meta.url), "utf8")) as {
    grade: AmwGrade; levels: { text: string; solid: boolean }[]; ready_solid: string[] };
  const drawn = (state: string) => {
    const wanted = new Set(shared.levels.map((l) => l.text));
    return plan({ ...READING, tree_line: "D: 4? of zigzag", grade: { ...shared.grade, state } }).levels
      .filter((l) => wanted.has(l.text)).map((l) => ({ text: l.text, solid: l.dash === "solid" }));
  };
  it("the same levels, the same dashed / solid state, while planned and once READY", () => {
    expect(drawn("WATCH")).toEqual(shared.levels);
    expect(drawn("READY").filter((l) => l.solid).map((l) => l.text).sort()).toEqual([...shared.ready_solid].sort());
  });
});
