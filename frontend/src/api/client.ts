import type { PaperReportCard } from "../paperbot/reportCard";
import { readAllPages, readNewest, tradesPageQuery, type DayRange } from "./tradesPaging";
import type { OiAlertLogResponse, OiBannerResponse, OiHistoryResponse, OiSettingsResponse, OiStrikesResponse } from "../oi/types";
import type {
  DataRequest,
  MultiViewAnalysis,
  StrategistResult,
  StrategistRequestParsed,
  MarketStudy,
  CoachReview,
  CopilotReply,
  DailyBrief,
  GuideAnswer,
  GuideConcept,
  MarketMemory,
  InterviewPlan,
  InterviewStart,
  ContractPreview,
  ContractRules,
  ContractNoteIngest,
  ContractNoteSummary,
  AdminOverview,
  AdminPlan,
  AdminTenantDetail,
  AdminTenantSummary,
  AlertChannel,
  AlertWebhookCreated,
  AlertWebhookList,
  PhoneDevice,
  PhoneDevices,
  AlertChannelUpsert,
  AlertDelivery,
  TelegramInboundStatus,
  MarketThesis,
  ThesisHistory,
  AnalyticsSummary,
  AuditLogEntry,
  BacktestBarsResponse,
  BacktestResult,
  BrokerCredentialsInput,
  BrokerSpecsReadonly,
  BrokerTokenInfo,
  UpstoxRedirectInfo,
  ChartRunResponse,
  Deployment,
  DeploymentCreateRequest,
  SuggestedExits,
  ContractSpec,
  CustomStrategyConfig,
  CustomStrategyResponse,
  EnrichedSignal,
  InviteInfo,
  LoginEvent,
  ExitNowResponse,
  PaperAccount,
  PaperLadder,
  ExperienceStatus,
  RuinCalc,
  ExposureView,
  ContextPanel,
  ExpectedMove,
  WhatIfResult,
  WhatIfSubject,
  PaperRiskStatus,
  RiskByDefaultSettings,
  TicketPlan,
  TicketView,
  TradePlanView,
  MarkPriceResponse,
  MarketStructureResult,
  MfaStatus,
  NewsEvent,
  NewsEventCategory,
  NewsEventResponse,
  NotificationEntry,
  OHLCVBar,
  OptionChain,
  OptionChainAnalysis,
  ParseStrategyResult,
  PlatformAuditLog,
  RiskConfig,
  ScannerRequest,
  ScannerResult,
  ScanPlan,
  ScanRead,
  CandleSourcesResponse,
  DataTierResponse,
  MarketHoliday,
  OptionChainsResponse,
  ReadinessChecklist,
  CandlesResponse,
  LtpResponse,
  FactorTable,
  QuantExposure,
  QuantRisk,
  QuantSymbolInput,
  SessionInfo,
  WebhookTokenResponse,
  SRZone,
  Signal,
  SignalHistoryEntry,
  StoredBrokerInfo,
  StrategyInfo,
  TeamInvite,
  TeamMember,
  TenantInfo,
  TokenResponse,
  TradeRecord,
  TradeFillCounts,
  UserResponse,
  WorkerStatus,
  BacktestRunSummary,
  BrokerAccount,
  MultiAccountRegistry,
  MultiAccountRow,
  ExitRules,
  MonteCarloResult,
  WalkForwardResult,
  PositionGreeks,
  RiskEvent,
  RiskLimit,
  RiskLimitRequest,
  ReconciliationReport,
  ReconciliationStatus,
  ApiKey,
  BillingOverview,
  BillingTransaction,
  MarketplaceListing,
  MarketplaceSubscription,
  PlanCatalogueEntry,
  Subscription,
  AiAction,
  AiProviderConfig,
  AiStrategyDraft,
  Regime,
  ResearchStudy,
  ResearchStudyDetail,
  DegradationReport,
  Incident,
  OptimizeResult,
  PortfolioExposure,
  SystemStatus,
  EncryptionStatus,
  FeatureFlags,
  MemberScopes,
  ScopeCatalogueEntry,
  TenantFeatures,
  ByokPrefsInput,
  ByokProviderName,
  ByokStatus,
  ByokTestResponse,
  VisionReportsResponse, VisionSubjectKind,
  VerificationSendResult,
  TaxReport,
  FxRate,
  GuardianStatus,
  MarketEvent,
  MarketEventRequest,
  LossStreakStatus,
  RiskCeilings,
  OptionBacktestConfig, OptionChainCoverage, OptionChainSnapshotRow,
  MarketplaceCharge, MarketplaceEarnings, MarketplacePayout, MarketplacePurchaseResponse, MarketplaceRevenue, MarketplaceTerms,
  SmokeReport,
  NewsFeedItem,
  NewsVerdict,
  NewsTrust,
  NewsFeedbackSummary,
  ThesisWeeklyReport,
  NewsFeedSource,
  NewsFeedStatus,
  BrokerLoginUrl,
  BrokerCatalogEntry,
  BrokerConnection,
  BrokerConnectResult,
  AiAcknowledgement,
  StaticIp,
  StaticIpOverview,
  WhyRow,
  CostMeter,
  BrokerBook,
  BrokerBookPart,
} from "../types";
import type { AlertEventRow, AlertRule, AlertRuleInput, DeadLetter, EmailOptOut, NotificationPolicy, TelegramLinkCode } from "../alerts/rules";
import type { TelegramConnectState } from "../alerts/telegramConnect";
import type { TelegramChoice, TelegramChoiceInput } from "../alerts/telegramMessages";
import type { ThenBody, ThenIntent, ThenTemplate } from "../screener/then/model";
import type { BetaCohort } from "../beta/rollout";
import type { StrategyDraft } from "../copilot/strategyDraft";

import { API_V1 } from "./base";
import { isNativeApp } from "../native/platform";
import { ApiError, NETWORK_MESSAGE, apiErrorFrom } from "./errors";
import { currentView, setView } from "./viewState";
import type { LegalAckBody, LegalAcceptanceStatus, LegalDocument, LegalSlug, LegalSummary } from "../legal/legal";
import type { SupportReply } from "../support/support";
import type { SignInIdentities, SignInProvidersAnswer, SocialPendingInfo } from "../auth/socialTypes";
import { CONNECT_AI_EVENT, isNotConnected, type AiConnection } from "../aiKeys/connect";
import type { AiProviderName } from "../aiKeys/keyFormats";
import type { MarketStrip } from "../dashboard/types";
import type { MyDay } from "../dashboard/myDay";
import type { RhythmKind, RhythmPrefs, RhythmSettings, RhythmToday } from "../rhythm/types";
import type { ChainExpiries, LiveChain } from "../optionChain/types";

/** TT12-1: the window event the shell's one-time notices listen for (a saved risk limit makes one moot). */
export const NOTICES_CHANGED = "atp:notices-changed";

export { ApiError, friendlyError } from "./errors";

/** P0.8-D: fired when an AI route answers 428 ai_acknowledgement_required. */
export const AI_ACK_REQUIRED_EVENT = "atp:ai-ack-required";

// Mobile B1: "/api/v1" on the web, "https://<domain>/api/v1" in the Android app (api/base.ts).
const BASE = API_V1;
// P0.3 / S6: the access token lives in memory only (a script injected into the page cannot read it from
// storage, and it expires in minutes); the refresh token lives in an HttpOnly cookie the browser sends to
// /api/* by itself. A reload asks /auth/refresh with that cookie to get a new access token. Tokens an older
// build left in localStorage are used once to refresh, then removed.
const LEGACY_TOKEN_KEY = "atp_token";
const LEGACY_REFRESH_KEY = "atp_refresh";
let accessToken: string | null = null;
// ADR-0028 B1: the app's refresh token, in JS memory only (a restarted app asks for sign-in again; B3 moves it into
// the phone's secure storage). The web never holds one here: its refresh token is the HttpOnly cookie.
let nativeRefreshToken: string | null = null;

/** ADR-0028 decision 3: the app's sign-in is switched off for this organisation (403). The token is kept. */
export const NATIVE_SIGNIN_OFF_EVENT = "atp:native-signin-off";
export const NATIVE_SIGNIN_OFF = "native_app_signin_disabled";

export function getToken(): string | null {
  return accessToken;
}

function takeLegacyRefreshToken(): string | null {
  try {
    const legacy = localStorage.getItem(LEGACY_REFRESH_KEY);
    localStorage.removeItem(LEGACY_TOKEN_KEY);
    localStorage.removeItem(LEGACY_REFRESH_KEY);
    return legacy;
  } catch {
    return null;
  }
}

export function setToken(token: string, refreshToken?: string | null): void {
  accessToken = token;
  if (isNativeApp() && refreshToken) nativeRefreshToken = refreshToken;
}

export function clearToken(): void {
  accessToken = null;
  nativeRefreshToken = null;
  takeLegacyRefreshToken();
}

// Access tokens live for minutes; the refresh token (rotated on every use, carried by the cookie) keeps the
// session. One refresh in flight at a time so a burst of 401s from parallel requests rotates once.
let refreshInFlight: Promise<boolean> | null = null;

export async function tryRefresh(): Promise<boolean> {
  // MO3-A1: a read-only "View as user" has no refresh token of its own - the cookie is the admin's, so a refresh ends
  // the view in this tab (the banner's host brings the admin back).
  if (currentView()) setView(null);
  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      try {
        if (isNativeApp()) return await nativeRefresh();
        const legacy = takeLegacyRefreshToken();
        const init: RequestInit = {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(legacy ? { refresh_token: legacy } : {}),
        };
        // ADR-0028 17.3: a network error before any answer is retried once at once with the same token - the server
        // never saw it, or rotates it again inside its grace window - so a lost answer never turns into a "used
        // twice" sign-out later.
        let response: Response;
        try {
          response = await fetch(`${BASE}/auth/refresh`, init);
        } catch {
          response = await fetch(`${BASE}/auth/refresh`, init);
        }
        if (!response.ok) {
          // 401 = cookie missing/revoked: logged out. 429 (shared office IP reloading at once) is transient:
          // keep whatever access token is in memory and let the caller retry later.
          if (response.status !== 429) accessToken = null;
          return false;
        }
        const body = (await response.json()) as TokenResponse;
        // MO3-A1: a view opened while this refresh was in flight keeps the view's token (never the admin's under it).
        if (currentView()) return false;
        accessToken = body.access_token;
        return true;
      } catch {
        return false;
      } finally {
        refreshInFlight = null;
      }
    })();
  }
  return refreshInFlight;
}

/**
 * ADR-0028 B1: the app refreshes with its token in the body and no cookie (`credentials: "omit"`); the server tells an
 * app request by its Origin. A network error is retried once at once (17.3). 403 native_app_signin_disabled keeps the
 * token (it works again when the switch is back on); 401 means signed out.
 */
async function nativeRefresh(): Promise<boolean> {
  const token = nativeRefreshToken;
  if (!token) return false;
  const init: RequestInit = {
    method: "POST",
    credentials: "omit",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: token }),
  };
  let response: Response;
  try {
    response = await fetch(`${BASE}/auth/refresh`, init);
  } catch {
    response = await fetch(`${BASE}/auth/refresh`, init);
  }
  if (!response.ok) {
    if (response.status === 403) {
      const detail = await response.json().then((b: { detail?: unknown }) => b?.detail, () => undefined);
      if (detail === NATIVE_SIGNIN_OFF) {
        window.dispatchEvent(new Event(NATIVE_SIGNIN_OFF_EVENT));
        return false;
      }
    }
    if (response.status !== 429) {
      accessToken = null;
      nativeRefreshToken = null;
    }
    return false;
  }
  const body = (await response.json()) as TokenResponse;
  accessToken = body.access_token;
  if (body.refresh_token) nativeRefreshToken = body.refresh_token;
  return true;
}

/** UI2-1: GET /system/features gives up after this long (see myFeatures). */
export const FEATURES_TIMEOUT_MS = 10_000;

/** P1.1: `fetch` itself rejects (offline, DNS, the server down) with a bare TypeError - turn it into a sentence. */
async function send(url: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(url, init);
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiError(0, NETWORK_MESSAGE);
  }
}

