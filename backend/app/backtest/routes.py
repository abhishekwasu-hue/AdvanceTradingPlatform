"""Phase J2: backtest records and robustness endpoints.

* `GET  /api/backtests`            - this organisation's saved runs (newest first)
* `GET  /api/backtests/{id}`       - one run with its stored metrics and analytics
* `POST /api/backtest/monte-carlo` - run the backtest, then resample its trades
* `POST /api/backtest/walk-forward`- run the same strategy on consecutive windows

`/api/backtest` itself (app/main.py) records a run whenever the caller is logged in.
"""
import copy
import json
from dataclasses import replace
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, require_trader
from app.backtest import chain_recorder
from app.backtest.engine import ENGINE_VERSION, run_backtest
from app.backtest.models import ModelError, ModelSet
from app.backtest.optimizer import MAX_COMBOS, optimize
from app.backtest.options import OptionChainSnapshotRow, SnapshotPricer, StoredEodPricer, SyntheticPricer, VolatilityModel, underlying_name
from app.backtest.options_engine import ENGINE_VERSION as OPTIONS_ENGINE_VERSION
from app.backtest.options_engine import OptionBacktestConfig, OptionBacktestError, run_option_backtest
from app.backtest.repro import config_hash, fingerprint
from app.backtest.robustness import monte_carlo, walk_forward
from app.backtest.server_candles import DataChoice
from app.backtest.server_candles import fill as fill_candles
from app.core.enums import ExpiryRule, OptionPosition, OptionStrategy, StrikeRule
from app.core.models import BacktestResult, OHLCVBar, RiskConfig, bars_to_dataframe
from app.custom_strategies.resolver import resolve_strategy
from app.db.models import BacktestRunRecord, User
from app.db.session import get_session
from app.execution.paper_charges import STATUTORY_ONLY, PaperCharges
from app.instruments.spreads import MAX_CUSTOM_LEGS, CustomLeg
from app.market_data.calendar import load_holidays
from app.strategy_templates import exits as exit_settings
from app.strategy_templates.exits import TemplateExitsBody
from app.trading.exit_rules import ExitRules

router = APIRouter(tags=["backtest"])


class ExitRulesBody(BaseModel):
    trailing_stop_pct: float | None = Field(default=None, gt=0, lt=100, allow_inf_nan=False)
    break_even_at_r: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    # Technical bound, not a trading cap (~19 years): keeps the time arithmetic safe; any holding period a user sets fits.
    time_exit_minutes: int | None = Field(default=None, ge=1, le=10_000_000)
    time_exit_at: Optional[str] = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    # M99 P7 (flag risk_options): the trader's own scale-out - his share of the lots at his level in R (both or none).
    scale_out_at_r: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    scale_out_pct: float | None = Field(default=None, gt=0, lt=100, allow_inf_nan=False)

    def to_rules(self) -> ExitRules:
        return ExitRules(**self.model_dump())


class CustomLegBody(BaseModel):
    right: str = Field(pattern="^(CE|PE|ce|pe)$")
    role: str = Field(pattern="^(SHORT|LONG|short|long)$")
    # M68 PR-4 (TS1-038 / 047): each leg names its own strike (no ATM pre-pick); no AiAlgoDesk ceiling on its distance or ratio.
    strike_rule: StrikeRule
    strike_offset: int = Field(default=0, ge=0)
    ratio: int = Field(default=1, ge=1)


