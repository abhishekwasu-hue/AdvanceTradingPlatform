"""TICK-FIX (owner order): a broker master's tick size is stored and used in RUPEES.

Upstox, Dhan and Angel One give the tick in PAISE (5.0 = Rs 0.05); Zerodha, Fyers, Shoonya and Groww in rupees. The master
and the adapters turn every tick into rupees at load (app/instruments/ticks.py), a sanity guard refuses an NSE / BSE option or
index-future tick above Rs 1 (and any NSE / BSE tick below 0.25 paise) - Rs 0.05 is kept, the row is never dropped, logged
once - and a data migration fixes the stored Upstox rows (downgrade restores them). One test per place that uses a tick.
"""
import asyncio
import gzip
import importlib.util
import json
import logging
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import sqlalchemy as sa
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory

from app.brokers.base import round_stop_trigger
from app.brokers.models import BrokerCredentials, Instrument
from app.brokers.upstox import UpstoxBroker
from app.core.enums import InstrumentKind, OrderSide, SignalDirection
from app.execution import approval
from app.instruments import contracts, master, ticks
from app.option_chain import futures_chain
from app.option_fit import order as option_fit_order
from app.paper import fno_position_actions, fno_ticket
from tests.master_fixture import NIFTY_EXPIRIES, build_master
from tests.test_auth_api import _session_factory
from tests.test_brokers import _mock_client

BACKEND = Path(__file__).resolve().parents[1]
REVISION = "c8e2a4f6b0d1"
MONTHLY = NIFTY_EXPIRIES[-1]


def _run(coro):
    return asyncio.run(coro)


def _upstox(segment, itype, tick, *, underlying="NIFTY", symbol="X", lot=75, key="1", expiry=1793318400000, strike=24500.0):
    row = {"segment": segment, "exchange": segment.split("_")[0], "instrument_type": itype, "instrument_key": f"{segment}|{key}",
           "trading_symbol": symbol, "underlying_symbol": underlying, "lot_size": lot, "expiry": expiry, "strike_price": strike}
    if tick is not None:
        row["tick_size"] = tick
    return row


@pytest.fixture(autouse=True)
def _fresh_log_memory():
    ticks._logged.clear()
    yield
    ticks._logged.clear()


# --- the unit and the guard (app/instruments/ticks.py) -------------------------------------------------------------------

def test_paise_become_rupees():
    assert ticks.paise_to_rupees(5.0) == 0.05 and ticks.paise_to_rupees("5.000000") == 0.05
    assert ticks.paise_to_rupees(10.0) == 0.1 and ticks.paise_to_rupees(1.0) == 0.01 and ticks.paise_to_rupees(0.25) == 0.0025
    assert ticks.paise_to_rupees(500.0) == 5.0
    for nothing in (None, "", 0, "0.000000", "abc", -5):
        assert ticks.paise_to_rupees(nothing) is None


def test_the_guard_refuses_an_option_or_index_future_tick_above_one_rupee_and_logs_once(caplog):
    caplog.set_level(logging.WARNING, logger="app.instruments.ticks")
    kw = {"broker": "upstox", "exchange": "NFO"}
    assert ticks.guard_tick(5.0, instrument_type="CE", underlying="NIFTY", symbol="A", **kw) == 0.05      # paise read as rupees
    assert ticks.guard_tick(5.0, instrument_type="PE", underlying="NIFTY", symbol="B", **kw) == 0.05
    assert ticks.guard_tick(5.0, instrument_type="CE", underlying="NIFTY", symbol="C", **kw) == 0.05
    assert ticks.guard_tick(10.0, instrument_type="FUT", underlying="NIFTY", **kw) == 0.05                # an index future
    assert ticks.guard_tick(10.0, instrument_type="FUTIDX", underlying="X", **kw) == 0.05
    assert ticks.guard_tick(2.0, instrument_type="OPTIDX", underlying="SENSEX", broker="angel_one", exchange="BFO") == 0.05
    warnings = [r.getMessage() for r in caplog.records]
    assert len([w for w in warnings if " CE " in w]) == 1 and len([w for w in warnings if " PE " in w]) == 1   # once per kind
    assert "above Rs 1" in warnings[0] and "first: A" in warnings[0]


