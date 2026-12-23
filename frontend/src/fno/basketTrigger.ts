/**
 * BSK-TRIG (owner 17 Dec, DECISIONS 17 Dec, docs/design/BSK_TRIG_PLAN.md): "Entry on trigger" - his saved basket waits on
 * an index LTP condition and the server executes it (through the basket's own Place path) when it fires. Pure: no network.
 * - The trigger index and the basket's legs are independent (owner, binding): any index can trigger any legs (e.g. a NIFTY
 *   trigger with SENSEX strikes). The index is never locked to the legs and a mismatch is never warned about or blocked.
 * - BSK-Q1: PAPER only in this build (LIVE opens after his PAPER review, by his words).
 * - BSK-Q2: crosses above / below = a move through the level after the trigger is armed (never at once); greater / less
 *   than = the first fresh tick where it holds, also at once - the form says so before saving.
 * - BSK-Q3: without a fresh tick the trigger waits (the list shows the feed as Delayed).
 */
import type { BasketLegAsk, Product, StrategyExitsAsk } from "./api";
import { INDICES, indexOf, type IndexName } from "../live/indexLtp";
import { formatNumber } from "../ui/format";

export type TriggerKind = "CROSS_ABOVE" | "CROSS_BELOW" | "GT" | "LT";
export type TriggerApproval = "AUTO" | "APPROVAL";
export type TriggerStatus = "ARMED" | "PAUSED" | "TRIGGERED" | "DONE" | "EXPIRED" | "CANCELLED";

export const KIND_WORDS: Record<TriggerKind, string> = {
  CROSS_ABOVE: "Crosses above", CROSS_BELOW: "Crosses below", GT: "Greater than", LT: "Less than",
};
export const KINDS: readonly TriggerKind[] = ["CROSS_ABOVE", "CROSS_BELOW", "GT", "LT"];
export const LIVE_HINT = "Opens after your PAPER review";
export const AT_ONCE_TEXT = "This fires at once: the index already meets this condition.";

export interface TriggerDraft {
  underlying: IndexName | null;
  kind: TriggerKind | null;
  level: string;
  validUntil: string;              // datetime-local, IST as he typed it
  approval: TriggerApproval | null;
}

/** The legs' own index (pre-selects the trigger index; every index stays selectable). */
export function legsUnderlying(legs: readonly Pick<BasketLegAsk, "underlying">[]): string | null {
  const names = [...new Set(legs.map((l) => l.underlying).filter(Boolean))];
  return names.length ? names.join(" + ") : null;
}

type ShapeLeg = Pick<BasketLegAsk, "underlying"> & Partial<Pick<BasketLegAsk, "right" | "side" | "strike">>;

/** BSK-DEF (owner 18 Dec): the condition his strategy starts with - a bear call spread (sell a call, buy a higher call)
 * starts "Crosses above", a bull put spread (sell a put, buy a lower put) "Crosses below"; any other basket starts empty.
 * Only a starting choice: he can pick any condition. Pure. */
export function defaultKind(legs: readonly ShapeLeg[]): TriggerKind | null {
  if (legs.length !== 2) return null;
  const sold = legs.find((l) => l.side === "SELL");
  const bought = legs.find((l) => l.side === "BUY");
  if (!sold || !bought || sold.right !== bought.right || sold.strike == null || bought.strike == null) return null;
  if (sold.right === "CE" && bought.strike > sold.strike) return "CROSS_ABOVE";
  if (sold.right === "PE" && bought.strike < sold.strike) return "CROSS_BELOW";
  return null;
}

/** BSK-DEF: the level box starts at the index's last price (a whole point), for him to raise or lower. Pure. */
export function levelFromLtp(ltp: number | null | undefined): string {
  return ltp != null && Number.isFinite(ltp) && ltp > 0 ? String(Math.round(ltp)) : "";
}

type SettingsLike = { sections: { fields: { key: string; value: unknown; saved: boolean; default?: unknown; default_by?: string | null }[] }[] } | null | undefined;

/** His saved Trade settings value, else the owner's starting value for that field (`default_by: owner`), else null. Pure. */
export function startValueOf(view: SettingsLike, name: string): unknown {
  const f = view?.sections.flatMap((s) => s.fields).find((x) => x.key.endsWith(`.${name}`));
  if (!f) return null;
  return f.saved ? f.value : f.default_by === "owner" ? f.default ?? null : null;
}

/** BSK-DEF (owner 18 + 23 Dec: "Default trigger fire by itself"): the form starts on his own Trade settings > Automation >
 * "When a plan triggers" (Place at once / Ask me first); with none saved, the owner's start (Fire by itself). Pure. */
export function planApprovalOf(view: SettingsLike): TriggerApproval | null {
  const v = startValueOf(view, "plan_trigger_action");
  return v === "AUTO" || v === "APPROVAL" ? v : null;
}

