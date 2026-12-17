import { useCallback, useEffect, useRef, useState } from "react";
import { friendlyError } from "../api/errors";
import { guardText } from "../chartAnalyze/signalLanguage";
import { amwApi, type AmwCounts, type AmwReply } from "../chart/amwLayer";
import { isAmwReading, levelText, readingZones, stripOf, type AmwStrip } from "../chart/amwReading";
import { AmwChecklist, AmwPlanBLine } from "../chart/AmwChecklist";
import { Button } from "../components/primitives";
import { Chip } from "../ui/Chip";
import { isIndex } from "../paperbot/model";
import { card } from "./ReaderCardsV2";

/**
 * CP-AMW (owner 13 Dec, "Aicopilot mdhe chart reader mdhe Amw A1 add kr"): AMW A1 in the Copilot chart reader. Defaults
 * (OPEN_QUESTIONS CP-AMW-Q1..Q2): the AMW A1 engine's own reading of the typed symbol's stored candles - the same reading
 * as the Charts page's AMW A1 layer (GET /api/charts/layers/amw-a1), one line per timeframe AMW A1 counts on, details
 * collapsed. No AI call, no cost. Shown with the same rule as that layer (flag `amw_a1_bot`; the server's `on`); a read
 * runs only on the user's press. Stored candles only: an uploaded picture is not read by AMW A1. Signals only: nothing
 * here places, blocks or changes an order.
 */

export const AMW_FLAG = "amw_a1_bot";
export const AMW_TITLE = "AMW A1";
export const AMW_FREE = "Free · no AI call · stored candles";
export const AMW_NEED_SYMBOL = "Type a symbol first.";
export const AMW_STORED_ONLY = "AMW A1 reads stored candles only: pick \"AiAlgoDesk's stored candles\" above.";
export const AMW_NOTHING = "Nothing read on this timeframe yet.";
export const AMW_FAILED = "This timeframe did not read. Please try again.";

/** The reader's typed index names as the Charts page names them ("NIFTY 50" -> "NIFTY"), so both read the same bars. */
const ALIAS: Record<string, string> = { "NIFTY 50": "NIFTY", NIFTY50: "NIFTY", "NIFTY BANK": "BANKNIFTY", NIFTYBANK: "BANKNIFTY",
  "NIFTY FIN SERVICE": "FINNIFTY", "NIFTY FINANCIAL SERVICES": "FINNIFTY" };
export function amwSymbol(raw: string): string {
  const s = raw.trim().toUpperCase().replace(/\s+/g, " ");
  return ALIAS[s] ?? s;
}

const TF_WORDS: Record<string, string> = { "1m": "1 min", "3m": "3 min", "5m": "5 min", "15m": "15 min", "30m": "30 min",
  "1h": "1 hour", "4h": "4 hours", "1d": "1 day", "1w": "1 week" };
/** Highest timeframe first (the larger structure reads first). */
const ORDER = ["1w", "1d", "4h", "1h", "30m", "15m", "5m", "3m", "1m"];
export const sortTimeframes = (tfs: readonly string[]) =>
  [...tfs].sort((a, b) => (ORDER.indexOf(a) + 100 * Number(!ORDER.includes(a))) - (ORDER.indexOf(b) + 100 * Number(!ORDER.includes(b))));

export type AmwRow =
  | { tf: string; kind: "read"; strip: AmwStrip; status: string; trend: string | null; note: string | null }
  | { tf: string; kind: "said"; text: string }
  | { tf: string; kind: "failed"; text: string };

/** One timeframe's answer as the card shows it (pure): the reading's strip, else the server's plain reason. */
export function rowOf(tf: string, reply: AmwReply, index: boolean): AmwRow {
  const reading = reply.on && isAmwReading(reply.reading) ? reply.reading : null;
  if (!reading) return { tf, kind: "said", text: guardText(reply.reason || reply.note || AMW_NOTHING) };
  const strip = stripOf(reading, readingZones(reading, null, reading.labels[0]?.at ?? ""), (p) => levelText(p, index));
  const disagree = reading.reasons.includes("trend_disagree");   // G0 round 7 F4
  const details = disagree ? ["Larger wave structure and price structure differ", ...strip.details] : strip.details;
  return { tf, kind: "read", strip: { text: guardText(strip.text), chip: strip.chip, details: details.map(guardText),
                                         map: strip.map ? guardText(strip.map) : null, mapSteps: strip.mapSteps.map(guardText),
                                         planB: strip.planB ? guardText(strip.planB) : null,
                                         check: strip.check ? { summary: strip.check.summary,
                                           items: strip.check.items.map((x) => ({ ...x, text: guardText(x.text) })) } : null },
           status: reading.status, trend: reading.trend, note: reply.note ? guardText(reply.note) : null };
}

type State = { phase: "idle" } | { phase: "loading" } | { phase: "done"; symbol: string; rows: AmwRow[] };

