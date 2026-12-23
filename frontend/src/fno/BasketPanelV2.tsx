import * as RD from "@radix-ui/react-dialog";
import { useConfirm } from "../ui/ConfirmDialog";
import { ArrowLeftRight, ExternalLink, FolderOpen, Layers, Minus, Plus, Save, Scale, Trash2, X } from "lucide-react";
import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { request } from "../api/client";
import { cx } from "../components/primitives/cx";
import { Details } from "../ui/Details";
import type { GlossaryKey } from "../ui/glossary";
import { TermHint } from "../ui/TermHint";
import type { ChainExpiry, LiveChain } from "../optionChain/types";
import { PayoffCanvas } from "../optionsBuilder/PayoffCanvas";
import type { Leg as BuilderLeg } from "../optionsBuilder/model";
import { kiteFnoBasketLink, openBrokerAppLink } from "../proposals/brokerLinks";
import { BrokerAppAction, BrokerFactsSheet, useBrokerApp } from "../proposals/BrokerAppAction";
import { basketFacts } from "../proposals/brokerFacts";
import { activeLimits, useLiquidityLimits } from "../settings/liquidityLimits";
import { ticketPrefill, useTradingDefaults } from "../settings/tradingDefaults";
import { useFeatures } from "../ui/useFeatures";
import { formatNumber, formatPrice } from "../ui/format";
import { Signed } from "../ui/Signed";
import {
  basketApi, type BasketApi, type BasketNumbers, type BasketPreview, type BasketResult, type BasketSettings, type OrderMode, type Product,
} from "./api";
import { ConfirmModeLine, OrderModeChoice, liveIsOff, useLiveStatus } from "./OrderModeV2";
import { LiveBadge } from "../ui/PaperBadge";
import { basket as defaultBasket, useBasket, type BasketLeg, type BasketStore, type NewLeg } from "./basket";
import {
  MAX_SAVED, STATUS_WORD, STRATEGIES, STRATEGY_TEXT, basketAsk, basketProblems, builderHandoff, legLabel, legLotsOf, legsOf, loadBaskets, lotsProblems, nameProblem,
  needsStop, newSavedId, payoffSentence, readyStrategy, remainingLegs, resultHeadline, saveBaskets, savedOf, strikeStep, writeHandoff,
  type SavedState, type StrategyName,
} from "./basketModel";
import { PracticeFrame } from "./OrderTicketV2";
import { StrategyCompareV2 } from "./CompareV2";
import { RiskLineV2, useRiskBudget } from "./InsightsV2";
import { InPlaceLink } from "../inplace/InPlaceLink";
import { useInPlaceOpen } from "../inplace/context";
import { productStartOf } from "./basketTrigger";
import { riskLine, type RiskBudget, type RiskLine } from "./insights";
import { eventLine, legLiquidity, liquidityLine, marginLine } from "./riskParts";
import { RiskChecksV2, useEventRisk } from "./RiskPartsV2";
import { TicketClock, basketBlocks, basketSurfaces, cardSurfaces } from "./ticketMetrics";
import { VISIBLE_LINES, askFirst, assembleLines, factKey, liquidityCheck, sessionSeen, switchesOf, withAccepted, type CheckLine } from "./checkCard";
import { CheckCardV2 } from "./CheckCardV2";
import { BasketTriggerV2 } from "./BasketTriggerV2";
import { useCheckCard, type TicketCard } from "./useCheckCard";
import { useTradeSettings } from "../settings/tradeSettings";
import { IncompleteV2, SmartConfirmV2 } from "./SmartExecutionV2";
import { ExitSentenceV2, StrategyExitsV2 } from "./StrategyExitsV2";
import {
  applyLots, defaultsOfForm, exitErrors, strategyLots, exitSentence, exitsAsks, prefillForm, saveExitDefaults, useExitDefaults, type StrategyExitForm,
} from "./strategyExits";
import { PRODUCT_UNSET_TEXT, basketBlockedBy, moneyText, newClientRef, sideWord } from "./ticketModel";
import { Combobox } from "../ui/Combobox";

/**
 * FNO-2 (owner order section 5, 8b-c): the basket panel, opened from the basket badge - a side drawer from md, a bottom
 * sheet on a phone, always framed "Practice mode (PAPER)".
 *
 * - Each leg: Buy / Sell, the contract as traders write it, lots, the planning price, a sold leg's stop-loss; remove.
 * - One-tap ready strategies from the chain on screen around the ATM (or the strike the user picks), with the user's own
 *   spread width, lots and stop from their options settings, else a neutral start the panel names (the server says which).
 * - The numbers from the Options Builder's engine: the payoff at expiry and today (T+0) - drag a strike on the chart to
 *   move a leg - the payoff in plain words, max profit and loss, breakevens, PoP, the net premium, the basket's Greeks and
 *   the margin WITH the hedge beside the short legs alone (AiAlgoDesk's estimate, labelled; never the broker's number).
 * - "Execute basket": a confirm step with every leg checked (hedge legs first), the total margin and the max loss; then
 *   every leg one PAPER order through the same ticket, hedge legs first. The result shows each leg plainly (filled,
 *   refused, not placed) and what the user can do; nothing is retried by itself, and "Place the remaining legs" is the
 *   user's own tap. Exits stay on Positions / the chain ("Exit now", never blocked).
 * - Save / load baskets (the user's own preferences), "Open in Options Builder", "Trade in your broker app" (pre-filled
 *   in the user's own broker app; AiAlgoDesk places nothing there).
 * - 8b-j "Compare": two baskets side by side (his basket, a ready strategy from his settings, a saved basket) - the
 *   payoff at expiry on one scale, max profit / loss, breakevens, margin (estimate) and PoP. Information only.
 * The AI never opens this with legs (ADR-0006). `BasketBody`, `ConfirmView` and `ResultView` hold no state (tests render them).
 */
export interface BasketChain {
  symbol: string;
  live: LiveChain | null;
  expiries: readonly ChainExpiry[];
  /** Reads another expiry's chain (a Calendar's far leg). */
  loadChain?: (expiry: string) => Promise<LiveChain>;
}

type Fetcher = <T>(path: string, init?: RequestInit) => Promise<T>;
export type PanelStep =
  | { kind: "edit" }
  | { kind: "confirm"; preview: BasketPreview | null; legs: NewLeg[]; remaining?: boolean }
  | { kind: "done"; result: BasketResult; legs: NewLeg[] };
type Tool = null | "save" | "load" | "compare";
type Note = { tone: "done" | "warn"; text: string } | null;

const FIELD = "h-11 w-full min-w-0 rounded-control border border-border bg-surface-2 px-space-2 text-t14 text-fg font-tabular focus:border-brand focus:outline-none focus:ring-1 focus:ring-brand";
const CHIP = "min-h-11 shrink-0 rounded-pill border border-border px-space-3 text-t13 font-semibold text-fg hover:bg-surface-2 disabled:opacity-40";
const TOOL = "inline-flex min-h-11 items-center gap-space-1 rounded-control border border-border px-space-3 text-t13 font-semibold text-fg hover:bg-surface-2 disabled:opacity-40";
const EVAL_DELAY_MS = 300;

const num = (text: string): number | null => {
  const v = Number(text.replace(/,/g, "").trim());
  return text.trim() !== "" && Number.isFinite(v) && v > 0 ? v : null;
};
const strip = (l: BasketLeg): NewLeg => { const { id: _id, ...rest } = l; return rest; };

