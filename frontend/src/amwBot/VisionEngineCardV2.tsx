import { Cpu } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { ApiError, errorSentence } from "../api/errors";
import { Button } from "../components/primitives/Button";
import { CARD } from "../dashboard/CardV2";
import { Details } from "../ui/Details";
import { amwBotApi, engineChanges, engineFormOf, type VisionBackend, type VisionEngineCard, type VisionEngineForm } from "./model";

/**
 * AMW-CC (owner order 15): which analysis engine answers the vision reads - Claude Code with the owner's Claude plan, the
 * API key, or the engine only. Shown to the platform owner only (the server refuses everyone else). The limits sit under
 * an Advanced fold. Nothing here places an order.
 */

const FIELD = "h-11 w-full rounded-control border border-border bg-surface-2 px-space-3 text-t14 text-fg tabular-nums focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand disabled:opacity-60 md:h-9";
const CHOICE = "min-h-11 rounded-control border px-space-4 text-t14 font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand disabled:opacity-50 md:min-h-9";

export const BACKENDS: readonly (readonly [VisionBackend, string, string])[] = [
  ["claude_code", "Claude Code (my Claude plan)", "Reads use your Claude plan; no API cost."],
  ["api", "API key", "Reads use your Anthropic API key and are billed to it."],
  ["engine", "Built-in reader only", "No AI: the built-in reader reads the chart."],
];
const MODELS = [["opus", "Opus"], ["sonnet", "Sonnet"]] as const;

function fieldOf(e: unknown): string | null {
  if (!(e instanceof ApiError)) return null;
  try {
    const field = (JSON.parse(e.body || "{}") as { detail?: { field?: unknown } }).detail?.field;
    return typeof field === "string" ? field : null;
  } catch { return null; }
}

function Num({ id, label, hint, value, onChange, disabled, error }: {
  id: keyof VisionEngineForm; label: string; hint: string; value: string; onChange: (v: string) => void; disabled: boolean; error?: string;
}) {
  return (
    <div className="min-w-0" data-field={id}>
      <label htmlFor={`ve-${id}`} className="text-t13 font-medium text-fg">{label}</label>
      <input id={`ve-${id}`} inputMode="numeric" value={value} disabled={disabled} aria-invalid={!!error}
        aria-describedby={`ve-${id}-hint`} onChange={(e) => onChange(e.target.value)} className={`mt-space-1 ${FIELD}`} />
      <p id={`ve-${id}-hint`} className={`mt-space-1 text-t12 ${error ? "text-warn" : "text-fg-muted"}`}>{error ?? hint}</p>
    </div>
  );
}

