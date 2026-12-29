import { Activity, ChevronsLeft, Ellipsis, Magnet, Eye, EyeOff, Minus, MoveUpRight, PenLine, RectangleHorizontal, Ruler, Slash, Trash2, Type, type LucideIcon } from "lucide-react";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import type { DrawingKind } from "../charting/drawings";
import type { useDrawingTools } from "../charting/DrawingToolbar";
import { TOOLBAR_KINDS } from "../charting/DrawingToolbar";
import { WAVE_TOOLS } from "../charting/waves";
import { cx } from "../components/primitives/cx";
import { Sheet } from "../components/primitives/Dialog";
import { ConfirmBox } from "./ConfirmBox";
import { ELLIOTT_TOOLS, MORE_TOOLS, RAIL_TOOLS, deleteAllText, isElliottTool, isMoreTool, writeMagnet, type RailTool } from "./drawingRail";

/**
 * UI2-4c (Charts page plan §3, CHP-8): the drawing tools of the v2 Chart tab, on the drawing controller ChartV2 hands
 * over through `onTools` (saved per user and symbol; each new drawing records its timeframe).
 * - `DrawingRail` (tablet and desktop): a vertical icon rail left of the chart - the six tools, "More" (the other
 *   kinds), Hide all, Delete all (asks first, naming what goes).
 * - `DrawingMenu` (phone): one "Draw" button opening the same tools as a grid of 44 px buttons.
 * Undo and redo stay in the top bar. Hide all is a view setting: while on, no drawing is drawn and the tools rest.
 */
type Tools = ReturnType<typeof useDrawingTools>;
export interface DrawingToolsProps { tools: Tools | null; symbol: string; hidden: boolean; onHidden: (hidden: boolean) => void }

const ICONS: Partial<Record<DrawingKind, LucideIcon>> = {
  trendline: Slash, hline: Minus, ray: MoveUpRight, rectangle: RectangleHorizontal, text: Type, measure: Ruler,
};
const TITLES = Object.fromEntries([...TOOLBAR_KINDS, ...WAVE_TOOLS].map((t) => [t.kind, t.title])) as Record<DrawingKind, string>;
const focus = "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand";
const toolBtn = (on: boolean) => cx("inline-flex items-center justify-center rounded-control disabled:opacity-40 disabled:hover:bg-transparent", focus,
  on ? "bg-surface-3 text-fg ring-1 ring-brand" : "text-fg-muted hover:bg-surface-2 hover:text-fg");

/** The shared actions: pick a tool (again: put it down), hide or show, and the Delete all question. */
function useDrawingActions({ tools, symbol, hidden }: DrawingToolsProps) {
  const view = tools?.view ?? null;
  const ctl = tools?.controller ?? null;
  const [asking, setAsking] = useState(false);
  const ready = !!view && !!ctl && !hidden;
  const drawings = view?.drawings ?? [];
  const deletable = drawings.some((d) => !d.locked);
  useEffect(() => { if (!ready) setAsking(false); }, [ready]);
  const pick = (kind: DrawingKind) => {
    if (!ctl) return;
    if (view?.tool === kind) { ctl.setTool(null); return; }
    ctl.setTool(kind);                     // a text label is typed on the chart once placed (no browser prompt)
  };
  const question = deleteAllText(symbol, drawings);
  const confirm = () => { setAsking(false); void ctl?.deleteAll(); };
  const magnet = view?.magnet !== false;
  const setMagnet = (on: boolean) => { writeMagnet(on); ctl?.setMagnet(on); };
  return { view, ready, deletable, pick, asking, setAsking, question, confirm, magnet, setMagnet };
}

/** The Magnet switch (CH-EW): wave points go to a candle's high or low. */
function MagnetSwitch({ on, onChange, className }: { on: boolean; onChange: (on: boolean) => void; className?: string }) {
  return (
    <button type="button" role="switch" aria-checked={on} title="Magnet: each wave point goes to the high or the low of the candle you click"
      onClick={() => onChange(!on)} className={cx("flex min-h-9 w-full items-center gap-space-2 rounded-control px-space-2 text-left", focus,
        on ? "font-semibold text-fg" : "text-fg-muted hover:bg-surface-2", className)}>
      <Magnet size={16} aria-hidden className={on ? "text-brand" : undefined} />
      <span className="flex-1">Magnet</span>
      <span className="text-t12">{on ? "On" : "Off"}</span>
    </button>
  );
}

/** "More": the other drawing kinds, as a small menu next to its button. */
function MoreTools({ active, disabled, onPick }: { active: DrawingKind | null; disabled: boolean; onPick: (kind: DrawingKind) => void }) {
  return <ToolMenu name="More drawing tools" hint={`More drawing tools: ${MORE_TOOLS.map((t) => t.label).join(", ")}`} icon={Ellipsis} tools={MORE_TOOLS} on={isMoreTool(active)} active={active} disabled={disabled} onPick={onPick} />;
}

