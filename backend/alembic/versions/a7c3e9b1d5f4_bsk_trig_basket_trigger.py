"""BSK-TRIG (owner order 17 Dec, DECISIONS BSK-Q1..Q3): a trigger plan can execute a saved basket on an index LTP trigger.

Four nullable columns on `trigger_plans`:
* action_json   - the BASKET action (basket name, legs, product, exits); NULL = the plan's own orders, as before
* mode          - PAPER (the only mode this build accepts; LIVE opens after the owner's PAPER review); NULL = PAPER
* armed_side    - which side of the level the index was on when the plan was armed ("above" / "below"; NULL = not seen)
* feed_note_at  - when the "trigger feed delayed" note was sent for the current stale episode (NULL = live)

Revision ID: a7c3e9b1d5f4
Revises: c8e2a4f6b0d1
"""
import sqlalchemy as sa

from alembic import op

revision = 'a7c3e9b1d5f4'
down_revision = 'c8e2a4f6b0d1'
branch_labels = None
depends_on = None
ROLLBACK_SAFE = True     # Z11
ROLLBACK_SAFE_REASON = ("four new nullable columns only: no existing column, constraint or row changes; the previous release "
                        "never reads them (a basket trigger left armed fires there as a plan with no orders: nothing is placed)")


def upgrade() -> None:
    op.add_column("trigger_plans", sa.Column("action_json", sa.Text(), nullable=True))
    op.add_column("trigger_plans", sa.Column("mode", sa.String(length=8), nullable=True))
    op.add_column("trigger_plans", sa.Column("armed_side", sa.String(length=8), nullable=True))
    op.add_column("trigger_plans", sa.Column("feed_note_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("trigger_plans", "feed_note_at")
    op.drop_column("trigger_plans", "armed_side")
    op.drop_column("trigger_plans", "mode")
    op.drop_column("trigger_plans", "action_json")
