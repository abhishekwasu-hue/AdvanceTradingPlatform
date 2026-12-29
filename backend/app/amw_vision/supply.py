"""AMW vision round 2 (owner order 15): the DATA the vision read gets, gathered from AiAlgoDesk's own sources. Nothing here
decides, ranks or changes the model's answer; nothing places, blocks or changes an order (ADR-0004 / ADR-0006). The
margin call is a read-only broker quote.

- Candles: the AMW A1 runner's own read (`engine_provider.sources.collect` + `frames.build_request`), so the vision sees
  exactly the closed bars the engine sees; the Daily window is the runner's `daily_days` (>= 400 days -> >= 250 closed
  daily bars).
- Option chain: the owner's own broker session, the trading expiry of each instrument (per-instrument rule in the vision
  settings, NEAREST by default), lot size from the instrument master (never assumed), sessions to expiry from AiAlgoDesk's
  calendar.
- Owner settings: his saved Trade settings and the AMW bot settings, read as stored; an unreadable / unset value is None
  ("not given" for the model). There is no risk:reward setting in AiAlgoDesk, so it is always "not given".
- Trade horizon: vision setting `horizon_sessions` (default 2) as bars of the trading timeframe.
- Track record: JSON rows in `runtime_counters` (name `amw_vision_track`), graded mechanically by atp_private.
- Order 16 (overseer corrections): the read is NIFTY only (owner: cost); SENSEX trades come from the NIFTY read - its last
  price and chain go in as a trade instrument. Volatility facts per chain (data only, a missing value is None = "not
  given"): ATM IV (the shared IV reader), ATM IV percentile against the day's last recorded ATM IV of up to
  IV_HISTORY_SESSIONS past sessions (the chain recorder's own rows; quoted IVs on both sides), HV over HV_SESSIONS closed
  daily bars (close-to-close, annualised), IV - HV, skew (mean OTM put IV - OTM call IV over the near-ATM strike pairs,
  as the Option chain page measures it), India VIX (the broker's last price). Events before expiry: AiAlgoDesk has no event
  calendar -> None. The owner's method settings (IV-high threshold, strike rule, allowed structures per DTE bucket) are
  read from the vision settings as stored; unset = None.
"""
from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger(__name__)

TIMEFRAMES = ("1d", "1h", "15m", "5m")
TRADING_TF = "5m"
SESSION_MINUTES = 375                    # 09:15-15:30, NSE and BSE index sessions
VISION_KEY = "vision"                    # sub-dict of the AMW A1 runner settings (platform_controls amw_a1_runner)
TRACK = "amw_vision_track"               # runtime_counters name
DEFAULT_INSTRUMENTS = ("NIFTY",)          # order 16: read NIFTY only (owner: cost)
DEFAULT_TRADES = ("SENSEX",)               # order 16: trade instruments from the NIFTY read
HV_SESSIONS = 20                           # OPEN_QUESTIONS AMW-VISION-Q16 default
IV_HISTORY_SESSIONS = 252                  # OPEN_QUESTIONS AMW-VISION-Q16 default (about one year of sessions)
METHOD_SETTINGS = ("iv_high_threshold", "strike_rule", "allowed_structures")
DEFAULT_HORIZON_SESSIONS = 2
EXPIRY_RULES = ("NEAREST", "NEXT", "MONTHLY")
TF_MIN = {"5m": 5, "15m": 15, "1h": 60}


@dataclass(frozen=True)
class VisionSettings:
    instruments: tuple[str, ...] = DEFAULT_INSTRUMENTS
    expiry_rule: Mapping[str, str] = field(default_factory=dict)       # instrument -> NEAREST | NEXT | MONTHLY
    horizon_sessions: int = DEFAULT_HORIZON_SESSIONS
    trades: tuple[str, ...] = DEFAULT_TRADES                           # order 16: trade instruments from the read
    method: Mapping[str, Any] = field(default_factory=dict)            # order 16: the owner's method settings as stored

    def rule_for(self, instrument: str) -> str:
        r = str(self.expiry_rule.get(instrument.upper(), "NEAREST")).upper()
        return r if r in EXPIRY_RULES else "NEAREST"


