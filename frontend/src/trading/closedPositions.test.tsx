import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { CombinedExit } from "../fno/combinedExit";
import ClosedPositionsV2, { ClosedCardV2 } from "./ClosedPositionsV2";
import {
  NOT_RECORDED, PERIODS, cardTitle, clockText, fillSourceText, firedText, splitAddsUp, splitRows, stopMovedText, stopSetText, timeRows,
  type ClosedCard,
} from "./closedPositions";
import { combinedByLeg, combinedStopText, groupStop } from "./PositionsV2";

/** SLIP-ZERO item 1 / 4: the closed positions, one card per position. Made-up records only (no real account or id). */

const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/&ldquo;|&rdquo;/g, "\"").replace(/\s+/g, " ");

const leg = (over: Partial<ClosedCard["legs"][number]> = {}): ClosedCard["legs"][number] => ({
  trade_id: 1, symbol: "DEMO 25800 PE", direction: "SHORT", mode: "PAPER", quantity: 325, lot_size: 65, entry_price: 60.25, exit_price: 76.9,
  gross: -5411.25, charges: 96.06, pnl: -5507.31, exit_reason: "Combined stop-loss", entry_time: "2026-12-14T05:30:00+00:00",
  exit_time: "2026-12-14T06:34:53.956+00:00", sent_at: "2026-12-14T06:34:53.300+00:00", filled_at: "2026-12-14T06:34:53.956+00:00",
  fill_source: "ASK", reading: 76.85, bid: 76.8, ask: 76.9, own_slippage_pct: null, closed_before_fire: false, ...over,
});

/** A recorded combined exit (the engine's record since SLIP-ZERO): stop 2,500, crossed and fired on one tick. */
const RECORDED: ClosedCard = {
  key: "exit-9", kind: "combined", origin: "SX", mode: "PAPER", title: "Strategy exit", exit_reason: "Combined stop-loss", fired_kind: "SL",
  stop: { measure: "MTM_INR", set: 2500, in_force: -2500, trailed: false, target: null, check: "TOUCH", spot_symbol: null },
  fired_value: -2610, net_pnl: -2744.64, gross: -2640, charges: 104.64,
  slippage: { recorded: true, unit: "INR", stop: -2500, first_cross: -2610, fired: -2610, booked_gross: -2640, charges: 104.64, net: -2744.64,
    market: -110, software: 0, fill: -30, slippage: -140, fill_label: "fill model" },   // before charges (owner 24 Dec)
  times: { crossed: "2026-12-14T06:34:53.258+00:00", fired: "2026-12-14T06:34:53.258+00:00", crossed_pass: "tick", fired_pass: "tick", tick_age: 0.4,
    before: null, first_sent: "2026-12-14T06:34:53.300+00:00", last_sent: "2026-12-14T06:34:53.320+00:00", last_filled: "2026-12-14T06:34:53.992+00:00" },
  closed_at: "2026-12-14T06:34:53.992+00:00",
  legs: [leg(), leg({ trade_id: 2, symbol: "DEMO 25650 PE", direction: "LONG", entry_price: 25.35, exit_price: 32.1, gross: 2193.75, charges: 70.95,
    pnl: 2122.8, fill_source: "BID" })],
};

/** An exit fired before the record existed: what the row and the legs hold, nothing else. */
const OLD: ClosedCard = {
  ...RECORDED, key: "exit-3", fired_value: -3217.5, net_pnl: -3384.51,
  slippage: { recorded: false, unit: "INR", stop: -2500, first_cross: null, fired: -3217.5, booked_gross: -3217.5, charges: 167.01, net: -3384.51,
    market: null, software: null, fill: null, slippage: -717.5, fill_label: "fill model" },
  times: { crossed: null, fired: "2026-12-14T06:34:53.258+00:00", crossed_pass: null, fired_pass: null, tick_age: null, before: null,
    first_sent: null, last_sent: null, last_filled: "2026-12-14T06:34:53.992+00:00" },
  legs: RECORDED.legs.map((l) => ({ ...l, fill_source: null, sent_at: null })),
};

const SINGLE: ClosedCard = {
  ...OLD, key: "trade-5", kind: "single", origin: null, title: null, exit_reason: "Exit now", fired_kind: null, fired_value: null,
  stop: { measure: "PREMIUM", set: null, in_force: null, trailed: false, target: null, check: null, spot_symbol: null },
  slippage: { ...OLD.slippage, unit: null, stop: null, slippage: null },
  legs: [leg({ trade_id: 5, direction: "LONG", fill_source: null, sent_at: null })],
};

