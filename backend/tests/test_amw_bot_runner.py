"""AMW-BOT B2a / B2b (owner 2 Dec): the AMW A1 engine as a second engine on the closed-bar runner, and its signals as PAPER
entries through the existing pipeline (app/workers/amw_a1_bot.py). A synthetic double stands in for the private engine
(public CI never needs atp-private); the bars are made up (prices around 100) and the instrument master is the synthetic
F&O fixture.

Covered: flag off / engine absent => nothing runs; the owner's organisation is seeded once (PAPER, NIFTY / BANKNIFTY) and a
user organisation needs amw_a1_bot_users; one closed bar => one signal in the signals table with its own dedupe model id,
apart from the trade engine's rows; the same bar never gives a second signal or a second entry; a running bar is never
read (no look-ahead); a PAPER entry through the pipeline; the kill switch refuses it; approval-only raises a proposal and
places nothing; a LIVE row is refused while live_trading is off; missing instrument settings => recorded, no entry; an
exit of the bot's position is never blocked by the bot being off or approval-only; the trade engine's path is unchanged.
"""
import asyncio
import json
import uuid
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import pytest
from sqlalchemy import delete, select

from app.amw_a1 import loader as amw_loader
from app.db.models import AiActionRecord, OrderRecord, PlatformControlRecord, RuntimeCounterRecord, SignalHistoryRecord, TradeRecord, User
from app.engine_provider import contract as c
from app.engine_provider import frames as F
from app.engine_provider import loader as trade_loader
from app.signals import language
from app.signals.language import SignalStructure
from app.signals_feed import service as feed
from app.workers import amw_a1_bot as B
from app.workers import engine_runner as R
from tests.master_fixture import build_master
from tests.test_amw2_watchlists import _set_flag
from tests.test_auth_api import _register, _session_factory, client
from tests.test_contract_execution import _FnoBroker

# The real "Not set" readers (no saved test defaults): what the bot trades comes only from what each test saves.
pytestmark = [pytest.mark.real_option_defaults, pytest.mark.real_automation, pytest.mark.real_order_defaults,
              pytest.mark.real_position_size]

IST = F.IST
D1 = date(2026, 9, 28)                        # a Monday before the fixture master's expiries
M = timedelta(minutes=1)
NIFTY = "NSE_INDEX:NIFTY50"


def _run(coro):
    return asyncio.run(coro)


def at(day: date, hh: int, mm: int, ss: int = 0) -> datetime:
    return datetime.combine(day, time(hh, mm, ss), tzinfo=IST)


class Double:
    """A made-up AMW A1 engine: one buyer signal on NIFTY's read bar (generic tokens of AiAlgoDesk's signal language). No reading rule."""
    name, version, interface, timeframes = "amw_a1", "0.0.0-test", c.INTERFACE_VERSION, ("5m",)

    def __init__(self, *, signal=True, invalidation=98.765):
        self.calls: list[c.EngineRequest] = []
        self.signal, self.invalidation = signal, invalidation

    def read(self, request):
        self.calls.append(request)
        area = c.Area("z0", "buyer", "FRESH", c.PriceRange(99.0, 100.0), "5m", request.as_of)
        signals = ()
        if self.signal and request.symbol == NIFTY:
            card = SignalStructure(side="buyer", timeframe="5m", setup="breakout_retest", steps=("pullback_reached_area", "breakout_retest"))
            signals = (c.Signal(model_id="amw_a1.setup_confirmed", timeframe="5m", bar_end=request.as_of, side="buyer",
                                entry_zone=c.PriceRange(99.0, 100.0), card=card, area_id="z0", invalidation=self.invalidation),)
        return c.EngineResult(interface=c.INTERFACE_VERSION, version=self.version, areas=(area,), signals=signals)


def _minutes(upto: datetime) -> F.SourceBars:
    out, t, i = [], at(D1, 9, 15), 0
    while t < upto:
        p = 100.0 + (i % 5) * 0.25
        out.append(F.RawBar(t, t + M, p, p + 0.5, p - 0.5, p + 0.1, 1000.0))
        t += M
        i += 1
    return F.SourceBars("test source", "1m", tuple(out))