def test_the_guard_keeps_real_rupee_ticks():
    kw = {"broker": "upstox", "exchange": "NFO"}
    assert ticks.guard_tick(0.05, instrument_type="CE", underlying="NIFTY", **kw) == 0.05
    assert ticks.guard_tick(0.01, instrument_type="CE", underlying="IDEA", **kw) == 0.01                  # a stock option < Rs 250
    assert ticks.guard_tick(1.0, instrument_type="CE", underlying="NIFTY", **kw) == 1.0                   # the limit itself
    assert ticks.guard_tick(0.2, instrument_type="FUT", underlying="BANKNIFTY", **kw) == 0.2
    assert ticks.guard_tick(5.0, instrument_type="FUT", underlying="SHREECEM", **kw) == 5.0               # a stock future: Rs 5
    assert ticks.guard_tick(5.0, instrument_type="EQ", underlying="SHREECEM", broker="upstox", exchange="NSE") == 5.0
    assert ticks.guard_tick(0.0025, instrument_type="CE", underlying="USDINR", **kw) == 0.0025            # currency
    assert ticks.guard_tick(5.0, instrument_type="FUT", underlying="CRUDEOIL", broker="upstox", exchange="MCX") == 5.0
    assert ticks.guard_tick(None, instrument_type="CE", underlying="NIFTY", **kw) == 0.05                  # none given: as before


def test_the_guard_refuses_a_sub_quarter_paisa_tick_on_nse_bse():
    """A rupee value divided by 100 again (0.05 -> 0.0005) is a unit error too."""
    assert ticks.guard_tick(0.0005, instrument_type="CE", underlying="NIFTY", broker="upstox", exchange="NFO") == 0.05
    assert ticks.guard_tick(0.0005, instrument_type="EQ", underlying="RELIANCE", broker="dhan", exchange="NSE") == 0.05
    assert ticks.guard_tick(0.0005, instrument_type="SPOT", broker="coindcx", exchange="COINDCX") == 0.0005   # not NSE / BSE


def test_the_guard_knows_the_masters_index_underlyings():
    assert ticks.INDEX_UNDERLYINGS == frozenset(master.INDEX_SYMBOLS)


# --- load: the master and the paise adapters -------------------------------------------------------------------------------

def test_the_upstox_master_stores_rupees():
    rows = master.parse_upstox_master([
        _upstox("NSE_FO", "CE", 5.0, key="1", symbol="NIFTY OPT"),
        _upstox("NSE_FO", "FUT", 10.0, key="2", symbol="NIFTY FUT", strike=0),
        _upstox("NSE_FO", "FUT", 20.0, key="3", symbol="BANKNIFTY FUT", underlying="BANKNIFTY", strike=0),
        _upstox("NSE_FO", "PE", 1.0, key="4", symbol="IDEA OPT", underlying="IDEA"),
        _upstox("NSE_FO", "FUT", 500.0, key="5", symbol="SHREECEM FUT", underlying="SHREECEM", strike=0),
        _upstox("BSE_FO", "CE", 5.0, key="6", symbol="SENSEX OPT", underlying="SENSEX"),
        _upstox("NSE_FO", "CE", 900.0, key="7", symbol="BAD OPT"),                     # Rs 9 on an option: refused
        _upstox("NSE_EQ", "EQ", 5.0, key="8", symbol="RELIANCE", underlying=None, lot=1, expiry=None, strike=0),
        _upstox("NSE_INDEX", "INDEX", None, key="9", symbol="NIFTY 50", underlying=None, lot=1, expiry=None, strike=0),
    ], "NSE")
    got = {r.tradingsymbol: r.tick_size for r in rows}
    assert got == {"NIFTY OPT": 0.05, "NIFTY FUT": 0.1, "BANKNIFTY FUT": 0.2, "IDEA OPT": 0.01, "SHREECEM FUT": 5.0,
                   "SENSEX OPT": 0.05, "BAD OPT": 0.05, "RELIANCE": 0.05, "NIFTY 50": 0.05}


