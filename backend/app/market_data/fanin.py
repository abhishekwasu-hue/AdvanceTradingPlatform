"""BT1: per-user broker-session fan-in for the bring-your-own-broker data tier (beta spec §2 Tier A, §4a).

One user's live data comes through that user's own broker session and is shown to that user only. This module holds
what such a session carries:

* `SessionRef` - which session: the broker credential row the user linked themselves (`user_id` on the row), inside
  their tenant. Its `namespace` keys every cache entry the session writes (ticks, candles, its symbol set), so nothing
  fetched under one user's entitlement is readable through another user's keys.
* `SessionSymbols` - the session's symbol set: demands with a priority (open positions > open charts > watchlist >
  screener universe) and when they were first / last wanted. The API process registers what the user opens; the worker
  registers the user's open positions. In-process, mirrored to Redis so both processes plan from the same set (Redis is
  optional: without it each process plans from what it saw itself).
* `plan_symbols` - the set trimmed to the session's cap by priority, then by how long a symbol has been held (the latest
  scan for the screener universe), with
  graceful degradation: fewer symbols (the rest are served as EOD) and a slower refresh hint when the set is large.
* `UserSessionFanIn` - the worker side: after the user's daily broker login (a usable token at a confirmed broker) one
  live session per user credential, a websocket stream into the session's own tick cache when streaming is enabled
  (`STREAMING_QUOTES_ENABLED`; otherwise REST through the same session), torn down at day end (market closed, token
  no longer usable, or a new IST day). Reuses the Phase S `TickStream`; a per-user stream never feeds the
  platform-wide tick listeners (the lake recorder), so per-user data is never pooled.

Nothing here runs unless the `byob_data_tier` flag is on. Nothing here places or changes an order.
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import IntEnum
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from app.cache.client import cache_get, cache_set
from app.core import config
from app.market_data.calendar import IST
from app.market_data.data_terms import confirmed_brokers, terms_for
from app.market_data.stream import TickCache, TickStream, stream_for

logger = logging.getLogger(__name__)

FLAG = "byob_data_tier"

REGISTRY_TTL_SECONDS = 3600
# Refresh hint (seconds between polls of the user's charts / quotes): normal, busy (over half the cap), over the cap.
POLL_SECONDS = (5, 10, 15)

SymbolKey = Tuple[str, str]   # (symbol, exchange)


class Priority(IntEnum):
    """Lower wins a slot first."""
    POSITION = 1
    CHART = 2
    WATCHLIST = 3
    SCREENER = 4


# Demands the UI re-asserts while the page is open (a chart polls its last price every few seconds); they lapse when
# the page is closed. Positions and the screener universe are replaced wholesale by the worker instead.
IDLE_SECONDS = {int(Priority.CHART): 600, int(Priority.WATCHLIST): 1800, int(Priority.SCREENER): 900}


@dataclass(frozen=True)
class SessionRef:
    """A user's own broker session: the credential row they linked (tenant-scoped, attributed to them)."""
    user_id: int
    tenant_id: int
    credential_id: int
    broker: str
    account_label: str

    @property
    def namespace(self) -> str:
        return f"u{self.user_id}.c{self.credential_id}"

    @classmethod
    def of(cls, record: Any) -> "SessionRef":
        return cls(user_id=int(record.user_id), tenant_id=int(record.tenant_id), credential_id=int(record.id),
                   broker=str(record.broker_name), account_label=str(record.account_label or "primary"))


def session_cap(broker: str) -> int:
    """The AiAlgoDesk per-session budget, lowered to the broker's per-connection cap when one is recorded (never raised)."""
    cap = config.BYOB_SESSION_SYMBOL_CAP
    broker_cap = terms_for(broker).symbol_cap
    return min(cap, broker_cap) if broker_cap else cap


def _key(symbol: str, exchange: str) -> str:
    return f"{(exchange or 'NSE').strip().upper()}:{(symbol or '').strip().upper()}"


def _split(key: str) -> SymbolKey:
    exchange, _, symbol = key.partition(":")
    return symbol, exchange