class Collect:
    def __init__(self, upto: datetime):
        self.upto, self.calls = upto, 0

    async def __call__(self, session, *, key, exchange, timeframes, starts, now, cal, scope=None, broker=None, broker_symbol=None, **_):
        self.calls += 1
        return F.SymbolData(symbol=key, exchange=exchange, minutes=_minutes(min(self.upto, now.astimezone(IST)))), []


# --- fixtures -------------------------------------------------------------------------------------------------------------

async def _forget():
    async with _session_factory() as session:
        await session.execute(delete(PlatformControlRecord).where(PlatformControlRecord.key.in_([B.SETTINGS_KEY, R.SETTINGS_KEY])))
        await session.commit()


def _load_master():
    from app.instruments.master import parse_upstox_master, replace_master
    rows = parse_upstox_master(build_master(), "NSE")

    async def go():
        async with _session_factory() as session:
            await replace_master(session, "upstox", ["NSE", "NFO"], rows)
    _run(go())


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    amw_loader.reset_for_tests()
    trade_loader.reset_for_tests()
    R._held.clear()
    _run(_forget())
    _load_master()
    yield
    amw_loader.reset_for_tests()
    trade_loader.reset_for_tests()
    R._held.clear()


def _owner_org(monkeypatch, *, flag_users=False) -> tuple[int, int, str]:
    """A new organisation made the owner's (owner_tenant patched); returns (tenant, user, token)."""
    email = f"amwbot-{uuid.uuid4().hex[:8]}@example.com"
    token = _register(email)

    async def go():
        async with _session_factory() as session:
            user = (await session.scalars(select(User).where(User.email == email))).one()
            return user.tenant_id, user.id
    tenant_id, user_id = _run(go())

    async def owner(session):
        return tenant_id
    monkeypatch.setattr(B, "owner_tenant", owner)
    from app.platform import live_owner
    monkeypatch.setattr(live_owner, "owner_user_id", lambda: user_id)
    return tenant_id, user_id, token


def _store(tenant_id: int, user_id: int, **bot) -> None:
    """The settings `seed` writes, with a one-day data window (the made-up bars cover one day only)."""
    from app.workers.runner_settings import symbols_of

    async def go():
        async with _session_factory() as session:
            values = {"user_id": user_id, "symbols": symbols_of(B.SYMBOLS), "intraday_days": 1, "bot": {"on": True, "mode": "PAPER", **bot}}
            await R.save_settings(session, tenant_id, values, None, key=B.SETTINGS_KEY)
    _run(go())


def _own_settings(token: str, **values) -> None:
    body = {"order_defaults.holding": "INTRADAY", "order_defaults.order_type": "MARKET", "automation.approval_mode": "AUTO", **values}
    out = client.put("/api/me/trade-settings", headers={"Authorization": f"Bearer {token}"}, json={"values": body})
    assert out.status_code == 200, out.text


def _bot_settings(tenant_id: int, **bot) -> None:
    async def go():
        async with _session_factory() as session:
            stored = await R._stored_settings(session, B.SETTINGS_KEY)
            values = dict(stored[str(tenant_id)])
            values["bot"] = {**values.get("bot", {}), **bot}
            await R.save_settings(session, tenant_id, values, None, key=B.SETTINGS_KEY)
    _run(go())


def _due(engine, now, *, upto=None, quote=None):
    amw_loader.set_for_tests(engine)
    collect = Collect(upto or now)

    async def quote_for(session, tenant_id, user, at_):
        return quote
    return _run(B.run_due(_session_factory, now, collect=collect, quote_broker_for=quote_for if quote is not None else None)), collect


def _rows(model, **where):
    async def go():
        async with _session_factory() as session:
            q = select(model)
            for k, v in where.items():
                q = q.where(getattr(model, k) == v)
            return list(await session.scalars(q.order_by(model.id)))
    return _run(go())


def _internal(tenant_id: int) -> list[dict]:
    return [json.loads(r.value) for r in _rows(RuntimeCounterRecord, name=B.DEDUPE) if json.loads(r.value).get("tenant_id") == tenant_id]


# --- B2a: who runs it, signals ---------------------------------------------------------------------------------------------

