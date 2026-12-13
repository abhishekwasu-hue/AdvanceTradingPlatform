import { request } from "../../api/client";
import { formatDateTimeIST, formatNumber } from "../../ui/format";
import type { AnalysisChart, AnalysisTable } from "../../optionChain/analyses";
import type { StrategyDraft } from "../strategyDraft";
import type { AskContext } from "../askContext";
import type { MarketStrip, StripIndex } from "../../dashboard/types";
import type { AnalysisItem, AnalyzeStatus } from "../../chartAnalyze/types";
import type { LayerBand } from "../../charting/engine";
import { ZONE_COLORS } from "../../charting/marketZones";
import { areaLabelText } from "../../charting/geometry";
import { chartTabPath } from "../../shell/shellRoutes";
import { TERMINAL_ADDRESS } from "../../shell/aliases";

/**
 * Item 5 (owner's handover, the AI Copilot as a trader's brain), first slice: the chat-first Copilot page's data and its
 * pure rules. The server (backend app/ai/copilot_chat.py, app/ai/chat_routes.py) routes each question to one of eight
 * jobs, reads AiAlgoDesk's own tools and builds the answer; this module only fetches and arranges it. Nothing here can place,
 * change or cancel an order (ADR-0006).
 */

export type JobId = "brief" | "chart" | "trade_check" | "positions" | "review" | "strategy" | "option_chain" | "teacher" | "screen" | "views";
/** M72 PR-1c: an answer the AI planner wrote from the user's own data (`copilot_agent`); not a "What I can do" job. */
export type AnswerJob = JobId | "agent";

export interface ChatJob {
  id: JobId; number: number; title: string; line: string; starter: string; built: boolean;
  page: { label: string; to: string } | null;
  /** CP-CHAT (owner 20 Nov): a job that needs his own idea - its starter fills the box with this text, never sends. */
  prefill?: string | null;
}
export interface AiState {
  ready: boolean; title: string | null; line: string | null; settings: string; reason: string | null;
  /** Settings redesign A (ai_one_key on only): the refusal code when nothing is connected, and whether the key is the user's own. */
  code?: string | null; own_key?: boolean;
}
export interface MarketLine {
  line: string | null; reason: string | null; as_of: string | null;
  /** CU2: the numbers strip's FII net in crore (null: not known) and its date. */
  fii_net_crore?: number | null; fii_as_of?: string | null;
}
/** CU3: the chart answer's headline numbers (all from the tools): the last close, the trend word on the asked timeframe,
 * the nearest stored area with its distance, and the chart the card draws (the Charts page's symbol and timeframe). */
export interface AnswerHeadline {
  symbol: string; price: number | null; price_label: string; as_of: string | null;
  /** DATA-FIX D1 (owner 2 Nov): the live price and its time while the market is open (absent / null otherwise); the
   * area's `where` is then said from it. */
  live_price?: number | null; live_at?: string | null; trend: "up" | "down" | "sideways" | null; timeframe: string;
  /** COP-2 C: the trend is weak (the structure card's own "· weak"); absent from an older answer. */
  weak?: boolean;
  area: { side: "demand" | "supply" | null; from: number; to: number; where: "above" | "below" | "inside"; distance: number; distance_pct: number | null;
          /** M78 (F3): the area's own timeframe and state, when the server sends them. */
          timeframe?: string | null; state?: string | null;
          /** Owner 13 Nov: "line" = an S/R level (one price, from = to); `as_of` = the closed bars its state is read on. */
          kind?: "line" | "band"; as_of?: string | null } | null;
  chart: { symbol: string; exchange: string; timeframe: string } | null;
}
/** M59 CR-1: one stored area beside the price on the structure card (distance in points to its near edge, 0 inside). */
/** Owner 13 Nov: the side is read at the live price while the market is open (else the last close); `kind` "line" = an
 * S/R level (one price); `timeframe` / `state` label it; `context` = a higher timeframe's area added to the read. */
