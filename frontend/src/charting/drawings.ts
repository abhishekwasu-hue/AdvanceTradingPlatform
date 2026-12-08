/**
 * CH1 (ADR-0023): the engine-neutral drawing schema (`drawing/1`, the same shape the backend stores) and the drawings
 * storage client. Anchors are time/price - never pixels or bar indexes - so every timeframe and every chart engine
 * shows the same drawing. Nothing here touches an order.
 */
import { ApiError } from "../api/errors";
import { request } from "../api/client";
import { isWaveDegree, isWaveKind, type WaveSettings } from "./waves";

export const DRAWING_SCHEMA = "drawing/1";
export const EXPORT_FORMAT = "atp-drawings/1";

export type DrawingKind =
  | "trendline" | "ray" | "measure" | "rectangle" | "fib_retracement" | "fib_extension" | "channel"
  | "hline" | "vline" | "text" | "long_position" | "short_position"
  /** CH-EW (owner 8 Dec): Elliott wave drawings (waves.ts) */
  | "ew_impulse" | "ew_correction" | "ew_triangle" | "ew_double" | "ew_triple";

/** Per kind, which coordinates each anchor must carry: "tp" time and price, "p" price only, "t" time only. */
export const ANCHOR_RULES: Record<DrawingKind, ("tp" | "p" | "t")[]> = {
  trendline: ["tp", "tp"], ray: ["tp", "tp"], measure: ["tp", "tp"], rectangle: ["tp", "tp"],
  fib_retracement: ["tp", "tp"], fib_extension: ["tp", "tp", "tp"], channel: ["tp", "tp", "tp"],
  hline: ["p"], vline: ["t"], text: ["tp"],
  long_position: ["tp", "p", "p"], short_position: ["tp", "p", "p"],
  ew_impulse: ["tp", "tp", "tp", "tp", "tp", "tp"], ew_correction: ["tp", "tp", "tp", "tp"],
  ew_triangle: ["tp", "tp", "tp", "tp", "tp", "tp"], ew_double: ["tp", "tp", "tp", "tp"], ew_triple: ["tp", "tp", "tp", "tp", "tp", "tp"],
};

export interface Anchor { t?: string; p?: number }
export interface DrawingStyle { color?: string; width?: number; line?: "solid" | "dashed" | "dotted"; extend?: "none" | "left" | "right" | "both" }

export interface DrawingV1 {
  schema?: typeof DRAWING_SCHEMA;
  kind: DrawingKind;
  anchors: Anchor[];
  style?: DrawingStyle;
  text?: string;
  levels?: number[];
  /** CH-EW: a wave drawing's degree and label switch (wave kinds only). */
  wave?: WaveSettings;
}

export interface StoredDrawing {
  id: number;
  symbol: string;
  exchange: string;
  kind: DrawingKind;
  drawing: DrawingV1;
  version: number;
  locked: boolean;
  updated_at: string | null;
  /** UI2-4a1: the timeframe the drawing was made on (null for older drawings). It still shows on every timeframe. */
  timeframe?: string | null;
}

/** "Delete all" on one symbol (UI2-4a1): the ids removed; locked drawings are kept and counted. */
export interface DeleteAllResult { deleted: number; kept_locked: number; ids: number[] }

/** The backend's limits (backend/app/charts/drawings.py `Style` / `Drawing`). */
export const TEXT_MAX = 200;
export const LEVELS_MAX = 20;
export const WIDTH_MAX = 6;
export const LINE_STYLES: readonly NonNullable<DrawingStyle["line"]>[] = ["solid", "dashed", "dotted"];
export const EXTENDS: readonly NonNullable<DrawingStyle["extend"]>[] = ["none", "left", "right", "both"];