/** CH-EW (owner 8 Dec): "Elliott waves" - impulse, correction, triangle and the combinations, and the Magnet switch. */
function ElliottTools({ active, disabled, onPick, magnet, onMagnet }: { active: DrawingKind | null; disabled: boolean; onPick: (kind: DrawingKind) => void;
  magnet: boolean; onMagnet: (on: boolean) => void }) {
  return (
    <ToolMenu name="Elliott wave tools" icon={Activity} tools={ELLIOTT_TOOLS} on={isElliottTool(active)} active={active} disabled={disabled} onPick={onPick}
      footer={<div className="mt-space-1 border-t border-subtle pt-space-1"><MagnetSwitch on={magnet} onChange={onMagnet} /></div>} />
  );
}

/** A rail button opening a small menu of tools next to it. */
/** The tallest a rail menu gets before it scrolls inside (px); keeps it on a short full-screen window. */
const MENU_MAX_H = 420;

function ToolMenu({ name, hint, icon: Icon, tools, on, active, disabled, onPick, footer }: { name: string; hint?: string; icon: LucideIcon; tools: readonly RailTool[]; on: boolean;
  active: DrawingKind | null; disabled: boolean; onPick: (kind: DrawingKind) => void; footer?: ReactNode }) {
  const [open, setOpen] = useState(false);
  // CHART-FS-2 (owner 29 Dec: "More drawing tools ... after clicking it nothing shows", in full screen too): the rail's tools
  // sit in a scroll box (overflow-y: auto clips sideways as well), so a menu placed beside the button was cut off. The menu
  // is fixed to the button's place on the screen instead: it escapes the scroll box and stays inside the page's element,
  // so it shows in full screen too (only the full-screen element is drawn there). It closes when the rail scrolls or the
  // window resizes, so it never floats away from its button.
  const [at, setAt] = useState<{ top: number; left: number } | null>(null);
  const id = useId();
  const ref = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); trigger.current?.focus(); } };
    const onDown = (e: PointerEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    const onMove = (e: Event) => { if (!(e.target instanceof Node && ref.current?.contains(e.target))) setOpen(false); };
    window.addEventListener("keydown", onKey);
    window.addEventListener("pointerdown", onDown);
    window.addEventListener("resize", onMove);
    window.addEventListener("scroll", onMove, true);
    return () => {
      window.removeEventListener("keydown", onKey); window.removeEventListener("pointerdown", onDown);
      window.removeEventListener("resize", onMove); window.removeEventListener("scroll", onMove, true);
    };
  }, [open]);
  const toggle = () => {
    const r = trigger.current?.getBoundingClientRect();
    if (r) setAt({ top: Math.max(8, Math.min(r.top, window.innerHeight - 8 - MENU_MAX_H)), left: r.right + 8 });
    setOpen((o) => !o);
  };
  useEffect(() => { if (disabled) setOpen(false); }, [disabled]);
  return (
    <div ref={ref} className="relative">
      <button ref={trigger} type="button" aria-label={name} title={hint ?? name} aria-haspopup="dialog" aria-expanded={open}
        aria-controls={open ? id : undefined} disabled={disabled} onClick={toggle} className={cx("h-9 w-9", toolBtn(on))}>
        <Icon size={16} aria-hidden />
      </button>
      {open && (
        <div id={id} role="dialog" aria-label={name} style={at ? { top: at.top, left: at.left, maxHeight: MENU_MAX_H } : undefined}
          className="fixed z-50 w-52 overflow-y-auto rounded-panel border border-subtle bg-surface-1 p-space-1 text-t14 text-fg shadow-raised">
          {tools.map((t) => (
            <button key={t.kind} type="button" aria-pressed={active === t.kind} title={TITLES[t.kind]}
              onClick={() => { onPick(t.kind); setOpen(false); }}
              className={cx("flex min-h-9 w-full items-center rounded-control px-space-2 text-left", focus,
                active === t.kind ? "bg-surface-3 font-semibold" : "hover:bg-surface-2")}>
              {t.label}
            </button>
          ))}
          {footer}
        </div>
      )}
    </div>
  );
}

