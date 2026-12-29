export interface TokenResponse {
  access_token: string;
  token_type: string;
  refresh_token?: string | null;
  expires_in?: number | null;
  mfa_required?: boolean;
  mfa_token?: string | null;
}

export interface MfaStatus {
  enabled: boolean;
  enabled_at: string | null;
  pending_enrolment: boolean;
  backup_codes_remaining: number;
  session_verified: boolean;
  required_for_live: boolean;
}

export interface LoginEvent {
  id: number;
  success: boolean;
  reason: string;
  ip_address: string | null;
  user_agent: string | null;
  created_at: string;
}

export interface SessionInfo {
  id: number;
  current: boolean;
  ip_address: string | null;
  user_agent: string | null;
  created_at: string;
  last_used_at: string;
  expires_at: string;
}

export interface UserResponse {
  id: number;
  email: string;
  tenant_id: number;
  role: string;
  mfa_enabled?: boolean;
  email_verified?: boolean;
  scopes?: string[];
}

/** ORD-RANGE: GET /trades/counts - exact fill counts for an IST date range; `open_now` is not range-bound. */
export interface TradeFillCounts {
  fills: number;
  entries: number;
  exits: number;
  open_now: number;
}

export interface TradeRecord {
  id: number;
  regime_at_entry?: string | null;
  notes?: string | null;
  tags?: string[];
  /** M45 MB-7 (flags `ui_v2` + `multi_account`): the caller's own simulated PAPER account of this position, else null. */
  account_label?: string | null;
  /** UI-28 U2.4: the Trading bot that opened this trade (null: entered by hand or by a webhook). */
  deployment_id?: number | null;
  mode: string;
  symbol: string;
  strategy_id: string;
  direction: string;
  entry_time: string;
  entry_price: number;
  quantity: number;
  stop_loss: number;
  target1: number | null;
  target2: number | null;
  exit_time: string | null;
  exit_price: number | null;
  exit_reason: string | null;
  pnl: number | null;
  charges: number;
  instrument_kind?: InstrumentKind;
  exchange?: string | null;
  lot_size?: number | null;
  expiry?: string | null;
  option_position?: OptionPosition | null;
  premium_stop_pct?: number | null;
  underlying_symbol?: string | null;
  underlying_direction?: string | null;
  underlying_stop_loss?: number | null;
  underlying_target1?: number | null;
  underlying_target2?: number | null;
  expected_price?: number | null;
  slippage?: number | null;
  entry_latency_ms?: number | null;
  charges_source?: "ESTIMATED" | "CONTRACT_NOTE" | string;
  broker_order_id?: string | null;
  exit_order_id?: string | null;
  leg_group_id?: string | null;
  leg_role?: string | null;
  option_strategy?: string | null;
  group_meta?: StructureMetrics & { lots?: number; quantity?: number } | null;
}

export interface ContractNoteSummary {
  id: number;
  broker_name: string;
  filename: string;
  sha256: string;
  note_date: string | null;
  line_count: number;
  matched_lines: number;
  trades_updated: number;
  total_charges: number;
  uploaded_at: string;
}

export interface ContractNoteIngest {
  note_id: number | null;
  filename: string;
  sha256: string;
  lines: number;
  matched: number;
  applied: boolean;
  total_charges: number;
  trades_updated: { trade_id: number; symbol: string; old_charges: number; new_charges: number; old_pnl: number | null; new_pnl: number | null; legs: number }[];
  unmatched: { row: number; symbol: string; side: string; quantity: number; price: number; order_id: string | null; date: string | null; charges: number }[];
  warnings: string[];
}

export interface OHLCVBar {
  timestamp: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  /** VP-OI: open interest at the bar's close, where the broker sends it (an index carries its future's). */
  oi?: number | null;
}

export type SignalDirection = "LONG" | "SHORT" | "NO_TRADE";
export type SignalGrade = "A1" | "High Quality" | "Valid" | "Weak" | "No Trade";
export type StrategyCategory = "multi_timeframe" | "indicator_based";

export interface StrategyInfo {
  id: string;
  name: string;
  description: string;
  category: StrategyCategory;
  timeframes: string[];
  default_params: Record<string, unknown>;
  /** TPL-SCR-2: a built-in strategy retired from every list (its bots keep running and keep their name). */
  retired?: boolean;
}

export interface Signal {
  symbol: string;
  strategy_id: string;
  strategy_name: string;
  direction: SignalDirection;
  timestamp: string;
  entry: number | null;
  stop_loss: number | null;
  target1: number | null;
  target2: number | null;
  risk_reward: number | null;
  score: number;
  grade: SignalGrade;
  reasons: string[];
  timeframe_combo: string;
}

export interface ScoreComponent {
  pct: number;
  weight: number;
  contribution: number;
  note: string;
}

export interface EnrichedSignal {
  signal: Signal;
  composite_score: number;
  grade: SignalGrade;
  breakdown: Record<string, ScoreComponent>;
  confirmations: string[];
}

export interface Trade {
  symbol: string;
  strategy_id: string;
  direction: SignalDirection;
  entry_time: string;
  entry_price: number;
  quantity: number;
  stop_loss: number;
  target1: number;
  target2: number | null;
  exit_time: string | null;
  exit_price: number | null;
  exit_reason: string | null;
  pnl: number | null;
  charges: number;
  /** BT-DRAW: why it entered - the signal's own sentences (absent from an older server). */
  entry_reasons?: string[];
  /** BT-DRAW: the bar where the template's setup began (null / absent: none). */
  setup_time?: string | null;
  /** BT-DRAW 2c: the area (low / high) a level-gate template entered from (null / absent: none). */
  setup_area_low?: number | null;
  setup_area_high?: number | null;
}

/** Phase AO: a strategy walked over the candles a chart is showing (POST /strategies/{id}/chart-run). */
export interface ChartRunResponse {
  strategy_id: string;
  strategy_name: string;
  strategy_timeframes: string[];
  compatible: boolean;
  reason: string | null;
  bars_used: number;
  trades: Trade[];
  total_trades: number;
  win_rate: number;
  net_pnl: number;
  profit_factor: number | null;
  last_signal: Signal | null;
}

/** Owner order 23 Oct: POST /api/backtest/bars - the bars and, in plain words, where they came from. */
export interface BacktestBarsResponse {
  symbol: string;
  timeframe: string;
  /** "broker:<name>" or "lake:daily" - the label recorded on the run. */
  source: string;
  kind: "broker" | "stored";
  /** Read after "Prices from" (no dates). */
  words: string;
  from_day: string | null;
  to_day: string | null;
  bars: number;
  /** "Prices from ..., 2 Jan 2025 to 22 Oct 2026." */
  line: string;
  candles: OHLCVBar[];
}

export interface BacktestResult {
  strategy_id: string;
  symbol: string;
  total_trades: number;
  /** M55 T3: where the candles came from, as the server loaded them ("uploaded" = your own pasted data). */
  data_source?: string | null;
  winning_trades: number;
  losing_trades: number;
  win_rate: number;
  net_pnl: number;
  gross_profit: number;
  gross_loss: number;
  profit_factor: number | null;
  max_drawdown: number;
  avg_win: number;
  avg_loss: number;
  expectancy: number;
  trades: Trade[];
  equity_curve: number[];
  analytics?: BacktestAnalytics | null;
  exit_rules?: string | null;
  run_id?: number | null;
  // Phase W: present on an option backtest.
  options?: OptionBacktestSummary | null;
  // CP6-15: what the losses-in-a-row pause did in this run; absent when the limit was never reached.
  loss_streak?: { mode: LossStreakPause; limit: number; pauses: number; first_paused_at: string | null; held_to_end: boolean; note: string } | null;
  /** REV-S3: a template run's history before the test window; `note` is one plain sentence when the test lacked it. */
  history?: { note: string | null; needed_days: number; warmup_days: number } | null;
}

// Phase W: historical option backtests.
export type OptionPricingModel = "synthetic" | "snapshots" | "uploaded";

export interface OptionBacktestConfig {
  option_strategy: OptionStrategy;
  option_position?: OptionPosition;
  expiry_rule?: ExpiryRule;
  strike_rule?: StrikeRule;
  strike_offset?: number;
  spread_width?: number;
  ratio_shorts?: number;
  target_credit_pct?: number | null;
  stop_credit_pct?: number | null;
  underlying_breach_exit?: boolean | null;   // DEF-0: the trader's own underlying-level exit (off unless set)
  premium_stop_pct?: number | null;
  custom_legs?: CustomLeg[] | null;
  max_lots?: number | null;
  lot_size?: number | null;
  strike_step?: number | null;
  expiry_weekday?: number | null;
  weekly_expiry?: boolean | null;
  pricing?: OptionPricingModel;
  implied_volatility?: number | null;
  realised_vol_window?: number;
  risk_free_rate?: number;
  snapshot_max_age_minutes?: number;
  allow_synthetic_fallback?: boolean;
  option_chain?: OptionChainSnapshotRow[] | null;
  intraday?: boolean;
}

export interface OptionChainSnapshotRow {
  timestamp: string; expiry: string; strike: number; right: "CE" | "PE"; ltp: number;
  iv?: number | null; oi?: number | null; underlying_ltp?: number | null;
}

export interface OptionBacktestLeg {
  right: string; role: "SHORT" | "LONG"; strike: number; expiry: string; ratio: number; quantity: number;
  entry_price: number; exit_price: number | null;
}

export interface OptionBacktestStructure {
  label: string; entry_time: string; exit_time: string; expiry: string; lots: number; direction: string;
  entry_unit: number; exit_unit: number; exit_reason: string; pnl: number; charges: number;
  net_credit: number | null; max_loss: number | null; max_profit: number | null; breakevens: number[] | null;
  legs: OptionBacktestLeg[];
}

export interface OptionBacktestSummary {
  engine_version: string; pricing_model: OptionPricingModel; pricing: string; underlying: string; structure: OptionStrategy;
  position: OptionPosition | null; lot_size: number; strike_step: number; expiry_calendar: string; intraday: boolean;
  structures_opened: number; expiry_settlements: number; signals_skipped: Record<string, number>;
  structures: OptionBacktestStructure[]; disclaimer: string;
  snapshot_hits?: number; synthetic_fallbacks?: number; snapshot_contracts?: number;
}

export interface OptionChainCoverage { underlying: string; from: string | null; to: string | null; rows: number; expiries: number }

export interface ExitRules {
  trailing_stop_pct?: number | null;
  break_even_at_r?: number | null;
  time_exit_minutes?: number | null;
  time_exit_at?: string | null;
  /** M99 P7 (flag risk_options): the user's own scale-out - level in R and share of the lots, %. */
  scale_out_at_r?: number | null;
  scale_out_pct?: number | null;
}

export interface AnalyticsBucket { key: string; trades: number; pnl: number; win_rate: number; avg_pnl: number }

export interface BacktestAnalytics {
  monthly: AnalyticsBucket[];
  day_of_week: AnalyticsBucket[];
  hour_of_day: AnalyticsBucket[];
  exit_reasons: AnalyticsBucket[];
  direction: AnalyticsBucket[];
  holding_minutes: { avg: number | null; max: number | null; min: number | null };
  slippage: { avg_per_unit: number | null; trades_with_data: number };
  costs: { total_charges: number; gross_pnl: number; charges_pct_of_gross: number | null };
  streaks: { max_consecutive_wins: number; max_consecutive_losses: number };
  ratios: { cagr_pct: number | null; sharpe: number | null; sortino: number | null; calmar: number | null; period_days?: number };
  drawdown_curve: number[];
}

export interface BacktestRunSummary {
  id: number; strategy_id: string; symbol: string; base_timeframe: string; params: Record<string, unknown> | null;
  exit_rules: ExitRules | null; data_source: string; bars: number; data_from: string | null; data_to: string | null;
  engine_version: string; created_at: string | null; total_trades: number | null; net_pnl: number | null;
  win_rate: number | null; max_drawdown: number | null; profit_factor: number | null;
}

export interface MonteCarloResult {
  runs: number; trades: number; note?: string;
  final_pnl?: { p5: number; p25: number; p50: number; p75: number; p95: number; mean: number };
  max_drawdown?: { p50: number; p95: number; worst: number; original: number };
  probability_of_loss_pct?: number; probability_dd_exceeds_original_pct?: number; risk_of_ruin_pct?: number;
}

export interface WalkForwardResult {
  folds: number; note?: string; profitable_windows?: number; consistency_pct?: number; mean_window_pnl?: number; window_pnl_range?: number;
  windows: { window: number; from: string; to: string; bars: number; trades: number; net_pnl: number; win_rate: number; profit_factor: number | null; max_drawdown: number; expectancy: number }[];
}

export type Moneyness = "ITM" | "ATM" | "OTM";
export type OIActivity = "CALL_WRITING" | "CALL_UNWINDING" | "PUT_WRITING" | "PUT_UNWINDING" | "FLAT";
export type OptionChainBias = "BULLISH" | "BEARISH" | "NEUTRAL" | "CONFLICTING";

export interface OptionChainRow {
  strike: number;
  call_oi?: number | null;
  call_change_oi?: number | null;
  call_volume?: number | null;
  call_ltp?: number | null;
  call_iv?: number | null;
  put_oi?: number | null;
  put_change_oi?: number | null;
  put_volume?: number | null;
  put_ltp?: number | null;
  put_iv?: number | null;
}

export interface OptionChain {
  underlying: string;
  expiry: string;
  underlying_ltp?: number | null;
  rows: OptionChainRow[];
}

export interface StrikeAnalysis {
  strike: number;
  call_oi: number | null;
  call_change_oi: number | null;
  call_activity: OIActivity;
  call_moneyness: Moneyness;
  put_oi: number | null;
  put_change_oi: number | null;
  put_activity: OIActivity;
  put_moneyness: Moneyness;
}

export interface OptionChainAnalysis {
  underlying: string;
  expiry: string;
  underlying_ltp: number | null;
  atm_strike: number | null;
  max_pain: number | null;
  pcr: number | null;
  total_call_oi: number;
  total_put_oi: number;
  total_call_oi_change: number | null;
  total_put_oi_change: number | null;
  bias: OptionChainBias;
  bias_reasons: string[];
  call_resistance_strikes: number[];
  put_support_strikes: number[];
  strikes: StrikeAnalysis[];
}

export type TrendState = "UPTREND" | "DOWNTREND" | "RANGE";

export interface SwingPoint {
  timestamp: string;
  price: number;
  kind: "HIGH" | "LOW";
  label: "HH" | "HL" | "LH" | "LL" | null;
}

export interface StructureEvent {
  timestamp: string;
  event: "BOS" | "CHoCH";
  direction: "BULLISH" | "BEARISH";
  level: number;
  note: string;
}

export interface MarketStructureResult {
  trend: TrendState;
  swings: SwingPoint[];
  events: StructureEvent[];
}

export interface SRZone {
  kind: "SUPPORT" | "RESISTANCE";
  lower: number;
  upper: number;
  mid: number;
  strength_score: number;
  touches: number;
  volume_confirmation: boolean;
  rejection_count: number;
  timeframe: string;
  source: string;
}

export interface RiskConfig {
  // DEF-0 (owner, 28 Oct): every limit is the trader's own setting; null = not set (no limit).
  capital: number | null;
  risk_per_trade_pct: number | null;
  max_daily_loss_pct: number | null;
  max_trades_per_day: number | null;
  max_open_positions: number | null;
  max_consecutive_losses: number | null;
  min_risk_reward: number;
  lot_size: number;
  // Phase V1: Risk Guardian rules
  max_portfolio_risk_pct: number | null;
  stop_cooldown_minutes: number | null;
  dd_level_1_pct: number | null;
  dd_level_2_pct: number | null;
  event_size_cut_pct: number | null;
  /** M68 PR-5 (TS1-054): how much the first drawdown step cuts the size, % (null = not set: no cut). */
  dd_cut_pct?: number | null;
  /** CP6-15: when the losses-in-a-row pause ends. M68 PR-5 (TS1-051): null = Not set (no built-in choice). */
  loss_streak_pause?: LossStreakPause | null;
  /** M68 PR-5 (TS1-052): opposite positions of two bots; null = Not set (allowed). */
  opposite_positions?: "allow" | "deny" | null;
}

