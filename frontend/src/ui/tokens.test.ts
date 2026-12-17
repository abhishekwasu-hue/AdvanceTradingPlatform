import { describe, expect, it } from "vitest";
import css from "../styles/tokens.css?raw";   // vite.config.ts lets the unit tests read this one stylesheet
import { CANDLE_PRESETS } from "../chart/chartTheme";

/**
 * UI2-0 (UI v2 proposal §8 "Accessibility"): every text / background pair a v2 screen uses meets WCAG AA in both
 * themes and in the colour-blind variant, computed from tokens.css itself - so a later token change cannot break it
 * silently. Body text needs 4.5:1; large figures (20 px+ or 14 px+ bold) and icons need 3:1.
 */
function block(selector: string, source: string = css): Record<string, number[]> {
  // At a line start, so `[data-chart-theme="light"]` does not also read `:root[data-cvd="on"] [data-chart-theme="light"]`.
  const re = new RegExp(`(?:^|\\n)${selector.replace(/[[\]"=()]/g, (c) => `\\${c}`)}\\s*\\{([^}]*)\\}`, "g");
  const out: Record<string, number[]> = {};
  for (const m of source.matchAll(re)) {
    for (const [, name, value] of m[1].matchAll(/--([\w-]+):\s*([\d\s]+);/g)) out[name] = value.trim().split(/\s+/).map(Number);
  }
  return out;
}

function luminance([r, g, b]: number[]): number {
  const ch = (v: number) => { const s = v / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; };
  return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b);
}
function contrast(a: number[], b: number[]): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

const dark = block(":root");
const light = { ...dark, ...block(':root[data-theme="light"]') };
const cvdDark = { ...dark, ...block(':root[data-cvd="on"]') };
const cvdLight = { ...light, ...block(':root[data-theme="light"][data-cvd="on"]') };
const THEMES = { dark, light, cvdDark, cvdLight };

/** [text, background, minimum ratio]: the pairs v2 uses (proposal §8 colour table). */
const PAIRS: [string, string, number][] = [
  // Text and captions on every surface (fg-muted is "AA on every surface"), and on a warning note.
  ...["surface", "surface-1", "surface-2", "surface-3", "warn-tint"].flatMap((bg): [string, string, number][] => [
    ["fg", bg, 4.5], ["fg-muted", bg, 4.5],
  ]),
  // Meaning colours as body text (P&L, Long / Short, links, warnings) on the page and on cards.
  ...["surface", "surface-1"].flatMap((bg): [string, string, number][] => [
    ["brand", bg, 4.5], ["up", bg, 4.5], ["down", bg, 4.5], ["warn", bg, 4.5],
  ]),
  // On chips and hovered rows (surface-2) the meaning colours are used for large figures and icons only.
  ["brand", "surface-2", 3], ["up", "surface-2", 3], ["down", "surface-2", 3], ["warn", "surface-2", 3],
  // A warning note: amber text on its tint.
  ["warn", "warn-tint", 4.5],
  // Primary buttons: white on the brand fill, at rest and on hover.
  ["on-brand", "brand-fill", 4.5], ["on-brand", "brand-fill-strong", 4.5],
];

