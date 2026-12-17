import { ExitAllV2, exitableRows, type ExitAllHooks } from "./ExitAllV2";
import { AskAiAbout } from "../copilot/AskAiAbout";
import { ArrowDownRight, ArrowUpRight, ChartCandlestick, Layers, Plus, RefreshCcw, SlidersHorizontal } from "lucide-react";
import { Suspense, lazy, useEffect, useId, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router";
import { InPlaceLink } from "../inplace/InPlaceLink";
import { useInPlace } from "../inplace/context";
import { api } from "../api/client";
import { errorSentence } from "../api/errors";
import { useAuth } from "../auth/AuthContext";
import ContractNoteCard from "../components/ContractNoteCard";
import PaperAccountCard from "../components/PaperAccountCard";
import PaperTicketCard from "../components/PaperTicketCard";
import { CardV2, ChipV2, EmptyStateV2, LoadFailedV2, LoadingRowsV2, toneClass } from "../dashboard/CardV2";
import { useColourV2 } from "../ui/colourV2";
import { DirectionChip } from "../ui/DirectionChip";
import { Chip } from "../ui/Chip";
import { Signed } from "../ui/Signed";
import { signTone } from "../dashboard/model";
import { dataOf, usePolled, type Loadable } from "../dashboard/useDashboardData";
import {
  addSide, adjustHref, contractsApi, countdown, groupRows, groupTitle, isFnoPosition, known, positionItem, positionTarget, type ContractFacts, type GroupedLegs,
  type PositionGroup,
} from "../fno/contracts";
import { CaptureLineV2, CompareButtonV2, StructureAlertV2 } from "../fno/PositionInsightsV2";
import { posLeg, type PosLeg } from "../fno/positionInsights";
import { canExitPart, canReverse } from "../fno/positionActions";
import type { CockpitUnit } from "../fno/cockpit";
import type { Side } from "../fno/api";
import type { TicketTarget } from "../fno/ticketModel";
import { itemKey } from "../chart/watchlistsV2";
import DecisionToolsCard from "../progression/DecisionToolsCard";
import ExperienceCard from "../progression/ExperienceCard";
import type { PageProps } from "../routes";
import type { PositionGreeks, TradeRecord } from "../types";
import { BrokerGateView, CONNECT_BROKER_PATH, SIGN_IN_PATH, useBrokerLogin } from "../ui/BrokerGate";
import { useBrokerSession } from "../ui/brokerSession";
import { EMPTY, formatINR, formatNumber, formatPrice, formatSignedINR, formatTimeIST } from "../ui/format";
import { PageIntro } from "../ui/PageIntro";
import { PageFootnote } from "../ui/numbersFirst";
import { TermHint } from "../ui/TermHint";
import { useFeatures } from "../ui/useFeatures";
import { BrokerCheckV2 } from "./BrokerCheckV2";
import { liveAvailableFrom } from "../settings/useLiveAvailable";
import { liveHiddenFrom } from "../settings/useLiveHidden";
import PageDishV2 from "../growth/PageDishV2";
import {
  NO_STOP, closedBetween, closedRows, closedToday, earlierRange, closedText, exitConfirmText, failedText, heldRows, holdingTiles, openCaption, type ClosedRow, type HeldRow,
} from "./model";
import BrokerBookV2 from "./BrokerBookV2";
import { BUTTON_SECONDARY, FIELD, NoteV2, PageTitleV2, TileV2, TilesV2 } from "./PartsV2";
import { LiveBadge, PaperBadge } from "../ui/PaperBadge";
import { showsPaper } from "../ui/paperWords";
import { AccountFilterV2, accountLabels, inAccount } from "./accountViews";
import { SettlementWarningsV2 } from "../fno/SmartExecutionV2";
import ExpiryChecklistV2 from "../fno/ExpiryChecklistV2";
import IncompleteOrdersV2 from "../fno/IncompleteOrdersV2";
import CostMeterV2 from "./CostMeterV2";
import ClosedPositionsV2 from "./ClosedPositionsV2";
import { CombinedExitBarV2, ExitShortSheetV2, useCombinedExits } from "../fno/CombinedExitV2";
import { chipText, exitParam, type CombinedExit } from "../fno/combinedExit";
import { GroupExitSheetV2 } from "../fno/GroupExitsV2";
import type { GroupExitAsk } from "../fno/groupExits";
import type { RollAsk } from "../fno/roll";
import { areaWords } from "../fno/strikeArea";
import type { MyDayArea } from "../dashboard/myDay";
import type { EodClose } from "../api/eod";
import { NoBrokerLine } from "../ui/ConnectLive";
import { lastCloseText } from "../ui/lastClose";
import { useEodCloses } from "../ui/useEodCloses";

const NO_SYMBOLS: readonly string[] = [];

// N1 F3 (flag portfolio_risk): the portfolio risk card is its own chunk, loaded only while the flag is on.
const PortfolioRiskCard = lazy(() => import("../portfolio/PortfolioRiskCard"));
const NotMovingV2 = lazy(() => import("../risk/NotMovingV2"));
// FNO-4: the ONE order ticket (PAPER), loaded only when Add is tapped on an F&O position.
const OrderTicketV2 = lazy(() => import("../fno/OrderTicketV2"));
// 8b-g: "Compare a change", loaded only when it is opened.
const AdjustCompareV2 = lazy(() => import("../fno/CompareV2").then((m) => ({ default: m.AdjustCompareV2 })));
// 8b slice 3: the F&O cockpit (read only) and the auto journal drafts, loaded only while F&O PAPER trading is on.
// 8b slice 4: the cockpit as a desk (chart + chain + basket beside it on a desktop; a quick switch on a phone).
const CockpitDeskV2 = lazy(() => import("../fno/CockpitDeskV2"));
const JournalDraftsV2 = lazy(() => import("../fno/JournalDraftsV2"));

const REFRESH_MS = 30_000;
const every = (ms: number) => () => ms;
const CLOSED_SHOWN = 10;

type Notice = { kind: "done" | "info" | "warn"; text: string } | null;

/**
 * UI2-9a (UI v2 proposal §2 row 14, §8, §9, §13 UI-11): My positions - "What do I hold and how is it doing?". Shown only
 * while `ui_v2` is on (the v2 shell picks it for /positions, src/shell/pagesV2.ts); with the flag off today's
 * PositionsPage renders exactly as before.
 *
 * Top to bottom: the summary tiles (open positions, open P&L, booked today, risk at the stops), the open positions as a
 * list (no table, so nothing scrolls sideways on a phone), the option Greeks when an option is held, the closed trades,
 * then the paper account and its tools (today's cards, unchanged, each behind its own flag).
 *
 * Exits (ADR-0004): "Exit now" is a neutral button (UI-11) that keeps today's handler and confirm exactly, is never
 * disabled by this page, and stays reachable in every broker state. This page shows the broker states itself (it is in
 * OWN_BROKER_STATES): while no broker session is usable (or still being checked) the gate says what is missing, and below
 * it the trader's own open positions - their real records at the entry price, with no price or P&L columns and nothing
 * made up - keep their exit buttons, and the paper account keeps "Pause new PAPER entries". The
 * page places no entry order of its own and the AI never places one (ADR-0006).
 */
export default function PositionsV2(_props: PageProps = {}) {
  const { user } = useAuth();
  const navigate = useNavigate();
  const inPlace = useInPlace();   // M75 NAV-5b: Connect your broker opens the broker drawer in place
  const features = useFeatures();
  // Z3: "Exit now" exists only with approval-only entries or the PAPER account on (otherwise exits run automatically).
  const exitNowOn = features.on("approval_only_entries") || features.on("paper_account");
  const portfolioRiskOn = features.on("portfolio_risk");
  const canTrade = !!user && user.role !== "VIEWER";
  const liveHidden = liveHiddenFrom(features);

  const { state: broker, refresh: refreshBroker } = useBrokerSession();
  const connected = broker.kind === "connected";
  const signedIn = !!user;
  const [positions, reloadPositions] = usePolled(api.listPositions, every(REFRESH_MS), signedIn);
  const [trades, reloadTrades] = usePolled(api.listTrades, every(REFRESH_MS * 2), signedIn && connected);
  const [exposure, reloadExposure] = usePolled(() => api.portfolioExposure(true), every(REFRESH_MS), signedIn && connected);
  const reload = () => { reloadPositions(); reloadTrades(); reloadExposure(); };
  const login = useBrokerLogin(() => { refreshBroker(); reload(); });
  const [notice, setNotice] = useState<Notice>(null);
  // M45 MB-7 (flags `ui_v2` + `multi_account`): the simulated PAPER account of each row and a filter by account.
  const accountsOn = features.on("multi_account");
  const [account, setAccount] = useState<string | null>(null);

  const list = dataOf(positions);
  const rows = useMemo(() => heldRows(list ?? [], dataOf(exposure)), [list, exposure]);

  // Z3 "Exit now": closes a PAPER position at once, at the live price or the last price seen - never a typed price.
  // LIVE positions are closed in the broker app. Today's handler and confirm, unchanged (UI-11).
  async function exitNow(p: TradeRecord) {
    if (!window.confirm(exitConfirmText(p))) return;
    try {
      const result = await api.exitNow(p.id);
      const first = result.closed[0];
      setNotice({ kind: "done", text: `${p.symbol}: ${closedText(first?.exit_price, first?.pnl, first?.exit_reason)}` });
      reload();
    } catch (e) {
      setNotice({ kind: "warn", text: failedText(`${p.symbol} was not closed.`, e) });
    }
  }

  async function checkPrice(p: TradeRecord, price: number) {
    try {
      const result = await api.markPrice(p.id, price);
      setNotice(result.closed
        ? { kind: "done", text: `${p.symbol}: ${closedText(result.exit_price, result.pnl, result.exit_reason)}` }
        : { kind: "info", text: `${p.symbol} is still open: ${formatPrice(price)} does not reach its stop or target.` });
      if (result.closed) reload();
    } catch (e) {
      setNotice({ kind: "warn", text: failedText(`We could not check the price of ${p.symbol}.`, e) });
    }
  }

  async function closedAtBroker(p: TradeRecord, price: number) {
    try {
      const result = await api.closedAtBroker(p.id, price);
      setNotice({ kind: "done", text: `${p.symbol}: ${closedText(result.exit_price, result.pnl, result.exit_reason)}` });
      reload();
    } catch (e) {
      setNotice({ kind: "warn", text: failedText(`${p.symbol} was not recorded as closed.`, e) });
    }
  }

  const byId = new Map((list ?? []).map((p) => [p.id, p]));
  const labels = accountsOn ? accountLabels(list) : [];
  const chosen = account !== null && labels.includes(account) ? account : null;
  const shownRows = chosen === null ? rows : rows.filter((r) => inAccount(byId.get(r.id), chosen));
  const accountFilter = <AccountFilterV2 labels={labels} value={chosen} onChange={setAccount} />;
  // FNO-4 (owner order section 8): Add / Adjust on F&O PAPER positions and the legs placed together, with the PAPER
  // account on (the ticket's own routes answer 404 without it). Exit stays the handler above, never blocked here.
  const fnoOn = features.on("paper_account") && canTrade;
  const fno = useFnoPositions(list, fnoOn && signedIn);
  const [ticket, setTicket] = useState<{ target: TicketTarget; side: Side } | null>(null);
  // 8b slice 2: "Tell me when" (an alert of the existing alert rules, `screener_v2`) and "Compare a change" - information only.
  const [compare, setCompare] = useState<CompareTarget | null>(null);
  // TT-8: "Exit this leg" / "Exit the whole group" on the legs of one basket - exits, never disabled here (ADR-0004).
  const [groupExit, setGroupExit] = useState<GroupExitAsk | null>(null);
  const groupSheet = (
    <GroupExitSheetV2 ask={groupExit} onClose={() => setGroupExit(null)}
      onDone={(text, ok) => { setGroupExit(null); setNotice({ kind: ok ? "done" : "warn", text }); reload(); }} />
  );
  // CX6: "Set combined stop-loss" and the active combined exits as chips (PAPER account on; the routes answer 404 otherwise).
  const combined = useCombinedExits(fnoOn && signedIn);
  // CX-F2: the CRITICAL notice's "Exit short now" opens /positions?exit=<id>: one confirm, then that position's own exit
  // (never blocked, ADR-0004). Shown in every broker state, like every exit on this page.
  const location = useLocation();
  const exitId = exitParam(location.search);
  const [shortAsk, setShortAsk] = useState<TradeRecord | null>(null);
  const [asked, setAsked] = useState<number | null>(null);
  useEffect(() => {
    if (exitId === null || asked === exitId || !canTrade || positions.status !== "ok") return;
    setAsked(exitId);
    const p = (list ?? []).find((x) => x.id === exitId);
    if (p) setShortAsk(p);
    else setNotice({ kind: "info", text: "That position is already closed." });
  }, [exitId, asked, canTrade, positions.status, list]);
  const shortSheet = (
    <ExitShortSheetV2 trade={shortAsk} onClose={() => setShortAsk(null)}
      onDone={(text, ok) => { setShortAsk(null); setNotice({ kind: ok ? "done" : "warn", text }); reload(); }} />
  );
  const actions: RowActions = {
    exitNowOn, canTrade, onExit: exitNow, onCheck: checkPrice, accounts: accountsOn, onClosedAtBroker: closedAtBroker,
    group: fnoOn ? { onLeg: (p, hedge) => setGroupExit({ kind: "leg", tradeId: p.id, symbol: p.symbol, hedge, warning: null }),
      onGroup: (tradeId, title, legs) => setGroupExit({ kind: "group", tradeId, title, legs }) } : undefined,
    fno: fnoOn ? { facts: fno.facts, onAdd: (target, side) => setTicket({ target, side }), alertsOn: features.on("screener_v2"), onCompare: setCompare } : undefined,
    combined: combinedByLeg(combined.list),
  };

  // M86 D2: no broker stored - each open position's last end-of-day close (NSE's files), read once per set of symbols.
  const lastCloses = useEodCloses(broker.kind === "no-broker" && signedIn ? (list ?? []).map((p) => p.symbol) : NO_SYMBOLS);

  if (!connected) {
    return (
      <div className="mx-auto w-full space-y-space-4 md:space-y-space-6" data-page="positions-v2">
        <PageTitleV2 title="My positions" subtitle="What you hold now and how it is doing." />
        {/* M86 D3: no broker stored - one line with the in-place connect button (the positions below show the last close). */}
        {broker.kind === "no-broker" && signedIn ? <NoBrokerLine testId="positions">Prices are the last close from NSE&apos;s end-of-day files.</NoBrokerLine> : (
          <div>
            <BrokerGateView state={broker} onConnect={() => inPlace.open(CONNECT_BROKER_PATH)} onSignIn={() => navigate(SIGN_IN_PATH)}
              onLogin={login.login} onRetry={refreshBroker} busy={login.busy} error={login.error} codeStep={login.codeStep} onSubmitCode={login.submitCode}
              positionsShown={signedIn} />
          </div>
        )}
        {signedIn && (
          // Shown whatever the broker state - even while the broker check is still running or never answers - so the
          // trader's own paper positions keep their exits and the paper account keeps its pause (ADR-0004).
          <div className="space-y-space-4">
            {notice && <NoteV2 kind={notice.kind} testId="action">{notice.text}</NoteV2>}
            <CardV2 title="Your open positions" count={list?.length} testId="exits">
              {positions.status === "loading" ? <LoadingRowsV2 /> : positions.status === "error" ? <LoadFailedV2 what="your positions" /> : rows.length === 0 ? (
                <EmptyStateV2 text="All positions are closed." />
              ) : (
                <>
                  {/* UX-15: one chip, not a sentence (the Exit button below each paper position says the rest). */}
                  {broker.kind !== "no-broker" && <div className="mb-space-3"><Chip tone="warn" variant="meaning" icon="!" name="no-price">Live prices: connect your broker</Chip></div>}
                  {accountFilter}
                  <PositionList rows={shownRows} byId={byId} actions={actions} prices={false} groups={fno.groups} lastCloses={lastCloses}
                    exitAll={{ onChanged: reload, onNote: (text, ok) => setNotice({ kind: ok ? "done" : "warn", text }) }} />
                  {groupSheet}
                </>
              )}
            </CardV2>
            {/* SLIP-ZERO item 1: his closed positions are his own records - shown whatever the broker state */}
            <ClosedPositionsV2 on={signedIn} />
            <PaperAccountCard canTrade={canTrade} />
          </div>
        )}
        {shortSheet}
      </div>
    );
  }

  const tiles = holdingTiles(list, dataOf(exposure));
  // 8b-i: the F&O cockpit's lines - legs placed together as one, the rest one by one (F&O PAPER positions only).
  const cockpit = fnoOn ? cockpitUnits(rows, byId, actions, fno.groups) : [];
  const hasOptions = (list ?? []).some((p) => p.instrument_kind === "OPTION");

  return (
    <div className="mx-auto w-full space-y-space-4 md:space-y-space-6" data-page="positions-v2">
      <PageIntro id="positions" lines={["Open a position's chart, or exit a paper position at the current price."]} />
      <PageTitleV2 title="My positions" subtitle="What you hold now and how it is doing."
        action={showsPaper([...(list ?? []).map((p) => p.mode), ...(dataOf(trades) ?? []).map((t) => t.mode)]) ? <PaperBadge className="self-start md:self-auto" /> : undefined} />
      {/* Owner 20 Nov: a LIVE pause after a failed LIVE order, with its one action (check with the broker now) */}
      {liveAvailableFrom(features) && <BrokerCheckV2 />}

      <section aria-label="Summary" data-block="summary" data-tour="positions-summary">
        {positions.status === "loading" ? <LoadingRowsV2 rows={2} /> : (
          <TilesV2>
            <TileV2 testId="open" label="Open positions" value={positions.status === "ok" ? String(tiles.open) : EMPTY} sub={positions.status === "ok" ? openCaption(tiles, liveHidden) : undefined} />
            <TileV2 testId="open-pnl" label="Open P&L" hint="open-pnl" value={formatSignedINR(tiles.openPnl)} tone={signTone(tiles.openPnl)}
              sub={tiles.open === 0 ? undefined : tiles.openPnl === null ? "waiting for live prices" : (tiles.priceNote ?? "at live prices")} />
            <TileV2 testId="booked" label="Booked today" hint="booked-pnl" value={formatSignedINR(tiles.booked)} tone={signTone(tiles.booked)} />
            <TileV2 testId="risk" label="Risk at stops" hint="risk-at-stops" value={formatINR(tiles.riskAtStops)}
              sub={tiles.riskPct === null ? undefined : `${formatNumber(tiles.riskPct, 1)}% of capital`} />
          </TilesV2>
        )}
      </section>

      {/* TM Part 7 (flag smart_execution): stock F&O that may settle by delivery, flagged ahead (information only). */}
      {features.on("smart_execution") && signedIn && <SettlementWarningsV2 />}
      {/* AUD-T2 (flag expiry_checklist): positions expiring today or next session - information and a one-tap basket add only. */}
      {features.on("expiry_checklist") && signedIn && <ExpiryChecklistV2 />}
      {/* SE-7 (flag smart_execution): a multi-leg order that stopped half way - his three taps and his rule's countdown. */}
      {features.on("smart_execution") && signedIn && <IncompleteOrdersV2 />}

      {/* MO4 slice 4: the page's ready-made dish (ui_v2 + growth_v2): his risk in plain words, what is coming up. */}
      {features.on("growth_v2") && <PageDishV2 page="positions" />}

      {notice && <NoteV2 kind={notice.kind} testId="action">{notice.text}</NoteV2>}

      {cockpit.length > 0 && (
        <Suspense fallback={null}>
          <CockpitDeskV2 units={cockpit} alertsOn={features.on("screener_v2")} />
        </Suspense>
      )}

      <CardV2 title="Open positions" count={list?.length} testId="positions" tour="positions-list">
        {positions.status === "loading" ? <LoadingRowsV2 /> : positions.status === "error" ? <LoadFailedV2 what="your positions" /> : rows.length === 0 ? (
          <EmptyStateV2 text="All positions are closed." action={{ label: "Find setups", to: "/screener" }} />
        ) : (
          <>
            {fnoOn && (
              <div className="mb-space-3">
                <CombinedExitBarV2 positions={list ?? []} facts={fno.facts} exits={combined.list}
                  onChanged={() => { combined.reload(); reload(); }} onNote={(text, ok) => setNotice({ kind: ok ? "done" : "warn", text })} />
              </div>
            )}
            {accountFilter}
            <PositionList rows={shownRows} byId={byId} actions={actions} groups={fno.groups}
              exitAll={{ onChanged: reload, onNote: (text, ok) => setNotice({ kind: ok ? "done" : "warn", text }) }} />
            {groupSheet}
          </>
        )}
      </CardV2>

      {/* SLIP-ZERO item 1 (owner 14 Dec): one card per closed position, under the open ones */}
      <ClosedPositionsV2 on={signedIn} />

      {shortSheet}
      {ticket && (
        <Suspense fallback={null}>
          <OrderTicketV2 open target={ticket.target} side={ticket.side} onClose={() => setTicket(null)} onPlaced={() => reload()} />
        </Suspense>
      )}
      {compare && (
        <Suspense fallback={null}>
          <AdjustCompareV2 open title={compare.title} legs={compare.legs} adjust={compare.adjust} onClose={() => setCompare(null)} />
        </Suspense>
      )}

      {/* Owner 14 Nov "Ho" (flag broker_book): his own broker's positions, read-only. */}
      {features.on("broker_book") && signedIn && <BrokerBookV2 part="positions" />}

      {hasOptions && <GreeksCardV2 symbolOf={(id) => byId.get(id)?.symbol} />}

      <EarlierTradesV2 trades={trades} onSaved={reloadTrades} />

      {/* Owner 19 Nov ("My trades mdhe anek tabs aahet, tya hide kelelya bre"): the other cards wait folded under one
          line; the choice is remembered in this browser. */}
      <MoreV2>
      {/* SLIP-ZERO item 1: today's closed trades leg by leg, with their journal notes (the cards above are per position) */}
      <ClosedTradesV2 trades={trades} onSaved={reloadTrades} />
      {/* AUD-T7 (flag cost_meter): what charges took from his own closed trades, this year and this month. */}
      {features.on("cost_meter") && signedIn && <CostMeterV2 />}
      {/* M99 P7 (flag risk_options): his own "not moving" flag - information only, nothing is closed by it */}
      {features.on("risk_options") && signedIn && <Suspense fallback={null}><NotMovingV2 refreshKey={list?.length ?? 0} /></Suspense>}

      {fnoOn && (
        <Suspense fallback={null}>
          <JournalDraftsV2 refreshKey={list?.length ?? 0} />
        </Suspense>
      )}

      <section aria-labelledby="paper-tools" className="space-y-space-4" data-block="tools">
        <h2 id="paper-tools" data-tour="positions-tools" className="text-t15 font-semibold text-fg">Paper account and tools</h2>
        <PaperAccountCard canTrade={canTrade} />
        <ExperienceCard canTrade={canTrade} />
        {portfolioRiskOn && <Suspense fallback={null}><PortfolioRiskCard /></Suspense>}
        <DecisionToolsCard />
        <PaperTicketCard canTrade={canTrade} onPlaced={reload} />
        {canTrade && <ContractNoteCard onApplied={reload} />}
      </section>
      </MoreV2>

      {/* UX-11 U5: the page's one footer line (the cards no longer repeat it). UX-11b: no "Phase 0" jargon. */}
      <PageFootnote />
    </div>
  );
}

export interface RowActions {
  exitNowOn: boolean;
  canTrade: boolean;
  onExit: (p: TradeRecord) => void;
  onCheck: (p: TradeRecord, price: number) => void;
  /** Owner 2 Dec: "Closed at my broker" on a LIVE position closed in his broker app (absent: not offered). */
  onClosedAtBroker?: (p: TradeRecord, price: number) => void;
  /** M45 MB-7 (`multi_account`): show the row's simulated PAPER account as a badge. Absent: the row is exactly as before. */
  accounts?: boolean;
  /** TT-8: the legs of one basket - "Exit this leg" (`hedge`: it protects an open sold leg, so the sheet warns first) and
   * "Exit the whole group". Absent: grouped legs keep "Exit now" exactly as before. */
  group?: { onLeg: (p: TradeRecord, hedge: boolean) => void; onGroup: (tradeId: number, title: string, legs: number) => void };
  /** FNO-4: Add / Adjust on an F&O PAPER position (absent: the row is exactly as before). 8b slice 2: the premium kept,
   * "Tell me when" (`alertsOn`: the alert rules' flag) and "Compare a change" - information only, never in place of Exit. */
  fno?: {
    facts: ReadonlyMap<string, ContractFacts>; onAdd: (target: TicketTarget, side: Side) => void; alertsOn?: boolean; onCompare?: (target: CompareTarget) => void;
  };
  /** Terminal T2 (TT-9): "Exit part" (some of the lots) and "Reverse" on a PAPER position (absent: the row is as before).
   *  Exit part is an exit: never disabled here (ADR-0004). */
  part?: { onPart: (p: TradeRecord) => void; onReverse: (p: TradeRecord) => void };
  /** TERM-2 R1 (flag `term_roll`): "Roll" on an F&O PAPER position or a group of legs - a preview, then the existing exit
   *  and the new legs in the basket (two confirmed steps). Never shown in place of Exit (absent: the row is as before). */
  roll?: { onRoll: (ask: RollAsk) => void };
  /** TERM-2 R3 (flag `term_strike_area`): a short strike's distance to the nearest area, by trade id (information only). */
  areas?: ReadonlyMap<number, MyDayArea>;
  /** SLIP-ZERO (owner 15 Dec, "stop loss mismatched"): the armed combined / strategy exit watching each leg, by trade id -
   *  the leg and its group show that stop (the one the exit logic uses), not only the leg's own (absent: as before). */
  combined?: ReadonlyMap<number, CombinedExit>;
}

/** SLIP-ZERO: trade id -> the armed (or closing) combined / strategy exit watching that leg. Pure. */
export function combinedByLeg(list: readonly CombinedExit[]): ReadonlyMap<number, CombinedExit> {
  const out = new Map<number, CombinedExit>();
  for (const x of list) {
    if (x.status !== "ARMED" && x.status !== "FIRING") continue;
    for (const leg of x.legs) if (!out.has(leg.trade_id)) out.set(leg.trade_id, x);
  }
  return out;
}

/** The one combined exit watching every leg of a group, else null (then each leg shows its own). Pure. */
export function groupStop(legs: readonly { id: number }[], actions: Pick<RowActions, "combined">): CombinedExit | null {
  const x = legs.length ? actions.combined?.get(legs[0].id) : undefined;
  return x && legs.every((l) => actions.combined?.get(l.id) === x) ? x : null;
}

/** The chip a leg (or its group) shows for the combined stop watching it: "Strategy exit: stop at −₹2,500". Pure. */
export function combinedStopText(x: CombinedExit): string {
  const words = chipText(x);
  const what = x.origin === "SX" ? "Strategy exit" : "Combined exit";
  return words.stop ? `${what}: ${words.stop}` : `${what}: ${x.target_value !== null ? "target only" : "no stop-loss"}`;
}

export interface CompareTarget { title: string; legs: PosLeg[]; adjust: string | null }

/** The F&O PAPER legs of these rows as the 8b features read them; null unless every one is known and still trading. */
function fnoLegs(rows: readonly HeldRow[], byId: Map<number, TradeRecord>, actions: RowActions): PosLeg[] | null {
  if (!actions.fno) return null;
  const out: PosLeg[] = [];
  for (const r of rows) {
    const p = byId.get(r.id);
    if (!p || p.mode !== "PAPER" || !isFnoPosition(p)) return null;
    const leg = posLeg(p, actions.fno.facts.get(itemKey(positionItem(p))), r.ltp);
    if (!leg) return null;
    out.push(leg);
  }
  return out.length ? out : null;
}

/** 8b-i: the cockpit's lines from the rows on screen: each group of legs placed together, then each F&O PAPER position on
 * its own (an equity row, or a contract not known yet, is left out). */
function cockpitUnits(rows: readonly HeldRow[], byId: Map<number, TradeRecord>, actions: RowActions, groups: readonly PositionGroup[]): CockpitUnit[] {
  const { grouped, single } = groupRows(rows, groups);
  const out: CockpitUnit[] = [];
  for (const g of grouped) {
    const legs = fnoLegs(g.legs, byId, actions);
    if (legs) out.push({ key: g.group.key, title: groupTitle(g), legs, pnl: g.pnl });
  }
  for (const r of single) {
    const legs = fnoLegs([r], byId, actions);
    if (legs) out.push({ key: `trade:${r.id}`, title: legs[0].label, legs, pnl: r.pnl });
  }
  return out;
}

const daysLeftOf = (facts: ContractFacts | undefined): string | null => (known(facts) ? countdown(facts.days_left) : null);

/** FNO-4: what the F&O PAPER positions are (for Add / Adjust) and which legs were placed together (one basket, one
 * structure). Read only; any failure reads as "nothing known", so the list is as before. */
export function useFnoPositions(list: TradeRecord[] | null | undefined, on: boolean) {
  const items = useMemo(() => (list ?? []).filter((p) => p.mode === "PAPER" && isFnoPosition(p)).map(positionItem), [list]);
  const key = items.map(itemKey).sort().join("|");
  const [facts, setFacts] = useState<ReadonlyMap<string, ContractFacts>>(new Map());
  useEffect(() => {
    if (!on || !key) { setFacts(new Map()); return undefined; }
    let live = true;
    contractsApi.lookup(items.slice(0, 60)).then((r) => { if (live) setFacts(new Map((r?.items ?? []).map((f) => [itemKey(f), f]))); },
      () => { if (live) setFacts(new Map()); });
    return () => { live = false; };
  }, [on, key]);                                                        // `items` is read through `key` (same set, same call)
  const [groupsState] = usePolled(contractsApi.groups, every(REFRESH_MS), on && items.length > 1);
  const groups: PositionGroup[] = on ? dataOf(groupsState)?.groups ?? [] : [];
  return { facts, groups };
}

/** TT-8: a basket's legs get "Exit this leg" / "Exit the whole group" (a strategy structure keeps "Exit now", which closes
 * it whole). */
function groupExits(group: PositionGroup, actions: RowActions): boolean {
  return group.kind === "basket" && !!actions.group && actions.canTrade;
}

/** `prices: false` (no broker session): no LTP or P&L columns at all - an entry-price row with nothing made up.
 * FNO-4: legs placed together show together under one line with their combined P&L; every leg keeps its own Exit. */
export function PositionList({ rows, byId, actions, prices = true, groups = [], exitAll, lastCloses }: {
  rows: HeldRow[]; byId: Map<number, TradeRecord>; actions: RowActions; prices?: boolean; groups?: PositionGroup[];
  /** M86 D2 (no broker stored): each symbol's last end-of-day close, shown as "Last close" - never a P&L made from it. */
  lastCloses?: ReadonlyMap<string, EodClose>;
  /** CT-1 T4: "Exit all" in the list itself (My trades and the Terminal, one code path); shown with two or more
   * positions while "Exit now" is on - each position keeps its own Exit, never hidden or blocked (ADR-0004). */
  exitAll?: ExitAllHooks;
}) {
  const { grouped, single } = groupRows(rows, groups);
  const paperRows = exitableRows(rows, byId);
  const row = (r: HeldRow, inGroup = false, group?: PositionGroup, stopOnGroup = false) => {
    const p = byId.get(r.id);
    const groupLeg = group && groupExits(group, actions) ? { hedge: (group.hedge_ids ?? []).includes(r.id) } : undefined;
    return p ? <PositionRowV2 key={r.id} row={r} position={p} actions={actions} prices={prices} inGroup={inGroup} groupLeg={groupLeg} stopOnGroup={stopOnGroup}
      lastClose={prices ? undefined : lastCloses?.get(p.symbol.trim().toUpperCase())} /> : null;
  };
  return (
    <div className="space-y-space-3">
      {/* Only the PAPER positions this list can exit (a LIVE one closes in the broker's app, as its row says). */}
      {exitAll && actions.exitNowOn && actions.canTrade && paperRows.length > 1 && <ExitAllV2 rows={paperRows} byId={byId} groups={groups} hooks={exitAll} />}
      {grouped.map((g) => (
        <section key={g.group.key} aria-label={groupTitle(g)} data-group={g.group.kind}
          className="rounded-control border border-border px-space-3 py-space-2">
          <div className="flex flex-wrap items-center justify-between gap-space-2 border-b border-subtle pb-space-2">
            <span className="inline-flex items-center gap-space-2 text-t14 font-semibold text-fg">
              <Layers size={16} aria-hidden className="text-fg-muted" />{groupTitle(g)}
            </span>
            {groupStop(g.legs, actions) && (
              <span data-group-stop><Chip tone="neutral" variant="meaning" name="combined-stop"><span className="font-tabular">{combinedStopText(groupStop(g.legs, actions) as CombinedExit)}</span></Chip></span>
            )}
            <span className="flex flex-wrap items-center gap-space-3">
              {prices && (
                <span className="text-right" data-col="group-pnl">
                  <span className="mr-space-2 text-t12 text-fg-muted">Combined P&amp;L</span>
                  <span className={`font-tabular text-t15 font-semibold ${toneClass(signTone(g.pnl))}`}>{g.pnl === null ? EMPTY : formatSignedINR(g.pnl)}</span>
                </span>
              )}
              {actions.roll && actions.canTrade && rollable(g.legs, byId) && (
                // TERM-2 R1: a preview first; its confirm runs this group's own exit, then fills the basket.
                <button type="button" data-testid="roll-group" className={BUTTON_SECONDARY}
                  onClick={() => actions.roll?.onRoll({ kind: "group", tradeIds: g.legs.map((l) => l.id), title: groupTitle(g), basket: g.group.kind === "basket" })}>
                  <RefreshCcw size={16} aria-hidden />Roll
                </button>
              )}
              {groupExits(g.group, actions) && (
                // TT-8: closes every leg, the sold legs first. A neutral button, never disabled (ADR-0004).
                <button type="button" onClick={() => actions.group?.onGroup(g.legs[0].id, groupTitle(g), g.legs.length)} data-testid="exit-group"
                  className={BUTTON_SECONDARY}>
                  Exit the whole group
                </button>
              )}
            </span>
          </div>
          {prices && <GroupInsights group={g} byId={byId} actions={actions} />}
          <ul className="divide-y divide-subtle">{g.legs.map((r) => row(r, true, g.group, groupStop(g.legs, actions) !== null))}</ul>
        </section>
      ))}
      {single.length > 0 && <ul className="divide-y divide-subtle">{single.map((r) => row(r))}</ul>}
    </div>
  );
}

/** TERM-2 R1: every leg an F&O PAPER position (a LIVE one is rolled in the broker's app). Pure. */
function rollable(rows: readonly HeldRow[], byId: Map<number, TradeRecord>): boolean {
  return rows.length > 0 && rows.every((r) => { const p = byId.get(r.id); return !!p && p.mode === "PAPER" && isFnoPosition(p); });
}

/** 8b slice 2 on legs placed together: the premium kept (a net premium received), "Tell me when" on the group's own
 * breakevens and short strikes, and "Compare a change". Shown only when every leg is a known F&O PAPER contract. */
function GroupInsights({ group, byId, actions }: { group: GroupedLegs<HeldRow>; byId: Map<number, TradeRecord>; actions: RowActions }) {
  const legs = fnoLegs(group.legs, byId, actions);
  if (!legs || !actions.fno) return null;
  const firstTrade = byId.get(legs[0].id);
  const facts = firstTrade ? actions.fno.facts.get(itemKey(positionItem(firstTrade))) : undefined;
  const onCompare = actions.fno.onCompare;
  return (
    <div className="mb-space-3 border-b border-subtle pb-space-3" data-group-insights>
      <CaptureLineV2 legs={legs} daysLeft={daysLeftOf(facts)} />
      <div className="mt-space-2 flex flex-wrap items-center gap-space-2">
        {actions.fno.alertsOn && actions.canTrade && <StructureAlertV2 legs={legs} />}
        {onCompare && <CompareButtonV2 onOpen={() => onCompare({ title: groupTitle(group), legs, adjust: adjustHref(facts) })} />}
      </div>
    </div>
  );
}

export function PositionRowV2({ row, position, actions, prices = true, inGroup = false, groupLeg, lastClose, stopOnGroup = false }: {
  row: HeldRow; position: TradeRecord; actions: RowActions; prices?: boolean; inGroup?: boolean;
  /** SLIP-ZERO: the group's line already shows the combined stop watching every leg (the leg does not repeat it). */
  stopOnGroup?: boolean;
  /** M86 D2: the symbol's last end-of-day close (no broker stored). */
  lastClose?: EodClose;
  /** TT-8: a leg of one basket - "Exit this leg" in place of "Exit now" (`hedge`: it protects an open sold leg). */
  groupLeg?: { hedge: boolean };
}) {
  const showExit = !groupLeg && actions.exitNowOn && actions.canTrade && position.mode === "PAPER";
  // FNO-4: Add (the ticket on the same contract and side, PAPER) and Adjust (the chain of its expiry) - only for an F&O
  // PAPER position whose contract is known and still trading. Neither is ever shown in place of Exit.
  const facts = actions.fno && position.mode === "PAPER" && isFnoPosition(position) ? actions.fno.facts.get(itemKey(positionItem(position))) : undefined;
  const target = actions.fno ? positionTarget(position, facts, row.ltp) : null;
  const adjust = actions.fno ? adjustHref(facts) : null;
  // 8b slice 2 on a position of its own (legs placed together carry them on the group): the premium kept and "Tell me when".
  const own = !inGroup && prices ? fnoLegs([row], new Map([[position.id, position]]), actions) : null;
  const colour = useColourV2();          // colour v2: Long / Short as chips
  const area = actions.areas?.get(position.id) ?? null;     // TERM-2 R3: a short strike's nearest area (words + numbers)
  const cx = actions.combined?.get(position.id) ?? null;   // SLIP-ZERO: the combined stop watching this leg
  const canRoll = !inGroup && !!actions.roll && actions.canTrade && position.mode === "PAPER" && isFnoPosition(position);
  return (
    <li className="py-space-3 first:pt-0 last:pb-0" data-position={row.id}>
      <div className="flex items-start gap-space-3">
        <div className="min-w-0 flex-1">
          {/* UX-15 (owner, 28 Oct): the broker-standard row - Instrument (expiry as a chip), side, Qty, Avg., LTP, P&L; the
              levels and the strategy as chips; no sentence. */}
          <div className="flex flex-wrap items-center gap-space-2">
            <span className="text-t15 font-semibold text-fg" data-instrument>{row.instrument}</span>
            {row.expiryLabel && <Chip tone="neutral" variant="meaning" name="expiry">{row.expiryLabel}</Chip>}
            {colour ? <DirectionChip side={row.side === "Buy" ? "long" : "short"} /> : (
              <span className={`inline-flex items-center gap-px text-t13 font-medium ${row.side === "Buy" ? "text-up" : "text-down"}`}>
                {row.side === "Buy" ? <ArrowUpRight size={14} aria-hidden /> : <ArrowDownRight size={14} aria-hidden />}{row.side === "Buy" ? "Long" : "Short"}
              </span>
            )}
            {row.mode === "Live" && <LiveBadge />}
            {row.structure && <ChipV2>{row.structure}</ChipV2>}
            {actions.accounts && position.account_label && (
              <span data-testid="account-badge" title="Account"><ChipV2 kind="brand">{position.account_label}</ChipV2></span>
            )}
          </div>
          <div className="mt-px flex flex-wrap items-baseline gap-x-space-3 font-tabular text-t13" data-qty-avg>
            <span><span className="text-fg-muted">Qty </span><span className="text-fg">{row.qtyText}</span></span>
            <span><span className="text-fg-muted">Avg. </span><span className="text-fg">{formatPrice(row.avg)}</span></span>
            {prices && row.ltp !== null && <span><span className="text-fg-muted">LTP </span><span className="text-fg">{formatPrice(row.ltp)}</span></span>}
            {!prices && lastClose && !lastClose.missing && lastClose.close !== null && (
              <span data-last-close><span className="text-fg-muted">{lastCloseText(lastClose.date)} </span><span className="text-fg">{formatPrice(lastClose.close)}</span></span>
            )}
          </div>
          <div className="mt-space-1 flex flex-wrap items-center gap-space-1" data-levels>
            {row.levelsOn && <span className="text-t12 text-fg-muted">{row.levelsOn.replace(/:$/, "")}</span>}
            {cx && !stopOnGroup && <span data-leg-combined-stop><Chip tone="neutral" variant="meaning" name="combined-stop"><span className="font-tabular">{combinedStopText(cx)}</span></Chip></span>}
            {/* SLIP-ZERO: a leg watched by a combined stop is not "without a stop" - no amber "Set ..." chip on it */}
            {row.levels.filter((l) => l.value !== EMPTY && !(cx && l.value === NO_STOP)).map((l) => (l.value === NO_STOP
              ? <Chip key={l.label} tone="warn" variant="meaning" icon="!" name="level-unset">Set {l.label.toLowerCase()}</Chip>
              : <Chip key={l.label} tone="neutral" variant="meaning" name="level"><span className="font-tabular">{l.label} {l.value}</span></Chip>))}
            {row.strategy && <Chip tone="neutral" variant="meaning" name="strategy">{row.strategy.replace(/ trade$/, "")}</Chip>}
            {area && <Chip tone="neutral" variant="meaning" name="strike-area"><span className="font-tabular">{areaWords(area)}</span></Chip>}
          </div>
          {row.structureNote && <p className="mt-px text-t12 text-fg-muted">{row.structureNote}</p>}
          {own && <CaptureLineV2 legs={own} daysLeft={daysLeftOf(facts)} />}
        </div>
        {prices && (
          <div className="shrink-0 text-right" data-col="pnl">
            {row.pnl === null ? (
              // One amber chip for a missing price - never "–" twice or a sentence under the list.
              <Chip tone="warn" variant="meaning" icon="!" name="no-price">Waiting for a live price</Chip>
            ) : (
              <>
                <Signed value={row.pnl} kind="money" paise className="text-t15 font-semibold" />
                <div><Signed value={row.pnlPct} kind="pct" arrow={false} className="text-t13" /></div>
              </>
            )}
          </div>
        )}
      </div>
      <div className="mt-space-2 flex flex-wrap items-center gap-space-2">
        {showExit && (
          // UI-11: a neutral button; today's confirm runs before anything is sent. Never disabled here (ADR-0004).
          <button type="button" onClick={() => actions.onExit(position)} data-testid="exit-now" className={BUTTON_SECONDARY}>
            Exit now
          </button>
        )}
        {groupLeg && (
          // TT-8: this leg only; a hedge before its sold leg gets a plain warning in the sheet, never a block (ADR-0004).
          <button type="button" onClick={() => actions.group?.onLeg(position, groupLeg.hedge)} data-testid="exit-leg" className={BUTTON_SECONDARY}>
            Exit this leg
          </button>
        )}
        {actions.part && actions.canTrade && canExitPart(position) && (
          <button type="button" onClick={() => actions.part?.onPart(position)} data-testid="exit-part" className={BUTTON_SECONDARY}>
            Exit part
          </button>
        )}
        {actions.part && actions.canTrade && canReverse(position) && (
          <button type="button" onClick={() => actions.part?.onReverse(position)} data-testid="reverse" className={BUTTON_SECONDARY}>
            Reverse
          </button>
        )}
        {!actions.exitNowOn && !groupLeg && <CheckPriceV2 position={position} onCheck={actions.onCheck} />}
        {target && actions.fno && (
          <button type="button" onClick={() => actions.fno?.onAdd(target, addSide(position))} data-testid="fno-add" className={BUTTON_SECONDARY}>
            <Plus size={16} aria-hidden />Add
          </button>
        )}
        {canRoll && (
          // TERM-2 R1: a preview first; its confirm runs this position's own Exit now, then fills the basket.
          <button type="button" onClick={() => actions.roll?.onRoll({ kind: "single", tradeId: position.id, title: row.instrument })} data-testid="roll"
            className={BUTTON_SECONDARY}>
            <RefreshCcw size={16} aria-hidden />Roll
          </button>
        )}
        {adjust && (
          <InPlaceLink to={adjust} data-testid="fno-adjust" className={BUTTON_SECONDARY} title="Roll the strike or add a hedge on the chain">
            <SlidersHorizontal size={16} aria-hidden />Adjust
          </InPlaceLink>
        )}
        {/* Owner bug report 13 Nov: the contract held (an option's premium, a future's price), not its underlying */}
        <InPlaceLink to={row.chartPath} data-testid="position-chart" className={BUTTON_SECONDARY}>
          <ChartCandlestick size={16} aria-hidden />Chart
        </InPlaceLink>
        {/* M72 PR-3: the Copilot beside the page, about this position (the server re-reads it; information only) */}
        <AskAiAbout ctx={{ symbol: position.symbol, object: { kind: "trade", id: position.id }, page: "positions" }} />
        {own && actions.fno?.alertsOn && actions.canTrade && <StructureAlertV2 legs={own} />}
        {actions.exitNowOn && position.mode === "LIVE" && <span className="text-t12 text-fg-muted">Close a live position in your broker&apos;s app.</span>}
        {position.mode === "LIVE" && actions.canTrade && actions.onClosedAtBroker && <ClosedAtBrokerV2 position={position} onRecord={actions.onClosedAtBroker} />}
      </div>
    </li>
  );
}

/** Owner 2 Dec: he closed this LIVE position in his broker app - he records it with his own exit price. The server asks his
 *  broker first and refuses while the broker still holds it; nothing is ever sent to the broker from here. */
function ClosedAtBrokerV2({ position, onRecord }: { position: TradeRecord; onRecord: (p: TradeRecord, price: number) => void }) {
  const [open, setOpen] = useState(false);
  const [raw, setRaw] = useState("");
  const id = useId();
  const price = Number(raw);
  if (!open) {
    return (
      <button type="button" onClick={() => setOpen(true)} data-testid="closed-at-broker" className={BUTTON_SECONDARY}>
        Closed at my broker
      </button>
    );
  }
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!(price > 0)) return;
    onRecord(position, price);
    setOpen(false);
  };
  return (
    <form onSubmit={submit} className="flex flex-wrap items-center gap-space-2" data-testid="closed-at-broker-form">
      <label htmlFor={id} className="text-t12 text-fg-muted">Your exit price</label>
      <input id={id} inputMode="decimal" value={raw} onChange={(e) => setRaw(e.target.value)}
        className="h-11 w-24 rounded-control border border-border bg-surface-2 px-space-2 text-t14 font-tabular text-fg focus:border-brand focus:outline-none" />
      <button type="submit" disabled={!(price > 0)} className={BUTTON_SECONDARY}>Record</button>
      <button type="button" onClick={() => setOpen(false)} className={BUTTON_SECONDARY}>Cancel</button>
    </form>
  );
}

