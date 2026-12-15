"""STREAM-ALERT (owner 14 Dec): a dropped live price stream is told to its owner once (app + Telegram) with the reason,
retried on its own, and "back" is told once.

* detection (pure): (a) no prices for the limit, (b) a symbol the broker cannot find, (c) a refused login / no usable
  session, (d) reconnecting past the limit or the stream task ended;
* alerts: one per drop, one "back" once live with prices again, one per unresolved symbol; a user's own session is his
  alone (his Telegram), the organisation's own stream goes to its channels; nothing while the market is closed;
* retry: a stalled stream is dropped and opened again (with a wait between reopens); a refused login is never reopened;
* the "NFO:NIFTY" fix: a bare underlying asked in an F&O segment streams the underlying's own price;
* the browser status carries "stalled" in plain words.
No network: fake sockets and streams, an in-memory cache.
"""
import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import select

from app.brokers.exceptions import BrokerAPIError
from app.core.enums import NotificationType
from app.db.models import NotificationRecord
from app.market_data import fanin
from app.market_data import hub as data_hub
from app.market_data import stream as st
from app.market_data import stream_alert as sa
from app.market_data.fanin import Priority
from tests.test_auth_api import _session_factory
from tests.test_market_data_service import _install_cache, _MemoryCache
from tests.test_phase_k_commercial import _owner
from tests.test_tm1_data_hub import _Conn, _Stream, _until

run = asyncio.run
LIMIT = 60


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    _install_cache(monkeypatch, _MemoryCache())
    monkeypatch.setattr(st, "BACKOFF_SECONDS", (0.01, 0.02))
    monkeypatch.setattr(sa.config, "STREAM_STALL_SECONDS", LIMIT)
    data_hub.reset()
    sa.reset()
    fanin.session_symbols._local.clear()
    yield
    data_hub.reset()
    sa.reset()


@pytest.fixture
def telegram(monkeypatch):
    sent: list[tuple[int, str, str]] = []

    async def fake(session, tenant_id, user_id, title, message, client, path=None):
        sent.append((user_id, title, message))
    monkeypatch.setattr(sa, "_telegram_to_user", fake)
    return sent


def _member():
    _, me = _owner(f"sa-{uuid.uuid4().hex[:8]}@example.com")
    return me["tenant_id"], me["id"]


def _rows(tenant_id: int) -> list[NotificationRecord]:
    async def go():
        async with _session_factory() as session:
            return list(await session.scalars(select(NotificationRecord).where(
                NotificationRecord.tenant_id == tenant_id, NotificationRecord.event_type == NotificationType.LIVE_STREAM.value)
                .order_by(NotificationRecord.id)))
    return run(go())


def _check(watched: sa.Watched, now: datetime, times: int = 1) -> list[list[str]]:
    async def go():
        out = []
        async with _session_factory() as session:
            for _ in range(times):
                out.append(await sa.check(session, watched, now, threshold=LIMIT))
        return out
    return run(go())


def _stream(**kw: Any) -> SimpleNamespace:
    base = dict(state="live", subscribed=2, last_tick_at=None, live_since=None, auth_failed=False, state_since=None, unresolved={})
    base.update(kw)
    return SimpleNamespace(**base)


# --- detection (pure) ----------------------------------------------------------------------------------------------------

