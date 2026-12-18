"""BSK-TRIG (owner 17 Dec; DECISIONS BSK-Q1..Q3): a saved basket executed on an index LTP trigger.

Proofs: crosses vs greater-than when the plan is armed already beyond the level; a cross after price comes back; fires once
on two concurrent passes; a stale tick never fires and sends ONE "trigger feed delayed" note; a basket the check refuses
places nothing and says why; LIVE is refused (PAPER only in this build); the armed index stays in the organisation's
stream; the route shapes; and the trigger index is independent of the legs (a NIFTY trigger places SENSEX legs).
"""
import asyncio
import json
import uuid
from datetime import UTC, datetime, time, timedelta

import pytest
from sqlalchemy import delete, select, update

from app.db.models import InstrumentRecord, OrderRecord, TriggerPlanRecord
from app.execution import trigger_plans
from tests.test_auth_api import _session_factory, client
from tests.test_fno1_chain_ticket import LOT, _contract, _expiry, _org_tenant, _price
from tests.test_z5_p1d_risk_by_default import _flag

NIFTY = "NSE:NIFTY 50"
SENSEX = "BSE:SENSEX"
# a market-hours instant (a weekday, 11:00 IST) so the delayed note can be sent
NOW = datetime(2026, 12, 16, 5, 30, tzinfo=UTC)


def _run(coro):
    return asyncio.run(coro)


def _ref() -> str:
    return uuid.uuid4().hex[:16]


_MADE: list[str] = []     # the BFO rows this module adds: removed at teardown (the instrument master's count is global)


def _sensex_contract(expiry, strike, right="CE") -> str:
    symbol = f"SENSEX{uuid.uuid4().hex[:6].upper()}{int(strike)}{right}"
    _MADE.append(symbol)

    async def go():
        async with _session_factory() as session:
            session.add(InstrumentRecord(broker="upstox", exchange="BFO", segment="BSE_FO", instrument_key=f"BSE_FO|{uuid.uuid4().hex[:10]}",
                                         tradingsymbol=symbol, name="SENSEX", underlying="SENSEX", instrument_type=right, expiry=expiry,
                                         strike=strike, lot_size=20, tick_size=0.05))
            await session.commit()
    _run(go())
    return symbol


@pytest.fixture
def setup(monkeypatch):
    t = _org_tenant("bsk")
    _flag(trigger_plans.FLAG, t["tenant_id"])
    expiry = _expiry()
    strike = 30050.0
    _contract(expiry, strike)
    _price(monkeypatch, 100.0)
    yield t, expiry, strike

    async def teardown():
        # Nothing this module arms or adds may reach later tests (the worker's stream, the instrument master's count).
        async with _session_factory() as session:
            await session.execute(update(TriggerPlanRecord).where(TriggerPlanRecord.tenant_id == t["tenant_id"],
                                                                   TriggerPlanRecord.status == trigger_plans.ARMED)
                                  .values(status="CANCELLED"))
            if _MADE:
                await session.execute(delete(InstrumentRecord).where(InstrumentRecord.tradingsymbol.in_(list(_MADE))))
                _MADE.clear()
            await session.commit()
    _run(teardown())


def _leg(expiry, strike, underlying="NIFTY", side="BUY", right="CE"):
    return {"underlying": underlying, "expiry": expiry.isoformat(), "strike": strike, "right": right, "side": side, "lots": 1}


def _body(expiry, strike, kind="CROSS_ABOVE", level=25000.0, legs=None, **kw):
    body = {"underlying": "NIFTY 50", "client_ref": _ref(), "condition": {"kind": kind, "level": level},
            "action": {"type": "BASKET", "basket_name": "My straddle", "legs": legs or [_leg(expiry, strike)], "product": "MIS"},
            "approval": "AUTO"}
    body.update(kw)
    return body


def _create(t, body, status=200):
    out = client.post("/api/trigger-plans", headers=t["headers"], json=body)
    assert out.status_code == status, out.text
    return out.json()


def _ticks(price, *, key=NIFTY, age=0.0, now=NOW):
    return {key: [price, (now - timedelta(seconds=age)).isoformat()]}


async def _no_rest(symbol, exchange="NSE"):
    raise AssertionError("an index trigger never reads the cycle's REST price")


