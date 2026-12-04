import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { cx } from "../components/primitives/cx";
import { basketApi, type BasketApi, type PositionsPayoff, type PositionsPayoffAsk } from "../fno/api";
import type { PosLeg } from "../fno/positionInsights";
import { moneyText } from "../fno/ticketModel";
import { PayoffCanvas } from "../optionsBuilder/PayoffCanvas";
import { seriesAt, type Leg } from "../optionsBuilder/model";
import { formatDateIST, formatNumber } from "../ui/format";
import { dayLabel, daysLeft, payoffAsk, zones, zoneText } from "./payoffLive";

/**
 * Owner 4 Dec ("Smjle nahi, and make it attractive and colourfull, dynamic pay off"): the Terminal's Payoff panel for
 * his own open positions - the options builder's payoff canvas (profit tinted green above zero, loss hatched red below
 * it, the max-loss line, the breakevens, the spot, today's line), read only: the strikes are marked, never dragged.
 * - numbers first, coloured by meaning: P&L now (today's line at the spot, when every leg has a live price), max profit,
 *   max loss, breakevens; then where the expiry payoff is a profit and where a loss, as price ranges;
 * - dynamic: it follows the spot and his live prices, and a day slider shows the line on a later day up to the expiry;
 * - the numbers come from the basket's own engine (`POST /api/paper/fno/positions/payoff`, which only computes).
 */

type Api = Pick<BasketApi, "positionsPayoff">;

/** The engine's answer for `ask`, the newest only; the last answer stays drawn while the next one is worked out. */
export function usePositionsPayoff(ask: PositionsPayoffAsk | null, api: Api): { out: PositionsPayoff | null; busy: boolean } {
  const [state, setState] = useState<{ out: PositionsPayoff | null; busy: boolean }>({ out: null, busy: false });
  const key = ask ? JSON.stringify(ask) : "";
  const seq = useRef(0);
  useEffect(() => {
    const n = ++seq.current;
    const ask: PositionsPayoffAsk | null = key ? JSON.parse(key) : null;   // the same ask, read through its key
    if (!ask) { setState({ out: null, busy: false }); return undefined; }
    setState((s) => ({ out: s.out, busy: true }));
    const timer = window.setTimeout(() => {
      api.positionsPayoff(ask).then((out) => { if (n === seq.current) setState({ out, busy: false }); },
        () => { if (n === seq.current) setState((s) => ({ out: s.out, busy: false })); });
    }, 250);
    return () => window.clearTimeout(timer);
  }, [key, api]);
  return state;
}

export function LivePayoffV2({ underlying, expiry, held, spot, prices, api = basketApi, now, fallback, after = null }: {
  underlying: string; expiry: string | null; held: readonly PosLeg[]; spot: number | null;
  /** his own live prices by trading symbol (the Positions read) */
  prices: Readonly<Record<string, number>> | null | undefined;
  api?: Api;
  now?: Date;
  /** shown while the engine's answer is not there (the plain expiry chart) */
  fallback: ReactNode;
  /** shown below the live payoff once it is there (the basket comparison) */
  after?: ReactNode;
}) {
  const [days, setDays] = useState(0);
  const today = useMemo(() => now ?? new Date(), [now]);
  const max = expiry ? daysLeft(expiry, today) : 0;
  const shown = Math.min(days, max);
  const ask = useMemo(() => payoffAsk(underlying, expiry, held, spot, prices, shown), [underlying, expiry, held, spot, prices, shown]);
  const { out, busy } = usePositionsPayoff(ask, api);
  if (!out || !out.ok || !spot) return <>{fallback}</>;
  return (
    <>
      <LivePayoffViewV2 out={out} spot={spot} underlying={underlying} expiry={expiry} days={shown} max={max} onDays={setDays} busy={busy} now={today} />
      {after}
    </>
  );
}

