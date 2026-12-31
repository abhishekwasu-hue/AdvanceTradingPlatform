import { afterEach, describe, expect, it, vi } from "vitest";
import { visionPlanApi } from "../chart/visionPlanLayer";
import { askVisionOnPress, isVisionSymbol, visionReadApi } from "./AmwVisionReadV2";

/** Owner 31 Dec: "Read this chart" also asks the owner's AI analyst for one FULL NIFTY read (report on Telegram). */
afterEach(() => vi.restoreAllMocks());

describe("Read this chart asks the AI analyst too", () => {
  it("queues ONE read for NIFTY when the server says on, and returns the queue's line with the Telegram note", async () => {
    vi.spyOn(visionPlanApi, "layer").mockResolvedValue({ on: true, plan: null, reason: null } as never);
    const read = vi.spyOn(visionReadApi, "read").mockResolvedValue({ ok: true, text: "FULL read queued - it takes a few minutes." });
    await expect(askVisionOnPress("NIFTY 50", true)).resolves.toMatch(/^FULL read queued.*Telegram\.$/);
    expect(read).toHaveBeenCalledTimes(1);
  });
  it("shows the queue's refusal without the Telegram note", async () => {
    vi.spyOn(visionPlanApi, "layer").mockResolvedValue({ on: true, plan: null, reason: null } as never);
    vi.spyOn(visionReadApi, "read").mockResolvedValue({ ok: false, text: "A FULL read is already queued." });
    await expect(askVisionOnPress("NIFTY", true)).resolves.toBe("A FULL read is already queued.");
  });
  it("asks nothing for another symbol, with the flag off, or when the server says off (not the owner)", async () => {
    const layer = vi.spyOn(visionPlanApi, "layer").mockResolvedValue({ on: false, reason: "off" } as never);
    const read = vi.spyOn(visionReadApi, "read").mockResolvedValue({ ok: true, text: "x" });
    await expect(askVisionOnPress("RELIANCE", true)).resolves.toBeNull();
    await expect(askVisionOnPress("NIFTY", false)).resolves.toBeNull();
    expect(layer).not.toHaveBeenCalled();
    await expect(askVisionOnPress("NIFTY", true)).resolves.toBeNull();
    expect(read).not.toHaveBeenCalled();
    expect(isVisionSymbol(" nifty50 ")).toBe(true);
  });
});
