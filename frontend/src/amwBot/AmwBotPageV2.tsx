import { ArrowLeft, Bot, ListChecks, SlidersHorizontal, Zap } from "lucide-react";
import { useCallback, useEffect, useId, useState, type ReactNode } from "react";
import { errorSentence } from "../api/errors";
import { Button } from "../components/primitives/Button";
import { CARD, LINK_SECONDARY, LoadFailedV2, LoadingRowsV2 } from "../dashboard/CardV2";
import { InPlaceLink } from "../inplace/InPlaceLink";
import { SETTINGS_PATH } from "../settings/paths";
import { PageTitleV2 } from "../trading/PartsV2";
import { Chip } from "../ui/Chip";
import { Combobox, type ComboOption } from "../ui/Combobox";
import { Details } from "../ui/Details";
import { formatDateTimeIST, formatPrice } from "../ui/format";
import { LiveBadge, PaperBadge } from "../ui/PaperBadge";
import { Signed } from "../ui/Signed";
import {
  STATE_WORD, amwBotApi, changes, formOf, isBotSetting, lotsText, needsLabel, outcomeWord, showsOptionFields, showsStructureFields, sideWord,
  type BotPage, type BotSignal, type BotTrade, type Choice, type FieldErrors, type FormValues,
} from "./model";
import VisionAutoCardV2 from "./VisionAutoCardV2";

/**
 * AMW-BOT B6: the AMW A1 bot page (`/deployments/amw-a1`, v2 only), in the Trading bot area. Numbers first:
 * - Status: on / off, Paper / Live, the engine installed or not, his symbols, and what his own settings still lack;
 * - His bot settings (the organisation's owner saves them; the server checks every value and refuses Live while it is
 *   not open). Nothing is filled in: an empty field is "Not set" and the bot uses his Trade settings;
 * - The bot's recent signals with what it did (its own structure words; the why behind Details);
 * - Its paper positions and trades (exits stay on My trades - never blocked).
 */

const BTN = "px-space-4";
const FIELD = "h-11 w-full rounded-control border border-border bg-surface-2 px-space-3 text-t14 text-fg tabular-nums focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand disabled:opacity-60 md:h-9";
const TRADING_BOT = "/deployments";
const MY_TRADES = "/positions";

function Card({ title, icon, children, testId, action }: { title: ReactNode; icon?: ReactNode; children: ReactNode; testId: string; action?: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} data-card={testId} className={`${CARD} min-w-0 p-space-4 md:p-space-5`}>
      <div className="flex flex-wrap items-center justify-between gap-space-2">
        <h2 id={id} className="flex items-center gap-space-2 text-t15 font-semibold text-fg">{icon}{title}</h2>
        {action}
      </div>
      <div className="mt-space-3">{children}</div>
    </section>
  );
}

function Stat({ label, children, testId }: { label: string; children: ReactNode; testId?: string }) {
  return (
    <div className="min-w-0 rounded-control bg-surface-2 px-space-3 py-space-2" data-stat={testId}>
      <p className="text-t12 text-fg-muted">{label}</p>
      <div className="mt-space-1 text-t15 font-semibold text-fg">{children}</div>
    </div>
  );
}

// --- status ------------------------------------------------------------------------------------------------------------------

