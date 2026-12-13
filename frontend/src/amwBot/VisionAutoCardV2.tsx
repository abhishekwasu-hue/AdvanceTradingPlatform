import { Eye } from "lucide-react";
import { useEffect, useId, useState, type ReactNode } from "react";
import { ApiError, errorSentence } from "../api/errors";
import StepUpDialog, { isStepUpError } from "../components/StepUpDialog";
import { Button } from "../components/primitives/Button";
import { CARD } from "../dashboard/CardV2";
import { Details } from "../ui/Details";
import { LiveBadge, PaperBadge } from "../ui/PaperBadge";
import { amwBotApi, visionChanges, visionFormOf, type VisionAutoCard, type VisionForm } from "./model";

/**
 * Vision auto-trade settings (owner order; OPEN_QUESTIONS AT-Q6) - the vision bot's OWN settings, shown to the platform
 * owner only. Numbers first: Vision mode, the account LIVE switch (never used by the vision bot), auto entry; then his
 * settings. Vision mode LIVE asks for the authenticator code (the server checks it). Nothing here places an order.
 */

const FIELD = "h-11 w-full rounded-control border border-border bg-surface-2 px-space-3 text-t14 text-fg tabular-nums focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand disabled:opacity-60 md:h-9";

function Switch({ on, label, onChange, disabled }: { on: boolean; label: string; onChange: (on: boolean) => void; disabled?: boolean }) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-label={label} disabled={disabled} onClick={() => onChange(!on)}
      className="inline-flex min-h-11 shrink-0 items-center gap-space-2 rounded-control px-space-1 text-t13 font-medium text-fg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand disabled:opacity-60 md:min-h-9">
      <span className={`relative h-6 w-11 rounded-full transition-colors ${on ? "bg-brand" : "bg-surface-3"}`}>
        <span className={`absolute top-0.5 h-5 w-5 rounded-full bg-surface-1 shadow ring-1 ring-border transition-all ${on ? "left-[1.375rem]" : "left-0.5"}`} />
      </span>
      <span className={on ? "text-up" : undefined}>{on ? "On" : "Off"}</span>
    </button>
  );
}

function Row({ title, sub, children }: { title: string; sub: string; children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-space-2 border-b border-subtle py-space-3">
      <div className="min-w-0 flex-1">
        <p className="text-t14 text-fg">{title}</p>
        <p className="text-t13 text-fg-muted">{sub}</p>
      </div>
      {children}
    </div>
  );
}

function Num({ id, label, hint, value, onChange, disabled, error, placeholder, unit }: {
  id: string; label: string; hint: string; value: string; onChange: (v: string) => void; disabled: boolean; error?: string;
  placeholder?: string; unit?: string;
}) {
  return (
    <div className="min-w-0" data-field={id}>
      <label htmlFor={`va-${id}`} className="text-t13 font-medium text-fg">{label}{unit ? ` (${unit})` : ""}</label>
      <input id={`va-${id}`} inputMode={id === "expiry_cutoff" ? "numeric" : "decimal"} value={value} disabled={disabled}
        placeholder={placeholder} aria-invalid={!!error} aria-describedby={`va-${id}-hint`} onChange={(e) => onChange(e.target.value)}
        className={`mt-space-1 ${FIELD}`} />
      <p id={`va-${id}-hint`} className={`mt-space-1 text-t12 ${error ? "text-warn" : "text-fg-muted"}`}>{error ?? hint}</p>
    </div>
  );
}

function fieldOf(e: unknown): string | null {
  if (!(e instanceof ApiError)) return null;
  try {
    const field = (JSON.parse(e.body || "{}") as { detail?: { field?: unknown } }).detail?.field;
    return typeof field === "string" ? field : null;
  } catch { return null; }
}