class OptionBacktestBody(BaseModel):
    """Phase W: trade the signals as options. The deployment fields (structure, expiry/strike
    rules, width, exit percentages, custom legs, max lots) plus the simulation's own knobs."""
    option_strategy: OptionStrategy = OptionStrategy.SINGLE
    # M68 PR-4 (TS1-039 / 042 / 047): no pre-chosen side, expiry, strike, distance, width or ratio and no AiAlgoDesk ceiling on
    # them - not sent = the user's own Trade settings > Options (`own_options`), Not set there either = a 422 at the field.
    option_position: OptionPosition | None = None
    expiry_rule: ExpiryRule | None = None
    strike_rule: StrikeRule | None = None
    strike_offset: int | None = Field(default=None, ge=0)
    spread_width: int | None = Field(default=None, ge=1)
    ratio_shorts: int | None = Field(default=None, ge=1)
    target_credit_pct: Optional[float] = Field(default=None, ge=5, le=95)
    stop_credit_pct: Optional[float] = Field(default=None, ge=10, le=500)
    underlying_breach_exit: bool = False
    # Owner order EXIT-ONLY (as the deployment request): accepted for older clients and ignored - no premium floor / ceiling
    premium_stop_pct: Optional[float] = None
    custom_legs: Optional[List[CustomLegBody]] = Field(default=None, max_length=MAX_CUSTOM_LEGS)
    max_lots: int | None = Field(default=None, ge=1)               # M68 PR-4 (TS1-046): no AiAlgoDesk ceiling
    # Conventions: None = the exchange's current one for the underlying.
    lot_size: Optional[int] = Field(default=None, ge=1, le=10000)
    strike_step: Optional[float] = Field(default=None, gt=0)
    expiry_weekday: Optional[int] = Field(default=None, ge=0, le=4, description="0 = Monday ... 4 = Friday")
    weekly_expiry: Optional[bool] = None
    # Pricing: "synthetic" (Black-Scholes), "snapshots" (recorded quotes, synthetic fallback when
    # allowed) or "uploaded" (the rows in `option_chain`).
    pricing: str = Field(default="synthetic", pattern=r"^(synthetic|snapshots|uploaded)$")
    implied_volatility: Optional[float] = Field(default=None, gt=0.01, le=3.0, description="fraction: 0.14 = 14%; None = realised vol")
    realised_vol_window: int = Field(default=20, ge=5, le=500)
    # M68 PR-4 (TS1-100): None = the user's own rate (Trade settings > Options > Risk-free rate), else the platform's.
    risk_free_rate: float | None = Field(default=None, ge=0, le=1)
    snapshot_max_age_minutes: int = Field(default=15, ge=1, le=1440)
    allow_synthetic_fallback: bool = True
    option_chain: Optional[List[OptionChainSnapshotRow]] = Field(default=None, max_length=500_000)
    intraday: bool = True
    hold_for_days: bool = False       # M55 T1: a credit structure held for days (no square-off at the close)
    # M68 PR-5 (TS1-041): the user's own "Hold written straddles and strangles overnight" (Risk limits), as the bot reads it
    hold_written_overnight: bool = False

    @field_validator("premium_stop_pct", mode="before")
    @classmethod
    def _ignored_premium_stop(cls, value: Any) -> None:
        del value
        return None

    def to_config(self, holidays=()) -> OptionBacktestConfig:
        # Read after `own_options`: every choice the structure uses is the user's own; a field it does not use (the
        # strike rule of a straddle, the side of a spread) is not passed and nothing builds from it.
        chosen = {k: v for k, v in (("option_position", self.option_position), ("expiry_rule", self.expiry_rule),
                                    ("strike_rule", self.strike_rule), ("spread_width", self.spread_width),
                                    ("risk_free_rate", self.risk_free_rate)) if v is not None}
        return OptionBacktestConfig(
            option_strategy=self.option_strategy, strike_offset=self.strike_offset or 0, ratio_shorts=self.ratio_shorts, **chosen,
            target_credit_pct=self.target_credit_pct, stop_credit_pct=self.stop_credit_pct, premium_stop_pct=self.premium_stop_pct,
            underlying_breach_exit=self.underlying_breach_exit,
            custom_legs=[CustomLeg.from_dict(leg.model_dump()) for leg in (self.custom_legs or [])], max_lots=self.max_lots,
            lot_size=self.lot_size, strike_step=self.strike_step, expiry_weekday=self.expiry_weekday, weekly_expiry=self.weekly_expiry,
            holidays=set(holidays), implied_volatility=self.implied_volatility, realised_vol_window=self.realised_vol_window,
            intraday=self.intraday, hold_for_days=self.hold_for_days,
            hold_written_overnight=self.hold_written_overnight,
        )


