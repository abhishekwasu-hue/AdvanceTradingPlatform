import json
from datetime import UTC, date, datetime, time, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.log import verify_audit_chain
from app.auth.dependencies import get_current_user, require_mfa_session, require_role, require_trader
from app.db.models import (
    AuditLogRecord,
    OrderEventRecord,
    OrderRecord,
    PaperSubAccountRecord,
    SignalHistoryRecord,
    TradeRecord,
    User,
)
from app.db.session import get_session
from app.market_data.calendar import IST
from app.option_chain.greeks import today_ist
from app.trading.analytics import AnalyticsSummary, build_analytics_summary
from app.trading.exit_logic import check_contract_exit
from app.trading.position_monitor import broker_for_trade, close_position

router = APIRouter(prefix="/api", tags=["trading"])


class TradeRecordResponse(BaseModel):
    id: int
    mode: str
    symbol: str
    strategy_id: str
    direction: str
    entry_time: str
    entry_price: float
    quantity: float
    stop_loss: float
    target1: Optional[float]
    target2: Optional[float]
    exit_time: Optional[str]
    exit_price: Optional[float]
    exit_reason: Optional[str]
    pnl: Optional[float]
    charges: float
    charges_source: str = "ESTIMATED"
    broker_order_id: Optional[str] = None
    exit_order_id: Optional[str] = None
    instrument_kind: str = "UNDERLYING"
    exchange: Optional[str] = None
    lot_size: Optional[int] = None
    expiry: Optional[str] = None
    option_position: Optional[str] = None
    premium_stop_pct: Optional[float] = None
    underlying_symbol: Optional[str] = None
    underlying_direction: Optional[str] = None
    underlying_stop_loss: Optional[float] = None
    underlying_target1: Optional[float] = None
    underlying_target2: Optional[float] = None
    expected_price: Optional[float] = None
    slippage: Optional[float] = None
    entry_latency_ms: Optional[int] = None
    # Phase H2: multi-leg grouping.
    leg_group_id: Optional[str] = None
    leg_role: Optional[str] = None
    option_strategy: Optional[str] = None
    group_meta: Optional[dict] = None
    # Phase M / V4.14 journal
    regime_at_entry: Optional[str] = None
    notes: Optional[str] = None
    tags: List[str] = []
    # M45 MB-7 (flags `ui_v2` + `multi_account`): the caller's own simulated PAPER account this position belongs to;
    # null with either flag off, for a trade with no simulated account, or one that is not the caller's.
    account_label: Optional[str] = None
    # UI-28 U2.4 (owner, 28 Oct): the Trading bot that opened this trade (null: entered by hand or by a webhook), so the
    # Trading bot page can show each bot's own open positions and P&L. Read-only; the column already exists.
    deployment_id: Optional[int] = None

    @classmethod
    def from_record(cls, record: TradeRecord) -> "TradeRecordResponse":
        return cls(
            id=record.id, mode=record.mode, symbol=record.symbol, strategy_id=record.strategy_id,
            direction=record.direction, entry_time=record.entry_time.isoformat(),
            entry_price=record.entry_price, quantity=record.quantity, stop_loss=record.stop_loss,
            target1=record.target1, target2=record.target2,
            exit_time=record.exit_time.isoformat() if record.exit_time else None,
            exit_price=record.exit_price, exit_reason=record.exit_reason, pnl=record.pnl,
            charges=record.charges, charges_source=record.charges_source or "ESTIMATED",
            broker_order_id=record.broker_order_id, exit_order_id=record.exit_order_id,
            instrument_kind=record.instrument_kind or "UNDERLYING", exchange=record.exchange, lot_size=record.lot_size,
            expiry=record.expiry.isoformat() if record.expiry else None, option_position=record.option_position,
            premium_stop_pct=record.premium_stop_pct, underlying_symbol=record.underlying_symbol,
            underlying_direction=record.underlying_direction, underlying_stop_loss=record.underlying_stop_loss,
            underlying_target1=record.underlying_target1, underlying_target2=record.underlying_target2,
            expected_price=record.expected_price, slippage=record.slippage, entry_latency_ms=record.entry_latency_ms,
            leg_group_id=record.leg_group_id, leg_role=record.leg_role, option_strategy=record.option_strategy,
            group_meta=json.loads(record.group_meta) if record.group_meta else None,
            regime_at_entry=record.regime_at_entry, notes=record.notes,
            tags=[t for t in (record.tags or "").split(",") if t],
            deployment_id=record.deployment_id,
        )


#: REV-1 M3: one /trades page is at most this many rows; without `limit` the answer is the first page of this size.
TRADES_PAGE_DEFAULT = 200
TRADES_PAGE_MAX = 500


#: ORD-RANGE: the longest date range one /trades question may span (a guard on the query, not a trading rule).
TRADES_RANGE_MAX_DAYS = 3660


