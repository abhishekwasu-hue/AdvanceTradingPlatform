"""SLIP-ZERO (owner order docs/owner-orders/ATP_ORDER_SLIP_ZERO.md, build approved; item 3, the exchange-side backstop, is
not built): AiAlgoDesk's own share of a combined exit's slippage is zero.

2a  an armed combined exit is judged on a fresh reading only: a tick at most TRIGGER_TICK_MAX_AGE_SECONDS old, else a
    fresh quote read at once through the organisation's own source (also when it has no live stream, on the 1-second
    tick pass); none -> not judged, the user told at once; its legs stay in the stream while it is armed;
2b  on fire every leg goes out in the same pass (sold legs first in submission order only), a LIVE leg as a marketable
    LIMIT at the user's own price protection (re-priced every pass until it fills; not set: a market order as before);
    the naked-short guard holds the hedges only while the short's exit could not be sent;
2c  a PAPER leg fills at the ASK (buy-back) / BID (sale) of a quote at fire time, the LTP without depth, plus the user's
    own slippage only if he saved one; the fill source is recorded;
1/4 the exit records first crossing / fire / each leg's send, booking, fill and source, and the split adds up exactly.
No look-ahead: every reading is the one in hand at its own pass.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.brokers.base import BrokerInterface
from app.brokers.models import BrokerOrderResponse, BrokerOrderStatus
from app.core.enums import OrderSide
from app.db.models import GroupExitRecord, NotificationRecord, PaperRestingOrderRecord, TradeRecord, User
from app.execution import fresh_prices, trigger_engine
from app.execution import group_exits as gx
from app.execution.marketable_limit import marketable_limit_price
from app.execution.paper_charges import PaperCharges
from app.trading import position_monitor as pm
from tests.test_auth_api import _session_factory
from tests.test_trading_worker import OPEN_NOW, STRATEGY, _tenant

NOW = OPEN_NOW.astimezone(UTC)


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _clean():
    fresh_prices.reset()
    trigger_engine._unwatched_told.clear()
    yield
    fresh_prices.reset()

    async def end():
        async with _session_factory() as session:
            await session.execute(update(GroupExitRecord).where(GroupExitRecord.status.in_(gx.LIVE_STATUSES)).values(
                status=gx.CANCELLED))
            await session.commit()
    _run(end())


def _org():
    return _tenant(f"slip-{uuid.uuid4().hex[:8]}@example.com", with_credentials=False)


def _leg(t, symbol, direction, entry, *, quantity=300, group=None, mode="PAPER") -> int:
    async def go():
        async with _session_factory() as session:
            trade = TradeRecord(tenant_id=t["tenant_id"], user_id=t["user_id"], mode=mode, strategy_id=STRATEGY, symbol=symbol,
                                exchange="NFO", direction=direction, entry_price=entry, quantity=quantity,
                                leg_role="SHORT" if direction == "SHORT" else "LONG",
                                stop_loss=entry * (3 if direction == "SHORT" else 0.1),
                                target1=entry * (0.1 if direction == "SHORT" else 3), leg_group_id=group,
                                instrument_kind="OPTION", underlying_symbol="NIFTY", entry_time=NOW - timedelta(hours=1))
            session.add(trade)
            await session.commit()
            return trade.id
    return _run(go())


def _spread(t, tag, mode="PAPER"):
    group = f"g-{uuid.uuid4().hex[:8]}"
    hedge = _leg(t, f"{tag}H", "LONG", 40.0, group=group, mode=mode)
    short = _leg(t, f"{tag}S", "SHORT", 100.0, group=group, mode=mode)
    return short, hedge


def _arm(t, ids, **kw) -> GroupExitRecord:
    ask = gx.GroupExitAsk(client_ref=uuid.uuid4().hex, trade_ids=list(ids), check_mode=gx.TOUCH, **kw)

    async def go():
        async with _session_factory() as session:
            return await gx.create(session, await session.get(User, t["user_id"]), ask, now=NOW)
    return _run(go())


def _get(model, id_):
    async def go():
        async with _session_factory() as session:
            return await session.get(model, id_)
    return _run(go())


def _notices(t, title):
    async def go():
        async with _session_factory() as session:
            return list(await session.scalars(select(NotificationRecord).where(
                NotificationRecord.tenant_id == t["tenant_id"], NotificationRecord.title == title)))
    return _run(go())


def _ticks(table: dict[str, float], at: datetime) -> dict[str, list]:
    return {f"NFO:{symbol.upper()}": [price, at.isoformat()] for symbol, price in table.items()}


class _Quotes:
    """A fresh-quote source (what the worker registers): the price, and the best bid / ask when asked for depth."""

    def __init__(self, table: dict[str, float], depth: dict[str, tuple] | None = None) -> None:
        self.table, self.depth, self.calls = table, depth or {}, []

    async def __call__(self, symbol, exchange, now, depth=False):
        self.calls.append((symbol, depth))
        if symbol not in self.table:
            raise LookupError("no quote")
        bid, ask = self.depth.get(symbol, (None, None)) if depth else (None, None)
        return {"price": self.table[symbol], "source": "quote", "age": 0.0, "bid": bid, "ask": ask, "trade_age": None}


def _tick_pass(monkeypatch, ticks: dict[str, list], now: datetime):
    from app.market_data import hub
    monkeypatch.setattr(hub, "live_ticks", lambda namespace: dict(ticks))

    async def go():
        async with _session_factory() as session:
            return await trigger_engine.tick_pass(session, now=now)
    return _run(go())


# --- 2a: the reading ------------------------------------------------------------------------------------------------------

def test_an_old_tick_is_never_used_a_fresh_quote_is_read_at_once():
    quotes = _Quotes({"A": 101.0})
    old = (NOW - timedelta(seconds=fresh_prices.max_age() + 1)).isoformat()
    prices = fresh_prices.FreshPrices(now=NOW, ticks={"NFO:A": [99.0, old]}, quote=quotes)
    assert _run(prices("A", "NFO")) == 101.0 and quotes.calls == [("A", False)]
    assert prices.reading("A", "NFO")["source"] == "quote"
    fresh = fresh_prices.FreshPrices(now=NOW, ticks={"NFO:A": [99.5, (NOW - timedelta(seconds=2)).isoformat()]}, quote=quotes)
    assert _run(fresh("A", "NFO")) == 99.5 and fresh.reading("A", "NFO")["source"] == "tick"
    assert fresh.reading("A", "NFO")["age"] == 2.0 and len(quotes.calls) == 1      # a fresh tick needs no quote
    none = fresh_prices.FreshPrices(now=NOW, ticks={"NFO:A": [99.0, old]}, quote=None)
    with pytest.raises(LookupError):
        _run(none("A", "NFO"))                           # no source: no price - never the old tick


def test_an_armed_exit_with_only_an_old_price_is_not_judged_and_the_user_is_told_at_once(monkeypatch):
    from app.core import config
    monkeypatch.setattr(config, "STALE_NOTICE_AFTER_SECONDS", 0)          # owner 30 Dec: the wait is tested in test_cx_group_exits
    t = _org()
    short, hedge = _spread(t, "SZA")
    row = _arm(t, [short, hedge], measure=gx.MTM_INR, sl_value=2500.0)
    old = NOW - timedelta(seconds=30)
    _tick_pass(monkeypatch, _ticks({"SZAS": 115.0, "SZAH": 46.0}, old), NOW)   # -2700.00, but 30 s old
    armed = _get(GroupExitRecord, row.id)
    assert armed.status == gx.ARMED and armed.fired_value is None                  # no tick pass judgement on it
    fresh_prices.register(t["tenant_id"], _Quotes({"SZAS": 70.0}))            # a quote for one leg only
    _tick_pass(monkeypatch, _ticks({"SZAS": 115.0, "SZAH": 46.0}, old), NOW)
    armed = _get(GroupExitRecord, row.id)
    assert armed.status == gx.ARMED and gx.view(armed)["stale"][0]["symbol"] == "SZAH"
    told = _notices(t, "Combined exit: a leg has no fresh price")
    assert len(told) == 1 and "never judged on an old price" in told[0].message


def test_an_org_without_a_live_stream_has_its_combined_stop_judged_on_the_tick_pass(monkeypatch):
    """The Step 0 case: no hub stream for the organisation (0 ticks). The tick pass reads the fresh quote at once."""
    t = _org()
    short, hedge = _spread(t, "SZB")
    row = _arm(t, [short, hedge], measure=gx.MTM_INR, sl_value=2500.0)
    quotes = _Quotes({"SZBS": 108.0, "SZBH": 44.0})
    fresh_prices.register(t["tenant_id"], quotes)
    _tick_pass(monkeypatch, {}, NOW)                                      # -2400 + 1200 = -1200: inside the stop
    assert _get(GroupExitRecord, row.id).status == gx.ARMED
    quotes.table.update({"SZBS": 115.0, "SZBH": 46.0})          # -4500 + 1800 = -2700
    report = _tick_pass(monkeypatch, {}, NOW + timedelta(seconds=1))
    done = _get(GroupExitRecord, row.id)
    assert report.filled == 2 and done.status == gx.DONE and done.fired_value == -2700.0
    slip = gx.slip_state(done)
    assert slip["fired"]["pass"] == "tick" and slip["fired"]["source"] == "quote"
    assert slip["fired"].pop("mtm") == -2700.0 and slip["first_cross"] == slip["fired"] and slip["before"]["value"] == -1200.0


def test_the_legs_of_an_armed_exit_are_kept_in_the_stream():
    t = _org()
    short, hedge = _spread(t, "SZC")
    _arm(t, [short, hedge], measure=gx.MTM_INR, sl_value=2500.0)

    async def go():
        async with _session_factory() as session:
            return await trigger_engine.armed_symbols(session, t["tenant_id"])
    assert {("SZCS", "NFO"), ("SZCH", "NFO")} <= _run(go())


def test_no_broker_session_with_an_armed_exit_raises_one_visible_alert():
    t = _org()
    short, hedge = _spread(t, "SZD")
    _arm(t, [short, hedge], measure=gx.MTM_INR, sl_value=2500.0)

    async def go():
        async with _session_factory() as session:
            first = await trigger_engine.alert_unwatched(session, t["tenant_id"], "Your broker login ended: no live prices.")
            again = await trigger_engine.alert_unwatched(session, t["tenant_id"], "Your broker login ended: no live prices.")
            return first, again
    assert _run(go()) == (1, 0)                                           # once, then the cooldown
    told = _notices(t, trigger_engine.UNWATCHED_TITLE)
    assert len(told) == 1 and told[0].severity == "CRITICAL" and "login ended" in told[0].message


# --- 2c + 1/4: the PAPER fill and the record ------------------------------------------------------------------------------

def _fire_paper(monkeypatch, t, tag, *, depth, slippage=None):
    from app.paper import paper_settings
    if slippage is not None:
        async def own(session, tenant_id, user_id):
            return PaperCharges(slippage_pct=slippage, slippage_saved=True)
        monkeypatch.setattr(paper_settings, "charges_of_ids", own)
    short, hedge = _spread(t, tag)
    row = _arm(t, [short, hedge], measure=gx.MTM_INR, sl_value=2500.0)
    quotes = _Quotes({f"{tag}S": 115.0, f"{tag}H": 46.0}, depth=depth)
    fresh_prices.register(t["tenant_id"], quotes)
    at = NOW - timedelta(seconds=1)
    _tick_pass(monkeypatch, _ticks({f"{tag}S": 115.0, f"{tag}H": 46.0}, at), NOW)
    return short, hedge, _get(GroupExitRecord, row.id)


def test_paper_fill_buys_back_at_the_ask_sells_at_the_bid_and_the_split_adds_up(monkeypatch):
    t = _org()
    short, hedge, done = _fire_paper(monkeypatch, t, "SZE", depth={"SZES": (114.9, 115.1), "SZEH": (45.9, 46.1)})
    assert done.status == gx.DONE and done.fired_value == -2700.0
    s, h = _get(TradeRecord, short), _get(TradeRecord, hedge)
    assert s.exit_price == 115.1 and h.exit_price == 45.9                  # ASK for the buy-back, BID for the sale
    legs = gx.slip_state(done)["legs"]
    assert legs[str(short)]["fill_source"] == "ASK" and legs[str(hedge)]["fill_source"] == "BID"
    assert legs[str(short)]["own_slippage_pct"] is None and legs[str(short)]["order_index"] == 0      # the short first
    split = gx.slip_split(done)
    assert split["software"] == 0.0                                      # crossing and fire on the same tick
    assert split["fill"] == round((-(115.1 - 100.0) * 300 + (45.9 - 40.0) * 300) - (-2700.0), 2)     # -60.00
    net = round(s.pnl + h.pnl, 2)
    assert split["net"] == net
    assert round(split["stop"] + split["market"] + split["software"] + split["fill"] - split["charges"], 2) == net
    assert split["slippage"] == round(net + split["charges"] - (-2500.0), 2)   # before charges (owner 24 Dec)
    assert round(split["market"] + split["software"] + split["fill"], 2) == split["slippage"]
    card = gx.view(done)["closed"]
    assert card["exit_reason"] == "Combined stop-loss" and card["stop_set"]["value"] == 2500.0 and card["net_pnl"] == net
    assert [leg["trade_id"] for leg in card["legs"]] == [short, hedge] and card["times"]["fired"]["pass"] == "tick"


def test_paper_fill_takes_the_ltp_without_depth_and_his_saved_slippage_only(monkeypatch):
    t = _org()
    short, hedge, done = _fire_paper(monkeypatch, t, "SZF", depth={}, slippage=1.0)
    s, h = _get(TradeRecord, short), _get(TradeRecord, hedge)
    assert s.exit_price == round(115.0 * 1.01, 2) and h.exit_price == round(46.0 * 0.99, 2)
    legs = gx.slip_state(done)["legs"]
    assert legs[str(short)]["fill_source"] == "LTP" and legs[str(short)]["own_slippage_pct"] == 1.0
    split = gx.slip_split(done)
    assert round(split["stop"] + split["market"] + split["software"] + split["fill"] - split["charges"], 2) == split["net"]


def test_paper_fill_without_a_saved_slippage_adds_nothing(monkeypatch):
    t = _org()
    short, hedge, done = _fire_paper(monkeypatch, t, "SZG", depth={})
    assert (_get(TradeRecord, short).exit_price, _get(TradeRecord, hedge).exit_price) == (115.0, 46.0)
    assert gx.slip_split(done)["fill"] == 0.0


# --- 2b: LIVE - every leg in one pass, shorts first, marketable limit at his own band -------------------------------------

class _Broker(BrokerInterface):
    name = "fakelive"

    def __init__(self, *, refuse: str | None = None) -> None:
        self.placed: list = []
        self.status: dict[str, str] = {}
        self.avg: dict[str, float] = {}
        self.modified: list = []
        self.refuse = refuse

    async def place_order(self, order):
        if self.refuse and order.symbol == self.refuse:
            from app.brokers.exceptions import BrokerOrderRejected
            raise BrokerOrderRejected("RMS: margin")
        self.placed.append(order)
        oid = f"X{len(self.placed)}"
        self.status[oid] = "OPEN"
        return BrokerOrderResponse(order_id=oid, status="OPEN")

    async def get_order_book(self):
        out = []
        for i, order in enumerate(self.placed, start=1):
            oid = f"X{i}"
            done = self.status[oid] == "COMPLETE"
            out.append(BrokerOrderStatus(order_id=oid, symbol=order.symbol, transaction_type=order.transaction_type,
                                         quantity=order.quantity, filled_quantity=order.quantity if done else 0,
                                         order_type=order.order_type, status=self.status[oid],
                                         average_price=self.avg.get(oid) if done else None, tag=order.tag))
        return out

    async def modify_order(self, order_id, quantity=None, price=None, trigger_price=None, order_type=None):
        self.modified.append((order_id, price))
        return BrokerOrderResponse(order_id=order_id, status="OPEN")

    async def authenticate(self): raise NotImplementedError
    async def get_profile(self): raise NotImplementedError
    async def get_instruments(self, exchange=None): raise NotImplementedError
    async def get_ltp(self, symbols): raise NotImplementedError
    async def get_quote(self, symbols): raise NotImplementedError
    async def get_historical_data(self, symbol, exchange, interval, from_date, to_date): raise NotImplementedError
    async def get_option_chain(self, underlying, expiry=None): raise NotImplementedError
    async def cancel_order(self, order_id): raise NotImplementedError
    async def get_trade_book(self): return []
    async def get_positions(self): return []
    async def get_holdings(self): return []
    async def get_margins(self): raise NotImplementedError


@pytest.fixture
def own_band():
    """His own Price protection for one test. Its own patch, undone before conftest's saved Order defaults are: a plain
    monkeypatch of `order_defaults.load` would restore the conftest's 0.5 % after that fixture ends and leak it."""
    from dataclasses import replace

    from app.execution import order_defaults
    with pytest.MonkeyPatch.context() as patch:
        def set_band(pct):
            real = order_defaults.load

            async def load(session, user):
                return replace(await real(session, user), price_protection_pct=pct)
            patch.setattr(order_defaults, "load", load)
        yield set_band


