"""INV-A item 1: md_delivery_daily - number of trades, deliverable quantity and delivery % per NSE cash instrument and day

Revision ID: e3a5c7e9f1b2
Revises: d2f4a6c8e0b1
"""
import sqlalchemy as sa

from alembic import op

revision = 'e3a5c7e9f1b2'
down_revision = 'd2f4a6c8e0b1'
branch_labels = None
depends_on = None
ROLLBACK_SAFE = True     # a new table only; the previous code never reads it
ROLLBACK_SAFE_REASON = "a new table only; the previous release never reads or writes it"


def upgrade() -> None:
    op.create_table(
        'md_delivery_daily',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('instrument_key', sa.String(64), nullable=False),
        sa.Column('series', sa.String(4), nullable=False),
        sa.Column('trade_date', sa.Date(), nullable=False),
        sa.Column('traded_qty', sa.BigInteger(), nullable=True),
        sa.Column('trades', sa.BigInteger(), nullable=True),
        sa.Column('deliv_qty', sa.BigInteger(), nullable=True),
        sa.Column('deliv_pct', sa.Float(), nullable=True),
        sa.Column('ingested_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('instrument_key', 'trade_date', name='uq_md_delivery_daily'),
    )
    op.create_index('ix_md_delivery_daily_date', 'md_delivery_daily', ['trade_date'])


def downgrade() -> None:
    op.drop_index('ix_md_delivery_daily_date', table_name='md_delivery_daily')
    op.drop_table('md_delivery_daily')