export interface CardArea {
  side: "demand" | "supply" | null; from: number; to: number; where: "above" | "below" | "inside"; distance: number;
  kind?: "line" | "band"; timeframe?: string | null; state?: string | null; context?: boolean;
}
/** M59 CR-1: one timeframe row of the structure card; `ready` false = that timeframe's history is not stored yet. */
export interface CardTimeframe {
  tf: string; label: string; ready: boolean; trend: "up" | "down" | "sideways" | null; weak: boolean; protected: number | null;
  /** Owner 15 Nov: `time` - the break's own bar (epoch seconds) and `direction`, when the server sends them (the answer
   * chart marks the break there). */
  last_break: { label: string; price: number; time?: number; direction?: "up" | "down" } | null;
}
/** M59 CR-1: the chart reader's structure answer as data (backend copilot_chat.structure_card) - the card draws it. */
export interface StructureCard {
  symbol: string; price: number | null; timeframe: string; timeframes: CardTimeframe[];
  /** Owner 13 Nov: the live price the areas' sides and distances were read at (market open); the areas' snapshot time. */
  live_price?: number | null; live_at?: string | null; areas_as_of?: string | null;
  areas_above: CardArea[]; areas_below: CardArea[]; swing_levels: { side: "high" | "low" | null; price: number }[]; watch: string | null;
}
export interface ChatHome {
  top_line: string; ai: AiState; market_line: MarketLine; disclaimer: string; jobs: ChatJob[]; starters: string[];
  /** CU6: how many turns the server keeps (config COPILOT_CHAT_KEEP); the page keeps the same number. */
  keep?: number;
}
/** CU6: one stored turn of the conversation (oldest first). `answer` null: the stored card could not be read. */
export interface StoredTurn {
  id: number; question: string; answer: ChatAnswer | null; at: string | null;
  /** COP-2 A: the server says a newer close is stored than the one this chart answer states (absent: an older server). */
  stale?: boolean;
}
export interface ChatHistory { turns: StoredTurn[]; keep: number; session?: Conversation | null }
/** CH-2: one named conversation of the person ("New chat"); its title is the first question until renamed. */
export interface Conversation { id: number; title: string }
export interface ConversationItem extends Conversation { turns: number; updated_at: string | null }
/** CH-2: which conversation a question goes into - one of his own, a new one, or (neither) the most recently used one. */
export interface ConversationTarget { sessionId?: number | null; newChat?: boolean }

/** CH-2: the request body's conversation fields. */
export function conversationBody(target?: ConversationTarget | null): { session_id?: number; new_chat?: true } {
  if (target?.newChat) return { new_chat: true };
  return target?.sessionId ? { session_id: target.sessionId } : {};
}
export interface WorkedStep {
  tool: string; label: string; ok: boolean; as_of: string | null; source: string | null;
  numbers: { label: string; value: number }[]; note: string | null; args: Record<string, unknown>;
  /** False: that part of AiAlgoDesk is not set up for this account, so the tool was not read (owner order 23 Oct). */
  ran?: boolean;
}
/** A part of AiAlgoDesk the answer needed that is switched off: what, and (admin only) the flag. */
export interface NotSetUp { what: string; flag: string }
export type AnswerBlock =
  | { type: "table"; table: AnalysisTable }
  | { type: "chart"; title: string; chart: AnalysisChart };
export interface ChatAnswer {
  job: AnswerJob | "refuse" | "help"; job_number: number | null; title: string;
  /** CH-2: the conversation the turn went into (sent back with the answer; not part of the stored card). */
  conversation?: Conversation | null;
  summary: string[]; answer: string; sections: { title: string; lines: string[] }[]; blocks: AnswerBlock[]; unknowns: string[];
  worked: WorkedStep[]; action: { label: string; to: string } | null; refused: RefusalKind | null; starters: string[];
  concepts: { id: string; title: string }[]; notes: string[]; disclaimer: string; source: "rules" | "ai"; tool_calls: string[];
  ai?: AiState; note?: string;
  /** "How I worked this out": the plain names of the tools read for this answer (owner order 23 Oct). */
  tools_used?: string[];
  /** SUPER_ADMIN only (the server sends it to nobody else): the parts that are not set up, with their flags. */
  diagnostics?: { not_set_up?: NotSetUp[] } & Record<string, unknown>;
  /** Job 6: the draft paper strategy the Trading bot page's review card shows (never saved by the Copilot). */
  draft?: StrategyDraft | null;
  /** Job 6 follow-up (CP6-2): a next question the page offers as one button, e.g. "Test it on past data" for a complete draft. */
  followup?: { label: string; question: string } | null;
  /** UI-28 U7.7: what this answer's AI call cost (tokens and rupees; only when the AI worded it - the rules cost nothing). */
  usage?: { calls: number; tokens_input: number; tokens_output: number; cost_inr: number } | null;
  /** CU3: the headline number row (the chart reader today; null or absent elsewhere). */
  headline?: AnswerHeadline | null;
  /** M59 CR-1: the chart reader's structure card (absent on older stored turns and on other jobs). */
  structure_card?: StructureCard | null;
  /** M72 PR-2 (CP-2): the AI planner's checked one-line headline (it is also `summary[0]`). */
  headline_line?: string | null;
  /** M72 PR-2 (CP-2): fixed follow-up actions - open the symbol a tool read, or ask the next question when tapped. */
  chips?: AnswerChip[];
  /** M72 PR-6 (CP-5): editable drafts the planner made - checked, run or approved only by the user's tap. */
  drafts?: AnswerDraft[];
}
/** M72 PR-6: a screen draft (its $parameters empty unless the user stated them) or a proposed alert awaiting approval. */
export type AnswerDraft =
  | { kind: "screen"; text: string; base_tf: string; params: { name: string; value: number | string | boolean | null }[]; stages: string[]; problems: string[]; ok: boolean }
  | { kind: "alert"; status: "proposed"; proposal_id: number | null };