def _ist_range(start: Optional[date], end: Optional[date]) -> Optional[tuple[datetime, datetime]]:
    """ORD-RANGE: the UTC instants [start of `start`, start of the day after `end`) for an inclusive range of IST
    calendar days; None when no range was asked. One end alone means that single day. Day boundaries are IST midnight
    whatever the host clock (PAPER and LIVE alike)."""
    if start is None and end is None:
        return None
    start = start or end
    end = end or start
    if end < start:
        raise HTTPException(status_code=422, detail="The end date is before the start date.")
    if (end - start).days > TRADES_RANGE_MAX_DAYS:
        raise HTTPException(status_code=422, detail="The date range is too long.")
    lo = datetime.combine(start, time(0, 0), tzinfo=IST).astimezone(UTC)
    hi = datetime.combine(end + timedelta(days=1), time(0, 0), tzinfo=IST).astimezone(UTC)
    return lo, hi


def _in_range(column, bounds: tuple[datetime, datetime]):
    return (column >= bounds[0]) & (column < bounds[1])


@router.get("/trades", response_model=List[TradeRecordResponse])
async def list_trades(
    response: Response,
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
    limit: int = Query(TRADES_PAGE_DEFAULT, ge=1, le=TRADES_PAGE_MAX),
    offset: int = Query(0, ge=0),
    from_day: Optional[date] = Query(None, alias="from"),
    to_day: Optional[date] = Query(None, alias="to"),
) -> List[TradeRecordResponse]:
    """The persisted paper (and eventually live) trades for the logged-in user's tenant, most recent first.

    REV-1 M3: paged (`limit`, `offset`); the `X-Total-Count` header carries the tenant's full row count so a list can
    page through. The order is stable (entry time, then id, both newest first) so pages never overlap.

    ORD-RANGE: with `from` / `to` (IST calendar days, inclusive) only the trades with a fill in the range answer - an
    entry fill counts on the IST day of its entry time, an exit fill on the IST day of its exit time. They come newest
    fill first: each trade is placed by its newest fill inside the range (then id, newest first), so the fills of the
    first N trades read include every fill of the range at or after the N-th trade's place. `X-Total-Count` is then
    the number of such trades. Without a range the answer is exactly as before."""
    scope = TradeRecord.tenant_id == user.tenant_id
    bounds = _ist_range(from_day, to_day)
    if bounds is None:
        total = await session.scalar(select(func.count()).select_from(TradeRecord).where(scope))
        rows = await session.scalars(
            select(TradeRecord).where(scope).order_by(TradeRecord.entry_time.desc(), TradeRecord.id.desc())
            .offset(offset).limit(limit)
        )
    else:
        entry_in = _in_range(TradeRecord.entry_time, bounds)
        exit_in = TradeRecord.exit_time.is_not(None) & _in_range(TradeRecord.exit_time, bounds)
        where = scope & or_(entry_in, exit_in)
        # An exit in the range is always the trade's newest fill there (an exit never precedes its entry).
        newest_fill = case((exit_in, TradeRecord.exit_time), else_=TradeRecord.entry_time)
        total = await session.scalar(select(func.count()).select_from(TradeRecord).where(where))
        rows = await session.scalars(
            select(TradeRecord).where(where).order_by(newest_fill.desc(), TradeRecord.id.desc())
            .offset(offset).limit(limit)
        )
    response.headers["X-Total-Count"] = str(total or 0)
    return [TradeRecordResponse.from_record(r) for r in rows]


class TradeFillCounts(BaseModel):
    """ORD-RANGE: exact fill counts for an IST date range, and the positions open now (not range-bound)."""
    fills: int
    entries: int
    exits: int
    open_now: int


@router.get("/trades/counts", response_model=TradeFillCounts)
async def trade_fill_counts(
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
    from_day: Optional[date] = Query(None, alias="from"),
    to_day: Optional[date] = Query(None, alias="to"),
) -> TradeFillCounts:
    """ORD-RANGE: the Orders page's tiles, counted on the server with the same tenant scope and the same fill-day rule
    as GET /trades?from=&to= (entry fills by entry time, exit fills by exit time, IST days, inclusive). With no range
    the range is today (IST). `open_now` is every position of the tenant with no exit yet, whatever the range."""
    bounds = _ist_range(from_day, to_day) or _ist_range(today_ist(), None)
    scope = TradeRecord.tenant_id == user.tenant_id
    entries = await session.scalar(
        select(func.count()).select_from(TradeRecord).where(scope, _in_range(TradeRecord.entry_time, bounds)))
    exits = await session.scalar(select(func.count()).select_from(TradeRecord).where(
        scope, TradeRecord.exit_time.is_not(None), _in_range(TradeRecord.exit_time, bounds)))
    open_now = await session.scalar(
        select(func.count()).select_from(TradeRecord).where(scope, TradeRecord.exit_time.is_(None)))
    entries, exits = int(entries or 0), int(exits or 0)
    return TradeFillCounts(fills=entries + exits, entries=entries, exits=exits, open_now=int(open_now or 0))