async def own_options(session: AsyncSession, user: User | None, opts: OptionBacktestBody) -> None:
    """M68 PR-4 (TS1-039): a field the backtest form did not send takes the user's OWN Trade settings > Options value;
    Not set there either = a 422 at the field ("Needs your setting: ..."), as the bot form (app/deployments/routes.py)."""
    from app.instruments import option_defaults
    from app.instruments.contracts import RULE_STRIKE_STRUCTURES
    from app.instruments.spreads import RATIO_SPREADS, WIDTH_STRUCTURES
    mine = await option_defaults.load(session, user)
    structure = opts.option_strategy
    single, rule_strike = structure == OptionStrategy.SINGLE, structure.value in RULE_STRIKE_STRUCTURES
    if opts.expiry_rule is None and mine.expiry_rule:
        opts.expiry_rule = ExpiryRule(mine.expiry_rule)
    if single and opts.option_position is None and mine.option_position:
        opts.option_position = OptionPosition(mine.option_position)
    if rule_strike and opts.strike_rule is None and mine.strike_rule:
        opts.strike_rule = StrikeRule(mine.strike_rule)
    away = rule_strike and opts.strike_rule in (StrikeRule.ITM, StrikeRule.OTM)
    otm_offset = structure in (OptionStrategy.IRON_CONDOR, OptionStrategy.SHORT_STRANGLE, OptionStrategy.LONG_STRANGLE)
    if (away or otm_offset) and not opts.strike_offset and mine.strike_offset:
        opts.strike_offset = mine.strike_offset
    if structure in WIDTH_STRUCTURES and opts.spread_width is None:
        opts.spread_width = mine.spread_width
    if structure in RATIO_SPREADS and opts.ratio_shorts is None:
        opts.ratio_shorts = mine.ratio
    if opts.risk_free_rate is None:
        opts.risk_free_rate = option_defaults.risk_free_rate(mine)
    problems = []
    need = lambda field, name: problems.append({"loc": ["body", "options", field], "type": "needs_setting",  # noqa: E731
                                                "msg": option_defaults.needs_setting(name)})
    if opts.expiry_rule is None:
        need("expiry_rule", "expiry_rule")
    if single and opts.option_position is None:
        need("option_position", "option_position")
    if rule_strike and opts.strike_rule is None:
        need("strike_rule", "strike_rule")
    elif (away or otm_offset) and not opts.strike_offset:
        need("strike_offset", "strike_offset")
    if opts.strike_rule == StrikeRule.ATM and rule_strike and opts.strike_offset:
        raise HTTPException(status_code=400, detail="strike_offset only applies to ITM/OTM strikes")
    if structure in WIDTH_STRUCTURES and opts.spread_width is None:
        need("spread_width", "spread_width")
    if structure in RATIO_SPREADS and opts.ratio_shorts is None:
        need("ratio_shorts", "ratio")
    if problems:
        raise HTTPException(status_code=422, detail=problems)


class BacktestBody(DataChoice):
    strategy_id: str
    symbol: str
    base_timeframe: str
    # M55 T3: no candles = the server loads them for symbol / timeframe (server_candles); posted = "paste your own data".
    candles: list[OHLCVBar] = Field(default_factory=list)
    risk_config: Optional[RiskConfig] = None
    strategy_params: Optional[Dict] = None
    exit_rules: Optional[ExitRulesBody] = None
    data_source: str = Field(default="uploaded", max_length=30, description="set by the server (M55 T3); a client label is ignored")
    # Phase W: present = an option backtest on the same signals.
    options: Optional[OptionBacktestBody] = None
    # Realism C2: execution models (fill, slippage, ...); omitted = the defaults, i.e. the engine before C2.
    execution_models: Optional[Dict[str, Any]] = None
    # Strategy templates section 5: a template's exit choice (stop source / target rule); omitted = as before.
    template_exits: Optional[TemplateExitsBody] = None

    @property
    def engine_version(self) -> str:
        return OPTIONS_ENGINE_VERSION if self.options is not None else ENGINE_VERSION


async def _strategy(body: BacktestBody, user: Optional[User], session: AsyncSession):
    try:
        strategy = copy.copy(await resolve_strategy(body.strategy_id, user, session))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if body.strategy_params:
        strategy.params = {**strategy.params, **body.strategy_params}
    return with_template_exits(strategy, body)


def with_template_exits(strategy, body: "BacktestBody"):
    """Section 5: the request's exit choice on a template strategy (checked against the instrument the run trades: the
    underlying, or the option structure in `options`); none = the strategy unchanged. A refusal is a 422 with the
    plain messages."""
    if body.template_exits is None:
        return strategy
    kind, structure = ("OPTION", body.options.option_strategy) if body.options is not None else ("UNDERLYING", None)
    try:
        choice = exit_settings.checked(strategy, body.template_exits, kind, structure)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"problems": exc.args[0]}) from exc
    if choice.is_default:
        return strategy
    strategy.use_exits(choice)
    return strategy


async def _models_allowed(session: AsyncSession, models: ModelSet, tenant_id: Optional[int]) -> None:
    """N7 C2b: the models added after C2 PR 1 (next_open, spread_half, volume_share, fixed_ms) need the operator flag
    `backtest_models` (off by default); without it the request is refused with the reason, never run on other models."""
    from app.backtest.models import FLAG as MODELS_FLAG
    from app.platform.controls import flag_enabled
    chosen = models.flagged()
    if chosen and not await flag_enabled(session, MODELS_FLAG, tenant_id):
        raise HTTPException(status_code=403, detail=f"execution_models {', '.join(f'{k}={v}' for k, v in sorted(chosen.items()))}: "
                                                    f"these models are not enabled for this organisation (flag {MODELS_FLAG})")


async def user_cutoffs(session: AsyncSession, user: User | None, exchange: str | None = None, symbol: str | None = None) -> tuple:
    """M68 PR-3 (TS1-027, parity scan = backtest = live): the user's own (new entries from, new entries until, square-off
    time) for the venue, exactly as the worker reads them; (None, None, None) for no user or Not set. The venue is the
    symbol's own where the registry knows it (as the engine's clock), else `exchange`."""
    from app.execution import exit_settings
    from app.instruments.registry import get_contract_spec
    from app.market_data.calendar import session_family
    own = await exit_settings.load(session, user)
    spec = get_contract_spec(symbol) if symbol else None
    family = session_family(spec.exchange if spec is not None else exchange)
    return own.entries_from(family), own.entries_until(family), own.square_off_at(family)