/** Z3 (review V3): with Exit now off, a price checked by hand closes the position if it reaches the stop or target. */
function CheckPriceV2({ position, onCheck }: { position: TradeRecord; onCheck: (p: TradeRecord, price: number) => void }) {
  const [raw, setRaw] = useState("");
  const id = useId();
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const price = Number(raw);
    if (!raw || Number.isNaN(price)) return;
    onCheck(position, price);
  };
  return (
    <form onSubmit={submit} className="flex items-center gap-space-2">
      <label htmlFor={id} className="sr-only">Current price of {position.symbol}</label>
      <input id={id} type="number" inputMode="decimal" placeholder="Current price" value={raw} onChange={(e) => setRaw(e.target.value)}
        className={`${FIELD} w-36`} />
      <button type="submit" className={BUTTON_SECONDARY}>Check price</button>
    </form>
  );
}

// UX-10 (UI audit H3): the method line lives in the (?) next to the title; a left-out position is named by its symbol.
function GreeksCardV2({ symbolOf }: { symbolOf: (tradeId: number) => string | undefined }) {
  const [greeks, setGreeks] = useState<PositionGreeks | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function load() {
    setBusy(true); setError(null);
    try { setGreeks(await api.positionGreeks()); } catch (e) { setError(failedText("We could not work out the Greeks.", e)); } finally { setBusy(false); }
  }
  return (
    <CardV2 title={<>Option Greeks <TermHint term="greeks" /></>} testId="greeks">
      <div className="flex flex-col gap-space-3 sm:flex-row sm:items-center sm:justify-end">
        <button type="button" onClick={load} disabled={busy} className={BUTTON_SECONDARY}>{busy ? "Working out…" : greeks ? "Work out again" : "Work out the Greeks"}</button>
      </div>
      {error && <div className="mt-space-3"><NoteV2 kind="warn">{error}</NoteV2></div>}
      {greeks && (
        <div className="mt-space-3 space-y-space-3">
          <TilesV2>
            <TileV2 label="Net delta" hint="delta" value={formatNumber(greeks.net.net_delta, 2)} />
            <TileV2 label="Net gamma" hint="gamma" value={formatNumber(greeks.net.net_gamma, 4)} />
            <TileV2 label="Net theta a day" hint="theta" value={formatNumber(greeks.net.net_theta, 2)} />
            <TileV2 label="Net vega" hint="vega" value={formatNumber(greeks.net.net_vega, 2)} />
          </TilesV2>
          <ul className="divide-y divide-subtle">
            {greeks.legs.map((l) => (
              <li key={l.trade_id} className="flex flex-wrap items-baseline justify-between gap-x-space-3 gap-y-px py-space-2 text-t13">
                <span className="font-semibold text-fg">{l.symbol}{l.leg_role ? <span className="font-normal text-fg-muted"> · {l.leg_role.toLowerCase()}</span> : null}</span>
                <span className="font-tabular text-fg-muted">
                  Qty {formatNumber(l.quantity)} · premium {formatPrice(l.premium)} · IV {formatNumber(l.implied_volatility * 100, 1)}% · delta {formatNumber(l.position_delta, 2)}
                </span>
              </li>
            ))}
          </ul>
          <p className="text-t12 text-fg-muted">
            As of {formatTimeIST(greeks.as_of)}.{greeks.skipped.length > 0 ? ` Left out: ${greeks.skipped.map((k) => `${symbolOf(k.trade_id) ?? "one position"} (${k.reason})`).join("; ")}.` : ""}
          </p>
        </div>
      )}
    </CardV2>
  );
}

