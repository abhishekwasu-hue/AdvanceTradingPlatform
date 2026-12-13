import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { DrawingSelectionBar } from "../chart/DrawingSelectionBar";
import { DrawingRail } from "../chart/DrawingRail";
import { headerText, istStamp, shotAbilities, shotFileName } from "../chart/chartScreenshot";
import { degreeOptions, drawingSettings } from "../chart/drawingSelection";
import { ELLIOTT_TOOLS, placeHint, toolLabel } from "../chart/drawingRail";
import { ANCHOR_RULES, drawingProblem, type DrawingV1, type StoredDrawing } from "./drawings";
import { shapes, WAVE_LABEL_GAP, WAVE_LABEL_PX, type Converters, type Shape } from "./geometry";
import { snapToBars } from "./lightweight";
import { paint, ringRadius, type PaintContext } from "./primitives";
import { DrawingController, sameDrawing, waveOf, type DataPoint, type DrawingsStore } from "./tools";
import { WAVE_DEGREES, WAVE_KINDS, WAVE_POINTS, isWaveKind, waveLabel } from "./waves";

/** CH-EW (owner 8 Dec): Elliott wave drawing tools with their settings, the Magnet, and the chart screenshot. */

const DAY = 86_400;
const T0 = Date.UTC(2026, 10, 2) / 1000;
const iso = (i: number) => new Date((T0 + i * DAY) * 1000).toISOString();
// x = bar index * 10, y = 1000 - price (higher price higher on screen)
const conv: Converters = { x: (t) => ((t - T0) / DAY) * 10, y: (p) => 1000 - p, width: 800, height: 600 };
const impulse = (wave?: DrawingV1["wave"]): DrawingV1 => ({
  kind: "ew_impulse",
  anchors: [100, 140, 120, 200, 170, 230].map((p, i) => ({ t: iso(i * 5), p })),
  ...(wave ? { wave } : {}),
});
const texts = (list: Shape[]) => list.filter((s): s is Extract<Shape, { type: "text" }> => s.type === "text");

describe("wave kinds and labels", () => {
  it("five kinds, each the start plus one point per wave", () => {
    expect(WAVE_KINDS).toEqual(["ew_impulse", "ew_correction", "ew_triangle", "ew_double", "ew_triple"]);
    for (const k of WAVE_KINDS) expect(ANCHOR_RULES[k]).toHaveLength(WAVE_POINTS[k].length + 1);
    expect(isWaveKind("ew_impulse")).toBe(true);
    expect(isWaveKind("trendline")).toBe(false);
    expect(ELLIOTT_TOOLS.map((t) => t.label)).toEqual(["Impulse wave", "Correction wave", "Triangle wave", "Double combination", "Triple combination"]);
    expect(toolLabel("ew_correction")).toBe("Correction wave");
    expect(placeHint("ew_impulse")).toBe("Click the start, then the end of each wave (6 points). Press Esc to cancel.");
    expect(placeHint("ew_correction", true)).toBe("Tap the start, then the end of each wave (4 points).");
  });

  it("each degree has its own label form; Primary and Minute are circled", () => {
    const row = (degree: (typeof WAVE_DEGREES)[number]["id"]) => ["1", "4", "A", "W"].map((n) => waveLabel(n, degree).text).join(" ");
    expect(row("grand_supercycle")).toBe("((I)) ((IV)) ((A)) ((W))");
    expect(row("supercycle")).toBe("(I) (IV) (A) (W)");
    expect(row("cycle")).toBe("I IV A W");
    expect(row("primary")).toBe("1 4 A W");
    expect(row("intermediate")).toBe("(1) (4) (A) (W)");
    expect(row("minor")).toBe("1 4 A W");
    expect(row("minute")).toBe("i iv a w");
    expect(row("minuette")).toBe("(i) (iv) (a) (w)");
    expect(row("subminuette")).toBe("i iv a w");
    expect(WAVE_DEGREES.filter((d) => waveLabel("1", d.id).ring).map((d) => d.id)).toEqual(["primary", "minute"]);
    expect(waveLabel("1")).toEqual({ text: "1", ring: false });          // Minor by default
  });

  it("the schema check: wave settings only on wave kinds, a known degree, labels on or off", () => {
    expect(drawingProblem(impulse({ degree: "primary", labels: false }))).toBeNull();
    expect(drawingProblem({ ...impulse(), anchors: impulse().anchors.slice(0, 5) })).toMatch(/needs 6 anchor/);
    expect(drawingProblem({ kind: "trendline", anchors: [{ t: iso(0), p: 1 }, { t: iso(1), p: 2 }], wave: { degree: "minor" } })).toMatch(/Elliott/);
    expect(drawingProblem(impulse({ degree: "huge" as never }))).toMatch(/degree/);
  });
});

