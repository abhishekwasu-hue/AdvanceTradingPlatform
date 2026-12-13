import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("../api/client", () => ({ request: vi.fn() }));

import { VisionAutoForm } from "./VisionAutoCardV2";
import { visionChanges, visionFormOf, type VisionAuto } from "./model";

const S: VisionAuto = { on: true, mode: "PAPER", credit_slippage_pct: 20, expiry_cutoff: "14:00", exit_on_void: true,
  premium_stop_pct: null, premium_target_pct: null, exit_plan: "T1_HALF", profit_cap_pct: 90 };
const RULE = "Vision mode PAPER: a CHECK TRADE_NOW is entered automatically. Vision mode LIVE: entered automatically only on a plan you APPROVED.";

describe("Vision auto-trade settings card (AT-Q6)", () => {
  it("shows Vision mode, the account switch as not used, auto entry and the rule text", () => {
    const html = renderToStaticMarkup(<VisionAutoForm card={{ available: true, settings: S, rule: RULE, account_live_on: true, can_edit: true }} onSaved={() => {}} />);
    expect(html).toContain('data-card="amw-vision-auto"');
    expect(html).toContain("Account LIVE switch");
    expect(html).toContain("not used here");
    expect(html).toContain(RULE);
    expect(html).toMatch(/data-stat="vision-mode".*Paper/s);
    expect(html).toContain("Live asks for your authenticator code.");
    expect(html).toContain("T1 half, rest T2");
    expect(html).toContain("Full exit at (% of credit)");
    expect(html).toMatch(/aria-checked="true"[^>]*>T1 half, rest T2/);
    expect(html).not.toMatch(/\bbuy\b|\bsell\b|target price|stop-loss/i);
  });

  it("sends only the changed values; an empty premium field is off (null)", () => {
    const f = visionFormOf({ ...S, premium_stop_pct: 150 });
    expect(f.premium_stop_pct).toBe("150");
    expect(visionChanges(f, { ...S, premium_stop_pct: 150 })).toEqual({});
    expect(visionChanges({ ...f, premium_stop_pct: "", mode: "LIVE", credit_slippage_pct: " 15 " }, { ...S, premium_stop_pct: 150 }))
      .toEqual({ premium_stop_pct: null, mode: "LIVE", credit_slippage_pct: "15" });
  });
});