/** The left rail (from the md breakpoint up). */
export function DrawingRail(props: DrawingToolsProps) {
  const { view, ready, deletable, pick, asking, setAsking, question, confirm, magnet, setMagnet } = useDrawingActions(props);
  const { hidden, onHidden } = props;
  return (
    <div role="group" aria-label="Drawing tools" data-drawing-rail
      className="relative hidden min-h-0 shrink-0 flex-col border-r border-subtle md:flex">
      {/* A short chart (a Terminal panel): the tools scroll inside the rail, never over what sits below the chart; the
          confirm box stays outside the scroll, beside the rail. */}
      <div className="flex min-h-0 flex-1 flex-col items-center gap-space-1 overflow-y-auto p-space-1 [scrollbar-width:thin] [&>*]:shrink-0">
      {RAIL_TOOLS.map((t) => {
        const Icon = ICONS[t.kind] ?? PenLine;
        return (
          <button key={t.kind} type="button" aria-label={t.label} title={TITLES[t.kind]} aria-pressed={view?.tool === t.kind}
            disabled={!ready} onClick={() => pick(t.kind)} className={cx("h-9 w-9", toolBtn(view?.tool === t.kind))}>
            <Icon size={16} aria-hidden />
          </button>
        );
      })}
      <ElliottTools active={view?.tool ?? null} disabled={!ready} onPick={pick} magnet={magnet} onMagnet={setMagnet} />
      <MoreTools active={view?.tool ?? null} disabled={!ready} onPick={pick} />
      <span aria-hidden className="my-space-1 h-px w-6 bg-border" />
      <button type="button" aria-label="Hide all drawings" title={hidden ? "Show the drawings again" : "Hide all drawings"} aria-pressed={hidden}
        onClick={() => onHidden(!hidden)} className={cx("h-9 w-9", toolBtn(hidden))}>
        {hidden ? <EyeOff size={16} aria-hidden /> : <Eye size={16} aria-hidden />}
      </button>
      <button type="button" aria-label="Delete all drawings" title="Delete all drawings on this symbol" disabled={!ready || !deletable}
        onClick={() => setAsking(true)} className={cx("h-9 w-9", toolBtn(false))}>
        <Trash2 size={16} aria-hidden />
      </button>
      </div>
      {asking && (
        <ConfirmBox {...question} confirm="Delete all" onConfirm={confirm} onCancel={() => setAsking(false)}
          className="absolute bottom-space-1 left-full z-30 ml-space-2 w-72" />
      )}
    </div>
  );
}

const RAIL_OPEN_KEY = "atp_embedded_draw_rail:1";
function readRailOpen(): boolean {
  try { return localStorage.getItem(RAIL_OPEN_KEY) !== "closed"; } catch { return true; }
}

/** Owner report 13 Nov ("the drawing toolkit on the chart - where did it go?"): the same rail on an embedded chart (the
 * Terminal's chart panel), folding to one pen button so a small panel keeps its width; open or folded is remembered on
 * this device (localStorage, every access in try / catch). Desktop and tablet only - a phone uses `DrawingMenu`. */
export function CollapsibleDrawingRail(props: DrawingToolsProps) {
  const [open, setOpen] = useState(readRailOpen);
  const set = (next: boolean) => {
    setOpen(next);
    try { localStorage.setItem(RAIL_OPEN_KEY, next ? "open" : "closed"); } catch { /* intentional: storage unavailable - open next time */ }
  };
  if (!open) {
    return (
      <div className="hidden shrink-0 flex-col items-center border-r border-subtle p-space-1 md:flex" data-drawing-rail-folded>
        <button type="button" aria-label="Show drawing tools" title="Show drawing tools" aria-expanded={false} onClick={() => set(true)}
          className={cx("h-9 w-9", toolBtn(!!props.tools?.view?.tool))}>
          <PenLine size={16} aria-hidden />
        </button>
      </div>
    );
  }
  return (
    <div className="hidden min-h-0 shrink-0 flex-col md:flex" data-drawing-rail-open>
      <button type="button" aria-label="Fold drawing tools" title="Fold drawing tools" aria-expanded onClick={() => set(false)}
        className={cx("mx-space-1 mt-space-1 h-7 w-9 border-r-0", toolBtn(false))}>
        <ChevronsLeft size={16} aria-hidden />
      </button>
      {/* a row that shrinks with a short chart, so the rail's tools scroll inside it */}
      <div className="flex min-h-0 flex-1"><DrawingRail {...props} /></div>
    </div>
  );
}

/** The phone's compact menu: one "Draw" button, the tools as a grid of 44 px buttons. Picking a tool closes it, so
 * the next tap on the chart places the drawing. */
