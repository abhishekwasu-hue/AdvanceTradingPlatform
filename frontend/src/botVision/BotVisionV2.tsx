import { Eye, Sparkles } from "lucide-react";
import { lazy, Suspense, useEffect, useState } from "react";
import { Sheet } from "../components/primitives/Dialog";
import { cx } from "../components/primitives/cx";
import { Details } from "../ui/Details";
import { formatNumber } from "../ui/format";
import { CHART_TF, drawablesToReading, drawnSummary, fetchDrawables, fetchNotes, fetchScorecard, fetchVision, requestVision, rightShare,
  sendFeedback, setLesson, visionChip, visionDone, type BotNote, type Drawables, type Scorecard, type VisionReading, type VisionRequest } from "./botVision";

const EmbeddedChartV2 = lazy(() => import("../chart/EmbeddedChartV2"));

/** BOT-VISION V2: the Vision button on a bot's row (flag `bot_vision_button`). */
export function VisionButtonV2({ onClick, name }: { onClick: () => void; name: string }) {
  return (
    <button type="button" onClick={onClick} data-bot-vision aria-label={`Vision: draw ${name}'s logic on its chart`}
      className="inline-flex min-h-11 items-center gap-space-1 rounded-control border border-border px-space-2 text-t12 font-semibold text-brand hover:bg-surface-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand md:min-h-8">
      <Eye size={14} aria-hidden />Vision
    </button>
  );
}

/** The Bot view: the bot's own chart (its symbol, its timeframe) with its logic drawn read-only, and a line of what is drawn. */
export function BotVisionSheetV2({ deploymentId, name, onClose, load = fetchDrawables, ask = requestVision, poll = fetchVision,
  score = fetchScorecard, notes = fetchNotes }: {
  deploymentId: number | null; name: string; onClose: () => void; load?: typeof fetchDrawables;
  ask?: typeof requestVision; poll?: typeof fetchVision; score?: typeof fetchScorecard; notes?: typeof fetchNotes;
}) {
  const [data, setData] = useState<Drawables | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (deploymentId === null) return undefined;
    let live = true;
    setData(null); setFailed(false);
    load(deploymentId).then((d) => { if (live) setData(d); }).catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [deploymentId, load]);
  const open = deploymentId !== null;
  return (
    <Sheet open={open} onOpenChange={(v) => { if (!v) onClose(); }} title={`Bot view: ${data?.bot.name ?? name}`} wide bigClose
      description={data ? `${data.bot.symbol} · ${data.bot.timeframe}` : undefined}>
      <div data-bot-view={deploymentId ?? ""} className="flex min-h-0 flex-1 flex-col gap-space-2">
        {failed && <p className="text-t13 text-fg-muted" data-bot-view-state="error">The bot's logic could not be read right now. Try again in a moment.</p>}
        {!failed && !data && <p className="text-t13 text-fg-muted" data-bot-view-state="loading">Drawing the bot's logic…</p>}
        {data && (
          <>
            <p data-bot-view-state={data.available ? "drawn" : "unavailable"}
              className={cx("text-t13", data.available ? "text-fg" : "text-fg-muted")}>{drawnSummary(data)}</p>
            {data.available && deploymentId !== null && <AiReadingV2 deploymentId={deploymentId} ask={ask} poll={poll} />}
            {data.available && <ScorecardV2 load={score} />}
            {data.available && deploymentId !== null && <BotNotesV2 deploymentId={deploymentId} load={notes} />}
            {data.available && (
              <Suspense fallback={<p className="text-t13 text-fg-muted">Loading the chart…</p>}>
                <EmbeddedChartV2 symbol={data.bot.symbol} exchange={data.bot.exchange} timeframe={CHART_TF[data.bot.timeframe]}
                  reading={drawablesToReading(data)} readingLabel="Bot view" openLink={false} className="h-[60vh] min-h-[16rem]" />
              </Suspense>
            )}
          </>
        )}
      </div>
    </Sheet>
  );
}

/** Every this many ms the request's state is read again until it is done. */
export const VISION_POLL_MS = 3000;
const VISION_POLL_TRIES = 60;

/** BOT-VISION V3: "Send to AI" - the AI reading of this chart on his own key; its report here and on his Telegram. */
export function AiReadingV2({ deploymentId, ask, poll }: { deploymentId: number; ask: typeof requestVision; poll: typeof fetchVision }) {
  const [req, setReq] = useState<VisionRequest | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!req || visionDone(req)) return undefined;
    let tries = 0;
    const id = window.setInterval(() => {
      tries += 1;
      if (tries > VISION_POLL_TRIES) { window.clearInterval(id); return; }
      poll(deploymentId, req.id).then((next) => { setError(null); setReq(next); if (visionDone(next)) window.clearInterval(id); })
        .catch(() => setError("Could not check the AI's progress just now. Trying again."));
    }, VISION_POLL_MS);
    return () => window.clearInterval(id);
  }, [req, deploymentId, poll]);
  const send = () => {
    setBusy(true); setError(null);
    ask(deploymentId).then(setReq).catch((e: unknown) => setError(e instanceof Error && e.message ? e.message : "Could not send it to the AI now."))
      .finally(() => setBusy(false));
  };
  const chip = visionChip(req);
  return (
    <section aria-label="AI reading" data-ai-reading={req?.status ?? "idle"} className="space-y-space-1 rounded-panel border border-subtle bg-surface-2 p-space-2">
      <div className="flex flex-wrap items-center gap-space-2">
        <button type="button" onClick={send} disabled={busy || (req !== null && !visionDone(req))} data-ai-send
          className="inline-flex min-h-11 items-center gap-space-1 rounded-control bg-brand px-space-3 text-t13 font-semibold text-on-brand hover:opacity-90 disabled:opacity-60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand md:min-h-9">
          <Sparkles size={16} aria-hidden />{req && visionDone(req) ? "Read again" : "Send to AI"}
        </button>
        {chip.text && <span data-ai-chip className={cx("text-t12 font-semibold", chip.tone === "up" ? "text-up" : chip.tone === "warn" ? "text-warn" : "text-fg-muted")}>{chip.text}</span>}
      </div>
      <Details id={`ai-reading-${deploymentId}`} label="How it works" className="text-t12 text-fg-muted">
        <p>On your own AI key. It reads the chart, judges the bot and your levels, and sends the marked chart to your Telegram. It never places or changes an order.</p>
      </Details>
      {error && <p className="text-t13 text-warn" data-ai-error>{error}</p>}
      {req?.report && (
        <ul data-ai-report className="space-y-space-1 text-t13 text-fg">
          {req.report.split("\n").map((line, i) => <li key={i} className={i === 0 ? "font-semibold" : undefined}>{line}</li>)}
        </ul>
      )}
      {req?.reading && <FeedbackV2 reading={req.reading} />}
    </section>
  );
}

