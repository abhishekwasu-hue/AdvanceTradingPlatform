"""P1-c: the Options Strategy Builder API - what the builder page draws from (ADR-0025). Research only: every endpoint
computes; none places, stages or sizes an order (a built strategy reaches the order ticket as a basket in P1-d, through
the platform's execution and risk layers).

- `GET  /api/options-builder/catalog`   the template gallery (families, legs as offsets, descriptions).
- `POST /api/options-builder/template`  a template's legs at a given ATM / width / expiries / lots.
- `POST /api/options-builder/evaluate`  curves (expiry and any date, IV shift), exact extremes and intervals,
                                        breakevens, PoP, expected move, probability-weighted P&L, net and per-leg Greeks;
                                        with the underlying's daily bars, each short strike's breach chance (Z5).
- `POST /api/options-builder/suggest`   a selector rule (P1-a, ported) on a broker chain through the adapter.
- `POST /api/options-builder/basket`    Z5: the legs in placement order (hedge first) with quantities and builder keys,
                                        for review before "Place as basket"; nothing is placed or staged.

Z5 adds the metrics card's money lines to `evaluate` (`metrics.py`): net premium, reward to risk, a labelled margin
estimate and the charges to open (and to close at today's premiums), so the page computes no number itself.

Instrument numbers (strike step, lot size, width) always come from the caller (the instrument master on the page);
nothing here defaults them.
"""
from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any, Dict, List, Literal, Optional, Union

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.brokers.models import OptionChain
from app.core.rate_limit import user_rate_limit
from app.db.models import User
from app.db.session import get_session
from app.option_chain.greeks import IST
from app.options_builder import catalog, chain, metrics, model, selectors, strike_breach
from app.options_builder.greeks import leg_with_model_greeks
from app.options_builder.payoff import build_default_price_range, compute_strategy_payoff_curve
from app.platform.controls import require_flag

FLAG = "options_builder"
MAX_LEGS = 12
MAX_POINTS = 401
MAX_CHAIN_ROWS = 1000           # strikes in one chain; real index chains are a few hundred
MAX_PRICE = 1e7                 # above any listed price or strike; keeps the model's arithmetic finite
MAX_DAILY_BARS = 400            # the breach model reads the last 30-odd; a year and a half is plenty


async def _flag_on(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> None:
    """Runs before the body is read, so a switched-off builder answers 503 whatever was sent."""
    await require_flag(session, FLAG, user.tenant_id)


# The model work is CPU only and runs in the thread pool; the limit keeps one user from filling that pool. The page
# evaluates after each pause in editing (200 ms debounce, so at most about 5 a second while a trader works quickly)
# and once more when a model-priced leg moves to another contract; 300 a minute leaves that rhythm alone while a
# script calling in a loop is still cut off within a minute.
compute_rate_limit = user_rate_limit("options_builder", limit=300, window_seconds=60)
router = APIRouter(prefix="/api/options-builder", tags=["options-builder"], dependencies=[Depends(_flag_on)])
DISCLAIMER = "Model estimates (Black-Scholes, one volatility) for research; not a forecast or a recommendation."


class LegIn(BaseModel):
    direction: Literal["BUY", "SELL"]
    option_type: Literal["CE", "PE", "FUT"]
    strike: float = Field(gt=0, lt=MAX_PRICE, allow_inf_nan=False)
    premium: float = Field(ge=0, lt=MAX_PRICE, allow_inf_nan=False, description="entry price per unit (the futures price for FUT)")
    lots: int = Field(ge=1, le=1000)
    lot_size: int = Field(ge=1, le=100_000)
    expiry: date
    iv: Optional[float] = Field(default=None, gt=0, lt=5, description="annualised, as a fraction; solved from the premium when absent")


class DailyBar(BaseModel):
    high: float = Field(gt=0, lt=MAX_PRICE, allow_inf_nan=False)
    low: float = Field(gt=0, lt=MAX_PRICE, allow_inf_nan=False)
    close: float = Field(gt=0, lt=MAX_PRICE, allow_inf_nan=False)


class EvaluateBody(BaseModel):
    legs: List[LegIn] = Field(min_length=1, max_length=MAX_LEGS)
    spot: float = Field(gt=0, lt=MAX_PRICE, allow_inf_nan=False)
    as_of: Optional[Union[datetime, date]] = Field(default=None, description="an aware datetime (exact, intraday) or a date; default now")
    days_forward: float = Field(default=0, ge=0, le=400)
    iv_shift: float = Field(default=0.0, ge=-0.5, le=1.0)
    range_pct: float = Field(default=10.0, gt=0, le=60)
    points: int = Field(default=201, ge=21, le=MAX_POINTS)
    # M68 PR-4 (TS1-102): None = the user's own rate (Trade settings > Options > Risk-free rate), else the platform's; the
    # answer says which rate was used (`rate`, `rate_source`).
    rate: float | None = Field(default=None, ge=-0.05, le=0.3)
    # M68 PR-7 (TS1-071): the trader's own; omitted -> his Trade settings > Paper account brokerage, else none (no ₹20).
    brokerage_per_order: float | None = Field(default=None, ge=0, le=1000, allow_inf_nan=False, description="for the cost line; the trader's own")
    # Z5 (Trade port, strike_breach_model): the underlying's completed daily bars, oldest first, up to the session before
    # `as_of` - with them the answer carries each short strike's breach chance. `structure`: the daily market structure
    # (+1 up, -1 down, 0 unknown); `holidays`: exchange holidays between now and the expiry (sessions are counted).
    daily_bars: Optional[List[DailyBar]] = Field(default=None, max_length=MAX_DAILY_BARS)
    structure: Literal[-1, 0, 1] = 0
    holidays: List[date] = Field(default_factory=list, max_length=60)

    @field_validator("as_of", mode="before")
    @classmethod
    def _when(cls, v: Any) -> Any:
        return _parse_when(v)


class BasketBody(BaseModel):
    underlying: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9&_.-]+$")
    legs: List[LegIn] = Field(min_length=1, max_length=MAX_LEGS)