@dataclass(frozen=True)
class Plan:
    cap: int
    kept: Tuple[SymbolKey, ...]
    dropped: Tuple[SymbolKey, ...]

    @property
    def demand(self) -> int:
        return len(self.kept) + len(self.dropped)

    @property
    def degraded(self) -> bool:
        return bool(self.dropped)

    @property
    def poll_seconds(self) -> int:
        if self.dropped:
            return POLL_SECONDS[2]
        return POLL_SECONDS[0] if len(self.kept) * 2 <= self.cap else POLL_SECONDS[1]

    def keeps(self, symbol: str, exchange: str) -> bool:
        return (symbol.strip().upper(), exchange.strip().upper()) in self.kept

    def as_dict(self) -> dict:
        return {"cap": self.cap, "symbols": len(self.kept), "dropped": len(self.dropped), "degraded": self.degraded,
                "poll_seconds": self.poll_seconds}


# "EXCH:SYMBOL" -> [priority, last_seen, first_seen, held_seen] (epoch seconds). held_seen is the last time a demand AT
# that priority was made: a weaker demand (a watchlist stream re-asserting the symbol) refreshes last_seen but not
# held_seen, so an old chart / chain demand lapses after its own idle time and the symbol drops to the weaker priority
# (owner 25 Oct: watchlist symbols registered at CHART before #545 kept their chart slots forever). Older rows without
# held_seen read it as last_seen.
Entries = Dict[str, List[float]]


def _rank(item: Tuple[str, List[float]]) -> Tuple[int, float, str]:
    key, (priority, last_seen, first_seen) = item[0], item[1][:3]
    if int(priority) == int(Priority.SCREENER):
        return int(priority), -float(last_seen), key   # a new scan replaces the previous scan's symbols
    return int(priority), float(first_seen), key       # a held position / chart / watchlist symbol keeps its slot


def plan_symbols(entries: Entries, cap: int) -> Plan:
    """Keep the `cap` most important symbols: lowest priority number first. Within positions, charts and the watchlist
    the longest held wins - a symbol already in the session keeps its slot (no flapping between two charts) and a new
    one waits until a slot lapses or frees up; within the screener universe the most recent scan wins."""
    ordered = sorted(entries.items(), key=_rank)
    kept = tuple(_split(k) for k, _ in ordered[:max(0, cap)])
    dropped = tuple(_split(k) for k, _ in ordered[max(0, cap):])
    return Plan(cap=cap, kept=kept, dropped=dropped)


def _prune(entries: Entries, now: datetime) -> Entries:
    ts = now.timestamp()
    out: Entries = {}
    for key, value in entries.items():
        priority, seen, first = int(value[0]), float(value[1]), float(value[2])
        held = float(value[3]) if len(value) > 3 else seen
        idle = IDLE_SECONDS.get(priority)
        if idle is not None and ts - seen > idle:
            continue
        out[key] = [priority, seen, first, held]
    return out


def _upsert(entries: Entries, key: str, priority: int, now: datetime) -> None:
    ts = now.timestamp()
    current = entries.get(key)
    if current is None:
        entries[key] = [priority, ts, ts, ts]
        return
    held_priority, first = int(current[0]), float(current[2])
    held = float(current[3]) if len(current) > 3 else float(current[1])
    idle = IDLE_SECONDS.get(held_priority)
    if priority <= held_priority:                                   # the same or a stronger demand: (re)asserts it
        entries[key] = [priority, ts, first, ts]
    elif idle is not None and ts - held > idle:                     # the stronger demand lapsed: the weaker one stands
        entries[key] = [priority, ts, first, ts]
    else:                                                           # the stronger demand still holds
        entries[key] = [held_priority, ts, first, held]


