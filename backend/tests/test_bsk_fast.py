# ruff: noqa: F811 - the shared `setup` fixture is imported from the BSK-TRIG tests
"""BSK-FAST (owner 18 Dec): a basket's index trigger is judged on each index tick as it arrives (trigger_fast), on the same
rule and the same one-winner fire as the regular passes, which stay the safety net."""
import asyncio
from datetime import timedelta

from app.execution import trigger_fast, trigger_plans
from app.market_data import hub
from app.market_data.stream import Tick
from tests.test_auth_api import _session_factory, client
from tests.test_bsk_trig_basket_trigger import NIFTY, NOW, _body, _create, _orders, _plan, _ticks, setup  # noqa: F401


def _refresh():
    async def go():
        async with _session_factory() as session:
            return await trigger_fast.refresh(session)
    return asyncio.run(go())


def _fast(tenant_id, ticks, now=NOW):
    async def go():
        async with _session_factory() as session:
            return await trigger_plans.run(session, tenant_id, trigger_fast._no_rest, now=now, ticks=ticks, only_ltp=True)
    return asyncio.run(go())


def test_an_armed_index_trigger_is_watched_and_a_paused_one_is_not(setup):
    t, expiry, strike = setup
    plan = _create(t, _body(expiry, strike, kind="CROSS_ABOVE", level=25000.0))
    assert t["tenant_id"] in _refresh().get(NIFTY, set())
    client.post(f"/api/trigger-plans/{plan['id']}/pause", headers=t["headers"])
    assert t["tenant_id"] not in _refresh().get(NIFTY, set())


def test_the_fast_pass_fires_on_the_crossing_tick_once(setup):
    t, expiry, strike = setup
    plan = _create(t, _body(expiry, strike, kind="CROSS_ABOVE", level=25000.0))
    assert _fast(t["tenant_id"], _ticks(24990.0))["triggered"] == 0          # armed below the level
    out = _fast(t["tenant_id"], _ticks(25010.0, now=NOW + timedelta(seconds=1)), now=NOW + timedelta(seconds=1))
    assert out["triggered"] == 1 and _plan(plan["id"]).status == trigger_plans.DONE
    assert len(_orders(t["user_id"], plan["id"])) == 1                         # the basket's one leg, placed once
    again = _fast(t["tenant_id"], _ticks(25020.0, now=NOW + timedelta(seconds=2)), now=NOW + timedelta(seconds=2))
    assert again["triggered"] == 0 and len(_orders(t["user_id"], plan["id"])) == 1


def test_the_fast_pass_leaves_paused_and_non_index_plans_to_the_regular_pass(setup):
    t, expiry, strike = setup
    plan = _create(t, _body(expiry, strike, kind="GT", level=25000.0))
    client.post(f"/api/trigger-plans/{plan['id']}/pause", headers=t["headers"])
    assert _fast(t["tenant_id"], _ticks(25100.0))["checked"] == 0
    assert _plan(plan["id"]).status == trigger_plans.PAUSED


def test_a_watched_tick_wakes_the_loop_and_an_unwatched_one_does_not(monkeypatch):
    trigger_fast._pending.clear()
    trigger_fast.set_watched({NIFTY: {7}})

    async def go():
        trigger_fast._wake, trigger_fast._loop = asyncio.Event(), asyncio.get_running_loop()
        exch, sym = NIFTY.split(":")
        trigger_fast.on_tick(Tick(broker="x", exchange="BSE", symbol="SENSEX", ltp=1.0, exchange_ts=None, received_at=NOW))
        assert not trigger_fast._wake.is_set() and not trigger_fast._pending
        trigger_fast.on_tick(Tick(broker="x", exchange=exch, symbol=sym, ltp=25000.0, exchange_ts=None, received_at=NOW))
        assert trigger_fast._wake.is_set() and 7 in trigger_fast._pending
    asyncio.run(go())
    trigger_fast._pending.clear()
    trigger_fast.set_watched({})


def test_the_listener_never_raises():
    trigger_fast.on_tick(object())                                              # a malformed tick is logged, never raised


def test_every_hub_stream_carries_the_listener():
    class _S:
        listeners: list = []
        cache = None
        notify_listeners = True
        stop_on_auth_error = False
        on_state = None
    s = _S()
    s.listeners = []
    hub.DataHub().attach(s, "test:bsk-fast", "upstox")
    assert trigger_fast.on_tick in s.listeners


def test_bsk_feed_a_users_own_session_streams_his_armed_trigger_index(setup):
    """BSK-FEED: with byob the organisation has no stream of its own - his own broker session must carry the index his
    armed trigger watches (only his, never another user's), else the trigger never gets a tick and only waits."""
    t, expiry, strike = setup
    plan = _create(t, _body(expiry, strike, kind="CROSS_ABOVE", level=25000.0))

    def watched(user_id):
        async def go():
            async with _session_factory() as session:
                return await trigger_plans.watched_symbols(session, t["tenant_id"], user_id)
        return asyncio.run(go())

    assert ("NIFTY 50", "NSE") in watched(t["user_id"])
    assert watched(t["user_id"] + 10_000) == set()                         # another user's session: not his trigger
    client.post(f"/api/trigger-plans/{plan['id']}/pause", headers=t["headers"])
    assert watched(t["user_id"]) == set()                                  # paused: no longer streamed
