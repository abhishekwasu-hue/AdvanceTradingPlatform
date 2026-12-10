"""VISION AUTO-TRADE - the whole cycle, end to end (owner 10 Dec: "test that the whole cycle runs properly"), on the
real code path of the host: the read queue (`drain` -> `run_job`), the CHECK TRADE_NOW entry, the worker's position monitor
(`monitor_open_positions`) for the exits, the plan-void exit of a new FULL read, the day's summary line and the track
record. PAPER and LIVE (both order engines). Only the outside world is faked: the private package (the vision answer and
the Telegram sender), the market prices and the broker. LIVE goes through the real `live_broker` gates with the owner's
broker credential (the adapter it builds is the fake broker).

Cycle: FULL read -> (LIVE: owner approves) -> CHECK TRADE_NOW -> ENTRY -> below T1 nothing -> T1: half the lots close ->
back at the entry credit: the rest closes at cost -> CHECK TRADE_NOW again on the same plan -> ENTRY -> FULL read with the
opposite side: the plan-void exit -> the day's line (2 entered, 0 open) and 2 trades in the track record.
Set AMW_CYCLE_OUT=<file> to write the Telegram lines and the broker orders as JSON (proof page)."""
from __future__ import annotations

import asyncio
import json
import os
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import select

from app.amw_vision import live as L
from app.amw_vision import live_store as S
from app.amw_vision import supply as D
from app.db.models import BrokerCredentialRecord, TradeRecord, User
from app.execution import order_defaults
from app.execution import smart_execution as se
from app.trading.position_monitor import monitor_open_positions
from tests.test_amw_vision_auto import CHOICE, _fakes
from tests.test_amw_vision_exit_plan import BOOK
from tests.test_amw_vision_live import _clean, fake_private  # noqa: F401 - the vision store is wiped around each test
from tests.test_auth_api import _session_factory
from tests.test_contract_rules import _load_master
from tests.test_multileg import _OptionBroker
from tests.test_trading_worker import _tenant
from tests.test_z5_p1d_risk_by_default import _flag

pytestmark = pytest.mark.usefixtures("no_open_positions_from_earlier_tests", "owner_switched_live_on")
NOW = datetime(2026, 9, 28, 5, 0, tzinfo=UTC)          # the master fixture's day (10:30 IST)
LOTS = 5
OPPOSITE = {"q": {"plans": [{"type": "A", "side": "sell", "invalidation": 25200, "projections": [{"price": 24000}]}]}}



_OD: list = []


@pytest.fixture(autouse=True)
def _own_order_defaults_patch():
    """The band patch on order_defaults.load lives in its own context, undone BEFORE conftest's _saved_order_defaults
    restores the real loader (a plain monkeypatch would put conftest's test defaults back after it - a leak)."""
    with pytest.MonkeyPatch.context() as mp:
        _OD.append(mp)
        yield
        _OD.pop()

def _run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr("app.execution.router.OrderRouter.fill_poll_delay_seconds", 0)


class Market:
    """The prices the monitor reads: the underlying and each leg (a share of its entry premium by role)."""
    def __init__(self):
        self.underlying = 24800.0
        self.share = {"SHORT": 1.0, "LONG": 1.0}
        self.entry: dict[str, float] = {}
        self.roles: dict[str, str] = {}

    async def ltp(self, symbol, exchange=None):
        if symbol in self.entry:
            return self.entry[symbol] * self.share[self.roles[symbol]]
        if symbol.endswith((" PE", " CE")) or " PE " in symbol or " CE " in symbol:
            raise KeyError(f"no price for {symbol}")           # an option the market does not know yet: never the index
        return self.underlying

    def seed(self, legs):
        for g in legs:
            if g.exit_time is None:
                self.entry.setdefault(g.symbol, float(g.entry_price))
                self.roles[g.symbol] = g.leg_role


class CycleBroker(_OptionBroker):
    """The fake broker fills every order at the market's price when it is placed (the entry premium before the trade, the
    monitor's leg price after it), as a real book would report it."""
    def __init__(self, market: Market):
        super().__init__()
        self.market = market
        self.fill: dict[str, float] = {}

    async def place_order(self, order):
        got = await super().place_order(order)
        sym = order.symbol
        self.fill[got.order_id] = (await self.market.ltp(sym) if sym in self.market.entry
                                   else await self.get_ltp_for_symbol(sym))
        return got

    async def get_order_book(self):
        return [o.model_copy(update={"average_price": self.fill.get(o.order_id, o.average_price)})
                for o in await super().get_order_book()]


