import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.bootstrap import is_configured_super_admin
from app.audit.log import write_audit_log
from app.auth import captcha, mfa, native, verification
from app.auth.dependencies import current_session_id, get_current_user
from app.auth.lockout import HISTORY_LIMIT, is_new_device, recent_failures, record_login_event, refusal
from app.auth.passwords import MAX_LENGTH, MIN_LENGTH, password_problem
from app.auth.security import hash_password, hash_password_async, verify_password_async
from app.auth.sessions import (
    NATIVE,
    WEB,
    IssuedTokens,
    NativeSignInDisabled,
    revoke_all_sessions,
    revoke_session,
    rotate_refresh_token,
    session_is_live,
    start_session,
)
from app.core.config import ENVIRONMENT, HARDENED_ENVIRONMENTS, REFRESH_COOKIE_NAME, REFRESH_TOKEN_DAYS, REFRESH_TOKEN_IN_BODY
from app.core.enums import NotificationSeverity, NotificationType, UserRole
from app.core.rate_limit import allow as rate_allow
from app.core.rate_limit import rate_limit, user_rate_limit
from app.db.models import (
    AlertChannelRecord,
    LoginEventRecord,
    PasswordResetRecord,
    Tenant,
    TenantInviteRecord,
    User,
    UserSessionRecord,
)
from app.db.session import get_session, release_connection
from app.growth import activation
from app.legal import acceptance as legal_acceptance
from app.legal import enabled as legal_enabled
from app.legal.acceptance import LegalAcceptance
from app.legal.routes import version_conflict as legal_version_conflict
from app.notifications.service import notify
from app.platform.controls import flag_enabled
from app.secrets_store.envelope import ensure_tenant_key
from app.webhooks.routes import hash_webhook_token

router = APIRouter(prefix="/api/auth", tags=["auth"])

# A bcrypt hash of an unguessable, unused password - compared against on login when the email
# doesn't exist, purely to make that branch take roughly as long as a real password check.
# Otherwise a missing-user response returns near-instantly while a wrong-password response
# takes a full bcrypt round, letting an attacker enumerate registered emails by response timing.
_DUMMY_PASSWORD_HASH = hash_password("not-a-real-password-used-only-for-timing-parity")

# Module-level (not inline in the route decorator) so tests can target this exact dependency via
# `app.dependency_overrides` - the whole point of a per-IP limiter is that a real client's IP
# doesn't change between requests, but every request in this test suite shares the TestClient's
# one fake IP, so leaving these active would rate-limit the test suite itself, not just an
# attacker. See tests/test_auth_api.py, which disables both by default, and
# tests/test_rate_limiting.py, which re-enables them to test the 429 behavior itself.
# A4: every refusal is a plain sentence that says how long to wait (and a Retry-After header).
register_rate_limit = rate_limit("auth_register", limit=10, window_seconds=60,
                                 message="Too many sign-up attempts from this network. Please wait a minute and try again.")
login_rate_limit = rate_limit("auth_login", limit=10, window_seconds=60,
                              message="Too many sign-in attempts from this network. Please wait a minute and try again.")
refresh_rate_limit = rate_limit("auth_refresh", limit=60, window_seconds=60)   # P0.3: every page load refreshes once (shared office IPs)
forgot_rate_limit = rate_limit("auth_forgot", limit=5, window_seconds=900,
                               message="Too many password-reset requests from this network. Please wait 15 minutes and try again.")
# A4 (review A4 notes): per ACCOUNT, on top of the per-IP limit, so one person's inbox cannot be flooded from many
# networks. Over the limit the answer stays the same 202 (no account enumeration); no e-mail is sent.
FORGOT_PER_ACCOUNT = (3, 3600)
# A4: guessing the current password with a stolen sign-in is slowed per account.
password_change_rate_limit = user_rate_limit("auth_password_change", limit=5, window_seconds=900,
                                             message="Too many password-change attempts. Please wait 15 minutes and try again.")


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=MIN_LENGTH, max_length=MAX_LENGTH)
    # PW6: read only while the `beta_cohort_gate` flag is on (then required); ignored otherwise.
    invite_code: Optional[str] = Field(default=None, max_length=64)
    # Z10-f: {slug: version} of the Terms of use, Privacy notice and Risk disclosure the person read and accepted on the
    # sign-up form (all three, current versions). Read only while the `legal_pages` flag is on (ignored otherwise);
    # recorded with the account; without it the next sign-in asks.
    legal_acceptance: Optional[LegalAcceptance] = Field(default=None, max_length=3)
    # Sign-up access order: required (403 `captcha_required`) when the sign-up CAPTCHA is set up (captcha.signup_configured).
    captcha_token: str | None = Field(default=None, max_length=4096)


async def _legal_versions(session: AsyncSession, entries: Optional[LegalAcceptance], tenant_id: Optional[int] = None) -> Optional[Dict[str, str]]:
    """Z10-f: the acceptance to record with a new account, or None. While the `legal_pages` flag is off it is ignored
    (not checked, not recorded - sign-up is exactly as before). While it is on it is required (review M1: 400
    `legal_acceptance_required`) and must name all three documents at their current versions and text - checked before
    anything is written (a stale page gets 409 and reloads the text)."""
    if not await legal_enabled(session, tenant_id):
        return None
    if entries is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={
            "code": "legal_acceptance_required",
            "message": "Read and accept the Terms of use, Privacy notice and Risk disclosure to create an account"})
    try:
        return legal_acceptance.check_versions(entries, require_all=True)
    except legal_acceptance.LegalVersionError as exc:
        raise legal_version_conflict(exc) from None
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None


def _enforce_password_policy(password: str, email: str) -> None:
    problem = password_problem(password, email)
    if problem:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=problem)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    # P0.2 / S1: demanded (403 `captcha_required`) after LOGIN_CAPTCHA_AFTER_FAILURES failures when a CAPTCHA
    # provider is configured; ignored otherwise.
    captcha_token: Optional[str] = None


class TokenResponse(BaseModel):
    # Either a full token pair, or - when the account has MFA on - `mfa_required` with a short
    # challenge token to present to /auth/mfa/verify together with the authenticator code.
    access_token: str = ""
    token_type: str = "bearer"
    refresh_token: Optional[str] = Field(None, max_length=128)     # ADR-0028 17.2: a token is 87 characters
    expires_in: Optional[int] = None
    mfa_required: bool = False
    mfa_token: Optional[str] = None


