import { request } from "../api/client";
import { formatNumber } from "../ui/format";

/**
 * AMW-BOT B6: the data of the AMW A1 bot page (`/deployments/amw-a1`, v2 only) - one read (`GET /api/amw-a1-bot`) and one
 * write (`PUT /api/amw-a1-bot/settings`, the organisation's owner). The server decides everything: who may see and change
 * it, what is allowed, and whether LIVE is refused. Nothing is filled in here: a field left empty is "Not set", so the bot
 * uses his Trade settings, or records "Needs your setting". Nothing here places, changes or exits an order.
 */

export { AMW_BOT_ADDRESS, AMW_BOT_FLAG } from "./address";

export type BotState = "on" | "off" | "waiting" | "no_engine" | "unavailable";
export type Outcome = "entered" | "not_entered" | "proposed" | "no_entry" | "late" | "off";

export interface BotSettings {
  on: boolean;
  mode: "PAPER" | "LIVE";
  instrument: "FUTURE" | "OPTION" | "STRUCTURE" | null;
  lots: number | null;
  expiry_rule: string | null;
  option_position: string | null;
  strike_rule: string | null;
  strike_offset: number | null;
  premium_stop_pct: number | null;
  /** OPT-FIT P4: an option structure also closes at the reading's invalidation / first projection (off by default). */
  chart_exit: boolean;
}

export interface BotSignal {
  id: number;
  symbol: string;
  side: "buyer" | "seller" | null;
  timeframe: string | null;
  bar_end: string | null;
  text: string | null;
  status: Outcome | null;
  reason: string | null;
  handled_at: string | null;
  mode: "PAPER" | "LIVE" | null;
}

export interface BotTrade {
  id: number;
  mode: string;
  symbol: string;
  direction: string;
  entry_time: string;
  entry_price: number;
  quantity: number;
  exit_time: string | null;
  exit_price: number | null;
  exit_reason: string | null;
  pnl: number | null;
  instrument_kind: string;
  lot_size: number | null;
  expiry: string | null;
  option_position: string | null;
  underlying_symbol: string | null;
}

export type Choice = [value: string, label: string];

export interface BotPage {
  available: boolean;
  status: {
    state: BotState;
    reason: string | null;
    flag_on: boolean;
    bot_on: boolean | null;
    engine_installed: boolean;
    symbols: string[];
    needs: string[];
  };
  settings: BotSettings;
  choices: Record<"mode" | "instrument" | "expiry_rule" | "option_position" | "strike_rule", Choice[]>;
  can_edit: boolean;
  live_refusal: string | null;
  signals: BotSignal[];
  trades: BotTrade[];
}

/** The vision bot's own auto-trade settings (owner only; AT-Q6). Vision mode LIVE needs a fresh authenticator check. */
export type VisionMode = "PAPER" | "LIVE";
export type ExitPlan = "T1_HALF" | "T2_FULL";
export type VisionAuto = {
  on: boolean; mode: VisionMode; credit_slippage_pct: number; expiry_cutoff: string; exit_on_void: boolean;
  premium_stop_pct: number | null; premium_target_pct: number | null; exit_plan: ExitPlan; profit_cap_pct: number;
};
export type VisionAutoCard =
  | { available: false; reason: string }
  | { available: true; settings: VisionAuto; rule: string; account_live_on: boolean; can_edit: boolean };

export type VisionForm = {
  on: boolean; mode: VisionMode; credit_slippage_pct: string; expiry_cutoff: string; exit_on_void: boolean;
  premium_stop_pct: string; premium_target_pct: string; exit_plan: ExitPlan; profit_cap_pct: string;
};

export function visionFormOf(s: VisionAuto): VisionForm {
  return { on: s.on, mode: s.mode, credit_slippage_pct: String(s.credit_slippage_pct), expiry_cutoff: s.expiry_cutoff,
    exit_on_void: s.exit_on_void, premium_stop_pct: s.premium_stop_pct == null ? "" : String(s.premium_stop_pct),
    premium_target_pct: s.premium_target_pct == null ? "" : String(s.premium_target_pct), exit_plan: s.exit_plan,
    profit_cap_pct: String(s.profit_cap_pct) };
}