class TemplateBody(BaseModel):
    name: str
    atm_strike: float = Field(gt=0, lt=MAX_PRICE, allow_inf_nan=False)
    width: float = Field(gt=0, lt=MAX_PRICE, allow_inf_nan=False)
    near_expiry: date
    next_expiry: Optional[date] = None
    # M68 PR-8 (TS1-081): the lots are the trader's own (the page asks for them); no pre-chosen 1 lot.
    lots: int = Field(ge=1, le=1000)
    lot_size: Optional[int] = Field(default=None, ge=1, le=100_000)
    # Optional model pricing (a starting point before real prices from the chain): every leg gets the model's price
    # at `iv`, marked premium_source "model". All three are needed together.
    spot: Optional[float] = Field(default=None, gt=0, lt=MAX_PRICE, allow_inf_nan=False)
    iv: Optional[float] = Field(default=None, gt=0, lt=5)
    as_of: Optional[Union[datetime, date]] = None
    # M68 PR-4 (TS1-102): None = the user's own rate (Trade settings > Options > Risk-free rate), else the platform's; the
    # answer says which rate was used (`rate`, `rate_source`).
    rate: float | None = Field(default=None, ge=-0.05, le=0.3)

    @field_validator("as_of", mode="before")
    @classmethod
    def _when(cls, v: Any) -> Any:
        return _parse_when(v)


def _parse_when(v: Any) -> Any:
    """A plain YYYY-MM-DD stays a date (that day's close); a datetime must carry its time zone (no guessing)."""
    if isinstance(v, str):
        if len(v) == 10:
            return date.fromisoformat(v)
        parsed = datetime.fromisoformat(v)
        if parsed.tzinfo is None:
            raise ValueError("give as_of with a time zone (e.g. +05:30), or a plain date")
        return parsed
    if isinstance(v, datetime) and v.tzinfo is None:
        raise ValueError("give as_of with a time zone (e.g. +05:30), or a plain date")
    return v


POP_RULES = ("iron_condor", "iron_butterfly", "credit_spread")      # the selector rules that read a chance of profit