REFRESH_COOKIE_PATH = "/api"


def _set_refresh_cookie(response: Optional[Response], refresh_token: Optional[str]) -> None:
    """P0.3 / S6: the refresh token rides in an HttpOnly cookie scoped to the API (SameSite=Strict, Secure in
    production/staging) so a script injected into the page can never read it."""
    if response is None:
        return
    if refresh_token:
        response.set_cookie(REFRESH_COOKIE_NAME, refresh_token, max_age=REFRESH_TOKEN_DAYS * 86400, httponly=True, samesite="strict",
                            secure=ENVIRONMENT in HARDENED_ENVIRONMENTS, path=REFRESH_COOKIE_PATH)
    else:
        response.delete_cookie(REFRESH_COOKIE_NAME, path=REFRESH_COOKIE_PATH)


def _token_response(issued: IssuedTokens, response: Optional[Response] = None) -> TokenResponse:
    if issued.session.client_kind == NATIVE:
        # ADR-0028 decision 4: an app session's refresh token travels only in the body; no cookie is ever set.
        return TokenResponse(access_token=issued.access_token, refresh_token=issued.refresh_token, expires_in=issued.expires_in)
    _set_refresh_cookie(response, issued.refresh_token)
    return TokenResponse(access_token=issued.access_token, refresh_token=issued.refresh_token if REFRESH_TOKEN_IN_BODY else None,
                         expires_in=issued.expires_in)


class RefreshRequest(BaseModel):
    # Optional since P0.3 / S6: the HttpOnly cookie is the normal carrier; the body is for pre-P0.3 clients.
    refresh_token: Optional[str] = None


class SessionResponse(BaseModel):
    id: int
    current: bool
    ip_address: Optional[str]
    user_agent: Optional[str]
    created_at: str
    last_used_at: str
    expires_at: str
    client_kind: str = "web"                                # ADR-0028: "native" = the Android app


class UserResponse(BaseModel):
    id: int
    email: str
    tenant_id: int
    role: str
    mfa_enabled: bool = False
    email_verified: bool = False
    scopes: list[str] = []


def _user_response(user: User) -> UserResponse:
    from app.auth.scopes import scopes_for
    return UserResponse(id=user.id, email=user.email, tenant_id=user.tenant_id, role=user.role, mfa_enabled=user.mfa_enabled,
                        email_verified=user.email_verified_at is not None, scopes=scopes_for(user))


class SignUpCaptcha(BaseModel):
    provider: str
    site_key: str


class SignUpOpenResponse(BaseModel):
    open: bool
    # Sign-up access order: what "Create account" opens - "closed" (Request access), "code" (the form with the invite
    # code required) or "open" (the form). `captcha`: the widget's provider and public site key when one is required.
    mode: str = "open"
    captcha: SignUpCaptcha | None = None
    # Whether the platform mailer is set up (a boolean only - never a host or an address). False: the sign-in card does
    # not promise an e-mail (password reset, invite link) and shows how to get help instead.
    mail: bool = True
    # Only while mail is NOT set up: the support desk's own contact answer (app/support/desk.contact - the WhatsApp /
    # e-mail link the owner set, shown only while the market is open; `next_open` otherwise). None when none is set.
    help: dict[str, Any] | None = None


async def require_signup_captcha(token: str | None, http_request: Request) -> None:
    """Sign-up access order (S7): "Create account" and "Request access" need a CAPTCHA token when it is set up."""
    if not captcha.signup_configured():
        return
    ip = http_request.client.host if http_request.client else None
    if not await captcha.verify(token, ip):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="captcha_required", headers={"X-Captcha": "required"})


@router.get("/sign-up-open", response_model=SignUpOpenResponse)
async def sign_up_open(session: AsyncSession = Depends(get_session)) -> SignUpOpenResponse:
    """UX1: whether the sign-in screen offers "Create an account" (the platform-wide `self_signup` flag). Public, like
    /register itself: it answers only open or closed - no flag name, no other flag, nothing about any organisation."""
    from app.auth.signup_access import signup_mode
    mode = await signup_mode(session, flag_enabled)
    widget = captcha.public_config()
    from app.notifications import mailer
    mail = mailer.configured()
    help_contact = None
    if not mail:
        from app.support import desk
        answer = await desk.contact(session)
        help_contact = answer if answer.get("configured") else None
    return SignUpOpenResponse(open=mode != "closed", mode=mode, captcha=SignUpCaptcha(**widget) if widget else None,
                              mail=mail, help=help_contact)


@router.post(
    "/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(register_rate_limit)],
)
async def register(request: RegisterRequest, http_request: Request, response: Response, session: AsyncSession = Depends(get_session)) -> TokenResponse:
    """Every registration creates a new tenant (spec section 5-6's isolation boundary) with this
    user as its OWNER. Teammates join an existing tenant through an owner's invite instead
    (app/team/routes.py + /api/auth/invite/{token}/accept), never through this endpoint.
    """
    native.refuse_in_app(http_request)                     # ADR-0028: an account is created on the web
    from app.auth.signup_access import signup_mode
    # Sign-up access order: Closed - only a beta invite code (itself an invitation, S3) opens the form; Code / Open as before.
    mode = await signup_mode(session, flag_enabled)
    if mode == "closed" and not (request.invite_code or "").strip():
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Self sign-up is disabled - ask an existing organisation for an invite")
    await require_signup_captcha(request.captcha_token, http_request)
    existing = await session.scalar(select(User).where(User.email == request.email))
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")
    _enforce_password_policy(request.password, request.email)
    _, issued = await self_signup_account(session, http_request, email=request.email, password=request.password,
                                          legal_entries=request.legal_acceptance, invite_code=request.invite_code,
                                          code_gate=True if mode == "closed" else None)
    return _token_response(issued, response)