@router.get("/positions", response_model=List[TradeRecordResponse])
async def list_open_positions(
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session), mine: bool = False,
) -> List[TradeRecordResponse]:
    """Trades with no exit yet. See POST /api/positions/{id}/mark-price for how a position
    actually gets closed - there's no live broker feed yet, so exit tracking is a manual/periodic
    price check rather than continuous monitoring.

    Trading Terminal T1 (TT-15): `?mine=true` returns only the caller's own positions (tenant AND user); without it the
    answer is exactly as before (the organisation's).
    """
    query = select(TradeRecord).where(TradeRecord.tenant_id == user.tenant_id, TradeRecord.exit_time.is_(None))
    if mine:
        query = query.where(TradeRecord.user_id == user.id)
    rows = list(await session.scalars(query.order_by(TradeRecord.entry_time.desc())))
    out = [TradeRecordResponse.from_record(r) for r in rows]
    labels = await _own_account_labels(session, user, rows)
    for item, record in zip(out, rows):
        if record.paper_sub_account_id is not None:
            item.account_label = labels.get(record.paper_sub_account_id)
    return out


async def _own_account_labels(session: AsyncSession, user: User, rows: List[TradeRecord]) -> dict:
    """M45 MB-7: {paper_sub_account_id: label} for the caller's OWN simulated PAPER accounts among these rows - empty
    while `ui_v2` or `multi_account` is off. Another member's account never matches (tenant AND user), so its label
    never leaks into an organisation-wide positions list."""
    ids = {r.paper_sub_account_id for r in rows if r.paper_sub_account_id is not None}
    if not ids:
        return {}
    from app.accounts import multi
    from app.platform.controls import flag_enabled
    for name in (multi.PAGE_FLAG, multi.FLAG):
        if not await flag_enabled(session, name, user.tenant_id):
            return {}
    found = await session.execute(
        select(PaperSubAccountRecord.id, PaperSubAccountRecord.label).where(
            PaperSubAccountRecord.id.in_(ids), PaperSubAccountRecord.tenant_id == user.tenant_id,
            PaperSubAccountRecord.user_id == user.id,
        )
    )
    return {row_id: label for row_id, label in found.all()}


@router.get("/positions/closed")
async def list_closed_positions(
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
    period: str = Query("today", pattern="^(today|week|all)$"),
) -> dict:
    """SLIP-ZERO item 1 / 4: the closed positions of today / this week (IST, from Monday) / all - ONE card per position
    (a combined or strategy exit, a structure or basket, else one trade), with the stop the user set, the value it fired
    at, the realised NET P&L and the slippage split from the exit's own record (app/trading/closed_positions.py). The
    same organisation scope as GET /api/trades. Read only."""
    from app.trading import closed_positions
    return await closed_positions.closed_cards(session, user.tenant_id, period)


class PositionGreeksResponse(BaseModel):
    """Phase H2 / master prompt section 25: Greeks per open option leg and per structure, from
    live premiums (IV solved from each leg's last price) and the underlying's spot."""
    as_of: str
    spot: dict
    legs: List[dict]
    groups: List[dict]
    net: dict
    skipped: List[dict]
    # M76 MP-4: `?underlying=` - the net Greeks of the open legs on that underlying only (null without the parameter).
    underlying_net: dict | None = None