def test_detection_cases_a_to_d():
    now = datetime(2026, 1, 5, 5, 0, tzinfo=UTC)
    old, fresh = now - timedelta(seconds=LIMIT + 5), now - timedelta(seconds=5)
    done = SimpleNamespace(done=lambda: True)
    running = SimpleNamespace(done=lambda: False)
    # (a) connected, symbols subscribed, no price for the limit (counted from the later of the last tick and going live)
    assert sa.stream_reason(_stream(live_since=old), running, now, LIMIT) == sa.STALLED
    assert sa.stream_reason(_stream(live_since=old, last_tick_at=old), running, now, LIMIT) == sa.STALLED
    assert sa.stream_reason(_stream(live_since=old, last_tick_at=fresh), running, now, LIMIT) is None
    assert sa.stream_reason(_stream(live_since=fresh), running, now, LIMIT) is None
    assert sa.stream_reason(_stream(live_since=old, subscribed=0), running, now, LIMIT) is None     # nothing asked: nothing due
    # (c) the broker refused the login
    assert sa.stream_reason(_stream(auth_failed=True, state="renew_needed"), done, now, LIMIT) == sa.LOGIN
    # (d) reconnecting past the limit; a fresh reconnect is not a drop yet; the task ended
    assert sa.stream_reason(_stream(state="reconnecting", state_since=old), running, now, LIMIT) == sa.RECONNECTING
    assert sa.stream_reason(_stream(state="reconnecting", state_since=fresh), running, now, LIMIT) is None
    assert sa.stream_reason(_stream(live_since=fresh, last_tick_at=fresh), done, now, LIMIT) == sa.ENDED
    # healthy = live with a price on THIS socket within the limit
    assert sa.is_healthy(_stream(live_since=old, last_tick_at=fresh), now, LIMIT)
    assert not sa.is_healthy(_stream(live_since=fresh, last_tick_at=old), now, LIMIT)
    assert not sa.is_healthy(_stream(state="connecting"), now, LIMIT)


def test_a_symbol_the_broker_cannot_find_is_recorded_b():
    class _Refusing(_Stream):
        async def wire_key(self, symbol, exchange):
            if symbol == "GHOST":
                raise BrokerAPIError(f"Instrument {exchange}:{symbol} not found")
            return f"{exchange}:{symbol}"

    async def go():
        s = _Refusing()
        await s.set_symbols([("GHOST", "NSE"), ("TCS", "NSE")])
        return s
    s = run(go())
    assert set(s.unresolved) == {"NSE:GHOST"} and set(s._wanted) == {"NSE:TCS"}


# --- the NFO:NIFTY mapping --------------------------------------------------------------------------------------------

def test_a_bare_underlying_in_an_fno_segment_streams_its_own_price():
    assert st.stream_pair("NIFTY", "NFO") == ("NIFTY", "NSE")
    assert st.stream_pair("nifty 50", "nfo") == ("NIFTY", "NSE")
    assert st.stream_pair("BANKNIFTY", "NFO") == ("BANKNIFTY", "NSE")
    assert st.stream_pair("SENSEX", "BFO") == ("SENSEX", "BSE")
    assert st.stream_pair("RELIANCE", "NFO") == ("RELIANCE", "NSE")
    assert st.stream_pair("M&M", "NFO") == ("M&M", "NSE")
    # contracts and every other segment are unchanged
    assert st.stream_pair("NIFTY 24000 CE 30 DEC 25", "NFO") == ("NIFTY 24000 CE 30 DEC 25", "NFO")
    assert st.stream_pair("NIFTY FUT 30 DEC 25", "NFO") == ("NIFTY FUT 30 DEC 25", "NFO")
    assert st.stream_pair("NIFTY25DEC24000CE", "NFO") == ("NIFTY25DEC24000CE", "NFO")
    assert st.stream_pair("NIFTY", "NSE") == ("NIFTY", "NSE")
    assert st.stream_pair("CRUDEOIL", "MCX") == ("CRUDEOIL", "MCX")


def test_the_chain_pages_nfo_underlying_slot_subscribes_the_index_not_a_missing_fno_symbol():
    """The option chain takes a budget slot as (underlying, "NFO"); the stream must subscribe NSE:NIFTY (resolvable),
    not NFO:NIFTY (no such instrument), and the same index asked twice is one subscription."""
    asked: list[tuple[str, str]] = []

    class _Strict(_Stream):
        async def wire_key(self, symbol, exchange):
            asked.append((symbol, exchange))
            if exchange == "NFO" and " " not in symbol:
                raise BrokerAPIError(f"Instrument {exchange}:{symbol} not found")
            return f"{exchange}:{symbol}"

    async def go():
        s = _Strict()
        await s.set_symbols([("NIFTY", "NFO"), ("NIFTY", "NSE"), ("NIFTY 24000 CE 30 DEC 25", "NFO")])
        return s
    s = run(go())
    assert ("NIFTY", "NFO") not in asked and s.unresolved == {}
    assert set(s._wanted) == {"NSE:NIFTY", "NFO:NIFTY 24000 CE 30 DEC 25"}


