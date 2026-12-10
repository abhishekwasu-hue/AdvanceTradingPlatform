"""VISION AUTO-TRADE, the LIVE part (owner "Live cha part bandhun ghe"): the SAME order path as PAPER with his own broker
session; LIVE entry legs as LIMIT orders at his own price-protection band (order point 2 / OF-Q5), exits at market; every
LIVE gate first (Vision mode LIVE, an APPROVED plan, the account LIVE switch + the owner-organisation rule, a usable
broker session); the plan-void exit squares off at his broker. Made-up numbers; the broker is a fake."""
from __future__ import annotations

import asyncio
import json
from dataclasses import replace

import pytest
from sqlalchemy import select

from app.amw_vision import auto as A
from app.amw_vision import live_store as S
from app.core.enums import OrderSide
from app.db.models import OrderRecord, TradeRecord, User
from app.execution import order_defaults
from app.execution import smart_execution as se
from app.execution.marketable_limit import marketable_limit_price
from app.execution.multileg_smart import LegSpec, place_legs
from tests.test_amw_vision_auto import ANSWER, CHOICE, NOW, _fakes
from tests.test_amw_vision_live import _clean  # noqa: F401 - the vision store is wiped around each test
from tests.test_auth_api import _session_factory
from tests.test_contract_rules import _load_master
from tests.test_multileg import _OptionBroker
from tests.test_trading_worker import _tenant
from tests.test_z5_p1d_risk_by_default import _flag

pytestmark = pytest.mark.usefixtures("no_open_positions_from_earlier_tests", "owner_switched_live_on")
LIVE_RAW = {"vision": {"auto": {"mode": "LIVE"}}}
BAND = 2.0


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr("app.execution.router.OrderRouter.fill_poll_delay_seconds", 0)


_OD: list = []


@pytest.fixture(autouse=True)
def _own_order_defaults_patch():
    """The band patch on order_defaults.load lives in its own context, undone BEFORE conftest's _saved_order_defaults
    restores the real loader (a plain monkeypatch would put conftest's test defaults back after it - a leak)."""
    with pytest.MonkeyPatch.context() as mp:
        _OD.append(mp)
        yield
        _OD.pop()


def _band(monkeypatch, pct=BAND):
    real = order_defaults.load

    async def load(session, user):
        return replace(await real(session, user), price_protection_pct=pct)
    _OD[-1].setattr(order_defaults, "load", load)


def _place(t, *, approved=True, raw=LIVE_RAW, answer=ANSWER, lots=1):
    async def go():
        async with _session_factory() as s:
            user = await s.get(User, t["user_id"])
            plan = await S.save_plan(s, obj=answer, mode="FULL", levels={}, ref_close=None, now=NOW)
            if approved:
                await S.approve(s, plan["id"], NOW)
                plan = await S.current_plan(s)
            lines = await A.on_check(s, user, answer=answer, plan=plan, raw_settings=raw, choice=CHOICE, lots=lots, now=NOW,
                                     quotes=_OptionBroker(), job_key="q:this", pattern=None)
            await s.commit()
            trades = list(await s.scalars(select(TradeRecord).where(TradeRecord.tenant_id == t["tenant_id"])))
            orders = list(await s.scalars(select(OrderRecord).where(OrderRecord.tenant_id == t["tenant_id"])))
            return lines, trades, orders
    return _run(go())


def _broker_is(monkeypatch, broker, account_id=None, why=None):
    async def live_broker(s, user, now):
        return broker, account_id, why
    monkeypatch.setattr(A, "live_broker", live_broker)


# ------------------------------------------------------------------ the order path: LIMIT entries
def test_limit_only_sends_every_entry_leg_as_a_limit_at_his_band_even_where_market_orders_are_taken():
    broker = _OptionBroker()
    specs = [LegSpec(key="NIFTY24300PE", exchange="NFO", side="BUY", role="LONG", quantity=75, index=0),
             LegSpec(key="NIFTY24400PE", exchange="NFO", side="SELL", role="SHORT", quantity=75, index=1)]
    prices = {"NIFTY24300PE": 30.0, "NIFTY24400PE": 60.0}
    run = _run(place_legs(broker, specs, strategy_id="amw_vision", tenant=None, band_pct=BAND, prices=prices, live=True,
                          product="NRML", limit_only=True))
    assert run.state == se.COMPLETE, run.failure
    assert [(o.order_type, o.price) for o in broker.placed] == [
        ("LIMIT", marketable_limit_price(30.0, OrderSide.BUY, BAND)), ("LIMIT", marketable_limit_price(60.0, OrderSide.SELL, BAND))]
    # his band not set: nothing is sent (never a made-up band)
    none = _OptionBroker()
    run = _run(place_legs(none, specs, strategy_id="amw_vision", tenant=None, band_pct=None, prices=prices, live=True,
                          product="NRML", limit_only=True))
    assert run.state == se.NOTHING_PLACED and none.placed == [] and "Price protection" in run.failure
    # without limit_only (every other caller) the market order stays
    market = _OptionBroker()
    _run(place_legs(market, specs, strategy_id="s", tenant=None, band_pct=BAND, prices=prices, live=True, product="NRML"))
    assert {o.order_type for o in market.placed} == {"MARKET"}