export default function BasketPanelV2({ open, onClose, chain, store = defaultBasket, api = basketApi, fetcher = request, onPlaced, embedded = false, onNumbers, strategies }: {
  open: boolean;
  /** Owner 13 Nov: the ready strategies offered (the Terminal's "Option buyer" layout: the option-buying ones); absent: the usual list. */
  strategies?: readonly StrategyName[];
  /** TERM-2 step 2: the server's figures as they change (the Terminal draws the breakevens on its chart). */
  onNumbers?: (numbers: BasketNumbers | null) => void;
  /** TERM-2 step 2: the same basket placed inside a page (the Terminal's basket panel) instead of a side sheet - the
   * same legs, payoff, figures, exits, confirm and result; no close button and no second PAPER mark (the page has one). */
  embedded?: boolean;
  onClose: () => void;
  chain: BasketChain;
  store?: BasketStore;
  api?: BasketApi;
  fetcher?: Fetcher;
  /** After at least one leg filled (the chain re-reads its "P" markers). */
  /** After at least one leg was placed (8b slice 3: with the result, so the chain can note the signal in the journal). */
  onPlaced?: (result: BasketResult) => void;
}) {
  const legs = useBasket(store);
  // Owner fix T1-5: the product starts from his own trading defaults (Settings -> My trading defaults), not a fixed MIS;
  // His own pick in this basket stays.
  const features = useFeatures();
  const openInPlace = useInPlaceOpen();
  // BSK-DEF (owner 23 Dec): none there = his Trade settings > Product, else the owner's start (NRML).
  const settingsProduct = productStartOf(useTradeSettings(open && features.on("ui_v2")));
  const savedProduct = ticketPrefill(useTradingDefaults(open && features.on("ui_v2"), fetcher)).product ?? settingsProduct;
  const [product, setProductState] = useState<Product | null>(savedProduct);
  const picked = useRef(false);
  useEffect(() => { if (savedProduct && !picked.current) setProductState(savedProduct); }, [savedProduct]);
  const setProduct = (p: Product) => { picked.current = true; setProductState(p); };
  const [numbers, setNumbers] = useState<BasketNumbers | null>(null);
  // TERM-2 step 4 (each behind its own flag, with ui_v2 + terminal): R2 the what-if payoff with his open positions, R4 the
  // margin pair - both from the ONE evaluate call (the server ignores a field while its flag is off).
  const termOn = (flag: string) => features.on("ui_v2") && features.on("terminal") && features.on(flag);
  const whatifOn = termOn("term_whatif");
  const pairOn = termOn("term_margin_pair");
  const [payoffView, setPayoffView] = useState<PayoffView>("combined");
  const [problems, setProblems] = useState<string[]>([]);
  const [settings, setSettings] = useState<BasketSettings | null>(null);
  // M68 PR-2 (TS1-023): while his settings load, or when the read failed, no ready strategy is built (no stand-in values)
  const [settingsFailed, setSettingsFailed] = useState(false);
  const [settingsTry, setSettingsTry] = useState(0);
  const [around, setAround] = useState<number | null>(null);
  const [step, setStep] = useState<PanelStep>({ kind: "edit" });
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note>(null);
  const [tool, setTool] = useState<Tool>(null);
  const [saved, setSaved] = useState<SavedState | null>(null);
  const [saveName, setSaveName] = useState("");
  const ref = useRef(newClientRef());
  const seq = useRef(0);
  // LIVE-2 (owner LIVE-1): PAPER or LIVE for the whole basket, his own choice (PAPER unless he picks LIVE), behind ui_v2;
  // whether LIVE can go now is read when he picks it (the server reads the one switch again at Execute).
  const modeOn = features.on("ui_v2");
  const triggerOn = features.on("ui_v2") && features.on("trigger_plans");
  const [mode, setMode] = useState<OrderMode>("PAPER");
  const sendMode = modeOn ? mode : "PAPER";
  const liveState = useLiveStatus(open && modeOn && mode === "LIVE", api.liveStatus);
  const modeAsk = sendMode === "LIVE" ? { mode: sendMode } : {};
  // Route 3 (BIZ-1 B2): "Trade in your broker app" (flags ui_v2 + broker_app_links): pre-filled in Kite where verified,
  // else his own legs to copy and his broker's own home - also where the LIVE choice is not open for him.
  const brokerInfo = useBrokerApp();
  const [factsOpen, setFactsOpen] = useState(false);
  // SX1: "Exits for this strategy" - empty, or from his own saved defaults until he types (then his own values).
  const exitDefaults = useExitDefaults(open && features.on("ui_v2"), fetcher);
  const [exitTyped, setExitTyped] = useState<StrategyExitForm | null>(null);
  const [exitVersion, setExitVersion] = useState<number | null>(null);
  const [exitNote, setExitNote] = useState<string | null>(null);
  const confirmBox = useConfirm();   // UI-28 U3.3: the in-app confirm (never the browser's)
  // BSK-DEF: a per-lot combined ₹ stop-loss follows the lots (his own per-lot amount x the strategy's lots)
  const exitForm = applyLots(exitTyped ?? prefillForm(exitDefaults?.value, legs), strategyLots(legs));
  const idPrefix = useId();
  // 8b-d: the user's own risk budget for the risk line (information only: Execute reads only the server's checks).
  const budget = useRiskBudget(open && legs.length > 0);

  const live = chain.live;
  const spot = live?.summary.spot ?? null;
  const rows = useMemo(() => live?.rows ?? [], [live]);
  const atm = live?.summary.atm_strike ?? null;
  const pick = around ?? atm;
  // BSK-STRIKE (owner 16 Dec): each leg's own strike list and price come from that leg's expiry chain (read once per expiry).
  const [otherRows, setOtherRows] = useState<Record<string, LiveChain["rows"]>>({});
  const legExpiries = useMemo(() => [...new Set(legs.map((l) => l.expiry))].sort().join(","), [legs]);
  useEffect(() => {
    if (!open || !chain.loadChain) return undefined;
    let alive = true;
    for (const e of legExpiries ? legExpiries.split(",") : []) {
      if (e === live?.expiry || otherRows[e]) continue;
      // intentional: an unread expiry falls back to the shown chain's strikes, and a strike without a price asks for it (moveStrike)
      chain.loadChain(e).then((c) => { if (alive) setOtherRows((m) => ({ ...m, [e]: c.rows })); }).catch(() => undefined);
    }
    return () => { alive = false; };
  }, [open, legExpiries, live?.expiry, chain, otherRows]);
  const rowsFor = (expiry: string): LiveChain["rows"] => (expiry === live?.expiry ? rows : otherRows[expiry] ?? []);
  // 8b slice 4: the risk line's other parts - the events up to the latest leg's expiry and each leg's liquidity on the
  // chain on screen (information only; the margin part is set beside each step's own margin figure below).
  const lastExpiry = legs.reduce<string | null>((m, l) => (m === null || l.expiry > m ? l.expiry : m), null);
  const events = useEventRisk(open && legs.length > 0, legs[0]?.underlying ?? chain.symbol, lastExpiry);
  // FNO-8B-28: his own liquidity limits, only while he turned them on (the basket is a v2 page part); words only.
  const limits = activeLimits(useLiquidityLimits(open && legs.length > 0, fetcher));
  const checks = useMemo<(RiskLine | null)[]>(() => [
    eventLine(events, lastExpiry),
    legs.length ? liquidityLine(legs.map((l) => legLiquidity(l.expiry === live?.expiry && l.underlying === chain.symbol ? rows : [], l.strike, l.right,
      l.label ?? `${formatNumber(l.strike, 0)} ${l.right}`)), true, limits) : null,
  ], [events, lastExpiry, legs, live?.expiry, chain.symbol, rows, limits]);

  // M76 MP-0: one report per basket ticket - the warning surfaces shown at Place and the time to Place (never awaited).
  const metrics = useRef<TicketClock | null>(null);
  metrics.current ??= new TicketClock("basket");
  // M76 MP-2: the ONE check card (ui_v2 + trade_warnings): the confirm step's own figures as fact lines, his switches.
  const warnOn = features.on("ui_v2") && features.on("trade_warnings");
  const own = useTradeSettings(open && warnOn);
  const card0 = useCheckCard(warnOn);
  const resetCard = card0.reset;             // stable (useCallback)
  const seen = useRef<ReadonlySet<string>>(new Set());
  useEffect(() => {
    if (!open) return undefined;
    metrics.current?.opened();
    seen.current = new Set(sessionSeen());
    return () => metrics.current?.closed();
  }, [open]);
  const lines = useMemo<CheckLine[]>(() => {
    if (!warnOn || step.kind !== "confirm" || !step.preview) return [];
    const parts = confirmRiskLines(step.preview, budget, checks);    // [risk, events, liquidity, margin]: the same lines as before
    const items = legs.map((l) => legLiquidity(l.expiry === live?.expiry && l.underlying === chain.symbol ? rows : [], l.strike, l.right,
      l.label ?? `${formatNumber(l.strike, 0)} ${l.right}`));
    return assembleLines({ switches: switchesOf(own), seen: seen.current, hidden: card0.hidden, screen: {
      event: checks[0], margin: parts[parts.length - 1], liquidity: liquidityCheck(items, limits), risk: parts[0] } });
  }, [warnOn, step, own, card0.hidden, checks, budget, legs, live?.expiry, chain.symbol, rows, limits]);
  const shown = useMemo(() => {
    if (step.kind !== "confirm" || !step.preview) return null;
    if (warnOn) return cardSurfaces(lines.length, card0.expanded ? lines.length : VISIBLE_LINES, basketBlocks(step.preview));
    return basketSurfaces(step.preview, confirmRiskLines(step.preview, budget, checks));
  }, [step, budget, checks, warnOn, lines, card0.expanded]);
  useEffect(() => { metrics.current?.shown(shown); }, [shown]);
  // The panel stays open after a placed basket (the Terminal embeds it): leaving the result starts the next ticket.
  const lastKind = useRef(step.kind);
  useEffect(() => {
    if (lastKind.current === "done" && step.kind !== "done") { metrics.current?.opened(); resetCard(); seen.current = new Set(sessionSeen()); }
    lastKind.current = step.kind;
  }, [step.kind, resetCard]);

  useEffect(() => {
    if (!open) return undefined;
    setStep({ kind: "edit" });
    setNote(null);
    let alive = true;
    setSettings(null);
    setSettingsFailed(false);
    api.settings(chain.symbol).then((s) => { if (alive) setSettings(s); })
      .catch(() => { if (alive) { setSettings(null); setSettingsFailed(true); } });
    return () => { alive = false; };
  }, [open, chain.symbol, api, settingsTry]);

  const numbersOut = useRef(onNumbers);
  numbersOut.current = onNumbers;
  useEffect(() => { numbersOut.current?.(numbers); }, [numbers]);

  // The numbers follow every edit (debounced); an older reply never overwrites a newer one.
  useEffect(() => {
    const n = ++seq.current;
    if (!open || !legs.length) { setNumbers(null); setProblems([]); return undefined; }
    if (!spot) { setNumbers(null); setProblems(["The price of the underlying is not known yet: the numbers appear once the chain loads."]); return undefined; }
    const other = legs.find((l) => l.underlying !== chain.symbol);
    if (other) { setNumbers(null); setProblems([`These legs are on ${other.underlying}: open its option chain to see the numbers.`]); return undefined; }
    const unsized = lotsProblems(legs);                         // M68 PR-2: the numbers wait for every leg's own lots
    if (unsized.length) { setNumbers(null); setProblems(unsized); return undefined; }
    const timer = window.setTimeout(() => {
      api.evaluate({ ...basketAsk(legs.map(strip), spot, product), ...(whatifOn ? { with_open: true } : {}), ...(pairOn ? { margin_pair: true } : {}) }).then((out) => {
        if (n !== seq.current) return;
        if (out.ok) { setNumbers(out); setProblems([]); } else { setNumbers(null); setProblems(out.errors); }
      }).catch((e: unknown) => { if (n === seq.current) setProblems([e instanceof Error ? e.message : String(e)]); });
    }, EVAL_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [open, legs, spot, product, api, chain.symbol, whatifOn, pairOn]);

  async function ready(name: StrategyName) {
    if (pick === null || !live?.expiry) { setNote({ tone: "warn", text: "The chain is not loaded yet." }); return; }
    if (legs.length && !(await confirmBox.ask("Replace your basket?", `The ${legs.length} leg${legs.length === 1 ? "" : "s"} in your basket give way to a ${name}.`, "Replace basket"))) return;
    // Owner 1 Dec ("Default current expiry"): a ready strategy is built on the current expiry (the nearest in the list), not
    // on whichever expiry the chain shows; each leg's Expiry choice then changes it. Without the list: the chain's own.
    const current = currentExpiry(chain.expiries) ?? live.expiry;
    let base: { expiry: string; rows: LiveChain["rows"] } = { expiry: live.expiry, rows };
    if (current !== live.expiry && chain.loadChain) {
      try { base = { expiry: current, rows: (await chain.loadChain(current)).rows }; } catch { base = { expiry: live.expiry, rows }; }
    }
    let next: { expiry: string; rows: LiveChain["rows"] } | null = null;
    if (name === "Calendar") {
      const later = chain.expiries.map((e) => e.date).filter((d) => d > base.expiry).sort()[0];
      if (later && chain.loadChain) {
        try { next = { expiry: later, rows: (await chain.loadChain(later)).rows }; } catch { next = null; }
      }
    }
    // M68 PR-2 / PR-3 (TS1-023 / 029): no hidden width / lots / 50 % sold-leg stop while his settings are not read - say so
    if (settings === null) { setNote({ tone: "warn", text: settingsFailed ? SETTINGS_FAILED : SETTINGS_LOADING }); return; }
    const built = readyStrategy(name, { underlying: chain.symbol, expiry: base.expiry, rows: base.rows, around: pick, settings, next });
    if (built.problem) { setNote({ tone: "warn", text: built.problem }); return; }
    store.replace(built.legs);
    setNote({ tone: "done", text: `${name} around ${formatNumber(pick, 0)}: ${built.legs.length} leg${built.legs.length === 1 ? "" : "s"}.` });
  }

  function moveStrike(id: string, strike: number) {
    const leg = legs.find((l) => l.id === id);
    if (!leg || leg.right === "FUT") return;                   // a future has no strike to move
    const row = rowsFor(leg.expiry).find((r) => r.strike === strike);
    const quote = row ? (leg.right === "CE" ? row.call : row.put) : null;
    // BSK-STRIKE: the new strike's own price; never the old strike's price carried over (then he enters it)
    const price = quote?.ltp && quote.ltp > 0 ? quote.ltp : null;
    // Owner order EXIT-ONLY: a leg's stop-loss is only the one he typed - never prefilled from a bot's premium stop %
    store.update(id, { strike, label: null, price, iv: quote?.iv ?? null, stopLoss: leg.stopLoss });
    if (price === null) setNote({ tone: "warn", text: `No price for ${legLabel({ ...leg, strike, label: null })} yet: enter the price.` });
  }

  /** Owner 1 Dec: each leg picks its own expiry; the price comes from that expiry's chain (else his own price stays). */
  async function changeExpiry(id: string, expiry: string) {
    const leg = legs.find((l) => l.id === id);
    if (!leg || leg.expiry === expiry) return;
    let chainRows: LiveChain["rows"];
    try {
      chainRows = expiry === live?.expiry ? rows : otherRows[expiry] ?? (chain.loadChain ? (await chain.loadChain(expiry)).rows : []);
      if (expiry !== live?.expiry && chainRows.length) setOtherRows((m) => (m[expiry] ? m : { ...m, [expiry]: chainRows }));
    } catch {
      chainRows = [];
    }
    const row = leg.right === "FUT" ? undefined : chainRows.find((r) => r.strike === leg.strike);
    const quote = row ? (leg.right === "CE" ? row.call : row.put) : null;
    const price = quote?.ltp && quote.ltp > 0 ? quote.ltp : null;
    store.update(id, { expiry, label: null, price, iv: quote?.iv ?? null, stopLoss: leg.stopLoss });   // EXIT-ONLY: his typed stop only
    if (price === null) setNote({ tone: "warn", text: `No price for ${legLabel({ ...leg, expiry, label: null })} yet: enter the price, or pick the strike on that expiry's chain.` });
  }

  /** Owner 1 Dec: "Done" / "Clear the basket" after placing - back to the basket (in the Terminal and the desk the panel
   *  stays on the page, so closing alone changed nothing). */
  function finish() {
    setStep({ kind: "edit" });
    onClose();
  }

  async function confirm(subset?: NewLeg[]) {
    const sending = subset ?? legs.map(strip);
    const remaining = subset !== undefined;
    const missing = [...basketProblems(sending), ...(remaining ? [] : exitErrors(exitForm))];
    if (missing.length) { setNote({ tone: "warn", text: missing[0] }); return; }
    ref.current = newClientRef();
    setStep({ kind: "confirm", preview: null, legs: sending, remaining });
    setBusy(true);
    metrics.current?.reviewStarted();
    try {
      const preview = await api.preview({ ...basketAsk(sending, sending.every((l) => l.underlying === chain.symbol) ? spot : null, product), ...modeAsk });
      metrics.current?.reviewed();
      setStep({ kind: "confirm", preview, legs: sending, remaining });
    } catch (e) {
      setStep({ kind: "edit" });
      setNote({ tone: "warn", text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  }

  async function execute(acceptedNow?: CheckLine) {
    if (step.kind !== "confirm" || product === null) return;
    const done = new Set(card0.acceptedHere);
    if (acceptedNow) done.add(factKey(acceptedNow));
    const ask = warnOn ? askFirst(lines, done) : [];
    if (ask.length) { card0.setAsking(ask); return; }      // his own "ask me": accept that line first; nothing else waits
    if (shown) metrics.current?.placed(shown, warnOn ? { pending: 0 } : undefined);   // the moment Place is pressed; never awaited
    if (warnOn) card0.placed(lines, null);
    setBusy(true);
    try {
      // SX3: the strategy exit goes with the first run only (the remaining legs keep their own stops).
      // SX-MULTI (owner 16 Dec): one exit per measure he filled; the first goes as `exits`, the others as `more_exits`.
      const [exits, ...more] = step.remaining ? [] : exitsAsks(exitForm);
      const result = await api.execute(withAccepted({ ...basketAsk(step.legs, spot, product), basket_ref: ref.current, ...modeAsk,
        ...(exits ? { exits } : {}), ...(more.length ? { more_exits: more } : {}) },
        warnOn ? lines : []));
      setStep({ kind: "done", result, legs: step.legs });
      if (result.placed > 0) onPlaced?.(result);
    } catch (e) {
      setNote({ tone: "warn", text: `${e instanceof Error ? e.message : String(e)} Check Positions before trying again.` });
      setStep({ kind: "edit" });
    } finally {
      setBusy(false);
    }
  }

  async function saveExits() {
    try {
      const version = exitVersion ?? exitDefaults?.version ?? 0;
      const out = await saveExitDefaults(defaultsOfForm(exitForm), version, fetcher);
      setExitVersion(out.version);
      setExitNote("Saved as your defaults.");
    } catch (e) {
      setExitNote(e instanceof Error ? e.message : String(e));
    }
  }

  async function openTool(next: Tool) {
    setTool(tool === next ? null : next);
    if (next && !saved) {
      try { setSaved(await loadBaskets(fetcher)); } catch (e) { setNote({ tone: "warn", text: e instanceof Error ? e.message : String(e) }); }
    }
  }

  async function writeSaved(items: SavedState["items"], done: string) {
    if (!saved) return;
    const out = await saveBaskets(items, saved.version, fetcher);
    if (out.ok) { setSaved(out.state); setNote({ tone: "done", text: done }); setTool(null); }
    else { if (out.conflict) setSaved(out.conflict); setNote({ tone: "warn", text: out.message }); }
  }

  async function save() {
    const unsized = lotsProblems(legs);
    if (unsized.length) { setNote({ tone: "warn", text: unsized[0] }); return; }
    const bad = nameProblem(saveName);
    if (bad || !saved) { setNote({ tone: "warn", text: bad ?? "Your saved baskets are still loading." }); return; }
    if (Object.keys(saved.items).length >= MAX_SAVED) { setNote({ tone: "warn", text: `You can keep ${MAX_SAVED} baskets. Delete one first.` }); return; }
    await writeSaved({ ...saved.items, [newSavedId()]: savedOf(legs.map(strip), saveName, product) }, `Saved "${saveName.trim()}".`);
  }

  async function load(id: string) {
    const s = saved?.items[id];
    if (!s) return;
    if (legs.length && !(await confirmBox.ask("Replace your basket?", `The ${legs.length} leg${legs.length === 1 ? "" : "s"} in your basket give way to "${s.name}".`, "Replace basket"))) return;
    store.replace(legsOf(s));
    if (s.product) setProduct(s.product);
    setTool(null);
    setNote({ tone: "done", text: `Loaded "${s.name}".` });
  }

  async function remove(id: string) {
    if (!saved) return;
    const { [id]: _gone, ...rest } = saved.items;
    await writeSaved(rest, "Deleted.");
  }

  function openBuilder() {
    if (!numbers || !spot) return;
    const h = builderHandoff(legs.map(strip), numbers.lot_sizes, spot, strikeStep(rows));
    if (!h || !writeHandoff(h)) { setNote({ tone: "warn", text: "Every leg needs a price before it can open in the Options Builder." }); return; }
    openInPlace("/option-chain/plan");   // M75 NAV-4: beside the basket, in place (the basket stays as it was)
  }

  const facts = basketFacts(legs.map((l) => ({ side: l.side, lots: l.lots, name: legLabel(l) })), product);

  async function kiteLink() {
    const link = await api.brokerLink(basketAsk(legs.map(strip), spot, product));
    return { link, form: link.available ? kiteFnoBasketLink(link.orders, link.publisher_api_key) : null };
  }

  async function brokerApp() {
    try {
      if (lotsProblems(legs).length) { setNote({ tone: "warn", text: lotsProblems(legs)[0] }); return; }
      const { link, form } = await kiteLink();
      if (!form && brokerInfo) { setFactsOpen(true); return; }      // Route 3: his legs to copy, his broker's own home
      if (!form) { setNote({ tone: "warn", text: link.available ? "This basket cannot be pre-filled in your broker app." : link.why }); return; }
      openBrokerAppLink(form);
      setNote({ tone: "done", text: `Opened in ${form.brokerLabel}: ${form.summary}. Review and place it there; AiAlgoDesk placed nothing.` });
    } catch (e) {
      setNote({ tone: "warn", text: e instanceof Error ? e.message : String(e) });
    }
  }

  const handlers: BodyHandlers = {
    onLeg: (id, patch) => store.update(id, patch),
    onRemove: (id) => store.remove(id),
    onReady: (name) => { void ready(name); },
    onRetrySettings: () => setSettingsTry((n) => n + 1),
    onAround: setAround,
    onProduct: setProduct,
    onStrike: moveStrike,
    onExpiry: (id, expiry) => { void changeExpiry(id, expiry); },
    onReview: () => { void confirm(); },
    onFlip: () => legs.forEach((l) => store.update(l.id, { side: l.side === "BUY" ? "SELL" : "BUY" })),
    onClear: () => { void confirmBox.ask("Remove every leg from the basket?", "The basket starts empty again.", "Remove legs").then((ok) => { if (ok) store.clear(); }); },
    onTool: (t) => { void openTool(t); },
    onSaveName: setSaveName,
    onSave: () => { void save(); },
    onLoad: load,
    onDelete: (id) => { void remove(id); },
    onBuilder: openBuilder,
    onBrokerApp: () => { void brokerApp(); },
  };

  const steps = (
    <>
          {step.kind === "edit" && (
            <BasketBody legs={legs} numbers={numbers} problems={problems} settings={settings} settingsFailed={settingsFailed} rows={rows} pick={pick} atm={atm} spot={spot}
              product={product} note={note} tool={tool} saved={saved} saveName={saveName} idPrefix={idPrefix} on={handlers} budget={budget} checks={checks} strategies={strategies}
              expiries={chain.expiries} strikesFor={(e) => strikesOf(rowsFor(e).length ? rowsFor(e) : rows)}
              mode={modeOn ? { node: <OrderModeChoice mode={mode} onMode={setMode} live={liveState} testId="basket-mode"
                brokerApp={legs.length > 0 && !lotsProblems(legs).length ? (
                  <BrokerAppAction info={brokerInfo} testId="basket" facts={facts} prefill={async () => (await kiteLink()).form} />
                ) : null} />, blocked: liveIsOff(mode, liveState) } : undefined}
              whatif={whatifOn ? { view: payoffView, onView: setPayoffView } : undefined}
              exits={(
                <StrategyExitsV2 form={exitForm} legCount={legs.length} lots={strategyLots(legs)} saveNote={exitNote} onSaveDefaults={() => { void saveExits(); }}
                  onChange={(patch) => { setExitNote(null); setExitTyped({ ...exitForm, ...patch }); }} />
              )}
              compare={tool === "compare" ? (
                <StrategyCompareV2 underlying={chain.symbol} legs={legs.map(strip)} saved={saved} rows={rows} expiry={live?.expiry ?? null} around={pick}
                  settings={settings} spot={spot} product={product} api={api} />
              ) : null} />
          )}
          {/* BSK-TRIG (owner 17 Dec, flags ui_v2 + trigger_plans): "Entry on trigger" - this basket waits on an index LTP
              condition (any index, whatever the legs trade) and is placed by the server when it fires (PAPER in this build).
              BSK-CHG (owner 18 Dec): mounted with no legs too, so his saved triggers are always listed. */}
          {step.kind === "edit" && triggerOn && (
            <BasketTriggerV2 legs={basketAsk(legs.map(strip), null, product).legs} product={product} exits={exitsAsks(exitForm)[0] ?? null}
              basketName={saveName.trim() || `Basket · ${legs.length} leg${legs.length === 1 ? "" : "s"}`} fetcher={fetcher} />
          )}
          {step.kind === "confirm" && (
            <ConfirmView preview={step.preview} busy={busy} budget={budget} checks={checks} onBack={() => setStep({ kind: "edit" })} onPlace={() => { void execute(); }} showMode={modeOn}
              card={warnOn && step.preview ? {
                lines, pending: 0, asking: card0.asking, expanded: card0.expanded, setExpanded: card0.setExpanded, statuses: [],
                others: confirmRiskLines(step.preview, budget, checks).map((l) => (l ? { ...l, tone: "info" as const } : null)).filter((l) => !l || !lines.some((x) => x.text === l.text)),
                onEdit: () => setStep({ kind: "edit" }), onDontShow: card0.mute,
                onAccept: (line) => { card0.acceptHere(line); if (askFirst(lines, new Set([...card0.acceptedHere, factKey(line)])).length === 0) void execute(line); },
              } : undefined}
              exitWords={step.remaining ? "The exits for this strategy were set with the first legs; these legs keep their own stops."
                : <ExitSentenceV2 parts={exitSentence(exitForm, step.legs.length, step.legs[0]?.underlying ?? null)} />} />
          )}
          {step.kind === "done" && (
            <ResultView result={step.result} onRemaining={() => { void confirm(remainingLegs(step.legs, step.result)); }} onEdit={() => setStep({ kind: "edit" })}
              onClear={() => { store.clear(); finish(); }} onClose={finish} api={api} />
          )}
    </>
  );
  const title = <>Basket <span className="text-t14 font-normal text-fg-muted">{legs.length} leg{legs.length === 1 ? "" : "s"}{chain.symbol ? ` · ${chain.symbol}` : ""}</span></>;

  if (embedded) {
    return (
      <div data-basket-panel data-embedded data-step={step.kind} className="flex min-h-0 flex-col">
        {confirmBox.dialog}
        {factsOpen && <BrokerFactsSheet open={factsOpen} onOpenChange={setFactsOpen} facts={facts} broker={brokerInfo?.broker ?? null} />}
        {steps}
      </div>
    );
  }

  return (
    <RD.Root open={open} onOpenChange={(o) => { if (!o) onClose(); }}>
      {confirmBox.dialog}
      {factsOpen && <BrokerFactsSheet open={factsOpen} onOpenChange={setFactsOpen} facts={facts} broker={brokerInfo?.broker ?? null} />}
      <RD.Portal>
        <RD.Overlay className="fixed inset-0 z-40 bg-scrim/50" />
        <RD.Content aria-describedby={undefined} data-basket-panel data-step={step.kind}
          className="fixed inset-x-0 bottom-0 z-50 flex max-h-[94dvh] flex-col overflow-hidden rounded-t-panel border border-border bg-surface-1 text-fg shadow-raised focus:outline-none md:inset-y-0 md:left-auto md:right-0 md:max-h-none md:w-[44rem] md:rounded-none md:rounded-l-panel">
          <div className="flex items-center justify-between gap-space-3 px-space-4 pt-space-3">
            <div className="flex min-w-0 items-center gap-space-2">
              <RD.Title className="text-t18 font-semibold text-fg">{title}</RD.Title>
              {sendMode === "LIVE" ? <LiveBadge /> : <PracticeFrame />}
            </div>
            <RD.Close aria-label="Close" className="-mr-space-2 flex h-11 w-11 shrink-0 items-center justify-center rounded-control text-fg-muted hover:bg-surface-2 hover:text-fg">
              <X size={18} aria-hidden />
            </RD.Close>
          </div>
          {steps}
        </RD.Content>
      </RD.Portal>
    </RD.Root>
  );
}

export interface BodyHandlers {
  onLeg: (id: string, patch: Partial<NewLeg>) => void;
  onRemove: (id: string) => void;
  onReady: (name: StrategyName) => void;
  /** M68 PR-2: read his settings again after a failed read. */
  onRetrySettings?: () => void;
  onAround: (strike: number) => void;
  onProduct: (p: Product) => void;
  onStrike: (id: string, strike: number) => void;
  /** Owner 1 Dec: a leg's own expiry. */
  onExpiry?: (id: string, expiry: string) => void;
  onReview: () => void;
  onFlip: () => void;
  onClear: () => void;
  onTool: (t: Tool) => void;
  onSaveName: (name: string) => void;
  onSave: () => void;
  onLoad: (id: string) => void;
  onDelete: (id: string) => void;
  onBuilder: () => void;
  onBrokerApp: () => void;
}

/** The builder's legs for the payoff chart (needs the lot sizes from the server's answer). */
export function chartLegs(legs: readonly BasketLeg[], numbers: BasketNumbers): BuilderLeg[] {
  return legs.map((l, i) => ({ id: l.id, direction: l.side, option_type: l.right, strike: l.right === "FUT" ? l.price ?? 0 : l.strike, premium: l.price ?? 0, lots: l.lots ?? 0,
    lot_size: numbers.lot_sizes[i] ?? 1, expiry: l.expiry, iv: typeof l.iv === "number" ? l.iv / 100 : null }));
}

function Figure({ label, children, sub, testId, hint }: { label: string; children: ReactNode; sub?: string; testId?: string; hint?: GlossaryKey }) {
  return (
    <div className="flex items-start justify-between gap-space-3 border-t border-subtle py-space-2 first:border-t-0" data-figure={testId}>
      <dt className="flex items-center gap-space-1 text-t13 text-fg-muted">{label}{hint && <TermHint term={hint} floating />}</dt>
      <dd className="text-right text-t14 font-tabular text-fg">
        {children}
        {sub && <span className="block max-w-[18rem] text-t12 text-fg-muted">{sub}</span>}
      </dd>
    </div>
  );
}

/** M68 PR-2 (TS1-023): the ready strategies wait for his own settings - never a stand-in width, lots or stop. */
export const SETTINGS_LOADING = "Loading your settings…";
export const SETTINGS_FAILED = "Could not load your settings.";

/** The panel's edit view: ready strategies, the legs, the numbers and the tools (no state, no hooks). */
/** TERM-2 R2: the payoff drawn - the basket with his open positions on the same underlying + expiry, or the basket alone. */
export type PayoffView = "combined" | "basket";

/** TERM-2 R2: the open legs and the basket's legs on one chart (the open legs cannot be dragged). */
export function whatIfLegs(legs: readonly BasketLeg[], numbers: BasketNumbers): BuilderLeg[] {
  const w = numbers.whatif;
  return w && w.ok ? [...w.open_legs, ...chartLegs(legs, numbers)] : chartLegs(legs, numbers);
}

export function BasketBody({ legs, numbers, problems, settings, settingsFailed = false, rows, pick, atm, spot, product, note, tool, saved, saveName, idPrefix, on, budget, compare, checks, exits, whatif, mode, strategies = STRATEGIES, expiries = [], strikesFor }: {
  /** Owner 1 Dec: the expiries a leg can pick (the chain's list). */
  expiries?: readonly ChainExpiry[];
  /** BSK-STRIKE: the strikes a leg on that expiry can pick (absent: the chain's own rows). */
  strikesFor?: (expiry: string) => number[];
  /** The ready strategies offered (default: the usual list). */
  strategies?: readonly StrategyName[];
  legs: readonly BasketLeg[]; numbers: BasketNumbers | null; problems: string[]; settings: BasketSettings | null; rows: LiveChain["rows"];
  /** M68 PR-2: his settings could not be read (null settings and false: still loading). */
  settingsFailed?: boolean;
  pick: number | null; atm: number | null; spot: number | null; product: Product | null; note: Note; tool: Tool; saved: SavedState | null;
  saveName: string; idPrefix: string; on: BodyHandlers;
  /** 8b-d: the user's own risk budget for the risk line (null: the line is left out). */
  budget?: RiskBudget | null;
  /** 8b-j: the comparison, shown while the Compare tool is open. */
  compare?: ReactNode;
  /** 8b slice 4: the events and liquidity parts of the risk line (the margin part is added here). */
  checks?: readonly (RiskLine | null)[];
  /** SX1: "Exits for this strategy", shown before Review once there is a leg. */
  exits?: ReactNode;
  /** TERM-2 R2 (flag term_whatif): which payoff is drawn; absent: the basket's own payoff only, as before. */
  whatif?: { view: PayoffView; onView: (v: PayoffView) => void };
  /** LIVE-2 (ui_v2): the PAPER / LIVE choice above Execute; `blocked` while LIVE is picked and cannot go now. */
  mode?: { node: ReactNode; blocked: boolean };
}) {
  const step = strikeStep(rows);
  const ext = numbers?.extremes ?? null;
  const hedge = numbers?.margin.hedge ?? null;
  const g = numbers?.summary.greeks;
  const underlying = legs[0]?.underlying ?? "";
  const combined = whatif && numbers?.whatif?.ok ? numbers.whatif : null;
  const showCombined = !!combined && whatif?.view === "combined";
  const pair = numbers?.margin_pair ?? null;
  return (
    <>
      <div className="min-h-0 flex-1 space-y-space-4 overflow-y-auto px-space-4 py-space-3" data-basket-body>
        <section aria-label="Ready strategies" data-basket="ready" className="space-y-space-2">
          <div className="flex items-end justify-between gap-space-3">
            <h3 className="text-t14 font-semibold text-fg">Ready strategies</h3>
            <div className="flex items-center gap-space-2 text-t12 text-fg-muted">
              <span aria-hidden>Around</span>
              <Combobox label="Around" value={pick === null || pick === undefined ? "" : String(pick)} onChange={(v) => on.onAround(Number(v))}
                disabled={!rows.length} dataAttrs={{ "data-basket": "around" }}
                options={rows.map((r) => ({ value: String(r.strike), label: `${formatNumber(r.strike, 0)}${r.strike === atm ? " (ATM)" : ""}` }))} />
            </div>
          </div>
          <div className="-mx-space-4 flex gap-space-2 overflow-x-auto px-space-4 pb-space-1">
            {strategies.map((name) => (
              <button key={name} type="button" className={CHIP} disabled={!rows.length || settings === null} title={STRATEGY_TEXT[name]} onClick={() => on.onReady(name)} data-strategy={name}>
                {name}
              </button>
            ))}
          </div>
          {settings === null ? (
            <p className="text-t12 text-fg-muted" data-basket="settings-note" data-settings={settingsFailed ? "failed" : "loading"} role="status">
              {settingsFailed ? SETTINGS_FAILED : SETTINGS_LOADING}
              {settingsFailed && on.onRetrySettings && (
                <button type="button" className="ml-space-2 min-h-11 font-medium text-brand hover:underline md:min-h-0" onClick={on.onRetrySettings}
                  data-basket="settings-retry">Retry</button>
              )}
            </p>
          ) : (
            <p className="text-t12 text-fg-muted" data-basket="settings-note">{settings.note}</p>
          )}
        </section>

        {note && (
          <p role="status" data-basket-note={note.tone}
            className={cx("rounded-control px-space-3 py-space-2 text-t13", note.tone === "done" ? "bg-surface-2 text-fg" : "bg-warn-tint text-warn")}>
            {note.text}
          </p>
        )}

        <section aria-label="Legs" className="space-y-space-2">
          {legs.length === 0 && (
            <p className="rounded-control bg-surface-2 px-space-3 py-space-3 text-t13 text-fg-muted" data-basket="empty" data-empty>
              No legs yet.
            </p>
          )}
          <ol className="space-y-space-2" data-basket="legs">
            {legs.map((l, i) => (
              <LegRow key={l.id} leg={l} n={i + 1} lotSize={numbers?.lot_sizes[i] ?? null} idPrefix={`${idPrefix}-${i}`} on={on} expiries={expiries}
                strikes={strikesFor ? strikesFor(l.expiry) : strikesOf(rows)} />
            ))}
          </ol>
        </section>

        {legs.length > 0 && (
          <section aria-label="The basket's numbers" className="space-y-space-3" data-basket="numbers">
            {problems.length > 0 && (
              <ul role="alert" className="space-y-space-1 rounded-control bg-warn-tint px-space-3 py-space-2 text-t13 text-warn" data-basket="problems">
                {problems.map((p) => <li key={p}>{p}</li>)}
              </ul>
            )}
            {numbers && spot && (
              <>
                {combined && whatif && (
                  <div role="group" aria-label="Payoff shown" className="flex flex-wrap gap-space-2" data-basket="whatif-toggle">
                    {([["combined", `With my positions (${combined.open.length})`], ["basket", "This basket"]] as const).map(([v, label]) => (
                      <button key={v} type="button" aria-pressed={whatif.view === v} onClick={() => whatif.onView(v)} data-whatif-view={v}
                        className={cx(CHIP, whatif.view === v && "border-brand bg-brand-tint font-semibold text-fg")}>{label}</button>
                    ))}
                  </div>
                )}
                <div className="rounded-panel border border-subtle p-space-2" data-basket="payoff" data-payoff={showCombined ? "combined" : "basket"}>
                  {showCombined && combined
                    ? <PayoffCanvas evaluation={combined} legs={whatIfLegs(legs, numbers)} spot={spot} step={step ?? 50}
                      onStrikeChange={(id, strike) => { if (!id.startsWith("open-")) on.onStrike(id, strike); }} />
                    : <PayoffCanvas evaluation={numbers} legs={chartLegs(legs, numbers)} spot={spot} step={step ?? 50} onStrikeChange={on.onStrike} />}
                </div>
                {showCombined && combined && (
                  <dl className="rounded-control border border-subtle px-space-3" data-basket="whatif" aria-label="With your open positions">
                    <Figure label="Open positions added" testId="whatif-open" sub={combined.open.map((o) => o.label).join(" · ")}>{combined.open.length}</Figure>
                    <Figure label="Max profit, together" testId="whatif-max-profit">{combined.extremes ? (combined.extremes.unbounded_profit ? "Unlimited" : moneyText(combined.extremes.max_profit)) : "See the chart"}</Figure>
                    <Figure label="Max loss, together" testId="whatif-max-loss">{combined.extremes ? (combined.extremes.unbounded_loss ? "Unlimited" : moneyText(combined.extremes.max_loss)) : "See the chart"}</Figure>
                    <Figure label="Breakevens, together" testId="whatif-breakevens">{combined.breakevens?.length ? combined.breakevens.map((b) => formatNumber(Math.round(b), 0)).join(" · ") : "–"}</Figure>
                  </dl>
                )}
                {whatif && numbers.whatif && !numbers.whatif.ok && numbers.whatif.errors.length > 0 && (
                  <p className="text-t12 text-fg-muted" data-basket="whatif-note">Your open positions could not be added: {numbers.whatif.errors[0]}</p>
                )}
                {/* UI-28 U1.2: the payoff in words is on demand (ⓘ Details), never a paragraph under the chart. */}
                <Details id="basket.payoff-words" label="In plain words" className="mt-0"><p data-basket="plain-words">{payoffSentence(numbers, underlying)}</p></Details>
                <RiskLineV2 line={ext ? riskLine(ext.max_loss === null ? null : Math.abs(ext.max_loss), ext.unbounded_loss, budget) : null} />
                {checks && <RiskChecksV2 testId="basket" lines={[...checks, marginLine(hedge?.with_hedge.value ?? numbers.margin.value, budget)]} />}
                <dl className="rounded-control border border-subtle px-space-3">
                  <Figure label={numbers.net_premium >= 0 ? "Net premium received" : "Net premium paid"} testId="net" hint="premium">{moneyText(Math.abs(numbers.net_premium))}</Figure>
                  <Figure label="Max profit" testId="max-profit">{ext ? (ext.unbounded_profit ? "Unlimited" : moneyText(ext.max_profit)) : "See the chart"}</Figure>
                  <Figure label="Max loss" testId="max-loss">{ext ? (ext.unbounded_loss ? "Unlimited" : moneyText(ext.max_loss)) : "See the chart"}</Figure>
                  <Figure label="Breakevens" testId="breakevens" hint="breakeven">{numbers.breakevens?.length ? numbers.breakevens.map((b) => formatNumber(Math.round(b), 0)).join(" · ") : "–"}</Figure>
                  <Figure label="Probability of profit" testId="pop" sub="Model estimate" hint="pop">{`${(numbers.summary.pop * 100).toFixed(1)}%`}</Figure>
                  {pair && (
                    // TERM-2 R4: required (the broker's number through his own session, else the labelled estimate) and
                    // available (the Terminal status funds) - re-read on every lot change.
                    <>
                      <Figure label={pair.estimate ? "Margin required (estimate)" : "Margin required"} testId="margin-required" sub={pair.label} hint="margin">
                        {pair.required !== null ? moneyText(pair.required) : "From your broker"}
                      </Figure>
                      <Figure label="Available" testId="margin-available" sub={pair.available_note}>
                        {pair.available !== null ? moneyText(pair.available) : "–"}
                      </Figure>
                      {pair.free_after !== null && (
                        <Figure label="Left after" testId="margin-left"><Signed value={pair.free_after} kind="money" /></Figure>
                      )}
                    </>
                  )}
                  {hedge && !pair && (
                    <Figure label="Margin (estimate)" testId="margin" hint="margin" sub={hedge.with_hedge.value === null ? hedge.with_hedge.basis : undefined}>
                      {hedge.with_hedge.value !== null ? moneyText(hedge.with_hedge.value) : "From your broker"}
                    </Figure>
                  )}
                  {hedge?.without_hedge && (
                    <Figure label="Without the hedge legs" testId="margin-unhedged" sub={hedge.without_hedge.value === null ? hedge.without_hedge.basis : undefined}>
                      {hedge.without_hedge.value !== null ? moneyText(hedge.without_hedge.value) : "From your broker"}
                    </Figure>
                  )}
                </dl>
                {g && (
                  <dl className="grid grid-cols-4 gap-space-2 rounded-control bg-surface-2 px-space-2 py-space-2 text-center" aria-label="The basket's Greeks" data-basket="greeks">
                    {([["Delta", g.delta.toFixed(1), "delta"], ["Gamma", g.gamma.toFixed(3), "gamma"], ["Theta", g.theta.toFixed(0), "theta"], ["Vega", g.vega.toFixed(0), "vega"]] as const).map(([k, v, term]) => (
                      <div key={k} className="min-w-0"><dt className="flex items-center justify-center gap-space-1 text-t12 text-fg-muted">{k}<TermHint term={term} floating align={term === "vega" ? "end" : "start"} /></dt><dd className="truncate font-tabular text-t14 text-fg">{v}</dd></div>
                    ))}
                  </dl>
                )}
                {hedge && <p className="text-t12 text-fg-muted">{numbers.disclaimer}</p>}
              </>
            )}
          </section>
        )}

        {tool === "save" && (
          <section aria-label="Save this basket" className="space-y-space-2 rounded-control border border-subtle p-space-3" data-basket="save">
            <label htmlFor={`${idPrefix}-name`} className="block text-t12 font-medium text-fg-muted">Name</label>
            <div className="flex gap-space-2">
              <input id={`${idPrefix}-name`} value={saveName} maxLength={40} onChange={(e) => on.onSaveName(e.target.value)} className={FIELD} data-basket="save-name" />
              <button type="button" onClick={on.onSave} disabled={!saved || !legs.length} className={TOOL} data-basket="save-confirm">Save</button>
            </div>
          </section>
        )}
        {tool === "load" && (
          <section aria-label="Saved baskets" className="space-y-space-2 rounded-control border border-subtle p-space-3" data-basket="load">
            {!saved && <p className="text-t13 text-fg-muted">Loading your saved baskets…</p>}
            {saved && Object.keys(saved.items).length === 0 && <p className="text-t13 text-fg-muted">No saved baskets.</p>}
            <ul className="space-y-space-1">
              {saved && Object.entries(saved.items).map(([id, s]) => (
                <li key={id} className="flex items-center justify-between gap-space-2" data-saved={id}>
                  <span className="min-w-0 truncate text-t14 text-fg">{s.name} <span className="text-t12 text-fg-muted">{s.underlying} · {s.legs.length} legs</span></span>
                  <span className="flex shrink-0 gap-space-1">
                    <button type="button" onClick={() => on.onLoad(id)} className={TOOL} data-saved-load={id}>Load</button>
                    <button type="button" onClick={() => on.onDelete(id)} aria-label={`Delete ${s.name}`} className={TOOL} data-saved-delete={id}><Trash2 size={16} aria-hidden /></button>
                  </span>
                </li>
              ))}
            </ul>
          </section>
        )}

        {legs.length > 0 && exits}

        {tool === "compare" && compare}

        <div className="flex flex-wrap gap-space-2" data-basket="tools">
          <button type="button" className={TOOL} onClick={() => on.onTool("save")} disabled={!legs.length} aria-expanded={tool === "save"} data-tool="save"><Save size={16} aria-hidden />Save</button>
          <button type="button" className={TOOL} onClick={() => on.onTool("load")} aria-expanded={tool === "load"} data-tool="load"><FolderOpen size={16} aria-hidden />Load</button>
          <button type="button" className={TOOL} onClick={() => on.onTool("compare")} disabled={!rows.length && !legs.length} aria-expanded={tool === "compare"} data-tool="compare"><Scale size={16} aria-hidden />Compare</button>
          <button type="button" className={TOOL} onClick={on.onBuilder} disabled={!numbers} data-tool="builder"><Layers size={16} aria-hidden />Open in Options Builder</button>
          <button type="button" className={TOOL} onClick={on.onBrokerApp} disabled={!legs.length} data-tool="broker-app"><ExternalLink size={16} aria-hidden />Trade in your broker app</button>
          <button type="button" className={TOOL} onClick={on.onFlip} disabled={!legs.length} data-tool="flip"><ArrowLeftRight size={16} aria-hidden />Flip Buy / Sell</button>
          <button type="button" className={TOOL} onClick={on.onClear} disabled={!legs.length} data-tool="clear"><Trash2 size={16} aria-hidden />Clear</button>
        </div>
      </div>

      {mode && <div className="border-t border-subtle px-space-4 pt-space-2" data-basket="mode-row">{mode.node}</div>}
      {product === null && <p className="border-t border-subtle px-space-4 pt-space-2 text-t13 text-fg-muted" data-basket="product-unset">{PRODUCT_UNSET_TEXT}</p>}
      <div className="flex items-center gap-space-2 border-t border-subtle px-space-4 py-space-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))]">
        <div role="radiogroup" aria-label="Product" className="flex shrink-0 gap-space-1 rounded-control bg-surface-2 p-space-1" data-basket="product">
          {(["MIS", "NRML"] as const).map((p) => (
            <button key={p} type="button" role="radio" aria-checked={product === p} onClick={() => on.onProduct(p)} data-option={p}
              className={cx("min-h-11 rounded-control px-space-3 text-t13 font-semibold", product === p ? "bg-surface-1 text-fg shadow-card" : "text-fg-muted")}>
              {p}
            </button>
          ))}
        </div>
        <button type="button" onClick={on.onReview} disabled={!legs.length || product === null || !!mode?.blocked} data-basket="execute"
          className="min-h-11 flex-1 rounded-control bg-brand px-space-4 text-t15 font-semibold text-on-brand disabled:opacity-50">
          Execute basket
        </button>
      </div>
    </>
  );
}

/** Owner 1 Dec: the current expiry - the nearest in the chain's list on or after today (IST), or null (then the chain's own).
 *  A list read earlier can still hold an expiry that has passed: it is never the current one. */
export function currentExpiry(expiries: readonly ChainExpiry[], today: string = istToday()): string | null {
  return expiries.map((e) => e.date).filter((d) => d >= today).sort()[0] ?? null;
}

function istToday(now: Date = new Date()): string {
  return now.toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });          // YYYY-MM-DD
}

export function expiryWord(date: string): string {
  const d = new Date(`${date}T00:00:00Z`);
  return Number.isNaN(d.getTime()) ? date : d.toLocaleDateString("en-IN", { day: "numeric", month: "short", timeZone: "UTC" });
}

/** BSK-STRIKE: the chain's strikes, low to high, without repeats. Pure. */
export function strikesOf(rows: LiveChain["rows"]): number[] {
  return [...new Set(rows.map((r) => r.strike).filter((k) => Number.isFinite(k) && k > 0))].sort((a, b) => a - b);
}

/** BSK-STRIKE: the next strike down (-1) or up (+1) in the list from this one, or null at the end. Pure. */
export function nextStrike(strikes: readonly number[], strike: number | null, way: -1 | 1): number | null {
  if (strike === null || !strikes.length) return null;
  if (way > 0) return strikes.find((k) => k > strike) ?? null;
  return [...strikes].reverse().find((k) => k < strike) ?? null;
}

function LegRow({ leg: l, n, lotSize, idPrefix, on, expiries = [], strikes = [] }: { leg: BasketLeg; n: number; lotSize: number | null; idPrefix: string; on: BodyHandlers;
  expiries?: readonly ChainExpiry[]; strikes?: readonly number[] }) {
  const buy = l.side === "BUY";
  const choices = expiries.some((e) => e.date === l.expiry) ? expiries : [{ date: l.expiry, kind: "weekly" as const }, ...expiries];
  return (
    <li className="grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-x-space-2 gap-y-space-2 rounded-control border border-subtle px-space-3 py-space-2"
      data-leg={n} data-side={l.side}>
      <button type="button" onClick={() => on.onLeg(l.id, { side: buy ? "SELL" : "BUY" })} aria-label={`Leg ${n}: ${sideWord(l.side)}. Tap to change`}
        className={cx("min-h-11 w-14 rounded-control text-t13 font-semibold text-on-brand", buy ? "bg-up" : "bg-down")} data-leg-side>
        {sideWord(l.side)}
      </button>
      <span className="min-w-0">
        <span className="block truncate text-t14 font-semibold text-fg" data-leg-label>{legLabel(l)}</span>
        <span className="block text-t12 text-fg-muted font-tabular">
          {l.lots === null ? "Lots not entered" : lotSize ? `${formatNumber(l.lots * lotSize, 0)} qty` : `${l.lots} lot${l.lots === 1 ? "" : "s"}`}{l.price ? ` · ${formatPrice(l.price)}` : ""}
        </span>
      </span>
      <button type="button" onClick={() => on.onRemove(l.id)} aria-label={`Remove leg ${n}`} data-leg-remove
        className="flex h-11 w-11 items-center justify-center rounded-control text-fg-muted hover:bg-surface-2 hover:text-fg">
        <X size={16} aria-hidden />
      </button>
      {l.right !== "FUT" && (
        <div className="col-span-3 flex items-center gap-space-2 text-t12 text-fg-muted" data-leg-strike-row>
          <span aria-hidden>Strike</span>
          {(() => {
            const down = nextStrike(strikes, l.strike, -1);
            const up = nextStrike(strikes, l.strike, 1);
            const list = strikes.includes(l.strike) ? strikes : [...strikes, l.strike].sort((a, b) => a - b);
            return (
              <>
                <button type="button" aria-label={`One strike lower on leg ${n}`} disabled={down === null} onClick={() => down !== null && on.onStrike(l.id, down)}
                  className="flex h-11 w-11 shrink-0 items-center justify-center rounded-control border border-border text-fg disabled:opacity-40" data-leg-strike-down><Minus size={14} aria-hidden /></button>
                <Combobox id={`${idPrefix}-strike`} label={`Strike of leg ${n}`} value={String(l.strike)} className="min-w-0 flex-1" searchable
                  dataAttrs={{ "data-leg-strike": "true" }} onChange={(v) => on.onStrike(l.id, Number(v))}
                  options={list.map((k) => ({ value: String(k), label: `${formatNumber(k, k % 1 ? 1 : 0)} ${l.right}` }))} />
                <button type="button" aria-label={`One strike higher on leg ${n}`} disabled={up === null} onClick={() => up !== null && on.onStrike(l.id, up)}
                  className="flex h-11 w-11 shrink-0 items-center justify-center rounded-control border border-border text-fg disabled:opacity-40" data-leg-strike-up><Plus size={14} aria-hidden /></button>
              </>
            );
          })()}
        </div>
      )}
      {on.onExpiry && choices.length > 1 && (
        <div className="col-span-3 flex items-center gap-space-2 text-t12 text-fg-muted">
          <span aria-hidden>Expiry</span>
          <Combobox id={`${idPrefix}-expiry`} label={`Expiry of leg ${n}`} value={l.expiry} className="min-w-0 flex-1" dataAttrs={{ "data-leg-expiry": "true" }}
            onChange={(v) => on.onExpiry?.(l.id, v)}
            options={choices.map((e) => ({ value: e.date, label: `${expiryWord(e.date)}${e.kind === "monthly" ? " (monthly)" : ""}` }))} />
        </div>
      )}
      <div className="col-span-3 grid grid-cols-[auto_minmax(0,1fr)_minmax(0,1fr)] items-end gap-space-2">
        <div className="flex items-center gap-space-1" aria-label={`Lots of leg ${n}`}>
          <button type="button" aria-label={`One lot less on leg ${n}`} disabled={l.lots === null || l.lots <= 1} onClick={() => l.lots !== null && on.onLeg(l.id, { lots: Math.max(1, l.lots - 1) })}
            className="flex h-11 w-11 items-center justify-center rounded-control border border-border text-fg disabled:opacity-40" data-leg-less><Minus size={14} aria-hidden /></button>
          {/* M68 PR-2 (TS1-022): an empty leg asks for its lots here - never a pre-chosen 1. */}
          <input aria-label={`Lots of leg ${n}`} inputMode="numeric" value={l.lots ?? ""} placeholder="Lots" data-leg-lots
            aria-invalid={l.lots === null ? true : undefined}
            onChange={(e) => on.onLeg(l.id, { lots: legLotsOf(e.target.value) })}
            className="h-11 w-12 rounded-control border border-border bg-surface-2 text-center text-t14 font-tabular text-fg focus:border-brand focus:outline-none" />
          <button type="button" aria-label={`One lot more on leg ${n}`} disabled={l.lots !== null && l.lots >= 500} onClick={() => on.onLeg(l.id, { lots: Math.min(500, (l.lots ?? 0) + 1) })}
            className="flex h-11 w-11 items-center justify-center rounded-control border border-border text-fg disabled:opacity-40" data-leg-more><Plus size={14} aria-hidden /></button>
        </div>
        <label className="min-w-0 text-t12 text-fg-muted">
          Price
          <input inputMode="decimal" id={`${idPrefix}-price`} defaultValue={l.price ?? ""} key={`p${l.price ?? ""}`} className={FIELD} data-leg-price
            onBlur={(e) => on.onLeg(l.id, { price: num(e.target.value) })} />
        </label>
        {needsStop(l) ? (
          <label className="min-w-0 text-t12 text-fg-muted">
            Stop-loss
            <input inputMode="decimal" id={`${idPrefix}-stop`} defaultValue={l.stopLoss ?? ""} key={`s${l.stopLoss ?? ""}`} className={FIELD} data-leg-stop
              onBlur={(e) => on.onLeg(l.id, { stopLoss: num(e.target.value) })} />
          </label>
        ) : <span aria-hidden />}
      </div>
    </li>
  );
}

/** The "Before you place" lines of the basket's confirm step (M76 MP-0: also what the basket's report counts). */
export function confirmRiskLines(p: BasketPreview, budget?: RiskBudget | null, checks?: readonly (RiskLine | null)[]): (RiskLine | null)[] {
  const ext = p.totals?.extremes ?? null;
  const hedge = p.totals?.margin.hedge ?? null;
  return [ext ? riskLine(ext.max_loss === null ? null : Math.abs(ext.max_loss), ext.unbounded_loss, budget) : null,
    ...(checks ?? []), checks ? marginLine(hedge?.with_hedge.value, budget) : null];
}

/** The confirm step: every leg as it would be placed (hedge legs first), the total margin and max loss (no state). */
export function ConfirmView({ preview: p, busy, onBack, onPlace, budget, checks, exitWords: exitLine, card, showMode = false }: {
  preview: BasketPreview | null; busy: boolean; onBack: () => void; onPlace: () => void;
  /** LIVE-2 (ui_v2): the mode in large text first, as on the ticket's confirm step. */
  showMode?: boolean;
  /** M76 MP-2: with the check card, its lines replace "Before you place" (one card, amendment 5). */
  card?: TicketCard;
  /** SX5: the exits for this strategy in plain words (absent: the line is left out). */
  exitWords?: ReactNode;
  /** 8b-d: the risk line beside the total max loss (information only: the button reads `can_execute` alone). */
  budget?: RiskBudget | null;
  /** 8b slice 4: the events and liquidity parts (the margin part is added from the totals). */
  checks?: readonly (RiskLine | null)[];
}) {
  const hedge = p?.totals?.margin.hedge ?? null;
  const ext = p?.totals?.extremes ?? null;
  return (
    <>
      <div className="min-h-0 flex-1 space-y-space-3 overflow-y-auto px-space-4 py-space-3" data-basket="confirm">
        {!p && <p className="text-t14 text-fg-muted">Checking every leg at the live price…</p>}
        {p && (
          <>
            {showMode && <ConfirmModeLine mode={p.mode} what="orders" testId="basket" />}
            <p className="text-t13 text-fg-muted">The order they are placed in: hedge legs first, then the sold legs, each at the live price.</p>
            <ol className="space-y-space-2" data-basket="confirm-legs">
              {p.legs.map((r) => {
                const issues = [...r.errors, ...r.refusals];
                return (
                  <li key={r.seq} className="rounded-control border border-subtle px-space-3 py-space-2" data-confirm-leg={r.seq} data-role={r.role}>
                    <div className="flex items-center justify-between gap-space-2">
                      <span className="min-w-0 truncate text-t14 font-semibold text-fg">
                        {r.seq}. {sideWord(r.side)} {r.label}
                      </span>
                      <span className="shrink-0 rounded-pill bg-surface-2 px-space-2 text-t12 text-fg-muted">{r.role === "hedge" ? "Hedge" : "Sold leg"}</span>
                    </div>
                    <p className="text-t13 text-fg-muted font-tabular">
                      {r.units ? `${formatNumber(r.units, 0)} qty` : `${r.lots} lot(s)`} · {r.fill_price !== null ? `at ${formatPrice(r.fill_price)}` : "no fill price"}
                      {r.stop_loss ? ` · stop ${formatPrice(r.stop_loss)}` : ""}
                    </p>
                    {issues.length > 0 && <ul className="mt-space-1 space-y-space-1 text-t13 text-warn">{issues.map((x) => <li key={x}>{x}</li>)}</ul>}
                  </li>
                );
              })}
            </ol>
            {exitLine && (
              <div className="rounded-control border border-subtle bg-surface-2 px-space-3 py-space-2" data-basket="confirm-exits">
                <p className="text-t13 font-semibold text-fg">Exits for this strategy</p>
                <p className="text-t13 text-fg">{exitLine}</p>
              </div>
            )}
            {p.smart && <SmartConfirmV2 smart={p.smart} />}
            <dl className="rounded-control border border-subtle px-space-3" data-basket="confirm-totals">
              {!p.smart && (
                <Figure label="Total margin (estimate)" testId="total-margin" sub={hedge && hedge.with_hedge.value === null ? hedge.with_hedge.basis : undefined}>
                  {hedge && hedge.with_hedge.value !== null ? moneyText(hedge.with_hedge.value) : "From your broker"}
                </Figure>
              )}
              <Figure label="Max loss" testId="total-max-loss">{ext ? (ext.unbounded_loss ? "Unlimited" : moneyText(ext.max_loss)) : "See the chart"}</Figure>
              {p.totals && <Figure label="Charges to open (estimate)" testId="total-charges">{moneyText(p.totals.costs)}</Figure>}
            </dl>
            {card ? (
              <CheckCardV2 testId="basket-confirm" lines={card.lines} pending={card.pending} others={card.others} asking={card.asking} expanded={card.expanded}
                onExpand={card.setExpanded} onEdit={card.onEdit} onDontShow={card.onDontShow} onAccept={card.onAccept} />
            ) : <RiskChecksV2 testId="basket-confirm" lines={confirmRiskLines(p, budget, checks)} />}
            {p.totals_errors.length > 0 && <p className="text-t13 text-fg-muted">{p.totals_errors[0]}</p>}
            {p.refusals.length > 0 && (
              <ul role="alert" className="space-y-space-1 rounded-control bg-warn-tint px-space-3 py-space-2 text-t13 text-warn" data-basket="confirm-refusals">
                {p.refusals.map((x) => <li key={x}>{x}</li>)}
              </ul>
            )}
          </>
        )}
      </div>
      <div className="flex flex-wrap gap-space-2 border-t border-subtle px-space-4 py-space-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))]">
        {/* Owner bug 29 Oct: "Cannot place" with its reason off screen - the first reason sits right above the buttons,
            as on the single-order ticket, with the link to the user's own limits when it is one of them. */}
        {(() => {
          const why = p ? basketBlockedBy(p) : null;
          return why && (
            <p className="basis-full text-t13 text-fg" data-basket="blocked-by">
              {why.text}{why.link && <> <InPlaceLink to={why.link} className="font-medium text-brand underline" data-basket="change-limits">Change limit</InPlaceLink></>}
            </p>
          );
        })()}
        <button type="button" onClick={onBack} data-basket="back" className="min-h-11 rounded-control border border-border px-space-4 text-t14 font-semibold text-fg">Back</button>
        <button type="button" onClick={onPlace} disabled={busy || !p?.can_execute} data-basket="place"
          className="min-h-11 flex-1 rounded-control bg-brand px-space-4 text-t15 font-semibold text-on-brand disabled:opacity-50">
          {busy ? "Placing…" : p?.confirm_label ?? "Cannot place"}
        </button>
      </div>
    </>
  );
}

/** What happened to each leg, in plain words, and what the user can do (no state). */
export function ResultView({ result: r, onRemaining, onEdit, onClear, onClose, api = basketApi }: {
  result: BasketResult; onRemaining: () => void; onEdit: () => void; onClear: () => void; onClose: () => void;
  /** TM Part 7: "Close the filled legs" of an incomplete basket. */
  api?: Pick<BasketApi, "closeFilled">;
}) {
  const left = r.legs.some((l) => l.status !== "PLACED");
  // TM Part 7 (flag smart_execution): the incomplete state carries its own two choices.
  const incomplete = r.state === "INCOMPLETE";
  return (
    <>
      <div className="min-h-0 flex-1 space-y-space-3 overflow-y-auto px-space-4 py-space-3" data-basket="result" data-status={r.status}>
        <p role="status" className={cx("rounded-control px-space-3 py-space-3 text-t14", r.status === "PLACED" ? "bg-surface-2 text-fg" : "bg-warn-tint text-warn")}>
          {resultHeadline(r)}
        </p>
        {r.reasons.length > 0 && <ul className="space-y-space-1 text-t13 text-warn">{r.reasons.map((x) => <li key={x}>{x}</li>)}</ul>}
        {[r.exits, ...(r.more_exits ?? [])].map((x, i, all) => x && (
          <p key={i} className={cx("rounded-control px-space-3 py-space-2 text-t13", x.status === "ARMED" ? "bg-surface-2 text-fg" : "bg-warn-tint text-warn")}
            data-basket="result-exits" data-exits-status={x.status}>
            {x.status === "ARMED" ? <ExitResultV2 exits={x} />
              : `Strategy exit not set: ${x.reason}. ${all.some((y, j) => j !== i && y?.status === "ARMED") ? "The other strategy exits stand." : "The legs keep their own stops."}`}
          </p>
        ))}
        <ol className="space-y-space-2">
          {r.legs.map((l) => (
            <li key={l.seq} className="rounded-control border border-subtle px-space-3 py-space-2" data-result-leg={l.seq} data-leg-status={l.status}>
              <div className="flex items-center justify-between gap-space-2">
                <span className="min-w-0 truncate text-t14 font-semibold text-fg">{l.seq}. {sideWord(l.side)} {l.label}</span>
                <span className={cx("shrink-0 rounded-pill px-space-2 text-t12 font-semibold", l.status === "PLACED" ? "bg-surface-2 text-fg" : "bg-warn-tint text-warn")}>
                  {STATUS_WORD[l.status]}
                </span>
              </div>
              {l.filled && <p className="text-t13 text-fg-muted font-tabular">{formatNumber(l.filled.quantity, 0)} qty at {formatPrice(l.filled.price)}</p>}
              {l.reasons.length > 0 && <ul className="mt-space-1 space-y-space-1 text-t13 text-warn">{l.reasons.map((x) => <li key={x}>{x}</li>)}</ul>}
            </li>
          ))}
        </ol>
        {incomplete && <IncompleteV2 message={r.message ?? resultHeadline(r)} filledTradeIds={r.filled_trade_ids ?? []}
          pendingCount={r.legs.filter((l) => l.status !== "PLACED").length} onCompleteRest={onRemaining} api={api} />}
        {!incomplete && r.next_steps.length > 0 && <ul className="space-y-space-1 text-t13 text-fg" data-basket="next-steps">{r.next_steps.map((x) => <li key={x}>{x}</li>)}</ul>}
      </div>
      <div className="flex flex-wrap gap-space-2 border-t border-subtle px-space-4 py-space-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))]">
        {left && r.placed > 0 && !incomplete && (
          <button type="button" onClick={onRemaining} data-basket="remaining" className="min-h-11 flex-1 rounded-control bg-brand px-space-4 text-t14 font-semibold text-on-brand">
            Place the remaining legs
          </button>
        )}
        {r.placed === 0 && (
          <button type="button" onClick={onEdit} data-basket="edit" className="min-h-11 flex-1 rounded-control border border-border px-space-4 text-t14 font-semibold text-fg">
            Back to the basket
          </button>
        )}
        {r.status === "PLACED" && (
          <button type="button" onClick={onClear} data-basket="clear-done" className="min-h-11 flex-1 rounded-control border border-border px-space-4 text-t14 font-semibold text-fg">
            Clear the basket
          </button>
        )}
        <button type="button" onClick={onClose} data-basket="done" className="min-h-11 flex-1 rounded-control border border-border px-space-4 text-t14 font-semibold text-fg">Done</button>
      </div>
    </>
  );
}

/** SX / F3: the strategy exit set on the filled legs - a ₹ stop and target as the shared signed value, else the words. */
function ExitResultV2({ exits: x }: { exits: Extract<NonNullable<BasketResult["exits"]>, { status: "ARMED" }> }) {
  if (x.measure !== "MTM_INR" || (x.stop_now == null && x.target_value == null)) {
    return <>{`Strategy exit set on the filled legs: ${x.words} Change or remove it on Positions.`}</>;
  }
  return (
    <span title={x.words}>
      Strategy exit set on the filled legs
      {x.stop_now != null && <>: stop at <Signed value={x.stop_now} /></>}
      {x.target_value != null && <>{x.stop_now != null ? ", target " : ": target "}<Signed value={x.target_value} /></>}
      . Change or remove it on Positions.
    </span>
  );
}