def _live_pass(t, table, broker, now=NOW):
    async def go():
        async with _session_factory() as session:
            return await trigger_engine.run_exits(session, t["tenant_id"], fresh_prices.FreshPrices(
                now=now, quote=_Quotes(table), pass_name="cycle"), broker=broker, now=now)
    return _run(go())


def test_live_legs_all_go_out_in_one_pass_shorts_first_as_marketable_limits_repriced_until_filled(monkeypatch, own_band):
    own_band(0.5)
    t = _org()
    short, hedge = _spread(t, "SZL", mode="LIVE")
    row = _arm(t, [short, hedge], measure=gx.MTM_INR, sl_value=2500.0)
    broker = _Broker()
    _live_pass(t, {"SZLS": 115.0, "SZLH": 46.0}, broker)
    assert [o.symbol for o in broker.placed] == ["SZLS", "SZLH"]        # both in one pass, the short first
    buy, sell = broker.placed
    assert (buy.transaction_type, buy.order_type, buy.price) == (OrderSide.BUY, "LIMIT",
                                                                  marketable_limit_price(115.0, OrderSide.BUY, 0.5))
    assert (sell.transaction_type, sell.order_type, sell.price) == (OrderSide.SELL, "LIMIT",
                                                                    marketable_limit_price(46.0, OrderSide.SELL, 0.5))
    assert _get(TradeRecord, short).exit_time is None and _get(GroupExitRecord, row.id).status == gx.FIRING
    _live_pass(t, {"SZLS": 117.0, "SZLH": 45.5}, broker)                 # not filled: re-priced from fresh prices
    assert broker.modified == [("X1", marketable_limit_price(117.0, OrderSide.BUY, 0.5)),
                               ("X2", marketable_limit_price(45.5, OrderSide.SELL, 0.5))]
    assert len(broker.placed) == 2                                                    # never a second order
    broker.status.update({"X1": "COMPLETE", "X2": "COMPLETE"})
    broker.avg.update({"X1": 117.2, "X2": 45.4})
    _live_pass(t, {"SZLS": 117.0, "SZLH": 45.5}, broker)
    done = _get(GroupExitRecord, row.id)
    assert done.status == gx.DONE and _get(TradeRecord, short).exit_price == 117.2 and _get(TradeRecord, hedge).exit_price == 45.4
    legs = gx.slip_state(done)["legs"]
    assert legs[str(short)]["order_type"] == "LIMIT" and legs[str(short)]["limits"][-1] == broker.modified[0][1]
    assert legs[str(short)]["fill_source"] == "BROKER" and gx.slip_split(done)["fill_label"] == "broker / market"


