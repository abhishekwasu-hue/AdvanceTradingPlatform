import { Eye, Sparkles } from "lucide-react";
import { lazy, Suspense, useEffect, useState } from "react";
import { Sheet } from "../components/primitives/Dialog";
import { cx } from "../components/primitives/cx";
import { Details } from "../ui/Details";
import { CHART_TF, drawablesToReading, drawnSummary, fetchDrawables, fetchVision, requestVision, visionChip, visionDone,
  type Drawables, type VisionRequest } from "./botVision";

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
export function BotVisionSheetV2({ deploymentId, name, onClose, load = fetchDrawables, ask = requestVision, poll = fetchVision }: {
  deploymentId: number | null; name: string; onClose: () => void; load?: typeof fetchDrawables;
  ask?: typeof requestVision; poll?: typeof fetchVision;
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
    </section>
  );
}