# --- alerts ----------------------------------------------------------------------------------------------------------------

def test_a_stall_alerts_once_and_back_once_on_the_users_own_telegram(telegram):
    tenant, user = _member()
    now = datetime.now(UTC)
    down = sa.Watched(namespace=f"u{user}.c1", tenant_id=tenant, user_id=user, broker="upstox", reason=sa.STALLED, healthy=False)
    assert _check(down, now, times=3) == [["down:stalled"], [], []]
    up = sa.Watched(namespace=down.namespace, tenant_id=tenant, user_id=user, broker="upstox", reason=None, healthy=True)
    assert _check(up, now, times=3) == [["back"], [], []]
    rows = _rows(tenant)
    assert [r.title for r in rows] == ["Live prices stopped", "Live prices are back"]
    assert rows[0].message == ("Live prices stopped: no prices from Upstox for 60 seconds - reconnecting. "
                               "Prices refresh every few seconds until then.")
    assert all(r.user_id == user for r in rows)
    assert [t[1] for t in telegram] == ["Live prices stopped", "Live prices are back"]


def test_a_refused_login_alerts_once_and_says_log_in_again_c(telegram):
    tenant, user = _member()
    now = datetime.now(UTC)
    reopened: list[str] = []

    async def reopen():
        reopened.append("x")
    w = sa.Watched(namespace=f"u{user}.c2", tenant_id=tenant, user_id=user, broker="upstox", reason=sa.LOGIN, healthy=False, reopen=reopen)
    assert _check(w, now, times=4) == [["down:login"], [], [], []]
    assert reopened == []                                                  # a refused login is never retried in a loop
    rows = _rows(tenant)
    assert len(rows) == 1 and rows[0].title == "Live prices stopped - broker login expired - Log in again"
    assert sa.open_path(rows[0].metadata_json) == "/broker"


def test_a_long_reconnect_alerts_once_and_a_login_that_ends_mid_drop_is_told_d(telegram):
    tenant, user = _member()
    now = datetime.now(UTC)
    ns = f"u{user}.c3"
    w = sa.Watched(namespace=ns, tenant_id=tenant, user_id=user, broker="upstox", reason=sa.RECONNECTING, healthy=False)
    assert _check(w, now, times=2) == [["down:reconnecting"], []]
    login = sa.Watched(namespace=ns, tenant_id=tenant, user_id=user, broker="upstox", reason=sa.LOGIN, healthy=False)
    assert _check(login, now, times=2) == [["down:login"], []]             # now he must act: told once more
    assert "dropped - reconnecting" in _rows(tenant)[0].message


def test_an_unresolved_symbol_is_told_once_in_plain_words_b(telegram):
    tenant, user = _member()
    now = datetime.now(UTC)
    w = sa.Watched(namespace=f"u{user}.c4", tenant_id=tenant, user_id=user, broker="upstox", reason=None, healthy=True,
                   unresolved=["NSE:GHOST"])
    assert _check(w, now, times=3) == [["unresolved"], [], []]
    assert _rows(tenant)[0].message == "GHOST could not be found at Upstox - that symbol uses the slower price check."
    assert sa.unresolved_text(["NSE:A", "NSE:B"], "upstox")[1] == "A and B could not be found at Upstox - those symbols use the slower price check."


def _add_member(tenant: int, role: str = "USER") -> int:
    from app.db.models import User

    async def go():
        async with _session_factory() as session:
            user = User(tenant_id=tenant, email=f"sa-m-{uuid.uuid4().hex[:8]}@example.com", hashed_password="x", role=role, is_active=True)
            session.add(user)
            await session.commit()
            return user.id
    return run(go())