class SessionSymbols:
    """Each session's symbol set, keyed by `SessionRef.namespace`. Process-local plus a Redis mirror."""

    def __init__(self) -> None:
        self._local: Dict[str, Entries] = {}

    @staticmethod
    def _redis_key(namespace: str) -> str:
        return f"md:byob:{namespace}:symbols"

    async def load(self, namespace: str) -> Entries:
        raw = await cache_get(self._redis_key(namespace))
        if raw:
            try:
                data = json.loads(raw)
                entries = {str(k): [int(v[0]), float(v[1]), float(v[2] if len(v) > 2 else v[1]),
                                    float(v[3] if len(v) > 3 else v[1])] for k, v in data.items()}
                self._local[namespace] = entries
                return dict(entries)
            except (ValueError, TypeError, IndexError, AttributeError):
                logger.warning("Discarding an unreadable symbol set for session %s", namespace)
        return dict(self._local.get(namespace, {}))

    async def _save(self, namespace: str, entries: Entries) -> None:
        self._local[namespace] = entries
        await cache_set(self._redis_key(namespace), json.dumps(entries), REGISTRY_TTL_SECONDS)

    async def admit(self, namespace: str, symbol: str, exchange: str, priority: Priority, cap: int, now: datetime, *,
                    register: bool = True) -> Tuple[bool, Plan]:
        """Is the symbol inside the session's budget? With `register` the demand is recorded (and refreshed); without,
        the answer is what it would be if it were (a badge lookup must not take a slot)."""
        entries = _prune(await self.load(namespace), now)
        _upsert(entries, _key(symbol, exchange), int(priority), now)
        plan = plan_symbols(entries, cap)
        if register:
            await self._save(namespace, entries)
        return plan.keeps(symbol, exchange), plan

    async def admit_many(self, namespace: str, symbols: Sequence[SymbolKey], priority: Priority, cap: int, now: datetime, *,
                         register: bool = True) -> List[Tuple[bool, Plan]]:
        """`admit` for each (symbol, exchange) in order, with one read and at most one write of the session's set (LD-7:
        a five-symbol screen read and wrote it five times each, one after the other). The answers are `admit`'s called
        in turn: with `register` each symbol's demand counts for the symbols after it; without, each is answered on its
        own and nothing is written."""
        base = _prune(await self.load(namespace), now)
        out: List[Tuple[bool, Plan]] = []
        for symbol, exchange in symbols:
            entries = base if register else dict(base)       # _upsert assigns new lists: a shallow copy keeps base as read
            _upsert(entries, _key(symbol, exchange), int(priority), now)
            plan = plan_symbols(entries, cap)
            out.append((plan.keeps(symbol, exchange), plan))
        if register and out:
            await self._save(namespace, base)
        return out

    async def replace(self, namespace: str, priority: Priority, symbols: Iterable[SymbolKey], now: datetime) -> None:
        """Make the session's demands at `priority` exactly `symbols` (the worker's positions / screener universe)."""
        entries = _prune(await self.load(namespace), now)
        previous = {k: v for k, v in entries.items() if int(v[0]) == int(priority)}
        entries = {k: v for k, v in entries.items() if int(v[0]) != int(priority)}
        for symbol, exchange in symbols:
            key = _key(symbol, exchange)
            if key in previous and key not in entries:
                entries[key] = [int(priority), now.timestamp(), float(previous[key][2]), now.timestamp()]   # keeps its place
            else:
                _upsert(entries, key, int(priority), now)
        await self._save(namespace, entries)

    async def plan(self, namespace: str, cap: int, now: datetime) -> Plan:
        return plan_symbols(_prune(await self.load(namespace), now), cap)

    async def clear(self, namespace: str) -> None:
        self._local.pop(namespace, None)
        await cache_set(self._redis_key(namespace), "{}", 1)


session_symbols = SessionSymbols()


# --- the worker side: one live session per user credential --------------------------------------------------------------

@dataclass
class LiveSession:
    ref: SessionRef
    cache: TickCache
    opened_day: date
    stream: Optional[TickStream] = None
    task: Optional["asyncio.Task[None]"] = None
    plan: Optional[Plan] = None
    last_error: Optional[str] = None
    hub: bool = False            # TM Part 1: this session is a data-hub connection (flag `data_hub`)
    fingerprint: str = ""        # the credential's login fingerprint when it was opened (hub: a renewed login reopens)
    record: Any = None           # STREAM-ALERT: the credential row it was opened from (a stalled stream is reopened with it)

    def status(self) -> dict:
        out: Dict[str, Any] = {"user_id": self.ref.user_id, "broker": self.ref.broker, "account_label": self.ref.account_label,
                               "opened_day": self.opened_day.isoformat(), "streaming": self.stream is not None, "last_error": self.last_error}
        if self.plan is not None:
            out.update(self.plan.as_dict())
        if self.stream is not None:
            out["connected"] = self.stream.connected
            out["ticks"] = self.stream.ticks
        return out


@dataclass
class FanInReport:
    opened: int = 0
    closed: int = 0
    active: int = 0
    errors: List[str] = field(default_factory=list)


