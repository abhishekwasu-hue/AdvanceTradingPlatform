import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { AskAiAbout } from "../copilot/AskAiAbout";
import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { CardV2, ChipV2, EmptyStateV2, LoadFailedV2, LoadingRowsV2 } from "../dashboard/CardV2";
import { dataOf, LOADING, usePolled, type Loadable } from "../dashboard/useDashboardData";
import type { PageProps } from "../routes";
import { useColourV2 } from "../ui/colourV2";
import { DirectionChip } from "../ui/DirectionChip";
import { EMPTY } from "../ui/format";
import { PageFootnote } from "../ui/numbersFirst";
import { useFeatures } from "../ui/useFeatures";
import { LiveBadge, PaperBadge } from "../ui/PaperBadge";
import { showsPaper } from "../ui/paperWords";
import type { TradeRecord } from "../types";
import { SubTabs } from "../ui/SubTabs";
import type { OrderFillRow } from "./model";
import {
  isDay, loadPickedRange, parseRange, periodWords, presetRange, RANGE_CHOICES, rangeFillRows, rangeKeyOf, savePickedRange,
  type DayRange, type RangeKey,
} from "./ordersRange";
import BrokerBookV2 from "./BrokerBookV2";
import { BUTTON_SECONDARY, FIELD, PageTitleV2, TileV2, TilesV2 } from "./PartsV2";

const REFRESH_MS = 60_000;
const every = (ms: number) => () => ms;
/** Fills shown before "Show all". */
export const ORDERS_SHOWN = 30;
/** REV-1 M3: trades read per page; "Show older trades" reads one more page (the poll re-reads only what is shown). */
export const ORDERS_TRADES_PAGE = 50;

type Filter = "all" | "Entry" | "Exit";
const FILTERS: readonly { key: Filter; label: string }[] = [
  { key: "all", label: "All" }, { key: "Entry", label: "Entries" }, { key: "Exit", label: "Exits" },
];

const sameRange = (a: DayRange, b: DayRange) => a.from === b.from && a.to === b.to;

/**
 * UX-10 My trades wave (UI audit rows "My trades - Orders": H5-H fills table wider than a phone, H4-H browser-locale
 * times, H1-M legacy page): My trades › Orders in the v2 shell. H1 order: title → tiles → the fills as a list (one
 * row per fill, two lines, fits 360 px), IST times. Read-only.
 *
 * ORD-RANGE (owner order ATP_ORDER_ORDERS_RANGE): one period at a time - Today by default; Yesterday, This week, This
 * month or Custom dates on the range row at the top. The choice is kept in the address (?from=&to=, so a link opens
 * the same view) and for this browser tab (so it stays while the user moves between My trades' tabs). The tiles are
 * the server's exact counts for the period (GET /trades/counts) and "Open now" is every position open now; the list
 * reads only the period's trades (GET /trades?from=&to=), 50 at a time, newest fill first.
 */