/** Only the changed values; a number field is sent as typed (the server checks it), an empty premium field = off. */
export function visionChanges(form: VisionForm, s: VisionAuto): Record<string, unknown> {
  const base = visionFormOf(s);
  const out: Record<string, unknown> = {};
  (Object.keys(form) as (keyof VisionForm)[]).forEach((k) => {
    if (form[k] === base[k]) return;
    const v = form[k];
    out[k] = typeof v === "string" && k !== "expiry_cutoff" && k !== "mode" && k !== "exit_plan" ? (v.trim() === "" ? null : v.trim()) : v;
  });
  return out;
}

/** AMW-CC (order 15): which analysis engine answers the vision reads (owner only). */
export type VisionBackend = "claude_code" | "api" | "engine";
export type VisionEngine = {
  vision_backend: VisionBackend; cc_model: string; cc_max_turns: number; cc_time_limit_min: number; cc_keep_days: number;
  preopen_gap_points: number;
};
export type VisionEngineCard =
  | { available: false; reason: string }
  | { available: true; settings: VisionEngine; can_edit: boolean };
export type VisionEngineForm = {
  vision_backend: VisionBackend; cc_model: string; cc_max_turns: string; cc_time_limit_min: string; cc_keep_days: string;
  preopen_gap_points: string;
};

export function engineFormOf(s: VisionEngine): VisionEngineForm {
  return { vision_backend: s.vision_backend, cc_model: s.cc_model, cc_max_turns: String(s.cc_max_turns),
    cc_time_limit_min: String(s.cc_time_limit_min), cc_keep_days: String(s.cc_keep_days),
    preopen_gap_points: String(s.preopen_gap_points ?? 0) };
}

/** Only the changed values; numbers are sent as typed (the server checks them). */
export function engineChanges(form: VisionEngineForm, s: VisionEngine): Record<string, unknown> {
  const base = engineFormOf(s);
  const out: Record<string, unknown> = {};
  (Object.keys(form) as (keyof VisionEngineForm)[]).forEach((k) => {
    if (form[k].trim() !== base[k]) out[k] = form[k].trim();
  });
  return out;
}

export const amwBotApi = {
  read: () => request<BotPage>("/amw-a1-bot"),
  visionAuto: () => request<VisionAutoCard>("/amw-a1-bot/vision-auto"),
  saveVisionAuto: (values: Record<string, unknown>) =>
    request<VisionAutoCard>("/amw-a1-bot/vision-auto", { method: "PUT", body: JSON.stringify({ values }) }),
  visionEngine: () => request<VisionEngineCard>("/amw-a1-bot/vision-engine"),
  saveVisionEngine: (values: Record<string, unknown>) =>
    request<VisionEngineCard>("/amw-a1-bot/vision-engine", { method: "PUT", body: JSON.stringify({ values }) }),
  save: (values: Partial<BotSettings>) =>
    request<BotPage>("/amw-a1-bot/settings", { method: "PUT", body: JSON.stringify({ values }) }),
};

// --- words ---------------------------------------------------------------------------------------------------------------

export type Tone = "up" | "down" | "warn" | "neutral" | "brand";

export const STATE_WORD: Record<BotState, { word: string; tone: Tone }> = {
  on: { word: "On", tone: "up" },
  off: { word: "Off", tone: "neutral" },
  waiting: { word: "Starting", tone: "brand" },
  no_engine: { word: "Not available", tone: "warn" },
  unavailable: { word: "Not open", tone: "neutral" },
};

/** The bot's outcome on one signal, in plain words (never buy / sell / target / stop wording). */
export const OUTCOME_WORD: Record<Outcome, { word: string; tone: Tone }> = {
  entered: { word: "Entered", tone: "up" },
  not_entered: { word: "Not entered", tone: "warn" },
  proposed: { word: "Waiting for your approval", tone: "brand" },
  no_entry: { word: "No entry", tone: "neutral" },
  late: { word: "Too late", tone: "neutral" },
  off: { word: "Bot off", tone: "neutral" },
};

export function outcomeWord(status: Outcome | null): { word: string; tone: Tone } {
  return status ? OUTCOME_WORD[status] ?? { word: "No entry", tone: "neutral" } : { word: "Being handled", tone: "neutral" };
}

