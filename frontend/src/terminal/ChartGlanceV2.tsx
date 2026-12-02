import { Zap } from "lucide-react";
import type { ReactElement } from "react";
import { cx } from "../components/primitives/cx";
import { glyph, toneOf, type ChartArea, type ChartView } from "./conclusion";

/**
 * The Chart section as a glance (owner 2 Dec, "make it attractive and catchy, so that making a trade decision becomes
 * easy"): the structure as one headline chip, the last event beside it, then the stored areas as a price ladder - seller
 * areas above, buyer areas below, the last closed price between them and the nearest area on each side marked. Nothing
 * new is read or decided: the same facts as the section's lines, in structure words (no buy / sell words, CLAUDE.md 3).
 * Only the nearest areas show at first; the rest fold under "More areas".
 */
export const NEAR_EACH_SIDE = 2;

export function ChartGlanceV2({ v }: { v: ChartView }) {
  const head = toneOf(v.direction);
  const against = v.event_direction && v.direction !== v.event_direction && (v.direction === "up" || v.direction === "down");
  const { shown, more } = splitAreas(v.areas, v.price !== null);
  return (
    <div data-chart-glance className="mt-space-1 space-y-space-2">
      <div className="flex flex-wrap items-center gap-space-1">
        <span data-structure={v.direction} className={cx("inline-flex items-center gap-space-1 rounded-pill border px-space-2 py-space-1 text-t13 font-semibold", head.text, head.tint, head.border)}>
          <span aria-hidden>{glyph(v.direction)}</span>{v.tf_words}: {cap(v.structure_words)}
        </span>
        {v.event && (
          <span data-event={v.event_direction ?? "none"}
            className={cx("inline-flex items-center gap-space-1 rounded-pill border px-space-2 py-space-1 text-t12",
              against ? "border-warn bg-warn-tint text-warn" : "border-subtle bg-surface-2 text-fg-muted")}>
            <span className="text-fg">Last: {v.event}</span>
            {v.event_direction && <span aria-label={v.event_direction}>{glyph(v.event_direction)}</span>}
          </span>
        )}
      </div>
      {v.trend && (
        <p data-daily-trend className={cx("flex gap-space-1 text-t12", toneOf(v.trend.direction).text)}>
          <span aria-hidden>{glyph(v.trend.direction)}</span><span className="text-fg-muted">{v.trend.words}</span>
        </p>
      )}
      {v.areas.length > 0 ? (
        <>
          <Ladder areas={shown} v={v} />
          {more.length > 0 && (
            <details data-more-areas className="group/more">
              <summary className="flex min-h-11 cursor-pointer list-none items-center text-t12 text-fg-muted hover:text-fg md:min-h-8 [&::-webkit-details-marker]:hidden">
                More areas ({more.length})
              </summary>
              <Ladder areas={more} v={{ ...v, price: null, price_text: null }} />
            </details>
          )}
        </>
      ) : (
        <p className="text-t12 text-fg-muted">No stored areas near the price on this chart.</p>
      )}
    </div>
  );
}

/** The nearest areas on each side of the price (and any the price is inside); the rest go under "More areas". Without a
 * price every area shows (there is no side to pick from). */
export function splitAreas(areas: readonly ChartArea[], hasPrice: boolean): { shown: ChartArea[]; more: ChartArea[] } {
  if (!hasPrice) return { shown: [...areas], more: [] };
  const above = areas.filter((a) => a.where === "above");
  const below = areas.filter((a) => a.where === "below");
  const keep = new Set<ChartArea>([...above.slice(-NEAR_EACH_SIDE), ...below.slice(0, NEAR_EACH_SIDE), ...areas.filter((a) => a.where === "inside" || a.commitment)]);
  return { shown: areas.filter((a) => keep.has(a)), more: areas.filter((a) => !keep.has(a)) };
}

function Ladder({ areas, v }: { areas: readonly ChartArea[]; v: ChartView }) {
  // The price line goes before the first area that is not above it (areas come highest first).
  const at = v.price_text ? areas.findIndex((a) => a.where !== "above") : -1;
  const priceAt = v.price_text ? (at === -1 ? areas.length : at) : -1;
  const rows: ReactElement[] = [];
  areas.forEach((a, i) => {
    if (i === priceAt) rows.push(<PriceRow key="price" text={v.price_text ?? ""} />);
    rows.push(<AreaRow key={`${a.side}-${a.low}-${a.high}-${a.timeframe}`} a={a} />);
  });
  if (priceAt === areas.length) rows.push(<PriceRow key="price" text={v.price_text ?? ""} />);
  return <ul data-ladder className="space-y-space-1">{rows}</ul>;
}

function PriceRow({ text }: { text: string }) {
  return (
    <li data-price-now className="flex items-center gap-space-2 text-t12 text-brand">
      <span aria-hidden className="h-px flex-1 border-t border-dashed border-brand" />
      <span className="shrink-0 font-semibold">Price now <span className="tabular-nums">{text}</span></span>
      <span aria-hidden className="h-px flex-1 border-t border-dashed border-brand" />
    </li>
  );
}

function AreaRow({ a }: { a: ChartArea }) {
  const t = toneOf(a.acts_as === "buyer" ? "up" : "down");
  const name = a.acts_as === "buyer" ? "Buyer area" : "Seller area";
  const inside = a.where === "inside";
  const nextWords = a.next ? (a.where === "above" ? "Next above" : "Next below") : inside ? "Price is here" : "";
  return (
    <li data-area={a.acts_as} data-area-state={a.state} data-area-where={a.where ?? "unknown"} data-next={a.next || undefined}
      title={a.state_words ? `${name}: ${a.state_words}` : undefined}
      className={cx("rounded-control border-l-4 px-space-2 py-space-1", t.border, a.next || inside ? t.tint : "bg-surface-2")}>
      <span className="flex items-center justify-between gap-space-2">
        <span className={cx("flex min-w-0 items-center gap-space-1", (a.next || inside) && "font-semibold")}>
          <span className={t.text} aria-hidden>{a.acts_as === "buyer" ? "▲" : "▼"}</span>
          <span className="truncate text-fg">{name}</span>
        </span>
        <span className={cx("shrink-0 text-t13 tabular-nums text-fg", (a.next || inside) && "font-semibold")}>{a.range}</span>
      </span>
      {(a.state_short || nextWords || a.commitment) && (
        <span className="mt-space-1 flex flex-wrap items-center gap-space-1 pl-space-4">
          {nextWords && <span className={cx("whitespace-nowrap rounded-pill border px-space-1 text-t12 font-semibold", t.border, t.text)}>{nextWords}</span>}
          {a.state_short && <StateChip a={a} />}
          {a.commitment && (
            <span data-commitment className="inline-flex items-center gap-space-1 whitespace-nowrap rounded-pill border border-warn bg-warn-tint px-space-1 text-t12 text-warn">
              <Zap size={12} aria-hidden />Commitment candle
            </span>
          )}
        </span>
      )}
    </li>
  );
}

function StateChip({ a }: { a: ChartArea }) {
  const tone = a.state === "fresh" ? "border-brand text-brand" : a.state === "flipped" ? "border-warn text-warn" : "border-subtle text-fg-muted";
  const words = a.state === "flipped" ? `Flipped (was ${a.side})` : a.state_short;
  return <span data-state-chip className={cx("whitespace-nowrap rounded-pill border px-space-1 text-t12 font-normal", tone)}>{words}</span>;
}

function cap(text: string): string {
  return text ? text[0].toUpperCase() + text.slice(1) : text;
}
