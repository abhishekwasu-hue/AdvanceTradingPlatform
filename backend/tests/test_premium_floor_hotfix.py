"""PREMIUM-FLOOR hotfix (owner 14 Dec): no "Premium floor" exit from a stop the user never set.

The 14 Dec basket: a bought NIFTY 25450 PE hedge (entry 7.10) carried stop 5.0 - the one-tick "no stop" stand-in taken
from the broker file's tick in paise - fired "Premium floor" at 4.95 and closed the whole basket, cutting a profitable
sold leg. Now: no stand-in is stored, a stop of 0 never fires, and open PAPER stand-in legs are reset (reversible)."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.paper import fno_ticket
from app.trading.exit_logic import check_contract_exit

BACKEND = Path(__file__).resolve().parents[1]


def _leg(direction, stop):
    return SimpleNamespace(instrument_kind="OPTION", direction=direction, stop_loss=stop, underlying_direction=None,
                           underlying_stop_loss=None, underlying_target1=None, underlying_target2=None)


def test_a_bought_option_without_his_stop_stores_no_stop():
    assert fno_ticket.position_stop("BUY", None, 5.0) == 0.0          # the broker file's paise tick never becomes a stop
    assert fno_ticket.position_stop("BUY", None, 0.05) == 0.0
    assert fno_ticket.position_stop("SELL", None, 0.05) == 0.0
    assert fno_ticket.position_stop("BUY", 6.5, 0.05) == 6.5            # his own typed stop is kept as he typed it


def test_a_hedge_with_no_stop_never_exits_on_its_premium():
    for price in (4.95, 0.05, 0.0):
        assert check_contract_exit(_leg("LONG", 0.0), price, None) is None
    assert check_contract_exit(_leg("SHORT", 0.0), 500.0, None) is None


def test_his_own_typed_stop_still_works():
    # Owner order EXIT-ONLY (#1336): his own typed stop exits as "Stop Loss" (no platform floor / ceiling label)
    assert check_contract_exit(_leg("LONG", 6.5), 6.4, None) == ("Stop Loss", 6.4)
    assert check_contract_exit(_leg("SHORT", 30.0), 30.5, None) == ("Stop Loss", 30.5)
    assert check_contract_exit(_leg("LONG", 6.5), 7.0, None) is None


def _migration():
    path = next((BACKEND / "alembic/versions").glob("f1a3c5e7b9d2_*.py"))
    spec = importlib.util.spec_from_file_location("mig_premium_floor", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_migration_resets_only_paper_stand_in_legs_and_rolls_back():
    module = _migration()
    assert module.ROLLBACK_SAFE is True and module.down_revision == ("9d1f3b5a7c2e", "c8e2f4a6b9d1")
    engine = sa.create_engine("sqlite://")
    basket = json.dumps({"basket_group": "b1"})
    rows = [  # id, mode, strategy, kind, direction, stop, initial, meta, key, open
        (1, "PAPER", "manual_fno", "OPTION", "LONG", 5.0, 5.0, basket, "K1", True),     # basket hedge stand-in -> 0
        (2, "PAPER", "manual_fno", "OPTION", "LONG", 5.0, 5.0, None, "K1", True),       # single leg, stop == tick -> 0
        (3, "PAPER", "manual_fno", "OPTION", "LONG", 6.5, 6.5, None, "K1", True),       # his typed stop -> kept
        (4, "LIVE", "manual_fno", "OPTION", "LONG", 5.0, 5.0, basket, "K1", True),      # LIVE -> never touched
        (5, "PAPER", "manual_fno", "OPTION", "SHORT", 0.0, 0.0, basket, "K1", True),    # sold leg -> kept
        (6, "PAPER", "manual_fno", "OPTION", "LONG", 5.0, 5.0, basket, "K1", False),    # closed -> kept
        (7, "PAPER", "amw_a1", "OPTION", "LONG", 5.0, 5.0, None, "K1", True),           # a bot's own premium stop -> kept
    ]
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE instruments (id INTEGER PRIMARY KEY, instrument_key TEXT, tick_size FLOAT)"))
        conn.execute(sa.text("INSERT INTO instruments (instrument_key, tick_size) VALUES ('K1', 5.0)"))
        conn.execute(sa.text("CREATE TABLE trades (id INTEGER PRIMARY KEY, mode TEXT, strategy_id TEXT, instrument_kind TEXT, "
                             "direction TEXT, stop_loss FLOAT, initial_stop_loss FLOAT, group_meta TEXT, instrument_key TEXT, "
                             "exit_time TEXT)"))
        for i, mode, strat, kind, side, stop, initial, meta, key, is_open in rows:
            conn.execute(sa.text("INSERT INTO trades VALUES (:i, :m, :s, :k, :d, :sl, :isl, :g, :key, :x)"),
                         {"i": i, "m": mode, "s": strat, "k": kind, "d": side, "sl": stop, "isl": initial, "g": meta,
                          "key": key, "x": None if is_open else "2026-12-14T09:44:54"})
        module.op = Operations(MigrationContext.configure(conn))
        module.upgrade()
        after = dict(conn.execute(sa.text("SELECT id, stop_loss FROM trades")).fetchall())
        assert after == {1: 0.0, 2: 0.0, 3: 6.5, 4: 5.0, 5: 0.0, 6: 5.0, 7: 5.0}
        assert conn.execute(sa.text("SELECT initial_stop_loss FROM trades WHERE id = 1")).scalar() == 0.0
        module.downgrade()
        back = dict(conn.execute(sa.text("SELECT id, stop_loss FROM trades")).fetchall())
        assert back == {r[0]: r[5] for r in rows}
        assert "premium_floor_standin_backup" not in sa.inspect(conn).get_table_names()