def _pass(tenant_id, ticks, now=NOW):
    async def go():
        async with _session_factory() as session:
            return await trigger_plans.run(session, tenant_id, _no_rest, now=now, ticks=ticks)
    return _run(go())


def _plan(plan_id) -> TriggerPlanRecord:
    async def go():
        async with _session_factory() as session:
            return await session.get(TriggerPlanRecord, plan_id)
    return _run(go())


def _orders(user_id, plan_id):
    async def go():
        async with _session_factory() as session:
            return list(await session.scalars(select(OrderRecord).where(OrderRecord.idempotency_key.like(f"fno:{user_id}:plan-{plan_id}-%"))))
    return _run(go())


def _notes(user_id, title):
    from app.db.models import NotificationRecord

    async def go():
        async with _session_factory() as session:
            return list(await session.scalars(select(NotificationRecord).where(NotificationRecord.user_id == user_id,
                                                                               NotificationRecord.title.like(f"{title}%"))))
    return _run(go())


# --- the pure rule --------------------------------------------------------------------------------------------------------

def test_cross_needs_a_move_through_the_level_greater_than_holds_at_once():
    hit = trigger_plans.ltp_hit
    assert hit("GT", 25000, None, 25010) and not hit("GT", 25000, None, 25000)
    assert hit("LT", 25000, None, 24990) and not hit("LT", 25000, 24900, 25000)
    assert not hit("CROSS_ABOVE", 25000, None, 25010)              # first look: no move seen yet
    assert not hit("CROSS_ABOVE", 25000, 25005, 25010)             # already beyond: no cross
    assert hit("CROSS_ABOVE", 25000, 24995, 25000)
    assert hit("CROSS_BELOW", 25000, 25005, 24999) and not hit("CROSS_BELOW", 25000, 24990, 24980)


# --- arming beyond the level ----------------------------------------------------------------------------------------------

def test_cross_armed_beyond_waits_for_price_to_come_back_while_greater_than_fires_at_once(setup):
    t, expiry, strike = setup
    cross = _create(t, _body(expiry, strike, kind="CROSS_ABOVE"))
    greater = _create(t, _body(expiry, strike, kind="GT"))
    assert cross["condition"]["kind"] == "CROSS_ABOVE" and cross["mode"] == "PAPER" and cross["action"]["basket_name"] == "My straddle"
    _pass(t["tenant_id"], _ticks(25050.0))                         # armed while NIFTY is already above 25,000
    assert _plan(greater["id"]).status == "DONE"                     # greater than: fires at once
    row = _plan(cross["id"])
    assert row.status == "ARMED" and row.armed_side == "above"       # crosses above: waits
    _pass(t["tenant_id"], _ticks(25060.0, now=NOW + timedelta(seconds=1)), now=NOW + timedelta(seconds=1))
    assert _plan(cross["id"]).status == "ARMED"
    _pass(t["tenant_id"], _ticks(24990.0, now=NOW + timedelta(seconds=2)), now=NOW + timedelta(seconds=2))   # back below
    assert _plan(cross["id"]).status == "ARMED"
    _pass(t["tenant_id"], _ticks(25001.0, now=NOW + timedelta(seconds=3)), now=NOW + timedelta(seconds=3))   # crosses
    row = _plan(cross["id"])
    assert row.status == "DONE" and row.trigger_price == 25001.0
    result = json.loads(row.results_json)["BASKET"]
    assert result["status"] == "PLACED" and result["placed"] == 1 and result["legs"][0]["trade_id"]
    assert len(_orders(t["user_id"], cross["id"])) == 1


def test_fires_once_under_two_concurrent_passes(setup):
    t, expiry, strike = setup
    plan = _create(t, _body(expiry, strike, kind="GT"))

    async def both():
        async def one():
            async with _session_factory() as session:
                return await trigger_plans.run(session, t["tenant_id"], _no_rest, now=NOW, ticks=_ticks(25100.0))
        return await asyncio.gather(one(), one())
    _run(both())
    _pass(t["tenant_id"], _ticks(25100.0))
    assert _plan(plan["id"]).status == "DONE"
    assert len(_orders(t["user_id"], plan["id"])) == 1


