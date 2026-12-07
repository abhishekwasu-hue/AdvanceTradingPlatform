import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

const request = vi.fn();
vi.mock("../api/client", () => ({ request: (...args: unknown[]) => request(...args) }));

import { hasCallWords } from "../chartAnalyze/signalLanguage";
import { flagOffFallback } from "../shell/aliases";
import { navEntryFor, navItemFor, searchPages } from "../shell/navModel";
import { SELF_GATED, closedFlag } from "../shell/pageFlags";
import { PAGE_COMPONENTS_V2 } from "../shell/pagesV2";
import { shellKeyFromPath, shellTitle } from "../shell/shellRoutes";
import { USER_PAGE_ROOTS } from "../ux/bannedUiWords";
import shellSource from "../shell/AppShellV2.tsx?raw";
import paperBotSource from "../paperbot/PaperBotV2.tsx?raw";
import { AmwBotLinkView } from "./AmwBotLinkCardV2";
import { AmwBotBody, SignalRow, TradeRow } from "./AmwBotPageV2";
import {
  AMW_BOT_ADDRESS, OUTCOME_WORD, amwBotApi, changes, formOf, lotsText, needsLabel, outcomeWord, sideWord,
  type BotPage, type BotSignal, type BotTrade,
} from "./model";

/**
 * AMW-BOT B6: the AMW A1 bot page. No DOM: the views take what was read as props and render as markup. Every symbol, price
 * and number here is made up.
 */
const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&quot;/g, "\"").replace(/&amp;/g, "&").replace(/\s+/g, " ");
const render = (node: React.ReactNode) => renderToStaticMarkup(<MemoryRouter>{node}</MemoryRouter>);

const SIGNAL: BotSignal = {
  id: 7, symbol: "NIFTY", side: "buyer", timeframe: "5-minute", bar_end: "2026-11-20T10:05:00+05:30",
  text: "NIFTY 5-minute: Buyer area: 99–100, pullback reached the area.", status: "no_entry",
  reason: "Needs your setting: Instrument - its future or an option (AMW A1 bot settings)", handled_at: null, mode: null,
};
const TRADE: BotTrade = {
  id: 3, mode: "PAPER", symbol: "MADEUP26NOVFUT", direction: "LONG", entry_time: "2026-11-20T10:06:00+05:30", entry_price: 101.5,
  quantity: 150, exit_time: null, exit_price: null, exit_reason: null, pnl: 750, instrument_kind: "FUTURE", lot_size: 75, expiry: null,
  option_position: null, underlying_symbol: "NIFTY",
};
const page = (over: Partial<BotPage> = {}): BotPage => ({
  available: true,
  status: { state: "on", reason: "On: each new signal is handled once, from your own settings.", flag_on: true, bot_on: true,
    engine_installed: true, symbols: ["NIFTY", "BANKNIFTY"], needs: ["Needs your setting: Instrument - its future or an option (AMW A1 bot settings)"] },
  settings: { on: true, mode: "PAPER", instrument: null, lots: null, expiry_rule: null, option_position: null, strike_rule: null,
    strike_offset: null, premium_stop_pct: null, chart_exit: false },
  choices: {
    mode: [["PAPER", "Paper"], ["LIVE", "Live"]], instrument: [["FUTURE", "Future"], ["OPTION", "Option"]],
    expiry_rule: [["NEAREST", "Nearest"], ["NEXT", "Next"]], option_position: [["BUY", "Bought"], ["WRITE", "Written (sold)"]],
    strike_rule: [["ATM", "At the money (ATM)"], ["OTM", "Out of the money"]],
  },
  can_edit: true, live_refusal: "Live trading is switched off by the admin, so only paper orders can be placed now. Exits always run.",
  signals: [SIGNAL], trades: [TRADE], ...over,
});

beforeEach(() => { request.mockReset(); });

