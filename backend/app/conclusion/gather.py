"""TERM-CON C0: gather the panel's sources by calling the SAME functions their own routes use (each keeps its own flag
check and scope rule), one after the other on the caller's session. One source that fails or is off never fails the
panel: its section says so. Read only - no order path, no AI call.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.conclusion import rules as R
from app.conclusion import sections as S
from app.db.models import TradeRecord, User
from app.market_data.calendar import IST

log = logging.getLogger(__name__)

MAX_POSITIONS = 40

# C3: a short in-process cache per (user, symbol, expiry, timeframes, the client's change key) - a second open tab or a
# burst of triggers reuses one read; any change the page sees (a new bar, an OI slot, his orders) changes the key.
CACHE_SECONDS = 15
CACHE_MAX = 512
_cache: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}


def cached(key: tuple[Any, ...], now: float) -> dict[str, Any] | None:
    hit = _cache.get(key)
    if hit is None or hit[0] <= now:
        _cache.pop(key, None)
        return None
    return hit[1]


def remember(key: tuple[Any, ...], body: dict[str, Any], now: float) -> None:
    if len(_cache) >= CACHE_MAX:
        for k in sorted(_cache, key=lambda k: _cache[k][0])[: CACHE_MAX // 4]:
            _cache.pop(k, None)
    _cache[key] = (now + CACHE_SECONDS, body)


def chart_key(symbol: str) -> str:
    """The stored-history key the chart reading takes ("NIFTY" -> "NSE_INDEX:NIFTY50"), the same mapping the Copilot's
    tools and My day use (app/ai/tools/copilot.lake_key); a name the reader cannot take stays as it is."""
    from app.ai.tools.copilot import lake_key
    try:
        return lake_key(symbol)
    except Exception:  # noqa: BLE001 - an unknown name: the reader says "not available" for it
        return symbol


CHART_TRIES = 3          # the chart read shares his one build slot with the Chart panel's own build (2 s wait each)
RETRY_AFTER_SECONDS = 20  # a read whose chart was still busy asks the panel to read again after this


async def _chart(session: AsyncSession, user: User, symbol: str, tf: str) -> dict[str, Any] | None | str:
    """The chart reading; "busy" when his build slot stayed taken (the Chart panel building the same chart at the same
    moment - opening the Terminal, a bar close) after CHART_TRIES waits: said as "being read", never "not available"."""
    from app.charts.read_chart import read_chart
    for _ in range(CHART_TRIES):
        try:
            return await read_chart(instrument=chart_key(symbol), tf=tf, user=user, session=session)  # type: ignore[arg-type]
        except HTTPException as exc:
            if exc.status_code == 404:
                return "off"
            if exc.status_code != 503:
                log.warning("conclusion: chart read refused (%s) for %s %s", exc.status_code, symbol, tf)
                return "na"
    log.info("conclusion: chart build slot busy for %s %s", symbol, tf)
    return "busy"


async def _amw(session: AsyncSession, user: User, symbol: str, tf: str, now: datetime) -> dict[str, Any] | str:
    """CON-AMW (owner 16 Dec): the AMW A1 read of the same chart (app/amw_a1/chart.layer - the last closed bar, cached per
    bar, never an error); "off" when the AMW A1 bot is off or the engine is absent (the panel hides the section)."""
    from app.amw_a1 import chart as amw
    from app.option_chain import routes as oc
    exchange = await oc._exchange(session, user.tenant_id, oc._underlying(symbol))  # noqa: SLF001 - the banner route's own rule
    ans = await amw.layer(session, user, symbol, exchange, tf, now)
    if not ans.get("on") and ans.get("reason") in (amw.OFF, amw.ABSENT):
        return "off"
    return ans


async def _oi(session: AsyncSession, user: User, symbol: str, now: datetime | None = None) -> dict[str, Any] | None | str:
    """Today's OI banner; when today has no stored slot (market closed, a holiday, before the first slot) the LAST
    session's banner, marked `last_session` with its date - never presented as today's."""
    from app.market_data.calendar import family_holidays, last_session_close
    from app.option_chain import routes as oc
    try:
        today = await oc.banner(symbol, user=user, session=session)
    except HTTPException as exc:
        return "off" if exc.status_code == 404 else "na"
    if today.get("banner"):
        return today
    underlying = oc._underlying(symbol)  # noqa: SLF001 - the banner route's own name rule
    exchange = await oc._exchange(session, user.tenant_id, underlying)  # noqa: SLF001
    close = last_session_close(now or datetime.now(UTC), await family_holidays(session, exchange), exchange)
    if close is None or close.date().isoformat() == today.get("date"):
        return today
    last = oc._banner_from(underlying, *await oc._day_view(session, user, underlying, close.date()))  # noqa: SLF001
    return {**last, "last_session": close.date().isoformat()} if last.get("banner") else today


async def _positions(session: AsyncSession, user: User) -> list[dict[str, Any]]:
    """His own open positions (tenant AND user), PAPER and LIVE alike, grouped as the Copilot's position watch groups them."""
    from app.ai.tools.copilot_trades import group_rows
    rows = list(await session.scalars(select(TradeRecord).where(
        TradeRecord.tenant_id == user.tenant_id, TradeRecord.user_id == user.id, TradeRecord.exit_time.is_(None))
        .order_by(TradeRecord.entry_time.desc(), TradeRecord.id.desc()).limit(MAX_POSITIONS * 4)))
    return group_rows(rows)[:MAX_POSITIONS]