# --- the feed ---------------------------------------------------------------------------------------------------------------

def test_a_stale_tick_never_fires_and_sends_one_delayed_note(setup, monkeypatch):
    t, expiry, strike = setup
    async def _open(session, now, exchange):
        return True
    monkeypatch.setattr(trigger_plans, "market_window", _open)     # an open market (operational window)
    plan = _create(t, _body(expiry, strike, kind="GT"))
    armed = _plan(plan["id"]).armed_at
    later = (armed if armed.tzinfo else armed.replace(tzinfo=UTC)) + timedelta(seconds=60)
    for s in range(3):
        at = later + timedelta(seconds=s)
        _pass(t["tenant_id"], _ticks(25100.0, age=60, now=at), now=at)        # a minute-old tick: never used
    row = _plan(plan["id"])
    assert row.status == "ARMED" and row.feed_note_at is not None
    assert client.get("/api/trigger-plans?action=BASKET", headers=t["headers"]).json()[0]["feed_state"] == "delayed"
    assert len(_notes(t["user_id"], trigger_plans.FEED_DELAYED_TITLE)) == 1
    at = later + timedelta(seconds=10)
    _pass(t["tenant_id"], _ticks(24900.0, now=at), now=at)                     # a fresh tick: live again, not met
    row = _plan(plan["id"])
    assert row.status == "ARMED" and row.feed_note_at is None and row.last_price == 24900.0


def test_no_delayed_note_on_an_exchange_holiday(setup, monkeypatch):
    t, expiry, strike = setup
    from app.market_data import calendar as cal
    day = datetime.now(UTC).astimezone(trigger_plans.IST).date() + timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    at = datetime.combine(day, time(11, 0), tzinfo=trigger_plans.IST).astimezone(UTC)   # a weekday inside the session hours
    plan = _create(t, _body(expiry, strike, kind="GT", valid_until=(at + timedelta(days=1)).isoformat()))

    async def _holiday(session, exchange="NSE", year=None):
        return {day}
    monkeypatch.setattr(cal, "family_holidays", _holiday)
    _pass(t["tenant_id"], _ticks(25100.0, age=60, now=at), now=at)            # stale tick on a holiday: no note
    assert _plan(plan["id"]).feed_note_at is None
    assert _notes(t["user_id"], trigger_plans.FEED_DELAYED_TITLE) == []

    async def _none(session, exchange="NSE", year=None):
        return set()
    monkeypatch.setattr(cal, "family_holidays", _none)
    _pass(t["tenant_id"], _ticks(25100.0, age=60, now=at), now=at)            # the same instant on a trading day: one note
    assert _plan(plan["id"]).feed_note_at is not None


# --- the basket --------------------------------------------------------------------------------------------------------------

def test_a_basket_the_check_refuses_places_nothing_and_says_why(setup):
    t, expiry, strike = setup
    unknown = _leg(expiry, 99950.0)                                    # no such contract: the whole basket is refused
    plan = _create(t, _body(expiry, strike, kind="GT", legs=[_leg(expiry, strike), unknown]))
    _pass(t["tenant_id"], _ticks(25100.0))
    row = _plan(plan["id"])
    assert row.status == "DONE" and "nothing placed" in row.note
    result = json.loads(row.results_json)["BASKET"]
    assert result["status"] == "REFUSED" and result["placed"] == 0 and result["reasons"]
    assert _orders(t["user_id"], plan["id"]) == []


def test_nifty_trigger_places_sensex_legs(setup):
    t, expiry, strike = setup
    sx_strike = 80000.0
    _sensex_contract(expiry, sx_strike)
    plan = _create(t, _body(expiry, strike, kind="CROSS_BELOW", level=25000.0, legs=[_leg(expiry, sx_strike, underlying="SENSEX")]))
    assert plan["watch_symbol"] == "NIFTY 50" and plan["action"]["legs"][0]["underlying"] == "SENSEX"
    _pass(t["tenant_id"], {**_ticks(25010.0), SENSEX: [81000.0, NOW.isoformat()]})
    later = NOW + timedelta(seconds=1)
    _pass(t["tenant_id"], {**_ticks(24995.0, now=later), SENSEX: [81000.0, later.isoformat()]}, now=later)   # NIFTY crosses
    row = _plan(plan["id"])
    assert row.status == "DONE" and row.trigger_price == 24995.0
    result = json.loads(row.results_json)["BASKET"]
    assert result["placed"] == 1 and "SENSEX" in (result["legs"][0]["label"] or "")
    assert len(_orders(t["user_id"], plan["id"])) == 1