def _cycle(monkeypatch, mode: str, smart: bool):
    _load_master()
    _fakes(monkeypatch, live_switch_on=True)
    t = _tenant(f"vision-cycle-{mode.lower()}-{smart}@example.com", with_credentials=(mode == "LIVE"))
    if smart:
        _flag(se.FLAG, t["tenant_id"])
    market = Market()
    broker = CycleBroker(market)                  # the quotes adapter and (LIVE) the order venue
    answers = {"FULL": [BOOK, OPPOSITE], "CHECK": [BOOK, BOOK]}
    reads: list = []

    def read(inst, candles, as_of, **kw):
        reads.append(kw["mode"])
        return {"ok": True, "json": answers[kw["mode"]].pop(0), "calls": 1, "cost_usd": 1.0, "charts": []}
    P = fake_private()
    P.run.read = read
    raw = {"vision": {"caps_on": False, "auto": {"mode": mode}}}      # caps off: a second FULL read runs today

    async def owner(s):
        return t["tenant_id"], await s.get(User, t["user_id"])

    async def target(s, tid):
        return "tok", "111"

    async def stored(s, tid):
        return raw

    async def ctx(s, now):
        return await s.get(User, t["user_id"]), broker, object(), None

    async def allowed(s, uid, provider, now=None, estimate_usd=0.0):
        return True, "ok"

    async def candles(s, user, adapter, inst, now):
        return {"15m": [{"close": 24800.0}]}, "as_of", []

    async def data(s, user, adapter, vs, c, m, plan, now):
        return {"read_last": 24800.0, "settings": {"lots": LOTS}, "choice": CHOICE}, {"NIFTY": None}

    async def nothing(*a, **kw):
        return {}

    async def band(session, user, _real=order_defaults.load):
        return replace(await _real(session, user), price_protection_pct=2.0)   # his own Price protection setting
    monkeypatch.setattr(L, "owner", owner)
    monkeypatch.setattr(L, "telegram_target", target)
    monkeypatch.setattr(L, "private", lambda: P)
    monkeypatch.setattr("app.amw_a1.chart.stored_settings", stored)
    monkeypatch.setattr("app.amw_vision.proof._context", ctx)
    monkeypatch.setattr("app.ai.byok.byok_allowed", allowed)
    monkeypatch.setattr(D, "candles", candles)
    monkeypatch.setattr(L, "build_data", data)
    monkeypatch.setattr(L, "_meter", nothing)
    monkeypatch.setattr(L, "margins_for", nothing)
    _OD[-1].setattr(order_defaults, "load", band)
    if mode == "LIVE":                            # the real live_broker gates, with his own stored credential
        async def owner_session(s, tid, now, user_id=None):
            rec = await s.scalar(select(BrokerCredentialRecord).where(BrokerCredentialRecord.tenant_id == tid))
            return await s.get(User, t["user_id"]), rec
        monkeypatch.setattr("app.market_lake.intraday_history.owner_session", owner_session)
        monkeypatch.setattr("app.brokers.token_lifecycle.build_adapter", lambda record: broker)
        monkeypatch.setattr("app.trading.position_monitor.build_adapter", lambda record: broker)
        monkeypatch.setattr("app.trading.position_monitor.token_is_usable", lambda record, now=None: True)

    async def lookup(session, user):
        return market.ltp                          # his own price lookup ("Exit now" prices the void exit with it)
    monkeypatch.setattr("app.ai.worker_bridge.price_lookup_for_user", lookup)

    def job(m, *, approve=False, pattern=None, then_total=False):
        async def go():
            async with _session_factory() as s:
                cur = await S.current_plan(s)
                if approve:
                    await S.approve(s, cur["id"], NOW)
                await S.enqueue(s, m, trigger=f"test {m}", event="a" if m == "CHECK" else None,
                                plan_id=(cur or {}).get("id"), now=NOW, then_total=then_total,
                                **({"pattern": pattern} if pattern else {}))
                await s.commit()
            n = await L.drain(_session_factory)
            async with _session_factory() as s:                 # the market knows every open leg's price from here on
                market.seed(list(await s.scalars(select(TradeRecord).where(TradeRecord.tenant_id == t["tenant_id"]))))
            return n
        return _run(go())

    def monitor():
        async def go():
            async with _session_factory() as s:
                legs = list(await s.scalars(select(TradeRecord).where(TradeRecord.tenant_id == t["tenant_id"],
                                                                      TradeRecord.exit_time.is_(None))))
                market.seed(legs)
                out = await monitor_open_positions(s, t["tenant_id"], market.ltp, broker=None, user_id=t["user_id"])
                await s.commit()
                return out
        return _run(go())

    def rows():
        async def go():
            async with _session_factory() as s:
                return list(await s.scalars(select(TradeRecord).where(TradeRecord.tenant_id == t["tenant_id"])
                                            .order_by(TradeRecord.id)))
        return _run(go())

    def notes():
        return [c[1][2] for c in P.tg.calls if c[0] == "send_note"]
    return NS(t=t, broker=broker, job=job, monitor=monitor, rows=rows, notes=notes, market=market, P=P, reads=reads)