async def _orders(session: AsyncSession, user: User) -> list[dict[str, Any]]:
    from app.trading.routes import list_orders
    return [o.model_dump() for o in await list_orders(user=user, session=session, limit=200, mine=True, today=True)]


async def _signals(session: AsyncSession, user: User) -> list[dict[str, Any]]:
    """His own signals today (the Signals inbox's read; it needs `ui_v2`, which the panel needs too)."""
    from app.signals_feed import service
    return list((await service.feed(session, user, tab="today", limit=50)).get("items") or [])


async def _kill(session: AsyncSession, user: User) -> dict[str, Any]:
    from app.terminal.status import _kill_switch
    return await _kill_switch(session, user)


async def _guardian(session: AsyncSession, user: User) -> dict[str, Any]:
    from app.risk_engine.guardian_routes import guardian_status
    return await guardian_status(user=user, session=session)


async def _events(session: AsyncSession, user: User, now: datetime) -> list[dict[str, Any]]:
    from app.risk_engine.guardian_routes import list_events
    start = now.astimezone(IST).date()
    return await list_events(from_date=start, to_date=start + timedelta(days=7), user=user, session=session)


async def _broker(session: AsyncSession, user: User) -> dict[str, Any]:
    from app.reconciliation.routes import reconciliation_status
    return (await reconciliation_status(user=user, session=session)).model_dump()


async def _structures(session: AsyncSession, user: User, symbol: str, now: datetime) -> dict[str, Any] | None:
    """OPT-FIT P2: the "Option structures" section (flag `option_fit`, the owner's organisation); None when off."""
    from app.option_fit import panel
    return await panel.section(session, user, symbol, now)


async def _safe(session: AsyncSession, name: str, coro: Any) -> Any:
    try:
        return await coro
    except Exception:  # noqa: BLE001 - one source down never fails the panel; the section says "not available"
        log.exception("conclusion: source %s failed", name)
        return "na"


def fingerprint(body: dict[str, Any]) -> str:
    """The same facts give the same fingerprint (the read time is left out), so the panel can skip a repaint."""
    core = {k: v for k, v in body.items() if k not in ("as_of", "fingerprint")}
    return hashlib.sha256(json.dumps(core, sort_keys=True, default=str).encode()).hexdigest()[:16]


