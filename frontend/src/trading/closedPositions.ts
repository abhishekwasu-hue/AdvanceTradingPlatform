/**
 * SLIP-ZERO item 1 / 4 (owner order, 14 Dec): the closed positions on My positions - ONE card per position (a
 * combined / strategy exit, legs placed together, or one trade), read from `GET /api/positions/closed?period=` (backend
 * app/trading/closed_positions.py). Pure helpers: the page renders them, the unit tests check them. Nothing here is
 * worked out beyond the server's own numbers - what the records do not hold reads "Not recorded", never a made-up figure.
 */
import { request } from "../api/client";
import { formatINR, formatNumber, formatPrice, formatSignedINR, formatTimeIST } from "../ui/format";

export type ClosedPeriod = "today" | "week" | "all";
export const PERIODS: { key: ClosedPeriod; label: string; title: string; empty: string }[] = [
  { key: "today", label: "Today", title: "Closed today", empty: "No positions closed today." },
  { key: "week", label: "This week", title: "Closed this week", empty: "No positions closed this week." },
  { key: "all", label: "All", title: "All closed positions", empty: "No closed positions yet." },
];

export interface ClosedLeg {
  trade_id: number; symbol: string; direction: string; mode: string; quantity: number; lot_size: number | null;
  entry_price: number; exit_price: number | null; gross: number | null; charges: number | null; pnl: number | null;
  exit_reason: string | null; entry_time: string | null; exit_time: string | null; sent_at: string | null; filled_at: string | null;
  fill_source: string | null; reading: number | null; bid: number | null; ask: number | null; own_slippage_pct: number | null;
  closed_before_fire: boolean;
}
export interface ClosedSplit {
  recorded: boolean; unit: string | null; stop: number | null; first_cross: number | null; fired: number | null;
  booked_gross: number | null; charges: number | null; net: number | null; market: number | null; software: number | null;
  fill: number | null; slippage: number | null; fill_label: string;
}
export interface ClosedStop {
  measure: string | null; set: number | null; in_force: number | null; trailed: boolean; target: number | null;
  check: string | null; spot_symbol: string | null;
}
export interface ClosedTimes {
  crossed: string | null; fired: string | null; crossed_pass: string | null; fired_pass: string | null; tick_age: number | null;
  before: string | null; first_sent: string | null; last_sent: string | null; last_filled: string | null;
  /** The value measured at the last reading before the stop and at the first one beyond it (the stop's own unit). */
  before_value?: number | null; crossed_value?: number | null;
}
export interface ClosedCard {
  key: string; kind: "combined" | "structure" | "single"; origin: string | null; mode: string; title: string | null;
  exit_reason: string | null; fired_kind: string | null; stop: ClosedStop; fired_value: number | null; net_pnl: number | null;
  gross: number | null; charges: number | null; slippage: ClosedSplit; times: ClosedTimes; closed_at: string | null; legs: ClosedLeg[];
}
export interface ClosedAnswer { period: ClosedPeriod; since: string | null; capped: boolean; cards: ClosedCard[] }

export const closedApi = {
  list: (period: ClosedPeriod) => request<ClosedAnswer>(`/positions/closed?period=${period}`),
};

export const NOT_RECORDED = "Not recorded";
export const NO_STOP_SET = "No stop";

/** The card's name: the strategy / combined exit, the structure, or the one contract held. Pure. */
export function cardTitle(c: ClosedCard): string {
  if (c.kind === "single") return c.legs[0]?.symbol ?? "Position";
  const n = c.legs.length;
  return `${c.title ?? "Legs placed together"} · ${n} ${n === 1 ? "leg" : "legs"}`;
}

/** The stop the user set, with what it measured - "No stop" for none (a stored 0 is "no stop", never "0.00"). Pure. */
export function stopSetText(c: Pick<ClosedCard, "stop">): string {
  const { measure, set, spot_symbol: spot } = c.stop;
  if (set === null || set === undefined || !Number.isFinite(set) || set === 0) return NO_STOP_SET;
  switch (measure) {
    case "MTM_INR": return `Combined loss ${formatINR(Math.abs(set))}`;
    case "NET_PREMIUM": return `Net premium ${formatPrice(set)}`;
    case "SPOT": return `${spot ?? "Spot"} at ${formatPrice(set)}`;
    case "PREMIUM": return `Premium ${formatPrice(set)}`;
    case "STRUCTURE_VALUE": return `Spread value ${formatPrice(set)} a unit`;
    case "STRUCTURE_PNL": return `Loss ${formatINR(Math.abs(set))} a unit`;
    default: return `Price ${formatPrice(set)}`;
  }
}

/** A trailed stop: where it was when it fired (₹ MTM signed). Null when it never moved. Pure. */
export function stopMovedText(c: Pick<ClosedCard, "stop">): string | null {
  const { trailed, in_force: at, measure } = c.stop;
  if (!trailed || at === null || at === undefined) return null;
  return measure === "MTM_INR" ? `moved to ${formatSignedINR(at)}` : `moved to ${formatPrice(at)}`;
}

/** A value in the stop's own unit (₹ MTM signed, else a price); "Not recorded" when the record does not hold it. Pure. */
export function measureText(value: number | null | undefined, measure: string | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return NOT_RECORDED;
  return measure === "MTM_INR" ? formatSignedINR(value, { paise: true }) : formatPrice(value);
}

