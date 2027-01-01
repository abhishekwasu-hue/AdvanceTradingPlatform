import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("../api/client", () => ({ request: vi.fn() }));

import { VisionEngineForm } from "./VisionEngineCardV2";
import { engineChanges, engineFormOf, type VisionEngine } from "./model";

const S: VisionEngine = { vision_backend: "api", cc_model: "opus", cc_max_turns: 40, cc_time_limit_min: 15, cc_keep_days: 14, preopen_gap_points: 0 };

describe("Analysis engine card (AMW-CC)", () => {
  it("shows the three choices, today's engine chosen, and the limits under Advanced", () => {
    const html = renderToStaticMarkup(<VisionEngineForm card={{ available: true, settings: S, can_edit: true }} onSaved={() => {}} />);
    expect(html).toContain('data-card="amw-vision-engine"');
    expect(html).toContain("Claude Code (my Claude plan)");
    expect(html).toContain("Built-in reader only");
    expect(html).toMatch(/aria-checked="true"[^>]*>API key/);
    expect(html).toMatch(/data-details="amw-bot.vision-engine"[\s\S]*Advanced[\s\S]*Time limit \(min\)/);
    expect(html).not.toMatch(/claude_code|run_as|bridge|sudo|\/var\/|amwcc/);       // no developer text
  });

  it("shows the pre-open gap setting under Advanced and sends it when changed (AMW-SCN S2)", () => {
    const html = renderToStaticMarkup(<VisionEngineForm card={{ available: true, settings: S, can_edit: true }} onSaved={() => {}} />);
    expect(html).toMatch(/data-details="amw-bot.vision-engine"[\s\S]*Pre-open gap \(points\)/);
    expect(html).toContain("0 = the distance from the previous close to the nearest plan level.");
    expect(engineChanges({ ...engineFormOf(S), preopen_gap_points: "80" }, S)).toEqual({ preopen_gap_points: "80" });
  });

  it("sends only the changed values", () => {
    const f = engineFormOf(S);
    expect(engineChanges(f, S)).toEqual({});
    expect(engineChanges({ ...f, vision_backend: "claude_code", cc_time_limit_min: " 20 " }, S))
      .toEqual({ vision_backend: "claude_code", cc_time_limit_min: "20" });
  });
});