def test_engine_absent_is_a_no_op_without_a_database_read():
    amw_loader.set_for_tests(None)

    def factory():
        raise AssertionError("no session while the engine is absent")
    report = _run(B.run_due(factory, at(D1, 10, 0, 10)))
    assert report.skipped and report.runner is None


def test_flag_off_nothing_runs(monkeypatch):
    tenant_id, _, _ = _owner_org(monkeypatch)
    from app.platform import controls

    async def off():
        async with _session_factory() as session:
            current = await controls._get(session, controls.KEY_FEATURE_FLAGS)
            flags = dict(current.get("flags") or {})
            flags[B.FLAG] = {"on": False, "tenants": []}
            await controls._set(session, controls.KEY_FEATURE_FLAGS, {"flags": flags}, None)
            await session.commit()

    async def on_again():
        async with _session_factory() as session:
            current = await controls._get(session, controls.KEY_FEATURE_FLAGS)
            flags = dict(current.get("flags") or {})
            flags.pop(B.FLAG, None)
            await controls._set(session, controls.KEY_FEATURE_FLAGS, {"flags": flags}, None)
            await session.commit()
    _run(off())
    try:
        engine = Double()
        report, collect = _due(engine, at(D1, 10, 0, 10))
        assert report.seeded == [] and engine.calls == [] and collect.calls == 0 and _internal(tenant_id) == []
        assert _rows(SignalHistoryRecord, tenant_id=tenant_id) == []
    finally:
        _run(on_again())


def test_the_owner_org_is_seeded_once_in_paper_and_a_user_org_needs_its_flag(monkeypatch):
    tenant_id, user_id, _ = _owner_org(monkeypatch)
    other = _register(f"amwbot-user-{uuid.uuid4().hex[:6]}@example.com")
    other_tenant = client.get("/api/auth/me", headers={"Authorization": f"Bearer {other}"}).json()["tenant_id"]
    report, _ = _due(Double(signal=False), at(D1, 10, 0, 10))
    assert report.seeded == [tenant_id]

    async def stored():
        async with _session_factory() as session:
            return await R._stored_settings(session, B.SETTINGS_KEY)
    row = _run(stored())[str(tenant_id)]
    assert row["user_id"] == user_id and row["bot"] == {"on": True, "mode": "PAPER"}
    assert [s["key"] for s in row["symbols"]] == [NIFTY, "NSE_INDEX:NIFTYBANK", "BSE_INDEX:SENSEX"]   # OPT-FIT P3: SENSEX
    assert str(other_tenant) not in _run(stored())
    report, _ = _due(Double(signal=False), at(D1, 10, 5, 10))
    assert report.seeded == []                                              # idempotent
    _set_flag(B.USERS_FLAG, other_tenant)
    try:
        report, _ = _due(Double(signal=False), at(D1, 10, 10, 10))
        assert report.seeded == [other_tenant] and _run(stored())[str(other_tenant)]["bot"]["mode"] == "PAPER"
    finally:
        _set_flag(B.USERS_FLAG, other_tenant, on=False)


def test_one_closed_bar_gives_one_signal_with_its_own_model_id_and_no_second_one(monkeypatch):
    tenant_id, user_id, _ = _owner_org(monkeypatch)
    _store(tenant_id, user_id)
    engine = Double()
    _due(engine, at(D1, 10, 0, 10))
    assert {r.as_of for r in engine.calls} == {at(D1, 10, 0)}
    assert all(b.end <= at(D1, 10, 0) for r in engine.calls for f in r.frames.values() for b in f.bars)   # no look-ahead
    [row] = _rows(SignalHistoryRecord, tenant_id=tenant_id)
    assert (row.user_id, row.strategy_id, row.symbol, row.direction) == (user_id, B.STRATEGY_ID, "NIFTY", "LONG")
    assert row.entry is None and row.stop_loss is None and row.target1 is None
    [text] = json.loads(row.reasons_json)
    assert language.check(text, "signal_own", own_symbols=["NIFTY"]) == [] and language.call_words(text) == []
    [internal] = _internal(tenant_id)
    assert internal["model_id"] == "amw_a1/amw_a1.setup_confirmed" and internal["history_id"] == row.id
    assert internal["bar_close"] is not None and internal["bot"]["status"] == B.NO_ENTRY      # no instrument set yet
    assert feed.strategy_name(B.STRATEGY_ID) == "AMW A1 bot" == B.DISPLAY_NAME
    # the trade engine's rows stay apart
    assert [r for r in _rows(RuntimeCounterRecord, name=R.DEDUPE) if json.loads(r.value).get("tenant_id") == tenant_id] == []
    # the same bar again (and with the run state gone): no second signal
    calls = len(engine.calls)
    _due(engine, at(D1, 10, 0, 40))
    assert len(engine.calls) == calls

    async def forget_state():
        async with _session_factory() as session:
            await session.execute(delete(RuntimeCounterRecord).where(RuntimeCounterRecord.name == B.STATE))
            await session.commit()
    _run(forget_state())
    report, _ = _due(engine, at(D1, 10, 1))
    assert report.runner.duplicates == 1 and len(_rows(SignalHistoryRecord, tenant_id=tenant_id)) == 1 and report.handled == []