@router.get("/positions/greeks", response_model=PositionGreeksResponse)
async def open_position_greeks(
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session), mine: bool = False,
    for_underlying: str | None = Query(default=None, alias="underlying", max_length=40),
) -> PositionGreeksResponse:
    """M76 MP-4 (read-only, additive): `?mine=true` reads only the caller's own open option legs (tenant AND user), the
    scope of `/positions?mine=true`; `?underlying=` adds `underlying_net`, the same sums over the legs of that one
    underlying (``NIFTY 50`` and ``NIFTY`` are one underlying, instruments.master.underlying_of). Without either the answer
    is exactly as before."""
    from app.brokers.token_lifecycle import build_adapter, token_is_usable
    from app.db.models import BrokerCredentialRecord
    from app.execution.contract_execution import ContractExecutionError
    from app.instruments import master as instrument_master
    from app.option_chain.leg_greeks import compute_strategy_greeks
    from app.option_chain.models import OptionLegInput, OptionType

    rows = list(await session.scalars(
        select(TradeRecord).where(TradeRecord.tenant_id == user.tenant_id, TradeRecord.exit_time.is_(None),
                                  TradeRecord.instrument_kind == "OPTION",
                                  *([TradeRecord.user_id == user.id] if mine else [])).order_by(TradeRecord.id)
    ))
    from app.market_data import live_access
    own = None
    if await live_access.byob_on(session, user.tenant_id):
        # BT1b: premiums and spots only through this user's own confirmed session (409 with the reason otherwise).
        if rows:
            wanted = [(t.symbol, t.exchange or "NFO") for t in rows] + [
                (t.underlying_symbol, instrument_master.INDEX_EXCHANGE.get(instrument_master.underlying_of(t.underlying_symbol), "NSE"))
                for t in rows if t.underlying_symbol]
            own = await live_access.user_source(session, user, wanted, priority=live_access.Priority.POSITION)
        adapter = own.adapter() if own is not None else None
    else:
        stored = list(await session.scalars(select(BrokerCredentialRecord).where(BrokerCredentialRecord.tenant_id == user.tenant_id,
                                                                                 BrokerCredentialRecord.user_id == user.id)))   # M71Q-2: his own
        usable = [r for r in stored if token_is_usable(r)]
        if rows and not usable:
            raise HTTPException(status_code=409, detail="Greeks need live premiums - no usable broker session (log in on the Broker page)")
        adapter = build_adapter(usable[0]) if usable else None
    today = today_ist().isoformat()   # P0.6: the exchange's date, not the container's UTC date
    spots: dict = {}
    legs_out: List[dict] = []
    skipped: List[dict] = []
    inputs_by_group: dict = {}
    for trade in rows:
        if not trade.expiry or trade.underlying_symbol is None:
            skipped.append({"trade_id": trade.id, "reason": "no expiry/underlying on the trade"})
            continue
        strike = _strike_of(trade.symbol)
        right = "CE" if trade.symbol.rstrip().endswith("CE") or " CE " in trade.symbol else ("PE" if "PE" in trade.symbol else None)
        if strike is None or right is None:
            skipped.append({"trade_id": trade.id, "reason": f"cannot read strike/right from {trade.symbol}"})
            continue
        if own is not None and not own.allows(trade.symbol, trade.exchange or "NFO"):
            skipped.append({"trade_id": trade.id, "reason": own.reason(trade.symbol, trade.exchange or "NFO")})
            continue
        try:
            if trade.underlying_symbol not in spots:
                underlying = instrument_master.underlying_of(trade.underlying_symbol)
                exchange = instrument_master.INDEX_EXCHANGE.get(underlying, "NSE")
                if own is not None and not own.allows(trade.underlying_symbol, exchange):
                    raise ContractExecutionError(own.reason(trade.underlying_symbol, exchange))   # BT1b: spot outside the budget
                spots[trade.underlying_symbol] = float(await adapter.get_ltp_for_symbol(trade.underlying_symbol, exchange))
            attempts = [trade.instrument_key] if trade.instrument_key and "|" in trade.instrument_key else []
            attempts.append(trade.symbol)
            premium = None
            for symbol in attempts:
                try:
                    premium = float(await adapter.get_ltp_for_symbol(symbol, trade.exchange or "NFO"))
                    break
                except Exception:  # noqa: BLE001
                    continue
            if premium is None or premium <= 0:
                raise ContractExecutionError("no premium quote")
        except Exception as exc:  # noqa: BLE001
            skipped.append({"trade_id": trade.id, "reason": f"quote unavailable: {exc}"})
            continue
        signed_qty = int(trade.quantity) if trade.direction == "LONG" else -int(trade.quantity)
        leg_input = OptionLegInput(strike=strike, option_type=OptionType.CALL if right == "CE" else OptionType.PUT, quantity=signed_qty,
                                   underlying_ltp=spots[trade.underlying_symbol], expiry=trade.expiry.isoformat(), option_ltp=premium, as_of=today)
        try:
            result = compute_strategy_greeks([leg_input]).legs[0]
        except Exception as exc:  # noqa: BLE001 - a premium below intrinsic cannot be solved
            skipped.append({"trade_id": trade.id, "reason": f"IV not solvable from premium {premium}: {exc}"})
            continue
        legs_out.append({"trade_id": trade.id, "symbol": trade.symbol, "leg_group_id": trade.leg_group_id, "leg_role": trade.leg_role,
                         "option_strategy": trade.option_strategy, "quantity": signed_qty, "premium": premium,
                         "implied_volatility": round(result.greeks.implied_volatility, 4), "delta": round(result.greeks.delta, 4),
                         "gamma": round(result.greeks.gamma, 6), "theta": round(result.greeks.theta, 4), "vega": round(result.greeks.vega, 4),
                         "position_delta": round(result.position_delta, 2), "position_gamma": round(result.position_gamma, 4),
                         "position_theta": round(result.position_theta, 2), "position_vega": round(result.position_vega, 2)})
        inputs_by_group.setdefault(trade.leg_group_id or f"single:{trade.id}", []).append(leg_input)
    groups = []
    for group_id, inputs in inputs_by_group.items():
        g = compute_strategy_greeks(inputs)
        groups.append({"leg_group_id": None if group_id.startswith("single:") else group_id, "legs": len(inputs),
                       "net_delta": round(g.net_delta, 2), "net_gamma": round(g.net_gamma, 4), "net_theta": round(g.net_theta, 2), "net_vega": round(g.net_vega, 2)})
    net = {"net_delta": round(sum(g["net_delta"] for g in groups), 2), "net_gamma": round(sum(g["net_gamma"] for g in groups), 4),
           "net_theta": round(sum(g["net_theta"] for g in groups), 2), "net_vega": round(sum(g["net_vega"] for g in groups), 2)}
    underlying_net = None
    if for_underlying is not None:
        wanted_root = instrument_master.underlying_of(for_underlying)
        by_id = {t.id: t for t in rows}
        same = [leg for leg in legs_out
                if instrument_master.underlying_of(by_id[leg["trade_id"]].underlying_symbol or "") == wanted_root]
        underlying_net = {"underlying": wanted_root, "legs": len(same),
                          "net_delta": round(sum(leg["position_delta"] for leg in same), 2),
                          "net_gamma": round(sum(leg["position_gamma"] for leg in same), 4),
                          "net_theta": round(sum(leg["position_theta"] for leg in same), 2),
                          "net_vega": round(sum(leg["position_vega"] for leg in same), 2)}
    return PositionGreeksResponse(as_of=datetime.now(timezone.utc).isoformat(), spot=spots, legs=legs_out, groups=groups, net=net,
                                  skipped=skipped, underlying_net=underlying_net)