async def self_signup_account(
    session: AsyncSession, http_request: Request, *, email: str, password: str | None,
    legal_entries: LegalAcceptance | None, invite_code: str | None, source: str | None = None,
    email_verified: bool = False, identity: Any | None = None, code_gate: bool | None = None,
) -> tuple[User, IssuedTokens]:
    """The ONE sign-up path (M73 SL-3): the register form and a sign-in provider (Google, Facebook) both come here, so the
    terms acceptance (`legal_pages`), the closed beta (`beta_cohort_gate`), the new organisation with its default plan
    and the OWNER / SUPER_ADMIN role are exactly the same. The caller has checked `self_signup` and that the e-mail is
    free. `password` None = a provider account: an unusable password ("Forgot password?" sets one). `email_verified`:
    the provider verified the address (else the verification link goes out, as for the form). `identity` (a
    `social.ProviderIdentity`) is linked to the new account in the same transaction. Commits; returns the user and the
    new session. `code_gate` (sign-up access order): None = the `beta_cohort_gate` flag decides (as before); True = a beta
    code is required (Closed mode: the code is the invitation); False = no code (an admin-approved invitation)."""
    legal_versions = await _legal_versions(session, legal_entries)
    # PW6: the closed beta. Off (the default): nothing changes. On: a valid invite code and a place in the cohort, spent
    # in this transaction - a sign-up that fails below does not use the code up. The operator's own configured
    # SUPER_ADMIN addresses (SUPER_ADMIN_EMAILS) are exempt: they issue the codes, so they cannot need one.
    beta_code = None
    beta_gate = code_gate if code_gate is not None else (
        not is_configured_super_admin(email) and await flag_enabled(session, "beta_cohort_gate"))
    await release_connection(session)                       # LD-7: reads only so far; no pool connection held during bcrypt
    hashed_password = await hash_password_async(password) if password is not None else await _unusable_hash_async()
    if beta_gate:
        from app.beta.invites import redeem
        beta_code = await redeem(session, invite_code)

    user = await new_owner_account(session, email, hashed_password, source=source)
    if legal_versions is not None:
        await legal_acceptance.accept(session, user, legal_versions, source="signup", request=http_request, require_all=True)
    if beta_code is not None:
        await write_audit_log(session, user.tenant_id, user.id, "beta_invite_redeemed", f"code #{beta_code.id}")
    if identity is not None:
        from app.auth import social
        await social.link_identity(session, user, identity, alert=False)   # the identity this account was made with
    if email_verified:
        verification.mark_verified(user)
    else:
        await verification.send_link(session, user, http_request)  # Phase N3: best effort, logged when no mailer
    issued = await start_session(session, user, http_request)
    await session.commit()
    await activation.record_step(session, user, "signup")    # AUD-G2.4: after the commit, never in the way
    return user, issued


async def _unusable_hash_async() -> str:
    """M73: `unusable_password_hash` on bcrypt's threads (same pool as the other hashes)."""
    import asyncio

    from app.auth.security import _bcrypt_executor, unusable_password_hash
    return await asyncio.get_running_loop().run_in_executor(_bcrypt_executor(), unusable_password_hash)


async def new_owner_account(session: AsyncSession, email: str, hashed_password: str, *, source: Optional[str] = None) -> User:
    """A new tenant with this user as its OWNER (or SUPER_ADMIN for a configured platform administrator) - the
    shared part of a self sign-up (the form, or Google sign-in while `self_signup` is on)."""
    tenant = Tenant(name=email, webhook_token=None, webhook_token_hash=hash_webhook_token(secrets.token_urlsafe(24)))
    session.add(tenant)
    await session.flush()
    await ensure_tenant_key(session, tenant.id)  # Phase N1: every tenant gets its own data key

    user = User(
        tenant_id=tenant.id, email=email, hashed_password=hashed_password,
        role=UserRole.SUPER_ADMIN.value if is_configured_super_admin(email) else UserRole.OWNER.value,
    )
    session.add(user)
    await session.flush()
    await write_audit_log(session, tenant.id, user.id, "user_registered", f"{email} ({source})" if source else email)
    return user


@router.post("/login", response_model=TokenResponse, dependencies=[Depends(login_rate_limit)])
async def login(request: LoginRequest, http_request: Request, response: Response, session: AsyncSession = Depends(get_session)) -> TokenResponse:
    email = request.email.lower()
    refused = await refusal(session, email, http_request)
    if refused:
        await record_login_event(session, email=email, user=None, success=False, reason="locked" if refused.status_code == 423 else "delayed", request=http_request)
        await session.commit()
        raise HTTPException(status_code=refused.status_code, detail=refused.reason,
                            headers={"Retry-After": str(refused.retry_after)} if refused.retry_after else None)
    if captcha.configured() and captcha.required(await recent_failures(session, email)):   # LD-7: no count without a captcha
        ip = http_request.client.host if http_request.client else None
        if not await captcha.verify(request.captcha_token, ip):
            await record_login_event(session, email=email, user=None, success=False, reason="captcha", request=http_request)
            await session.commit()
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="captcha_required", headers={"X-Captcha": "required"})

    user = await session.scalar(select(User).where(User.email == email))
    # LD-7: no pool connection is held while bcrypt runs (reads only so far; the writes below open a new transaction).
    await release_connection(session)
    # Always run a bcrypt comparison, even for an unknown email, so this endpoint's response
    # time doesn't leak whether an email is registered (see _DUMMY_PASSWORD_HASH above).
    password_ok = await verify_password_async(request.password, user.hashed_password if user else _DUMMY_PASSWORD_HASH)
    if user is None or not password_ok or not user.is_active:
        reason = "unknown_email" if user is None else "inactive" if not user.is_active else "bad_password"
        await record_login_event(session, email=email, user=user, success=False, reason=reason, request=http_request)
        await session.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Wrong email or password.")

    if native.is_native(http_request) and not await native.allowed(session, user.tenant_id):
        # ADR-0028 decision 3/4: the app is switched off for this organisation - no challenge, no audit row, no session,
        # and the event is not a failure (REFUSED_REASONS).
        await record_login_event(session, email=email, user=user, success=False, reason="native_disabled", request=http_request)
        await session.commit()
        raise native.disabled()
    if user.mfa_enabled:
        # Password is right; the session only starts once the authenticator code checks out.
        await write_audit_log(session, user.tenant_id, user.id, "user_login_mfa_challenge")
        await session.commit()
        return TokenResponse(mfa_required=True, mfa_token=mfa.create_mfa_token(user.id))

    return await _complete_login(session, user, http_request, "password", response)