class BacktestRunner:
    """Phase W: one object that runs `body` as an underlying or an option backtest, so every
    endpoint (plain, Monte Carlo, walk-forward) dispatches the same way. Built once per request:
    the option pricer (recorded quotes for the candle span, the holiday calendar) is loaded here."""

    def __init__(self, body: BacktestBody, risk: RiskConfig, pricer=None, holidays=(), cutoffs=(None, None, None),
                 charges: PaperCharges | None = None) -> None:
        self.body = body
        self.risk = risk
        # M68 PR-3 (TS1-027, D1): the user's own (new entries from, until, square-off time); Not set = none (as live).
        self.cutoffs = cutoffs
        # M68 PR-7 (TS1-069): the trader's own paper charges (None: statutory charges only) - backtest = paper (parity).
        self.charges = charges or STATUTORY_ONLY
        self.rules = body.exit_rules.to_rules() if body.exit_rules else None
        self.config = body.options.to_config(holidays) if body.options is not None else None
        if self.config is not None:
            self.config.entries_from, self.config.entries_until, self.config.square_off_at = cutoffs
        if self.config is not None and body.template_exits is not None:
            self.config.stop_source = body.template_exits.stop_source        # section 5: PREMIUM_PCT on a single option
        self.pricer = pricer
        self.pricing_note: str | None = None      # M71 PL-7: why recorded end-of-day premiums were not used
        try:
            self.models = ModelSet(**(body.execution_models or {}))
            self.models.built()                       # N7 C2b: a bad model parameter is a 422 here, not a 500 mid-run
        except (ModelError, TypeError) as exc:
            raise HTTPException(status_code=422, detail=f"execution_models: {exc}") from exc
        if body.options is not None and (self.models.fill != "touch" or self.models.latency != "zero" or self.models.slippage == "volume_share"):
            # N7 C2c: the option engine takes slippage, margin and pricing models; fills and latency act on traded bars only
            raise HTTPException(status_code=422, detail="execution_models: fill / latency models and volume_share slippage apply to single-leg "
                                                        "backtests only")
        if body.options is None and self.models.pricing != "recorded_only":
            raise HTTPException(status_code=422, detail="execution_models: the pricing model applies to option backtests only")

    @classmethod
    async def build(cls, body: BacktestBody, risk: RiskConfig, session: AsyncSession, tenant_id: int | None = None,
                    user: User | None = None) -> "BacktestRunner":
        """M68 PR-7 (TS1-066): with `user`, the run starts from HIS capital (his own `risk.capital`, else his paper
        account's / saved Trade settings value; Not set: none) and pays his paper charges - as his paper fills do."""
        charges: PaperCharges | None = None
        if user is not None:
            from app.paper import paper_settings
            risk, charges = await paper_settings.backtest_inputs(session, user, risk)
        cutoffs = await user_cutoffs(session, user, body.exchange, body.symbol)      # M68 PR-3 (TS1-027)
        if body.options is not None:
            await own_options(session, user, body.options)                   # M68 PR-4: his own Options, else asked
        if body.options is None:
            runner = cls(body, risk, cutoffs=cutoffs, charges=charges)
            await _models_allowed(session, runner.models, tenant_id)
            if runner.rules is not None and runner.rules.scale_out_ready and tenant_id is not None:
                # M99 P7: the scale-out is read only while the `risk_options` flag is ON (as the worker reads it)
                from app.risk_engine import risk_options
                if not await risk_options.flag_on(session, tenant_id):
                    runner.rules = replace(runner.rules, scale_out_at_r=None, scale_out_pct=None)
            return runner
        await _models_allowed(session, cls(body, risk).models, tenant_id)       # N7 C2c: the option engine's models too
        opts = body.options
        holidays = await load_holidays(session)
        pricer = None
        # M71 PL-7 (owner order): on DAILY (or longer) bars the tenant's RECORDED end-of-day premiums (seeded NSE F&O
        # bhavcopy closes) price a leg at its bar's session close first; the model prices only legs with none, and the
        # result counts both. Intraday bars are priced by the model (an end-of-day close is no intraday premium).
        eod: list[OptionChainSnapshotRow] = []
        note: str | None = None
        if opts.pricing in ("synthetic", "snapshots") and tenant_id is not None and body.candles:
            eod, note = await _recorded_eod(session, tenant_id, body)
        if opts.pricing == "synthetic" and eod:
            pricer = StoredEodPricer(eod, fallback=SyntheticPricer(VolatilityModel(fixed_iv=opts.implied_volatility,
                                                                                    window=opts.realised_vol_window), opts.risk_free_rate))
        if opts.pricing != "synthetic":
            fallback = SyntheticPricer(VolatilityModel(fixed_iv=opts.implied_volatility, window=opts.realised_vol_window), opts.risk_free_rate) \
                if opts.allow_synthetic_fallback else None
            if opts.pricing == "uploaded":
                rows = opts.option_chain or []
                if not rows:
                    raise HTTPException(status_code=400, detail="pricing=uploaded needs option_chain rows")
            else:
                underlying, _ = underlying_name(body.symbol)
                start, end = _span(body.candles)
                from app.market_data import live_access
                # BT1b: recorded chains came through other organisations' broker sessions - not used with byob_data_tier on.
                byob = tenant_id is not None and await live_access.byob_on(session, tenant_id)
                rows = [] if byob else await chain_recorder.load_rows(session, underlying, start, end, tenant_id=tenant_id)
                if eod:                    # recorded intraday quotes first, then the recorded day's close, then the model
                    fallback = StoredEodPricer(eod, fallback=fallback)  # type: ignore[assignment]
                if not rows and fallback is None:
                    raise HTTPException(status_code=400, detail=(
                        "Recorded option-chain quotes are not used while the bring-your-own-broker data tier is on; "
                        "allow the synthetic fallback or upload rows") if byob else (
                        f"No recorded option-chain quotes for {underlying} in the candle span; allow the synthetic fallback or upload rows"))
            pricer = SnapshotPricer(rows, max_age_minutes=opts.snapshot_max_age_minutes, fallback=fallback)
        runner = cls(body, risk, pricer=pricer, holidays=holidays, cutoffs=cutoffs, charges=charges)
        runner.pricing_note = note
        return runner

    def run(self, strategy, df) -> BacktestResult:
        if self.config is None:
            result = run_backtest(strategy, df, self.body.symbol, self.body.base_timeframe, self.risk, exit_rules=self.rules,
                                  models=self.models, cutoffs=self.cutoffs, charges=self.charges)
        else:
            try:
                result = run_option_backtest(strategy, df, self.body.symbol, self.body.base_timeframe, self.risk, self.config,
                                             exit_rules=self.rules, pricer=self.pricer, models=self.models, charges=self.charges)
            except ModelError as exc:
                raise HTTPException(status_code=422, detail=f"execution_models: {exc}") from exc
            except OptionBacktestError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        if self.pricing_note and result.options is not None:
            result.options["pricing_note"] = self.pricing_note          # M71 PL-7: model-priced, and why
        # Realism C4: what produced this result, as hashes (recorded with the run).
        result.reproducibility = fingerprint(
            result, df, engine_version=self.body.engine_version, strategy_id=self.body.strategy_id, params=getattr(strategy, "params", None),
            symbol=self.body.symbol.upper(), base_timeframe=self.body.base_timeframe, risk=self.risk,
            exit_rules=self.body.exit_rules, options=self.body.options.model_dump(exclude={"option_chain"}) if self.body.options else None,
            option_chain=data_version_of_chain(self.body.options.option_chain) if self.body.options and self.body.options.option_chain else None,
            # C2: only a non-default model set enters the hash, so default runs keep the hash they had before C2.
            **({} if self.models.is_default else {"execution_models": self.models.describe()}),
            # M68 PR-7: likewise only his own paper charges (statutory-only runs keep their hash)
            **({} if self.charges == STATUTORY_ONLY else {"paper_charges": {"brokerage_per_order": self.charges.brokerage_per_order,
                                                                             "slippage_pct": self.charges.slippage_pct}}),
            # section 5: likewise only a chosen template exit enters it
            # (M94: the level enters it only when one is chosen, so a run without one keeps its hash)
            **({"template_exits": self.body.template_exits.model_dump(exclude={"target_level"} if self.body.template_exits.target_level is None
                                                                      else None)} if self.body.template_exits is not None
               and not self.body.template_exits.to_exits().is_default else {}),
            # the user's own entry / square-off times enter it only when one is set, so runs without them keep their hash
            **({"cutoffs": [t.isoformat() if t else None for t in self.cutoffs]} if any(self.cutoffs) else {}))
        return result


