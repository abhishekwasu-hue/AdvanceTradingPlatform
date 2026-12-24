import { useEffect, useState, type ReactNode } from "react";
import { CardV2, ChipV2, EmptyStateV2, LoadFailedV2, LoadingRowsV2 } from "../dashboard/CardV2";
import { dataOf, usePolled } from "../dashboard/useDashboardData";
import { DirectionChip } from "../ui/DirectionChip";
import { LiveBadge } from "../ui/PaperBadge";
import { Signed } from "../ui/Signed";
import { formatDateTimeIST, formatINR, formatLots, formatPrice, formatTimeIST } from "../ui/format";
import {
  NOT_RECORDED, PERIODS, cardTitle, closedApi, fillSourceText, firedText, splitRows, stopMovedText, stopSetText, timeRows,
  type ClosedCard, type ClosedPeriod,
} from "./closedPositions";

const REFRESH_MS = 60_000;
const SEGMENT = "inline-flex min-h-11 flex-1 basis-0 items-center justify-center whitespace-nowrap rounded-control px-space-2 text-t14 "
  + "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand md:min-h-9";
const SEGMENT_ON = "border border-brand bg-surface-2 font-semibold text-fg";
const SEGMENT_OFF = "border border-transparent font-medium text-fg-muted hover:bg-surface-2 hover:text-fg";

/**
 * SLIP-ZERO item 1 / 4 (owner order, 14 Dec): "Closed today" under the open positions - ONE card per position (a
 * combined / strategy exit, legs placed together, or one trade) with the stop he set, the value it fired at and the
 * realised NET P&L; the slippage split and the times sit behind "How this exit went". Shown in every broker state: these
 * are his own records, not broker prices. Read only (nothing here places or changes an order).
 */
export default function ClosedPositionsV2({ on }: { on: boolean }) {
  const [period, setPeriod] = useState<ClosedPeriod>("today");
  const [count, setCount] = useState<number | undefined>(undefined);
  const meta = PERIODS.find((p) => p.key === period) ?? PERIODS[0];
  return (
    <CardV2 title={meta.title} count={count} testId="closed-positions">
      <div role="group" aria-label="Which closed positions" className="mb-space-3 flex gap-space-1 rounded-control bg-surface-1 p-space-1">
        {PERIODS.map((p) => (
          <button key={p.key} type="button" aria-pressed={p.key === period} onClick={() => setPeriod(p.key)} data-period={p.key}
            className={`${SEGMENT} ${p.key === period ? SEGMENT_ON : SEGMENT_OFF}`}>
            {p.label}
          </button>
        ))}
      </div>
      {/* one list per period: a new period reads afresh (no stale cards from the last one) */}
      <ClosedList key={period} period={period} on={on} empty={meta.empty} onCount={setCount} />
    </CardV2>
  );
}

function ClosedList({ period, on, empty, onCount }: { period: ClosedPeriod; on: boolean; empty: string; onCount: (n: number | undefined) => void }) {
  const [state] = usePolled(() => closedApi.list(period), () => REFRESH_MS, on);
  const answer = dataOf(state);
  const cards = answer?.cards ?? [];
  useEffect(() => { onCount(answer ? answer.cards.length : undefined); }, [answer, onCount]);
  if (state.status === "loading") return <LoadingRowsV2 />;
  if (state.status === "error") return <LoadFailedV2 what="your closed positions" />;
  return (
    <>
      {cards.length === 0 ? <EmptyStateV2 text={empty} /> : (
        <ul className="space-y-space-3">
          {cards.map((c) => <ClosedCardV2 key={c.key} card={c} dated={period !== "today"} />)}
        </ul>
      )}
      {answer?.capped && <p className="mt-space-3 text-t12 text-fg-muted">Showing the most recent closed positions only.</p>}
    </>
  );
}

function Fact({ label, children, testId }: { label: string; children: ReactNode; testId?: string }) {
  return (
    <div className="min-w-0" data-fact={testId}>
      <dt className="text-t12 text-fg-muted">{label}</dt>
      <dd className="font-tabular text-t14 text-fg">{children}</dd>
    </div>
  );
}

const NotRecorded = () => <span className="text-fg-muted">{NOT_RECORDED}</span>;

