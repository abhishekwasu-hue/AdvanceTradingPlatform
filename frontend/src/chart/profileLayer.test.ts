import { describe, expect, it } from "vitest";
import { menuGroups } from "./indicatorsModel";
import { PROFILE_MAX_WIDTH, priceBinnedProfile, profileLayerData, profileNote, profileShapes } from "./profileLayer";
import type { ChartBar } from "./timeframes";

const bar = (low: number, high: number, volume: number, oi?: number | null): ChartBar =>
  ({ timestamp: "2026-03-02T09:15:00+05:30", open: low, high, low, close: high, volume, oi });

describe("VP-OI volume / OI profile (ported from the Trade chart)", () => {
  it("spreads each candle's value evenly over the bins its range touches; the largest bin is marked", () => {
    // range 100-110 in 10 bins of 1: the first candle touches bins 0-1, the second bins 5-9 (110 falls in the last bin)
    const p = priceBinnedProfile([bar(100, 101.5, 20), bar(105, 110, 50)], "volume", 10);
    expect(p.map((b) => [b.low, b.high, b.value])).toEqual([[100, 101, 10], [101, 102, 10], [105, 106, 10], [106, 107, 10], [107, 108, 10], [108, 109, 10], [109, 110, 10]]);
    expect(p.filter((b) => b.top).length).toBe(7);                      // equal values: every one is the largest
    const q = priceBinnedProfile([bar(100, 110, 100), bar(100, 100.5, 30)], "volume", 10);
    expect(q.find((b) => b.top)).toMatchObject({ low: 100, value: 40 });
    expect(q.filter((b) => b.top)).toHaveLength(1);
  });

  it("reads the open interest field for the OI profile and draws nothing without one", () => {
    expect(priceBinnedProfile([bar(100, 110, 5, 1000)], "oi", 2).map((b) => b.value)).toEqual([500, 500]);
    expect(priceBinnedProfile([bar(100, 110, 5), bar(100, 110, 5, null)], "oi")).toEqual([]);
    expect(priceBinnedProfile([bar(100, 100, 5, 7)], "oi")).toEqual([]);      // no range: nothing to cut
    expect(priceBinnedProfile([], "volume")).toEqual([]);
  });

  it("paints volume from the left edge and OI from the right, the longest bar a quarter of the pane", () => {
    const p = priceBinnedProfile([bar(100, 110, 100), bar(100, 100.5, 30)], "volume", 10);
    const c = { width: 400, height: 300, x: () => 0, y: (price: number) => 300 - (price - 100) * 30 };
    const colors = { bar: "rgb(0 0 255 / 0.28)", top: "rgb(255 0 0 / 0.6)" };
    const left = profileShapes(p, "left", colors, c);
    expect(left).toHaveLength(10);
    const widest = left.find((s) => s.type === "rect" && s.fill === colors.top);
    expect(widest).toMatchObject({ x: 0, w: 400 * PROFILE_MAX_WIDTH });
    const right = profileShapes(p, "right", colors, c);
    expect(right.every((s) => s.type === "rect" && Math.abs(s.x + s.w - 400) < 1e-9)).toBe(true);
    expect(profileLayerData([], "left", colors)).toBeNull();
  });

  it("says in plain words when a profile that is on has nothing to draw", () => {
    const some = priceBinnedProfile([bar(100, 110, 5)], "volume");
    expect(profileNote(true, true, some, [], true)).toBe("OI profile: no open interest on these bars.");
    expect(profileNote(true, false, [], [], true)).toBe("Volume profile: no volume on these bars.");
    expect(profileNote(true, true, [], [], false)).toBeNull();          // nothing loaded yet
    expect(profileNote(false, false, [], [], true)).toBeNull();
  });

  it("both profiles are listed under Layers while ui_v2 is on, and only then", () => {
    const ids = (on: boolean) => menuGroups("", (f) => f === "ui_v2" && on).flatMap((g) => g.items.map((i) => i.id));
    expect(ids(true)).toEqual(expect.arrayContaining(["volume_profile", "oi_profile"]));
    expect(ids(false)).not.toContain("oi_profile");
    expect(menuGroups("open interest", () => true).flatMap((g) => g.items.map((i) => i.id))).toContain("oi_profile");
  });
});