# --- the routes ---------------------------------------------------------------------------------------------------------------

def test_live_is_refused_in_this_build(setup):
    t, expiry, strike = setup
    out = _create(t, _body(expiry, strike, mode="LIVE"), status=422)
    assert out["detail"] == trigger_plans.LIVE_NOT_YET


def test_route_shapes_and_defaults(setup):
    t, expiry, strike = setup
    plan = _create(t, _body(expiry, strike, kind="LT", level=24000.0))
    for key in ("armed_side", "last_price", "distance", "feed_state", "status", "results", "mode", "action", "valid_until"):
        assert key in plan
    assert plan["condition_words"] == "NIFTY is below 24000" and plan["feed_state"] == "live"
    assert datetime.fromisoformat(plan["valid_until"]) > datetime.now(UTC)           # default: the next 15:30 IST close
    listed = client.get("/api/trigger-plans?action=BASKET", headers=t["headers"]).json()
    assert [p["id"] for p in listed] == [plan["id"]]
    both = _create(t, {**_body(expiry, strike), "orders": [{"expiry": expiry.isoformat(), "strike": strike, "right": "CE", "side": "BUY",
                                                            "lots": 1, "order_type": "MARKET", "product": "MIS"}]}, status=422)
    assert "not both" in json.dumps(both)
    not_index = _create(t, {**_body(expiry, strike), "underlying": "RELIANCE"}, status=422)
    assert "NIFTY 50, NIFTY BANK or SENSEX" in not_index["detail"]
    paused = client.post(f"/api/trigger-plans/{plan['id']}/pause", headers=t["headers"])
    assert paused.status_code == 200 and paused.json()["status"] == "PAUSED"
    resumed = client.post(f"/api/trigger-plans/{plan['id']}/resume", headers=t["headers"]).json()
    assert resumed["status"] == "ARMED" and resumed["armed_side"] is None
    assert client.post(f"/api/trigger-plans/{plan['id']}/cancel", headers=t["headers"]).json()["status"] == "CANCELLED"


def test_the_armed_index_stays_in_the_stream(setup):
    t, expiry, strike = setup
    _create(t, _body(expiry, strike, underlying="SENSEX"))

    async def go():
        async with _session_factory() as session:
            return await trigger_plans.watched_symbols(session, t["tenant_id"])
    assert ("SENSEX", "BSE") in _run(go())
    assert LOT > 0


def test_ask_me_first_raises_one_proposal_and_his_approve_runs_the_basket(setup):
    from app.db.models import AiActionRecord, User
    from app.execution import approval
    t, expiry, strike = setup
    _flag("approval_only_entries", t["tenant_id"])
    plan = _create(t, _body(expiry, strike, kind="GT", approval="APPROVAL"))
    _pass(t["tenant_id"], _ticks(25100.0))
    row = _plan(plan["id"])
    assert row.status == "TRIGGERED" and _orders(t["user_id"], plan["id"]) == []              # nothing placed yet
    proposal_id = json.loads(row.results_json)["BASKET"]["proposal_id"]
    _pass(t["tenant_id"], _ticks(25200.0))                                                      # waiting: no second request

    async def approve():
        async with _session_factory() as session:
            assert len(list(await session.scalars(select(AiActionRecord).where(
                AiActionRecord.idempotency_key == f"plan:{plan['id']}:basket")))) == 1
            action = await session.get(AiActionRecord, proposal_id)
            action.status = "APPROVED"
            await session.commit()
            user = await session.get(User, t["user_id"])

            async def lookup(symbol, exchange="NFO"):
                return 100.0
            return await approval.execute_entry(session, action, user, price_lookup=lookup)
    done = _run(approve())
    assert done.status == "EXECUTED", done.result
    _pass(t["tenant_id"], _ticks(25200.0))
    row = _plan(plan["id"])
    assert row.status == "DONE" and json.loads(row.results_json)["BASKET"]["placed"] == 1
    assert len(_orders(t["user_id"], plan["id"])) == 1