describe("wave geometry", () => {
  it("one line through the points, the start unlabelled, highs labelled above and lows below", () => {
    const s = shapes(impulse(), conv);
    expect(s.filter((x) => x.type === "segment")).toHaveLength(5);
    const t = texts(s);
    expect(t.map((x) => x.text)).toEqual(["1", "2", "3", "4", "5"]);
    const ys = impulse().anchors.map((a) => 1000 - (a.p as number));
    // 1, 3, 5 are highs (label above: smaller y); 2, 4 lows (below)
    expect(t.map((x, i) => x.y - ys[i + 1])).toEqual([-WAVE_LABEL_GAP, WAVE_LABEL_GAP, -WAVE_LABEL_GAP, WAVE_LABEL_GAP, -WAVE_LABEL_GAP]);
    expect(t.every((x) => x.align === "center" && x.bold && x.size === WAVE_LABEL_PX && !x.ring)).toBe(true);
  });

  it("labels follow the degree, can be switched off, and take the drawing's colour, width and style", () => {
    const t = texts(shapes(impulse({ degree: "primary" }), conv));
    expect(t.every((x) => x.ring)).toBe(true);
    expect(texts(shapes(impulse({ degree: "intermediate" }), conv)).map((x) => x.text)).toEqual(["(1)", "(2)", "(3)", "(4)", "(5)"]);
    expect(texts(shapes(impulse({ labels: false }), conv))).toHaveLength(0);
    const styled = shapes({ ...impulse(), style: { color: "#16a34a", width: 3, line: "dashed" } }, conv);
    expect(styled.filter((x) => x.type === "segment").every((x) => x.type === "segment" && x.color === "#16a34a" && x.width === 3 && x.dash === "dashed")).toBe(true);
    expect(texts(styled).every((x) => x.color === "#16a34a")).toBe(true);
  });

  it("while placing, the points not clicked yet sit at the pointer and draw once (one label, the next wave's)", () => {
    const a = impulse().anchors;
    const preview: DrawingV1 = { kind: "ew_impulse", anchors: [a[0], a[1], a[2], a[2], a[2], a[2]] };
    const s = shapes(preview, conv);
    expect(s.filter((x) => x.type === "segment")).toHaveLength(2);
    expect(texts(s).map((x) => x.text)).toEqual(["1", "2"]);
  });

  it("a correction reads A-B-C; an unplaceable point draws nothing", () => {
    const corr: DrawingV1 = { kind: "ew_correction", anchors: [200, 150, 180, 120].map((p, i) => ({ t: iso(i * 4), p })) };
    expect(texts(shapes(corr, conv)).map((x) => x.text)).toEqual(["A", "B", "C"]);
    expect(shapes(corr, { ...conv, x: () => null })).toEqual([]);
  });

  it("a circled label paints a ring around its text", () => {
    const calls: string[] = [];
    const ctx = new Proxy({}, { get: (_t, k: string) => (typeof k === "string" && !["strokeStyle", "fillStyle", "lineWidth", "font", "textAlign", "textBaseline"].includes(k)
      ? (...args: unknown[]) => calls.push(`${k}${k === "arc" ? `:${String(args[2])}` : ""}`) : undefined), set: () => true }) as unknown as PaintContext;
    paint(ctx, texts(shapes(impulse({ degree: "primary" }), conv)).slice(0, 1));
    expect(calls).toContain(`arc:${ringRadius("1", WAVE_LABEL_PX)}`);
    calls.length = 0;
    paint(ctx, texts(shapes(impulse(), conv)).slice(0, 1));
    expect(calls.some((c) => c.startsWith("arc"))).toBe(false);
  });
});

