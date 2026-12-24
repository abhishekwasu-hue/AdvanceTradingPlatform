import { afterEach, describe, expect, it, vi } from "vitest";
import { getToken, tryRefresh } from "./client";

describe("tryRefresh (ADR-0028 17.3)", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("retries once at once after a network error, with the same request", async () => {
    const bodies: unknown[] = [];
    const fetchMock = vi.fn()
      .mockImplementationOnce(async (_u: string, init: RequestInit) => { bodies.push(init.body); throw new TypeError("network"); })
      .mockImplementationOnce(async (_u: string, init: RequestInit) => {
        bodies.push(init.body);
        return new Response(JSON.stringify({ access_token: "fresh", token_type: "bearer", expires_in: 900 }), { status: 200 });
      });
    vi.stubGlobal("fetch", fetchMock);
    expect(await tryRefresh()).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(bodies[0]).toBe(bodies[1]);
    expect(getToken()).toBe("fresh");
  });

  it("gives up after the second network error (no loop)", async () => {
    const fetchMock = vi.fn().mockRejectedValue(new TypeError("network"));
    vi.stubGlobal("fetch", fetchMock);
    expect(await tryRefresh()).toBe(false);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("does not retry an answer (a 401 is final)", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 401 }));
    vi.stubGlobal("fetch", fetchMock);
    expect(await tryRefresh()).toBe(false);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
