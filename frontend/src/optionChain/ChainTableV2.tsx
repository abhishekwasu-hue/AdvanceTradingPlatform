import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { cx } from "../components/primitives/cx";
import { useColourV2 } from "../ui/colourV2";
import { formatPrice } from "../ui/format";
import { LegTradeButton, TradeHint } from "./panelBlocks";
import type { GlossaryKey } from "../ui/glossary";
import { TermHint } from "../ui/TermHint";
import {
  CALL_COLUMNS, PUT_COLUMNS, atmIndex, barPercent, centreScrollTop, columnShown, formatGreek,
  formatIv, formatOi, formatOiChangePct, formatStrike, isItm, maxOi, oiUnitCaption, type ColumnDef, type ColumnKey, type ColumnPrefs, type OiUnits,
} from "./model";
import type { ChainLeg, ChainRow, LiveChain } from "./types";

/**
 * OC1: the chain - CALLS on the left, the strike in the centre, PUTS on the right (the puts' columns mirror the calls').
 * - Default columns on each side: OI, OI change, LTP, IV, Volume (a phone: OI and LTP); Greeks and bid / ask under
 *   "Columns". The strike column stays in the centre when a phone scrolls the table sideways.
 * - The ATM row is highlighted and scrolled to the middle of the table when a symbol or expiry opens (not on every
 *   refresh: a trader who scrolled keeps the place). In-the-money cells are shaded (calls below the spot, puts above).
 * - A bar inside each OI cell shows its share of the side's highest OI; the strikes with the highest call OI and the
 *   highest put OI are marked "Max".
 * - OI change is neutral text with its sign only (+ / −): the up / down colours are for prices and P&L.
 * - A row opens its full details (`onPick`): a tap, a click, or Enter / Space on the focused row (each row is a tab
 *   stop, not a button: the table stays one control for the phone layout rules).
 * - FNO-1 (with `onPickLeg`, chain trading on): a tap on a call cell or a put cell opens that contract's actions (the
 *   strike cell still opens the row's details); on the focused row, C opens the call's and P the put's. A "P" next to
 *   the strike marks a call or put the user holds in PAPER (`held`, keys "strike|CE" / "strike|PE"). With
 *   `prefs.pct` the OI change shows in percent.
 * - F&O 8b-a (`setup`, the chain opened from one of the user's own signals): the call or put cells his own deployment
 *   settings land on are shaded, and the strike says "Main" / "Wing" ("from your settings" for a screen reader). A mark
 *   only shows; nothing is picked or opened by it.
 * - Colour v2 (flag `colour_v2`, owner 23 Oct; CV-3, owner 24 Oct): no side is tinted (red / green mean loss / profit
 *   in AiAlgoDesk, and large background fills are not allowed); an in-the-money strike keeps its one neutral step
 *   (`ITM_SHADE`, both sides, as with the flag off); the OI bars are red for calls and green for puts (a soft fill under
 *   the number and a solid edge, 3 : 1); the ATM row is a brand-blue tint. Text stays the plain text colours (AA,
 *   tokens.test.ts). Colour-blind mode the same, with orange call bars and blue put bars.
 * - Owner 13 Nov: the unit is said once above the table ("(OI and volume in lakhs)"); the cells carry the bare figures.
 * - M96 (owner, audit issues 7): OI, OI change and volume in lakhs ("0.50 L") or, by the Columns menu, as the broker's
 *   whole number; a table wider than its box opens with the strike column in the middle, the strike column stays at
 *   the edge it reaches when scrolled (it never sits over cells that have not scrolled past), a chevron marks the side
 *   with more columns, every row is a 44 px target on a phone, the "ATM" label is body text (AA), and the box lets
 *   the page scroll on at its ends (no scroll trap inside the Terminal's panel).
 */
const ITM_SHADE = "bg-surface-2";
const OI_BAR = {
  call: { bar: "border-b-2 border-oi-call bg-oi-call/25", top: "border-b-2 border-oi-call bg-oi-call/40" },
  put: { bar: "border-b-2 border-oi-put bg-oi-put/25", top: "border-b-2 border-oi-put bg-oi-put/40" },
} as const;

function cellText(key: ColumnDef["key"], leg: ChainLeg, pct = false, units?: OiUnits): string {
  switch (key) {
    // Owner 13 Nov: the bare figures; the unit is said once above the table (oiUnitCaption).
    case "oi": return formatOi(leg.oi, units, false, false);
    case "oi_change": return pct ? formatOiChangePct(leg.oi, leg.oi_change) : formatOi(leg.oi_change, units, true, false);
    case "volume": return formatOi(leg.volume, units, false, false);
    case "iv": return formatIv(leg.iv);
    case "ltp": case "bid": case "ask": return formatPrice(leg[key]);
    default: return formatGreek(key, leg[key]);
  }
}