# ------------------------------------------------------------------ the vision entry, LIVE
def test_live_entry_on_an_approved_plan_goes_live_with_limit_legs_wings_first(monkeypatch):
    _load_master()
    _fakes(monkeypatch, live_switch_on=True)
    _band(monkeypatch)
    t = _tenant("vision-live-entry@example.com", with_credentials=False)
    _flag(se.FLAG, t["tenant_id"])
    broker = _OptionBroker()
    _broker_is(monkeypatch, broker)
    lines, trades, orders = _place(t)
    (line,) = lines
    assert line.startswith("ENTRY placed vision trade NIFTY 2026-10-01 (LIVE): Bull Put Spread"), line
    assert len(trades) == 2 and {x.mode for x in trades} == {"LIVE"} and {x.strategy_id for x in trades} == {"amw_vision"}
    assert {o.mode for o in orders} == {"LIVE"}
    assert [o.transaction_type.value for o in broker.placed] == ["BUY", "SELL"]            # the wing first
    assert {o.order_type for o in broker.placed} == {"LIMIT"} and all(o.price for o in broker.placed)


def test_live_refuses_without_an_approved_plan_and_sends_nothing(monkeypatch):
    _load_master()
    _fakes(monkeypatch, live_switch_on=True)
    t = _tenant("vision-live-unapproved@example.com", with_credentials=False)
    broker = _OptionBroker()
    _broker_is(monkeypatch, broker)
    lines, trades, orders = _place(t, approved=False)
    assert lines == ["REFUSED vision trade NIFTY 2026-10-01 (LIVE): Vision mode LIVE trades only an APPROVED plan - "
                     "this plan is not approved"]
    assert trades == [] and orders == [] and broker.placed == []


def test_live_refuses_when_the_account_live_switch_is_off(monkeypatch):
    from app.platform import live_switch
    _load_master()
    _fakes(monkeypatch, live_switch_on=False)
    t = _tenant("vision-live-switch-off@example.com", with_credentials=False)
    lines, trades, orders = _place(t)
    (line,) = lines
    assert line.startswith("REFUSED vision trade NIFTY 2026-10-01 (LIVE): ")
    assert line.endswith(_run(live_switch.live_refusal(None, t["tenant_id"])))
    assert trades == [] and orders == []


def test_live_refuses_without_a_broker_session_of_his_own(monkeypatch):
    _load_master()
    _fakes(monkeypatch, live_switch_on=True)
    t = _tenant("vision-live-no-session@example.com", with_credentials=False)
    lines, trades, orders = _place(t)
    assert lines == ["REFUSED vision trade NIFTY 2026-10-01 (LIVE): no usable broker session of yours - log in again on "
                     "the Broker page"]
    assert trades == [] and orders == []


@pytest.mark.parametrize("smart", [True, False])
def test_live_entry_legs_are_limit_orders_on_either_engine(monkeypatch, smart):
    _load_master()
    _fakes(monkeypatch, live_switch_on=True)
    _band(monkeypatch)
    t = _tenant(f"vision-live-engine-{smart}@example.com", with_credentials=False)
    if smart:
        _flag(se.FLAG, t["tenant_id"])
    broker = _OptionBroker()
    _broker_is(monkeypatch, broker)
    lines, trades, _ = _place(t)
    assert lines[0].startswith("ENTRY placed vision trade NIFTY 2026-10-01 (LIVE)"), lines
    assert [o.transaction_type.value for o in broker.placed] == ["BUY", "SELL"]              # the wing first
    assert [o.order_type for o in broker.placed] == ["LIMIT", "LIMIT"]                      # never a market entry
    prem = {o.symbol: broker.prices.get(next(k for k in broker.prices if k in o.symbol), 30.0) for o in broker.placed}
    assert [o.price for o in broker.placed] == [marketable_limit_price(prem[o.symbol], o.transaction_type, BAND)
                                                for o in broker.placed]
    assert {x.mode for x in trades} == {"LIVE"}