function ClosedTradesV2({ trades, onSaved }: { trades: Loadable<TradeRecord[]>; onSaved: () => void }) {
  const [all, setAll] = useState(false);
  // Owner 19 Nov: today's closed trades only (earlier ones: the Journal and Orders).
  const rows = useMemo(() => closedRows(closedToday(dataOf(trades) ?? [])), [trades]);
  const shown = all ? rows : rows.slice(0, CLOSED_SHOWN);
  return (
    <CardV2 title="Today's trades, leg by leg" count={rows.length} more={{ label: "Orders", to: "/positions/orders" }} testId="history">
      {trades.status === "loading" ? <LoadingRowsV2 /> : trades.status === "error" ? <LoadFailedV2 what="your closed trades" /> : rows.length === 0 ? (
        <EmptyStateV2 text="No trades closed today." action={{ label: "Journal", to: "/positions/results/journal" }} />
      ) : (
        <>
          <ul className="divide-y divide-subtle">
            {shown.map((r) => <ClosedRowV2 key={r.id} row={r} onSaved={onSaved} />)}
          </ul>
          {rows.length > CLOSED_SHOWN && (
            <button type="button" onClick={() => setAll((a) => !a)} className={`${BUTTON_SECONDARY} mt-space-3 w-full`}>
              {all ? "Show fewer" : `Show all ${rows.length}`}
            </button>
          )}
        </>
      )}
    </CardV2>
  );
}

