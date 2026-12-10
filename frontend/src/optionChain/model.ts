/**
 * OC1: the automatic Option chain page's pure parts (tested in model.test.ts) - the symbol list and the first symbol,
 * which expiry to show, the plain-word states, the columns, where the ATM row scrolls to and the number formats.
 * Nothing here reads the network or makes up a number: a missing value is shown as "–" (src/ui/format.ts).
 */
import { EMPTY, MINUS, formatContracts, formatDateIST, formatDateTimeIST, formatLakhs, formatNumber } from "../ui/format";
import type { ComboOption } from "../ui/Combobox";
import { OPTION_INDICES, OPTION_STOCKS } from "../ui/symbolUniverse";
import type { ChainExpiries, ChainLeg, ChainRow, LiveChain } from "./types";

/** The indices first (NIFTY is the default), then the F&O stocks (src/utils/fnoSymbols.ts). */
// CT-1 C6: the one symbol universe (ui/symbolUniverse.ts) - the chain page and the Terminal offer these.
export const INDEX_SYMBOLS = OPTION_INDICES;
export const STOCK_SYMBOLS: readonly string[] = OPTION_STOCKS;
export const DEFAULT_SYMBOL = "NIFTY";

/** A symbol as the page accepts it: letters, digits, "&", "-", "_" and spaces, at most 30 characters (as the server). */
const SYMBOL = /^[A-Z0-9&\-_ ]{1,30}$/;

/** The symbol the page opens on: a deep link's `?underlying=` (an OI alert links one), else NIFTY. */
export function initialSymbol(search: string): string {
  let raw: string | null = null;
  try { raw = new URLSearchParams(search).get("underlying"); } catch { raw = null; }
  const value = (raw ?? "").trim().toUpperCase().replace(/\s+/g, " ");
  return value && SYMBOL.test(value) ? value : DEFAULT_SYMBOL;
}

/** The expiry to show: the one on screen while the list still holds it, else the server's default (the nearest; on an
 * expiry day the next one), else the first listed; null when there is no list (the broker's nearest is read). */
export function chooseExpiry(list: ChainExpiries | null, current: string | null): string | null {
  if (!list || list.expiries.length === 0) return null;
  if (current && list.expiries.some((e) => e.date === current)) return current;
  if (list.default && list.expiries.some((e) => e.date === list.default)) return list.default;
  return list.expiries[0].date;
}

// --- States, in plain words --------------------------------------------------------------------------------------

export const TEXT = {
  building: "OI change will show after the first few minutes",
  closed: "Market closed — showing the last session's chain",
  loadFailed: "We could not load the option chain. We will try again in a moment.",
  noSession: "Log in to your broker to see the option chain.",
  plan: "This symbol is not available live on your plan.",
  empty: "Your broker sent no strikes for this expiry.",
} as const;

/** REV-1 M2: the words for a chain that could not be read - the server's own reason when it sent a readable one (a
 * lapsed session, a plan limit, a broker failure), else the plain text for the kind of problem. */
export function problemText(problem: "no-session" | "plan" | "failed", reason: string | null | undefined): string {
  const fallback = problem === "no-session" ? TEXT.noSession : problem === "plan" ? TEXT.plan : TEXT.loadFailed;
  return reason?.trim() || fallback;
}

/** REV-1 M2: a chain kept on screen after a later read failed is marked old - when it is from, and why it is not
 * updating. A failed read is retried; a lapsed session or a plan limit is not fixed by waiting, so it says so. */
export function staleText(live: LiveChain, problem: "no-session" | "plan" | "failed", reason: string | null | undefined): string {
  const when = live.data_as_of ?? live.fetched_at;
  const head = when ? `These numbers are old (from ${formatDateTimeIST(when)}) and are not updating.` : "These numbers are old and are not updating.";
  if (problem === "failed") return `${head} ${reason?.trim() || "We could not read the chain again."} We will try again in a moment.`;
  return `${head} ${problemText(problem, reason)}`;
}

export type Note = { key: "closed" | "building" | "since"; text: string };

/** B2a: "As of the last session close, 23 Oct 2026, 15:30 IST" - what a closed market's numbers stand on. */
export function lastCloseText(iso: string): string {
  return `As of the last session close, ${formatDateTimeIST(iso)}`;
}

/** The notes above the chain: market closed (the server's answer for the underlying's exchange; the system status
 * until the first answer), OI change still building, or since when the OI change counts (when it is counted from the
 * first reading of the day, not from the broker). */
