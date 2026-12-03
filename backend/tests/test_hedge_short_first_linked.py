"""Owner 3 Dec: "broker che niyam paper trade la pn lagu kr aani basket aso wa manual niyam sarkhech asnar na".

Option legs placed as separate orders (no basket, no strategy structure) on the same underlying and expiry are one group
for the exit order (any expiry: a calendar spread, owner 3 Dec), exactly like a basket's legs, in PAPER and LIVE alike: his own stop reached on a bought (hedge) leg
closes the sold legs first, then the hedge - never the hedge alone while a sold leg is open (the broker refuses that).
A leg of another underlying or the other side (CE / PE) is not touched; a sold leg's own stop still closes that leg only.
"""
import asyncio
import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select

from app.db.models import TradeRecord
from app.paper import fno_groups
from app.trading import position_monitor as pm
from tests.test_auth_api import _session_factory
from tests.test_terminal_t1 import _trade, _who

EXPIRY = date(2031, 12, 3)


def _run(coro):
    return asyncio.run(coro)


def _leg(who, strike, right, direction, *, stop, expiry=EXPIRY, underlying="SENSEX", price=40.0) -> tuple[int, str]:
    symbol = f"{underlying} {strike} {right} {uuid.uuid4().hex[:4].upper()}"
    tid = _trade(who, symbol=symbol, instrument_kind="OPTION", exchange="BFO", expiry=expiry, underlying_symbol=underlying,
                 direction=direction, entry_price=price, quantity=20.0, stop_loss=stop, holding="SWING",
                 entry_time=datetime.now(timezone.utc) - timedelta(minutes=30))
    return tid, symbol


def _sweep(tenant_id, prices):
    async def lookup(symbol, exchange):
        return prices[symbol]

    async def go():
        async with _session_factory() as session:
            return await pm.monitor_open_positions(session, tenant_id, lookup)
    return _run(go())


def _rows(tenant_id) -> dict[int, TradeRecord]:
    async def go():
        async with _session_factory() as session:
            return {t.id: t for t in await session.scalars(select(TradeRecord).where(TradeRecord.tenant_id == tenant_id))}
    return _run(go())


def test_a_separate_order_hedge_at_its_own_stop_closes_the_short_first():
    who = _who("link")
    short, s_sym = _leg(who, 83500, "CE", "SHORT", stop=0.0, price=60.0)
    hedge, h_sym = _leg(who, 83800, "CE", "LONG", stop=5.0, price=12.0)
    cal, c_sym = _leg(who, 83600, "CE", "SHORT", stop=0.0, price=50.0, expiry=EXPIRY - timedelta(days=7))   # calendar
    other, o_sym = _leg(who, 83000, "PE", "SHORT", stop=0.0, price=60.0)
    _sweep(who["tenant_id"], {s_sym: 30.0, h_sym: 5.0, c_sym: 20.0, o_sym: 50.0})
    rows = _rows(who["tenant_id"])
    assert rows[short].exit_time is not None and rows[hedge].exit_time is not None
    assert rows[short].exit_time <= rows[hedge].exit_time                       # the sold leg first, as the broker needs
    assert "whole basket" in rows[hedge].exit_reason and "whole basket" in rows[short].exit_reason
    assert rows[cal].exit_time is not None and rows[cal].exit_time <= rows[hedge].exit_time   # the calendar short too
    assert rows[other].exit_time is None                                         # the other side: not this group


def test_the_one_tick_stand_in_never_closes_a_separate_order_hedge():
    who = _who("tick")
    short, s_sym = _leg(who, 83500, "CE", "SHORT", stop=0.0, price=60.0)
    hedge, h_sym = _leg(who, 83800, "CE", "LONG", stop=0.05, price=12.0)       # no stop of his: one tick
    _sweep(who["tenant_id"], {s_sym: 30.0, h_sym: 0.05})
    rows = _rows(who["tenant_id"])
    assert rows[short].exit_time is None and rows[hedge].exit_time is None


def test_a_sold_legs_own_stop_closes_that_leg_only():
    who = _who("shortstop")
    short, s_sym = _leg(who, 83500, "CE", "SHORT", stop=90.0, price=60.0)
    hedge, h_sym = _leg(who, 83800, "CE", "LONG", stop=5.0, price=12.0)
    _sweep(who["tenant_id"], {s_sym: 95.0, h_sym: 20.0})
    rows = _rows(who["tenant_id"])
    assert rows[short].exit_time is not None and rows[hedge].exit_time is None


def test_the_link_key_and_the_manual_group():
    t = TradeRecord(instrument_kind="OPTION", user_id=7, mode="PAPER", underlying_symbol="sensex", expiry=EXPIRY)
    t.symbol = "SENSEX 83800 CE 03 DEC 31"
    assert fno_groups.linked_key(t) == "link:7:PAPER:SENSEX:CE"
    t.symbol = "SENSEX 83800 PE 03 DEC 31"
    assert fno_groups.linked_key(t).endswith(":PE")                             # a bought PE never protects a sold CE
    assert fno_groups.linked_key(TradeRecord(instrument_kind="FUTURE", user_id=7, mode="PAPER", underlying_symbol="SENSEX", expiry=EXPIRY)) is None
    assert fno_groups.linked_key(TradeRecord(instrument_kind="OPTION", user_id=7, mode="PAPER", underlying_symbol="SENSEX", expiry=EXPIRY,
                                             leg_group_id="g1")) is None
    who = _who("group")
    short, _ = _leg(who, 83500, "CE", "SHORT", stop=0.0)
    hedge, _ = _leg(who, 83800, "CE", "LONG", stop=5.0)
    _leg(who, 25600, "CE", "SHORT", stop=0.0, underlying="NIFTY")              # another underlying: not linked
    _leg(who, 83000, "PE", "SHORT", stop=0.0)                                   # the other side: not linked

    async def go():
        async with _session_factory() as session:
            ref, legs = await fno_groups.group_of(session, await session.get(TradeRecord, hedge))
            return ref, {leg.id for leg in legs}, fno_groups.hedge_warning(await session.get(TradeRecord, hedge), legs)
    ref, ids, warning = _run(go())
    assert ref is None and ids == {short, hedge}
    assert warning and "Exit the whole group" in warning                         # the manual exit warns as for a basket