def _strike_of(tradingsymbol: str) -> Optional[float]:
    """'NIFTY 24500 CE 01 OCT 26' / 'NIFTY26O0124500CE' -> 24500."""
    import re
    m = re.search(r"\b(\d{3,6}(?:\.\d+)?)\s*(?:CE|PE)\b", tradingsymbol)
    if m:
        return float(m.group(1))
    m = re.search(r"(\d{3,6}(?:\.\d+)?)(?:CE|PE)$", tradingsymbol.replace(" ", ""))
    return float(m.group(1)) if m else None


class SignalHistoryResponse(BaseModel):
    id: int
    strategy_id: str
    symbol: str
    direction: str
    signal_time: str
    entry: Optional[float]
    stop_loss: Optional[float]
    target1: Optional[float]
    target2: Optional[float]
    risk_reward: Optional[float]
    score: int
    grade: str
    reasons: List[str]
    timeframe_combo: str
    created_at: str

    @classmethod
    def from_record(cls, record: SignalHistoryRecord) -> "SignalHistoryResponse":
        return cls(
            id=record.id, strategy_id=record.strategy_id, symbol=record.symbol,
            direction=record.direction, signal_time=record.signal_time.isoformat(),
            entry=record.entry, stop_loss=record.stop_loss, target1=record.target1,
            target2=record.target2, risk_reward=record.risk_reward, score=record.score,
            grade=record.grade, reasons=json.loads(record.reasons_json),
            timeframe_combo=record.timeframe_combo, created_at=record.created_at.isoformat(),
        )


@router.get("/signal-history", response_model=List[SignalHistoryResponse])
async def list_signal_history(
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session), limit: int = 100,
) -> List[SignalHistoryResponse]:
    """Every enriched signal this user has generated (tradeable or not), most recent first -
    independent of the Trade Journal, which only has rows for signals that were actually filled.
    """
    rows = await session.scalars(
        select(SignalHistoryRecord)
        .where(SignalHistoryRecord.tenant_id == user.tenant_id)
        .order_by(SignalHistoryRecord.created_at.desc())
        .limit(limit)
    )
    return [SignalHistoryResponse.from_record(r) for r in rows]


class MarkPriceRequest(BaseModel):
    current_price: float
    # Phase F4: for an option position, the underlying's price too - the strategy's stop/targets
    # are on it; `current_price` is the contract's premium.
    underlying_price: Optional[float] = None


class MarkPriceResponse(BaseModel):
    closed: bool
    exit_reason: Optional[str] = None
    exit_price: Optional[float] = None
    pnl: Optional[float] = None