def test_an_adapter_instrument_list_is_stored_in_rupees_and_guarded():
    rows = master.parse_broker_instruments("zerodha", [
        Instrument(instrument_token="1", exchange="NFO", tradingsymbol="NIFTY26DEC24500CE", name="NIFTY", instrument_type="CE",
                   lot_size=75, tick_size=0.05, expiry="2026-12-29", strike=24500.0),
        Instrument(instrument_token="2", exchange="NFO", tradingsymbol="NIFTY26DEC24600CE", name="NIFTY", instrument_type="CE",
                   lot_size=75, tick_size=5.0, expiry="2026-12-29", strike=24600.0),           # paise slipped through
    ])
    assert [r.tick_size for r in rows] == [0.05, 0.05]


def test_the_upstox_adapter_reads_paise_as_rupees():
    raw = gzip.compress(json.dumps([
        _upstox("NSE_FO", "CE", 5.0, key="43001", symbol="NIFTY 24500 CE"),
        _upstox("NSE_FO", "FUT", 10.0, key="43002", symbol="NIFTY FUT", strike=0),
    ]).encode())

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=raw)

    broker = UpstoxBroker(BrokerCredentials(api_key="k", access_token="t"), client=_mock_client(handler, UpstoxBroker.BASE_URL))
    assert {i.tradingsymbol: i.tick_size for i in _run(broker.get_instruments("NFO"))} == {"NIFTY 24500 CE": 0.05, "NIFTY FUT": 0.1}


def test_the_dhan_and_angel_adapters_read_paise_as_rupees():
    """Dhan (tests/test_phase_af_dhan.py's master, now in the real paise format: SEM_TICK_SIZE 5.000000) and Angel One
    (OpenAPIScripMaster tick_size "5.000000"; the index row "0.000000" keeps Rs 0.05)."""
    from tests import test_phase_ac_angel_one as angel
    from tests import test_phase_af_dhan as dhan
    dhan_broker = dhan._broker(dhan._Server())
    assert {i.tick_size for i in _run(dhan_broker.get_instruments("NFO"))} == {0.05}
    assert {i.tick_size for i in _run(dhan_broker.get_instruments("NSE"))} == {0.05}
    angel_broker = angel._broker(angel._Server())
    _run(angel_broker.authenticate())
    assert {i.tick_size for i in _run(angel_broker.get_instruments("NFO"))} == {0.05}
    assert {i.tick_size for i in _run(angel_broker.get_instruments("NSE"))} == {0.05}


# --- every place that uses a contract's tick ---------------------------------------------------------------------------

def _load_fixture():
    rows = master.parse_upstox_master(build_master(), "NSE")

    async def go():
        async with _session_factory() as session:
            await master.replace_master(session, "upstox", ["NSE", "NFO"], rows)
    _run(go())


def test_stored_fixture_rows_hold_rupee_ticks():
    _load_fixture()

    async def go():
        async with _session_factory() as session:
            option = await master.find_option(session, "NIFTY", MONTHLY, 24500.0, "CE")
            future = await master.find_future(session, "NIFTY", MONTHLY)
            equity = await master.find_by_symbol(session, "RELIANCE")
            return option, future, equity
    option, future, equity = _run(go())
    assert (option.tick_size, future.tick_size, equity.tick_size) == (0.05, 0.1, 0.05)
    assert master.as_dict(option)["tick_size"] == 0.05                 # the instruments API