/** M72 PR-6: a $parameter's name in plain words ("rsi_level" -> "Rsi level"). */
export function paramLabel(name: string): string {
  const words = name.replace(/_/g, " ").trim();
  return words ? words[0].toUpperCase() + words.slice(1) : name;
}

/** M72 PR-6: the symbols the user typed (comma / space separated, upper case, at most 50, no repeats). */
export function draftSymbols(text: string): string[] {
  const out = text.split(/[\s,]+/).map((s) => s.trim().toUpperCase()).filter((s) => /^[A-Z0-9][A-Z0-9&.-]{0,29}$/.test(s));
  return [...new Set(out)].slice(0, 50);
}

/** M72 PR-6: the parameter values ready to send - null while any is empty or not a number (the Run button waits). */
export function draftParams(values: Record<string, string>, names: string[]): Record<string, number> | null {
  const out: Record<string, number> = {};
  for (const n of names) {
    const v = (values[n] ?? "").trim();
    if (!v || !Number.isFinite(Number(v))) return null;
    out[n] = Number(v);
  }
  return out;
}
/** M72 PR-2: one follow-up chip; the words are the server's fixed ones. */
export type AnswerChip =
  | { kind: "chart" | "terminal"; label: string; symbol: string }
  | { kind: "ask"; label: string; question: string };

/** M72 PR-2: where an "open" chip goes, inside the app (the Chart tab, or the Terminal with that symbol). */
export function chipPath(chip: AnswerChip): string | null {
  if (chip.kind === "chart") return chartTabPath(chip.symbol);
  if (chip.kind === "terminal") return `${TERMINAL_ADDRESS}?symbol=${encodeURIComponent(chip.symbol.trim().toUpperCase())}`;
  return null;
}
/** Job 6 added: the trader's own settings, a promise of returns, someone else's strategy. */
export type RefusalKind = "order" | "advice" | "tip" | "settings" | "promise" | "copy";

/** One turn of the conversation on the page (CU6: kept by the server across reloads, the newest `keep`). */
export interface Turn {
  id: number; question: string; answer: ChatAnswer | null; error: string | null;
  /** M59 CR-2: a chart the user attached (upload or TradingView snapshot link) and its analysis, shown in this turn. */
  chart?: ChartTurnState | null;
  /** When a turn restored from the server's kept conversation was asked (null / absent: asked on this screen). Shown
   * on the turn, so an earlier answer (its own close and date) is never taken for a fresh read. */
  at?: string | null;
  /** Owner 13 Nov (chat redesign): when this screen sent the question and when its answer came back (ISO), for the
   * messages' time stamps. Absent on a restored turn (its `at` says when it was asked). */
  sentAt?: string;
  answeredAt?: string;
}

/** M59 CR-2: what the user attached in the Ask box - a chart image (picked or pasted) or a snapshot link. */
export type ChartSource = { kind: "file"; file: Blob; name: string } | { kind: "link"; link: string };
/** M59 CR-2: the attached chart's state in its thread turn (the same chart_analyze pipeline as the Analyze a chart page). */
export type ChartTurnState =
  | { status: "working"; step: "adding" | "analysing" }
  | { status: "done"; item: AnalysisItem; imageSrc: string | null; readingSrc?: string | null }
  | { status: "failed"; message: string }
  | { status: "unavailable"; engine: AnalyzeStatus["engine"] };

/** M59 CR-2: the turn's question line for an attached chart. */
export function chartQuestion(source: ChartSource): string {
  if (source.kind === "file") return "Analyze my chart";
  return /tradingview\.com\//i.test(source.link) ? "Analyze my TradingView snapshot" : "Analyze the chart at this link";
}

/** M59 CR-2: the Copilot question for AiAlgoDesk's own structure reading (the CR-1 card) of the symbol the picture shows -
 * "Read the NIFTY chart" - or null when the picture's symbol was not read (or is not a plain ticker). The exchange
 * prefix ("NSE:") is dropped; the Copilot reads its own stored data, never prices from the picture. */
export function readingQuestion(item: Pick<AnalysisItem, "result">): string | null {
  const raw = (item.result?.recognised.symbol ?? "").trim().toUpperCase().replace(/^[A-Z]+:/, "");
  if (!raw || raw.length > 30 || !/^[A-Z0-9][A-Z0-9 &.-]*$/.test(raw)) return null;
  return `Read the ${raw} chart`;
}