export type LossStreakPause = "next_session" | "until_resume";

/** CP6-15: GET /api/risk-settings/loss-streak - the losses in a row as the risk engine counts them now. */
export interface LossStreakStatus {
  mode: LossStreakPause;
  mode_label: string;
  limit: number;
  losses_in_a_row: number;
  paused: boolean;
  can_resume: boolean;
  ends: string | null;
  resumed_at: string | null;
  exits_blocked: false;
}

/** M68 PR-5 (TS1-048): only the ceilings an admin set ({} = none); the admin's own view lists every key, null = not set. */
export type RiskCeilings = Record<string, number | null>;

export interface MarketEvent {
  id: number;
  tenant_id: number | null;
  global: boolean;
  underlying: string | null;
  event_date: string;
  start_time: string | null;
  end_time: string | null;
  kind: string;
  action: "BLOCK" | "SIZE_CUT";
  size_cut_pct: number | null;
  description: string;
  created_at: string | null;
}

export interface MarketEventRequest {
  event_date: string;
  underlying?: string | null;
  start_time?: string | null;
  end_time?: string | null;
  kind: string;
  action: "BLOCK" | "SIZE_CUT";
  size_cut_pct?: number | null;
  description?: string;
  global_event?: boolean;
}

export interface GuardianModeStatus {
  equity: number;
  peak: number;
  drawdown_pct: number;
  closed_trades: number;
  state: "normal" | "reduced" | "paused";
  size_multiplier: number;
  open_risk_by_bucket: Record<string, number>;
  open_risk_total: number;
  open_risk_pct: number;
  portfolio_cap: number | null;   // DEF-0: null = no portfolio cap set
  cooldowns: { underlying: string; exit_reason: string | null; minutes_left: number }[];
}

export interface GuardianStatus {
  as_of: string;
  settings: RiskConfig;
  modes: Record<"PAPER" | "LIVE", GuardianModeStatus>;
  events_today: MarketEvent[];
  ceilings: RiskCeilings;
}

export interface GroupStats {
  key: string;
  trades: number;
  wins: number;
  win_rate: number;
  net_pnl: number;
}

export interface AnalyticsSummary {
  total_trades: number;
  closed_trades: number;
  open_trades: number;
  win_rate: number;
  net_pnl: number;
  gross_profit: number;
  gross_loss: number;
  profit_factor: number | null;
  avg_win: number;
  avg_loss: number;
  by_strategy: GroupStats[];
  by_symbol: GroupStats[];
}

export interface AuditLogEntry {
  id: number;
  event: string;
  detail: string;
  created_at: string;
}

export type NotificationEventType =
  | "ENTRY"
  | "EXIT"
  | "REJECTION"
  | "BROKER_DISCONNECT"
  | "TOKEN_EXPIRED"
  | "RISK_REJECTION"
  | "DAILY_LOSS_LIMIT"
  | "EMERGENCY_EXIT"
  | "SYSTEM_FAILURE"
  | "SECURITY"
  | "AI_PROPOSAL"
  | "MARKETPLACE"
  | "EOD_SUMMARY"
  | "NEWS_ALERT"
  | "THESIS_REPORT"
  | "COPILOT_WATCH"
  | "LIVE_STREAM";

export type NotificationSeverity = "INFO" | "WARNING" | "CRITICAL" | "EMERGENCY";

export interface WebhookTokenResponse {
  // null once the token exists only as a hash on the server (P0.3): rotate to get a new URL, shown once.
  webhook_token: string | null;
  webhook_url: string | null;
  configured?: boolean;
}

export interface NotificationEntry {
  id: number;
  event_type: NotificationEventType;
  severity: NotificationSeverity;
  title: string;
  message: string;
  related_trade_id: number | null;
  related_order_id: number | null;
  read: boolean;
  created_at: string;
  /** M72 PR-7: a Copilot watch card's "Ask why" context (his own object by kind and id; never a number). */
  ask?: { symbol?: string; object?: { kind: "position" | "signal"; id: number } } | null;
  /** M76 MP-11: a workspace watch card's "Open here" - the Copilot's chart workspace in place (its symbol, or none). */
  open_here?: { symbol?: string } | null;
  /** STREAM-ALERT: the page a live-prices alert opens ("/broker" for "Log in again"). */
  open_path?: string | null;
}

export interface SignalHistoryEntry {
  id: number;
  strategy_id: string;
  symbol: string;
  direction: string;
  signal_time: string;
  entry: number | null;
  stop_loss: number | null;
  target1: number | null;
  target2: number | null;
  risk_reward: number | null;
  score: number;
  grade: string;
  reasons: string[];
  timeframe_combo: string;
  created_at: string;
}

export interface MarkPriceResponse {
  closed: boolean;
  exit_reason: string | null;
  exit_price: number | null;
  pnl: number | null;
}

/** Z3 "Exit now": every leg closed (a structure closes whole), with what the close said. */
export interface ExitNowResponse {
  closed: MarkPriceResponse[];
  warnings: string[];
}

export interface StoredBrokerInfo {
  broker_name: string;
  updated_at: string;
  account_label?: string;
}

// Phase AJ: read-only broker smoke test.
export interface SmokeStep { name: string; status: "ok" | "fail" | "skip"; detail: string; ms: number }
export interface SmokeReport { broker: string; account_label: string; ok: boolean; summary: string; started_at: string; steps: SmokeStep[]; read_only: boolean }

// Phase I2: broker accounts
export interface BrokerAccount {
  id: number;
  broker_name: string;
  account_label: string;
  broker_account_identifier: string | null;
  display_name: string | null;
  status: "ACTIVE" | "DISABLED";
  is_default: boolean;
  available_balance: number | null;
  used_margin: number | null;
  realized_pnl: number | null;
  unrealized_pnl: number | null;
  last_sync_at: string | null;
  last_sync_error: string | null;
  token_status: string | null;
  created_at: string | null;
}

/** M45 MA-1: one of the user's own accounts in the multi-account registry (GET /api/accounts/mine). */
export interface MultiAccountRow extends BrokerAccount {
  role: "PRIMARY" | "SECONDARY" | null;
  group_name: string | null;
  enabled: boolean;
  token_expires_at: string | null;
}

export interface MultiAccountRegistry {
  accounts: MultiAccountRow[];
  /** Open LIVE positions with no broker account recorded: no account takes a role until they are closed (M45-3). */
  unaccounted_live_trades: { id: number; symbol: string }[];
}

export interface BrokerCredentialsInput {
  api_key?: string;
  api_secret?: string;
  access_token?: string;
  request_token?: string;
  client_id?: string;
  pin?: string;
  totp_secret?: string;
  redirect_uri?: string;
}

// --- Custom strategy / Strategy Builder ---

export type ConditionOperator = "GT" | "LT" | "GTE" | "LTE" | "CROSSES_ABOVE" | "CROSSES_BELOW";
export type IndicatorName = "EMA" | "SMA" | "RSI" | "ADX" | "PLUS_DI" | "MINUS_DI" | "ATR" | "SUPERTREND" | "CLOSE" | "OPEN" | "HIGH" | "LOW"
  // Phase AW: session levels, bands and volume.
  | "VWAP" | "DAY_OPEN" | "OR_HIGH" | "OR_LOW" | "PDH" | "PDL" | "PDC" | "BB_UPPER" | "BB_MID" | "BB_LOWER" | "VOLUME" | "VOLUME_SMA";

export interface Operand {
  type: "value" | "indicator";
  value: number;
  indicator: IndicatorName;
  period: number;
  multiplier: number;
  /** Phase AW: evaluate on a higher timeframe (completed bars only); null/undefined = the strategy's own. */
  timeframe?: string | null;
}

export interface Condition {
  left: Operand;
  operator: ConditionOperator;
  right: Operand;
}

export interface CustomStrategyConfig {
  name: string;
  timeframe: string;
  long_conditions: Condition[];
  short_conditions: Condition[];
  /** SB-UX SU4 (DEF-0): null = off - no stop-loss exit. Only a value the user types sets one. */
  stop_loss_atr_mult: number | null;
  atr_period: number;
  /** SB-UX SU4 (DEF-0): null = off - no target exit. A target in R needs the user's stop. */
  target_rr: [number, number] | null;
  /** P1-2b: null = not set (no minimum reward:risk); only a value the user types filters. */
  min_rr: number | null;
}

export interface CustomStrategyResponse {
  id: number;
  strategy_id: string;
  config: CustomStrategyConfig;
  created_at: string;
  updated_at: string;
}

export function defaultOperand(): Operand {
  return { type: "indicator", value: 50, indicator: "RSI", period: 14, multiplier: 3.0 };
}

export function defaultCondition(): Condition {
  return { left: defaultOperand(), operator: "GT", right: { ...defaultOperand(), type: "value" } };
}

export function defaultCustomStrategyConfig(): CustomStrategyConfig {
  return {
    name: "My Strategy",
    timeframe: "5min",
    long_conditions: [defaultCondition()],
    short_conditions: [],
    // SB-UX SU4 (DEF-0): no prefilled stop, target or minimum R:R - blank = off until the user types his own.
    stop_loss_atr_mult: null,
    atr_period: 14,
    target_rr: null,
    min_rr: null,
  };
}

// --- Conversational (rule-based) Strategy Builder ---

export interface ParseStrategyResult {
  config: CustomStrategyConfig;
  interpreted: string[];
  warnings: string[];
}

// --- Market Scanner ---

export type StructureFilterType =
  | "TREND_UPTREND"
  | "TREND_DOWNTREND"
  | "TREND_RANGE"
  | "BOS_BULLISH"
  | "BOS_BEARISH"
  | "CHOCH_BULLISH"
  | "CHOCH_BEARISH"
  | "PATTERN_BULLISH"
  | "PATTERN_BEARISH"
  | "NEAR_SUPPORT"
  | "NEAR_RESISTANCE";

export interface StructureFilter {
  filter_type: StructureFilterType;
  tolerance_pct: number;
}

export type OptionFilterType = "PCR" | "BIAS_BULLISH" | "BIAS_BEARISH" | "NEAR_MAX_PAIN";

export interface OptionFilter {
  filter_type: OptionFilterType;
  operator: ConditionOperator | null;
  value: number | null;
  tolerance_pct: number;
}

export interface ScannerSymbolInput {
  symbol: string;
  timeframe: string;
  /** M55 T3: omitted in server mode (the server loads each symbol's bars). */
  candles?: OHLCVBar[];
  option_chain: OptionChain | null;
}

/** M55 T3: where a request's candles come from - the server loads them, or the browser pastes its own. */
export type DataRequest = { data_mode: "server"; lookback_days: number; broker?: string | null } | { data_mode: "paste" };

export interface ScannerRequest {
  symbols: ScannerSymbolInput[];
  indicator_conditions: Condition[];
  structure_filters: StructureFilter[];
  option_filters: OptionFilter[];
  /** The trader's own swing window; left out when there is no structure filter (nothing else reads it). */
  swing_window?: number;
  /** M55 T3: server mode = no candles posted; paste = the posted candles (recorded as "uploaded"). */
  data_mode?: "server" | "paste";
  lookback_days?: number;
  broker?: string | null;
}

export interface ScannerMatch {
  symbol: string;
  close: number;
  matched_indicator_labels: string[];
  matched_structure_labels: string[];
  matched_option_labels: string[];
}

export interface ScannerResult {
  scanned_count: number;
  matched_count: number;
  matches: ScannerMatch[];
  /** M55 T3: where the candles came from, as the server loaded them ("uploaded" for pasted candles). */
  data_source?: string | null;
  warnings?: string[];
}

// Phase Y: the AI scanner.
export interface ScanPlan {
  timeframe: string; symbols: string[]; indicator_conditions: Condition[]; structure_filters: StructureFilter[]; option_filters: OptionFilter[];
  explanation: string; warnings: string[]; provider: string; model: string; prompt_version: string;
}

export interface RankedSymbol { symbol: string; score: number | null; thesis: string; risks: string; next_step: string; regime: string | null }

export interface ScanRead {
  summary: string; ranked: RankedSymbol[]; warnings: string[]; provider: string; model: string; prompt_version: string; disclaimer: string;
}

export const STRUCTURE_FILTER_LABELS: Record<StructureFilterType, string> = {
  TREND_UPTREND: "Trend: Uptrend",
  TREND_DOWNTREND: "Trend: Downtrend",
  TREND_RANGE: "Trend: Range",
  BOS_BULLISH: "Break of Structure (Bullish)",
  BOS_BEARISH: "Break of Structure (Bearish)",
  CHOCH_BULLISH: "Change of Character (Bullish)",
  CHOCH_BEARISH: "Change of Character (Bearish)",
  PATTERN_BULLISH: "Candlestick pattern (Bullish)",
  PATTERN_BEARISH: "Candlestick pattern (Bearish)",
  NEAR_SUPPORT: "Near support zone",
  NEAR_RESISTANCE: "Near resistance zone",
};

export const OPTION_FILTER_LABELS: Record<OptionFilterType, string> = {
  PCR: "PCR threshold",
  BIAS_BULLISH: "Option chain: PCR above 1.2, put OI building",   // M61 OI-5: what the numbers show, no verdict word
  BIAS_BEARISH: "Option chain: PCR below 0.8, call OI building",
  NEAR_MAX_PAIN: "Near Max Pain",
};

export function defaultStructureFilter(): StructureFilter {
  return { filter_type: "TREND_UPTREND", tolerance_pct: 0.5 };
}

export function defaultOptionFilter(): OptionFilter {
  return { filter_type: "PCR", operator: "GT", value: 1.2, tolerance_pct: 1.0 };
}

// --- News & Event engine ---

export type NewsEventCategory =
  | "RBI_POLICY"
  | "UNION_BUDGET"
  | "GOVT_POLICY"
  | "CORPORATE"
  | "GLOBAL_MACRO"
  | "SECTOR"
  | "OTHER";

export type NewsSentiment = "Bullish" | "Neutral" | "Bearish";

export interface SourceCitation {
  source: string;
  source_url: string | null;
  publication_date: string | null;
  // Omit on write - the backend defaults it to today's date; it is always present on read.
  retrieved_date?: string;
  confidence: number;
}

export interface NewsEvent {
  category: NewsEventCategory;
  headline: string;
  description: string | null;
  event_date: string;
  affected_symbols: string[];
  sentiment: NewsSentiment;
  source: SourceCitation;
}

export interface NewsClassification {
  type: string;
  scope: string[];
  symbols?: string[];
  direction: "BULLISH" | "BEARISH" | "NEUTRAL";
  severity: number;
  horizon: string;
  confidence: number;
  one_line_en: string;
  method: "keyword" | "ai";
}

export interface NewsEventResponse extends NewsEvent {
  id: number;
  created_by: number | null;
  created_at: string;
  /** Phase BB: MANUAL = a person's cited entry; FEED = public feed item, never verified by the platform. */
  origin: "MANUAL" | "FEED";
  verified: boolean;
  source_url: string | null;
  feed_id: string | null;
  published_at: string | null;
  classification: NewsClassification | null;
}

export interface NewsFeedSource {
  id: string;
  name: string;
  publisher: string;
  url: string;
  category: NewsEventCategory;
  official: boolean;
  default_on: boolean;
  on: boolean;
  terms: string;
}

export interface NewsFeedStatus {
  enabled: boolean;
  flag: string;
  sources: NewsFeedSource[];
  last_run: { at?: string; fetched?: number; new?: number; duplicates?: number; errors?: string[]; alerts?: number; proposals?: number };
  cadence_seconds: number;
  note: string;
}