async def _complete_login(session: AsyncSession, user: User, http_request: Request, method: str, response: Optional[Response] = None) -> TokenResponse:
    """Shared tail of a successful login (password-only, or after the MFA step): new-device
    alert, login event, audit, session."""
    app_login = native.is_native(http_request)
    if app_login and not await native.allowed(session, user.tenant_id):
        raise native.disabled()                             # ADR-0028: a guard before the login event and the session
    new_device = await is_new_device(session, user, http_request)
    await record_login_event(session, email=user.email, user=user, success=True, reason=method, request=http_request)
    issued = await start_session(session, user, http_request, mfa_verified=method.startswith("mfa"),
                                 client_kind=NATIVE if app_login else WEB)
    # LD-7: the audit row last, right before the commit. Its append takes the audit chain's lock (one for the whole table,
    # held until the transaction ends), so every login of every process queues on it; with the session row and the token
    # written first, the lock covers only the audit read, its insert and the commit. Under a login wave on 2 CPUs the
    # longer window made the logins queue on the lock while holding their pool connections, and the other routes then
    # waited for a connection (local runs B0 / B1 / L3: the lock wait 150-280 ms mean against about 1 ms). Same rows,
    # same transaction.
    await write_audit_log(session, user.tenant_id, user.id, "user_login", method)
    await session.commit()
    if new_device:
        ip = http_request.client.host if http_request.client else "unknown"
        agent = (http_request.headers.get("user-agent") or "unknown browser")[:120]
        await notify(
            session, user.tenant_id, NotificationType.SECURITY, title=f"New device login: {user.email}",
            message=f"Logged in from {ip} ({agent}). If this was not you, log out everywhere and change your password "
                    "from the Account tab.", severity=NotificationSeverity.WARNING, user_id=user.id,
        )
    return _token_response(issued, response)


@router.get("/me", response_model=UserResponse)
async def me(user: User = Depends(get_current_user)) -> UserResponse:
    return _user_response(user)


# --- Phase N3: email verification -----------------------------------------------------------------

verify_rate_limit = rate_limit("auth_verify_email", limit=5, window_seconds=300,
                               message="Too many verification attempts from this network. Please wait 5 minutes and try again.")
# A4: per account as well, so one inbox is not flooded from many networks.
resend_user_rate_limit = user_rate_limit("auth_verify_resend_user", limit=3, window_seconds=3600,
                                         message="We have already sent several verification e-mails. Check your inbox (and spam), "
                                                 "or wait an hour and send a fresh one.")


@router.post("/verify-email/resend", dependencies=[Depends(verify_rate_limit), Depends(resend_user_rate_limit)])
async def resend_verification(http_request: Request, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict:
    if user.email_verified_at is not None:
        return {"sent": False, "already_verified": True}
    result = await verification.send_link(session, user, http_request)
    await session.commit()
    return {**result, "already_verified": False}


@router.post("/verify-email/{token}", response_model=UserResponse, dependencies=[Depends(verify_rate_limit)])
async def verify_email(token: str, session: AsyncSession = Depends(get_session)) -> UserResponse:
    """Public: the link works whether or not the user is logged in on this device."""
    user = await verification.verify(session, token)
    await write_audit_log(session, user.tenant_id, user.id, "email_verified", user.email)
    await session.commit()
    return _user_response(user)


@router.get("/scopes")
async def scope_catalogue(user: User = Depends(get_current_user)) -> list:
    """Phase N2: every scope, what it allows and which roles hold it by default."""
    from app.auth.scopes import catalogue
    return catalogue()


# --- Invitations (public: the invitee is not logged in yet) ------------------------------------

class InviteInfoResponse(BaseModel):
    email: str
    role: str
    tenant_name: str
    expires_at: str
    valid: bool
    reason: Optional[str] = None


class AcceptInviteRequest(BaseModel):
    password: str = Field(min_length=MIN_LENGTH, max_length=MAX_LENGTH)
    legal_acceptance: Optional[LegalAcceptance] = Field(default=None, max_length=3)     # Z10-f, as on RegisterRequest


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


async def _invite_by_token(session: AsyncSession, token: str) -> Optional[TenantInviteRecord]:
    from app.team.routes import hash_invite_token
    return await session.scalar(select(TenantInviteRecord).where(TenantInviteRecord.token_hash == hash_invite_token(token)))


def _invite_problem(record: TenantInviteRecord) -> Optional[str]:
    if record.accepted_at is not None:
        return "This invitation has already been used"
    if _as_utc(record.expires_at) <= datetime.now(timezone.utc):
        return "This invitation has expired - ask the owner for a new one"
    return None


@router.get("/invite/{token}", response_model=InviteInfoResponse)
async def invite_info(token: str, session: AsyncSession = Depends(get_session)) -> InviteInfoResponse:
    """What the accept page shows before asking for a password. Unknown tokens are 404 so a link
    can't be probed for tenant names."""
    record = await _invite_by_token(session, token)
    if record is None:
        raise HTTPException(status_code=404, detail="Unknown invitation")
    tenant = await session.get(Tenant, record.tenant_id)
    problem = _invite_problem(record)
    return InviteInfoResponse(
        email=record.email, role=record.role, tenant_name=tenant.name if tenant else "",
        expires_at=_as_utc(record.expires_at).isoformat(), valid=problem is None, reason=problem,
    )


@router.post(
    "/invite/{token}/accept", response_model=TokenResponse, status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(register_rate_limit)],
)
async def accept_invite(token: str, request: AcceptInviteRequest, http_request: Request, response: Response, session: AsyncSession = Depends(get_session)) -> TokenResponse:
    """Creates the invitee's account inside the inviting tenant with the invited role and logs
    them in. The email is fixed by the invite - the invitee only chooses a password."""
    native.refuse_in_app(http_request)                     # ADR-0028: finished on the web, before any write
    record = await _invite_by_token(session, token)
    if record is None:
        raise HTTPException(status_code=404, detail="Unknown invitation")
    problem = _invite_problem(record)
    if problem:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail=problem)
    if await session.scalar(select(User).where(User.email == record.email)) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")
    _enforce_password_policy(request.password, record.email)
    _, issued = await join_by_invite(session, http_request, record, password=request.password,
                                     legal_entries=request.legal_acceptance)
    return _token_response(issued, response)