describe("UI2-0 v2 tokens", () => {
  it.each(Object.entries(THEMES))("%s: every v2 text / background pair meets WCAG AA", (_, t) => {
    for (const [fg, bg, min] of PAIRS) {
      expect(t[fg], `--${fg} defined`).toBeDefined();
      expect(t[bg], `--${bg} defined`).toBeDefined();
      expect(contrast(t[fg], t[bg]), `${fg} on ${bg}`).toBeGreaterThanOrEqual(min);
    }
  });

  it("adds border-subtle and warn-tint in both themes, without changing an existing token", () => {
    expect(dark["border-subtle"]).toEqual([26, 33, 48]);
    expect(light["border-subtle"]).toEqual([229, 233, 240]);
    expect(dark["warn-tint"]).toEqual([41, 30, 10]);
    expect(light["warn-tint"]).toEqual([255, 251, 235]);
    // The values the proposal's colour table reads as "existing" (§8): unchanged.
    expect(light.surface).toEqual([244, 246, 249]);
    expect(light["surface-1"]).toEqual([255, 255, 255]);
    expect(light.border).toEqual([211, 217, 227]);
    expect(light.fg).toEqual([15, 23, 42]);
    expect(dark.surface).toEqual([9, 12, 18]);
    expect(dark.brand).toEqual([59, 130, 246]);
  });

  it("the subtle outline is quieter than the input border, in both themes", () => {
    for (const t of [dark, light]) {
      expect(contrast(t["border-subtle"], t["surface-1"])).toBeLessThan(contrast(t.border, t["surface-1"]));
    }
  });

  it("defines the shape, spacing and motion tokens", () => {
    expect(css).toMatch(/--radius-pill:\s*999px/);
    expect(css).toMatch(/--shadow-raised:\s*0 8px 24px rgba\(0, 0, 0, 0\.5\)/);
    expect(css).toMatch(/--shadow-raised:\s*0 8px 24px rgba\(15, 23, 42, 0\.12\)/);
    for (const [n, px] of [[1, 4], [2, 8], [3, 12], [4, 16], [5, 20], [6, 24], [8, 32], [10, 40], [12, 48]]) {
      // item 1: in rem (the px at the Normal text size / 16), so spacing grows with the Text size setting
      expect(css).toMatch(new RegExp(`--space-${n}:\\s*${px / 16}rem;`));
    }
    expect(css).toMatch(/--dur-fast:\s*120ms/);
    expect(css).toMatch(/--dur-base:\s*200ms/);
    expect(css).toMatch(/--ease:\s*cubic-bezier\(0\.2, 0, 0, 1\)/);
  });

  it("turns motion off when the trader or the system reduces it", () => {
    expect(css).toMatch(/:root\[data-motion="reduce"\]\s*\{\s*--dur-fast:\s*0ms;\s*--dur-base:\s*0ms;\s*\}/);
    expect(css).toMatch(/@media \(prefers-reduced-motion: reduce\)\s*\{\s*:root\s*\{\s*--dur-fast:\s*0ms;\s*--dur-base:\s*0ms;/);
  });
});

/** UI2-4b1 (Charts page plan §3): the chart tokens. A chart follows the app theme or carries its own
 * (`data-chart-theme`), so each chart theme is checked as the app's own and as a scoped one inside the other app theme,
 * each also in the colour-blind variant. Everything is measured against the chart's solid background. */
// AMW-BOT B3: one token per AMW A1 concept; the red / green pairs move in the colour-blind mode.
const AMW = ["wave", "wave-alt", "fib", "channel", "triangle", "setup", "zone-demand", "zone-supply", "structure", "trade-entry", "trade-stop",
  "trade-target", "divergence", "invalid", "next", "key",   // AMW P13: the reading's invalidation / next / key colours
  "support", "resistance"];   // AMW-MAP: the reading's support / resistance levels and trend lines
const VISION = ["larger", "current", "forming"];
const AMW_CVD = ["zone-demand", "zone-supply", "trade-target", "trade-stop", "support", "resistance"];

describe("UI2-4b1 chart tokens", () => {
  const scoped = (selector: string) => block(selector);
  const CHART_THEMES = {
    "app dark": dark,
    "app light": light,
    "app dark, colour-blind": cvdDark,
    "app light, colour-blind": cvdLight,
    "chart dark in a light app": { ...light, ...scoped('[data-chart-theme="dark"]') },
    "chart light in a dark app": { ...dark, ...scoped('[data-chart-theme="light"]') },
    "chart dark in a light app, colour-blind": { ...cvdLight, ...scoped('[data-chart-theme="dark"]'), ...scoped(':root[data-cvd="on"] [data-chart-theme="dark"]') },
    "chart light in a dark app, colour-blind": { ...cvdDark, ...scoped('[data-chart-theme="light"]'), ...scoped(':root[data-cvd="on"] [data-chart-theme="light"]') },
  };
  const WHITE = [255, 255, 255];
  /** [token, minimum ratio on --chart-bg]: axis text 4.5; lines, candles, overlays and the crosshair label 3. */
  const ON_BG: [string, number][] = [
    ["chart-text", 4.5],
    ...["chart-crosshair", "chart-crosshair-label", "chart-drawing", "chart-rsi", "chart-rsi-band", "chart-up", "chart-down",
        "chart-ov-1", "chart-ov-2", "chart-ov-3", "chart-ov-4",
        "chart-strat-1", "chart-strat-2", "chart-strat-3", "chart-strat-4", "chart-strat-5", "chart-strat-6",
        // AMW-BOT B3: the AMW A1 layer's concept colours
        ...AMW.map((k) => `chart-amw-${k}`),
        // order "terminal waves": the Vision plan's label colours by degree
        ...VISION.map((k) => `chart-vision-${k}`)].map((t): [string, number] => [t, 3]),
  ];

  it.each(Object.entries(CHART_THEMES))("%s: every chart colour meets AA on the chart background", (_, t) => {
    for (const [token, min] of ON_BG) {
      expect(t[token], `--${token} defined`).toBeDefined();
      expect(contrast(t[token], t["chart-bg"]), `${token} on chart-bg`).toBeGreaterThanOrEqual(min);
    }
    // The crosshair's axis labels: white text on --chart-crosshair-label.
    expect(contrast(WHITE, t["chart-crosshair-label"]), "label text").toBeGreaterThanOrEqual(4.5);
  });

  it("a scoped chart theme repeats the app theme's values, so a chart looks the same either way", () => {
    for (const theme of ["dark", "light"]) {
      expect(Object.keys(scoped(`[data-chart-theme="${theme}"]`))).toHaveLength(21 + AMW.length + VISION.length);      // every chart token
      expect(Object.keys(scoped(`:root[data-cvd="on"] [data-chart-theme="${theme}"]`))).toEqual(["chart-up", "chart-down", ...AMW_CVD.map((k) => `chart-amw-${k}`)]);
    }
    expect({ ...dark, ...scoped('[data-chart-theme="dark"]') }).toEqual(dark);
    expect({ ...light, ...scoped('[data-chart-theme="light"]') }).toEqual(light);
    expect({ ...cvdDark, ...scoped('[data-chart-theme="dark"]'), ...scoped(':root[data-cvd="on"] [data-chart-theme="dark"]') }).toEqual(cvdDark);
    expect({ ...cvdLight, ...scoped('[data-chart-theme="light"]'), ...scoped(':root[data-cvd="on"] [data-chart-theme="light"]') }).toEqual(cvdLight);
  });

  it("candles use the meaning colours, the background is solid in both themes, and no existing token changes", () => {
    for (const t of [dark, light, cvdDark, cvdLight]) {
      expect(t["chart-up"]).toEqual(t.up);
      expect(t["chart-down"]).toEqual(t.down);
    }
    expect(dark["chart-bg"]).toEqual(dark.surface);
    expect(light["chart-bg"]).toEqual([255, 255, 255]);
    expect(dark["chart-grid"]).toEqual([26, 35, 51]);
    expect(light["chart-text"]).toEqual([71, 85, 105]);
  });

  it("every candle colour preset is AA (3 : 1) on the light and the dark chart background, up and down apart", () => {
    const hex = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
    for (const preset of CANDLE_PRESETS) {
      if (!preset.colors) continue;                                      // the theme's own colours: checked above
      for (const bg of [dark["chart-bg"], light["chart-bg"]]) {
        expect(contrast(hex(preset.colors.up), bg), `${preset.id} up`).toBeGreaterThanOrEqual(3);
        expect(contrast(hex(preset.colors.down), bg), `${preset.id} down`).toBeGreaterThanOrEqual(3);
      }
      expect(preset.colors.up).not.toBe(preset.colors.down);
    }
  });
});

/** Chart + colour order, Part 3 (docs/design/CHART_COLOUR_REVIEW.md R5-R8, OPEN_QUESTIONS CC-1..CC-4): colour by
 * meaning. The new tokens, the v2-only navy dark surfaces and the colour-blind values, all read from tokens.css. */
describe("Part 3 colour tokens", () => {
  const V2_SCOPE = ':root[data-shell="v2"]:not([data-theme="light"])';
  const v2Dark = { ...dark, ...block(V2_SCOPE) };
  const v2DarkCvd = { ...cvdDark, ...block(V2_SCOPE) };
  const ALL = { ...THEMES, v2Dark, v2DarkCvd };
  const NEW = ["range", "range-track", "info-tint", "ai-tint"];

  /** [token, background, minimum]: text 4.5 : 1, UI parts (the range marker, icons on a raised chip) 3 : 1. */
  const NEW_PAIRS: [string, string, number][] = [
    // Information and AI text on the page and on cards, and on their own chip tint.
    ...["surface", "surface-1"].flatMap((bg): [string, string, number][] => [["info", bg, 4.5], ["ai", bg, 4.5]]),
    ["info", "info-tint", 4.5], ["ai", "ai-tint", 4.5], ["fg", "info-tint", 4.5], ["fg", "ai-tint", 4.5],
    ["info", "surface-2", 3], ["ai", "surface-2", 3],
    // The range marker is a UI part: 3 : 1 on every surface a card uses and on its own track.
    ...["surface", "surface-1", "surface-2", "range-track"].map((bg): [string, string, number] => ["range", bg, 3]),
  ];

  it.each(Object.entries(ALL))("%s: every new pair meets WCAG AA (text 4.5, UI parts 3)", (_, t) => {
    for (const [fg, bg, min] of NEW_PAIRS) {
      expect(t[fg], `--${fg} defined`).toBeDefined();
      expect(t[bg], `--${bg} defined`).toBeDefined();
      expect(contrast(t[fg], t[bg]), `${fg} on ${bg}`).toBeGreaterThanOrEqual(min);
    }
  });

  it.each([["v2Dark", v2Dark], ["v2DarkCvd", v2DarkCvd]])("%s: the navy surfaces keep every existing v2 pair AA", (_, t) => {
    for (const [fg, bg, min] of PAIRS) expect(contrast(t[fg], t[bg]), `${fg} on ${bg}`).toBeGreaterThanOrEqual(min);
    // Layered surfaces: each step is lighter than the one below it, so cards separate without a border.
    const steps = ["surface-inset", "surface", "surface-1", "surface-2", "surface-3"].map((k) => luminance(t[k]));
    for (let i = 1; i < steps.length; i += 1) expect(steps[i]).toBeGreaterThan(steps[i - 1]);
    expect(contrast(t["border-subtle"], t["surface-1"])).toBeLessThan(contrast(t.border, t["surface-1"]));
  });

  it("the navy surfaces are v2-only and dark-only: surfaces and outlines move, nothing else", () => {
    expect(Object.keys(block(V2_SCOPE)).sort()).toEqual(
      ["border", "border-subtle", "glass", "range-track", "surface", "surface-1", "surface-2", "surface-3", "surface-inset"]);
    expect(v2Dark.surface).not.toEqual(dark.surface);              // a real change for the v2 shell ...
    expect(v2Dark["chart-bg"]).toEqual(dark["chart-bg"]);          // ... but the chart waits for the comparison (CC-3)
    expect(v2Dark.brand).toEqual(dark.brand);                      // the brand accent stays AiAlgoDesk blue
    expect(css).not.toMatch(/:root\[data-shell="v2"\]\[data-theme="light"\]/);
  });

  it("adds the new tokens in both themes, and changes no existing value of the normal themes", () => {
    const before = css.split("/* Chart + colour order, Part 3")[0];
    const oldDark = block(":root", before);
    const oldLight = { ...oldDark, ...block(':root[data-theme="light"]', before) };
    for (const name of NEW) {
      expect(oldDark[name], `--${name} is new`).toBeUndefined();
      expect(dark[name], `--${name} dark`).toBeDefined();
      expect(block(':root[data-theme="light"]')[name], `--${name} light`).toBeDefined();
    }
    for (const [name, value] of Object.entries(oldDark)) expect(dark[name], name).toEqual(value);
    for (const [name, value] of Object.entries(oldLight)) expect(light[name], name).toEqual(value);
    // The brand accent stays AiAlgoDesk blue; PAPER gets no hue of its own (CC-2), and armed keeps its meaning.
    expect(dark.brand).toEqual([59, 130, 246]);
    expect(light.brand).toEqual([37, 99, 235]);
    expect(css).not.toMatch(/--paper\b/);
    // A range is not a warning: its own token, not an alias of warn.
    for (const t of [dark, light, cvdDark, cvdLight]) expect(t.range).not.toEqual(t.warn);
  });

  // "Every meaning keeps a distinct hue" (tokens.css; review, Part 3 notes). Measured as the OKLab distance; in the
  // colour-blind variants after a deuteranopia simulation (Viénot 1999), because that is how those traders see them.
  const linear = (v: number) => { const s = v / 255; return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; };
  function oklab(rgb: number[]): number[] {
    const [r, g, b] = rgb.map(linear);
    const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
    const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
    const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
    return [0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s, 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
      0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s];
  }
  function deuteranopia(rgb: number[]): number[] {
    const [r, g, b] = rgb.map(linear);
    const out = [0.367322 * r + 0.860646 * g - 0.227968 * b, 0.280085 * r + 0.672501 * g + 0.047413 * b,
      -0.01182 * r + 0.04294 * g + 0.968881 * b];
    return out.map((x) => { const c = Math.min(1, Math.max(0, x)); return 255 * (c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055); });
  }
  const distance = (a: number[], b: number[]) => { const [p, q] = [oklab(a), oklab(b)]; return Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]); };
  const MEANINGS = ["up", "down", "warn", "info", "ai"];
  const pairs = [
    ...MEANINGS.flatMap((a, i) => MEANINGS.slice(i + 1).map((b) => [a, b])),
    // The range marker is warn's family by design (the order groups "warn / range"), but never profit, loss, info or AI.
    ...["up", "down", "info", "ai"].map((b) => ["range", b]),
  ];
  it.each([["dark", dark, false], ["light", light, false], ["v2Dark", v2Dark, false],
    ["cvdDark", cvdDark, true], ["cvdLight", cvdLight, true], ["v2DarkCvd", v2DarkCvd, true]] as const)(
    "%s: every meaning keeps a distinct hue", (_, t, cvd) => {
      const see = cvd ? deuteranopia : (c: number[]) => c;
      const min = cvd ? 0.06 : 0.08;
      for (const [a, b] of pairs) expect(distance(see(t[a]), see(t[b])), `${a} vs ${b}`).toBeGreaterThanOrEqual(min);
    });

  it("the distance check can fail: the light warn and the colour-blind light loss were the same colour", () => {
    const deut = (c: number[]) => deuteranopia(c);
    expect(distance(deut([180, 83, 9]), deut(cvdLight.down))).toBeLessThan(0.01);   // the old light warn
    expect(distance(deut(cvdLight.warn), deut(cvdLight.down))).toBeGreaterThanOrEqual(0.06);
  });
});