class Store implements DrawingsStore {
  rows = new Map<number, StoredDrawing>();
  next = 1;
  created: DrawingV1[] = [];
  updates: DrawingV1[] = [];
  async list() { return [...this.rows.values()]; }
  async create(symbol: string, drawing: DrawingV1) {
    this.created.push(drawing);
    const r: StoredDrawing = { id: this.next++, symbol, exchange: "NSE", kind: drawing.kind, drawing, version: 1, locked: false, updated_at: null };
    this.rows.set(r.id, r);
    return r;
  }
  async update(stored: StoredDrawing, drawing: DrawingV1) {
    this.updates.push(drawing);
    const n = { ...stored, drawing, version: stored.version + 1 };
    this.rows.set(n.id, n);
    return n;
  }
  async lock(stored: StoredDrawing, locked: boolean) { const n = { ...stored, locked }; this.rows.set(n.id, n); return n; }
  async remove(stored: StoredDrawing) { this.rows.delete(stored.id); return { deleted: 1 }; }
}

describe("the Magnet", () => {
  const bars = [0, 1, 2, 3].map((i) => ({ time: T0 + i * DAY, open: 100, high: 110 + i, low: 90 - i, close: 105 }));

  it("snapToBars: the nearest candle by time, then the nearer of its high and low; nothing past the last candle", () => {
    expect(snapToBars(bars, { t: T0 + 1.2 * DAY, p: 108 })).toEqual({ t: T0 + DAY, p: 111 });
    expect(snapToBars(bars, { t: T0 + 1.7 * DAY, p: 95 })).toEqual({ t: T0 + 2 * DAY, p: 88 });
    expect(snapToBars(bars, { t: T0 + 5 * DAY, p: 100 })).toBeNull();
    expect(snapToBars([], { t: T0, p: 1 })).toBeNull();
    // a whitespace bar is skipped; a line bar's value is its high and low
    expect(snapToBars([{ time: T0 }, { time: T0 + DAY, value: 50 }, { time: T0 + 2 * DAY, value: 60 }], { t: T0 + 0.9 * DAY, p: 1 })).toEqual({ t: T0 + DAY, p: 50 });
  });

  it("wave points snap while placed and dragged; other tools never; off when switched off", async () => {
    const store = new Store();
    const ctl = new DrawingController(store, "NIFTY 50");
    await ctl.load();
    ctl.useSnapper((pt: DataPoint) => snapToBars(bars, pt));
    ctl.setTool("ew_correction");
    for (const pt of [{ t: T0, p: 108 }, { t: T0 + 1.1 * DAY, p: 92 }, { t: T0 + 2.2 * DAY, p: 109 }]) await ctl.click(pt);
    ctl.pointerMove({ t: T0 + 2.9 * DAY, p: 80 });
    expect(ctl.view().preview?.anchors[3]).toEqual({ t: iso(3), p: 87 });       // the pointer point too
    await ctl.click({ t: T0 + 2.9 * DAY, p: 80 });
    expect(store.created[0].anchors.map((a) => a.p)).toEqual([110, 89, 112, 87]);
    expect(store.created[0].anchors.map((a) => a.t)).toEqual([0, 1, 2, 3].map(iso));

    const key = ctl.view().selected as string;
    expect(ctl.beginDrag(key, 1, { t: T0 + DAY, p: 89 })).toBe(true);
    ctl.dragTo({ t: T0 + 2.1 * DAY, p: 100.1 }, bars.map((b) => b.time));
    expect(ctl.view().drawings[0].drawing.anchors[1]).toEqual({ t: iso(2), p: 112 });
    await ctl.endDrag();

    ctl.setTool("trendline");
    await ctl.click({ t: T0 + 0.4 * DAY, p: 101 });
    await ctl.click({ t: T0 + 1.4 * DAY, p: 102 });
    expect(store.created[1].anchors.map((a) => a.p)).toEqual([101, 102]);

    ctl.setMagnet(false);
    expect(ctl.view().magnet).toBe(false);
    ctl.setTool("ew_correction");
    for (const p of [101, 102, 103, 104]) await ctl.click({ t: T0 + 0.4 * DAY, p });
    expect(store.created[2].anchors.map((a) => a.p)).toEqual([101, 102, 103, 104]);
  });

  it("a wave drawing's degree and labels are edited (one undo step each) and compared", async () => {
    const store = new Store();
    const row = await store.create("NIFTY 50", impulse());
    const ctl = new DrawingController(store, "NIFTY 50");
    await ctl.load();
    await ctl.edit(String(row.id), { wave: { degree: "minute" } });
    await ctl.edit(String(row.id), { wave: { labels: false } });
    expect(store.updates.map((d) => d.wave)).toEqual([{ degree: "minute" }, { degree: "minute", labels: false }]);
    await ctl.undo();
    expect(store.updates[2].wave).toEqual({ degree: "minute" });
    expect(waveOf(impulse())).toEqual({ degree: "minor", labels: true });
    expect(waveOf({ kind: "hline", anchors: [{ p: 1 }] })).toBeNull();
    expect(sameDrawing(impulse(), impulse({ degree: "minor", labels: true }))).toBe(true);
    expect(sameDrawing(impulse(), impulse({ degree: "primary" }))).toBe(false);
  });
});