/** Phase BD-2: a member's verdict on a feed item and the organisation's news trust. */
export type NewsVerdict = "useful" | "noise" | "wrong_direction";
export interface NewsTrust { ratings: number; trust: number; applied: boolean; useful: number; noise: number; wrong_direction: number; note: string | null }
export interface NewsFeedbackSummary {
  window_days: number; trust: NewsTrust;
  by_source: { key: string; useful: number; noise: number; wrong_direction: number; total: number; useful_share: number | null }[];
  by_category: { key: string; useful: number; noise: number; wrong_direction: number; total: number; useful_share: number | null }[];
}
export interface ThesisWeeklyReport {
  scored: number; hits?: number; misses?: number; flat?: number; hit_rate?: number; avg_shadow?: number; pending?: number; unknown?: number;
  title: string | null; lines: string[];
}

export interface NewsFeedItem {
  id: number;
  headline: string;
  source: string;
  source_url: string | null;
  published_at: string;
  category: NewsEventCategory;
  symbols: string[];
  verified: boolean;
  origin: "FEED";
  classification: NewsClassification;
  keyword: NewsClassification;
  ai: NewsClassification | null;
}

export const NEWS_EVENT_CATEGORY_LABELS: Record<NewsEventCategory, string> = {
  RBI_POLICY: "RBI Policy",
  UNION_BUDGET: "Union Budget",
  GOVT_POLICY: "Government Policy",
  CORPORATE: "Corporate",
  GLOBAL_MACRO: "Global Macro",
  SECTOR: "Sector",
  OTHER: "Other",
};

export function defaultNewsEvent(): NewsEvent {
  return {
    category: "RBI_POLICY",
    headline: "",
    description: null,
    event_date: new Date().toISOString().slice(0, 10),
    affected_symbols: [],
    sentiment: "Neutral",
    source: { source: "", source_url: null, publication_date: null, confidence: 80 },
  };
}

// --- Multi-asset-class instrument registry (MCX / Crypto) ---

export type AssetClass = "EQUITY" | "INDEX_OPTION" | "COMMODITY" | "CRYPTO";

export interface ContractSpec {
  symbol: string;
  exchange: string;
  asset_class: AssetClass;
  description: string;
  lot_size: number;
  tick_size: number;
  fractional: boolean;
}

export const ASSET_CLASS_LABELS: Record<AssetClass, string> = {
  EQUITY: "Equity",
  INDEX_OPTION: "Index Option",
  COMMODITY: "Commodity (MCX)",
  CRYPTO: "Crypto",
};

// --- Autonomous trading core: deployments, broker token health, worker heartbeat ---

export type DeploymentStatus = "ACTIVE" | "PAUSED" | "STOPPED";
export type ExecutionMode = "PAPER" | "LIVE";

export interface Deployment {
  id: number;
  /** M68 PR-6: the bot's own New entries choice (null: it follows his Trade settings), the mode in effect now (null: Not
   *  set anywhere - it places nothing) and whether it follows the Trade settings. */
  entry_mode?: "AUTO" | "APPROVAL" | null;
  entry_mode_in_effect?: "AUTO" | "APPROVAL" | null;
  entry_mode_follows_settings?: boolean;
  /** Strategy templates section 5: the bot's exit choice as stored (null: none chosen). */
  template_exits?: TemplateExitsRequest | null;
  regime_filter?: string[] | null;
  oi_gates?: string[] | null;
  holding?: string;
  order_style?: string;
  market_protection_pct?: number | null;
  strategy_id: string;
  symbol: string;
  exchange: string;
  timeframe: string;
  mode: ExecutionMode;
  broker_name: string | null;
  status: DeploymentStatus;
  pause_reason: string | null;
  last_evaluated_at: string | null;
  /** M55 S7: why a running bot waits, in plain words ("Waiting: market closed"); null when it was checked normally. */
  wait_reason?: string | null;
  last_signal_at: string | null;
  last_error: string | null;
  consecutive_failures: number;
  open_positions: number;
  created_by: number | null;
  created_at: string;
  updated_at: string;
  instrument_kind: InstrumentKind;
  option_position: OptionPosition | null;
  expiry_rule: ExpiryRule | null;
  strike_rule: StrikeRule | null;
  strike_offset: number;
  premium_stop_pct: number | null;
  max_lots: number | null;
  contract_rules: string;
  strike_filters?: StrikeFilters | null;
  option_strategy?: OptionStrategy;
  spread_width?: number;
  target_credit_pct?: number | null;
  stop_credit_pct?: number | null;
  underlying_breach_exit?: boolean | null;   // DEF-0: the trader's own underlying-level exit (off unless set)
  custom_legs?: CustomLeg[] | null;
  exit_rules?: ExitRules | null;
  broker_account_id?: number | null;
  routing_policy?: RoutingPolicy | null;
  route_across_brokers?: boolean;
  last_route?: string | null;
}

export type InstrumentKind = "UNDERLYING" | "OPTION" | "FUTURE";
export type OptionPosition = "BUY" | "WRITE";
/** SB-UX SU4: ROLL = the nearest expiry, except on its own expiry day - then the next one ("next weekly on expiry day"). */
export type ExpiryRule = "NEAREST" | "NEXT" | "MONTHLY" | "ROLL";
export type StrikeRule = "ATM" | "ITM" | "OTM";

export type OptionStrategy =
  | "SINGLE" | "BULL_PUT_SPREAD" | "BEAR_CALL_SPREAD" | "IRON_CONDOR"
  | "IRON_BUTTERFLY" | "SHORT_STRADDLE" | "SHORT_STRANGLE" | "LONG_STRADDLE" | "LONG_STRANGLE" | "CALENDAR_SPREAD"
  | "CALL_RATIO_SPREAD" | "PUT_RATIO_SPREAD" | "LONG_BUTTERFLY" | "CUSTOM";
export const DEBIT_STRUCTURES: OptionStrategy[] = ["LONG_STRADDLE", "LONG_STRANGLE", "CALENDAR_SPREAD", "LONG_BUTTERFLY"];
export const WINGED_STRUCTURES: OptionStrategy[] = ["BULL_PUT_SPREAD", "BEAR_CALL_SPREAD", "IRON_CONDOR", "IRON_BUTTERFLY"];
/** M55 T1: a bot may hold an option structure for days only when it is a defined-risk credit structure (the API's rule). */
export const HOLD_FOR_DAYS_STRUCTURES: OptionStrategy[] = WINGED_STRUCTURES;
export const HOLD_FOR_DAYS_LINE = "Kept overnight; exits by your own exit rules; settles at expiry";
export function canHoldForDays(kind: InstrumentKind, structure: OptionStrategy): boolean {
  return kind === "OPTION" && HOLD_FOR_DAYS_STRUCTURES.includes(structure);
}
// Phase U: economics from the expiry payoff, legs with ratios, exits on P&L per unit.
export const PAYOFF_STRUCTURES: OptionStrategy[] = ["CALL_RATIO_SPREAD", "PUT_RATIO_SPREAD", "LONG_BUTTERFLY", "CUSTOM"];
export const WIDTH_STRUCTURES: OptionStrategy[] = [...WINGED_STRUCTURES, "CALL_RATIO_SPREAD", "PUT_RATIO_SPREAD", "LONG_BUTTERFLY"];

export interface CustomLeg {
  right: "CE" | "PE";
  role: "SHORT" | "LONG";
  strike_rule: StrikeRule;
  strike_offset: number;
  ratio: number;
}
export const MAX_CUSTOM_LEGS = 6;

export interface StrikeFilters {
  min_oi?: number | null;
  min_volume?: number | null;
  max_spread_pct?: number | null;
  min_iv_pct?: number | null;
  max_iv_pct?: number | null;
  target_delta?: number | null;
  delta_tolerance?: number;
  min_premium?: number | null;
  max_premium?: number | null;
  search_steps?: number;
}

export interface ContractRules {
  instrument_kind: InstrumentKind;
  option_position?: OptionPosition | null;
  expiry_rule?: ExpiryRule | null;
  strike_rule?: StrikeRule | null;
  strike_offset?: number;
  premium_stop_pct?: number | null;
  max_lots?: number | null;
  strike_filters?: StrikeFilters | null;
  option_strategy?: OptionStrategy;
  spread_width?: number;
  /** M68 PR-4 (TS1-042): a ratio spread's own sold legs per bought leg. */
  ratio_shorts?: number;
  target_credit_pct?: number | null;
  stop_credit_pct?: number | null;
  underlying_breach_exit?: boolean | null;   // DEF-0: the trader's own underlying-level exit (off unless set)
  custom_legs?: CustomLeg[] | null;
}

export interface StrikeCandidate {
  strike: number;
  ltp: number | null;
  oi: number | null;
  volume: number | null;
  spread_pct: number | null;
  iv_pct: number | null;
  delta: number | null;
  passes: boolean;
  reasons: string[];
}

export interface StructureMetrics {
  net_credit: number;
  max_profit: number | null;
  max_loss: number | null;
  breakevens: number[];
  target_value: number;
  stop_value: number;
  short_strikes: Record<string, number>;
  legs: { role: string; side: string; tradingsymbol: string; strike: number | null; right: string | null; premium: number; ratio?: number }[];
  debit?: boolean;
  defined_risk?: boolean;
  risk_per_unit?: number;
  underlying_exits?: Record<string, number>;
  pnl_target?: number;
  pnl_stop?: number;
}

export interface StructurePreview {
  strategy: OptionStrategy;
  underlying_symbol: string;
  lot_size: number;
  expiry: string;
  width_points: number;
  notes: string[];
  legs: (ResolvedContract & { role: string; side: string; ratio?: number })[];
  metrics?: StructureMetrics;
  metrics_error?: string;
}

export interface PositionGreeks {
  as_of: string;
  spot: Record<string, number>;
  legs: {
    trade_id: number; symbol: string; leg_group_id: string | null; leg_role: string | null; option_strategy: string | null;
    quantity: number; premium: number; implied_volatility: number; delta: number; gamma: number; theta: number; vega: number;
    position_delta: number; position_gamma: number; position_theta: number; position_vega: number;
  }[];
  groups: { leg_group_id: string | null; legs: number; net_delta: number; net_gamma: number; net_theta: number; net_vega: number }[];
  net: { net_delta: number; net_gamma: number; net_theta: number; net_vega: number };
  skipped: { trade_id: number; reason: string }[];
}

export interface DeploymentCreateRequest extends ContractRules {
  regime_filter?: string[] | null;
  /** OI Banner O5: opt-in OI entry gates (fail-closed; exits never gated). */
  oi_gates?: string[] | null;
  /** Phase AS: SWING = daily candles, held overnight. */
  holding?: "INTRADAY" | "SWING";
  /** P0.5 / T5: LIVE entry style. PROTECTED_LIMIT sends a marketable limit `market_protection_pct` past the signal price. */
  order_style?: "MARKET" | "PROTECTED_LIMIT";
  market_protection_pct?: number | null;
  /** Z3 / BT2: APPROVAL - every entry becomes a proposal you approve. M68 PR-6: his own choice, no flag; omitted = his Trade settings. */
  entry_mode?: "AUTO" | "APPROVAL";
  strategy_id: string;
  symbol: string;
  /** M68 PR-8 (TS1-099): not sent = the symbol's own exchange and the strategy's own smallest candle (the server's facts). */
  exchange?: string | null;
  timeframe?: string | null;
  mode: ExecutionMode;
  broker_name?: string | null;
  broker_account_id?: number | null;
  routing_policy?: RoutingPolicy | null;
  route_across_brokers?: boolean;
  exit_rules?: ExitRules | null;
  /** Strategy templates section 5: a template's own exit choice (omitted = the template's level as the stop, no target). */
  template_exits?: TemplateExitsRequest | null;
}

/** Strategy templates section 5 (src/strategyTemplates/exits.ts): where a template bot's stop comes from, when it takes profit. */
export interface TemplateExitsRequest {
  stop_source?: "TEMPLATE_INVALIDATION" | "PREMIUM_PCT" | "CREDIT_PCT" | null;
  target_rule?: "NONE" | "R_MULTIPLE" | "TEMPLATE_EXIT" | "CREDIT_PCT" | "WAVE_PROJECTION" | "TEMPLATE_LEVEL" | null;
  target_r?: number | null;
  target_base_wave?: string | null;
  target_ratio?: number | null;
  /** M94 F10: TEMPLATE_LEVEL's level (VWAP / SESSION_EXTREME / PREV_CLOSE / OR_FAR_SIDE), read on the signal bar */
  target_level?: string | null;
  /** M99 P2: the intraday templates' trade-management options (src/strategyTemplates/management.ts); omitted = none */
  management?: ManagementRequest | null;
}

/** M99 P2: the trade-management options of a template bot - every field off / empty unless the user sets it. */
export interface ManagementRequest {
  trail?: "SWING" | "ATR" | "MA" | null;
  trail_degree?: number | null;
  trail_n?: number | null;
  trail_k?: number | null;
  trail_ma?: string | null;
  stall_bars?: number | null;
  max_bars?: number | null;
}

export type RoutingPolicy = "EXPLICIT" | "MOST_MARGIN" | "LEAST_UTILISED" | "FEWEST_POSITIONS";
export const ROUTING_POLICIES: { value: RoutingPolicy; label: string; help: string }[] = [
  { value: "EXPLICIT", label: "Explicit", help: "The chosen account, or the broker's default." },
  { value: "MOST_MARGIN", label: "Most margin", help: "The active account with the largest synced available margin." },
  { value: "LEAST_UTILISED", label: "Least utilised", help: "The active account with the lowest margin utilisation." },
  { value: "FEWEST_POSITIONS", label: "Fewest positions", help: "The active account carrying the fewest open LIVE positions." },
];

export interface ResolvedContract {
  kind: InstrumentKind;
  underlying: string;
  underlying_symbol: string;
  tradingsymbol: string;
  exchange: string;
  instrument_key: string;
  lot_size: number;
  tick_size: number;
  expiry: string;
  strike: number | null;
  right: "CE" | "PE" | null;
  entry_side: "BUY" | "SELL";
  trade_direction: "LONG" | "SHORT";
  position: OptionPosition | null;
  selection_notes?: string[];
  selection?: { strike: number; rule_strike: number; notes: string[]; candidates: StrikeCandidate[] } | null;
}

export interface ContractPreview {
  symbol: string;
  kind: InstrumentKind;
  rules?: string;
  note?: string;
  spot?: number | null;
  spot_source?: "supplied" | "broker" | null;
  contracts?: Record<"LONG" | "SHORT", ResolvedContract | { error: string }>;
  structures?: Record<"LONG" | "SHORT", StructurePreview | { error: string }>;
}

export type BrokerTokenStatus = "UNKNOWN" | "VALID" | "EXPIRED" | "MISSING";

export interface BrokerTokenInfo {
  broker_name: string;
  token_status: BrokerTokenStatus;
  token_expires_at: string | null;
  last_verified_at: string | null;
  needs_login: boolean;
  oauth_supported: boolean;
  oauth_callback_url: string | null;
  // D2 (Upstox): the account's saved Redirect URI differs from oauth_callback_url (the login sends the saved one).
  redirect_uri_mismatch?: boolean | null;
  // D2 (Upstox): the saved Redirect URI is left over on an IP address or plain http; the next login uses
  // oauth_callback_url instead and saves it.
  redirect_uri_will_be_replaced?: boolean | null;
  // Fyers / Kite: the platform opens the broker's login page and takes the pasted one-time code.
  login_url_supported?: boolean;
  code_param?: string | null;
  account_label?: string;
  // Upstox analytics token (upstox_analytics.public_view): set, its expiry and whether it has expired - never the value.
  analytics_token_set?: boolean;
  analytics_token_expires_at?: string | null;
  analytics_token_expired?: boolean | null;
  // M85: market data works without the daily login (the analytics token) - data pages open; orders still need the login.
  data_usable?: boolean;
}

/** P2b: the Broker page's contract (GET /api/broker/catalog, GET /api/broker/connections, POST connect / renew). */
export interface BrokerCatalogField {
  key: string;
  label: string;
  kind: "secret" | "text";
  placeholder?: string;
}