describe("AMW A1 bot page: the shell", () => {
  it("lives at /deployments/amw-a1 in the Trading bot area, v2 only, and shows its own closed state", () => {
    expect(AMW_BOT_ADDRESS).toBe("/deployments/amw-a1");
    expect(shellKeyFromPath(AMW_BOT_ADDRESS)).toBe("amw-bot");
    expect(shellTitle("amw-bot")).toBe("AMW A1 bot");
    expect(navItemFor("amw-bot")?.flag).toBe("amw_a1_bot");
    expect(navEntryFor("amw-bot")).toBe("deployments");
    expect(PAGE_COMPONENTS_V2["amw-bot"]).toBeDefined();
    expect(shellSource).toContain("path={AMW_BOT_ADDRESS}");
    expect(flagOffFallback(AMW_BOT_ADDRESS)).toBe("/deployments");
    expect(SELF_GATED.has("amw-bot")).toBe(true);
    expect(closedFlag("amw-bot", { answered: true, on: () => false })).toBeNull();
    expect(USER_PAGE_ROOTS).toContain("amwBot");
    expect(paperBotSource).toContain("<AmwBotLinkCardV2 />");
  });

  it("is found by search while its flag is on, and not while it is off", () => {
    const find = (on: boolean) => searchPages("amw", { on: (f) => on && f === "amw_a1_bot", role: "USER" }).map((r) => r.key);
    expect(find(true)).toContain("amw-bot");
    expect(find(false)).not.toContain("amw-bot");
  });
});

describe("AMW A1 bot page: the model", () => {
  it("reads and saves through the bot's own API", async () => {
    request.mockResolvedValue(page());
    await amwBotApi.read();
    expect(request).toHaveBeenLastCalledWith("/amw-a1-bot");
    await amwBotApi.save({ lots: 2 });
    expect(request).toHaveBeenLastCalledWith("/amw-a1-bot/settings", { method: "PUT", body: JSON.stringify({ values: { lots: 2 } }) });
  });

  it("sends only what changed; an emptied field is Not set (null); bad numbers stay on the page", () => {
    const saved = page().settings;
    expect(changes(formOf(saved), saved)).toEqual({ values: {}, errors: {} });
    const form = { ...formOf(saved), instrument: "OPTION", lots: "2", strike_offset: "1", premium_stop_pct: "30" };
    expect(changes(form, saved).values).toEqual({ instrument: "OPTION", lots: 2, strike_offset: 1, premium_stop_pct: 30 });
    const stored = { ...saved, lots: 3 };
    expect(changes({ ...formOf(stored), lots: "" }, stored).values).toEqual({ lots: null });
    // OPT-FIT P4: the reading's-levels exit is sent only when switched (off = the stored default)
    expect(changes({ ...formOf(saved), chart_exit: true }, saved).values).toEqual({ chart_exit: true });
    expect(changes(formOf(saved), saved).values).toEqual({});
    const bad = changes({ ...formOf(saved), lots: "0", strike_offset: "-1", premium_stop_pct: "100" }, saved);
    expect(Object.keys(bad.errors).sort()).toEqual(["lots", "premium_stop_pct", "strike_offset"]);
    expect(bad.values).toEqual({});
    expect(changes({ ...formOf(saved), lots: "1.5" }, saved).errors.lots).toBeTruthy();
  });

  it("words the outcome and the area side in structure words, never as advice", () => {
    for (const s of Object.keys(OUTCOME_WORD) as (keyof typeof OUTCOME_WORD)[]) expect(hasCallWords(outcomeWord(s).word)).toBe(false);
    expect(outcomeWord(null).word).toBe("Being handled");
    expect(sideWord("buyer")).toEqual({ word: "Buyer area", tone: "up" });
    expect(sideWord("seller")).toEqual({ word: "Seller area", tone: "down" });
    expect(sideWord(null)).toBeNull();
    expect(needsLabel("Needs your setting: Lots (where)")).toBe("Lots (where)");
    expect(lotsText(TRADE)).toBe("2 lots");
    expect(lotsText({ ...TRADE, lot_size: null })).toBe("150 qty");
  });
});

