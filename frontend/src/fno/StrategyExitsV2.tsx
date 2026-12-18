import { ShieldCheck, TriangleAlert } from "lucide-react";
import { FROM_DEFAULTS } from "../settings/tradingDefaults";
import { FIELD, LABEL } from "../trading/PartsV2";
import { formatINR } from "../ui/format";
import { OptionCards } from "../ui/OptionCards";
import { Signed } from "../ui/Signed";
import {
  STRATEGY_MEASURES, STRATEGY_TRAILS, exitErrors, filledMeasures, hasExits, trailFields, trailMeasure, unitOf, withLevels,
  type SentencePart, type StrategyExitForm, type StrategyMeasure,
} from "./strategyExits";

/** The two boxes' labels of one measure. */
function boxLabels(m: StrategyMeasure): [string, string] {
  if (m === "SPOT") return ["Stop-loss (spot level)", "Target (spot level)"];
  const u = unitOf(m);
  return [`Stop-loss, a loss of (${u})`, `Target, a profit of (${u})`];
}

/**
 * SX1 / SX2 (owner, 24 Oct): "Exits for this strategy" on the basket ticket, before Review - an overall stop-loss and
 * target and an optional trailing. SX-MULTI (owner 16 Dec, "multi-level security"): the spot level, the combined ₹ and
 * the % of the net premium side by side - any, two or all three; each becomes its own exit on the same legs and the first
 * one reached exits all legs. Empty boxes unless the user saved his own defaults (then marked "from your defaults"); it
 * can be left empty. No state here (the panel holds the form); nothing is sent until the basket is placed, and the exits
 * are set only on the legs that fill.
 */