def data_version_of_chain(rows) -> str:
    """Uploaded option quotes are data too: hashed into the config so a different chain is a different run."""
    return config_hash(rows=[r.model_dump(mode="json") for r in rows])


async def _recorded_eod(session: AsyncSession, tenant_id: int, body: "BacktestBody") -> tuple:
    """(rows, note): the recorded end-of-day premiums for a daily-or-longer option backtest - only strikes near the
    candles' range and expiries the span can trade; ([], plain note) when the bars are intraday or the span holds more
    than the reader takes (the run is then priced by the model, never refused)."""
    from datetime import timedelta

    from app.backtest.options import daily_or_longer
    from app.market_lake import seed_store
    underlying = underlying_name(body.symbol)[0]
    start, end = _span(body.candles)
    if not daily_or_longer(body.base_timeframe):
        if await seed_store.has_premiums(session, tenant_id, underlying, start, end):
            return [], ("Recorded end-of-day premiums price daily bars only; these intraday bars were priced by the model.")
        return [], None
    lo = min(float(c.low) for c in body.candles) * (1 - seed_store.STRIKE_BAND)
    hi = max(float(c.high) for c in body.candles) * (1 + seed_store.STRIKE_BAND)
    try:
        rows = await seed_store.option_premiums(session, tenant_id, underlying, start, end + timedelta(days=1),
                                                strikes=(lo, hi), expiry_until=end + timedelta(days=seed_store.EXPIRY_HORIZON_DAYS))
    except ValueError:
        return [], ("The span holds more recorded end-of-day premiums than one run reads; this run was priced by the model - "
                    "choose a shorter span to use them.")
    return rows, None


