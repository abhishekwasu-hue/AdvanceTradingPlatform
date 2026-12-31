import { useCallback, useEffect, useRef, useState } from "react";
import { request } from "../api/client";
import { friendlyError } from "../api/errors";
import { guardText } from "../chartAnalyze/signalLanguage";
import { levelText } from "../chart/amwReading";
import { STATUS_WORDS, hasPlan, isVisionPlanReply, madeAt, visionPlanApi, type VisionPlanReply, type VisionStatus } from "../chart/visionPlanLayer";
import { Button } from "../components/primitives";
import { Chip } from "../ui/Chip";
import { card } from "./ReaderCardsV2";

/**
 * CP-AMW-AI (owner 13 Dec, "keep both"): the second AMW A1 option in the Copilot chart reader - the AI read with the
 * owner's own AMW A1 method. Default (OPEN_QUESTIONS CP-AMW-Q3): it is the existing AMW A1 vision analyst (private prompt,
 * its daily caps and budget; owner account only, NIFTY, flag `amw_vision`). The card shows the plan that analyst stored
 * last (GET /api/charts/layers/vision-plan, the same answer the Charts "Vision plan" layer draws) and a button that queues
 * ONE FULL read on the same queue as the Telegram "Re-read now" button (POST /api/copilot/amw-vision/read); the full
 * report keeps going to the owner's Telegram. Shown only where the server answers `on`. Signals only: nothing here
 * places, blocks or changes an order.
 */

export const VISION_FLAG = "amw_vision";
export const VISION_TITLE = "AMW A1 · AI read";
export const VISION_NOTE = "Your vision analyst · NIFTY · counts in your daily AI reads";
export const VISION_TELEGRAM = "The full report comes on your Telegram.";
export const VISION_SYMBOL = "NIFTY";

export interface VisionReadReply { ok: boolean; text: string }
export const visionReadApi = {
  read: () => request<VisionReadReply>("/copilot/amw-vision/read", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ symbol: VISION_SYMBOL }),
  }),
};

export interface VisionLine { key: string; label: string; value: string; tone: "up" | "down" | "neutral" }

/** The stored plan as short label / value lines (pure): areas as price ranges, then Invalid / Decides, then Next. */
export function planLines(r: VisionPlanReply | null): VisionLine[] {
  if (!hasPlan(r)) return [];
  const ok = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
  const p = (v: number) => levelText(v, true);
  const out: VisionLine[] = [];
  (r.areas ?? []).filter((a) => ok(a.low) && ok(a.high)).forEach((a, i) => {
    const lo = Math.min(a.low, a.high), hi = Math.max(a.low, a.high);
    out.push({ key: `area-${i}`, label: a.side === "seller" ? "Seller area" : a.side === "buyer" ? "Buyer area" : "Area",
               value: `${p(lo)} – ${p(hi)}`, tone: a.side === "seller" ? "down" : a.side === "buyer" ? "up" : "neutral" });
  });
  const inv = ok(r.invalidation) ? r.invalidation : null, dec = ok(r.deciding) ? r.deciding : null;
  if (inv !== null && dec !== null && inv === dec) out.push({ key: "both", label: "Invalid / Decides", value: p(inv), tone: "neutral" });
  else {
    if (inv !== null) out.push({ key: "inv", label: "Invalid", value: p(inv), tone: "neutral" });
    if (dec !== null) out.push({ key: "dec", label: "Decides", value: p(dec), tone: "neutral" });
  }
  (r.next ?? []).filter((n) => ok(n.price)).forEach((n, i) => out.push({ key: `next-${i}`, label: "Next", value: p(n.price), tone: "neutral" }));
  return out.map((l) => ({ ...l, label: guardText(l.label) }));
}

const STATUS_TONE: Record<VisionStatus, "up" | "down" | "neutral"> = { NOT_REVIEWED: "neutral", APPROVED: "up", BROKEN: "down" };
const LINE_CLASS = { up: "text-up", down: "text-down", neutral: "text-fg" } as const;

type Ask = { phase: "idle" } | { phase: "asking" } | { phase: "said"; ok: boolean; text: string };