/** The value the exit fired at, in the stop's own unit; "Not recorded" when the record does not hold it. Pure. */
export function firedText(c: Pick<ClosedCard, "fired_value" | "stop">): string {
  return measureText(c.fired_value, c.stop.measure);
}

export interface SplitRow { key: "market" | "software" | "fill" | "charges"; label: string; value: number | null; note: string }

/** "Slippage = realised before charges - set stop" (owner 24 Dec: charges are not slippage) in its parts (owner order item 1 / 4). The broker / market part after the order
 * reached the exchange (LIVE) is its own row, never inside the software figure. `value` null: "Not recorded". Pure. */
export function splitRows(s: ClosedSplit): SplitRow[] {
  const rupees = s.unit === "INR";
  const live = s.fill_label === "broker / market";
  return [
    { key: "market", label: "Market move before our first reading beyond your stop", value: rupees ? s.market : null, note: "market" },
    { key: "software", label: "Software delay (first reading beyond the stop to the exit firing)", value: rupees ? s.software : null, note: "AiAlgoDesk" },
    { key: "fill", label: live ? "Broker / market (after the order reached the exchange)" : "Fill (paper bid / ask and your own slippage setting)",
      value: s.fill, note: live ? "broker / market" : "fill model" },
    // owner 24 Dec: charges are not slippage - they show with the net P&L (Gross / Charges), not in this split
  ];
}

/** Do the recorded parts add up to the slippage (to the paisa)? Null when a part is not recorded. Pure. */
export function splitAddsUp(s: ClosedSplit): boolean | null {
  const parts = splitRows(s).map((r) => r.value);
  if (s.slippage === null || parts.some((v) => v === null)) return null;
  const sum = parts.reduce<number>((a, v) => a + (v as number), 0);
  return Math.abs(sum - s.slippage) < 0.011;
}

/** Where a leg's exit price came from, in plain words. Pure. */
export function fillSourceText(leg: Pick<ClosedLeg, "fill_source" | "own_slippage_pct">): string {
  const base: Record<string, string> = {
    ASK: "bought back at the ask", BID: "sold at the bid", LTP: "last traded price", "LAST TRADED": "last traded price (no fresh quote)",
    BROKER: "your broker's fill",
  };
  const words = leg.fill_source ? base[leg.fill_source] ?? leg.fill_source.toLowerCase() : null;
  if (!words) return NOT_RECORDED;
  const own = leg.own_slippage_pct ? ` + your slippage ${formatNumber(leg.own_slippage_pct, 2, { trim: true })}%` : "";
  return `${words}${own}`;
}

/** "12:04:53.258" (IST, no suffix) - the times of an exit are a second apart, so the milliseconds count. Pure. */
export function clockText(iso: string | null | undefined): string {
  if (!iso) return NOT_RECORDED;
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return NOT_RECORDED;
  const ms = String(at.getUTCMilliseconds()).padStart(3, "0");
  return `${formatTimeIST(at, { seconds: true, suffix: false })}.${ms}`;
}

/** Seconds after the fire ("+0.70 s"); null without both times. Pure. */
export function afterFire(fired: string | null, at: string | null): string | null {
  if (!fired || !at) return null;
  const d = (new Date(at).getTime() - new Date(fired).getTime()) / 1000;
  return Number.isFinite(d) ? `${d >= 0 ? "+" : "−"}${formatNumber(Math.abs(d), 2)} s` : null;
}

export interface TimeRow {
  key: "before" | "crossed" | "fired" | "sent" | "filled"; label: string; at: string; after: string | null;
  /** The value read at that moment in the stop's own unit, as text and as the number (null: not a reading, or not
   * recorded). */
  value: string | null; reading: number | null;
}

/** Last reading before the stop -> crossed -> fired -> sent -> filled (the first send and the last booking of the
 * legs). The two readings carry the value they measured, so the jump between them shows; only what is recorded. Pure. */
export function timeRows(t: ClosedTimes, measure: string | null = null): TimeRow[] {
  const pass = (p: string | null) => (p === "tick" ? " (live tick)" : p === "cycle" ? " (once-a-minute check)" : "");
  const read = (at: string | null, v: number | null | undefined) =>
    (at && v !== null && v !== undefined && Number.isFinite(v) ? { value: measureText(v, measure), reading: v } : { value: null, reading: null });
  const none = { value: null, reading: null };
  return [
    { key: "before", label: "Last reading before the stop", at: clockText(t.before), after: afterFire(t.fired, t.before),
      ...read(t.before, t.before_value) },
    { key: "crossed", label: `First reading beyond the stop${pass(t.crossed_pass)}`, at: clockText(t.crossed), after: null,
      ...read(t.crossed, t.crossed_value) },
    { key: "fired", label: `Exit fired${pass(t.fired_pass)}`, at: clockText(t.fired), after: null, ...none },
    { key: "sent", label: "Legs sent", at: clockText(t.first_sent), after: afterFire(t.fired, t.first_sent), ...none },
    { key: "filled", label: "Last leg filled", at: clockText(t.last_filled), after: afterFire(t.fired, t.last_filled), ...none },
  ];
}