@router.post("/positions/{trade_id}/mark-price", response_model=MarkPriceResponse)
async def mark_price(
    trade_id: int, request: MarkPriceRequest,
    user: User = Depends(require_trader), session: AsyncSession = Depends(get_session),
) -> MarkPriceResponse:
    """Checks a supplied current price against this open position's stop loss/targets and closes
    it if hit. There's no live broker market-data stream yet, so this is the honest replacement
    for continuous monitoring: the console (or, later, a scheduled job once a broker quote feed
    exists) calls this periodically with the latest price rather than a background task silently
    watching prices that don't actually exist yet.
    """
    trade = await session.get(TradeRecord, trade_id)
    if trade is None or trade.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Unknown position")
    if trade.exit_time is not None:
        raise HTTPException(status_code=409, detail="Position is already closed")
    from app.execution import approval
    if await approval.exit_now_enabled(session, user.tenant_id):
        # Z3 (review V3): with approval-only (or the PAPER account) on, a typed price never closes a position - the
        # monitor's own quotes run the stop and target, and "Exit now" closes at a platform price.
        raise HTTPException(status_code=409, detail="Closing on a typed price is off here - use Exit now (it prices from the platform's quotes)")

    hit = check_contract_exit(trade, request.current_price, request.underlying_price)
    if hit is None:
        return MarkPriceResponse(closed=False)

    reason, exit_price = hit
    if trade.mode == "PAPER":
        trade.price_source = "client"          # Z3 (review V3/H2): closed at a typed price - left out of the PAPER account and ladder
    # LIVE positions are squared off at the broker inside close_position (using the deployment's
    # broker session); a LIVE trade with no usable session stays open and the 409 says so.
    broker = await broker_for_trade(session, trade)
    outcome = await close_position(session, trade, exit_price, reason, broker=broker, user_id=user.id,
                                   underlying_price=request.underlying_price)
    if not outcome.closed:
        raise HTTPException(status_code=409, detail="; ".join(outcome.warnings) or "Position could not be closed")
    return MarkPriceResponse(closed=True, exit_reason=reason, exit_price=outcome.exit_price, pnl=outcome.pnl)


class ExitNowResponse(BaseModel):
    closed: List[MarkPriceResponse]
    warnings: List[str] = []


@router.post("/positions/{trade_id}/exit-now", response_model=ExitNowResponse)
async def exit_now(
    trade_id: int, user: User = Depends(require_trader), session: AsyncSession = Depends(get_session),
) -> ExitNowResponse:
    """Z3 / BT2 "Exit now", with approval-only on (404 otherwise - exits then run automatically, review M4): close this
    PAPER position at once, whatever proposal is pending or snoozed (ADR-0004). Priced at the live price of the caller's
    own entitlement, else the last price the monitor saw - never a typed price (review M2). LIVE positions are closed in
    the broker app (409). The position's holder or the organisation owner only (review L8). A leg closes its structure."""
    from app.execution import approval
    if not await approval.exit_now_enabled(session, user.tenant_id):
        raise HTTPException(status_code=404, detail="Not found", headers={"X-Feature-Disabled": approval.FLAG})
    trade = await session.get(TradeRecord, trade_id)
    if trade is None or trade.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Unknown position")
    if not approval.may_act_on_trade(user, trade):
        raise HTTPException(status_code=403, detail="This position belongs to another member; only they or the organisation owner can close it")
    if trade.exit_time is not None:
        raise HTTPException(status_code=409, detail="Position is already closed")
    try:
        outcomes = await approval.exit_now(session, trade, user, via="web")
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    closed = [MarkPriceResponse(closed=True, exit_reason=o.exit_reason, exit_price=o.exit_price, pnl=o.pnl) for o in outcomes if o.closed]
    warnings = [w for o in outcomes for w in o.warnings]
    if not closed:
        raise HTTPException(status_code=409, detail="; ".join(warnings) or "Position could not be closed")
    return ExitNowResponse(closed=closed, warnings=warnings)


class ClosedAtBrokerBody(BaseModel):
    exit_price: float = Field(gt=0, lt=1e9, allow_inf_nan=False)


@router.post("/positions/{trade_id}/closed-at-broker", response_model=MarkPriceResponse)
async def closed_at_broker(
    trade_id: int, body: ClosedAtBrokerBody, user: User = Depends(require_trader), session: AsyncSession = Depends(get_session),
) -> MarkPriceResponse:
    """Owner 2 Dec: "Closed at my broker" on a LIVE position he closed in his broker app. Nothing is sent; his broker must
    show no position on the symbol, then the record closes at his price (reconciliation.record_closed_at_broker)."""
    from app.execution import approval
    from app.reconciliation.service import NotClosedAtBroker, record_closed_at_broker
    trade = await session.get(TradeRecord, trade_id)
    if trade is None or trade.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Unknown position")
    if not approval.may_act_on_trade(user, trade):
        raise HTTPException(status_code=403, detail="This position belongs to another member; only they or the organisation owner can record it")
    try:
        outcome = await record_closed_at_broker(session, trade, body.exit_price, user_id=user.id)
    except NotClosedAtBroker as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not outcome.closed:
        raise HTTPException(status_code=409, detail="; ".join(outcome.warnings) or "The position could not be recorded")
    return MarkPriceResponse(closed=True, exit_reason=outcome.exit_reason, exit_price=outcome.exit_price, pnl=outcome.pnl)