/** The area side of a signal: the method's structure words (buyer / seller area), green / red by meaning. */
export function sideWord(side: BotSignal["side"]): { word: string; tone: Tone } | null {
  if (side === "buyer") return { word: "Buyer area", tone: "up" };
  if (side === "seller") return { word: "Seller area", tone: "down" };
  return null;
}

export const NEEDS_PREFIX = "Needs your setting: ";

/** "Needs your setting: X (where)" -> "X (where)"; any other line as it is. */
/** A need the bot page itself sets (the bot's own words name "AMW A1 bot settings"); the rest are his Trade settings. */
export const BOT_SETTINGS_MARK = "(AMW A1 bot settings)";
export function isBotSetting(line: string): boolean {
  return line.includes(BOT_SETTINGS_MARK);
}

export function needsLabel(line: string): string {
  return line.startsWith(NEEDS_PREFIX) ? line.slice(NEEDS_PREFIX.length) : line;
}

// --- the form ------------------------------------------------------------------------------------------------------------

/** The form's text values: "" = Not set. */
export interface FormValues {
  on: boolean;
  mode: "PAPER" | "LIVE";
  instrument: string;
  lots: string;
  expiry_rule: string;
  option_position: string;
  strike_rule: string;
  strike_offset: string;
  premium_stop_pct: string;
  chart_exit: boolean;
}

export function formOf(s: BotSettings): FormValues {
  const t = (v: string | number | null) => (v === null || v === undefined ? "" : String(v));
  return {
    on: s.on, mode: s.mode, instrument: t(s.instrument), lots: t(s.lots), expiry_rule: t(s.expiry_rule),
    option_position: t(s.option_position), strike_rule: t(s.strike_rule), strike_offset: t(s.strike_offset),
    premium_stop_pct: t(s.premium_stop_pct), chart_exit: s.chart_exit === true,
  };
}

export type FieldErrors = Partial<Record<keyof FormValues, string>>;

const WHOLE = /^\d+$/;
const NUMBER = /^\d+(?:\.\d+)?$/;

/** The values to send (only the changed ones; "" -> null = Not set) and the field problems (the server checks again). */
export function changes(form: FormValues, saved: BotSettings): { values: Partial<BotSettings>; errors: FieldErrors } {
  const errors: FieldErrors = {};
  const values: Record<string, unknown> = {};
  const num = (key: "lots" | "strike_offset" | "premium_stop_pct", ok: (n: number) => boolean, message: string, pattern: RegExp) => {
    const raw = form[key].trim();
    if (raw === "") return null;
    const n = Number(raw);
    if (!pattern.test(raw) || !ok(n)) { errors[key] = message; return undefined; }
    return n;
  };
  const next: Record<string, unknown> = {
    on: form.on, mode: form.mode,
    instrument: form.instrument || null, expiry_rule: form.expiry_rule || null, option_position: form.option_position || null,
    strike_rule: form.strike_rule || null,
    lots: num("lots", (n) => n >= 1, "A whole number of 1 or more.", WHOLE),
    strike_offset: num("strike_offset", (n) => n >= 0, "A whole number of 0 or more.", WHOLE),
    premium_stop_pct: num("premium_stop_pct", (n) => n > 0 && n < 100, "A percent above 0 and below 100.", NUMBER),
    chart_exit: form.chart_exit,
  };
  for (const [k, v] of Object.entries(next)) {
    if (v === undefined) continue;
    if (v !== (saved as unknown as Record<string, unknown>)[k]) values[k] = v;
  }
  return { values: values as Partial<BotSettings>, errors };
}

/** The option fields only matter for an option; they stay stored (and editable) either way. */
export function showsOptionFields(form: FormValues): boolean {
  return form.instrument === "OPTION";
}

/** OPT-FIT P4: the reading's-levels exit only matters for an option structure. */
export function showsStructureFields(form: FormValues): boolean {
  return form.instrument === "STRUCTURE";
}

/** The trade's size in lots when its lot size is known, else its quantity. */
export function lotsText(t: BotTrade): string {
  if (t.lot_size && t.lot_size > 0) {
    const lots = t.quantity / t.lot_size;
    return `${formatNumber(lots, 2, { trim: true })} lot${lots === 1 ? "" : "s"}`;
  }
  return `${formatNumber(t.quantity, 0)} qty`;
}