export function VisionEngineForm({ card, onSaved }: { card: Extract<VisionEngineCard, { available: true }>; onSaved: (c: VisionEngineCard) => void }) {
  const headId = useId();
  const [form, setForm] = useState<VisionEngineForm>(() => engineFormOf(card.settings));
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  useEffect(() => { setForm(engineFormOf(card.settings)); }, [card.settings]);
  const values = engineChanges(form, card.settings);
  const count = Object.keys(values).length;
  const locked = !card.can_edit || busy;
  const set = <K extends keyof VisionEngineForm>(k: K, v: VisionEngineForm[K]) => { setForm((f) => ({ ...f, [k]: v })); setNote(null); setErrors({}); };

  async function save() {
    setBusy(true); setNote(null);
    try {
      onSaved(await amwBotApi.saveVisionEngine(values));
      setNote({ ok: true, text: "Saved." });
    } catch (e) {
      const field = fieldOf(e);
      if (field) setErrors({ [field]: errorSentence(e) });
      else setNote({ ok: false, text: errorSentence(e) });
    } finally { setBusy(false); }
  }

  const current = BACKENDS.find(([v]) => v === card.settings.vision_backend);
  return (
    <section aria-labelledby={headId} data-card="amw-vision-engine" className={`${CARD} min-w-0 p-space-4 md:p-space-5`}>
      <h2 id={headId} className="flex items-center gap-space-2 text-t15 font-semibold text-fg"><Cpu size={18} aria-hidden />Chart reading</h2>
      <div className="mt-space-3 rounded-control bg-surface-2 px-space-3 py-space-2" data-stat="vision-engine">
        <p className="text-t12 text-fg-muted">Vision reads use</p>
        <p className="mt-space-1 text-t15 font-semibold text-fg">{current ? current[1] : card.settings.vision_backend}</p>
      </div>
      <div className="border-b border-subtle py-space-3" role="radiogroup" aria-label="Chart reading" data-field="vision_backend">
        <div className="flex flex-wrap gap-space-2">
          {BACKENDS.map(([v, label]) => {
            const chosen = form.vision_backend === v;
            return (
              <button key={v} type="button" role="radio" aria-checked={chosen} disabled={locked} onClick={() => set("vision_backend", v)}
                className={`${CHOICE} ${chosen ? "border-brand bg-brand/10 text-brand" : "border-border bg-surface-1 text-fg"}`}>
                {label}
              </button>
            );
          })}
        </div>
        <p className="mt-space-1 text-t12 text-fg-muted">{BACKENDS.find(([v]) => v === form.vision_backend)?.[2]}</p>
        {errors.vision_backend && <p className="mt-space-1 text-t12 text-warn">{errors.vision_backend}</p>}
      </div>
      <Details id="amw-bot.vision-engine" label="Advanced">
        <div className="space-y-space-3">
          <div role="radiogroup" aria-label="Claude model" data-field="cc_model">
            <p className="text-t13 font-medium text-fg">Claude model</p>
            <div className="mt-space-1 flex flex-wrap gap-space-2">
              {MODELS.map(([v, label]) => {
                const chosen = form.cc_model === v;
                return (
                  <button key={v} type="button" role="radio" aria-checked={chosen} disabled={locked} onClick={() => set("cc_model", v)}
                    className={`${CHOICE} ${chosen ? "border-brand bg-brand/10 text-brand" : "border-border bg-surface-1 text-fg"}`}>
                    {label}
                  </button>
                );
              })}
            </div>
            {errors.cc_model && <p className="mt-space-1 text-t12 text-warn">{errors.cc_model}</p>}
          </div>
          <div className="grid grid-cols-1 gap-space-3 sm:grid-cols-3">
            <Num id="cc_time_limit_min" label="Time limit (min)" hint="A longer read stops; the built-in reader reads instead."
              value={form.cc_time_limit_min} onChange={(v) => set("cc_time_limit_min", v)} disabled={locked} error={errors.cc_time_limit_min} />
            <Num id="cc_max_turns" label="Max steps" hint="Steps Claude may take in one read."
              value={form.cc_max_turns} onChange={(v) => set("cc_max_turns", v)} disabled={locked} error={errors.cc_max_turns} />
            <Num id="cc_keep_days" label="Keep read files (days)" hint="Older read files are deleted."
              value={form.cc_keep_days} onChange={(v) => set("cc_keep_days", v)} disabled={locked} error={errors.cc_keep_days} />
          </div>
          <p className="text-t12 text-fg-muted">These apply to Claude Code only. When a Claude read cannot finish, the built-in reader reads instead and Telegram says why; the API key is never used in its place.</p>
          <div className="grid grid-cols-1 gap-space-3 border-t border-subtle pt-space-3 sm:grid-cols-3">
            <Num id="preopen_gap_points" label="Pre-open gap (points)"
              hint="0 = the distance from the previous close to the nearest plan level. A bigger GIFT move always runs the 08:00 read."
              value={form.preopen_gap_points} onChange={(v) => set("preopen_gap_points", v)} disabled={locked} error={errors.preopen_gap_points} />
          </div>
        </div>
      </Details>
      <div className="mt-space-4 flex flex-wrap items-center gap-space-3">
        <Button onClick={() => void save()} disabled={locked || count === 0} data-save-engine className="px-space-4">
          {busy ? "Saving…" : count ? `Save ${count} change${count > 1 ? "s" : ""}` : "Saved"}
        </Button>
        {note && <p className={`text-t13 ${note.ok ? "text-up" : "text-warn"}`} role="status">{note.text}</p>}
      </div>
    </section>
  );
}

/** Loads the card; nothing at all for anyone but the owner (or while it cannot be read). */
export default function VisionEngineCardV2() {
  const [card, setCard] = useState<VisionEngineCard | null>(null);
  useEffect(() => { amwBotApi.visionEngine().then(setCard, () => setCard(null)); }, []);
  if (!card || !card.available) return null;
  return <VisionEngineForm card={card} onSaved={setCard} />;
}
