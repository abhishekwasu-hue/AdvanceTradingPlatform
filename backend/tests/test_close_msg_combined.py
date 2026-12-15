"""CLOSE-MSG (owner order): legs closed together send ONE message for the position, built from the legs as booked.

Proofs: a two-leg combined stop-loss and a four-leg combined target -> exactly one message with every leg and the net
values (sum checks); "Exit the whole group" (close_group) -> one message; a leg left open -> the problem alert and no
"closed" summary; a single leg keeps its own message (INFO on a loss); no "[WARNING]" on a planned loss exit; the in-app
record and the Telegram text carry the same title and message.
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta
from types import SimpleNamespace

from sqlalchemy import select

from app.alerts.dispatcher import render_text
from app.db.models import NotificationRecord, TradeRecord
from app.execution import group_exits as gx
from app.trading import close_message
from app.trading import position_monitor as pm
from tests.test_auth_api import _session_factory as pm_session
from tests.test_cx_group_exits import NOW, _arm, _no_live_exits_left, _org, _pass  # noqa: F401 - the fixture is autouse
from tests.test_trading_worker import STRATEGY


def _run(coro):
    return asyncio.run(coro)


def _leg(t, symbol, direction, entry, *, group, strategy, quantity=50) -> int:
    async def go():
        async with pm_session() as session:
            trade = TradeRecord(tenant_id=t["tenant_id"], user_id=t["user_id"], mode="PAPER", strategy_id=STRATEGY, symbol=symbol,
                                exchange="NFO", direction=direction, entry_price=entry, quantity=quantity,
                                stop_loss=entry * (3 if direction == "SHORT" else 0.1),
                                target1=entry * (0.1 if direction == "SHORT" else 3), target2=entry * (0.05 if direction == "SHORT" else 4),
                                leg_role="SHORT" if direction == "SHORT" else "LONG", option_strategy=strategy,
                                leg_group_id=group, instrument_kind="OPTION", underlying_symbol="NIFTY",
                                entry_time=NOW - timedelta(minutes=30))
            session.add(trade)
            await session.commit()
            return trade.id
    return _run(go())


def _notes(t):
    async def go():
        async with pm_session() as session:
            return list(await session.scalars(select(NotificationRecord).where(NotificationRecord.tenant_id == t["tenant_id"])
                                              .order_by(NotificationRecord.id)))
    return _run(go())


def _trades(ids):
    async def go():
        async with pm_session() as session:
            return [await session.get(TradeRecord, i) for i in ids]
    return _run(go())


def _exits(t):
    return [n for n in _notes(t) if n.event_type == "EXIT"]


def _check_summary(note, trades):
    """Every leg line, the net P&L = the sum of the legs' booked P&L, INFO, the Telegram text = the in-app record."""
    for leg in trades:
        side = "SELL" if leg.direction == "SHORT" else "BUY"
        assert f"{side} {leg.symbol}: {leg.entry_price:,.2f} -> {leg.exit_price:,.2f}, P&L {leg.pnl:+,.2f}" in note.message
    net = round(sum(leg.pnl for leg in trades), 2)
    assert f"Net P&L (after charges): {net:+,.2f}" in note.message
    assert "Mode: PAPER" in note.message and "Exit time: " in note.message
    assert note.severity == "INFO"
    plain, html_body = render_text(note)
    assert plain.startswith(f"[INFO] {note.title}\n{note.message}\n") and "[WARNING]" not in plain
    assert note.title in html_body


def test_two_leg_combined_stop_loss_sends_one_message_with_both_legs():
    t = _org()
    group = f"g-{uuid.uuid4().hex[:8]}"
    short = _leg(t, "CMAPE100", "SHORT", 100.0, group=group, strategy="BULL_PUT_SPREAD")
    hedge = _leg(t, "CMAPE90", "LONG", 40.0, group=group, strategy="BULL_PUT_SPREAD")
    _arm(t, [short, hedge], measure=gx.MTM_INR, sl_value=1000.0)
    _pass(t, {"CMAPE100": 130.0, "CMAPE90": 45.0})
    trades = _trades([short, hedge])
    assert all(leg.exit_time is not None for leg in trades)
    exits = _exits(t)
    assert len(exits) == 1                                            # no per-leg message, no second group message
    note = exits[0]
    assert note.title == "Bull put spread closed - Combined stop-loss"
    _check_summary(note, trades)
    assert sum(leg.pnl for leg in trades) < 0                         # a loss, still a planned exit: INFO
    assert "Net credit at entry: 60.00" in note.message               # 100 - 40
    assert "Combined value at exit: 85.00" in note.message            # 130 - 45
    assert "Combined exit fired on combined P&L ₹-1,250.00 (stop-loss level ₹-1,000.00)" in note.message
    assert note.related_trade_id == short and not [n for n in _notes(t) if n.severity in ("WARNING", "CRITICAL")]


def test_four_leg_combined_target_sends_one_message_with_every_leg():
    t = _org()
    group = f"g-{uuid.uuid4().hex[:8]}"
    ids = [_leg(t, "CMBCE200", "SHORT", 100.0, group=group, strategy="IRON_CONDOR"),
           _leg(t, "CMBCE210", "LONG", 40.0, group=group, strategy="IRON_CONDOR"),
           _leg(t, "CMBPE180", "SHORT", 90.0, group=group, strategy="IRON_CONDOR"),
           _leg(t, "CMBPE170", "LONG", 35.0, group=group, strategy="IRON_CONDOR")]
    _arm(t, ids, now_value=115.0, measure=gx.NET_PREMIUM, target_value=60.0)
    _pass(t, {"CMBCE200": 50.0, "CMBCE210": 20.0, "CMBPE180": 40.0, "CMBPE170": 15.0})
    trades = _trades(ids)
    assert all(leg.exit_time is not None for leg in trades)
    exits = _exits(t)
    assert len(exits) == 1
    note = exits[0]
    assert note.title == "Iron condor closed - Combined target"
    _check_summary(note, trades)
    assert "Net credit at entry: 115.00" in note.message              # 100 - 40 + 90 - 35
    assert "Combined value at exit: 55.00 (fired at 55.00, target level 60.00)" in note.message
    lines = note.message.splitlines()
    assert [line.split(" ")[0] for line in lines[:4]] == ["SELL", "SELL", "BUY", "BUY"]     # sold legs first, as closed