describe("the wave settings and tools on screen", () => {
  it("a wave drawing offers colour, line, degree and labels; the degree list shows each label form", async () => {
    expect(drawingSettings("ew_impulse")).toEqual({ colour: true, line: true, extend: false, text: false, wave: true });
    expect(degreeOptions("ew_correction").find((o) => o.id === "minuette")?.sample).toBe("(a) (b) (c)");
    expect(degreeOptions("ew_impulse").find((o) => o.id === "cycle")?.sample).toBe("I II III");
    const store = new Store();
    const row = await store.create("NIFTY 50", impulse({ degree: "intermediate" }));
    const ctl = new DrawingController(store, "NIFTY 50");
    await ctl.load();
    ctl.select(String(row.id));
    const html = renderToStaticMarkup(<DrawingSelectionBar view={ctl.view()} controller={ctl} insets={{ right: 64, bottom: 28 }} root={null} />);
    const labels = [...html.matchAll(/<button[^>]*aria-label="([^"]+)"/g)].map((m) => m[1]);
    expect(labels).toEqual(["Colour", "Line width and style", "Wave degree", "Wave labels", "Lock", "Duplicate", "Delete", "Close"]);
    expect(html).toContain(">(1)</span>");                                     // the degree button shows the label form
    expect(html).toMatch(/aria-label="Impulse wave settings"/);
  });

  it("the rail has an Elliott waves button; the phone menu lists the wave tools and the Magnet", async () => {
    const ctl = new DrawingController(new Store(), "NIFTY 50");
    await ctl.load();
    const tools = { view: ctl.view(), controller: ctl };
    const rail = renderToStaticMarkup(<DrawingRail tools={tools} symbol="NIFTY 50" hidden={false} onHidden={() => undefined} />);
    expect(rail).toContain('aria-label="Elliott wave tools"');
    expect(rail.indexOf("Elliott wave tools")).toBeLessThan(rail.indexOf("More drawing tools"));
    expect(ctl.view().magnet).toBe(true);
  });
});

describe("the chart screenshot", () => {
  it("header and file name in IST", () => {
    const at = new Date(Date.UTC(2026, 11, 8, 9, 5));                          // 14:35 IST
    expect(istStamp(at)).toBe("08 Dec 2026, 14:35 IST");
    expect(headerText({ symbol: "NIFTY 50", timeframe: "15m", at })).toBe("NIFTY 50 · 15m · 08 Dec 2026, 14:35 IST");
    expect(shotFileName({ symbol: "NIFTY 50", timeframe: "15m", at })).toBe("NIFTY-50_15m_2026-12-08_1435.png");
    expect(shotFileName({ symbol: "M&M", timeframe: "1D", at: new Date(Date.UTC(2026, 11, 8, 20, 0)) })).toBe("M&M_1D_2026-12-09_0130.png");
  });

  it("copy and share are offered only where the browser can do them", () => {
    expect(shotAbilities({}, {})).toEqual({ copy: false, share: false });
    const nav = { clipboard: { write: async () => undefined }, share: async () => undefined, canShare: () => true } as unknown as Navigator;
    expect(shotAbilities(nav, { ClipboardItem: class {} })).toEqual({ copy: true, share: true });
    expect(shotAbilities(nav, {})).toEqual({ copy: false, share: true });
  });
});