def test_live_without_his_band_sends_market_orders_as_before(monkeypatch, own_band):
    own_band(None)
    t = _org()
    short, hedge = _spread(t, "SZM", mode="LIVE")
    _arm(t, [short, hedge], measure=gx.MTM_INR, sl_value=2500.0)
    broker = _Broker()
    _live_pass(t, {"SZMS": 115.0, "SZMH": 46.0}, broker)
    assert [(o.symbol, o.order_type, o.price) for o in broker.placed] == [("SZMS", "MARKET", None),
                                                                        ("SZMH", "MARKET", None)]


def test_live_a_short_whose_exit_is_refused_keeps_its_hedge_open(monkeypatch, own_band):
    own_band(0.5)
    t = _org()
    short, hedge = _spread(t, "SZN", mode="LIVE")
    _arm(t, [short, hedge], measure=gx.MTM_INR, sl_value=2500.0)
    broker = _Broker(refuse="SZNS")
    _live_pass(t, {"SZNS": 115.0, "SZNH": 46.0}, broker)
    assert broker.placed == []                                    # the naked-short guard: the hedge was not sent
    assert _get(TradeRecord, hedge).exit_time is None


def test_a_resting_stop_is_judged_on_the_tick_pass_through_the_fresh_quote_too(monkeypatch):
    """2a covers every armed stop: a resting exit of an organisation with no live stream fires on the tick pass."""
    from app.execution import resting_book as book
    t = _org()
    short = _leg(t, "SZRS", "SHORT", 100.0)

    async def arm():
        async with _session_factory() as session:
            row = PaperRestingOrderRecord(tenant_id=t["tenant_id"], user_id=t["user_id"], trade_id=short, mode="PAPER",
                                          purpose=book.EXIT, kind=book.STOP, symbol="SZRS", exchange="NFO", side="BUY",
                                          quantity=300, order_type="SL-M", trigger_level=110.0, trigger_side="ABOVE",
                                          trigger_mode="TOUCH", trigger_source=book.PREMIUM, trigger_symbol="SZRS",
                                          trigger_exchange="NFO", status=book.RESTING, client_ref=uuid.uuid4().hex,
                                          created_at=NOW - timedelta(minutes=5), updated_at=NOW - timedelta(minutes=5))
            session.add(row)
            await session.commit()
            return row.id
    rid = _run(arm())
    fresh_prices.register(t["tenant_id"], _Quotes({"SZRS": 111.0}))
    _tick_pass(monkeypatch, {}, NOW)
    assert _get(PaperRestingOrderRecord, rid).status == book.FILLED and _get(TradeRecord, short).exit_time is not None