export function DrawingMenu({ sheet = false, ...props }: DrawingToolsProps & {
  /** Owner report 13 Nov: inside a small panel (an embedded chart clips what overflows it) the tools open as a bottom
   * sheet over the page instead of under the bar. */
  sheet?: boolean;
}) {
  const { view, ready, deletable, pick, asking, setAsking, question, confirm, magnet, setMagnet } = useDrawingActions(props);
  const { hidden, onHidden } = props;
  const [open, setOpen] = useState(false);
  const id = useId();
  const ref = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open || sheet) return undefined;          // a sheet closes itself (Escape, its overlay)
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !asking && !e.defaultPrevented) { setOpen(false); trigger.current?.focus(); } };
    const onDown = (e: PointerEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    window.addEventListener("keydown", onKey);
    window.addEventListener("pointerdown", onDown);
    return () => { window.removeEventListener("keydown", onKey); window.removeEventListener("pointerdown", onDown); };
  }, [open, asking, sheet]);
  useEffect(() => { if (!open) setAsking(false); }, [open, setAsking]);
  const choose = (kind: DrawingKind) => { pick(kind); setOpen(false); };
  const cell = (on: boolean) => cx("flex min-h-11 flex-col items-center justify-center gap-space-1 px-space-1 py-space-1 text-t12", toolBtn(on));
  const active = !!view?.tool;
  const tools = (
    <>
      {asking ? (
        <ConfirmBox {...question} confirm="Delete all" onConfirm={() => { confirm(); setOpen(false); }} onCancel={() => setAsking(false)} flat />
      ) : (
        <>
          <div className="grid grid-cols-3 gap-space-1">
            {RAIL_TOOLS.map((t) => {
              const Icon = ICONS[t.kind] ?? PenLine;
              return (
                <button key={t.kind} type="button" aria-pressed={view?.tool === t.kind} disabled={!ready} onClick={() => choose(t.kind)} className={cell(view?.tool === t.kind)}>
                  <Icon size={16} aria-hidden />{t.label}
                </button>
              );
            })}
          </div>
          <p className="mt-space-2 px-space-1 text-t12 font-medium text-fg-muted">Elliott waves</p>
          <div className="grid grid-cols-2 gap-space-1">
            {ELLIOTT_TOOLS.map((t) => (
              <button key={t.kind} type="button" aria-pressed={view?.tool === t.kind} disabled={!ready} onClick={() => choose(t.kind)}
                className={cx("min-h-11 px-space-2 text-left text-t13", toolBtn(view?.tool === t.kind))}>
                {t.label}
              </button>
            ))}
            <MagnetSwitch on={magnet} onChange={setMagnet} className="min-h-11 text-t13" />
          </div>
          <p className="mt-space-2 px-space-1 text-t12 font-medium text-fg-muted">More</p>
          <div className="grid grid-cols-2 gap-space-1">
            {MORE_TOOLS.map((t) => (
              <button key={t.kind} type="button" aria-pressed={view?.tool === t.kind} disabled={!ready} onClick={() => choose(t.kind)}
                className={cx("min-h-11 px-space-2 text-left text-t13", toolBtn(view?.tool === t.kind))}>
                {t.label}
              </button>
            ))}
          </div>
          <div className="mt-space-2 grid grid-cols-2 gap-space-1 border-t border-subtle pt-space-2">
            <button type="button" aria-pressed={hidden} onClick={() => onHidden(!hidden)} className={cx("min-h-11 gap-space-1 px-space-2 text-t13", toolBtn(hidden))}>
              {hidden ? <EyeOff size={16} aria-hidden /> : <Eye size={16} aria-hidden />}Hide all
            </button>
            <button type="button" disabled={!ready || !deletable} onClick={() => setAsking(true)} className={cx("min-h-11 gap-space-1 px-space-2 text-t13", toolBtn(false))}>
              <Trash2 size={16} aria-hidden />Delete all
            </button>
          </div>
        </>
      )}
    </>
  );
  return (
    // Not positioned itself: the menu opens under the whole top bar (which is), across the screen's width.
    <div ref={ref} className="inline-flex md:hidden">
      <button ref={trigger} type="button" aria-label="Drawing tools" title="Drawing tools" aria-haspopup="dialog" aria-expanded={open}
        aria-controls={open && !sheet ? id : undefined} onClick={() => setOpen((o) => !o)}
        className={cx("min-h-11 min-w-11", toolBtn(active))}>
        <PenLine size={16} aria-hidden />
      </button>
      {open && !sheet && (
        <div id={id} role="dialog" aria-label="Drawing tools"
          className="absolute inset-x-space-2 top-full z-30 mt-space-1 rounded-panel border border-subtle bg-surface-1 p-space-2 text-t14 text-fg shadow-raised">
          {tools}
        </div>
      )}
      {sheet && (
        <Sheet side="bottom" open={open} onOpenChange={setOpen} title="Drawing tools">
          <div className="text-t14 text-fg">{tools}</div>
        </Sheet>
      )}
    </div>
  );
}
