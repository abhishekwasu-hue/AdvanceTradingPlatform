from datetime import date, datetime, timezone

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, Numeric, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import false, true

from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


_TZ_DATETIME = DateTime(timezone=True)

# P0.4 / S10: money is stored exactly. `Money` (2 decimals) for amounts - P&L, charges, balances, fees, invoices;
# `Price` (4 decimals) for traded prices and levels, so a sub-paisa crypto or option tick survives. Both come back
# as Python floats (`asdecimal=False`): the arithmetic in the engines is unchanged, the database no longer rounds
# a rupee total through binary floating point. Percentages, quantities and analytics stay Float.
# Aggregate these only with func.sum / func.coalesce / func.max (they inherit asdecimal=False); func.avg, func.abs,
# func.round and raw text() SQL return Decimal on Postgres - cast(..., Float) first or the float arithmetic breaks.
Money = Numeric(18, 2, asdecimal=False)
Price = Numeric(18, 4, asdecimal=False)


class Tenant(Base):
    """The isolation/billing boundary for the whole platform (spec section 5-6): every
    tenant-owned row across the schema carries a tenant_id, always derived server-side from the
    authenticated user's own tenant - never accepted from the client - so tenants can never read
    or write each other's data. V1 auto-creates one tenant per registration (see
    app/auth/routes.py::register); a multi-user invite flow onto an existing tenant is future work.
    """

    __tablename__ = "tenants"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    plan: Mapped[str] = mapped_column(String(50), nullable=False, default="free")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    # Authenticates inbound TradingView (and future third-party) webhook alerts, which can't
    # carry a JWT/OAuth header - the token itself, embedded in the webhook URL, is the auth.
    # Generated once at tenant creation (app/auth/routes.py::register); rotatable via
    # POST /api/webhooks/tradingview/token/rotate if it ever leaks.
    # P0.3 / S13: the TradingView URL token is stored hashed; `webhook_token` (plaintext) is only still set for
    # organisations created before P0.3 and is cleared on the first rotation. A new organisation has the hash only.
    webhook_token: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True, index=True)
    webhook_token_hash: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True, index=True)
    # Owner-set policy (Phase C3): LIVE deployments, broker credentials and the OAuth login
    # require the caller to have TOTP MFA enabled and verified on the current session.
    require_mfa_for_live: Mapped[bool] = mapped_column(nullable=False, default=False)
    # Phase D1: the exchange-issued algo identifier the broker registered this tenant's algo
    # under (SEBI retail-algo framework). Prefixed onto the tag of every broker order.
    algo_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Phase G1 (safety rule 8): set when a LIVE order FAILED - the broker call raised or timed
    # out, so the platform does not know whether the broker holds the position. New LIVE entries
    # are refused while set; a position reconciliation with zero mismatches clears it.
    broker_uncertain_since: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    # Phase P3 / section 57: the currency portfolio figures are reported in (app/fx/service.py).
    base_currency: Mapped[str] = mapped_column(String(4), nullable=False, default="INR", server_default="INR")
    # Phase T: the routing policy deployments use when they do not set their own.
    default_routing_policy: Mapped[str] = mapped_column(String(20), nullable=False, default="EXPLICIT", server_default="EXPLICIT")
    broker_uncertain_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    last_reconciled_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    # Phase K: why the status is what it is ("billing: grace expired", "admin: ...").
    status_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)

    users: Mapped[list["User"]] = relationship(back_populates="tenant")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="USER")
    # Deactivated (removed from the team) users keep their rows for attribution/audit history
    # but can no longer log in or use an existing token - see get_current_user.
    is_active: Mapped[bool] = mapped_column(nullable=False, default=True)
    # Phase M / V4.13: an OWNER or platform admin can stop one member from opening new positions
    # without deactivating the account (they can still watch, exit and report).
    trading_disabled_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Phase N3: set when the address was confirmed through the emailed link (or by a platform
    # admin). LIVE deployments and broker credential storage require it when
    # EMAIL_VERIFICATION_REQUIRED is on. Users created before Phase N were backfilled as verified.
    email_verified_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    # Phase N2 / V4.12: fine-grained scope overrides on top of the role matrix, as JSON
    # {"deny": ["trading:live", ...], "grant": [...]} set by the tenant OWNER (app/auth/scopes.py).
    scope_overrides: Mapped[str | None] = mapped_column(Text, nullable=True)
    # TOTP MFA (app/auth/mfa.py). The secret is Fernet-encrypted; a pending (not yet confirmed)
    # enrolment has a secret but mfa_enabled = False.
    mfa_enabled: Mapped[bool] = mapped_column(nullable=False, default=False)
    mfa_secret_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    mfa_enabled_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    # P0.2 / S8: the last accepted TOTP step (30-second counter); a code for that step or an earlier one is a replay.
    mfa_last_step: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)

    tenant: Mapped["Tenant"] = relationship(back_populates="users")
    broker_credentials: Mapped[list["BrokerCredentialRecord"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class LoginEventRecord(Base):
    """Every login attempt, successful or not (app/auth/lockout.py). `user_id` is null when the
    email is unknown - the attempt is still recorded so per-IP lockout can count it. This is the
    user's own "who logged in as me" history and the input to lockout and new-device detection."""

    __tablename__ = "login_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    success: Mapped[bool] = mapped_column(nullable=False, default=False)
    reason: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    user_agent: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, index=True)


class MfaBackupCodeRecord(Base):
    """One-time recovery codes for a user who lost their authenticator. Hash only; consumed on use."""

    __tablename__ = "mfa_backup_codes"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    used_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class PasswordResetRecord(Base):
    """A one-hour, single-use password reset. Only the SHA-256 of the token is stored; the raw
    token travels in the link (emailed through the tenant's own SMTP channel when one exists, or
    handed over by the owner from the Team tab). Completing a reset revokes every session."""

    __tablename__ = "password_resets"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    requested_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class UserSessionRecord(Base):
    """One login = one session. Holds only a SHA-256 of the current refresh token; the access
    JWT carries the session id (`sid`) so every API request can check the session is still alive
    (not revoked, not expired) - which is what makes logout, "log out everywhere", member removal
    and password change take effect immediately instead of when a JWT happens to expire.
    Refresh tokens rotate on every use; presenting an already-rotated token is treated as theft
    and revokes the whole session (see app/auth/sessions.py)."""

    __tablename__ = "user_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    refresh_token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    previous_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    last_used_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    expires_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Set when this session completed a TOTP/backup-code check (at login or by step-up).
    mfa_verified_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    # ADR-0028 decision 1: SHA-256 of the session's token family id (every refresh token is `<family>.<secret>`), so a
    # retired secret under a live family is caught at any depth; NULL for a row made before the change.
    token_family: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True, index=True)
    # The token a grace-window rotation retired (overwritten each time, never unique: two tabs must not hit a constraint).
    grace_superseded_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # ADR-0028 decision 6: "web" or "native" (the Android app, from B1); every row so far is "web".
    client_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="web", server_default="web")