def parse_vision(raw: Any) -> VisionSettings:
    v = raw.get(VISION_KEY) if isinstance(raw, Mapping) else None
    v = v if isinstance(v, Mapping) else {}
    inst = tuple(str(x).upper() for x in v.get("instruments") or DEFAULT_INSTRUMENTS)
    rules = {str(k).upper(): str(x).upper() for k, x in (v.get("expiry_rule") or {}).items()} \
        if isinstance(v.get("expiry_rule"), Mapping) else {}
    try:
        hs = int(v.get("horizon_sessions") or DEFAULT_HORIZON_SESSIONS)
    except (TypeError, ValueError):
        hs = DEFAULT_HORIZON_SESSIONS
    trades = tuple(str(x).upper() for x in (v.get("trade_instruments") if v.get("trade_instruments") is not None
                                            else DEFAULT_TRADES))
    method = {k: v.get(k) for k in METHOD_SETTINGS if v.get(k) not in (None, "", [], {})}
    return VisionSettings(inst, rules, max(1, hs), trades, method)


def horizon(vs: VisionSettings, tf: str = TRADING_TF) -> tuple[int, str]:
    """(bars, timeframe): the owner's horizon in sessions as bars of the trading timeframe."""
    return vs.horizon_sessions * SESSION_MINUTES // TF_MIN.get(tf, 5), tf


# ------------------------------------------------------------------ owner settings (as stored; None = not given)
def _join(parts: Sequence[str]) -> str | None:
    parts = [p for p in parts if p]
    return "; ".join(parts) if parts else None