export function StrategyExitsV2({ form, onChange, onSaveDefaults, saveNote, lots = null }: {
  form: StrategyExitForm;
  onChange: (patch: Partial<StrategyExitForm>) => void;
  legCount: number;
  /** BSK-DEF: the strategy's lots (the per-lot stop-loss is multiplied by them). */
  lots?: number | null;
  /** "Save as my defaults" (absent: the button is hidden). */
  onSaveDefaults?: () => void;
  saveNote?: string | null;
}) {
  const set = (patch: Partial<StrategyExitForm>) => onChange({ ...patch, fromDefaults: false });
  const errors = exitErrors(form);
  const filled = filledMeasures(form);
  const tm = trailMeasure(form);
  const fields = tm ? trailFields(form.trailKind, tm) : [];
  // SXM-Q1: the trailing moves one stop - asked only when it is not plain (two or more filled, or none yet)
  const askWhich = form.trailKind !== "NONE" && filled.length !== 1;
  const which = STRATEGY_MEASURES.filter((m) => !filled.length || filled.includes(m.key));
  return (
    <section aria-label="Exits for this strategy" className="space-y-space-2 rounded-control border border-subtle p-space-3" data-basket="strategy-exits">
      <div className="flex items-center justify-between gap-space-2">
        <h3 className="flex items-center gap-space-1 text-t14 font-semibold text-fg"><ShieldCheck size={16} aria-hidden />Exits for this strategy</h3>
        {form.fromDefaults && <span className="text-t12 text-fg-muted" data-exits-from-defaults>{FROM_DEFAULTS}</span>}
      </div>
      <p className="text-t12 text-fg-muted">Optional. The first one reached exits all legs.</p>

      <div className="space-y-space-2" data-exits-levels>
        {STRATEGY_MEASURES.map((m) => {
          const [slLabel, targetLabel] = boxLabels(m.key);
          const lv = form.levels[m.key];
          const perLot = m.key === "MTM_INR" && !!form.perLotOn;
          return (
            <fieldset key={m.key} className="rounded-control border border-subtle p-space-2" data-exits-measure-row={m.key}
              data-filled={filled.includes(m.key) ? "true" : undefined}>
              <legend className="px-space-1 text-t13 font-semibold text-fg">{m.label} <span className="font-normal text-fg-muted">· {m.hint}</span></legend>
              <div className="grid grid-cols-2 items-end gap-space-2">
                <label className="block min-w-0">
                  <span className={LABEL}>{perLot ? `${slLabel} per lot` : slLabel}</span>
                  <input className={FIELD} inputMode="decimal" value={perLot ? form.perLot ?? "" : lv.sl} data-exits-sl={m.key} autoComplete="off"
                    onChange={(e) => set(perLot ? { perLot: e.target.value } : { levels: withLevels(form, m.key, { sl: e.target.value }).levels })} />
                </label>
                <label className="block min-w-0">
                  <span className={LABEL}>{targetLabel}</span>
                  <input className={FIELD} inputMode="decimal" value={lv.target} data-exits-target={m.key} autoComplete="off"
                    onChange={(e) => set({ levels: withLevels(form, m.key, { target: e.target.value }).levels })} />
                </label>
              </div>
              {m.key === "MTM_INR" && (
                <div className="mt-space-2 flex flex-wrap items-center gap-x-space-3 gap-y-space-1 text-t13">
                  <label className="flex min-h-11 items-center gap-space-2 text-fg">
                    <input type="checkbox" className="h-5 w-5 accent-brand" checked={!!form.perLotOn} data-exits-per-lot
                      onChange={(e) => set(e.target.checked ? { perLotOn: true, perLot: lv.sl && lots ? String(Math.round((Number(lv.sl) / lots) * 100) / 100) : "" }
                        : { perLotOn: false, perLot: "" })} />
                    Stop-loss per lot
                  </label>
                  {perLot && lv.sl && lots != null && (
                    <span className="font-tabular text-fg-muted" data-exits-per-lot-total>
                      × {lots} lot{lots === 1 ? "" : "s"} = <span className="font-semibold text-fg">{formatINR(Number(lv.sl))}</span>
                    </span>
                  )}
                  {perLot && lots == null && <span className="text-fg-muted">Enter the lots to work out the total</span>}
                </div>
              )}
            </fieldset>
          );
        })}
      </div>

      {/* F4: the same option cards as the combined exit sheet (UX-5: no browser-default select). */}
      <div className="space-y-space-1" data-exits-trail={form.trailKind}>
        <OptionCards name="strategy-exit-trail" legend="Trailing (optional)" options={STRATEGY_TRAILS} value={form.trailKind}
          dataAttr="data-exits-trail-kind" onChange={(trailKind) => set({ trailKind, after: "", lock: "", step: "", by: "" })} />
        {askWhich && (
          <OptionCards name="strategy-exit-measure" legend="The trailing moves the stop on" options={which} value={form.measure}
            dataAttr="data-exits-measure" onChange={(measure) => set({ measure })} />
        )}
        {fields.length > 0 && (
          <div className="grid grid-cols-1 gap-space-3 sm:grid-cols-2">
            {fields.map((f) => (
              <label key={f.key} className="block">
                <span className={LABEL}>{f.label}</span>
                <input className={FIELD} inputMode="decimal" value={form[f.key]} onChange={(e) => set({ [f.key]: e.target.value })}
                  data-exits-trail-field={f.key} autoComplete="off" />
              </label>
            ))}
          </div>
        )}
      </div>

      {hasExits(form) && errors.length > 0 && (
        <ul className="space-y-space-1 text-t13 text-fg" role="alert" data-exits-errors>
          {errors.map((r) => (
            <li key={r} className="flex items-start gap-space-1"><TriangleAlert size={14} aria-hidden className="mt-px shrink-0 text-warn" />{r}</li>
          ))}
        </ul>
      )}
      {onSaveDefaults && hasExits(form) && errors.length === 0 && (
        <div className="flex flex-wrap items-center gap-space-2">
          <button type="button" onClick={onSaveDefaults} data-exits-save-defaults
            className="min-h-11 rounded-control border border-border px-space-3 text-t13 font-semibold text-fg hover:bg-surface-2">
            Save as my defaults
          </button>
          {saveNote && <span className="text-t12 text-fg-muted" role="status">{saveNote}</span>}
        </div>
      )}
    </section>
  );
}

/** F3: a sentence with signed profit / loss figures (the shared signed value: + ▲ / − ▼ / 0 grey). */
export function ExitSentenceV2({ parts }: { parts: readonly SentencePart[] }) {
  return (
    <>
      {parts.map((p, i) => (typeof p === "string"
        ? <span key={i}>{p}</span>
        : <Signed key={i} value={p.signed} kind={p.kind} decimals={p.kind === "pct" ? (p.signed % 1 ? 1 : 0) : undefined} />))}
    </>
  );
}
