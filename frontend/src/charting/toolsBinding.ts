/**
 * CH2c-2 (ADR-0023): wires the drawing tools (`tools.ts`) to a chart. Pointer events on the chart element become data
 * points through the engine, the controller decides, and its view is drawn back through the engine's drawings (the
 * same primitives as stored drawings, plus one preview while a drawing is being placed).
 *
 * Only the chart element's own pointer events and the window's keys are used; nothing here touches an order.
 */
import type { DrawingV1 } from "./drawings";
import type { Converters } from "./geometry";
import { hitTest, type DataPoint, type DrawingController, type ToolView } from "./tools";

/** The engine methods the binding needs (LightweightEngine has them; tests pass a fake). */
export interface ToolEngine {
  toData(x: number, y: number): DataPoint | null;
  paneConverters(): Converters | null;
  paneOffsetX(): number;
  candleTimes(): readonly number[];
  setPanning(enabled: boolean): void;
  /** UI2-4b1: the price pane's height when other panes (volume, RSI) sit under it on the same chart; null or absent:
   * the whole element is the price pane. */
  pricePaneHeight?(): number | null;
  addDrawing(id: string, drawing: DrawingV1): void;
  removeDrawing(id: string): void;
  /** CH-EW Magnet: a point moved to the nearer of the high and the low of the candle under it (optional: an engine
   * without it never snaps). */
  snapToCandle?(pt: DataPoint): DataPoint | null;
  /** The selected drawing's anchor handles (optional: an engine without it shows no handles). */
  setSelectedDrawing?(id: string | null): void;
}

export interface PointerLike {
  clientX: number; clientY: number; button?: number; pointerId?: number; pointerType?: string; preventDefault(): void; stopPropagation?(): void;
}
export interface KeyLike { key: string; ctrlKey?: boolean; metaKey?: boolean; shiftKey?: boolean; target?: unknown; preventDefault(): void }

type Listener<E> = (event: E) => void;
export interface Surface {
  addEventListener(type: "pointerdown" | "pointermove" | "pointerup" | "pointercancel" | "pointerleave", fn: Listener<PointerLike>, capture?: boolean): void;
  removeEventListener(type: "pointerdown" | "pointermove" | "pointerup" | "pointercancel" | "pointerleave", fn: Listener<PointerLike>, capture?: boolean): void;
  getBoundingClientRect(): { left: number; top: number };
  setPointerCapture?(id: number): void;
  releasePointerCapture?(id: number): void;
  /** The pointer's look over a drawing (move / pointer); optional (a test surface may have none). */
  style?: { cursor: string };
}
export interface KeySource {
  addEventListener(type: "keydown", fn: Listener<KeyLike>): void;
  removeEventListener(type: "keydown", fn: Listener<KeyLike>): void;
}

export const PREVIEW_ID = "__preview";
/** Touch (owner 21 Nov, "like TradingView"): a finger held this long on a drawing selects it without moving it, so a
 * phone reaches the selection toolbar; a finger moving less than `TOUCH_SLOP` pixels is still a tap, not a drag; a
 * finger hits a drawing within `TOUCH_TOLERANCE` pixels (a mouse within the default 6). */
export const LONG_PRESS_MS = 500;
export const TOUCH_SLOP = 8;
export const TOUCH_TOLERANCE = 14;
const drawingId = (key: string) => `d:${key}`;
/** Owner 14 Nov (drawing tools on every chart window): several charts can be bound at once (the Terminal's chart and its
 * chart sheet, an option's CE and PE). The keys go to the chart last pressed on, or whose tool was last picked; before
 * any, to every chart bound to that key source (one chart: as before). */
const lastSurface = new WeakMap<KeySource, Surface>();

/** A key typed into a text box is the user typing, not a chart shortcut. */
function typing(target: unknown): boolean {
  const t = target as { tagName?: string; isContentEditable?: boolean } | null;
  return !!t && (t.isContentEditable === true || ["INPUT", "TEXTAREA", "SELECT"].includes(String(t.tagName ?? "").toUpperCase()));
}

