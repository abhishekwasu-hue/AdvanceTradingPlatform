import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { AmwReply } from "../chart/amwLayer";
import type { AmwReading } from "../chart/amwReading";
import AmwA1CardV2, { AMW_NOTHING, amwSymbol, rowOf, sortTimeframes } from "./AmwA1CardV2";

/** CP-AMW (owner 13 Dec): AMW A1 in the Copilot chart reader. Made-up neutral numbers only. */
const READING: AmwReading = {
  status: "PRIMARY", trend: "down", larger: { pattern: "zigzag", direction: "down", timeframe: "1h" },
  wave: { label: "C", state: "forming", pattern: "zigzag", b_pct: 84.4 },
  labels: [{ at: "2026-01-02T04:00:00Z", price: 1010, label: "A", degree: 0 }],
  invalidation: 1023.4, next: [941.2, 938.7], deciding_level: null, alternate: null, reasons: [],
  key_highs: [], key_lows: [], context: null, pending: "close beyond the deciding level",
  area: { side: "supply", low: 1008, high: 1012 },
};
const reply = (over: Partial<AmwReply> = {}): AmwReply => ({
  on: true, reason: null, timeframe: "1h", as_of: "2026-01-02T05:00:00Z", rsi_period: null, timeframes: ["1h"], drawables: [],
  reading: READING, ...over,
});
const BANNED = /\b(buy|buys|buying|sell|sells|selling|target|targets|stop[- ]?loss|SL|lots?)\b/i;

describe("the symbol and the timeframes", () => {
  it("names the reader's index the way the Charts page does", () => {
    expect(amwSymbol(" nifty 50 ")).toBe("NIFTY");
    expect(amwSymbol("NIFTY BANK")).toBe("BANKNIFTY");
    expect(amwSymbol("reliance")).toBe("RELIANCE");
  });
  it("reads the larger timeframe first", () => {
    expect(sortTimeframes(["5m", "1d", "15m", "1h"])).toEqual(["1d", "1h", "15m", "5m"]);
  });
});

describe("one timeframe's row", () => {
  it("is the reading's one-line strip, in structure words", () => {
    const row = rowOf("1h", reply(), false);
    expect(row.kind).toBe("read");
    if (row.kind !== "read") return;
    expect(row.strip.text).toContain("Trend down");
    expect(row.strip.text).toContain("Wave C forming (B 84%)");
    expect(row.strip.text).toContain("Invalid 1,023.4");
    expect(row.strip.text).toContain("Next 941.2-938.7");
    expect(row.strip.text).not.toMatch(BANNED);
  });
  it("names a disagreement of the larger waves and the price structure (G0 round 7 F4)", () => {
    const row = rowOf("1h", reply({ reading: { ...READING, status: "AMBIGUOUS", reasons: ["trend_disagree"], deciding_level: 1004.6,
      alternate: { pattern: "flat", b_pct: 96 } } }), false);
    expect(row.kind === "read" && row.strip.details[0]).toBe("Larger wave structure and price structure differ");
    expect(row.kind === "read" && row.strip.text).toContain("AMBIGUOUS");
  });
  it("says the server's plain reason when there is no reading", () => {
    expect(rowOf("5m", reply({ on: false, reading: null, reason: "AMW A1 is off for your organisation." }), false))
      .toEqual({ tf: "5m", kind: "said", text: "AMW A1 is off for your organisation." });
    expect(rowOf("5m", reply({ reading: null }), false)).toEqual({ tf: "5m", kind: "said", text: AMW_NOTHING });
  });
});

describe("AMW-CHECK on the reader card", () => {
  it("carries the checklist and plan B, guarded", () => {
    const reading: AmwReading = { ...READING, checklist: [{ id: "C14", state: "fail", text: "sell here" }],
      plan_b: { setup: "S6", side: "up", state: "READY", trigger: null, invalidation: null, projections: [], missing: [] } };
    const row = rowOf("1h", reply({ reading }), false);
    if (row.kind !== "read") throw new Error("no row");
    expect(row.strip.check?.summary).toBe("Checklist: 0 of 1 pass");
    expect(row.strip.check?.items[0].text).not.toMatch(BANNED);
    expect(row.strip.planB).toBe("Counter-trend (book setup S6): READY");
  });
});

describe("the card", () => {
  it("shows nothing while AMW A1 is off for the organisation (the Charts layer's rule)", () => {
    expect(renderToStaticMarkup(<AmwA1CardV2 symbol="NIFTY" lake on={false} />)).toBe("");
  });
});