def test_two_organisations_a_drop_of_org_a_reaches_only_org_as_admins(telegram):
    """Q2: org A's own stream drops -> org A's admins (OWNER) only, in the app and on their own Telegram; org A's other
    members and every member of org B hear nothing; the alert state is org A's own."""
    tenant_a, owner_a = _member()
    member_a = _add_member(tenant_a)
    tenant_b, owner_b = _member()
    now = datetime.now(UTC)
    w = sa.Watched(namespace=data_hub.org_namespace(tenant_a), tenant_id=tenant_a, user_id=None, broker="upstox", reason=sa.STALLED, healthy=False)
    assert _check(w, now, times=2) == [["down:stalled"], []]
    rows = _rows(tenant_a)
    assert [r.user_id for r in rows] == [owner_a] and member_a not in [t[0] for t in telegram]
    assert [t[0] for t in telegram] == [owner_a]
    assert _rows(tenant_b) == []
    assert all(key[0] == tenant_a for key in sa._local_state)              # the state key carries the organisation
    # org B's stream with the same namespace shape never reads org A's state: its own drop is told to org B
    wb = sa.Watched(namespace=data_hub.org_namespace(tenant_b), tenant_id=tenant_b, user_id=None, broker="upstox", reason=sa.STALLED, healthy=False)
    assert _check(wb, now) == [["down:stalled"]]
    assert [r.user_id for r in _rows(tenant_b)] == [owner_b] and len(_rows(tenant_a)) == 1


def test_a_users_own_session_alert_is_his_alone_and_never_crosses_organisations(telegram):
    tenant_a, owner_a = _member()
    member_a = _add_member(tenant_a)
    tenant_b, _ = _member()
    now = datetime.now(UTC)
    w = sa.Watched(namespace=f"u{member_a}.c77", tenant_id=tenant_a, user_id=member_a, broker="upstox", reason=sa.STALLED, healthy=False)
    _check(w, now)
    assert [r.user_id for r in _rows(tenant_a)] == [member_a] and [t[0] for t in telegram] == [member_a]
    # a session that claims another organisation's member is told to nobody
    forged = sa.Watched(namespace=f"u{member_a}.c78", tenant_id=tenant_b, user_id=member_a, broker="upstox", reason=sa.STALLED, healthy=False)
    _check(forged, now)
    assert _rows(tenant_b) == [] and len(telegram) == 1


def test_another_member_does_not_see_his_live_prices_alert_in_the_list(telegram):
    from tests.test_auth_api import client
    headers_a, me_a = _owner(f"sa-v-{uuid.uuid4().hex[:8]}@example.com")
    headers_b, me_b = _owner(f"sa-v-{uuid.uuid4().hex[:8]}@example.com")
    now = datetime.now(UTC)
    _check(sa.Watched(namespace=data_hub.org_namespace(me_a["tenant_id"]), tenant_id=me_a["tenant_id"], user_id=None, broker="upstox",
                      reason=sa.LOGIN, healthy=False), now)
    seen_a = [n for n in client.get("/api/notifications", headers=headers_a).json() if n["event_type"] == "LIVE_STREAM"]
    seen_b = [n for n in client.get("/api/notifications", headers=headers_b).json() if n["event_type"] == "LIVE_STREAM"]
    assert len(seen_a) == 1 and seen_a[0]["open_path"] == "/broker" and seen_b == []


# --- Q1: one alert for an ended login -----------------------------------------------------------------------------------