export interface BrokerCatalogEntry {
  broker: string;
  name: string;
  /** "analytics_token" (Upstox), "oauth_redirect" (Zerodha, Fyers: Log in, the broker returns to AiAlgoDesk by itself),
   * "totp_auto" (Angel One, Shoonya, Kotak Neo, Groww, Dhan: AiAlgoDesk logs in by itself each morning), "api_key_secret"
   * (CoinDCX). Older servers: "access_token" (Dhan), "login_code" (Zerodha, Fyers: paste the address). */
  method: string;
  fields: BrokerCatalogField[];
  /** The guide's steps as plain lines (BRK-1 C: the panel shows `guide`). */
  how_to: string[];
  doc_url: string;
  /** True when the broker ends the session every day, so the connection needs a daily renewal. */
  daily_renewal: boolean;
  available: boolean;
  /** What POST /renew takes each day: [] is one click (or no daily renewal); `request_token` is the address the
   * trader lands on after the broker's own login (method "login_code": Zerodha, Fyers). */
  renew_fields: BrokerCatalogField[];
  /** BRK-1 C: the visible step-by-step connect guide (every broker; older servers may leave it out). */
  guide?: BrokerGuide | null;
  /** BRK-1 B: another official way, shown only behind its own link (Dhan's pasted token, the pasted login address of
   * Zerodha / Fyers): the link's words, the connect fields that way ([]: the usual ones) and the renew fields. */
  fallback?: BrokerFallback | null;
  /** BRK-1 B: AiAlgoDesk's own callback address, to copy into the broker app's Redirect URL (Zerodha, Fyers); else null. */
  redirect_url?: string | null;
}

export interface BrokerFallback {
  label: string;
  fields: BrokerCatalogField[];
  renew_fields: BrokerCatalogField[];
}

/** BRK-1 C: one guide step. `text` marks key words as **bold**; `url` is the official page a broker-side step happens
 * on; `gives` the field key it produces ("From step N" under that field); `copy` a value the user copies INTO the broker. */
export interface BrokerGuideStep {
  text: string;
  url: string | null;
  gives: string | null;
  copy: "redirect_url" | "static_ip" | null;
  where: "broker" | "atp";
}

export interface BrokerGuide {
  /** Up-front one-line warnings (API charges, a static IP to register, the TOTP secret, a secret shown once). */
  warnings: string[];
  /** The same SEBI static-IP / market-order line on every broker. */
  info: string;
  steps: BrokerGuideStep[];
}

/** GET /broker/specs (UI2-5), only what the connect guide reads: the values to copy into the broker. */
export interface BrokerSpecsReadonly {
  brokers: { name: string; readonly?: { redirect_url: string | null; server_ip: string | null } }[];
}

export type BrokerConnectionStatus = "connected" | "needs_login" | "not_working";

export interface BrokerConnection {
  broker: string;
  account_label: string;
  name: string;
  status: BrokerConnectionStatus;
  /** One plain sentence from the server about this connection. */
  message: string;
  /** True for a data-only connection (an Upstox analytics token): charts work, nothing to log in to each day. */
  data_only: boolean;
  /** True when "Renew" applies to this connection (a broker with a daily login). */
  renew: boolean;
}

export interface BrokerConnectResult {
  status: string;
  message: string;
}

/** D2: GET /broker/upstox/redirect-url - the Redirect URL to register on the Upstox developer app, and a flag for each
 * stored Upstox account whose stored Redirect URI differs from it (booleans only, never a stored value). */
export interface UpstoxRedirectAccount {
  account_label: string;
  redirect_uri_set: boolean;
  redirect_uri_mismatch: boolean;
  /** Left over on an IP address or plain http: the next login uses `redirect_url` and saves it (not a mismatch). */
  redirect_uri_will_be_replaced?: boolean;
}

export interface UpstoxRedirectInfo {
  redirect_url: string;
  redirect_uri_mismatch: boolean;
  accounts: UpstoxRedirectAccount[];
  redirect_uri_will_be_replaced?: boolean;
}

export interface BrokerLoginUrl {
  broker_name: string;
  authorization_url: string;
  code_param: string;
  instructions: string;
}

export interface ReconciliationStatus {
  broker_uncertain: boolean;
  broker_uncertain_since: string | null;
  broker_uncertain_reason: string | null;
  last_reconciled_at: string | null;
  open_live_trades: number;
}

export interface ReconciliationItem {
  symbol: string;
  internal_net_quantity: number | null;
  broker_net_quantity: number | null;
  status: "MATCHED" | "QUANTITY_MISMATCH" | "MISSING_AT_BROKER" | "UNTRACKED_AT_BROKER";
  internal_trade_ids: number[];
  detail: string;
  account_label?: string | null;
}

export interface ReconciliationReport {
  broker_name: string;
  checked_at: string;
  items: ReconciliationItem[];
  mismatched_count: number;
  account_label?: string | null;
  accounts?: string[];
}

export interface WorkerStatus {
  worker_name: string;
  running: boolean;
  healthy: boolean;
  last_seen_at: string | null;
  seconds_since_heartbeat: number | null;
  cycle_count: number;
  last_cycle_ms: number | null;
  last_error: string | null;
  cycle_seconds: number;
  market_open: boolean;
  market_status: string;
  next_market_open: string | null;
  /** M55 S7: false while the worker has been silent beyond its cycles ("Bots are not being checked right now"). */
  bots_checked?: boolean;
}

export const BASE_TIMEFRAMES = ["1min", "3min", "5min", "15min", "30min", "60min"] as const;

// --- Out-of-app alert delivery (Telegram / email) ---

export type AlertChannelType = "TELEGRAM" | "EMAIL" | "WEBHOOK" | "PUSH" | "SMS" | "WHATSAPP" | "FCM" | "SIGNED_WEBHOOK";

/** B8: one of the caller's own phones (GET /api/mobile/devices); the notification token is never returned. */
export interface PhoneDevice {
  id: string;
  label: string;
  platform: "android" | "ios";
  kinds: string[];
  app_version: string;
  registered_at: string;
  last_seen_at: string;
}

export interface PhoneDevices {
  configured: boolean;
  kinds: { id: string; label: string }[];
  devices: PhoneDevice[];
}

/** AUD-G2.5 (flag alert_webhooks): one of the member's own signed webhooks. The secret is never part of this. */
export interface AlertWebhook {
  id: string;
  label: string;
  url: string;
  event_types: string[];
  min_severity: string;
  created_at: string;
}

export interface AlertWebhookList {
  webhooks: AlertWebhook[];
  max: number;
  left: number;
}

/** The create answer: the only time the secret is sent to the browser. */
export interface AlertWebhookCreated extends AlertWebhook {
  secret: string;
}

export interface AlertChannel {
  channel_type: AlertChannelType;
  enabled: boolean;
  min_severity: NotificationSeverity;
  config: Record<string, unknown>;
  last_delivered_at: string | null;
  last_error: string | null;
  updated_at: string;
}

export interface AlertChannelUpsert {
  enabled: boolean;
  min_severity: NotificationSeverity;
  config: Record<string, unknown>;
}

/** Phase BE: Telegram inbound settings (commands + PAPER approval buttons). */
export interface TelegramApprover { telegram_user_id: string; user_id?: number; email: string }
export interface TelegramInboundStatus {
  configured: boolean;
  inbound_enabled: boolean;
  allowed_chat_ids: string[];
  /** P0.8 / A6: who may press Approve/Reject (Telegram user id -> team member). Empty = private chat with the owner only. */
  approvers?: TelegramApprover[];
  has_secret: boolean;
  webhook_url: string;
  telegram_actions: string[];
  note: string;
  flag_enabled?: boolean;
}

export interface AlertDelivery {
  id: number;
  channel_type: AlertChannelType;
  notification_id: number;
  title: string;
  severity: NotificationSeverity;
  status: "PENDING" | "SENT" | "FAILED" | "DEAD" | "SUPPRESSED";
  attempts: number;
  last_error: string | null;
  created_at: string;
  sent_at: string | null;
}

// --- Team (multi-user tenants) ---

export type TenantRole = "OWNER" | "USER" | "STRATEGY_CREATOR" | "VIEWER" | "SUPPORT" | "SUPER_ADMIN";

export interface TeamMember {
  id: number;
  email: string;
  role: TenantRole;
  is_active: boolean;
  created_at: string;
  trading_disabled_reason?: string | null;
}

export interface TeamInvite {
  id: number;
  email: string;
  role: TenantRole;
  expires_at: string;
  accepted_at: string | null;
  invited_by: number | null;
  invite_url?: string | null;
}

export interface TenantInfo {
  id: number;
  name: string;
  plan: string;
  plan_name: string;
  plan_description: string;
  status: string;
  members: number;
  limits: { active_deployments: number; live_trading: boolean; custom_strategies: number; members: number; alert_channels: number };
  usage: { active_deployments: number; custom_strategies: number; members: number; alert_channels: number };
  require_mfa_for_live?: boolean;
  algo_id?: string | null;
  default_routing_policy?: RoutingPolicy;
  base_currency?: string;
}

export interface InviteInfo {
  email: string;
  role: TenantRole;
  tenant_name: string;
  expires_at: string;
  valid: boolean;
  reason: string | null;
}

export const ROLE_LABELS: Record<TenantRole, string> = {
  OWNER: "Owner",
  USER: "Trader",
  STRATEGY_CREATOR: "Strategy creator",
  VIEWER: "Viewer (read-only)",
  SUPPORT: "Support (read-only)",
  SUPER_ADMIN: "Platform admin",
};

export const TRADING_ROLES: TenantRole[] = ["OWNER", "USER", "STRATEGY_CREATOR", "SUPER_ADMIN"];

// --- Platform admin console (SUPER_ADMIN) ---

export interface AdminPlan {
  id: string;
  name: string;
  description: string;
  limits: Record<string, number | boolean>;
}

export interface AdminTenantSummary {
  id: number;
  name: string;
  plan: string;
  status: string;
  created_at: string;
  owners: string[];
  members: number;
  active_deployments: number;
  live_deployments: number;
  open_positions: number;
}

export interface AdminTenantDetail extends AdminTenantSummary {
  limits: Record<string, number | boolean>;
  usage: Record<string, number>;
  users: { id: number; email: string; role: string; is_active: boolean; created_at: string }[];
  deployments: { id: number; strategy_id: string; symbol: string; mode: string; status: string; broker_name: string | null; last_evaluated_at: string | null; last_error: string | null }[];
  brokers: { broker_name: string; token_status: string; token_expires_at: string | null }[];
  tenant_kill_switch_engaged: boolean;
}

export interface AdminOverview {
  tenants_total: number;
  tenants_by_status: Record<string, number>;
  tenants_by_plan: Record<string, number>;
  users_total: number;
  active_deployments: number;
  live_deployments: number;
  open_positions: number;
  open_live_positions: number;
  global_kill_switch_engaged: boolean;
  global_kill_switch_reason: string;
  worker_running: boolean;
  worker_last_seen_at: string | null;
  worker_last_error: string | null;
}

export interface PlatformAuditLog {
  id: number;
  tenant_id: number | null;
  user_id: number | null;
  user_email: string | null;
  event: string;
  detail: string;
  created_at: string;
}

// Phase I1: risk hierarchy
export type RiskScope = "GLOBAL" | "TENANT" | "USER" | "ACCOUNT" | "PORTFOLIO" | "STRATEGY" | "DEPLOYMENT" | "INSTRUMENT";
export type RiskLimitType =
  | "MAX_DAILY_LOSS" | "MAX_STRATEGY_LOSS" | "MAX_LOSS_PER_TRADE" | "MAX_ORDER_VALUE"
  | "MAX_POSITION_QUANTITY" | "MAX_OPEN_POSITIONS" | "MAX_TRADES_PER_DAY" | "MAX_CAPITAL_ALLOCATION_PCT"
  | "MAX_GROSS_EXPOSURE" | "MAX_SYMBOL_CONCENTRATION_PCT";

export interface RiskLimit {
  id: number;
  tenant_id: number | null;
  scope: RiskScope;
  scope_id: string;
  limit_type: RiskLimitType;
  limit_value: number;
  enabled: boolean;
  note: string | null;
  created_by: number | null;
  updated_at: string | null;
}

export interface RiskLimitRequest {
  scope: RiskScope;
  scope_id?: string;
  limit_type: RiskLimitType;
  limit_value: number;
  enabled?: boolean;
  note?: string | null;
}

export interface RiskEvent {
  id: number;
  created_at: string | null;
  strategy_id: string | null;
  symbol: string | null;
  account_id: number | null;
  rule_type: RiskLimitType;
  scope: RiskScope;
  current_value: number;
  limit_value: number;
  severity: string;
  action: string;
  status: "PASS" | "WARN" | "BLOCK";
  reason: string;
  order_id: number | null;
}

// ---- Phase K: billing, marketplace, public API ------------------------------------------------

export interface PlanCatalogueEntry {
  id: string;
  name: string;
  description: string;
  price_monthly: number;
  price_yearly: number;
  currency: string;
  trial_days: number;
  /** AMW-1: listed once `plan_limits_v2` is on for every organisation. */
  limits_v2?: Record<string, number>;
  [limit: string]: unknown;
}

export interface Subscription {
  plan_id: string;
  plan_name: string;
  price_monthly: number;
  price_yearly: number;
  currency: string;
  trial_days: number;
  provider: string;
  status: "NONE" | "TRIALING" | "ACTIVE" | "PAST_DUE" | "CANCELLED";
  billing_cycle: "MONTHLY" | "YEARLY" | null;
  current_period_start?: string | null;
  current_period_end: string | null;
  trial_end?: string | null;
  grace_until: string | null;
  cancel_at_period_end: boolean;
  cancelled_at?: string | null;
  checkout_url?: string | null;
  subscription_provider?: string | null;
}

export interface BillingTransaction {
  id: number;
  kind: string;
  amount: number;
  currency: string;
  status: string;
  description: string;
  provider_ref: string | null;
  created_at: string;
}

export interface BillingOverview {
  subscription: Subscription;
  tenant_status: string;
  status_reason: string | null;
  limits: Record<string, unknown>;
  metered_30d: Record<string, number>;
  usage: Record<string, unknown>;
  /** AMW-1 (flag `plan_limits_v2`): the plan's limits for the AMW port's features; absent while the flag is off. */
  limits_v2?: Record<string, number>;
  /** The caller's own usage of each counted v2 limit; null where the feature that owns it is not built yet. */
  usage_v2?: Record<string, number | null>;
}

export interface ApiKey {
  id: number;
  name: string;
  key_prefix: string;
  scopes: string[];
  rate_limit_per_minute: number;
  expires_at: string | null;
  revoked_at: string | null;
  last_used_at: string | null;
  created_at: string;
  key?: string;
  note?: string;
}

export interface MarketplacePerformance {
  backtest_run_id: number;
  symbol: string;
  base_timeframe: string;
  bars: number;
  data_from: string | null;
  data_to: string | null;
  data_source: string;
  engine_version: string;
  total_trades: number | null;
  win_rate: number | null;
  net_pnl: number | null;
  profit_factor: number | null;
  max_drawdown: number | null;
  expectancy: number | null;
}

export interface MarketplaceListing {
  id: number;
  title: string;
  description: string;
  methodology: string | null;
  status: "DRAFT" | "PENDING_REVIEW" | "PUBLISHED" | "REJECTED" | "UNLISTED";
  review_note: string | null;
  version_number: number;
  subscriber_count: number;
  published_at: string | null;
  created_at: string | null;
  performance: MarketplacePerformance | null;
  disclaimer: string;
  custom_strategy_id: number | null;
  config?: Record<string, unknown>;
  // Phase X: one-time price (0 = free); the fee split only on the creator's own listings.
  price: number;
  currency: string;
  platform_fee_pct?: number | null;
  creator_net_per_sale?: number | null;
}