class DailyDouble(Double):
    """AMW P13 (owner D2): the INTRADAY profile also lists the Daily, as context for the chart reading only (the made-up
    minutes cover one day, so only 5m is read beside it here; 15m / 1h keep their own windows)."""
    timeframes = ("5m", "1d")


def test_a_daily_gap_never_blocks_the_intraday_read(monkeypatch):
    """The made-up source has no Daily bars at all (a missing-source gap on 1d): the AMW A1 read still runs on the closed
    5m bar and its signal is written; the Daily's gap is a note, not a data gap. The trade engine keeps every gap blocking."""
    tenant_id, user_id, _ = _owner_org(monkeypatch)
    _store(tenant_id, user_id)
    engine = DailyDouble()
    _due(engine, at(D1, 10, 0, 10))
    assert {r.as_of for r in engine.calls} == {at(D1, 10, 0)}
    assert all(r.frames["1d"].bars == () and r.frames["5m"].bars for r in engine.calls)     # the Daily is empty, still read
    [row] = _rows(SignalHistoryRecord, tenant_id=tenant_id)
    assert row.strategy_id == B.STRATEGY_ID

    async def state():
        async with _session_factory() as session:
            rows = await session.scalars(select(RuntimeCounterRecord).where(RuntimeCounterRecord.name == B.STATE))
            return [json.loads(r.value) for r in rows]
    runs = [run for s in _run(state()) if s.get("symbol") == NIFTY for run in s.get("runs", [])]
    assert runs and runs[-1]["status"] == R.SIGNAL and runs[-1]["problems"] == []
    assert any(n.startswith("context timeframe (not blocking)") for n in runs[-1]["notes"])
    assert B.ENGINE.context_timeframes == ("1d",) and R.TRADE_ENGINE.context_timeframes == ()


def test_a_running_bar_is_never_read(monkeypatch):
    tenant_id, user_id, _ = _owner_org(monkeypatch)
    _store(tenant_id, user_id)
    engine = Double(signal=False)
    _due(engine, at(D1, 10, 1, 50), upto=at(D1, 10, 2))                   # minutes of the running bar already delivered
    assert {r.as_of for r in engine.calls} == {at(D1, 10, 0)}
    assert all(b.end <= at(D1, 10, 0) for r in engine.calls for f in r.frames.values() for b in f.bars)


# --- B2b: the bot side ------------------------------------------------------------------------------------------------------

def _seed(monkeypatch, **bot):
    tenant_id, user_id, token = _owner_org(monkeypatch)
    _store(tenant_id, user_id, **bot)
    return tenant_id, user_id, token


def test_missing_instrument_is_recorded_without_an_entry(monkeypatch):
    tenant_id, _, token = _seed(monkeypatch)
    _own_settings(token)
    report, _ = _due(Double(), at(D1, 10, 0, 10), quote=_FnoBroker(premium=120.0))
    [handled] = report.handled
    assert handled["status"] == B.NO_ENTRY and handled["reason"] == B.NEEDS_INSTRUMENT
    assert len(_rows(SignalHistoryRecord, tenant_id=tenant_id)) == 1                         # the signal is shown
    assert [o for o in _rows(OrderRecord) if o.strategy_id == B.STRATEGY_ID and o.tenant_id == tenant_id] == []
    _bot_settings(tenant_id, instrument="FUTURE")                                              # expiry still not set
    report, _ = _due(Double(), at(D1, 10, 5, 10), quote=_FnoBroker(premium=120.0))
    assert report.handled[0]["status"] == B.NO_ENTRY and "Expiry" in report.handled[0]["reason"], report.handled


