/**
 * BOT-VISION V2 (owner 2 Dec, docs/plans/BOT-VISION-PLAN.md): the Vision button's first step - the chosen bot's own
 * logic drawn on its chart. The server walks the bot's own strategy on its own closed bars
 * (`GET /api/deployments/{id}/drawables`, flag `bot_vision_button`); this module only turns that answer into the chart's
 * read-only reading layer (levels, areas, markers). Nothing here orders anything (ADR-0006).
 */
import { request } from "../api/client";
import type { AtpReading } from "../chart/atpReading";
import type { TimeframeId } from "../chart/timeframes";

export interface DrawMarker { t: string | null; price: number | null; kind: string | null; side: "long" | "short" | null; text: string }
export interface DrawLevel { price: number | null; kind: "entry" | "stop" | "target" | "level" | string; text: string; pane?: string }
export interface DrawZone { text: string; low: number; high: number; t0?: string; t1?: string }
export interface Drawables {
  bot: { id: number; name?: string; strategy_id: string; symbol: string; exchange: string; timeframe: string; mode: string; status: string };
  available: boolean; reason: string | null; source: "builder" | "walk" | null;
  markers: DrawMarker[]; levels: DrawLevel[]; zones: DrawZone[];
  position: { side: "long" | "short"; entry: number | null; stop: number | null; target: number | null } | null;
  last_signal: { side: "long" | "short"; t: string | null } | null;
  as_of: string | null;
}

export const fetchDrawables = (deploymentId: number) => request<Drawables>(`/deployments/${deploymentId}/drawables`);

/** The bot's timeframe (server key) as the chart's timeframe id. */
export const CHART_TF: Record<string, TimeframeId> = { "1m": "1min", "3m": "3min", "5m": "5min", "15m": "15min", "30m": "30min",
  "1h": "60min", "1d": "day" };

const LEVEL_TONE: Record<string, "up" | "down" | "neutral"> = { stop: "down", target: "up", entry: "neutral", level: "neutral" };

/** The drawables as the chart's read-only reading layer: price-pane levels, areas as bands, entry / exit markers. */
export function drawablesToReading(d: Drawables): AtpReading {
  const levels = d.levels
    .filter((lv) => lv.price !== null && (lv.pane === undefined || lv.pane === "price"))
    .map((lv) => ({ price: lv.price as number, title: lv.text, tone: LEVEL_TONE[lv.kind] ?? "neutral" }));
  const areas = d.zones.map((z, i) => ({ low: Math.min(z.low, z.high), high: Math.max(z.low, z.high), label: z.text, id: `bot-zone-${i}`,
    opacity: 0.14, style: "solid" as const }));
  const markers = d.markers.filter((m) => m.t).map((m) => {
    const up = (m.kind === "exit") === (m.side === "short");     // an entry long / an exit short points up
    return { timestamp: m.t as string, position: up ? ("belowBar" as const) : ("aboveBar" as const), color: up ? "up" : "down",
      shape: m.kind === "exit" ? ("circle" as const) : up ? ("arrowUp" as const) : ("arrowDown" as const), text: m.text };
  });
  return { levels, areas, markers, trends: [] };
}

/** One line under the chart: what is drawn, in plain words. */
export function drawnSummary(d: Drawables): string {
  if (!d.available) return d.reason ?? "This bot cannot be drawn right now.";
  const entries = d.markers.filter((m) => m.kind === "entry").length;
  const parts = [`${entries} ${entries === 1 ? "entry" : "entries"} on these bars`];
  if (d.position) parts.push(`open ${d.position.side === "long" ? "long" : "short"} trade with your own levels`);
  if (d.zones.length) parts.push(`${d.zones.length} ${d.zones.length === 1 ? "area" : "areas"} its rules read`);
  return parts.join(" · ");
}

// --- V3: the AI reading on his own key (POST /deployments/{id}/vision, then the request's state) ------------------------

export interface VisionRequest { id: number; status: "pending" | "running" | "ok" | "skipped" | "failed"; reason: string | null;
  report: string | null; telegram: string | null; provider: string | null; model: string | null; reading?: VisionReading | null }

export const requestVision = (deploymentId: number) =>
  request<VisionRequest>(`/deployments/${deploymentId}/vision`, { method: "POST" });
export const fetchVision = (deploymentId: number, id: number) => request<VisionRequest>(`/deployments/${deploymentId}/vision/${id}`);

/** Done: the report (or the plain reason) is final and no more polling is needed. */
export const visionDone = (v: VisionRequest | null) => !!v && ["ok", "skipped", "failed"].includes(v.status);

/** One short line for the chip next to the button. */
export function visionChip(v: VisionRequest | null): { text: string; tone: "neutral" | "up" | "warn" } {
  if (!v) return { text: "", tone: "neutral" };
  if (v.status === "pending" || v.status === "running") return { text: "Sent to your AI - reading the chart…", tone: "neutral" };
  if (v.status === "ok") return { text: v.telegram === "sent" ? "Done · sent to your Telegram" : "Done", tone: "up" };
  return { text: v.status === "skipped" ? "Not read by the AI" : "The AI could not read it", tone: "warn" };
}

// --- V5 (R6 / T6 / T7): the saved reading, his ✅ / ❌, the AI's lessons and the scorecard -----------------------------

export interface VisionReading { id: number; outcome: "open" | "right" | "wrong" | "undecided"; feedback: "agree" | "disagree" | null;
  lesson: string | null; lesson_state: "none" | "trial" | "live" | "removed" }
export interface ScorePart { calls: number; skipped: number; cost_usd: number; agree: number; partly: number; disagree: number;
  right: number; wrong: number; open: number; undecided: number; you_agree: number; you_disagree: number }
export interface VisionLesson { id: number; symbol: string; timeframe: string; text: string; state: "trial" | "live" }
export interface Scorecard { week: ScorePart; all: ScorePart; days: number; lessons: VisionLesson[] }

export const fetchScorecard = () => request<Scorecard>("/bot-vision/scorecard");
export const sendFeedback = (readingId: number, verdict: "agree" | "disagree") =>
  request<VisionReading>(`/bot-vision/readings/${readingId}/feedback`, { method: "POST", body: JSON.stringify({ verdict }) });
export const setLesson = (readingId: number, action: "use" | "remove") =>
  request<VisionReading>(`/bot-vision/readings/${readingId}/lesson`, { method: "POST", body: JSON.stringify({ action }) });

/** "7 of 9" style share of the market's decided verdicts that proved the AI right (null while none is decided). */
export function rightShare(p: ScorePart): string | null {
  const decided = p.right + p.wrong;
  return decided ? `${p.right} of ${decided}` : null;
}

// --- V6 (R4 / R5): the watchman's notes on an open bot trade and the review of a closed one --------------------------

export interface BotNote extends VisionRequest { kind: "bot_watch" | "bot_review"; trade_id: number | null; created_at: string | null }
export const fetchNotes = (q: { deploymentId?: number; tradeId?: number }) =>
  request<{ notes: BotNote[] }>(`/bot-vision/notes?${q.tradeId ? `trade_id=${q.tradeId}` : `deployment_id=${q.deploymentId}`}`);