export interface MarketplaceCharge {
  id: number; listing_id: number; listing_title: string | null; amount: number; currency: string;
  status: "OPEN" | "PAID" | "VOID"; provider: string; checkout_url: string | null; payment_ref: string | null;
  paid_at: string | null; created_at: string | null; platform_fee_pct: number; platform_fee: number; creator_net: number;
  payout_id: number | null; buyer_tenant_id?: number;
}

export interface MarketplacePayout {
  id: number; tenant_id: number; amount: number; currency: string; status: "REQUESTED" | "PAID" | "REJECTED";
  destination_hint: string; reference: string | null; note: string | null; created_at: string | null; settled_at: string | null;
}

export interface MarketplaceEarnings {
  currency: string; sales: number; gross: number; platform_fees: number; net: number; available: number; pending_payout: number;
  paid_out: number; min_payout: number; platform_fee_pct: number; can_request_payout: boolean;
  sales_rows: MarketplaceCharge[]; payouts: MarketplacePayout[];
}

export interface MarketplaceTerms { platform_fee_pct: number; min_payout: number; max_listing_price: number }

export interface MarketplacePurchaseResponse {
  id: number; listing_id: number; status: string; custom_strategy_id: number | null; strategy_id: string | null;
  charge?: MarketplaceCharge; checkout_url?: string | null; disclaimer: string; next: string;
}

export interface MarketplaceRevenue {
  currency: string; sales: number; gross: number; platform_fees: number; creator_net: number; open_charges: number;
  payouts_requested: number; payouts_requested_amount: number; paid_out: number; terms: MarketplaceTerms;
}

export interface MarketplaceSubscription {
  id: number;
  listing_id: number;
  status: string;
  custom_strategy_id: number | null;
  strategy_id: string | null;
  title: string | null;
  created_at: string | null;
}

// ---- BYOK-V1: Vision with your own AI key (flag vision_byok) -------------------------------------

export type ByokProviderName = "anthropic" | "openai" | "gemini";

export interface ByokProviderStatus {
  provider: ByokProviderName;
  label: string;
  console_url: string;
  key_set: boolean;
  /** First 4 + last 4 characters only; the key itself never comes back. */
  key_hint: string | null;
  model: string;
  model_pinned: boolean;
  default_model: string;
  models: string[];
  last_used_at: string | null;
  last_tested_at: string | null;
  last_test_ok: boolean | null;
  last_test_error: string | null;
  month_spend_usd: number;
}

export interface ByokAuditScope { proposals: boolean; scan_alerts: boolean; daily_review: boolean;
  /** BOT-VISION V6: R4 the watchman on his bots' open trades, R5 the review of each closed bot trade. */
  bot_watch?: boolean; bot_review?: boolean }
export interface ByokChannels { telegram: boolean; in_app: boolean }

export interface ByokStatus {
  enabled: boolean;
  active: boolean;
  reason: string;
  vision_line: string;
  provider: ByokProviderName | null;
  active_provider: ByokProviderName | null;
  providers: ByokProviderStatus[];
  caps: { daily_cap_usd: number; monthly_cap_usd: number; max_cap_usd: number };
  spend: { today_usd: number; month_usd: number; month: string; usd_inr_rate: number; resets: string };
  audit: ByokAuditScope;
  channels: ByokChannels;
  notes: { subscription: string; privacy: string };
  /** BYOK-V3: whether scan-alert and daily-review audits are on for the organisation (flag vision_byok_v3), and their limits. */
  scope?: { v3_enabled: boolean; scan_audits_per_hour: number; daily_review_at: string; daily_review_timezone: string;
            daily_review_max_symbols: number; daily_review_timeframe: string };
}

export interface ByokTestResponse {
  result: { provider: ByokProviderName; ok: boolean; error: string | null; model: string; cost_usd: number };
  status: ByokStatus;
}

export interface ByokPrefsInput {
  enabled?: boolean;
  provider?: ByokProviderName | "auto";
  daily_cap_usd?: number;
  monthly_cap_usd?: number;
  audit?: Partial<ByokAuditScope>;
  channels?: Partial<ByokChannels>;
  models?: Partial<Record<ByokProviderName, string>>;
}

// ---- BYOK-V2: the user's own Vision report on a proposal (comment only) ----------------------------

export type VisionReportStatus = "pending" | "running" | "ok" | "skipped" | "failed";

export type VisionSubjectKind = "proposal" | "scan_alert" | "daily_review";

export interface VisionReport {
  id: number;
  ai_action_id: number | null;
  /** BYOK-V3: what was reviewed - a proposal (V2), a scan-alert notification, or one symbol of the daily review. */
  kind?: VisionSubjectKind;
  notification_id?: number | null;
  alert_rule_id?: number | null;
  symbol?: string | null;
  exchange?: string | null;
  timeframe?: string | null;
  subject_date?: string | null;
  status: VisionReportStatus;
  provider: ByokProviderName | null;
  model: string | null;
  reason: string | null;
  /** At most 12 lines; every number in it comes from the engine's data. Null while pending. */
  report: string | null;
  lines: string[];
  /** The one line to show when there is no report text: pending, "Vision off - ..." or "Vision skipped: <reason>". */
  line: string | null;
  image_sha256: string | null;
  image_stored: boolean;
  cost_usd: number;
  telegram_status: "none" | "sent" | "failed";
  created_at: string | null;
  finished_at: string | null;
}

export interface VisionReportsResponse {
  reports: VisionReport[];
  vision_line: string;
  in_app: boolean;
}

// ---- Phase L: AI layer -------------------------------------------------------------------------

export type AiProviderName = "anthropic" | "openai" | "rule_based";

export interface AiProviderConfig {
  provider: AiProviderName;
  model: string;
  api_key_set: boolean;
  enabled: boolean;
  configured: boolean;
  last_used_at?: string | null;
  last_error?: string | null;
  ai_features_allowed: boolean;
  providers: AiProviderName[];
  default_models: Record<string, string>;
  default_provider?: AiProviderName;
  /** P0.8-C: the model each tier runs on (strong = rule writing, fast = narration/classification/Q&A). */
  models?: { strong: string; fast: string };
  tier_models?: Record<string, { strong: string; fast: string; cheap?: string }>;
  usage?: AiUsage | null;
  /** P0.8-D: the organisation's data-sharing consent (version, accepted, by whom). */
  data_consent?: AiAcknowledgement;
  /** P0.9: per external provider, every AI task with the model it runs on and an estimated cost of one typical call. */
  task_models?: Record<string, AiTaskModel[]>;
  typical_call_tokens?: Record<string, { input: number; output: number }>;
}
export interface AiTaskModel {
  task: string; label: string; tier: "cheap" | "fast" | "strong"; model: string;
  price_per_mtok_usd: { input: number; output: number }; est_inr_per_call: number; estimated_price: boolean;
}

/** P0.8-D: a versioned acceptance - the Copilot first-use terms (per user) or the data-sharing consent (per organisation). */
export interface AiAcknowledgement {
  kind: "copilot_terms" | "data_consent";
  version: string;
  text: { en: string };                 // English only (the owner's ruling): the legal text, no translation
  accepted: boolean;
  accepted_at?: string | null;
  accepted_by?: number | null;
}

/** P0.8-C: this month's AI spend of the organisation against the plan's budget. */
export interface AiUsage {
  month: string;
  calls: number;
  tokens_input: number;
  tokens_output: number;
  spent_usd: number;
  spent_inr: number;
  budget_inr: number;
  exhausted: boolean;
  note: string;
  by_feature: Record<string, number>;
  by_model: Record<string, number>;
  usd_inr_rate: number;
}

export type AiDraftStatus = "DRAFT" | "FAILED" | "BACKTESTED" | "APPROVED" | "REJECTED";

export interface AiStrategyDraft {
  id: number;
  prompt: string;
  /** Owner decision AI-KEY-Q2: set when the draft was made by rules without an AI key ("Made by rules, without AI - ..."). */
  ai_key?: { code: string; message: string; settings: string } | null;
  provider: string;
  model: string;
  status: AiDraftStatus;
  config: CustomStrategyConfig | null;
  explanation: string | null;
  warnings: string[];
  backtest_run_id: number | null;
  custom_strategy_id: number | null;
  strategy_id: string | null;
  approved_by: number | null;
  approved_at: string | null;
  created_at: string | null;
  lineage: { provider: string; model: string; prompt_chars: number; generated_at: string | null };
  disclaimer: string;
  raw_response?: string | null;
  compliance?: ComplianceReport | null;
  // Phase V3
  deployment?: DeploymentSuggestion | null;
  deployment_text?: string | null;
  prompt_version?: string | null;
  runtime_context?: Record<string, unknown> | null;
}

// Phase V3: the Autopilot settings the model proposed for the rule set.
export interface DeploymentSuggestion {
  symbol: string | null;
  instrument_kind: InstrumentKind;
  option_strategy: OptionStrategy;
  option_position: OptionPosition | null;
  expiry_rule: ExpiryRule | null;
  strike_rule: StrikeRule | null;
  strike_offset: number;
  spread_width: number;
  target_credit_pct: number | null;
  stop_credit_pct: number | null;
  exit_rules: { trailing_stop_pct: number | null; break_even_at_r: number | null; time_exit_minutes: number | null; time_exit_at: string | null };
  regime_filter: string[];
  next_step: "backtest" | "paper_trade" | "small_live";
}

// Phase V2: the compliance validator's report on an AI draft.
export interface ComplianceCheck {
  rule: string;
  status: "PASS" | "FAIL" | "WARN" | "N/A";
  detail: string;
  fixed: boolean;
}

export interface ComplianceReport {
  ok: boolean;
  checks: ComplianceCheck[];
  passed: string[];
  failed: string[];
  warnings: string[];
  fixes: string[];
  user_must_accept: { max_loss_per_trade_text?: string; worst_case_text?: string };
  evidence?: { total_trades: number; win_rate: number; net_pnl: number; profit_factor: number | null; max_drawdown: number; summary: string; warnings: string[]; strength: "weak" | "adequate" } | null;
}

export type RegimeKind = "TRENDING_UP" | "TRENDING_DOWN" | "RANGING" | "VOLATILE" | "QUIET" | "UNKNOWN";

export interface Regime {
  kind: RegimeKind;
  confidence: number;
  adx: number | null;
  ema_fast: number | null;
  ema_slow: number | null;
  ema_slope_pct: number | null;
  atr_pct: number | null;
  atr_ratio: number | null;
  bars: number;
  reasons: string[];
}

export type AiActionStatus = "PROPOSED" | "APPROVED" | "EXECUTED" | "REJECTED" | "EXPIRED" | "FAILED";

export interface AiAction {
  id: number;
  deployment_id: number | null;
  trade_id: number | null;
  /** ENTRY (Z3): an approval-only entry signal; Approve places a PAPER order at a re-quoted price. */
  action: "PAUSE_DEPLOYMENT" | "EXIT_POSITION" | "REDUCE_RISK" | "REVIEW_STRATEGY" | "ENTRY" | "CREATE_ALERT";   // CREATE_ALERT: N3 S9
  rule: string;
  reason: string;
  evidence: Record<string, unknown>;
  status: AiActionStatus;
  decided_by: number | null;
  decided_at: string | null;
  decision_note: string | null;
  executed_at: string | null;
  result: string | null;
  expires_at: string | null;
  created_at: string | null;
  /** PW5: hidden from the pending list until this time (never later than expires_at). */
  snoozed_until?: string | null;
  /** UI2-3 (M7): whose proposal it is (null: organisation-wide). Signals lists the caller's own and the organisation-wide
   * entries; another member's stay on the Watchtower. */
  owner_user_id?: number | null;
  /** PW5: the deployment's or position's mode; the approval itself still decides LIVE vs PAPER on the server. */
  mode?: "PAPER" | "LIVE" | null;
  /** PW5: the closing order's facts for "Trade in your broker app" (flag broker_app_links, exits on open positions only). */
  ticket?: BrokerTicket | null;
  /** Z5 / P1-d (flag risk_by_default): your risk cap, size and cost line for a waiting entry proposal. */
  risk_check?: ProposalRiskCheck | null;
  /** Z5 (flag risk_by_default): each short strike's breach chance, when the proposal carries option legs. */
  strike_breach?: StrikeBreachBlock | null;
  /** N1 F3 (flag portfolio_risk): the owner's own PAPER book after this entry, taken at its most (server text). */
  portfolio_impact?: { line: string; bucket: string; bucket_gross_pct: number | null; bucket_risk_pct: number | null;
    total_risk_pct: number | null; positions: number; entry_risk: number;
    limits: { max_sector_pct: number; max_correlated_risk_pct: number; max_open_positions: number } } | null;
}

export interface BrokerTicket {
  broker: string | null;
  exchange: string;
  symbol: string;
  side: "BUY" | "SELL";
  quantity: number;
  instrument_kind: string;
  publisher_api_key: string | null;
}

// ---- Phase M: platform controls, portfolio, degradation, incidents, optimisation ----------------

export interface SystemStatus {
  maintenance_mode: boolean;
  maintenance_message: string | null;
  disabled_brokers: string[];
  /** Phase O2: the regular session of each exchange family (NSE, MCX, CDS, CRYPTO); `next_open` in IST, null while open. */
  sessions?: Record<string, { is_open: boolean; reason: string; next_open: string | null }>;
}

// ---- Phase N: scopes, email verification, feature flags, encryption status ------------------------

export interface ScopeCatalogueEntry {
  scope: string;
  description: string;
  roles: string[];
}

export interface MemberScopes {
  id: number;
  role: string;
  scopes: string[];
  overrides: { deny: string[]; grant: string[] };
}

export interface VerificationSendResult {
  sent: boolean;
  mailer_configured?: boolean;
  expires_in_hours?: number;
  already_verified: boolean;
}

export type FlagStatus = "ready" | "behind_the_scenes" | "unfinished" | "decision";
/** M80: the re-audited state of a flag (backend app/platform/flag_state.py). */
export type FlagState = "ready" | "behind_the_scenes" | "needs_setup" | "not_built" | "decision";
/** M80 F3: one live check of this server's own state (admin only): AI key, broker, private package, Telegram. */
export interface FlagCheck { id: string; label: string; ok: boolean }

export interface FeatureFlag {
  on: boolean;
  tenants: number[];
  description: string;
  /** UX1 (audit section 7): the admin list's plain fields (backend app/platform/flag_catalog.py). */
  plain?: string;
  area?: string;
  area_label?: string;
  /** ADM-1: the finer category the admin list folds the flag under (falls back to the area). */
  group?: string;
  group_label?: string;
  turns_on?: string;
  depends_on?: string[];
  needs?: string;
  status?: FlagStatus;
  status_label?: string;
  /** M80: the truthful state - the chip, then the reason (or the setup item), then where to do it; `checks` are live. */
  state?: FlagState;
  state_label?: string;
  state_reason?: string;
  state_where?: string;
  state_order?: string;
  probes?: string[];
  checks?: FlagCheck[];
  /** P2-1: finish | keep_off | removed_from_view, with a one-line note (admin only). */
  fate?: "finish" | "keep_off" | "removed_from_view";
  fate_note?: string;
  default_on?: boolean;
  /** User-friendly pass item 7: why users do not see this feature on this server (e.g. its engine is not installed). */
  unavailable_reason?: string;
  /** M55 S1: the two LIVE switches - only the owner may switch them towards LIVE, with a typed confirmation. */
  owner_only?: boolean;
  /** LIVE-1: set on a derived flag (`phase0_paper_only` follows `live_trading`) - not a switch, the list hides it. */
  follows?: string;
  can_switch_live?: boolean;
  confirm_text?: string;
  /** M55 S1: true when turning the flag ON opens LIVE (live_trading); false when turning it OFF does (the PAPER-only lock). */
  opens_live_when_on?: boolean;
  /** M55 S1b (live_trading only): "LIVE for organisations" - the organisations the owner granted LIVE. */
  live_orgs?: { id: number; name: string }[];
}

