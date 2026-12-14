"""EXIT-ONLY (owner order): an open PAPER bought option from the F&O ticket / basket that carries the old "no stop"
stand-in (one tick, `paper/fno_ticket.position_stop`) as its stop gets stop 0 ("no stop") - the stand-in was read as a
premium floor and closed legs (and whole baskets) on a stop the user never set.

Rows changed (all of): open (exit_time NULL), mode PAPER, instrument_kind OPTION, direction LONG, strategy_id manual_fno,
stop_loss > 0, and either a leg of a manual basket (group_meta names basket_group - the basket sends no stop for a bought
leg) or a stop equal to the instrument's stored tick size. Each changed row's old stop is kept in
`exit_only_stop_backup`; the downgrade writes it back and drops that table. LIVE positions are never changed: the ones
that match are only listed in the migration log.

Revision ID: e7c1a3f5b9d4
Revises: 9d1f3b5a7c2e (SLIP-ZERO, group_exits.slip_json)
Create Date: 2026-12-14 18:00:00
"""
import logging
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'e7c1a3f5b9d4'
down_revision: str | Sequence[str] | None = '9d1f3b5a7c2e'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None
ROLLBACK_SAFE = True
ROLLBACK_SAFE_REASON = ("a data change on open PAPER bought-option legs only: stop_loss 0 is what the previous release "
                        "already reads as 'no stop' on a bought option (exit_logic: a premium of 0 is never reached; "
                        "position_monitor.has_own_stop False), plus one new backup table the previous release never reads")

BACKUP = 'exit_only_stop_backup'
logger = logging.getLogger('alembic.runtime.migration')


def upgrade() -> None:
    op.create_table(BACKUP,
                    sa.Column('trade_id', sa.Integer(), primary_key=True),
                    sa.Column('old_stop_loss', sa.Float(), nullable=False))
    op.execute(
        "INSERT INTO exit_only_stop_backup (trade_id, old_stop_loss) "
        "SELECT t.id, t.stop_loss FROM trades t "
        "WHERE t.exit_time IS NULL AND t.mode = 'PAPER' AND t.instrument_kind = 'OPTION' AND t.direction = 'LONG' "
        "AND t.strategy_id = 'manual_fno' AND t.stop_loss > 0 "
        "AND (t.group_meta LIKE '%\"basket_group\"%' OR EXISTS (SELECT 1 FROM instruments i "
        "WHERE i.tradingsymbol = t.symbol AND ABS(i.tick_size - t.stop_loss) < 0.000001))")
    op.execute("UPDATE trades SET stop_loss = 0 WHERE id IN (SELECT trade_id FROM exit_only_stop_backup)")
    bind = op.get_bind()
    changed = bind.execute(sa.text("SELECT trade_id, old_stop_loss FROM exit_only_stop_backup ORDER BY trade_id")).all()
    logger.info("EXIT-ONLY: %d open PAPER bought option leg(s) lost the 'no stop' stand-in (stop -> 0): %s",
                len(changed), ", ".join(f"trade {r[0]} (was {r[1]:g})" for r in changed) or "none")
    live = bind.execute(sa.text(
        "SELECT t.id, t.symbol, t.stop_loss FROM trades t "
        "WHERE t.exit_time IS NULL AND t.mode = 'LIVE' AND t.instrument_kind = 'OPTION' AND t.direction = 'LONG' "
        "AND t.strategy_id = 'manual_fno' AND t.stop_loss > 0 "
        "AND (t.group_meta LIKE '%\"basket_group\"%' OR EXISTS (SELECT 1 FROM instruments i "
        "WHERE i.tradingsymbol = t.symbol AND ABS(i.tick_size - t.stop_loss) < 0.000001)) ORDER BY t.id")).all()
    logger.warning("EXIT-ONLY: %d open LIVE bought option leg(s) carry the stand-in and were NOT changed: %s",
                   len(live), ", ".join(f"trade {r[0]} {r[1]} stop {r[2]:g}" for r in live) or "none")


def downgrade() -> None:
    op.execute("UPDATE trades SET stop_loss = (SELECT b.old_stop_loss FROM exit_only_stop_backup b WHERE b.trade_id = trades.id) "
               "WHERE id IN (SELECT trade_id FROM exit_only_stop_backup)")
    op.drop_table(BACKUP)
