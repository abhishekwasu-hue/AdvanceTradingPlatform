"""Sign-up access order (docs/owner-orders/ATP_ORDER_SIGNUP.md): "Who can create an account" and the admin-approved
invitation that lets one prospect e-mail create their OWN new organisation.

* The access setting has three values, stored ONLY in the two existing platform flags (no second source of truth):
    Closed = `self_signup` OFF (`beta_cohort_gate` any)  -> "Request access"; an approved invitation or a valid beta code
                                                            is the way in.
    Code   = `self_signup` ON  + `beta_cohort_gate` ON   -> the form with the invite code required (the gate as it works
                                                            today: `self_signup_account` redeems a code while the gate is on).
    Open   = `self_signup` ON  + `beta_cohort_gate` OFF  -> anyone.
  `GET/PUT /api/admin/signup-access` (SUPER_ADMIN + two-factor, the write with the admin step-up; audited) reads and sets
  it, and the invitation expiry (days, default 7, stored in `platform_controls` key `signup_invite_days`).
* An invitation (`SignupInvitationRecord`) is bound to one e-mail, single use, expires, can be revoked or re-sent (a new
  token; the old link stops working). Only the token's SHA-256 is stored. `GET /api/auth/signup-invitation/{token}`
  says whether a link is valid (and for which e-mail); `POST .../accept` creates the account through the ONE sign-up
  path (`self_signup_account`), whatever the access setting is, without a beta code.
* Mail: the approval mail goes through the platform mailer; when it is not set up the admin is told and copies the link
  (`mailed` false) - never a silent failure.
"""
import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.log import write_audit_log
from app.auth import captcha, native
from app.auth.dependencies import current_session_id, ensure_admin_write_step_up, require_mfa_session, require_role
from app.core import config as app_config
from app.core.rate_limit import rate_limit
from app.db.models import SignupInvitationRecord, User
from app.db.session import get_session
from app.legal.acceptance import LegalAcceptance
from app.notifications import mailer
from app.platform import controls
from app.platform.controls import flag_enabled

Mode = Literal["closed", "code", "open"]
MODES: tuple[str, ...] = ("closed", "code", "open")
KEY_INVITE_DAYS = "signup_invite_days"
DEFAULT_INVITE_DAYS = 7
MAX_INVITE_DAYS = 30
INVALID_LINK = "This invite link is no longer valid. Ask for a new one."

router = APIRouter(prefix="/api/auth", tags=["auth"])
admin_router = APIRouter(prefix="/api/admin/signup-access", tags=["admin"],
                         dependencies=[Depends(require_role()), Depends(require_mfa_session)])

invitation_rate_limit = rate_limit("auth_signup_invitation", limit=20, window_seconds=60,
                                   message="Too many attempts from this network. Please wait a minute and try again.")


# --- the access setting -------------------------------------------------------------------------------------------

async def signup_mode(session: AsyncSession, enabled: Any = None) -> Mode:
    """The access setting, read from the two flags (see the module text for the mapping). `enabled`: the caller's own
    flag reader (a module's `flag_enabled`, which its tests may replace); the platform one by default."""
    read = enabled or flag_enabled
    if not await read(session, "self_signup"):
        return "closed"
    return "code" if await read(session, "beta_cohort_gate") else "open"


async def invite_days(session: AsyncSession) -> int:
    value = (await controls._get(session, KEY_INVITE_DAYS)).get("days")
    return value if isinstance(value, int) and 1 <= value <= MAX_INVITE_DAYS else DEFAULT_INVITE_DAYS


async def set_signup_mode(session: AsyncSession, admin: User, mode: Mode) -> None:
    """Writes only the flags that must change (each through `set_flag`, audited there too). Closed leaves the gate as it is."""
    want_signup = mode != "closed"
    if await flag_enabled(session, "self_signup") != want_signup:
        await controls.set_flag(session, admin, "self_signup", on=want_signup)
    if mode != "closed":
        want_gate = mode == "code"
        if await flag_enabled(session, "beta_cohort_gate") != want_gate:
            await controls.set_flag(session, admin, "beta_cohort_gate", on=want_gate)


# --- invitations --------------------------------------------------------------------------------------------------

def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def invitation_state(record: SignupInvitationRecord, now: datetime | None = None) -> str:
    """pending | used | revoked | expired."""
    now = now or datetime.now(UTC)
    if record.used_at is not None:
        return "used"
    if record.revoked_at is not None:
        return "revoked"
    if (_utc(record.expires_at) or now) <= now:
        return "expired"
    return "pending"