export function StatusCard({ page }: { page: BotPage }) {
  const { status, settings } = page;
  const state = STATE_WORD[status.state];
  return (
    <Card title="Status" icon={<Bot size={18} aria-hidden />} testId="amw-status">
      <div className="grid grid-cols-2 gap-space-2 md:grid-cols-4">
        <Stat label="Bot" testId="state"><Chip tone={state.tone} variant="meaning">{state.word}</Chip></Stat>
        <Stat label="Mode" testId="mode">{settings.mode === "LIVE" ? <LiveBadge /> : <PaperBadge />}</Stat>
        <Stat label="Bot software" testId="engine">
          <span className={status.engine_installed ? "text-fg" : "text-warn"}>{status.engine_installed ? "Installed" : "Not installed"}</span>
        </Stat>
        <Stat label="Symbols" testId="symbols"><span className="break-words">{status.symbols.length ? status.symbols.join(", ") : "–"}</span></Stat>
      </div>
      {status.reason && <p className="mt-space-3 text-t14 text-fg" data-status-reason>{status.reason}</p>}
      {status.needs.length > 0 && (
        <div className="mt-space-3 rounded-control border border-warn/40 bg-warn-tint p-space-3" data-needs>
          <p className="text-t13 font-semibold text-warn">Needs your setting</p>
          <ul className="mt-space-1 list-disc space-y-space-1 pl-space-4 text-t13 text-fg">
            {status.needs.map((n) => <li key={n}>{needsLabel(n)}</li>)}
          </ul>
          {/* A bot setting is set on this page (the form below); any other need is one of his Trade settings. */}
          <div className="mt-space-2 flex flex-wrap gap-x-space-4 gap-y-space-1">
            {status.needs.some(isBotSetting) && (
              <button type="button" data-needs-here className="text-t13 font-medium text-brand underline-offset-2 hover:underline"
                onClick={() => document.querySelector("[data-card='amw-settings']")?.scrollIntoView({ behavior: "smooth", block: "start" })}>
                Set it below
              </button>
            )}
            {status.needs.some((n) => !isBotSetting(n)) && (
              <InPlaceLink to={SETTINGS_PATH["trade-settings"]} className="inline-block text-t13 font-medium text-brand underline-offset-2 hover:underline">
                Open Trade settings
              </InPlaceLink>
            )}
          </div>
        </div>
      )}
      <Details id="amw-bot.status">
        <ul className="list-disc space-y-space-1 pl-space-4 text-t13 text-fg-muted">
          <li>The bot reads its symbols when a bar closes and handles each new signal once.</li>
          <li>What it trades comes only from your settings here, else your Trade settings. Nothing is chosen for you.</li>
          <li>Entries are paper until Live is open for you. Exits always run, on My trades.</li>
        </ul>
      </Details>
    </Card>
  );
}

// --- settings ------------------------------------------------------------------------------------------------------------------