/** BSK-DEF (owner: "Order type NRML"): the basket's starting product when his trading defaults hold none - his Trade
 * settings > Product, else the owner's start (NRML). Pure. */
export function productStartOf(view: SettingsLike): Product | null {
  const v = startValueOf(view, "product");
  return v === "MIS" || v === "NRML" ? v : null;
}

export function emptyDraft(legs: readonly ShapeLeg[], now: number, approval: TriggerApproval | null = null): TriggerDraft {
  const first = legs[0]?.underlying;
  const pre = INDICES.find((i) => i.underlying === first)?.underlying ?? null;
  return { underlying: pre, kind: defaultKind(legs), level: "", validUntil: defaultValidUntil(now), approval };
}

const IST_MS = 330 * 60_000;
const pad = (n: number) => String(n).padStart(2, "0");

/** Today's close (15:30 IST) as datetime-local; after the close, the next weekday's close. */
export function defaultValidUntil(now: number): string {
  const ist = new Date(now + IST_MS);
  let d = new Date(Date.UTC(ist.getUTCFullYear(), ist.getUTCMonth(), ist.getUTCDate()));
  if (ist.getUTCHours() * 60 + ist.getUTCMinutes() >= 15 * 60 + 30) d = new Date(d.getTime() + 86_400_000);
  while (d.getUTCDay() === 0 || d.getUTCDay() === 6) d = new Date(d.getTime() + 86_400_000);
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}T15:30`;
}

/** "2026-11-05T15:30" typed in IST -> an ISO instant. */
export function istInstant(local: string): string {
  return new Date(`${local.length === 16 ? `${local}:00` : local}+05:30`).toISOString();
}

export function levelOf(text: string): number | null {
  const v = Number(text.trim());
  return text.trim() !== "" && Number.isFinite(v) && v > 0 ? v : null;
}

/** Greater / less than that already holds fires at once (BSK-Q2); crosses never fires at once. */
export function firesAtOnce(kind: TriggerKind | null, level: number | null, ltp: number | null | undefined): boolean {
  if (level == null || ltp == null || !(ltp > 0)) return false;
  return (kind === "GT" && ltp > level) || (kind === "LT" && ltp < level);
}

/** What is still Not set before the trigger can be saved (the form's order); empty = can be saved. */
export function triggerMissing(d: TriggerDraft, legCount: number, product: Product | null, now: number): string[] {
  const out: string[] = [];
  if (!legCount) out.push("A leg");
  if (!d.underlying) out.push("Index");
  if (!d.kind) out.push("Condition");
  if (levelOf(d.level) == null) out.push("Level");
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(d.validUntil)) out.push("Valid until");
  else if (Date.parse(istInstant(d.validUntil)) <= now) out.push("Valid until (a time ahead)");
  if (!d.approval) out.push("Fire by itself or ask me first");
  if (!product) out.push("Product");
  return out;
}

/** POST /api/trigger-plans body. The legs go exactly as the Basket panel holds them (any index, whatever the trigger). */
export function triggerRequest(d: TriggerDraft, basket: { name: string; legs: BasketLegAsk[]; product: Product; exits: StrategyExitsAsk | null },
  clientRef: string, armedLtp: number | null = null): Record<string, unknown> {
  return {
    client_ref: clientRef,
    ...armedLtpField(armedLtp),
    underlying: d.underlying,
    condition: { kind: d.kind, level: levelOf(d.level) },
    action: { type: "BASKET", basket_name: basket.name, legs: basket.legs, product: basket.product, exits: basket.exits },
    mode: "PAPER",
    valid_until: istInstant(d.validUntil),
    approval: d.approval,
  };
}

export interface BasketTriggerView {
  id: number; underlying: string; status: TriggerStatus; status_words?: string;
  condition: { kind: TriggerKind; level: number };
  action: { type: "BASKET"; basket_name: string | null; legs?: Pick<BasketLegAsk, "underlying">[] };
  mode: "PAPER" | "LIVE"; armed_side?: string | null; last_price: number | null; distance?: number | null;
  feed_state?: "live" | "delayed" | null; results?: unknown; result_words?: string | null; valid_until: string; approval?: TriggerApproval;
  armed_at?: string | null; triggered_at?: string | null; finished_at?: string | null;
}

/** BSK-HIST (owner 18 Dec): finished triggers (done / cancelled / expired) leave the "Armed triggers" list for the history. */
export const FINISHED: readonly TriggerStatus[] = ["DONE", "CANCELLED", "EXPIRED"];

export function isFinished(v: Pick<BasketTriggerView, "status">): boolean {
  return FINISHED.includes(v.status);
}

/** The IST calendar day ("YYYY-MM-DD") of an instant; "" when there is none. */
export function istDay(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
}

/** When a finished trigger ended: finished, else fired, else armed. */
export function endedAt(v: Pick<BasketTriggerView, "finished_at" | "triggered_at" | "armed_at">): string | null {
  return v.finished_at ?? v.triggered_at ?? v.armed_at ?? null;
}

/** BSK-HIST: his finished triggers whose end falls in the From / To days (IST, both included), latest first. */
export function historyIn(items: readonly BasketTriggerView[], from: string, to: string): BasketTriggerView[] {
  const lo = from && to && from > to ? to : from;
  const hi = from && to && from > to ? from : to;
  return items
    .filter((v) => isFinished(v))
    .filter((v) => { const day = istDay(endedAt(v)); return !!day && (!lo || day >= lo) && (!hi || day <= hi); })
    .sort((a, b) => (endedAt(b) ?? "").localeCompare(endedAt(a) ?? ""));
}

/** "18 Dec, 14:52" in IST. */
export function endedWords(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata" }).format(d);
}

export function indexLabel(underlying: string): string {
  return indexOf(underlying)?.label ?? underlying;
}

const fmt = (n: number) => formatNumber(n, 2, { trim: true });

/** "NIFTY 50 crosses above 25,000 -> Iron fly (SENSEX legs)": the trigger index and the legs' index, both named. */
export function triggerLine(v: Pick<BasketTriggerView, "underlying" | "condition" | "action">): string {
  const legs = legsUnderlying(v.action.legs ?? []);
  const name = v.action.basket_name?.trim() || "Basket";
  return `${indexLabel(v.underlying)} ${KIND_WORDS[v.condition.kind]?.toLowerCase() ?? ""} ${fmt(v.condition.level)} -> ${name}${legs ? ` (${legs} legs)` : ""}`;
}

/** Index price minus the level (signed): up = price above the level. */
export function distanceOf(ltp: number | null | undefined, level: number): number | null {
  return ltp != null && ltp > 0 ? ltp - level : null;
}

/** Colour by meaning: the price above the level is green, below is red. */
export function distanceTone(d: number | null): "up" | "down" | "muted" {
  return d == null || d === 0 ? "muted" : d > 0 ? "up" : "down";
}

/** The status chip's tone (the one chip's rules: "Waiting" brand, needs action warn, information info, else neutral). */
export function statusTone(s: TriggerStatus): "brand" | "warn" | "info" | "neutral" {
  return s === "ARMED" ? "brand" : s === "PAUSED" ? "warn" : s === "TRIGGERED" ? "info" : "neutral";
}

export const STATUS_TEXT: Record<TriggerStatus, string> = {
  ARMED: "Waiting", PAUSED: "Paused", TRIGGERED: "Fired", DONE: "Done", EXPIRED: "Expired", CANCELLED: "Cancelled",
};

/** The actions the list offers in each state (the existing plan routes). */
export function actionsFor(s: TriggerStatus): ("pause" | "resume" | "cancel")[] {
  return s === "ARMED" ? ["pause", "cancel"] : s === "PAUSED" ? ["resume", "cancel"] : [];
}

/** BSK-CHG (owner 18 Dec): "Change" on an armed / paused trigger - his index, condition and level (the basket stays). */
export const CHANGEABLE: readonly TriggerStatus[] = ["ARMED", "PAUSED"];

export interface ChangeDraft { underlying: IndexName | null; kind: TriggerKind | null; level: string }

export function changeDraftOf(v: Pick<BasketTriggerView, "underlying" | "condition">): ChangeDraft {
  return { underlying: indexOf(v.underlying)?.underlying ?? null, kind: v.condition.kind ?? null, level: String(v.condition.level ?? "") };
}

/** What is still Not set before the change can be saved; empty = can be saved. */
export function changeMissing(d: ChangeDraft): string[] {
  const out: string[] = [];
  if (!d.underlying) out.push("Index");
  if (!d.kind) out.push("Condition");
  if (levelOf(d.level) == null) out.push("Level");
  return out;
}

/** PATCH /api/trigger-plans/{id}/trigger body (validity and the basket are kept by the server). */
export function changeRequest(d: ChangeDraft, armedLtp: number | null = null): Record<string, unknown> {
  return { underlying: d.underlying, condition: { kind: d.kind, level: levelOf(d.level) }, ...armedLtpField(armedLtp) };
}

/** BSK-CROSS: the index price his screen shows as he arms - the server keeps only the side of his level it stood on, so a
 * gap in the live feed never loses a cross (the trigger still fires only on a fresh live tick). Not sent without one. Pure. */
export function armedLtpField(ltp: number | null | undefined): { armed_ltp?: number } {
  return ltp != null && Number.isFinite(ltp) && ltp > 0 ? { armed_ltp: ltp } : {};
}