@pytest.mark.parametrize("smart", [True, False])
def test_live_limit_entry_without_his_price_protection_band_sends_nothing(monkeypatch, smart):
    _load_master()
    _fakes(monkeypatch, live_switch_on=True)
    _band(monkeypatch, None)
    t = _tenant(f"vision-live-noband-{smart}@example.com", with_credentials=False)
    if smart:
        _flag(se.FLAG, t["tenant_id"])
    broker = _OptionBroker()
    _broker_is(monkeypatch, broker)
    lines, trades, _ = _place(t)
    (line,) = lines
    assert line.startswith("REFUSED vision trade NIFTY 2026-10-01 (LIVE): ") and "Price protection" in line, line
    assert trades == [] and broker.placed == []


def test_paper_stays_paper_with_no_broker_and_market_free_fills(monkeypatch):
    _load_master()
    _fakes(monkeypatch, live_switch_on=True)
    t = _tenant("vision-live-paper@example.com", with_credentials=False)

    async def never(s, user, now):
        raise AssertionError("PAPER never asks for a broker")
    monkeypatch.setattr(A, "live_broker", never)
    lines, trades, _ = _place(t, raw={})
    assert lines[0].startswith("ENTRY placed vision trade NIFTY 2026-10-01 (PAPER)")
    assert {x.mode for x in trades} == {"PAPER"}


# ------------------------------------------------------------------ the plan-void exit, LIVE
def _void(t, user_raw=LIVE_RAW):
    async def go():
        async with _session_factory() as s:
            user = await s.get(User, t["user_id"])
            line = await A.exit_on_void(s, user, user_raw, "plan void broken")
            await s.commit()
            return line, list(await s.scalars(select(TradeRecord).where(TradeRecord.tenant_id == t["tenant_id"])))
    return _run(go())


def test_the_plan_void_exit_squares_off_a_live_position_at_his_broker_sold_leg_first(monkeypatch):
    _load_master()
    _fakes(monkeypatch, live_switch_on=True)
    _band(monkeypatch)
    t = _tenant("vision-live-void@example.com", with_credentials=False)
    _flag(se.FLAG, t["tenant_id"])
    broker = _OptionBroker()
    _broker_is(monkeypatch, broker)
    _place(t)
    entries = len(broker.placed)

    async def same_broker(session, trade):
        return broker
    monkeypatch.setattr("app.trading.position_monitor.broker_for_trade", same_broker)
    line, trades = _void(t)
    assert line is not None and line.startswith("EXIT vision trade (plan void broken): CLOSED"), line
    exits = broker.placed[entries:]
    assert [o.transaction_type.value for o in exits] == ["BUY", "SELL"]            # the sold leg is bought back first
    assert all(o.intent != "ENTRY" for o in exits)
    assert all(x.exit_time is not None and x.mode == "LIVE" for x in trades)


def test_the_plan_void_exit_without_a_session_says_so_and_leaves_the_monitor_its_exits(monkeypatch):
    _load_master()
    _fakes(monkeypatch, live_switch_on=True)
    _band(monkeypatch)
    t = _tenant("vision-live-void-nosession@example.com", with_credentials=False)
    _flag(se.FLAG, t["tenant_id"])
    _broker_is(monkeypatch, _OptionBroker())
    _place(t)

    async def no_broker(session, trade):
        return None
    monkeypatch.setattr("app.trading.position_monitor.broker_for_trade", no_broker)
    line, trades = _void(t)
    assert line == ("EXIT vision trade FAILED (plan void broken): no usable broker session for the LIVE exit - the "
                    "position monitor keeps its exits")
    assert all(x.exit_time is None for x in trades)


