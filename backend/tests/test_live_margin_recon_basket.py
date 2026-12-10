"""Owner 1 Dec: three LIVE safety fixes.

1. LIVE margin first: a LIVE ticket order whose broker margin covers fewer lots than he asked is REFUSED (nothing sent),
   never sent smaller; a LIVE basket checks his broker's margin for the WHOLE basket (hedge benefit counted) before the
   first leg goes out.
2. A LIVE position he closed in his broker app is booked closed by reconciliation when the broker's book proves it (the
   closing fill), at that fill's price; without the proof it stays flagged for a person, as before.
3. A basket's bought (hedge) leg is never closed alone by an automatic exit while a sold leg of the basket is open: the
   one-tick "no stop" stand-in never fires on it, his own rule on it closes the whole basket (shorts first); the stop
   guard never invents a broker stop for a position without a stop of his own.
"""
import asyncio
import random
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.brokers.models import BrokerOrderStatus, BrokerPosition, MarginInfo
from app.core.enums import OrderSide
from app.db.models import Tenant, TradeRecord
from app.paper import fno_basket
from app.reconciliation import service as recon
from app.reconciliation.models import ReconciliationStatus
from app.trading import position_monitor as pm
from app.trading import stop_guard
from tests.test_auth_api import _session_factory
from tests.test_fno1_chain_ticket import _body, _place, _price
from tests.test_fno2_basket import condor  # noqa: F401 - the fixture
from tests.test_m96_ticket_live import _orders, _ref, _Spy, _switches, setup  # noqa: F401 - the fixture
from tests.test_tt8_basket_group import _basket, _trades


def _run(coro):
    return asyncio.run(coro)


# --- 1. LIVE margin -----------------------------------------------------------------------------------------------------

def test_a_live_order_short_of_margin_for_all_its_lots_is_refused_not_sent_smaller(setup, monkeypatch):  # noqa: F811
    t, expiry, strike, _, spy = setup
    _price(monkeypatch, 60.0)
    spy.ltp = 60.0

    async def margins():                 # one lot (60 x 75 = 4,500) fits, two do not
        return MarginInfo(available_cash=6000.0, available_margin=6000.0, used_margin=0.0, total_margin=6000.0)
    monkeypatch.setattr(spy, "get_margins", margins)
    _switches(t, live_on=True, granted=True, lock=False)
    placed = _place(t, _body(expiry, strike, mode="LIVE", lots=2, product="NRML", client_ref=_ref()))
    assert placed["status"] == "REFUSED", placed
    assert spy.placed == []                                         # nothing reached his broker
    assert "not enough margin at your broker" in placed["reasons"][0] and "150 of the 150" not in placed["reasons"][0]
    assert any(o.status == "REJECTED" for o in _orders(t["tenant_id"]))


class _BasketBroker:
    name = "upstox"

    def __init__(self, required, available, fail=False):
        self.required, self.available, self.fail, self.asked = required, available, fail, []

    async def get_basket_margin(self, orders):
        self.asked.append(list(orders))
        return None if self.required is None else type("M", (), {"required": self.required, "without_hedge": self.required * 3})()

    async def get_margins(self):
        if self.fail:
            raise RuntimeError("down")
        return MarginInfo(available_cash=self.available, available_margin=self.available, used_margin=0.0, total_margin=self.available)


def _rows():
    contract = {"tradingsymbol": "NIFTYTESTCE", "exchange": "NFO"}
    return [{"seq": 1, "leg": 0, "label": "hedge", "side": "BUY", "lots": 1, "units": 75, "contract": contract},
            {"seq": 2, "leg": 1, "label": "short", "side": "SELL", "lots": 1, "units": 75, "contract": contract}]


@pytest.fixture
def no_safety(monkeypatch):
    from app.risk_engine import routes

    async def cfg(tenant_id, session):
        return None
    monkeypatch.setattr(routes, "get_tenant_risk_config", cfg)


def test_the_whole_basket_is_checked_against_his_broker_margin_before_any_leg(no_safety):
    user = type("U", (), {"tenant_id": 1})()
    short, checked = _run(fno_basket.live_margin_refusal(None, user, _rows(), "NRML", _BasketBroker(90_000.0, 50_000.0)))
    assert checked and short is not None and "90,000" in short and "50,000" in short and "Nothing was sent" in short
    broker = _BasketBroker(40_000.0, 50_000.0)
    assert _run(fno_basket.live_margin_refusal(None, user, _rows(), "NRML", broker)) == (None, True)
    assert [o.transaction_type for o in broker.asked[0]] == [OrderSide.BUY, OrderSide.SELL]     # one call, every leg
    # the available margin cannot be read: uncertain fails safe
    short, checked = _run(fno_basket.live_margin_refusal(None, user, _rows(), "NRML", _BasketBroker(40_000.0, 0.0, fail=True)))
    assert checked and short and "could not be read" in short
    # no basket number from the broker: each leg keeps its own check, as before
    assert _run(fno_basket.live_margin_refusal(None, user, _rows(), "NRML", _BasketBroker(None, 50_000.0))) == (None, False)