describe("AMW A1 bot page: the views", () => {
  it("status first: on, Paper, engine installed, symbols and what his settings lack", () => {
    const t = text(render(<AmwBotBody page={page()} failed={false} onSaved={() => {}} />));
    expect(t).toContain("On");
    expect(t).toContain("Paper");
    expect(t).toContain("Installed");
    expect(t).toContain("NIFTY, BANKNIFTY");
    expect(t).toContain("Needs your setting");
    expect(t).toContain("Instrument - its future or an option");
    expect(t).toContain("Set it below");                   // the instrument is set on this page, not in Trade settings
    expect(t).not.toContain("Open Trade settings");
    const both = text(render(<AmwBotBody page={page({ status: { ...page().status,
      needs: [...page().status.needs, "Needs your setting: Ask me first or auto-enter (Trade settings, Automation)"] } })}
      failed={false} onSaved={() => {}} />));
    expect(both).toContain("Set it below");
    expect(both).toContain("Open Trade settings");
  });

  it("engine not installed / not open: the plain reason, and nothing else", () => {
    const missing = text(render(<AmwBotBody page={page({ status: { ...page().status, state: "no_engine", engine_installed: false,
      reason: "The AMW A1 engine (private package) is not installed on this server, so this feature is unavailable.", needs: [] } })}
      failed={false} onSaved={() => {}} />));
    expect(missing).toContain("Not installed");
    expect(missing).toContain("not installed on this server");
    const closed = render(<AmwBotBody page={page({ available: false, signals: [], trades: [], status: { ...page().status, state: "unavailable",
      reason: "The AMW A1 bot is not open for your organisation.", needs: [], symbols: [] } })} failed={false} onSaved={() => {}} />);
    expect(text(closed)).toContain("not open for your organisation");
    expect(closed).not.toContain("data-card=\"amw-settings\"");
    expect(closed).not.toContain("data-card=\"amw-signals\"");
  });

  it("the settings form: nothing pre-chosen, Live refused with the server's reason, option fields only for an option", () => {
    const html = render(<AmwBotBody page={page()} failed={false} onSaved={() => {}} />);
    expect(html).toContain("data-live-refusal");
    expect(text(html)).toContain("Live trading is switched off by the admin");
    expect(html).toMatch(/role="radio" aria-checked="false" disabled=""[^>]*>Live</);
    expect(html).toMatch(/data-pick="instrument"[^>]*>[\s\S]*?Choose/);
    expect(html).not.toContain("<select");
    expect(html).not.toContain("amw-option_position");
    const option = render(<AmwBotBody page={page({ settings: { ...page().settings, instrument: "OPTION" } })} failed={false} onSaved={() => {}} />);
    expect(option).toContain("amw-option_position");
    expect(option).toContain("amw-strike_offset");
  });

  it("a member who is not the owner sees the values, read only", () => {
    const html = render(<AmwBotBody page={page({ can_edit: false })} failed={false} onSaved={() => {}} />);
    expect(text(html)).toContain("Only your organisation's owner can change these.");
    expect(html).not.toMatch(/>Save( \(\d+\))?</);
  });

  it("a signal: symbol, area side, timeframe, the bot's outcome and its own words; the why behind Details", () => {
    const html = render(<SignalRow s={SIGNAL} />);
    const t = text(html);
    expect(t).toContain("NIFTY");
    expect(t).toContain("Buyer area");
    expect(t).toContain("5-minute");
    expect(t).toContain("No entry");
    expect(html).toContain("data-signal-text");
    expect(html).toMatch(/<details[^>]*data-details="amw-bot.signal.7"/);
    expect(t).toContain("Needs your setting: Instrument");
    expect(hasCallWords(text(render(<SignalRow s={{ ...SIGNAL, status: "entered", reason: null, mode: "PAPER" }} />)))).toBe(false);
  });

  it("a trade: Paper, open, lots, P&L green; exits stay on My trades", () => {
    const t = text(render(<TradeRow t={TRADE} />));
    expect(t).toContain("MADEUP26NOVFUT");
    expect(t).toContain("PAPER");
    expect(t).toContain("Open");
    expect(t).toContain("2 lots");
    const body = render(<AmwBotBody page={page()} failed={false} onSaved={() => {}} />);
    expect(text(body)).toContain("Open My trades");
    expect(body).toContain("text-up");
  });

  it("the Trading bot page's row: state, Paper, signals and what is missing", () => {
    const t = text(render(<AmwBotLinkView page={page()} />));
    expect(t).toContain("AMW A1 bot");
    expect(t).toContain("On");
    expect(t).toContain("Signals 1");
    expect(t).toContain("Needs your setting: 1");
    expect(render(<AmwBotLinkView page={page()} />)).toContain(`href="${AMW_BOT_ADDRESS}"`);
  });
});