/** M59 CR-2: a pasted text that is a TradingView snapshot link (the Ask box offers it as a chart, not a question). */
export function isSnapshotLink(text: string): boolean {
  return /^https:\/\/(www\.)?tradingview\.com\/x\/[A-Za-z0-9]+\/?$/i.test(text.trim());
}

/** M59 CR-2: puts the attached chart's new state on its turn. */
export function withChart(turns: readonly Turn[], id: number, chart: ChartTurnState): Turn[] {
  return turns.map((t) => (t.id === id ? { ...t, chart } : t));
}

/** Where an answer's action goes: the draft rides along in the navigation state for the Trading bot page's review card. */
export function actionState(answer: Pick<ChatAnswer, "draft">): { copilotDraft: StrategyDraft } | undefined {
  return answer.draft ? { copilotDraft: answer.draft } : undefined;
}

export const chatApi = {
  home: () => request<ChatHome>("/ai/chat/home"),
  /** M72 PR-3: `context` - where the question was asked from (ids and words only; the server re-reads the object). */
  ask: (message: string, context?: AskContext | null, target?: ConversationTarget | null) =>
    request<ChatAnswer>("/ai/chat", { method: "POST", body: JSON.stringify({ message, ...(context ? { context } : {}), ...conversationBody(target) }) }),
  /** M59 CR-2: the rule answer only (its structure card), never the AI wording - no metered AI call the user did not ask for. */
  askRules: (message: string, target?: ConversationTarget | null) =>
    request<ChatAnswer>("/ai/chat", { method: "POST", body: JSON.stringify({ message, wording: false, ...conversationBody(target) }) }),
  /** CU6: the person's own conversation, oldest turn first. */
  history: (sessionId?: number | null) => request<ChatHistory>(sessionId ? `/ai/chat/history?session_id=${sessionId}` : "/ai/chat/history"),
  /** CH-2: the person's own conversations, most recently used first. */
  sessions: () => request<{ sessions: ConversationItem[]; keep: number }>("/ai/chat/sessions"),
  renameSession: (id: number, title: string) =>
    request<Conversation>(`/ai/chat/sessions/${id}`, { method: "PATCH", body: JSON.stringify({ title }) }),
  deleteSession: (id: number) => request<{ deleted: number }>(`/ai/chat/sessions/${id}`, { method: "DELETE" }),
  /** CU6: Settings → My data, "Delete my Copilot conversation". */
  forget: () => request<{ deleted: number }>("/ai/chat/history", { method: "DELETE" }),
};

/** The default number of turns the page keeps before the server has said its own (config COPILOT_CHAT_KEEP). */
export const DEFAULT_KEEP = 20;

/** CU6: the stored turns as the page's turns (ids 1..n; a turn whose card could not be read says so plainly). */
export function restoredTurns(history: ChatHistory | null, unreadable: string): Turn[] {
  if (!history) return [];
  return history.turns.slice(-Math.max(1, history.keep)).map((s, i) => ({
    id: i + 1, question: s.question, answer: s.answer, error: s.answer ? null : unreadable, at: s.at ?? null,
  }));
}

/** India date (YYYY-MM-DD) of a moment. */
function istDay(d: Date): string {
  return d.toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
}

/**
 * Owner 9 Nov (Copilot opened on an answer of 30 Oct, read as today's): the kept conversation comes back on its own only
 * when its newest turn was asked today (India date); an older one stays under "Earlier conversation" and the page opens
 * on a fresh chat, so an old close and an old date are never the first thing on screen.
 */
export function keptIsToday(history: ChatHistory | null, now: Date = new Date()): boolean {
  if (!history || history.turns.length === 0) return false;
  const newest = history.turns.map((t) => (t.at ? new Date(t.at) : null)).filter((d): d is Date => !!d && !Number.isNaN(d.getTime()))
    .reduce<Date | null>((a, b) => (a && a > b ? a : b), null);
  return newest !== null && istDay(newest) === istDay(now);
}

/**
 * COP-2 A (owner 11 Nov): the newest chart answer of the kept conversation is out of date - the server found a newer
 * stored close for its symbol than the one it states (`stale`, computed on the server). A conversation without a chart
 * answer is never out of date this way.
 */
export function keptIsStale(history: ChatHistory | null): boolean {
  const chart = [...(history?.turns ?? [])].reverse().find((t) => !!t.answer?.headline);
  return !!chart?.stale;
}

