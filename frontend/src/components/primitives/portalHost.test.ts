import { afterEach, describe, expect, it } from "vitest";
import dialogSource from "./Dialog.tsx?raw";
import selectSource from "./Select.tsx?raw";
import { portalHost } from "./portalHost";

const g = globalThis as Record<string, unknown>;

describe("CHART-FS (owner 16 Dec): panels open inside the browser's own full screen", () => {
  afterEach(() => { delete g.document; delete g.HTMLElement; });

  it("the host is the full-screen element while there is one, else the page (undefined)", () => {
    expect(portalHost()).toBeUndefined();                              // no page (server render)
    class FakeElement {}
    g.HTMLElement = FakeElement;
    g.document = { fullscreenElement: null };
    expect(portalHost()).toBeUndefined();                              // not in full screen
    const el = new FakeElement();
    g.document = { fullscreenElement: el };
    expect(portalHost()).toBe(el);
  });

  it("Dialog and Select open in that host", () => {
    expect(dialogSource).toContain("<RD.Portal container={portalHost()}>");
    expect(selectSource).toContain("<RS.Portal container={portalHost()}>");
  });
});