export type FeatureFlags = Record<string, FeatureFlag>;
export type TenantFeatures = Record<string, boolean>;

export interface EncryptionStatus {
  tenant_keys: number;
  secrets_total: number;
  secrets_legacy: number;
  keys_loaded: number;
}

export interface SymbolExposure {
  symbol: string; positions: number; quantity: number; notional: number; pct_of_capital: number;
  unrealised_pnl: number; risk_at_stop: number; strategies: string[];
}

export interface PortfolioExposure {
  as_of: string; capital: number; open_positions: number; gross_notional: number; net_notional: number; long_notional: number;
  short_notional: number; gross_pct_of_capital: number; unrealised_pnl: number; realised_today: number; risk_at_stops: number;
  risk_pct_of_capital: number; largest_symbol_pct: number; by_symbol: SymbolExposure[]; by_strategy: Record<string, number>;
  by_mode: Record<string, number>; warnings: string[]; price_source: "ltp" | "mark" | "entry"; priced_symbols: string[];
  /** REV-H4: the price each priced symbol was valued at (absent from an older server). */
  prices?: Record<string, number>;
  /** AUD-V2: symbols valued at the last stored mark (no live price, e.g. after hours) -> when that mark was taken. */
  marks?: Record<string, string>;
  /** Phase P3: the base currency and the conversions applied (a non-INR symbol is converted before aggregating). */
  base_currency?: string; fx_rates_used?: Record<string, number>; fx_missing?: string[];
  /** PNL-MODE: booked today and open P&L per mode (PAPER / LIVE); absent from an older server. */
  realised_today_by_mode?: Record<string, number>; unrealised_by_mode?: Record<string, number>;
}

export interface DegradationMetrics {
  trades: number; win_rate: number | null; net_pnl: number; expectancy: number | null; profit_factor: number | null;
  avg_win: number | null; avg_loss: number | null;
}

export interface DegradationRow {
  strategy_id: string;
  /** REV-1 M2: the mode of these trades (the Performance page's own read); absent on the organisation-wide read. */
  mode?: "PAPER" | "LIVE";
  live: DegradationMetrics;
  recent_20: DegradationMetrics;
  backtest: { run_id: number; win_rate: number | null; expectancy: number | null; profit_factor: number | null; net_pnl: number | null; total_trades: number | null; data_to: string | null } | null;
  status: "OK" | "WATCH" | "DEGRADED" | "NO_BASELINE" | "INSUFFICIENT_DATA";
  reasons: string[];
}

export interface DegradationReport { strategies: DegradationRow[]; degraded: number; watch: number; note: string }

// ---- Phase P: tax report, FX --------------------------------------------------------------------
export interface TaxClassTotals {
  trades: number; winners: number; gross_pnl: number; charges: number; net_pnl: number; turnover: number; sell_value: number;
  stt_estimate: number; ctt_estimate: number; tds_estimate: number; taxable_gains: number; tax_estimate: number; disallowed_losses: number;
  top_symbols: { symbol: string; net_pnl: number }[]; income_head: string;
}
export type TaxTurnoverMethod = "ABS_PNL" | "ABS_PNL_PLUS_PREMIUM";
export interface TaxRateChange { from: string; class: string; rate: string; before_pct: number; pct: number }
export interface TaxReport {
  financial_year: string; mode: string; generated_at: string; trades: number; net_pnl: number;
  classes: Record<"EQUITY_INTRADAY" | "FNO" | "CRYPTO", TaxClassTotals>; notes: string[];
  // F&O turnover method used (server setting TAX_FNO_TURNOVER_METHOD unless the request named one) and its description.
  turnover_method: TaxTurnoverMethod; turnover_method_label: string;
  // Statutory rates (percent) on the FY's first day, from the platform's dated charges table; changes inside the FY.
  rates: Record<string, Record<string, number>>; rates_as_of: string; rate_changes: TaxRateChange[];
  // TX-1: where each of `rates` comes from (same keys); `verify` is non-empty when no official document settles it yet.
  rate_sources?: Record<string, Record<string, TaxRateSource>>;
}
export interface TaxRateSource { url: string; ref: string; date: string; note: string; verify: string }
export interface FxRate { base: string; quote: string; rate: number; source: string; as_of: string | null }

export interface Incident {
  id: number; severity: "WARNING" | "CRITICAL" | "EMERGENCY"; title: string; summary: string; status: "OPEN" | "MITIGATED" | "RESOLVED";
  source: string; tenant_id: number | null; started_at: string | null; mitigated_at: string | null; resolved_at: string | null;
  root_cause: string | null; actions_taken: string | null; audit_log_from_id: number | null; audit_log_to_id: number | null;
  data_loss_minutes: number | null; downtime_minutes: number | null; opened_by: number | null; created_at: string | null;
  /** A2: the one sentence the public status page shows under this incident (null = none). */
  public_note?: string | null;
}

export interface OptimizeRow {
  params: Record<string, number | string>;
  in_sample: { trades: number; net_pnl: number; win_rate: number; profit_factor: number | null; expectancy: number; max_drawdown: number };
  out_of_sample: { trades: number; net_pnl: number; win_rate: number; profit_factor: number | null; expectancy: number; max_drawdown: number };
  // P0.6 / B3: `score` is the in-sample metric the rows are ranked by; `validation` is the out-of-sample figure.
  score: number | null; validation?: number | null; overfit_gap: number | null; flags: string[];
}

export interface OptimizeResult {
  metric: string; split: number; in_sample_bars: number; out_of_sample_bars: number; combinations: number;
  best: OptimizeRow | null; best_confirmed_out_of_sample?: boolean | null; robust_count: number; results: OptimizeRow[]; note: string;
}

// Phase Z: factor and risk models.
export interface QuantSymbolInput { symbol: string; candles: OHLCVBar[]; fundamentals?: Record<string, number> | null }

export interface FactorRow {
  symbol: string; close: number; bars: number; raw: Record<string, number | null>; z: Record<string, number | null>;
  composite: number | null; rank: number | null; bucket: "LONG" | "SHORT" | "NEUTRAL"; coverage: number;
}

// Phase AG: value/quality inputs derived from the Fundamentals module's stored financials.
export interface FundamentalsFill { symbol: string; period: string | null; values: Record<string, number>; missing: string[] }
export interface FundamentalsFillSummary { enabled: boolean; filled: Record<string, FundamentalsFill>; note: string }

export interface FactorTable {
  rows: FactorRow[]; weights: Record<string, number>; bars_per_year: number; universe: number; factors: string[]; warnings: string[];
  fundamentals?: FundamentalsFillSummary;
}

export interface PortfolioRisk {
  vol_annual: number | null; var_95: number | null; cvar_95: number | null; max_drawdown_pct: number | null; diversification_ratio: number | null; bars: number;
}

export interface QuantRisk {
  bars: number; symbols: string[]; bars_per_year: number; correlation: Record<string, Record<string, number | null>>;
  volatility: Record<string, number | null>; betas: Record<string, number | null>; benchmark: string | null;
  weights_used: Record<string, number>; weights_source: string; portfolio: PortfolioRisk; risk_contributions: Record<string, number | null>;
  suggested: { inverse_volatility: Record<string, number>; risk_parity: Record<string, number>; inverse_volatility_portfolio: PortfolioRisk; risk_parity_portfolio: PortfolioRisk };
  max_drawdown_pct: Record<string, number | null>; warnings: string[]; disclaimer: string;
}

export interface QuantExposure {
  weights: Record<string, number>; weights_source: string; exposure: Record<string, number | null>; table: FactorTable; notes: string[]; reading: string;
  fundamentals?: FundamentalsFillSummary;
}

// Phase AA: broker candles for the research pages.
export interface CandleSource {
  broker: string; account_label: string; token_status: string; token_expires_at: string | null; usable: boolean;
  /** BT1 (flag byob_data_tier): the broker's data-terms status and whether its data may be shown live to this user. */
  data_status?: "confirmed" | "execution-only" | "pending"; tier_a?: boolean;
}

/** BT1: the data tier a number is shown under. "A" = live through the user's own broker session, "C" = EOD. */
export interface DataTierBadgeInfo {
  tier: "A" | "C"; label: string; source: string; broker: string | null; display_name: string | null;
  as_of: string | null; eod_date: string | null; stale: boolean; stale_reason: string | null; alerts_suppressed: boolean;
  reason?: string | null; cap?: number | null; broker_cap?: number | null; poll_seconds?: number | null; degraded?: boolean;
  symbol?: string | null; exchange?: string | null;
}
export interface DataTierSession {
  broker: string; display_name: string; account_label: string; data_status: string; token_usable: boolean; tier_a: boolean;
  broker_cap: number | null; requires_user_data_subscription: boolean; cap?: number; symbols?: number; dropped?: number; degraded?: boolean; poll_seconds?: number;
}
/** `GET /api/market-data/data-tier`: `enabled: false` (flag off) means pages show no badge. */
export interface DataTierResponse {
  enabled: boolean; badge?: DataTierBadgeInfo; market_wide?: DataTierBadgeInfo; eod_date?: string | null; sessions?: DataTierSession[];
}
export interface CandleSourcesResponse { sources: CandleSource[]; usable: boolean; timeframes: string[]; max_symbols: number; intraday_max_lookback_days: number; daily_max_lookback_days: number }
export interface CandleVolumeSource { symbol: string; expiry: string; exchange: string; underlying: string; from: string | null; label: string }
export interface CandlesResponse {
  source: { broker: string; account_label: string }; exchange: string; timeframe: string; base_interval: string; lookback_days: number; before?: string | null; fetched_at: string;
  symbols: Record<string, { bars: (OHLCVBar & { forming?: boolean })[]; count: number; first: string | null; last: string | null; error: string | null; data_tier?: DataTierBadgeInfo | null;
    /** UI2-4a2: an index's volume from its near-month future (asked for with `volume_from_future`). */
    volume_source?: CandleVolumeSource | null;
    /** C1: present when the broker sent no candles at all - the plain reason the chart shows. */
    empty_reason?: string;
    /** M71 W2-A (store reads): plain lines about bars the store could not serve (older history, the newest bars). */
    gaps?: string[] }>; warnings: string[]; note: string;
  data_tier?: DataTierBadgeInfo;
}

export interface LtpResponse {
  symbol: string; exchange: string; source_broker: string; fetched_at: string; ltp: number; timestamp: string | null; age_seconds: number | null;
  stale: boolean; stale_reason: string | null; source: "tick" | "quote" | "ltp"; bid: number | null; ask: number | null; volume: number | null;
  data_tier?: DataTierBadgeInfo;
}

// Phase AB: go-live checklists.
export interface ReadinessItem { key: string; title: string; status: "ok" | "todo" | "warn" | "info"; detail: string; fix: string; link: string | null; scope: string }
export interface ReadinessChecklist { target: string; ready: boolean; summary: { ok: number; todo: number; warn: number; info: number }; items: ReadinessItem[]; checked_at: string; note: string }

// Phase AD: broker option chains and exchange holidays.
export interface OptionChainsResponse {
  source: { broker: string; account_label: string }; expiry: string | null; fetched_at: string;
  symbols: Record<string, { chain: OptionChain | null; rows: number; error: string | null; data_tier?: DataTierBadgeInfo | null }>; warnings: string[]; note: string;
  data_tier?: DataTierBadgeInfo;
}
export interface MarketHoliday { id: number; exchange: string; holiday_date: string; description: string }

// Phase AP: the strategy interview.
export interface InterviewOption { value: string; en: string; mr: string }
export interface InterviewQuestion {
  id: string;
  kind: "choice" | "number" | "symbol";
  en: string;
  mr: string;
  why_en: string;
  why_mr: string;
  options: InterviewOption[];
  default: string | null;
}
export interface InterviewStart {
  needs_interview: boolean;
  language: "en" | "mr";
  prefill: Record<string, string>;
  remaining: string[];
  questions: InterviewQuestion[];
  intro: string;
  /** P0.10: the Marathi line under the intro. */
  intro_mr?: string;
  /** Phase AQ: what the Copilot remembers from last time (null on a first visit). */
  profile: { answers: Record<string, string | number | null>; preferences: InterviewPreferences } | null;
}
// Phase AQ: options, feedback and the remembered profile.
export interface InterviewPreferences {
  risk_bias: number;
  trades_bias: number;
  reward_bias: number;
  simplicity: number;
  rejected: string[];
  chosen: { option: string; strategy_id: string | null; match?: number }[];
  match_history: number[];
}
export interface InterviewOptionMeta {
  id: "safe" | "balanced" | "active";
  label: string;
  summary: string;
  /** P0.10: the Marathi lines under the template name and summary (the interview is bilingual). */
  label_mr?: string;
  summary_mr?: string;
  /** P0.8-D: no score of any kind. Whether the template's own regime filter is open on today's candles
   * (data, not a recommendation); null when no strategy could be tested. */
  regime_filter_open: boolean | null;
  headline: { strategy: string; risk_pct: number; trades_per_day: number; min_rr: number } | null;
}
export interface FeedbackOption { code: string; en: string; mr: string }
export interface InterviewCandidate {
  strategy_id: string;
  name: string;
  family: string;
  timeframes: string[];
  description: string;
  regime_fit: number;
  score: number;
  evidence: { tested: boolean; total_trades: number; win_rate: number; net_pnl: number; profit_factor: number | null; text: string };
}
export interface InterviewPlan {
  language: "en" | "mr";
  /** M68 PR-8 (TS1-077): the plan's own contract picks; a deploy carries them only once the trader accepts them. */
  suggested?: SuggestedValue[];
  /** M68: an answer he did not give comes back as null ("Not set"), never a pre-chosen value. */
  answers: Record<string, string | number | null>;
  /** M68 PR-8b: the required answers (symbol, instrument, vehicle, style) not yet given; a deploy asks for each one. */
  unanswered?: string[];
  market: { last_price: number; bias: "BULLISH" | "BEARISH" | "NEUTRAL"; regime: Regime; higher_regime: Regime; higher_timeframe: string; work_timeframe: string; today: { change_pct: number; trend: string } };
  recommended: InterviewCandidate | null;
  alternatives: InterviewCandidate[];
  risk_config: RiskConfig;
  deployment: DeploymentCreateRequest | null;
  sections: { id: string; title: string; title_mr?: string; lines: string[] }[];
  warnings: string[];
  ai_prompt: string;
  disclaimer: string;
  option?: InterviewOptionMeta;
  options?: InterviewPlan[];
  best_option?: string | null;   // P0.8-D: always null - nothing is marked as best
  /** P0.8 / A3: the server-held candidate behind this option; "Deploy in PAPER" sends it with the risk acceptance. */
  candidate_id?: number | null;
  preferences?: InterviewPreferences;
  feedback_options?: FeedbackOption[];
  changes?: string[];
}

// Phase AR: the Copilot's market memory.
export interface MemorySnapshot {
  symbol: string;
  exchange: string;
  kind: "SYMBOL" | "CUE" | "GLOBAL";
  source: string;
  last_price: number | null;
  change_pct: number | null;
  bias: "BULLISH" | "BEARISH" | "NEUTRAL" | null;
  regime: string | null;
  higher_regime: string | null;
  structure: string | null;
  captured_at: string | null;
  payload: Record<string, unknown>;
}
export interface MarketMemory {
  symbols: MemorySnapshot[];
  cues: MemorySnapshot[];
  history: Record<string, { date: string; bias: string | null; regime: string | null; last_price: number | null; change_pct: number | null }[]>;
  updated_at: string | null;
  globals?: MemorySnapshot[];
  watchlist?: string[];
  interval_minutes?: number;
  report?: { symbols: number; cues: number; globals?: number; errors: string[] };
  // Phase AU: what the world's markets usually mean for India, and where the data comes from.
  global_view?: string[];
  global_source?: string;
  global_gift_note?: string;
  global_enabled?: boolean;
  // Phase BC: the deterministic market sentiment read stored with the memory.
  sentiment?: SentimentRead | null;
  sentiment_view?: string[];
}