export function chainNotes(live: LiveChain | null, marketOpen: boolean | null, sinceText: (iso: string) => string): Note[] {
  const notes: Note[] = [];
  const open = live?.market_open ?? marketOpen;
  // B2a: one note for a closed market, saying when the numbers are from (the server's last session close).
  if (open === false) notes.push({ key: "closed", text: live?.data_as_of ? `Market closed — ${lastCloseText(live.data_as_of).replace(/^As/, "as")}` : TEXT.closed });
  if (live && live.oi_change.status === "building" && open !== false) notes.push({ key: "building", text: TEXT.building });
  if (live && live.oi_change.status === "ready" && live.oi_change.source === "first_reading" && live.oi_change.since) {
    notes.push({ key: "since", text: `OI change since ${sinceText(live.oi_change.since)}` });
  }
  return notes;
}

/** How often the chain is read again while the page is shown: every 15 s in market hours, every 5 min otherwise. */
export const POLL_OPEN_MS = 15_000;
export const POLL_CLOSED_MS = 300_000;
export function pollEvery(marketOpen: boolean | null | undefined): number {
  return marketOpen === false ? POLL_CLOSED_MS : POLL_OPEN_MS;
}

// --- Columns -------------------------------------------------------------------------------------------------------

export type ColumnKey = keyof ChainLeg;

export interface ColumnPrefs {
  /** Delta, gamma, theta, vega. */
  greeks: boolean;
  /** Bid and ask. */
  quotes: boolean;
  /** Phone: OI change, IV and volume next to OI and LTP (a desktop always shows them). */
  more: boolean;
  /** FNO-1: OI change in percent of the earlier OI instead of the count. */
  pct?: boolean;
  /** M96 Q3: OI, OI change and volume in lakhs (the default, "0.50 L") or as the broker's whole number ("Contracts"). */
  units?: OiUnits;
}

/** M96 Q3: the chain's unit for OI, OI change and volume. */
export type OiUnits = "lakhs" | "contracts";

export const DEFAULT_COLUMNS: ColumnPrefs = { greeks: false, quotes: false, more: false };
export const COLUMNS_KEY = "atp_option_chain_columns";

export function readColumns(): ColumnPrefs {
  try {
    const raw = JSON.parse(localStorage.getItem(COLUMNS_KEY) ?? "{}") as Partial<ColumnPrefs>;
    return { greeks: raw.greeks === true, quotes: raw.quotes === true, more: raw.more === true, pct: raw.pct === true,
      units: raw.units === "contracts" ? "contracts" : "lakhs" };
  } catch {
    return { ...DEFAULT_COLUMNS };
  }
}

export function writeColumns(prefs: ColumnPrefs): void {
  try { localStorage.setItem(COLUMNS_KEY, JSON.stringify(prefs)); } catch { /* intentional: storage unavailable */ }
}

export interface ColumnDef {
  key: ColumnKey;
  label: string;
  /** "core": always (phone too); "main": desktop always, phone with `more`; "greeks" / "quotes": with that choice. */
  group: "core" | "main" | "greeks" | "quotes";
}

/** The calls' columns, outside in: OI at the outer edge, LTP next to the strike. The puts mirror them. */
export const CALL_COLUMNS: readonly ColumnDef[] = [
  { key: "delta", label: "Delta", group: "greeks" },
  { key: "gamma", label: "Gamma", group: "greeks" },
  { key: "theta", label: "Theta", group: "greeks" },
  { key: "vega", label: "Vega", group: "greeks" },
  { key: "bid", label: "Bid", group: "quotes" },
  { key: "ask", label: "Ask", group: "quotes" },
  { key: "oi", label: "OI", group: "core" },
  { key: "oi_change", label: "OI change", group: "main" },
  { key: "volume", label: "Volume", group: "main" },
  { key: "iv", label: "IV", group: "main" },
  { key: "ltp", label: "LTP", group: "core" },
];
export const PUT_COLUMNS: readonly ColumnDef[] = [...CALL_COLUMNS].reverse();

/** Where a column shows: "all" = phone and desktop, "desktop" = from the md breakpoint only (the phone default),
 * "none" = not chosen under Columns. */
export function columnShown(col: ColumnDef, prefs: ColumnPrefs): "all" | "desktop" | "none" {
  if (col.group === "core") return "all";
  if (col.group === "main") return prefs.more ? "all" : "desktop";
  return prefs[col.group] ? "all" : "none";
}

// --- The table --------------------------------------------------------------------------------------------------

/** In the money: a call below the spot, a put above it. Unknown spot: neither. */
export function isItm(side: "call" | "put", strike: number, spot: number | null | undefined): boolean {
  if (typeof spot !== "number" || !Number.isFinite(spot)) return false;
  return side === "call" ? strike < spot : strike > spot;
}

/** The highest OI on one side (for the bars); 0 when no strike has one. */
export function maxOi(rows: readonly ChainRow[], side: "call" | "put"): number {
  return rows.reduce((m, r) => Math.max(m, r[side].oi ?? 0), 0);
}