/** M96: the "more columns this way" mark (no gradient: CA2 keeps tables free of them). */
const HINT = "pointer-events-none absolute top-space-2 z-[3] inline-flex h-5 w-5 items-center justify-center rounded-pill border border-subtle bg-surface-2 text-fg-muted shadow-card";

const SHOWN_CLASS = { all: "", desktop: "hidden md:table-cell", none: "hidden" } as const;
/** M63 I-7: the (?) on a jargon column, on the calls' header only (the first time the term shows; the puts mirror it). */
const COLUMN_TERMS: Partial<Record<ColumnKey, GlossaryKey>> = { ltp: "ltp", oi: "oi", oi_change: "oi-change", volume: "volume", iv: "iv", delta: "delta", gamma: "gamma", theta: "theta", vega: "vega" };

export default function ChainTableV2({ live, prefs, centreKey, onPick, onPickLeg, held, setup, areaMarks, hide }: {
  live: LiveChain;
  prefs: ColumnPrefs;
  /** The ATM row is centred once per key (symbol and expiry; FNO-1: and each "recentre" tap). */
  centreKey: string;
  onPick: (row: ChainRow) => void;
  /** FNO-1: a call or put cell tapped (chain trading on). */
  onPickLeg?: (row: ChainRow, side: "call" | "put") => void;
  /** FNO-1: the contracts the user holds in PAPER, as "strike|CE" / "strike|PE". */
  held?: ReadonlySet<string>;
  /** 8b-a: where the user's own settings land, "strike|CE" / "strike|PE" -> "Main" / "Wing" / "2nd". */
  setup?: ReadonlyMap<string, string>;
  /** TERM-2 R3 (optional): under a short strike, its distance to the nearest area, "strike|CE" / "strike|PE" -> words. */
  areaMarks?: ReadonlyMap<string, string>;
  /** M58 T4-5 (optional): columns left out for a narrow panel (the Terminal's chain: IV first, then OI change). */
  hide?: readonly ColumnKey[];
}) {
  const { rows, summary } = live;
  const spot = summary.spot;
  const atm = summary.atm_strike;
  const max = { call: maxOi(rows, "call"), put: maxOi(rows, "put") };
  const highest = { call: summary.max_call_oi_strike, put: summary.max_put_oi_strike };
  const calls = CALL_COLUMNS.filter((c) => columnShown(c, prefs) !== "none" && !hide?.includes(c.key));
  const puts = PUT_COLUMNS.filter((c) => columnShown(c, prefs) !== "none" && !hide?.includes(c.key));

  const box = useRef<HTMLDivElement>(null);
  const atmRow = useRef<HTMLTableRowElement>(null);
  const centred = useRef<string | null>(null);
  const atAt = atmIndex(rows, atm);
  const colour = useColourV2();
  useLayoutEffect(() => {
    if (centred.current === centreKey || atAt < 0 || !box.current || !atmRow.current) return;
    const head = box.current.querySelector("thead")?.getBoundingClientRect().height ?? 0;
    // The rows' area below the sticky header: the ATM row's middle in the middle of it.
    box.current.scrollTop = centreScrollTop(atmRow.current.offsetTop - head, atmRow.current.offsetHeight, box.current.clientHeight - head);
    centred.current = centreKey;
  }, [centreKey, atAt]);

  const legCells = (side: "call" | "put", cols: readonly ColumnDef[], row: ChainRow, isAtm: boolean) => {
    const leg = row[side];
    const itm = !isAtm && isItm(side, row.strike, spot);
    const marked = setup?.get(`${row.strike}|${side === "call" ? "CE" : "PE"}`);
    const pick = onPickLeg ? (e: { stopPropagation: () => void }) => { e.stopPropagation(); onPickLeg(row, side); } : undefined;
    return cols.map((c) => {
      const shown = SHOWN_CLASS[columnShown(c, prefs)];
      const tint = itm ? ITM_SHADE : null;   // the one neutral step, flag on or off (CV-3)
      const base = cx("relative whitespace-nowrap px-space-1 py-space-2 font-tabular md:px-space-2", side === "call" ? "text-right" : "text-left",
        marked ? "bg-brand/15" : tint, shown);
      if (c.key === "oi") {
        const top = highest[side] === row.strike;
        return (
          <td key={c.key} className={cx(base, top && "font-semibold shadow-[inset_0_0_0_1px_rgb(var(--brand))]")} data-itm={itm || undefined} data-setup={marked ? side : undefined}
            data-col={`${side}-${c.key}`}
            data-max-oi={top ? side : undefined} title={top ? `Highest ${side} OI` : undefined} onClick={pick}>
            <span aria-hidden data-oi-bar={side} className={cx("absolute inset-y-1", side === "call" ? "right-0" : "left-0",
              colour ? (top ? OI_BAR[side].top : OI_BAR[side].bar) : top ? "bg-brand/30" : "bg-brand/15")}
              style={{ width: `${barPercent(leg.oi, max[side])}%` }} />
            <span className="relative inline-flex items-center gap-space-1">
              {top && side === "put" && <MaxMark />}
              <span>{cellText("oi", leg, false, prefs.units)}</span>
              {top && side === "call" && <MaxMark />}
            </span>
            {top && <span className="sr-only">{` (highest ${side} OI)`}</span>}
          </td>
        );
      }
      return (
        <td key={c.key} className={cx(base, "text-fg")} data-itm={itm || undefined} data-setup={marked ? side : undefined} onClick={pick}
          data-col={`${side}-${c.key}`} data-cell={c.key === "ltp" ? `${side}-${row.strike}` : undefined}>
          {cellText(c.key, leg, prefs.pct === true, prefs.units)}
        </td>
      );
    });
  };

  // M96: a table wider than its box opens with the strike column in the middle; scrolled sideways, the strike column
  // stays at the edge it reaches (sticky at both edges), so it only covers cells that are leaving the box - never the
  // cells beside it. A chevron marks each side that has more columns. A table that fits keeps every column where it is.
  const [wide, setWide] = useState(false);
  const [more, setMore] = useState<{ left: boolean; right: boolean }>({ left: false, right: false });
  const edges = useCallback(() => {
    const el = box.current;
    if (!el) return;
    const left = el.scrollLeft > 1;
    const right = el.scrollLeft + el.clientWidth < el.scrollWidth - 1;
    setMore((m) => (m.left === left && m.right === right ? m : { left, right }));
  }, []);
  const sideCentred = useRef<string | null>(null);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el || !wide || sideCentred.current === centreKey) return;
    const head = el.querySelector<HTMLElement>("[data-strike-col]");
    if (!head) return;
    let natural = 0;                                          // the strike column's place without sticky offsets
    for (let p = head.previousElementSibling; p; p = p.previousElementSibling) natural += (p as HTMLElement).offsetWidth;
    el.scrollLeft = Math.max(0, Math.round(natural + head.offsetWidth / 2 - el.clientWidth / 2));
    sideCentred.current = centreKey;
    edges();
  }, [wide, centreKey, edges]);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return undefined;
    const measure = () => { setWide(el.scrollWidth > el.clientWidth + 1); edges(); };
    measure();
    if (typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    const table = el.querySelector("table");
    if (table) ro.observe(table);
    return () => ro.disconnect();
  }, [calls.length, puts.length, edges]);
  // Owner 14 Nov: with chain trading on, the strike cell also holds the CE / PE "B/S" buttons (one line, never wrapped).
  const strikeSticky = cx(wide && "sticky left-0 right-0 z-[1]", "text-center",
    onPickLeg ? "whitespace-nowrap" : "w-[4.5rem] min-w-[4.5rem] md:w-[5.5rem] md:min-w-[5.5rem]");
  return (
    <div className="space-y-space-1">
    {onPickLeg && <TradeHint />}
    <p className="text-right text-t12 text-fg-muted" data-oi-unit>({oiUnitCaption(prefs.units, "OI and volume")})</p>
    <div className="relative">
    <div ref={box} data-chain-scroll data-wide={wide || undefined} onScroll={edges}
      className="max-h-[60vh] overflow-auto rounded-panel border border-subtle bg-surface-1 md:max-h-[min(70vh,44rem)]">
      <table className="w-full border-separate border-spacing-0 text-t13" aria-label={`Option chain for ${live.underlying}`}>
        <thead className="sticky top-0 z-[2] bg-surface-1">
          <tr className="text-t12 font-medium text-fg-muted">
            {calls.map((c) => (
              <th key={c.key} scope="col" className={cx("whitespace-nowrap border-b border-subtle bg-surface-1 px-space-1 py-space-2 text-right font-medium md:px-space-2", SHOWN_CLASS[columnShown(c, prefs)])}>
                <span className="sr-only">Call </span>{c.label}{termOf(c.key)}
              </th>
            ))}
            <th scope="col" data-strike-col className={cx(strikeSticky, "border-b border-subtle bg-surface-2 px-space-1 py-space-2 font-semibold text-fg md:px-space-2")}>Strike</th>
            {puts.map((c) => (
              <th key={c.key} scope="col" className={cx("whitespace-nowrap border-b border-subtle bg-surface-1 px-space-1 py-space-2 text-left font-medium md:px-space-2", SHOWN_CLASS[columnShown(c, prefs)])}>
                <span className="sr-only">Put </span>{c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const isAtm = row.strike === atm;
            return (
              <tr key={row.strike} ref={isAtm ? atmRow : undefined} data-strike={row.strike} data-atm={isAtm || undefined}
                tabIndex={0} onClick={() => onPick(row)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onPick(row); }
                  else if (onPickLeg && (e.key === "c" || e.key === "p")) { e.preventDefault(); onPickLeg(row, e.key === "c" ? "call" : "put"); }
                }}
                aria-keyshortcuts={onPickLeg ? "C P" : undefined}
                className={cx("h-11 cursor-pointer hover:bg-surface-2 md:h-auto focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand [&>td]:border-b [&>td]:border-subtle",
                  isAtm && (colour ? "bg-brand-tint" : "bg-brand/10"))}>
                {legCells("call", calls, row, isAtm)}
                <th scope="row" className={cx(strikeSticky, "px-space-1 py-space-2 font-tabular font-semibold text-fg border-b border-subtle md:px-space-2", isAtm ? (colour ? "bg-brand-tint" : "bg-surface-3") : "bg-surface-1")}>
                  {onPickLeg && <LegTradeButton underlying={live.underlying} strike={row.strike} side="call" onPick={() => onPickLeg(row, "call")} />}
                  {held?.has(`${row.strike}|CE`) && <HeldMark side="call" />}
                  {formatStrike(row.strike)}
                  {held?.has(`${row.strike}|PE`) && <HeldMark side="put" />}
                  {onPickLeg && <LegTradeButton underlying={live.underlying} strike={row.strike} side="put" onPick={() => onPickLeg(row, "put")} />}
                  {isAtm && <span className="block text-t12 font-semibold text-fg">ATM<span className="sr-only">, at the money</span></span>}
                  {setup && <SetupMark call={setup.get(`${row.strike}|CE`)} put={setup.get(`${row.strike}|PE`)} />}
                  {areaMarks && <AreaMark call={areaMarks.get(`${row.strike}|CE`)} put={areaMarks.get(`${row.strike}|PE`)} />}
                </th>
                {legCells("put", puts, row, isAtm)}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
    {/* M96: a chevron on the header row of each side with more columns (a phone sees the put OI is there). */}
    {more.left && <span aria-hidden data-scroll-hint="left" className={cx(HINT, "left-space-1")}><ChevronLeft size={14} /></span>}
    {more.right && <span aria-hidden data-scroll-hint="right" className={cx(HINT, "right-space-1")}><ChevronRight size={14} /></span>}
    </div>
    </div>
  );
}

/** TERM-2 R3: under a short strike, the distance to the nearest stored area ("Area 0.42% above") - words and numbers only. */
function AreaMark({ call, put }: { call?: string; put?: string }) {
  if (!call && !put) return null;
  return (
    <span className="block text-t12 font-normal text-fg-muted" data-area-mark>
      {call && <span className="block" data-area-side="call">{call}<span className="sr-only"> (your sold call)</span></span>}
      {put && <span className="block" data-area-side="put">{put}<span className="sr-only"> (your sold put)</span></span>}
    </span>
  );
}

/** FNO-1: "P" next to the strike - the user holds this call (left) or put (right) in PAPER. */
function HeldMark({ side }: { side: "call" | "put" }) {
  return (
    <span data-held={side} className={cx("inline-block rounded-pill bg-brand px-space-1 text-t12 font-semibold leading-4 text-on-brand", side === "call" ? "mr-space-1" : "ml-space-1")}>
      P<span className="sr-only">{side === "call" ? " (you hold the call)" : " (you hold the put)"}</span>
    </span>
  );
}

/** 8b-a: "Main" / "Wing" under the strike where the user's own settings land (call on the left, put on the right). */
function SetupMark({ call, put }: { call?: string; put?: string }) {
  if (!call && !put) return null;
  return (
    <span className="block text-t12 font-semibold text-brand" data-setup-mark>
      {call && <span>{call} call<span className="sr-only">, from your settings</span></span>}
      {call && put && " · "}
      {put && <span>{put} put<span className="sr-only">, from your settings</span></span>}
    </span>
  );
}

/** "Max" next to the highest OI of a side (from the md breakpoint; a phone has the outline and the bold figure). */
function MaxMark() {
  return <span aria-hidden className="hidden rounded-pill bg-brand px-space-1 text-t12 font-semibold leading-4 text-on-brand md:inline">Max</span>;
}

/** The column's (?) when its label is a trading term (floating: the chain box scrolls both ways). */
function termOf(key: ColumnKey) {
  const term = COLUMN_TERMS[key];
  return term ? <> <TermHint term={term} floating /></> : null;
}