/** COP-2 A: the kept conversation comes back on screen on its own only while it is current: asked today (India date)
 * and its newest chart answer not overtaken by a newer stored close. Otherwise the screen starts fresh; the
 * conversation stays in the Conversations list and opens from there as it was. */
export function keptIsCurrent(history: ChatHistory | null, now: Date = new Date()): boolean {
  return keptIsToday(history, now) && !keptIsStale(history);
}

/** COP-2 A (owner 11 Nov, "when the calendar date changes, the old information must go away automatically"): the
 * milliseconds from `now` to the next India midnight (00:00 IST = 18:30 UTC; India keeps no daylight saving). */
export function msToNextIstMidnight(now: Date = new Date()): number {
  const IST_MS = 330 * 60_000;
  const local = now.getTime() + IST_MS;
  const nextDay = (Math.floor(local / 86_400_000) + 1) * 86_400_000;
  return nextDay - local;
}

/** COP-2 A: the India date of a moment, for the page's "the date changed" check. */
export function istDayOf(d: Date): string {
  return istDay(d);
}

export const MAX_QUESTION = 1000;
export const PHONE_MAX_WIDTH = 767;

/** The question as it is sent: trimmed, at most MAX_QUESTION characters; null when too short to ask. */
export function cleanQuestion(text: string): string | null {
  const q = text.replace(/\s+/g, " ").trim().slice(0, MAX_QUESTION);
  return q.length >= 2 ? q : null;
}

const bare = (text: string) => text.replace(/\s+/g, " ").trim().replace(/[\s:.?!]+$/, "").toLowerCase();

/**
 * CP-CHAT (owner 20 Nov: an unfilled template reached the chat as his message): the text to put in the box instead of
 * sending, when a question is only a job's starter or its prefill with nothing added (a button, a ready question or
 * the box sent as is); null for any question that carries his own words.
 */
export function ideaPrefill(question: string, jobs: readonly Pick<ChatJob, "starter" | "prefill">[]): string | null {
  const q = bare(question);
  if (!q) return null;
  for (const job of jobs) {
    if (job.prefill && (q === bare(job.starter) || q === bare(job.prefill))) return job.prefill;
  }
  return null;
}

/** Where the question box sits: fixed at the bottom on a phone (as in a chat app), under the starters on a wider screen. */
export function composerPlacement(width: number): "bottom" | "inline" {
  return width <= PHONE_MAX_WIDTH ? "bottom" : "inline";
}

/** "Today's market in one line": the line, or the plain reason it is empty. */
export function marketLineText(home: ChatHome | null): { text: string; empty: boolean } {
  if (!home) return { text: "", empty: true };
  const m = home.market_line;
  return m.line ? { text: m.line, empty: false } : { text: m.reason ?? "Today's market line is not ready yet.", empty: true };
}

/** The no-key card is shown while no AI provider is set; the rules still answer. */
export function needsKey(home: ChatHome | null): boolean {
  return !!home && !home.ai.ready;
}

/** The "What I can do" cards: every job, a built one asks its starter, one not built yet says so and links today's page. */
export function jobCards(jobs: readonly ChatJob[]): { job: ChatJob; status: string; link: { label: string; to: string } | null }[] {
  return jobs.map((job) => ({
    job,
    status: job.built ? "Ready" : "Coming later",
    link: job.built ? null : job.page,
  }));
}

/** Appends a turn (the newest last) and keeps the last `keep` turns. */
export function withTurn(turns: readonly Turn[], turn: Turn, keep = DEFAULT_KEEP): Turn[] {
  return [...turns, turn].slice(-keep);
}

/** Puts the answer (or the error) on its turn. */
export function settled(turns: readonly Turn[], id: number, answer: ChatAnswer | null, error: string | null): Turn[] {
  const now = new Date().toISOString();
  return turns.map((t) => (t.id === id ? { ...t, answer, error, ...(t.at ? {} : { answeredAt: now }) } : t));
}

/** "How I worked this out": one line per tool, its time stamp and the numbers it returned. */
export function workedLine(step: WorkedStep): string {
  if (!step.ok) return `${step.label}: ${step.ran === false ? "not set up yet" : `no answer (${step.note ?? "not available"})`}`;
  const numbers = step.numbers.map((n) => `${n.label.replace(/_/g, " ")} ${n.value}`).join(", ");
  return `${step.label}${numbers ? `: ${numbers}` : ""}`;
}

/** "Tools used: Chart structure, News feed" - the plain names, or null when no tool was read. */
export function toolsUsedLine(answer: Pick<ChatAnswer, "tools_used">): string | null {
  const names = answer.tools_used ?? [];
  return names.length ? names.join(", ") : null;
}

