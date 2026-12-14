"""Sign-up access order (ATP_ORDER_SIGNUP): signup_invitations + invite_requests.name.

Additive: one new table (admin-approved invitations for a prospect e-mail) and one nullable column. The previous release
never reads either, so a rollback leaves them in place unused. No row is written and no stored value changes.

Run after 15:30 IST (owner, DECISIONS 25 Oct).

Revision ID: c8e2f4a6b9d1
Revises: e3a5c7e9f1b2
Create Date: 2026-12-14 18:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = 'c8e2f4a6b9d1'
down_revision: Union[str, Sequence[str], None] = 'e3a5c7e9f1b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None
ROLLBACK_SAFE = True     # Z11: additive - a new table and a nullable column the previous release never reads


def upgrade() -> None:
    op.add_column('invite_requests', sa.Column('name', sa.String(120), nullable=True))
    op.create_table(
        'signup_invitations',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('email', sa.String(320), nullable=False),
        sa.Column('token_hash', sa.String(64), nullable=False, unique=True),
        sa.Column('request_id', sa.Integer(), sa.ForeignKey('invite_requests.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('mailed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('used_user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_signup_invitations_email', 'signup_invitations', ['email'])
    op.create_index('ix_signup_invitations_request_id', 'signup_invitations', ['request_id'])


def downgrade() -> None:
    op.drop_index('ix_signup_invitations_request_id', table_name='signup_invitations')
    op.drop_index('ix_signup_invitations_email', table_name='signup_invitations')
    op.drop_table('signup_invitations')
    op.drop_column('invite_requests', 'name')