async def join_by_invite(
    session: AsyncSession, http_request: Request, record: TenantInviteRecord, *, password: str | None,
    legal_entries: LegalAcceptance | None, identity: Any | None = None,
) -> tuple[User, IssuedTokens]:
    """The ONE join-a-team path (M73 SL-3): the invite form and a sign-in provider whose verified e-mail is the invited
    one. The account is made inside the inviting tenant with the invited role (the seat was counted against the plan
    when the invite was made). The caller has checked the invite is open and the e-mail free. Commits."""
    legal_versions = await _legal_versions(session, legal_entries, record.tenant_id)
    await release_connection(session)                       # LD-7: reads only so far; no pool connection held during bcrypt
    hashed_password = await hash_password_async(password) if password is not None else await _unusable_hash_async()

    user = User(
        tenant_id=record.tenant_id, email=record.email, hashed_password=hashed_password, role=record.role,
    )
    session.add(user)
    await session.flush()
    verification.mark_verified(user)  # Phase N3: the invite link itself proved the inbox
    record.accepted_at = datetime.now(timezone.utc)
    record.accepted_user_id = user.id
    await write_audit_log(session, record.tenant_id, user.id, "invite_accepted", f"{record.email} as {record.role}")
    if legal_versions is not None:
        await legal_acceptance.accept(session, user, legal_versions, source="invite", request=http_request, require_all=True)
    if identity is not None:
        from app.auth import social
        await social.link_identity(session, user, identity, alert=False)   # the identity this account was made with
    issued = await start_session(session, user, http_request)
    await session.commit()
    await activation.record_step(session, user, "signup")    # AUD-G2.4
    return user, issued


# --- Sessions (Phase C1) -------------------------------------------------------------------------

@router.post("/refresh", response_model=TokenResponse, dependencies=[Depends(refresh_rate_limit)])
async def refresh(request: RefreshRequest, http_request: Request, response: Response, session: AsyncSession = Depends(get_session)) -> TokenResponse:
    """Exchanges a refresh token for a new access + refresh pair (the old refresh token stops
    working). Reusing an already-rotated token revokes the session: log in again."""
    app = native.is_native(http_request)
    # ADR-0028 decision 5.1: the app's token comes only from the body (any cookie is ignored); the web as before.
    presented = request.refresh_token if app else (request.refresh_token or http_request.cookies.get(REFRESH_COOKIE_NAME))
    if not presented:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="No refresh token (cookie or body)")
    try:
        issued = await rotate_refresh_token(session, presented, http_request, channel=NATIVE if app else WEB,
                                            native_enabled=lambda tenant_id: native.allowed(session, tenant_id))
    except NativeSignInDisabled:
        await session.rollback()                            # nothing was written: the same token works once it is on
        raise native.disabled() from None
    if issued is None:
        if app:
            return JSONResponse(status_code=status.HTTP_401_UNAUTHORIZED, content={"detail": "Refresh token is invalid, expired or revoked"})
        # Headers set on `response` are dropped when the handler raises; build the 401 explicitly so the stale
        # cookie is cleared and not re-sent on every later request.
        failed = JSONResponse(status_code=status.HTTP_401_UNAUTHORIZED, content={"detail": "Refresh token is invalid, expired or revoked"})
        _set_refresh_cookie(failed, None)
        return failed
    return _token_response(issued, response)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    response: Response, user: User = Depends(get_current_user), session_id: Optional[int] = Depends(current_session_id),
    session: AsyncSession = Depends(get_session),
) -> None:
    if session_id is not None:
        record = await session.get(UserSessionRecord, session_id)
        if record is not None and record.user_id == user.id:
            await revoke_session(session, record, "logout")
    await write_audit_log(session, user.tenant_id, user.id, "user_logout")
    await session.commit()
    _set_refresh_cookie(response, None)


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
async def logout_everywhere(
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
) -> None:
    """Revokes every session of this user, this one included."""
    count = await revoke_all_sessions(session, user.id, "logout everywhere")
    await write_audit_log(session, user.tenant_id, user.id, "user_logout_all", f"{count} session(s)")
    await session.commit()


class LogoutOthersResponse(BaseModel):
    signed_out: int


@router.post("/logout-others", response_model=LogoutOthersResponse)
async def logout_other_devices(
    user: User = Depends(get_current_user), session_id: Optional[int] = Depends(current_session_id),
    session: AsyncSession = Depends(get_session),
) -> LogoutOthersResponse:
    """A4: ends every other session of this user and keeps this device signed in (for "I signed in somewhere I should
    not have" without having to sign in again here)."""
    if session_id is None:
        raise HTTPException(status_code=400, detail="Sign in again, then try once more")
    count = await revoke_all_sessions(session, user.id, "logout other devices", except_session_id=session_id)
    await write_audit_log(session, user.tenant_id, user.id, "user_logout_others", f"{count} session(s)")
    await session.commit()
    return LogoutOthersResponse(signed_out=count)


@router.get("/sessions", response_model=list[SessionResponse])
async def list_sessions(
    user: User = Depends(get_current_user), session_id: Optional[int] = Depends(current_session_id),
    session: AsyncSession = Depends(get_session),
) -> list[SessionResponse]:
    """This user's live sessions (devices), newest first."""
    rows = await session.scalars(
        select(UserSessionRecord).where(UserSessionRecord.user_id == user.id, UserSessionRecord.revoked_at.is_(None))
        .order_by(UserSessionRecord.last_used_at.desc())
    )
    return [
        SessionResponse(
            id=r.id, current=r.id == session_id, ip_address=r.ip_address, user_agent=r.user_agent,
            created_at=_as_utc(r.created_at).isoformat(), last_used_at=_as_utc(r.last_used_at).isoformat(),
            expires_at=_as_utc(r.expires_at).isoformat(), client_kind=r.client_kind or WEB,
        )
        for r in rows if session_is_live(r)                # A4: past the absolute cap is not a live device either
    ]


@router.delete("/sessions/{target_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_one_session(
    target_id: int, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
) -> None:
    record = await session.get(UserSessionRecord, target_id)
    if record is None or record.user_id != user.id:
        raise HTTPException(status_code=404, detail="Unknown session")
    await revoke_session(session, record, "revoked by user")
    await write_audit_log(session, user.tenant_id, user.id, "session_revoked", f"#{target_id}")
    await session.commit()