describe("Closed positions: the card's words and numbers", () => {
  it("names the card by its structure, never by a leg", () => {
    expect(cardTitle(RECORDED)).toBe("Strategy exit · 2 legs");
    expect(cardTitle(SINGLE)).toBe("DEMO 25800 PE");
  });

  it("the stop he set with its measure; a stored 0 or none is 'No stop', never 0.00", () => {
    expect(stopSetText(RECORDED)).toBe("Combined loss ₹2,500");
    expect(stopSetText(SINGLE)).toBe("No stop");
    expect(stopSetText({ stop: { ...SINGLE.stop, set: 0 } })).toBe("No stop");
    expect(stopSetText({ stop: { ...SINGLE.stop, set: 45 } })).toBe("Premium 45.00");
    expect(stopSetText({ stop: { ...RECORDED.stop, measure: "SPOT", set: 25800, spot_symbol: "NIFTY 50" } })).toBe("NIFTY 50 at 25,800.00");
    expect(stopMovedText(RECORDED)).toBeNull();
    expect(stopMovedText({ stop: { ...RECORDED.stop, trailed: true, in_force: -1200 } })).toBe("moved to −₹1,200");
  });

  it("the value it fired at, or 'Not recorded'", () => {
    expect(firedText(RECORDED)).toBe("−₹2,610.00");
    expect(firedText(SINGLE)).toBe(NOT_RECORDED);
  });

  it("the split adds up to realised before charges - set stop, the broker / market part on its own row", () => {
    const rows = splitRows(RECORDED.slippage);
    expect(rows.map((r) => r.value)).toEqual([-110, 0, -30]);              // owner 24 Dec: charges are not slippage
    expect(rows.map((r) => r.key)).not.toContain("charges");
    expect(splitAddsUp(RECORDED.slippage)).toBe(true);
    const live = splitRows({ ...RECORDED.slippage, fill_label: "broker / market" });
    expect(live[2].label).toBe("Broker / market (after the order reached the exchange)");
    expect(live[1].label).toContain("Software delay");                       // never mixed with the broker part
  });

  it("an older exit: the parts not stored are not recorded, the total is realised - set stop", () => {
    expect(splitRows(OLD.slippage).map((r) => r.value)).toEqual([null, null, null]);
    expect(splitAddsUp(OLD.slippage)).toBeNull();
    expect(timeRows(OLD.times).map((t) => t.at)).toEqual([NOT_RECORDED, NOT_RECORDED, "12:04:53.258", NOT_RECORDED, "12:04:53.992"]);
    expect(timeRows(OLD.times, "MTM_INR").map((t) => t.value)).toEqual([null, null, null, null, null]);   // nothing made up
  });

  it("times to the millisecond with the delay after the fire; the fill source in plain words", () => {
    const rows = timeRows(RECORDED.times);
    expect(rows.map((r) => r.label)[1]).toBe("First reading beyond the stop (live tick)");
    expect(rows[3].after).toBe("+0.04 s");
    expect(rows[4].after).toBe("+0.73 s");
    expect(clockText(null)).toBe(NOT_RECORDED);
    expect(fillSourceText(RECORDED.legs[0])).toBe("bought back at the ask");
    expect(fillSourceText({ fill_source: "LTP", own_slippage_pct: 1 })).toBe("last traded price + your slippage 1%");
    expect(fillSourceText({ fill_source: null, own_slippage_pct: null })).toBe(NOT_RECORDED);
  });
});

describe("Closed positions: the reading before the stop", () => {
  const JUMP: ClosedCard = {
    ...RECORDED,
    times: { ...RECORDED.times, before: "2026-12-14T06:34:52.158+00:00", before_value: -2480, crossed_value: -2610 },
  };

  it("comes first, with its time, how long before the fire, and the value it read; the jump to the next reading shows", () => {
    const rows = timeRows(JUMP.times, "MTM_INR");
    expect(rows.map((r) => r.key)).toEqual(["before", "crossed", "fired", "sent", "filled"]);
    expect(rows[0]).toMatchObject({ label: "Last reading before the stop", at: "12:04:52.158", after: "−1.10 s", value: "−₹2,480.00", reading: -2480 });
    expect(rows[1]).toMatchObject({ at: "12:04:53.258", value: "−₹2,610.00", reading: -2610 });
    expect(rows.slice(2).every((r) => r.value === null)).toBe(true);
  });

  it("a price measure reads as a price; a time without its value shows only the time", () => {
    expect(timeRows({ ...JUMP.times, before_value: 25812.5 }, "SPOT")[0].value).toBe("25,812.50");
    const noValue = timeRows({ ...JUMP.times, before_value: null }, "MTM_INR")[0];
    expect(noValue.at).toBe("12:04:52.158");
    expect(noValue.value).toBeNull();
  });

  it("is on the rendered card", () => {
    const t = text(renderToStaticMarkup(<ul><ClosedCardV2 card={JUMP} /></ul>));
    expect(t).toContain("Last reading before the stop");
    expect(t).toMatch(/2,480\.00 · 12:04:52\.158/);
  });
});