export default function OrdersV2(_props: PageProps = {}) {
  const { user } = useAuth();
  const signedIn = !!user;
  const features = useFeatures();
  const [params, setParams] = useSearchParams();
  const [picked, setPicked] = useState<{ key: RangeKey; range: DayRange }>(
    () => loadPickedRange() ?? { key: "today", range: presetRange("today") });
  const linked = parseRange(params);
  const range = linked ?? picked.range;
  const rangeKey: RangeKey = linked && !sameRange(linked, picked.range) ? rangeKeyOf(linked) : picked.key;
  const rangeId = `${range.from}|${range.to}`;
  const pick = useCallback((key: RangeKey, next: DayRange) => {
    setPicked({ key, range: next });
    savePickedRange(key, next);
    setParams((p) => { const n = new URLSearchParams(p); n.set("from", next.from); n.set("to", next.to); return n; }, { replace: true });
  }, [setParams]);

  const [pages, setPages] = useState(1);
  const [page, reloadPage] = usePolled(async () => ({ id: rangeId, ...(await api.listNewestTradesInRange(pages * ORDERS_TRADES_PAGE, range)) }),
    every(REFRESH_MS), signedIn);
  const [countsRead, reloadCounts] = usePolled(async () => ({ id: rangeId, counts: await api.tradeFillCounts(range) }), every(REFRESH_MS), signedIn);
  useEffect(() => { if (pages > 1) reloadPage(); }, [pages, reloadPage]);      // the older page now, not at the next poll
  const [filter, setFilter] = useState<Filter>("all");
  const [all, setAll] = useState(false);
  const firstRange = useRef(rangeId);
  useEffect(() => {                                                            // a new period: read it now, from its first page
    if (firstRange.current === rangeId) return;
    firstRange.current = rangeId;
    setPages(1);
    setAll(false);
    reloadPage();
    reloadCounts();
  }, [rangeId, reloadPage, reloadCounts]);

  // A read of an earlier period is not this period's answer: until the new one arrives the block is loading.
  const loaded = page.status === "ok" && page.data.id === rangeId ? page.data : null;
  const trades: Loadable<TradeRecord[]> = loaded ? { status: "ok", data: loaded.rows } : page.status === "error" ? page : LOADING;
  const counts = countsRead.status === "ok" && countsRead.data.id === rangeId ? countsRead.data.counts : null;
  const countsState = counts ? "ok" : countsRead.status === "error" ? "error" : "loading";
  const more = loaded?.more ?? false;
  const loadingOlder = more && (loaded?.rows.length ?? 0) < pages * ORDERS_TRADES_PAGE;
  const rows = useMemo(() => rangeFillRows(loaded?.rows ?? [], range, more), [loaded, range, more]);
  const listed = filter === "all" ? rows : rows.filter((r) => r.kind === filter);
  const total = counts ? (filter === "all" ? counts.fills : filter === "Entry" ? counts.entries : counts.exits) : listed.length;
  const shown = all ? listed : listed.slice(0, ORDERS_SHOWN);
  const value = (n: number | undefined) => (n === undefined ? EMPTY : String(n));
  const yesterday = presetRange("yesterday");

  if (!signedIn) return null;

  return (
    <div className="mx-auto w-full space-y-space-4 md:space-y-space-6" data-page="orders-v2">
      <PageTitleV2 title="Orders" subtitle="Every entry and exit of your trades in the period you pick, newest first."
        action={showsPaper((dataOf(trades) ?? []).map((t) => t.mode)) ? <PaperBadge className="self-start md:self-auto" /> : undefined} />

      <OrdersRangeV2 rangeKey={rangeKey} range={range} onPick={pick} />

      <section aria-label="Summary" data-block="summary">
        {countsState === "loading" ? <LoadingRowsV2 rows={2} /> : (
          <TilesV2>
            <TileV2 testId="fills" label="Fills" value={value(counts?.fills)} />
            <TileV2 testId="entries" label="Entries" value={value(counts?.entries)} />
            <TileV2 testId="exits" label="Exits" value={value(counts?.exits)} />
            <TileV2 testId="open-now" label="Open now" value={value(counts?.open_now)} />
          </TilesV2>
        )}
      </section>

      <CardV2 title="Fills" count={total} testId="orders">
        {trades.status === "loading" ? <LoadingRowsV2 /> : trades.status === "error" ? <LoadFailedV2 what="your orders" /> : rows.length === 0 ? (
          sameRange(range, yesterday)
            ? <EmptyStateV2 text={`No orders ${periodWords(rangeKey, range)}.`} action={{ label: "Signals", to: "/signals" }} />
            : <EmptyStateV2 text={`No orders ${periodWords(rangeKey, range)}.`}
                action={{ label: "Show yesterday", onClick: () => pick("yesterday", yesterday) }} />
        ) : (
          <>
            <div role="group" aria-label="Show" className="mb-space-3 inline-flex rounded-control border border-border p-px" data-orders-filter>
              {FILTERS.map((f) => (
                <button key={f.key} type="button" aria-pressed={filter === f.key} onClick={() => { setFilter(f.key); setAll(false); }}
                  className={`min-h-11 rounded-control px-space-3 text-t13 font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand md:min-h-9 ${filter === f.key ? "bg-surface-2 text-fg" : "text-fg-muted hover:text-fg"}`}>
                  {f.label}
                </button>
              ))}
            </div>
            <ul className="divide-y divide-subtle">
              {shown.map((r) => <OrderRowV2 key={r.key} row={r} />)}
            </ul>
            {listed.length > ORDERS_SHOWN && (
              <button type="button" onClick={() => setAll((a) => !a)} className={`${BUTTON_SECONDARY} mt-space-3 w-full`}>
                {all ? "Show fewer" : `Show all ${listed.length}`}
              </button>
            )}
            {more && (all || listed.length <= ORDERS_SHOWN) && (
              <button type="button" data-orders-older onClick={() => { setPages((p) => p + 1); setAll(true); }}
                disabled={loadingOlder} className={`${BUTTON_SECONDARY} mt-space-3 w-full`}>
                {loadingOlder ? "Loading older trades..." : "Show older trades"}
              </button>
            )}
          </>
        )}
      </CardV2>

      {/* Owner 14 Nov "Ho" (flag broker_book): his own broker's order list for today, read-only. */}
      {features.on("broker_book") && <BrokerBookV2 part="orders" />}

      {/* UX-11 U5: the page's one footer line, as on Positions (owner default: the My trades pages). */}
      <PageFootnote />
    </div>
  );
}