def test_result_words_are_the_fire_note():
    from app.execution import trigger_plans as tp
    action = {"basket_name": "Bear call", "legs": [{}, {}]}
    assert tp.basket_words(action, {"started": True}) is None
    assert tp.basket_words(action, {"settled": True, "placed": 2}) == "Basket Bear call: 2 of 2 leg(s) placed"
    assert tp.basket_words(action, {"settled": True, "placed": 0, "reasons": ["Margin short"]}) == \
        "Basket Bear call: nothing placed - Margin short"


# --- BSK-CHG (owner 18 Dec): "Change" on an armed / paused basket trigger ---------------------------------------------------

def test_change_moves_index_condition_and_level_and_keeps_the_basket(setup):
    t, expiry, strike = setup
    plan = _create(t, _body(expiry, strike, kind="CROSS_ABOVE", level=25000.0))
    before = _plan(plan["id"])
    out = client.patch(f"/api/trigger-plans/{plan['id']}/trigger", headers=t["headers"],
                       json={"underlying": "SENSEX", "condition": {"kind": "LT", "level": 81000.0}})
    assert out.status_code == 200, out.text
    got = out.json()
    assert got["underlying"] == "SENSEX" and got["watch_symbol"] == "SENSEX" and got["watch_exchange"] == "BSE"
    assert got["condition"]["kind"] == "LT" and got["condition"]["level"] == 81000.0 and got["status"] == "ARMED"
    assert got["action"] == json.loads(before.action_json)                       # legs, product, exits: unchanged
    assert got["approval"] == before.approval and got["valid_until"] == trigger_plans._utc(before.valid_until).isoformat()
    assert got["armed_side"] is None and got["last_price"] is None              # armed afresh


def test_change_keeps_a_paused_trigger_paused_and_refuses_a_finished_one(setup):
    t, expiry, strike = setup
    plan = _create(t, _body(expiry, strike))
    client.post(f"/api/trigger-plans/{plan['id']}/pause", headers=t["headers"])
    out = client.patch(f"/api/trigger-plans/{plan['id']}/trigger", headers=t["headers"],
                       json={"underlying": "NIFTY 50", "condition": {"kind": "CROSS_BELOW", "level": 24800.0}})
    assert out.status_code == 200 and out.json()["status"] == "PAUSED" and out.json()["condition"]["level"] == 24800.0
    client.post(f"/api/trigger-plans/{plan['id']}/cancel", headers=t["headers"])
    gone = client.patch(f"/api/trigger-plans/{plan['id']}/trigger", headers=t["headers"],
                        json={"underlying": "NIFTY 50", "condition": {"kind": "GT", "level": 25100.0}})
    assert gone.status_code == 422 and "can no longer be edited" in gone.json()["detail"]


def test_change_refuses_a_non_index_and_a_non_ltp_condition(setup):
    t, expiry, strike = setup
    plan = _create(t, _body(expiry, strike))
    bad = client.patch(f"/api/trigger-plans/{plan['id']}/trigger", headers=t["headers"],
                       json={"underlying": "RELIANCE", "condition": {"kind": "GT", "level": 2500.0}})
    assert bad.status_code == 422
    price = client.patch(f"/api/trigger-plans/{plan['id']}/trigger", headers=t["headers"],
                         json={"underlying": "NIFTY 50", "condition": {"kind": "PRICE", "level": 25000.0, "side": "ABOVE", "mode": "TOUCH"}})
    assert price.status_code == 422
    assert _plan(plan["id"]).underlying == "NIFTY"                               # nothing changed


def test_another_member_cannot_change_his_trigger(setup):
    t, expiry, strike = setup
    plan = _create(t, _body(expiry, strike))
    other = _org_tenant("bsk-other")
    _flag(trigger_plans.FLAG, other["tenant_id"])
    out = client.patch(f"/api/trigger-plans/{plan['id']}/trigger", headers=other["headers"],
                       json={"underlying": "NIFTY 50", "condition": {"kind": "GT", "level": 1.0}})
    assert out.status_code == 404
