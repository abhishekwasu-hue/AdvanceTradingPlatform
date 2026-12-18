"""STREAM-ALERT (owner order, 14 Dec): when a live price stream drops, its owner hears it at once, with the reason, and the
stream is retried on its own.

Owner text: "when the owner's live stream drops (0 ticks during market hours, a resolve error, an expired broker token),
alert him at once on Telegram and in the app with the reason, retry automatically, and show the stream state in the top
bar."

Once per worker cycle, while NSE is open (`market_open`, the worker's own market calendar - no clock rule here), every
data-hub connection of every organisation is checked - the organisation's own stream (`org.t<id>`, byob off) and each
user's own session streaming through the fan-in (`u<user>.c<credential>`, byob on). A connection is DOWN when:

* (a) `stalled`      - it is connected with symbols subscribed but no price came for `STREAM_STALL_SECONDS`;
* (b) a symbol could not be resolved at the broker (`TickStream.unresolved`): that symbol stays on the REST price check;
* (c) `login`        - the broker refused the login (the stream stopped, `stop_on_auth_error`) or there is no usable session
                       (the hub published `renew_needed`);
* (d) `reconnecting` - it has been connecting / reconnecting for the same time, or `ended` - its task ended.

Alerts: ONE per distinct drop (not one per cycle) - in the app (`NotificationType.LIVE_STREAM`) and on Telegram (a user's
own session: his alone, on his own Telegram chat; the organisation's own stream: the organisation's channels) - and ONE
"Live prices are back" once the stream is live with prices again. An unresolved symbol is alerted once per symbol (the
stream itself is still live, so there is no "back" message for it). The state is kept in the process and in Redis
(`md:hub:<namespace>:alert`), so a worker restart does not repeat an alert; it is forgotten while the market is closed.

Retry: a stalled or ended stream is dropped and opened again at once (a user's session: `UserSessionFanIn.reopen`; the
organisation's: dropped here, opened again by `DataHub.ensure_org` on the next cycle), with a growing wait between
reopens while it stays down (`REOPEN_BACKOFF_SECONDS`). A refused login is never retried in a loop (the stream's own
`stop_on_auth_error`): the alert says "log in again". A connection that is reconnecting keeps the stream's own backoff.

Nothing here places, changes or blocks an order; every decision and exit keeps its REST price when a stream is down.
"""
from __future__ import annotations

import html
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.cache.client import cache_get, cache_set
from app.core import config

logger = logging.getLogger(__name__)

LOGIN = "login"
STALLED = "stalled"
RECONNECTING = "reconnecting"
ENDED = "ended"
RETRIED = (STALLED, ENDED)
# Owner review of #1335 (Q1): ONE alert for an ended login - this exact text, opening the Broker page (in the app, on a
# phone and in Telegram). It replaces the worker's old "<broker> session expired" notice for a credential that streams.
LOGIN_TEXT = "Live prices stopped - broker login expired - Log in again"
BROKER_PATH = "/broker"

STATE_TTL_SECONDS = 12 * 3600
REOPEN_BACKOFF_SECONDS = (0, 60, 120, 300, 600)   # the wait before the 1st, 2nd, ... reopen of a connection still down


def stall_seconds() -> int:
    return int(config.STREAM_STALL_SECONDS)


def _age(now: datetime, then: datetime | None) -> float | None:
    if then is None:
        return None
    if then.tzinfo is None:
        then = then.replace(tzinfo=UTC)
    return (now - then).total_seconds()


def is_stalled(stream: Any, now: datetime, threshold: float | None = None) -> bool:
    """Connected with symbols subscribed, and no price for `threshold` seconds since the later of its last tick and the
    moment the socket went live. Pure."""
    if stream is None or getattr(stream, "state", None) != "live" or int(getattr(stream, "subscribed", 0) or 0) <= 0:
        return False
    marks = [t for t in (getattr(stream, "last_tick_at", None), getattr(stream, "live_since", None)) if t is not None]
    if not marks:
        return False
    age = _age(now, max(marks))
    return age is not None and age >= (stall_seconds() if threshold is None else threshold)


def status_reason(stream: Any, now: datetime) -> str | None:
    """The `reason` the hub status carries for the browser: "stalled" or None."""
    return STALLED if is_stalled(stream, now) else None