const BTN = "inline-flex min-h-11 items-center rounded-control border border-border px-space-2 text-t12 font-semibold hover:bg-surface-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand disabled:opacity-60 md:min-h-8";

/** BOT-VISION V5 (T6): his own view of this reading - kept with it and counted on the scorecard. */
export function FeedbackV2({ reading, send = sendFeedback }: { reading: VisionReading; send?: typeof sendFeedback }) {
  const [mine, setMine] = useState(reading.feedback);
  const [error, setError] = useState<string | null>(null);
  const tap = (v: "agree" | "disagree") => {
    setError(null);
    send(reading.id, v).then((r) => setMine(r.feedback)).catch(() => setError("Could not save that just now. Try again."));
  };
  return (
    <div data-ai-feedback={mine ?? "none"} className="flex flex-wrap items-center gap-space-2 text-t12">
      <span className="text-fg-muted">Your view of this reading:</span>
      <button type="button" className={cx(BTN, mine === "agree" && "border-up text-up")} aria-pressed={mine === "agree"} onClick={() => tap("agree")}>✅ Right</button>
      <button type="button" className={cx(BTN, mine === "disagree" && "border-down text-down")} aria-pressed={mine === "disagree"} onClick={() => tap("disagree")}>❌ Wrong</button>
      {error && <span className="text-warn" data-ai-error>{error}</span>}
    </div>
  );
}

