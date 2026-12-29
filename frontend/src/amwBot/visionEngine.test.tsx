import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("../api/client", () => ({ request: vi.fn() }));

import { VisionEngineForm } from "./VisionEngineCardV2";
import { engineChanges, engineFormOf, type VisionEngine } from "./model";

const S: VisionEngine = { vision_backend: "api", cc_model: "opus", cc_max_turns: 40, cc_time_limit_min: 15, cc_keep_days: 14 };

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

  it("sends only the changed values", () => {
    const f = engineFormOf(S);
    expect(engineChanges(f, S)).toEqual({});
    expect(engineChanges({ ...f, vision_backend: "claude_code", cc_time_limit_min: " 20 " }, S))
      .toEqual({ vision_backend: "claude_code", cc_time_limit_min: "20" });
  });
});