def _ended_login(monkeypatch, *, hub: bool, times: int = 2):
    """The worker's token check finds the stored login refused (`times` checks), then the stream check runs."""
    from app.brokers import token_lifecycle as tl
    from app.brokers.exceptions import BrokerAuthenticationError
    from tests.test_phase_aa_market_data_api import _store_credentials
    from tests.test_tm1_data_hub import _flags

    class _Dead:
        async def get_profile(self):
            raise BrokerAuthenticationError("Invalid token used to access API")
    monkeypatch.setattr(tl, "build_adapter", lambda record, client=None: _Dead())
    headers, me = _owner(f"sa-l-{uuid.uuid4().hex[:8]}@example.com")
    _store_credentials(me)
    if hub:
        _flags([me["tenant_id"]], ui_v2=True, data_hub=True)
    tenant = me["tenant_id"]
    hub_obj = data_hub.DataHub()

    async def go():
        from app.db.models import BrokerCredentialRecord
        async with _session_factory() as session:
            record = await session.scalar(select(BrokerCredentialRecord).where(BrokerCredentialRecord.tenant_id == tenant))
            for _ in range(times):
                await tl.verify_token(session, record, user_id=me["id"])
                await session.commit()
            if hub:                                                         # the worker's hub: renew status + prompt
                await hub_obj.org_without_session(tenant, ["upstox"])
                for _ in range(2):
                    await sa.run(session, datetime.now(UTC), market_open=True, hub=hub_obj, fanin=None)
            return list(await session.scalars(select(NotificationRecord).where(NotificationRecord.tenant_id == tenant)))
    return me, run(go())


def test_an_ended_login_of_a_streaming_credential_gives_exactly_one_notification(monkeypatch, telegram):
    me, rows = _ended_login(monkeypatch, hub=True)
    assert len(rows) == 1
    assert rows[0].event_type == NotificationType.LIVE_STREAM.value and rows[0].title == sa.LOGIN_TEXT
    assert rows[0].user_id == me["id"] and sa.open_path(rows[0].metadata_json) == "/broker"
    assert len(telegram) == 1
    from app.alerts.deeplink import app_path
    assert app_path(rows[0]) == "/broker"


def test_without_the_hub_the_session_expired_notice_is_unchanged(monkeypatch, telegram):
    _, rows = _ended_login(monkeypatch, hub=False)
    assert [r.event_type for r in rows] == [NotificationType.TOKEN_EXPIRED.value] and "session expired" in rows[0].title


def test_the_login_alert_is_not_repeated_after_the_market_closed_and_reopened(telegram):
    tenant, user = _member()
    now = datetime.now(UTC)
    w = sa.Watched(namespace=f"u{user}.c9", tenant_id=tenant, user_id=user, broker="upstox", reason=sa.LOGIN, healthy=False)
    _check(w, now)

    async def closed():
        async with _session_factory() as session:
            await sa.run(session, now, market_open=False, hub=None, fanin=None)
    run(closed())
    assert _check(w, now) == [[]]                                          # still the same ended login: not told again
    up = sa.Watched(namespace=w.namespace, tenant_id=tenant, user_id=user, broker="upstox", reason=None, healthy=True)
    assert _check(up, now) == [["back"]]
    assert [r.title for r in _rows(tenant)] == [sa.LOGIN_TEXT, "Live prices are back"]


def test_nothing_is_told_while_the_market_is_closed_and_the_drop_is_forgotten(telegram):
    tenant, user = _member()
    now = datetime.now(UTC)
    w = sa.Watched(namespace=f"u{user}.c5", tenant_id=tenant, user_id=user, broker="upstox", reason=sa.STALLED, healthy=False)
    _check(w, now)

    async def closed():
        async with _session_factory() as session:
            return await sa.run(session, now, market_open=False, hub=data_hub.DataHub(), fanin=None)
    assert run(closed()) == {}
    up = sa.Watched(namespace=w.namespace, tenant_id=tenant, user_id=user, broker="upstox", reason=None, healthy=True)
    assert _check(up, now) == [[]]                                         # no "back" for a drop the close ended
    assert len(_rows(tenant)) == 1


# --- retry --------------------------------------------------------------------------------------------------------------

class _Rec:
    def __init__(self, tenant: int, user: int, token: str = "ok"):
        self.id, self.user_id, self.tenant_id, self.broker_name, self.account_label = 900 + user, user, tenant, "upstox", "primary"
        self.token_status, self.token_expires_at, self.last_verified_at = "VALID", None, token


def _fan(made: list, hold: asyncio.Event) -> fanin.UserSessionFanIn:
    def factory(adapter):
        async def connector(url):
            return _Conn([], hold=hold)
        s = _Stream(connector, refuse=BrokerAPIError("401", status_code=401) if adapter == "dead" else None)
        made.append(s)
        return s
    fan = fanin.UserSessionFanIn(stream_factory=factory, adapter_factory=lambda r: "dead" if r.last_verified_at == "dead" else "ok",
                                 hub=data_hub.DataHub())
    fan._hub_all = True
    return fan


