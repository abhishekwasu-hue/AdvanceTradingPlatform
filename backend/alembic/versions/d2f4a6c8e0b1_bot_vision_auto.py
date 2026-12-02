"""BOT-VISION V6: the two opt-in switches for the watchman (R4) and the post-trade review (R5)

Revision ID: d2f4a6c8e0b1
Revises: b7d9f1a3c5e7
"""
import sqlalchemy as sa

from alembic import op

revision = 'd2f4a6c8e0b1'
down_revision = 'b7d9f1a3c5e7'
branch_labels = None
depends_on = None
ROLLBACK_SAFE = True     # two new columns with a server default; the previous code never reads them


def upgrade() -> None:
    for col in ('audit_bot_watch', 'audit_bot_review'):
        op.add_column('user_vision_prefs', sa.Column(col, sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    for col in ('audit_bot_review', 'audit_bot_watch'):
        op.drop_column('user_vision_prefs', col)