def invitation_link(request: Request, token: str) -> str:
    base = app_config.FRONTEND_URL if app_config.FRONTEND_URL.startswith("http") else str(request.base_url).rstrip("/") + "/"
    return f"{base}?signup_invite={token}"


async def pending_for_email(session: AsyncSession, email: str) -> SignupInvitationRecord | None:
    """The live (pending) invitation for this address, or None."""
    rows = (await session.scalars(select(SignupInvitationRecord).where(
        SignupInvitationRecord.email == email.strip().lower(), SignupInvitationRecord.used_at.is_(None),
        SignupInvitationRecord.revoked_at.is_(None)).order_by(SignupInvitationRecord.id.desc()))).all()
    return next((r for r in rows if invitation_state(r) == "pending"), None)


async def _by_token(session: AsyncSession, token: str) -> SignupInvitationRecord | None:
    if not token or len(token) > 200:
        return None
    return await session.scalar(select(SignupInvitationRecord).where(SignupInvitationRecord.token_hash == hash_token(token)))


async def _mail_invitation(email: str, link: str, days: int) -> bool:
    return bool(await mailer.send(
        email, "Your AiAlgoDesk invite",
        "Your request to join AiAlgoDesk was approved.\n\n"
        f"Open this link to create your account (it works once, for {days} days):\n{link}\n\n"
        "If you did not ask for this, ignore this email - no account is created without the link."))


async def issue(session: AsyncSession, request: Request, admin: User, email: str, *, request_id: int | None,
                record: SignupInvitationRecord | None = None) -> tuple[SignupInvitationRecord, str, bool]:
    """A new invitation (or, with `record`, a new token and expiry for that one - the old link stops working); mails the
    link. Other pending invitations for the same address are revoked (one live link per address). Does not commit."""
    email = email.strip().lower()
    now = datetime.now(UTC)
    days = await invite_days(session)
    token = secrets.token_urlsafe(32)
    if record is None:
        for old in (await session.scalars(select(SignupInvitationRecord).where(
                SignupInvitationRecord.email == email, SignupInvitationRecord.used_at.is_(None),
                SignupInvitationRecord.revoked_at.is_(None)))).all():
            old.revoked_at = now
        record = SignupInvitationRecord(email=email, request_id=request_id, created_by=admin.id, created_at=now,
                                        token_hash=hash_token(token), expires_at=now + timedelta(days=days))
        session.add(record)
    else:
        record.token_hash = hash_token(token)
        record.expires_at = now + timedelta(days=days)
    link = invitation_link(request, token)
    mailed = await _mail_invitation(email, link, days)
    record.mailed_at = now if mailed else None
    await session.flush()
    return record, link, mailed


async def mark_used(session: AsyncSession, record: SignupInvitationRecord, user: User) -> None:
    record.used_at = datetime.now(UTC)
    record.used_user_id = user.id
    await write_audit_log(session, user.tenant_id, user.id, "signup_invitation_used", f"invitation {record.id}")
    await session.commit()


# --- public: the invite link --------------------------------------------------------------------------------------

class InvitationInfo(BaseModel):
    valid: bool
    email: str | None = None
    reason: str | None = None


class InvitationAccept(BaseModel):
    password: str = Field(min_length=1, max_length=256)
    legal_acceptance: LegalAcceptance | None = Field(default=None, max_length=3)


@router.get("/signup-invitation/{token}", response_model=InvitationInfo, dependencies=[Depends(invitation_rate_limit)])
async def invitation_info(token: str, session: AsyncSession = Depends(get_session)) -> InvitationInfo:
    """Whether an invite link still works and for which e-mail (the token is the credential; an unknown, used, revoked
    or expired link all get the same answer)."""
    record = await _by_token(session, token)
    if record is None or invitation_state(record) != "pending":
        return InvitationInfo(valid=False, reason=INVALID_LINK)
    return InvitationInfo(valid=True, email=record.email)