def owner_settings(trade: Mapping[str, Any], bot: Mapping[str, Any], method: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The model's settings block from the saved Trade settings (read by the caller) and the AMW bot settings.
    Only stored values; nothing is filled in. risk_reward: AiAlgoDesk has no such setting -> None ("not given")."""
    def g(k):
        v = trade.get(k)
        return None if v in (None, "") else v

    lots = bot.get("lots") if bot.get("lots") not in (None, "", 0) else g("position_size.lots")
    # Owner order EXIT-ONLY: the bot's "premium stop %" is no exit any more - not named here
    stop = _join([f"{g('exits.stop_loss_kind')} {g('exits.stop_loss_value')}" if g("exits.stop_loss_kind") else ""])
    exits = _join([f"target {g('exits.target_kind')} {g('exits.target_value')}" if g("exits.target_kind") else "",
                   f"trailing {g('exits.trailing_kind')} {g('exits.trailing_value')}" if g("exits.trailing_kind") else "",
                   f"break-even at {g('exits.break_even_at_r')}R" if g("exits.break_even_at_r") else "",
                   f"time exit after {g('exits.time_exit_minutes')} min" if g("exits.time_exit_minutes") else "",
                   f"time exit at {g('exits.time_exit_at')}" if g("exits.time_exit_at") else "",
                   f"square off {g('exits.square_off_time')}" if g("exits.square_off_time") else ""])
    out = {"lots": lots, "stop_loss_rule": stop, "risk_reward": None, "exit_rules": exits,
           "spread_width": g("options.spread_width")}
    out.update({k: (method or {}).get(k) for k in METHOD_SETTINGS})          # order 16: None = not given
    return out


# ------------------------------------------------------------------ candles (the runner's own read)
def bars_of(frame: Any) -> list[dict[str, Any]]:
    """AMW-CC (order 15, section 3): each bar also carries its volume - for an index the near-month future's volume the
    engine frame holds (None where the future's bar is missing), else the bar's own. The API read's charts and tables
    do not use it (atp_private frames.build reads OHLC only); the Claude Code job folder writes it to the CSVs."""
    fut = getattr(frame, "futures_volume", None)

    def vol(i: int, b: Any) -> float | None:
        v = fut[i] if fut is not None and i < len(fut) else (getattr(b, "volume", None) if fut is None else None)
        return float(v) if v is not None else None
    return [{"t": b.start, "open": float(b.open), "high": float(b.high), "low": float(b.low), "close": float(b.close),
             "volume": vol(i, b)} for i, b in enumerate(frame.bars)]


async def candles(session: AsyncSession, user: Any, broker: Any, instrument: str, now: datetime) -> tuple[dict, datetime | None, list[str]]:
    """({tf: [bar dicts]}, as_of, notes) - the closed bars of 1d / 1h / 15m / 5m exactly as the AMW A1 runner reads them."""
    from app.ai.tools.copilot import lake_key
    from app.amw_a1.chart import runner_settings
    from app.engine_provider import frames as F
    from app.engine_provider import sources as S
    from app.instruments.master import INDEX_EXCHANGE
    from app.market_lake import own_bars
    from app.workers import engine_runner as R

    cfg = await runner_settings(session, user)
    sym = instrument.upper()
    watch = R.Watch(key=lake_key(sym), exchange=INDEX_EXCHANGE.get(sym, "NSE"), broker_symbol=sym, name=sym)
    back = max([cfg.daily_days, cfg.intraday_days] + [cfg.window_days(t)[1] for t in (*F.MINUTES, F.DAILY)])
    first = (now.astimezone(F.IST) - timedelta(days=back + 14)).date()
    cal = await S.load_calendar(session, watch.exchange, first, R.calendar_last(now))
    due = R.due_bar(cal, TRADING_TF, now, 0) or now
    tfs = list(TIMEFRAMES)
    required = R.window_starts(cal, tfs, due, cfg)
    starts = R.history_starts(cal, tfs, due, cfg)
    deep = {tf: required[tf] for tf in tfs if starts[tf] < required[tf]}
    scope = await own_bars.scope_for(session, user, watch.key)
    extra: dict[str, Any] = {"store": await R.store_read(session, user, watch)} if await R.store_on(session, user.tenant_id) else {}
    if deep:
        extra["required"] = deep
    data, notes = await S.collect(session, key=watch.key, exchange=watch.exchange, timeframes=tfs, starts=starts, now=now,
                                  cal=cal, scope=scope, broker=broker, broker_symbol=sym, **extra)
    built = F.build_request(data, tfs, TRADING_TF, due, starts, cal, settings=cfg.engine_settings, required=deep or None)
    notes = list(notes) + [g.text for g in built.gaps][:10]
    if built.request is None:
        return {}, None, notes + ["no closed bar of the trading timeframe"]
    out = {tf: bars_of(fr) for tf, fr in built.request.frames.items() if tf in TIMEFRAMES}
    return same_last_close(out), built.request.as_of, notes


TF_MINUTES = {"1h": 60, "15m": 15, "5m": 5}


def same_last_close(frames: dict[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    """Owner 10 Dec: every chart ends on the SAME last close - the lower timeframe's last price. The exchange's closing
    session makes the daily candle's close differ from the last traded price; the larger frame's bar that holds the
    trading timeframe's last bar takes that bar's close (its high / low widened to hold it, never narrowed)."""
    from app.amw_vision.watcher import ist
    low = frames.get(TRADING_TF) or []
    if not low:
        return frames
    last = low[-1]
    out = dict(frames)
    for tf, bars in frames.items():
        if tf == TRADING_TF or not bars:
            continue
        b = bars[-1]
        if tf in TF_MINUTES:
            holds = b["t"] <= last["t"] < b["t"] + timedelta(minutes=TF_MINUTES[tf])
        else:
            holds = ist(b["t"]).date() == ist(last["t"]).date()
        if holds and b["close"] != last["close"]:
            px = last["close"]
            out[tf] = [*bars[:-1], {**b, "close": px, "high": max(b["high"], px), "low": min(b["low"], px)}]
    return out


# ------------------------------------------------------------------ option chain (the owner's own broker session)
def _side(row: Any, prefix: str) -> dict[str, Any]:
    return {k: getattr(row, f"{prefix}_{k}", None) for k in ("bid", "ask", "ltp", "iv", "delta", "oi")}


def chain_dict(chain: Any, *, lot_size: int | None, sessions_to_expiry: int | None, expiry: date | None) -> dict[str, Any]:
    rows = []
    for r in getattr(chain, "rows", None) or []:
        rows.append({"strike": float(r.strike), "call": _side(r, "call"), "put": _side(r, "put")})
    return {"underlying_ltp": getattr(chain, "underlying_ltp", None), "expiry": expiry.isoformat() if expiry else None,
            "lot_size": lot_size, "sessions_to_expiry": sessions_to_expiry, "rows": rows}


def as_date(v: Any) -> date | None:
    """A date from a date or an ISO 'YYYY-MM-DD' text (the broker chain's expiry); None when it is neither."""
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


async def chain(session: AsyncSession, adapter: Any, instrument: str, rule: str, today: date,
                expiry: date | None = None) -> tuple[dict | None, str | None]:
    """(chain dict, problem). The trading expiry by the instrument's own rule (or the given `expiry`: the vision
    auto-trade's chosen one); lot size from the master only."""
    from app.instruments import master
    from app.instruments.contracts import ExpiryRule, select_expiry
    from app.instruments.master import INDEX_EXCHANGE
    from app.market_data.calendar import family_holidays, trading_days_until
    sym = instrument.upper()
    if expiry is None:
        exps = await master.expiries(session, sym, on_or_after=today)
        expiry = select_expiry(exps, ExpiryRule(rule), today) if exps else None
    try:
        got = await adapter.get_option_chain(sym, expiry)
    except Exception as exc:  # noqa: BLE001 - no chain = "not given" for the model, never a crash
        return None, f"option chain not available ({exc.__class__.__name__})"
    expiry = as_date(getattr(got, "expiry", None)) or expiry     # the broker's chain carries its expiry as text
    lot = None
    if expiry is not None and getattr(got, "rows", None):
        rec = await master.find_option(session, sym, expiry, float(got.rows[0].strike), "CE")
        lot = int(rec.lot_size) if rec is not None and rec.lot_size else None
    dte = None
    if expiry is not None:
        hol = await family_holidays(session, INDEX_EXCHANGE.get(sym, "NSE"))
        dte = trading_days_until(today, expiry, hol)
    return chain_dict(got, lot_size=lot, sessions_to_expiry=dte, expiry=expiry), None


# ------------------------------------------------------------------ order 16: volatility facts (data only)
def _mean(xs: Sequence[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def hv(daily: Sequence[Mapping[str, Any]], sessions: int = HV_SESSIONS) -> float | None:
    """Close-to-close historical volatility of the last `sessions` closed daily bars, annualised (252), in percent."""
    import math
    closes = [float(b["close"]) for b in daily if b.get("close")][-(sessions + 1):]
    if len(closes) < sessions + 1:
        return None
    r = [math.log(b / a) for a, b in zip(closes, closes[1:]) if a > 0 and b > 0]
    if len(r) < 2:
        return None
    m = sum(r) / len(r)
    return round(math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1)) * math.sqrt(252) * 100.0, 2)


def quoted_pct(iv: Any) -> float | None:
    """A quoted IV in percent (a quote below 3 is a fraction - the Option chain page's rule); None when missing."""
    from app.option_chain.analyses import PERCENT_CUTOFF
    if not isinstance(iv, (int, float)) or iv <= 0:
        return None
    return float(iv) * 100.0 if iv < PERCENT_CUTOFF else float(iv)


def vol_facts(cd: Mapping[str, Any], now: datetime, *, daily: Sequence[Mapping[str, Any]], history: Sequence[float],
              vix: float | None) -> dict[str, Any]:
    """The chain's volatility facts (pure). `history`: past sessions' ATM IV in percent (quoted), oldest first."""
    from app.option_chain.analyses import SKEW_PAIRS, _iv_pct
    from app.option_chain.models import OptionType
    from app.options_builder.model import years_left
    rows = sorted(cd.get("rows") or [], key=lambda r: r["strike"])
    spot = cd.get("underlying_ltp")
    exp = as_date(cd.get("expiry"))
    years = years_left(exp, now) if exp else None
    out: dict[str, Any] = {"atm_iv": None, "atm_iv_percentile": None, "percentile_sessions": None, "hv": hv(daily),
                           "hv_sessions": HV_SESSIONS, "iv_minus_hv": None, "skew": None, "india_vix": vix}
    if not rows or not isinstance(spot, (int, float)):
        return out

    def iv(r: Mapping[str, Any], side: str) -> float | None:
        q = r[side]
        return _iv_pct(q.get("iv"), q.get("ltp"), spot, r["strike"], years,
                       OptionType.CALL if side == "call" else OptionType.PUT)
    c = min(range(len(rows)), key=lambda i: abs(rows[i]["strike"] - spot))
    atm = _mean([x for x in (iv(rows[c], "call"), iv(rows[c], "put")) if x is not None])
    out["atm_iv"] = None if atm is None else round(atm, 2)
    diffs = []
    for k in range(1, SKEW_PAIRS + 1):
        if c - k >= 0 and c + k < len(rows):
            p, q = iv(rows[c - k], "put"), iv(rows[c + k], "call")
            if p is not None and q is not None:
                diffs.append(p - q)
    sk = _mean(diffs)
    out["skew"] = None if sk is None else round(sk, 2)
    if out["atm_iv"] is not None and out["hv"] is not None:
        out["iv_minus_hv"] = round(out["atm_iv"] - out["hv"], 2)
    quoted = _mean([x for x in (quoted_pct(rows[c]["call"].get("iv")), quoted_pct(rows[c]["put"].get("iv"))) if x is not None])
    hist = [h for h in history if h is not None][-IV_HISTORY_SESSIONS:]
    if quoted is not None and hist:
        out["atm_iv_percentile"] = round(100.0 * sum(h <= quoted for h in hist) / len(hist), 1)
        out["percentile_sessions"] = len(hist)
    return out


async def atm_iv_history(session: AsyncSession, tenant_id: int, underlying: str, today: date) -> list[float]:
    """The ATM IV (quoted, percent) at each past session's last recorded capture (the chain recorder's own rows for this
    organisation), oldest first. Empty when nothing was recorded."""

    from app.backtest import chain_recorder as CR
    from app.db.models import OptionChainSnapshotRecord as Row
    from app.engine_provider.frames import IST
    where = await CR.scope(session, tenant_id)
    since = datetime.combine(today - timedelta(days=int(IV_HISTORY_SESSIONS * 1.5)), datetime.min.time(), tzinfo=UTC)
    caps = (await session.execute(select(Row.captured_at).where(where, Row.underlying == underlying.upper(),
                                                                Row.captured_at >= since, Row.iv.is_not(None))
                                  .group_by(Row.captured_at))).scalars().all()
    last: dict[date, datetime] = {}
    for t in caps:
        t = t if t.tzinfo else t.replace(tzinfo=UTC)
        d = t.astimezone(IST).date()
        if d < today and (d not in last or t > last[d]):
            last[d] = t
    if not last:
        return []
    rows = (await session.scalars(select(Row).where(where, Row.underlying == underlying.upper(),
                                                    Row.captured_at.in_(list(last.values())), Row.iv.is_not(None)))).all()
    by: dict[datetime, list[Any]] = {}
    for r in rows:
        by.setdefault(r.captured_at if r.captured_at.tzinfo else r.captured_at.replace(tzinfo=UTC), []).append(r)
    out = []
    for d in sorted(last):
        rs = by.get(last[d]) or []
        spot = next((r.underlying_ltp for r in rs if r.underlying_ltp), None)
        if not rs or not spot:
            continue
        k = min({r.strike for r in rs}, key=lambda x: abs(x - spot))
        v = _mean([x for x in (quoted_pct(r.iv) for r in rs if r.strike == k) if x is not None])
        if v is not None:
            out.append(round(v, 2))
    return out


async def india_vix(adapter: Any) -> float | None:
    """India VIX last price from the broker (information only); None when it cannot be read."""
    from app.risk_engine.vix_gate import VIX_EXCHANGE, VIX_SYMBOL
    try:
        v = await adapter.get_ltp_for_symbol(VIX_SYMBOL, VIX_EXCHANGE)
    except Exception as exc:  # noqa: BLE001 - "not given" for the model
        log.info("vision India VIX not available (%s)", exc.__class__.__name__)
        return None
    return float(v) if isinstance(v, (int, float)) and v > 0 else None


async def with_vol(session: AsyncSession, adapter: Any, tenant_id: int, instrument: str, cd: dict[str, Any] | None,
                   daily: Sequence[Mapping[str, Any]], now: datetime, vix: float | None) -> dict[str, Any] | None:
    """The chain dict with its volatility facts (`vol`) and `events` before its expiry (events_before)."""
    if cd is None:
        return None
    from app.engine_provider.frames import IST
    today = now.astimezone(IST).date()
    hist = await atm_iv_history(session, tenant_id, instrument, today)
    events = await events_before(session, tenant_id, instrument, today, as_date(cd.get("expiry")))
    return {**cd, "vol": vol_facts(cd, now, daily=daily, history=hist, vix=vix), "events": events}


async def events_before(session: AsyncSession, tenant_id: int, instrument: str, today: date, expiry: date | None) -> list[str] | None:
    """Vision live fix 1 (8): the scheduled market events from today to the expiry (the Risk Guardian calendar,
    `market_events`: global rows and the tenant's own, for every symbol / the index bucket / this instrument), as
    "<date> <kind>: <description>". None = not given: no expiry, or the calendar holds no upcoming event at all (not kept)."""
    from sqlalchemy import or_

    from app.db.models import MarketEventRecord as E
    if expiry is None:
        return None
    mine = or_(E.tenant_id.is_(None), E.tenant_id == tenant_id)
    kept = await session.scalar(select(E.id).where(mine, E.event_date >= today).limit(1))
    if kept is None:
        return None
    rows = await session.scalars(select(E).where(
        mine, E.event_date >= today, E.event_date <= expiry,
        or_(E.underlying.is_(None), E.underlying.in_(("*", "INDEX", instrument.upper())))).order_by(E.event_date, E.id))
    return [f"{r.event_date.isoformat()} {r.kind}: {r.description}".strip().rstrip(":") for r in rows]


async def margin(session: AsyncSession, adapter: Any, instrument: str, expiry: date | None, legs: Sequence[Mapping[str, Any]],
                 lots: int, lot_size: int | None) -> str | None:
    """The broker's basket margin for the model's legs (data only; nothing is placed). None when not available."""
    from app.brokers.models import BrokerOrderRequest
    from app.core.enums import OrderSide
    from app.instruments import master
    from app.instruments.master import INDEX_EXCHANGE
    if expiry is None or not lot_size or not legs:
        return None
    sym = instrument.upper()
    orders = []
    for g in legs:
        typ = "CE" if str(g.get("type", "")).upper() in ("CE", "CALL") else "PE"
        rec = await master.find_option(session, sym, expiry, float(g["strike"]), typ)
        if rec is None:
            return None
        orders.append(BrokerOrderRequest(symbol=rec.tradingsymbol, exchange="BFO" if INDEX_EXCHANGE.get(sym) == "BSE" else "NFO",
                                         transaction_type=OrderSide.SELL if str(g.get("action")).upper() == "SELL" else OrderSide.BUY,
                                         quantity=float(max(1, lots) * lot_size), product="NRML"))
    try:
        got = await adapter.get_basket_margin(orders)
    except Exception as exc:  # noqa: BLE001 - margin is information only
        log.info("vision margin not available (%s)", exc.__class__.__name__)
        return None
    if got is None:
        return None
    return f"{got.required:,.0f}" + (f" (without hedge {got.without_hedge:,.0f})" if got.without_hedge else "")


# ------------------------------------------------------------------ track record (runtime_counters JSON, no migration)
async def track_items(session: AsyncSession, instrument: str) -> list[dict[str, Any]]:
    from app.db.models import RuntimeCounterRecord
    rows = (await session.scalars(select(RuntimeCounterRecord).where(RuntimeCounterRecord.name == TRACK))).all()
    out = []
    for r in rows:
        try:
            v = json.loads(r.value or "{}")
        except ValueError:
            continue
        if str(v.get("instrument", "")).upper() == instrument.upper():
            out.append(v)
    return sorted(out, key=lambda v: str(v.get("at", "")))


async def save_item(session: AsyncSession, key: str, item: Mapping[str, Any]) -> None:
    from app.db.models import RuntimeCounterRecord
    row = await session.scalar(select(RuntimeCounterRecord).where(RuntimeCounterRecord.name == TRACK,
                                                                     RuntimeCounterRecord.key == key[:80]))
    value = json.dumps(dict(item), default=str)
    if row is None:
        session.add(RuntimeCounterRecord(name=TRACK, key=key[:80], value=value, updated_at=datetime.now(UTC)))
    else:
        row.value, row.updated_at = value, datetime.now(UTC)
    await session.flush()


__all__ = ["TIMEFRAMES", "TRADING_TF", "VISION_KEY", "TRACK", "VisionSettings", "parse_vision", "horizon", "owner_settings",
           "bars_of", "candles", "same_last_close", "chain_dict", "chain", "margin", "track_items", "save_item", "hv", "vol_facts",
           "atm_iv_history", "india_vix", "with_vol", "DEFAULT_TRADES"]


# ------------------------------------------------------------------ GIFT Nifty (owner addendum 4)
async def gift_price(session: Any, user: Any) -> tuple[float | None, str | None, float | None]:
    """GIFT NIFTY's last price from the existing TODAY-GIFT path (Upstox global instruments, GLOBAL_INDEX|SGX NIFTY, through
    the quotes route with the owner's own broker session), its quote time and the broker's "previous close" of the same quote
    (kept only for the owner's check of which session that close is - VL-Q20, choice C); (None, None, None) when no price."""
    from app.market_data import strip_routes
    rows, _ = await strip_routes._live(session, user, (strip_routes.GIFT,))
    row = rows.get(strip_routes.GIFT[1]) or {}
    ltp, prev = row.get("ltp"), row.get("prev_close")
    if row.get("missing") or not isinstance(ltp, (int, float)) or not ltp > 0:
        return None, None, None
    return float(ltp), row.get("timestamp"), (float(prev) if isinstance(prev, (int, float)) and prev > 0 else None)


def _ist_text(v: Any) -> str | None:
    """A time as 'DD Mon HH:MM IST' (text that is not a time stays as given)."""
    from app.amw_vision.watcher import ist
    if v in (None, ""):
        return None
    try:
        return ist(v if not isinstance(v, (int, float)) else datetime.fromtimestamp(v / 1000 if v > 1e11 else v, UTC)).strftime(
            "%d %b %H:%M IST")
    except (TypeError, ValueError):
        return str(v)


def gift_input(last: float | None, quote_at: Any, snap: Mapping[str, Any] | None, prev_close: float | None,
               broker_prev: float | None = None) -> dict:
    """The model's GIFT Nifty block: the gap = GIFT now - GIFT at the previous NIFTY close (same instrument); implied open =
    previous NIFTY close + gap. Anything missing -> {"note": why} ("GIFT not available"). Owner 10 Dec ("Gift Niftycha data
    ha Vision kade gela pahije"): with no snapshot the quote still goes, with its change against GIFT's own broker previous
    close (`broker_prev`; no implied open)."""
    if last is None:
        return {"note": "no GIFT NIFTY quote"}
    if not snap or not isinstance(snap.get("price"), (int, float)):
        note = "no GIFT snapshot at the previous NIFTY close"
        if broker_prev is None or not broker_prev > 0:
            return {"note": note}
        change = round(last - float(broker_prev), 2)
        return {"note": note, "last": round(last, 2), "quote_at": _ist_text(quote_at), "broker_prev_close": round(float(broker_prev), 2),
                "change_points": change, "change_pct": round(change / float(broker_prev) * 100.0, 2),
                "prev_close": round(float(prev_close), 2) if prev_close is not None else None}
    if prev_close is None:
        return {"note": "no previous NIFTY close"}
    gap = round(last - float(snap["price"]), 2)
    return {"last": round(last, 2), "quote_at": _ist_text(quote_at), "at_prev_close": float(snap["price"]),
            "snapshot_at": _ist_text(snap.get("at")), "gap_points": gap, "gap_pct": round(gap / float(snap["price"]) * 100.0, 2),
            "prev_close": round(float(prev_close), 2), "implied_open": round(float(prev_close) + gap, 2)}
