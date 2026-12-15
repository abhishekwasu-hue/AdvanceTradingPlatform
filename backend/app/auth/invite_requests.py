"""M95 PR-3 (owner order M95, M95-Q3 approved): "Ask for an invite" while `self_signup` is OFF.

* `POST /api/auth/invite-request` - no sign-in. Accepted only while `self_signup` is OFF (while it is ON the answer is 409
  "Sign-up is open - create an account"). Per-IP limited (the shared `rate_limit` helper). The e-mail address is
  checked and stored in lower case, the optional note is at most 500 characters, and the caller's IP is stored only as
  a keyed hash (never the raw address). The same address again within a day is stored once; every accepted call gets
  the same 202 sentence, so the answer never tells whether an address was already sent (no enumeration).
* `GET /api/admin/invite-requests` and `PATCH /api/admin/invite-requests/{request_id}` - SUPER_ADMIN with a two-factor
  session, like every `/api/admin/*` route: the list, and marking one request invited or dismissed (audited). The invite
  itself goes through the existing invite flow (Team invites / beta invite codes). Nothing here sends an e-mail.

Sign-up access order (docs/owner-orders/ATP_ORDER_SIGNUP.md) - supersedes the "only while OFF" and "sends nothing" parts:
* the request is accepted in the Closed and Code modes (409 only in Open, where "Create account" is the way in); it takes
  an optional name and, when the sign-up CAPTCHA is set up, a CAPTCHA token; the FIRST request of an address gets a
  "request received" e-mail (sent after the answer, so the answer and its timing are the same for every address);
* `POST /api/admin/invite-requests/{id}/approve` creates a single-use invitation bound to that e-mail, mails the link and
  answers it (for "Copy link" when mail is not set up); `POST .../{id}/deny` marks it dismissed and sends nothing. Audited.
"""
import hashlib
import hmac
from datetime import UTC, datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.log import write_audit_log
from app.auth.dependencies import require_mfa_session, require_role
from app.core import config as app_config
from app.core.rate_limit import rate_limit
from app.db.models import InviteRequestRecord, SignupInvitationRecord, User
from app.db.session import get_session

router = APIRouter(prefix="/api/auth", tags=["auth"])
admin_router = APIRouter(prefix="/api/admin/invite-requests", tags=["admin"],
                         dependencies=[Depends(require_role()), Depends(require_mfa_session)])

NOTE_MAX = 500
NAME_MAX = 120
DEDUPE_WINDOW = timedelta(days=1)
STATUSES = ("new", "invited", "dismissed")
LIST_MAX = 500
ACCEPTED = "Thank you. Your request is with the team; you will get an invite link by e-mail when a place is free."
SIGN_UP_OPEN = "Sign-up is open - create an account"

# Module-level so tests can target this exact dependency (tests/test_m95_invite_requests.py resets its window).
invite_request_rate_limit = rate_limit("auth_invite_request", limit=5, window_seconds=3600,
                                       message="Too many invite requests from this network. Please try again in an hour.")


def _ip_key() -> bytes:
    return hashlib.sha256(b"atp-invite-request-ip|" + (app_config.JWT_SECRET_KEY or "atp").encode()).digest()


def ip_hash(ip: str) -> str:
    """A keyed hash of the caller's IP: two requests from one network can be told apart from others, the address
    itself cannot be read back (a plain sha256 of an IPv4 address is reversible in seconds)."""
    return hmac.new(_ip_key(), ip.encode("utf-8"), hashlib.sha256).hexdigest()


class InviteRequestBody(BaseModel):
    email: EmailStr
    note: str | None = Field(default=None, max_length=NOTE_MAX)
    name: str | None = Field(default=None, max_length=NAME_MAX)
    captcha_token: str | None = Field(default=None, max_length=4096)

    @field_validator("note", "name")
    @classmethod
    def _note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class InviteRequestAccepted(BaseModel):
    message: str


class InvitationSummary(BaseModel):
    id: int
    state: str
    expires_at: datetime
    mailed: bool


class InviteRequestRow(BaseModel):
    id: int
    email: str
    name: str | None = None
    invitation: InvitationSummary | None = None
    note: str | None
    status: str
    created_at: datetime
    handled_by: str | None
    handled_at: datetime | None


class InviteRequestList(BaseModel):
    counts: dict[str, int]
    requests: list[InviteRequestRow]


class InviteRequestStatusBody(BaseModel):
    status: Literal["invited", "dismissed"]


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


@router.post("/invite-request", status_code=status.HTTP_202_ACCEPTED, response_model=InviteRequestAccepted,
             dependencies=[Depends(invite_request_rate_limit)])
async def ask_for_invite(body: InviteRequestBody, request: Request, background: BackgroundTasks,
                         session: AsyncSession = Depends(get_session)) -> InviteRequestAccepted:
    """M95-Q3 / sign-up access order: a "Request access" request, stored for the admin (Closed and Code modes)."""
    from app.auth.routes import require_signup_captcha
    from app.auth.signup_access import signup_mode
    if await signup_mode(session) == "open":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=SIGN_UP_OPEN)
    await require_signup_captcha(body.captcha_token, request)
    email = str(body.email).strip().lower()
    now = datetime.now(timezone.utc)
    recent = await session.scalar(
        select(InviteRequestRecord.id).where(InviteRequestRecord.email == email,
                                             InviteRequestRecord.created_at >= now - DEDUPE_WINDOW).limit(1))
    if recent is None:
        first = await session.scalar(select(InviteRequestRecord.id).where(InviteRequestRecord.email == email).limit(1)) is None
        ip = request.client.host if request.client else "unknown"
        session.add(InviteRequestRecord(email=email, note=body.note, name=body.name, ip_hash=ip_hash(ip), status="new",
                                        created_at=now))
        await session.commit()
        if first:
            background.add_task(_mail_received, email)
    return InviteRequestAccepted(message=ACCEPTED)