class SuggestBody(BaseModel):
    chain: OptionChain
    rule: Literal["iron_condor", "iron_butterfly", "credit_spread", "credit_spread_fixed", "credit_spread_itm", "naked_itm"]
    step: float = Field(gt=0, lt=MAX_PRICE, allow_inf_nan=False, description="the strike step, from the instrument master")
    hedge_width_points: float = Field(gt=0, lt=MAX_PRICE, allow_inf_nan=False)
    atm_strike: Optional[float] = Field(default=None, gt=0, lt=MAX_PRICE, allow_inf_nan=False)
    direction: Optional[Literal["BULLISH", "BEARISH"]] = None
    # M68 PR-4 (TS1-103) / PR-8 (TS1-081): no pre-chosen POP threshold or distance - the request's own, else the user's
    # Trade settings > Options; Not set = a 422 at the field for a rule that reads it.
    pop_threshold_pct: float | None = Field(default=None, ge=0, le=100)
    strikes_otm: int | None = Field(default=None, ge=0)
    itm_depth_points: float = Field(default=0.0, ge=0, lt=MAX_PRICE, allow_inf_nan=False)
    hedge_enabled: bool = False
    as_of: Optional[Union[datetime, date]] = None

    @field_validator("as_of", mode="before")
    @classmethod
    def _when(cls, v: Any) -> Any:
        return _parse_when(v)


def _finite(x: float) -> Optional[float]:
    """JSON has no infinity: an unbounded value is null with its flag beside it."""
    return None if x is None or math.isinf(x) or math.isnan(x) else float(x)


def _rate(body: Any) -> float:
    """The rate this request's model uses: the one resolved for it (his own, the request's or the platform's, M68 PR-4)."""
    if body.rate is None:
        from app.core.config import RISK_FREE_RATE
        return RISK_FREE_RATE
    return float(body.rate)


def _needs(value: Any, field: str, name: str) -> Any:
    """M68 PR-4 (TS1-103): a selector number the request and his Trade settings both left Not set is asked for (422)."""
    if value is None:
        from app.option_chain import chain_view
        raise HTTPException(status_code=422, detail=[chain_view.options_field_error((field,), name)])
    return value


def _legs(body: EvaluateBody, as_of: Union[date, datetime]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for leg in body.legs:
        d = leg.model_dump()
        d["expiry"] = leg.expiry.isoformat()
        if leg.option_type != "FUT" and d["iv"] is None:
            if leg.premium <= 0:
                raise HTTPException(status_code=422, detail=f"{leg.option_type} {leg.strike:g}: give an IV or a premium to solve it from")
            try:
                d = leg_with_model_greeks(d, underlying_price=body.spot, expiry=leg.expiry, as_of=as_of, risk_free_rate=_rate(body))
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=f"{leg.option_type} {leg.strike:g}: {exc}") from exc
            d["iv_source"] = "solved from the premium"
        elif leg.option_type != "FUT":
            d["iv_source"] = "given"
        out.append(d)
    return out


@router.get("/catalog")
async def get_catalog() -> Dict[str, Any]:
    return {"families": catalog.families(),
            "templates": {name: {"family": t["family"], "what": t["what"], "two_expiries": any(leg[4] == 1 for leg in t["legs"]),
                                 "legs": [{"direction": d, "option_type": k, "offset": o, "lots": m, "expiry_slot": e} for d, k, o, m, e in t["legs"]]}
                          for name, t in catalog.CATALOG.items()}}


@router.post("/template", dependencies=[Depends(compute_rate_limit)])
async def build_template(body: TemplateBody, user: User = Depends(get_current_user),
                         session: AsyncSession = Depends(get_session)) -> Dict[str, Any]:
    rate_source = await _own_rate(session, user, body)
    if body.name not in catalog.CATALOG:
        raise HTTPException(status_code=404, detail=f"no template named {body.name!r}")
    legs = catalog.build_template(body.name, body.atm_strike, body.width, body.near_expiry.isoformat(),
                                  body.next_expiry.isoformat() if body.next_expiry else None, lots=body.lots)
    if legs is None:
        raise HTTPException(status_code=422, detail=f"{body.name} needs the next expiry as well")
    if not all(math.isfinite(leg["strike"]) and 0 < leg["strike"] < MAX_PRICE for leg in legs):
        raise HTTPException(status_code=422, detail=f"a width of {body.width:g} around {body.atm_strike:g} puts a {body.name} strike at or below zero "
                                                    "(or past any listed price); use a smaller width")
    priced = body.spot is not None and body.iv is not None
    if (body.spot is None) != (body.iv is None):
        raise HTTPException(status_code=422, detail="model pricing needs both spot and iv")
    for leg in legs:
        if body.lot_size is not None:
            leg["lot_size"] = body.lot_size
        if priced and body.spot is not None:
            leg["iv"] = None if leg["option_type"] == "FUT" else body.iv
            when: Union[date, datetime] = body.as_of or datetime.now().astimezone()
            try:
                leg["premium"] = round(model.leg_theoretical({**leg, "premium": 0.0}, body.spot, when, r=_rate(body)), 2)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=f"{leg['option_type']} {leg['strike']:g}: {exc}") from exc
            leg["premium_source"] = "model"
    return {"name": body.name, "legs": legs, "priced_by_model": priced, "rate": body.rate, "rate_source": rate_source}


