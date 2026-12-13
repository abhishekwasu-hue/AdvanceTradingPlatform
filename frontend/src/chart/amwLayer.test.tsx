import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import chartsSource from "./ChartsPageV2.tsx?raw";
import tokensCss from "../styles/tokens.css?raw";
import { MENU_ITEMS, isOn, offKey, onCount, toggle } from "./indicatorsModel";
import { AMW_CONCEPTS, AMW_LAYER_ID, AMW_RSI_GROUP, AMW_TOGGLES, AMW_TOKEN, AmwBar, DEFAULT_AMW_SHOW, LIGHT_ALPHA, TOGGLE_OF, amwLayerData,
         amwStatus, drawnOn, amwStudies, amwTimeframe, isAmwReply, readAmwPalette, type AmwDrawable, type AmwReply, type AmwState } from "./amwLayer";

/** AMW-BOT B3 / B4: the AMW A1 strategy layer - the server's drawables mapped to the chart's layer data. Made-up bars only. */
const STEP = 300;                                                            // 5m
const START = Date.UTC(2026, 1, 2, 3, 45) / 1000;
const T = (i: number) => new Date((START + i * STEP) * 1000).toISOString();          // a bar's START (the chart's stamp)
const E = (i: number) => T(i + 1);                                                    // its CLOSE (the server's time)
const CANDLES = Array.from({ length: 40 }, (_, i) => ({ timestamp: T(i), close: 100 + 5 * Math.sin(i / 3) + i * 0.1, forming: false }));
const S = (i: number) => START + i * STEP;
const PALETTE = readAmwPalette(null);
const D = (d: Partial<AmwDrawable> & Pick<AmwDrawable, "concept" | "kind" | "points">): AmwDrawable =>
  ({ timeframe: "5m", style: "solid", light_from: null, label: null, ...d });
const REPLY: AmwReply = {
  on: true, reason: null, timeframe: "5m", as_of: E(39), rsi_period: 9, timeframes: ["1h", "15m", "5m"],
  drawables: [
    D({ concept: "wave", kind: "polyline", label: "3?", light_from: 2,
        points: [{ at: E(5), price: 100 }, { at: E(12), price: 110 }, { at: E(20), price: 104 }, { at: E(45), price: 118 }] }),
    D({ concept: "wave_alt", kind: "polyline", style: "light", points: [{ at: E(5), price: 100 }, { at: E(30), price: 112 }] }),
    D({ concept: "fib", kind: "level", label: "0.618", points: [{ at: E(12), price: 106 }, { at: E(39), price: 106 }] }),
    D({ concept: "zone_demand", kind: "box", points: [{ at: E(8), price: 98 }, { at: E(39), price: 99.5 }] }),
    D({ concept: "zone_supply", kind: "box", style: "dashed", points: [{ at: E(2), price: 111 }, { at: E(10), price: 112 }] }),
    D({ concept: "trade_stop", kind: "level", style: "dashed", points: [{ at: E(30), price: 97 }] }),
    D({ concept: "structure", kind: "label", label: "BOS", points: [{ at: E(25), price: 108 }] }),
    D({ concept: "divergence", kind: "line", points: [{ at: E(20), price: 104 }, { at: E(33), price: 102 }] }),
  ],
};