const MORE_KEY = "atp.positions.more";

/** One folded line for the cards he does not need every minute (costs, journal drafts, paper account and tools). */
function MoreV2({ children }: { children: ReactNode }) {
  // Uncontrolled: the page opens it once from what this browser remembers; only his own click changes it afterwards.
  const ref = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    let open = false;
    try { open = localStorage.getItem(MORE_KEY) === "open"; } catch { /* intentional: storage throws in a private window; the fold then starts closed */ }
    const el = ref.current;
    if (!el) return undefined;
    el.open = open;
    // The native toggle event (React's onToggle did not reach this element in the browser test): his click is saved.
    const save = () => { try { localStorage.setItem(MORE_KEY, el.open ? "open" : "closed"); } catch { /* intentional: storage throws in a private window; the fold then starts closed */ } };
    el.addEventListener("toggle", save);
    return () => el.removeEventListener("toggle", save);
  }, []);
  return (
    <details ref={ref} data-block="more" className="space-y-space-4">
      <summary className="cursor-pointer select-none text-t14 font-semibold text-fg">More: today's trades leg by leg, costs, journal drafts, paper account and tools</summary>
      <div className="mt-space-4 space-y-space-4">{children}</div>
    </details>
  );
}

/** Owner 19 Nov: earlier closed trades by a date range (IST days) and a symbol search - not on the page by default. */
function EarlierTradesV2({ trades, onSaved }: { trades: Loadable<TradeRecord[]>; onSaved: () => void }) {
  const first = useMemo(() => earlierRange(), []);
  const [from, setFrom] = useState(first.from);
  const [to, setTo] = useState(first.to);
  const [query, setQuery] = useState("");
  const [all, setAll] = useState(false);
  const rows = useMemo(() => closedRows(closedBetween(dataOf(trades) ?? [], from, to, query)), [trades, from, to, query]);
  const shown = all ? rows : rows.slice(0, CLOSED_SHOWN);
  return (
    <CardV2 title="Earlier trades" count={rows.length} testId="earlier">
      <div className="grid gap-space-2 sm:grid-cols-3" data-earlier-filters>
        <label className="text-t13 text-fg-muted">From<input type="date" className={FIELD} value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} data-earlier-from /></label>
        <label className="text-t13 text-fg-muted">To<input type="date" className={FIELD} value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} data-earlier-to /></label>
        <label className="text-t13 text-fg-muted">Symbol<input type="search" className={FIELD} value={query} placeholder="e.g. NIFTY" onChange={(e) => setQuery(e.target.value)} data-earlier-search /></label>
      </div>
      {trades.status === "loading" ? <LoadingRowsV2 /> : trades.status === "error" ? <LoadFailedV2 what="your closed trades" /> : rows.length === 0 ? (
        <p className="mt-space-3 text-t13 text-fg-muted">No closed trades in these dates.</p>
      ) : (
        <>
          <ul className="mt-space-3 divide-y divide-subtle">{shown.map((r) => <ClosedRowV2 key={r.id} row={r} onSaved={onSaved} />)}</ul>
          {rows.length > CLOSED_SHOWN && (
            <button type="button" onClick={() => setAll((a) => !a)} className={`${BUTTON_SECONDARY} mt-space-3 w-full`}>
              {all ? "Show fewer" : `Show all ${rows.length}`}
            </button>
          )}
        </>
      )}
    </CardV2>
  );
}