@router.post("/signup-invitation/{token}/accept", status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(invitation_rate_limit)])
async def accept_invitation(token: str, body: InvitationAccept, http_request: Request, response: Response,
                            session: AsyncSession = Depends(get_session)) -> Any:
    """Creates the person's OWN new organisation through the one sign-up path, whatever the access setting is (the
    admin approved this address); no beta code. Single use. The address counts as verified when the link was mailed."""
    from app.auth.routes import _enforce_password_policy, _token_response, self_signup_account
    native.refuse_in_app(http_request)                     # ADR-0028: finished on the web, before any read or write
    record = await _by_token(session, token)
    if record is None or invitation_state(record) != "pending":
        raise HTTPException(status_code=status.HTTP_410_GONE, detail=INVALID_LINK)
    if await session.scalar(select(User.id).where(User.email == record.email)) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This email already has an account. Sign in instead.")
    _enforce_password_policy(body.password, record.email)
    user, issued = await self_signup_account(session, http_request, email=record.email, password=body.password,
                                             legal_entries=body.legal_acceptance, invite_code=None, source="invitation",
                                             email_verified=record.mailed_at is not None, code_gate=False)
    record = await session.get(SignupInvitationRecord, record.id)
    assert record is not None
    await mark_used(session, record, user)
    return _token_response(issued, response)


# --- admin: the setting, resend, revoke ---------------------------------------------------------------------------

class AccessView(BaseModel):
    mode: Mode
    invite_days: int
    mail_ready: bool
    captcha_ready: bool


class AccessBody(BaseModel):
    mode: Mode
    invite_days: int = Field(default=DEFAULT_INVITE_DAYS, ge=1, le=MAX_INVITE_DAYS)


class InvitationIssued(BaseModel):
    id: int
    email: str
    state: str
    expires_at: datetime
    mailed: bool
    link: str | None = None


def issued_view(record: SignupInvitationRecord, link: str | None = None) -> InvitationIssued:
    return InvitationIssued(id=record.id, email=record.email, state=invitation_state(record),
                            expires_at=_utc(record.expires_at) or record.expires_at, mailed=record.mailed_at is not None,
                            link=link)


async def _view(session: AsyncSession) -> AccessView:
    return AccessView(mode=await signup_mode(session), invite_days=await invite_days(session),
                      mail_ready=mailer.configured(), captcha_ready=captcha.signup_configured())


@admin_router.get("", response_model=AccessView)
async def get_access(session: AsyncSession = Depends(get_session)) -> AccessView:
    return await _view(session)


@admin_router.put("", response_model=AccessView)
async def put_access(body: AccessBody, admin: User = Depends(require_role()),
                     session_id: int | None = Depends(current_session_id),
                     session: AsyncSession = Depends(get_session)) -> AccessView:
    await ensure_admin_write_step_up(session, admin, session_id, "Changing who can create an account")
    before_mode, before_days = await signup_mode(session), await invite_days(session)
    await set_signup_mode(session, admin, body.mode)
    if body.invite_days != before_days:
        await controls._set(session, KEY_INVITE_DAYS, {"days": body.invite_days}, admin)
    await write_audit_log(session, None, admin.id, "signup_access_set",
                          f"mode {before_mode} -> {body.mode}; invite days {before_days} -> {body.invite_days}")
    await session.commit()
    return await _view(session)


async def _invitation(session: AsyncSession, invitation_id: int) -> SignupInvitationRecord:
    record = await session.get(SignupInvitationRecord, invitation_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This invitation no longer exists")
    return record


@admin_router.post("/invitations/{invitation_id}/resend", response_model=InvitationIssued)
async def resend_invitation(invitation_id: int, request: Request, admin: User = Depends(require_role()),
                            session: AsyncSession = Depends(get_session)) -> InvitationIssued:
    """A new link and a new expiry for a not-yet-used, not-revoked invitation (the old link stops working); mailed
    again. Answers the new link for "Copy link"."""
    record = await _invitation(session, invitation_id)
    if invitation_state(record) in ("used", "revoked"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This invitation was used or revoked - approve the request again")
    record, link, mailed = await issue(session, request, admin, record.email, request_id=record.request_id, record=record)
    await write_audit_log(session, None, admin.id, "signup_invitation_resent", f"invitation {record.id}: mailed={mailed}")
    await session.commit()
    await session.refresh(record)
    return issued_view(record, link)


@admin_router.post("/invitations/{invitation_id}/revoke", response_model=InvitationIssued)
async def revoke_invitation(invitation_id: int, admin: User = Depends(require_role()),
                            session: AsyncSession = Depends(get_session)) -> InvitationIssued:
    record = await _invitation(session, invitation_id)
    if record.used_at is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This invitation was already used")
    if record.revoked_at is None:
        record.revoked_at = datetime.now(UTC)
        await write_audit_log(session, None, admin.id, "signup_invitation_revoked", f"invitation {record.id}")
        await session.commit()
        await session.refresh(record)
    return issued_view(record)