async def eligible_sessions(db: Any, now: datetime) -> Dict[str, Any]:
    """namespace -> credential row for every user session the worker keeps open while NSE is open: a credential at a
    broker whose data terms are confirmed, with a usable token, in a tenant the `byob_data_tier` flag is on for. The
    worker's `sync` opens exactly these; the public status page (Z10-e) counts them."""
    from sqlalchemy import select

    from app.brokers.token_lifecycle import token_is_usable
    from app.db.models import BrokerCredentialRecord
    from app.platform.controls import feature_flags

    flag = (await feature_flags(db)).get(FLAG) or {}
    if not (flag.get("on") or flag.get("tenants")):
        return {}
    allowed_tenants = set(flag.get("tenants") or [])
    rows = await db.scalars(select(BrokerCredentialRecord).where(BrokerCredentialRecord.broker_name.in_(sorted(confirmed_brokers()))))
    wanted: Dict[str, Any] = {}
    for record in rows:
        if not (flag.get("on") or record.tenant_id in allowed_tenants):
            continue
        if token_is_usable(record, now):
            wanted[SessionRef.of(record).namespace] = record
    return wanted


class UserSessionFanIn:
    """The worker's per-user sessions (bring your own broker). `sync` is called once per worker cycle."""

    def __init__(self, *, symbols: Optional[SessionSymbols] = None, stream_factory: Callable[[Any], Optional[TickStream]] = stream_for,
                 adapter_factory: Optional[Callable[[Any], Any]] = None, streaming: Optional[bool] = None, hub: Any = None) -> None:
        self.symbols = symbols or session_symbols
        self.stream_factory = stream_factory
        self.adapter_factory = adapter_factory
        self.streaming = config.STREAMING_QUOTES_ENABLED if streaming is None else streaming
        self._sessions: Dict[str, LiveSession] = {}
        # TM Part 1: the data hub (app/market_data/hub.py) and the organisations its flag is on for (read once per sync).
        self.hub = hub
        self._hub_all = False
        self._hub_tenants: set = set()

    def _hub_for(self, tenant_id: int) -> bool:
        return self.hub is not None and (self._hub_all or tenant_id in self._hub_tenants)

    @property
    def sessions(self) -> Dict[str, LiveSession]:
        return dict(self._sessions)

    def _adapter(self, record: Any) -> Any:
        if self.adapter_factory is not None:
            return self.adapter_factory(record)
        from app.brokers.token_lifecycle import build_adapter
        return build_adapter(record)

    async def open(self, record: Any, now: datetime) -> LiveSession:
        """A live session for this user credential (after their daily login). Replaces one already open."""
        ref = SessionRef.of(record)
        await self.close(ref.namespace, keep_symbols=self._hub_for(ref.tenant_id))
        live = LiveSession(ref=ref, cache=TickCache(namespace=ref.namespace), opened_day=now.astimezone(IST).date(), record=record)
        if self._hub_for(ref.tenant_id):
            # TM Part 1: a hub connection always streams (where the broker has a stream) into its own keys, tells the hub
            # its state, and stops retrying a token the broker refused.
            from app.market_data import hub as data_hub
            live.hub = True
            live.fingerprint = data_hub.record_fingerprint(record)
            stream = self.stream_factory(self._adapter(record))
            if stream is not None:
                live.cache = self.hub.attach(stream, ref.namespace, ref.broker, ref.account_label, tenant_id=ref.tenant_id)
                live.stream = stream
                live.task = asyncio.create_task(stream.run(), name=f"hub-stream:{ref.namespace}")
            else:
                await data_hub.publish_status(data_hub.HubStatus(namespace=ref.namespace, broker=ref.broker, state=data_hub.HubState.POLLING.value,
                                                                 since=now.isoformat(), account_label=ref.account_label))
        elif self.streaming:
            stream = self.stream_factory(self._adapter(record))
            if stream is not None:
                stream.cache = live.cache            # this session's own keys, never the shared worker cache
                stream.notify_listeners = False      # never pooled into the lake or any platform-wide consumer
                from app.execution import trigger_fast  # BSK-FAST: a user's own session tick also wakes the trigger check
                listeners = getattr(stream, "listeners", None)
                if isinstance(listeners, list) and trigger_fast.on_tick not in listeners:
                    listeners.append(trigger_fast.on_tick)
                live.stream = stream
                live.task = asyncio.create_task(stream.run(), name=f"byob-stream:{ref.namespace}")
        self._sessions[ref.namespace] = live
        logger.info("BYOB session opened for user %s (%s/%s, streaming=%s)", ref.user_id, ref.broker, ref.account_label, live.stream is not None)
        return live

    async def reopen(self, namespace: str, now: datetime) -> bool:
        """STREAM-ALERT: drop a hub session's stream that stalled or ended and open it again at once with the same login
        (its symbols are kept and subscribed again). Never for a login the broker refused (that waits for a renewal)."""
        live = self._sessions.get(namespace)
        if live is None or live.record is None or not live.hub or (live.stream is not None and live.stream.auth_failed):
            return False
        await self.open(live.record, now)
        await self.refresh(namespace, now)
        return True

    async def close(self, namespace: str, *, keep_symbols: bool = False) -> bool:
        """Close one session. `keep_symbols` (TM Part 1: a login to renew, a reopen) keeps the session's symbol set, so
        the stream opened after the renewal subscribes every symbol again without each page asking anew."""
        live = self._sessions.pop(namespace, None)
        if live is None:
            return False
        if live.stream is not None:
            live.stream.stop()
        if live.task is not None:
            live.task.cancel()
            try:
                await live.task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001 - a stream's own error is not the teardown's
                pass
        live.cache.clear()
        if not keep_symbols:
            await self.symbols.clear(namespace)
        return True

    async def close_all(self) -> int:
        closed = 0
        for namespace in list(self._sessions):
            closed += int(await self.close(namespace))
        return closed

    async def refresh(self, namespace: str, now: datetime) -> Optional[Plan]:
        """Re-plan the session's symbol set and point its stream at exactly the kept symbols."""
        live = self._sessions.get(namespace)
        if live is None:
            return None
        live.plan = await self.symbols.plan(namespace, session_cap(live.ref.broker), now)
        if live.stream is not None and not (live.hub and live.stream.auth_failed):
            await live.stream.set_symbols(live.plan.kept)
        if live.hub:
            await self._hub_status(live, now)
        return live.plan

    async def _hub_status(self, live: LiveSession, now: datetime) -> None:
        from app.market_data import hub as data_hub
        from app.market_data.stream_alert import status_reason
        reason = None
        if live.stream is None:
            state, reconnects, subscribed, retry = data_hub.HubState.POLLING.value, 0, len(live.plan.kept) if live.plan else 0, None
        else:
            stream = live.stream
            state, reconnects, subscribed, retry = stream.state, stream.reconnects, stream.subscribed, stream.next_retry_seconds
            reason = status_reason(stream, now)
            flush = getattr(live.cache, "flush", None)
            if flush is not None:
                await flush()
        await data_hub.publish_status(data_hub.HubStatus(namespace=live.ref.namespace, broker=live.ref.broker, state=state, since=now.isoformat(),
                                                         reconnects=reconnects, subscribed=subscribed, retry_seconds=retry,
                                                         account_label=live.ref.account_label, reason=reason))

    async def _hub_renewals(self, db: Any, wanted: Dict[str, Any], now: datetime) -> None:
        """TM Part 1: a hub session whose login the broker ended. Its stream stops (no retry storm), the hub queues ONE
        renew prompt, and its symbols are kept; when the login is renewed (a new fingerprint) the session is opened
        again and every symbol is subscribed again."""
        from sqlalchemy import select

        from app.brokers.token_lifecycle import token_is_usable
        from app.db.models import BrokerCredentialRecord
        from app.market_data import hub as data_hub

        hub_sessions = {ns: live for ns, live in self._sessions.items() if live.hub}
        gone = [live for ns, live in hub_sessions.items() if ns not in wanted]
        records: Dict[int, Any] = {}
        if gone:
            ids = sorted({live.ref.credential_id for live in gone})
            records = {r.id: r for r in await db.scalars(select(BrokerCredentialRecord).where(BrokerCredentialRecord.id.in_(ids)))}
        for live in gone:
            record = records.get(live.ref.credential_id)
            if record is not None and not token_is_usable(record, now):
                ns = live.ref.namespace
                self.hub.need_renew(ns, live.ref.tenant_id, live.ref.user_id, live.ref.broker, data_hub.record_fingerprint(record))
                await self.close(ns, keep_symbols=True)
                await data_hub.publish_status(data_hub.HubStatus(namespace=ns, broker=live.ref.broker, state=data_hub.HubState.RENEW_NEEDED.value,
                                                                 since=now.isoformat(), account_label=live.ref.account_label))
        for ns, live in hub_sessions.items():
            record = wanted.get(ns)
            if record is None or live.stream is None or not live.stream.auth_failed:
                continue
            fingerprint = data_hub.record_fingerprint(record)
            if fingerprint != live.fingerprint:
                self.hub.renewed(ns)
                await self.close(ns, keep_symbols=True)      # reopened below with the renewed login
            else:
                self.hub.need_renew(ns, live.ref.tenant_id, live.ref.user_id, live.ref.broker, fingerprint)

    async def sync(self, db: Any, now: datetime, *, market_open: bool) -> FanInReport:
        """Open a session for every user credential at a confirmed broker with a usable token (tenants with the flag
        on), close the rest; then refresh each session's positions and plan. Market closed = day end: all closed."""
        from sqlalchemy import select

        from app.db.models import TradeRecord
        from app.trading.position_monitor import trade_venues, underlying_exchange

        report = FanInReport()
        if self.hub is not None:
            from app.market_data import hub as data_hub
            self._hub_all, self._hub_tenants = await data_hub.hub_tenants(db)
        wanted = await eligible_sessions(db, now) if market_open else {}
        if market_open and self.hub is not None and (self._hub_all or self._hub_tenants):
            await self._hub_renewals(db, wanted, now)
        if not wanted:
            report.closed = await self.close_all()
            return report
        today = now.astimezone(IST).date()
        for namespace, live in list(self._sessions.items()):
            if namespace not in wanted or live.opened_day != today:
                report.closed += int(await self.close(namespace))
        # LD-7: every session's open positions from one select per cycle, not one per user (500 users = 500 selects every
        # cycle). The rows are grouped by (organisation, user) below, so each session still gets only its own user's
        # positions (BT1b); a credential without a user matches the rows without one, as `user_id == None` did.
        owners = {(record.tenant_id, record.user_id) for record in wanted.values()}
        by_owner: Dict[Tuple[Any, Any], List[Any]] = {}
        venues: Dict[int, str] = {}
        positions_error: Optional[str] = None
        try:
            for trade in await db.scalars(select(TradeRecord).where(
                    TradeRecord.exit_time.is_(None), TradeRecord.tenant_id.in_(sorted({tenant for tenant, _ in owners})))):
                if (trade.tenant_id, trade.user_id) in owners:
                    by_owner.setdefault((trade.tenant_id, trade.user_id), []).append(trade)
            # BK2-8: a legacy row follows its deployment's venue
            venues = await trade_venues(db, [trade for rows in by_owner.values() for trade in rows])
        except Exception as exc:  # noqa: BLE001 - reported for every session below; the sessions still open
            positions_error = f"open positions not read: {exc}"
        for namespace, record in wanted.items():
            try:
                if namespace not in self._sessions:
                    await self.open(record, now)
                    report.opened += 1
                if positions_error is not None:
                    raise RuntimeError(positions_error)
                positions: set = set()
                open_rows = by_owner.get((record.tenant_id, record.user_id), [])
                for trade in open_rows:
                    positions.add((trade.symbol, venues[trade.id]))
                    if trade.underlying_symbol:
                        positions.add((trade.underlying_symbol, underlying_exchange(trade.underlying_symbol)))
                try:
                    # BSK-FEED: his armed index triggers stream through his own session too (with byob the organisation
                    # has no stream of its own, so without this the trigger index never ticks and the trigger only waits)
                    from app.execution import trigger_plans
                    positions |= await trigger_plans.watched_symbols(db, record.tenant_id, record.user_id)
                except Exception as exc:  # noqa: BLE001 - positions still stream; the trigger waits as before
                    logger.warning("BYOB session %s: trigger symbols not read: %s", namespace, exc)
                await self.symbols.replace(namespace, Priority.POSITION, sorted(positions), now)
                await self.refresh(namespace, now)
            except Exception as exc:  # noqa: BLE001 - one user's session must never stop another's (or the worker)
                failed = self._sessions.get(namespace)
                if failed is not None:
                    failed.last_error = str(exc)[:200]
                report.errors.append(f"byob session {namespace}: {exc}")
                logger.warning("BYOB session %s failed: %s", namespace, exc)
        report.active = len(self._sessions)
        return report

    def status(self) -> Dict[str, dict]:
        return {ns: live.status() for ns, live in self._sessions.items()}