/** The backend's rules, checked before a request so the user sees the problem at once (the server checks again). */
export function drawingProblem(d: DrawingV1): string | null {
  const need = ANCHOR_RULES[d.kind];
  if (!need) return `unknown drawing kind ${String(d.kind)}`;
  if (d.anchors.length !== need.length) return `a ${d.kind} needs ${need.length} anchor(s), got ${d.anchors.length}`;
  for (let i = 0; i < need.length; i++) {
    const a = d.anchors[i];
    if (need[i].includes("t") && (!a.t || Number.isNaN(Date.parse(a.t)))) return `${d.kind} anchor ${i + 1} needs a time`;
    if (need[i].includes("p") && (a.p == null || !Number.isFinite(a.p))) return `${d.kind} anchor ${i + 1} needs a price`;
  }
  if (d.levels && !d.kind.startsWith("fib_")) return "levels apply to Fibonacci drawings only";
  if (d.wave && !isWaveKind(d.kind)) return "wave settings apply to Elliott wave drawings only";
  if (d.wave?.degree !== undefined && !isWaveDegree(d.wave.degree)) return "unknown wave degree";
  if (d.wave?.labels !== undefined && typeof d.wave.labels !== "boolean") return "wave labels must be on or off";
  if (d.kind === "text" && !(d.text ?? "").trim()) return "a text drawing needs text";
  if (d.text && /[<>]/.test(d.text)) return "text may not contain < or >";
  if (d.text && d.text.length > TEXT_MAX) return `text may be at most ${TEXT_MAX} characters`;
  if (d.levels && (d.levels.length > LEVELS_MAX || !d.levels.every(Number.isFinite))) return `levels must be at most ${LEVELS_MAX} numbers`;
  const s = d.style;
  if (s?.color !== undefined && !/^#[0-9a-fA-F]{6}$/.test(s.color)) return "colour must be #rrggbb";
  if (s?.width !== undefined && !(Number.isInteger(s.width) && s.width >= 1 && s.width <= WIDTH_MAX)) return `width must be a whole number from 1 to ${WIDTH_MAX}`;
  if (s?.line !== undefined && !LINE_STYLES.includes(s.line)) return "line must be solid, dashed or dotted";
  if (s?.extend !== undefined && !EXTENDS.includes(s.extend)) return "extend must be none, left, right or both";
  return null;
}

/** Thrown when the drawing changed elsewhere (another tab, another device) since this edit was made: 409 with the
 * current drawing, or 404 (deleted elsewhere) with `current` null. */
export class DrawingConflict extends Error {
  readonly current: StoredDrawing | null;

  constructor(current: StoredDrawing | null) {
    super("This drawing changed in another window. The latest version is shown.");
    this.name = "DrawingConflict";
    this.current = current;
  }
}

function conflictFrom(error: unknown): never {
  if (error instanceof ApiError && error.status === 404) throw new DrawingConflict(null);   // deleted elsewhere
  if (error instanceof ApiError && error.status === 409) {
    let current: StoredDrawing | null = null;
    try {
      const body = JSON.parse(error.body) as { detail?: { current?: StoredDrawing } };
      current = body.detail?.current ?? null;
    } catch {
      current = null;
    }
    throw new DrawingConflict(current);
  }
  throw error;
}

const base = "/charts/drawings";
const q = (symbol: string, exchange: string) => `symbol=${encodeURIComponent(symbol)}&exchange=${encodeURIComponent(exchange)}`;

export const drawingsApi = {
  list: (symbol: string, exchange = "NSE") => request<StoredDrawing[]>(`${base}?${q(symbol, exchange)}`),
  /** `timeframe` (UI2-4a1): the timeframe the drawing is made on, sent only when given (older callers send none). */
  create: (symbol: string, drawing: DrawingV1, exchange = "NSE", timeframe?: string) =>
    request<StoredDrawing>(base, { method: "POST", body: JSON.stringify({ symbol, exchange, drawing, ...(timeframe ? { timeframe } : {}) }) }),
  update: (stored: StoredDrawing, drawing: DrawingV1) =>
    request<StoredDrawing>(`${base}/${stored.id}`, { method: "PUT", body: JSON.stringify({ version: stored.version, drawing }) }).catch(conflictFrom),
  lock: (stored: StoredDrawing, locked: boolean) =>
    request<StoredDrawing>(`${base}/${stored.id}/lock`, { method: "POST", body: JSON.stringify({ locked }) }).catch(conflictFrom),
  remove: (stored: StoredDrawing) =>
    request<{ deleted: number }>(`${base}/${stored.id}?version=${stored.version}`, { method: "DELETE" }).catch(conflictFrom),
  /** Every unlocked drawing of the symbol, on every timeframe (UI2-4a1); the caller asks the trader first. */
  removeAll: (symbol: string, exchange = "NSE") =>
    request<DeleteAllResult>(`${base}?${q(symbol, exchange)}&confirm=true`, { method: "DELETE" }),
  exportDoc: (symbol: string, exchange = "NSE") =>
    request<{ format: typeof EXPORT_FORMAT; symbol: string; exchange: string; drawings: DrawingV1[] }>(`${base}/export?${q(symbol, exchange)}`),
  importDoc: (doc: { format: typeof EXPORT_FORMAT; symbol: string; exchange: string; drawings: DrawingV1[] }) =>
    request<{ imported: number; ids: number[] }>(`${base}/import`, { method: "POST", body: JSON.stringify(doc) }),
};
