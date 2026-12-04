import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import panelsSource from "../terminal/PanelsV2.tsx?raw";

/** Owner 4 Dec ("Terminal chart var pan AMW dakhav"): the Terminal's chart carries the Charts page's AMW A1 layer - on by
 * default where the bot is on (flag amw_a1_bot), a toolbar toggle and the AMW A1 bar under the chart; nothing elsewhere. */
vi.mock("lightweight-charts", () => import("./lightweightFake.fixture"));
const { default: EmbeddedChartV2 } = await import("./EmbeddedChartV2");
const { ChartPanelV2 } = await import("../terminal/PanelsV2");
const { AuthProvider } = await import("../auth/AuthContext");
const { FeaturesProvider } = await import("../ui/useFeatures");

const render = (node: React.ReactNode, flags: Record<string, boolean>) => renderToStaticMarkup(
  <FeaturesProvider userKey={1} value={flags}><AuthProvider><MemoryRouter>{node}</MemoryRouter></AuthProvider></FeaturesProvider>);

describe("the AMW A1 layer on the Terminal chart", () => {
  it("the Terminal's chart panel asks for it", () => {
    expect(panelsSource).toMatch(/<EmbeddedChartV2 [^>]*\bamw\b/);
  });

  it("with the bot on: the toggle (pressed) and the AMW A1 bar under the chart", () => {
    const html = render(<ChartPanelV2 symbol="NIFTY" />, { amw_a1_bot: true });
    expect(html).toContain('data-testid="amw-a1-button"');
    expect(html).toContain('data-testid="amw-bar"');
  });

  it("with the bot off, or on a chart that does not ask for it: nothing of it", () => {
    const off = render(<ChartPanelV2 symbol="NIFTY" />, { amw_a1_bot: false });
    expect(off).not.toContain("amw-a1-button");
    expect(off).not.toContain('data-testid="amw-bar"');
    const other = render(<EmbeddedChartV2 symbol="NIFTY" />, { amw_a1_bot: true });
    expect(other).not.toContain("amw-a1-button");
    expect(other).not.toContain('data-testid="amw-bar"');
  });
});