# --- Passwords (Phase C2) --------------------------------------------------------------------------

RESET_TTL_MINUTES = 60


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetInfoResponse(BaseModel):
    email_hint: str
    valid: bool
    reason: Optional[str] = None
    # M73 review 3: the sign-in providers linked to this account (their names), so the reset page can show them.
    linked: list[str] = []


class ResetPasswordRequest(BaseModel):
    password: str = Field(min_length=MIN_LENGTH, max_length=MAX_LENGTH)


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=MIN_LENGTH, max_length=MAX_LENGTH)


class ResetLinkResponse(BaseModel):
    reset_url: str
    expires_at: str
    delivered_by_email: bool


def _hash_token(token: str) -> str:
    import hashlib
    return hashlib.sha256(token.encode()).hexdigest()


def _mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    return f"{local[:2]}{'*' * max(1, len(local) - 2)}@{domain}"


def app_link(request: Request, **params: str) -> str:
    from urllib.parse import urlencode

    from app.core.config import FRONTEND_URL
    base = FRONTEND_URL if FRONTEND_URL.startswith("http") else str(request.base_url).rstrip("/") + "/"
    return f"{base}?{urlencode(params)}"


async def _issue_reset(session: AsyncSession, user: User, request: Request, requested_by: Optional[int]) -> tuple[str, PasswordResetRecord]:
    token = secrets.token_urlsafe(32)
    record = PasswordResetRecord(
        user_id=user.id, token_hash=_hash_token(token), requested_ip=request.client.host if request.client else None,
        requested_by=requested_by, expires_at=datetime.now(timezone.utc) + timedelta(minutes=RESET_TTL_MINUTES),
    )
    session.add(record)
    await session.flush()
    return token, record


async def _email_reset_link(session: AsyncSession, user: User, link: str) -> bool:
    """Best effort: send through the tenant's own SMTP alert channel, to the user's address.
    Returns False when there is no such channel or sending fails - never raises."""
    linked = await _linked_labels(session, user.id)          # M73 review 3: name the linked sign-in providers
    linked_note = (f"\n\nThis account can also sign in with: {', '.join(linked)}. If you did not link these, unlink them "
                   "in Settings › Account after the reset." if linked else "")
    from app.alerts.channels import decrypt_config
    from app.alerts.dispatcher import send_email
    channel = await session.scalar(select(AlertChannelRecord).where(
        AlertChannelRecord.tenant_id == user.tenant_id, AlertChannelRecord.channel_type == "EMAIL", AlertChannelRecord.enabled.is_(True),
    ))
    if channel is None:
        from app.notifications import mailer
        return await mailer.send(
            user.email, "Reset your AiAlgoDesk password",
            f"Someone (hopefully you) asked to reset the password for {user.email}.\n\n"
            f"Open this link within {RESET_TTL_MINUTES} minutes to choose a new password:\n{link}\n\n"
            "If you did not ask for this, ignore this email - the link works only once and your password is unchanged."
            + linked_note,
        )
    try:
        config = decrypt_config(channel).model_copy(update={"to_addresses": [user.email]})
        await send_email(
            config, "Reset your AiAlgoDesk password",
            f"Someone (hopefully you) asked to reset the password for {user.email}.\n\n"
            f"Open this link within {RESET_TTL_MINUTES} minutes to choose a new password:\n{link}\n\n"
            "If you did not ask for this, ignore this email - the link works only once and your password is unchanged."
            + linked_note,
        )
        return True
    except Exception:  # noqa: BLE001 - delivery is best effort; the owner path still exists
        return False


@router.post("/password/forgot", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(forgot_rate_limit)])
async def forgot_password(request: ForgotPasswordRequest, http_request: Request, session: AsyncSession = Depends(get_session)) -> dict:
    """Always 202 with the same message, whether or not the email exists (no account enumeration).
    When the user's organisation has an email alert channel the link is sent through it;
    otherwise the organisation owner can generate one from the Team tab."""
    user = await session.scalar(select(User).where(User.email == request.email.lower()))
    if user is not None and user.is_active and await rate_allow("auth_forgot_account", f"u{user.id}", *FORGOT_PER_ACCOUNT):
        token, _ = await _issue_reset(session, user, http_request, None)
        link = app_link(http_request, reset=token)
        delivered = await _email_reset_link(session, user, link)
        await write_audit_log(session, user.tenant_id, user.id, "password_reset_requested", "emailed" if delivered else "no email channel - owner must issue link")
        await session.commit()
    return {"detail": "If that email belongs to an account, a reset link has been sent (or ask your organisation owner for one)."}


async def _reset_by_token(session: AsyncSession, token: str) -> Optional[PasswordResetRecord]:
    return await session.scalar(select(PasswordResetRecord).where(PasswordResetRecord.token_hash == _hash_token(token)))


def _reset_problem(record: PasswordResetRecord) -> Optional[str]:
    if record.used_at is not None:
        return "This reset link has already been used"
    if _as_utc(record.expires_at) <= datetime.now(timezone.utc):
        return "This reset link has expired - request a new one"
    return None


@router.get("/password/reset/{token}", response_model=ResetInfoResponse)
async def reset_info(token: str, session: AsyncSession = Depends(get_session)) -> ResetInfoResponse:
    record = await _reset_by_token(session, token)
    if record is None:
        raise HTTPException(status_code=404, detail="Unknown reset link")
    user = await session.get(User, record.user_id)
    problem = _reset_problem(record)
    return ResetInfoResponse(email_hint=_mask_email(user.email) if user else "", valid=problem is None, reason=problem,
                             linked=await _linked_labels(session, user.id) if user and problem is None else [])


async def _linked_labels(session: AsyncSession, user_id: int) -> list[str]:
    """M73: the names of the sign-in providers linked to an account ("Google", "Facebook")."""
    from app.auth import social
    return [social.get(r.provider).label if social.get(r.provider) else r.provider for r in await social.identities_of(session, user_id)]