def test_the_order_ticket_contract_and_its_checks_use_the_rupee_tick():
    """fno_ticket.find_contract -> Contract.tick_size; ask_errors (limit / trigger / stop / target on the tick);
    position_stop (the PREMIUM-FLOOR hotfix removed the one-tick stand-in: no stop of his = 0 on either side, whatever the
    tick); the contract dict the ticket and the frontend read."""
    _load_fixture()

    async def go():
        async with _session_factory() as session:
            return await fno_ticket.find_contract(session, "NIFTY", MONTHLY, 24500.0, "CE")
    contract = _run(go())
    assert contract.tick_size == 0.05 and contract.as_dict()["tick_size"] == 0.05
    ask = fno_ticket.OrderAsk(underlying="NIFTY", expiry=MONTHLY, strike=24500.0, right="CE", side="BUY", lots=1,
                              order_type="SL", product="NRML", price=102.4, trigger_price=102.35, stop_loss=88.15, target=130.05)
    assert fno_ticket.ask_errors(ask, contract.tick_size) == []
    ask.stop_loss = 88.17
    assert fno_ticket.ask_errors(ask, contract.tick_size) == ["Stop-loss 88.17 is not a multiple of the tick size 0.05"]
    assert fno_ticket.position_stop("BUY", None, contract.tick_size) == 0.0
    assert fno_ticket.position_stop("BUY", 88.15, contract.tick_size) == 88.15
    assert fno_ticket._spec(contract).tick_size == 0.05


def test_a_future_contract_and_the_futures_chain_row_use_the_rupee_tick():
    _load_fixture()

    async def go():
        async with _session_factory() as session:
            contract = await fno_ticket.find_contract(session, "NIFTY", MONTHLY, None, "FUT")
            row = await master.find_future(session, "NIFTY", MONTHLY)
            return contract, futures_chain._row_future(row, "NIFTY")
    contract, chain_row = _run(go())
    assert contract.tick_size == 0.1 and chain_row.tick_size == 0.1 and chain_row.as_dict()["tick_size"] == 0.1


def test_modifying_a_waiting_exit_checks_the_level_on_the_rupee_tick():
    _load_fixture()

    async def go():
        async with _session_factory() as session:
            option = await master.find_option(session, "NIFTY", MONTHLY, 24500.0, "CE")
            return await fno_position_actions._tick(session, option.tradingsymbol)
    tick = _run(go())
    assert tick == 0.05 and fno_ticket.on_tick(102.35, tick) and not fno_ticket.on_tick(102.37, tick)


def test_the_strategy_contract_resolvers_carry_the_rupee_tick():
    """contracts._resolved (deployments) and option_fit's leg resolver -> ResolvedContract.tick_size."""
    _load_fixture()

    async def go():
        async with _session_factory() as session:
            record = await master.find_option(session, "NIFTY", MONTHLY, 24500.0, "CE")
            resolved = contracts._resolved(SimpleNamespace(kind=InstrumentKind.OPTION, position=None), record, "NIFTY", "NIFTY 50",
                                           right="CE", entry_side=OrderSide.BUY, trade_direction=SignalDirection.LONG)
            fit = await option_fit_order._contract(session, "NIFTY 50", {"option_type": "CE", "expiry": MONTHLY.isoformat(),
                                                                          "strike": 24500, "direction": "BUY"},
                                                   direction=SignalDirection.LONG, today=date(2026, 10, 1), single=True)
            return resolved, fit
    resolved, fit = _run(go())
    assert resolved.tick_size == 0.05 and resolved.as_dict()["tick_size"] == 0.05 and fit.tick_size == 0.05


def test_live_stop_trigger_rounding_is_on_the_rupee_grid():
    """brokers/base.round_stop_trigger: an NFO option's stop never reads the instrument table - the registry holds MCX /
    crypto only, NSE / BSE / NFO / BFO use Rs 0.05. A sell stop moves down, a buy stop up; never onto a Rs 5 grid."""
    assert round_stop_trigger(88.17, OrderSide.SELL, symbol="NIFTY26D2924500CE", exchange="NFO") == 88.15
    assert round_stop_trigger(88.17, OrderSide.BUY, symbol="NIFTY26D2924500CE", exchange="NFO") == 88.2
    assert round_stop_trigger(88.15, OrderSide.SELL, symbol="NIFTY26D2924500CE", exchange="NFO") == 88.15
    assert round_stop_trigger(88.17, OrderSide.SELL, tick=0.05) == 88.15
    assert round_stop_trigger(5.0, OrderSide.SELL, symbol="NIFTY26D2924500CE", exchange="NFO") == 5.0      # unchanged value