function ClosedRowV2({ row, onSaved }: { row: ClosedRow; onSaved: () => void }) {
  const tone = toneClass(signTone(row.pnl));
  const colour = useColourV2();          // colour v2: Long / Short as chips
  // REV-1 M2: a failed save says so and keeps what was typed - the next "Edit note" opens with it, nothing is lost.
  const [unsaved, setUnsaved] = useState<{ notes: string; tags: string; why: string } | null>(null);
  // Today's journal edit (notes, then tags); the list reloads instead of the whole page.
  function edit() {
    const notes = window.prompt("Journal notes", unsaved?.notes ?? row.notes ?? "");
    if (notes === null) return;
    const tags = window.prompt("Tags (comma separated)", unsaved?.tags ?? row.tags.join(", "));
    const typedTags = tags ?? "";
    void api.updateTradeJournal(row.id, { notes, tags: typedTags.split(",").map((t) => t.trim()).filter(Boolean) }).then(
      () => { setUnsaved(null); onSaved(); },
      (e: unknown) => setUnsaved({ notes, tags: typedTags, why: errorSentence(e) }),
    );
  }
  return (
    <li className="py-space-3 first:pt-0 last:pb-0" data-closed={row.id}>
      <div className="flex items-start gap-space-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-space-2">
            <span className="text-t15 font-semibold text-fg">{row.symbol}</span>
            {colour ? <DirectionChip side={row.side === "Long" ? "long" : "short"} />
              : <span className={`text-t13 font-medium ${row.side === "Long" ? "text-up" : "text-down"}`}>{row.side}</span>}
            {row.mode === "Live" && <LiveBadge />}
          </div>
          <p className="mt-px font-tabular text-t13 text-fg-muted">{row.size} · {row.prices} · {row.when}{row.reason ? ` · ${row.reason}` : ""}</p>
          <p className="mt-px text-t12 text-fg-muted">
            Charges {row.charges} ({row.chargesActual ? "from your contract note" : "estimate"}){row.strategy ? ` · ${row.strategy}` : ""}
          </p>
          {(row.notes || row.tags.length > 0) && (
            <p className="mt-px text-t12 text-fg">
              {row.tags.map((t) => <span key={t} className="mr-space-1 inline-flex rounded-pill border border-border px-space-2 text-fg-muted">{t}</span>)}
              {row.notes && <span className="italic">{row.notes}</span>}
            </p>
          )}
          {unsaved && (
            <div className="mt-space-2" data-journal-unsaved>
              <NoteV2 kind="warn">{`Your note was not saved. ${unsaved.why} Tap "Edit note" to try again; what you typed is kept.`}</NoteV2>
            </div>
          )}
        </div>
        <div className="w-28 shrink-0 text-right">
          <div className="text-t12 text-fg-muted">P&amp;L</div>
          <div className={`font-tabular text-t15 font-semibold ${tone}`}>{formatSignedINR(row.pnl, { paise: true })}</div>
          <button type="button" onClick={edit} className="mt-space-1 inline-flex min-h-11 items-center text-t13 font-medium text-brand hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand md:min-h-0">
            {unsaved || row.notes || row.tags.length ? "Edit note" : "Add a note"}
          </button>
        </div>
      </div>
    </li>
  );
}