async def conclusion(session: AsyncSession, user: User, symbol: str, expiry: str | None, tf: str,
                     now: datetime | None = None, also: tuple[str, ...] = ()) -> dict[str, Any]:
    """`also`: up to two more timeframes (the ones his own strategies on this chart use, TC-Q2); each is its own
    reading and its own section - timeframes are never merged."""
    now = now or datetime.now(UTC)
    read_at = now.isoformat()
    symbol = symbol.strip().upper()
    chart = await _safe(session, "chart", _chart(session, user, symbol, tf))
    oi = await _safe(session, "oi", _oi(session, user, symbol, now))
    positions = await _safe(session, "positions", _positions(session, user))
    orders = await _safe(session, "orders", _orders(session, user))
    signals = await _safe(session, "signals", _signals(session, user))
    broker = await _safe(session, "broker", _broker(session, user))
    kill = await _safe(session, "kill switch", _kill(session, user))
    guard = await _safe(session, "risk", _guardian(session, user))
    events = await _safe(session, "events", _events(session, user, now))

    out: list[dict[str, Any]] = []
    readings: list[dict[str, Any]] = []
    if chart == "off":
        out.append(S.off("chart", "Chart", S.SOURCE_CHART))
    elif chart == "busy":
        out.append({**S.na("chart", "Chart", S.SOURCE_CHART, S.BUSY_NOTE), "busy": True})
    elif not isinstance(chart, dict):
        out.append(S.na("chart", "Chart", S.SOURCE_CHART))
    else:
        out.append(S.chart_section(chart, symbol, tf))
        if (r := S.chart_reading(chart, tf)) is not None:
            readings.append(r)
        for extra in [t for t in dict.fromkeys(also) if t != tf][:2]:
            more = await _safe(session, f"chart {extra}", _chart(session, user, symbol, extra))
            if isinstance(more, dict):
                sec = S.chart_section(more, symbol, extra)
                out.append({**sec, "key": f"chart-{extra}", "title": f"Chart {extra}"})
                if (r := S.chart_reading(more, extra)) is not None:
                    readings.append(r)
    amw = await _safe(session, "amw", _amw(session, user, symbol, tf, now))
    if amw == "off":
        out.append(S.off("amw", "AMW A1", S.SOURCE_AMW))
    elif not isinstance(amw, dict):
        out.append(S.na("amw", "AMW A1", S.SOURCE_AMW, "The AMW A1 reading is not available right now."))
    else:
        close = chart.get("close") if isinstance(chart, dict) else None
        out.append(S.amw_section(amw, symbol, tf, float(close) if isinstance(close, (int, float)) else None))
        if (r := S.amw_reading(amw, tf)) is not None:
            readings.append(r)
    if oi == "off":
        out.append(S.off("oi", "OI", S.SOURCE_OI))
    elif not isinstance(oi, dict):
        out.append(S.na("oi", "OI", S.SOURCE_OI))
    else:
        out.append(S.oi_section(oi, expiry))
        if (r := S.oi_reading(oi)) is not None:
            readings.append(r)
    structures = await _safe(session, "option structures", _structures(session, user, symbol, now))
    if isinstance(structures, dict):
        out.append(structures)
    elif structures == "na":
        out.append(S.na("option_structures", "Option structures", "Vision reading + option chain (your settings)"))
    if isinstance(positions, list):
        out.append(S.positions_section(positions, symbol, read_at))
        if (r := S.positions_reading(positions, symbol, read_at)) is not None:
            readings.append(r)
    else:
        out.append(S.na("positions", "My positions", S.SOURCE_POSITIONS))
    if isinstance(signals, list):
        out.append(S.signals_section(signals, symbol, read_at))
        if (r := S.signals_reading(signals, symbol)) is not None:
            readings.append(r)
    else:
        out.append(S.na("signals", "My signals", S.SOURCE_SIGNALS))
    order_rows = orders if isinstance(orders, list) else []
    out.append(S.orders_section(order_rows, symbol, read_at) if isinstance(orders, list)
               else S.na("orders", "My orders", S.SOURCE_ORDERS))
    broker_row = broker if isinstance(broker, dict) else None
    out.append(S.broker_section(broker_row) if broker_row is not None else S.na("broker", "Broker", S.SOURCE_BROKER))

    out.append(S.risk_section(kill, guard if isinstance(guard, dict) else None, symbol, read_at) if isinstance(kill, dict)
               else S.na("risk", "Risk", S.SOURCE_RISK))
    out.append(S.events_section(events, symbol, read_at) if isinstance(events, list) else S.na("events", "Events", S.SOURCE_EVENTS))

    body: dict[str, Any] = {"symbol": symbol, "expiry": expiry, "tf": tf, "as_of": read_at,
                            "sections": [s for s in out if s["status"] != "off"], "readings": readings,
                            "needs_you": S.needs_you(order_rows, broker_row, symbol, kill=kill if isinstance(kill, dict) else None,
                                                     positions=positions if isinstance(positions, list) else [],
                                                     today=now.astimezone(IST).date().isoformat()),
                            "glance": R.glance(readings, symbol),
                            "note": "Information only: what AiAlgoDesk's readings show, never a recommendation. The decision is yours."}
    if chart == "busy":
        body["retry_after"] = RETRY_AFTER_SECONDS
    body["fingerprint"] = fingerprint(body)
    return body