# --- 2. closed at the broker --------------------------------------------------------------------------------------------

def _live_trade(tenant_id, user_id, *, symbol, direction="LONG", qty=20.0, entry=100.0, minutes_ago=30, sl_order_id=None):
    async def go():
        async with _session_factory() as session:
            trade = TradeRecord(tenant_id=tenant_id, user_id=user_id, strategy_id="manual", symbol=symbol, direction=direction, mode="LIVE",
                                entry_price=entry, quantity=qty, stop_loss=0.0, instrument_kind="OPTION", exchange="BFO",
                                entry_time=datetime.now(timezone.utc) - timedelta(minutes=minutes_ago), sl_order_id=sl_order_id)
            session.add(trade)
            await session.commit()
            return trade.id
    return _run(go())


class _ReconBroker:
    name = "upstox"

    def __init__(self, book, positions=()):
        self.book, self.positions, self.cancelled = book, list(positions), []

    async def get_positions(self):
        return self.positions

    async def get_order_book(self):
        return self.book

    async def cancel_order(self, order_id):
        self.cancelled.append(order_id)


def _order(oid, symbol, side, qty, price, status="COMPLETE", minutes_ago=5, order_type="MARKET"):
    return BrokerOrderStatus(order_id=oid, symbol=symbol, transaction_type=side, quantity=qty, filled_quantity=qty if status == "COMPLETE" else 0,
                             order_type=order_type, status=status, average_price=price if status == "COMPLETE" else None,
                             placed_at=datetime.now(timezone.utc) - timedelta(minutes=minutes_ago))


def _tenant():
    from tests.test_fno1_chain_ticket import _org_tenant
    return _org_tenant(f"rc{random.randrange(10**6)}")


def _reconcile(tenant_id, broker):
    async def go():
        async with _session_factory() as session:
            tenant = await session.get(Tenant, tenant_id)
            report = await recon.run_reconciliation(session, tenant, "upstox", broker, source="worker", settle=False)
            trades = list(await session.scalars(select(TradeRecord).where(TradeRecord.tenant_id == tenant_id)))
            return report, {t.id: t for t in trades}
    return _run(go())


def test_a_position_he_closed_in_his_broker_app_is_booked_closed_at_that_fill():
    t = _tenant()
    symbol = f"SENSEX{uuid.uuid4().hex[:6].upper()}CE"
    trade_id = _live_trade(t["tenant_id"], t["user_id"], symbol=symbol, sl_order_id="SL-1")
    broker = _ReconBroker([_order("ENTRY", symbol, OrderSide.BUY, 20, 100.0, minutes_ago=29),
                           _order("MANUAL", symbol, OrderSide.SELL, 20, 130.0),
                           _order("SL-1", symbol, OrderSide.SELL, 20, None, status="TRIGGER PENDING", order_type="SL-M")])
    report, trades = _reconcile(t["tenant_id"], broker)
    trade = trades[trade_id]
    assert trade.exit_time is not None and trade.exit_price == 130.0 and trade.exit_reason == recon.CLOSED_AT_BROKER
    assert broker.cancelled == ["SL-1"]                         # a stop left behind would open a new position
    assert [i.status for i in report.items] == [ReconciliationStatus.MATCHED] and report.mismatched_count == 0


@pytest.mark.parametrize("book", [
    [],                                                                         # closed on an earlier day: no proof today
    [("MANUAL", OrderSide.SELL, 10, 130.0, "COMPLETE")],                        # covers half of it
    [("MANUAL", OrderSide.SELL, 20, 130.0, "COMPLETE"), ("OPEN", OrderSide.BUY, 20, None, "OPEN")],   # something still works
])
def test_without_the_proof_it_stays_flagged_for_a_person(book):
    t = _tenant()
    symbol = f"SENSEX{uuid.uuid4().hex[:6].upper()}PE"
    trade_id = _live_trade(t["tenant_id"], t["user_id"], symbol=symbol)
    broker = _ReconBroker([_order(o, symbol, s, q, p, status=st) for o, s, q, p, st in book])
    report, trades = _reconcile(t["tenant_id"], broker)
    assert trades[trade_id].exit_time is None
    assert [i.status for i in report.items] == [ReconciliationStatus.MISSING_AT_BROKER]