def stream_reason(stream: Any, task: Any, now: datetime, threshold: float | None = None) -> str | None:
    """Why this stream is down (`login`, `ended`, `reconnecting`, `stalled`), or None. Pure."""
    limit = stall_seconds() if threshold is None else threshold
    if getattr(stream, "auth_failed", False) or getattr(stream, "state", None) == "renew_needed":
        return LOGIN
    if task is not None and task.done():
        return ENDED
    if getattr(stream, "state", None) in ("reconnecting", "connecting"):
        age = _age(now, getattr(stream, "state_since", None))
        if age is not None and age >= limit:
            return RECONNECTING
        return None
    if is_stalled(stream, now, limit):
        return STALLED
    return None


def is_healthy(stream: Any, now: datetime, threshold: float | None = None) -> bool:
    """Live with prices: connected, and (nothing subscribed, or a price came on THIS socket within the limit). Pure."""
    if stream is None:
        return True          # a broker without a stream: prices by REST by design, nothing to wait for
    if getattr(stream, "state", None) != "live" or getattr(stream, "auth_failed", False):
        return False
    if int(getattr(stream, "subscribed", 0) or 0) <= 0:
        return True
    last, since = getattr(stream, "last_tick_at", None), getattr(stream, "live_since", None)
    if last is None or (since is not None and last < since):
        return False
    age = _age(now, last)
    return age is not None and age < (stall_seconds() if threshold is None else threshold)


@dataclass
class Watched:
    """One connection as the check sees it."""
    namespace: str
    tenant_id: int
    user_id: int | None
    broker: str
    reason: str | None
    healthy: bool
    unresolved: list[str] | None = None      # "EXCHANGE:SYMBOL"; None = not known (no stream right now)
    reopen: Callable[[], Awaitable[Any]] | None = None


# --- the texts (plain words: no ids, codes or jargon) -----------------------------------------------------------------

def _symbol_words(keys: list[str]) -> str:
    names = sorted({k.split(":", 1)[-1] for k in keys})
    if len(names) <= 1:
        return names[0] if names else ""
    return ", ".join(names[:-1]) + " and " + names[-1]


def down_text(reason: str, broker: str, threshold: int | None = None) -> tuple[str, str]:
    from app.market_data.hub import display_broker
    name = display_broker(broker)
    seconds = stall_seconds() if threshold is None else int(threshold)
    if reason == LOGIN:
        return (LOGIN_TEXT, "")
    if reason == STALLED:
        return ("Live prices stopped", f"Live prices stopped: no prices from {name} for {seconds} seconds - reconnecting. "
                                       "Prices refresh every few seconds until then.")
    return ("Live prices stopped", f"Live prices stopped: the connection to {name} dropped - reconnecting. "
                                   "Prices refresh every few seconds until then.")


def back_text(broker: str) -> tuple[str, str]:
    from app.market_data.hub import display_broker
    return ("Live prices are back", f"Live prices from {display_broker(broker)} are back.")


def unresolved_text(keys: list[str], broker: str) -> tuple[str, str]:
    from app.market_data.hub import display_broker
    words = _symbol_words(keys)
    tail = "that symbol uses" if len({k.split(":", 1)[-1] for k in keys}) == 1 else "those symbols use"
    return ("Some live prices unavailable", f"{words} could not be found at {display_broker(broker)} - {tail} the slower price check.")


# --- the alert state (one per connection) -----------------------------------------------------------------------------

# Owner review of #1335 (Q2): every key carries the organisation, so one organisation's drop can never read or clear
# another's state.
_local_state: dict[tuple[int, str], dict[str, Any]] = {}
_reopens: dict[str, tuple[int, datetime]] = {}


def _state_key(tenant_id: int, namespace: str) -> str:
    return f"md:hub:t{int(tenant_id)}:{namespace}:alert"


async def _read_state(tenant_id: int, namespace: str) -> dict[str, Any]:
    raw = await cache_get(_state_key(tenant_id, namespace))
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return {"down": data.get("down") or None, "symbols": list(data.get("symbols") or [])}
        except ValueError:
            pass
    return dict(_local_state.get((int(tenant_id), namespace)) or {"down": None, "symbols": []})