/** BOT-VISION V5 (R6 / T7): what the AI did on his key - numbers first; its lessons wait for his "Use it". */
export function ScorecardV2({ load = fetchScorecard, lesson = setLesson }: { load?: typeof fetchScorecard; lesson?: typeof setLesson }) {
  const [card, setCard] = useState<Scorecard | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    load().then((c) => { if (live) setCard(c); }).catch(() => { if (live) setError("The AI scorecard could not be read just now."); });
    return () => { live = false; };
  }, [load]);
  if (error && !card) return <p className="text-t12 text-fg-muted" data-ai-score="error">{error}</p>;
  if (!card || card.all.calls + card.all.skipped === 0) return null;
  const w = card.week;
  const share = rightShare(card.all);
  const act = (id: number, action: "use" | "remove") => {
    setError(null);
    lesson(id, action).then(() => setCard((c) => c && { ...c, lessons: action === "remove" ? c.lessons.filter((x) => x.id !== id)
      : c.lessons.map((x) => (x.id === id ? { ...x, state: "live" as const } : x)) }))
      .catch(() => setError("Could not save that just now. Try again."));
  };
  const cell = (label: string, value: string, tone?: string) => (
    <div className="rounded-control bg-surface-1 px-space-2 py-space-1"><div className="text-t12 text-fg-muted">{label}</div>
      <div className={cx("text-t15 font-semibold tabular-nums", tone)}>{value}</div></div>
  );
  return (
    <section aria-label="AI scorecard" data-ai-score className="space-y-space-1 rounded-panel border border-subtle bg-surface-2 p-space-2">
      <h3 className="text-t13 font-semibold text-fg">AI scorecard · last {card.days} days</h3>
      <div className="grid grid-cols-2 gap-space-1 sm:grid-cols-4">
        {cell("Readings", String(w.calls))}
        {cell("Cost on your key", `$${formatNumber(w.cost_usd, 2)}`)}
        {cell("Agreed with the bot", `${w.agree}/${w.calls}`)}
        {cell("Market: right / wrong", `${w.right} / ${w.wrong}`, w.right + w.wrong === 0 ? undefined : w.right >= w.wrong ? "text-up" : "text-down")}
      </div>
      <p className="text-t12 text-fg-muted">
        {share ? `All time, the market proved it right ${share} times.` : "The market has not decided a reading yet."}
        {card.all.you_agree + card.all.you_disagree > 0 && ` You marked ✅ ${card.all.you_agree} · ❌ ${card.all.you_disagree}.`}
      </p>
      {error && <p className="text-t12 text-warn" data-ai-error>{error}</p>}
      {card.lessons.length > 0 && (
        <ul className="space-y-space-1" data-ai-lessons>
          {card.lessons.map((l) => (
            <li key={l.id} data-ai-lesson={l.state} className="space-y-space-1 rounded-control bg-surface-1 p-space-2 text-t12">
              <p className="text-fg"><span className={cx("font-semibold", l.state === "live" ? "text-up" : "text-warn")}>
                {l.state === "live" ? "In use" : "New lesson"}</span> · {l.symbol} {l.timeframe}: {l.text}</p>
              <div className="flex gap-space-2">
                {l.state === "trial" && <button type="button" className={BTN} onClick={() => act(l.id, "use")}>Use it</button>}
                <button type="button" className={BTN} onClick={() => act(l.id, "remove")}>Remove</button>
              </div>
            </li>
          ))}
        </ul>
      )}
      <Details id="ai-score-how" label="How it learns" className="text-t12 text-fg-muted">
        <p>Each reading names the swing that would cancel it. The bars after the reading decide: the other scenario's swing broken first means right, its own swing broken first means wrong. A wrong reading writes a lesson; it is used in later readings of that chart only after you tap Use it.</p>
      </Details>
    </section>
  );
}

/** BOT-VISION V6 (R4 / R5): the AI's notes on one bot or one trade - the watchman's state and the post-trade review. */
export function BotNotesV2({ deploymentId, tradeId, load = fetchNotes }: { deploymentId?: number; tradeId?: number; load?: typeof fetchNotes }) {
  const [notes, setNotes] = useState<BotNote[] | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    let live = true;
    load({ deploymentId, tradeId }).then((r) => { if (live) setNotes(r.notes); }).catch(() => { if (live) setError(true); });
    return () => { live = false; };
  }, [deploymentId, tradeId, load]);
  if (error) return <p className="text-t12 text-fg-muted" data-bot-notes="error">The AI notes could not be read just now.</p>;
  const done = (notes ?? []).filter((n) => n.status === "ok" && n.report);
  if (!done.length) return null;
  const review = done.find((n) => n.kind === "bot_review");
  const watch = done.find((n) => n.kind === "bot_watch");
  return (
    <section aria-label="AI notes" data-bot-notes className="space-y-space-1 rounded-panel border border-subtle bg-surface-2 p-space-2">
      <h3 className="text-t13 font-semibold text-fg">AI notes</h3>
      {[watch, review].filter((n): n is BotNote => !!n).map((n) => {
        const lines = (n.report ?? "").split("\n");
        return (
          <ul key={n.id} data-bot-note={n.kind} className="space-y-space-1 text-t13 text-fg">
            {lines.slice(0, -1).map((line, i) => <li key={i} className={i === 0 ? "font-semibold" : undefined}>{line}</li>)}
          </ul>
        );
      })}
      <Details id="bot-notes-how" label="About these notes" className="text-t12 text-fg-muted">
        <p>{done[0].report?.split("\n").slice(-1)[0]} Turn them on or off in Settings, Advanced, Background chart reviews.</p>
      </Details>
    </section>
  );
}