/** The admin's line: each part that is not set up and the flag it needs (only present in a SUPER_ADMIN's answer). */
export function notSetUpLine(answer: Pick<ChatAnswer, "diagnostics">): string | null {
  const rows = answer.diagnostics?.not_set_up ?? [];
  return rows.length ? rows.map((r) => `${r.what}: flag ${r.flag}`).join("; ") : null;
}

/** A tool's time stamp as a short IST time ("21 Oct, 09:00 IST"), or null. */
export function stampText(iso: string | null): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  if (/^\d{4}-\d{2}-\d{2}$/.test(iso)) return d.toLocaleDateString("en-IN", { day: "numeric", month: "short", timeZone: "Asia/Kolkata" });
  return formatDateTimeIST(d, { year: false });
}

/** UI-28 U2.4 (owner, 28 Oct): a "Label: value" line of an answer as a row - the label left, the value right, a signed
 * value ("+₹1,200", "−0.8%", "-3") coloured and arrowed by its own sign (the server's words and numbers as sent).
 * Null for a line that is a sentence, so it stays text. */
export interface AnswerRow { label: string; value: string; dir: "up" | "down" | null }

export function answerRow(line: string): AnswerRow | null {
  const m = /^([^:]{1,40}):\s+(.{1,40})$/.exec(line.trim());
  // A row is a short label (up to four words) and a number-led value ("+₹1,200", "0.84", "₹5,000"); anything else is a sentence.
  if (!m || m[1].trim().split(/\s+/).length > 4 || !/^[+−-]?\s?₹?\s?\d/.test(m[2].trim())) return null;
  const value = m[2].trim().replace(/\.$/, "");
  const signed = /^([+−-])\s?₹?\s?\d/.exec(value);
  return { label: m[1].trim(), value, dir: signed ? (signed[1] === "+" ? "up" : "down") : null };
}

/** CU2: the four chips under the numbers strip - each asks its job's own starter question (from the server). A job the
 * server does not list is left out. */
export const QUICK_JOBS: readonly { id: JobId; label: string }[] = [
  { id: "brief", label: "Brief" }, { id: "chart", label: "Read chart" }, { id: "trade_check", label: "Check my trade" }, { id: "positions", label: "My positions" },
];

export function quickChips(jobs: readonly ChatJob[]): { id: JobId; label: string; question: string }[] {
  return QUICK_JOBS.flatMap((q) => {
    const job = jobs.find((j) => j.id === q.id);
    return job ? [{ ...q, question: job.starter }] : [];
  });
}

/** COP-2 B: the indices the Copilot's chart reader reads, by the names the instrument list and the recents may carry. */
const CHART_INDEX: Record<string, string> = {
  NIFTY: "NIFTY", "NIFTY 50": "NIFTY", NIFTY50: "NIFTY", BANKNIFTY: "BANKNIFTY", "NIFTY BANK": "BANKNIFTY", FINNIFTY: "FINNIFTY",
  "NIFTY FIN SERVICE": "FINNIFTY", "NIFTY FINANCIAL SERVICES": "FINNIFTY", MIDCPNIFTY: "MIDCPNIFTY", "NIFTY MID SELECT": "MIDCPNIFTY",
  "NIFTY MIDCAP SELECT": "MIDCPNIFTY", SENSEX: "SENSEX", BANKEX: "BANKEX",
};

/** COP-2 B: the Read chart picker's first suggestion (recents come before it). */
export const CHART_SUGGESTIONS: readonly { symbol: string; exchange: string; name: string }[] = [{ symbol: "NIFTY", exchange: "NSE", name: "NIFTY 50" }];

/** COP-2 B: a row the Read chart picker offers - a share, or one of the indices the chart reader reads (an index it
 * does not read, such as "NIFTY IT", is left out). Pure. */
export function chartPickable(row: { symbol: string }): boolean {
  const s = row.symbol.trim().toUpperCase().replace(/\s+/g, " ");
  return !!s && (s in CHART_INDEX || /^[A-Z0-9&-]+$/.test(s));
}

/** COP-2 B: the question a picked symbol asks - "Read the RELIANCE chart", "Read the BANKNIFTY chart". Pure. */
export function chartQuestionFor(symbol: string): string {
  const s = symbol.trim().toUpperCase().replace(/\s+/g, " ");
  return `Read the ${CHART_INDEX[s] ?? s} chart`;
}

/** CU3: the nearest area as "Demand 24,520 – 24,610" (the side word only when the server knows it). */
export function areaText(area: NonNullable<AnswerHeadline["area"]>, price: (v: number) => string): string {
  const side = area.side ? `${area.side[0].toUpperCase()}${area.side.slice(1)} ` : "";
  return `${side}${areaRangeText(area, price)}`;
}

/** Owner 13 Nov: an area's price text - "25,080.00 – 25,160.00", or "Level 25,333.65" for a line level (from = to:
 * one price, never a range of zero width). */
