import type { DayRange } from "../api/tradesPaging";
import type { TradeRecord } from "../types";
import { istDate, orderFillRows, type OrderFillRow } from "./model";

/**
 * ORD-RANGE (owner order ATP_ORDER_ORDERS_RANGE): My trades › Orders shows one period at a time - Today by default,
 * older orders only through a range the user picks. Days are IST calendar days (YYYY-MM-DD, both ends included), the
 * same days the server counts (GET /trades?from=&to=, GET /trades/counts): an entry fill on the day of its entry time,
 * an exit fill on the day of its exit time.
 */

export type { DayRange };
export type RangeKey = "today" | "yesterday" | "week" | "month" | "custom";

export const RANGE_CHOICES: readonly { key: RangeKey; label: string; short?: string }[] = [
  { key: "today", label: "Today" },
  { key: "yesterday", label: "Yesterday" },
  { key: "week", label: "This week", short: "Week" },
  { key: "month", label: "This month", short: "Month" },
  { key: "custom", label: "Custom" },
];

const DAY = /^\d{4}-\d{2}-\d{2}$/;

/** A real calendar day written YYYY-MM-DD. */
export function isDay(text: string | null | undefined): text is string {
  if (!text || !DAY.test(text)) return false;
  const d = new Date(`${text}T00:00:00Z`);
  return !Number.isNaN(d.getTime()) && d.toISOString().slice(0, 10) === text;
}

/** The calendar day `k` days after `day` (k may be negative). */
export function shiftDay(day: string, k: number): string {
  return new Date(Date.parse(`${day}T00:00:00Z`) + k * 86_400_000).toISOString().slice(0, 10);
}

/** The days of a preset on `now`'s IST day: the week starts on Monday; "custom" starts as today. */
export function presetRange(key: RangeKey, now: Date = new Date()): DayRange {
  const today = istDate(now);
  if (key === "yesterday") { const y = shiftDay(today, -1); return { from: y, to: y }; }
  if (key === "week") {
    const sinceMonday = (new Date(`${today}T00:00:00Z`).getUTCDay() + 6) % 7;
    return { from: shiftDay(today, -sinceMonday), to: today };
  }
  if (key === "month") return { from: `${today.slice(0, 8)}01`, to: today };
  return { from: today, to: today };
}

/** The preset these days are on `now`'s IST day (the first that matches), else "custom". */
export function rangeKeyOf(range: DayRange, now: Date = new Date()): RangeKey {
  for (const key of ["today", "yesterday", "week", "month"] as const) {
    const p = presetRange(key, now);
    if (p.from === range.from && p.to === range.to) return key;
  }
  return "custom";
}

/** The range a link asks for (`?from=&to=`): one end alone is that single day; anything malformed is no range. */
export function parseRange(params: URLSearchParams): DayRange | null {
  const from = params.get("from");
  const to = params.get("to");
  if (!isDay(from) && !isDay(to)) return null;
  if ((from && !isDay(from)) || (to && !isDay(to))) return null;
  const a = isDay(from) ? from : (to as string);
  const b = isDay(to) ? to : a;
  return a <= b ? { from: a, to: b } : null;
}

/** The period in words, for the empty list ("No orders today."). */
export function periodWords(key: RangeKey, range: DayRange): string {
  if (key === "today") return "today";
  if (key === "yesterday") return "yesterday";
  if (key === "week") return "this week";
  if (key === "month") return "this month";
  return range.from === range.to ? "on this day" : "in these dates";
}

/** Whether a fill time falls on one of the range's IST days. */
export function inRange(at: string, range: DayRange): boolean {
  const day = istDate(at);
  return day >= range.from && day <= range.to;
}

/**
 * The fills of `trades` on the range's days, newest first. The server places each trade by its newest fill in the
 * range, so while older trades are still unread (`more`) only the fills at or after the last read trade's place are
 * shown - the list is then exactly the newest fills of the range, and "Show older" adds the next ones.
 */
export function rangeFillRows(trades: readonly TradeRecord[], range: DayRange, more: boolean): OrderFillRow[] {
  const rows = orderFillRows(trades).filter((r) => inRange(r.at, range));
  const last = trades[trades.length - 1];
  if (!more || !last) return rows;
  const places = [last.entry_time, last.exit_time].filter((t): t is string => !!t && inRange(t, range)).map((t) => Date.parse(t));
  if (places.length === 0) return rows;
  const boundary = Math.max(...places);
  return rows.filter((r) => Date.parse(r.at) >= boundary);
}

const STORE = "atp_orders_range";

/** The range picked earlier in this browser tab (kept while the user moves between My trades' tabs); presets are
 * worked out again for today. Storage may be unavailable: then nothing is kept. */
export function loadPickedRange(now: Date = new Date()): { key: RangeKey; range: DayRange } | null {
  try {
    const saved = JSON.parse(sessionStorage.getItem(STORE) ?? "null") as { key?: string; from?: string; to?: string } | null;
    if (!saved) return null;
    const key = RANGE_CHOICES.find((c) => c.key === saved.key)?.key;
    if (!key) return null;
    if (key !== "custom") return { key, range: presetRange(key, now) };
    return isDay(saved.from) && isDay(saved.to) && saved.from <= saved.to ? { key, range: { from: saved.from, to: saved.to } } : null;
  } catch {
    return null;
  }
}

export function savePickedRange(key: RangeKey, range: DayRange): void {
  try {
    sessionStorage.setItem(STORE, JSON.stringify({ key, from: range.from, to: range.to }));
  } catch { /* intentional: storage unavailable; the choice lasts until the page is left */ }
}