async def _write_state(tenant_id: int, namespace: str, state: dict[str, Any]) -> None:
    _local_state[(int(tenant_id), namespace)] = state
    await cache_set(_state_key(tenant_id, namespace), json.dumps(state), STATE_TTL_SECONDS)


def reset() -> None:
    """Tests only."""
    _local_state.clear()
    _reopens.clear()


# --- delivery -----------------------------------------------------------------------------------------------------------

async def _telegram_to_user(session: Any, tenant_id: int, user_id: int, title: str, message: str, client: Any,
                            path: str | None = None) -> None:
    """His own Telegram chat in HIS organisation's channel (the destination the runner-offline alert uses), with an "Open
    in app" button when the app's address is known; best effort - the alert stays in the app."""
    try:
        from app.alerts.channels import decrypt_config
        from app.alerts.deeplink import app_base_url
        from app.alerts.dispatcher import send_telegram
        from app.db.models import User
        from app.rhythm.deliver import destination
        user = await session.get(User, user_id)
        target = await destination(session, user) if user is not None and user.tenant_id == tenant_id else None
        if target is None:
            return
        from app.alerts import tg_filter
        if not await tg_filter.allows(session, tenant_id, tg_filter.ACCOUNT):
            return                                         # TG-CAT: his Telegram choice (the alert stays in the app)
        text = f"<b>{html.escape(title)}</b>" + (f"\n{html.escape(message)}" if message else "")
        base = app_base_url()
        markup = {"inline_keyboard": [[{"text": "Open in app", "url": f"{base}{path}"}]]} if base and path else None
        await send_telegram(decrypt_config(target[0]), text, client, chat_id=target[1], reply_markup=markup)  # type: ignore[arg-type]
    except Exception as exc:  # noqa: BLE001 - Telegram is best effort
        logger.info("Live price alert Telegram for user %s not sent: %s", user_id, type(exc).__name__)


async def recipients(session: Any, watched: Watched) -> list[int]:
    """Who hears about this connection - always inside its own organisation (Q2): a user's own session -> that user
    alone (only while he is an active member of the same organisation); the organisation's own stream -> its own
    admins (OWNER) only. Never a member of another organisation."""
    from sqlalchemy import select

    from app.core.enums import UserRole
    from app.db.models import User
    if watched.user_id is not None:
        user = await session.get(User, int(watched.user_id))
        return [user.id] if user is not None and user.tenant_id == watched.tenant_id and user.is_active else []
    rows = await session.scalars(select(User.id).where(User.tenant_id == watched.tenant_id, User.role == UserRole.OWNER.value,
                                                       User.is_active.is_(True)).order_by(User.id))
    return list(rows)


async def send(session: Any, watched: Watched, title: str, message: str, severity: Any, client: Any = None,
               path: str | None = None) -> int:
    """The alert to each recipient: in the app (his alone) and on his own Telegram. Returns how many were told."""
    from app.core.enums import NotificationType
    from app.notifications.service import notify
    meta = json.dumps({"open": path}) if path else None
    told = 0
    for user_id in await recipients(session, watched):
        await notify(session, watched.tenant_id, NotificationType.LIVE_STREAM, title=title, message=message, severity=severity,
                     user_id=user_id, channels=False, metadata_json=meta)
        await _telegram_to_user(session, watched.tenant_id, user_id, title, message, client, path)
        told += 1
    return told


def open_path(metadata_json: str | None) -> str | None:
    """The page a LIVE_STREAM alert opens ("/broker" for an ended login), from its metadata; only known paths."""
    if not metadata_json:
        return None
    try:
        path = json.loads(metadata_json).get("open")
    except (ValueError, AttributeError):
        return None
    return path if path == BROKER_PATH else None