def test_the_fire_record_survives_json():
    t = _org()
    short, hedge = _spread(t, "SZJ")
    row = _arm(t, [short, hedge], measure=gx.MTM_INR, sl_value=2500.0)
    assert gx.slip_state(row) == {} and gx.closed_card(row) is None and gx.slip_split(row) is None
    assert json.loads(trigger_engine._slip_at_fire(row, gx.SL, NOW, {"pass": "tick", "source": "tick", "age": 0.4},
                                                   None))["stop"] == {"kind": "SL", "value": -2500.0, "set_value": 2500.0,
                                                                      "trailed": False}


def test_close_group_other_callers_are_unchanged():
    """send_all defaults to False: the monitor / square-off / emergency exit keep their own behaviour."""
    import inspect
    params = inspect.signature(pm.close_group).parameters
    assert params["send_all"].default is False and params["limit_band_pct"].default is None
    assert inspect.signature(pm.close_position).parameters["defer_fill"].default is False


# --- the exit's record: a send time never after the booking, every booked leg with its fill source -------------------------

def _firing(t, tag):
    """A combined exit that has just fired (ARMED -> FIRING, its fire record written), its legs still open."""
    short, hedge = _spread(t, tag)
    row = _arm(t, [short, hedge], measure=gx.MTM_INR, sl_value=2500.0)

    async def go():
        async with _session_factory() as session:
            armed = await session.get(GroupExitRecord, row.id)
            armed.last_value = -2700.0
            await session.commit()
            assert await trigger_engine._claim_group(session, armed, gx.SL, NOW, {"pass": "tick", "source": "tick", "age": 0.2},
                                                     {"at": (NOW - timedelta(seconds=1)).isoformat(), "value": -2480.0})
    _run(go())
    return short, hedge, row.id