def test_a_paper_entry_through_the_pipeline_once_per_signal(monkeypatch):
    tenant_id, user_id, token = _seed(monkeypatch, instrument="FUTURE", expiry_rule="MONTHLY", lots=1)
    _own_settings(token)
    report, _ = _due(Double(), at(D1, 10, 0, 10), quote=_FnoBroker(premium=120.0))
    [handled] = report.handled
    assert handled["status"] == B.ENTERED, handled
    trade = _rows(TradeRecord, id=handled["trade_id"])[0]
    assert trade.mode == "PAPER" and trade.user_id == user_id and trade.instrument_kind == "FUTURE" and trade.underlying_symbol == "NIFTY 50"
    assert trade.broker_order_id is None
    _due(Double(), at(D1, 10, 0, 40), quote=_FnoBroker(premium=120.0))                         # same bar: nothing more
    assert len([o for o in _rows(OrderRecord) if o.strategy_id == B.STRATEGY_ID and o.tenant_id == tenant_id]) == 1


def test_the_kill_switch_refuses_the_entry(monkeypatch):
    from app.core.enums import KillSwitchScope
    from app.kill_switch.checks import disengage, engage
    tenant_id, user_id, token = _seed(monkeypatch, instrument="FUTURE", expiry_rule="MONTHLY", lots=1)
    _own_settings(token)

    async def switch(on: bool):
        async with _session_factory() as session:
            user = await session.get(User, user_id)
            if on:
                await engage(session, KillSwitchScope.TENANT, tenant_id, user, "test")
            else:
                await disengage(session, KillSwitchScope.TENANT, tenant_id)
            await session.commit()
    _run(switch(True))
    try:
        report, _ = _due(Double(), at(D1, 10, 0, 10), quote=_FnoBroker(premium=120.0))
    finally:
        _run(switch(False))
    [handled] = report.handled
    assert handled["status"] == B.NOT_ENTERED and "kill switch" in handled["reason"].lower()
    assert _rows(TradeRecord, tenant_id=tenant_id) == []


def test_approval_only_raises_a_proposal_and_places_nothing(monkeypatch):
    tenant_id, user_id, token = _seed(monkeypatch, instrument="FUTURE", expiry_rule="MONTHLY", lots=1)
    _own_settings(token, **{"automation.approval_mode": "APPROVAL"})          # his own "Ask me first"
    report, _ = _due(Double(), at(D1, 10, 0, 10), quote=_FnoBroker(premium=120.0))
    [handled] = report.handled
    assert handled["status"] == B.PROPOSED and handled["proposal_id"]
    [action] = _rows(AiActionRecord, id=handled["proposal_id"])
    assert action.action == "ENTRY" and action.status == "PROPOSED" and action.owner_user_id == user_id
    evidence = json.loads(action.evidence_json)
    assert evidence["source"] == "amw_a1" and evidence["mode"] == "PAPER" and evidence["structure"]["kind"] == "CONTRACT"
    assert "AMW A1 bot" in action.reason and "amw_a1" not in action.reason.split(" - ")[0]
    assert _rows(TradeRecord, tenant_id=tenant_id) == []
    assert [o for o in _rows(OrderRecord) if o.strategy_id == B.STRATEGY_ID and o.tenant_id == tenant_id] == []


def test_new_entries_not_chosen_places_nothing(monkeypatch):
    tenant_id, _, token = _seed(monkeypatch, instrument="FUTURE", expiry_rule="MONTHLY", lots=1)
    _own_settings(token, **{"automation.approval_mode": None})
    report, _ = _due(Double(), at(D1, 10, 0, 10), quote=_FnoBroker(premium=120.0))
    assert report.handled[0]["status"] == B.NO_ENTRY and "New entries" in report.handled[0]["reason"]
    assert _rows(TradeRecord, tenant_id=tenant_id) == []