/** A bar's width in percent of the side's highest OI (0-100). */
export function barPercent(oi: number | null | undefined, max: number): number {
  if (typeof oi !== "number" || !Number.isFinite(oi) || oi <= 0 || max <= 0) return 0;
  return Math.min(100, Math.round((oi / max) * 1000) / 10);
}

/** The scroll position that puts a row's middle in the middle of the visible area (never above the top). */
export function centreScrollTop(rowTop: number, rowHeight: number, viewHeight: number): number {
  return Math.max(0, Math.round(rowTop + rowHeight / 2 - viewHeight / 2));
}

/** The index of the ATM row (-1 when there is none). */
export function atmIndex(rows: readonly ChainRow[], atm: number | null | undefined): number {
  return typeof atm === "number" ? rows.findIndex((r) => r.strike === atm) : -1;
}

// --- Numbers -----------------------------------------------------------------------------------------------------

/** A strike: whole numbers without decimals (24,500), others with two (22.50). */
export function formatStrike(v: number | null | undefined): string {
  if (typeof v !== "number" || !Number.isFinite(v)) return EMPTY;
  return formatNumber(v, Number.isInteger(v) ? 0 : 2);
}

/** A count (OI, volume) and its change: M61 OI-1 keeps ONE formatter app-wide (ui/format.ts); re-exported here for the
 * chain's callers. */
export { formatCount, formatCountChange } from "../ui/format";

/** M96 Q3: one OI / OI change / volume figure on the chain in the user's unit (lakhs unless he picked Contracts);
 *  `signed` for a change. */
export function formatOi(v: number | null | undefined, units: OiUnits | undefined, signed = false, unit = true): string {
  return units === "contracts" ? formatContracts(v, { signed }) : formatLakhs(v, { signed, unit });
}

/** Owner 13 Nov: a table of OI figures says its unit once, above the table ("OI in lakhs" / "OI in contracts"), and its
 *  cells carry the bare figures (formatOi(..., unit = false)). */
export function oiUnitCaption(units: OiUnits | undefined, what = "OI"): string {
  return `${what} in ${units === "contracts" ? "contracts" : "lakhs"}`;
}

/** FNO-1: an OI change in percent of the OI before it ("+12.5%", "−4.0%"); "–" when the earlier OI is not known or 0. */
export function formatOiChangePct(oi: number | null | undefined, change: number | null | undefined): string {
  if (typeof oi !== "number" || typeof change !== "number" || !Number.isFinite(oi) || !Number.isFinite(change)) return EMPTY;
  const before = oi - change;
  if (before <= 0) return EMPTY;
  const pct = (change / before) * 100;
  const text = formatNumber(Math.abs(pct), 1);
  return pct > 0 ? `+${text}%` : pct < 0 ? `${MINUS}${text}%` : "0.0%";
}

/** IV in percent: "13.2%". */
export function formatIv(v: number | null | undefined): string {
  return typeof v === "number" && Number.isFinite(v) ? `${formatNumber(v, 1)}%` : EMPTY;
}

/** A Greek: delta with two decimals, the others with four (gamma is small) or two. */
export function formatGreek(key: "delta" | "gamma" | "theta" | "vega", v: number | null | undefined): string {
  return formatNumber(v, key === "gamma" ? 4 : 2);
}

/** Days to expiry: "Today", "1 day", "6 days". */
export function daysText(days: number | null | undefined): string {
  if (typeof days !== "number" || !Number.isFinite(days) || days < 0) return EMPTY;
  return days === 0 ? "Today" : days === 1 ? "1 day" : `${days} days`;
}

/** Owner bug 13 Nov: the server's days to expiry are TRADING days (B3), so AiAlgoDesk's own labels say so ("2 trading days");
 * the Trade OI banner keeps Trade's own calendar-day sentence (M96, AS IS). */
export function tradingDaysText(days: number | null | undefined): string {
  if (typeof days !== "number" || !Number.isFinite(days) || days < 0) return EMPTY;
  return days === 0 ? "Today" : days === 1 ? "1 trading day" : `${days} trading days`;
}

/** UX-5: the Symbol picker's rows - a deep-linked symbol outside the list first, then the indices, then the F&O stocks. */
export function symbolOptions(extra: string | null): ComboOption[] {
  return [...(extra ? [{ value: extra, label: extra }] : []),
    ...INDEX_SYMBOLS.map((s) => ({ value: s, label: s, group: "Indices" })), ...STOCK_SYMBOLS.map((s) => ({ value: s, label: s, group: "Stocks" }))];
}

/** UX-5: the Expiry picker's rows ("3 Nov 2026", the monthly one marked). */
export function expiryComboOptions(list: readonly { date: string; kind?: string }[]): ComboOption[] {
  return list.map((e) => ({ value: e.date, label: formatDateIST(e.date), hint: e.kind === "monthly" ? "Monthly" : undefined }));
}
