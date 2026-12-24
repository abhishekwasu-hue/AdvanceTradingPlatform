import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// ADR-0028 B1: the app's refresh path (the web path is covered by refreshRetry.test.ts).
vi.mock("../native/platform", () => ({ isNativeApp: () => true }));

import { NATIVE_SIGNIN_OFF_EVENT, clearToken, getToken, setToken, tryRefresh } from "./client";
import { apiErrorFrom } from "./errors";

const ok = (access: string, refresh: string) =>
  new Response(JSON.stringify({ access_token: access, token_type: "bearer", refresh_token: refresh }), { status: 200 });

describe("app refresh (ADR-0028 B1)", () => {
  beforeEach(() => { clearToken(); vi.stubGlobal("window", new EventTarget()); });
  afterEach(() => vi.unstubAllGlobals());

  it("sends the token in the body, never cookies, and keeps the rotated one", async () => {
    const calls: RequestInit[] = [];
    vi.stubGlobal("fetch", vi.fn(async (_u: string, init: RequestInit) => { calls.push(init); return ok("a2", "r2"); }));
    setToken("a1", "r1");
    expect(await tryRefresh()).toBe(true);
    expect(calls[0].credentials).toBe("omit");
    expect(JSON.parse(String(calls[0].body))).toEqual({ refresh_token: "r1" });
    expect(getToken()).toBe("a2");
    await tryRefresh();
    expect(JSON.parse(String(calls[1].body))).toEqual({ refresh_token: "r2" });
  });

  it("asks for sign-in when the app has no token (a restarted app)", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    expect(await tryRefresh()).toBe(false);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("keeps the token on the switched-off 403 and says so", async () => {
    const seen = vi.fn();
    window.addEventListener(NATIVE_SIGNIN_OFF_EVENT, seen);
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "native_app_signin_disabled" }), { status: 403 }))
      .mockResolvedValueOnce(ok("a3", "r3"));
    vi.stubGlobal("fetch", fetchMock);
    setToken("a1", "r1");
    expect(await tryRefresh()).toBe(false);
    expect(seen).toHaveBeenCalledTimes(1);
    expect(await tryRefresh()).toBe(true);                       // the same token works once it is back on
    expect(JSON.parse(String((fetchMock.mock.calls[1][1] as RequestInit).body))).toEqual({ refresh_token: "r1" });
    window.removeEventListener(NATIVE_SIGNIN_OFF_EVENT, seen);
  });

  it("drops the token on a 401 and retries once on a network error", async () => {
    const fetchMock = vi.fn().mockRejectedValueOnce(new TypeError("network")).mockResolvedValueOnce(new Response("{}", { status: 401 }));
    vi.stubGlobal("fetch", fetchMock);
    setToken("a1", "r1");
    expect(await tryRefresh()).toBe(false);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(getToken()).toBeNull();
    expect(await tryRefresh()).toBe(false);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("turns the two app refusals into plain sentences", async () => {
    const off = await apiErrorFrom(new Response(JSON.stringify({ detail: "native_app_signin_disabled" }), { status: 403 }));
    expect(off.message).toMatch(/switched off for your organisation/);
    const web = await apiErrorFrom(new Response(JSON.stringify({ detail: "finish_on_web" }), { status: 403 }));
    expect(web.message).toMatch(/^Finish this on the website/);
  });
});
