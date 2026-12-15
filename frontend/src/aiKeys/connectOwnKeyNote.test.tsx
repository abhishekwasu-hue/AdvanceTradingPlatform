import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import hostSource from "./ConnectAiHostV2.tsx?raw";
import ConnectOwnKeyNote, { CONNECT_OWN_KEY, isNoKeyCode } from "./ConnectOwnKeyNote";
import readerCards from "../chartReader/ReaderCardsV2.tsx?raw";
import lab from "../copilot/tabs/StrategyLabTab.tsx?raw";

/** Owner decision AI-KEY: with no own key every AI button says plainly "Connect your own AI key", one tap from Settings › AI. */
describe("Connect your own AI key", () => {
  it("shows the plain line and the link to Settings › AI", () => {
    const html = renderToStaticMarkup(<ConnectOwnKeyNote />);
    expect(html).toContain(CONNECT_OWN_KEY);
    expect(CONNECT_OWN_KEY).toBe("Connect your own AI key");
    expect(html).toContain('href="/settings/ai"');
    expect(html).toContain("Settings › AI");
  });

  it("knows both no-key codes and nothing else", () => {
    expect(isNoKeyCode("ai_not_connected")).toBe(true);
    expect(isNoKeyCode("not_connected")).toBe(true);
    expect(isNoKeyCode("ai_limit_reached")).toBe(false);
    expect(isNoKeyCode(null)).toBe(false);
  });

  it("is used by the Connect AI panel, the chart reader and the strategist", () => {
    expect(hostSource).toContain("CONNECT_OWN_KEY");
    expect(hostSource).toContain("SETTINGS_PATH.ai");
    expect(readerCards).toContain("isNoKeyCode(state.code)");
    expect(lab).toContain("uiV2 && result.ai_key && <ConnectOwnKeyNote />");
  });
});