/** The drawing as shown. A selected drawing keeps its own colour and width: the engine's anchor handles mark the
 * selection (`setSelectedDrawing`), so the line is seen exactly as it will be saved. */
export function shown(d: DrawingV1, selected: boolean): DrawingV1 {
  void selected;
  return d;
}

/**
 * Binds one controller to one chart. Returns the unbind function (removes every listener and every drawing it drew,
 * and turns panning back on).
 *
 * - A tool is active: each press places the next anchor (the press is not passed on, so the chart does not pan).
 * - No tool: a press on a drawing selects it and starts a drag (handle = that anchor, body = the whole drawing, with
 *   panning off until release); a press on empty chart clears the selection and pans as usual.
 * - Keys: Escape cancels, Delete / Backspace deletes the selection, Ctrl/Cmd+Z undo, Ctrl/Cmd+Shift+Z or Ctrl+Y redo.
 */
export function bindTools(engine: ToolEngine, ctl: DrawingController, surface: Surface, keys: KeySource): () => void {
  let dragging = false;
  let drawn = new Set<string>();
  // touch: where the finger went down (moves within the slop are not a drag yet), the long-press timer, and a held press
  // that selected without moving (its moves are ignored until the finger lifts)
  let touchStart: { x: number; y: number } | null = null;
  let pressTimer: ReturnType<typeof setTimeout> | null = null;
  let held = false;
  let cursor = "";
  ctl.useBarTimes(() => engine.candleTimes());
  ctl.useSnapper(engine.snapToCandle ? (pt) => engine.snapToCandle?.(pt) ?? null : null);

  const local = (e: PointerLike) => {
    const r = surface.getBoundingClientRect();
    return { x: e.clientX - r.left - engine.paneOffsetX(), y: e.clientY - r.top };
  };
  // v5 native panes: y below the price pane is a volume or RSI value, not a price - the tools leave it to the chart.
  const belowPricePane = (e: PointerLike) => {
    const h = engine.pricePaneHeight?.();
    return h != null && local(e).y > h;
  };
  const point = (e: PointerLike) => {
    const { x, y } = local(e);
    return engine.toData(x, y);
  };

  let armed = false;
  const render = (v: ToolView) => {
    if (v.tool && !armed) lastSurface.set(keys, surface);
    armed = !!v.tool;
    const next = new Set<string>();
    for (const d of v.drawings) {
      const id = drawingId(d.key);
      engine.addDrawing(id, shown(d.drawing, d.key === v.selected));
      next.add(id);
    }
    if (v.preview) {
      engine.addDrawing(PREVIEW_ID, v.preview);
      next.add(PREVIEW_ID);
    }
    for (const id of drawn) if (!next.has(id)) engine.removeDrawing(id);
    drawn = next;
    const sel = v.selected != null ? drawingId(v.selected) : null;
    engine.setSelectedDrawing?.(sel != null && next.has(sel) ? sel : null);
  };
  const unsubscribe = ctl.subscribe(render);

  const setCursor = (next: string) => {
    if (next === cursor || !surface.style) return;
    cursor = next;
    surface.style.cursor = next;
  };
  const clearPress = () => {
    if (pressTimer != null) clearTimeout(pressTimer);
    pressTimer = null;
    touchStart = null;
  };
  const stopDrag = (e?: PointerLike) => {
    clearPress();
    if (held) {
      held = false;
      engine.setPanning(true);
      if (e?.pointerId != null) surface.releasePointerCapture?.(e.pointerId);
      return;
    }
    if (!dragging) return;
    dragging = false;
    engine.setPanning(true);
    if (e?.pointerId != null) surface.releasePointerCapture?.(e.pointerId);
    void ctl.endDrag();
  };

  const down = (e: PointerLike) => {
    lastSurface.set(keys, surface);
    if ((e.button != null && e.button !== 0) || belowPricePane(e)) return;
    const pt = point(e);
    if (ctl.view().tool) {
      e.preventDefault();
      e.stopPropagation?.();
      if (pt) void ctl.click(pt);
      return;
    }
    const conv = engine.paneConverters();
    const { x, y } = local(e);
    const touch = e.pointerType === "touch";
    const hit = conv ? hitTest(ctl.view().drawings, conv, x, y, touch ? TOUCH_TOLERANCE : undefined) : null;
    if (!hit) {
      ctl.select(null);
      return;
    }
    e.preventDefault();
    e.stopPropagation?.();
    if (pt && ctl.beginDrag(hit.key, hit.handle, pt)) {
      dragging = true;
      engine.setPanning(false);
      if (e.pointerId != null) surface.setPointerCapture?.(e.pointerId);
      if (touch) {
        clearPress();
        touchStart = { x: e.clientX, y: e.clientY };
        // held still: the drawing stays selected and does not move (the drag ends without a change: nothing is saved)
        pressTimer = setTimeout(() => {
          pressTimer = null;
          touchStart = null;
          if (!dragging) return;
          dragging = false;
          held = true;
          void ctl.endDrag();
        }, LONG_PRESS_MS);
      }
    }
  };
  const hover = (e: PointerLike) => {
    const v = ctl.view();
    const conv = v.tool || belowPricePane(e) ? null : engine.paneConverters();
    if (!conv) { setCursor(""); return; }
    const { x, y } = local(e);
    const hit = hitTest(v.drawings, conv, x, y);
    const locked = hit ? v.drawings.find((d) => d.key === hit.key)?.locked : false;
    setCursor(!hit ? "" : locked || hit.handle != null ? "pointer" : "move");
  };
  const move = (e: PointerLike) => {
    if (held) return;
    const pt = point(e);
    if (dragging) {
      if (touchStart) {                       // a finger still within the slop: a tap or a long press, not a drag yet
        if (Math.hypot(e.clientX - touchStart.x, e.clientY - touchStart.y) < TOUCH_SLOP) return;
        clearPress();
      }
      if (pt) ctl.dragTo(pt, engine.candleTimes());
      return;
    }
    ctl.pointerMove(belowPricePane(e) ? null : pt);
    if (e.pointerType !== "touch") hover(e);
  };
  const up = (e: PointerLike) => stopDrag(e);
  const leave = () => {
    if (dragging || held) return;
    ctl.pointerMove(null);
    setCursor("");
  };

  const key = (e: KeyLike) => {
    if (typing(e.target) || (lastSurface.has(keys) && lastSurface.get(keys) !== surface)) return;
    const mod = e.ctrlKey || e.metaKey;
    const k = e.key.toLowerCase();
    if (e.key === "Escape") { stopDrag(); ctl.cancel(); return; }
    if ((e.key === "Delete" || e.key === "Backspace") && ctl.view().selected) { e.preventDefault(); void ctl.deleteSelected(); return; }
    if (mod && k === "z" && !e.shiftKey) { e.preventDefault(); void ctl.undo(); return; }
    if (mod && ((k === "z" && e.shiftKey) || k === "y")) { e.preventDefault(); void ctl.redo(); }
  };

  // Capture phase: a press that places an anchor or grabs a drawing is stopped before the chart pans on it.
  surface.addEventListener("pointerdown", down, true);
  surface.addEventListener("pointermove", move);
  surface.addEventListener("pointerup", up);
  surface.addEventListener("pointercancel", up);
  surface.addEventListener("pointerleave", leave);
  keys.addEventListener("keydown", key);

  return () => {
    if (lastSurface.get(keys) === surface) lastSurface.delete(keys);
    unsubscribe();
    surface.removeEventListener("pointerdown", down, true);
    surface.removeEventListener("pointermove", move);
    surface.removeEventListener("pointerup", up);
    surface.removeEventListener("pointercancel", up);
    surface.removeEventListener("pointerleave", leave);
    keys.removeEventListener("keydown", key);
    engine.setSelectedDrawing?.(null);
    for (const id of drawn) engine.removeDrawing(id);
    drawn = new Set();
    clearPress();
    if (dragging || held) engine.setPanning(true);
    setCursor("");
  };
}