async function rawRequest(path: string, init?: RequestInit): Promise<Response> {
  const token = getToken();
  return send(`${BASE}${path}`, {
    ...init,
    credentials: isNativeApp() ? "omit" : "same-origin",     // ADR-0028: the app never sends cookies
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init?.headers ?? {}),
    },
  });
}

/**
 * A4: the step-up freshness window. A SUPER_ADMIN write whose two-factor check is older than the server's window answers
 * 403 with `X-Step-Up: mfa`. While a handler is registered (StepUpHost, for platform administrators), `request` asks it
 * for the authenticator code and repeats the request once; without one the caller gets the error as before.
 */
export type StepUpHandler = (reason: string) => Promise<boolean>;
let stepUpHandler: StepUpHandler | null = null;

export function setStepUpHandler(handler: StepUpHandler | null): void {
  stepUpHandler = handler;
}

/** The refusal asks for a code (not "enable two-factor first", which a code cannot fix). */
function asksForCode(response: Response, message: string): boolean {
  return response.status === 403 && response.headers.get("x-step-up") === "mfa" && !message.toLowerCase().includes("enable it");
}

/** Sign-up access order: what "Create account" opens (GET /auth/sign-up-open). */
export type SignUpMode = "closed" | "code" | "open";
/** The support desk's own contact answer (only sent while the platform mail is not set up). */
export interface SupportHelp { configured: boolean; market_open: boolean; next_open: string | null; whatsapp_url: string | null; email: string | null }
export interface SignUpAccess {
  open: boolean; mode?: SignUpMode; captcha?: { provider: string; site_key: string } | null;
  /** false = the platform mail is not set up (no reset / invite e-mail can arrive); absent on an older server. */
  mail?: boolean; help?: SupportHelp | null;
}

/** The access mode of an answer (a server from before the order answers only `open`). */
export function signUpModeOf(answer: SignUpAccess | null | undefined): SignUpMode {
  if (answer?.mode === "closed" || answer?.mode === "code" || answer?.mode === "open") return answer.mode;
  return answer?.open ? "open" : "closed";
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  return requestOnce<T>(path, init, false);
}

async function requestOnce<T>(path: string, init: RequestInit | undefined, steppedUp: boolean): Promise<T> {
  let response = await rawRequest(path, init);
  if (response.status === 401 && currentView()) {
    // MO3-A1: the view ended on the server (expired, ended elsewhere): never retry as the admin under the person's page.
    setView(null);
    throw await apiErrorFrom(response);
  }
  if (response.status === 401 && !path.startsWith("/auth/refresh") && !path.startsWith("/auth/login") && !path.startsWith("/auth/register")) {
    if (await tryRefresh()) response = await rawRequest(path, init);
  }
  if (!response.ok) {
    const error = await apiErrorFrom(response);
    // P0.1: the analysis endpoints (backtest, scanner, S/R zones, option chain) need a login now; an anonymous
    // visitor gets a plain sentence instead of a raw 401 body.
    // Handover 8d: never on the sign-in routes themselves - a wrong email or password at login is a 401 before any
    // token exists, and must show the server's own sentence ("Wrong email or password."), not "sign in".
    if (response.status === 401 && !getToken() && !path.startsWith("/auth/")) {
      throw new ApiError(401, "Sign in from the Account page to use this feature.", error.detail, error.body, error.requestId);
    }
    // P0.8-D: an AI route before the first-use acknowledgement - every open acknowledgement gate re-reads its state
    // (so the page shows the acknowledgement screen) and the caller gets a sentence, not a raw 428 body.
    if (response.status === 428 && error.body.includes("ai_acknowledgement_required")) {
      window.dispatchEvent(new Event(AI_ACK_REQUIRED_EVENT));
      throw new ApiError(428, "Accept the AI Copilot acknowledgement first (AI Copilot page).", error.detail, error.body, error.requestId);
    }
    // Settings redesign A1: an AI call that needs a key answers `ai_not_connected` - the shell opens the Connect AI panel.
    if (response.status === 409 && isNotConnected(error.body)) window.dispatchEvent(new Event(CONNECT_AI_EVENT));
    const handler = stepUpHandler;
    if (handler && !steppedUp && !path.startsWith("/auth/") && asksForCode(response, error.message) && (await handler(error.message))) {
      return requestOnce<T>(path, init, true);
    }
    throw error;
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export type ExportDataset = "audit-logs" | "orders" | "trades" | "login-events";

export interface ExportDownload { blob: Blob; filename: string; sha256: string; rows: string; chainIntact?: string }

/** AUD-G1.1: the caller's own data as a ZIP (GET /api/me/export) - same token and silent refresh as `request`. */
export async function downloadMyData(): Promise<{ blob: Blob; filename: string }> {
  let response = await rawRequest("/me/export");
  if (response.status === 401 && (await tryRefresh())) response = await rawRequest("/me/export");
  if (!response.ok) throw await apiErrorFrom(response);
  const match = /filename="([^"]+)"/.exec(response.headers.get("content-disposition") ?? "");
  return { blob: await response.blob(), filename: match?.[1] ?? "my-data.zip" };
}

/** Authenticated file download for the compliance exports (Phase D2): same token and silent
 *  refresh as `request`, but returns the body as a Blob plus the integrity headers. */
async function downloadExport(
  dataset: ExportDataset, format: "csv" | "json",
  opts: { from?: string; to?: string; scope: "tenant" | "platform"; tenantId?: number },
): Promise<ExportDownload> {
  const params = new URLSearchParams({ format });
  if (opts.from) params.set("from", opts.from);
  if (opts.to) params.set("to", opts.to);
  if (opts.scope === "platform" && opts.tenantId) params.set("tenant_id", String(opts.tenantId));
  const path = `${opts.scope === "platform" ? "/admin/exports" : "/exports"}/${dataset}?${params.toString()}`;
  let response = await rawRequest(path);
  if (response.status === 401 && (await tryRefresh())) response = await rawRequest(path);
  if (!response.ok) throw await apiErrorFrom(response);
  const disposition = response.headers.get("content-disposition") ?? "";
  const match = /filename="([^"]+)"/.exec(disposition);
  return {
    blob: await response.blob(),
    filename: match?.[1] ?? `${dataset}.${format}`,
    sha256: response.headers.get("x-content-sha256") ?? "",
    rows: response.headers.get("x-export-rows") ?? "?",
    chainIntact: response.headers.get("x-audit-chain-intact") ?? undefined,
  };
}

/** H-C1 a: AI approval evidence comes from server data. In broker mode no candles are posted - the server fetches them
 * through the tenant's broker session. Posted candles are always recorded as a sample and can never approve. */
export function evidenceBody(candles: OHLCVBar[], dataSource: string, lookbackDays?: number): Record<string, unknown> {
  if (dataSource.startsWith("broker:")) {
    return { broker: dataSource.slice("broker:".length) || null, ...(lookbackDays ? { lookback_days: lookbackDays } : {}) };
  }
  return { candles, data_source: dataSource };
}

/** M55 T3: the candle part of a backtest / S&R body - none in server mode (the server loads them), else pasted candles. */
export function candleFields(candles: OHLCVBar[], data?: DataRequest): Record<string, unknown> {
  if (data?.data_mode === "server") return { data_mode: "server", lookback_days: data.lookback_days, ...(data.broker ? { broker: data.broker } : {}) };
  return data?.data_mode === "paste" ? { data_mode: "paste", candles } : { candles };
}