describe("AMW A1 layer: mapping", () => {
  it("reads 1m to Daily charts only", () => {
    expect(amwTimeframe("5min")).toBe("5m");
    expect(amwTimeframe("60min")).toBe("1h");
    expect(amwTimeframe("day")).toBe("1d");
    expect(amwTimeframe("week")).toBeNull();
  });

  it("draws a wave as segments on the chart's own bars, faded and dashed from light_from, its label at the end", () => {
    const data = amwLayerData(REPLY, CANDLES, PALETTE)!;
    const wave = data.segments!.slice(0, 3);                                   // the first drawable: three legs
    expect(wave.map((s) => [s.t1, s.t2])).toEqual([[S(5), S(12)], [S(12), S(20)], [S(20), S(45)]]);  // a projected point past the bars stays
    expect(wave[0]).toMatchObject({ color: PALETTE.wave, style: "solid" });
    expect(wave[2]).toMatchObject({ style: "dashed" });
    expect(wave[2].color).toContain(`${LIGHT_ALPHA})`);
    expect(data.labels).toContainEqual(expect.objectContaining({ text: "3?", time: S(45), price: 118, color: PALETTE.wave }));
  });

  it("a light shape is faded; a level runs to its last point, one point to the last bar; dashed stays dashed", () => {
    const data = amwLayerData(REPLY, CANDLES, PALETTE)!;
    const alt = data.segments!.find((s) => s.p2 === 112)!;
    expect(alt.color).toContain(`${LIGHT_ALPHA})`);
    expect(data.segments!.find((s) => s.label === "0.618")).toMatchObject({ t1: S(12), t2: S(39), p1: 106, p2: 106, color: PALETTE.fib });
    expect(data.segments!.find((s) => s.p1 === 97)).toMatchObject({ t1: S(30), t2: S(39), style: "dashed", color: PALETTE.trade_stop });
  });

  it("a live area is a band from where it formed; an area that ended is a box between its bars", () => {
    const data = amwLayerData(REPLY, CANDLES, PALETTE)!;
    expect(data.bands).toEqual([expect.objectContaining({ low: 98, high: 99.5, start: S(8), role: "demand", color: PALETTE.zone_demand })]);
    expect(data.marks).toEqual([expect.objectContaining({ time: S(2), end: S(10), low: 111, high: 112, role: "supply" })]);
    expect(data.labels).toContainEqual(expect.objectContaining({ text: "BOS", time: S(25), price: 108 }));
  });

  it("each sub-toggle hides exactly its concepts; the divergence goes with the layer", () => {
    expect(AMW_TOGGLES.map((t) => t.label)).toEqual(["Elliott Wave", "Alternate count", "Fibonacci", "Channels", "Triangle thrust", "Setups",
      "Demand-Supply", "Market structure", "Trade"]);
    expect(Object.keys(TOGGLE_OF).sort()).toEqual([...AMW_CONCEPTS].sort());
    const off = amwLayerData(REPLY, CANDLES, PALETTE, { ...DEFAULT_AMW_SHOW, zones: false, ew: false })!;
    expect(off.bands).toBeUndefined();
    expect(off.marks).toBeUndefined();
    expect(off.labels!.some((l) => l.text === "3?")).toBe(false);
    expect(off.segments!.some((s) => s.color === PALETTE.divergence)).toBe(true);
    const none = Object.fromEntries(AMW_TOGGLES.map((t) => [t.key, false])) as typeof DEFAULT_AMW_SHOW;
    expect(amwLayerData(REPLY, CANDLES, PALETTE, none)!.segments!.every((s) => s.color === PALETTE.divergence)).toBe(true);
  });

  it("crowded level labels keep one label; every level line is still drawn", () => {
    const fibs = [106, 106.1, 106.2, 109].map((price, i) => D({ concept: "fib", kind: "level", label: `f${i}`,
      points: [{ at: E(12), price }, { at: E(39), price }] }));
    const out = amwLayerData({ ...REPLY, drawables: [...REPLY.drawables.filter((d) => d.concept !== "fib"), ...fibs] }, CANDLES, PALETTE)!;
    const fibLines = out.segments!.filter((s) => [106, 106.1, 106.2, 109].includes(s.p1));
    expect(fibLines).toHaveLength(4);
    expect(fibLines.map((s) => s.label ?? null)).toEqual(["f0", null, null, "f3"]);
  });

  it("draws nothing while off, empty or without bars", () => {
    expect(amwLayerData(null, CANDLES, PALETTE)).toBeNull();
    expect(amwLayerData({ ...REPLY, on: false }, CANDLES, PALETTE)).toBeNull();
    expect(amwLayerData({ ...REPLY, drawables: [] }, CANDLES, PALETTE)).toBeNull();
    expect(amwLayerData(REPLY, [], PALETTE)).toBeNull();
    expect(isAmwReply(REPLY)).toBe(true);
    expect(isAmwReply({ on: true })).toBe(false);
  });
});

describe("AMW A1 layer: B4 - the RSI pane with his own period and the divergence lines", () => {
  it("one RSI line with his period, in its own pane, and the divergence between the RSI values at its two bars", () => {
    const studies = amwStudies(REPLY, CANDLES, { rsi: "rgb(1, 2, 3)", divergence: PALETTE.divergence });
    expect(studies[0]).toMatchObject({ id: "amw_rsi", line: { pane: "own", group: AMW_RSI_GROUP, title: "RSI 9", color: "rgb(1, 2, 3)" } });
    const div = studies.filter((s) => s.id.startsWith("amw_div_"));
    expect(div).toHaveLength(1);
    expect(div[0].line).toMatchObject({ pane: "own", group: AMW_RSI_GROUP, color: PALETTE.divergence });
    const rsiAt = (t: number) => studies[0].line.data.find((p) => p.time === t)!.value;
    expect(div[0].line.data).toEqual([{ time: S(20), value: rsiAt(S(20)) }, { time: S(33), value: rsiAt(S(33)) }]);
  });

  it("no period set: no RSI pane (never a default period); nothing else is added", () => {
    expect(amwStudies({ ...REPLY, rsi_period: null }, CANDLES, { rsi: "x", divergence: "y" })).toEqual([]);
    expect(amwStudies({ ...REPLY, on: false }, CANDLES, { rsi: "x", divergence: "y" })).toEqual([]);
    expect(amwStudies(REPLY, CANDLES, { rsi: "x", divergence: "y" }).every((s) => s.id === "amw_rsi" || s.id.startsWith("amw_div_"))).toBe(true);
  });
});

