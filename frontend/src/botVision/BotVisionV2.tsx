import { Eye } from "lucide-react";
import { lazy, Suspense, useEffect, useState } from "react";
import { Sheet } from "../components/primitives/Dialog";
import { cx } from "../components/primitives/cx";
import { CHART_TF, drawablesToReading, drawnSummary, fetchDrawables, type Drawables } from "./botVision";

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
export function BotVisionSheetV2({ deploymentId, name, onClose, load = fetchDrawables }: {
  deploymentId: number | null; name: string; onClose: () => void; load?: typeof fetchDrawables;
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
