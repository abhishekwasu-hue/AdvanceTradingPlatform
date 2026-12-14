"""SLIP-ZERO items 1 / 4: group_exits.slip_json - what a combined exit fired on and how each leg filled

Revision ID: 9d1f3b5a7c2e
Revises: e3a5c7e9f1b2 (INV-A, md_delivery_daily)
Create Date: 2026-12-14 09:00:00

One nullable column on group_exits; nothing else changes; no backfill (an exit that fired before has no record).
"""
from collections.abc import Sequence
from typing import Union

import sqlalchemy as sa

from alembic import op

revision: str = '9d1f3b5a7c2e'
down_revision: Union[str, Sequence[str], None] = 'e3a5c7e9f1b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None
ROLLBACK_SAFE = True
ROLLBACK_SAFE_REASON = ("one nullable column on group_exits: the previous release never names it, so it runs unchanged on the "
                        "upgraded schema; the downgrade drops the column")


def upgrade() -> None:
    op.add_column('group_exits', sa.Column('slip_json', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('group_exits', 'slip_json')