async def stream_of_credential(session: Any, record: Any, now: datetime | None = None) -> tuple[str, int | None] | None:
    """(the hub connection a credential streams through, its user or None for the organisation's own stream), or None
    when it streams nowhere (hub off, or not the organisation's stream credential). Read BEFORE the row is marked
    expired, so the organisation's choice is the one it streamed through."""
    from app.market_data import hub as data_hub
    from app.market_data.data_terms import confirmed_brokers
    from app.market_data.fanin import FLAG as BYOB_FLAG
    from app.market_data.fanin import SessionRef
    from app.platform.controls import flag_enabled
    tenant_id = int(record.tenant_id)
    if not await data_hub.hub_on(session, tenant_id):
        return None
    if await flag_enabled(session, BYOB_FLAG, tenant_id):
        if record.user_id is None or record.broker_name not in confirmed_brokers():
            return None
        return SessionRef.of(record).namespace, int(record.user_id)
    chosen, _usable = await data_hub._org_choice(session, tenant_id, now or datetime.now(UTC))
    if chosen is None or chosen.id != record.id:
        return None
    return data_hub.org_namespace(tenant_id), None


async def login_ended(session: Any, *, tenant_id: int, namespace: str, user_id: int | None, broker: str, client: Any = None) -> bool:
    """THE one alert for an ended login of a streaming connection (the worker's token check and the stream check both
    come here): sent once while the connection is down for its login, never a second time. True when sent now."""
    state = await _read_state(tenant_id, namespace)
    if state["down"] == LOGIN:
        return False
    from app.core.enums import NotificationSeverity
    watched = Watched(namespace=namespace, tenant_id=int(tenant_id), user_id=user_id, broker=broker, reason=LOGIN, healthy=False)
    await send(session, watched, LOGIN_TEXT, "", NotificationSeverity.WARNING, client, BROKER_PATH)
    state["down"] = LOGIN
    await _write_state(tenant_id, namespace, state)
    return True


# --- the check ------------------------------------------------------------------------------------------------------------

def _org_tenant(namespace: str) -> int | None:
    if namespace.startswith("org.t"):
        try:
            return int(namespace[len("org.t"):])
        except ValueError:
            return None
    return None


async def collect(hub: Any, fanin: Any, now: datetime, threshold: float | None = None) -> list[Watched]:
    """Every data-hub connection in this process: users' own sessions (fan-in), organisation streams, and connections
    whose login ended (no stream; the hub published `renew_needed`)."""
    from app.market_data import hub as data_hub
    out: list[Watched] = []
    seen: set[str] = set()
    sessions = fanin.sessions if fanin is not None else {}
    for ns, live in sessions.items():
        if not getattr(live, "hub", False):
            continue
        seen.add(ns)
        stream, task = live.stream, live.task
        reason = stream_reason(stream, task, now, threshold) if stream is not None else None
        out.append(Watched(namespace=ns, tenant_id=live.ref.tenant_id, user_id=live.ref.user_id, broker=live.ref.broker, reason=reason,
                           healthy=is_healthy(stream, now, threshold) and reason is None,
                           unresolved=sorted(stream.unresolved) if stream is not None else None,
                           reopen=(lambda ns=ns: fanin.reopen(ns, now))))
    if hub is not None:
        for ns, conn in list(hub.connections.items()):
            tenant = data_hub._hub_tenants.get(ns) or _org_tenant(ns)
            if tenant is None:
                continue
            seen.add(ns)
            reason = stream_reason(conn.stream, conn.task, now, threshold)
            out.append(Watched(namespace=ns, tenant_id=int(tenant), user_id=None, broker=conn.broker, reason=reason,
                               healthy=is_healthy(conn.stream, now, threshold) and reason is None,
                               unresolved=sorted(conn.stream.unresolved), reopen=(lambda ns=ns: hub.drop(ns))))
        for ns, prompt in list(hub.prompts.items()):
            if ns in seen:
                continue
            status = await data_hub.read_status(ns)
            if status is None or status.state != data_hub.HubState.RENEW_NEEDED.value:
                continue          # renewed since (or no longer this hub's): nothing to say
            out.append(Watched(namespace=ns, tenant_id=int(prompt.tenant_id), user_id=prompt.user_id, broker=prompt.broker,
                               reason=LOGIN, healthy=False))
    return out


async def _retry(watched: Watched, now: datetime) -> bool:
    count, last = _reopens.get(watched.namespace, (0, None))  # type: ignore[assignment]
    wait = REOPEN_BACKOFF_SECONDS[min(count, len(REOPEN_BACKOFF_SECONDS) - 1)]
    if last is not None and (now - last).total_seconds() < wait:
        return False
    _reopens[watched.namespace] = (count + 1, now)
    try:
        await watched.reopen()  # type: ignore[misc]
    except Exception as exc:  # noqa: BLE001 - a reopen that fails is tried again after the next wait
        logger.warning("Live price stream %s not reopened: %s", watched.namespace, type(exc).__name__)
        return False
    logger.info("Live price stream %s reopened (%s, attempt %s)", watched.namespace, watched.reason, count + 1)
    return True


