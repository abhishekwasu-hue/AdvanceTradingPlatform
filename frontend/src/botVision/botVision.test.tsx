import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import type { Deployment } from "../types";
import { BotsViewV2 } from "../terminal/PanelsV2";
import { callWords } from "../signals/language";
import { CHART_TF, drawablesToReading, drawnSummary, type Drawables } from "./botVision";
import { VisionButtonV2 } from "./BotVisionV2";

const D: Drawables = {
  bot: { id: 7, name: "Opening Range Breakout", strategy_id: "orb_15m_5m", symbol: "RELIANCE", exchange: "NSE", timeframe: "5m", mode: "PAPER", status: "ACTIVE" },
  available: true, reason: null, source: "walk",
  markers: [
    { t: "2026-12-01T04:00:00+00:00", price: 2900, kind: "entry", side: "long", text: "Entry" },
    { t: "2026-12-01T05:00:00+00:00", price: 2950, kind: "exit", side: "long", text: "Exit: target hit" },
    { t: "2026-12-01T06:00:00+00:00", price: 2960, kind: "entry", side: "short", text: "Entry" },
  ],
  levels: [{ price: 2960, kind: "entry", text: "Entry" }, { price: 2990, kind: "stop", text: "Your stop" },
    { price: 2900, kind: "target", text: "Your target" }, { price: 70, kind: "level", text: "RSI 70", pane: "rsi" }],
  zones: [{ text: "Buyer area", low: 2880, high: 2870 }],
  position: { side: "short", entry: 2960, stop: 2990, target: 2900 }, last_signal: null, as_of: "2026-12-01T06:05:00+00:00",
};

const bot = (id: number) => ({ id, strategy_id: "orb_15m_5m", symbol: "NIFTY 50", instrument_kind: "OPTION", holding: "INTRADAY",
  mode: "PAPER", status: "ACTIVE", pause_reason: null, last_signal_at: null, last_evaluated_at: null, last_error: null, open_positions: 0 }) as unknown as Deployment;

describe("BOT-VISION V2: the bot's own logic on its chart", () => {
  it("turns the drawables into the chart's reading layer: price-pane levels toned by meaning, bands, markers", () => {
    const r = drawablesToReading(D);
    expect(r.levels.map((l) => [l.title, l.tone])).toEqual([["Entry", "neutral"], ["Your stop", "down"], ["Your target", "up"]]);
    expect(r.areas).toEqual([expect.objectContaining({ low: 2870, high: 2880, label: "Buyer area" })]);
    expect(r.markers.map((m) => [m.shape, m.position])).toEqual([["arrowUp", "belowBar"], ["circle", "aboveBar"], ["arrowDown", "aboveBar"]]);
    expect(r.trends).toEqual([]);
  });

  it("says in one line what is drawn, or why nothing is", () => {
    expect(drawnSummary(D)).toBe("2 entries on these bars · open short trade with your own levels · 1 area its rules read");
    expect(drawnSummary({ ...D, available: false, reason: "No bars are stored for this symbol yet" })).toBe("No bars are stored for this symbol yet");
    expect(callWords(drawnSummary(D))).toEqual([]);
  });

  it("maps the bot's timeframe to the chart's", () => {
    expect([CHART_TF["5m"], CHART_TF["1h"], CHART_TF["1d"]]).toEqual(["5min", "60min", "day"]);
  });

  it("shows the Vision button on each bot only when the flag hands a handler", () => {
    const withButton = renderToStaticMarkup(<MemoryRouter><BotsViewV2 now={new Date()} bots={{ status: "ok", value: [bot(1), bot(2)] }}
      signals={{ status: "ok", value: [] }} onVision={() => undefined} /></MemoryRouter>);
    expect(withButton.match(/data-bot-vision/g)?.length).toBe(2);
    const without = renderToStaticMarkup(<MemoryRouter><BotsViewV2 now={new Date()} bots={{ status: "ok", value: [bot(1)] }}
      signals={{ status: "ok", value: [] }} /></MemoryRouter>);
    expect(without).not.toContain("data-bot-vision");
    expect(renderToStaticMarkup(<VisionButtonV2 name="ORB" onClick={() => undefined} />)).toContain("min-h-11");   // phone tap size
  });
});

describe("BOT-VISION V3: the AI reading's state", () => {
  const req = (status: string, extra = {}) => ({ id: 1, status, reason: null, report: null, telegram: null, provider: null, model: null, ...extra }) as never;
  it("is done only when final, and says so in one plain line", async () => {
    const { visionChip, visionDone } = await import("./botVision");
    expect(visionDone(req("pending"))).toBe(false);
    expect(visionDone(req("ok"))).toBe(true);
    expect(visionChip(req("running")).text).toContain("reading the chart");
    expect(visionChip(req("ok", { telegram: "sent" }))).toEqual({ text: "Done · sent to your Telegram", tone: "up" });
    expect(visionChip(req("skipped")).tone).toBe("warn");
    expect(callWords(visionChip(req("ok")).text)).toEqual([]);
  });
});

describe("BOT-VISION V5: scorecard, his view and the lessons", () => {
  it("counts the market's decided verdicts only", async () => {
    const { rightShare } = await import("./botVision");
    const p = { calls: 3, skipped: 0, cost_usd: 0.03, agree: 2, partly: 0, disagree: 1, right: 0, wrong: 0, open: 3, undecided: 0, you_agree: 0, you_disagree: 0 };
    expect(rightShare(p)).toBeNull();
    expect(rightShare({ ...p, right: 2, wrong: 1 })).toBe("2 of 3");
  });
  it("shows the ✅ / ❌ buttons with his saved view", async () => {
    const { FeedbackV2 } = await import("./BotVisionV2");
    const html = renderToStaticMarkup(<FeedbackV2 reading={{ id: 1, outcome: "open", feedback: "agree", lesson: null, lesson_state: "none" }} />);
    expect(html).toContain('data-ai-feedback="agree"');
    expect(html).toContain("✅ Right");
    expect(html).toContain("❌ Wrong");
  });
});
