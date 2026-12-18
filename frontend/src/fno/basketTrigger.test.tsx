import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("../ui/useFeatures", () => ({ useFeatures: () => ({ on: () => true, loaded: true }) }));

import { ArmedTriggersV2 } from "./BasketTriggerV2";
import {
  AT_ONCE_TEXT, changeDraftOf, changeMissing, changeRequest, defaultKind, defaultValidUntil, distanceOf, distanceTone, emptyDraft, firesAtOnce, triggerLine, levelFromLtp, triggerMissing, triggerRequest,
  type BasketTriggerView, type TriggerDraft,
} from "./basketTrigger";
import type { BasketLegAsk } from "./api";

const SENSEX_LEGS: BasketLegAsk[] = [
  { underlying: "SENSEX", expiry: "2026-12-24", strike: 84000, right: "CE", side: "SELL", lots: 1, price: 120, stop_loss: null, iv: null },
  { underlying: "SENSEX", expiry: "2026-12-24", strike: 84500, right: "CE", side: "BUY", lots: 1, price: 60, stop_loss: null, iv: null },
];
const NOW = Date.parse("2026-12-17T05:00:00Z");   // 10:30 IST, a Thursday
const draft = (patch: Partial<TriggerDraft> = {}): TriggerDraft => ({
  underlying: "NIFTY", kind: "CROSS_ABOVE", level: "25000", validUntil: "2026-12-17T15:30", approval: "AUTO", ...patch,
});

describe("BSK-TRIG model", () => {
  it("crosses never fires at once; greater / less than fires at once only when it already holds", () => {
    expect(firesAtOnce("CROSS_ABOVE", 25000, 25100)).toBe(false);
    expect(firesAtOnce("CROSS_BELOW", 25000, 24900)).toBe(false);
    expect(firesAtOnce("GT", 25000, 25100)).toBe(true);
    expect(firesAtOnce("GT", 25000, 24900)).toBe(false);
    expect(firesAtOnce("LT", 25000, 24900)).toBe(true);
    expect(firesAtOnce("LT", 25000, null)).toBe(false);
    expect(AT_ONCE_TEXT).toMatch(/fires at once/);
  });

  it("builds the payload: PAPER, the condition, and the legs exactly as the basket holds them", () => {
    const body = triggerRequest(draft(), { name: "Bear call", legs: SENSEX_LEGS, product: "NRML", exits: null }, "ref-1");
    expect(body).toEqual({
      client_ref: "ref-1", underlying: "NIFTY", condition: { kind: "CROSS_ABOVE", level: 25000 },
      action: { type: "BASKET", basket_name: "Bear call", legs: SENSEX_LEGS, product: "NRML", exits: null },
      mode: "PAPER", valid_until: "2026-12-17T10:00:00.000Z", approval: "AUTO",
    });
  });

  it("a NIFTY trigger with SENSEX legs is allowed: nothing missing, nothing warned, legs untouched", () => {
    const d = draft({ underlying: "NIFTY" });
    expect(triggerMissing(d, SENSEX_LEGS.length, "NRML", NOW)).toEqual([]);
    const body = triggerRequest(d, { name: "X", legs: SENSEX_LEGS, product: "MIS", exits: null }, "r") as { underlying: string; action: { legs: BasketLegAsk[] } };
    expect(body.underlying).toBe("NIFTY");
    expect(body.action.legs.map((l) => l.underlying)).toEqual(["SENSEX", "SENSEX"]);
    // pre-selected from the legs, but every index stays selectable
    expect(emptyDraft(SENSEX_LEGS, NOW).underlying).toBe("SENSEX");
  });

  it("names every missing field and asks for a validity ahead", () => {
    expect(triggerMissing({ underlying: null, kind: null, level: "", validUntil: "", approval: null }, 0, null, NOW))
      .toEqual(["A leg", "Index", "Condition", "Level", "Valid until", "Fire by itself or ask me first", "Product"]);
    expect(triggerMissing(draft({ validUntil: "2026-12-17T09:00" }), 1, "NRML", NOW)).toEqual(["Valid until (a time ahead)"]);
    expect(triggerMissing(draft({ level: "-5" }), 1, "NRML", NOW)).toEqual(["Level"]);
  });

  it("valid until defaults to today's close, else the next weekday's", () => {
    expect(defaultValidUntil(NOW)).toBe("2026-12-17T15:30");
    expect(defaultValidUntil(Date.parse("2026-12-18T11:00:00Z"))).toBe("2026-12-21T15:30");   // Friday 16:30 IST -> Monday
  });

  it("the list line names the trigger index and the legs' index", () => {
    expect(triggerLine({ underlying: "NIFTY", condition: { kind: "CROSS_ABOVE", level: 25000 }, action: { type: "BASKET", basket_name: "Bear call", legs: SENSEX_LEGS } }))
      .toBe("NIFTY 50 crosses above 25,000 -> Bear call (SENSEX legs)");
    expect(distanceTone(distanceOf(25100, 25000))).toBe("up");
    expect(distanceTone(distanceOf(24900, 25000))).toBe("down");
    expect(distanceOf(null, 25000)).toBeNull();
  });
});

