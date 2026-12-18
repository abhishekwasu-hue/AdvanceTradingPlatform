"""BSK-FAST (owner 18 Dec: "the trigger should execute in milliseconds"): a basket's index trigger is judged on every
tick of its index as the tick arrives in the worker, not on the next one-second tick pass.

* `on_tick` is a listener on every stream of the worker's data hub (`hub.DataHub.attach`). It only notes that a watched
  index ticked and wakes `fast_loop` - nothing slow ever runs inside the stream.
* `fast_loop` wakes at once, runs `trigger_plans.run(..., only_ltp=True)` for each organisation whose index ticked (the
  same rule, the same one-winner ARMED -> TRIGGERED move, the same basket Place path and checks), and logs the time from
  the tick's arrival to the end of the pass in milliseconds. Ticks that arrive during a pass are judged right after it.
* The watched indices are read again every `REFRESH_SECONDS`, so a trigger armed a moment ago is watched within that.
* Nothing here can stop the worker: every pass catches its own error and the one-second tick pass and the worker cycle
  still judge every plan as before (they stay the safety net). While new entries are paused (the replica lock), nothing
  fires here either.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

logger = logging.getLogger(__name__)

REFRESH_SECONDS = 2.0                               # how often the watched indices are read again (operational)

_watched: dict[str, set[int]] = {}                  # "EXCH:SYMBOL" -> organisations with an armed index trigger on it
_pending: dict[int, float] = {}                     # organisation -> monotonic time of its first unjudged tick
_wake: asyncio.Event | None = None
_loop: asyncio.AbstractEventLoop | None = None
last_ms: dict[int, float] = {}                      # organisation -> the last pass's tick-to-judged time (ms)


def _key(exchange: str, symbol: str) -> str:
    return f"{exchange.strip().upper()}:{symbol.strip().upper()}"


def set_watched(pairs: dict[str, set[int]]) -> None:
    global _watched
    _watched = {k: set(v) for k, v in pairs.items()}


def on_tick(tick: Any) -> None:
    """The hub streams' listener: a tick of a watched index marks its organisations and wakes the fast loop."""
    try:
        tenants = _watched.get(_key(tick.exchange, tick.symbol))
        if not tenants:
            return
        now = time.monotonic()
        for t in tenants:
            _pending.setdefault(t, now)
        if _wake is None or _loop is None:
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is _loop:
            _wake.set()                             # the stream runs in the worker's loop: wake at once
        elif _loop.is_running():
            _loop.call_soon_threadsafe(_wake.set)
    except Exception:  # noqa: BLE001 - a listener never breaks the stream
        logger.exception("BSK-FAST: tick listener failed")


async def refresh(session: Any) -> dict[str, set[int]]:
    """Every armed index trigger's index -> its organisations (one query for all organisations)."""
    from app.db.models import TriggerPlanRecord
    from app.execution import trigger_plans as tp
    rows = (await session.execute(select(TriggerPlanRecord.tenant_id, TriggerPlanRecord.watch_symbol, TriggerPlanRecord.watch_exchange,
                                         TriggerPlanRecord.condition_json)
                                  .where(TriggerPlanRecord.status == tp.ARMED))).all()
    out: dict[str, set[int]] = {}
    for tenant_id, symbol, exchange, cond in rows:
        if any(f'"{k}"' in (cond or "") for k in tp.LTP_KINDS):
            out.setdefault(_key(exchange or "NSE", symbol or ""), set()).add(int(tenant_id))
    return out


async def judge(session_factory: Callable[[], Any], tenant_id: int, since: float) -> None:
    """One fast pass for one organisation: its armed index triggers on its live ticks now."""
    from app.execution import trigger_engine, trigger_plans
    from app.market_data import hub
    if await trigger_engine.entries_paused():
        return
    async with session_factory() as session:
        report = await trigger_plans.run(session, tenant_id, _no_rest, now=datetime.now(UTC),
                                         ticks=hub.tenant_live_ticks(tenant_id), only_ltp=True)
    ms = (time.monotonic() - since) * 1000.0
    last_ms[tenant_id] = ms
    if report.get("triggered"):
        logger.info("BSK-FAST: organisation %s - %s trigger(s) fired %.0f ms after the tick arrived", tenant_id, report["triggered"], ms)


async def _no_rest(symbol: str, exchange: str = "NSE") -> float:
    raise LookupError("an index trigger fires on live ticks only")


async def fast_loop(session_factory: Callable[[], Any], stop: asyncio.Event) -> None:
    """The worker's background fast pass (wakes on a watched tick; refreshes the watch list every REFRESH_SECONDS)."""
    global _wake, _loop
    _wake, _loop = asyncio.Event(), asyncio.get_running_loop()
    next_refresh = 0.0
    while not stop.is_set():
        try:
            if time.monotonic() >= next_refresh:
                async with session_factory() as session:
                    set_watched(await refresh(session))
                next_refresh = time.monotonic() + REFRESH_SECONDS
            try:
                await asyncio.wait_for(_wake.wait(), timeout=REFRESH_SECONDS)
            except TimeoutError:
                continue
            _wake.clear()
            due = dict(_pending)
            _pending.clear()
            for tenant_id, since in due.items():
                try:
                    await judge(session_factory, tenant_id, since)
                except Exception:  # noqa: BLE001 - one organisation never stops the others; the tick pass still runs
                    logger.exception("BSK-FAST: organisation %s pass failed", tenant_id)
        except Exception:  # noqa: BLE001 - the loop survives anything
            logger.exception("BSK-FAST: fast loop error")
            await asyncio.sleep(0.5)
