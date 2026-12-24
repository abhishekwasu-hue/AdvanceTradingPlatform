"""Login sessions and rotating refresh tokens (Phase C1).

A login creates a `UserSessionRecord` and hands the client two things: a short-lived access
JWT carrying the session id, and an opaque refresh token whose SHA-256 is the only thing stored.
Refreshing rotates the token (the old hash is kept as `previous_token_hash` for one step);
presenting a token that was already rotated means two parties hold the same credential, so the
session is revoked outright rather than guessing which one is the real user.

ADR-0028 decision 1: every refresh token is `<family>.<secret>`. The family id (128 random bits, stored only as its
SHA-256 in `token_family`) stays for the session's life and each rotation draws a new secret, so ANY retired secret
under a live family - one rotation ago or a thousand - is reuse: the session is revoked, audited and the user told.
"""
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable, Optional, Tuple

from fastapi import Request
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.log import write_audit_log
from app.auth.security import create_access_token
from app.core import config
from app.core.config import JWT_EXPIRE_MINUTES, REFRESH_REUSE_GRACE_SECONDS, REFRESH_TOKEN_DAYS
from app.core.enums import NotificationSeverity, NotificationType
from app.db.models import User, UserSessionRecord

# ADR-0028 decision 17.2: the strict formats, checked before any lookup. token_urlsafe(16) is 22 characters and
# token_urlsafe(48) is 64; neither ever contains a ".".
_NEW_FORMAT = re.compile(r"[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{64}")
_OLD_FORMAT = re.compile(r"[A-Za-z0-9_-]{64}")
MAX_REFRESH_TOKEN_LENGTH = 128
REUSE_TITLE = "Signed out: your sign-in was used twice"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def hash_family(family: str) -> str:
    """ADR-0028 decision 17.1: only the hash is stored, so a database or backup reader cannot revoke sessions."""
    return hashlib.sha256(("family:" + family).encode()).hexdigest()


def _same(a: Optional[str], b: Optional[str]) -> bool:
    return a is not None and b is not None and hmac.compare_digest(a, b)


def _new_token(family: str) -> str:
    return f"{family}.{secrets.token_urlsafe(48)}"


def reuse_message(client_kind: str) -> str:
    where = "on your phone" if client_kind == "native" else "in a browser"
    return (f"AiAlgoDesk signed you out {where} because its sign-in was used twice. This can happen after a lost connection; "
            "if it happens again or you did not expect it, change your password.")


def client_info(request: Optional[Request]) -> Tuple[Optional[str], Optional[str]]:
    if request is None:
        return None, None
    ip = request.client.host if request.client else None
    agent = request.headers.get("user-agent")
    return ip, (agent[:300] if agent else None)


NATIVE = "native"
WEB = "web"


class NativeSignInDisabled(Exception):
    """ADR-0028 decision 3: the kill switch is off for this organisation - refused with 403, nothing changed."""


def session_cap(created_at: datetime, client_kind: str = WEB) -> datetime:
    """A4 (review R5 c): the moment a session ends however often it is refreshed (`SESSION_MAX_DAYS` after sign-in;
    an app session `NATIVE_SESSION_MAX_DAYS`, ADR-0028 decision 6)."""
    days = config.NATIVE_SESSION_MAX_DAYS if client_kind == NATIVE else config.SESSION_MAX_DAYS
    return _as_utc(created_at) + timedelta(days=days)


def _next_expiry(created_at: datetime, now: datetime, client_kind: str = WEB) -> datetime:
    """The sliding refresh window, never past the absolute cap."""
    days = config.NATIVE_REFRESH_TOKEN_DAYS if client_kind == NATIVE else REFRESH_TOKEN_DAYS
    return min(now + timedelta(days=days), session_cap(created_at, client_kind))


class IssuedTokens:
    def __init__(self, access_token: str, refresh_token: str, session: UserSessionRecord) -> None:
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.session = session
        self.expires_in = JWT_EXPIRE_MINUTES * 60