export function VisionAutoForm({ card, onSaved }: { card: Extract<VisionAutoCard, { available: true }>; onSaved: (c: VisionAutoCard) => void }) {
  const headId = useId();
  const [form, setForm] = useState<VisionForm>(() => visionFormOf(card.settings));
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [stepUp, setStepUp] = useState<string | null>(null);
  useEffect(() => { setForm(visionFormOf(card.settings)); }, [card.settings]);
  const values = visionChanges(form, card.settings);
  const count = Object.keys(values).length;
  const locked = !card.can_edit || busy;
  const set = <K extends keyof VisionForm>(k: K, v: VisionForm[K]) => { setForm((f) => ({ ...f, [k]: v })); setNote(null); setErrors({}); };

  async function save() {
    setBusy(true); setNote(null);
    try {
      onSaved(await amwBotApi.saveVisionAuto(values));
      setNote({ ok: true, text: "Saved." });
    } catch (e) {
      if (isStepUpError(e)) setStepUp(String((e as Error).message));
      else {
        const field = fieldOf(e);
        if (field) setErrors({ [field]: errorSentence(e) });
        else setNote({ ok: false, text: errorSentence(e) });
      }
    } finally { setBusy(false); }
  }

  const live = card.settings.mode === "LIVE";
  return (
    <section aria-labelledby={headId} data-card="amw-vision-auto" className={`${CARD} min-w-0 p-space-4 md:p-space-5`}>
      <h2 id={headId} className="flex items-center gap-space-2 text-t15 font-semibold text-fg"><Eye size={18} aria-hidden />Vision auto-trade</h2>
      <div className="mt-space-3 grid grid-cols-1 gap-space-2 sm:grid-cols-3">
        <div className="rounded-control bg-surface-2 px-space-3 py-space-2" data-stat="vision-mode">
          <p className="text-t12 text-fg-muted">Vision mode</p>
          <div className="mt-space-1">{live ? <LiveBadge /> : <PaperBadge />}</div>
        </div>
        <div className="rounded-control bg-surface-2 px-space-3 py-space-2" data-stat="account-live">
          <p className="text-t12 text-fg-muted">Account LIVE switch</p>
          <p className="mt-space-1 text-t15 font-semibold text-fg">{card.account_live_on ? "On" : "Off"} <span className="text-t12 font-normal text-fg-muted">· not used here</span></p>
        </div>
        <div className="rounded-control bg-surface-2 px-space-3 py-space-2" data-stat="auto-entry">
          <p className="text-t12 text-fg-muted">Auto entry</p>
          <p className={`mt-space-1 text-t15 font-semibold ${card.settings.on ? "text-up" : "text-fg"}`}>{card.settings.on ? "On" : "Off"}</p>
        </div>
      </div>
      <p className="mt-space-3 rounded-control border border-brand/30 bg-brand/5 p-space-3 text-t13 text-fg" data-rule>{card.rule}</p>

      <Row title="Auto entry" sub="A CHECK answer TRADE_NOW enters the trade.">
        <Switch on={form.on} label="Auto entry" disabled={locked} onChange={(v) => set("on", v)} />
      </Row>
      <div className="border-b border-subtle py-space-3" role="radiogroup" aria-label="Vision mode" data-field="mode">
        <p className="text-t14 text-fg">Vision mode</p>
        <div className="mt-space-1 flex flex-wrap gap-space-2">
          {(["PAPER", "LIVE"] as const).map((v) => {
            const chosen = form.mode === v;
            return (
              <button key={v} type="button" role="radio" aria-checked={chosen} disabled={locked} onClick={() => set("mode", v)}
                className={`min-h-11 rounded-control border px-space-4 text-t14 font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand disabled:opacity-50 md:min-h-9 ${chosen ? (v === "LIVE" ? "border-down bg-down/10 text-down" : "border-brand bg-brand/10 text-brand") : "border-border bg-surface-1 text-fg"}`}>
                {v === "PAPER" ? "Paper" : "Live"}
              </button>
            );
          })}
        </div>
        <p className="mt-space-1 text-t12 text-fg-muted">Live asks for your authenticator code.</p>
        {errors.mode && <p className="mt-space-1 text-t12 text-warn">{errors.mode}</p>}
      </div>
      <div className="border-b border-subtle py-space-3" role="radiogroup" aria-label="Exit plan" data-field="exit_plan">
        <p className="text-t14 text-fg">Exit plan</p>
        <div className="mt-space-1 flex flex-wrap gap-space-2">
          {([["T1_HALF", "T1 half, rest T2"], ["T2_FULL", "T2 full"]] as const).map(([v, label]) => {
            const chosen = form.exit_plan === v;
            return (
              <button key={v} type="button" role="radio" aria-checked={chosen} disabled={locked} onClick={() => set("exit_plan", v)}
                className={`min-h-11 rounded-control border px-space-4 text-t14 font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand disabled:opacity-50 md:min-h-9 ${chosen ? "border-brand bg-brand/10 text-brand" : "border-border bg-surface-1 text-fg"}`}>
                {label}
              </button>
            );
          })}
        </div>
        <p className="mt-space-1 text-t12 text-fg-muted">
          {form.exit_plan === "T1_HALF" ? "At T1 half the lots close; the rest's stop moves to cost; the rest closes at T2." : "All lots close at T2."} The plan SL applies in both.
        </p>
        {errors.exit_plan && <p className="mt-space-1 text-t12 text-warn">{errors.exit_plan}</p>}
      </div>
      <Row title="Exit when the plan is void" sub="The plan breaks, or a new plan turns against the trade.">
        <Switch on={form.exit_on_void} label="Exit when the plan is void" disabled={locked} onChange={(v) => set("exit_on_void", v)} />
      </Row>
      <div className="grid grid-cols-1 gap-space-3 pt-space-3 sm:grid-cols-2">
        <Num id="profit_cap_pct" label="Full exit at" unit="% of credit" hint="All lots close at this share of the credit."
          value={form.profit_cap_pct} onChange={(v) => set("profit_cap_pct", v)} disabled={locked} error={errors.profit_cap_pct} />
        <Num id="credit_slippage_pct" label="Credit slippage" unit="%" hint="Max drop of the live credit vs the vision's."
          value={form.credit_slippage_pct} onChange={(v) => set("credit_slippage_pct", v)} disabled={locked} error={errors.credit_slippage_pct} />
        <Num id="expiry_cutoff" label="Expiry-day cut-off" unit="IST" hint="After it, the next expiry is used." placeholder="14:00"
          value={form.expiry_cutoff} onChange={(v) => set("expiry_cutoff", v)} disabled={locked} error={errors.expiry_cutoff} />
        <Num id="premium_stop_pct" label="Premium stop" unit="% of credit" hint="Empty = off." placeholder="Off"
          value={form.premium_stop_pct} onChange={(v) => set("premium_stop_pct", v)} disabled={locked} error={errors.premium_stop_pct} />
        <Num id="premium_target_pct" label="Premium target" unit="% of credit" hint="Empty = off." placeholder="Off"
          value={form.premium_target_pct} onChange={(v) => set("premium_target_pct", v)} disabled={locked} error={errors.premium_target_pct} />
      </div>
      <div className="mt-space-4 flex flex-wrap items-center gap-space-3">
        <Button onClick={() => void save()} disabled={locked || count === 0} data-save-vision className="px-space-4">
          {busy ? "Saving…" : count ? `Save ${count} change${count > 1 ? "s" : ""}` : "Saved"}
        </Button>
        {note && <p className={`text-t13 ${note.ok ? "text-up" : "text-warn"}`} role="status">{note.text}</p>}
      </div>
      <Details id="amw-bot.vision-auto">
        <ul className="list-disc space-y-space-1 pl-space-4 text-t13 text-fg-muted">
          <li>One vision position at a time; NIFTY or SENSEX, one expiry chosen by the expiry dates and the cut-off.</li>
          <li>Exits: the plan SL (the REZ SL when there is one), T1 / T2 = the plan's book projections, your premium stop / target, and the exit when the plan is void. Odd lots at T1: the smaller half closes. Exits are never blocked.</li>
          <li>Full exit at: all lots close once this much of the credit is captured (plans A and B).</li>
          <li>Credit slippage: no entry when the live credit is this much below the vision's.</li>
          <li>Pause bot (Telegram) stops new vision entries; open positions keep their exits.</li>
        </ul>
      </Details>
      {stepUp && <StepUpDialog reason={stepUp} onCancel={() => setStepUp(null)} onVerified={() => { setStepUp(null); void save(); }} />}
    </section>
  );
}

/** Loads the card; nothing at all for anyone but the owner (or while it cannot be read). */
export default function VisionAutoCardV2() {
  const [card, setCard] = useState<VisionAutoCard | null>(null);
  useEffect(() => { amwBotApi.visionAuto().then(setCard, () => setCard(null)); }, []);
  if (!card || !card.available) return null;
  return <VisionAutoForm card={card} onSaved={setCard} />;
}