export const api = {
  downloadExport,

  health: () => request<{ status: string }>("/system/health"),

  listStrategies: () => request<StrategyInfo[]>("/strategies"),
  // Phase AO: the strategy's entries/exits on the chart's own candles (not recorded as a backtest run).
  strategyChartRun: (strategyId: string, symbol: string, timeframe: string, candles: OHLCVBar[]) =>
    request<ChartRunResponse>(`/strategies/${encodeURIComponent(strategyId)}/chart-run`, { method: "POST", body: JSON.stringify({ symbol, timeframe, candles }) }),

  generateSignal: (strategyId: string, symbol: string, candles: Record<string, OHLCVBar[]>) =>
    request<Signal>(`/strategies/${strategyId}/signal`, {
      method: "POST",
      body: JSON.stringify({ symbol, candles }),
    }),

  enrichSignal: (
    strategyId: string,
    symbol: string,
    candles: Record<string, OHLCVBar[]>,
    optionChain?: OptionChain,
  ) =>
    request<EnrichedSignal>(`/strategies/${strategyId}/signal/enrich`, {
      method: "POST",
      body: JSON.stringify({ symbol, candles, option_chain: optionChain ?? null }),
    }),

  paperExecute: (strategyId: string, symbol: string, candles: Record<string, OHLCVBar[]>) =>
    request<{ signal: Signal; executed: boolean; reasons: string[] }>(
      `/strategies/${strategyId}/paper-execute`,
      { method: "POST", body: JSON.stringify({ symbol, candles }) },
    ),

  // Phase W: `options` present = the signals are traded as option structures. M55 T3: `data` in server mode posts no
  // candles - the server loads them for symbol / timeframe and records where they came from; posted candles are pasted
  // data (recorded as "uploaded" whatever `dataSource` says).
  backtest: (strategyId: string, symbol: string, baseTimeframe: string, candles: OHLCVBar[], exitRules?: ExitRules | null, dataSource = "sample", options?: OptionBacktestConfig | null,
             data?: DataRequest) =>
    request<BacktestResult>("/backtest", {
      method: "POST",
      body: JSON.stringify({ strategy_id: strategyId, symbol, base_timeframe: baseTimeframe, ...candleFields(candles, data), exit_rules: exitRules ?? null,
                             data_source: dataSource, options: options ?? null }),
    }),
  backtestMonteCarlo: (strategyId: string, symbol: string, baseTimeframe: string, candles: OHLCVBar[], exitRules?: ExitRules | null, runs = 1000, options?: OptionBacktestConfig | null) =>
    request<{ monte_carlo: MonteCarloResult }>(`/backtest/monte-carlo?runs=${runs}`, {
      method: "POST",
      body: JSON.stringify({ strategy_id: strategyId, symbol, base_timeframe: baseTimeframe, candles, exit_rules: exitRules ?? null, options: options ?? null }),
    }),
  backtestWalkForward: (strategyId: string, symbol: string, baseTimeframe: string, candles: OHLCVBar[], exitRules?: ExitRules | null, folds = 4, options?: OptionBacktestConfig | null) =>
    request<WalkForwardResult>(`/backtest/walk-forward?folds=${folds}`, {
      method: "POST",
      body: JSON.stringify({ strategy_id: strategyId, symbol, base_timeframe: baseTimeframe, candles, exit_rules: exitRules ?? null, options: options ?? null }),
    }),
  /** Owner order 23 Oct: the bars a backtest runs on, chosen by the server - your broker when its session is usable, else
   * AiAlgoDesk's stored Daily history (flag backtest_stored_history), else a 409 that says what is missing. */
  backtestBars: (symbol: string, timeframe: string, lookbackDays: number, exchange = "NSE") =>
    request<BacktestBarsResponse>("/backtest/bars", { method: "POST", body: JSON.stringify({ symbol, timeframe, lookback_days: lookbackDays, exchange }) }),
  listBacktests: () => request<BacktestRunSummary[]>("/backtests"),
  optionChainCoverage: () => request<OptionChainCoverage[]>("/backtest/option-chain/coverage"),
  uploadOptionChainSnapshots: (underlying: string, rows: OptionChainSnapshotRow[]) =>
    request<{ underlying: string; received: number; written: number }>("/backtest/option-chain/snapshots", {
      method: "POST", body: JSON.stringify({ underlying, rows }),
    }),

  priceActionStructure: (symbol: string, candles: OHLCVBar[]) =>
    request<MarketStructureResult>("/price-action/structure", {
      method: "POST",
      body: JSON.stringify({ symbol, candles }),
    }),

  supportResistanceZones: (symbol: string, candles: OHLCVBar[], data?: DataRequest, timeframe?: string) =>
    request<SRZone[]>("/support-resistance/zones", {
      method: "POST",
      body: JSON.stringify({ symbol, ...candleFields(candles, data), ...(timeframe ? { timeframe } : {}) }),
    }),

  // OI Banner (O3): read-only banner, history, per-strike OI; settings are saved by the organisation owner.
  oiBanners: () => request<{ banners: OiBannerResponse[] }>("/option-chain/banners"),
  oiBanner: (underlying: string) => request<OiBannerResponse>(`/option-chain/${encodeURIComponent(underlying)}/banner`),
  oiHistory: (underlying: string, interval: number, date?: string) =>
    request<OiHistoryResponse>(`/option-chain/${encodeURIComponent(underlying)}/history?interval=${interval}${date ? `&date=${date}` : ""}`),
  oiStrikes: (underlying: string, date?: string) =>
    request<OiStrikesResponse>(`/option-chain/${encodeURIComponent(underlying)}/strikes${date ? `?date=${date}` : ""}`),
  oiAlerts: (underlying: string) => request<OiAlertLogResponse>(`/option-chain/${encodeURIComponent(underlying)}/alerts`),
  oiAlertAction: (underlying: string, action: "snooze" | "mute-today" | "resume" | "test") =>
    request<{ snoozed_until?: string | null; notification_id?: number }>(`/option-chain/${encodeURIComponent(underlying)}/alerts/${action}`,
      { method: "POST", body: JSON.stringify(action === "snooze" ? { minutes: 60 } : {}) }),
  oiSettings: (underlying: string) => request<OiSettingsResponse>(`/option-chain/${encodeURIComponent(underlying)}/settings`),
  saveOiSettings: (underlying: string, body: { enabled?: boolean; exchange?: string; overrides?: Record<string, unknown> }) =>
    request<OiSettingsResponse>(`/option-chain/${encodeURIComponent(underlying)}/settings`, { method: "PUT", body: JSON.stringify(body) }),

  // OC1: the automatic Option chain page (v2): the expiry list with its default, and one chain ready to show.
  optionChainExpiries: (underlying: string) => request<ChainExpiries>(`/option-chain/${encodeURIComponent(underlying)}/expiries`),
  optionChainLive: (underlying: string, expiry?: string | null) =>
    request<LiveChain>(`/option-chain/${encodeURIComponent(underlying)}/live${expiry ? `?expiry=${encodeURIComponent(expiry)}` : ""}`),

  analyzeOptionChain: (chain: OptionChain) =>
    request<OptionChainAnalysis>("/option-chain/analyze", {
      method: "POST",
      body: JSON.stringify({ chain }),
    }),

  availableBrokers: () => request<{ brokers: string[] }>("/broker/available"),

  // PW6: `inviteCode` only matters while the closed-beta gate is on (the server ignores it otherwise).
  // Z10-f: `legal` is {slug: version} of the Terms, Privacy notice and Risk disclosure accepted on the form.
  register: (email: string, password: string, inviteCode?: string, legal?: Record<string, LegalAckBody>, captchaToken?: string) =>
    request<TokenResponse>("/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, password, ...(inviteCode ? { invite_code: inviteCode } : {}), ...(legal ? { legal_acceptance: legal } : {}),
        ...(captchaToken ? { captcha_token: captchaToken } : {}) }),
    }),

  /** Sign-up access order: an admin-approved invite link (`?signup_invite=`) - valid, and for which e-mail. */
  signupInvitationInfo: (token: string) =>
    request<{ valid: boolean; email: string | null; reason: string | null }>(`/auth/signup-invitation/${encodeURIComponent(token)}`),
  acceptSignupInvitation: (token: string, password: string, legal?: Record<string, LegalAckBody>) =>
    request<TokenResponse>(`/auth/signup-invitation/${encodeURIComponent(token)}/accept`, {
      method: "POST", body: JSON.stringify({ password, ...(legal ? { legal_acceptance: legal } : {}) }),
    }),

  // Z10-f: the legal pages (public) and the signed-in user's acceptance of their current versions.
  legalDocuments: () => request<{ documents: LegalSummary[] }>("/legal/documents"),
  legalDocument: (slug: LegalSlug) => request<LegalDocument>(`/legal/documents/${encodeURIComponent(slug)}`),
  legalAcceptance: () => request<LegalAcceptanceStatus>("/legal/acceptance"),
  acceptLegal: (documents: Record<string, LegalAckBody>) =>
    request<LegalAcceptanceStatus>("/legal/acceptance", { method: "POST", body: JSON.stringify({ documents }) }),

  // Z10-f: the how-to support bot (flag `support_bot`; 404 while it is off).
  supportAsk: (question: string) => request<SupportReply>("/ai/support/ask", { method: "POST", body: JSON.stringify({ question }) }),

  // PW6: "Send feedback" - the message plus the app version and the screen path, nothing else.
  sendFeedback: (body: { message: string; app_version: string; screen: string }) =>
    request<{ id: number; created_at: string | null }>("/feedback", { method: "POST", body: JSON.stringify(body) }),

  login: (email: string, password: string) =>
    request<TokenResponse>("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) }),

  me: () => request<UserResponse>("/auth/me"),

  // GS-1 / M73: which sign-in provider buttons to show (only those whose credentials the server has) and the
  // platform-wide `ui_v2` layout of the signed-out page.
  authProviders: () => request<SignInProvidersAnswer>("/auth/providers"),

  // M73 SL-2 / SL-3: the pending steps after a provider sign-in, and Settings › Account link / unlink.
  socialPending: (token: string) =>
    request<SocialPendingInfo>("/auth/social/pending", { method: "POST", body: JSON.stringify({ token }) }),
  socialConfirmLink: (token: string, password: string, code?: string) =>
    request<TokenResponse>("/auth/social/link/confirm", { method: "POST", body: JSON.stringify({ token, password, code: code || undefined }) }),
  // 202 { status: "check_email" } when the e-mail was typed here: the account is made only once the mailed link is opened.
  socialComplete: (token: string, body: { email?: string; invite_code?: string; legal_acceptance?: Record<string, LegalAckBody> }) =>
    request<TokenResponse | { status: "check_email"; email: string; sent: boolean }>("/auth/social/complete", { method: "POST", body: JSON.stringify({ token, ...body }) }),
  signInIdentities: () => request<SignInIdentities>("/auth/identities"),
  socialVerify: (token: string) =>
    request<TokenResponse>("/auth/social/verify", { method: "POST", body: JSON.stringify({ token }) }),
  // M73 review 3: linking needs the account's password (and its authenticator code when two-factor is on).
  socialLinkStart: (slug: string, password: string, code?: string) =>
    request<{ url: string }>(`/auth/${encodeURIComponent(slug)}/link`, { method: "POST", body: JSON.stringify({ password, code: code || undefined }) }),
  socialUnlink: (provider: string) => request<void>(`/auth/identities/${encodeURIComponent(provider)}`, { method: "DELETE" }),

  logout: () => request<void>("/auth/logout", { method: "POST" }),

  mfaVerifyLogin: (mfaToken: string, code: string) =>
    request<TokenResponse>("/auth/mfa/verify", { method: "POST", body: JSON.stringify({ mfa_token: mfaToken, code }) }),

  mfaStatus: () => request<MfaStatus>("/auth/mfa/status"),

  mfaEnrol: () => request<{ secret: string; otpauth_uri: string }>("/auth/mfa/enrol", { method: "POST" }),

  mfaConfirm: (code: string) =>
    request<{ backup_codes: string[] }>("/auth/mfa/confirm", { method: "POST", body: JSON.stringify({ code }) }),

  mfaStepUp: (code: string) => request<void>("/auth/mfa/step-up", { method: "POST", body: JSON.stringify({ code }) }),

  mfaRegenerateBackupCodes: (code: string) =>
    request<{ backup_codes: string[] }>("/auth/mfa/backup-codes", { method: "POST", body: JSON.stringify({ code }) }),

  mfaDisable: (password: string, code: string) =>
    request<void>("/auth/mfa/disable", { method: "POST", body: JSON.stringify({ password, code }) }),

  /** UX1: whether the sign-in screen offers "Create an account" (public; the platform's `self_signup` switch). Sign-up
   * access order: `mode` (closed | code | open) and the CAPTCHA widget's public settings when one is required. */
  signUpOpen: () => request<SignUpAccess>("/auth/sign-up-open"),

  forgotPassword: (email: string) =>
    request<{ detail: string }>("/auth/password/forgot", { method: "POST", body: JSON.stringify({ email }) }),

  resetInfo: (token: string) =>
    request<{ email_hint: string; valid: boolean; reason: string | null; linked?: string[] }>(`/auth/password/reset/${encodeURIComponent(token)}`),

  resetPassword: (token: string, password: string) =>
    request<TokenResponse>(`/auth/password/reset/${encodeURIComponent(token)}`, { method: "POST", body: JSON.stringify({ password }) }),

  changePassword: (currentPassword: string, newPassword: string) =>
    request<TokenResponse>("/auth/password/change", {
      method: "POST", body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
    }),

  issueMemberResetLink: (id: number) =>
    request<{ reset_url: string; expires_at: string; delivered_by_email: boolean }>(`/team/members/${id}/reset-link`, { method: "POST" }),

  logoutEverywhere: () => request<void>("/auth/logout-all", { method: "POST" }),

  /** A4: ends every other session of this account; this device stays signed in. */
  logoutOtherDevices: () => request<{ signed_out: number }>("/auth/logout-others", { method: "POST" }),

  listSessions: () => request<SessionInfo[]>("/auth/sessions"),

  loginHistory: () => request<LoginEvent[]>("/auth/login-history"),

  revokeSession: (id: number) => request<void>(`/auth/sessions/${id}`, { method: "DELETE" }),

  logoutMemberEverywhere: (id: number) => request<void>(`/team/members/${id}/logout-all`, { method: "POST" }),

  /** REV-1 M3: one page of /trades, newest first (the server answers at most 500 rows a page). */
  listTradesPage: (limit: number, offset = 0) => request<TradeRecord[]>(tradesPageQuery(limit, offset)),
  /** The whole trade history, read page by page (for figures over every trade: booked P&L, the curve). */
  listTrades: () => readAllPages((limit, offset) => request<TradeRecord[]>(tradesPageQuery(limit, offset))),
  /** REV-1 M3: the newest `count` trades and whether older ones exist (a list that pages through). */
  listNewestTrades: (count: number) => readNewest((limit, offset) => request<TradeRecord[]>(tradesPageQuery(limit, offset)), count),
  /** ORD-RANGE: the newest `count` trades with a fill on the IST days of `range` (placed by their newest fill there). */
  listNewestTradesInRange: (count: number, range: DayRange) =>
    readNewest((limit, offset) => request<TradeRecord[]>(tradesPageQuery(limit, offset, range)), count),
  /** ORD-RANGE: exact fill counts for the IST days of `range`, and the positions open now (not range-bound). */
  tradeFillCounts: (range: DayRange) =>
    request<TradeFillCounts>(`/trades/counts?from=${encodeURIComponent(range.from)}&to=${encodeURIComponent(range.to)}`),

  listPositions: () => request<TradeRecord[]>("/positions"),

  listContractNotes: () => request<ContractNoteSummary[]>("/contract-notes"),

  uploadContractNote: async (file: File, brokerName: string, apply: boolean): Promise<ContractNoteIngest> => {
    const form = new FormData();
    form.append("file", file);
    form.append("broker_name", brokerName);
    form.append("apply", apply ? "true" : "false");
    // No JSON content type: the browser sets the multipart boundary itself.
    const token = getToken();
    let response = await send(`${BASE}/contract-notes`, { method: "POST", body: form, headers: token ? { Authorization: `Bearer ${token}` } : {} });
    if (response.status === 401 && (await tryRefresh())) {
      response = await send(`${BASE}/contract-notes`, { method: "POST", body: form, headers: { Authorization: `Bearer ${getToken()}` } });
    }
    if (!response.ok) throw await apiErrorFrom(response);
    return response.json() as Promise<ContractNoteIngest>;
  },

  /** Z3-b: the caller's own PAPER account and progression ladder (404 while the `paper_account` flag is off). */
  paperAccount: () => request<PaperAccount>("/paper/account"),
  paperLadder: () => request<PaperLadder>("/paper/ladder"),
  setPaperCapital: (startingCapital: number) =>
    request<PaperAccount>("/paper/account", { method: "PUT", body: JSON.stringify({ starting_capital: startingCapital }) }),
  paperPause: (reason?: string) => request<{ paused: boolean; paused_reason: string | null }>("/paper/pause", { method: "POST", body: JSON.stringify(reason ? { reason } : {}) }),
  paperResume: () => request<{ paused: boolean; paused_reason: string | null }>("/paper/resume", { method: "POST" }),
  /** N2-2: the caller's experience level and gates, and a logged opt-out for today (404 while `experience_levels` is off). */
  paperExperience: () => request<ExperienceStatus>("/paper/experience"),
  paperExperienceOptOut: (gate: string, reason: string) =>
    request<ExperienceStatus>("/paper/experience/opt-out", { method: "POST", body: JSON.stringify({ gate, reason }) }),
  /** N2-3: decision tools (404 while `decision_tools` is off). Information only. */
  decisionRuin: (body: { win_rate: number; payoff_ratio: number; risk_pct: number; ruin_pct: number; compare?: number[] }) =>
    request<RuinCalc>("/decision/ruin", { method: "POST", body: JSON.stringify(body) }),
  decisionPositions: () => request<{ subjects: WhatIfSubject[] }>("/decision/positions"),
  decisionWhatIf: (body: { underlying: string; spot: number; iv?: number; days_forward: number; iv_shift: number; range_pct: number }) =>
    request<WhatIfResult>("/decision/what-if", { method: "POST", body: JSON.stringify(body) }),
  /** N2-4: exposure / correlation of the caller's own positions, and the expected-move cone for the chart. */
  decisionExposure: (days = 90) => request<ExposureView>(`/decision/exposure?days=${days}`),
  /** N2-5: the market context panel (404 while `context_panel` is off). */
  contextPanel: () => request<ContextPanel>("/context/panel"),
  decisionExpectedMove: (instrument: string, horizon: number, iv?: number) =>
    request<ExpectedMove>(`/decision/expected-move?instrument=${encodeURIComponent(instrument)}&horizon=${horizon}${iv != null ? `&iv=${iv}` : ""}`),

  /** Z5 / P1-d: risk by default and the plan-before-trade PAPER ticket (404 while the `risk_by_default` flag is off). */
  paperRisk: () => request<PaperRiskStatus>("/paper/risk"),
  setPaperRisk: async (values: Partial<Record<keyof RiskByDefaultSettings, number | null>>) => {
    const out = await request<PaperRiskStatus>("/paper/risk", { method: "PUT", body: JSON.stringify(values) });
    // TT12-1: setting a limit marks the one-time "limits now not set" notice seen on the server; the shell re-reads.
    if (typeof window !== "undefined") window.dispatchEvent(new Event(NOTICES_CHANGED));
    return out;
  },
  // TT12-1: the signed-in user's one-time notices (src/notices/oneTimeNotices.ts; the server decides who gets one).
  meNotices: () => request<{ notices: { id: string; text: string; link: string; label?: string }[] }>("/me/notices"),
  noticeSeen: (id: string) => request<{ notices: { id: string; text: string; link: string; label?: string }[] }>(`/me/notices/${encodeURIComponent(id)}/seen`, { method: "POST" }),
  previewTicket: (plan: TicketPlan) => request<TicketView>("/paper/ticket/preview", { method: "POST", body: JSON.stringify(plan) }),
  placeTicket: (plan: TicketPlan) => request<TradePlanView>("/paper/ticket", { method: "POST", body: JSON.stringify(plan) }),
  paperPlans: () => request<TradePlanView[]>("/paper/plans"),

  /** Z3 "Exit now" (approval-only or the PAPER account on): closes a PAPER position at once at the live price, else the last price seen. */
  exitNow: (tradeId: number) => request<ExitNowResponse>(`/positions/${tradeId}/exit-now`, { method: "POST" }),

  /** Owner 2 Dec: a LIVE position he closed in his broker app - recorded closed at HIS price once his broker holds none. */
  closedAtBroker: (tradeId: number, exitPrice: number) =>
    request<MarkPriceResponse>(`/positions/${tradeId}/closed-at-broker`, { method: "POST", body: JSON.stringify({ exit_price: exitPrice }) }),

  markPrice: (tradeId: number, currentPrice: number) =>
    request<MarkPriceResponse>(`/positions/${tradeId}/mark-price`, {
      method: "POST",
      body: JSON.stringify({ current_price: currentPrice }),
    }),

  getRiskSettings: () => request<RiskConfig>("/risk-settings"),

  listRiskLimits: () => request<RiskLimit[]>("/risk/limits"),
  upsertRiskLimit: (body: RiskLimitRequest) => request<RiskLimit>("/risk/limits", { method: "PUT", body: JSON.stringify(body) }),
  deleteRiskLimit: (id: number) => request<void>(`/risk/limits/${id}`, { method: "DELETE" }),
  listRiskEvents: (params?: { strategy_id?: string; status?: string; limit?: number }) => {
    const q = new URLSearchParams();
    if (params?.strategy_id) q.set("strategy_id", params.strategy_id);
    if (params?.status) q.set("status", params.status);
    if (params?.limit) q.set("limit", String(params.limit));
    const qs = q.toString();
    return request<RiskEvent[]>(`/risk/events${qs ? `?${qs}` : ""}`);
  },

  updateRiskSettings: (config: RiskConfig) =>
    request<RiskConfig>("/risk-settings", { method: "PUT", body: JSON.stringify(config) }),

  /** `days`: only the trades closed in the last `days` days (the dashboard's 30-day win rate); open trades always count. */
  getAnalyticsSummary: (days?: number) => request<AnalyticsSummary>(days ? `/analytics/summary?days=${days}` : "/analytics/summary"),

  listAuditLogs: () => request<AuditLogEntry[]>("/audit-logs"),

  listSignalHistory: () => request<SignalHistoryEntry[]>("/signal-history"),

  createCustomStrategy: (config: CustomStrategyConfig) =>
    request<CustomStrategyResponse>("/custom-strategies", { method: "POST", body: JSON.stringify(config) }),

  parseStrategyDescription: (text: string, name?: string) =>
    request<ParseStrategyResult>("/custom-strategies/parse", {
      method: "POST",
      body: JSON.stringify({ text, name: name ?? "Parsed Strategy" }),
    }),

  listCustomStrategies: () => request<CustomStrategyResponse[]>("/custom-strategies"),

  /** SB-UX SU1: the stepped builder's plain-words box - the Copilot's one parser (sb.build); nothing is saved. */
  draftStrategy: (text: string) =>
    request<StrategyDraft>("/custom-strategies/draft", { method: "POST", body: JSON.stringify({ text }) }),

  /** A saved strategy edited by its owner (a new version; the server keeps the old ones). */
  updateCustomStrategy: (id: number, config: CustomStrategyConfig) =>
    request<CustomStrategyResponse>(`/custom-strategies/${id}`, { method: "PUT", body: JSON.stringify(config) }),

  deleteCustomStrategy: (id: number) =>
    request<void>(`/custom-strategies/${id}`, { method: "DELETE" }),

  listStoredBrokerCredentials: () => request<StoredBrokerInfo[]>("/broker/credentials"),

  storeBrokerCredentials: (name: string, credentials: BrokerCredentialsInput, accountLabel = "primary") =>
    request<void>(`/broker/${name}/credentials?account_label=${encodeURIComponent(accountLabel)}`, { method: "POST", body: JSON.stringify(credentials) }),

  // P2b: the Broker page. The catalog says which 1-2 fields each broker needs and where to find them; connections
  // are this organisation's brokers with one plain status each. Remove uses deleteBrokerCredentials below.
  brokerCatalog: () => request<BrokerCatalogEntry[]>("/broker/catalog"),
  brokerConnections: () => request<BrokerConnection[]>("/broker/connections"),
  brokerConnect: (name: string, fields: Record<string, string>, accountLabel?: string) =>
    request<BrokerConnectResult>(`/broker/${encodeURIComponent(name)}/connect`, {
      method: "POST", body: JSON.stringify(accountLabel ? { fields, account_label: accountLabel } : { fields }),
    }),
  brokerRenew: (name: string, fields: Record<string, string>, accountLabel?: string) =>
    request<BrokerConnectResult>(`/broker/${encodeURIComponent(name)}/renew`, {
      method: "POST", body: JSON.stringify(accountLabel ? { fields, account_label: accountLabel } : { fields }),
    }),

  listAccounts: () => request<BrokerAccount[]>("/accounts"),
  syncAccount: (id: number) => request<BrokerAccount>(`/accounts/${id}/sync`, { method: "POST" }),
  setAccountStatus: (id: number, enabled: boolean) => request<BrokerAccount>(`/accounts/${id}/${enabled ? "enable" : "disable"}`, { method: "POST" }),
  setDefaultAccount: (id: number) => request<BrokerAccount>(`/accounts/${id}/default`, { method: "POST" }),
  // M45 MA-1 (`ui_v2` + `multi_account`): the user's own accounts as Primary / Secondary.
  myAccounts: () => request<MultiAccountRegistry>("/accounts/mine"),
  setMyAccountRole: (id: number, role: "PRIMARY" | "SECONDARY" | null, confirm = false) =>
    request<MultiAccountRow>(`/accounts/mine/${id}/role`, { method: "POST", body: JSON.stringify({ role, confirm }) }),
  setMyAccountGroup: (id: number, groupName: string | null) =>
    request<MultiAccountRow>(`/accounts/mine/${id}/group`, { method: "POST", body: JSON.stringify({ group_name: groupName }) }),

  deleteBrokerCredentials: (name: string, accountLabel = "primary") =>
    request<void>(`/broker/${name}/credentials?account_label=${encodeURIComponent(accountLabel)}`, { method: "DELETE" }),

  authenticateBroker: (name: string, accountLabel = "primary") =>
    request<Record<string, unknown>>(`/broker/${name}/authenticate?account_label=${encodeURIComponent(accountLabel)}`, { method: "POST" }),
  // Phase AJ: read-only probes of a stored broker session (never places an order).
  brokerSmokeTest: (name: string, accountLabel = "primary") =>
    request<SmokeReport>(`/broker/${name}/smoke-test?account_label=${encodeURIComponent(accountLabel)}`, { method: "POST" }),

  listNotifications: (unreadOnly = false) =>
    request<NotificationEntry[]>(`/notifications${unreadOnly ? "?unread_only=true" : ""}`),

  markNotificationRead: (id: number) =>
    request<NotificationEntry>(`/notifications/${id}/read`, { method: "POST" }),

  markAllNotificationsRead: () =>
    request<{ marked_read: number }>("/notifications/read-all", { method: "POST" }),

  getWebhookToken: () => request<WebhookTokenResponse>("/webhooks/tradingview/token"),

  rotateWebhookToken: () =>
    request<WebhookTokenResponse>("/webhooks/tradingview/token/rotate", { method: "POST" }),

  runScanner: (scanRequest: ScannerRequest) =>
    request<ScannerResult>("/scanner/run", { method: "POST", body: JSON.stringify(scanRequest) }),
  // Phase Y: AI scanner - plan from plain language, read of a result.
  scannerAiPlan: (text: string, language: "en" = "en") =>
    request<ScanPlan>("/scanner/ai/plan", { method: "POST", body: JSON.stringify({ text, language }) }),
  // Phase AD: broker option chains and exchange holidays.
  marketDataOptionChains: (underlyings: string[], expiry?: string, broker?: string) =>
    request<OptionChainsResponse>("/market-data/option-chains", { method: "POST", body: JSON.stringify({ underlyings, expiry: expiry ?? null, broker: broker ?? null }) }),
  marketHolidays: (year?: number, exchange = "NSE") => request<MarketHoliday[]>(`/market-holidays?exchange=${exchange}${year ? `&year=${year}` : ""}`),
  addMarketHoliday: (body: { exchange: string; holiday_date: string; description: string }) =>
    request<MarketHoliday>("/market-holidays", { method: "POST", body: JSON.stringify(body) }),
  deleteMarketHoliday: (id: number) => request<void>(`/market-holidays/${id}`, { method: "DELETE" }),
  // Phase AB: go-live checklists.
  readiness: (target: "PAPER" | "LIVE" = "PAPER") => request<ReadinessChecklist>(`/readiness?target=${target}`),
  adminReadiness: () => request<ReadinessChecklist>("/admin/readiness"),
  // Phase AA: broker candles for the research pages.
  marketDataSources: () => request<CandleSourcesResponse>("/market-data/sources"),
  // BT1: the data-tier badge for a symbol, or the market-wide one without (`enabled: false` while the flag is off).
  marketDataTier: (symbol?: string, exchange = "NSE") =>
    request<DataTierResponse>(`/market-data/data-tier${symbol ? `?symbol=${encodeURIComponent(symbol)}&exchange=${encodeURIComponent(exchange)}` : ""}`),
  // Phase AN: the live chart's last price (tick > quote with staleness > bare LTP).
  marketDataLtp: (symbol: string, exchange = "NSE", broker?: string) =>
    request<LtpResponse>(`/market-data/ltp?symbol=${encodeURIComponent(symbol)}&exchange=${encodeURIComponent(exchange)}${broker ? `&broker=${encodeURIComponent(broker)}` : ""}`),
  /** `before` (YYYY-MM-DD, IST): older history ending the day before it - a chart scrolled back past its oldest bar. */
  /** UI2-4a2 `v2` (the v2 chart only): `forming` adds today's day / week / month bar, `volume_from_future` an index's
   * volume from its near-month future. Left out, the request is exactly as before. */
  marketDataCandles: (symbols: string[], timeframe: string, lookbackDays: number, exchange = "NSE", broker?: string, before?: string,
                      v2?: { forming: boolean; volume_from_future: boolean }, signal?: AbortSignal) =>
    // LIVE-CHART: `signal` (optional) lets a chart that stops (another symbol, Try again, leaving the page) end its read.
    request<CandlesResponse>("/market-data/candles", { method: "POST", body: JSON.stringify({ symbols, timeframe, lookback_days: lookbackDays, exchange, broker: broker ?? null, before: before ?? null, ...v2 }),
      ...(signal ? { signal } : {}) }),
  // Phase Z: factor and risk models.
  quantFactors: (symbols: QuantSymbolInput[], weights?: Record<string, number>, useFundamentals = true) =>
    request<FactorTable>("/quant/factors", { method: "POST", body: JSON.stringify({ symbols, weights: weights ?? null, use_fundamentals: useFundamentals }) }),
  quantRisk: (symbols: QuantSymbolInput[], weights?: Record<string, number>, benchmark?: string) =>
    request<QuantRisk>("/quant/risk", { method: "POST", body: JSON.stringify({ symbols, weights: weights ?? null, benchmark: benchmark ?? null }) }),
  quantExposure: (symbols: QuantSymbolInput[], weights?: Record<string, number>) =>
    request<QuantExposure>("/quant/exposure", { method: "POST", body: JSON.stringify({ symbols, weights: weights ?? null }) }),
  scannerAiRead: (scanRequest: ScannerRequest, result: ScannerResult, language: "en" = "en") =>
    request<ScanRead>("/scanner/ai/read", { method: "POST", body: JSON.stringify({ request: scanRequest, result, language }) }),

  listNewsEvents: (filters?: { category?: NewsEventCategory; symbol?: string; since?: string; origin?: "MANUAL" | "FEED" }) => {
    const params = new URLSearchParams();
    if (filters?.category) params.set("category", filters.category);
    if (filters?.symbol) params.set("symbol", filters.symbol);
    if (filters?.since) params.set("since", filters.since);
    if (filters?.origin) params.set("origin", filters.origin);
    const qs = params.toString();
    return request<NewsEventResponse[]>(`/news-events${qs ? `?${qs}` : ""}`);
  },

  createNewsEvent: (event: NewsEvent) =>
    request<NewsEventResponse>("/news-events", { method: "POST", body: JSON.stringify(event) }),

  deleteNewsEvent: (id: number) =>
    request<void>(`/news-events/${id}`, { method: "DELETE" }),
  // Phase BB: the live news feed
  newsFeedStatus: () => request<NewsFeedStatus>("/news-feed/status"),
  setNewsFeedSource: (id: string, on: boolean) => request<{ sources: NewsFeedSource[] }>(`/news-feed/sources/${id}`, { method: "PUT", body: JSON.stringify({ on }) }),
  refreshNewsFeed: () => request<NewsFeedStatus["last_run"]>("/news-feed/refresh", { method: "POST" }),
  newsFeedItems: (hours = 24, minSeverity = 1) => request<NewsFeedItem[]>(`/news-feed/items?hours=${hours}&min_severity=${minSeverity}`),
  // Phase BD-2: verdicts on feed items and the organisation's news trust; the weekly thesis scoreboard.
  newsFeedback: (itemId: number, verdict: NewsVerdict, note?: string) =>
    request<{ item_id: number; verdict: NewsVerdict; trust: NewsTrust }>(`/news-feed/items/${itemId}/feedback`, { method: "POST", body: JSON.stringify({ verdict, note }) }),
  newsFeedbackMine: async (ids: number[]) => {
    const verdicts: Record<string, NewsVerdict> = {};
    for (let i = 0; i < ids.length; i += 200) {          // the server takes at most 200 ids per call
      const r = await request<{ verdicts: Record<string, NewsVerdict> }>("/news-feed/feedback/mine", { method: "POST", body: JSON.stringify({ ids: ids.slice(i, i + 200) }) });
      Object.assign(verdicts, r.verdicts);
    }
    return { verdicts };
  },
  newsFeedbackSummary: () => request<NewsFeedbackSummary>("/news-feed/feedback/summary"),
  aiThesisReport: () => request<ThesisWeeklyReport>("/ai/thesis/report"),
  classifyNewsFeed: () => request<{ classified: number; proposals: number; skipped?: string }>("/news-feed/classify", { method: "POST" }),

  listInstruments: () => request<ContractSpec[]>("/instruments"),

  // --- Autonomous trading core ---

  brokerTokenStatus: () => request<BrokerTokenInfo[]>("/broker/token-status"),
  // BRK-1 C: the values the connect guide copies into the broker (AiAlgoDesk's redirect address, the server IP).
  brokerSpecs: () => request<BrokerSpecsReadonly>("/broker/specs"),

  upstoxRedirectUrl: () => request<UpstoxRedirectInfo>("/broker/upstox/redirect-url"),
  upstoxOAuthStart: (accountLabel = "primary") =>
    request<{ authorization_url: string }>(`/broker/upstox/oauth/start?account_label=${encodeURIComponent(accountLabel)}`),
  // BRK-1 B: the daily login of Kite and Fyers - the broker's page opens and returns to AiAlgoDesk's own callback (nothing pasted).
  brokerOAuthStart: (name: "zerodha" | "fyers", accountLabel = "primary") =>
    request<{ authorization_url: string }>(`/broker/${name}/oauth/start?account_label=${encodeURIComponent(accountLabel)}`),
  // Paste-the-code daily login (Fyers, Kite) - BRK-1 B: the hidden fallback: open the broker's page, then exchange the pasted code.
  brokerLoginUrl: (name: string, accountLabel = "primary") =>
    request<BrokerLoginUrl>(`/broker/${name}/login-url?account_label=${encodeURIComponent(accountLabel)}`),
  brokerLoginCode: (name: string, code: string, accountLabel = "primary") =>
    request<BrokerTokenInfo>(`/broker/${name}/login-code?account_label=${encodeURIComponent(accountLabel)}`, { method: "POST", body: JSON.stringify({ code }) }),

  positionGreeks: () => request<PositionGreeks>("/positions/greeks"),
  // N1 F3 (flag portfolio_risk): the caller's own PAPER book as a risk view (typed in portfolio/model.ts).
  portfolioRisk: () => request<unknown>("/portfolio/risk"),

  reconciliationStatus: () => request<ReconciliationStatus>("/reconciliation/status"),
  runReconciliation: (brokerName: string) =>
    request<ReconciliationReport>(`/reconciliation/${brokerName}`, { method: "POST" }),

  workerStatus: () => request<WorkerStatus>("/system/worker-status"),

  listDeployments: (includeStopped = false) =>
    request<Deployment[]>(`/deployments${includeStopped ? "?include_stopped=true" : ""}`),

  createDeployment: (body: DeploymentCreateRequest) =>
    request<Deployment>("/deployments", { method: "POST", body: JSON.stringify(body) }),

  previewContract: (body: ContractRules & { symbol: string; spot?: number | null }) =>
    request<ContractPreview>("/deployments/preview-contract", { method: "POST", body: JSON.stringify(body) }),

  pauseDeployment: (id: number, reason = "") =>
    request<Deployment>(`/deployments/${id}/pause`, { method: "POST", body: JSON.stringify({ reason }) }),

  resumeDeployment: (id: number) => request<Deployment>(`/deployments/${id}/resume`, { method: "POST" }),

  stopDeployment: (id: number, reason = "") =>
    request<Deployment>(`/deployments/${id}/stop`, { method: "POST", body: JSON.stringify({ reason }) }),

  deleteDeployment: (id: number) => request<void>(`/deployments/${id}`, { method: "DELETE" }),

  /** AUD-T3: the bot's last closed bars with the reason it did or did not trade (404 while `why_no_trade` is off). */
  whyNoTrade: (id: number) => request<{ deployment_id: number; rows: WhyRow[] }>(`/deployments/${id}/why`),

  /** AUD-T7: the caller's own closed trades' charges vs gross P&L, this year and month (404 while `cost_meter` is off). */
  costMeter: () => request<CostMeter>("/trades/cost-meter"),
  // Owner 14 Nov "Ho" (flags ui_v2 + broker_book): his own broker's positions / holdings / today's orders, read-only.
  brokerBook: (parts: readonly BrokerBookPart[], refresh = false) =>
    request<BrokerBook>(`/me/broker-book?parts=${parts.join(",")}${refresh ? "&refresh=true" : ""}`),
  /** AUD-T4: the caller's own paper report card (closed PAPER trades per bot and per strategy; 404 while `paper_report_card` is off). */
  paperReportCard: () => request<PaperReportCard>("/paper/report-card"),

  // --- Alert delivery ---

  // ---- Phase M: platform controls, portfolio, degradation, incidents, optimisation
  systemStatus: () => request<SystemStatus>("/system/status"),
  adminControls: () => request<SystemStatus>("/admin/controls"),
  adminSetMaintenance: (on: boolean, message?: string) =>
    request<SystemStatus>("/admin/controls/maintenance", { method: "PUT", body: JSON.stringify({ on, message }) }),
  adminSetDisabledBrokers: (names: string[]) =>
    request<SystemStatus>("/admin/controls/brokers", { method: "PUT", body: JSON.stringify({ names }) }),
  // ---- Phase V1: Risk Guardian
  guardianStatus: () => request<GuardianStatus>("/risk-guardian/status"),
  riskCeilings: () => request<RiskCeilings>("/risk-settings/ceilings"),
  /** CP6-15: the losses-in-a-row pause now, and "Resume after losses in a row" (only under "Pause until I resume"). */
  lossStreak: () => request<LossStreakStatus>("/risk-settings/loss-streak"),
  resumeLossStreak: () => request<LossStreakStatus>("/risk-settings/loss-streak/resume", { method: "POST" }),
  listMarketEvents: (from?: string, to?: string) => {
    const params = new URLSearchParams();
    if (from) params.set("from", from);
    if (to) params.set("to", to);
    const qs = params.toString();
    return request<MarketEvent[]>(`/risk-guardian/events${qs ? `?${qs}` : ""}`);
  },
  createMarketEvent: (body: MarketEventRequest) => request<MarketEvent>("/risk-guardian/events", { method: "POST", body: JSON.stringify(body) }),
  deleteMarketEvent: (id: number) => request<void>(`/risk-guardian/events/${id}`, { method: "DELETE" }),
  // M68 PR-5 (TS1-048): every key, null = no ceiling; `tenantId` = one team (organisation), none = every organisation
  adminRiskCeilings: (tenantId?: number | null) =>
    request<RiskCeilings>(`/admin/controls/risk-ceilings${tenantId != null ? `?tenant_id=${tenantId}` : ""}`),
  adminSetRiskCeilings: (values: Record<string, number | null>, tenantId?: number | null) =>
    request<RiskCeilings>("/admin/controls/risk-ceilings", { method: "PUT", body: JSON.stringify({ values, tenant_id: tenantId ?? null }) }),
  // ---- Phase N: scopes, email verification, feature flags, encryption status
  scopeCatalogue: () => request<ScopeCatalogueEntry[]>("/auth/scopes"),
  memberScopes: (memberId: number) => request<MemberScopes>(`/team/members/${memberId}/scopes`),
  setMemberScopes: (memberId: number, deny: string[], grant: string[]) =>
    request<MemberScopes>(`/team/members/${memberId}/scopes`, { method: "PUT", body: JSON.stringify({ deny, grant }) }),
  resendVerification: () => request<VerificationSendResult>("/auth/verify-email/resend", { method: "POST" }),
  verifyEmail: (token: string) => request<UserResponse>(`/auth/verify-email/${encodeURIComponent(token)}`, { method: "POST" }),
  adminVerifyEmail: (memberId: number) => request<{ id: number; email_verified: boolean }>(`/team/members/${memberId}/verify-email`, { method: "POST" }),
  // UI2-1 review R2-1: the shell waits on this read; a server that never answers makes it fail (and so answer "off",
  // today's shell) instead of hanging. AbortSignal.timeout is missing only in old browsers (no limit there; the shell's
  // own SHELL_WAIT_MS cap still applies).
  myFeatures: () => request<TenantFeatures>("/system/features",
    typeof AbortSignal !== "undefined" && typeof AbortSignal.timeout === "function" ? { signal: AbortSignal.timeout(FEATURES_TIMEOUT_MS) } : undefined),
  adminFlags: () => request<FeatureFlags>("/admin/controls/flags"),
  // M55 S1: `confirm` is the owner's typed confirmation for switching LIVE on (left out when not given).
  adminSetFlag: (name: string, on: boolean, tenants: number[] = [], confirm?: string) =>
    request<FeatureFlags>(`/admin/controls/flags/${name}`, { method: "PUT", body: JSON.stringify({ on, tenants, confirm }) }),
  // M55 S1b: the owner grants (or revokes) LIVE for one organisation, with the typed confirmation.
  adminSetLiveOrg: (tenantId: number, granted: boolean, confirm: string) =>
    request<FeatureFlags>(`/admin/controls/live-orgs/${tenantId}`, { method: "PUT", body: JSON.stringify({ granted, confirm }) }),
  adminEncryptionStatus: () => request<EncryptionStatus>("/system/encryption"),
  disableMemberTrading: (memberId: number, reason: string) =>
    request<{ id: number; trading_disabled_reason: string | null }>(`/team/members/${memberId}/trading-disable`, { method: "POST", body: JSON.stringify({ reason }) }),
  enableMemberTrading: (memberId: number) =>
    request<{ id: number; trading_disabled_reason: string | null }>(`/team/members/${memberId}/trading-enable`, { method: "POST" }),
  /** REV-H4: `mine` reads only the caller's own open trades (the scope of `/positions?mine=true`). */
  portfolioExposure: (livePrices = true, mine = false) =>
    request<PortfolioExposure>(`/portfolio/exposure?live_prices=${livePrices}${mine ? "&mine=true" : ""}`),
  // UI2-2: the v2 dashboard's market strip - three indices and the market state in one read-only call.
  // CP-UX CU2: the Copilot's numbers strip adds SENSEX (BSE) with `sensex`.
  // TODAY-GIFT: the Today card asks for GIFT NIFTY too (`gift`); the Copilot strip for SENSEX (`sensex`).
  marketStrip: (opts: { sensex?: boolean; gift?: boolean } = {}) => {
    const q = [opts.sensex && "sensex=true", opts.gift && "gift=true"].filter(Boolean).join("&");
    return request<MarketStrip>(q ? `/market/strip?${q}` : "/market/strip");
  },
  // AUD-T1: My day in one card (app/today/routes.py; flags ui_v2 + my_day_card, 404 while off). Read-only.
  myDay: () => request<MyDay>("/today/my-day"),
  // MO4: the daily rhythm (app/rhythm/routes.py; flags ui_v2 + daily_rhythm, 404 while off).
  rhythmToday: (kind?: RhythmKind) => request<RhythmToday>(`/rhythm/today${kind ? `?kind=${kind}` : ""}`),
  rhythmSettings: () => request<RhythmSettings>("/rhythm/settings"),
  saveRhythmSettings: (prefs: RhythmPrefs) => request<RhythmSettings>("/rhythm/settings", { method: "PUT", body: JSON.stringify(prefs) }),
  analyticsDegradation: () => request<DegradationReport>("/analytics/degradation"),
  // REV-1 M2: the Performance page - the signed-in user's own trades only (/analytics/* count the whole organisation).
  performanceSummary: () => request<AnalyticsSummary>("/performance/summary"),
  performanceVsBacktest: () => request<DegradationReport>("/performance/vs-backtest"),
  updateTradeJournal: (tradeId: number, body: { notes?: string | null; tags?: string[] | null }) =>
    request<TradeRecord>(`/trades/${tradeId}/journal`, { method: "PATCH", body: JSON.stringify(body) }),
  // Z10-e: the staged beta rollout (SUPER_ADMIN, MFA). Moving up is one stage at a time with a reason; audited.
  adminBetaCohort: () => request<BetaCohort>("/admin/beta/cohort"),
  adminSetBetaStage: (stage: number, reason?: string) =>
    request<BetaCohort>("/admin/beta/cohort/stage", { method: "PUT", body: JSON.stringify({ stage, reason: reason || undefined }) }),
  adminIncidents: (status?: string) => request<Incident[]>(`/admin/incidents${status ? `?status=${status}` : ""}`),
  adminCreateIncident: (body: { title: string; severity: string; summary?: string; tenant_id?: number | null; public_note?: string }) =>
    request<Incident>("/admin/incidents", { method: "POST", body: JSON.stringify(body) }),
  adminUpdateIncident: (id: number, body: Partial<Pick<Incident, "status" | "summary" | "root_cause" | "actions_taken" | "data_loss_minutes" | "downtime_minutes">> & { public_note?: string }) =>
    request<Incident>(`/admin/incidents/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  backtestOptimize: (strategyId: string, symbol: string, baseTimeframe: string, candles: OHLCVBar[], paramGrid: Record<string, (number | string)[]>, metric = "net_pnl", split = 0.7) =>
    request<OptimizeResult>("/backtest/optimize", { method: "POST", body: JSON.stringify({ strategy_id: strategyId, symbol, base_timeframe: baseTimeframe, candles, param_grid: paramGrid, metric, split }) }),
  // ---- Phase L: AI layer
  aiProvider: () => request<AiProviderConfig>("/ai/provider"),
  aiAcknowledgement: () => request<AiAcknowledgement>("/ai/acknowledgement"),
  aiAcceptAcknowledgement: (version: string, language: "en" = "en") =>
    request<AiAcknowledgement>("/ai/acknowledgement", { method: "POST", body: JSON.stringify({ version, language }) }),
  aiSaveProvider: (body: { provider: string; model?: string | null; api_key?: string | null; enabled?: boolean; data_consent?: boolean; language?: "en" }) =>
    request<AiProviderConfig>("/ai/provider", { method: "PUT", body: JSON.stringify(body) }),
  aiDeleteProvider: () => request<void>("/ai/provider", { method: "DELETE" }),
  // BYOK-V1: the user's own AI key for Vision (404 while the operator flag vision_byok is off). The key is sent once and
  // never comes back - responses carry only its hint.
  byokStatus: () => request<ByokStatus>("/ai/byok/status"),
  byokSaveKey: (provider: ByokProviderName, api_key: string, model?: string | null) =>
    request<ByokStatus>("/ai/byok/key", { method: "PUT", body: JSON.stringify({ provider, api_key, ...(model ? { model } : {}) }) }),
  byokDeleteKey: (provider: ByokProviderName) => request<ByokStatus>(`/ai/byok/key/${provider}`, { method: "DELETE" }),
  byokTestKey: (provider: ByokProviderName) => request<ByokTestResponse>(`/ai/byok/test/${provider}`, { method: "POST" }),
  byokSavePrefs: (body: ByokPrefsInput) => request<ByokStatus>("/ai/byok/prefs", { method: "PUT", body: JSON.stringify(body) }),
  // BYOK-V2: the caller's own Vision reports on proposals (404 while vision_byok is off).
  byokReports: (actionId?: number) => request<VisionReportsResponse>(`/ai/byok/reports${actionId ? `?action_id=${actionId}` : ""}`),
  /** BYOK-V3: the caller's own reports of one kind (scan_alert / daily_review) or for one scan-alert notification. */
  byokReportsBy: (q: { kind?: VisionSubjectKind; notificationId?: number }) => {
    const params = new URLSearchParams();
    if (q.kind) params.set("kind", q.kind);
    if (q.notificationId) params.set("notification_id", String(q.notificationId));
    return request<VisionReportsResponse>(`/ai/byok/reports?${params.toString()}`);
  },
  byokDeleteReport: (id: number) => request<{ deleted: number }>(`/ai/byok/reports/${id}`, { method: "DELETE" }),
  // Settings redesign A: "Connect AI in one paste" (404 while ai_one_key is off). The key is sent once and never comes back.
  aiConnection: () => request<AiConnection>("/ai/byok/connection"),
  aiConnect: (body: { api_key: string; provider?: AiProviderName; consent: boolean; account_id?: string }) =>
    request<AiConnection>("/ai/byok/connect", { method: "POST", body: JSON.stringify(body) }),
  aiDisconnect: () => request<AiConnection>("/ai/byok/connection", { method: "DELETE" }),
  aiSaveLimits: (body: { daily_inr?: number; monthly_inr?: number }) =>
    request<AiConnection>("/ai/byok/limits", { method: "PUT", body: JSON.stringify(body) }),
  aiAcknowledge: (kind: "consent" | "paid_plan") => request<AiConnection>("/ai/byok/acknowledge", { method: "POST", body: JSON.stringify({ kind }) }),
  aiCopyTenantKey: (consent: boolean) => request<AiConnection>("/ai/byok/copy-tenant-key", { method: "POST", body: JSON.stringify({ consent }) }),
  aiGenerate: (prompt: string, opts: { language?: "en"; regime?: string | null; symbol?: string | null } = {}, signal?: AbortSignal) =>
    request<AiStrategyDraft>("/ai/drafts", { method: "POST", body: JSON.stringify({ prompt, ...opts }), signal }),
  aiContext: (language?: "en", regime?: string | null, symbol?: string | null) => {
    const params = new URLSearchParams();
    if (language) params.set("language", language);
    if (regime) params.set("regime", regime);
    if (symbol) params.set("symbol", symbol);
    const qs = params.toString();
    return request<{ prompt_version: string; context: Record<string, unknown> }>(`/ai/context${qs ? `?${qs}` : ""}`);
  },
  aiDrafts: () => request<AiStrategyDraft[]>("/ai/drafts"),
  aiDraft: (id: number) => request<AiStrategyDraft>(`/ai/drafts/${id}`),
  aiBacktestDraft: (id: number, symbol: string, base_timeframe: string, candles: OHLCVBar[], data_source = "sample", signal?: AbortSignal) =>
    request<{ draft: AiStrategyDraft; run: BacktestRunSummary; result: BacktestResult; prices?: { line: string } | null }>(`/ai/drafts/${id}/backtest`, {
      method: "POST", body: JSON.stringify({ symbol, base_timeframe, ...evidenceBody(candles, data_source) }), signal,
    }),
  aiApproveDraft: (id: number, name?: string, acceptRisk = false) =>
    request<{ draft: AiStrategyDraft; custom_strategy_id: number; strategy_id: string; origin: string }>(`/ai/drafts/${id}/approve`, { method: "POST", body: JSON.stringify({ name, accept_risk: acceptRisk }) }),
  aiRejectDraft: (id: number, note?: string) => request<AiStrategyDraft>(`/ai/drafts/${id}/reject`, { method: "POST", body: JSON.stringify({ note }) }),
  // Phase AP: the strategy interview.
  aiInterviewStart: (prompt: string) =>
    request<InterviewStart>("/ai/interview/start", { method: "POST", body: JSON.stringify({ prompt }) }),
  aiInterviewPlan: (answers: Record<string, string | number>, baseTimeframe: string, candles: OHLCVBar[], dataSource: string, signal?: AbortSignal, lookbackDays?: number) =>
    request<InterviewPlan>("/ai/interview/plan", { method: "POST", body: JSON.stringify({
      answers, base_timeframe: baseTimeframe, ...evidenceBody(candles, dataSource, lookbackDays) }), signal }),
  aiInterviewRefine: (answers: Record<string, string | number>, baseTimeframe: string, candles: OHLCVBar[], dataSource: string,
                      feedback: string[], optionId: string, strategyId: string | null, signal?: AbortSignal, lookbackDays?: number) =>
    request<InterviewPlan>("/ai/interview/refine", { method: "POST", body: JSON.stringify({
      answers, base_timeframe: baseTimeframe, ...evidenceBody(candles, dataSource, lookbackDays), feedback, option_id: optionId, strategy_id: strategyId }), signal }),
  aiInterviewChoose: (answers: Record<string, string | number>, optionId: string, strategyId: string | null) =>
    request<{ preferences: unknown }>("/ai/interview/choose", { method: "POST", body: JSON.stringify({ answers, option_id: optionId, strategy_id: strategyId }) }),
  aiProfileDelete: () => request<void>("/ai/profile", { method: "DELETE" }),
  aiMarketMemory: () => request<MarketMemory>("/ai/market-memory"),
  // Phase BD-lite: the market thesis (shadow overlay only) and its scoreboard.
  aiThesis: (symbol: string, language: "en" = "en", refresh = false) =>
    request<MarketThesis>(`/ai/thesis/${encodeURIComponent(symbol)}?language=${language}${refresh ? "&refresh=true" : ""}`),
  aiThesisHistory: (symbol?: string, limit = 30) =>
    request<ThesisHistory>(`/ai/thesis/history?limit=${limit}${symbol ? `&symbol=${encodeURIComponent(symbol)}` : ""}`),
  aiMarketMemoryRefresh: (symbols?: string[]) =>
    request<MarketMemory>("/ai/market-memory/refresh", { method: "POST", body: JSON.stringify({ symbols: symbols ?? null }) }),
  // Phase AW: the strategist.
  aiStrategistStudy: (body: { symbol: string; candles?: OHLCVBar[]; broker?: string; language: "en" }) =>
    request<MarketStudy>("/ai/strategist/study", { method: "POST", body: JSON.stringify(body) }),
  aiStrategistBuild: (body: { symbol: string; candles?: OHLCVBar[]; broker?: string; style: "intraday" | "scalping"; direction: "auto" | "long" | "short" | "both"; language: "en"; request?: string }, signal?: AbortSignal) =>
    request<StrategistResult>("/ai/strategist/build", { method: "POST", body: JSON.stringify(body), signal }),
  // Phase BF: what a plain-words request means to the strategist (English only).
  aiStrategistParse: (text: string, symbol: string, language: "en" = "en") =>
    request<StrategistRequestParsed>("/ai/strategist/parse", { method: "POST", body: JSON.stringify({ request: text, symbol: symbol.trim() || null, language }) }),
  // P0.8 / A3: the server's candidate id plus the human's risk acceptance; a config typed by the browser is not accepted.
  aiStrategistAdopt: (candidateId: number, name: string, acceptRisk: boolean) =>
    request<{ strategy_id: string; name: string; candidate_id: number; deployment: DeploymentCreateRequest; suggested_exits?: SuggestedExits; compliance: { ok: boolean; user_must_accept: Record<string, string> } }>(
      "/ai/strategist/adopt", { method: "POST", body: JSON.stringify({ candidate_id: candidateId, name, accept_risk: acceptRisk }) }),
  aiInterviewDeploy: (candidateId: number, acceptRisk: boolean, acceptSuggested = false) =>
    request<{ candidate_id: number; deployment: Deployment; mode: "PAPER" }>("/ai/interview/deploy", { method: "POST",
      body: JSON.stringify({ candidate_id: candidateId, accept_risk: acceptRisk, accept_suggested: acceptSuggested }) }),
  // Phase AV: the Copilot home.
  aiBrief: (language: "en" = "en") => request<DailyBrief>(`/ai/brief?language=${language}`),
  aiCoach: (language: "en" = "en", days = 30, mode: "ALL" | "PAPER" | "LIVE" = "ALL") =>
    request<CoachReview>(`/ai/coach?language=${language}&days=${days}&mode=${mode}`),
  aiCopilot: (message: string, language?: "en", signal?: AbortSignal) =>
    request<CopilotReply>("/ai/copilot", { method: "POST", body: JSON.stringify({ message, language: language ?? null }), signal }),
  aiAsk: (question: string, language?: "en") =>
    request<GuideAnswer>("/ai/ask", { method: "POST", body: JSON.stringify({ question, language: language ?? null }) }),
  aiConcepts: (language: "en" = "en") => request<{ concepts: GuideConcept[] }>(`/ai/concepts?language=${language}`),
  aiConcept: (id: string, language: "en" = "en") => request<GuideConcept>(`/ai/concepts/${encodeURIComponent(id)}?language=${language}`),
  aiAnalyze: (symbol: string, exchange = "NSE", language?: "en", signal?: AbortSignal) =>
    request<MultiViewAnalysis>("/ai/analyze", { method: "POST", body: JSON.stringify({ symbol, exchange, ...(language ? { language } : {}) }), signal }),
  aiResearchList: () => request<{ studies: ResearchStudy[] }>("/ai/research"),
  aiResearchCreate: (body: { idea: string; symbol: string; timeframe: string; max_drafts: number }) =>
    request<ResearchStudy>("/ai/research", { method: "POST", body: JSON.stringify(body) }),
  aiResearchGet: (studyId: string) => request<ResearchStudyDetail>(`/ai/research/${encodeURIComponent(studyId)}`),
  aiRegime: (candles: OHLCVBar[]) => request<Regime>("/ai/regime", { method: "POST", body: JSON.stringify({ candles }) }),
  aiActions: (status?: string) => request<AiAction[]>(`/ai/actions${status ? `?status=${status}` : ""}`),
  aiApproveAction: (id: number, note?: string) => request<AiAction>(`/ai/actions/${id}/approve`, { method: "POST", body: JSON.stringify({ note }) }),
  aiRejectAction: (id: number, note?: string) => request<AiAction>(`/ai/actions/${id}/reject`, { method: "POST", body: JSON.stringify({ note }) }),
  aiSnoozeAction: (id: number, snooze: { minutes: number } | { until: string }) =>
    request<AiAction>(`/ai/actions/${id}/snooze`, { method: "POST", body: JSON.stringify(snooze) }),
  // ---- Phase K: billing, API keys, marketplace
  billingPlans: () => request<PlanCatalogueEntry[]>("/billing/plans"),
  billingOverview: () => request<BillingOverview>("/billing"),
  billingSubscribe: (plan_id: string, billing_cycle: "MONTHLY" | "YEARLY") =>
    request<Subscription>("/billing/subscribe", { method: "POST", body: JSON.stringify({ plan_id, billing_cycle }) }),
  billingCancel: (immediately: boolean) =>
    request<Subscription>("/billing/cancel", { method: "POST", body: JSON.stringify({ immediately }) }),
  billingTransactions: () => request<BillingTransaction[]>("/billing/transactions"),
  billingUsage: (days = 30) => request<Record<string, number>>(`/billing/usage?days=${days}`),
  adminRecordPayment: (tenantId: number, amount: number, reference?: string) =>
    request<Subscription>(`/admin/billing/${tenantId}/payment`, { method: "POST", body: JSON.stringify({ amount, reference }) }),
  listApiKeys: () => request<ApiKey[]>("/api-keys"),
  apiKeyScopes: () => request<Record<string, string>>("/api-keys/scopes"),
  createApiKey: (body: { name: string; scopes: string[]; rate_limit_per_minute: number; expires_in_days?: number | null }) =>
    request<ApiKey>("/api-keys", { method: "POST", body: JSON.stringify(body) }),
  revokeApiKey: (id: number) => request<void>(`/api-keys/${id}`, { method: "DELETE" }),
  marketplace: () => request<MarketplaceListing[]>("/marketplace"),
  marketplaceListing: (id: number) => request<MarketplaceListing>(`/marketplace/${id}`),
  marketplaceMine: () => request<MarketplaceListing[]>("/marketplace/listings/mine"),
  marketplaceSubscriptions: () => request<MarketplaceSubscription[]>("/marketplace/subscriptions"),
  marketplaceCreate: (body: { custom_strategy_id: number; title: string; description: string; methodology?: string | null; backtest_run_id?: number | null; version_number?: number | null; price?: number }) =>
    request<MarketplaceListing>("/marketplace/listings", { method: "POST", body: JSON.stringify(body) }),
  // Phase X: revenue share.
  marketplaceSetPrice: (id: number, price: number) => request<MarketplaceListing>(`/marketplace/listings/${id}/price`, { method: "PUT", body: JSON.stringify({ price }) }),
  marketplaceTerms: () => request<MarketplaceTerms>("/marketplace/terms"),
  marketplacePurchases: () => request<MarketplaceCharge[]>("/marketplace/purchases"),
  marketplaceEarnings: () => request<MarketplaceEarnings>("/marketplace/earnings"),
  marketplaceRequestPayout: (destination: string) => request<MarketplacePayout>("/marketplace/payouts", { method: "POST", body: JSON.stringify({ destination }) }),
  adminMarketplaceCharges: (status?: string) => request<MarketplaceCharge[]>(`/admin/marketplace/charges${status ? `?status=${status}` : ""}`),
  adminMarketplaceChargePaid: (id: number, reference: string) => request<MarketplaceCharge>(`/admin/marketplace/charges/${id}/paid`, { method: "POST", body: JSON.stringify({ reference }) }),
  adminMarketplaceChargeVoid: (id: number, note: string) => request<MarketplaceCharge>(`/admin/marketplace/charges/${id}/void`, { method: "POST", body: JSON.stringify({ note }) }),
  adminMarketplacePayouts: (status?: string) => request<MarketplacePayout[]>(`/admin/marketplace/payouts${status ? `?status=${status}` : ""}`),
  adminMarketplacePayoutDestination: (id: number) => request<{ id: number; destination: string }>(`/admin/marketplace/payouts/${id}/destination`),
  adminMarketplacePayoutSettle: (id: number, paid: boolean, reference?: string, note?: string) =>
    request<MarketplacePayout>(`/admin/marketplace/payouts/${id}/${paid ? "paid" : "reject"}`, { method: "POST", body: JSON.stringify({ reference, note }) }),
  adminMarketplaceRevenue: () => request<MarketplaceRevenue>("/admin/marketplace/revenue"),
  adminMarketplaceTerms: () => request<MarketplaceTerms>("/admin/controls/marketplace-terms"),
  adminSetMarketplaceTerms: (values: Record<string, number>) => request<MarketplaceTerms>("/admin/controls/marketplace-terms", { method: "PUT", body: JSON.stringify({ values }) }),
  marketplaceSubmit: (id: number) => request<MarketplaceListing>(`/marketplace/listings/${id}/submit`, { method: "POST" }),
  marketplaceUnlist: (id: number) => request<MarketplaceListing>(`/marketplace/listings/${id}/unlist`, { method: "POST" }),
  marketplaceSubscribe: (id: number) => request<MarketplacePurchaseResponse>(`/marketplace/${id}/subscribe`, { method: "POST" }),
  marketplaceUnsubscribe: (id: number) => request<void>(`/marketplace/${id}/unsubscribe`, { method: "POST" }),
  adminMarketplacePending: () => request<MarketplaceListing[]>("/admin/marketplace/pending"),
  adminMarketplaceReview: (id: number, publish: boolean, note?: string) =>
    request<MarketplaceListing>(`/admin/marketplace/${id}/${publish ? "publish" : "reject"}`, { method: "POST", body: JSON.stringify({ note }) }),
  listAlertChannels: () => request<AlertChannel[]>("/alert-channels"),

  upsertAlertChannel: (type: string, body: AlertChannelUpsert) =>
    request<AlertChannel>(`/alert-channels/${type}`, { method: "PUT", body: JSON.stringify(body) }),

  deleteAlertChannel: (type: string) => request<void>(`/alert-channels/${type}`, { method: "DELETE" }),

  // B8: `accepting` is false while the server runs on a throwaway VAPID key in production; `message` says so plainly.
  pushPublicKey: () => request<{ public_key: string; configured: boolean; accepting?: boolean; message?: string | null }>("/alert-channels/push/public-key"),

  // B8 (flag mobile_push): the caller's own phones for notifications from the Android app.
  phoneDevices: () => request<PhoneDevices>("/mobile/devices"),
  registerPhone: (body: { token: string; platform: "android" | "ios"; label: string; app_version: string; kinds?: string[] }) =>
    request<PhoneDevice>("/mobile/devices", { method: "POST", body: JSON.stringify(body) }),
  updatePhone: (id: string, body: { label?: string; kinds?: string[] }) =>
    request<PhoneDevice>(`/mobile/devices/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify(body) }),
  removePhone: (id: string) => request<void>(`/mobile/devices/${encodeURIComponent(id)}`, { method: "DELETE" }),
  testPhone: (id: string) => request<{ ok: boolean; detail: string }>(`/mobile/devices/${encodeURIComponent(id)}/test`, { method: "POST" }),

  // AUD-G2.5 (flag alert_webhooks): the member's own signed webhooks; the secret comes back only from the add.
  alertWebhooks: () => request<AlertWebhookList>("/alert-webhooks"),
  addAlertWebhook: (body: { url: string; label?: string }) =>
    request<AlertWebhookCreated>("/alert-webhooks", { method: "POST", body: JSON.stringify(body) }),
  removeAlertWebhook: (id: string) => request<void>(`/alert-webhooks/${encodeURIComponent(id)}`, { method: "DELETE" }),
  testAlertWebhook: (id: string) => request<{ ok: boolean; detail: string }>(`/alert-webhooks/${encodeURIComponent(id)}/test`, { method: "POST" }),

  testAlertChannel: (type: string) =>
    request<{ ok: boolean; detail: string }>(`/alert-channels/${type}/test`, { method: "POST" }),

  listAlertDeliveries: (limit = 20) => request<AlertDelivery[]>(`/alert-channels/deliveries?limit=${limit}`),

  // S3c (ADR-0022): alert rules, delivery policy, dead letters, personal Telegram link and email opt-outs.
  listAlertRules: () => request<AlertRule[]>("/alerts/rules"),
  createAlertRule: (body: AlertRuleInput) => request<AlertRule>("/alerts/rules", { method: "POST", body: JSON.stringify(body) }),
  setAlertRuleStatus: (id: number, action: "pause" | "resume") => request<AlertRule>(`/alerts/rules/${id}/${action}`, { method: "POST" }),
  alertRuleEvents: (id: number, limit = 50) => request<AlertEventRow[]>(`/alerts/rules/${id}/events?limit=${limit}`),
  // N1 X1b (flag scan_then): a rule's Then template and the setups it sent to the caller (503 while the flag is off).
  ruleThen: (id: number) => request<ThenTemplate>(`/alerts/rules/${id}/then`),
  /** Review of X1b: every rule's Then in one read (rule id -> template) for the panel's chips. */
  allThen: () => request<{ templates: Record<string, ThenTemplate> }>("/alerts/then"),
  putRuleThen: (id: number, body: ThenBody) => request<ThenTemplate>(`/alerts/rules/${id}/then`, { method: "PUT", body: JSON.stringify(body) }),
  deleteRuleThen: (id: number) => request<ThenTemplate>(`/alerts/rules/${id}/then`, { method: "DELETE" }),
  // N1 X2: the template owner arms Auto PAPER (typed confirmation) / the owner or the organisation OWNER disarms it.
  armRuleThen: (id: number, confirm: string) => request<ThenTemplate>(`/alerts/rules/${id}/then/arm`, { method: "PUT", body: JSON.stringify({ confirm }) }),
  disarmRuleThen: (id: number) => request<ThenTemplate>(`/alerts/rules/${id}/then/arm`, { method: "DELETE" }),
  ruleThenIntents: (id: number, limit = 50) => request<ThenIntent[]>(`/alerts/rules/${id}/then/intents?limit=${limit}`),
  getNotificationPolicy: () => request<NotificationPolicy>("/alerts/policy"),
  putNotificationPolicy: (body: NotificationPolicy) => request<NotificationPolicy>("/alerts/policy", { method: "PUT", body: JSON.stringify(body) }),
  listDeadLetters: () => request<DeadLetter[]>("/alerts/dead-letters"),
  retryDelivery: (id: number) => request<{ id: number; status: string }>(`/alerts/deliveries/${id}/retry`, { method: "POST" }),
  telegramLinkStatus: () => request<{ linked: boolean; linked_at: string | null }>("/alerts/telegram/link"),
  telegramLinkCode: () => request<TelegramLinkCode>("/alerts/telegram/link-code", { method: "POST" }),
  // UX2 fix 5: Connect Telegram with the platform's bot (app/alerts/platform_bot_routes.py).
  telegramConnectState: () => request<TelegramConnectState>("/alerts/telegram/connect"),
  // TG-CAT: which kinds of message go to Telegram, and the market-hours switch (app/alerts/platform_bot_routes.py).
  telegramChoice: () => request<TelegramChoice>("/alerts/telegram/choice"),
  telegramSaveChoice: (body: TelegramChoiceInput) =>
    request<TelegramChoice>("/alerts/telegram/choice", { method: "PUT", body: JSON.stringify(body) }),
  telegramConnectStart: () => request<{ url: string; expires_at: string }>("/alerts/telegram/connect", { method: "POST" }),
  telegramUnlink: () => request<{ linked: boolean }>("/alerts/telegram/link", { method: "DELETE" }),
  listEmailOptOuts: () => request<EmailOptOut[]>("/alerts/email-opt-outs"),
  removeEmailOptOut: (id: number) => request<{ removed: number }>(`/alerts/email-opt-outs/${id}`, { method: "DELETE" }),

  // Phase BE: Telegram inbound (commands + PAPER approval buttons) - owner-only settings.
  telegramInboundStatus: () => request<TelegramInboundStatus>("/telegram/inbound/status"),
  telegramInboundConfigure: (body: { enabled: boolean; allowed_chat_ids: string[]; approvers?: { telegram_user_id: string; email: string }[] }) =>
    request<TelegramInboundStatus>("/telegram/inbound", { method: "PUT", body: JSON.stringify(body) }),
  telegramInboundRegister: () =>
    request<{ ok: boolean; description?: string | null; webhook_url: string }>("/telegram/inbound/register", { method: "POST" }),

  // --- Team ---

  getTenant: () => request<TenantInfo>("/team/tenant"),

  renameTenant: (name: string) => request<TenantInfo>("/team/tenant", { method: "PATCH", body: JSON.stringify({ name }) }),

  setTenantMfaPolicy: (requireMfaForLive: boolean) =>
    request<TenantInfo>("/team/tenant", { method: "PATCH", body: JSON.stringify({ require_mfa_for_live: requireMfaForLive }) }),

  setTenantBaseCurrency: (code: string) =>
    request<TenantInfo>("/team/tenant", { method: "PATCH", body: JSON.stringify({ base_currency: code }) }),
  setTenantRoutingPolicy: (policy: string) =>
    request<TenantInfo>("/team/tenant", { method: "PATCH", body: JSON.stringify({ default_routing_policy: policy }) }),
  taxYears: () => request<{ years: string[]; current: string }>("/tax/years"),
  taxReport: (fy: string, mode: string) => request<TaxReport>(`/tax/report?fy=${encodeURIComponent(fy)}&mode=${mode}`),
  taxReportCsvUrl: (fy: string, mode: string) => `${BASE}/tax/report.csv?fy=${encodeURIComponent(fy)}&mode=${mode}`,
  fxRates: () => request<{ rates: FxRate[]; supported: string[] }>("/fx/rates"),
  adminSetFxRate: (base: string, quote: string, rate: number, source = "manual") =>
    request<FxRate>("/admin/fx-rates", { method: "PUT", body: JSON.stringify({ base, quote, rate, source }) }),

  staticIps: () => request<StaticIpOverview>("/compliance/static-ips"),
  setStaticIp: (body: { broker_name: string; role: "PRIMARY" | "BACKUP"; ip: string; registered_at?: string | null }) =>
    request<StaticIp>("/compliance/static-ips", { method: "PUT", body: JSON.stringify(body) }),

  setTenantAlgoId: (algoId: string) =>
    request<TenantInfo>("/team/tenant", { method: "PATCH", body: JSON.stringify({ algo_id: algoId }) }),

  listMembers: () => request<TeamMember[]>("/team/members"),

  changeMemberRole: (id: number, role: string) =>
    request<TeamMember>(`/team/members/${id}`, { method: "PATCH", body: JSON.stringify({ role }) }),

  removeMember: (id: number) => request<void>(`/team/members/${id}`, { method: "DELETE" }),

  reactivateMember: (id: number) => request<TeamMember>(`/team/members/${id}/reactivate`, { method: "POST" }),

  eraseMember: (id: number, reason: string) =>
    request<void>(`/team/members/${id}/erase`, { method: "POST", body: JSON.stringify({ reason }) }),

  listInvites: () => request<TeamInvite[]>("/team/invites"),

  createInvite: (email: string, role: string) =>
    request<TeamInvite>("/team/invites", { method: "POST", body: JSON.stringify({ email, role }) }),

  revokeInvite: (id: number) => request<void>(`/team/invites/${id}`, { method: "DELETE" }),

  inviteInfo: (token: string) => request<InviteInfo>(`/auth/invite/${encodeURIComponent(token)}`),

  acceptInvite: (token: string, password: string, legal?: Record<string, LegalAckBody>) =>
    request<TokenResponse>(`/auth/invite/${encodeURIComponent(token)}/accept`, {
      method: "POST", body: JSON.stringify({ password, ...(legal ? { legal_acceptance: legal } : {}) }),
    }),

  // --- Platform admin ---

  adminOverview: () => request<AdminOverview>("/admin/overview"),

  adminPlans: () => request<AdminPlan[]>("/admin/plans"),

  adminTenants: (q = "") => request<AdminTenantSummary[]>(`/admin/tenants${q ? `?q=${encodeURIComponent(q)}` : ""}`),

  adminTenant: (id: number) => request<AdminTenantDetail>(`/admin/tenants/${id}`),

  adminUpdateTenant: (id: number, body: { plan?: string; status?: string; reason?: string }) =>
    request<AdminTenantSummary>(`/admin/tenants/${id}`, { method: "PATCH", body: JSON.stringify(body) }),

  adminAuditLogs: (tenantId?: number) =>
    request<PlatformAuditLog[]>(`/admin/audit-logs${tenantId ? `?tenant_id=${tenantId}` : ""}`),

  engageGlobalKillSwitch: (reason: string) =>
    request<unknown>("/kill-switch/global/engage", { method: "POST", body: JSON.stringify({ reason }) }),

  disengageGlobalKillSwitch: () => request<unknown>("/kill-switch/global/disengage", { method: "POST" }),
};