async def start_session(
    session: AsyncSession, user: User, request: Optional[Request] = None, *, mfa_verified: bool = False,
    client_kind: Optional[str] = None,
) -> IssuedTokens:
    """Creates the session row and issues both tokens. Does not commit.

    ADR-0028: a caller that knows the client passes `client_kind`. Without it, an app request is refused here as a last
    stop (every flow that is not app-aware is finished on the web), so no app request ever gets a web cookie session."""
    if client_kind is None:
        from app.auth import native

        native.refuse_in_app(request)
        client_kind = WEB
    family = secrets.token_urlsafe(16)
    refresh_token = _new_token(family)
    ip, agent = client_info(request)
    now = _utcnow()
    record = UserSessionRecord(
        user_id=user.id, tenant_id=user.tenant_id, refresh_token_hash=hash_refresh_token(refresh_token),
        token_family=hash_family(family),
        ip_address=ip, user_agent=agent, created_at=now, last_used_at=now, expires_at=_next_expiry(now, now, client_kind),
        client_kind=client_kind,
        mfa_verified_at=now if mfa_verified else None,
    )
    session.add(record)
    await session.flush()
    return IssuedTokens(create_access_token(user.id, user.email, record.id), refresh_token, record)


def session_is_live(record: Optional[UserSessionRecord], now: Optional[datetime] = None) -> bool:
    if record is None or record.revoked_at is not None:
        return False
    now = now or _utcnow()
    if record.created_at is not None and session_cap(record.created_at, record.client_kind or WEB) <= now:
        return False                                    # A4: past the absolute cap, whatever expires_at says
    return _as_utc(record.expires_at) > now


def _within_grace(record: UserSessionRecord) -> bool:
    rotated_at = _as_utc(record.last_used_at) if record.last_used_at is not None else None
    return rotated_at is not None and (_utcnow() - rotated_at).total_seconds() <= REFRESH_REUSE_GRACE_SECONDS


async def _reuse_detected(session: AsyncSession, record: UserSessionRecord, *, grace_hit: bool) -> None:
    """ADR-0028 decision 1: revoke, audit (session id and client kind, never a token) and tell the user - except a web
    session whose hit is the token a grace rotation retired (two tabs racing produce it; nothing usable is lost)."""
    from app.notifications.service import notify  # local: the notification fan-out imports far more than auth needs

    await revoke_session(session, record, "refresh token reuse detected")
    kind = record.client_kind or "web"
    await write_audit_log(session, record.tenant_id, record.user_id, "refresh_token_reuse",
                          f"session={record.id} client={kind} grace_superseded={'yes' if grace_hit else 'no'}")
    await session.commit()
    if kind == "web" and grace_hit:
        return
    await notify(session, record.tenant_id, NotificationType.SECURITY, title=REUSE_TITLE, message=reuse_message(kind),
                 severity=NotificationSeverity.WARNING, user_id=record.user_id)


async def _wrong_channel(session: AsyncSession, record: UserSessionRecord, channel: str) -> None:
    """ADR-0028 decision 5.3: a session refreshes only through the channel it was made on. No real client crosses (the
    web never holds an app token, the app never a web one), so a crossing is a stolen token: revoke, audit, tell."""
    from app.notifications.service import notify  # local: the notification fan-out imports far more than auth needs

    await revoke_session(session, record, "refresh token on the wrong channel")
    await write_audit_log(session, record.tenant_id, record.user_id, "refresh_token_wrong_channel",
                          f"session={record.id} client={record.client_kind or WEB} channel={channel}")
    await session.commit()
    await notify(session, record.tenant_id, NotificationType.SECURITY, title=REUSE_TITLE,
                 message=reuse_message(record.client_kind or WEB), severity=NotificationSeverity.WARNING, user_id=record.user_id)


