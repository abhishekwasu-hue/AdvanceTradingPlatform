"""PREMIUM-FLOOR hotfix (owner 14 Dec): open PAPER bought option legs carrying the platform's "no stop" stand-in (one
broker-file tick, stored as 5.0 = paise) get stop 0 = "no stop", so no "Premium floor" exit (and no whole-basket close)
fires from a stop the user never set. Reversible: the old values are kept in premium_floor_standin_backup.

A leg is a stand-in leg when it is a manual F&O ticket / basket leg (strategy_id manual_fno), PAPER, open, an OPTION,
LONG, with a stop above 0 that the user cannot have typed: a basket leg (the basket never sends a bought leg's stop) or a
stop equal to its instrument's stored tick size. LIVE positions are never touched.

Revision ID: f1a3c5e7b9d2
Revises: 9d1f3b5a7c2e, c8e2f4a6b9d1 (merge point: SLIP-ZERO and signup invitations both revised e3a5c7e9f1b2)
"""
import json

import sqlalchemy as sa

from alembic import op

revision = 'f1a3c5e7b9d2'
down_revision = ('9d1f3b5a7c2e', 'c8e2f4a6b9d1')
branch_labels = None
depends_on = None
ROLLBACK_SAFE = True     # data only (stop 0 = "no stop", a value the previous release already handles) + a new backup table
ROLLBACK_SAFE_REASON = "data only: stop 0 is the existing 'no stop' value; plus a new backup table the old code never reads"

BACKUP = 'premium_floor_standin_backup'


def _basket_leg(meta: str | None) -> bool:
    try:
        return bool(json.loads(meta or "{}").get("basket_group"))
    except (TypeError, ValueError, AttributeError):
        return False


def upgrade() -> None:
    op.create_table(
        BACKUP,
        sa.Column('trade_id', sa.Integer(), primary_key=True),
        sa.Column('stop_loss', sa.Float(), nullable=False),
        sa.Column('initial_stop_loss', sa.Float(), nullable=True),
    )
    bind = op.get_bind()
    rows = bind.execute(sa.text(
        "SELECT t.id, t.stop_loss, t.initial_stop_loss, t.group_meta, "
        "(SELECT MIN(i.tick_size) FROM instruments i WHERE i.instrument_key = t.instrument_key) AS tick "
        "FROM trades t WHERE t.exit_time IS NULL AND t.mode = 'PAPER' AND t.strategy_id = 'manual_fno' "
        "AND t.instrument_kind = 'OPTION' AND t.direction = 'LONG' AND t.stop_loss > 0")).fetchall()
    for trade_id, stop, initial, meta, tick in rows:
        if not (_basket_leg(meta) or (tick is not None and abs(float(stop) - float(tick)) < 1e-9)):
            continue
        bind.execute(sa.text(f"INSERT INTO {BACKUP} (trade_id, stop_loss, initial_stop_loss) VALUES (:i, :s, :n)"),
                     {"i": trade_id, "s": float(stop), "n": None if initial is None else float(initial)})
        bind.execute(sa.text("UPDATE trades SET stop_loss = 0, initial_stop_loss = CASE WHEN initial_stop_loss = :s "
                             "THEN 0 ELSE initial_stop_loss END WHERE id = :i"), {"i": trade_id, "s": float(stop)})


def downgrade() -> None:
    bind = op.get_bind()
    for trade_id, stop, initial in bind.execute(sa.text(f"SELECT trade_id, stop_loss, initial_stop_loss FROM {BACKUP}")).fetchall():
        bind.execute(sa.text("UPDATE trades SET stop_loss = :s, initial_stop_loss = :n WHERE id = :i"),
                     {"i": trade_id, "s": stop, "n": initial})
    op.drop_table(BACKUP)