def test_the_approval_requote_tick_is_the_rupee_tick():
    assert approval.tick_size_for("NIFTY26D2924500CE") == 0.05
    assert approval.tick_size_for("NATURALGAS") == 0.1             # the registry's own MCX tick


# --- the stored rows: the data migration -----------------------------------------------------------------------------------

def _script() -> ScriptDirectory:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    return ScriptDirectory.from_config(cfg)


def _load(name: str, path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_migration_is_the_single_head_and_passes_the_rollback_lint():
    script = _script()
    heads = script.get_heads()
    assert len(heads) == 1 and REVISION in {r.revision for r in script.iterate_revisions(heads[0], "base")}
    assert script.get_revision(REVISION).down_revision == "f1a3c5e7b9d2"
    lint = _load("migration_rollback_safety", BACKEND / "scripts" / "migration_rollback_safety.py")
    assert lint.lint() == []


ROWS = [  # id, broker, exchange, type, underlying, tick
    (1, "upstox", "NFO", "CE", "NIFTY", 5.0),
    (2, "upstox", "NFO", "FUT", "NIFTY", 10.0),
    (3, "upstox", "NFO", "PE", "IDEA", 1.0),
    (4, "upstox", "NFO", "FUT", "SHREECEM", 500.0),
    (5, "upstox", "NSE", "INDEX", "NIFTY", 0.05),        # the parser's own fallback: already rupees
    (6, "upstox", "NFO", "CE", "USDINR", 0.25),
    (7, "upstox", "NFO", "CE", "NIFTY", 900.0),          # Rs 9 on an option: the guard
    (8, "zerodha", "NFO", "CE", "NIFTY", 0.05),          # another broker: untouched
    (9, "upstox", "NFO", "CE", "NIFTY", 5.0),            # re-synced by the new loader before a downgrade (below)
]


def _ticks(conn) -> dict:
    return dict(conn.execute(sa.text("SELECT id, tick_size FROM instruments ORDER BY id")).all())


def test_migration_fixes_upstox_rows_and_downgrade_restores_them():
    mig = _load("tick_fix_migration", _script().get_revision(REVISION).path)
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE instruments (id INTEGER PRIMARY KEY, broker VARCHAR(50) NOT NULL, exchange VARCHAR(20) "
                             "NOT NULL, instrument_type VARCHAR(10) NOT NULL, underlying VARCHAR(50), tick_size FLOAT NOT NULL)"))
        for row in ROWS:
            conn.execute(sa.text("INSERT INTO instruments VALUES (:a, :b, :c, :d, :e, :f)"),
                         dict(zip("abcdef", row, strict=True)))
        with Operations.context(MigrationContext.configure(conn)):
            mig.upgrade()
        after = _ticks(conn)
        assert after == {1: 0.05, 2: 0.1, 3: 0.01, 4: 5.0, 5: 0.05, 6: 0.0025, 7: 0.05, 8: 0.05, 9: 0.05}
        assert conn.execute(sa.text("SELECT COUNT(*) FROM instruments_tick_fix_backup")).scalar_one() == 7
        conn.execute(sa.text("UPDATE instruments SET tick_size = 0.1 WHERE id = 9"))     # the loader wrote it since
        with Operations.context(MigrationContext.configure(conn)):
            mig.downgrade()
        assert _ticks(conn) == {1: 5.0, 2: 10.0, 3: 1.0, 4: 500.0, 5: 0.05, 6: 0.25, 7: 900.0, 8: 0.05, 9: 0.1}
        assert "instruments_tick_fix_backup" not in sa.inspect(conn).get_table_names()


def test_the_migration_rule_matches_the_loader():
    """Every paise value the loader turns into rupees, the migration turns into the same rupees (rows 1-7 above)."""
    for _, _, exchange, itype, underlying, tick in ROWS[:7]:
        if tick == 0.05:
            continue
        expect = ticks.rupee_tick_from_paise(tick, broker="upstox", exchange=exchange, instrument_type=itype, underlying=underlying)
        assert expect == {5.0: 0.05, 10.0: 0.1, 1.0: 0.01, 500.0: 5.0, 0.25: 0.0025, 900.0: 0.05}[tick]