async def _own_brokerage(session: AsyncSession, user: User) -> float | None:
    """M68 PR-7 (TS1-071): his Settings > Trade settings > Paper account brokerage per order, only when he chose
    "Statutory charges + my brokerage" (the rule of app/execution/paper_charges.py `charges_from`, read here from the
    stored prefs so this research package imports no order layer); None = Not set."""
    import json

    from sqlalchemy import select

    from app.db.models import UserPrefsRecord
    raw = await session.scalar(select(UserPrefsRecord.value_json).where(
        UserPrefsRecord.tenant_id == user.tenant_id, UserPrefsRecord.user_id == user.id, UserPrefsRecord.namespace == "trade_settings"))
    try:
        values = (json.loads(raw or "{}") or {}).get("values") or {}
    except (TypeError, ValueError, AttributeError):
        return None
    if not isinstance(values, dict):
        return None
    brokerage = values.get("paper_account.brokerage_per_order")
    if values.get("paper_account.charges_model") != "STATUTORY_BROKERAGE" or isinstance(brokerage, bool) \
            or not isinstance(brokerage, (int, float)) or not math.isfinite(brokerage) or not 0 <= brokerage <= 1000:
        return None
    return float(brokerage)


@router.post("/evaluate", dependencies=[Depends(compute_rate_limit)])
async def evaluate(body: EvaluateBody, user: User = Depends(get_current_user),
                   session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    rate_source = await _own_rate(session, user, body)                          # M68 PR-4: sets body.rate
    words = None
    if body.brokerage_per_order is None:          # M68 PR-7: his own saved brokerage (Not set: statutory charges only)
        own = await _own_brokerage(session, user)
        body = body.model_copy(update={"brokerage_per_order": own or 0.0})
        words = f"Statutory charges + your brokerage ₹{own:g} per order" if own is not None else "Statutory charges only: no brokerage"
    out = await run_in_threadpool(_evaluate, body)
    out["costs"]["charges_words"] = words or f"Statutory charges + brokerage ₹{body.brokerage_per_order:g} per order"
    return {**out, "rate": body.rate, "rate_source": rate_source}


async def _own_rate(session: AsyncSession, user: User, body: Any) -> str:
    """M68 PR-4 (TS1-102): the rate the Greeks use - the request's, else his own, else the platform's (labelled)."""
    if body.rate is not None:
        return "request"
    from app.option_chain import chain_view
    own = await chain_view.options_settings(session, user)
    body.rate = chain_view.rate_of(own)
    return "yours" if own.risk_free_rate is not None else "platform"


def _evaluate(body: EvaluateBody) -> Dict[str, Any]:
    if body.rate is None:                   # a caller that read no user (M68 PR-4): the platform's labelled model input
        from app.core.config import RISK_FREE_RATE
        body.rate = RISK_FREE_RATE
    as_of: Union[date, datetime] = body.as_of or datetime.now().astimezone()
    legs = _legs(body, as_of)
    prices = build_default_price_range(body.spot, num_points=body.points, range_pct=body.range_pct)
    single = len(model.expiries(legs)) == 1
    try:
        summary = model.summary(legs, body.spot, as_of=as_of, r=body.rate)
        curve_on = model.value_curve(legs, prices, as_of=as_of, days_forward=body.days_forward, iv_shift=body.iv_shift, r=body.rate)
        today = model.value_curve(legs, prices, as_of=as_of, iv_shift=body.iv_shift, r=body.rate)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    out: Dict[str, Any] = {
        "prices": prices, "today": today, "on_date": curve_on, "days_forward": body.days_forward, "iv_shift": body.iv_shift,
        "summary": summary,
        "legs": [{**{k: leg.get(k) for k in ("direction", "option_type", "strike", "premium", "lots", "lot_size", "expiry", "iv", "iv_source")},
                  "greeks": model.net_greeks([leg], body.spot, as_of, iv_shift=body.iv_shift, r=body.rate),
                  # the model's price now at the leg's own IV: what a leg priced by the model is worth after an edit
                  "theoretical": round(model.leg_theoretical(leg, body.spot, as_of, r=body.rate), 2)} for leg in legs],
        "single_expiry": single, "disclaimer": DISCLAIMER,
        "net_premium": round(metrics.net_premium(legs), 2),
        "costs": metrics.costs(legs, as_of.astimezone(IST).date() if isinstance(as_of, datetime) else as_of,
                               brokerage_per_order=float(body.brokerage_per_order or 0.0)),
        "strike_breach": _strike_breach(body, legs, as_of),
    }
    if single:
        ext = model.payoff_extremes(legs)
        intervals = model.profitable_intervals(legs)
        out["at_expiry"] = compute_strategy_payoff_curve(legs, prices)
        out["extremes"] = {"max_profit": _finite(ext["max_profit"]), "max_loss": _finite(ext["max_loss"]),
                           "unbounded_profit": ext["unbounded_profit"], "unbounded_loss": ext["unbounded_loss"],
                           "max_profit_at": ext["max_profit_at"], "max_loss_at": ext["max_loss_at"]}
        out["profitable"] = [[_finite(a), _finite(b)] for a, b in intervals]
        out["breakevens"] = sorted({round(x, 6) for a, b in intervals for x in (a, b) if 0 < x < math.inf})
        out["reward_to_risk"] = metrics.reward_to_risk(ext["max_profit"], ext["max_loss"])
        out["margin"] = metrics.margin_estimate(legs, ext)
    else:
        out["at_expiry"] = None                     # a calendar has no single expiry payoff; `on_date` at the near expiry draws it
        out["extremes"] = None
        out["profitable"] = None
        out["breakevens"] = None
        out["reward_to_risk"] = None
        out["margin"] = metrics.margin_estimate(legs, None)
    return out


def _strike_breach(body: EvaluateBody, legs: List[Dict[str, Any]], as_of: Union[date, datetime]) -> Optional[Dict[str, Any]]:
    """Each short strike's chance of a breach before expiry (Trade strike_breach_model, frozen NIFTY fit), when the
    underlying's daily bars came with the request; None otherwise."""
    if body.daily_bars is None:
        return None
    day = as_of.astimezone(IST).date() if isinstance(as_of, datetime) else as_of
    return strike_breach.report(legs, spot=body.spot, as_of=day, bars=[b.model_dump() for b in body.daily_bars], structure=body.structure,
                                holidays=body.holidays)


@router.post("/basket", dependencies=[Depends(compute_rate_limit)])
async def basket(body: BasketBody) -> Dict[str, Any]:
    """The basket the page shows before "Place as basket": hedge first, quantities, builder keys. Review only - placing
    it in PAPER arrives with the plan-before-trade ticket (P1-d); there is no LIVE path here."""
    legs = [{**leg.model_dump(), "expiry": leg.expiry.isoformat()} for leg in body.legs]
    return {"underlying": body.underlying, "orders": metrics.basket(body.underlying, legs),
            "net_premium": round(metrics.net_premium(legs), 2), "placeable": False,
            "why_not": "Placing a PAPER basket comes with the plan-before-trade ticket. Nothing is placed from this page."}


@router.post("/suggest", dependencies=[Depends(compute_rate_limit)])
async def suggest(body: SuggestBody, user: User = Depends(get_current_user),
                  session: AsyncSession = Depends(get_session)) -> Dict[str, Any]:
    """A ported selector rule on the chain; the rule and its numbers come back with the result so the page can show
    them. None when the chain cannot give a complete structure - never a partial one."""
    from app.option_chain import chain_view
    own = await chain_view.options_settings(session, user)  # M68 PR-4 (TS1-103): his own numbers, never AiAlgoDesk's
    if body.pop_threshold_pct is None:
        body.pop_threshold_pct = own.builder_pop_pct
    if body.strikes_otm is None:
        body.strikes_otm = own.builder_strikes_otm
    problems = []
    if body.rule in ("iron_condor", "iron_butterfly", "credit_spread") and body.pop_threshold_pct is None:
        problems.append(chain_view.options_field_error(("pop_threshold_pct",), "builder_pop_pct"))
    if body.rule == "credit_spread_fixed" and body.strikes_otm is None:
        problems.append(chain_view.options_field_error(("strikes_otm",), "builder_strikes_otm"))
    if problems:
        raise HTTPException(status_code=422, detail=problems)
    spot = body.chain.underlying_ltp
    if len(body.chain.rows) > MAX_CHAIN_ROWS:
        raise HTTPException(status_code=422, detail=f"the chain has {len(body.chain.rows)} strikes; at most {MAX_CHAIN_ROWS} are read")
    if spot is not None and not (math.isfinite(spot) and 0 < spot < MAX_PRICE):
        raise HTTPException(status_code=422, detail="the chain's underlying price must be a positive number")
    if not all(math.isfinite(r.strike) and 0 < r.strike < MAX_PRICE for r in body.chain.rows):
        raise HTTPException(status_code=422, detail="every strike in the chain must be a positive number")
    return await run_in_threadpool(_suggest, body)


def _suggest(body: SuggestBody) -> Dict[str, Any]:
    try:
        raw = chain.raw_chain(body.chain, as_of=body.as_of or datetime.now().astimezone())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    spot = body.chain.underlying_ltp
    atm = body.atm_strike or (min((r.strike for r in body.chain.rows), key=lambda k: abs(k - spot)) if spot and body.chain.rows else None)
    needs_direction = body.rule in ("credit_spread", "credit_spread_fixed", "credit_spread_itm", "naked_itm")
    if needs_direction and body.direction is None:
        raise HTTPException(status_code=422, detail=f"{body.rule} needs a direction (BULLISH or BEARISH)")
    direction = body.direction or ""
    if body.rule in POP_RULES and body.pop_threshold_pct is None:
        raise HTTPException(status_code=422, detail=f"Needs your setting: the minimum chance of profit (pop_threshold_pct) for {body.rule}")
    if body.rule == "credit_spread_fixed" and body.strikes_otm is None:
        raise HTTPException(status_code=422, detail="Needs your setting: how many strikes out of the money (strikes_otm) for credit_spread_fixed")
    pop = float(body.pop_threshold_pct or 0.0)
    otm = int(body.strikes_otm or 0)
    result: Optional[Dict[str, Any]]
    if body.rule == "credit_spread":
        result = selectors.select_credit_spread(raw, direction, body.hedge_width_points, pop)
    else:
        if atm is None:
            raise HTTPException(status_code=422, detail="give atm_strike, or a chain with its underlying price")
        at: float = atm
        if body.rule == "iron_condor":
            result = selectors.select_iron_condor(raw, at, body.step, body.hedge_width_points, pop)
        elif body.rule == "iron_butterfly":
            result = selectors.select_iron_butterfly(raw, at, body.hedge_width_points, pop)
        elif body.rule == "credit_spread_fixed":
            result = selectors.select_credit_spread_fixed_strikes(raw, direction, at, hedge_width_points=body.hedge_width_points,
                                                                  step=body.step, strikes_otm=otm)
        elif body.rule == "credit_spread_itm":
            result = selectors.select_credit_spread_itm(raw, direction, at, itm_depth_points=body.itm_depth_points,
                                                        hedge_width_points=body.hedge_width_points, step=body.step)
        else:
            result = selectors.select_naked_option_itm(raw, direction, at, body.itm_depth_points, hedge_width_points=body.hedge_width_points,
                                                       step=body.step, hedge_enabled=body.hedge_enabled)
    return {"rule": body.rule, "atm_strike": atm, "pop_source": chain.POP_SOURCE, "result": result,
            "found": result is not None, "disclaimer": DISCLAIMER}