async def _refused_windows(session: AsyncSession, tenant_id: int | None, symbol: str) -> list:
    """M71 PL-7b: the tenant's sealed / contaminated windows for `symbol`; a symbol the policy cannot read -> 400."""
    from app.backtest.data_policy import HoldoutError
    from app.market_lake import data_use
    try:
        return await data_use.windows_for(session, tenant_id, symbol, refused_only=True)
    except HoldoutError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _span(candles: List[OHLCVBar]):
    from app.backtest.options import to_utc
    stamps = sorted(to_utc(c.timestamp) for c in candles)
    return stamps[0], stamps[-1]


async def record_run(session: AsyncSession, user: Optional[User], body: BacktestBody, result: BacktestResult) -> Optional[int]:
    """Persist a run for a logged-in caller: what ran, on what data, with which result."""
    if user is None or not body.candles:
        return None
    headline = result.model_dump(exclude={"trades", "equity_curve", "analytics", "options"})
    headline["analytics"] = result.analytics
    if result.options:
        # Phase W: the option run's summary without the per-structure legs (kept small on the record).
        headline["options"] = {k: v for k, v in result.options.items() if k != "structures"}
    params = dict(body.strategy_params or {})
    if body.options is not None:
        params["_options"] = body.options.model_dump(exclude={"option_chain"}, exclude_none=True)
    record = BacktestRunRecord(
        tenant_id=user.tenant_id, user_id=user.id, strategy_id=body.strategy_id, symbol=body.symbol.upper(),
        base_timeframe=body.base_timeframe, params_json=json.dumps(params, default=str) if params else None,
        exit_rules=result.exit_rules, data_source=body.data_source, bars=len(body.candles),
        data_from=body.candles[0].timestamp, data_to=body.candles[-1].timestamp, engine_version=body.engine_version,
        metrics_json=json.dumps(headline, default=str),
    )
    session.add(record)
    await session.commit()
    await session.refresh(record)
    return record.id


def _run_summary(r: BacktestRunRecord, full: bool = False) -> dict:
    metrics = json.loads(r.metrics_json or "{}")
    out = {
        "id": r.id, "strategy_id": r.strategy_id, "symbol": r.symbol, "base_timeframe": r.base_timeframe,
        "params": json.loads(r.params_json) if r.params_json else None, "exit_rules": json.loads(r.exit_rules) if r.exit_rules else None,
        "data_source": r.data_source, "bars": r.bars, "data_from": r.data_from.isoformat() if r.data_from else None,
        "data_to": r.data_to.isoformat() if r.data_to else None, "engine_version": r.engine_version,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "total_trades": metrics.get("total_trades"), "net_pnl": metrics.get("net_pnl"), "win_rate": metrics.get("win_rate"),
        "max_drawdown": metrics.get("max_drawdown"), "profit_factor": metrics.get("profit_factor"),
        "reproducibility": metrics.get("reproducibility"),
    }
    if full:
        out["metrics"] = metrics
    return out