@pytest.mark.parametrize("second_reads_short", [True, False])
def test_two_passes_on_one_fired_exit_never_record_a_send_after_the_booking_or_a_leg_without_its_source(second_reads_short):
    """The tick pass and the worker cycle run side by side: a pass that reaches the exit while the other one is closing its
    legs (and holds the legs open in its own session) must not send / book them again from its older view, nor write over
    the record of the pass that booked them (a send time after the booking; a booked leg without its fill source)."""
    t = _org()
    short, hedge, row_id = _firing(t, "SZK" if second_reads_short else "SZL")
    tag = "SZK" if second_reads_short else "SZL"
    table = {f"{tag}S": 115.0, f"{tag}H": 46.0}

    async def first_price(symbol, exchange):
        return table[symbol]

    async def go():
        async with _session_factory() as cycle:
            row = await cycle.get(GroupExitRecord, row_id)
            for i in (short, hedge):
                await cycle.get(TradeRecord, i)             # this session holds both legs open, as the worker cycle's does
            ran = []

            async def second_price(symbol, exchange):
                if not ran:                                 # the other pass closes the legs while this one reads its prices
                    ran.append(1)
                    async with _session_factory() as tick:
                        await trigger_engine._close_group_legs(tick, await tick.get(GroupExitRecord, row_id),
                                                               trigger_engine._Prices(first_price), None, NOW,
                                                               trigger_engine.EngineReport())
                if symbol == f"{tag}S" and not second_reads_short:
                    raise LookupError("no quote")
                return table[symbol]
            await trigger_engine._close_group_legs(cycle, row, trigger_engine._Prices(second_price), None, NOW,
                                                   trigger_engine.EngineReport())
    _run(go())
    if not second_reads_short:                              # a later pass with every price closes what is still open
        async def later():
            async with _session_factory() as session:
                await trigger_engine._close_group_legs(session, await session.get(GroupExitRecord, row_id),
                                                       trigger_engine._Prices(first_price), None, NOW, trigger_engine.EngineReport())
        _run(later())
    done = _get(GroupExitRecord, row_id)
    assert done.status == gx.DONE
    legs = gx.slip_state(done)["legs"]
    for trade_id in (short, hedge):
        rec, trade = legs[str(trade_id)], _get(TradeRecord, trade_id)
        assert rec["booked_at"] and rec["fill_source"] == "LTP", rec           # every booked leg: its fill source
        assert rec["fill_price"] == trade.exit_price and rec["reading"] == trade.exit_price
        assert rec["sent_at"] and datetime.fromisoformat(rec["sent_at"]) <= datetime.fromisoformat(rec["booked_at"]), rec
    assert legs[str(short)]["order_index"] == 0 and legs[str(hedge)]["order_index"] == 1          # the short first
    card = gx.closed_card(done)
    assert card["times"]["first_sent"] <= card["times"]["last_filled"]
    assert card["times"]["before"] == {"at": (NOW - timedelta(seconds=1)).isoformat(), "value": -2480.0}


def test_close_group_reports_a_send_only_for_a_leg_it_sent_and_reads_the_time_before_the_booking():
    t = _org()
    short, hedge = _spread(t, "SZM")

    async def go():
        async with _session_factory() as session:
            legs = [await session.get(TradeRecord, i) for i in (short, hedge)]
            async with _session_factory() as other:             # the short is booked elsewhere; this session still holds it open
                await pm.close_position(other, await other.get(TradeRecord, short), 110.0, "Exit now", broker=None, user_id=None)
            seen: list[tuple[int, datetime]] = []
            await pm.close_group(session, legs, {short: 115.0, hedge: 46.0}, "Combined stop-loss", broker=None, user_id=None,
                                 send_all=True, on_send=lambda leg, at: seen.append((leg.id, at)), summary=False)
            return seen
    seen = _run(go())
    assert [i for i, _ in seen] == [hedge]                     # the short was not sent now: no send time for it
    booked = _get(TradeRecord, hedge).exit_time
    booked = booked if booked.tzinfo else booked.replace(tzinfo=UTC)
    assert seen[0][1] <= booked
