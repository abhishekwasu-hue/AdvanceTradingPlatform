import { describe, expect, it } from "vitest";


describe("spotExchange (owner 3 Dec: the Terminal asked for NSE:SENSEX)", () => {
  it("reads SENSEX and BANKEX on BSE and every other symbol on NSE", async () => {
    const { spotExchange } = await import("./symbolUniverse");
    expect(spotExchange("SENSEX")).toBe("BSE");
    expect(spotExchange(" sensex ")).toBe("BSE");
    expect(spotExchange("BANKEX")).toBe("BSE");
    expect(spotExchange("BANKNIFTY")).toBe("NSE");
    expect(spotExchange("NIFTY")).toBe("NSE");
    expect(spotExchange(null)).toBe("NSE");
  });
});
