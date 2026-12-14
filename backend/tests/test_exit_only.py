"""Owner order EXIT-ONLY (narrowed scope): the platform-made "Premium floor" is gone.

A bought option placed from the F&O ticket / basket without a stop of the user's own used to store one tick as a "no
stop" stand-in (`fno_ticket.position_stop`); the position monitor read it as a premium floor and closed the leg - on a
basket hedge, the whole basket. It stores 0 ("no stop") now, so nothing fires for a leg the user gave no stop. A stop the
user set himself keeps working exactly as before. The data migration clears the stand-in on open PAPER legs (reversible).
"""
import importlib.util
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa

from app.paper import fno_ticket
from app.risk_engine.risk_manager import RiskManager
from app.trading import position_monitor as pm
from app.trading.exit_logic import check_contract_exit
from tests.test_fno2_basket import condor  # noqa: F401 - the fixture
from tests.test_hedge_short_first_linked import _leg, _rows, _sweep
from tests.test_live_margin_recon_basket import _sweep as _basket_sweep
from tests.test_terminal_t1 import _trade, _who
from tests.test_tt8_basket_group import _basket, _trades

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "alembic" / "versions" / "e7c1a3f5b9d4_exit_only_clear_no_stop_stand_in.py"


# --- position_stop: no stand-in --------------------------------------------------------------------------------------

def test_a_bought_position_without_his_stop_stores_no_stop():
    assert fno_ticket.position_stop("BUY", None, 0.05) == 0.0
    assert fno_ticket.position_stop("BUY", None, 5.0) == 0.0                 # whatever the contract's tick size
    assert fno_ticket.position_stop("SELL", None, 0.05) == 0.0
    assert fno_ticket.position_stop("BUY", 30.0, 0.05) == 30.0               # his own stop: as typed
    assert fno_ticket.position_stop("SELL", 120.0, 0.05) == 120.0


def test_a_bought_option_without_a_stop_still_sizes_against_the_whole_premium():
    from app.core.enums import SignalDirection, SignalGrade
    from app.core.models import RiskConfig, Signal
    from app.risk_engine.risk_manager import TradingDayState

    cfg = RiskConfig(capital=1_000_000.0, risk_per_trade_pct=1.0)            # ₹10,000 risk per trade
    signal = Signal(symbol="NIFTY 25450 PE", strategy_id="manual_fno", strategy_name="t", direction=SignalDirection.LONG,
                    timestamp=datetime.now(UTC), entry=50.0, stop_loss=fno_ticket.position_stop("BUY", None, 0.05), grade=SignalGrade.VALID)
    decision = RiskManager(cfg).validate_and_size(signal, TradingDayState())
    assert decision.approved and decision.quantity == pytest.approx(10_000 / 50.0)     # risk per unit = the premium
    assert fno_ticket.max_loss("BUY", 50.0, None, 75)["value"] == 50.0 * 75


# --- no platform floor: nothing closes for a leg he gave no stop -------------------------------------------------------

def test_a_manual_baskets_bought_hedge_without_his_stop_closes_nothing_at_any_premium(condor):  # noqa: F811 - the fixture
    t, _, legs = _basket(condor, "exit-only")
    sym = {k: v[2] for k, v in legs.items()}
    hedges = [tr for tr in _trades(t["tenant_id"]) if tr.leg_role == "LONG"]
    assert hedges and all(float(h.stop_loss) == 0.0 for h in hedges)           # no stand-in stored
    for premium in (0.05, 0.0):
        _basket_sweep(t["tenant_id"], {sym["long_put"]: premium, sym["long_call"]: premium,
                                       sym["short_put"]: 80.0, sym["short_call"]: 80.0})
        assert all(tr.exit_time is None for tr in _trades(t["tenant_id"]))     # no leg, no basket


def test_a_separate_order_hedge_without_his_stop_closes_nothing():
    who = _who("xo-sep")
    short, s_sym = _leg(who, 83500, "CE", "SHORT", stop=0.0, price=60.0)
    hedge, h_sym = _leg(who, 83800, "CE", "LONG", stop=0.0, price=12.0)
    _sweep(who["tenant_id"], {s_sym: 30.0, h_sym: 0.05})
    rows = _rows(who["tenant_id"])
    assert rows[short].exit_time is None and rows[hedge].exit_time is None


def test_his_own_stop_on_a_bought_option_still_exits_as_before():
    who = _who("xo-own")
    tid = _trade(who, symbol=f"NIFTY 25450 PE X{who['tenant_id']}", strategy_id="manual_fno", instrument_kind="OPTION",
                 exchange="NFO", expiry=date.today() + timedelta(days=7), direction="LONG", entry_price=50.0, quantity=75.0,
                 stop_loss=30.0)
    _sweep(who["tenant_id"], {_rows(who["tenant_id"])[tid].symbol: 29.0})
    row = _rows(who["tenant_id"])[tid]
    assert row.exit_time is not None and row.exit_reason == "Premium floor" and float(row.exit_price) == 29.0