# ------------------------------------------------------------------ the exit plan, LIVE: T1 half at the broker
def test_plan_a_live_t1_half_closes_half_the_lots_at_his_broker_the_rest_stays(monkeypatch):
    from app.trading import position_monitor as PM
    from tests.test_amw_vision_exit_plan import BOOK
    _load_master()
    _fakes(monkeypatch, live_switch_on=True)
    _band(monkeypatch)

    async def tell(s, tid, text, kinds=()):
        return None
    monkeypatch.setattr("app.amw_vision.live._tell", tell)
    t = _tenant("vision-live-t1@example.com", with_credentials=False)
    _flag(se.FLAG, t["tenant_id"])
    broker = _OptionBroker()
    _broker_is(monkeypatch, broker)
    (entry,), legs, _ = _place(t, answer=BOOK, lots=5)
    assert entry.startswith("ENTRY placed vision trade NIFTY 2026-10-01 (LIVE)"), entry
    lots = json.loads(legs[0].group_meta)["lots"]
    half = lots // 2
    qty = {g.symbol: g.quantity for g in legs}
    px = {g.symbol: g.entry_price for g in legs}
    entries = len(broker.placed)

    async def go():
        async with _session_factory() as s:
            open_ = list(await s.scalars(select(TradeRecord).where(TradeRecord.tenant_id == t["tenant_id"],
                                                                   TradeRecord.exit_time.is_(None)).order_by(TradeRecord.id)))

            async def lookup(symbol, exchange=None):
                if symbol == open_[0].underlying_symbol:
                    return 24910.0                                          # T1 24900 reached
                return px[symbol] * (0.7 if symbol == next(g.symbol for g in open_ if g.leg_role == "SHORT") else 0.8)
            out = await PM._monitor_group(s, open_, lookup, broker=broker, user_id=None)
            await s.commit()
            return out, list(await s.scalars(select(TradeRecord).where(TradeRecord.tenant_id == t["tenant_id"])))
    out, rows = _run(go())
    assert len(out) == 2 and all(o.closed for o in out), [o.warnings for o in out]
    exits = broker.placed[entries:]
    assert [o.transaction_type.value for o in exits] == ["BUY", "SELL"] and all(o.intent != "ENTRY" for o in exits)
    assert {o.symbol: o.quantity for o in exits} == {s: q * half / lots for s, q in qty.items()}
    still = [r for r in rows if r.exit_time is None]
    assert {r.symbol: r.quantity for r in still} == {s: q * (lots - half) / lots for s, q in qty.items()}
    assert all(r.mode == "LIVE" for r in rows)


# ------------------------------------------------------------------ the Telegram lines (order point 5)
def test_the_entry_line_carries_fills_lots_credit_margin_sl_and_t1_to_t3():
    from types import SimpleNamespace as NS
    meta = json.dumps({"lots": 2})
    trades = [NS(symbol="NIFTY 24500 PE", leg_role="SHORT", entry_price=120.0, quantity=150.0, group_meta=meta, exchange="NFO"),
              NS(symbol="NIFTY 24400 PE", leg_role="LONG", entry_price=80.0, quantity=150.0, group_meta=meta, exchange="NFO")]
    plan = {"stop": {"price": 24250}, "projections": [{"price": 24900}, {"price": 25100}, {"price": 25400}, {"price": 26000}]}
    line = A.entry_line("vision trade NIFTY 2026-10-01 (LIVE)", "Bull Put Spread", trades, {"net_per_lot": 30.0,
                        "max_loss_per_lot": 70.0}, 30.0, A.levels_line(plan, 1.0), 61234.4, "NIFTY")
    assert line == ("ENTRY placed vision trade NIFTY 2026-10-01 (LIVE): Bull Put Spread - Sell NIFTY 24500 PE @ 120, Buy "
                    "NIFTY 24400 PE @ 80; lots 2; credit at fills 6,000.00 (3,000.00 a lot; quoted 30.0 a lot, vision 30.0); "
                    "max loss 70.0 a lot; margin 61,234; SL 24250 · T1 24900 · T2 25100 · T3 25400 (NIFTY)")
    assert A.levels_line({"invalidation": 24200}, 2.0) == "SL 48400 · T1 n/a"                 # SENSEX: x the LTP ratio

    class Margin:
        async def get_basket_margin(self, orders):
            assert [(o.transaction_type, o.quantity, o.product) for o in orders] == [
                (OrderSide.SELL, 150.0, "NRML"), (OrderSide.BUY, 150.0, "NRML")]
            return NS(required=61234.4, without_hedge=None)

    class NoMargin:
        async def get_basket_margin(self, orders):
            raise TimeoutError("broker slow")
    assert _run(A.entry_margin(Margin(), trades)) == 61234.4
    assert _run(A.entry_margin(NoMargin(), trades)) is None and _run(A.entry_margin(object(), trades)) is None


def test_a_live_entry_whose_sold_leg_is_rejected_says_partial_entry_never_refused(monkeypatch):
    from tests.test_se7_live_multileg import _RejectingBroker
    _load_master()
    _fakes(monkeypatch, live_switch_on=True)
    _band(monkeypatch)
    t = _tenant("vision-live-partial@example.com", with_credentials=False)
    _flag(se.FLAG, t["tenant_id"])
    broker = _RejectingBroker("24500 PE")
    _broker_is(monkeypatch, broker)
    lines, trades, _ = _place(t)
    (line,) = lines
    assert line.startswith("PARTIAL ENTRY vision trade NIFTY 2026-10-01 (LIVE): 1 of 2 legs filled (Buy "), line
    assert len(trades) == 1 and trades[0].leg_role == "LONG" and trades[0].exit_time is None    # a real position, kept
