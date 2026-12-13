import { describe, expect, it } from "vitest";
import type { VisionPlanReply } from "../chart/visionPlanLayer";
import { planLines } from "./AmwVisionReadV2";

/** CP-AMW-AI (owner 13 Dec, "keep both"): the vision analyst's stored plan in the Copilot. Made-up neutral numbers only. */
const PLAN: VisionPlanReply = {
  on: true, reason: null, status: "NOT_REVIEWED", approved: false, created_at: "2030-01-07T10:05:00Z", mode: "FULL",
  areas: [{ plan: 1, side: "buyer", low: 1010, high: 1000 }, { plan: 2, side: "seller", low: 1100, high: 1110 }],
  invalidation: 990, deciding: 990, next: [{ plan: 1, price: 1080 }], plan_inval: [],
};
const BANNED = /\b(buy|buys|buying|sell|sells|selling|target|targets|stop[- ]?loss|SL|lots?)\b/i;

describe("the stored vision plan as lines", () => {
  it("shows areas as ranges (low first) with their side colour, one Invalid / Decides line, then Next", () => {
    const lines = planLines(PLAN);
    expect(lines.map((l) => l.label)).toEqual(["Buyer area", "Seller area", "Invalid / Decides", "Next"]);
    expect(lines[0].value).toMatch(/^1,000.*–.*1,010$/);
    expect(lines.map((l) => l.tone)).toEqual(["up", "down", "neutral", "neutral"]);
    for (const l of lines) expect(`${l.label} ${l.value}`).not.toMatch(BANNED);
  });
  it("keeps Invalid and Decides apart when they differ", () => {
    const labels = planLines({ ...PLAN, deciding: 1050 }).map((l) => l.label);
    expect(labels).toContain("Invalid");
    expect(labels).toContain("Decides");
  });
  it("has nothing to show without a plan", () => {
    expect(planLines(null)).toEqual([]);
    expect(planLines({ on: true, plan: null, reason: "No vision plan yet" })).toEqual([]);
    expect(planLines({ on: false, reason: "off" })).toEqual([]);
  });
});