function Card({ label, value, tone, testId }: { label: string; value: string; tone: "up" | "down" | "plain"; testId: string }) {
  return (
    <div data-payoff-card={testId} className={cx("rounded-control px-space-3 py-space-2",
      tone === "up" ? "bg-up-tint" : tone === "down" ? "bg-down-tint" : "bg-surface-2")}>
      <div className="text-t12 text-fg-muted">{label}</div>
      <div className={cx("text-t18 font-semibold font-tabular", tone === "up" ? "text-up" : tone === "down" ? "text-down" : "text-fg")}>{value}</div>
    </div>
  );
}

/** The view (no state of its own: the tests render it). */
export function LivePayoffViewV2({ out, spot, underlying, expiry, days, max, onDays, busy = false, now }: {
  out: Extract<PositionsPayoff, { ok: true }>; spot: number; underlying: string; expiry: string | null;
  days: number; max: number; onDays: (days: number) => void; busy?: boolean; now: Date;
}) {
  const ex = out.extremes;
  const pnlNow = out.marked ? seriesAt(out.prices, out.today, spot) : null;
  const areas = zones(out.prices, out.at_expiry);
  const legs: Leg[] = out.open_legs.map((l) => ({ ...l, id: l.id ?? "" } as Leg));
  const tone = (v: number | null | undefined) => (typeof v === "number" ? (v >= 0 ? "up" : "down") : "plain") as "up" | "down" | "plain";
  return (
    <div className="space-y-space-3" data-payoff="live" data-busy={busy ? "true" : "false"}>
      <div className="grid grid-cols-2 gap-space-2 md:grid-cols-4">
        {pnlNow !== null && <Card label={`P&L now · ${underlying} ${formatNumber(spot, 1)}`} value={moneyText(pnlNow)} tone={tone(pnlNow)} testId="now" />}
        <Card label="Max profit" value={ex ? (ex.unbounded_profit ? "Unlimited" : moneyText(ex.max_profit)) : "See the chart"} tone="up" testId="max-profit" />
        <Card label="Max loss" value={ex ? (ex.unbounded_loss ? "Unlimited" : moneyText(ex.max_loss)) : "See the chart"} tone="down" testId="max-loss" />
        <Card label={out.breakevens && out.breakevens.length > 1 ? "Breakevens" : "Breakeven"}
          value={out.breakevens?.length ? out.breakevens.map((b) => formatNumber(Math.round(b), 0)).join(" · ") : "None"} tone="plain" testId="breakeven" />
      </div>

      {areas.length > 0 && (
        <div className="space-y-space-1" data-payoff="zones">
          <div className="text-t12 text-fg-muted">If {underlying} is here at expiry{expiry ? ` (${formatDateIST(expiry, { year: false })})` : ""}:</div>
          <div className="flex flex-wrap gap-space-2">
            {areas.map((z) => (
              <span key={`${z.from}-${z.to}`} data-zone={z.profit ? "profit" : "loss"}
                className={cx("rounded-full px-space-3 py-space-1 text-t13 font-medium font-tabular", z.profit ? "bg-up-tint text-up" : "bg-down-tint text-down")}>
                {z.profit ? "Profit" : "Loss"} · {zoneText(z)}
              </span>
            ))}
          </div>
        </div>
      )}

      <div className="rounded-panel border border-subtle p-space-2" data-payoff="canvas">
        <PayoffCanvas evaluation={out} legs={legs} spot={spot} step={1} onStrikeChange={() => undefined} readOnly />
      </div>

      {max > 0 && (
        <label className="block space-y-space-1" data-payoff="days">
          <span className="flex justify-between text-t12">
            <span className="text-fg-muted">Show the line on</span>
            <span className="font-semibold text-fg font-tabular" data-payoff="day-label">{dayLabel(days, now)}</span>
          </span>
          <input type="range" min={0} max={max} step={1} value={days} onChange={(e) => onDays(Number(e.target.value))}
            aria-label="Day the payoff line is shown for" className="min-h-11 w-full accent-brand" />
          <span className="flex justify-between text-t12 text-fg-muted"><span>Today</span><span>Expiry</span></span>
        </label>
      )}
      {!out.marked && (
        <p className="text-t12 text-fg-muted" data-payoff="unmarked">Today&apos;s line uses your entry prices until the live prices of every leg are known.</p>
      )}
    </div>
  );
}
