"""BOT-VISION T6 / T7 / R6 (owner 2 Dec, docs/plans/BOT-VISION-PLAN.md): `bot_vision_readings` - each AI reading of one of
his bots' charts, judged by the market and by him, with its own lesson. One new table, nothing else changes.

After 15:30 IST (owner, DECISIONS 25 Oct).

Revision ID: b7d9f1a3c5e7
Revises: a5c7e9b1d3f6
Create Date: 2026-12-02 18:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'b7d9f1a3c5e7'
down_revision: str | Sequence[str] | None = 'a5c7e9b1d3f6'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None
ROLLBACK_SAFE = True
ROLLBACK_SAFE_REASON = ("a new table only: the previous release never reads or writes it, so a code-only rollback leaves "
                        "it unused and intact")


def upgrade() -> None:
    op.create_table('bot_vision_readings',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('report_id', sa.Integer(), nullable=True),
    sa.Column('deployment_id', sa.Integer(), nullable=True),
    sa.Column('symbol', sa.String(length=50), nullable=False),
    sa.Column('exchange', sa.String(length=10), nullable=False),
    sa.Column('timeframe', sa.String(length=10), nullable=False),
    sa.Column('bar_t', sa.String(length=40), nullable=True),
    sa.Column('trend', sa.String(length=10), nullable=True),
    sa.Column('pattern', sa.String(length=120), nullable=True),
    sa.Column('compare', sa.String(length=10), nullable=True),
    sa.Column('primary_cancel', sa.Float(), nullable=True),
    sa.Column('primary_kind', sa.String(length=4), nullable=True),
    sa.Column('alternate_cancel', sa.Float(), nullable=True),
    sa.Column('alternate_kind', sa.String(length=4), nullable=True),
    sa.Column('reading_json', sa.Text(), nullable=True),
    sa.Column('cost_usd', sa.Float(), server_default='0', nullable=False),
    sa.Column('outcome', sa.String(length=10), server_default='open', nullable=False),
    sa.Column('judged_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('feedback', sa.String(length=10), nullable=True),
    sa.Column('feedback_note', sa.String(length=200), nullable=True),
    sa.Column('lesson', sa.String(length=300), nullable=True),
    sa.Column('lesson_state', sa.String(length=8), server_default='none', nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['report_id'], ['vision_reports.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['deployment_id'], ['strategy_deployments.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('report_id'))
    op.create_index('ix_bot_vision_readings_tenant_id', 'bot_vision_readings', ['tenant_id'])
    op.create_index('ix_bot_vision_readings_user_id', 'bot_vision_readings', ['user_id'])
    op.create_index('ix_bot_vision_readings_deployment_id', 'bot_vision_readings', ['deployment_id'])
    op.create_index('ix_bot_vision_readings_outcome', 'bot_vision_readings', ['outcome'])


def downgrade() -> None:
    for col in ('outcome', 'deployment_id', 'user_id', 'tenant_id'):
        op.drop_index(f'ix_bot_vision_readings_{col}', table_name='bot_vision_readings')
    op.drop_table('bot_vision_readings')