@router.post("/password/reset/{token}", response_model=TokenResponse, dependencies=[Depends(login_rate_limit)])
async def reset_password(token: str, request: ResetPasswordRequest, http_request: Request, response: Response, session: AsyncSession = Depends(get_session)) -> TokenResponse:
    """Sets the new password, burns the link, ends every existing session and logs the user in."""
    native.refuse_in_app(http_request)                     # ADR-0028: before the link is burned
    record = await _reset_by_token(session, token)
    if record is None:
        raise HTTPException(status_code=404, detail="Unknown reset link")
    problem = _reset_problem(record)
    if problem:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail=problem)
    user = await session.get(User, record.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="This account is no longer active")
    _enforce_password_policy(request.password, user.email)
    await release_connection(session)                       # LD-7: reads only so far; no pool connection held during bcrypt
    user.hashed_password = await hash_password_async(request.password)
    record.used_at = datetime.now(timezone.utc)
    await revoke_all_sessions(session, user.id, "password reset")
    # M73 review 1: the inbox owner proved himself - a provider linked while the e-mail was unverified is removed.
    from app.auth import social
    await social.drop_identities_linked_unverified(session, user, "password reset")
    await write_audit_log(session, user.tenant_id, user.id, "password_reset_completed")
    issued = await start_session(session, user, http_request)
    await session.commit()
    return _token_response(issued, response)