export function areaRangeText(area: { from: number; to: number; kind?: "line" | "band" }, num: (v: number) => string): string {
  return area.kind === "line" || area.from === area.to ? `Level ${num(area.from)}` : `${num(area.from)} – ${num(area.to)}`;
}

/** CU3: how far the price is from that area: "inside", or "229.5 (0.92%) above" / "below" (where the area sits). */
export function distanceText(area: NonNullable<AnswerHeadline["area"]>, price: (v: number) => string): string {
  if (area.where === "inside") return "Price is inside";
  const pct = area.distance_pct === null ? "" : ` (${formatNumber(area.distance_pct, 2)}%)`;
  return `${price(area.distance)}${pct} ${area.where}`;
}

/** CU3 + M75 W-1 (W2): the chart answer's nearest area for the mini chart - ONE filled band (buyer / seller colour from
 * the chart tokens via its role), labelled like every band layer (M78 F3: "Seller area · 1d · fresh", the parts the
 * data has) inside or beside it; never two dashed price
 * lines with "Area top" / "Area bottom" titles over the price axis. */
export function headlineAreas(h: AnswerHeadline | null | undefined): LayerBand[] {
  const a = h?.area;
  if (!a || !Number.isFinite(a.from) || !Number.isFinite(a.to)) return [];
  const role = a.side ?? "neutral";
  const label = areaLabelText({ role: a.side, timeframe: a.timeframe, state: a.state });   // M78 (F3): the one band-label text
  return [{ low: Math.min(a.from, a.to), high: Math.max(a.from, a.to), role, color: a.side ? ZONE_COLORS[a.side] : undefined, opacity: 0.18,
            style: "solid", label }];
}

/** Owner 15 Nov: the headline's nearest area when the answer found none - a plain line, never a bare dash
 * ("No area found on the daily chart yet"). */
export function noAreaText(timeframe: string | null | undefined): string {
  const tf = (timeframe ?? "").trim().toLowerCase();
  return tf ? `No area found on the ${tf} chart yet` : "No area found on this chart yet";
}

/** M59 CR-1: a timeframe whose history is not stored yet - "1-hour: data not ready", never a bar count. */
export function notReadyText(row: Pick<CardTimeframe, "label">): string {
  return `${row.label}: data not ready`;
}

/** M59 CR-1: the trend chip's word - "▲ Up", "▼ Down · weak", "Sideways", "No clear trend". */
export function cardTrendText(row: Pick<CardTimeframe, "trend" | "weak">): string {
  const word = row.trend === "up" ? "▲ Up" : row.trend === "down" ? "▼ Down" : row.trend === "sideways" ? "Sideways" : "No clear trend";
  return row.weak && row.trend ? `${word} · weak` : word;
}

/** M59 CR-1: one area line - "Supply 25,080.00 – 25,160.00 · 229.50 pts" ("price inside" at 0). */
export function cardAreaText(area: CardArea, num: (v: number) => string): string {
  const side = area.side ? `${area.side[0].toUpperCase()}${area.side.slice(1)} ` : "";
  return `${side}${areaRangeText(area, num)} · ${[...areaTags(area), areaGap(area, num)].join(" · ")}`;
}

/** Owner 13 Nov: the area's timeframe (a higher one marked "context") and its state (read on closed bars). */
function areaTags(area: CardArea): string[] {
  const tf = area.timeframe ? (area.context ? `${area.timeframe} context` : area.timeframe) : null;
  return [tf, area.state ?? null].filter((p): p is string => typeof p === "string" && p.trim() !== "");
}

function areaGap(area: CardArea, num: (v: number) => string): string {
  return area.where === "inside" ? "price inside" : `${num(area.distance)} pts`;
}

/** M59 CR-1: an area's second line on the card - "Supply · 229.50 pts" / "Demand · price inside"; owner 13 Nov: with its
 * timeframe and state when the server sends them ("Supply · 1d context · tested · 106.75 pts"). */
export function areaNote(area: CardArea, num: (v: number) => string = String): string {
  const side = area.side ? `${area.side[0].toUpperCase()}${area.side.slice(1)}` : "";
  return [side, ...areaTags(area), areaGap(area, num)].filter((p) => p !== "").join(" · ");
}

/** M59 CR-1: a swing level chip - "Swing high 25,010.50" / "Swing low 24,600.50". */
export function swingText(level: StructureCard["swing_levels"][number], num: (v: number) => string): string {
  return `${level.side === "high" ? "Swing high" : level.side === "low" ? "Swing low" : "Swing level"} ${num(level.price)}`;
}

