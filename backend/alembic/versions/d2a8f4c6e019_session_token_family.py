"""ADR-0028 decision 1 (owner approved 24 Dec): refresh-token reuse detection by a token family id.

Three columns on `user_sessions`:
* token_family          - SHA-256 of the session's family id (unique; NULL for a row made before this change)
* grace_superseded_hash - the token a grace-window rotation retired (not unique)
* client_kind           - "web" or "native" (server default "web"; the app's sign-in comes with mobile B1)

The upgrade also ends every live session once ("everyone signs in once", ADR-0028 rollout step 1), so no token in the
old format, which cannot be traced past one rotation, is left in use.

Revision ID: d2a8f4c6e019
Revises: a7c3e9b1d5f4
"""
import sqlalchemy as sa

from alembic import op

revision = 'd2a8f4c6e019'
down_revision = 'a7c3e9b1d5f4'
branch_labels = None
depends_on = None
ROLLBACK_SAFE = True     # Z11
ROLLBACK_SAFE_REASON = ("three new columns, two nullable and one with a server default: no existing column or constraint "
                        "changes; the previous release never reads them and still finds every session by the hash of the "
                        "whole token, which this release keeps in refresh_token_hash (the sessions ended here stay ended)")


def upgrade() -> None:
    op.add_column("user_sessions", sa.Column("token_family", sa.String(length=64), nullable=True))
    op.add_column("user_sessions", sa.Column("grace_superseded_hash", sa.String(length=64), nullable=True))
    op.add_column("user_sessions", sa.Column("client_kind", sa.String(length=16), nullable=False, server_default="web"))
    op.create_index(op.f("ix_user_sessions_token_family"), "user_sessions", ["token_family"], unique=True)
    op.execute(
        "UPDATE user_sessions SET revoked_at = CURRENT_TIMESTAMP, revoke_reason = 'sign in once: new sign-in tokens' "
        "WHERE revoked_at IS NULL"
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_user_sessions_token_family"), table_name="user_sessions")
    op.drop_column("user_sessions", "client_kind")
    op.drop_column("user_sessions", "grace_superseded_hash")
    op.drop_column("user_sessions", "token_family")