async def _mail_received(email: str) -> None:
    """The one "request received" e-mail per address (best effort; nothing when mail is not set up)."""
    from app.notifications import mailer
    await mailer.send(email, "We received your AiAlgoDesk request",
                      "Thank you for asking to join AiAlgoDesk. Your request is with the team.\n\n"
                      "When a place is free we e-mail you an invite link to create your account.\n\n"
                      "If you did not ask for this, ignore this email.")


async def _row(session: AsyncSession, record: InviteRequestRecord) -> InviteRequestRow:
    from app.auth.signup_access import invitation_state
    handler = await session.get(User, record.handled_by) if record.handled_by else None
    latest = await session.scalar(select(SignupInvitationRecord).where(SignupInvitationRecord.request_id == record.id)
                                  .order_by(SignupInvitationRecord.id.desc()).limit(1))
    invitation = InvitationSummary(id=latest.id, state=invitation_state(latest), mailed=latest.mailed_at is not None,
                                   expires_at=_aware(latest.expires_at) or latest.expires_at) if latest else None
    return InviteRequestRow(id=record.id, email=record.email, name=record.name, invitation=invitation, note=record.note,
                            status=record.status,
                            created_at=_aware(record.created_at) or record.created_at,
                            handled_by=handler.email if handler else None, handled_at=_aware(record.handled_at))


@admin_router.get("", response_model=InviteRequestList)
async def list_invite_requests(status_filter: Literal["new", "invited", "dismissed", "all"] = Query("all", alias="status"),
                               session: AsyncSession = Depends(get_session)) -> InviteRequestList:
    """The requests, newest first (at most 500), and how many are in each status."""
    counts = {s: 0 for s in STATUSES}
    for name, count in (await session.execute(
            select(InviteRequestRecord.status, func.count()).group_by(InviteRequestRecord.status))).all():
        counts[name] = int(count)
    query = select(InviteRequestRecord).order_by(InviteRequestRecord.created_at.desc(), InviteRequestRecord.id.desc())
    if status_filter != "all":
        query = query.where(InviteRequestRecord.status == status_filter)
    records = (await session.scalars(query.limit(LIST_MAX))).all()
    return InviteRequestList(counts=counts, requests=[await _row(session, r) for r in records])


@admin_router.patch("/{request_id}", response_model=InviteRequestRow)
async def mark_invite_request(request_id: int, body: InviteRequestStatusBody, admin: User = Depends(require_role()),
                              session: AsyncSession = Depends(get_session)) -> InviteRequestRow:
    """Marks one request invited or dismissed (who and when are kept; written to the audit log). Sends nothing."""
    record = await session.get(InviteRequestRecord, request_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This request no longer exists")
    record.status = body.status
    record.handled_by = admin.id
    record.handled_at = datetime.now(timezone.utc)
    await write_audit_log(session, None, admin.id, "invite_request_marked", f"request {record.id}: {body.status}")
    await session.commit()
    await session.refresh(record)
    return await _row(session, record)


class ApproveAnswer(BaseModel):
    request: InviteRequestRow
    link: str
    mailed: bool


async def _request(session: AsyncSession, request_id: int) -> InviteRequestRecord:
    record = await session.get(InviteRequestRecord, request_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This request no longer exists")
    return record


@admin_router.post("/{request_id}/approve", response_model=ApproveAnswer)
async def approve_invite_request(request_id: int, request: Request, admin: User = Depends(require_role()),
                                 session: AsyncSession = Depends(get_session)) -> ApproveAnswer:
    """Sign-up access order item 4: a single-use invitation bound to this request's e-mail (expiry = the admin setting),
    the link mailed to it and answered here ("Copy link"; `mailed` false = mail is not set up). Audited."""
    from app.auth.signup_access import issue
    record = await _request(session, request_id)
    if await session.scalar(select(User.id).where(User.email == record.email)) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This email already has an account")
    invitation, link, mailed = await issue(session, request, admin, record.email, request_id=record.id)
    record.status = "invited"
    record.handled_by = admin.id
    record.handled_at = datetime.now(UTC)
    await write_audit_log(session, None, admin.id, "invite_request_approved",
                          f"request {record.id}: invitation {invitation.id}, mailed={mailed}")
    await session.commit()
    await session.refresh(record)
    return ApproveAnswer(request=await _row(session, record), link=link, mailed=mailed)


@admin_router.post("/{request_id}/deny", response_model=InviteRequestRow)
async def deny_invite_request(request_id: int, admin: User = Depends(require_role()),
                              session: AsyncSession = Depends(get_session)) -> InviteRequestRow:
    """Sign-up access order item 4: marks the request dismissed. Sends nothing (no e-mail to the person). Audited."""
    record = await _request(session, request_id)
    record.status = "dismissed"
    record.handled_by = admin.id
    record.handled_at = datetime.now(UTC)
    await write_audit_log(session, None, admin.id, "invite_request_denied", f"request {record.id}")
    await session.commit()
    await session.refresh(record)
    return await _row(session, record)