def test_live_is_refused_while_live_trading_is_off(monkeypatch):
    tenant_id, _, token = _seed(monkeypatch, instrument="FUTURE", expiry_rule="MONTHLY", lots=1, mode="LIVE")
    _own_settings(token)
    report, _ = _due(Double(), at(D1, 10, 0, 10), quote=_FnoBroker(premium=120.0))
    [handled] = report.handled
    assert handled["status"] == B.NOT_ENTERED and handled["mode"] == "LIVE"
    [order] = [o for o in _rows(OrderRecord) if o.strategy_id == B.STRATEGY_ID and o.tenant_id == tenant_id]
    assert order.status == "REJECTED" and order.mode == "LIVE"
    assert _rows(TradeRecord, tenant_id=tenant_id) == []


def test_a_signal_reached_late_is_not_entered(monkeypatch):
    tenant_id, _, token = _seed(monkeypatch, instrument="FUTURE", expiry_rule="MONTHLY", lots=1)
    _own_settings(token)

    async def internal_for(when):
        return {"tenant_id": tenant_id, "bar_end": when.astimezone(UTC).isoformat(), "side": "buyer", "bar_close": 100.0,
                "invalidation": 98.0, "shown": "NIFTY", "timeframe": "5m", "bot": None}

    async def go():
        async with _session_factory() as session:
            stored = await R._stored_settings(session, B.SETTINGS_KEY)
            return await B.decide(session, "k", await internal_for(at(D1, 10, 0)), stored[str(tenant_id)], at(D1, 10, 30))
    assert _run(go())["status"] == B.LATE


def test_an_exit_of_the_bots_position_is_never_blocked(monkeypatch):
    from app.trading.position_monitor import close_position
    tenant_id, user_id, token = _seed(monkeypatch, instrument="FUTURE", expiry_rule="MONTHLY", lots=1)
    _own_settings(token)
    report, _ = _due(Double(), at(D1, 10, 0, 10), quote=_FnoBroker(premium=120.0))
    trade_id = report.handled[0]["trade_id"]
    _bot_settings(tenant_id, on=False)                                         # the bot switched off ...
    _set_flag("approval_only_entries", tenant_id)                              # ... and approval-only on
    try:
        async def close():
            async with _session_factory() as session:
                trade = await session.get(TradeRecord, trade_id)
                return await close_position(session, trade, 118.0, "Stop loss hit")
        _run(close())
    finally:
        _set_flag("approval_only_entries", tenant_id, on=False)
    [trade] = _rows(TradeRecord, id=trade_id)
    assert trade.exit_time is not None


# --- boundaries -------------------------------------------------------------------------------------------------------------

def test_the_trade_engine_spec_keeps_every_name():
    t = R.TRADE_ENGINE
    assert (t.flag, t.strategy_id, t.display_name, t.settings_key, t.state, t.dedupe, t.day_log, t.lock_prefix, t.model_prefix,
            t.keep_close) == ("trade_engine", "trade_engine", "Signal engine", "trade_engine_runner", "engine_run_state",
                              "engine_signal", "engine_run_day", "atp:trade_engine:symbol:", "", False)
    a = B.ENGINE
    assert not {a.settings_key, a.state, a.dedupe, a.day_log, a.lock_prefix, a.strategy_id} & {
        t.settings_key, t.state, t.dedupe, t.day_log, t.lock_prefix, t.strategy_id}
    assert a.model_of("m") != t.model_of("m")


def test_the_bot_places_through_the_pipeline_only_and_never_with_a_broker():
    text = Path(B.__file__).read_text()
    assert "atp_private" not in text and "place_order" not in text and "close_position" not in text
    call = text[text.index("await execute_signal_for_user("):]
    call = call[:call.index(")\n")]
    assert "broker=" not in call.replace("quote_broker=", "") and "origin=" not in call and "approval_action_id" not in call
    assert text.index("approval.required(") < text.index("await execute_signal_for_user(")
    assert '"mode": "PAPER"' in text and '"LIVE"}' not in text                 # seeded PAPER only