class JournalBody(BaseModel):
    notes: Optional[str] = None
    tags: Optional[List[str]] = None


@router.patch("/trades/{trade_id}/journal", response_model=TradeRecordResponse)
async def update_trade_journal(
    trade_id: int, body: JournalBody, user: User = Depends(require_trader), session: AsyncSession = Depends(get_session),
) -> TradeRecordResponse:
    """Phase M / V4.14: notes and tags on a trade (open or closed). Everything else on the row is
    written by the pipeline and stays read-only."""
    record = await session.get(TradeRecord, trade_id)
    if record is None or record.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="No such trade")
    if body.notes is not None:
        record.notes = body.notes.strip()[:5000] or None
    if body.tags is not None:
        clean = sorted({t.strip().lower()[:30] for t in body.tags if t and t.strip()})[:10]
        record.tags = ",".join(clean) or None
    await session.commit()
    await session.refresh(record)
    return TradeRecordResponse.from_record(record)


@router.get("/analytics/degradation")
async def analytics_degradation(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict:
    """Phase M / V4.15: live results per strategy against its latest saved backtest."""
    from app.trading.degradation import build_degradation
    return await build_degradation(session, user.tenant_id)


@router.get("/analytics/summary", response_model=AnalyticsSummary)
async def analytics_summary(
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
    days: Optional[int] = Query(None, ge=1, le=3650),
) -> AnalyticsSummary:
    """Win rate / P&L breakdown by strategy and symbol, computed from this tenant's full trade
    history (GET /api/trades) - closed trades only for win-rate/profit-factor purposes.

    `days` (UI2-2, the dashboard's "Win rate (30 days)" tile) keeps only the trades closed in the
    last `days` days; open trades are always counted, so `open_trades` does not change with it.
    """
    query = select(TradeRecord).where(TradeRecord.tenant_id == user.tenant_id)
    if days is not None:
        since = datetime.now(timezone.utc) - timedelta(days=days)
        query = query.where(or_(TradeRecord.exit_time.is_(None), TradeRecord.exit_time >= since))
    rows = list(await session.scalars(query))
    return build_analytics_summary(rows)


class AuditLogResponse(BaseModel):
    id: int
    event: str
    detail: str
    created_at: str

    @classmethod
    def from_record(cls, record: AuditLogRecord) -> "AuditLogResponse":
        return cls(id=record.id, event=record.event, detail=record.detail, created_at=record.created_at.isoformat())


@router.get("/audit-logs", response_model=List[AuditLogResponse])
async def list_audit_logs(
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session), limit: int = 200,
) -> List[AuditLogResponse]:
    """This user's own security-relevant events (register, login, credential stored/deleted,
    broker authenticated/failed, ...), most recent first. Never another user's - System Logs is
    a per-account audit trail, not a global admin view.
    """
    rows = await session.scalars(
        select(AuditLogRecord)
        .where(AuditLogRecord.user_id == user.id)
        .order_by(AuditLogRecord.created_at.desc())
        .limit(limit)
    )
    return [AuditLogResponse.from_record(r) for r in rows]


class AuditChainVerificationResponse(BaseModel):
    intact: bool
    first_broken_row_id: Optional[int] = None


@router.get("/audit-logs/verify", response_model=AuditChainVerificationResponse, dependencies=[Depends(require_mfa_session)])
async def verify_audit_logs(
    user: User = Depends(require_role()),  # SUPER_ADMIN only - the chain spans every tenant
    session: AsyncSession = Depends(get_session),
) -> AuditChainVerificationResponse:
    """Recomputes the whole platform's audit-log hash chain (master prompt Section 48) and
    reports whether it is intact - a platform operator's tamper check, not a per-tenant view.
    """
    intact, first_broken_row_id = await verify_audit_chain(session)
    return AuditChainVerificationResponse(intact=intact, first_broken_row_id=first_broken_row_id)