def test_check_contract_exit_is_unchanged_for_a_stop_he_set():
    class Trade:
        instrument_kind, underlying_direction, underlying_stop_loss = "OPTION", None, None
        underlying_target1 = underlying_target2 = None

        def __init__(self, direction, stop):
            self.direction, self.stop_loss = direction, stop

    assert check_contract_exit(Trade("LONG", 0.0), 0.05, None) is None       # no stop: never a floor
    assert check_contract_exit(Trade("LONG", 30.0), 29.0, None) == ("Premium floor", 29.0)
    assert check_contract_exit(Trade("SHORT", 0.0), 500.0, None) is None
    assert check_contract_exit(Trade("SHORT", 120.0), 121.0, None) == ("Premium ceiling", 121.0)
    assert not pm.has_own_stop(Trade("LONG", 0.0))


# --- the data migration -------------------------------------------------------------------------------------------------

def _module():
    spec = importlib.util.spec_from_file_location("exit_only_migration", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_migration_is_on_the_one_head_chain_and_passes_the_rollback_lint():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from scripts.migration_rollback_safety import lint
    module = _module()
    assert module.revision == "e7c1a3f5b9d4" and module.down_revision == "9d1f3b5a7c2e" and module.ROLLBACK_SAFE is True
    assert module.ROLLBACK_SAFE_REASON
    assert not [p for p in lint() if p.startswith(MIGRATION.name)]
    script = ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini")))
    heads = script.get_heads()
    assert len(heads) == 1 and "e7c1a3f5b9d4" in {r.revision for r in script.walk_revisions("base", heads[0])}


ROWS = [
    # id, mode, kind, direction, strategy, stop, symbol, group_meta, exit_time -> expected stop after upgrade
    (1, "PAPER", "OPTION", "LONG", "manual_fno", 5.0, "SENSEX A PE", json.dumps({"basket_group": "b1"}), None, 0.0),   # basket hedge
    (2, "PAPER", "OPTION", "LONG", "manual_fno", 0.05, "NIFTY B CE", None, None, 0.0),                        # = tick size
    (3, "PAPER", "OPTION", "LONG", "manual_fno", 30.0, "NIFTY C CE", None, None, 30.0),                       # his own stop
    (4, "LIVE", "OPTION", "LONG", "manual_fno", 0.05, "NIFTY B CE", None, None, 0.05),                        # LIVE: untouched
    (5, "PAPER", "OPTION", "SHORT", "manual_fno", 120.0, "SENSEX D CE", json.dumps({"basket_group": "b1"}), None, 120.0),
    (6, "PAPER", "OPTION", "LONG", "manual_fno", 5.0, "SENSEX E PE", json.dumps({"basket_group": "b2"}), "2026-12-01", 5.0),  # closed
    (7, "PAPER", "OPTION", "LONG", "deploy:1", 0.05, "NIFTY B CE", None, None, 0.05),                         # not a ticket leg
    (8, "PAPER", "FUTURE", "LONG", "manual_fno", 0.05, "NIFTY B CE", None, None, 0.05),
]


def test_the_migration_clears_the_stand_in_on_open_paper_legs_only_and_goes_back_down(tmp_path):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _module()
    eng = sa.create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    with eng.begin() as conn:
        conn.execute(sa.text("CREATE TABLE trades (id INTEGER PRIMARY KEY, mode VARCHAR(10), instrument_kind VARCHAR(12), "
                             "direction VARCHAR(10), strategy_id VARCHAR(100), stop_loss FLOAT, symbol VARCHAR(50), "
                             "group_meta TEXT, exit_time TIMESTAMP)"))
        conn.execute(sa.text("CREATE TABLE instruments (id INTEGER PRIMARY KEY, tradingsymbol VARCHAR(100), tick_size FLOAT)"))
        conn.execute(sa.text("INSERT INTO instruments (tradingsymbol, tick_size) VALUES ('NIFTY B CE', 0.05), ('NIFTY C CE', 0.05)"))
        for row in ROWS:
            conn.execute(sa.text("INSERT INTO trades (id, mode, instrument_kind, direction, strategy_id, stop_loss, symbol, group_meta, "
                                 "exit_time) VALUES (:i, :m, :k, :d, :s, :sl, :sym, :g, :x)"),
                         dict(zip(("i", "m", "k", "d", "s", "sl", "sym", "g", "x"), row[:9])))
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            module.upgrade()
        after = dict(conn.execute(sa.text("SELECT id, stop_loss FROM trades")).all())
        assert after == {row[0]: row[9] for row in ROWS}
        assert dict(conn.execute(sa.text("SELECT trade_id, old_stop_loss FROM exit_only_stop_backup")).all()) == {1: 5.0, 2: 0.05}
        with Operations.context(ctx):
            module.downgrade()
        assert dict(conn.execute(sa.text("SELECT id, stop_loss FROM trades")).all()) == {row[0]: row[5] for row in ROWS}
        assert "exit_only_stop_backup" not in sa.inspect(conn).get_table_names()
