import type { PositionsPayoffAsk } from "../fno/api";
import type { PosLeg } from "../fno/positionInsights";
import { formatNumber } from "../ui/format";

/**
 * Owner 4 Dec ("Smjle nahi, and make it attractive and colourfull, dynamic pay off"): what the Terminal's live payoff
 * asks and shows, pure. Read only - it draws his own open legs and changes nothing.
 * - the ask: his open PAPER legs on the panel's one underlying and expiry, the spot, his own live prices (the Positions
 *   read, by trading symbol) and the day he looks at (0 = today);
 * - the zones: where the expiry payoff is a profit and where a loss, as price ranges (green / red on the panel).
 */

export function payoffAsk(underlying: string, expiry: string | null, held: readonly PosLeg[], spot: number | null,
  prices: Readonly<Record<string, number>> | null | undefined, days: number): PositionsPayoffAsk | null {
  if (!expiry || !spot || spot <= 0 || !held.length) return null;
  const marks: Record<string, number> = {};
  for (const leg of held) {
    const live = leg.ltp ?? prices?.[leg.symbol] ?? prices?.[leg.symbol.toUpperCase()];
    if (typeof live === "number" && Number.isFinite(live) && live > 0) marks[leg.symbol.toUpperCase()] = live;
  }
  return { underlying, expiry, spot, marks, days_forward: Math.max(0, Math.round(days)) };
}

/** Whole days from `now` to the expiry's close (15:30 IST), never below 0. */
export function daysLeft(expiry: string, now: Date): number {
  const [y, m, d] = expiry.split("-").map(Number);
  if (!y || !m || !d) return 0;
  const close = Date.UTC(y, m - 1, d, 10, 0);
  return Math.max(0, Math.floor((close - now.getTime()) / 86_400_000));
}

export interface Zone { from: number | null; to: number | null; profit: boolean }

/** The price ranges where `curve` (over `xs`) is a profit or a loss; the first is open below, the last open above. */
export function zones(xs: readonly number[], curve: readonly number[] | null | undefined): Zone[] {
  if (!curve || curve.length !== xs.length || !xs.length) return [];
  const out: Zone[] = [];
  let sign: boolean | null = null;
  let from: number | null = null;
  for (let i = 0; i < xs.length; i++) {
    const v = curve[i];
    if (Math.abs(v) < 1e-6) continue;                         // exactly flat at zero: the side does not change here
    const profit = v > 0;
    if (sign === null) { sign = profit; continue; }
    if (profit !== sign) {
      let j = i - 1;
      while (j > 0 && Math.abs(curve[j]) < 1e-6) j--;
      const a = curve[j];
      const at = xs[j] + ((xs[i] - xs[j]) * a) / (a - v);      // where the line crosses zero
      out.push({ from, to: at, profit: sign });
      from = at;
      sign = profit;
    }
  }
  if (sign !== null) out.push({ from, to: null, profit: sign });
  return out;
}

export function zoneText(z: Zone): string {
  const at = (v: number) => formatNumber(Math.round(v), 0);
  if (z.from === null && z.to === null) return "At every price";
  if (z.from === null) return `Below ${at(z.to as number)}`;
  if (z.to === null) return `Above ${at(z.from)}`;
  return `${at(z.from)} – ${at(z.to)}`;
}

/** "Today" or "In 2 days · 6 Dec". */
export function dayLabel(days: number, now: Date): string {
  if (days <= 0) return "Today";
  const on = new Date(now.getTime() + days * 86_400_000);
  const date = on.toLocaleDateString("en-IN", { day: "numeric", month: "short", timeZone: "Asia/Kolkata" });
  return `In ${days} day${days === 1 ? "" : "s"} · ${date}`;
}