async def check(session: Any, watched: Watched, now: datetime, *, threshold: float | None = None, client: Any = None) -> list[str]:
    """One connection: alert a new drop once, a recovery once, new unresolved symbols once; reopen a stalled or ended
    stream. Returns what happened ("down:<reason>", "back", "unresolved", "reopened")."""
    from app.core.enums import NotificationSeverity
    events: list[str] = []
    if watched.reason == LOGIN:
        sent = await login_ended(session, tenant_id=watched.tenant_id, namespace=watched.namespace, user_id=watched.user_id,
                                 broker=watched.broker, client=client)
        if sent:
            events.append("down:login")
    state = await _read_state(watched.tenant_id, watched.namespace)
    changed = False
    if watched.reason is not None and watched.reason != LOGIN:
        if state["down"] is None:
            title, message = down_text(watched.reason, watched.broker, int(threshold) if threshold is not None else None)
            await send(session, watched, title, message, NotificationSeverity.WARNING, client)
            state["down"] = watched.reason
            changed = True
            events.append(f"down:{watched.reason}")
        if watched.reason in RETRIED and watched.reopen is not None and await _retry(watched, now):
            events.append("reopened")
    elif watched.healthy:
        _reopens.pop(watched.namespace, None)
        if state["down"] is not None:
            title, message = back_text(watched.broker)
            await send(session, watched, title, message, NotificationSeverity.INFO, client)
            state["down"] = None
            changed = True
            events.append("back")
    if watched.unresolved is not None:
        fresh = sorted(set(watched.unresolved) - set(state["symbols"]))
        if fresh:
            title, message = unresolved_text(fresh, watched.broker)
            await send(session, watched, title, message, NotificationSeverity.INFO, client)
            events.append("unresolved")
        if sorted(watched.unresolved) != sorted(state["symbols"]):
            state["symbols"] = sorted(watched.unresolved)
            changed = True
    if changed:
        await _write_state(watched.tenant_id, watched.namespace, state)
    return events


async def forget() -> None:
    """The market closed: every connection starts the next session with a clean state (no "back" message for a drop
    that the close ended) - except an ended login: it stays told until he logs in again (never told twice)."""
    for key, held in list(_local_state.items()):
        tenant_id, ns = key
        if held.get("down") == LOGIN:
            if held.get("symbols"):
                await _write_state(tenant_id, ns, {"down": LOGIN, "symbols": []})
            continue
        _local_state.pop(key, None)
        if held.get("down") or held.get("symbols"):
            await cache_set(_state_key(tenant_id, ns), json.dumps({"down": None, "symbols": []}), STATE_TTL_SECONDS)
    _reopens.clear()


async def run(session: Any, now: datetime, *, market_open: bool, hub: Any, fanin: Any, threshold: float | None = None,
              client: Any = None) -> dict[str, list[str]]:
    """The worker's once-per-cycle check. Returns {namespace: events} for the cycle's log / tests."""
    if not market_open:
        await forget()
        return {}
    out: dict[str, list[str]] = {}
    for watched in await collect(hub, fanin, now, threshold):
        try:
            events = await check(session, watched, now, threshold=threshold, client=client)
        except Exception as exc:  # noqa: BLE001 - one connection's alert never stops another's (or the worker)
            logger.warning("Live price alert for %s failed: %s", watched.namespace, type(exc).__name__)
            try:
                await session.rollback()
            except Exception:  # noqa: BLE001
                pass
            continue
        if events:
            out[watched.namespace] = events
    return out


__all__ = ["ENDED", "LOGIN", "LOGIN_TEXT", "RECONNECTING", "STALLED", "Watched", "back_text", "check", "collect", "down_text", "is_healthy",
           "is_stalled", "login_ended", "open_path", "recipients", "run", "stream_of_credential", "status_reason", "stream_reason", "unresolved_text"]
