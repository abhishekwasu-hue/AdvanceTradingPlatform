import { useCallback, useEffect, useId, useMemo, useState } from "react";
import { request } from "../api/client";
import { Chip } from "../ui/Chip";
import { Combobox } from "../ui/Combobox";
import { formatPrice } from "../ui/format";
import { useLiveLtp } from "../components/chartHelpers";
import { INDICES, indexOf, useIndexTicks, type IndexName } from "../live/indexLtp";
import type { LiveTick } from "../live/liveTicks";
import type { BasketLegAsk, Product, StrategyExitsAsk } from "./api";
import { newClientRef } from "./ticketModel";
import {
  AT_ONCE_TEXT, KINDS, KIND_WORDS, LIVE_HINT, STATUS_TEXT, actionsFor, distanceOf, distanceTone, emptyDraft, firesAtOnce, indexLabel,
  levelOf, statusTone, triggerLine, triggerMissing, triggerRequest, type BasketTriggerView, type TriggerDraft,
} from "./basketTrigger";

/**
 * BSK-TRIG (owner 17 Dec; flags ui_v2 + trigger_plans): "Entry on trigger" under the basket - his basket waits on an index
 * LTP condition and the server places it through the basket's own Place path when it fires (PAPER in this build), and the
 * "Armed triggers" list (live index price and distance, feed Live / Delayed, Pause / Resume / Cancel, the result line).
 * The trigger index is his free choice, whatever index the legs trade (owner: a NIFTY trigger with SENSEX strikes).
 */
type Fetcher = typeof request;
const LIST_MS = 15_000;
const ACTION_WORDS = { pause: "Pause", resume: "Resume", cancel: "Cancel" } as const;
const FIELD = "h-11 w-full min-w-0 rounded-control border border-border bg-surface-1 px-space-3 text-t14 text-fg";
const TONE_TEXT = { up: "text-up", down: "text-down", muted: "text-fg-muted" } as const;

function listOf(data: unknown): BasketTriggerView[] {
  const rows = Array.isArray(data) ? data : (data as { items?: unknown })?.items;
  return Array.isArray(rows) ? (rows as BasketTriggerView[]).filter((r) => r?.action?.type === "BASKET") : [];
}