@pytest.mark.parametrize("mode,smart", [("PAPER", False), ("LIVE", False), ("LIVE", True)])
def test_the_whole_auto_trade_cycle(monkeypatch, mode, smart):
    c = _cycle(monkeypatch, mode, smart)
    head = f"vision trade NIFTY 2026-10-01 ({mode})"
    # 1. FULL read -> the plan; LIVE: the owner approves it (his 10 %)
    assert c.job("FULL") == 1
    # 2. CHECK TRADE_NOW -> the entry, by itself
    assert c.job("CHECK", approve=mode == "LIVE", pattern={"bar": "2026-09-28T10:20:00+05:30", "pattern": "pin"}) == 1
    entry = [n for n in c.notes() if n.startswith("ENTRY placed")]
    assert len(entry) == 1 and entry[0].startswith(f"ENTRY placed {head}: Bull Put Spread - "), c.notes()
    assert "SL 24250 · T1 24900 · T2 25100 · T3 25400 (NIFTY)" in entry[0], entry[0]
    legs = c.rows()
    lots = json.loads(legs[0].group_meta)["lots"]                 # his setting caps it; the risk sizing decides
    assert 2 <= lots <= LOTS and f"; lots {lots};" in entry[0]
    half = lots // 2
    assert len(legs) == 2 and {x.mode for x in legs} == {mode} and all(x.exit_time is None for x in legs)
    entries = list(c.broker.placed)
    if mode == "LIVE":
        assert [o.transaction_type.value for o in entries] == ["BUY", "SELL"]                    # the wing first
        assert [o.order_type for o in entries] == ["LIMIT", "LIMIT"]
        assert all(x.broker_account_id is not None for x in legs)                                # his own account
    else:
        assert entries == []                                                                     # PAPER: no broker order
    # 3. below T1: nothing closes
    assert [o for o in c.monitor() if o.closed] == []
    # 4. T1 reached: half the lots (the smaller half) close, the stop of the rest moves to cost
    c.market.underlying, c.market.share = 24910.0, {"SHORT": 0.7, "LONG": 0.8}
    assert sum(o.closed for o in c.monitor()) == 2
    rows = c.rows()
    assert sum(1 for x in rows if x.exit_time is not None) == 2 and sum(1 for x in rows if x.exit_time is None) == 2
    assert any(n.startswith(f"EXIT vision trade (Vision T1 24900: {half} of {lots} lots closed") for n in c.notes()), c.notes()
    # 5. back at the entry credit: the rest closes at cost
    c.market.underlying, c.market.share = 24700.0, {"SHORT": 1.0, "LONG": 1.0}
    assert sum(o.closed for o in c.monitor()) == 2
    assert all(x.exit_time is not None for x in c.rows())
    assert any(n.startswith("EXIT vision trade (Vision stop at cost") for n in c.notes())
    # 6. a new TRADE_NOW on the same plan after the trade closed -> a new entry (one open at a time, not one per plan)
    c.market.entry.clear()
    assert c.job("CHECK", pattern={"bar": "2026-09-28T10:20:00+05:30", "pattern": "pin"}) == 1
    assert len([n for n in c.notes() if n.startswith("ENTRY placed")]) == 2, c.notes()
    # 7. a FULL read with the opposite side voids the plan -> the open trade closes whole; then the day's line
    assert c.job("FULL", then_total=True) == 1
    void = [n for n in c.notes() if n.startswith("EXIT vision trade (new FULL plan against the trade)")]
    assert void and ": CLOSED" in void[0], c.notes()
    assert all(x.exit_time is not None for x in c.rows())
    day = [n for n in c.notes() if n.startswith("Vision today:")][-1]
    assert f"Vision trades today ({mode}): 2 entered" in day and "· 0 open" in day, day

    mine = {f"auto:{str(x.leg_group_id).split(':')[0]}" for x in c.rows()}         # this run's two trades

    async def track():
        async with _session_factory() as s:
            return [x for x in await D.track_items(s, "NIFTY") if x.get("key") in mine]
    items = _run(track())
    assert len(items) == 2 and {x["mode"] for x in items} == {mode}
    assert c.reads == ["FULL", "CHECK", "CHECK", "FULL"]
    if mode == "LIVE":                            # every exit went to his broker, at market, never as an entry
        exits = c.broker.placed[2:]
        assert len(c.broker.placed) == 2 + 2 + 2 + 2 + 2          # entry, T1 half, cost, entry, void
        assert {o.order_type for o in exits if o.intent != "ENTRY"} <= {"MARKET", "LIMIT"}
        assert [o.order_type for o in c.broker.placed if o.intent == "ENTRY"] == ["LIMIT"] * 4
    else:
        assert c.broker.placed == []
    out = os.environ.get("AMW_CYCLE_OUT")
    if out:
        rec = {"mode": mode, "smart": smart, "telegram": [[c0[0], c0[1][2] if c0[0] == "send_note" else c0[0]]
                                                          for c0 in c.P.tg.calls],
               "orders": [{"side": o.transaction_type.value, "symbol": o.symbol, "qty": o.quantity, "type": o.order_type,
                           "price": o.price, "intent": o.intent} for o in c.broker.placed],
               "trades": [{"symbol": x.symbol, "role": x.leg_role, "qty": x.quantity, "entry": x.entry_price,
                           "exit": x.exit_price, "pnl": x.pnl, "reason": x.exit_reason, "mode": x.mode} for x in c.rows()],
               "track": items}
        path = f"{out}.{mode}.{int(smart)}.json"
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(rec, fh, indent=1, default=str)