const TREND_TONE = { up: "up", down: "down" } as const;

export default function AmwA1CardV2({ symbol, lake, on }: { symbol: string; lake: boolean; on: boolean }) {
  const [counts, setCounts] = useState<AmwCounts | null>(null);
  const [state, setState] = useState<State>({ phase: "idle" });
  const live = useRef(true);
  useEffect(() => () => { live.current = false; }, []);
  useEffect(() => {
    if (!on) return undefined;
    let alive = true;
    amwApi.timeframes().then(
      (r) => { if (alive) setCounts(r && Array.isArray(r.timeframes) && typeof r.text === "string" ? r : null); },
      () => { if (alive) setCounts(null); },
    );
    return () => { alive = false; };
  }, [on]);

  const typed = amwSymbol(symbol);
  const blocked = !lake ? AMW_STORED_ONLY : typed ? null : AMW_NEED_SYMBOL;

  const read = useCallback(async () => {
    if (!counts?.on || blocked) return;
    const tfs = sortTimeframes(counts.timeframes);
    const index = isIndex(typed);
    setState({ phase: "loading" });
    const rows = await Promise.all(tfs.map((tf) => amwApi.layer({ symbol: typed, exchange: "NSE", timeframe: tf }).then(
      (reply): AmwRow => rowOf(tf, reply, index),
      (e): AmwRow => ({ tf, kind: "failed", text: friendlyError(e) || AMW_FAILED }),
    )));
    if (live.current) setState({ phase: "done", symbol: typed, rows });
  }, [counts, blocked, typed]);

  if (!on || !counts?.on) return null;
  const loading = state.phase === "loading";
  return (
    <section className={card} aria-labelledby="reader-amw-title" data-card="chart-reader-amw" data-testid="reader-amw">
      <div className="flex flex-wrap items-center gap-space-2">
        <h3 id="reader-amw-title" className="mr-auto text-t15 font-semibold text-fg">{AMW_TITLE}</h3>
        {state.phase === "done" ? <Chip tone="neutral" name="reader-amw-symbol">{state.symbol}</Chip> : null}
      </div>
      <p className="mt-space-1 text-t12 text-fg-muted" data-testid="reader-amw-counts">{guardText(counts.text)}</p>
      {state.phase === "done" && (
        <ul className="mt-space-3 divide-y divide-subtle" data-testid="reader-amw-rows">
          {state.rows.map((r) => (
            <li key={r.tf} className="py-space-2" data-amw-tf={r.tf}>
              <div className="flex flex-wrap items-center gap-space-2">
                <span className="w-16 shrink-0 font-tabular text-t12 font-semibold text-fg">{TF_WORDS[r.tf] ?? r.tf}</span>
                {r.kind === "read" && r.trend && r.trend !== "range" && r.status !== "NONE" ? (
                  <Chip tone={TREND_TONE[r.trend as "up" | "down"] ?? "neutral"}>{r.trend === "up" ? "Up" : "Down"}</Chip>
                ) : null}
                {r.kind === "read" && r.strip.chip ? <Chip tone="warn">{r.strip.chip}</Chip> : null}
              </div>
              {r.kind === "read" ? (
                <>
                  <p className="mt-space-1 min-w-0 break-words font-tabular text-t14 text-fg" data-amw-strip>{r.strip.text}</p>
                  {r.strip.planB ? <AmwPlanBLine text={r.strip.planB} className="mt-space-1" /> : null}
                  {r.strip.check ? <AmwChecklist check={r.strip.check} className="mt-space-1" /> : null}
                  {r.strip.details.length || r.note ? (
                    <details className="mt-space-1">
                      <summary className="cursor-pointer text-t12 text-fg-muted">Details</summary>
                      <ul className="mt-space-1 list-disc pl-space-4 text-t12 text-fg-muted">
                        {r.strip.details.map((d) => <li key={d} className="break-words">{d}</li>)}
                        {r.note ? <li className="break-words">{r.note}</li> : null}
                      </ul>
                    </details>
                  ) : null}
                </>
              ) : (
                <p className={`mt-space-1 break-words text-t12 ${r.kind === "failed" ? "text-fg" : "text-fg-muted"}`}
                  role={r.kind === "failed" ? "alert" : undefined}>{r.text}</p>
              )}
            </li>
          ))}
        </ul>
      )}
      <div className="mt-space-3 flex flex-col gap-space-2 sm:flex-row sm:items-center">
        <Button variant="primary" className="h-11 w-full sm:w-auto md:h-9" disabled={Boolean(blocked) || loading}
          reason={blocked ?? undefined} onClick={() => void read()} data-testid="reader-amw-read">
          {loading ? "Reading…" : state.phase === "done" ? "Read again" : "Read with AMW A1"}
        </Button>
        <span className="text-t12 text-fg-muted">{AMW_FREE}</span>
      </div>
    </section>
  );
}