function Toggle({ on, label, onChange, disabled }: { on: boolean; label: string; onChange: (on: boolean) => void; disabled?: boolean }) {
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

function Field({ id, label, hint, error, children }: { id: string; label: string; hint?: string; error?: string; children: ReactNode }) {
  return (
    <div className="min-w-0" data-field={id}>
      <label htmlFor={`amw-${id}`} className="text-t13 font-medium text-fg">{label}</label>
      <div className="mt-space-1">{children}</div>
      {(error || hint) && <p id={`amw-${id}-hint`} className={`mt-space-1 text-t12 ${error ? "text-warn" : "text-fg-muted"}`}>{error ?? hint}</p>}
    </div>
  );
}

/** A choice field on the shared picker; the first row ("" ) is "use my Trade settings" / "choose", never a pre-chosen value. */
function Pick({ id, label, value, choices, onChange, disabled, empty, error }: {
  id: string; label: string; value: string; choices: Choice[]; onChange: (v: string) => void; disabled: boolean; empty: string; error?: string;
}) {
  const options: ComboOption[] = [{ value: "", label: empty }, ...choices.map(([v, l]) => ({ value: v, label: l }))];
  return (
    <Combobox id={`amw-${id}`} label={label} value={value} options={options} onChange={onChange} disabled={disabled}
      invalid={!!error} describedBy={`amw-${id}-hint`} dataAttrs={{ "data-pick": id }} />
  );
}

function NumberInput({ id, value, onChange, disabled, error, placeholder }: {
  id: string; value: string; onChange: (v: string) => void; disabled: boolean; error?: string; placeholder: string;
}) {
  return (
    <input id={`amw-${id}`} inputMode="decimal" value={value} disabled={disabled} placeholder={placeholder}
      aria-invalid={!!error} aria-describedby={`amw-${id}-hint`} onChange={(e) => onChange(e.target.value)} className={FIELD} />
  );
}

export function SettingsForm({ page, onSaved }: { page: BotPage; onSaved: (p: BotPage) => void }) {
  const [form, setForm] = useState<FormValues>(() => formOf(page.settings));
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [serverError, setServerError] = useState<FieldErrors>({});
  useEffect(() => { setForm(formOf(page.settings)); }, [page.settings]);
  const { values, errors } = changes(form, page.settings);
  const allErrors = { ...serverError, ...errors };
  const count = Object.keys(values).length;
  const locked = !page.can_edit;
  const set = <K extends keyof FormValues>(k: K, v: FormValues[K]) => { setForm((f) => ({ ...f, [k]: v })); setNote(null); setServerError({}); };

  async function save() {
    setBusy(true); setNote(null);
    try {
      onSaved(await amwBotApi.save(values));
      setNote("Saved.");
    } catch (e) {
      const field = (e as { body?: string }).body ? fieldOf((e as { body: string }).body) : null;
      if (field) setServerError({ [field]: errorSentence(e) });
      else setNote(errorSentence(e));
    } finally { setBusy(false); }
  }

  const fromTrade = "From my Trade settings";
  return (
    <Card title="My bot settings" icon={<SlidersHorizontal size={18} aria-hidden />} testId="amw-settings">
      {locked && <p className="mb-space-3 text-t13 text-fg-muted" data-locked>Only your organisation's owner can change these.</p>}
      <div className="flex flex-wrap items-center justify-between gap-space-2 border-b border-subtle pb-space-3">
        <div className="min-w-0">
          <p className="text-t14 text-fg">Bot on</p>
          <p className="text-t13 text-fg-muted">Off: its signals are not read and nothing is entered.</p>
        </div>
        <Toggle on={form.on} label="Bot on" disabled={locked || busy} onChange={(v) => set("on", v)} />
      </div>
      <div className="mt-space-3" role="radiogroup" aria-label="Mode" data-field="mode">
        <p className="text-t13 font-medium text-fg">Mode</p>
        <div className="mt-space-1 flex flex-wrap gap-space-2">
          {page.choices.mode.map(([v, label]) => {
            const refused = v === "LIVE" && !!page.live_refusal;
            const chosen = form.mode === v;
            return (
              <button key={v} type="button" role="radio" aria-checked={chosen} disabled={locked || busy || (refused && !chosen)}
                onClick={() => set("mode", v as FormValues["mode"])}
                className={`min-h-11 rounded-control border px-space-4 text-t14 font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand disabled:opacity-50 md:min-h-9 ${chosen ? "border-brand bg-brand/10 text-brand" : "border-border bg-surface-1 text-fg"}`}>
                {label}
              </button>
            );
          })}
        </div>
        {page.live_refusal && <p className="mt-space-1 text-t12 text-fg-muted" data-live-refusal>{page.live_refusal}</p>}
        {allErrors.mode && <p className="mt-space-1 text-t12 text-warn">{allErrors.mode}</p>}
      </div>
      <div className="mt-space-3 grid gap-space-3 sm:grid-cols-2">
        <Field id="instrument" label="Instrument" hint="Future, option or an option structure." error={allErrors.instrument}>
          <Pick id="instrument" label="Instrument" value={form.instrument} choices={page.choices.instrument} disabled={locked || busy}
            onChange={(v) => set("instrument", v)} empty="Choose" error={allErrors.instrument} />
        </Field>
        <Field id="lots" label="Lots" hint="Empty: your Position size." error={allErrors.lots}>
          <NumberInput id="lots" value={form.lots} disabled={locked || busy} error={allErrors.lots} placeholder="From Position size"
            onChange={(v) => set("lots", v)} />
        </Field>
        <Field id="expiry_rule" label="Expiry" error={allErrors.expiry_rule}>
          <Pick id="expiry_rule" label="Expiry" value={form.expiry_rule} choices={page.choices.expiry_rule} disabled={locked || busy}
            onChange={(v) => set("expiry_rule", v)} empty={fromTrade} error={allErrors.expiry_rule} />
        </Field>
        {showsOptionFields(form) && (
          <>
            <Field id="option_position" label="Option side" error={allErrors.option_position}>
              <Pick id="option_position" label="Option side" value={form.option_position} choices={page.choices.option_position}
                disabled={locked || busy} onChange={(v) => set("option_position", v)} empty={fromTrade} error={allErrors.option_position} />
            </Field>
            <Field id="strike_rule" label="Strike" error={allErrors.strike_rule}>
              <Pick id="strike_rule" label="Strike" value={form.strike_rule} choices={page.choices.strike_rule} disabled={locked || busy}
                onChange={(v) => set("strike_rule", v)} empty={fromTrade} error={allErrors.strike_rule} />
            </Field>
            <Field id="strike_offset" label="Strikes away from ATM" hint="For in or out of the money." error={allErrors.strike_offset}>
              <NumberInput id="strike_offset" value={form.strike_offset} disabled={locked || busy} error={allErrors.strike_offset}
                placeholder={fromTrade} onChange={(v) => set("strike_offset", v)} />
            </Field>
            <Field id="premium_stop_pct" label="Premium stop (%)" hint="Empty: none." error={allErrors.premium_stop_pct}>
              <NumberInput id="premium_stop_pct" value={form.premium_stop_pct} disabled={locked || busy} error={allErrors.premium_stop_pct}
                placeholder="Empty" onChange={(v) => set("premium_stop_pct", v)} />
            </Field>
          </>
        )}
      </div>
      {showsStructureFields(form) && (
        <div className="mt-space-3 flex flex-wrap items-center justify-between gap-space-2 border-t border-subtle pt-space-3" data-field="chart_exit">
          <div className="min-w-0">
            <p className="text-t14 text-fg">Exit at the reading&apos;s levels</p>
            <p className="text-t13 text-fg-muted">Invalidation or first projection. Off: your exits only.</p>
          </div>
          <Toggle on={form.chart_exit} label="Exit at the reading's levels" disabled={locked || busy} onChange={(v) => set("chart_exit", v)} />
        </div>
      )}
      {!locked && (
        <div className="mt-space-4 flex flex-wrap items-center gap-space-3">
          <Button size="v2" variant="primary" className={BTN} loading={busy} disabled={count === 0 || Object.keys(errors).length > 0}
            onClick={() => void save()}>
            {count ? `Save (${count})` : "Save"}
          </Button>
          {note && <p role="status" className="text-t13 text-fg-muted">{note}</p>}
        </div>
      )}
      <Details id="amw-bot.settings">
        <ul className="list-disc space-y-space-1 pl-space-4 text-t13 text-fg-muted">
          <li>Every empty field uses your Trade settings. While a needed one is not set anywhere, the signal is shown and no entry is made.</li>
          <li>The stop level on the bot's order is the signal's own invalidation. No target is added.</li>
          <li>Approval and New entries follow your Trade settings › Automation.</li>
        </ul>
      </Details>
    </Card>
  );
}

function fieldOf(body: string): keyof FormValues | null {
  try {
    const f = (JSON.parse(body) as { detail?: { field?: string } }).detail?.field;
    return f ? (f as keyof FormValues) : null;
  } catch { return null; }
}

// --- signals ------------------------------------------------------------------------------------------------------------------

export function SignalRow({ s }: { s: BotSignal }) {
  const side = sideWord(s.side);
  const outcome = outcomeWord(s.status);
  return (
    <li className="min-w-0 border-b border-subtle py-space-3 last:border-b-0" data-signal={s.status ?? "pending"}>
      <div className="flex items-start gap-space-2">
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-space-2 gap-y-space-1">
          <span className="text-t14 font-semibold text-fg">{s.symbol}</span>
          {side && <Chip tone={side.tone} variant="meaning">{side.word}</Chip>}
        </div>
        <span className="shrink-0"><Chip tone={outcome.tone} variant="meaning">{outcome.word}</Chip></span>
      </div>
      <p className="mt-space-1 text-t12 text-fg-muted tabular-nums">
        {s.timeframe ? `${s.timeframe} · ` : ""}{s.bar_end ? formatDateTimeIST(s.bar_end) : "–"}{s.mode ? ` · ${s.mode === "LIVE" ? "Live" : "Paper"}` : ""}
      </p>
      {s.text && <p className="mt-space-1 break-words text-t13 text-fg" data-signal-text>{s.text}</p>}
      {s.reason && (
        <Details id={`amw-bot.signal.${s.id}`} label="Why" className="mt-space-1">
          <p className="break-words text-t13 text-fg-muted" data-signal-reason>{s.reason}</p>
        </Details>
      )}
    </li>
  );
}

export function SignalsCard({ signals }: { signals: BotSignal[] }) {
  return (
    <Card title="Recent signals" icon={<Zap size={18} aria-hidden />} testId="amw-signals"
      action={<span className="text-t13 text-fg-muted tabular-nums">{signals.length}</span>}>
      {signals.length === 0
        ? <p className="text-t13 text-fg-muted" data-empty>No signal yet.</p>
        : <ul className="-my-space-3">{signals.map((s) => <SignalRow key={s.id} s={s} />)}</ul>}
    </Card>
  );
}

// --- trades ------------------------------------------------------------------------------------------------------------------

export function TradeRow({ t }: { t: BotTrade }) {
  const open = !t.exit_time;
  return (
    <li className="min-w-0 border-b border-subtle py-space-3 last:border-b-0" data-trade={open ? "open" : "closed"}>
      <div className="flex items-start gap-space-2">
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-space-2 gap-y-space-1">
          <span className="min-w-0 break-all text-t14 font-semibold text-fg">{t.symbol}</span>
          {t.mode === "LIVE" ? <LiveBadge /> : <PaperBadge />}
          <Chip tone={open ? "brand" : "neutral"} variant="meaning">{open ? "Open" : "Closed"}</Chip>
        </div>
        <span className="shrink-0 text-t14 font-semibold tabular-nums">
          {t.pnl === null ? <span className="text-fg-muted">–</span> : <Signed value={t.pnl} kind="money" />}
        </span>
      </div>
      <p className="mt-space-1 text-t12 text-fg-muted tabular-nums">
        {lotsText(t)} · in {formatPrice(t.entry_price)} · {formatDateTimeIST(t.entry_time)}
        {t.exit_time ? ` · out ${formatPrice(t.exit_price)} · ${formatDateTimeIST(t.exit_time)}` : ""}
      </p>
    </li>
  );
}

export function TradesCard({ trades }: { trades: BotTrade[] }) {
  const open = trades.filter((t) => !t.exit_time).length;
  return (
    <Card title="Its paper trades" icon={<ListChecks size={18} aria-hidden />} testId="amw-trades"
      action={<InPlaceLink to={MY_TRADES} className={LINK_SECONDARY}>Open My trades</InPlaceLink>}>
      <div className="mb-space-2 flex gap-space-3 text-t13 text-fg-muted tabular-nums">
        <span>Open <span className="font-semibold text-fg">{open}</span></span>
        <span>Closed <span className="font-semibold text-fg">{trades.length - open}</span></span>
      </div>
      {trades.length === 0
        ? <p className="text-t13 text-fg-muted" data-empty>No trade yet.</p>
        : <ul className="-my-space-3">{trades.map((t) => <TradeRow key={t.id} t={t} />)}</ul>}
      <Details id="amw-bot.trades">
        <p className="text-t13 text-fg-muted">Exits run on My trades, as for every position - the bot never blocks one.</p>
      </Details>
    </Card>
  );
}

// --- the page ------------------------------------------------------------------------------------------------------------------

export function AmwBotBody({ page, failed, onSaved }: { page: BotPage | null; failed: boolean; onSaved: (p: BotPage) => void }) {
  if (failed && !page) return <Card title="AMW A1 bot" testId="amw-failed"><LoadFailedV2 what="the AMW A1 bot" /></Card>;
  if (!page) return <Card title="AMW A1 bot" testId="amw-loading"><LoadingRowsV2 rows={3} /></Card>;
  if (!page.available) return <StatusCard page={page} />;
  return (
    <div className="space-y-space-4">
      <StatusCard page={page} />
      <div className="grid gap-space-4 lg:grid-cols-2">
        <SettingsForm page={page} onSaved={onSaved} />
        <SignalsCard signals={page.signals} />
      </div>
      <TradesCard trades={page.trades} />
      <VisionAutoCardV2 />
    </div>
  );
}

export default function AmwBotPageV2() {
  const [page, setPage] = useState<BotPage | null>(null);
  const [failed, setFailed] = useState(false);
  const load = useCallback(() => {
    amwBotApi.read().then((p) => { setPage(p); setFailed(false); }, () => setFailed(true));
  }, []);
  useEffect(() => { load(); }, [load]);
  return (
    <div className="mx-auto w-full max-w-[1040px] space-y-space-4" data-page="amw-bot">
      <InPlaceLink to={TRADING_BOT} className="inline-flex min-h-11 items-center gap-space-1 text-t13 font-medium text-fg-muted hover:text-fg md:min-h-9">
        <ArrowLeft size={16} aria-hidden /> Trading bot
      </InPlaceLink>
      <PageTitleV2 title="AMW A1 bot" subtitle="Its signals, your settings, its paper trades." />
      <AmwBotBody page={page} failed={failed} onSaved={setPage} />
    </div>
  );
}