describe("Closed positions: the rendered card", () => {
  it("one card, both legs inside, net P&L, stop, fire and slippage; the split behind 'How this exit went'", () => {
    const html = renderToStaticMarkup(<ul><ClosedCardV2 card={RECORDED} /></ul>);
    const t = text(html);
    expect(html.match(/data-closed-card=/g)).toHaveLength(1);
    expect(html.match(/data-leg=/g)).toHaveLength(2);
    expect(t).toContain("Combined loss ₹2,500");
    expect(t).toContain("−₹2,610.00");
    expect(t).toContain("−₹2,744.64");
    expect(html).toMatch(/<details[^>]*data-exit-detail[\s\S]*data-part="software"[\s\S]*<\/details>/);
    expect(t).toContain("Total slippage");
    expect(html).not.toContain("data-not-recorded");
  });

  it("owner 23 Dec: the net is after charges - the card shows Gross and Charges beside it, and each leg's charges", () => {
    const html = renderToStaticMarkup(<ul><ClosedCardV2 card={RECORDED} /></ul>);
    expect(html).toContain("data-net-parts");
    const parts = text(html.slice(html.indexOf("data-net-parts"), html.indexOf("data-legs")));
    expect(parts).toContain("Gross");
    expect(parts).toContain("−₹2,640.00");
    expect(parts).toContain("Charges");
    expect(parts).toContain("−₹104.64");
    expect(html.match(/data-leg-charges/g)).toHaveLength(2);
    expect(text(html)).toContain("charges ₹70.95");
    const none = renderToStaticMarkup(<ul><ClosedCardV2 card={{ ...RECORDED, gross: null, charges: null }} /></ul>);
    expect(none).not.toContain("data-net-parts");
  });

  it("an older exit says what is not recorded and shows no made-up part", () => {
    const t = text(renderToStaticMarkup(<ul><ClosedCardV2 card={OLD} /></ul>));
    expect(t).toContain("This exit has no detailed record");
    expect(t).toContain("−₹717.50");
    expect(t.match(/Not recorded/g)?.length).toBeGreaterThanOrEqual(5);
  });

  it("a position without a stop reads 'No stop'", () => {
    expect(text(renderToStaticMarkup(<ul><ClosedCardV2 card={SINGLE} /></ul>))).toContain("Your stop No stop");
  });

  it("the filter: Today / This week / All, today first", () => {
    expect(PERIODS.map((p) => p.label)).toEqual(["Today", "This week", "All"]);
    const html = renderToStaticMarkup(<ClosedPositionsV2 on={false} />);
    expect(html).toContain("Closed today");
    expect(html).toMatch(/aria-pressed="true"[^>]*data-period="today"/);
  });
});

describe("Open positions: the combined stop shows as the combined value", () => {
  const x = (over: Partial<CombinedExit> = {}): CombinedExit => ({
    id: 4, origin: "SX", measure: "MTM_INR", sl_value: 2500, target_value: null, spot_symbol: null, check_mode: "TOUCH", timeframe_minutes: null,
    status: "ARMED", last_value: -900, distance: { sl: 1600, target: null }, version: 1, stop_now: -2500,
    legs: [{ trade_id: 11, symbol: "A", role: "SHORT" }, { trade_id: 12, symbol: "B", role: "LONG" }], words: "", stale: [], ...over,
  });
  it("each leg maps to the exit watching it; the group shows it once", () => {
    const map = combinedByLeg([x(), x({ id: 5, status: "DONE", legs: [{ trade_id: 13, symbol: "C", role: "SHORT" }] })]);
    expect([...map.keys()]).toEqual([11, 12]);
    expect(groupStop([{ id: 11 }, { id: 12 }], { combined: map })?.id).toBe(4);
    expect(groupStop([{ id: 11 }, { id: 13 }], { combined: map })).toBeNull();
    expect(combinedStopText(x())).toBe("Strategy exit: stop at −₹2,500");
    expect(combinedStopText(x({ origin: "CX", measure: "SPOT", sl_value: 25800, stop_now: 25800 }))).toBe("Combined exit: stop at 25,800.00");
    expect(combinedStopText(x({ sl_value: null, stop_now: null, target_value: 3000 }))).toBe("Strategy exit: target only");
  });
});