export function ClosedCardV2({ card, dated = false }: { card: ClosedCard; dated?: boolean }) {
  const moved = stopMovedText(card);
  const split = card.slippage;
  const rows = splitRows(split);
  const times = timeRows(card.times, card.stop.measure);
  const anyPart = rows.some((r) => r.value !== null) || times.some((t) => t.at !== NOT_RECORDED);
  return (
    <li className="rounded-control border border-border px-space-3 py-space-3" data-closed-card={card.key} data-kind={card.kind}>
      <div className="flex items-start gap-space-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-space-2">
            <span className="min-w-0 break-words text-t15 font-semibold text-fg" data-card-title>{cardTitle(card)}</span>
            {card.mode === "LIVE" && <LiveBadge />}
          </div>
          <p className="mt-px text-t13 text-fg-muted">
            {card.exit_reason ?? "Closed"}{card.closed_at ? ` · ${dated ? formatDateTimeIST(card.closed_at) : formatTimeIST(card.closed_at)}` : ""}
          </p>
        </div>
        <div className="shrink-0 text-right" data-col="net">
          <div className="text-t12 text-fg-muted">Net P&amp;L</div>
          {card.net_pnl === null ? <NotRecorded /> : <Signed value={card.net_pnl} kind="money" paise className="text-t15 font-semibold" />}
        </div>
      </div>
      {card.gross !== null && card.charges !== null && (   /* owner 23 Dec: the net is after charges - show both parts */
        <p className="mt-px flex flex-wrap justify-end gap-x-space-3 text-t12 text-fg-muted" data-net-parts>
          <span>Gross <Signed value={card.gross} kind="money" paise /></span>
          <span>Charges <Signed value={-card.charges} kind="money" paise /></span>
        </p>
      )}

      <dl className="mt-space-2 grid grid-cols-2 gap-x-space-3 gap-y-space-2 sm:grid-cols-3">
        <Fact label="Your stop" testId="stop">{stopSetText(card)}{moved && <span className="text-t12 text-fg-muted"> ({moved})</span>}</Fact>
        <Fact label="Fired at" testId="fired">{card.fired_value === null ? <NotRecorded /> : firedText(card)}</Fact>
        <Fact label="Slippage vs your stop" testId="slippage">
          {split.slippage === null ? <NotRecorded /> : <Signed value={split.slippage} kind="money" paise />}
        </Fact>
      </dl>

      <ul className="mt-space-2 divide-y divide-subtle" data-legs>
        {card.legs.map((l) => (
          <li key={l.trade_id} className="flex flex-wrap items-baseline justify-between gap-x-space-3 gap-y-px py-space-1 text-t13" data-leg={l.trade_id}>
            <span className="flex min-w-0 flex-wrap items-center gap-space-2">
              {card.kind !== "single" && <span className="min-w-0 break-words font-medium text-fg">{l.symbol}</span>}
              <DirectionChip side={l.direction === "SHORT" ? "short" : "long"} />
              <span className="font-tabular text-fg-muted">{formatLots(l.quantity, l.lot_size)} · {formatPrice(l.entry_price)} → {formatPrice(l.exit_price)}</span>
            </span>
            <span className="flex items-baseline gap-space-2">
              {card.kind !== "single" && l.charges !== null && l.pnl !== null && <span className="text-t12 text-fg-muted" data-leg-charges>charges {formatINR(l.charges, { paise: true })}</span>}
              {l.pnl === null ? <NotRecorded /> : <Signed value={l.pnl} kind="money" paise className="text-t13" />}
            </span>
          </li>
        ))}
      </ul>

      <details className="mt-space-2" data-exit-detail>
        <summary className="inline-flex min-h-11 cursor-pointer select-none items-center text-t13 font-medium text-brand md:min-h-0">How this exit went</summary>
        <div className="mt-space-2 space-y-space-3 text-t13">
          {!split.recorded && <p className="text-fg-muted" data-not-recorded>This exit has no detailed record: parts not stored show as &ldquo;{NOT_RECORDED}&rdquo;.</p>}
          {anyPart && (
            <div>
              <p className="font-semibold text-fg">Slippage = realised before charges − your stop</p>
              <dl className="mt-space-1 divide-y divide-subtle" data-split>
                {rows.map((r) => (
                  <div key={r.key} className="flex items-baseline justify-between gap-space-3 py-space-1" data-part={r.key}>
                    <dt className="min-w-0 text-fg-muted">{r.label}</dt>
                    <dd className="shrink-0 font-tabular">{r.value === null ? <NotRecorded /> : <Signed value={r.value} kind="money" paise arrow={false} />}</dd>
                  </div>
                ))}
                <div className="flex items-baseline justify-between gap-space-3 py-space-1 font-semibold" data-part="total">
                  <dt className="text-fg">Total slippage</dt>
                  <dd className="shrink-0 font-tabular">{split.slippage === null ? <NotRecorded /> : <Signed value={split.slippage} kind="money" paise arrow={false} />}</dd>
                </div>
              </dl>
            </div>
          )}
          <div>
            <p className="font-semibold text-fg">Times (IST)</p>
            <dl className="mt-space-1 divide-y divide-subtle" data-times>
              {times.map((t) => (
                <div key={t.key} className="flex flex-wrap items-baseline justify-between gap-x-space-3 py-space-1" data-time={t.key}>
                  <dt className="min-w-0 text-fg-muted">{t.label}</dt>
                  <dd className="shrink-0 text-right font-tabular text-fg">
                    {t.value && (
                      <span className="font-semibold" data-reading>
                        {card.stop.measure === "MTM_INR" && t.reading !== null
                          ? <Signed value={t.reading} kind="money" paise arrow={false} /> : t.value}{" · "}
                      </span>
                    )}
                    {t.at}{t.after && <span className="text-fg-muted"> ({t.after})</span>}
                  </dd>
                </div>
              ))}
            </dl>
          </div>
          <div>
            <p className="font-semibold text-fg">Fill price source</p>
            <ul className="mt-space-1 space-y-px" data-fill-sources>
              {card.legs.map((l) => (
                <li key={l.trade_id} className="flex flex-wrap items-baseline justify-between gap-x-space-3">
                  <span className="min-w-0 break-words text-fg-muted">{l.symbol}</span>
                  <span className={l.fill_source ? "text-fg" : "text-fg-muted"}>{fillSourceText(l)}</span>
                </li>
              ))}
            </ul>
          </div>
          {card.kind === "combined" && card.mode === "LIVE" && (
            <ChipV2>The broker / market part is counted after the order reached the exchange.</ChipV2>
          )}
        </div>
      </details>
    </li>
  );
}