@router.post("/password/change", response_model=TokenResponse, dependencies=[Depends(password_change_rate_limit)])
async def change_password(
    request: ChangePasswordRequest, http_request: Request, response: Response,
    user: User = Depends(get_current_user), session_id: Optional[int] = Depends(current_session_id),
    session: AsyncSession = Depends(get_session),
) -> TokenResponse:
    """Requires the current password. Every *other* session is ended; this one continues with
    a fresh token pair."""
    # ADR-0028: the kind comes from the current session row, never from the Origin header.
    current_kind = WEB
    if session_id is not None:
        row = await session.get(UserSessionRecord, session_id)
        current_kind = (row.client_kind if row is not None else None) or WEB
    if current_kind == NATIVE and not await native.allowed(session, user.tenant_id):
        raise native.disabled()                             # before any write: change it on the web
    await release_connection(session)                       # LD-7: reads only so far; no pool connection held during bcrypt
    if not await verify_password_async(request.current_password, user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Current password is incorrect")
    if request.current_password == request.new_password:
        raise HTTPException(status_code=400, detail="New password must differ from the current one")
    _enforce_password_policy(request.new_password, user.email)
    user.hashed_password = await hash_password_async(request.new_password)
    count = await revoke_all_sessions(session, user.id, "password changed", except_session_id=session_id)
    await write_audit_log(session, user.tenant_id, user.id, "password_changed", f"{count} other session(s) ended")
    if session_id is not None:
        current = await session.get(UserSessionRecord, session_id)
        if current is not None:
            await revoke_session(session, current, "password changed (rotated)")
    issued = await start_session(session, user, http_request, client_kind=current_kind)
    await session.commit()
    return _token_response(issued, response)


# --- Two-factor authentication (Phase C3) --------------------------------------------------------

mfa_rate_limit = rate_limit("auth_mfa", limit=10, window_seconds=60,
                            message="Too many code attempts from this network. Please wait a minute and try again.")
# A4: the signed-in code checks (step-up, enrol confirm, backup codes, turning it off) are also limited per account, so a
# stolen sign-in cannot guess codes from many networks. The sign-in code check is held by the login lockout instead.
mfa_user_rate_limit = user_rate_limit("auth_mfa_user", limit=10, window_seconds=300,
                                      message="Too many code attempts. Please wait 5 minutes, then enter the current code "
                                              "from your authenticator app.")


class MfaVerifyRequest(BaseModel):
    mfa_token: str
    code: str = Field(min_length=6, max_length=16)


class MfaCodeRequest(BaseModel):
    code: str = Field(min_length=6, max_length=16)


class MfaDisableRequest(BaseModel):
    password: str
    code: str = Field(min_length=6, max_length=16)


class MfaEnrolResponse(BaseModel):
    secret: str
    otpauth_uri: str


class MfaBackupCodesResponse(BaseModel):
    backup_codes: list[str]


class MfaStatusResponse(BaseModel):
    enabled: bool
    enabled_at: Optional[str]
    pending_enrolment: bool
    backup_codes_remaining: int
    session_verified: bool
    required_for_live: bool


@router.post("/mfa/verify", response_model=TokenResponse, dependencies=[Depends(mfa_rate_limit)])
async def mfa_verify_login(request: MfaVerifyRequest, http_request: Request, response: Response, session: AsyncSession = Depends(get_session)) -> TokenResponse:
    """Second login step: the challenge token from /login plus a TOTP or backup code."""
    user_id = mfa.parse_mfa_token(request.mfa_token)
    user = await session.get(User, user_id) if user_id is not None else None
    if user is None or not user.is_active or not user.mfa_enabled:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Login challenge is invalid or expired - start again")
    refused = await refusal(session, user.email, http_request)
    if refused:
        raise HTTPException(status_code=refused.status_code, detail=refused.reason,
                            headers={"Retry-After": str(refused.retry_after)} if refused.retry_after else None)
    if native.is_native(http_request) and not await native.allowed(session, user.tenant_id):
        raise native.disabled()                             # ADR-0028: before verify_code, which can spend a backup code
    ok, method = await mfa.verify_code(session, user, request.code)
    if not ok:
        await record_login_event(session, email=user.email, user=user, success=False, reason="mfa_failed", request=http_request)
        await write_audit_log(session, user.tenant_id, user.id, "mfa_login_failed")
        await session.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authenticator code")
    return await _complete_login(session, user, http_request, f"mfa:{method}", response)


@router.get("/mfa/status", response_model=MfaStatusResponse)
async def mfa_status(
    user: User = Depends(get_current_user), session_id: Optional[int] = Depends(current_session_id),
    session: AsyncSession = Depends(get_session),
) -> MfaStatusResponse:
    current = await session.get(UserSessionRecord, session_id) if session_id is not None else None
    tenant = await session.get(Tenant, user.tenant_id)
    return MfaStatusResponse(
        enabled=user.mfa_enabled, enabled_at=_as_utc(user.mfa_enabled_at).isoformat() if user.mfa_enabled_at else None,
        pending_enrolment=bool(user.mfa_secret_encrypted) and not user.mfa_enabled,
        backup_codes_remaining=await mfa.backup_codes_remaining(session, user.id) if user.mfa_enabled else 0,
        session_verified=bool(current and current.mfa_verified_at),
        required_for_live=bool(tenant and tenant.require_mfa_for_live) or user.role == UserRole.SUPER_ADMIN.value,
    )


@router.post("/mfa/enrol", response_model=MfaEnrolResponse)
async def mfa_enrol(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> MfaEnrolResponse:
    """Starts (or restarts) enrolment: a new secret to add to an authenticator app. Nothing is
    enforced until /mfa/confirm proves the app produces the right codes."""
    if user.mfa_enabled:
        raise HTTPException(status_code=409, detail="Two-factor authentication is already enabled - disable it first to re-enrol")
    secret = mfa.generate_secret()
    mfa.store_secret(user, secret)
    await session.commit()
    return MfaEnrolResponse(secret=secret, otpauth_uri=mfa.provisioning_uri(secret, user.email))


@router.post("/mfa/confirm", response_model=MfaBackupCodesResponse, dependencies=[Depends(mfa_rate_limit), Depends(mfa_user_rate_limit)])
async def mfa_confirm(
    request: MfaCodeRequest, user: User = Depends(get_current_user), session_id: Optional[int] = Depends(current_session_id),
    session: AsyncSession = Depends(get_session),
) -> MfaBackupCodesResponse:
    """Turns MFA on once a code from the freshly enrolled app verifies. Returns the backup codes
    - the only time they are ever shown."""
    if user.mfa_enabled:
        raise HTTPException(status_code=409, detail="Two-factor authentication is already enabled")
    secret = mfa.load_secret(user)
    if not secret:
        raise HTTPException(status_code=400, detail="Start enrolment first")
    if not mfa.accept_totp(user, secret, request.code):
        raise HTTPException(status_code=400, detail="That code did not match - check the app's clock and try the next code")
    user.mfa_enabled = True
    user.mfa_enabled_at = datetime.now(timezone.utc)
    codes = await mfa.issue_backup_codes(session, user)
    if session_id is not None:
        current = await session.get(UserSessionRecord, session_id)
        if current is not None:
            current.mfa_verified_at = datetime.now(timezone.utc)
    await write_audit_log(session, user.tenant_id, user.id, "mfa_enabled")
    await session.commit()
    return MfaBackupCodesResponse(backup_codes=codes)


@router.post("/mfa/step-up", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(mfa_rate_limit), Depends(mfa_user_rate_limit)])
async def mfa_step_up(
    request: MfaCodeRequest, user: User = Depends(get_current_user), session_id: Optional[int] = Depends(current_session_id),
    session: AsyncSession = Depends(get_session),
) -> None:
    """Marks the current session as two-factor verified (for a session that logged in before
    MFA was enabled, or after a refresh on a device that never entered a code)."""
    if not user.mfa_enabled:
        raise HTTPException(status_code=400, detail="Two-factor authentication is not enabled")
    ok, method = await mfa.verify_code(session, user, request.code)
    if not ok:
        await write_audit_log(session, user.tenant_id, user.id, "mfa_step_up_failed")
        await session.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authenticator code")
    current = await session.get(UserSessionRecord, session_id) if session_id is not None else None
    if current is None:
        raise HTTPException(status_code=400, detail="No login session to verify")
    current.mfa_verified_at = datetime.now(timezone.utc)
    await write_audit_log(session, user.tenant_id, user.id, "mfa_step_up", method)
    await session.commit()


@router.post("/mfa/backup-codes", response_model=MfaBackupCodesResponse, dependencies=[Depends(mfa_rate_limit), Depends(mfa_user_rate_limit)])
async def mfa_regenerate_backup_codes(
    request: MfaCodeRequest, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
) -> MfaBackupCodesResponse:
    if not user.mfa_enabled:
        raise HTTPException(status_code=400, detail="Two-factor authentication is not enabled")
    secret = mfa.load_secret(user)
    if not secret or not mfa.accept_totp(user, secret, request.code):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authenticator code")
    codes = await mfa.issue_backup_codes(session, user)
    await write_audit_log(session, user.tenant_id, user.id, "mfa_backup_codes_regenerated")
    await session.commit()
    return MfaBackupCodesResponse(backup_codes=codes)


@router.post("/mfa/disable", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(mfa_rate_limit), Depends(mfa_user_rate_limit)])
async def mfa_disable(
    request: MfaDisableRequest, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
) -> None:
    """Needs the password *and* a current code, so neither a stolen session nor a stolen
    password alone can switch the second factor off."""
    if not user.mfa_enabled:
        raise HTTPException(status_code=400, detail="Two-factor authentication is not enabled")
    await release_connection(session)                       # LD-7: reads only so far; no pool connection held during bcrypt
    if not await verify_password_async(request.password, user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Password is incorrect")
    ok, _ = await mfa.verify_code(session, user, request.code)
    if not ok:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authenticator code")
    if user.role == UserRole.SUPER_ADMIN.value:
        raise HTTPException(status_code=409, detail="Platform administrators must keep two-factor authentication on")
    user.mfa_enabled = False
    user.mfa_secret_encrypted = None
    user.mfa_enabled_at = None
    await mfa.issue_backup_codes(session, user)  # replaces the set...
    from app.db.models import MfaBackupCodeRecord
    for record in await session.scalars(select(MfaBackupCodeRecord).where(MfaBackupCodeRecord.user_id == user.id)):
        await session.delete(record)  # ...then removes it entirely
    await write_audit_log(session, user.tenant_id, user.id, "mfa_disabled")
    await session.commit()


# --- Login history (Phase C4) ------------------------------------------------------------------

class LoginEventResponse(BaseModel):
    id: int
    success: bool
    reason: str
    ip_address: Optional[str]
    user_agent: Optional[str]
    created_at: str


@router.get("/login-history", response_model=list[LoginEventResponse])
async def login_history(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> list[LoginEventResponse]:
    """The last attempts to log in as *you* - successes and failures alike, with where from."""
    rows = await session.scalars(
        select(LoginEventRecord).where(LoginEventRecord.email == user.email.lower())
        .order_by(LoginEventRecord.id.desc()).limit(HISTORY_LIMIT)
    )
    return [
        LoginEventResponse(id=r.id, success=r.success, reason=r.reason, ip_address=r.ip_address, user_agent=r.user_agent,
                           created_at=_as_utc(r.created_at).isoformat())
        for r in rows
    ]