def test_a_position_still_held_at_the_broker_is_never_booked_closed():
    t = _tenant()
    symbol = f"SENSEX{uuid.uuid4().hex[:6].upper()}CE"
    trade_id = _live_trade(t["tenant_id"], t["user_id"], symbol=symbol)
    broker = _ReconBroker([_order("OTHER", symbol, OrderSide.SELL, 20, 130.0)],
                          positions=[BrokerPosition(symbol=symbol, exchange="BFO", quantity=20, average_price=100.0)])
    _, trades = _reconcile(t["tenant_id"], broker)
    assert trades[trade_id].exit_time is None


# --- 3. basket legs: never a hedge alone ---------------------------------------------------------------------------------

def _sweep(tenant_id, prices):
    async def lookup(symbol, exchange):
        return prices[symbol]

    async def go():
        async with _session_factory() as session:
            return await pm.monitor_open_positions(session, tenant_id, lookup)
    return _run(go())


def _set(tenant_id, symbol, **values):
    async def go():
        async with _session_factory() as session:
            trade = await session.scalar(select(TradeRecord).where(TradeRecord.tenant_id == tenant_id, TradeRecord.symbol == symbol))
            for k, v in values.items():
                setattr(trade, k, v)
            await session.commit()
    _run(go())


def test_a_basket_hedge_at_one_tick_is_not_closed_alone(condor):  # noqa: F811 - the fixture
    t, _, legs = _basket(condor, "tick")
    sym = {k: v[2] for k, v in legs.items()}
    hedges = {tr.symbol: tr for tr in _trades(t["tenant_id"]) if tr.leg_role == "LONG"}
    assert all(not pm.has_own_stop(h) for h in hedges.values())       # the basket sent them without a stop of his
    _sweep(t["tenant_id"], {sym["long_put"]: 0.05, sym["long_call"]: 0.05, sym["short_put"]: 80.0, sym["short_call"]: 80.0})
    assert all(tr.exit_time is None for tr in _trades(t["tenant_id"]))      # before: both hedges closed on the stand-in


def test_his_own_rule_on_a_basket_hedge_closes_the_whole_basket_shorts_first(condor):  # noqa: F811 - the fixture
    t, _, legs = _basket(condor, "own")
    sym = {k: v[2] for k, v in legs.items()}
    _set(t["tenant_id"], sym["long_put"], stop_loss=30.0)              # his own premium stop on one hedge
    _sweep(t["tenant_id"], {sym["long_put"]: 25.0, sym["long_call"]: 40.0, sym["short_put"]: 80.0, sym["short_call"]: 80.0})
    rows = _trades(t["tenant_id"])
    assert all(tr.exit_time is not None for tr in rows)
    shorts = [tr.exit_time for tr in rows if tr.leg_role == "SHORT"]
    longs = [tr.exit_time for tr in rows if tr.leg_role == "LONG"]
    assert max(shorts) <= min(longs)
    assert all("whole basket" in (tr.exit_reason or "") for tr in rows)


def test_a_sold_legs_own_stop_still_closes_that_leg_only(condor):  # noqa: F811 - the fixture
    t, _, legs = _basket(condor, "short")
    sym = {k: v[2] for k, v in legs.items()}
    _sweep(t["tenant_id"], {sym["long_put"]: 40.0, sym["long_call"]: 40.0, sym["short_put"]: 125.0, sym["short_call"]: 80.0})
    closed = [tr.symbol for tr in _trades(t["tenant_id"]) if tr.exit_time is not None]
    assert closed == [sym["short_put"]]                       # a short closed alone leaves only bought legs: no margin at risk


def test_the_stop_guard_never_invents_a_broker_stop():
    def trade(direction, stop, kind="OPTION"):
        return TradeRecord(direction=direction, stop_loss=stop, instrument_kind=kind)
    assert not pm.has_own_stop(trade("LONG", 0.05)) and not pm.has_own_stop(trade("SHORT", 0.0))
    assert pm.has_own_stop(trade("LONG", 30.0)) and pm.has_own_stop(trade("SHORT", 120.0)) and pm.has_own_stop(trade("LONG", 0.05, "FUTURE"))

    class _Book:
        name = "upstox"
        placed: list = []

        async def place_stop_loss_order(self, *a, **k):
            self.placed.append(a)

    counts = {"checked": 0, "standing": 0, "rearmed": 0, "filled_pending": 0, "failed": 0}
    _run(stop_guard._guard_one(None, None, _Book(), trade("LONG", 0.05), {}, counts, user_id=None, source="test", product="NRML"))
    assert counts["no_own_stop"] == 1 and _Book.placed == []


# --- 2b. "Closed at my broker" (owner 2 Dec) -----------------------------------------------------------------------------