export function BasketTriggerV2({ legs, product, exits, basketName, fetcher = request }: {
  legs: BasketLegAsk[]; product: Product | null; exits: StrategyExitsAsk | null; basketName: string; fetcher?: Fetcher;
}) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<TriggerDraft>(() => emptyDraft(legs, Date.now()));
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ tone: "done" | "warn"; text: string } | null>(null);
  const [items, setItems] = useState<BasketTriggerView[]>([]);
  const ticks = useIndexTicks(true);

  const reload = useCallback(() => {
    fetcher<unknown>("/trigger-plans?action=BASKET").then((d) => setItems(listOf(d)), () => undefined);
  }, [fetcher]);
  useEffect(() => {
    reload();
    const t = window.setInterval(reload, LIST_MS);
    return () => window.clearInterval(t);
  }, [reload]);

  const ltpOf = (u: string, fallback: number | null = null): { ltp: number | null; live: boolean } => {
    const t = ticks[u as IndexName];
    return t ? { ltp: t.ltp, live: true } : { ltp: fallback, live: false };
  };
  // The picked index's price: its live tick, else the same 5 s LTP read the chart makes (only while the form is open).
  const picked = draft.underlying ? indexOf(draft.underlying) : undefined;
  const polled = useLiveLtp(open && !!picked && !ticks[draft.underlying as IndexName], picked?.symbol ?? "", picked?.exchange ?? "NSE").ltp;
  const now = ltpOf(draft.underlying ?? "", polled && !polled.stale && polled.ltp > 0 ? polled.ltp : null);
  const missing = useMemo(() => triggerMissing(draft, legs.length, product, Date.now()), [draft, legs.length, product]);
  const atOnce = firesAtOnce(draft.kind, levelOf(draft.level), now.ltp);
  const set = (patch: Partial<TriggerDraft>) => { setNote(null); setDraft((d) => ({ ...d, ...patch })); };

  async function save() {
    if (missing.length || product === null) return;
    setBusy(true);
    try {
      await fetcher("/trigger-plans", { method: "POST", body: JSON.stringify(triggerRequest(draft, { name: basketName, legs, product, exits }, newClientRef())) });
      setNote({ tone: "done", text: `Trigger saved: ${triggerLine({ underlying: draft.underlying as string, condition: { kind: draft.kind!, level: levelOf(draft.level)! },
        action: { type: "BASKET", basket_name: basketName, legs } })}.` });
      setOpen(false);
      setDraft(emptyDraft(legs, Date.now()));
      reload();
    } catch (e) {
      setNote({ tone: "warn", text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  }

  async function act(planId: number, action: "pause" | "resume" | "cancel") {
    try {
      await fetcher(`/trigger-plans/${planId}/${action}`, { method: "POST" });
      reload();
    } catch (e) {
      setNote({ tone: "warn", text: e instanceof Error ? e.message : String(e) });
    }
  }

  return (
    <section data-basket-trigger aria-label="Entry on trigger" className="space-y-space-3 border-t border-border px-space-4 py-space-3">
      <div className="flex flex-wrap items-center justify-between gap-space-2">
        <h3 className="text-t14 font-semibold text-fg">Entry on trigger</h3>
        <button type="button" data-testid="trigger-open" onClick={() => { setNote(null); setOpen((o) => !o); }}
          className="h-11 rounded-control border border-border px-space-3 text-t14 font-medium text-fg hover:bg-surface-2">
          {open ? "Close" : "Entry on trigger"}
        </button>
      </div>

      {open && (
        <div data-trigger-form className="space-y-space-3 rounded-panel border border-border bg-surface-2 p-space-3">
          <fieldset className="space-y-space-1">
            <legend className="text-t12 font-medium text-fg-muted">Index that triggers</legend>
            <div className="grid grid-cols-3 gap-space-2">
              {INDICES.map((i) => (
                <button key={i.underlying} type="button" aria-pressed={draft.underlying === i.underlying} data-testid={`trigger-index-${i.underlying}`}
                  onClick={() => set({ underlying: i.underlying })}
                  className={`h-11 min-w-0 truncate rounded-control border px-space-2 text-t13 font-medium ${draft.underlying === i.underlying ? "border-brand bg-brand/10 text-brand" : "border-border text-fg"}`}>
                  {i.label}
                </button>
              ))}
            </div>
            {draft.underlying && (
              <p data-trigger-ltp className="text-t13 text-fg-muted">
                {indexLabel(draft.underlying)} now <span className="font-tabular font-semibold text-fg">{formatPrice(now.ltp)}</span>{" "}
                <Chip tone={now.live ? "neutral" : "warn"} variant="outline">{now.live ? "Live" : "Delayed"}</Chip>
              </p>
            )}
          </fieldset>

          <div className="grid grid-cols-1 gap-space-3 sm:grid-cols-2">
            <div className="space-y-space-1">
              <span className="text-t12 font-medium text-fg-muted">Condition</span>
              <Combobox label="Condition" value={draft.kind ?? ""} placeholder="Choose a condition"
                options={KINDS.map((k) => ({ value: k, label: KIND_WORDS[k] }))}
                onChange={(v) => set({ kind: (v || null) as TriggerDraft["kind"] })} dataAttrs={{ "data-testid": "trigger-kind" }} />
            </div>
            <label className="space-y-space-1">
              <span className="text-t12 font-medium text-fg-muted">Level</span>
              <input data-testid="trigger-level" inputMode="decimal" className={`${FIELD} font-tabular`} value={draft.level} placeholder="Enter the index level"
                onChange={(e) => set({ level: e.target.value })} />
            </label>
            <label className="space-y-space-1">
              <span className="text-t12 font-medium text-fg-muted">Valid until</span>
              <input data-testid="trigger-valid" type="datetime-local" className={FIELD} value={draft.validUntil} onChange={(e) => set({ validUntil: e.target.value })} />
            </label>
            <fieldset className="space-y-space-1">
              <legend className="text-t12 font-medium text-fg-muted">When it fires</legend>
              <div className="grid grid-cols-2 gap-space-2">
                {([["AUTO", "Fire by itself"], ["APPROVAL", "Ask me first"]] as const).map(([v, words]) => (
                  <button key={v} type="button" aria-pressed={draft.approval === v} data-testid={`trigger-approval-${v}`} onClick={() => set({ approval: v })}
                    className={`h-11 min-w-0 rounded-control border px-space-2 text-t13 font-medium ${draft.approval === v ? "border-brand bg-brand/10 text-brand" : "border-border text-fg"}`}>
                    {words}
                  </button>
                ))}
              </div>
            </fieldset>
          </div>

          <div className="flex flex-wrap items-center gap-space-2 text-t13">
            <span className="text-fg-muted">Mode</span>
            <Chip tone="neutral" variant="outline" name="trigger-mode">PAPER</Chip>
            <button type="button" disabled aria-describedby={`${id}-live`} className="h-9 rounded-control border border-border px-space-2 text-t13 text-fg-muted opacity-60">LIVE</button>
            <span id={`${id}-live`} className="text-t12 text-fg-muted">{LIVE_HINT}</span>
          </div>

          {atOnce && <p data-trigger-at-once role="status" className="text-t13 font-medium text-warn">{AT_ONCE_TEXT}</p>}
          {missing.length > 0 && <p data-trigger-missing className="text-t13 text-fg-muted">Set: {missing.join(", ")}</p>}
          <button type="button" data-testid="trigger-save" disabled={busy || missing.length > 0} onClick={() => { void save(); }}
            className="h-11 w-full rounded-control bg-brand px-space-3 text-t14 font-semibold text-on-brand disabled:opacity-50 sm:w-auto">
            {busy ? "Saving..." : "Save trigger"}
          </button>
        </div>
      )}

      {note && <p role="status" className={`text-t13 ${note.tone === "warn" ? "text-warn" : "text-fg"}`}>{note.text}</p>}

      <ArmedTriggersV2 items={items} ticks={ticks} onAct={(planId, a) => { void act(planId, a); }} />
    </section>
  );
}

/** The "Armed triggers" list: each basket trigger in words (the trigger index and the legs' index, both named), the live
 * index price and its distance from the level (green above / red below), the status and feed chips, its actions. */
export function ArmedTriggersV2({ items, ticks, onAct }: {
  items: readonly BasketTriggerView[]; ticks: Partial<Record<IndexName, LiveTick>>; onAct: (planId: number, action: "pause" | "resume" | "cancel") => void;
}) {
  if (!items.length) return null;
  return (
        <div data-armed-triggers className="space-y-space-2">
          <h4 className="text-t13 font-semibold text-fg">Armed triggers</h4>
          <ul className="space-y-space-2">
            {items.map((v) => {
              const t = ticks[v.underlying as IndexName];
              const p = t ? { ltp: t.ltp, live: true } : { ltp: v.last_price, live: false };
              const dist = distanceOf(p.ltp, v.condition.level);
              // BSK-Q3: the server's own feed decides whether the trigger can fire; this tab's tick only while the server says nothing
              const feedLive = v.feed_state ? v.feed_state === "live" : p.live;
              return (
                <li key={v.id} data-trigger-row={v.id} className="space-y-space-1 rounded-panel border border-border p-space-3">
                  <div className="flex flex-wrap items-center gap-space-2">
                    <span className="min-w-0 break-words text-t14 font-medium text-fg">{triggerLine(v)}</span>
                    <Chip tone={statusTone(v.status)} name="trigger-status">{v.status_words ?? STATUS_TEXT[v.status]}</Chip>
                    <Chip tone={feedLive ? "neutral" : "warn"} variant="outline" name="trigger-feed">{feedLive ? "Live" : "Delayed"}</Chip>
                    <Chip tone="neutral" variant="outline">{v.mode}</Chip>
                  </div>
                  <div className="flex flex-wrap items-center gap-x-space-3 gap-y-space-1 text-t13 text-fg-muted">
                    <span>Now <span className="font-tabular font-semibold text-fg">{formatPrice(p.ltp)}</span></span>
                    {dist != null && (
                      <span data-trigger-distance className={`font-tabular ${TONE_TEXT[distanceTone(dist)]}`}>
                        {dist > 0 ? "+" : ""}{formatPrice(dist)} from the level
                      </span>
                    )}
                  </div>
                  {v.result_words && <p data-trigger-result className="text-t13 text-fg">{v.result_words}</p>}
                  {actionsFor(v.status).length > 0 && (
                    <div className="flex flex-wrap gap-space-2">
                      {actionsFor(v.status).map((a) => (
                        <button key={a} type="button" data-testid={`trigger-${a}-${v.id}`} onClick={() => { onAct(v.id, a); }}
                          className="h-11 rounded-control border border-border px-space-3 text-t13 font-medium text-fg hover:bg-surface-2">
                          {ACTION_WORDS[a]}
                        </button>
                      ))}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
  );
}