/** M82 R2-R4: the read the Today's read card shows and whether "Read now" can run. */
export interface BriefReadNow {
  enabled: boolean;
  broker: "ok" | "expired" | "none" | "teammate" | "shared" | "role";
  reason: string | null;
  reconnect?: { broker: string; account_label: string };
}
export interface BriefRead {
  state: "today" | "last_session" | "older" | "none";
  label: string | null;
  read_date: string | null;
  session_date: string;
  session_label: string;
  reason: "none_ever" | "broker_expired" | "worker_missed" | null;
  reason_text: string | null;
  read_now: BriefReadNow;
}

/** Phase BD-lite: the market thesis of one symbol (shadow overlay only). */
export interface ThesisFactor { factor: string; weight: number; available: boolean; direction: -1 | 0 | 1; strength: number; value: unknown }
export interface ThesisScenario { trigger?: number; /** P0.8-D: indices only, unless the operator's thesis_stock_targets flag is on */ target?: number; invalidation?: number; low?: number; high?: number; text: string }
export interface MarketThesis {
  id?: number;
  symbol: string;
  as_of: string;
  lang: string;
  direction: "BULLISH" | "BEARISH" | "NEUTRAL";
  confidence: number | null;   // P0.8-D: null for a single stock (no confidence %), unless the operator's flag allows
  agreement: { net: number; direction: string; confidence: number; agreeing: number; with_opinion: number; share: number; coverage: number; conflict: boolean; matrix: ThesisFactor[] };
  scenarios: Partial<Record<"bull" | "base" | "bear", ThesisScenario>>;
  /** P0.9: false for a single stock without the operator's flag - no price scenarios and no score. */
  detail_shown?: boolean;
  shadow: { size_multiplier: number; reasons: string[]; mode: "shadow"; applied: false; note: string };
  events: { kind: string; action: string; size_cut_pct: number | null; start_time: string | null; end_time: string | null; description: string | null; global: boolean }[];
  inputs: Record<string, unknown>;
  lines: string[];
  narrative: string;
  narrative_source: "rules" | "model";
  outcome?: string | null;
  score?: number | null;
}
export interface ThesisHistory {
  items: { id: number; symbol: string; day: string; direction: string; confidence: number; agreement: number; shadow_multiplier: number; last_price: number | null; outcome: string | null; score: number | null; narrative_source: string; created_at: string | null }[];
  scoreboard: { scored: number; hits: number; misses: number; flat: number; hit_rate: number | null; shadow_mode: "shadow"; shadow_applied: false };
}

export interface SentimentComponent { score: number | null; weight: number; configured_weight: number; input: unknown }
export interface SentimentRead {
  score: number;
  label: "RISK_ON" | "RISK_OFF" | "NEUTRAL" | "UNKNOWN";
  components: Record<"pcr" | "vix" | "breadth" | "global" | "fii_dii", SentimentComponent>;
  missing: string[];
  coverage: number;
  news: { score: number; items: number; label: "RISK_ON" | "RISK_OFF" | "NEUTRAL" } | null;
  as_of: string;
  source: string;
}

// Phase AT: the guide.
export interface GuideConcept { id: string; title: string; body?: string; related?: string[] }
export interface GuideAnswer {
  answer: string;
  source: "library" | "ai";
  concepts: GuideConcept[];
  related: { id: string; title: string }[];
  used_market_memory: boolean;
  note?: string;
}

// Phase AV: the Copilot home - daily briefing, trade coach, ask-anything.
export type DayKind = "TREND_UP" | "TREND_DOWN" | "RANGE" | "VOLATILE" | "UNKNOWN";
export interface BriefDeployment {
  id: number; strategy_id: string; symbol: string; timeframe: string; mode: string; status: string; holding: string | null;
  family: string | null; regime: string | null; state: "ok" | "paused" | "closed" | "error" | "stale" | "regime";
  last_evaluated_at: string | null; last_signal_at: string | null; why: string[];
}
export interface BriefDay {
  realised_pnl: number; trades_today: number; max_trades: number | null; open_positions: number; max_open: number | null;
  loss_limit: number | null; loss_used: number; loss_left: number | null; consecutive_losses: number; max_consecutive_losses: number | null; active: boolean;
}
export interface DailyBrief {
  as_of: string; language: "en"; experience: string | null;
  session: { open: boolean; text: string; next_open: string | null; holidays_next_7_days: string[] };
  day_type: { kind: DayKind; regime: string; symbol: string | null; bias: string | null; change_pct: number | null; higher_regime: string | null; vix: number | null };
  plan: { headline: string; lines: string[]; fit_families: string[]; avoid_families: string[] };
  global_mood: { label: "POSITIVE" | "NEGATIVE" | "MIXED"; score: number; drivers: string[] } | null;
  sentiment?: SentimentRead | null;
  sentiment_view?: string[];
  market_updated_at: string | null;
  /** P0.10: how old the market figures are; `figures_shown` false = none, stale, or a placeholder (every symbol the same). */
  market_data?: { state: "fresh" | "stale" | "suspect" | "none"; updated_at: string | null; age_minutes: number | null; figures_shown: boolean };
  /** M82: which market read the card shows (its session date) or, with none, the one reason why; and "Read now". */
  read?: BriefRead;
  market: { symbols: MemorySnapshot[]; cues: MemorySnapshot[]; globals: MemorySnapshot[] };
  events: { kind: string; action: string; description: string; start_time: string | null; end_time: string | null }[];
  you: { PAPER: BriefDay; LIVE: BriefDay };
  deployments: BriefDeployment[];
  checklist: { id: string; ok: boolean | null; text: string }[];
}
export interface CoachFlag { id: string; severity: "high" | "medium" | "low" | "good"; title: string; text: string; tip: string; evidence: (string | number)[] }
export interface CoachGroup { key: string; trades: number; wins: number; win_rate: number; net_pnl: number; avg_pnl: number; label?: string }
export interface CoachReview {
  period: { days: number | null; mode: string; from: string | null; to: string | null };
  stats: {
    trades: number; wins?: number; losses?: number; win_rate?: number; net_pnl?: number; avg_win?: number; avg_loss?: number;
    profit_factor?: number | null; expectancy?: number; expectancy_r?: number | null; avg_win_r?: number | null; avg_loss_r?: number | null;
    max_drawdown?: number; longest_losing_streak?: number; trading_days?: number; best_day?: number; worst_day?: number;
  };
  flags: CoachFlag[]; focus: string[]; score: number | null; grade: string | null;
  by_strategy: CoachGroup[]; by_hour: CoachGroup[]; by_weekday: CoachGroup[]; equity: number[];
}
export interface CopilotReply {
  intent: "interview" | "coach" | "deployments" | "brief" | "guide";
  language: "en"; answer: string; source: "rules" | "ai"; note?: string;
  action: { tab: string; label: string };
  prefill?: Record<string, unknown>; prompt?: string;
  concepts?: GuideConcept[]; related?: { id: string; title: string }[];
  coach?: { stats: CoachReview["stats"]; grade: string | null; score: number | null; flags: CoachFlag[] };
  used_market_memory?: boolean;
  /** The metered cost of this answer when an external AI wrote it (tokens in/out, rupees; an estimate when the
   * model's price is not in the price list). Absent for answers from the rules. */
  usage?: { tokens_input: number; tokens_output: number; cost_inr: number; calls: number } | null;
  brief?: { day_type: DailyBrief["day_type"]; plan: DailyBrief["plan"]; checklist: DailyBrief["checklist"]; deployments: BriefDeployment[] };
}

// Phase AW: the Copilot strategist - live market study and validated strategies.
export interface StudyTimeframe {
  timeframe: string; bars: number; close: number | null; ema20: number | null; ema50: number | null; ema200: number | null;
  rsi: number | null; adx: number | null; regime: string; trend: "UP" | "DOWN" | "MIXED"; trend_text: string; above_ema200: boolean | null;
}
export interface MarketStudy {
  symbol: string; last_price: number; as_of: string; timeframes: StudyTimeframe[];
  levels: Record<string, number | null>;
  ladder: { name: string; key: string; price: number; distance_pct: number | null }[];
  atr_5m: number | null; atr_day: number | null; atr_5m_pct: number | null;
  regime: string; higher_regime: string; bias: "BULLISH" | "BEARISH" | "NEUTRAL"; bias_score: number; confidence: number | null; detail_shown?: boolean;
  character: "TREND" | "RANGE" | "VOLATILE";
  scenarios: { id: "bull" | "bear" | "range"; trigger: number | null; trigger_name?: string; target?: number; low?: number; high?: number; text: string }[];
  lines: string[]; vix: number | null; data_source?: string;
}
export interface SimMetrics {
  trades: number; win_rate: number; expectancy_r: number; profit_factor: number | null; total_r: number; max_dd_r: number;
  avg_win_r: number | null; avg_loss_r: number | null;
}
export interface StrategyCandidate {
  id: string; name: string; family: string; direction: "LONG" | "SHORT" | "BOTH"; timeframe: string; why: string;
  params: Record<string, unknown>; rules: { long: string[]; short: string[] }; exits: string;
  /** M68 PR-8 (TS1-075): what the simulation assumed (shown with the evidence, never applied to a bot). */
  test_assumptions?: string[];
  /** M68 PR-8 (TS1-075): the draft bot's exits - sent with the bot only when the trader ticks "Use the draft's exits". */
  suggested_exits?: SuggestedExits;
  // Phase BF: the same rules in plain English words, the direction and timeframe in words, a one-line summary.
  rules_text?: { long: string[]; short: string[] }; direction_text?: string; timeframe_text?: string; summary?: string;
  triggers: { name: string; price: number }[]; stop_points: number | null; risk_amount: number; quantity_hint: number | null;
  in_sample: SimMetrics; out_of_sample: SimMetrics; all: SimMetrics; oos_sessions: string[];
  verdict: "robust" | "overfit" | "weak" | "insufficient" | "sample" | "untested" | "thin"; verdict_text: string;
  trades: { date: string; dir: string; entry: number; exit: number; reason: string; pts: number; r: number }[];
  config: CustomStrategyConfig; source: "template" | "ai";
  /** P0.8 / A3: the server-held candidate this card stands for; adopt sends this id, never the config. */
  candidate_id?: number;
}
export interface StrategistResult {
  study: MarketStudy; style: string; base_timeframe: string; higher_timeframe: string; sides: string[];
  candidates: StrategyCandidate[]; best: string | null; notes: string[]; tested: number; data_source: string;
  ai_candidates: number; provider: string;
  /** Owner decision AI-KEY: set when no AI key answered (the AI part did not run): the "Connect your own AI key" note. */
  ai_key?: { code: string; message: string; settings: string } | null;
  request_parsed?: StrategistRequestParsed | null; language?: "en";
}
/** Phase BF: what the strategist understood from a plain-words request. */
export interface StrategistRequestParsed {
  symbol: string; style: "intraday" | "scalping"; direction: "auto" | "long" | "short" | "both"; language: "en";
  matched: Partial<Record<"symbol" | "style" | "direction" | "language", string>>; text: string; summary?: string;
}

/** H-C3c: a research study (a queued job) and, once drafts were tried, its deflated report. */
export type ResearchStatus = "queued" | "running" | "done" | "failed" | "interrupted";
export interface ResearchProgress { drafts_tried: number; max_drafts: number }
export interface ResearchStudy {
  study_id: string;
  status: ResearchStatus;
  error: string | null;
  idea: string;
  symbol: string;
  exchange: string;
  timeframe: string;
  days: number;
  data_source: string | null;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  progress: ResearchProgress;
}
export interface ResearchReport {
  trials: number;
  backtested: number;
  invalid: number;
  errors: number;
  summary?: string;
  disclaimer: string;
  not_simulated: string[];
  deflated: { dsr?: number | null; note?: string } | null;
  pbo: { pbo?: number | null; note?: string } | null;
  out_of_sample: { run: boolean; note?: string; [k: string]: unknown };
  earlier_studies?: number;
}
export interface ResearchTrial { seq: number; status: string; reason: string | null; metrics: Record<string, unknown>; created_at: string }
export interface ResearchStudyDetail extends Partial<ResearchStudy> {
  study_id: string;
  status: ResearchStatus;
  report: ResearchReport | null;
  trials: ResearchTrial[];
}

/** H-C4: "analyze <symbol>" - four views from the platform's read tools and a summary of the situation (never advice). */
export type MultiViewId = "technical" | "options" | "news" | "macro";
export interface MultiView {
  id: MultiViewId;
  label: string;
  ok: boolean;
  facts: Record<string, unknown>;
  as_of: string | null;
  sources: string[];
  untrusted: boolean;
  error: string | null;
  report: string;
  report_source: "rules";              // H-C4 round cap: rules-only wording
}
export interface MultiViewSummary {
  situation: string;
  leans_up: string[];
  leans_down: string[];
  risks: string[];
  possibilities: string[];
  claims: { statement: string; source: string }[];
  source: "rules";
}
export interface MultiViewUsage { calls: number; tokens_input: number; tokens_output: number; cost_inr: number }
export interface MultiViewAnalysis {
  symbol: string;
  exchange: string;
  as_of: string | null;
  views: MultiView[];
  summary: MultiViewSummary;
  note: string;
  run_id: number;
  llm_calls: number;
  prompt_version: string;
  /** H-C4 review: the analysis stopped early (time budget or a gone client); the views not read are marked. */
  limits_note?: string;
  usage?: { cheap: MultiViewUsage | null; strong: MultiViewUsage | null };
}

/** Part D4: a static egress IP registered with a broker (SEBI retail-algo framework). */
export interface StaticIp {
  broker_name: string;
  role: "PRIMARY" | "BACKUP";
  ip: string;
  registered_at: string | null;
  updated_at: string | null;
}

export interface StaticIpOverview {
  server_egress_ip: string | null;
  required_for_live: boolean;
  max_changes_per_week: number;
  ips: StaticIp[];
  warnings: string[];
}

/** Z3-b: one row of the user's PAPER journal (net = gross - charges). */
export interface PaperTradeRow {
  id: number; symbol: string; direction: string; strategy_id: string; quantity: number;
  entry_time: string | null; entry_price: number; stop_loss: number; target1: number | null;
  exit_time: string | null; exit_price: number | null; exit_reason: string | null;
  gross_pnl: number | null; charges: number; net_pnl: number | null; mark_price: number | null;
  deployment_id: number | null; charges_source: string;
}

/** Z3-b: an entry proposal that was rejected or expired - a would-have record, nothing placed. */
export interface PaperNotTaken {
  proposal_id: number; status: string; symbol: string | null; direction: string | null; proposal_price: number | null;
  stop_loss: number | null; target1: number | null; source: string | null; created_at: string | null; note: string | null;
}

/** Z3-b: the caller's own PAPER account (GET /api/paper/account; 404 while the `paper_account` flag is off). */
export interface PaperAccount {
  /** M68 PR-7: null = his starting capital is Not set (the balance and equity need it); `capital_saved`: he chose it. */
  user_id: number; mode: "PAPER"; starting_capital: number | null; balance: number | null; equity: number | null;
  capital_saved?: boolean; capital_needed?: boolean;
  /** M68 PR-7: what a new paper trade pays, his own setting in words (Not set: statutory charges only). */
  charges_model?: { brokerage_per_order: number; slippage_pct: number; with_brokerage: boolean; words: string };
  realised: { gross: number; charges: number; net: number }; unrealised: number;
  closed_trades: number; open_positions: number; wins: number; losses: number; win_rate: number | null; sessions: number;
  max_drawdown: number; max_drawdown_pct: number | null; paused: boolean; paused_reason: string | null;
  /** Trades priced from the user's own inputs (console candles) - left out of every figure here. */
  excluded_trades: number;
  positions: PaperTradeRow[]; journal: PaperTradeRow[]; not_taken: PaperNotTaken[];
  proposals: { approved_by_you: number; rejected_by_you: number; pending: number; expired_unanswered: number };
  as_of: string; note: string;
}