class OrderResponse(BaseModel):
    id: int
    mode: str
    strategy_id: str
    symbol: str
    direction: str
    quantity: float
    status: str
    idempotency_key: Optional[str]
    broker_order_id: Optional[str]
    algo_tag: Optional[str] = None
    trade_id: Optional[int]
    reasons: List[str]
    created_at: str
    updated_at: str
    # Owner bug report (Terminal Orders, PAPER): an entry order's own state stays POSITION_OPEN after its position is
    # closed (the exit is booked on the trade, not as a new order), so the row read "Filled, position open" for a
    # closed trade. The linked trade's real state, read only: closed or not, and its exit reason. None without a trade.
    position_closed: bool | None = None
    exit_reason: str | None = None
    # Owner 3 Dec ("Auto closed trade not displaying in order tab"): the exit's own time and price, so the Orders tab
    # shows the exit as its own Executed row (as a broker's order book does). `exit_only`: an earlier day's order listed
    # by `?today=true` only because its position closed today - the tab shows its exit row, not the entry.
    exit_time: str | None = None
    exit_price: float | None = None
    exit_only: bool = False

    @classmethod
    def from_record(cls, record: OrderRecord, trade: TradeRecord | None = None) -> "OrderResponse":
        return cls(
            id=record.id, mode=record.mode, strategy_id=record.strategy_id, symbol=record.symbol,
            direction=record.direction, quantity=record.quantity, status=record.status,
            idempotency_key=record.idempotency_key, broker_order_id=record.broker_order_id,
            algo_tag=record.algo_tag, trade_id=record.trade_id, reasons=json.loads(record.reasons_json),
            created_at=record.created_at.isoformat(), updated_at=record.updated_at.isoformat(),
            position_closed=(trade.exit_time is not None) if trade is not None else None,
            exit_reason=trade.exit_reason if trade is not None and trade.exit_time is not None else None,
            exit_time=trade.exit_time.isoformat() if trade is not None and trade.exit_time is not None else None,
            exit_price=trade.exit_price if trade is not None and trade.exit_time is not None else None,
        )


class OrderEventResponse(BaseModel):
    id: int
    from_status: Optional[str]
    to_status: str
    detail: str
    created_at: str

    @classmethod
    def from_record(cls, record: OrderEventRecord) -> "OrderEventResponse":
        return cls(
            id=record.id, from_status=record.from_status, to_status=record.to_status,
            detail=record.detail, created_at=record.created_at.isoformat(),
        )


@router.get("/orders", response_model=List[OrderResponse])
async def list_orders(
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session), limit: int = 200, mine: bool = False,
    today: bool = False,
) -> List[OrderResponse]:
    """This tenant's full order ledger - every paper/live execution attempt, rejected or filled,
    most recent first. Unlike GET /api/trades (only rows that actually filled), this is the
    complete audit trail the formal order state machine produces.

    Trading Terminal T1 (TT-15): `?mine=true` returns only the caller's own orders (tenant AND user); without it the
    answer is exactly as before. `?today=true` (the Terminal's Orders tab, as a broker's order book): only the orders
    placed since the start of the current IST trading day (calendar.trading_day_start, the boundary the daily limits use);
    older orders stay in the ledger and in My trades > Orders. Without it the answer is exactly as before."""
    query = select(OrderRecord).where(OrderRecord.tenant_id == user.tenant_id)
    if mine:
        query = query.where(OrderRecord.user_id == user.id)
    if today:
        from app.market_data.calendar import trading_day_start
        query = query.where(OrderRecord.created_at >= trading_day_start())
    rows = list(await session.scalars(query.order_by(OrderRecord.created_at.desc()).limit(limit)))
    # The linked trades in one read (same tenant only), so each row says whether its position is still open.
    ids = {r.trade_id for r in rows if r.trade_id is not None}
    trades = {t.id: t for t in await session.scalars(select(TradeRecord).where(
        TradeRecord.id.in_(ids), TradeRecord.tenant_id == user.tenant_id))} if ids else {}
    out = [OrderResponse.from_record(r, trades.get(r.trade_id) if r.trade_id is not None else None) for r in rows]
    if today:
        # Owner 3 Dec: a position opened on an earlier day and closed today - its exit belongs to today's order book.
        start = trading_day_start()
        closed = select(TradeRecord).where(TradeRecord.tenant_id == user.tenant_id, TradeRecord.exit_time >= start)
        if mine:
            closed = closed.where(TradeRecord.user_id == user.id)
        if ids:
            closed = closed.where(TradeRecord.id.not_in(ids))
        late = {t.id: t for t in await session.scalars(closed.limit(limit))}
        if late:
            entry = (select(OrderRecord).where(OrderRecord.tenant_id == user.tenant_id, OrderRecord.trade_id.in_(set(late)))
                     .order_by(OrderRecord.created_at.desc()))
            seen: set[int] = set()
            for r in await session.scalars(entry):
                if r.trade_id in seen:
                    continue
                seen.add(r.trade_id)
                row = OrderResponse.from_record(r, late[r.trade_id])
                row.exit_only = True
                out.append(row)
    return out


@router.get("/orders/{order_id}/events", response_model=List[OrderEventResponse])
async def list_order_events(
    order_id: int, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
) -> List[OrderEventResponse]:
    """The full append-only state-transition history for one order, oldest first."""
    order = await session.get(OrderRecord, order_id)
    if order is None or order.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Unknown order")

    rows = await session.scalars(
        select(OrderEventRecord).where(OrderEventRecord.order_id == order_id).order_by(OrderEventRecord.created_at.asc())
    )
    return [OrderEventResponse.from_record(r) for r in rows]