def test_a_stalled_session_is_reopened_with_its_symbols_and_waits_before_the_next_reopen(telegram):
    tenant, user = _member()
    now = datetime.now(UTC)
    made: list[_Stream] = []
    hold = asyncio.Event()
    fan = _fan(made, hold)

    async def go():
        rec = _Rec(tenant, user)
        ns = fanin.SessionRef.of(rec).namespace
        await fan.open(rec, now)
        await fan.symbols.replace(ns, Priority.POSITION, [("NIFTY", "NSE"), ("TCS", "NSE")], now)
        await fan.refresh(ns, now)
        await _until(lambda: made[0].state == "live")
        made[0].live_since = now - timedelta(seconds=LIMIT + 1)          # connected, no price for the limit
        async with _session_factory() as session:
            first = await sa.run(session, now, market_open=True, hub=fan.hub, fanin=fan)
            await _until(lambda: len(made) == 2 and made[1].state == "live")
            made[1].live_since = now - timedelta(seconds=LIMIT + 1)      # still nothing on the new socket
            second = await sa.run(session, now + timedelta(seconds=5), market_open=True, hub=fan.hub, fanin=fan)
            wanted = dict(made[1]._wanted)
            made[1].last_tick_at = made[1].live_since = now + timedelta(seconds=6)   # a price arrives
            third = await sa.run(session, now + timedelta(seconds=7), market_open=True, hub=fan.hub, fanin=fan)
        hold.set()
        await fan.close_all()
        return ns, first, second, third, wanted
    ns, first, second, third, wanted = run(go())
    assert first == {ns: ["down:stalled", "reopened"]}
    assert second == {} and len(made) == 2                                # one alert; the next reopen waits
    assert third == {ns: ["back"]}
    assert set(wanted) == {"NSE:NIFTY", "NSE:TCS"}                         # the reopened stream subscribed every symbol again
    assert made[0]._stop.is_set()


def test_a_refused_login_is_never_reopened_by_the_check(telegram):
    tenant, user = _member()
    now = datetime.now(UTC)
    made: list[_Stream] = []
    hold = asyncio.Event()
    fan = _fan(made, hold)

    async def go():
        rec = _Rec(tenant, user, token="dead")
        ns = fanin.SessionRef.of(rec).namespace
        await fan.open(rec, now)
        await _until(lambda: made[0].state == "renew_needed")
        async with _session_factory() as session:
            out = [await sa.run(session, now + timedelta(seconds=i * 600), market_open=True, hub=fan.hub, fanin=fan) for i in range(3)]
        hold.set()
        await fan.close_all()
        return ns, out
    ns, out = run(go())
    assert out == [{ns: ["down:login"]}, {}, {}] and len(made) == 1 and made[0].attempts == 1


def test_a_login_that_ended_without_a_stream_is_seen_from_the_hubs_renew_status(telegram):
    tenant, _ = _member()
    now = datetime.now(UTC)
    hub = data_hub.DataHub()

    async def go():
        await hub.org_without_session(tenant, ["upstox"])
        async with _session_factory() as session:
            return [await sa.run(session, now, market_open=True, hub=hub, fanin=None) for _ in range(2)]
    ns = data_hub.org_namespace(tenant)
    assert run(go()) == [{ns: ["down:login"]}, {}]


# --- the browser's status -----------------------------------------------------------------------------------------------

def test_the_status_says_stalled_in_plain_words():
    status = data_hub.HubStatus(namespace="u1.c1", broker="upstox", state="live", since="x", reason="stalled")
    again = data_hub.HubStatus.from_json(status.to_json())
    public = again.public()
    assert public["reason"] == "stalled" and "No live prices from Upstox for a while" in public["message"]
    assert "u1.c1" not in str(public)
    assert data_hub.HubStatus(namespace="n", broker="upstox", state="live", since="x").public()["reason"] is None