export interface LadderCriterion {
  key: string; label: string; value: number | null; target: number | null;
  comparison: "at_least" | "at_most" | null; met: boolean | null; note?: string;
  /** N2-1 (flag `ladder_evidence`), discipline criterion only: the scored completed weeks, oldest first. */
  weeks?: { week: string; score: number }[]; weeks_needed?: number;
  status?: "ok" | "engine_off" | "no_weeks" | "too_few_weeks";
}

/** N2-1: the user's own figures from closed PAPER trades (net after charges). Figures only when `enough`. */
export interface LadderEvidence {
  trades: number; wins: number; losses: number; flat: number; min_trades: number; enough: boolean; basis: string;
  status: "ok" | "too_few"; note?: string;
  net?: number | null; win_rate?: number | null; avg_win?: number | null; avg_loss?: number | null; payoff_ratio?: number | null;
  expectancy?: number | null; profit_factor?: number | null;
  kelly?: { fraction: number | null; status: "ok" | "negative" | "no_losses" | "no_wins"; formula: string; note: string };
  ruin?: { probability: number | null; status: "ok" | "certain" | "no_losses"; ruin_pct: number; distance: number | null; method: string; note: string };
}

/** N2-2 (flag `experience_levels`): the caller's experience level from their own PAPER record, the gates and opt-outs. */
export type ExperienceLevelKey = "BEGINNER" | "INTERMEDIATE" | "ADVANCED";
export interface ExperienceStatus {
  level: ExperienceLevelKey; level_label: string;
  levels: { key: ExperienceLevelKey; label: string; reached: boolean; opens: string[]; criteria: LadderCriterion[] }[];
  record: { closed_trades: number; sessions: number; max_drawdown_pct: number };
  gates: { key: string; label: string; opens_at: ExperienceLevelKey; opens_at_label: string; allowed_by_level: boolean; opted_out_today: boolean; allowed: boolean }[];
  opt_outs: { today: number; last_7_days: number; total: number; recent: { gate: string; gate_label: string; level: string; reason: string; day: string }[] };
  min_reason_chars: number; day: string; exits: string; as_of: string;
  created?: boolean;
}

/** N2-3 (flag `decision_tools`): the risk-of-ruin / Kelly calculator's answer. */
export interface RuinCalc {
  inputs: { win_rate: number; payoff_ratio: number; risk_pct: number; ruin_pct: number };
  expectancy_r: number;
  kelly: { fraction: number; status: "ok" | "negative"; formula: string };
  rows: { risk_pct: number; ruin_probability: number; ruin_status: "ok" | "certain"; losses_to_ruin: number; growth_per_trade_pct: number | null; chosen: boolean }[];
  method: string; note: string;
}

export interface WhatIfLeg {
  trade_id: number; symbol: string; direction: "BUY" | "SELL"; option_type: "CE" | "PE" | "FUT"; strike: number;
  expiry?: string; lots: number; premium: number; iv?: number | null;
}

/** N2-3: the caller's own open positions grouped by underlying. */
export interface WhatIfSubject {
  underlying: string; legs: WhatIfLeg[]; skipped: { trade_id: number; symbol: string; reason: string }[];
  modes: string[]; has_options: boolean; expiries: string[];
}

export interface WhatIfResult {
  underlying: string; skipped: WhatIfSubject["skipped"];
  prices: number[]; curves: { now: number[]; scenario: number[]; expiry?: number[] };
  at_spot: { now: number; scenario: number; expiry?: number };
  greeks: { delta: number; gamma: number; theta: number; vega: number; rho: number };
  spot: number; days_forward: number; iv_shift: number; max_days_forward: number; expiry: string | null;
  scenario_at: string; as_of: string; legs: WhatIfLeg[]; note: string;
}

/** N2-4 (flag `decision_tools`): the caller's own open positions by underlying and sector, beta and correlated pairs. */
export interface ExposureUnderlying {
  underlying: string; legs: number; modes: string[]; notional: number; net_quantity: number; option_premium: number;
  risk_at_stop: number; legs_without_stop: string[]; sector: string; beta: number | null; return_days: number;
}
export interface ExposurePair { a: string; b: string; r: number | null; days: number }
export interface ExposureView {
  underlyings: ExposureUnderlying[];
  sectors: { sector: string; underlyings: number; notional: number; option_premium: number; risk_at_stop: number }[];
  pairs: ExposurePair[]; move_together: ExposurePair[]; move_together_threshold: number; min_points: number; lookback_days: number;
  totals: { underlyings: number; legs: number; risk_at_stop: number; notional: number };
  market: string; market_days: number; note: string;
  /** review: beta and pairs only for the `max_computed` largest risks; the rest are listed here */
  not_computed?: string[]; max_computed?: number;
}

export interface ConeRow { sessions: number; move_1sd: number; low_1sd: number; high_1sd: number; low_2sd: number; high_2sd: number }
/** N2-4: the expected-move cone for an instrument (historical volatility or a typed IV). */
export interface ExpectedMove {
  instrument: string; close: number; close_date: string; sigma: number; method: string; window: number; horizon: number;
  cone: ConeRow[]; selected: ConeRow; note: string;
}

/** N2-5 (flag `context_panel`): one tile of the market context panel. Fields beyond the common ones depend on the tile. */
export interface ContextTile {
  status: "ok" | "stale" | "na"; source: string; as_of: string | null; reason?: string;
  [extra: string]: unknown;
}
export interface DowRead { trend: "UPTREND" | "DOWNTREND" | "RANGE"; swings: { kind: "HIGH" | "LOW"; label: string | null; price: number; date: string }[] }
export interface ContextEvent { date: string; start_time: string | null; end_time: string | null; kind: string; scope: string; action: string; description: string; today: boolean; own: boolean }
export interface ContextPanel { tiles: Record<string, ContextTile>; order: string[]; as_of: string; note: string }

/** Z3-b: the progression ladder card (PAPER stage only in Phase 0). */
/** M68 PR-8 (TS1-075): a strategist draft's suggested exits (holding and exit rules), applied only on the trader's tick. */
export interface SuggestedExits { holding: "INTRADAY" | "SWING"; exit_rules: { time_exit_at?: string | null; break_even_at_r?: number | null } }

/** M68 PR-8 (TS1-077): one value an interview plan picked for the trader (not his answer). */
export interface SuggestedValue { key: string; label: string; value: string }

export interface PaperLadder {
  /** M68 PR-8 (TS1-083): the targets are suggested milestones; they lock nothing. */
  targets_note?: string;
  stage: string;
  /** LIVE-1: the LIVE step is "switch" - it follows the one `live_trading` switch (worded by the client), never a grant. */
  stages: { key: string; label: string; status: "current" | "locked" | "done" | "switch"; note?: string }[];
  criteria: LadderCriterion[]; met: number; measured: number;
  summary: Record<string, number | null>; as_of: string;
  /** N2-1: present only while `ladder_evidence` is on. */
  evidence?: LadderEvidence;
}

/** Z5 / P1-d: the ticket's cost line (server estimate; a contract note replaces it). */
export interface TicketCostLine {
  items: { brokerage: number; stt: number; exchange: number; sebi: number; stamp: number; gst: number; slippage: number };
  total: number; at_stop_total: number; break_even_move: number | null; break_even_pct: number | null;
  gross_reward: number; gross_risk: number; net_reward: number; net_risk: number; net_reward_risk: number | null;
  segment: string; rates_of: string; slippage_pct_per_side: number; brokerage_per_order: number; basis: string;
}

export interface TicketSizing {
  capital_basis: number | null; risk_per_trade_pct: number; risk_per_trade_amount: number; user_cap: number | null; org_cap: number;
  binding: string; size_multiplier: number; cap: number; override_cap: number; lot_size: number; risk_per_unit: number;
  suggested_quantity: number; suggested_lots: number; quantity: number; lots: number | null; risk_amount: number;
  risk_pct_of_capital: number | null; gauge: number | null; within_cap: boolean; override: boolean; gauge_zone: "ok" | "override" | "over";
}

/** M76-4: his own words (free text, at most 30 characters; "" = not given). Plans stored before M76 carry a key such as
 *  "PULLBACK_AT_LEVEL" - the server sends its label. */
export type TicketSetup = string;

/** Z5 / P1-d: the plan the ticket is built from (POST /api/paper/ticket/preview and /api/paper/ticket). */
export interface TicketPlan {
  symbol: string; direction: "LONG" | "SHORT"; setup: TicketSetup; entry: number; stop_loss: number; target: number;
  time_stop?: string | null; invalidation?: string | null; checklist: Record<string, boolean>;
  quantity?: number | null; override?: boolean; override_reason?: string | null;
}

/** Z5 / P1-d: the plan checked by the server - every number here comes from the backend. */
export interface TicketView {
  symbol: string; direction: "LONG" | "SHORT"; setup: TicketSetup; setup_label: string | null; mode: "PAPER";
  entry: number; stop_loss: number; target: number; time_stop: string | null; invalidation: string | null;
  /** null: no minimum (TT-12, only the trader's own minimum is checked). */
  reward_risk: number | null; min_reward_risk: number | null; sizing: TicketSizing;
  /** M76-1: his own journal checklist rules only (none saved = an empty list, no line). */
  checklist: { key: string; label: string; checked: boolean; auto: boolean }[]; checklist_complete: boolean;
  /** Facts read against his own minimum reward:risk and his own cap (no longer checklist items). */
  auto_checks?: { key: string; label: string; checked: boolean }[];
  costs: TicketCostLine | null; errors: string[]; refusals: string[]; warnings: string[]; can_place: boolean;
  confirm_label: string | null; as_of: string;
}

/** Z5 / P1-d: a stored plan and what became of it. */
export interface TradePlanView {
  id: number; status: "PENDING" | "PLACED" | "PROPOSED" | "REFUSED" | "FAILED"; symbol: string; direction: string; setup: string; setup_label: string;
  entry: number; stop_loss: number; target: number; reward_risk: number | null; time_stop: string | null; invalidation: string | null;
  checklist: Record<string, boolean>; checklist_complete: boolean; quantity: number; risk_amount: number; risk_cap: number;
  override: boolean; override_reason: string | null; costs: TicketCostLine | Record<string, never>; reasons: string[];
  order_id: number | null; trade_id: number | null; filled: { quantity: number; price: number; risk_amount: number } | null; created_at: string;
  /** Under approval-only mode the ticket raises an ENTRY proposal; Approve places the PAPER order. */
  proposal: { id: number; status: string; result: string | null } | null;
}

export interface RiskByDefaultSettings {
  risk_per_trade_pct: number; risk_per_trade_amount: number; daily_loss_pct: number; max_trades_per_day: number; min_rr: number;
}

export interface VixGateStatus {
  enabled: boolean; state: string; underlyings: string[];
  latest: { last: number | null; prev_close: number | null; change_pct: number | null; error: string | null; captured_at: string } | null;
  bullish_paused: boolean; size_multiplier: number; messages: string[];
  settings: { spike_pct: number; high_level: number; size_cut_pct: number; max_age_minutes: number };
}

/** Z5 / P1-d: the caller's risk-by-default state (GET /api/paper/risk; 404 while the `risk_by_default` flag is off). */
export interface PaperRiskStatus {
  mode: "PAPER"; settings: RiskByDefaultSettings; effective: RiskByDefaultSettings; defaults: RiskByDefaultSettings; notes: string[];
  /** TT-12: the keys the trader set himself; every other limit is off ("Not set"). Absent from an older server. */
  set?: (keyof RiskByDefaultSettings)[];
  /** A loosening of a limit he set waits for the next IST day (a tightening applies at once); null = cleared. */
  pending: { values: Partial<Record<keyof RiskByDefaultSettings, number | null>>; from: string } | null;
  bounds: Record<keyof RiskByDefaultSettings, [number, number]>; labels: Record<keyof RiskByDefaultSettings, string>;
  /** amount null: no cap of his own (TT-12); the organisation's risk per trade still sizes the entry. */
  /** M68 PR-7: null = his starting capital is Not set (a % limit cannot be measured: `risk_cap.needs_capital`). */
  capital_basis: number | null; risk_cap: { amount: number | null; binding: string | null; by_pct: number | null; needs_capital?: boolean };
  today: { realised: number; open_marks: number; pnl: number; worst: number; limit: number; used: number | null; entries: number; max_entries: number };
  lockout: { kind: string; reason: string; pnl: number; limit: number; locked_at: string; until: string } | null;
  overrides: { today: number; total: number }; override_max_multiple: number; override_min_reason_chars: number;
  vix_gate: VixGateStatus;
  /** M76-4: setup names from his own earlier plans (offered, never required); M76-1: his own checklist rules. */
  setups: Record<string, string>; checklist: Record<string, string>; exits: string; as_of: string;
}

/** Z5 (Trade strike_breach_model): one short strike's breach chance before expiry (model estimate). */
export interface StrikeBreachLeg {
  leg: number; option_type: "CE" | "PE"; strike: number; side: "put" | "call"; expiry: string; sessions: number; dte: number | null;
  status: "ok" | "in_the_money" | "expired"; z?: number; distance_pct?: number; regime?: string;
  prob_close: number | null; prob_touch: number | null; extrapolated?: boolean; note?: string;
  required_distance?: Record<string, { z: number; distance_pct: number; strike: number } | null>;
}

export interface StrikeBreachBlock {
  available: boolean; reason: string | null; legs: StrikeBreachLeg[]; note: string; features?: Record<string, number>;
}

/** Z5 / P1-d: the caller's risk by default applied to a waiting entry proposal (flag risk_by_default). */
export interface ProposalRiskCheck {
  sizing: TicketSizing; costs: TicketCostLine | null; refusals: string[]; warnings: string[]; errors: string[];
  reward_risk: number | null; min_reward_risk: number | null;
}

/** AUD-T3: one closed bar of a bot with the reason it did or did not trade (GET /api/deployments/{id}/why). */
export interface WhyRow { bar_time: string | null; seen_at: string; code: string; label: string; detail: string | null }

/** AUD-T7: one period (this financial year or this month) of one mode's closed trades (GET /api/trades/cost-meter). */
export interface CostPeriod {
  trades: number; gross: number; charges: number; net: number;
  charges_share_of_gross: number | null; charges_per_trade: number | null; median_trade_share: number | null;
  trades_with_gross_profit: number; charges_took_whole_profit: number; from_contract_notes: number; estimated: number;
}
export interface CostMeter { year_start: string; month_start: string; modes: { mode: string; year: CostPeriod; month: CostPeriod }[] }

/** Owner 14 Nov "Ho" (flags ui_v2 + broker_book): GET /api/me/broker-book - what his own broker reports, read-only. */
export type BrokerBookPart = "positions" | "holdings" | "orders";
export interface BrokerBookPosition {
  symbol: string; exchange: string; product: string; quantity: number; side: "Long" | "Short" | "Closed";
  average_price: number | null; ltp: number | null; pnl: number | null;
}
export interface BrokerBookHolding {
  symbol: string; exchange: string; quantity: number; average_price: number | null; ltp: number | null; value: number | null; pnl: number | null;
}
export interface BrokerBookOrder {
  symbol: string; exchange: string | null; side: string; quantity: number; filled_quantity: number; order_type: string;
  product: string | null; status: string; price: number | null; average_price: number | null; placed_at: string | null;
}
/** One list of one broker session: its rows, or a plain sentence instead (a static-IP refusal, a session to renew, ...). */
export interface BrokerBookList<Row> { rows: Row[]; message: string | null }
export interface BrokerBookAccount {
  broker: string; broker_label: string; account_label: string | null; age_seconds: number;
  positions?: BrokerBookList<BrokerBookPosition>; holdings?: BrokerBookList<BrokerBookHolding>; orders?: BrokerBookList<BrokerBookOrder>;
}
export interface BrokerBook { parts: BrokerBookPart[]; accounts: BrokerBookAccount[] }