/** ORD-RANGE: the period row - Today | Yesterday | This week | This month | Custom, and the two dates for Custom. */
export function OrdersRangeV2({ rangeKey, range, onPick, now }: {
  rangeKey: RangeKey; range: DayRange; onPick: (key: RangeKey, range: DayRange) => void; now?: Date;
}) {
  const today = presetRange("today", now).to;
  const setFrom = (from: string) => { if (isDay(from)) onPick("custom", { from, to: range.to < from ? from : range.to }); };
  const setTo = (to: string) => { if (isDay(to)) onPick("custom", { from: range.from > to ? to : range.from, to }); };
  return (
    <section aria-label="Period" data-block="range" className="space-y-space-3">
      <SubTabs kind="toggle" label="Period" value={rangeKey} data={{ "orders-range": rangeKey }}
        items={RANGE_CHOICES.map((c) => ({ key: c.key, label: c.label, short: c.short, ariaLabel: c.label }))}
        onChange={(key) => onPick(key, key === "custom" ? range : presetRange(key, now))} />
      {rangeKey === "custom" && (
        <div className="grid grid-cols-2 gap-space-2 md:max-w-md" data-orders-custom>
          <label className="text-t13 text-fg-muted">From
            <input type="date" className={FIELD} value={range.from} max={today} onChange={(e) => setFrom(e.target.value)} data-orders-from />
          </label>
          <label className="text-t13 text-fg-muted">To
            <input type="date" className={FIELD} value={range.to} max={today} onChange={(e) => setTo(e.target.value)} data-orders-to />
          </label>
        </div>
      )}
    </section>
  );
}

export function OrderRowV2({ row }: { row: OrderFillRow }) {
  const colour = useColourV2();
  return (
    <li className="py-space-3 first:pt-0 last:pb-0" data-fill={row.key}>
      <div className="flex flex-wrap items-center gap-space-2">
        <span className="text-t15 font-semibold text-fg">{row.symbol}</span>
        <ChipV2 kind={row.kind === "Entry" ? "brand" : "outline"}>{row.kind}</ChipV2>
        {colour ? <DirectionChip side={row.side === "Long" ? "long" : "short"} />
          : <span className={`text-t13 font-medium ${row.side === "Long" ? "text-up" : "text-down"}`}>{row.side}</span>}
        {row.mode === "Live" && <LiveBadge />}
        {/* M72 PR-3: the Copilot beside the page, about this trade */}
        <span className="ml-auto"><AskAiAbout ctx={{ symbol: row.symbol, object: { kind: "trade", id: row.tradeId }, page: "orders" }} /></span>
      </div>
      <p className="mt-px font-tabular text-t13 text-fg-muted">{row.size} · at {row.price} · {row.when}</p>
      {(row.reason || row.strategy) && (
        <p className="mt-px text-t12 text-fg-muted">{[row.reason, row.strategy].filter(Boolean).join(" · ")}</p>
      )}
    </li>
  );
}
