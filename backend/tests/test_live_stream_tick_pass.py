"""LIVE-STREAM (owner 14 Dec): with byob_data_tier on the organisation-wide hub stream is off and each user's own session
streams through the hub under its own namespace (u<user>.c<credential>). The tick pass must read those ticks too, or
every armed exit of the organisation waits for the 60-second worker cycle."""
import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.execution import trigger_engine
from app.market_data import hub


class _Stream(SimpleNamespace):
    def __init__(self):
        super().__init__(cache=None, notify_listeners=True, stop_on_auth_error=False, on_state=None)


def _attach(data_hub, namespace, tenant_id, ticks):
    cache = data_hub.attach(_Stream(), namespace, "upstox", tenant_id=tenant_id)
    cache.latest.update(ticks)
    return cache


def _cleanup(*namespaces):
    for ns in namespaces:
        hub._hub_caches.pop(ns, None)
        hub._hub_tenants.pop(ns, None)


def test_a_users_own_session_ticks_belong_to_his_organisation_only():
    now = datetime.now(UTC).isoformat()
    data_hub = hub.DataHub()
    try:
        _attach(data_hub, "u901.c1", 901, {"NFO:NIFTY25450PE": [4.95, now]})
        _attach(data_hub, "u902.c2", 902, {"NFO:NIFTY25600PE": [15.4, now]})
        assert hub.tenant_live_ticks(901) == {"NFO:NIFTY25450PE": [4.95, now]}
        assert hub.tenant_live_ticks(902) == {"NFO:NIFTY25600PE": [15.4, now]}
        assert hub.tenant_live_ticks(903) == {}
    finally:
        _cleanup("u901.c1", "u902.c2")


def test_the_org_stream_and_user_sessions_merge_and_the_newer_tick_wins():
    old = datetime.now(UTC) - timedelta(seconds=3)
    new = datetime.now(UTC)
    data_hub = hub.DataHub()
    org = hub.org_namespace(911)
    try:
        _attach(data_hub, org, None, {"NSE:NIFTY 50": [25000.0, old.isoformat()], "NFO:A": [1.0, old.isoformat()]})
        _attach(data_hub, "u911.c5", 911, {"NFO:A": [2.0, new.astimezone().isoformat()]})   # another offset, newer
        ticks = hub.tenant_live_ticks(911)
        assert ticks["NSE:NIFTY 50"][0] == 25000.0 and ticks["NFO:A"][0] == 2.0
    finally:
        _cleanup(org, "u911.c5")


def test_a_dropped_session_no_longer_feeds_the_tick_pass():
    now = datetime.now(UTC).isoformat()
    data_hub = hub.DataHub()

    async def go():
        cache = _attach(data_hub, "u921.c9", 921, {"NFO:B": [3.0, now]})
        data_hub.connections["u921.c9"] = SimpleNamespace(stream=SimpleNamespace(stop=lambda: None),
                                                          task=asyncio.get_running_loop().create_future(), cache=cache)
        data_hub.connections["u921.c9"].task.cancel()
        assert hub.tenant_live_ticks(921)
        await data_hub.drop("u921.c9")
        return hub.tenant_live_ticks(921)
    try:
        assert asyncio.run(go()) == {}
    finally:
        _cleanup("u921.c9")


def test_the_tick_pass_judges_exits_on_a_users_own_session_ticks(monkeypatch):
    now = datetime.now(UTC)
    seen = {}

    async def tenants(_session):
        return {931}

    async def run_exits(_session, tenant_id, prices, now=None):
        seen["exit"] = await prices("NIFTY25450PE", "NFO")
        return trigger_engine.EngineReport()

    async def run_entries(_session, tenant_id, prices, now=None, paused=False):
        return trigger_engine.EngineReport()

    async def paused():
        return False
    monkeypatch.setattr(trigger_engine, "tenants_with_resting", tenants)
    monkeypatch.setattr(trigger_engine, "run_exits", run_exits)
    monkeypatch.setattr(trigger_engine, "run_entries", run_entries)
    monkeypatch.setattr(trigger_engine, "entries_paused", paused)
    data_hub = hub.DataHub()
    try:
        _attach(data_hub, "u931.c3", 931, {"NFO:NIFTY25450PE": [4.95, now.isoformat()]})   # byob: no org stream at all
        assert hub.live_ticks(hub.org_namespace(931)) == {}
        asyncio.run(trigger_engine.tick_pass(None, now))
        assert seen["exit"] == 4.95
    finally:
        _cleanup("u931.c3")