def test_closed_at_my_broker_books_his_price_only_when_the_broker_holds_none(monkeypatch):
    """A LIVE position he closed in his broker app on an earlier day: today's book no longer proves it, so he records it.
    Nothing is sent; the broker must hold no position on the symbol; his standing stop is cancelled; then it closes."""
    from tests.test_auth_api import client
    t = _tenant()
    symbol = f"SENSEX{uuid.uuid4().hex[:6].upper()}PE"
    trade_id = _live_trade(t["tenant_id"], t["user_id"], symbol=symbol, sl_order_id="SL-9")
    still = _ReconBroker([_order("SL-9", symbol, OrderSide.SELL, 20, None, status="TRIGGER PENDING", order_type="SL-M")],
                         positions=[BrokerPosition(symbol=symbol, exchange="BFO", quantity=20, average_price=100.0)])
    holder = {"broker": still}

    async def broker_for(session, trade):
        return holder["broker"]
    monkeypatch.setattr(pm, "broker_for_trade", broker_for)
    url = f"/api/positions/{trade_id}/closed-at-broker"
    out = client.post(url, headers=t["headers"], json={"exit_price": 39.2})
    assert out.status_code == 409 and "still shows 20" in out.json()["detail"]                 # held at the broker: refused
    holder["broker"] = None
    assert "Log in to your broker" in client.post(url, headers=t["headers"], json={"exit_price": 39.2}).json()["detail"]
    gone = _ReconBroker([_order("SL-9", symbol, OrderSide.SELL, 20, None, status="TRIGGER PENDING", order_type="SL-M")])
    holder["broker"] = gone
    assert client.post(url, headers=t["headers"], json={"exit_price": 0}).status_code == 422
    ok = client.post(url, headers=t["headers"], json={"exit_price": 39.2})
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["closed"] and body["exit_price"] == 39.2 and body["exit_reason"] == recon.RECORDED_BY_YOU
    assert gone.cancelled == ["SL-9"]
    assert client.post(url, headers=t["headers"], json={"exit_price": 39.2}).status_code == 409     # already closed
    other = _tenant()
    assert client.post(url, headers=other["headers"], json={"exit_price": 39.2}).status_code == 404


def test_owner_2_dec_a_position_the_broker_no_longer_holds_is_closed_by_atp_itself_once_confirmed():
    """Owner 2 Dec ("broker position read kelya nantar AiAlgoDesk ne swatahun changes karayla pahije"): no closing fill in today's
    book (closed on an earlier day). The first read only notes it; a second read at least MISSING_CONFIRM_SECONDS later that
    still finds it gone closes it at the last price AiAlgoDesk saw - never while the broker holds a symbol AiAlgoDesk does not know."""
    t = _tenant()
    symbol = f"SENSEX{uuid.uuid4().hex[:6].upper()}PE"
    trade_id = _live_trade(t["tenant_id"], t["user_id"], symbol=symbol)

    async def mark():
        async with _session_factory() as session:
            trade = await session.get(TradeRecord, trade_id)
            trade.mark_price = 39.2
            await session.commit()
    _run(mark())
    _, trades = _reconcile(t["tenant_id"], _ReconBroker([]))
    assert trades[trade_id].exit_time is None and trade_id in recon._MISSING_SINCE          # first read: noted only
    recon._MISSING_SINCE[trade_id] = datetime.now(timezone.utc) - timedelta(seconds=recon.MISSING_CONFIRM_SECONDS + 1)
    unknown = BrokerPosition(symbol=f"OTHER{uuid.uuid4().hex[:6].upper()}", exchange="BFO", quantity=20, average_price=1.0)
    _, trades = _reconcile(t["tenant_id"], _ReconBroker([], positions=[unknown]))
    assert trades[trade_id].exit_time is None                         # the broker holds something AiAlgoDesk does not know: left
    report, trades = _reconcile(t["tenant_id"], _ReconBroker([]))
    trade = trades[trade_id]
    assert trade.exit_time is not None and trade.exit_price == 39.2 and trade.exit_reason == recon.CLOSED_AT_BROKER_SEEN
    assert trade_id not in recon._MISSING_SINCE


def test_a_held_position_restarts_the_confirmation():
    t = _tenant()
    symbol = f"SENSEX{uuid.uuid4().hex[:6].upper()}CE"
    trade_id = _live_trade(t["tenant_id"], t["user_id"], symbol=symbol)
    _reconcile(t["tenant_id"], _ReconBroker([]))
    assert trade_id in recon._MISSING_SINCE
    _reconcile(t["tenant_id"], _ReconBroker([], positions=[BrokerPosition(symbol=symbol, exchange="BFO", quantity=20, average_price=1.0)]))
    assert trade_id not in recon._MISSING_SINCE