async def rotate_refresh_token(
    session: AsyncSession, refresh_token: str, request: Optional[Request] = None, *, channel: str = WEB,
    native_enabled: Optional[Callable[[int], Awaitable[bool]]] = None,
) -> Optional[IssuedTokens]:
    """Exchanges a valid refresh token for a new pair. Returns None when the token is unknown,
    expired or revoked. A token that was already rotated (reuse) revokes the session and returns
    None - the legitimate client will be asked to log in again, which is the safe outcome.

    ADR-0028 decision 5, in order and with no write before the rotation: lookup, channel binding, reuse, then the kill
    switch (`native_enabled(tenant_id)` false for an app session raises NativeSignInDisabled: the token is not used up)."""
    if not refresh_token or len(refresh_token) > MAX_REFRESH_TOKEN_LENGTH:
        return None
    token_hash = hash_refresh_token(refresh_token)
    family: Optional[str] = None
    grace = False
    # P0.2 / S9: the row is locked for the rotation (Postgres; SQLite has no row locks and serialises writers
    # anyway), so two tabs refreshing at once cannot both read the same hash and race each other.
    if _NEW_FORMAT.fullmatch(refresh_token):
        family = refresh_token.split(".", 1)[0]
        record = await session.scalar(select(UserSessionRecord).where(UserSessionRecord.token_family == hash_family(family)).with_for_update())
        if record is None or not session_is_live(record):
            return None                                 # unknown family, or a session already ended: plain 401
        if (record.client_kind or WEB) != channel:
            await _wrong_channel(session, record, channel)
            return None
        if _same(token_hash, record.refresh_token_hash):
            pass
        elif _same(token_hash, record.previous_token_hash) and _within_grace(record):
            grace = True                                # the other tab, or a retried request after a lost answer
        else:
            await _reuse_detected(session, record, grace_hit=_same(token_hash, record.grace_superseded_hash))
            return None
    elif _OLD_FORMAT.fullmatch(refresh_token):
        # A token issued before ADR-0028 (or by a rolled-back release): today's two checks until its next rotation,
        # which gives the session a family and answers in the new format.
        record = await session.scalar(select(UserSessionRecord).where(UserSessionRecord.refresh_token_hash == token_hash).with_for_update())
        if record is None:
            reused = await session.scalar(select(UserSessionRecord).where(UserSessionRecord.previous_token_hash == token_hash).with_for_update())
            if reused is None or not session_is_live(reused):
                return None
            if not _within_grace(reused):
                await _reuse_detected(session, reused, grace_hit=False)
                return None
            record, grace = reused, True
        if not session_is_live(record):
            return None
        if (record.client_kind or WEB) != channel:
            await _wrong_channel(session, record, channel)
            return None
    else:
        return None                                     # not a token this server issues: no lookup at all
    if channel == NATIVE and (native_enabled is None or not await native_enabled(record.tenant_id)):
        raise NativeSignInDisabled()                    # decision 3: nothing rotated, the same token works once it is on
    user = await session.get(User, record.user_id)
    if user is None or not user.is_active:
        return None

    if family is None:
        # First rotation of an old-format token (or its grace retry): a fresh family. The hash is replaced, so the
        # family of any token issued in between becomes unknown (a plain 401), never a crash.
        family = secrets.token_urlsafe(16)
        record.token_family = hash_family(family)
    new_token = _new_token(family)
    if grace:
        # Grace-window rotation: the presented (previous) token stays the one that may retry; the token issued in
        # between is retired now and remembered, so its later use is reuse (ADR-0028 decision 1).
        record.grace_superseded_hash = record.refresh_token_hash
        record.previous_token_hash = token_hash
    else:
        record.previous_token_hash = record.refresh_token_hash
    record.refresh_token_hash = hash_refresh_token(new_token)
    now = _utcnow()
    record.last_used_at = now
    record.expires_at = _next_expiry(record.created_at or now, now, record.client_kind or WEB)
    ip, agent = client_info(request)
    if ip:
        record.ip_address = ip
    if agent:
        record.user_agent = agent
    await session.commit()
    return IssuedTokens(create_access_token(user.id, user.email, record.id), new_token, record)


async def revoke_session(session: AsyncSession, record: UserSessionRecord, reason: str) -> None:
    if record.revoked_at is None:
        record.revoked_at = _utcnow()
        record.revoke_reason = reason


async def revoke_all_sessions(
    session: AsyncSession, user_id: int, reason: str, except_session_id: Optional[int] = None,
) -> int:
    """Revokes every live session of a user (optionally keeping the current one). Returns count."""
    query = update(UserSessionRecord).where(
        UserSessionRecord.user_id == user_id, UserSessionRecord.revoked_at.is_(None),
    )
    if except_session_id is not None:
        query = query.where(UserSessionRecord.id != except_session_id)
    result = await session.execute(query.values(revoked_at=_utcnow(), revoke_reason=reason))
    return result.rowcount or 0