describe("Armed triggers list", () => {
  const item = (patch: Partial<BasketTriggerView> = {}): BasketTriggerView => ({
    id: 7, underlying: "NIFTY", status: "ARMED", condition: { kind: "CROSS_ABOVE", level: 25000 },
    action: { type: "BASKET", basket_name: "Bear call", legs: SENSEX_LEGS }, mode: "PAPER", last_price: 24950, feed_state: "live",
    valid_until: "2026-12-17T10:00:00Z", ...patch,
  });

  it("renders the line, live price, distance (red below the level), chips and actions", () => {
    const html = renderToStaticMarkup(<ArmedTriggersV2 items={[item()]} ticks={{ NIFTY: { symbol: "NIFTY 50", exchange: "NSE", ltp: 24980, ts: "" } }} onAct={() => undefined} />);
    expect(html).toContain("NIFTY 50 crosses above 25,000 -&gt; Bear call (SENSEX legs)");
    expect(html).toContain("24,980");
    expect(html).toMatch(/data-trigger-distance="true" class="[^"]*text-down/);
    expect(html).toContain("Waiting");
    expect(html).toContain(">Live<");
    expect(html).toContain("trigger-pause-7");
    expect(html).toContain("trigger-cancel-7");
  });

  it("shows Delayed when the server's feed is delayed, the result line after a fire, and no actions once done", () => {
    const html = renderToStaticMarkup(<ArmedTriggersV2 items={[item({ status: "DONE", feed_state: "delayed", result_words: "Placed 2 of 2 legs (PAPER)." })]} ticks={{}} onAct={() => undefined} />);
    expect(html).toContain(">Delayed<");
    expect(html).toContain("Placed 2 of 2 legs (PAPER).");
    expect(html).not.toContain("trigger-pause-7");
    expect(renderToStaticMarkup(<ArmedTriggersV2 items={[]} ticks={{}} onAct={() => undefined} />)).toBe("");
  });
});

describe("BSK-CHG: Change on a saved trigger", () => {
  const item = (patch: Partial<BasketTriggerView> = {}): BasketTriggerView => ({
    id: 9, underlying: "NIFTY", status: "ARMED", condition: { kind: "CROSS_ABOVE", level: 25000 },
    action: { type: "BASKET", basket_name: "Bear call", legs: SENSEX_LEGS }, mode: "PAPER", last_price: 24950, feed_state: "live",
    valid_until: "2026-12-17T10:00:00Z", ...patch,
  });
  const change = async () => true;

  it("offers Change on armed and paused triggers only", () => {
    expect(renderToStaticMarkup(<ArmedTriggersV2 items={[item()]} ticks={{}} onAct={() => undefined} onChange={change} />)).toContain("trigger-change-9");
    expect(renderToStaticMarkup(<ArmedTriggersV2 items={[item({ status: "PAUSED" })]} ticks={{}} onAct={() => undefined} onChange={change} />)).toContain("trigger-change-9");
    expect(renderToStaticMarkup(<ArmedTriggersV2 items={[item({ status: "DONE" })]} ticks={{}} onAct={() => undefined} onChange={change} />)).not.toContain("trigger-change-9");
  });

  it("the change form opens with the saved index, condition and level", () => {
    const html = renderToStaticMarkup(<ArmedTriggersV2 items={[item()]} ticks={{}} onAct={() => undefined} onChange={change} editing={9} />);
    expect(html).toContain('data-trigger-change="9"');
    expect(html).toMatch(/aria-pressed="true"[^>]*data-testid="change-index-NIFTY"/);
    expect(html).toContain('value="25000"');
    expect(html).toContain("Save change");
    expect(html).not.toContain("trigger-change-9");          // the buttons give way to the form
  });

  it("builds the PATCH body (index, condition, level only) and says what is missing", () => {
    const d = changeDraftOf(item());
    expect(d).toEqual({ underlying: "NIFTY", kind: "CROSS_ABOVE", level: "25000" });
    expect(changeRequest({ ...d, underlying: "SENSEX", kind: "LT", level: "81000" }))
      .toEqual({ underlying: "SENSEX", condition: { kind: "LT", level: 81000 } });
    expect(changeMissing({ underlying: null, kind: null, level: "x" })).toEqual(["Index", "Condition", "Level"]);
    expect(changeMissing(d)).toEqual([]);
  });
});

describe("BSK-DEF: trigger defaults (owner 18 Dec)", () => {
  const leg = (right: "CE" | "PE", side: "BUY" | "SELL", strike: number): BasketLegAsk =>
    ({ underlying: "NIFTY", expiry: "2026-12-24", strike, right, side, lots: 5, price: 50, stop_loss: null, iv: null });

  it("a bear call spread starts crosses above, a bull put spread crosses below, anything else empty", () => {
    expect(defaultKind([leg("CE", "SELL", 25700), leg("CE", "BUY", 25850)])).toBe("CROSS_ABOVE");
    expect(defaultKind([leg("PE", "SELL", 25600), leg("PE", "BUY", 25450)])).toBe("CROSS_BELOW");
    expect(defaultKind([leg("CE", "BUY", 25700), leg("CE", "SELL", 25850)])).toBeNull();      // bull call (a debit spread)
    expect(defaultKind([leg("CE", "SELL", 25700), leg("PE", "SELL", 25600)])).toBeNull();     // a strangle
    expect(defaultKind([leg("CE", "SELL", 25700)])).toBeNull();
    expect(emptyDraft([leg("CE", "SELL", 25700), leg("CE", "BUY", 25850)], NOW).kind).toBe("CROSS_ABOVE");
    expect(emptyDraft([], NOW).approval).toBe("AUTO");                         // owner: fire by itself by default
  });

  it("the level starts at the index's last price, a whole point", () => {
    expect(levelFromLtp(25660.25)).toBe("25660");
    expect(levelFromLtp(25660.75)).toBe("25661");
    expect(levelFromLtp(null)).toBe("");
    expect(levelFromLtp(0)).toBe("");
  });
});