@router.get("/api/backtests")
async def list_runs(limit: int = 50, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> List[dict]:
    rows = await session.scalars(select(BacktestRunRecord).where(BacktestRunRecord.tenant_id == user.tenant_id)
                                 .order_by(BacktestRunRecord.id.desc()).limit(max(1, min(limit, 500))))
    return [_run_summary(r) for r in rows]


@router.get("/api/backtests/{run_id}")
async def get_run(run_id: int, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict:
    record = await session.get(BacktestRunRecord, run_id)
    if record is None or record.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="No such backtest run")
    return _run_summary(record, full=True)


class BacktestBarsBody(BaseModel):
    """Owner order 23 Oct: the bars a backtest page runs on, chosen by the server (app/backtest/bar_source.py)."""
    symbol: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9 &._:-]+$")
    exchange: str = Field(default="NSE", pattern=r"^(NSE|BSE|NFO|BFO|MCX|CDS)$")
    timeframe: str = Field(min_length=1, max_length=10)
    lookback_days: int = Field(default=30, ge=1, le=730, description="calendar days; intraday at most 30 (the candles route's caps), "
                               "a backfilled index's 15M / 30M / 1H up to the stored history's depth")
    broker: Optional[str] = Field(default=None, max_length=20)


@router.post("/api/backtest/bars")
async def backtest_bars(body: BacktestBarsBody, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict:
    """Your broker's bars when its session is usable, else AiAlgoDesk's stored Daily history (flag `backtest_stored_history`),
    else 409 with what is missing - plus where the prices came from and the date range, in plain words. Reads only: the
    caller's own organisation's broker session, or the shared Daily lake (never another organisation's private store);
    M55 T4: for a backfilled index's 15M / 30M / 1H also the stored index history while the data tier is off
    (bar_source.stored_intraday_frame)."""
    from app.backtest import bar_source
    from app.core import config as app_config
    from app.market_data.candles_routes import DAILY_MAX_LOOKBACK_DAYS, INTRADAY_MAX_LOOKBACK_DAYS
    if bar_source.timeframe_kind(body.timeframe):
        cap = DAILY_MAX_LOOKBACK_DAYS
    elif bar_source.stored_intraday_tf(body.timeframe) and bar_source.stored_intraday_key(body.symbol, body.exchange):
        cap = max(INTRADAY_MAX_LOOKBACK_DAYS, app_config.LAKE_BACKFILL_INTRADAY_DAYS)    # M55 T4: stored index history
    else:
        cap = INTRADAY_MAX_LOOKBACK_DAYS
    bars = await bar_source.resolve(session, user.tenant_id, body.symbol, body.exchange, body.timeframe,
                                    lookback_days=min(body.lookback_days, cap), user=user, broker=body.broker, stored_beyond_broker=True)
    return {"symbol": body.symbol.strip().upper(), "timeframe": body.timeframe, **bars.info(), "candles": bar_source.frame_bars(bars.frame)}


@router.post("/api/backtest/monte-carlo")
async def backtest_monte_carlo(
    body: BacktestBody, runs: int = 1000, seed: Optional[int] = 42,
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
) -> dict:
    await fill_candles(session, user, body)                                     # M55 T3: server-side candles
    strategy = await _strategy(body, user, session)
    risk = body.risk_config or RiskConfig()
    runner = await BacktestRunner.build(body, risk, session, tenant_id=user.tenant_id, user=user)
    result = await run_in_threadpool(runner.run, strategy, bars_to_dataframe(body.candles))        # P0.1 / S3
    result.data_source = body.data_source
    capital = float(runner.risk.capital or 0.0)     # DEF-0 / M68 PR-7 (TS1-066): his own capital; Not set: 0
    mc = await run_in_threadpool(monte_carlo, result.trades, capital, runs=max(100, min(runs, 5000)), seed=seed)
    if runner.risk.capital is None and mc.get("runs"):   # a fall of half the capital cannot be measured without one
        mc["risk_of_ruin_pct"] = None
        mc["risk_of_ruin_note"] = "Needs your starting capital (Settings › Trade settings › Paper account)"
    return {"backtest": result.model_dump(exclude={"trades", "equity_curve", "analytics", "options"}), "monte_carlo": mc}


@router.post("/api/backtest/walk-forward")
async def backtest_walk_forward(
    body: BacktestBody, folds: int = 4,
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
) -> dict:
    await fill_candles(session, user, body)                                     # M55 T3: server-side candles
    strategy = await _strategy(body, user, session)
    risk = body.risk_config or RiskConfig()
    runner = await BacktestRunner.build(body, risk, session, tenant_id=user.tenant_id, user=user)
    # M71 PL-7b: walk-forward is a calibration check - the tenant's sealed / contaminated rows are left out first
    from app.backtest import data_policy
    windows = await _refused_windows(session, user.tenant_id, body.symbol)
    frame = bars_to_dataframe(body.candles)
    allowed = data_policy.filter_allowed(frame, None, windows)
    dropped = int(len(frame) - len(allowed))
    if dropped and allowed.empty:
        raise HTTPException(status_code=400, detail=data_policy.windows_reason(windows, dropped))
    result = await run_in_threadpool(walk_forward, strategy, allowed, body.symbol, body.base_timeframe, runner.risk, folds=folds,
                                     # N7 C2b: chosen execution models apply to every window (never silently dropped); M68
                                     # PR-7: so do his own paper charges
                                     runner=runner.run if body.options is not None or not runner.models.is_default
                                     or runner.charges != STATUTORY_ONLY else None)
    if dropped:
        result = {**result, "data_policy": {"bars_left_out": dropped, "reason": data_policy.windows_reason(windows, dropped)}}
    return result


# --- Phase W: recorded option-chain quotes -------------------------------------------------

@router.get("/api/backtest/option-chain/coverage")
async def option_chain_coverage(underlying: Optional[str] = None, user: User = Depends(get_current_user),
                                session: AsyncSession = Depends(get_session)) -> List[dict]:
    """What the recorder has captured so far, per underlying (platform-wide reference data)."""
    from app.market_data import live_access
    if await live_access.byob_on(session, user.tenant_id):
        raise live_access.LiveDataRefused("Recorded option chains came through other sessions' broker feeds, so they are not shown while "
                                          "the bring-your-own-broker data tier is on.")
    return await chain_recorder.coverage(session, underlying_name(underlying)[0] if underlying else None, tenant_id=user.tenant_id)


@router.get("/api/backtest/option-chain/snapshots")
async def option_chain_snapshots(underlying: str, start: datetime, end: datetime, limit: int = 20000,
                                 user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> List[dict]:
    from app.market_data import live_access
    if await live_access.byob_on(session, user.tenant_id):
        # BT1b: recorded chains came through other organisations' broker sessions.
        raise live_access.LiveDataRefused("Recorded option chains came through other sessions' broker feeds, so they are not shown while "
                                          "the bring-your-own-broker data tier is on; upload your own rows or use the synthetic pricer.")
    rows = await chain_recorder.load_rows(session, underlying_name(underlying)[0], start, end, tenant_id=user.tenant_id,
                                        limit=max(1, min(limit, 200_000)))
    return [r.model_dump(mode="json") for r in rows]


class SnapshotUploadBody(BaseModel):
    underlying: str = Field(min_length=1, max_length=50)
    rows: List[OptionChainSnapshotRow] = Field(min_length=1, max_length=200_000)


@router.post("/api/backtest/option-chain/snapshots")
async def upload_option_chain_snapshots(body: SnapshotUploadBody, user: User = Depends(require_trader),
                                        session: AsyncSession = Depends(get_session)) -> dict:
    """Bring your own quotes: rows exported from another recorder become this organisation's history (Z10-c: only its
    own backtests see them - never another organisation's, and they never stand in for the recorder's capture)."""
    underlying, _ = underlying_name(body.underlying)
    written = await chain_recorder.store_uploaded(session, underlying, body.rows, tenant_id=user.tenant_id)
    return {"underlying": underlying, "received": len(body.rows), "written": written}


class OptimizeBody(DataChoice):
    strategy_id: str
    symbol: str
    base_timeframe: str
    candles: list[OHLCVBar] = Field(default_factory=list)            # M55 T3: as BacktestBody
    data_source: str = Field(default="uploaded", max_length=30, description="set by the server (M55 T3)")
    param_grid: Dict[str, List] = Field(description=f"parameter -> candidate values; at most {MAX_COMBOS} combinations")
    metric: str = Field(default="net_pnl", pattern=r"^(net_pnl|expectancy|profit_factor|win_rate)$")
    split: float = Field(default=0.7, ge=0.5, le=0.9)
    risk_config: Optional[RiskConfig] = None
    # Trade port (data_policy): bars from here on are the sealed holdout - dropped before the search (default: the
    # operator's BACKTEST_HOLDOUT_START, unset = none).
    holdout_start: Optional[datetime] = None


@router.post("/api/backtest/optimize")
async def backtest_optimize(body: OptimizeBody, user: User = Depends(get_current_user),
                            session: AsyncSession = Depends(get_session)) -> dict:
    """Phase M / V4.6: grid search on the in-sample part; P0.6 / B3: ranked in-sample, `validation` is the out-of-sample figure."""
    from app.platform.controls import require_flag
    await require_flag(session, "backtest_optimizer", user.tenant_id)  # Phase N4
    await fill_candles(session, user, body)                                     # M55 T3: server-side candles
    strategy = await _strategy(BacktestBody(strategy_id=body.strategy_id, symbol=body.symbol, base_timeframe=body.base_timeframe,
                                            candles=body.candles, risk_config=body.risk_config), user, session)
    windows = await _refused_windows(session, user.tenant_id, body.symbol)   # M71 PL-7b
    try:
        return await run_in_threadpool(optimize, strategy, bars_to_dataframe(body.candles), body.symbol, body.base_timeframe,
                                       body.risk_config or RiskConfig(), body.param_grid, metric=body.metric, split=body.split,
                                       holdout_start=body.holdout_start, use_windows=windows)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