class ViewSessionRecord(Base):
    """MO3-A1: one read-only "View as user" session a SUPER_ADMIN opened from the admin console's Support section.

    The admin names the person (`user_id`, in `tenant_id`) and a reason; the server hands back a short-lived access token
    whose SHA-256 is the only thing stored (`token_hash`). That token reads as the person and can never write: every
    request that is not a read is refused with 403 at one chokepoint (app/auth/view_as_middleware.py). The session is
    bound to the admin's own two-factor-verified login session (`admin_session_id`): it ends when that one does, when the
    admin ends it, or at `expires_at`. Every request is recorded in `view_session_requests`; start and end are on the
    hash-chained audit trail of both accounts, and the person sees the session in Settings > Account & plan."""

    __tablename__ = "view_sessions"
    # One open view per admin (with the row lock at start, app/auth/view_as.py).
    __table_args__ = (Index("uq_view_sessions_open_per_admin", "admin_user_id", unique=True,
                            postgresql_where=text("ended_at IS NULL"), sqlite_where=text("ended_at IS NULL")),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    # The person whose account is viewed.
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    admin_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    admin_session_id: Mapped[int | None] = mapped_column(ForeignKey("user_sessions.id", ondelete="SET NULL"), nullable=True)
    reason: Mapped[str] = mapped_column(String(300), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    started_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    # "ended by support", "expired", "a new view started", "support signed out", ...
    end_reason: Mapped[str | None] = mapped_column(String(60), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    request_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    refused_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class ViewSessionRequestRecord(Base):
    """MO3-A1: every request a "View as user" session made - the method, the path (never the query string or a body),
    the answer's status and whether the read-only chokepoint refused it."""

    __tablename__ = "view_session_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    view_session_id: Mapped[int] = mapped_column(ForeignKey("view_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    method: Mapped[str] = mapped_column(String(10), nullable=False)
    path: Mapped[str] = mapped_column(String(300), nullable=False)
    status: Mapped[int] = mapped_column(Integer, nullable=False)
    refused: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class TenantInviteRecord(Base):
    """An owner's invitation for someone to join their tenant with a given role. Only a SHA-256 of
    the one-time token is stored (the raw token lives in the invite link, shown to the owner once),
    so a DB read cannot mint a usable invite. Expires 48h after creation; accepting sets
    `accepted_at` and creates the User."""

    __tablename__ = "tenant_invites"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="USER")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    invited_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    accepted_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class NotificationReadRecord(Base):
    """Per-user read marker for a tenant-shared notification: one teammate reading an alert must
    not clear it for everyone else. Replaces the single `notifications.read_at` column (kept for
    history) now that a tenant can have more than one user."""

    __tablename__ = "notification_reads"
    __table_args__ = (UniqueConstraint("notification_id", "user_id", name="uq_notification_read_user"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    notification_id: Mapped[int] = mapped_column(ForeignKey("notifications.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    read_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class BrokerCredentialRecord(Base):
    """Broker credentials, encrypted at rest (see app/secrets_store/encryption.py). The DB only
    ever stores ciphertext - decryption happens in memory, on demand, right before an adapter
    is constructed. Scoped by tenant_id (a broker account belongs to the org, not to whichever
    user happened to add it); user_id is kept only for attribution.
    """

    __tablename__ = "broker_credentials"
    __table_args__ = (UniqueConstraint("tenant_id", "broker_name", "account_label", name="uq_tenant_broker_label"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    broker_name: Mapped[str] = mapped_column(String(50), nullable=False)
    # Phase I2: several accounts at the same broker are several credential rows, told apart by
    # this label ("primary" is the one every existing caller means).
    account_label: Mapped[str] = mapped_column(String(50), nullable=False, default="primary")
    encrypted_payload: Mapped[str] = mapped_column(Text, nullable=False)
    # Broker session-token lifecycle (see app/brokers/token_lifecycle.py). Indian retail broker
    # access tokens (Upstox, Zerodha) expire every trading day around 03:30 IST with no refresh
    # token, so the platform tracks when the current one expires and when it last proved it
    # works - the autonomous worker refuses LIVE entries on anything but a VALID token.
    token_status: Mapped[str] = mapped_column(String(20), nullable=False, default="UNKNOWN")
    token_expires_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    last_verified_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow)

    user: Mapped["User"] = relationship(back_populates="broker_credentials")


class TradeRecord(Base):
    """A persisted paper (or, once wired, live) trade for a logged-in user - the storage layer
    a Trade Journal / Positions view reads from. Anonymous paper-execute calls (no logged-in
    user) are never written here, only ever the in-memory response.

    `exit_time`/`exit_price`/`pnl` stay null for as long as the position is open. Today nothing
    monitors live prices to close a paper-execute position automatically (that only happens
    inside the historical backtest engine's simulation) - closing one is a future write to this
    same row, not a new endpoint yet, so every row currently ends up "open" until that lands.
    """

    __tablename__ = "trades"
    # #221: the worker reads the open positions of every organisation every cycle (ADR-0004); this index keeps that read
    # on the open rows only, however many closed trades accumulate.
    __table_args__ = (
        Index("ix_trades_open", "tenant_id", postgresql_where=text("exit_time IS NULL"), sqlite_where=text("exit_time IS NULL")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="PAPER")
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    strategy_id: Mapped[str] = mapped_column(String(100), nullable=False)
    direction: Mapped[str] = mapped_column(String(10), nullable=False)
    entry_time: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    entry_price: Mapped[float] = mapped_column(Price, nullable=False)
    # float, not int: a crypto fill sizes in fractional units (see app/instruments/registry.py) -
    # every equity/index-option/MCX fill still always lands on a whole multiple of its lot size.
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    stop_loss: Mapped[float] = mapped_column(Price, nullable=False)
    # Nullable since Phase F3: a bought/written option has no target on its own price - the
    # strategy's targets are on the underlying (underlying_target1/2 below).
    target1: Mapped[float | None] = mapped_column(Price, nullable=True)
    target2: Mapped[float | None] = mapped_column(Price, nullable=True)
    exit_time: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    exit_price: Mapped[float | None] = mapped_column(Price, nullable=True)
    exit_reason: Mapped[str | None] = mapped_column(String(100), nullable=True)
    pnl: Mapped[float | None] = mapped_column(Money, nullable=True)
    charges: Mapped[float] = mapped_column(Money, nullable=False, default=0.0)
    # LIVE trades only (both stay null for PAPER): the broker's own id for the entry order and
    # for the protective stop-loss order placed right after the fill, so the position monitor
    # can cancel the SL when it exits on target, and reconciliation can match broker fills.
    broker_order_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    sl_order_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # P0.5 / T6: the last price the position monitor saw and when, so the daily-loss limit can count the
    # marked-to-market loss of open positions, not only realised P&L.
    mark_price: Mapped[float | None] = mapped_column(Price, nullable=True)
    mark_time: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    # Which autonomous deployment opened this trade; null for trades entered by hand from the
    # console or via a TradingView webhook.
    deployment_id: Mapped[int | None] = mapped_column(
        ForeignKey("strategy_deployments.id", ondelete="SET NULL"), nullable=True
    )
    # Phase T: the broker account the LIVE position sits in (routing + FEWEST_POSITIONS + reconciliation).
    # Z3 (review M1/H2): where the trade's prices came from when not from the platform's own quotes - "client" for a
    # console paper-execute priced from candles the browser sent. The PAPER account and the ladder leave such trades out.
    price_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    broker_account_id: Mapped[int | None] = mapped_column(ForeignKey("broker_accounts.id", ondelete="SET NULL"), nullable=True, index=True)
    # M45 MA-3: the simulated PAPER account a multi-account child order was placed on (NULL = the user's one paper book).
    paper_sub_account_id: Mapped[int | None] = mapped_column(ForeignKey("paper_sub_accounts.id", ondelete="SET NULL"), nullable=True)
    # M45 MA-4: the ticket reference of the multi-account order this child belongs to (one exit closes every child).
    paper_fanout_ref: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    # Phase D4: the broker's id for the order that closed a LIVE position (the SL when the
    # exchange closed us at the stop, else the market exit), so contract-note legs can be
    # matched to both sides of the trade.
    exit_order_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Re-exit guard (ADR-0004): when this position's exit was claimed / sent - an exit order missing from the broker's book
    # is treated as dead once it was sent on an earlier trading day, or a clean reconciliation since shows the position
    # still open. While the exit is being placed `exit_order_id` holds the pending marker (position_monitor.EXIT_PENDING).
    exit_sent_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    # Re-exit guard: when a reconciliation last found this position's symbol still open at the broker (quantities matched)
    # with no order working on it - the proof that an exit order missing from the book is over (set only while an exit
    # is recorded). And what earlier exits of this position already filled before the recorded one (quantity, average
    # price), so the booking blends every part.
    reconciled_open_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    exit_filled_quantity: Mapped[float | None] = mapped_column(Float, nullable=True)
    exit_filled_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Where `charges` came from: ESTIMATED (the platform's NSE cost model at close time) or
    # CONTRACT_NOTE (the broker's actual charges, applied from an uploaded contract note).
    charges_source: Mapped[str] = mapped_column(String(20), nullable=False, default="ESTIMATED")
    contract_note_id: Mapped[int | None] = mapped_column(
        ForeignKey("contract_notes.id", ondelete="SET NULL"), nullable=True
    )
    # Phase F3: derived-contract trades. `symbol` is the contract actually held (an option or
    # future tradingsymbol) and stop_loss/target* are on that contract's price; the strategy's own
    # levels live on the underlying, so the position monitor watches `underlying_symbol` against
    # them (F4) and uses the contract price only for P&L and the premium floor/ceiling.
    instrument_kind: Mapped[str] = mapped_column(String(12), nullable=False, default="UNDERLYING")
    exchange: Mapped[str | None] = mapped_column(String(20), nullable=True)
    instrument_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    lot_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    expiry: Mapped[date | None] = mapped_column(Date, nullable=True)
    option_position: Mapped[str | None] = mapped_column(String(6), nullable=True)
    premium_stop_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    underlying_symbol: Mapped[str | None] = mapped_column(String(50), nullable=True)
    underlying_direction: Mapped[str | None] = mapped_column(String(10), nullable=True)
    underlying_stop_loss: Mapped[float | None] = mapped_column(Price, nullable=True)
    underlying_target1: Mapped[float | None] = mapped_column(Price, nullable=True)
    underlying_target2: Mapped[float | None] = mapped_column(Price, nullable=True)
    # Execution quality (master prompt V4.14): signal price vs fill, and entry latency.
    expected_price: Mapped[float | None] = mapped_column(Price, nullable=True)
    slippage: Mapped[float | None] = mapped_column(Price, nullable=True)   # fill - expected, signed against the trade
    # Phase AS: INTRADAY or SWING (held overnight: never squared off at the close; exits and
    # protective stops use the delivery / carry-forward product).
    holding: Mapped[str] = mapped_column(String(10), nullable=False, default="INTRADAY", server_default="INTRADAY")
    entry_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Phase H2: legs of one multi-leg structure share a leg_group_id; leg_role SHORT/LONG says
    # which side of the spread the leg is; group_meta (JSON) carries the structure's net credit,
    # max loss/profit, breakevens and the group exit levels every leg is judged by together.
    leg_group_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    leg_role: Mapped[str | None] = mapped_column(String(6), nullable=True)
    option_strategy: Mapped[str | None] = mapped_column(String(20), nullable=True)
    group_meta: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Phase J1: the exit rules this trade runs under, its initial stop (the stop_loss column moves
    # as rules tighten it) and the best price seen so far (trailing high-water mark).
    exit_rules: Mapped[str | None] = mapped_column(Text, nullable=True)
    initial_stop_loss: Mapped[float | None] = mapped_column(Price, nullable=True)
    best_price: Mapped[float | None] = mapped_column(Price, nullable=True)
    # Phase M / V4.14 trade journal: the regime read at entry (from the deployment's base frame),
    # free notes and comma-separated tags the trader adds afterwards.
    regime_at_entry: Mapped[str | None] = mapped_column(String(20), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    tags: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class ContractNoteRecord(Base):
    """One uploaded broker contract note / tradebook file (Phase D4): who uploaded it, its
    SHA-256 (so the same file is recognised and the upload is evidence), and how many of its
    legs matched trades. The parsed legs live in ContractNoteLineRecord."""

    __tablename__ = "contract_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    uploaded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    broker_name: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    filename: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    note_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    line_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    matched_lines: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    trades_updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_charges: Mapped[float] = mapped_column(Money, nullable=False, default=0.0)
    uploaded_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class ContractNoteLineRecord(Base):
    """One leg (fill) from a contract note, as parsed, with the trade it was matched to."""

    __tablename__ = "contract_note_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    contract_note_id: Mapped[int] = mapped_column(ForeignKey("contract_notes.id", ondelete="CASCADE"), nullable=False, index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    trade_id: Mapped[int | None] = mapped_column(ForeignKey("trades.id", ondelete="SET NULL"), nullable=True, index=True)
    trade_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    side: Mapped[str] = mapped_column(String(4), nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    price: Mapped[float] = mapped_column(Price, nullable=False)
    order_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    charges: Mapped[float] = mapped_column(Money, nullable=False, default=0.0)
    breakdown_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    match_method: Mapped[str] = mapped_column(String(20), nullable=False, default="UNMATCHED")


class JournalEntryRecord(Base):
    """Z6 / P1-e (ADR-0026): the auto-captured journal of one trade, written by the capture hooks in
    `app/journal/capture.py` (entry fill, monitor marks, stop changes, exit) while the `discipline_engine` flag is on,
    and rebuilt from the trade row for anything a hook did not see. Personal: scoped by user, never shown to anyone else
    in the tenant. The JSON columns are data written by the platform; the user's own words stay on `trades.notes`."""

    __tablename__ = "journal_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    trade_id: Mapped[int] = mapped_column(ForeignKey("trades.id", ondelete="CASCADE"), nullable=False, unique=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="MANUAL")      # MANUAL/STRATEGY/SCAN/PROPOSAL/WEBHOOK
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="PAPER")
    plan_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")             # the levels the trade was taken on
    fills_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")            # entry and exit fills
    stop_history_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")     # every stop change seen, with its source
    chart_entry_json: Mapped[str | None] = mapped_column(Text, nullable=True)              # a reproducible chart reference at entry
    chart_exit_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    greeks_entry_json: Mapped[str | None] = mapped_column(Text, nullable=True)             # options: IV and Greeks at entry
    iv_entry: Mapped[float | None] = mapped_column(Float, nullable=True)
    iv_exit: Mapped[float | None] = mapped_column(Float, nullable=True)
    high_price: Mapped[float | None] = mapped_column(Price, nullable=True)                 # highest / lowest price seen while open
    low_price: Mapped[float | None] = mapped_column(Price, nullable=True)
    # M62 JN-2: the trader's own layer (written only by the trader; the capture hooks never touch these two).
    checklist_json: Mapped[str | None] = mapped_column(Text, nullable=True)                # [{"rule", "followed"}]: his own rules, yes / no
    user_tags_json: Mapped[str | None] = mapped_column(Text, nullable=True)                # his own mistake / emotion labels (his own list)
    captured_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow, nullable=False)


class JournalManualTradeRecord(Base):
    """M62 JN-2: a trade the trader did OUTSIDE AiAlgoDesk, written into his journal by hand. Journal data only: it is not a
    trade row, so no order, position, broker call, risk counter, P&L book or monitor ever reads it. Every number on it is
    the trader's own (what he typed); nothing is filled in for him. Personal, like the journal entry."""

    __tablename__ = "journal_manual_trades"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    exchange: Mapped[str | None] = mapped_column(String(20), nullable=True)
    instrument_kind: Mapped[str] = mapped_column(String(12), nullable=False, default="UNDERLYING")
    direction: Mapped[str] = mapped_column(String(10), nullable=False)                     # LONG / SHORT
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    entry_time: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    entry_price: Mapped[float] = mapped_column(Price, nullable=False)
    stop_loss: Mapped[float | None] = mapped_column(Price, nullable=True)                  # his own invalidation level, if he had one
    target: Mapped[float | None] = mapped_column(Price, nullable=True)                     # his own, if he had one
    exit_time: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    exit_price: Mapped[float | None] = mapped_column(Price, nullable=True)
    exit_reason: Mapped[str | None] = mapped_column(String(100), nullable=True)
    charges: Mapped[float] = mapped_column(Money, nullable=False, default=0.0)
    setup: Mapped[str | None] = mapped_column(String(100), nullable=True)
    timeframe: Mapped[str | None] = mapped_column(String(10), nullable=True)
    area: Mapped[str | None] = mapped_column(String(200), nullable=True)                   # his own words for the area / level
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    checklist_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    user_tags_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # M88: the file import this entry came from (`journal_imports.id`); null = typed in by hand
    import_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # P2-8 J1-1: "BROKER" = read from his own broker's trade book by the journal sync (journal_broker_fills); null = typed
    # in by hand or imported from a file
    origin: Mapped[str | None] = mapped_column(String(10), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow, nullable=False)


class JournalBrokerFillRecord(Base):
    """P2-8 J1-1: one fill read from the trader's own broker trade book by the journal sync (read-only; no order call).
    `status` MATCHED = the fill of an order AiAlgoDesk placed for him (`trade_id`; that trade already has its journal entry);
    ENTRY = written into an outside-AiAlgoDesk journal entry (`manual_trade_id`). The unique key makes every re-run skip a fill
    it has seen, so nothing is journalled twice; a removed entry keeps its fills (they do not come back). Personal."""

    __tablename__ = "journal_broker_fills"
    __table_args__ = (UniqueConstraint("user_id", "broker", "fill_id", name="uq_journal_broker_fill"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    broker: Mapped[str] = mapped_column(String(30), nullable=False)
    fill_id: Mapped[str] = mapped_column(String(100), nullable=False)
    order_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    side: Mapped[str] = mapped_column(String(4), nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    price: Mapped[float] = mapped_column(Price, nullable=False)
    filled_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    trade_id: Mapped[int | None] = mapped_column(ForeignKey("trades.id", ondelete="SET NULL"), nullable=True)
    manual_trade_id: Mapped[int | None] = mapped_column(ForeignKey("journal_manual_trades.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class JournalSnapshotRecord(Base):
    """P2-8 J1-2: the stored chart picture of one AiAlgoDesk trade at its entry or exit (server-drawn from the bars that end
    at that instant, with the entry / exit / stop marks). The file sits in the private store; the row holds its path.
    Personal; erased with the account."""

    __tablename__ = "journal_snapshots"
    __table_args__ = (UniqueConstraint("trade_id", "at", name="uq_journal_snapshot_trade_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    trade_id: Mapped[int] = mapped_column(ForeignKey("trades.id", ondelete="CASCADE"), nullable=False)
    at: Mapped[str] = mapped_column(String(5), nullable=False)                             # entry / exit
    image_path: Mapped[str] = mapped_column(String(80), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class JournalCheckinRecord(Base):
    """P2-8 J2: the trader's own 20-second check-in on one journal entry (an AiAlgoDesk trade or an outside-AiAlgoDesk one). Every
    field is optional and only what he typed or tapped: nothing is inferred, scored or filled in for him, and no
    detector ever writes here (his "plan followed" answer sits beside the auto tags, never replaced by them).
    PRIVATE: read only by its owner's own routes; never logged, never on an admin page, never in an analytics export;
    in his account export and erased with his account."""

    __tablename__ = "journal_checkins"
    __table_args__ = (UniqueConstraint("user_id", "trade_id", name="uq_journal_checkin_trade"),
                      UniqueConstraint("user_id", "manual_trade_id", name="uq_journal_checkin_manual"))

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    trade_id: Mapped[int | None] = mapped_column(ForeignKey("trades.id", ondelete="CASCADE"), nullable=True)
    manual_trade_id: Mapped[int | None] = mapped_column(ForeignKey("journal_manual_trades.id", ondelete="CASCADE"), nullable=True)
    feeling_before: Mapped[str | None] = mapped_column(String(20), nullable=True)
    confidence: Mapped[int | None] = mapped_column(Integer, nullable=True)                 # 1-5, his own tap
    during_json: Mapped[str | None] = mapped_column(Text, nullable=True)                   # [{"at", "text"}]: his notes while open
    feeling_after: Mapped[str | None] = mapped_column(String(20), nullable=True)
    plan_followed: Mapped[str | None] = mapped_column(String(7), nullable=True)            # YES / PARTLY / NO
    mistake: Mapped[str | None] = mapped_column(String(30), nullable=True)                 # a behaviour tag, "other" or his own
    lesson: Mapped[str | None] = mapped_column(String(300), nullable=True)                 # "what I would do the same / differently"
    setup_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    dismissed_open: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())   # "Not now" on the open prompt
    dismissed_close: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())  # "Not now" on the close prompt
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow, nullable=False)


class JournalReflectionRecord(Base):
    """P2-8 J3: his answer to a review's one reflection question (a week "2026-W47" or a month "2026-11"). His own
    words; private like the check-in."""

    __tablename__ = "journal_reflections"
    __table_args__ = (UniqueConstraint("user_id", "period", name="uq_journal_reflection_period"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    period: Mapped[str] = mapped_column(String(10), nullable=False)
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow, nullable=False)


class JournalProofRecord(Base):
    """P2-8 J4: his own "My proof" entries and his pins. `fact_key` is an automatic fact's key (computed from his trades by
    `app/journal/proof.py`; the row only marks it pinned) or "own:<id>" for an entry he wrote himself (`text`). Personal."""

    __tablename__ = "journal_proofs"
    __table_args__ = (UniqueConstraint("user_id", "fact_key", name="uq_journal_proof_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    fact_key: Mapped[str] = mapped_column(String(80), nullable=False)
    text: Mapped[str | None] = mapped_column(String(300), nullable=True)                   # his own words (own entries only)
    happened_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    trade_id: Mapped[int | None] = mapped_column(ForeignKey("trades.id", ondelete="SET NULL"), nullable=True)
    pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class JournalPlanRecord(Base):
    """P2-8 J5: his own if-then plan ("If <if_text>, then <then_text>", optionally reminded after a stop hit / a loss) or
    process goal (a process measure, his target share, a week or a month). His own text; AiAlgoDesk never writes a plan for him
    and never blocks anything because of one. Personal."""

    __tablename__ = "journal_plans"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)                           # IF_THEN / GOAL
    if_text: Mapped[str | None] = mapped_column(String(200), nullable=True)
    then_text: Mapped[str | None] = mapped_column(String(300), nullable=True)
    trigger: Mapped[str] = mapped_column(String(10), nullable=False, default="NONE")       # NONE / STOP_HIT / LOSS
    metric: Mapped[str | None] = mapped_column(String(20), nullable=True)                  # PLAN_FOLLOWED / STOP_KEPT / CHECKED_IN
    target_pct: Mapped[int | None] = mapped_column(Integer, nullable=True)
    period: Mapped[str | None] = mapped_column(String(5), nullable=True)                   # WEEK / MONTH
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow, nullable=False)


class JournalImportRecord(Base):
    """M88: one file of outside-AiAlgoDesk trades the trader imported into his journal (a broker tradebook or his own sheet).
    It holds only the file's name, its SHA-256 (the same file is not imported twice), the layout it was read as and the
    counts; the trades themselves are ordinary manual entries (`journal_manual_trades.import_id`). Personal."""

    __tablename__ = "journal_imports"
    __table_args__ = (UniqueConstraint("user_id", "file_hash", name="uq_journal_import_user_hash"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    file_name: Mapped[str] = mapped_column(String(200), nullable=False)
    layout: Mapped[str] = mapped_column(String(30), nullable=False)
    rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    imported: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class JournalAttachmentRecord(Base):
    """M62 JN-2: one image the trader attached to a journal entry (an AiAlgoDesk trade or a manual one). The file lives in the
    private store (`app/chart_analyze/storage.py`: `<root>/<tenant id>/<random>.png`, re-encoded, no metadata); the row
    holds only its server-made path. Personal: only its owner reads or deletes it."""

    __tablename__ = "journal_attachments"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    trade_id: Mapped[int | None] = mapped_column(ForeignKey("trades.id", ondelete="CASCADE"), nullable=True, index=True)
    manual_trade_id: Mapped[int | None] = mapped_column(ForeignKey("journal_manual_trades.id", ondelete="CASCADE"), nullable=True,
                                                        index=True)
    image_path: Mapped[str] = mapped_column(String(80), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class JournalTagRecord(Base):
    """Z6 / P1-e: one behaviour tag on one trade. `source` AUTO (a detector found it) or USER (added by the trader);
    `status` SUGGESTED until the trader CONFIRMs or DISMISSes it. A detector re-run never overrides the trader's decision;
    a SUGGESTED tag whose rule no longer fires (a setting changed) is removed. Personal, like the journal entry."""

    __tablename__ = "journal_tags"
    __table_args__ = (UniqueConstraint("trade_id", "tag", name="uq_journal_tags_trade_tag"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    trade_id: Mapped[int] = mapped_column(ForeignKey("trades.id", ondelete="CASCADE"), nullable=False, index=True)
    tag: Mapped[str] = mapped_column(String(30), nullable=False)
    source: Mapped[str] = mapped_column(String(10), nullable=False, default="AUTO")
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="SUGGESTED")
    evidence_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    detected_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)


class JournalSettingsRecord(Base):
    """Z6 / P1-e: one trader's discipline-engine thresholds and score weights (JSON, merged over the documented defaults
    in `app/journal/settings.py`; a key that is absent means the default)."""

    __tablename__ = "journal_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True)
    settings_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow, nullable=False)


class StrategyDeploymentRecord(Base):
    """One "run this strategy on this symbol, in this mode, with this broker" instruction for
    the autonomous trading worker (app/workers/trading_worker.py) - the piece that turns the
    platform from a console someone has to click "Generate Signal" in into a system that trades
    on its own while every browser is closed. Tenant-scoped like everything else; `created_by`
    is attribution only.

    `strategy_id` is either an inbuilt registry id or "custom:<id>" (app/custom_strategies/
    resolver.py). `timeframe` is the base candle interval fetched from the broker (the strategy's
    own multi-timeframe needs are met by resampling up from it - app/market_data/service.py).
    `mode` PAPER routes fills to the paper broker; LIVE places real orders via `broker_name`, and
    is refused unless that broker's stored token is VALID (see BrokerTokenStatus).

    Only ACTIVE rows take new entries. The worker itself flips a row to PAUSED (with
    `pause_reason`) on a token expiry or repeated cycle failures rather than silently retrying
    forever; a person resumes it from the Deployments tab. `last_evaluated_at`/`last_signal_at`/
    `last_error` are the operator's window into "is this thing actually running".
    """

    __tablename__ = "strategy_deployments"
    # REV-H2 (owner decision D1): one bot that is not STOPPED per strategy + symbol + mode + instrument kind. A stopped
    # bot stays as history and no longer blocks a new one (partial unique index, migration f4b6d8a0c2e3).
    __table_args__ = (
        Index("uq_deployment_open_tenant_strategy_symbol_mode_kind", "tenant_id", "strategy_id", "symbol", "mode", "instrument_kind",
              unique=True, postgresql_where=text("status != 'STOPPED'"), sqlite_where=text("status != 'STOPPED'")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    strategy_id: Mapped[str] = mapped_column(String(100), nullable=False)
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    exchange: Mapped[str] = mapped_column(String(20), nullable=False, default="NSE")
    timeframe: Mapped[str] = mapped_column(String(10), nullable=False, default="1min")
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="PAPER")
    broker_name: Mapped[str | None] = mapped_column(String(50), nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="ACTIVE", index=True)
    pause_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_evaluated_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    last_signal_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # M55 S7: why the bot is waiting right now, in plain words for its card ("Waiting: market closed"); written with
    # last_evaluated_at on every pass, also the early skips. NULL = it was evaluated normally.
    wait_reason: Mapped[str | None] = mapped_column(String(160), nullable=True)
    # M55 S7: market-data read failures in a row (code errors keep using consecutive_failures). After
    # DEPLOYMENT_DATA_FAILURES_BEFORE_WAIT of them the bot is "waiting for data" (still ACTIVE, never PAUSED) from
    # waiting_for_data_since; the first cycle that reads data again clears both by itself.
    data_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    waiting_for_data_since: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    # Phase F2: what to trade when the strategy signals on `symbol`. UNDERLYING keeps the original
    # behaviour; OPTION/FUTURE resolve a contract from the instrument master at signal time using
    # the rules below (app/instruments/contracts.py).
    instrument_kind: Mapped[str] = mapped_column(String(12), nullable=False, default="UNDERLYING")
    option_position: Mapped[str | None] = mapped_column(String(6), nullable=True)   # BUY / WRITE
    expiry_rule: Mapped[str | None] = mapped_column(String(10), nullable=True)      # NEAREST / NEXT / MONTHLY
    strike_rule: Mapped[str | None] = mapped_column(String(6), nullable=True)       # ATM / ITM / OTM
    strike_offset: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Bought option: exit when the premium falls this % below entry (safety net under the
    # underlying-level stop). Written option: exit when the premium rises this % above entry.
    premium_stop_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_lots: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Phase H1: JSON strike-selection filters applied to the option chain at resolution time
    # (min OI/volume, max spread %, IV band, target delta, premium band) - see
    # app/instruments/strike_selection.py. NULL = rule strike only.
    strike_filters: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Phase H2: multi-leg structure (OptionStrategy), wing width in strike steps, and the
    # credit-based exit levels for spreads (take profit at target_credit_pct of the credit
    # captured; stop when the loss reaches stop_credit_pct of the credit).
    option_strategy: Mapped[str] = mapped_column(String(20), nullable=False, default="SINGLE")
    # M68 PR-4 (TS1-036, alembic c4e8a2f6b0d3): no default - NULL = Not set (a structure that takes a width asks for it).
    spread_width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # M68 PR-4 (TS1-042): a ratio spread's own sold legs per bought leg (the user's choice; NULL for every other structure).
    ratio_shorts: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_credit_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop_credit_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    # DEF-0 PR 4: close the structure when the underlying breaches a short strike / crosses a breakeven - only when the
    # trader turned it on (NULL / false = off).
    underlying_breach_exit: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Phase U: the free-form structure's legs (JSON list of {right, role, strike_rule,
    # strike_offset, ratio}) when option_strategy is CUSTOM - see app/instruments/spreads.py.
    custom_legs: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Phase I2: route this deployment's LIVE orders to one broker account (NULL = the broker's default).
    broker_account_id: Mapped[int | None] = mapped_column(ForeignKey("broker_accounts.id", ondelete="SET NULL"), nullable=True)
    # Phase T (V3.1-3.5): how the account is chosen at signal time - EXPLICIT / MOST_MARGIN /
    # LEAST_UTILISED / FEWEST_POSITIONS (NULL = the tenant's default policy); whether candidates
    # may come from every broker the tenant has a session for; and the last decision taken.
    routing_policy: Mapped[str | None] = mapped_column(String(20), nullable=True)
    route_across_brokers: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    last_route: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Phase J1: dynamic exit rules JSON (trailing %, break-even R, time exits) - app/trading/exit_rules.py.
    exit_rules: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Phase L3: comma-separated regimes (TRENDING_UP, TRENDING_DOWN, RANGING, VOLATILE, QUIET) the
    # deployment may enter in; NULL = any. Judged on the base frame before the strategy runs.
    regime_filter: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # OI Banner O5: opt-in OI gates checked before a NEW entry (comma-separated names, app/option_chain/oi_gates.py);
    # fail-closed on missing/stale data; exits never consult them (ADR-0004). None = no OI gate.
    oi_gates: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Phase AS: INTRADAY (MIS, squared off at the close) or SWING (CNC / NRML, held overnight).
    # M68 PR-1 (TS1-007, alembic 8d2f4a6c0e19): no default - NULL = Not set (the bot follows the user's Trade settings, and
    # places no entry while that is Not set too). Rows made before keep their stored value.
    holding: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # P0.5 / T5: how entries are sent: MARKET or PROTECTED_LIMIT - a marketable limit `market_protection_pct` past the
    # signal price, so a thin book cannot fill a market order far from the price the strategy sized on. Unfilled
    # remainder is cancelled by the fill check (T1). M68 PR-1 (TS1-010): no default - NULL = Not set, as `holding`.
    order_style: Mapped[str | None] = mapped_column(String(20), nullable=True)
    market_protection_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Z3 / BT2: AUTO (the worker enters on its own, as before) or APPROVAL (every entry signal becomes an ENTRY proposal and
    # only an approved one places a PAPER order - app/execution/approval.py). With the `approval_only_entries` flag on
    # every deployment of the organisation is approval-only whatever this says; APPROVAL never reverts to AUTO by itself.
    # M68 PR-6 (TS1-060, alembic 6b9d1f3a5c27): no default - NULL = Not set (the bot follows its owner's Trade settings >
    # Automation > New entries, and places no entry while that is Not set too). Rows made before keep their stored value.
    entry_mode: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # Strategy templates section 5 ("exits as settings", app/strategy_templates/exits.py): the user's own stop / target
    # choice for a template deployment. NULL everywhere = exactly the behaviour before (the template's invalidation as the
    # stop, no target; a structure's credit levels), so every existing row is unchanged. stop_source: TEMPLATE_INVALIDATION
    # / PREMIUM_PCT / CREDIT_PCT; target_rule: NONE / R_MULTIPLE (target_r) / TEMPLATE_EXIT / CREDIT_PCT / WAVE_PROJECTION
    # (target_base_wave, target_ratio).
    stop_source: Mapped[str | None] = mapped_column(String(24), nullable=True)
    target_rule: Mapped[str | None] = mapped_column(String(24), nullable=True)
    target_r: Mapped[float | None] = mapped_column(Float, nullable=True)
    target_base_wave: Mapped[str | None] = mapped_column(String(16), nullable=True)
    target_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    # M94 F10 (alembic f2b4d6e8a0c1): TEMPLATE_LEVEL's level - VWAP / SESSION_EXTREME / PREV_CLOSE / OR_FAR_SIDE
    # (app/strategy_templates/exits.py LEVELS). NULL = no level target (every existing row).
    target_level: Mapped[str | None] = mapped_column(String(24), nullable=True)
    # M99 P2 (alembic b4d6f8a0c2e3): the intraday templates' trade-management options as JSON text
    # (app/strategy_templates/management.py). NULL = none (every existing row).
    management: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow)


class RuntimeCounterRecord(Base):
    """M55 S4: the worker's per-position counters and alert cool-downs (app/trading/stop_state.py), kept here so a restart
    (or a Redis flush) does not reset them: how many immediate exits a position has had, the stop re-arm rejections in a
    row, the checks an earlier exit has been waiting, and when each CRITICAL alert last went out. One row per
    (`name`, `key`): `name` the counter table, `key` the position (or leg group) id, `value` its JSON value (an alert time
    is wall-clock UTC seconds)."""

    __tablename__ = "runtime_counters"
    __table_args__ = (UniqueConstraint("name", "key", name="uq_runtime_counter_name_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(40), nullable=False)
    key: Mapped[str] = mapped_column(String(80), nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False, default="null")
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow, nullable=False)


class WorkerHeartbeatRecord(Base):
    """Liveness record for each long-running background worker, upserted at the end of every
    cycle (one row per `worker_name`). The API reads it (GET /api/system/worker-status) so the
    Dashboard can show "worker last seen 12s ago" and so the ops runbook has a single place to
    answer "is the engine actually running?" - a stale `last_seen_at` on a trading day is the
    CRITICAL alert, not a quiet log line.
    """

    __tablename__ = "worker_heartbeats"

    id: Mapped[int] = mapped_column(primary_key=True)
    worker_name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    started_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    cycle_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_cycle_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class PlatformStatusSampleRecord(Base):
    """AUD-T8 (reliability promise): the platform's own measured state, one row per worker cycle at most once a minute
    (app/observability/status_history.py). `sampled_at` is when the trading worker finished a cycle; `stale_skips` how
    many decisions that cycle refused for stale market data (SLO-4). A missing minute is a minute the engine did not
    check in. Platform-wide: nothing about any organisation or user. Pruned to `RETENTION_DAYS` on write.
    """

    __tablename__ = "platform_status_samples"

    id: Mapped[int] = mapped_column(primary_key=True)
    sampled_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow, index=True)
    stale_skips: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class PaperRestingOrderRecord(Base):
    """TM-2 (owner, 23 Oct): the resting order book - a limit / SL / SL-M entry or exit that waits for its price, and the
    one trigger engine (app/execution/trigger_engine.py) that fires it. One row per order, owned by its tenant AND user.

    * `purpose` ENTRY (opens a position: fires through the ordinary pipeline, every entry check again at fire time) or
      EXIT (closes the user's own open `trade_id`: never blocked, ADR-0004);
    * `kind` LIMIT / STOP / TARGET - the order's job; inside one bar or tick a STOP is judged before a TARGET (TT-7);
    * the trigger (T-D2, the order's own settings): `trigger_source` PREMIUM (the contract's price) or SPOT (the
      underlying `trigger_symbol`), `trigger_level` and `trigger_side` (ABOVE / BELOW: which way the price must go),
      `trigger_mode` TOUCH (any print) or CLOSE (a closed candle of `timeframe_minutes`);
    * `client_ref` the idempotency key (unique per tenant and user): a second tap never rests twice;
    * `status` RESTING -> FIRING -> FILLED / REJECTED, or CANCELLED / EXPIRED; `trail_json` the order trail (JSON list
      of {at, status, note}); `order_id` / `fill_price` / `fired_at` once it fired.
    `mode` is the account's mode when it was placed (PAPER today; LIVE stays behind the owner's switches)."""

    __tablename__ = "paper_resting_orders"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "client_ref", name="uq_resting_order_client_ref"),
        Index("ix_resting_orders_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    client_ref: Mapped[str] = mapped_column(String(80), nullable=False)
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="PAPER")
    purpose: Mapped[str] = mapped_column(String(10), nullable=False)            # ENTRY | EXIT
    kind: Mapped[str] = mapped_column(String(10), nullable=False)               # LIMIT | STOP | TARGET
    trade_id: Mapped[int | None] = mapped_column(ForeignKey("trades.id", ondelete="CASCADE"), nullable=True, index=True)
    symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    exchange: Mapped[str] = mapped_column(String(16), nullable=False, default="NFO")
    side: Mapped[str] = mapped_column(String(4), nullable=False)                # BUY | SELL
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    order_type: Mapped[str] = mapped_column(String(8), nullable=False)          # LIMIT | SL | SL-M | MARKET
    price: Mapped[float | None] = mapped_column(Price, nullable=True)
    trigger_price: Mapped[float | None] = mapped_column(Price, nullable=True)
    trigger_source: Mapped[str] = mapped_column(String(8), nullable=False, default="PREMIUM")   # PREMIUM | SPOT
    trigger_symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    trigger_exchange: Mapped[str] = mapped_column(String(16), nullable=False)
    trigger_level: Mapped[float] = mapped_column(Price, nullable=False)
    trigger_side: Mapped[str] = mapped_column(String(6), nullable=False)        # ABOVE | BELOW
    trigger_mode: Mapped[str] = mapped_column(String(6), nullable=False, default="TOUCH")      # TOUCH | CLOSE
    timeframe_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)       # the ticket's own ask (an ENTRY)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="RESTING")
    status_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    trail_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    last_price: Mapped[float | None] = mapped_column(Price, nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    fired_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    fill_price: Mapped[float | None] = mapped_column(Price, nullable=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow)


class GroupExitRecord(Base):
    """CX / SX (owner, 24 Oct): one combined exit over a set of the user's own open positions - a combined stop-loss
    and / or target on the group's ₹ MTM, its net premium, or the underlying spot level. Fired by the one trigger engine
    (app/execution/trigger_engine.py) and closed as one group through position_monitor.close_group: short legs first,
    then the hedges. Never blocked (ADR-0004); AI never sets or changes it (ADR-0006).

    * `legs_json` the trade ids it covers with each leg's side, quantity and entry price, frozen at `version`;
    * `measure` MTM_INR (`sl_value` = the ₹ loss, `target_value` = the ₹ profit) | NET_PREMIUM | SPOT (`sl_value` /
      `target_value` = levels; `sl_side` / `target_side` ABOVE / BELOW: which way the value must go, set from the value
      when the exit was set); `check_mode` TOUCH (every reading) or CLOSE (a closed candle of `timeframe_minutes`);
    * `status` ARMED -> FIRING -> DONE, or CANCELLED; while FIRING every pass closes the legs still open (an exit is
      never given up); `fired_kind` SL / TARGET;
    * trailing (`trail_kind`, `trail_json`, `best_value`, `current_sl`, `locked_at`) is stored here for SX2.
    `mode` is the legs' mode (PAPER today; LIVE only behind the owner's switches)."""

    __tablename__ = "group_exits"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "client_ref", name="uq_group_exit_client_ref"),
        Index("ix_group_exits_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    client_ref: Mapped[str] = mapped_column(String(80), nullable=False)
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="PAPER")
    origin: Mapped[str] = mapped_column(String(4), nullable=False, default="CX")            # CX | SX
    scope: Mapped[str] = mapped_column(String(10), nullable=False, default="SELECTED")     # SELECTED | ALL_OPEN | GROUP
    basket_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    legs_json: Mapped[str] = mapped_column(Text, nullable=False)
    measure: Mapped[str] = mapped_column(String(12), nullable=False)                        # MTM_INR | NET_PREMIUM | SPOT
    spot_symbol: Mapped[str | None] = mapped_column(String(64), nullable=True)
    spot_exchange: Mapped[str | None] = mapped_column(String(16), nullable=True)
    sl_value: Mapped[float | None] = mapped_column(Price, nullable=True)
    sl_side: Mapped[str | None] = mapped_column(String(6), nullable=True)
    target_value: Mapped[float | None] = mapped_column(Price, nullable=True)
    target_side: Mapped[str | None] = mapped_column(String(6), nullable=True)
    basis_value: Mapped[float | None] = mapped_column(Price, nullable=True)
    check_mode: Mapped[str] = mapped_column(String(6), nullable=False)     # TOUCH | CLOSE - the ask's own (M68 PR-3: no ORM default)
    timeframe_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    trail_kind: Mapped[str] = mapped_column(String(12), nullable=False, default="NONE")
    trail_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    best_value: Mapped[float | None] = mapped_column(Price, nullable=True)
    current_sl: Mapped[float | None] = mapped_column(Price, nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="ARMED")
    status_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    fired_kind: Mapped[str | None] = mapped_column(String(6), nullable=True)
    fired_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    fired_value: Mapped[float | None] = mapped_column(Price, nullable=True)
    last_value: Mapped[float | None] = mapped_column(Price, nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    passes_firing: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    trail_log: Mapped[str | None] = mapped_column(Text, nullable=True)
    stale_json: Mapped[str | None] = mapped_column(Text, nullable=True)     # CX-F1: legs read at their last traded price
    # SLIP-ZERO (owner order, items 1 / 4): what the exit fired on (first crossing, fire: time, value, pass, source, tick
    # age), the stop in force, and per leg the reading, order, sent / booked times, fill price and fill source
    # (app/execution/group_exits.slip_state / slip_split / closed_card).
    slip_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow)


class MarketHolidayRecord(Base):
    """Exchange trading holidays (app/market_data/calendar.py consults these plus the fixed
    09:15-15:30 IST Mon-Fri session to decide whether the worker should evaluate at all). Shared
    reference data, not tenant-scoped: an NSE holiday is a fact for every tenant. Seeded with the
    NSE capital-market list for 2026 from the exchange's own circular; each following year's
    list is added by a SUPER_ADMIN via the API once NSE publishes it (usually December).
    """

    __tablename__ = "market_holidays"
    __table_args__ = (UniqueConstraint("exchange", "holiday_date", name="uq_market_holiday"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    exchange: Mapped[str] = mapped_column(String(20), nullable=False, default="NSE")
    holiday_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    description: Mapped[str] = mapped_column(String(200), nullable=False, default="")


class MarketEventRecord(Base):
    """Phase V1 (rule M8): a scheduled market event the guardian acts on - budget, RBI policy,
    expiry, results. `tenant_id` NULL = global (kept by the platform operator), else the
    tenant's own. `underlying` NULL/"*" = every symbol, "INDEX" = the index bucket, else one
    underlying. A BLOCK event refuses entries in its window; SIZE_CUT scales the risk per trade
    by `size_cut_pct` (NULL = the tenant's default)."""

    __tablename__ = "market_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    underlying: Mapped[str | None] = mapped_column(String(50), nullable=True)
    event_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    start_time: Mapped[str | None] = mapped_column(String(5), nullable=True)   # "HH:MM" IST
    end_time: Mapped[str | None] = mapped_column(String(5), nullable=True)
    kind: Mapped[str] = mapped_column(String(30), nullable=False, default="OTHER")
    # M68 PR-5 (TS1-058): no pre-chosen action - the one adding the event picks BLOCK or SIZE_CUT (the route requires it).
    action: Mapped[str] = mapped_column(String(10), nullable=False)
    size_cut_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    description: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class OrderRecord(Base):
    """The formal order lifecycle record every paper/live execution *attempt* by a logged-in
    user creates (app/execution/order_state_machine.py enforces its transitions) - unlike
    TradeRecord, which only ever gets a row once an order actually fills, this gets one for
    every attempt, rejected or not, so the platform has a real order audit trail rather than
    only a record of successful fills. `idempotency_key` is unique per tenant when supplied
    (NULL is never deduplicated), so a client retrying the same submission - a network retry, a
    duplicated webhook delivery - replays the original outcome instead of double-executing.
    """

    __tablename__ = "orders"
    __table_args__ = (UniqueConstraint("tenant_id", "idempotency_key", name="uq_tenant_idempotency_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="PAPER")
    strategy_id: Mapped[str] = mapped_column(String(100), nullable=False)
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    direction: Mapped[str] = mapped_column(String(10), nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="CREATED", index=True)
    broker_order_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Phase D1: the exact order tag sent to the broker (algo id + strategy + leg), for
    # reconciling this trail against the exchange's algo-order records.
    algo_tag: Mapped[str | None] = mapped_column(String(64), nullable=True)
    trade_id: Mapped[int | None] = mapped_column(ForeignKey("trades.id", ondelete="SET NULL"), nullable=True)
    signal_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    reasons_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow)


class OrderEventRecord(Base):
    """Append-only order state-transition audit trail - one row per transition, oldest first,
    never mutated or deleted. `from_status` is null on the first (CREATED) event.
    """

    __tablename__ = "order_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    from_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    to_status: Mapped[str] = mapped_column(String(20), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class SignalHistoryRecord(Base):
    """Every enriched signal generated by a logged-in user, whether or not it was ever paper- or
    live-executed - a record of "what the engine said, and when" for later review, independent
    of the Trade Journal (which only has rows for signals that actually got filled).
    """

    __tablename__ = "signal_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    strategy_id: Mapped[str] = mapped_column(String(100), nullable=False)
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    direction: Mapped[str] = mapped_column(String(10), nullable=False)
    signal_time: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    entry: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    target1: Mapped[float | None] = mapped_column(Float, nullable=True)
    target2: Mapped[float | None] = mapped_column(Float, nullable=True)
    risk_reward: Mapped[float | None] = mapped_column(Float, nullable=True)
    score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    grade: Mapped[str] = mapped_column(String(20), nullable=False)
    reasons_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    timeframe_combo: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class CustomStrategyRecord(Base):
    """A user-authored strategy built with the no-code Strategy Builder - a serialized
    CustomStrategyConfig (app/strategy_engine/declarative.py) that gets rehydrated into a
    DeclarativeStrategy on demand. Referenced elsewhere in the API as strategy id "custom:<id>".

    `config_json`/`name` always mirror whichever `StrategyVersionRecord` is currently pinned as
    `live_version_id` - kept denormalized here so every existing reader (the resolver, execution
    pipeline, list/get endpoints) needs no changes to pick up a version change; the immutable
    history itself lives in `strategy_versions`, never mutated once written.
    """

    __tablename__ = "custom_strategies"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    config_json: Mapped[str] = mapped_column(Text, nullable=False)
    live_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("strategy_versions.id", ondelete="SET NULL"), nullable=True
    )
    # Phase L2: where the strategy came from ("user", "ai:<draft id>", "marketplace:<listing id>")
    # and, for AI-generated ones, who approved it after review (safety rule 16).
    origin: Mapped[str] = mapped_column(String(40), nullable=False, default="user")
    ai_approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow)


class StrategyVersionRecord(Base):
    """One immutable snapshot of a custom strategy's config - never updated or deleted once
    written. Editing a strategy (PUT /api/custom-strategies/{id}) or rolling it back
    (POST .../versions/{version_number}/rollback) always appends a new version and repoints
    `CustomStrategyRecord.live_version_id`; it never rewrites an existing row's `config_json`.
    `status` distinguishes the currently-pinned version (LIVE) from every earlier one (ARCHIVED) -
    bookkeeping metadata about supersession, not a mutation of the version's actual content.
    """

    __tablename__ = "strategy_versions"
    __table_args__ = (UniqueConstraint("custom_strategy_id", "version_number", name="uq_strategy_version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    custom_strategy_id: Mapped[int] = mapped_column(
        ForeignKey("custom_strategies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    config_json: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="created")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="LIVE")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class RiskSettingsRecord(Base):
    """A tenant's risk parameters (position sizing, daily loss/trade-count/consecutive-loss
    guards), persisted so paper-execute uses the org's configured limits by default instead of
    the hardcoded RiskConfig() every anonymous call falls back to. One row per tenant (matches
    the spec's risk_limits.scope=tenant); `updated_by` is attribution only, not the scope key.
    """

    __tablename__ = "risk_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # DEF-0 (owner, 28 Oct): every limit is the organisation's own setting; NULL = not set = off. No built-in value.
    capital: Mapped[float | None] = mapped_column(Float, nullable=True)
    risk_per_trade_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_daily_loss_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_trades_per_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_open_positions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_consecutive_losses: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # TT12-4: 0 = not set (no minimum). A row from before then holding the old built-in 1.2 reads as not set
    # (app/risk_engine/routes.py org_min_rr_read); no migration.
    # M68 PR-5 (TS1-053): NULL = not set (alembic aaa362c38a32 turned the old 0 sentinel into NULL; a 0 still reads as not set).
    min_risk_reward: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    # Phase V1: Risk Guardian rules (see app/risk_engine/guardian.py) - each NULL = not set (DEF-0).
    max_portfolio_risk_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop_cooldown_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dd_level_1_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    dd_level_2_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    event_size_cut_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    # M68 PR-5 (TS1-054): how much the first drawdown step cuts the size, % (NULL = not set: no cut). Was a fixed 50 %.
    dd_cut_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    # M68 PR-2 (TS1-018): the organisation's cash unit only when saved; NULL = Not set (one share, a fact). No default.
    lot_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # CP6-15 (app/risk_engine/loss_streak.py): when the losses-in-a-row pause ends ("next_session" / "until_resume"), and
    # the last "Resume after losses in a row" (only losses closed after it count under "until_resume").
    # M68 PR-5 (TS1-051): NULL = Not set (asked when the check is switched on with no minutes); a saved value is kept.
    loss_streak_pause: Mapped[str | None] = mapped_column(String(16), nullable=True)
    loss_streak_resumed_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    # M64 (owner, 30 Oct; app/risk_engine/risk_limits.py): Settings > Risk limits. New values (NULL = not set) and, per
    # check, whether it is switched on and whether the trader saved it himself: {"enabled": [...], "saved": [...]}.
    # NULL switches (a row from before M64 the migration did not reach) read as "on where a value is set".
    max_lots_per_order: Mapped[int | None] = mapped_column(Integer, nullable=True)
    daily_loss_rupees: Mapped[float | None] = mapped_column(Float, nullable=True)
    risk_per_trade_rupees: Mapped[float | None] = mapped_column(Float, nullable=True)
    loss_cooldown_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    margin_safety_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    limits_switches_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # M55 S6 (A11, owner order M55): "allow" / "deny" opposite positions of two bots on one symbol
    # (app/workers/trading_worker.py::_opposite_position - new automated entries only, never an exit). M68 PR-5 (TS1-052,
    # D3): NULL = Not set = allowed; an organisation's saved "deny" is kept.
    opposite_positions: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # M94 R3 (app/risk_engine/giveback.py): the profit give-back stop - his own % of today's peak profit (NULL = not set)
    # and today's peak itself: the highest closed + open P&L AiAlgoDesk saw on `day_peak_on` (the Indian trading day it belongs
    # to; another day reads as no peak), and when that day's give-back was reached (new entries stay refused for the rest
    # of it). Written by the worker cycle only (an entry check reads it); never read by an exit.
    giveback_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    day_peak_pnl: Mapped[float | None] = mapped_column(Float, nullable=True)
    day_peak_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    giveback_hit_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    # M99 P7 (app/risk_engine/risk_options.py, flag `risk_options`): the trader's own risk options, NULL = not set (each
    # OFF until he switches it on). The size step-down after losses in a row (how many losses, the size then as % of his
    # own size, how many wins in a row bring it back, and the reset choice "wins" / "next_day"); the information-only
    # stagnation flag (bars, the move below which a position counts as not moving, % of its entry, and the bar size in
    # minutes); and when the daily loss limit was reached on its trading day (written by the worker cycle; with "Keep the
    # daily loss lock all day" on, new entries stay refused for the rest of that day). Never read by an exit.
    step_down_losses: Mapped[int | None] = mapped_column(Integer, nullable=True)
    step_down_size_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    step_down_wins: Mapped[int | None] = mapped_column(Integer, nullable=True)
    step_down_reset: Mapped[str | None] = mapped_column(String(16), nullable=True)
    stagnation_bars: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stagnation_move_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    stagnation_bar_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    daily_loss_locked_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow)


class RiskLimitRecord(Base):
    """Phase I1 (V3.4 / V4.5): one configurable limit at one scope. Limits of the same type at
    different scopes are all evaluated for an order and the strictest applies. GLOBAL rows have
    tenant_id NULL and are set by SUPER_ADMIN; every other scope belongs to a tenant."""

    __tablename__ = "risk_limits"
    __table_args__ = (UniqueConstraint("tenant_id", "scope", "scope_id", "limit_type", name="uq_risk_limit_scope"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    scope: Mapped[str] = mapped_column(String(12), nullable=False)
    scope_id: Mapped[str] = mapped_column(String(100), nullable=False, default="")   # "" for GLOBAL/TENANT
    limit_type: Mapped[str] = mapped_column(String(40), nullable=False)
    limit_value: Mapped[float] = mapped_column(Float, nullable=False)
    enabled: Mapped[bool] = mapped_column(nullable=False, default=True)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow)


class RiskEventRecord(Base):
    """Append-only record of every risk-hierarchy check (V4.5 risk_event fields): what was
    measured, against which limit, and what the engine did about it. Never updated or deleted
    (retention policy: NEVER_DELETED alongside audit logs)."""

    __tablename__ = "risk_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, index=True)
    account_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    strategy_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    symbol: Mapped[str | None] = mapped_column(String(50), nullable=True)
    rule_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rule_type: Mapped[str] = mapped_column(String(40), nullable=False)
    scope: Mapped[str] = mapped_column(String(12), nullable=False)
    current_value: Mapped[float] = mapped_column(Float, nullable=False)
    limit_value: Mapped[float] = mapped_column(Float, nullable=False)
    severity: Mapped[str] = mapped_column(String(10), nullable=False)     # INFO / WARNING / CRITICAL
    action: Mapped[str] = mapped_column(String(20), nullable=False)       # RiskAction
    status: Mapped[str] = mapped_column(String(10), nullable=False)       # PASS / WARN / BLOCK
    reason: Mapped[str] = mapped_column(String(300), nullable=False)
    order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    metadata_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class EgressIpRecord(Base):
    """Part D4 (rule IN-SEBI.static_ip.registered): an IP the organisation registered with a broker for API orders -
    one PRIMARY and optionally one BACKUP per broker. The platform's own egress IP (SERVER_EGRESS_IP) must be one of
    them before a LIVE entry goes out (when STATIC_IP_REQUIRED_FOR_LIVE)."""

    __tablename__ = "egress_ips"
    __table_args__ = (UniqueConstraint("tenant_id", "broker_name", "role", name="uq_egress_ip_role"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    broker_name: Mapped[str] = mapped_column(String(50), nullable=False)
    role: Mapped[str] = mapped_column(String(10), nullable=False, default="PRIMARY")      # PRIMARY / BACKUP
    ip: Mapped[str] = mapped_column(String(45), nullable=False, index=True)
    registered_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)   # when the broker accepted it
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow)


class EgressIpChangeRecord(Base):
    """Part D4: every change of a registered IP (append-only) - the weekly-change rule counts these."""

    __tablename__ = "egress_ip_changes"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    broker_name: Mapped[str] = mapped_column(String(50), nullable=False)
    role: Mapped[str] = mapped_column(String(10), nullable=False)
    old_ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    new_ip: Mapped[str] = mapped_column(String(45), nullable=False)
    changed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    changed_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, index=True)


class ComplianceEvidenceRecord(Base):
    """Part D6: evidence recorded for one go-live checklist item (append-only; the latest row per item counts).
    `reference` is where the evidence lives (document id, register page, URL) - never the document or a secret."""

    __tablename__ = "compliance_evidence"

    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    reference: Mapped[str] = mapped_column(String(500), nullable=False)
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    recorded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class BrokerAccountRecord(Base):
    """Phase I2 (V3.14 rule 3): one trading account at a broker - the credential it authenticates
    with, the broker's own identifier, and the last synced balance/margin/P&L. Deployments may
    route to a specific account; a disabled account refuses new LIVE entries."""

    __tablename__ = "broker_accounts"
    __table_args__ = (UniqueConstraint("tenant_id", "broker_name", "account_label", name="uq_broker_account_label"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    credential_id: Mapped[int | None] = mapped_column(ForeignKey("broker_credentials.id", ondelete="SET NULL"), nullable=True)
    broker_name: Mapped[str] = mapped_column(String(50), nullable=False)
    account_label: Mapped[str] = mapped_column(String(50), nullable=False, default="primary")
    broker_account_identifier: Mapped[str | None] = mapped_column(String(100), nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="ACTIVE")   # ACTIVE / DISABLED
    is_default: Mapped[bool] = mapped_column(nullable=False, default=False)
    # M45 MA-1: the owner's role for multi-account routing - PRIMARY (exactly one per user, across brokers) / SECONDARY /
    # NULL (not part of it); an optional user-named group for Secondaries. Routing / sizing read these in later steps.
    role: Mapped[str | None] = mapped_column(String(10), nullable=True)
    group_name: Mapped[str | None] = mapped_column(String(50), nullable=True)
    available_balance: Mapped[float | None] = mapped_column(Money, nullable=True)
    used_margin: Mapped[float | None] = mapped_column(Money, nullable=True)
    realized_pnl: Mapped[float | None] = mapped_column(Money, nullable=True)
    unrealized_pnl: Mapped[float | None] = mapped_column(Money, nullable=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    last_sync_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow)


class BacktestRunRecord(Base):
    """Phase J2 (V4.8, section 41): one backtest a logged-in user ran - the strategy, its
    parameters, the data it saw (source label, bar count, span) and the headline metrics - so a
    result on a screen can always be traced to what produced it."""

    __tablename__ = "backtest_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    strategy_id: Mapped[str] = mapped_column(String(100), nullable=False)
    strategy_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    base_timeframe: Mapped[str] = mapped_column(String(10), nullable=False)
    params_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    exit_rules: Mapped[str | None] = mapped_column(Text, nullable=True)
    data_source: Mapped[str] = mapped_column(String(30), nullable=False, default="uploaded")
    bars: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    data_from: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    data_to: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    engine_version: Mapped[str] = mapped_column(String(20), nullable=False, default="1")
    metrics_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, index=True)


class SubscriptionRecord(Base):
    """Phase K1 (V3.6-3.8): why a tenant is on its plan. One per tenant; `tenants.plan` mirrors
    the entitlement so every existing limit check keeps reading one column."""

    __tablename__ = "subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    plan_id: Mapped[str] = mapped_column(String(50), nullable=False)
    billing_cycle: Mapped[str] = mapped_column(String(10), nullable=False, default="MONTHLY")
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="TRIALING")   # TRIALING / ACTIVE / PAST_DUE / CANCELLED
    provider: Mapped[str] = mapped_column(String(30), nullable=False, default="manual")
    provider_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    current_period_start: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    current_period_end: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    trial_end: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    grace_until: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    cancel_at_period_end: Mapped[bool] = mapped_column(nullable=False, default=False)
    cancelled_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    # Phase K1b: the gateway's hosted checkout / autopay-mandate link for this subscription.
    checkout_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow)


class BillingGatewayPlanRecord(Base):
    """Phase K1b: our (plan, cycle) -> the gateway's plan object, created lazily once."""

    __tablename__ = "billing_gateway_plans"
    __table_args__ = (UniqueConstraint("provider", "plan_id", "billing_cycle", name="uq_gateway_plan"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(30), nullable=False)
    plan_id: Mapped[str] = mapped_column(String(50), nullable=False)
    billing_cycle: Mapped[str] = mapped_column(String(10), nullable=False)
    gateway_plan_id: Mapped[str] = mapped_column(String(100), nullable=False)
    amount: Mapped[float] = mapped_column(Money, nullable=False)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class BillingWebhookEventRecord(Base):
    """Phase K1b: every gateway webhook delivery, keyed by the gateway's event id so a redelivery
    is a no-op. Payloads are kept for dispute handling and audit."""

    __tablename__ = "billing_webhook_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(30), nullable=False)
    event_id: Mapped[str] = mapped_column(String(100), nullable=False, unique=True, index=True)
    event_type: Mapped[str] = mapped_column(String(60), nullable=False)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    result: Mapped[str | None] = mapped_column(String(300), nullable=True)
    received_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, index=True)


class BillingTransactionRecord(Base):
    """Phase K1 (section 43 billing_transactions): invoices, payments, refunds, failed payments."""

    __tablename__ = "billing_transactions"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    subscription_id: Mapped[int | None] = mapped_column(ForeignKey("subscriptions.id", ondelete="SET NULL"), nullable=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)      # INVOICE / PAYMENT / REFUND / FAILED_PAYMENT
    amount: Mapped[float] = mapped_column(Money, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    status: Mapped[str] = mapped_column(String(10), nullable=False)    # OPEN / PAID / VOID / FAILED
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    provider_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, index=True)


class UsageRecord(Base):
    """Phase K1 (V3.14 rule 7): metered usage per tenant, daily buckets."""

    __tablename__ = "usage_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    metric: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    quantity: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    period_start: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, index=True)
    period_end: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    source: Mapped[str] = mapped_column(String(30), nullable=False, default="api")
    metadata_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class MarketplaceListingRecord(Base):
    """Phase K2 (V3.9-3.10): a strategy version a creator offers to other tenants. Publishing goes
    through review; the documented performance is a saved backtest run, never a promise."""

    __tablename__ = "marketplace_listings"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)   # creator
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    custom_strategy_id: Mapped[int] = mapped_column(ForeignKey("custom_strategies.id", ondelete="CASCADE"), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    config_json: Mapped[str] = mapped_column(Text, nullable=False)     # frozen copy of the published version
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    methodology: Mapped[str | None] = mapped_column(Text, nullable=True)
    backtest_run_id: Mapped[int | None] = mapped_column(ForeignKey("backtest_runs.id", ondelete="SET NULL"), nullable=True)
    performance_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="DRAFT")   # DRAFT / PENDING_REVIEW / PUBLISHED / REJECTED / UNLISTED
    review_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    subscriber_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    published_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow)
    # Phase X: a one-time price (0 = free) and the platform's share, frozen when the listing is
    # published so a later change of terms never re-prices a live listing.
    price: Mapped[float] = mapped_column(Money, nullable=False, default=0.0)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    platform_fee_pct: Mapped[float | None] = mapped_column(Float, nullable=True)


class MarketplaceSubscriptionRecord(Base):
    __tablename__ = "marketplace_subscriptions"
    __table_args__ = (UniqueConstraint("listing_id", "tenant_id", name="uq_marketplace_subscriber"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("marketplace_listings.id", ondelete="CASCADE"), nullable=False, index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)   # subscriber
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    custom_strategy_id: Mapped[int | None] = mapped_column(ForeignKey("custom_strategies.id", ondelete="SET NULL"), nullable=True)  # the subscriber's copy
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE")   # PENDING_PAYMENT / ACTIVE / CANCELLED
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class MarketplaceChargeRecord(Base):
    """Phase X (V3.9-3.10 revenue share): one purchase of a paid listing - what the subscriber
    owes or paid, split into the platform's fee and the creator's net. A PAID charge is the
    creator's earning row; `payout_id` says which payout carried it to them."""

    __tablename__ = "marketplace_charges"

    id: Mapped[int] = mapped_column(primary_key=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("marketplace_listings.id", ondelete="CASCADE"), nullable=False, index=True)
    creator_tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)   # the buyer
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    subscription_id: Mapped[int | None] = mapped_column(ForeignKey("marketplace_subscriptions.id", ondelete="SET NULL"), nullable=True)
    amount: Mapped[float] = mapped_column(Money, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    platform_fee_pct: Mapped[float] = mapped_column(Float, nullable=False)
    platform_fee: Mapped[float] = mapped_column(Money, nullable=False)
    creator_net: Mapped[float] = mapped_column(Money, nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="OPEN")   # OPEN / PAID / VOID
    provider: Mapped[str] = mapped_column(String(30), nullable=False, default="manual")
    provider_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)    # the gateway's payment link id
    checkout_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    payment_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)     # the payment id / transfer reference
    paid_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    payout_id: Mapped[int | None] = mapped_column(ForeignKey("marketplace_payouts.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, index=True)


class MarketplacePayoutRecord(Base):
    """Phase X: a creator's request to be paid its available earnings, settled by the operator
    (bank/UPI transfer outside the platform; the reference is recorded here). The destination
    the creator typed is stored encrypted under the tenant's key; only a hint is kept in clear."""

    __tablename__ = "marketplace_payouts"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)   # the creator
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    amount: Mapped[float] = mapped_column(Money, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="REQUESTED")   # REQUESTED / PAID / REJECTED
    destination_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    destination_hint: Mapped[str] = mapped_column(String(40), nullable=False)
    reference: Mapped[str | None] = mapped_column(String(200), nullable=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    settled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    settled_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, index=True)


class ApiKeyRecord(Base):
    """Phase K3 (V3.11-3.12): a public API key. The secret is shown once and stored hashed."""

    __tablename__ = "api_keys"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    scopes: Mapped[str] = mapped_column(String(500), nullable=False, default="")   # comma-separated
    rate_limit_per_minute: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    expires_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class AiProviderConfigRecord(Base):
    """Phase L1: one LLM provider per tenant. The API key is entered under Settings > AI only,
    stored Fernet-encrypted (like broker credentials) and never returned by the API."""

    __tablename__ = "ai_provider_configs"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)          # anthropic / openai / rule_based
    model: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    encrypted_api_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(nullable=False, default=True)
    last_used_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow)


class AiStrategyDraftRecord(Base):
    """Phase L2: an AI-generated strategy on its way through the review gate (master prompt
    section 56, safety rule 16): DRAFT -> BACKTESTED (a saved run attached) -> APPROVED (a human
    OWNER/USER saved it as a custom strategy) or REJECTED. The raw model output is kept for
    lineage (V4 data governance)."""

    __tablename__ = "ai_strategy_drafts"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    model: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    raw_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    config_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    warnings_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    # Phase V2: the compliance validator's report (checks, fixes, user-must-accept, evidence).
    compliance_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Phase V3: which prompt template answered, the runtime context it was filled with, and the
    # deployment settings the model suggested (mapped onto the Autopilot form).
    prompt_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    context_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    deployment_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="DRAFT")   # DRAFT / FAILED / BACKTESTED / APPROVED / REJECTED
    backtest_run_id: Mapped[int | None] = mapped_column(ForeignKey("backtest_runs.id", ondelete="SET NULL"), nullable=True)
    custom_strategy_id: Mapped[int | None] = mapped_column(ForeignKey("custom_strategies.id", ondelete="SET NULL"), nullable=True)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, index=True)


class TraderProfileRecord(Base):
    """Phase AQ: what the AI Copilot remembers about one trader - the interview answers, the
    preferences learnt from the options they turned down (and why), and the options they chose -
    so the next plan starts from them instead of from scratch."""

    __tablename__ = "trader_profiles"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True)
    answers_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    preferences_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow)


class MarketSnapshotRecord(Base):
    """Phase AR: the Copilot's market memory - the market read (trend, regime, structure,
    support/resistance, bias) of a watched symbol, or a market cue (India VIX, index day change),
    captured by the worker every 15 minutes through the tenant's own broker session. Tenant-scoped:
    the data comes through the tenant's broker licence. Reference data, pruned by retention."""

    __tablename__ = "market_snapshots"
    __table_args__ = (Index("ix_market_snapshots_lookup", "tenant_id", "symbol", "captured_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False, default="SYMBOL")   # SYMBOL | CUE
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    exchange: Mapped[str] = mapped_column(String(10), nullable=False, default="NSE")
    timeframe: Mapped[str] = mapped_column(String(10), nullable=False, default="5min")
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    last_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    change_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    bias: Mapped[str | None] = mapped_column(String(10), nullable=True)
    regime: Mapped[str | None] = mapped_column(String(20), nullable=True)
    higher_regime: Mapped[str | None] = mapped_column(String(20), nullable=True)
    structure: Mapped[str | None] = mapped_column(String(12), nullable=True)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    captured_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, index=True)


class AiActionRecord(Base):
    """Phase L4: the monitoring agent's action-state machine (V4.1): the agent PROPOSES, a human
    APPROVES or REJECTS, the system EXECUTES; unanswered proposals EXPIRE. Nothing here ever
    places or closes a position without the approval row filled in."""

    __tablename__ = "ai_actions"
    # P0.8 / A5: at most one *open* (PROPOSED/APPROVED) proposal per tenant, deployment and rule - a concurrent raise from
    # two worker passes or two feed items is refused by the database, not only by the in-app check.
    __table_args__ = (
        Index("uq_ai_actions_open_rule", "tenant_id", "deployment_id", "rule", unique=True,
              postgresql_where=text("status IN ('PROPOSED', 'APPROVED')"), sqlite_where=text("status IN ('PROPOSED', 'APPROVED')")),
        # Z3 / BT2: one ENTRY proposal per signal (a redelivered webhook or a second worker pass is refused by the database).
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_ai_actions_tenant_idempotency_key"),
        # LD-7: the dashboard's proposal list (tenant, status, newest first by id).
        Index("ix_ai_actions_tenant_status_id", "tenant_id", "status", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    deployment_id: Mapped[int | None] = mapped_column(ForeignKey("strategy_deployments.id", ondelete="CASCADE"), nullable=True, index=True)
    trade_id: Mapped[int | None] = mapped_column(ForeignKey("trades.id", ondelete="SET NULL"), nullable=True)
    action: Mapped[str] = mapped_column(String(24), nullable=False)          # PAUSE_DEPLOYMENT / EXIT_POSITION / REDUCE_RISK / REVIEW_STRATEGY
    rule: Mapped[str] = mapped_column(String(40), nullable=False)            # which observation fired
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="PROPOSED", index=True)   # PROPOSED / APPROVED / EXECUTED / REJECTED / EXPIRED / FAILED
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    decision_note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    result: Mapped[str | None] = mapped_column(String(300), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, index=True)
    # PW5: a PROPOSED row hidden from the pending list until this time, then announced once more (the worker clears it
    # when it wakes). Never later than expires_at - a snooze never extends the expiry - and never consulted by an exit.
    snoozed_until: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    # PW4 (ported from the Trade bot's vision/tg.py): the Telegram message that carries this proposal's buttons, so a
    # decision taken in the app - or the proposal expiring - can take the buttons off and say what happened there too.
    telegram_chat_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    telegram_message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Z3 / BT2: the signal an ENTRY proposal was raised for ("deployment:<id>:<bar>", "tv:<alert id>", "requote:<id>");
    # NULL for the monitoring agent's own proposals.
    idempotency_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Z3 (review L7/L8): the person a proposal is for - an entry proposal's deployment creator / alert owner / sender, an
    # "Exit now?" question's position holder. Only they (or the organisation OWNER) decide it; NULL = the monitoring
    # agent's organisation-wide proposals, decided as before.
    owner_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)


class ScanThenTemplateRecord(Base):
    """N1 U4 X1 (flag `scan_then`, off by default): a scan alert rule's "Then" template. Once the rule matches a symbol, the
    level gate (Trade's level-bot rules: Daily trend first -> a Z7a zone as the area -> handover study -> a dominant
    commitment candle on higher volume) watches it on closed `confirm_tf` bars for the rest of the session; a CONFIRMED
    setup becomes an execution-core intent for `user_id` in `mode` (NOTIFY / ONE_CLICK / AUTO_PAPER, which the core turns
    into a proposal). Never an order. One template per rule."""

    __tablename__ = "scan_then_templates"
    __table_args__ = (UniqueConstraint("rule_id", name="uq_scan_then_templates_rule_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    rule_id: Mapped[int] = mapped_column(ForeignKey("alert_rules.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    mode: Mapped[str] = mapped_column(String(12), nullable=False, default="NOTIFY")
    confirm_tf: Mapped[str] = mapped_column(String(4), nullable=False, default="5m")
    gate_settings_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    last_bar_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)      # the last confirm bar evaluated
    last_status_json: Mapped[str | None] = mapped_column(Text, nullable=True)              # per symbol: the gate's code + line
    last_problem: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class ExecutionIntentRecord(Base):
    """N1 E1 (ADR-0014): one entry intent on the execution core's queue - "this setup, for this person, in this mode".
    A producer (a scan's "Then" template, X1) only writes the row; the trading worker claims it and the core's policy
    routes it: NOTIFY (a notification), PROPOSE (a Z3 entry proposal, decided by a person) or REFUSE (with why). The
    row never holds a broker or an order: in N1 nothing on this queue reaches a broker (PAPER only, ADR-0006). Personal
    (tenant + user); kept as the trail of what the core decided and why."""

    __tablename__ = "execution_intents"
    # Per person (review M1): two members' intents for the same organisation-wide setup are two rows, never one shared row.
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", "idempotency_key", name="uq_execution_intents_tenant_user_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    source: Mapped[str] = mapped_column(String(24), nullable=False)                 # scan (E1); more with review
    source_ref: Mapped[str] = mapped_column(String(120), nullable=False)            # e.g. "rule:12:event:345"
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    requested_mode: Mapped[str] = mapped_column(String(12), nullable=False)         # NOTIFY / ONE_CLICK / AUTO_PAPER / AUTO_LIVE
    route: Mapped[str | None] = mapped_column(String(10), nullable=True)            # NOTIFY / PROPOSE / PAPER / REFUSE
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="QUEUED", index=True)   # QUEUED / CLAIMED / DONE / REFUSED / FAILED / EXPIRED
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    exchange: Mapped[str] = mapped_column(String(12), nullable=False, default="NSE")
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    strategy_id: Mapped[str] = mapped_column(String(80), nullable=False)
    signal_json: Mapped[str] = mapped_column(Text, nullable=False)                  # the Signal (levels, reasons, bar time)
    evidence_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")  # e.g. the level gate's ticket (L3)
    reason: Mapped[str | None] = mapped_column(String(300), nullable=True)          # the policy's / the outcome's why
    ai_action_id: Mapped[int | None] = mapped_column(ForeignKey("ai_actions.id", ondelete="SET NULL"), nullable=True)
    notification_id: Mapped[int | None] = mapped_column(ForeignKey("notifications.id", ondelete="SET NULL"), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    claimed_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False, index=True)


class AiCandidateRecord(Base):
    """P0.8 / A3: a strategy candidate the *server* produced and validated - the strategist's rule sets with their
    in-sample / out-of-sample simulation, or the interview's pick with its evidence - held here so "adopt" and
    "deploy in PAPER" take a candidate id, never a config the browser typed. Adoption runs the compliance checklist
    and needs the human's risk acceptance, like an AI draft."""

    __tablename__ = "ai_candidates"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False)          # strategist / interview
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    strategy_id: Mapped[str | None] = mapped_column(String(100), nullable=True)   # a built-in id (interview) when config_json is empty
    config_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    metrics_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")   # the server-side simulation / evidence
    deployment_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    risk_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="OPEN", index=True)   # OPEN / ADOPTED / DEPLOYED
    adopted_strategy_id: Mapped[int | None] = mapped_column(ForeignKey("custom_strategies.id", ondelete="SET NULL"), nullable=True)
    deployment_id: Mapped[int | None] = mapped_column(ForeignKey("strategy_deployments.id", ondelete="SET NULL"), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, index=True)


class FxRateRecord(Base):
    """Phase P3: operator-maintained FX rates (base/quote -> rate). One row per pair; the
    conversion helper also uses the inverse and the INR pivot."""

    __tablename__ = "fx_rates"

    id: Mapped[int] = mapped_column(primary_key=True)
    base: Mapped[str] = mapped_column(String(4), nullable=False)
    quote: Mapped[str] = mapped_column(String(4), nullable=False)
    rate: Mapped[float] = mapped_column(Float, nullable=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="manual")
    as_of: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    __table_args__ = (UniqueConstraint("base", "quote", name="uq_fx_rates_pair"),)


class TenantKeyRecord(Base):
    """Phase N1 / section 48: one Fernet data key per tenant, stored wrapped by the master key
    (`SECRETS_ENCRYPTION_KEY`). Secrets written as `t1:<tenant_id>:<token>` decrypt only with this
    key; rotating the master re-wraps these rows and touches no credential (app/secrets_store/envelope.py)."""

    __tablename__ = "tenant_keys"

    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    wrapped_key: Mapped[str] = mapped_column(Text, nullable=False)
    key_version: Mapped[int] = mapped_column(nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    rotated_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)


class EmailVerificationRecord(Base):
    """Phase N3: a 24-hour, single-use email verification token (SHA-256 stored, raw token in
    the link). Verifying stamps `users.email_verified_at`."""

    __tablename__ = "email_verifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class UserIdentityRecord(Base):
    """M73 SL-2: a sign-in provider account linked to an AiAlgoDesk account (alembic c4e8a2f6b913). `provider` is the registry
    id ("google", "facebook"; M74 "broker:<name>"), `subject` the provider's stable account id. One provider account
    belongs to one AiAlgoDesk account, and an AiAlgoDesk account links each provider once. No provider token is stored."""

    __tablename__ = "user_identities"
    __table_args__ = (
        UniqueConstraint("provider", "subject", name="uq_user_identities_provider_subject"),
        UniqueConstraint("user_id", "provider", name="uq_user_identities_user_provider"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    email_at_link: Mapped[str | None] = mapped_column(String(320), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class PlatformControlRecord(Base):
    """Phase M / V4.13: platform-wide operator switches as key -> JSON value: `maintenance_mode`
    ({"on": bool, "message": str}), `disabled_brokers` ({"names": [..]}). Read on every entry."""

    __tablename__ = "platform_controls"

    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow)


class IncidentRecord(Base):
    """Phase M / V4.10: the incident record the DR runbook asks for - opened by the operator or
    automatically (global kill switch), closed with a root cause and the audit-log range it covers."""

    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(primary_key=True)
    severity: Mapped[str] = mapped_column(String(10), nullable=False, default="WARNING")   # WARNING / CRITICAL / EMERGENCY
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="OPEN", index=True)   # OPEN / MITIGATED / RESOLVED
    source: Mapped[str] = mapped_column(String(30), nullable=False, default="operator")   # operator / kill_switch / circuit_breaker
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True)
    started_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow)
    mitigated_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    root_cause: Mapped[str | None] = mapped_column(Text, nullable=True)
    actions_taken: Mapped[str | None] = mapped_column(Text, nullable=True)
    audit_log_from_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    audit_log_to_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    data_loss_minutes: Mapped[float | None] = mapped_column(Float, nullable=True)     # measured RPO
    downtime_minutes: Mapped[float | None] = mapped_column(Float, nullable=True)      # measured RTO
    opened_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow)


class KillSwitchRecord(Base):
    """One row per kill-switch scope key (GLOBAL; TENANT within a tenant; STRATEGY within a
    tenant+strategy_id), upserted on every engage/disengage rather than appended - the *current*
    state is what execution checks on every order, and `updated_at`/`engaged_at`/`disengaged_at`
    give enough history for "when was this last touched" without a separate event table.
    GLOBAL rows have `tenant_id=None` (platform-wide, SUPER_ADMIN only); TENANT/STRATEGY rows are
    always scoped to the caller's own tenant, `tenant_id` never accepted from the client.
    """

    __tablename__ = "kill_switches"
    __table_args__ = (UniqueConstraint("tenant_id", "scope", "strategy_id", name="uq_kill_switch_scope"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    scope: Mapped[str] = mapped_column(String(20), nullable=False)
    strategy_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    engaged: Mapped[bool] = mapped_column(nullable=False, default=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    engaged_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    engaged_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    disengaged_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow)


class AuditLogRecord(Base):
    """Security-relevant events (register, login, credential stored, broker authenticated, ...).
    Per the platform's audit-trail requirement: every credential/auth action leaves a row here.

    `prev_hash`/`hash` form a tamper-evident hash chain (master prompt Section 48) across every
    row in this table in `id` order: `hash` is a SHA-256 of this row's own fields concatenated
    with the previous row's `hash` (or `GENESIS` for the first row ever written). Altering or
    deleting any row, or inserting one out of band, breaks every subsequent row's hash - see
    `app/audit/log.py::write_audit_log`/`verify_audit_chain`, which are the only sanctioned way to
    append to or check this table; never construct/add an `AuditLogRecord` directly.
    """

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    # P0.3 / S7: RESTRICT, never SET NULL - tenant_id/user_id are inside the hash, so nulling them would break the chain.
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=True, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    event: Mapped[str] = mapped_column(String(100), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")


class AuditAnchorRecord(Base):
    """P0.3 / S7: the audit chain's head, recorded once a day by the worker (`app/audit/log.py::record_anchor`).
    A verification can start from the latest anchor instead of row 1, and anchors copied off-site let a
    rewritten prefix be detected even if every hash in the table was recomputed."""

    __tablename__ = "audit_anchors"

    id: Mapped[int] = mapped_column(primary_key=True)
    last_id: Mapped[int] = mapped_column(Integer, nullable=False)
    head_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    anchored_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)



class NotificationRecord(Base):
    """An in-app notification event (entry/exit/rejection/broker-disconnect/token-expired/
    risk-rejection/daily-loss/emergency-exit/system-failure), visible to the whole tenant like
    every other tenant-shared resource. `read_at` is a simple per-row read marker - an honest v1
    approximation; a real per-user read-state join table is future work once a tenant can have
    more than its one original user (see the Multi-Tenancy Foundation notes on this same
    limitation for GET /api/audit-logs).
    """

    __tablename__ = "notifications"
    # LD-7: the feed every page polls - one tenant's rows, newest first.
    __table_args__ = (Index("ix_notifications_tenant_created", "tenant_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    event_type: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(10), nullable=False, default="INFO")
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    related_trade_id: Mapped[int | None] = mapped_column(ForeignKey("trades.id", ondelete="SET NULL"), nullable=True)
    related_order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id", ondelete="SET NULL"), nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    # Phase BE: the monitoring-agent proposal this notification announces (approve/reject buttons on Telegram).
    ai_action_id: Mapped[int | None] = mapped_column(ForeignKey("ai_actions.id", ondelete="SET NULL"), nullable=True)
    # OI Banner O4: a structured payload for webhook receivers (versioned JSON); None for every older event type.
    metadata_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class AlertChannelRecord(Base):
    """One out-of-app delivery channel per tenant per type (Telegram chat, SMTP mailbox). The
    channel's secrets (bot token, SMTP password) live only in `encrypted_config`, decrypted in
    memory at send time, never returned by the API. `min_severity` is the floor a notification
    must reach to be queued for this channel - the default WARNING keeps routine ENTRY/EXIT chatter
    in-app only while every TOKEN_EXPIRED / SYSTEM_FAILURE / DAILY_LOSS_LIMIT reaches a human.
    """

    __tablename__ = "alert_channels"
    __table_args__ = (UniqueConstraint("tenant_id", "channel_type", name="uq_alert_channel_tenant_type"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    channel_type: Mapped[str] = mapped_column(String(20), nullable=False)
    enabled: Mapped[bool] = mapped_column(nullable=False, default=True)
    min_severity: Mapped[str] = mapped_column(String(10), nullable=False, default="WARNING")
    encrypted_config: Mapped[str] = mapped_column(Text, nullable=False)
    last_delivered_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow)


class AlertDeliveryRecord(Base):
    """Outbox row: one notification x one channel. `notify()` enqueues these; the trading worker
    drains them every cycle (app/alerts/dispatcher.py) with exponential backoff up to a fixed
    attempt count, after which the row is FAILED with the last error kept for the operator. The
    outbox is what makes delivery auditable ("was the 10:31 SYSTEM_FAILURE actually sent?") and
    what keeps a slow/broken SMTP server from ever blocking the pipeline that raised the alert.
    """

    __tablename__ = "alert_deliveries"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    notification_id: Mapped[int] = mapped_column(ForeignKey("notifications.id", ondelete="CASCADE"), nullable=False, index=True)
    channel_id: Mapped[int] = mapped_column(ForeignKey("alert_channels.id", ondelete="CASCADE"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="PENDING", index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    # S3a (ADR-0022): the Notification Service grows this outbox - priority routing, the burst group or digest bucket a
    # delivery belongs to, and a reason code next to every non-sent status.
    priority: Mapped[str | None] = mapped_column(String(10), nullable=True)
    group_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    digest_bucket: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reason_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # S3b-2: a per-user destination on the channel (a linked Telegram chat); NULL = the channel's own address.
    address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Z10-b (flag alerts_reliable_outbox): one key per delivery (notification x channel x address), unique, so a
    # duplicate cycle cannot queue the same delivery twice; sent to receivers that can dedupe (webhook / SMS
    # `Idempotency-Key`, email `Message-ID`). A worker claims a row with a lease before sending it, so two workers never
    # send the same row; a worker killed mid-send leaves a lease that expires, and the row is claimed again.
    idem_key: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True, index=True)
    lease_until: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    claimed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)


class CompanyRecord(Base):
    """Reference data about a listed company - shared, not user-private (like an instrument
    master), but every write is attributed to the user who entered it since nothing here is
    fetched automatically (no live SEBI/NSE/BSE feed is wired in - see
    app/fundamentals/providers/). `source_json` holds the SourceCitation for the profile itself.
    """

    __tablename__ = "companies"
    # A symbol is unique per scope (security LOW follow-up of #234): one shared profile (a partial unique index) and at most
    # one per organisation - an organisation's private profile never blocks or shadows the shared one for the others.
    __table_args__ = (
        UniqueConstraint("symbol", "tenant_id", name="uq_companies_symbol_tenant"),
        Index("uq_companies_symbol_shared", "symbol", unique=True, postgresql_where=text("tenant_id IS NULL"),
              sqlite_where=text("tenant_id IS NULL")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Contributed-data scope (security fix): NULL = shared reference data (provider-ingested / platform); set = entered by
    # that organisation and visible to it only (app/fundamentals/visibility.py).
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    symbol: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    bse_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    isin: Mapped[str | None] = mapped_column(String(20), nullable=True)
    sector: Mapped[str] = mapped_column(String(100), nullable=False)
    industry: Mapped[str] = mapped_column(String(100), nullable=False)
    sub_industry: Mapped[str | None] = mapped_column(String(100), nullable=True)
    market_cap: Mapped[float | None] = mapped_column(Float, nullable=True)
    cap_category: Mapped[str | None] = mapped_column(String(20), nullable=True)
    promoter_holding_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    fii_holding_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    dii_holding_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    public_holding_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    promoter_pledge_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    face_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    listing_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    headquarters: Mapped[str | None] = mapped_column(String(255), nullable=True)
    website: Mapped[str | None] = mapped_column(String(255), nullable=True)
    business_segments_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    business_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    domestic_revenue_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    international_revenue_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    cyclical: Mapped[bool | None] = mapped_column(nullable=True)
    source_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow)


class FinancialPeriodRecord(Base):
    """One reported quarter or year's raw statement figures for a company. Ratios/margins are
    always derived live by the analysis engines from these raw numbers - never stored - so
    there is exactly one place a figure can be wrong: the cited source it was entered from.
    """

    __tablename__ = "financial_periods"
    __table_args__ = (UniqueConstraint("company_id", "period_type", "period_label", "tenant_id", name="uq_company_period_tenant"),
                      # NULLs differ in a unique key: the shared periods get their own partial unique index
                      Index("uq_company_period_shared", "company_id", "period_type", "period_label", unique=True,
                            postgresql_where=text("tenant_id IS NULL"), sqlite_where=text("tenant_id IS NULL")))

    id: Mapped[int] = mapped_column(primary_key=True)
    # Contributed-data scope (security fix): NULL = shared reference data (provider-ingested / platform); set = entered by
    # that organisation and visible to it only (app/fundamentals/visibility.py).
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    period_type: Mapped[str] = mapped_column(String(10), nullable=False)
    period_label: Mapped[str] = mapped_column(String(20), nullable=False)
    period_end_date: Mapped[date] = mapped_column(Date, nullable=False)

    revenue: Mapped[float] = mapped_column(Float, nullable=False)
    cogs: Mapped[float | None] = mapped_column(Float, nullable=True)
    ebitda: Mapped[float] = mapped_column(Float, nullable=False)
    depreciation: Mapped[float | None] = mapped_column(Float, nullable=True)
    ebit: Mapped[float | None] = mapped_column(Float, nullable=True)
    interest_expense: Mapped[float | None] = mapped_column(Float, nullable=True)
    other_income: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    exceptional_items: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    tax_expense: Mapped[float | None] = mapped_column(Float, nullable=True)
    pat: Mapped[float] = mapped_column(Float, nullable=False)
    eps: Mapped[float | None] = mapped_column(Float, nullable=True)
    shares_outstanding: Mapped[float | None] = mapped_column(Float, nullable=True)

    cfo: Mapped[float | None] = mapped_column(Float, nullable=True)
    cfi: Mapped[float | None] = mapped_column(Float, nullable=True)
    cff: Mapped[float | None] = mapped_column(Float, nullable=True)
    capex: Mapped[float | None] = mapped_column(Float, nullable=True)

    total_debt: Mapped[float | None] = mapped_column(Float, nullable=True)
    cash_and_equivalents: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_assets: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_liabilities: Mapped[float | None] = mapped_column(Float, nullable=True)
    receivables: Mapped[float | None] = mapped_column(Float, nullable=True)
    inventory: Mapped[float | None] = mapped_column(Float, nullable=True)
    payables: Mapped[float | None] = mapped_column(Float, nullable=True)
    contingent_liabilities: Mapped[float | None] = mapped_column(Float, nullable=True)
    shareholders_equity: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_assets: Mapped[float | None] = mapped_column(Float, nullable=True)

    source_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class FinancialPeriodVersionRecord(Base):
    """U7 LG3 (point in time): every version of a period's reported figures, append-only - the store a screen reads
    fundamentals from as of a time. `financial_periods` keeps only the latest figures (updated in place), so it cannot
    say what was known on a past day; this table can.

    `known_from` is when the figures became public, as `app.fundamentals.pit.known_from` sets it: a period's FIRST
    version from the day after its cited publication date (09:15 IST the next day), else from when AiAlgoDesk ingested it; a
    later version (a restatement or a correction) only from when AiAlgoDesk ingested it - so a restated figure never reaches
    back to a day it was not known. Scoped like `financial_periods` (app/fundamentals/visibility.py): `tenant_id` NULL =
    the shared chain (provider-ingested), set = the chain of the organisation that entered the figures, read by it only.
    Each (period, tenant) has its own version chain; the shared chain's key is a partial unique index (NULLs differ)."""

    __tablename__ = "financial_period_versions"
    __table_args__ = (
        UniqueConstraint("company_id", "period_type", "period_label", "tenant_id", "version", name="uq_financial_period_version_tenant"),
        Index("uq_financial_period_version_shared", "company_id", "period_type", "period_label", "version", unique=True,
              postgresql_where=text("tenant_id IS NULL"), sqlite_where=text("tenant_id IS NULL")),
        Index("ix_financial_period_versions_known", "company_id", "known_from"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False)
    period_type: Mapped[str] = mapped_column(String(10), nullable=False)
    period_label: Mapped[str] = mapped_column(String(20), nullable=False)
    period_end_date: Mapped[date] = mapped_column(Date, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    figures_json: Mapped[str] = mapped_column(Text, nullable=False)
    publication_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    known_from: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    source_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class ShareholdingSnapshotRecord(Base):
    __tablename__ = "shareholding_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Contributed-data scope (security fix): NULL = shared reference data (provider-ingested / platform); set = entered by
    # that organisation and visible to it only (app/fundamentals/visibility.py).
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    promoter_pct: Mapped[float] = mapped_column(Float, nullable=False)
    promoter_pledge_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    fii_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    dii_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    public_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    source_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class CorporateActionRecord(Base):
    __tablename__ = "corporate_actions"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Contributed-data scope (security fix): NULL = shared reference data (provider-ingested / platform); set = entered by
    # that organisation and visible to it only (app/fundamentals/visibility.py).
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    action_type: Mapped[str] = mapped_column(String(50), nullable=False)
    announced_date: Mapped[date] = mapped_column(Date, nullable=False)
    headline: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected_revenue_impact: Mapped[str | None] = mapped_column(String(20), nullable=True)
    expected_margin_impact: Mapped[str | None] = mapped_column(String(20), nullable=True)
    expected_eps_impact: Mapped[str | None] = mapped_column(String(20), nullable=True)
    source_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class EarningsCalendarEventRecord(Base):
    """A scheduled company event (spec section 30) - results date, AGM, board meeting, dividend/
    bonus/split/buyback, record date, investor day, product launch, regulatory decision. Always
    user-entered (there's no live corporate-actions feed wired in), so it's exactly as reliable
    as whoever entered it - cite the source.
    """

    __tablename__ = "earnings_calendar_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Contributed-data scope (security fix): NULL = shared reference data (provider-ingested / platform); set = entered by
    # that organisation and visible to it only (app/fundamentals/visibility.py).
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    event_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class SectorMetricRecord(Base):
    """A sector-specific KPI (NIM/CASA/GNPA for banking, utilization/attrition for IT, volume
    growth for auto, US-generics mix for pharma, GRM for oil & gas, capacity utilization for
    cement, ...). Always user-entered and cited - there is no live regulatory/industry-body feed
    wired in, so SectorSpecificEngine only ever classifies numbers someone actually supplied.
    """

    __tablename__ = "sector_metrics"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Contributed-data scope (security fix): NULL = shared reference data (provider-ingested / platform); set = entered by
    # that organisation and visible to it only (app/fundamentals/visibility.py).
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    period_label: Mapped[str] = mapped_column(String(50), nullable=False)
    metric_code: Mapped[str] = mapped_column(String(50), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    source_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class QualitativeFactorRecord(Base):
    """A human-entered judgement (business-quality moat factor rating, management-quality note,
    SWOT bullet) - deliberately never computed or invented by an engine, only ever supplied and
    cited (spec sections 2, 9, 21).
    """

    __tablename__ = "qualitative_factors"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Contributed-data scope (security fix): NULL = shared reference data (provider-ingested / platform); set = entered by
    # that organisation and visible to it only (app/fundamentals/visibility.py).
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class NewsEventRecord(Base):
    """A structured, cited macro/market news entry - RBI monetary policy decisions, Union Budget
    announcements, government/regulatory policy changes, broad corporate news, global macro
    events, or sector-wide developments. Always user-entered and cited: there is no live news
    feed wired in, so this is exactly as reliable as whoever entered it and the source they cite
    - unlike the fundamentals module's optional `source`, the citation here is mandatory since
    the whole point of this table is a sourced claim, not a raw number. Shared reference data
    (like the fundamentals company/corporate-action tables), not tenant-private: a real RBI
    policy decision is a fact for every tenant, not a per-tenant judgement call.
    """

    __tablename__ = "news_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Contributed-data scope (security fix): NULL = shared reference data (provider-ingested / platform); set = entered by
    # that organisation and visible to it only (app/fundamentals/visibility.py).
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    category: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    headline: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    event_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    affected_symbols_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    sentiment: Mapped[str] = mapped_column(String(20), nullable=False)
    source_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)
    # Phase BB: where the row came from. MANUAL rows are a person's cited entry (verified by that
    # person); FEED rows come from a public feed (app/news_feed), carry the item's URL, are never
    # verified by the platform and are shown as "unverified feed". `dedupe_hash` keeps one row per
    # feed item; `classification_json` is the shared keyword classification (no tenant key used).
    origin: Mapped[str] = mapped_column(String(10), nullable=False, default="MANUAL", server_default="MANUAL", index=True)
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    dedupe_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    feed_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    published_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    classification_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class NewsClassificationRecord(Base):
    """Phase BB: one organisation's AI classification of one feed item, made with that
    organisation's own provider key and kept for it alone (tenant-scoped, unlike the shared
    keyword classification on the news row). Unique per (tenant, item) so a headline is never
    sent to the provider twice for the same organisation."""

    __tablename__ = "news_classifications"
    __table_args__ = (UniqueConstraint("tenant_id", "news_event_id", name="uq_news_classification_tenant_item"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    news_event_id: Mapped[int] = mapped_column(ForeignKey("news_events.id", ondelete="CASCADE"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    model: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    severity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    classification_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class TelegramCallbackRecord(Base):
    """Phase BE: one Telegram button = one nonce. The button carries only `p:<nonce>` (Telegram's
    64-byte callback_data limit); this row holds what it means (tenant, proposal, decision, the chat it
    was sent to), its HMAC and expiry, and whether it was used. Single use, tenant-scoped."""

    __tablename__ = "telegram_callbacks"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    action_id: Mapped[int] = mapped_column(ForeignKey("ai_actions.id", ondelete="CASCADE"), nullable=False, index=True)
    nonce: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    decision: Mapped[str] = mapped_column(String(10), nullable=False)        # approve / reject
    chat_id: Mapped[str] = mapped_column(String(64), nullable=False)
    signature: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    used_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class InstrumentRecord(Base):
    """One row of a broker's instrument master (Phase F1): every tradable contract the broker
    knows - equities, indices, futures and options - with the fields F&O routing needs (lot size,
    expiry, strike, right, underlying). Replaced wholesale per (broker, exchange) by the daily
    sync; platform-wide, not tenant-scoped (a NIFTY option is the same contract for everyone).
    `underlying` is the master's own underlying name (NIFTY, BANKNIFTY, RELIANCE); index candles
    are fetched under the index symbol (NIFTY 50), and app/instruments/master.py maps between
    the two."""

    __tablename__ = "instruments"
    __table_args__ = (
        UniqueConstraint("broker", "exchange", "instrument_key", name="uq_instrument_broker_key"),
        Index("ix_instruments_lookup", "broker", "underlying", "instrument_type", "expiry", "strike"),
        Index("ix_instruments_symbol", "broker", "exchange", "tradingsymbol"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    broker: Mapped[str] = mapped_column(String(50), nullable=False)
    exchange: Mapped[str] = mapped_column(String(20), nullable=False)
    segment: Mapped[str | None] = mapped_column(String(20), nullable=True)
    instrument_key: Mapped[str] = mapped_column(String(100), nullable=False)
    tradingsymbol: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    underlying: Mapped[str | None] = mapped_column(String(50), nullable=True)
    instrument_type: Mapped[str] = mapped_column(String(10), nullable=False)  # EQ, INDEX, FUT, CE, PE
    expiry: Mapped[date | None] = mapped_column(Date, nullable=True)
    strike: Mapped[float | None] = mapped_column(Float, nullable=True)
    lot_size: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    tick_size: Mapped[float] = mapped_column(Float, nullable=False, default=0.05)
    weekly: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    synced_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow)


class OptionChainSnapshotRecord(Base):
    """Phase W: one quoted option at one moment, sampled from the chains the worker already
    fetches for its option deployments (app/backtest/chain_recorder.py) so option backtests
    can be priced from what the market actually quoted. Sampled every few minutes for the strikes
    around the money, trimmed by retention after a bounded number of days. TM94-3: each row belongs
    to the organisation whose own broker session read it (`tenant_id`); rows from before the fix
    have no tenant and are read only by the confirmed owner (`chain_recorder.legacy_owner`)."""

    __tablename__ = "option_chain_snapshots"
    __table_args__ = (
        Index("ix_option_chain_snapshots_lookup", "underlying", "expiry", "captured_at"),
        Index("ix_option_chain_snapshots_tenant_lookup", "tenant_id", "underlying", "captured_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # TM94-3: the organisation the row belongs to; NULL = recorded platform-wide before the fix (owner-only reads).
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True)
    underlying: Mapped[str] = mapped_column(String(30), nullable=False)          # master name: NIFTY
    expiry: Mapped[date] = mapped_column(Date, nullable=False)
    captured_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, index=True)
    strike: Mapped[float] = mapped_column(Float, nullable=False)
    right: Mapped[str] = mapped_column(String(2), nullable=False)                # CE / PE
    ltp: Mapped[float] = mapped_column(Float, nullable=False)
    iv: Mapped[float | None] = mapped_column(Float, nullable=True)
    oi: Mapped[float | None] = mapped_column(Float, nullable=True)
    underlying_ltp: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(30), nullable=False, default="worker")   # worker / <broker> / upload

class AgentRunRecord(Base):
    """H-C2 (ADR-0019): one Copilot agent request - who asked (the question only as a hash; its text is in llm_calls,
    masked), the prompt version and model, the limits, and how it ended. Append-only; never deleted (like llm_calls)."""

    __tablename__ = "agent_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    question_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(80), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    limits_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    steps: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tool_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=lambda: datetime.now(timezone.utc))
    finished_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)


class AgentStepRecord(Base):
    """H-C2: one tool call inside an agent run - the arguments, a hash of the output (untrusted payloads by hash only),
    success and duration."""

    __tablename__ = "agent_steps"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    step: Mapped[int] = mapped_column(Integer, nullable=False)
    tool_name: Mapped[str] = mapped_column(String(60), nullable=False)
    arguments_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False)
    output_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    untrusted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=lambda: datetime.now(timezone.utc))


class OISnapshotRecord(Base):
    """OI Banner O2: one collector slot of one underlying's option chain (platform-wide reference data, like
    `option_chain_snapshots`). The per-strike OI lives in `strike_oi_snapshots`; every banner reading is computed from
    those rows with the reader's own settings (app/option_chain/oi_regime.py), so nothing tenant-specific is stored
    here. One row per (tenant, underlying, slot): the collector is idempotent per slot.

    TM-7 (owner, 23 Oct; RDY-6 data terms): a slot is read through ONE organisation's own broker session and belongs to
    that organisation (`tenant_id`); only that organisation reads it (app/option_chain/snapshots.py). Rows stored before
    the fix have no tenant (NULL) and are read only by the owner's organisation (HISTORY_OWNER_TENANT_ID, confirmed by
    HISTORY_OWNER_TENANT_NAME)."""

    __tablename__ = "oi_snapshots"
    __table_args__ = (
        UniqueConstraint("tenant_id", "underlying", "slot_start", name="uq_oi_snapshot_tenant_slot"),
        Index("ix_oi_snapshots_day", "underlying", "trade_date"),
        Index("ix_oi_snapshots_tenant_day", "tenant_id", "underlying", "trade_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True)
    underlying: Mapped[str] = mapped_column(String(30), nullable=False)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False)                 # the exchange's (IST) trading day
    slot_start: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    captured_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)    # when the chain was read (data time)
    expiry: Mapped[date | None] = mapped_column(Date, nullable=True)
    underlying_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    strikes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source: Mapped[str] = mapped_column(String(30), nullable=False, default="worker")
    # OC5: the near-month future's last price and open interest read in the same slot (None when the broker's quote
    # does not carry them, and for every slot stored before this column existed).
    future_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    future_oi: Mapped[float | None] = mapped_column(Float, nullable=True)


class StrikeOISnapshotRecord(Base):
    """OI Banner O2: one strike of one slot - call/put OI and premium (the inputs of every banner number)."""

    __tablename__ = "strike_oi_snapshots"
    __table_args__ = (UniqueConstraint("snapshot_id", "strike", name="uq_strike_oi_snapshot"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(ForeignKey("oi_snapshots.id", ondelete="CASCADE"), nullable=False, index=True)
    strike: Mapped[float] = mapped_column(Float, nullable=False)
    call_oi: Mapped[float | None] = mapped_column(Float, nullable=True)
    put_oi: Mapped[float | None] = mapped_column(Float, nullable=True)
    call_ltp: Mapped[float | None] = mapped_column(Float, nullable=True)
    put_ltp: Mapped[float | None] = mapped_column(Float, nullable=True)
    call_iv: Mapped[float | None] = mapped_column(Float, nullable=True)
    put_iv: Mapped[float | None] = mapped_column(Float, nullable=True)


class OIDayBaselineRecord(Base):
    """OI Banner O2: the first OI the collector saw for a strike on a trading day - the baseline of the OI-wall check
    (change in OI since the day began). Written once per (tenant, underlying, day, strike), never updated. TM-7: the
    organisation whose session read it (NULL = stored before the fix; see OISnapshotRecord)."""

    __tablename__ = "oi_day_baselines"
    __table_args__ = (UniqueConstraint("tenant_id", "underlying", "trade_date", "strike", name="uq_oi_day_baseline_tenant"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    underlying: Mapped[str] = mapped_column(String(30), nullable=False)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False)
    strike: Mapped[float] = mapped_column(Float, nullable=False)
    call_oi: Mapped[float | None] = mapped_column(Float, nullable=True)
    put_oi: Mapped[float | None] = mapped_column(Float, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)


class OIBannerSettingRecord(Base):
    """OI Banner O2: a tenant's banner settings for one underlying ("*" = the tenant's default for every underlying).
    `enabled` asks the collector to follow the underlying; `overrides` is a JSON object of OIRegimeSettings fields
    layered over the platform defaults."""

    __tablename__ = "oi_banner_settings"
    __table_args__ = (UniqueConstraint("tenant_id", "underlying", name="uq_oi_banner_setting"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    underlying: Mapped[str] = mapped_column(String(30), nullable=False)
    exchange: Mapped[str] = mapped_column(String(10), nullable=False, default="NSE")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    overrides: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=lambda: datetime.now(timezone.utc))
    snoozed_until: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)     # O4: alerts paused until


class OIBannerStateRecord(Base):
    """OI Banner O4: a tenant's banner state per slot (its own settings), kept so changes are detectable and auditable."""

    __tablename__ = "oi_banner_states"
    __table_args__ = (UniqueConstraint("tenant_id", "underlying", "slot_start", name="uq_oi_banner_state"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    underlying: Mapped[str] = mapped_column(String(30), nullable=False)
    slot_start: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    direction: Mapped[str] = mapped_column(String(10), nullable=False)
    stable_direction: Mapped[str] = mapped_column(String(10), nullable=False)
    stable_strength: Mapped[str | None] = mapped_column(String(12), nullable=True)
    pcr_band: Mapped[str | None] = mapped_column(String(16), nullable=True)
    max_pain: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_pain_ref: Mapped[float | None] = mapped_column(Float, nullable=True)       # max pain at the last move alert
    dte: Mapped[int | None] = mapped_column(Integer, nullable=True)
    wall: Mapped[str | None] = mapped_column(String(40), nullable=True)            # e.g. "CE@25000" or None
    message: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=lambda: datetime.now(timezone.utc))


class OIAlertLogRecord(Base):
    """OI Banner O4: every alert decision - sent, or held back (cooldown, quiet hours, snoozed) - with its dedupe key."""

    __tablename__ = "oi_alert_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    underlying: Mapped[str] = mapped_column(String(30), nullable=False)
    alert_type: Mapped[str] = mapped_column(String(30), nullable=False)
    old_state: Mapped[str | None] = mapped_column(String(40), nullable=True)
    new_state: Mapped[str] = mapped_column(String(40), nullable=False)
    slot_start: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False)               # SENT / COOLDOWN / QUIET / SNOOZED
    notification_id: Mapped[int | None] = mapped_column(ForeignKey("notifications.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=lambda: datetime.now(timezone.utc))


class ThesisRecord(Base):
    """Phase BD-lite: one market thesis of one symbol at one moment (direction, confidence, agreement,
    scenarios, inputs) with the *shadow* size multiplier the reduce-only overlay would have used - stored
    so the next session can score it. Nothing in execution, risk or the guardian reads this table."""

    __tablename__ = "thesis_records"
    __table_args__ = (Index("ix_thesis_records_lookup", "tenant_id", "symbol", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    day: Mapped[date] = mapped_column(Date, nullable=False, index=True)                 # IST day the thesis was made
    direction: Mapped[str] = mapped_column(String(10), nullable=False)                # BULLISH | BEARISH | NEUTRAL
    confidence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    agreement: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)      # share of factors agreeing
    shadow_multiplier: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    last_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    lang: Mapped[str] = mapped_column(String(5), nullable=False, default="en")         # AiAlgoDesk is English only
    narrative_source: Mapped[str] = mapped_column(String(10), nullable=False, default="rules")   # rules | model
    thesis_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    scored_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(10), nullable=True)            # BULL | BEAR | RANGE | UNKNOWN
    score: Mapped[float | None] = mapped_column(Float, nullable=True)                 # +1 right, -1 wrong, 0 neither
    score_detail_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class NewsFeedbackRecord(Base):
    """Phase BD-2: one member's verdict on one feed item - was it useful, noise, or classified in the
    wrong direction. Tenant-scoped (the item itself is shared); one verdict per member per item,
    re-voting replaces it. Feeds the organisation's "news trust" that scales the thesis news factor."""

    __tablename__ = "news_feedback"
    __table_args__ = (UniqueConstraint("tenant_id", "news_event_id", "user_id", name="uq_news_feedback_member_item"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    news_event_id: Mapped[int] = mapped_column(ForeignKey("news_events.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    verdict: Mapped[str] = mapped_column(String(16), nullable=False)             # useful | noise | wrong_direction
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)



class AiAcknowledgementRecord(Base):
    """P0.8-D: a versioned acceptance - the AI Copilot first-use acknowledgement (per user: the Copilot is not a
    SEBI-registered adviser, it explains rules and data, the decision is the trader's) and the organisation's
    data-sharing consent before anything goes to an external LLM provider (per tenant, by the owner). Kept for
    good (`retention.NEVER_DELETED`)."""

    __tablename__ = "ai_acknowledgements"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(24), nullable=False, index=True)     # copilot_terms / data_consent
    version: Mapped[str] = mapped_column(String(24), nullable=False)
    text_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    language: Mapped[str] = mapped_column(String(4), nullable=False, default="en")
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(300), nullable=True)
    accepted_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class ResearchStudyRecord(Base):
    """H-C3c: one strategy research study as a job - queued by the API, run by the research worker (a separate process,
    so a study's model calls and backtests never share a loop with trading or the API). Its trials live in
    `research_trials`; this row carries the request and the job state."""

    __tablename__ = "research_studies"

    id: Mapped[int] = mapped_column(primary_key=True)
    study_id: Mapped[str] = mapped_column(String(36), nullable=False, unique=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    idea: Mapped[str] = mapped_column(Text, nullable=False)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    exchange: Mapped[str] = mapped_column(String(10), nullable=False, default="NSE")
    timeframe: Mapped[str] = mapped_column(String(10), nullable=False)
    days: Mapped[int] = mapped_column(Integer, nullable=False)
    max_drafts: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="queued", index=True)   # queued / running / done / failed / interrupted
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    data_source: Mapped[str | None] = mapped_column(String(60), nullable=True)
    usage_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=lambda: datetime.now(timezone.utc))
    started_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)


class ResearchTrialRecord(Base):
    """H-C3 (ADR-0019/0020): one trial of a strategy research study - the DSL tried, the in-sample window, its metrics and
    its daily returns. Append-only and never deleted: the study report deflates the chosen result by EVERY trial tried,
    so dropping a trial would make the search look better than it was."""

    __tablename__ = "research_trials"
    __table_args__ = (UniqueConstraint("study_id", "seq", name="uq_research_trials_study_seq"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    study_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    dsl_json: Mapped[str] = mapped_column(Text, nullable=False)
    dsl_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    exchange: Mapped[str] = mapped_column(String(10), nullable=False, default="NSE")
    timeframe: Mapped[str] = mapped_column(String(10), nullable=False)
    data_from: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    data_to: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False)                 # ok / invalid / error; oos = the study's check
    reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    metrics_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    returns_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")   # daily returns over the window
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class LlmCallRecord(Base):
    """P0.8-D: every LLM input and output - the system prompt, the user text, the answer (or the error), with hashes,
    the prompt version, provider, model, tokens, cost, tenant, user and feature. Append-only and never deleted
    (`retention.NEVER_DELETED`), so an answer a trader acted on can be audited years later."""

    __tablename__ = "llm_calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    feature: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    model: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    prompt_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    system_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    user_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    response_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    system_text: Mapped[str] = mapped_column(Text, nullable=False)
    user_text: Mapped[str] = mapped_column(Text, nullable=False)
    response_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(300), nullable=False, default="ok")     # ok / error: <reason>
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False, index=True)
    # BYOK-V1: True when the call ran on the user's own provider key (the user pays the provider, not the plan budget);
    # `app.ai.byok.byok_spend` sums these per user against the user's caps.
    billed_to_user_key: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())


class UserAiKeyRecord(Base):
    """BYOK-V1 (docs/BYOK.md): one user's own AI provider API key, one row per (user, provider). The key is encrypted with
    the tenant's data key (purpose `byok_ai_key`) and the sealed plaintext also carries the tenant, the user and the
    provider, so a ciphertext copied to another user's or organisation's row refuses to open. Only `key_hint` (first 4
    and last 4 characters) is ever shown; the key itself is never returned, logged or audited."""

    __tablename__ = "user_ai_keys"
    __table_args__ = (UniqueConstraint("user_id", "provider", name="uq_user_ai_keys_user_provider"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)               # anthropic / openai / gemini
    encrypted_key: Mapped[str] = mapped_column(Text, nullable=False)
    key_hint: Mapped[str] = mapped_column(String(16), nullable=False)
    model: Mapped[str] = mapped_column(String(80), nullable=False, default="")       # "" = the configured default
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow, nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    last_tested_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    last_test_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_test_error: Mapped[str | None] = mapped_column(String(200), nullable=True)   # sanitised, never the key


class UserNomineeRecord(Base):
    """P3-4-B10 (DPDP s.14, privacy notice): the one person a user names to use their rights if they die or cannot act.
    One row per user. The contact is personal data of a third person: it is exported, erased with the user and never logged."""

    __tablename__ = "user_nominees"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    relationship_to_user: Mapped[str] = mapped_column(String(60), nullable=False)
    email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow, nullable=False)


class UserVisionPrefsRecord(Base):
    """BYOK-V1: one user's "Vision chart review" settings - on/off, the provider their charts go to, daily and monthly
    spend caps in USD (hard stop), which charts to audit and where reports go. Vision only comments (ADR-0006)."""

    __tablename__ = "user_vision_prefs"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    provider: Mapped[str | None] = mapped_column(String(20), nullable=True)          # None = the first provider with a key
    daily_cap_usd: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    monthly_cap_usd: Mapped[float] = mapped_column(Float, nullable=False, default=10.0)
    audit_proposals: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    audit_scan_alerts: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    audit_daily_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    # BOT-VISION V6: R4 the watchman on his bots' open trades (each new closed bar), R5 a review of each closed bot trade.
    audit_bot_watch: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    audit_bot_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    channel_telegram: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    channel_in_app: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow, nullable=False)


class VisionReportRecord(Base):
    """BYOK-V2 (docs/BYOK.md): one user's Vision report on one proposal, made with THAT user's own key and shown to that
    user only. Queued as `pending` when the proposal is raised (never blocking it), audited later by the worker:
    `ok` (report written), `skipped` (no call made: vision off, no key, a cap, no chart data, proposal already decided)
    or `failed` (the provider call failed; `reason` is sanitised and never contains the key). The chart image is not
    stored - only its SHA-256. The report only comments: nothing here approves, rejects or changes anything.

    BYOK-V3: the subject is a kind - `proposal` (V2, `ai_action_id`), `scan_alert` (one screen-alert notification of a
    rule this user created: `notification_id`, `alert_rule_id`, the matched symbol) or `daily_review` (one symbol of this
    user's own after-close review, `subject_date` in IST). `subject_key` ("proposal:<id>", "scan:<notification id>",
    "daily:<date>:<EXCHANGE>:<SYMBOL>") is unique per user, so a subject is never audited twice for the same user."""

    __tablename__ = "vision_reports"
    __table_args__ = (UniqueConstraint("user_id", "ai_action_id", name="uq_vision_reports_user_action"),
                      UniqueConstraint("user_id", "subject_key", name="uq_vision_reports_user_subject"))

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    ai_action_id: Mapped[int | None] = mapped_column(ForeignKey("ai_actions.id", ondelete="CASCADE"), nullable=True, index=True)
    subject_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="proposal", server_default="proposal", index=True)
    subject_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    notification_id: Mapped[int | None] = mapped_column(ForeignKey("notifications.id", ondelete="SET NULL"), nullable=True, index=True)
    alert_rule_id: Mapped[int | None] = mapped_column(ForeignKey("alert_rules.id", ondelete="SET NULL"), nullable=True)
    symbol: Mapped[str | None] = mapped_column(String(50), nullable=True)
    exchange: Mapped[str | None] = mapped_column(String(10), nullable=True)
    timeframe: Mapped[str | None] = mapped_column(String(10), nullable=True)
    subject_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending", index=True)   # pending/running/ok/skipped/failed
    provider: Mapped[str | None] = mapped_column(String(20), nullable=True)
    model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)            # why skipped / failed (sanitised)
    report_text: Mapped[str | None] = mapped_column(Text, nullable=True)              # <= 12 lines, numbers from the engine
    image_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)       # the chart sent; the image is not kept
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    telegram_status: Mapped[str] = mapped_column(String(10), nullable=False, default="none", server_default="none")   # none/sent/failed
    telegram_error: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)


class BotVisionReadingRecord(Base):
    """BOT-VISION T6 / T7 / R6 (owner 2 Dec, docs/plans/BOT-VISION-PLAN.md): one AI reading of one of his bots' charts,
    kept so the AI's work can be judged and learned from. The market judges it on later closed bars (`outcome`: open ->
    right / wrong / undecided: the alternate's cancel swing crossed first = right, the primary's = wrong); he may judge it
    too (`feedback` agree / disagree, his overrides the market's in the scorecard); a wrong reading gets its own lesson
    (`lesson_state` trial -> live only by his tap, removed by his tap). His own rows only; nothing here orders anything."""

    __tablename__ = "bot_vision_readings"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    report_id: Mapped[int | None] = mapped_column(ForeignKey("vision_reports.id", ondelete="SET NULL"), nullable=True, unique=True)
    deployment_id: Mapped[int | None] = mapped_column(ForeignKey("strategy_deployments.id", ondelete="SET NULL"), nullable=True, index=True)
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    exchange: Mapped[str] = mapped_column(String(10), nullable=False, default="NSE")
    timeframe: Mapped[str] = mapped_column(String(10), nullable=False)
    bar_t: Mapped[str | None] = mapped_column(String(40), nullable=True)               # the last closed bar the AI read
    trend: Mapped[str | None] = mapped_column(String(10), nullable=True)
    pattern: Mapped[str | None] = mapped_column(String(120), nullable=True)
    compare: Mapped[str | None] = mapped_column(String(10), nullable=True)              # agree / partly / disagree
    primary_cancel: Mapped[float | None] = mapped_column(Float, nullable=True)
    primary_kind: Mapped[str | None] = mapped_column(String(4), nullable=True)          # high / low (the swing's kind)
    alternate_cancel: Mapped[float | None] = mapped_column(Float, nullable=True)
    alternate_kind: Mapped[str | None] = mapped_column(String(4), nullable=True)
    reading_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    outcome: Mapped[str] = mapped_column(String(10), nullable=False, default="open", server_default="open", index=True)
    judged_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    feedback: Mapped[str | None] = mapped_column(String(10), nullable=True)
    feedback_note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    lesson: Mapped[str | None] = mapped_column(String(300), nullable=True)
    lesson_state: Mapped[str] = mapped_column(String(8), nullable=False, default="none", server_default="none")
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class ChartAnalysisRecord(Base):
    """Analyze a chart (docs/design/CHART_ANALYZE.md, flag `chart_analyze`): one chart image a user uploaded or linked,
    and its analysis. Owned by one user of one organisation; nobody else reads it. The image is stored privately on the
    host's data volume: `image_path` is relative to the private store and built from server-generated ids only, and the
    original bytes are never kept (only a re-encoded PNG without metadata). `status`: ready (stored, not analysed),
    running, done, failed, deleted. A deleted or expired row keeps only its counters (created_at, mode, cost) so the
    plan's daily / monthly limits cannot be reset by deleting; its file and result are gone."""

    __tablename__ = "chart_analyses"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    mode: Mapped[str] = mapped_column(String(16), nullable=False, default="image_only", server_default="image_only")
    source: Mapped[str] = mapped_column(String(10), nullable=False, default="upload", server_default="upload")   # upload / link
    source_host: Mapped[str | None] = mapped_column(String(255), nullable=True)               # a link's host only, never the URL
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="ready", server_default="ready", index=True)
    image_path: Mapped[str | None] = mapped_column(String(200), nullable=True)
    image_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    image_width: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    image_height: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    image_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    provider: Mapped[str | None] = mapped_column(String(20), nullable=True)
    model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    engine_version: Mapped[str | None] = mapped_column(String(80), nullable=True)
    billed_to_user_key: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False, index=True)
    started_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)       # when the running analysis was claimed
    analysed_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)


class PaperSubAccountRecord(Base):
    """M45 MA-3 (docs/design/M45_MULTI_ACCOUNT.md, MB-7): a simulated PAPER account of one user, so multi-account
    routing behaves the same on PAPER as it will on LIVE. Kept apart from `broker_accounts` on purpose: a simulated row
    must never become a candidate of LIVE routing (Phase T). Capital is the user's own setting; role / group / sizing
    as on the registry (MB-1 / MB-2). Child PAPER trades carry `trades.paper_sub_account_id`."""

    __tablename__ = "paper_sub_accounts"
    __table_args__ = (UniqueConstraint("user_id", "label", name="uq_paper_sub_account_label"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(50), nullable=False)
    capital: Mapped[float] = mapped_column(Money, nullable=False)
    role: Mapped[str | None] = mapped_column(String(10), nullable=True)
    group_name: Mapped[str | None] = mapped_column(String(50), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    # M68 PR-2 (TS1-024): the account's own sizing only when the user set it; NULL = Not set - his Trade settings >
    # Position size > Extra paper accounts, else the account is skipped with "Needs your setting" (never MULTIPLIER x 1).
    sizing_mode: Mapped[str | None] = mapped_column(String(12), nullable=True)
    sizing_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class PaperAccountRecord(Base):
    """Z3-b / BT3 (beta spec, Phase 0): one PAPER account per **user** (not per organisation): the starting capital the
    balance and the progression ladder are measured from, and the PAPER-scope pause (Telegram /pause, /resume) that
    stops that user's new PAPER entries and entry proposals - exits never (ADR-0004). Balance and P&L are not stored:
    they are summed from the user's own PAPER trades (`trades.user_id`), so the account can never drift from them."""

    __tablename__ = "paper_accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True)
    # M68 PR-7 (TS1-064): the user's own starting capital; NULL = Not set (a new account no longer starts from a value AiAlgoDesk
    # chose - the first paper order asks for it). `capital_saved`: he chose this value himself (the TS-6 saved marker); an
    # account made by an earlier release keeps its stored capital with the marker off, so its balances stay as they were.
    starting_capital: Mapped[float | None] = mapped_column(Money, nullable=True)
    capital_saved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    paused: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    paused_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    paused_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    # Z5 / P1-d: the user's own risk-by-default settings (risk per trade, daily loss limit, trades per day, minimum
    # reward:risk) as JSON, with `_set` listing the keys he set himself; NULL or a key not set = off (TT-12,
    # app/risk_engine/by_default.py).
    risk_settings_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Z5 / P1-d: the entries-per-day slots taken on `entries_day` (IST), updated atomically per entry (by_default.reserve_entry).
    entries_day: Mapped[date | None] = mapped_column(Date, nullable=True)
    entries_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow, nullable=False)


class ExperienceOptOutRecord(Base):
    """N2-2 (P1 spec 1.4, flag `experience_levels`): a user's explicit opt-out of one experience gate (naked short options,
    futures) for one IST day, with the reason they typed. Logged (audit) and counted on the level card; it lets that
    user's own entries of that kind through until the day ends. Personal: tenant + user; exits never consult it."""

    __tablename__ = "experience_opt_outs"
    __table_args__ = (UniqueConstraint("user_id", "gate", "day", name="uq_experience_opt_outs_user_gate_day"),
                      Index("ix_experience_opt_outs_user_day", "user_id", "day"))

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    gate: Mapped[str] = mapped_column(String(32), nullable=False)
    level: Mapped[str] = mapped_column(String(16), nullable=False)     # the user's level when they opted out
    reason: Mapped[str] = mapped_column(String(300), nullable=False)
    day: Mapped[date] = mapped_column(Date, nullable=False)              # IST day it covers
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class TradePlanRecord(Base):
    """Z5 / P1-d (P1 spec 1.2): the plan behind a PAPER ticket - setup, direction, entry / stop / target, reward:risk,
    time stop, invalidation note and the pre-trade checklist - with the sizing it was checked against (the user's risk
    cap, the quantity, a deliberate override and its reason) and the cost line. Stored with the order and the position it
    produced (or the reasons it was refused), so the plan can be compared with what happened. Personal: tenant + user."""

    __tablename__ = "trade_plans"
    __table_args__ = (Index("ix_trade_plans_user_created", "user_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="PAPER")
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    direction: Mapped[str] = mapped_column(String(10), nullable=False)
    setup: Mapped[str] = mapped_column(String(30), nullable=False)
    entry: Mapped[float] = mapped_column(Price, nullable=False)
    stop_loss: Mapped[float] = mapped_column(Price, nullable=False)
    target: Mapped[float] = mapped_column(Price, nullable=False)
    reward_risk: Mapped[float | None] = mapped_column(Float, nullable=True)
    time_stop: Mapped[str | None] = mapped_column(String(10), nullable=True)          # "HH:MM" IST
    invalidation: Mapped[str | None] = mapped_column(String(300), nullable=True)
    checklist_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    checklist_complete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    risk_amount: Mapped[float] = mapped_column(Money, nullable=False)
    risk_cap: Mapped[float | None] = mapped_column(Money, nullable=True)       # DEF-0: None = no cap set
    override: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    override_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    costs_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="PENDING")     # PENDING | PLACED | PROPOSED | REFUSED | FAILED
    reasons_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    # Under approval-only mode the ticket raises an ENTRY proposal; Approve places the PAPER order (Z3-a).
    proposal_id: Mapped[int | None] = mapped_column(ForeignKey("ai_actions.id", ondelete="SET NULL"), nullable=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id", ondelete="SET NULL"), nullable=True)
    trade_id: Mapped[int | None] = mapped_column(ForeignKey("trades.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class RiskLockoutRecord(Base):
    """Z5 / P1-d (P1 spec 1.1): a user's daily loss lockout - recorded the first time their PAPER net P&L of the IST day
    reaches the limit, and kept for the rest of that day even if the P&L recovers. It stops new PAPER entries and entry
    proposals of that user only; exits are never locked (ADR-0004). One row per user, mode, day and kind."""

    __tablename__ = "risk_lockouts"
    __table_args__ = (UniqueConstraint("user_id", "mode", "trading_day", "kind", name="uq_risk_lockouts_user_day_kind"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="PAPER")
    trading_day: Mapped[date] = mapped_column(Date, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="DAILY_LOSS")
    pnl: Mapped[float] = mapped_column(Money, nullable=False)
    limit_amount: Mapped[float] = mapped_column(Money, nullable=False)
    reason: Mapped[str] = mapped_column(String(300), nullable=False)
    locked_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


# --- Part B1: market data lake (ADR-0013). Every row carries `ingested_at` (when the platform learned it) and, where a
# source can correct itself, a `version`: a query "as of T" sees only rows ingested at or before T and, per key, the
# highest such version. Times are bar END / event time in UTC. On TimescaleDB the four time-series tables become
# hypertables (migration b1c2d3e4f5a6, only when the extension is available); on plain Postgres/SQLite they are tables.

class MdCandleRecord(Base):
    __tablename__ = "md_candles"

    instrument_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    timeframe: Mapped[str] = mapped_column(String(8), primary_key=True)
    ts: Mapped[datetime] = mapped_column(_TZ_DATETIME, primary_key=True)          # bar END (realism C1)
    source: Mapped[str] = mapped_column(String(30), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    open: Mapped[float] = mapped_column(Price, nullable=False)
    high: Mapped[float] = mapped_column(Price, nullable=False)
    low: Mapped[float] = mapped_column(Price, nullable=False)
    close: Mapped[float] = mapped_column(Price, nullable=False)
    volume: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    oi: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    ingested_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class MdTickRecord(Base):
    __tablename__ = "md_ticks"

    instrument_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    ts: Mapped[datetime] = mapped_column(_TZ_DATETIME, primary_key=True)
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, default=0)       # order within the same timestamp
    source: Mapped[str] = mapped_column(String(30), primary_key=True)
    ltp: Mapped[float] = mapped_column(Price, nullable=False)
    volume: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    oi: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    ingested_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class MdOptionChainRecord(Base):
    __tablename__ = "md_option_chain_snapshots"

    underlying: Mapped[str] = mapped_column(String(40), primary_key=True)
    expiry: Mapped[date] = mapped_column(Date, primary_key=True)
    strike: Mapped[float] = mapped_column(Price, primary_key=True)
    option_type: Mapped[str] = mapped_column(String(2), primary_key=True)          # CE / PE
    ts: Mapped[datetime] = mapped_column(_TZ_DATETIME, primary_key=True)
    source: Mapped[str] = mapped_column(String(30), primary_key=True)
    ltp: Mapped[float | None] = mapped_column(Price, nullable=True)
    oi: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    volume: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    iv: Mapped[float | None] = mapped_column(Float, nullable=True)
    ingested_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class MdPositionLimitRecord(Base):
    """Market-wide position limit and open interest per underlying per day (NSE F&O) - the data D7 (FutEq / MWPL) needs."""

    __tablename__ = "md_position_limits"

    underlying: Mapped[str] = mapped_column(String(40), primary_key=True)
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    source: Mapped[str] = mapped_column(String(30), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    mwpl: Mapped[int] = mapped_column(BigInteger, nullable=False)
    open_interest: Mapped[int] = mapped_column(BigInteger, nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class InstrumentMasterVersionRecord(Base):
    """An instrument's contract terms over time (lot size, tick size, ...): valid from `valid_from` until the next version."""

    __tablename__ = "instrument_master_versions"
    __table_args__ = (UniqueConstraint("instrument_key", "valid_from", "source", name="uq_instrument_master_version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    instrument_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    exchange: Mapped[str] = mapped_column(String(20), nullable=False)
    tradingsymbol: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(12), nullable=False)                  # EQ / FUT / CE / PE / INDEX ...
    lot_size: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    tick_size: Mapped[float] = mapped_column(Price, nullable=False)
    expiry: Mapped[date | None] = mapped_column(Date, nullable=True)
    strike: Mapped[float | None] = mapped_column(Price, nullable=True)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    source: Mapped[str] = mapped_column(String(30), nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class MdCorporateActionRecord(Base):
    """Market-data lake (not the fundamentals `corporate_actions` announcements table): splits, bonuses and dividends with their ex-date; `ratio_new / ratio_old` is the share multiplier (1:2 split -> 2/1)."""

    __tablename__ = "md_corporate_actions"
    __table_args__ = (UniqueConstraint("symbol", "exchange", "ex_date", "action", "version", name="uq_md_corporate_action_version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    exchange: Mapped[str] = mapped_column(String(20), nullable=False)
    ex_date: Mapped[date] = mapped_column(Date, nullable=False)
    action: Mapped[str] = mapped_column(String(12), nullable=False)                # SPLIT / BONUS / DIVIDEND
    ratio_new: Mapped[float | None] = mapped_column(Float, nullable=True)
    ratio_old: Mapped[float | None] = mapped_column(Float, nullable=True)
    amount: Mapped[float | None] = mapped_column(Money, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    source: Mapped[str] = mapped_column(String(30), nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class DataQualityEventRecord(Base):
    """One detected problem in the lake (gap / spike / duplicate / late / mismatch) - B3 writes these, nothing deletes them."""

    __tablename__ = "data_quality_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    instrument_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    timeframe: Mapped[str | None] = mapped_column(String(8), nullable=True)
    ts: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    source: Mapped[str] = mapped_column(String(30), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    detected_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    # HB0: NULL = an event about the shared lake (everyone may count it); set = an event about a tenant's private store
    # (md_tenant_candles) - only that tenant sees it, like the bars themselves.
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)


class MdTenantCandleRecord(Base):
    """HB0: a tenant-PRIVATE candle store (the owner's licensed 1-minute history). Same shape and as-of/version rules as
    `md_candles`, plus `tenant_id` in the key. Kept as a separate table on purpose: no shared read path (history API's
    shared store, quality scans, backtests) ever queries it, so a missing filter can never leak licensed bars; the only
    reader is `app.market_lake.tenant_store`, which requires a tenant id."""

    __tablename__ = "md_tenant_candles"

    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    instrument_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    timeframe: Mapped[str] = mapped_column(String(8), primary_key=True)
    ts: Mapped[datetime] = mapped_column(_TZ_DATETIME, primary_key=True)          # bar END, UTC
    source: Mapped[str] = mapped_column(String(30), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    open: Mapped[float] = mapped_column(Price, nullable=False)
    high: Mapped[float] = mapped_column(Price, nullable=False)
    low: Mapped[float] = mapped_column(Price, nullable=False)
    close: Mapped[float] = mapped_column(Price, nullable=False)
    # M71 PL-7: NULL = the source had no volume for this bar (a seeded file without a volume column, F&O volume withheld
    # while its unit is unsettled) - missing stays missing, never 0. Every other writer stores the broker's number.
    volume: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    oi: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    ingested_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class MdTenantChainSnapshotRecord(Base):
    """TM 9.4: one recorded option chain (one underlying, one expiry, one slot) in the tenant-PRIVATE chain history.

    TM-7 (owner, 23 Oct): read only through the owner's own broker session and readable only by the owner's tenant - a
    separate table that no shared read path touches; the only reader is `app.market_lake.chain_store`, which requires a
    tenant id. `payload` is the whole chain, every strike (LTP, bid, ask, volume, OI, OI change, IV and the broker's
    Greeks per side), as zlib-compressed JSON (`codec`). `source` names the session's holder (`broker:<name>:u<id>`,
    HB2's rule): within the tenant only that user reads the rows (BT1b)."""

    __tablename__ = "md_tenant_chain_snapshots"
    __table_args__ = (
        UniqueConstraint("tenant_id", "underlying", "expiry", "slot_start", name="uq_md_tenant_chain_slot"),
        Index("ix_md_tenant_chain_day", "tenant_id", "underlying", "trade_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    underlying: Mapped[str] = mapped_column(String(30), nullable=False)
    expiry: Mapped[date] = mapped_column(Date, nullable=False)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False)                 # the exchange's (IST) trading day
    slot_start: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    captured_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)    # when the chain was read (data time)
    spot: Mapped[float | None] = mapped_column(Float, nullable=True)
    strikes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    codec: Mapped[str] = mapped_column(String(20), nullable=False)
    raw_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)    # the JSON before compression
    payload: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class HistoryImportFileRecord(Base):
    """HB0: one object of the R2 history store and what the importer did with it - the resume point (a file is skipped
    once `done` with the same sha256) and the progress source for the HB4 admin page (per dataset / symbol: done,
    pending, refused, last error). Status: pending | running | done | refused | failed."""

    __tablename__ = "history_import_files"
    __table_args__ = (Index("ix_history_import_files_dataset_symbol", "dataset", "exchange", "symbol"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    object_key: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    manifest_key: Mapped[str] = mapped_column(String(512), nullable=False)
    dataset: Mapped[str] = mapped_column(String(8), nullable=False)               # daily | m1
    exchange: Mapped[str] = mapped_column(String(20), nullable=False)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    period: Mapped[str] = mapped_column(String(7), nullable=False)                # yyyy (daily) | yyyy-mm (m1)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True)  # m1 only
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending", index=True)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)               # as listed in the manifest
    etag: Mapped[str | None] = mapped_column(String(128), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    rows_expected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_read: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rows_in_lake: Mapped[int | None] = mapped_column(Integer, nullable=True)
    inserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    corrected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    quality_events: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    quality_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    isin: Mapped[str | None] = mapped_column(String(12), nullable=True)
    first_ts: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    last_ts: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    imported_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow, nullable=False)


# --- Z7a-2: market zones (demand / supply, order blocks, S/R, gaps) with lifecycle and level memory ------------------------
class MarketZoneSettingRecord(Base):
    """Z7a-2: a tenant's market-zone settings for one instrument ("*" = the tenant's default for every instrument), the
    OI banner pattern. `enabled` asks the nightly zone job to follow the instrument; `overrides` is a JSON object of
    ZoneSettings fields layered over the platform defaults (zones/store.py PLATFORM_DEFAULTS + MARKET_ZONES_DEFAULTS)."""

    __tablename__ = "market_zone_settings"
    __table_args__ = (UniqueConstraint("tenant_id", "instrument_key", name="uq_market_zone_setting"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    instrument_key: Mapped[str] = mapped_column(String(64), nullable=False)                    # lake key "NSE:BANKNIFTY" or "*"
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    overrides: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=lambda: datetime.now(timezone.utc))


class MarketZoneRunRecord(Base):
    """Z7a-2: one stored snapshot of an instrument's zones, computed from the shared lake bars that closed by `as_of`
    (never later bars, never a tenant's private data). scope "platform" = the default settings (shared by every tenant
    without overrides); "tenant:<id>" = that tenant's own settings (`settings_hash` tells them apart). Append-only: the
    zones as of T are the run with the latest as_of <= T."""

    __tablename__ = "market_zone_runs"
    __table_args__ = (UniqueConstraint("scope", "instrument_key", "as_of", name="uq_market_zone_run"),)   # also the as-of lookup index

    id: Mapped[int] = mapped_column(primary_key=True)
    scope: Mapped[str] = mapped_column(String(24), nullable=False)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    instrument_key: Mapped[str] = mapped_column(String(64), nullable=False)
    as_of: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)                      # close of the last bar used
    computed_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow)
    settings_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    bars: Mapped[str] = mapped_column(Text, nullable=False, default="{}")                       # JSON {timeframe: bars read}
    zone_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    previous_run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)                 # the run level memory merged with
    source_last_ts: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)        # newest bar END it read
    source_ingested_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)    # newest ingest it read


class BreakoutFitnessRunRecord(Base):
    """U6 BK5: one template's screen fitness as of a date - forward returns and failed-break rates of its historical
    signals on the SHARED lake's daily bars (md_candles; never a tenant's or a user's own data), aggregated over the
    configured universe. Reference data like the market zones: no tenant column, the same rows for every organisation.
    Append-only per (template, universe, as_of); the latest as_of is the one shown."""

    __tablename__ = "breakout_fitness_runs"
    __table_args__ = (UniqueConstraint("template_id", "universe", "as_of", name="uq_breakout_fitness_run"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[str] = mapped_column(String(64), nullable=False)
    universe: Mapped[str] = mapped_column(String(32), nullable=False)
    as_of: Mapped[date] = mapped_column(Date, nullable=False)                                   # the IST date of the run
    signal_tf: Mapped[str] = mapped_column(String(8), nullable=False)
    params_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    symbols: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    signals: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stats: Mapped[str] = mapped_column(Text, nullable=False, default="{}")                       # JSON (fitness.aggregate)
    computed_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow)


class MarketZoneRecord(Base):
    """Z7a-2: one zone of a stored snapshot - its bounds, role by price, AiAlgoDesk lifecycle state (fresh / tested / flipped /
    invalidated) and counters, and the tracker the next run continues from (JSON)."""

    __tablename__ = "market_zones"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("market_zone_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    zone_key: Mapped[str] = mapped_column(String(200), nullable=False)
    zone_type: Mapped[str] = mapped_column(String(40), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    zone_low: Mapped[float] = mapped_column(Float, nullable=False)
    zone_high: Mapped[float] = mapped_column(Float, nullable=False)
    strength: Mapped[float | None] = mapped_column(Float, nullable=True)
    role: Mapped[str | None] = mapped_column(String(20), nullable=True)                        # RESISTANCE_SUPPLY / SUPPORT_DEMAND
    origin_role: Mapped[str] = mapped_column(String(12), nullable=False)                       # SUPPORT / RESISTANCE
    state: Mapped[str] = mapped_column(String(12), nullable=False)
    formed_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    first_touch_event: Mapped[str | None] = mapped_column(String(12), nullable=True)          # Trade's FILLED moment (parity)
    first_touch_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    touches: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    flips: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_event: Mapped[str | None] = mapped_column(String(20), nullable=True)
    last_event_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    structure_level: Mapped[float | None] = mapped_column(Float, nullable=True)
    invalidated_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    remembered: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    tracker: Mapped[str] = mapped_column(Text, nullable=False, default="{}")


class HistoryBackfillFileRecord(Base):
    """HB1: one NSE daily file - a segment (`cm` cash bhavcopy, `fo` F&O bhavcopy, `index` all-indices closes) for one
    trade date - and what the backfill did with it. The resume point (a `done` day is never fetched again) and the
    progress source of the admin page. Status: pending | running | done | no_file (the archive has no file: a holiday,
    a weekend, or not published yet) | blocked (the archive refused after its retries - upload the file by hand) |
    refused (the file failed a check; nothing written) | failed (unexpected error; retried on the next run)."""

    __tablename__ = "history_backfill_files"
    __table_args__ = (UniqueConstraint("segment", "trade_date", name="uq_history_backfill_file"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    segment: Mapped[str] = mapped_column(String(8), nullable=False)                # cm | fo | index
    trade_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending", index=True)
    origin: Mapped[str | None] = mapped_column(String(16), nullable=True)          # nse_archives | local_dir | upload
    file_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    url: Mapped[str | None] = mapped_column(String(400), nullable=True)
    file_format: Mapped[str | None] = mapped_column(String(16), nullable=True)     # cm_legacy | cm_udiff | cm_full | fo_legacy | ...
    # What the bars' volume counts: shares (cash), contracts (legacy F&O), unconfirmed (UDiFF F&O TtlTradgVol),
    # withheld (F&O volume stored as 0 until the unit is settled), none (indices).
    volume_unit: Mapped[str | None] = mapped_column(String(16), nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)          # of the bytes as received (zip or csv)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rows_read: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rows_loaded: Mapped[int | None] = mapped_column(Integer, nullable=True)
    inserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    corrected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    quality_events: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    done_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow, nullable=False)


class MdIsinSymbolRecord(Base):
    """HB1: which symbol an ISIN traded under, as OBSERVED in the exchange's own daily cash files - one row per
    contiguous run (first and last trade date seen), so a rename and back (X -> Y -> X) is two X runs. Survivorship-free
    by construction - a delisted or suspended name keeps its rows - and the join that stitches one company's daily
    history across symbol changes and ISIN changes (`app.market_lake.by_isin`). Kept apart from U1's `symbol_history`
    (derived from the exchange's symbol-change file) so neither rewrites the other."""

    __tablename__ = "md_isin_symbols"
    __table_args__ = (UniqueConstraint("exchange", "isin", "symbol", "first_date", name="uq_md_isin_symbol_run"),
                      Index("ix_md_isin_symbols_symbol", "exchange", "symbol"))

    id: Mapped[int] = mapped_column(primary_key=True)
    exchange: Mapped[str] = mapped_column(String(20), nullable=False, default="NSE")
    isin: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    series: Mapped[str] = mapped_column(String(4), nullable=False)               # the series of the latest row seen
    first_date: Mapped[date] = mapped_column(Date, nullable=False)
    last_date: Mapped[date] = mapped_column(Date, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow, nullable=False)


class MdDeliveryDailyRecord(Base):
    """INV-A item 1 (owner 12 Dec): per NSE cash instrument and trade date, the number of trades, the deliverable
    quantity and the delivery % from the exchange's full bhavcopy (sec_bhavdata_full). Shared, like the daily bars;
    one row per (instrument_key, trade_date); a re-load of the day replaces that day's rows."""

    __tablename__ = "md_delivery_daily"
    __table_args__ = (UniqueConstraint("instrument_key", "trade_date", name="uq_md_delivery_daily"),
                      Index("ix_md_delivery_daily_date", "trade_date"))

    id: Mapped[int] = mapped_column(primary_key=True)
    instrument_key: Mapped[str] = mapped_column(String(64), nullable=False)     # NSE:<SYMBOL>, as the daily bars
    series: Mapped[str] = mapped_column(String(4), nullable=False)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False)
    traded_qty: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    trades: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    deliv_qty: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    deliv_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    ingested_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class HistoryIntradayDayRecord(Base):
    """HB2: one (tenant, session holder, instrument, trade date) of the owner's 1-minute history and what the capture / backfill did with
    it - the resume point (a `done` day is never asked for again) and the progress source. Status: pending | running |
    done | no_data (the broker returned no bar: beyond its depth, not traded, or a holiday without a calendar) | refused
    (a check failed; nothing written) | failed (unexpected error or a broker error; retried on the next pass). The bars
    themselves live in `md_tenant_candles` (tenant-private); `credential_id` records whose session they came from."""

    __tablename__ = "history_intraday_days"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", "instrument_key", "trade_date", name="uq_history_intraday_day"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    instrument_key: Mapped[str] = mapped_column(String(64), nullable=False)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending", index=True)
    source: Mapped[str | None] = mapped_column(String(30), nullable=True)            # broker:<name>
    credential_id: Mapped[int | None] = mapped_column(ForeignKey("broker_credentials.id", ondelete="SET NULL"), nullable=True)
    # The account holder whose own session the bars came from: the only member who may read `broker:*` rows (BT1b).
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    endpoint: Mapped[str | None] = mapped_column(String(16), nullable=True)          # intraday (today) | historical
    bars: Mapped[int | None] = mapped_column(Integer, nullable=True)
    inserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    corrected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    dropped_forming: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # bars not closed at fetch time
    quality_events: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    first_ts: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    last_ts: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    done_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow, nullable=False)


class LakeBackfillWindowRecord(Base):
    """DATA-H DH1: one request window of the index-history backfill (app/market_lake/index_history.py) - the resume
    point. Fixed windows (Daily: a calendar year; 1-minute: a run of calendar days), per (tenant, session holder,
    instrument, timeframe). Status: done (complete and stored; never asked again) | open (the window still grows: asked
    again on the next pass, identical bars skipped) | no_data (the broker had nothing: before the index existed or beyond
    its depth) | failed (retried). The bars live in the tenant-private `md_tenant_candles`."""

    __tablename__ = "lake_backfill_windows"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", "instrument_key", "timeframe", "window_start", name="uq_lake_backfill_window"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    instrument_key: Mapped[str] = mapped_column(String(64), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    window_start: Mapped[date] = mapped_column(Date, nullable=False)
    window_end: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="open")
    bars: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow, nullable=False)


class DataUseWindowRecord(Base):
    """M71 PL-7b: one data-use window of a tenant's private research data, loaded at import from the private data's own
    policy (never written in public code). Kinds: sealed (the final holdout: never searched), contaminated (the logic was
    designed on it: regression only), in_sample, validation. `scope` = the underlying the window applies to ("*" = all).
    `end_date` NULL = open-ended ("onward"). Calibration / research / optimisation paths refuse sealed and contaminated
    rows (app.market_lake.data_use); charts, live reading, backtests shown to the user and screeners display them."""

    __tablename__ = "data_use_windows"
    __table_args__ = (UniqueConstraint("tenant_id", "kind", "scope", "start_date", name="uq_data_use_window"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    scope: Mapped[str] = mapped_column(String(40), nullable=False, default="*")
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    label: Mapped[str | None] = mapped_column(String(60), nullable=True)           # the policy's own name of the window
    use_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    policy_source: Mapped[str | None] = mapped_column(String(200), nullable=True)  # the policy file it came from
    policy_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, onupdate=_utcnow, nullable=False)


class MdBarFlagRecord(Base):
    """DATA-H DH3: a bar no structure or zone may be built from, or the official close of a session that ended in a
    closing auction. Kinds: post_close (an intraday bar after continuous trading ended: dropped by the readers),
    auction_high / auction_low (a Daily extreme set only after continuous trading: `value` is the continuous-session
    extreme the readers use instead), official_close (`value` is the session's official close; `detail` the last
    continuous price). `tenant_id` set = about that tenant's private store (only it reads the flag, like the bars)."""

    __tablename__ = "md_bar_flags"
    __table_args__ = (Index("ix_md_bar_flags_lookup", "tenant_id", "instrument_key", "timeframe", "ts"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True)
    instrument_key: Mapped[str] = mapped_column(String(64), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    ts: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)                 # the bar END, UTC
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    value: Mapped[float | None] = mapped_column(Price, nullable=True)
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


# --- Screener addendum U1: NSE universe reference data (as-of)------------------------------------------------------------
class SecurityRecord(Base):
    """U1-a: one listed security, keyed by ISIN (stable across renames). The broker `instruments` master stays the
    tradability layer and joins on ISIN/symbol. `last_seen_on` is the last equity-list file that carried it; a security
    missing from today's file is not marked delisted on that alone (delisting comes from the exchange's own list)."""

    __tablename__ = "securities"

    isin: Mapped[str] = mapped_column(String(12), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    series: Mapped[str] = mapped_column(String(4), nullable=False)
    listing_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    delisting_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    face_value: Mapped[float | None] = mapped_column(Money, nullable=True)
    market_lot: Mapped[int | None] = mapped_column(Integer, nullable=True)
    exchanges: Mapped[str] = mapped_column(String(20), nullable=False, default="NSE")          # "NSE", "NSE,BSE"
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="ACTIVE")         # ACTIVE / SUSPENDED / DELISTED
    is_sme: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_etf: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    underlying: Mapped[str | None] = mapped_column(String(100), nullable=True)                 # ETFs: the tracked index/asset
    last_seen_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)


class SymbolHistoryRecord(Base):
    """U1-a: which symbol an ISIN traded under, as half-open ranges [valid_from, valid_to); valid_to NULL = still current.
    valid_from NULL = since before the first record we hold (never invented). A change closes the open range and opens
    a new one; nothing is overwritten."""

    __tablename__ = "symbol_history"
    __table_args__ = (UniqueConstraint("isin", "symbol", "valid_from", name="uq_symbol_history_range"),
                      Index("ix_symbol_history_symbol", "symbol", "valid_from"))

    id: Mapped[int] = mapped_column(primary_key=True)
    isin: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)


class IndexRecord(Base):
    """U1-b: one index (broad / sectoral / thematic / strategy). The catalogue is data (app/universe/data/indices.json);
    `broker_symbols` maps the index to each broker's spelling (JSON object)."""

    __tablename__ = "indices"

    index_code: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    family: Mapped[str] = mapped_column(String(20), nullable=False)          # BROAD / SECTORAL / THEMATIC / STRATEGY / FIXED_INCOME
    base_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    method: Mapped[str | None] = mapped_column(String(60), nullable=True)
    broker_symbols: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    has_derivatives: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)


class IndexMembershipRecord(Base):
    """U1-b: an ISIN's membership of an index as a half-open range [valid_from, valid_to). A rebalance closes ranges and
    opens new ones; nothing is overwritten. `start_observed` = the start is only the first file we saw it in (the real
    inclusion may be earlier - backfill U1-e extends it from older files, never by guessing). `weight` is the latest
    published weight, not a history."""

    __tablename__ = "index_membership"
    __table_args__ = (UniqueConstraint("index_code", "isin", "valid_from", name="uq_index_membership_range"),
                      Index("ix_index_membership_lookup", "index_code", "valid_from", "valid_to"))

    id: Mapped[int] = mapped_column(primary_key=True)
    index_code: Mapped[str] = mapped_column(String(40), nullable=False)
    isin: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    weight: Mapped[float | None] = mapped_column(Float, nullable=True)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    start_observed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)


class ClassificationRecord(Base):
    """U1-b: an ISIN's industry classification over time (scheme NSE: macro-economic sector -> sector -> industry ->
    basic industry). A level the source does not give stays NULL - never inferred."""

    __tablename__ = "classifications"
    __table_args__ = (UniqueConstraint("isin", "scheme", "valid_from", name="uq_classification_range"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    isin: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    scheme: Mapped[str] = mapped_column(String(12), nullable=False, default="NSE")
    macro_sector: Mapped[str | None] = mapped_column(String(100), nullable=True)
    sector: Mapped[str | None] = mapped_column(String(100), nullable=True)
    industry: Mapped[str | None] = mapped_column(String(100), nullable=True)
    basic_industry: Mapped[str | None] = mapped_column(String(100), nullable=True)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    start_observed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)


class IndexEodRecord(Base):
    """U1-c: one index's daily close from the exchange's all-indices file, with the valuation ratios it publishes."""

    __tablename__ = "index_eod"

    index_code: Mapped[str] = mapped_column(String(40), primary_key=True)
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    open: Mapped[float | None] = mapped_column(Price, nullable=True)
    high: Mapped[float | None] = mapped_column(Price, nullable=True)
    low: Mapped[float | None] = mapped_column(Price, nullable=True)
    close: Mapped[float] = mapped_column(Price, nullable=False)
    pe: Mapped[float | None] = mapped_column(Float, nullable=True)
    pb: Mapped[float | None] = mapped_column(Float, nullable=True)
    div_yield: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)


class FoMembershipRecord(Base):
    """U1-c: an underlying's F&O eligibility and market lot over time, half-open [valid_from, valid_to). Index
    underlyings have no ISIN. A lot-size change closes the range and opens a new one."""

    __tablename__ = "fo_membership"
    __table_args__ = (UniqueConstraint("underlying", "valid_from", name="uq_fo_membership_range"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    underlying: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    isin: Mapped[str | None] = mapped_column(String(12), nullable=True, index=True)
    is_index: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    lot_size: Mapped[int] = mapped_column(Integer, nullable=False)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    start_observed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)


class FoBanRecord(Base):
    """U1-c: the exchange's own F&O ban list, one row per (underlying, trade date). D7's computed ban status is checked
    against it."""

    __tablename__ = "fo_ban_history"

    underlying: Mapped[str] = mapped_column(String(40), primary_key=True)
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)


class ScreenRecord(Base):
    """S1d (ADR-0021): a saved ScreenQL screen - the canonical text and the AST the validator accepted, its base timeframe
    and default parameters. Tenant-scoped; archived, never hard-deleted (a run may point at it)."""

    __tablename__ = "screens"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    source_text: Mapped[str] = mapped_column(Text, nullable=False)              # canonical ScreenQL text
    ast_json: Mapped[str] = mapped_column(Text, nullable=False)
    ast_version: Mapped[str] = mapped_column(String(20), nullable=False, default="screenql/1")
    base_tf: Mapped[str] = mapped_column(String(4), nullable=False, default="1d")
    params_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    # LAB-18 (AMW-7): when this screen's device history (frontend versions.ts) was uploaded - the import's idempotence
    # marker; null until the first sync.
    versions_imported_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)


class ScreenVersionRecord(Base):
    """LAB-18 (AMW-7): one immutable version of a saved screen - written by every save that changes it (and by the one
    upload of the device history). Never updated: "open an older version" loads it into the builder and the next save
    writes a new version. At most `app.screener.versions.MAX_VERSIONS` per screen (the oldest are pruned). Tenant-scoped
    like `screens`; deleted with its screen."""

    __tablename__ = "screen_versions"
    __table_args__ = (UniqueConstraint("screen_id", "version", name="uq_screen_versions_screen_version"),
                      Index("ix_screen_versions_screen_created", "screen_id", "created_at"))

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    screen_id: Mapped[int] = mapped_column(ForeignKey("screens.id", ondelete="CASCADE"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)                 # per screen, 1, 2, ... never reused
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    source_text: Mapped[str] = mapped_column(Text, nullable=False)                # canonical ScreenQL text
    ast_json: Mapped[str] = mapped_column(Text, nullable=False)
    ast_version: Mapped[str] = mapped_column(String(20), nullable=False, default="screenql/1")
    base_tf: Mapped[str] = mapped_column(String(4), nullable=False, default="1d")
    params_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    body_sha256: Mapped[str] = mapped_column(String(64), nullable=False)          # name + text + timeframe + params
    change: Mapped[str] = mapped_column(String(600), nullable=False, default="")   # plain lines, newline-separated
    builder_json: Mapped[str | None] = mapped_column(Text, nullable=True)         # the builder blocks as saved
    origin: Mapped[str] = mapped_column(String(8), nullable=False, default="save")  # save | device
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class RankingSystemRecord(Base):
    """N3 S7a (spec §2.5): a saved ranking system - a weighted tree of ScreenQL factors (higher / lower is better,
    optionally sector-neutral) that turns a universe into a 0-100 rank. Tenant-scoped, named (unique per organisation),
    archived, never hard-deleted (a screen may refer to it by name through RankScore)."""

    __tablename__ = "ranking_systems"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_ranking_systems_tenant_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    description: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    tree_json: Mapped[str] = mapped_column(Text, nullable=False)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class ScreenRunRecord(Base):
    """S1d (ADR-0021 §6): one screen run - what ran (AST hash and version), on which universe and data source, and what
    matched. Append-only: a match list someone acted on can be reproduced."""

    __tablename__ = "screen_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    screen_id: Mapped[int | None] = mapped_column(ForeignKey("screens.id", ondelete="SET NULL"), nullable=True, index=True)
    ast_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    ast_version: Mapped[str] = mapped_column(String(20), nullable=False)
    base_tf: Mapped[str] = mapped_column(String(4), nullable=False)
    universe_json: Mapped[str] = mapped_column(Text, nullable=False)            # the symbols asked for
    data_source: Mapped[str] = mapped_column(String(60), nullable=False)        # broker:<name> / lake (S2)
    scanned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    matched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    result_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")  # [{symbol, matched, reason}]
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False, index=True)


class ScreenEvidenceRecord(Base):
    """U8 EV1/EV2: the evidence pack (`evidence/1`) of one matched symbol - stored with the screen run or the alert
    event that produced it, in the same pass as the match, so "Show on chart", the verify strip and the Telegram image
    show exactly what the engine used. Read by the run's organisation (and, with BT1 `byob_data_tier` on, by the user
    whose broker session read the bars). Kept for `RETENTION_SCREEN_EVIDENCE_DAYS`. Never an order or a proposal."""

    __tablename__ = "screen_evidence"
    __table_args__ = (UniqueConstraint("run_id", "symbol", name="uq_screen_evidence_run_symbol"),
                      UniqueConstraint("alert_event_id", name="uq_screen_evidence_alert_event"))

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("screen_runs.id", ondelete="CASCADE"), nullable=True, index=True)
    alert_event_id: Mapped[int | None] = mapped_column(ForeignKey("alert_events.id", ondelete="CASCADE"), nullable=True)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    base_tf: Mapped[str] = mapped_column(String(4), nullable=False)
    bar_time: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)        # start of the matched bar (UTC)
    schema: Mapped[str] = mapped_column(String(20), nullable=False, default="evidence/1")
    pack_json: Mapped[str] = mapped_column(Text, nullable=False)
    pack_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    # BT1b: the bars came through the user's own broker session (byob_data_tier on at store time) - such a pack stays
    # owner-only even if the flag is turned off later
    per_user: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False, index=True)


class AlertRuleRecord(Base):
    """S3a (ADR-0022): a screen or instrument alert rule - what fires (a saved screen, or a ScreenQL condition on one
    symbol), how loud (priority), how often (cooldown), and instant or digest delivery. Rules produce `alert_events`;
    events produce notifications and outbox deliveries. A rule never places or changes an order."""

    __tablename__ = "alert_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    kind: Mapped[str] = mapped_column(String(12), nullable=False)                 # screen / instrument
    screen_id: Mapped[int | None] = mapped_column(ForeignKey("screens.id", ondelete="SET NULL"), nullable=True)
    symbol: Mapped[str | None] = mapped_column(String(40), nullable=True)
    condition_text: Mapped[str | None] = mapped_column(Text, nullable=True)        # canonical ScreenQL (instrument rules)
    base_tf: Mapped[str] = mapped_column(String(4), nullable=False, default="1d")
    priority: Mapped[str] = mapped_column(String(10), nullable=False, default="normal")   # critical / normal / low
    cooldown_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="instant")      # instant / digest
    digest_every: Mapped[str] = mapped_column(String(10), nullable=False, default="hourly")  # hourly / eod
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="active")     # active / paused
    expires_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    # S4a: the bar-close engine - a screen rule's own symbols (JSON list, at most 50), the exchange, the last closed bar
    # this rule was evaluated on, when the engine last looked (data not in yet -> retried after a pause), and why it
    # last could not evaluate.
    universe_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    universe_key: Mapped[str | None] = mapped_column(String(80), nullable=True)   # FN2-h: a screener list key instead of typed symbols
    exchange: Mapped[str] = mapped_column(String(10), nullable=False, default="NSE", server_default="NSE")
    last_bar_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    last_problem: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # S4b-2: when the rule fires - "bar_close" (closed bars only, the default) or "intrabar" (on the forming bar, at most
    # once per bar and symbol; needs the `screener_intrabar` flag, off by default).
    fire_on: Mapped[str] = mapped_column(String(10), nullable=False, default="bar_close", server_default="bar_close")


class AlertEventRecord(Base):
    """S3a (ADR-0022): one firing of a rule for one symbol on one bar. `idem_key` (rule, symbol, condition hash, bar
    time) is unique, so a re-run of the same bar never fires twice. Status: pending -> sent / suppressed / held (quiet
    hours, hourly cap, digest), always with a reason code."""

    __tablename__ = "alert_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    rule_id: Mapped[int] = mapped_column(ForeignKey("alert_rules.id", ondelete="CASCADE"), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    condition_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    bar_time: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    idem_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    # Z10-b: the rule's timeframe when the event was recorded - the stale-data check at send time judges the bar by it,
    # not by whatever the rule says later. NULL for events recorded before this column.
    base_tf: Mapped[str | None] = mapped_column(String(5), nullable=True)
    priority: Mapped[str] = mapped_column(String(10), nullable=False)
    values_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")     # the trigger values, with their timestamps
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending", index=True)
    reason_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    group_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    notification_id: Mapped[int | None] = mapped_column(ForeignKey("notifications.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False, index=True)
    sent_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)


class NotificationLinkRecord(Base):
    """S3b-2 (ADR-0022): a user's own Telegram chat, linked by a one-time code sent to the organisation's bot as
    `/start <code>`. Only the code's hash is stored; a code expires and works once. A linked chat receives the screen
    alerts of rules that user created - it gains no command rights (those stay on the channel's approver list)."""

    __tablename__ = "notification_links"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    channel: Mapped[str] = mapped_column(String(16), nullable=False, default="telegram")
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending")          # pending | linked | revoked
    code_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    code_expires_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    chat_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    linked_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)


class EmailOptOutRecord(Base):
    """S3b-2: an address that unsubscribed (signed link in the mail, or List-Unsubscribe one-click) from an
    organisation's screen-alert emails. Risk and system emails are not affected. A trader can remove the row."""

    __tablename__ = "email_opt_outs"
    __table_args__ = (UniqueConstraint("tenant_id", "address", "scope", name="uq_email_opt_outs_tenant_address_scope"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    address: Mapped[str] = mapped_column(String(255), nullable=False)
    scope: Mapped[str] = mapped_column(String(32), nullable=False, default="screen_alerts")
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class NotificationPolicyRecord(Base):
    """S3a (ADR-0022): an organisation's delivery policy - its timezone and quiet hours, the hourly cap, and the burst
    grouping window. One row per tenant; missing = the defaults in app/alerts/engine.py."""

    __tablename__ = "notification_policies"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, unique=True)
    timezone: Mapped[str] = mapped_column(String(40), nullable=False, default="Asia/Kolkata")
    quiet_start: Mapped[str | None] = mapped_column(String(5), nullable=True)      # HH:MM in `timezone`
    quiet_end: Mapped[str | None] = mapped_column(String(5), nullable=True)
    max_per_hour: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    group_window_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    eod_digest_time: Mapped[str] = mapped_column(String(5), nullable=False, default="15:45")
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class ChartDrawingRecord(Base):
    """CH1 (ADR-0023): one user drawing on a symbol's chart, in our own engine-neutral JSON (`drawing/1`: time/price
    anchors, so every timeframe and every chart engine shows the same drawing). Versioned for optimistic concurrency
    (undo/redo is client-side over versions), lockable, soft-deleted."""

    __tablename__ = "chart_drawings"
    __table_args__ = (Index("ix_chart_drawings_user_symbol", "user_id", "symbol", "exchange"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    exchange: Mapped[str] = mapped_column(String(10), nullable=False, default="NSE")
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    drawing_json: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # UI2-4a1: the timeframe the drawing was made on (`1min` ... `month`); NULL for drawings made before it was recorded.
    # The drawing still shows on every timeframe of its symbol (CHP-1); this is kept for a later "only this timeframe".
    timeframe: Mapped[str | None] = mapped_column(String(8), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class ChartLayoutRecord(Base):
    """CH5: one saved multi-chart workspace layout of one user (`layout/1`: grid of 1/2/4/6/8 charts, each with its
    symbol, timeframe, chart type and link group; which link groups sync symbol / interval / crosshair). Per user and
    tenant, named, versioned for optimistic concurrency. A picture of the screen: nothing in it places an order."""

    __tablename__ = "chart_layouts"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_chart_layouts_user_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    layout_json: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class WatchlistRecord(Base):
    """AMW-2: one named watchlist of one user - an ordered list of symbols the Screener and the Scanner can load as
    their universe. Per user and tenant (BT1b), unique by name per user. A list of names only: it places nothing.
    Behind the `watchlists` flag (off by default)."""

    __tablename__ = "watchlists"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", "name", name="uq_watchlists_tenant_user_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    symbols_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    # UI2-4a1 (all additive, so AMW-2's code runs unchanged on them):
    # - items_json: `[{"symbol", "exchange"}]` in row order, symbols may hold spaces ("NIFTY 50" on NSE_INDEX). NULL for
    #   a list saved before; `symbols_json` is kept equal to the items' symbols, and when an older writer changed
    #   `symbols_json` alone the items are rebuilt from it (app/watchlists/service.py `items_of`);
    # - position: the list's place among the user's lists (PUT /api/watchlists/order); NULL sorts last, by name;
    # - version: optimistic concurrency - a PUT naming a stale version gets 409 instead of overwriting another device.
    items_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    position: Mapped[int | None] = mapped_column(Integer, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class SystemWatchlistRecord(Base):
    """WL1 (handover item 4): one read-only system watchlist every user sees first - the indices, one index's stocks, one
    sector's stocks or the F&O stocks. Platform-wide reference data (no tenant): built by the server job
    (app/watchlists/system.py) from the U1 universe tables mapped to the instrument master; users read and copy it, never
    change it. `key` is the stable slug the routes use ("indices", "index-nifty50", "sector-it", "fno-stocks")."""

    __tablename__ = "system_watchlists"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    group: Mapped[str] = mapped_column(String(16), nullable=False, index=True)        # INDICES / INDEX_STOCKS / SECTORS / FNO
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # `[{"symbol", "exchange", "name"}]` in display order (the watchlist item shape plus the company name).
    items_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    changed_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)    # content last changed
    refreshed_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)  # last refresh that built it


class SystemWatchlistRefreshRecord(Base):
    """WL1: one run of the system-watchlist refresh - when, what changed (the reconstitution diff: per list the symbols
    added and removed, lists created and dropped) and which source symbols could not be mapped to the instrument master.
    Read by the admin (SUPER_ADMIN) only."""

    __tablename__ = "system_watchlist_refreshes"

    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    lists_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lists_changed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    changes_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    unmapped_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    unmapped_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")


class UserPrefsRecord(Base):
    """UI2-4a1: one namespace of one user's UI preferences (`chart` today: chart theme, grid, candle colours, default
    panes, reader overlay; UI-8 adds more namespaces). The value is JSON validated against the namespace's schema
    (app/me/prefs.py) and size-capped. Per user and tenant: only its owner reads or writes it. Places nothing."""

    __tablename__ = "user_prefs"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", "namespace", name="uq_user_prefs_tenant_user_namespace"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    namespace: Mapped[str] = mapped_column(String(32), nullable=False)
    value_json: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class OptionStrategyRecord(Base):
    """Z5 / P1-c (ADR-0025): a strategy saved from the Options Builder - the instrument inputs and the legs as the page
    held them (`strategy_json`), shared within the tenant. Research data only: it places nothing. Archived, never
    hard-deleted. Behind the `options_builder_saved` flag (off by default)."""

    __tablename__ = "option_strategies"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    underlying: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    strategy_json: Mapped[str] = mapped_column(Text, nullable=False)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class BetaInviteCodeRecord(Base):
    """PW6 (beta spec 4a): a closed-beta invite code, issued by a SUPER_ADMIN. Only the SHA-256 of the normalised code is
    stored - the plain code is shown once, at creation. With the `beta_cohort_gate` flag on, each registration spends one
    use; the cohort size is the sum of `used_count` over every code (app/beta/invites.py)."""

    __tablename__ = "beta_invite_codes"

    id: Mapped[int] = mapped_column(primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    max_uses: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    used_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False)


class FeedbackRecord(Base):
    """PW6: a "Send feedback" message from a logged-in user, with the app version and the screen path it was sent from
    (query string stripped). No market data, request bodies, tokens or secrets - only what the user typed and those two
    labels, plus a truncated User-Agent. A SUPER_ADMIN reads them in the admin console."""

    __tablename__ = "feedback"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    app_version: Mapped[str] = mapped_column(String(40), nullable=False)
    screen: Mapped[str] = mapped_column(String(200), nullable=False)
    user_agent: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, default=_utcnow, nullable=False, index=True)


class DeploymentBarReasonRecord(Base):
    """AUD-T3 ("Why no trade" timeline): one row per closed bar a bot looked at, with the reason it did or did not trade -
    a short code (app/deployments/why.py CODES) plus the worker's own detail. `bar_time` is the bar the decision was on
    (NULL when no bar was read, e.g. the venue was closed: repeats of the same code then collapse into one row whose
    `seen_at` moves). Written by the trading worker only, never read by it: it changes no decision. Pruned to the newest
    `WHY_NO_TRADE_KEEP_BARS` rows per deployment on write.
    """

    __tablename__ = "deployment_bar_reasons"
    __table_args__ = (Index("ix_deployment_bar_reasons_dep_seen", "deployment_id", "seen_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    deployment_id: Mapped[int] = mapped_column(ForeignKey("strategy_deployments.id", ondelete="CASCADE"), nullable=False)
    bar_time: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    detail: Mapped[str | None] = mapped_column(String(300), nullable=True)
    seen_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow)


class ActivationEventRecord(Base):
    """AUD-G2.4 (activation / time to first value): the moment one person first took one activation step - `step` is one
    of app/growth/activation.py STEPS (signup, broker_connect, first_chart, first_paper_trade, first_journal_review).
    One row per person and step (the unique pair is the "already counted" record: the Prometheus counter
    `atp_activation_total{step}` goes up only when this row is newly written). Written by the app, read by the admin
    console's activation funnel only; never shown to the person and never read by a trading decision."""

    __tablename__ = "activation_events"
    __table_args__ = (UniqueConstraint("user_id", "step", name="uq_activation_events_user_step"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)   # the unique pair indexes it
    step: Mapped[str] = mapped_column(String(32), nullable=False)
    reached_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow)


class CopilotChatSessionRecord(Base):
    """CH-2 (owner 5 Nov, "Ho finish all job"): one named Copilot conversation of a person ("New chat"), like a chat
    session - its title (the first question, renamable) and when it was last used. Per user and tenant; at most
    `config.COPILOT_CHAT_SESSIONS_KEEP` per person (the least recently used go). Deleting it deletes its turns. Goes with
    the account and with "Delete my Copilot conversation"; part of "Download my data". Never read by a trading decision."""

    __tablename__ = "copilot_chat_sessions"
    __table_args__ = (Index("ix_copilot_chat_sessions_user_id", "user_id", "updated_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)    # the pair index above
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow)


class CopilotChatTurnRecord(Base):
    """CP-UX CU6 (owner order 30 Oct): one turn of a person's Copilot conversation - the question he asked and the answer
    card the page showed (JSON, the route's own answer without the admin-only diagnostics) - so the conversation is still
    there after a reload. Per user and tenant; only the newest `config.COPILOT_CHAT_KEEP` turns are kept (older ones are
    deleted when a new turn is written). He deletes it himself in Settings → My data, and it goes with the account
    (retention.erase_user); it is part of "Download my data". Never read by a trading decision or an order path."""

    __tablename__ = "copilot_chat_turns"
    __table_args__ = (Index("ix_copilot_chat_turns_user_id", "user_id", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)    # the pair index above
    # CH-2: the conversation the turn belongs to (NULL: a turn written before CH-2 or by an older release; adopted into
    # "Earlier conversation" the next time the person's conversations are read).
    session_id: Mapped[int | None] = mapped_column(ForeignKey("copilot_chat_sessions.id", ondelete="CASCADE"), nullable=True, index=True)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    answer_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow)


class CopilotStudyRecord(Base):
    """M77 SX-2 (owner order M77 PD-1, M77Q-3): one saved Copilot study of one member - the SNAPSHOT the server built
    from its own reads (bars, areas, structure, his drawings, his notes; schema `study/1`), never a number the browser
    sent. The PDF / PNG / CSV are rebuilt from it on download (same snapshot = same bytes; `snapshot_sha256` proves it)
    and are never stored as files. Per user and tenant; kept until he deletes it; part of "Download my data"; goes with
    the account (retention.erase_user). `share_json` is the structure-only share state (M77Q-4, built in SX-7).
    Read-only data: never read by a trading decision or an order path."""

    __tablename__ = "copilot_studies"
    __table_args__ = (Index("ix_copilot_studies_user_symbol_created", "user_id", "symbol", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(60), nullable=False)
    exchange: Mapped[str] = mapped_column(String(20), nullable=False)
    instrument_kind: Mapped[str | None] = mapped_column(String(20), nullable=True)
    timeframes: Mapped[str] = mapped_column(String(40), nullable=False)          # comma-separated, as studied ("1d,1h,15m")
    title: Mapped[str | None] = mapped_column(String(120), nullable=True)        # his own words, optional
    sections_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    reading_source: Mapped[str] = mapped_column(String(10), nullable=False, default="atp")   # atp | engine
    app_version: Mapped[str] = mapped_column(String(40), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    share_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow)


class SharedDailyReportRecord(Base):
    """M88-R (owner order M88, research R39): the shared daily market report - ONE per trading day (`trade_date`, the
    bhavcopy day it reads), built from end-of-day data only (the licensed NSE daily files and AiAlgoDesk's own EOD reading) with
    ONE AI request on the admin's own key, stored and read by every user without a per-user AI call. Descriptive only:
    `content_json` is stored only when the output passed the recommendation-word check; a run that failed keeps
    `content_json` NULL and the plain reason in `error` for the admin. Platform-wide (no tenant): the same EOD files are
    shared by every user (M86). Read-only data: never read by a trading decision or an order path."""

    __tablename__ = "shared_daily_reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="running")     # running | ok | failed
    content_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ai_requests: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    symbols: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    run_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    trigger: Mapped[str] = mapped_column(String(10), nullable=False, default="schedule")    # schedule | run_now
    next_try_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow, onupdate=_utcnow)


class DailyReportSendRecord(Base):
    """M89 (owner order M89 TG1-TG4): one Telegram send of one stored shared daily report (M88-R) to one user - the
    queue and its outcome. Unique per (report, user): a report goes to a user ONCE, never twice. Status: queued | sent |
    failed (retried up to DAILY_REPORT_TELEGRAM_ATTEMPTS) | blocked (Telegram says the chat blocked the bot or is gone:
    never retried) | skipped (he turned it off or has no Telegram chat any more). Information only."""

    __tablename__ = "daily_report_sends"
    __table_args__ = (UniqueConstraint("report_id", "user_id", name="uq_daily_report_send"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("shared_daily_reports.id", ondelete="CASCADE"), nullable=False, index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="queued")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(String(200), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow)


class InviteRequestRecord(Base):
    """M95 PR-3 (owner order M95, M95-Q3 approved): one "Ask for an invite" request from the sign-in screen while
    `self_signup` is OFF - the e-mail address (normalised to lower case), an optional note (<= 500 characters), when it
    came, and a keyed hash of the caller's IP (never the raw address). Platform-wide (no organisation: the person has no
    account yet). The SUPER_ADMIN reads them in Admin > Users & business and marks one invited or dismissed; the invite
    itself goes through the existing invite flow. No e-mail is ever sent from here. Status: new | invited | dismissed."""

    __tablename__ = "invite_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Sign-up access order: the name the person gave on "Request access" (optional; older rows have none).
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    ip_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="new")
    handled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    handled_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow, index=True)


class SignupInvitationRecord(Base):
    """Sign-up access order (ATP_ORDER_SIGNUP item 4): an admin-approved invitation for ONE prospect e-mail to create
    their OWN new organisation (no tenant: the person has no account yet - unlike `TenantInviteRecord`, which joins the
    inviter's organisation). Only a SHA-256 of the one-time token is stored (the raw token lives in the link). Single
    use (`used_at`), expires (`expires_at`, admin setting, default 7 days), revocable (`revoked_at`); a resend replaces
    the token and the expiry (the old link stops working). `mailed_at` = the link was e-mailed to the address."""

    __tablename__ = "signup_invitations"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    request_id: Mapped[int | None] = mapped_column(ForeignKey("invite_requests.id", ondelete="SET NULL"), nullable=True, index=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    mailed_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    used_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    used_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow)


class TriggerPlanRecord(Base):
    """M75 W-8 (owner order M75 CW-6, DECISIONS 1 Nov M75Q-1 / M75Q-2): one trigger plan of one member - "set and wait":
    a condition (the underlying's price crossing his level, by touch or by a closed candle of his timeframe, inside his
    own time window), then his order(s), then his exits. Every value is his own (nothing pre-chosen); `approval` is his
    per-plan choice "place at once" (AUTO) or "ask me first" (APPROVAL). The plan fires ONCE: ARMED -> TRIGGERED is a
    conditional update; each order goes through the order ticket's own `place` with the client reference
    `plan-<id>-<n>` (a second pass or a restart never places twice) and its target is armed on the filled position.
    States: ARMED, PAUSED, TRIGGERED (firing / waiting for his answer), DONE, EXPIRED, CANCELLED. Exits never wait."""

    __tablename__ = "trigger_plans"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", "client_ref", name="uq_trigger_plans_user_ref"),
                      Index("ix_trigger_plans_tenant_status", "tenant_id", "status"))

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    client_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    underlying: Mapped[str] = mapped_column(String(40), nullable=False)
    watch_symbol: Mapped[str] = mapped_column(String(60), nullable=False)
    watch_exchange: Mapped[str] = mapped_column(String(10), nullable=False)
    condition_json: Mapped[str] = mapped_column(Text, nullable=False)
    orders_json: Mapped[str] = mapped_column(Text, nullable=False)
    approval: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="ARMED")
    valid_until: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    armed_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow)
    triggered_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    trigger_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    results_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow)
    # BSK-TRIG (owner 17 Dec): a saved basket fired on an index LTP trigger (NULL action = the plan's own orders)
    action_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    mode: Mapped[str | None] = mapped_column(String(8), nullable=True)            # PAPER (NULL = PAPER)
    armed_side: Mapped[str | None] = mapped_column(String(8), nullable=True)      # above | below at arming
    feed_note_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)   # "trigger feed delayed" sent


# --- Runner S3 (docs/design/USER_RUNNER.md section 4; flag `user_runner`, OFF): the AiAlgoDesk side of the user's own runner ---
# AiAlgoDesk keeps a registry of each user's paired runner devices, what each device last reported in its signed heartbeat, and
# read-only copies of the orders, positions and audit rows the runner chose to upload. No table here holds a broker key,
# secret, access token or TOTP secret (those stay on the runner, design section 5; tests/test_runner_s3_pairing.py checks
# every column name). The kill switch is the user's: `kill_switch_on` is only what the device reports - AiAlgoDesk never sets it.


class RunnerDeviceRecord(Base):
    """One paired runner of one user. `device_uid` (random, 32 hex) names the device in its signed requests; `public_key`
    is its Ed25519 public key (64 hex), the only key AiAlgoDesk holds - the private key never leaves the device. `status`:
    PAIRED (no heartbeat yet), ONLINE, OFFLINE (no heartbeat within the user's own `offline_after_minutes`, prefs
    namespace `runner`), REVOKED (by the user; its signed requests are refused from then on). `last_signed_ms` is the
    timestamp of the newest accepted signed request: a request must be newer (replay refused)."""

    __tablename__ = "runner_devices"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    device_uid: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    public_key: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="PAIRED")
    version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    paired_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    # What the device last reported (never set by AiAlgoDesk).
    run_state: Mapped[str | None] = mapped_column(String(10), nullable=True)
    kill_switch_on: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    open_positions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    broker_session: Mapped[str | None] = mapped_column(String(10), nullable=True)
    egress_ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    last_signed_ms: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    offline_alerted_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    # Runner S4: the runner's daily broker login line as it reports it ("broker session valid" / "login failed: <plain
    # reason>", app/runner/broker_login.py status_line) - never a value, a key or a token.
    broker_login: Mapped[str | None] = mapped_column(String(200), nullable=True)


class RunnerPairingCodeRecord(Base):
    """A one-time pairing code a user created for a new runner: only the SHA-256 of the normalised code is stored (the
    plain code is shown once). It expires after a few minutes and is spent by the first successful pairing."""

    __tablename__ = "runner_pairing_codes"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    device_id: Mapped[int | None] = mapped_column(ForeignKey("runner_devices.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow)


class RunnerMirrorOrderRecord(Base):
    """Read-only copy of one order on the user's runner, keyed by the runner's own reference (one row per device and
    reference; a re-upload updates it only when the runner's `updated_at` is newer). `reason` = a refusal's reason."""

    __tablename__ = "runner_mirror_orders"
    __table_args__ = (UniqueConstraint("device_id", "runner_ref", name="uq_runner_mirror_orders_ref"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("runner_devices.id", ondelete="CASCADE"), nullable=False, index=True)
    runner_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    deployment_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mode: Mapped[str] = mapped_column(String(5), nullable=False)
    symbol: Mapped[str] = mapped_column(String(60), nullable=False)
    exchange: Mapped[str] = mapped_column(String(10), nullable=False)
    side: Mapped[str] = mapped_column(String(4), nullable=False)
    order_type: Mapped[str] = mapped_column(String(12), nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    price: Mapped[float | None] = mapped_column(Price, nullable=True)
    trigger_price: Mapped[float | None] = mapped_column(Price, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    filled_quantity: Mapped[float | None] = mapped_column(Float, nullable=True)
    average_price: Mapped[float | None] = mapped_column(Price, nullable=True)
    reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    placed_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    received_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow)


class RunnerMirrorPositionRecord(Base):
    """Read-only copy of one position on the user's runner (with its P&L marks), keyed like the orders."""

    __tablename__ = "runner_mirror_positions"
    __table_args__ = (UniqueConstraint("device_id", "runner_ref", name="uq_runner_mirror_positions_ref"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("runner_devices.id", ondelete="CASCADE"), nullable=False, index=True)
    runner_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    deployment_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mode: Mapped[str] = mapped_column(String(5), nullable=False)
    symbol: Mapped[str] = mapped_column(String(60), nullable=False)
    exchange: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    average_price: Mapped[float | None] = mapped_column(Price, nullable=True)
    last_price: Mapped[float | None] = mapped_column(Price, nullable=True)
    unrealised_pnl: Mapped[float | None] = mapped_column(Money, nullable=True)
    realised_pnl: Mapped[float | None] = mapped_column(Money, nullable=True)
    exit_reason: Mapped[str | None] = mapped_column(String(120), nullable=True)
    opened_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    received_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow)


class RunnerMirrorAuditRecord(Base):
    """Read-only summary of one row of the runner's local append-only audit log (hash-chained on the runner): its sequence
    number, action, a short summary and the row's hash with the previous row's. One row per device and sequence; a
    re-upload of the same row changes nothing."""

    __tablename__ = "runner_mirror_audit"
    __table_args__ = (UniqueConstraint("device_id", "seq", name="uq_runner_mirror_audit_seq"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("runner_devices.id", ondelete="CASCADE"), nullable=False, index=True)
    seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    summary: Mapped[str] = mapped_column(String(300), nullable=False)
    row_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    prev_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False)
    received_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow)


class RunnerCommandRecord(Base):
    """Runner S4 (docs/design/USER_RUNNER.md section 4, rule R-1): a command for ONE user's own runner, created only by
    that user's own action on his own device in AiAlgoDesk (today: his kill switch ON / OFF). AiAlgoDesk signs the payload with its
    command key; the runner applies it only when the signature, the device, the user and the origin check out, and acks it
    in its next heartbeat. No admin, platform or worker path creates one. It stops new entries only; exits always run."""

    __tablename__ = "runner_commands"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("runner_devices.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    signature: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(_TZ_DATETIME, nullable=False, default=_utcnow)
    delivered_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
    acked_at: Mapped[datetime | None] = mapped_column(_TZ_DATETIME, nullable=True)