def test_exit_the_whole_group_sends_one_message():
    t = _org()
    group = f"g-{uuid.uuid4().hex[:8]}"
    short = _leg(t, "CMCCE300", "SHORT", 80.0, group=group, strategy="BEAR_CALL_SPREAD")
    hedge = _leg(t, "CMCCE310", "LONG", 30.0, group=group, strategy="BEAR_CALL_SPREAD")

    async def go():
        async with pm_session() as session:
            legs = [await session.get(TradeRecord, i) for i in (short, hedge)]
            return await pm.close_group(session, legs, {short: 50.0, hedge: 20.0}, "Exit the whole group (live price)",
                                        broker=None, user_id=t["user_id"])
    outcomes = _run(go())
    assert all(o.closed for o in outcomes)
    exits = _exits(t)
    assert len(exits) == 1 and exits[0].title == "Bear call spread closed - Exit the whole group (live price)"
    _check_summary(exits[0], _trades([short, hedge]))
    assert "Combined value at exit: 30.00" in exits[0].message and "fired" not in exits[0].message


def test_a_leg_left_open_sends_the_problem_alert_and_no_closed_summary():
    t = _org()
    group = f"g-{uuid.uuid4().hex[:8]}"
    short = _leg(t, "CMDPE100", "SHORT", 100.0, group=group, strategy="BULL_PUT_SPREAD")
    hedge = _leg(t, "CMDPE90", "LONG", 40.0, group=group, strategy="BULL_PUT_SPREAD")

    async def go():
        async with pm_session() as session:
            legs = [await session.get(TradeRecord, i) for i in (short, hedge)]
            return await pm.close_group(session, legs, {hedge: 45.0}, "Exit the whole group (live price)", broker=None,
                                        user_id=t["user_id"])        # the short has no price: it stays open
    outcomes = _run(go())
    assert not any(o.closed for o in outcomes)
    notes = _notes(t)
    assert not [n for n in notes if n.event_type == "EXIT"]          # no false "closed" message
    assert [n.severity for n in notes if n.title.startswith("Short leg not closed")] == ["CRITICAL"]


def test_a_wing_left_open_keeps_the_short_legs_own_message_and_no_summary():
    t = _org()
    group = f"g-{uuid.uuid4().hex[:8]}"
    short = _leg(t, "CMEPE100", "SHORT", 100.0, group=group, strategy="BULL_PUT_SPREAD")
    hedge = _leg(t, "CMEPE90", "LONG", 40.0, group=group, strategy="BULL_PUT_SPREAD")

    async def go():
        async with pm_session() as session:
            legs = [await session.get(TradeRecord, i) for i in (short, hedge)]
            return await pm.close_group(session, legs, {short: 120.0}, "Exit the whole group (live price)", broker=None,
                                        user_id=t["user_id"])
    _run(go())
    exits = _exits(t)
    assert [n.title for n in exits] == ["SHORT position closed: CMEPE100"]
    assert not any(" closed - " in n.title for n in _notes(t))


def test_single_leg_keeps_its_message_and_a_planned_loss_is_not_a_warning():
    t = _org()
    trade_id = _leg(t, "CMFPE100", "SHORT", 100.0, group=None, strategy=None)

    async def go():
        async with pm_session() as session:
            trade = await session.get(TradeRecord, trade_id)
            return await pm.close_position(session, trade, 130.0, "Stop Loss", broker=None, user_id=t["user_id"])
    assert _run(go()).closed
    exits = _exits(t)
    assert len(exits) == 1
    trade = _trades([trade_id])[0]
    assert exits[0].title == "SHORT position closed: CMFPE100"
    assert exits[0].message == f"Stop Loss at 130.0, P&L {trade.pnl}" and trade.pnl < 0           # the wording as before
    assert exits[0].severity == "INFO" and render_text(exits[0])[0].startswith("[INFO] ")


def test_summary_sums_and_names_without_a_database():
    legs = [SimpleNamespace(id=2, symbol="X PE", direction="SHORT", leg_role="SHORT", entry_price=100.0, exit_price=130.0,
                            quantity=50, pnl=-1520.5, option_strategy="CUSTOM", exit_time=NOW, mode="PAPER"),
            SimpleNamespace(id=1, symbol="Y PE", direction="LONG", leg_role="LONG", entry_price=40.0, exit_price=45.0,
                            quantity=50, pnl=230.25, option_strategy="CUSTOM", exit_time=NOW, mode="PAPER")]
    title, message = close_message.summary(legs, "Vision plan void (test)")
    assert title == "Custom structure closed - Vision plan void (test)"
    assert message.splitlines()[0] == "SELL X PE: 100.00 -> 130.00, P&L -1,520.50"
    assert "Net P&L (after charges): -1,290.25" in message
    assert close_message.structure_name([SimpleNamespace(option_strategy=None)]) == "Position"
    assert close_message.leg_severity(SimpleNamespace(broker_uncertain="unknown")) == "WARNING"