export default function AmwVisionReadV2({ on }: { on: boolean }) {
  const [reply, setReply] = useState<VisionPlanReply | null>(null);
  const [ask, setAsk] = useState<Ask>({ phase: "idle" });
  const live = useRef(true);
  useEffect(() => () => { live.current = false; }, []);
  const load = useCallback(() => visionPlanApi.layer(VISION_SYMBOL).then(
    (r) => { if (live.current) setReply(isVisionPlanReply(r) ? r : null); },
    () => { if (live.current) setReply(null); },
  ), []);
  useEffect(() => { if (on) void load(); }, [on, load]);

  const read = useCallback(async () => {
    setAsk({ phase: "asking" });
    try {
      const r = await visionReadApi.read();
      if (live.current) setAsk({ phase: "said", ok: r.ok === true, text: guardText(String(r.text ?? "")) });
    } catch (e) {
      if (live.current) setAsk({ phase: "said", ok: false, text: friendlyError(e) || "The read could not be asked for. Please try again." });
    }
    void load();
  }, [load]);

  if (!on || !reply?.on) return null;
  const lines = planLines(reply);
  const when = hasPlan(reply) ? madeAt(reply.created_at) : null;
  return (
    <section className={card} aria-labelledby="reader-vision-title" data-card="chart-reader-amw-vision" data-testid="reader-amw-vision">
      <div className="flex flex-wrap items-center gap-space-2">
        <h3 id="reader-vision-title" className="mr-auto text-t15 font-semibold text-fg">{VISION_TITLE}</h3>
        {hasPlan(reply) ? (
          <Chip tone={STATUS_TONE[reply.status] ?? "neutral"} name="reader-vision-status">{STATUS_WORDS[reply.status] ?? STATUS_WORDS.NOT_REVIEWED}</Chip>
        ) : null}
      </div>
      <p className="mt-space-1 text-t12 text-fg-muted">{VISION_NOTE}</p>
      {hasPlan(reply) ? (
        <>
          <p className="mt-space-3 text-t12 text-fg-muted tabular-nums" data-testid="reader-vision-made">
            {[VISION_SYMBOL, reply.mode ? `${reply.mode} read` : null, when].filter(Boolean).join(" · ")}
          </p>
          {lines.length ? (
            <dl className="mt-space-2 divide-y divide-subtle" data-testid="reader-vision-lines">
              {lines.map((l) => (
                <div key={l.key} className="flex items-baseline justify-between gap-space-3 py-space-1">
                  <dt className="text-t12 text-fg-muted">{l.label}</dt>
                  <dd className={`min-w-0 break-words text-right font-tabular text-t14 ${LINE_CLASS[l.tone]}`}>{l.value}</dd>
                </div>
              ))}
            </dl>
          ) : null}
        </>
      ) : (
        <p className="mt-space-3 text-t12 text-fg-muted" data-testid="reader-vision-none">{guardText(reply.reason ?? "")}</p>
      )}
      {ask.phase === "said" ? (
        <p className={`mt-space-2 break-words text-t12 ${ask.ok ? "text-fg" : "text-fg-muted"}`} role="status"
          data-testid="reader-vision-said">{ask.text}</p>
      ) : null}
      <div className="mt-space-3 flex flex-col gap-space-2 sm:flex-row sm:items-center">
        <Button variant="primary" className="h-11 w-full sm:w-auto md:h-9" disabled={ask.phase === "asking"}
          onClick={() => void read()} data-testid="reader-vision-read">
          {ask.phase === "asking" ? "Asking…" : "Ask for a fresh AI read"}
        </Button>
        <span className="text-t12 text-fg-muted">{VISION_TELEGRAM}</span>
      </div>
    </section>
  );
}

export const VISION_SYMBOLS = ["NIFTY", "NIFTY 50", "NIFTY50"];

/** Is this the symbol the AI analyst reads (NIFTY)? */
export function isVisionSymbol(symbol: string | null | undefined): boolean {
  return VISION_SYMBOLS.includes(String(symbol ?? "").trim().toUpperCase());
}

/**
 * Owner 31 Dec: the chart's "Read this chart" also asks the owner's AI analyst for ONE FULL read of NIFTY (the same
 * queue as "Ask for a fresh AI read"; it runs on his chosen chart reading - Claude on his plan when he picked it - and
 * the report goes to his Telegram). Asks only for NIFTY, with the flag on, and when the server answers `on` (owner
 * account); otherwise nothing is asked and null comes back. Returns the queue's one line.
 */
export async function askVisionOnPress(symbol: string | null | undefined, flagOn: boolean): Promise<string | null> {
  if (!flagOn || !isVisionSymbol(symbol)) return null;
  const plan = await visionPlanApi.layer(VISION_SYMBOL);
  if (!isVisionPlanReply(plan) || !plan.on) return null;
  const r = await visionReadApi.read();
  return `${guardText(String(r.text ?? ""))}${r.ok ? ` ${VISION_TELEGRAM}` : ""}`;
}

/** The chart page's hook: asks once each time `pressed` turns on (see askVisionOnPress); null while off. */
export function useVisionReadOnPress(symbol: string | null | undefined, pressed: boolean, flagOn: boolean): string | null {
  const [said, setSaid] = useState<string | null>(null);
  const was = useRef(false);
  useEffect(() => {
    const turnedOn = pressed && !was.current;
    was.current = pressed;
    if (!pressed) { setSaid(null); return; }
    if (!turnedOn) return;
    let live = true;
    askVisionOnPress(symbol, flagOn).then(
      (text) => { if (live && text) setSaid(text); },
      () => { /* the chart's own reading still shows; the AI read is asked for again on the next press */ },
    );
    return () => { live = false; };
  }, [symbol, pressed, flagOn]);
  return said;
}