describe("AMW A1 layer: off by default (owner 8 Dec), tokens, words", () => {
  const s = (layers: string[]) => ({ panes: { volume: true, rsi: true }, overlays: [] as never[], layers });
  it("is off until the trader turns it on, and goes off again (owner 8 Dec: opt-in until a blind holdout)", () => {
    const item = MENU_ITEMS.find((i) => i.id === AMW_LAYER_ID)!;
    expect(item).toMatchObject({ group: "layers", label: "AMW A1", flag: "amw_a1_bot" });
    expect(item.defaultOn).toBeFalsy();
    expect(isOn(AMW_LAYER_ID, s([]))).toBe(false);
    expect(toggle(AMW_LAYER_ID, s([]))).toEqual({ layers: [AMW_LAYER_ID] });
    expect(isOn(AMW_LAYER_ID, s([AMW_LAYER_ID]))).toBe(true);
    expect(toggle(AMW_LAYER_ID, s([AMW_LAYER_ID]))).toEqual({ layers: [] });
    expect(isOn(AMW_LAYER_ID, s([offKey(AMW_LAYER_ID)]))).toBe(false);       // an old "turned off" entry stays off
    expect(onCount(s([]), (f) => f === "amw_a1_bot", ["layers"])).toBe(0);
    expect(onCount(s([AMW_LAYER_ID]), (f) => f === "amw_a1_bot", ["layers"])).toBe(1);
    expect(onCount(s([AMW_LAYER_ID]), () => false, ["layers"])).toBe(0);      // the bot off: not listed, not counted
    expect(isOn("vsa", s([]))).toBe(false);                                   // other layers unchanged
  });

  it("every concept has one token in each theme and the colour-blind mode", () => {
    for (const k of AMW_CONCEPTS) expect(tokensCss.match(new RegExp(`--${AMW_TOKEN[k]}:`, "g"))?.length ?? 0).toBeGreaterThanOrEqual(4);
    for (const k of ["zone-demand", "zone-supply", "trade-target", "trade-stop"]) {          // 4 themes + 4 colour-blind
      expect(tokensCss.match(new RegExp(`--chart-amw-${k}:`, "g"))!.length).toBe(8);
    }
  });

  it("the page wires the layer behind its flag, only when the trader turned it on", () => {
    expect(chartsSource).toContain('features.on("amw_a1_bot")');
    expect(chartsSource).toContain("const amwOn = view.layers.includes(AMW_LAYER_ID)");
    expect(chartsSource).not.toContain("!view.layers.includes(offKey(AMW_LAYER_ID))");
    expect(chartsSource).toContain("<AmwBar");
  });

  it("the bar shows labels only, with no trade-call or developer words", () => {
    const st = (extra: Partial<AmwState> = {}): AmwState => ({ reply: REPLY, loading: false, failed: false, unsupported: false, ...extra });
    const html = renderToStaticMarkup(<AmwBar state={st()} show={DEFAULT_AMW_SHOW} onShow={() => undefined} />);
    expect(html).toContain("AMW A1");
    expect(html).toContain("RSI 9");
    for (const t of AMW_TOGGLES) expect(html).toContain(t.label);
    expect(amwStatus(st())).toBeNull();
    const counts = { on: true, timeframes: ["1h", "15m", "5m"], text: "AMW A1 counts on 1 hour, 15 min and 5 min" };
    // owner 5 Dec: another timeframe names the ones it counts on - never "cannot read" / "not on this timeframe"
    expect(amwStatus(st({ unsupported: true, counts }))).toBe("Counts on 1 hour, 15 min and 5 min");
    expect(amwStatus(st({ unsupported: true }))).toBe("Counts on its own timeframes");
    const withCounts = renderToStaticMarkup(<AmwBar state={st({ counts })} show={DEFAULT_AMW_SHOW} onShow={() => undefined} />);
    expect(withCounts).toContain("Counts on 1 hour, 15 min and 5 min");
    const off = renderToStaticMarkup(<AmwBar state={st({ unsupported: true, counts })} show={DEFAULT_AMW_SHOW} onShow={() => undefined} />);
    expect(off.match(/Counts on 1 hour/g)?.length).toBe(1);                            // said once, as the status
    expect(off).not.toMatch(/cannot|not on this|does not read/i);
    // owner 5 Dec: missing bars never stop the count - drawn, with the gaps as a note
    const note = "Some bars are missing: 5 min: futures volume missing on 40 bars.";
    const drawn = renderToStaticMarkup(<AmwBar state={st({ reply: { ...REPLY, note } })} show={DEFAULT_AMW_SHOW} onShow={() => undefined} />);
    expect(drawn).toContain(note);
    expect(amwStatus(st({ reply: { ...REPLY, note } }))).toBeNull();
    expect(drawn).not.toContain("Not drawn");
    expect(amwStatus(st({ reply: { ...REPLY, on: false, reason: "AMW A1 is off" } }))).toBe("AMW A1 is off");
    expect(amwStatus(st({ reply: { ...REPLY, drawables: [] } }))).toBe("Nothing drawn yet");
    // owner 5 Dec screenshot: a 15 min chart with nothing of its own says where the drawing is
    expect(amwStatus(st({ reply: { ...REPLY, drawables: [], drawn_on: ["1h", "5m"] } }))).toBe("Drawn on 1 hour and 5 min");
    expect(drawnOn(["1d"])).toBe("Drawn on Daily");
    const words = html.replace(/<[^>]+>/g, " ");
    expect(words).not.toMatch(/\b(buy|sell|target|stop[\s-]?loss|SL|engine|flag|tenant)\b/i);
  });
});