/** Colour v2 (owner, 23 Oct; behind `colour_v2`): the visible, purposeful colour proposal. New tokens only, every one in
 * the dark, light and both colour-blind variants, checked on the normal surfaces and on the colour-v2 dark layers. */
describe("Colour v2 tokens", () => {
  const CV2_SCOPE = ':root[data-colour="v2"]:not([data-theme="light"])';
  const cv2Dark = { ...dark, ...block(CV2_SCOPE) };
  const cv2DarkCvd = { ...cvdDark, ...block(CV2_SCOPE), ...block(':root[data-colour="v2"][data-cvd="on"]:not([data-theme="light"])') };
  const ALL = { ...THEMES, cv2Dark, cv2DarkCvd };
  const NEW = ["brand-tint", "up-tint", "down-tint", "teal-accent", "soft-brand", "soft-ai", "soft-warn", "soft-down", "soft-up",
    "soft-teal", "soft-info", "oi-call", "oi-put", "nav-insights"];
  /** Everything red or green (and teal, which follows signal) has a colour-blind value. */
  const CVD = ["up-tint", "down-tint", "teal-accent", "soft-ai", "soft-warn", "soft-down", "soft-up", "soft-teal", "soft-info",
    "oi-call", "oi-put"];
  /** CV-3 (owner, 24 Oct): the option chain's cells - a card (out of the money), the one neutral in-the-money step
   * (`surface-2`, both sides) and the ATM row. No side is tinted. */
  const CHAIN = ["surface-1", "surface-2", "brand-tint"];
  /** `alpha` of `top` over `bottom` (the OI bar's soft fill under its number). */
  const over = (top: number[], bottom: number[], alpha: number) => top.map((c, i) => Math.round(alpha * c + (1 - alpha) * bottom[i]));

  const PAIRS_V2: [string, string, number][] = [
    // Text on every new tint: body text and captions (4.5), a P&L figure and the Long / Short words in their own colour.
    ...["brand-tint", "up-tint", "down-tint", ...CHAIN].flatMap((bg): [string, string, number][] => [["fg", bg, 4.5], ["fg-muted", bg, 4.5]]),
    ["up", "up-tint", 4.5], ["down", "down-tint", 4.5],
    // Icons are UI parts (3 : 1): brand on its tint (the active bottom-bar pill), each meaning on its soft circle.
    ["brand", "brand-tint", 3],
    ["brand", "soft-brand", 3], ["ai", "soft-ai", 3], ["warn", "soft-warn", 3], ["down", "soft-down", 3], ["up", "soft-up", 3],
    ["teal-accent", "soft-teal", 3], ["info", "soft-info", 3],
    // The OI bars (UI parts) on a card, on the neutral in-the-money step and on the ATM row (CV-3).
    ...CHAIN.flatMap((bg): [string, string, number][] => [["oi-call", bg, 3], ["oi-put", bg, 3]]),
    // In-the-money cells (CV-3): the strike's figures, the change in its loss / profit colour (large figures and icons
    // 3 : 1, as on a hovered row), the Calls / Puts headings above the table (on the card, body text).
    ["up", "surface-2", 3], ["down", "surface-2", 3], ["up", "surface-1", 4.5], ["down", "surface-1", 4.5],
    // Navigation icons in their group colour on the sidebar and the bottom bar (surface-1), and on a hovered row.
    ...["info", "teal-accent", "nav-insights", "brand", "ai", "fg-muted"].flatMap((fg): [string, string, number][] => [[fg, "surface-1", 3], [fg, "surface-2", 3]]),
  ];

  it.each(Object.entries(ALL))("%s: every colour v2 pair meets WCAG AA (text 4.5, UI parts 3)", (_, t) => {
    for (const [fg, bg, min] of PAIRS_V2) {
      expect(t[fg], `--${fg} defined`).toBeDefined();
      expect(t[bg], `--${bg} defined`).toBeDefined();
      expect(contrast(t[fg], t[bg]), `${fg} on ${bg}`).toBeGreaterThanOrEqual(min);
    }
    // The number over its OI bar's soft fill (25 %, the highest strike's 40 %) stays AA, on both sides, in and out of
    // the money and on the ATM row; the bar's solid edge stays 3 : 1 against its own fill.
    for (const bar of ["oi-call", "oi-put"]) {
      for (const bg of CHAIN) {
        for (const alpha of [0.25, 0.4]) {
          expect(contrast(t.fg, over(t[bar], t[bg], alpha)), `fg on ${bar}/${alpha} over ${bg}`).toBeGreaterThanOrEqual(4.5);
        }
      }
    }
  });

  it.each([["cv2Dark", cv2Dark], ["cv2DarkCvd", cv2DarkCvd]])("%s: the layered dark surfaces keep every existing pair AA", (_, t) => {
    for (const [fg, bg, min] of PAIRS) expect(contrast(t[fg], t[bg]), `${fg} on ${bg}`).toBeGreaterThanOrEqual(min);
    const steps = ["surface-inset", "surface", "surface-1", "surface-2", "surface-3"].map((k) => luminance(t[k]));
    for (let i = 1; i < steps.length; i += 1) expect(steps[i]).toBeGreaterThan(steps[i - 1]);
    expect(contrast(t["border-subtle"], t["surface-1"])).toBeLessThan(contrast(t.border, t["surface-1"]));
  });

  it("the colour v2 dark cards stand further off the page than today's dark (and the CC-3 navy) cards", () => {
    const navy = { ...dark, ...block(':root[data-shell="v2"]:not([data-theme="light"])') };
    const lift = (t: Record<string, number[]>) => contrast(t["surface-1"], t.surface);
    expect(lift(cv2Dark)).toBeGreaterThan(lift(dark));
    expect(lift(cv2Dark)).toBeGreaterThan(lift(navy));
    // The card outline is visible against the page too.
    expect(contrast(cv2Dark["border-subtle"], cv2Dark.surface)).toBeGreaterThan(contrast(dark["border-subtle"], dark.surface));
  });

  it("colour v2 moves only the surfaces, outlines and the contrast fixes (UI-H-DM), no chart colour, and is new tokens elsewhere", () => {
    // UI-H-DM (owner, 25 Oct): the dark surfaces and borders, plus the link / primary blue, the loss red and the
    // secondary violet one step lighter so they stay AA on the lighter cards (src/ui/darkContrast.test.ts).
    expect(Object.keys(block(CV2_SCOPE)).sort()).toEqual(
      ["accent-2", "border", "border-subtle", "brand", "brand-fill", "brand-fill-strong", "down", "glass", "range-track", "surface",
       "surface-1", "surface-2", "surface-3", "surface-inset"]);
    // Light under colour v2 (it failed the same checks): the page, the borders and the blues only.
    expect(Object.keys(block(':root[data-colour="v2"][data-theme="light"]')).sort()).toEqual(
      ["border", "border-subtle", "brand", "brand-fill", "brand-fill-strong", "surface", "surface-inset"]);
    for (const k of ["up", "warn", "info", "ai", "chart-bg", "chart-up", "chart-down"]) {
      expect(cv2Dark[k], k).toEqual(dark[k]);
    }
    expect(cv2DarkCvd.down, "the colour-blind loss stays orange").toEqual(cvdDark.down);
    const before = css.split("/* Colour v2 (owner, 23 Oct")[0];
    const old = { dark: block(":root", before), light: block(':root[data-theme="light"]', before),
      cvdDark: block(':root[data-cvd="on"]', before), cvdLight: block(':root[data-theme="light"][data-cvd="on"]', before) };
    for (const name of NEW) {
      expect(old.dark[name], `--${name} is new`).toBeUndefined();
      expect(block(":root")[name], `--${name} dark`).toBeDefined();
      expect(block(':root[data-theme="light"]')[name], `--${name} light`).toBeDefined();
    }
    // No existing value changes in any theme or colour-blind variant.
    for (const [variant, values] of Object.entries(old)) {
      const now = { dark, light, cvdDark, cvdLight }[variant as "dark"]!;
      for (const [name, value] of Object.entries(values)) expect(now[name], `${variant} ${name}`).toEqual(value);
    }
  });

  it("every red / green token has a colour-blind value in both themes (blue / orange), and none leaks across themes", () => {
    const cvdD = block(':root[data-cvd="on"]');
    const cvdL = block(':root[data-theme="light"][data-cvd="on"]');
    for (const name of CVD) {
      expect(cvdD[name], `--${name} colour-blind dark`).toBeDefined();
      expect(cvdL[name], `--${name} colour-blind light`).toBeDefined();
    }
    // A token set only in the dark colour-blind block would leak its dark value into the light colour-blind theme
    // (`:root[data-cvd="on"]` matches there too), so every one of them has a light colour-blind value as well.
    for (const name of Object.keys(cvdD)) expect(cvdL[name], `--${name} colour-blind light`).toBeDefined();
    // Calls and puts read as loss / profit hues in every variant: the bar takes the up / down colour of its variant.
    for (const t of [dark, cvdDark]) { expect(t["oi-call"]).toEqual(t.down); expect(t["oi-put"]).toEqual(t.up); }
    // In the colour-blind themes the call side is orange-ish and the put side blue-ish (red > blue for calls, blue > red for puts).
    for (const t of [cvdDark, cvdLight]) {
      for (const k of ["oi-call", "down-tint", "soft-down"]) expect(t[k][0], k).toBeGreaterThan(t[k][2]);
      for (const k of ["oi-put", "up-tint", "soft-up"]) expect(t[k][2], k).toBeGreaterThan(t[k][0]);
    }
  });

  it("CV-3: the option chain has no side tints; in the money is one neutral step off the card, in every variant", () => {
    for (const name of ["chain-call", "chain-call-itm", "chain-put", "chain-put-itm"]) expect(css).not.toContain(`--${name}:`);
    for (const t of Object.values(ALL)) {
      const [card, itm] = [t["surface-1"], t["surface-2"]];
      // Neutral: no channel stands out from the others more than on the card itself (a grey / slate step, not a hue).
      const spread = (c: number[]) => Math.max(...c) - Math.min(...c);
      expect(spread(itm)).toBeLessThanOrEqual(spread(card) + 24);
      // One visible step: different from the card, but far less than a pressed / selected row.
      expect(contrast(itm, card)).toBeGreaterThan(1.04);
      expect(contrast(itm, card)).toBeLessThan(contrast(t["surface-3"], card) + 0.001);
      expect(distanceRgb(itm, card)).toBeGreaterThan(0);
    }
  });
});

function distanceRgb(a: number[], b: number[]): number {
  return Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]) / 441;
}