/** M59 CR-1: true when a text still carries Markdown marks the page would otherwise print raw (`**`, `__`, "# ", "- "). */
export function hasRawMarkdown(text: string): boolean {
  return /\*\*|__|^#{1,3}\s|^\s*[-*]\s/m.test(text);
}

/** CU3 (strategy result card): the sections that stay on the card; every other one is theory and folds into Details. */
export const STRATEGY_SHOWN: ReadonlySet<string> = new Set(["Values you decide", "Your draft on past data", "Is it enough to judge?"]);

export interface AnswerParts {
  /** The strategy's own rules, as chips. */
  rules: string[];
  /** The strategy's settings (timeframe, side, stop...), as chips. */
  settings: string[];
  shown: ChatAnswer["sections"];
  folded: ChatAnswer["sections"];
  blocksShown: AnswerBlock[];
  blocksFolded: AnswerBlock[];
}

/**
 * CU3: what the answer card shows and what goes behind its one "Details" tap.
 * - A chart answer (with a headline row): the row, the mini chart and the action are the answer; its sections and
 *   tables repeat them in words, so they fold.
 * - A strategy answer (with a draft): the rules and settings become chips, "Values you decide" and the test results
 *   stay; the theory (how I read your words, not supported yet, how I build it...) folds.
 * - Any other answer: its sections and tables are the answer and stay.
 */
export function answerParts(answer: Pick<ChatAnswer, "job" | "sections" | "blocks" | "draft" | "headline" | "structure_card"> & { source?: ChatAnswer["source"] }): AnswerParts {
  const all = answer.sections;
  if (answer.headline || answer.structure_card) return { rules: [], settings: [], shown: [], folded: [...all], blocksShown: [], blocksFolded: [...answer.blocks] };
  // CP-CHAT (owner 20 Nov): the AI's own words already tell the facts - the rule sections behind them fold under Details,
  // the code-drawn tables stay (a strategy draft keeps its card, below)
  if (answer.source === "ai" && !(answer.job === "strategy" && answer.draft)) {
    return { rules: [], settings: [], shown: [], folded: [...all], blocksShown: [...answer.blocks], blocksFolded: [] };
  }
  if (answer.job === "strategy" && answer.draft) {
    const ruleTexts = new Set((answer.draft.rules ?? []).map((r) => r.text));
    const ruleSections = all.filter((s) => s.lines.length > 0 && s.lines.every((l) => ruleTexts.has(l)));
    const settings = all.find((s) => s.title === "Your settings");
    return {
      rules: ruleSections.flatMap((s) => s.lines), settings: settings ? [...settings.lines] : [],
      shown: all.filter((s) => STRATEGY_SHOWN.has(s.title)),
      folded: all.filter((s) => !ruleSections.includes(s) && s !== settings && !STRATEGY_SHOWN.has(s.title)),
      blocksShown: [...answer.blocks], blocksFolded: [],
    };
  }
  return { rules: [], settings: [], shown: [...all], folded: [], blocksShown: [...answer.blocks], blocksFolded: [] };
}

/** CU2: the numbers strip's three index cells, in this order; an index the strip does not carry is its label alone. */
export const NUMBERS_INDICES: readonly { key: string; label: string }[] = [
  { key: "NIFTY 50", label: "NIFTY 50" }, { key: "NIFTY BANK", label: "BANK NIFTY" }, { key: "SENSEX", label: "SENSEX" },
];

export function numbersCells(strip: MarketStrip | null): { key: string; label: string; index: StripIndex | null }[] {
  return NUMBERS_INDICES.map(({ key, label }) => ({ key, label, index: strip?.indices.find((i) => i.key === key) ?? null }));
}

/** M72 PR-5 (CP-4): the hybrid timeframes (backend chart_analyze/hybrid.TIMEFRAMES) by the words a page's context uses. */
const HYBRID_TF: Record<string, "5m" | "15m" | "1h" | "1d"> = {
  "5m": "5m", "5min": "5m", "15m": "15m", "15min": "15m", "1h": "1h", "60m": "1h", "60min": "1h", "1d": "1d", day: "1d", d: "1d",
};
/**
 * M72 PR-5 (CP-4): the symbol and timeframe an attached chart is read on in "Advanced analysis" - only the ones the
 * user's own Ask-AI context carries (the page he asked from), never guessed from the picture; null = AI only.
 */
export function hybridPick(context: { symbol?: string; timeframe?: string } | null | undefined): { symbol: string; timeframe: "5m" | "15m" | "1h" | "1d" } | null {
  const symbol = context?.symbol?.trim().toUpperCase();
  const tf = HYBRID_TF[(context?.timeframe ?? "").trim().toLowerCase()];
  return symbol && tf ? { symbol, timeframe: tf } : null;
}
