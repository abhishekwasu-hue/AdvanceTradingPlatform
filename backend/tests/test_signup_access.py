"""Sign-up access order (docs/owner-orders/ATP_ORDER_SIGNUP.md): the three modes (Closed / Code / Open) stored only in
`self_signup` + `beta_cohort_gate`; request -> approve -> single-use invite link -> the person's OWN new organisation;
expiry; deny sends nothing; no enumeration; CAPTCHA when set up; the beta cohort cap still enforced; team invites
unchanged; the admin writes audited; the migration additive on the one head."""
import asyncio
import importlib.util
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.auth import captcha
from app.auth import routes as auth_routes
from app.auth.invite_requests import ACCEPTED, SIGN_UP_OPEN
from app.auth.signup_access import DEFAULT_INVITE_DAYS, INVALID_LINK
from app.core import config
from app.core import rate_limit as core_rate_limit
from app.db.models import AuditLogRecord, InviteRequestRecord, SignupInvitationRecord, Tenant, User
from app.notifications import mailer
from tests.test_admin_api import _admin
from tests.test_auth_api import _session_factory, client
from tests.test_phase_n_hardening import _reset_controls

PASSWORD = "".join(["S3cur", "3Pass!"])
ACCESS = "/api/admin/signup-access"
REQUESTS = "/api/admin/invite-requests"
BACKEND = Path(__file__).resolve().parents[1]
MIGRATION = BACKEND / "alembic" / "versions" / "c8e2f4a6b9d1_signup_invitations.py"


def _run(coro):
    return asyncio.run(coro)


def _uid() -> str:
    return uuid.uuid4().hex[:8]


class Outbox:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send(self, to: str, subject: str, body: str, headers=None) -> bool:
        self.sent.append((to, subject, body))
        return True

    def to(self, email: str) -> list[tuple[str, str, str]]:
        return [m for m in self.sent if m[0] == email]


@pytest.fixture()
def admin():
    for name in ("auth_invite_request", "auth_signup_invitation", "auth_register"):
        core_rate_limit.reset(name)
    _reset_controls()
    headers, _ = _admin(f"signup-admin-{_uid()}@example.com")
    yield headers
    _reset_controls()


@pytest.fixture()
def outbox(monkeypatch):
    box = Outbox()
    monkeypatch.setattr(mailer, "configured", lambda: True)
    monkeypatch.setattr(mailer, "send", box.send)
    return box


def _mode(headers, mode: str, days: int = DEFAULT_INVITE_DAYS) -> dict:
    r = client.put(ACCESS, headers=headers, json={"mode": mode, "invite_days": days})
    assert r.status_code == 200, r.text
    return r.json()


def _ask(email: str, **extra) -> object:
    return client.post("/api/auth/invite-request", json={"email": email, **extra})


def _request_id(email: str) -> int:
    async def go():
        async with _session_factory() as session:
            return await session.scalar(select(InviteRequestRecord.id).where(InviteRequestRecord.email == email)
                                        .order_by(InviteRequestRecord.id.desc()))
    return _run(go())


def _token(link: str) -> str:
    return link.split("signup_invite=", 1)[1]


def _audit(action: str) -> list[str]:
    async def go():
        async with _session_factory() as session:
            return list((await session.scalars(select(AuditLogRecord.detail).where(AuditLogRecord.event == action))).all())
    return _run(go())


def _user(email: str) -> User | None:
    async def go():
        async with _session_factory() as session:
            return await session.scalar(select(User).where(User.email == email))
    return _run(go())


# --- the setting -------------------------------------------------------------------------------------------------

def test_the_three_modes_are_stored_only_in_the_two_flags(admin):
    flags = lambda: client.get("/api/admin/controls/flags", headers=admin).json()     # noqa: E731
    def on(name):
        listing = flags()
        rows = listing["flags"] if isinstance(listing, dict) and "flags" in listing else listing
        entry = rows[name] if isinstance(rows, dict) else next(r for r in rows if r["name"] == name)
        return entry["on"]
    assert client.get(ACCESS, headers=admin).json()["mode"] == "open"        # code defaults: self_signup ON, gate OFF
    assert _mode(admin, "code")["mode"] == "code" and on("self_signup") and on("beta_cohort_gate")
    assert client.get("/api/auth/sign-up-open").json()["mode"] == "code"
    assert _mode(admin, "closed")["mode"] == "closed" and not on("self_signup") and on("beta_cohort_gate")   # gate kept
    assert client.get("/api/auth/sign-up-open").json() == {"open": False, "mode": "closed", "captcha": None, "mail": False, "help": None}
    view = _mode(admin, "open", days=3)
    assert view["mode"] == "open" and view["invite_days"] == 3 and on("self_signup") and not on("beta_cohort_gate")
    assert any("mode closed -> open; invite days 7 -> 3" in d for d in _audit("signup_access_set"))
    assert client.put(ACCESS, headers=admin, json={"mode": "open", "invite_days": 31}).status_code == 422
    assert client.put(ACCESS, headers=admin, json={"mode": "everyone"}).status_code == 422


def test_the_setting_and_the_approvals_are_super_admin_only(admin):
    owner = {"Authorization": f"Bearer {client.post('/api/auth/register', json={'email': f'o-{_uid()}@example.com', 'password': PASSWORD}).json()['access_token']}"}
    assert client.get(ACCESS, headers=owner).status_code == 403
    assert client.put(ACCESS, headers=owner, json={"mode": "open"}).status_code == 403
    assert client.post(f"{REQUESTS}/1/approve", headers=owner).status_code == 403
    assert client.post(f"{REQUESTS}/1/deny", headers=owner).status_code == 403
    assert client.post(f"{ACCESS}/invitations/1/revoke").status_code in (401, 403)


# --- Closed: request -> approve -> link -> own organisation --------------------------------------------------------

def test_closed_request_approve_link_creates_own_organisation_and_signs_in(admin, outbox):
    _mode(admin, "closed")
    email = f"prospect-{_uid()}@example.com"
    assert client.post("/api/auth/register", json={"email": email, "password": PASSWORD}).status_code == 403
    r = _ask(email.upper(), name="  Ravi  ", note="A friend")
    assert r.status_code == 202 and r.json() == {"message": ACCEPTED}
    assert [m[1] for m in outbox.to(email)] == ["We received your AiAlgoDesk request"]
    # the same address again: the same answer, no second mail (no enumeration)
    again = _ask(email)
    assert again.status_code == 202 and again.json() == r.json() and len(outbox.to(email)) == 1

    rid = _request_id(email)
    approved = client.post(f"{REQUESTS}/{rid}/approve", headers=admin)
    assert approved.status_code == 200, approved.text
    body = approved.json()
    assert body["mailed"] is True and "signup_invite=" in body["link"]
    assert body["request"]["status"] == "invited" and body["request"]["name"] == "Ravi"
    assert body["request"]["invitation"]["state"] == "pending" and body["request"]["invitation"]["mailed"] is True
    mails = outbox.to(email)
    assert mails[-1][1] == "Your AiAlgoDesk invite" and body["link"] in mails[-1][2]
    token = _token(body["link"])

    info = client.get(f"/api/auth/signup-invitation/{token}").json()
    assert info == {"valid": True, "email": email, "reason": None}
    inviter_tenant = client.get("/api/auth/me", headers=admin).json()["tenant_id"]
    made = client.post(f"/api/auth/signup-invitation/{token}/accept", json={"password": PASSWORD})
    assert made.status_code == 201, made.text
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {made.json()['access_token']}"}).json()
    assert me["email"] == email and me["role"] == "OWNER" and me["tenant_id"] != inviter_tenant
    assert me["email_verified"] is True                                     # the link was mailed to this address
    login = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert login.status_code == 200 and login.json()["access_token"]

    # single use
    assert client.get(f"/api/auth/signup-invitation/{token}").json() == {"valid": False, "email": None, "reason": INVALID_LINK}
    assert client.post(f"/api/auth/signup-invitation/{token}/accept", json={"password": PASSWORD}).status_code == 410
    assert any(f"request {rid}" in d for d in _audit("invite_request_approved"))
    assert _audit("signup_invitation_used")


def test_mail_not_set_up_answers_the_link_to_copy(admin, monkeypatch):
    _mode(admin, "closed")
    monkeypatch.setattr(mailer, "configured", lambda: False)
    email = f"nomail-{_uid()}@example.com"
    _ask(email)
    view = client.get(ACCESS, headers=admin).json()
    assert view["mail_ready"] is False
    body = client.post(f"{REQUESTS}/{_request_id(email)}/approve", headers=admin).json()
    assert body["mailed"] is False and body["link"]
    made = client.post(f"/api/auth/signup-invitation/{_token(body['link'])}/accept", json={"password": PASSWORD})
    assert made.status_code == 201
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {made.json()['access_token']}"}).json()
    assert me["email_verified"] is False                                    # not proven by a mail: the usual check


def test_deny_sends_nothing(admin, outbox):
    _mode(admin, "closed")
    email = f"denied-{_uid()}@example.com"
    _ask(email)
    before = len(outbox.to(email))
    r = client.post(f"{REQUESTS}/{_request_id(email)}/deny", headers=admin)
    assert r.status_code == 200 and r.json()["status"] == "dismissed" and r.json()["invitation"] is None
    assert len(outbox.to(email)) == before and _audit("invite_request_denied")


def test_the_link_expires_and_can_be_resent_or_revoked(admin, outbox):
    _mode(admin, "closed", days=2)
    email = f"expiry-{_uid()}@example.com"
    _ask(email)
    body = client.post(f"{REQUESTS}/{_request_id(email)}/approve", headers=admin).json()
    token, inv_id = _token(body["link"]), body["request"]["invitation"]["id"]

    async def check_expiry_and_age():
        async with _session_factory() as session:
            row = await session.get(SignupInvitationRecord, inv_id)
            exp = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=UTC)
            assert timedelta(days=1, hours=23) < exp - datetime.now(UTC) <= timedelta(days=2)
            row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
            await session.commit()
    _run(check_expiry_and_age())
    assert client.get(f"/api/auth/signup-invitation/{token}").json()["valid"] is False
    assert client.post(f"/api/auth/signup-invitation/{token}/accept", json={"password": PASSWORD}).status_code == 410

    resent = client.post(f"{ACCESS}/invitations/{inv_id}/resend", headers=admin)
    assert resent.status_code == 200 and resent.json()["state"] == "pending" and resent.json()["link"]
    new_token = _token(resent.json()["link"])
    assert new_token != token and client.get(f"/api/auth/signup-invitation/{token}").json()["valid"] is False
    assert client.get(f"/api/auth/signup-invitation/{new_token}").json()["valid"] is True
    revoked = client.post(f"{ACCESS}/invitations/{inv_id}/revoke", headers=admin)
    assert revoked.status_code == 200 and revoked.json()["state"] == "revoked"
    assert client.get(f"/api/auth/signup-invitation/{new_token}").json()["valid"] is False
    assert client.post(f"{ACCESS}/invitations/{inv_id}/resend", headers=admin).status_code == 409
    assert _audit("signup_invitation_resent") and _audit("signup_invitation_revoked")


def test_unknown_tokens_get_the_same_answer(admin):
    for token in ("nope", "x" * 43, "a" * 300):
        assert client.get(f"/api/auth/signup-invitation/{token}").json() == {"valid": False, "email": None, "reason": INVALID_LINK}


# --- Code and Open; beta codes ------------------------------------------------------------------------------------

def _beta_code(headers) -> str:
    r = client.post("/api/admin/beta/invite-codes", headers=headers, json={"max_uses": 1})
    assert r.status_code == 201, r.text
    return r.json()["code"]


def test_code_mode_requires_the_code_and_accepts_a_request(admin):
    _mode(admin, "code")
    email = f"code-{_uid()}@example.com"
    no_code = client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
    assert no_code.status_code == 403 and no_code.json()["detail"]["code"] == "beta_invite_required"
    ok = client.post("/api/auth/register", json={"email": email, "password": PASSWORD, "invite_code": _beta_code(admin)})
    assert ok.status_code == 201
    assert _ask(f"code-ask-{_uid()}@example.com").status_code == 202     # the request form also works in Code mode


def test_closed_mode_accepts_a_valid_beta_code(admin):
    _mode(admin, "closed")
    email = f"closed-code-{_uid()}@example.com"
    bad = client.post("/api/auth/register", json={"email": email, "password": PASSWORD, "invite_code": "AAAA-BBBB-CCCC-DDDD"})
    assert bad.status_code == 403 and bad.json()["detail"]["code"] == "beta_invite_invalid"
    ok = client.post("/api/auth/register", json={"email": email, "password": PASSWORD, "invite_code": _beta_code(admin)})
    assert ok.status_code == 201


def test_open_mode_is_the_form_and_the_request_says_create_an_account(admin):
    _mode(admin, "open")
    assert client.post("/api/auth/register", json={"email": f"open-{_uid()}@example.com", "password": PASSWORD}).status_code == 201
    r = _ask(f"open-ask-{_uid()}@example.com")
    assert r.status_code == 409 and r.json()["detail"] == SIGN_UP_OPEN


def test_cohort_cap_still_enforced_for_codes(admin, monkeypatch):
    from app.beta import invites
    _mode(admin, "closed")

    async def full(session):
        return 0
    monkeypatch.setattr(invites, "effective_cap", full)
    r = client.post("/api/auth/register", json={"email": f"cap-{_uid()}@example.com", "password": PASSWORD,
                                                "invite_code": _beta_code(admin)})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "beta_cohort_full"


# --- CAPTCHA ------------------------------------------------------------------------------------------------------

def test_captcha_required_on_create_account_and_request_when_set_up(admin, monkeypatch):
    monkeypatch.setattr(config, "CAPTCHA_PROVIDER", "turnstile")
    monkeypatch.setattr(config, "CAPTCHA_SECRET", "test-secret")
    monkeypatch.setattr(config, "CAPTCHA_SITE_KEY", "site-key-public")
    seen: list[str | None] = []

    async def check(token, ip, client_=None):
        seen.append(token)
        return "ok" if token == "good" else "bad"
    monkeypatch.setattr(captcha, "check", check)
    assert client.get("/api/auth/sign-up-open").json()["captcha"] == {"provider": "turnstile", "site_key": "site-key-public"}
    email = f"cap-form-{_uid()}@example.com"
    assert client.post("/api/auth/register", json={"email": email, "password": PASSWORD}).status_code == 403
    assert client.post("/api/auth/register", json={"email": email, "password": PASSWORD, "captcha_token": "bad"}).status_code == 403
    assert client.post("/api/auth/register", json={"email": email, "password": PASSWORD, "captcha_token": "good"}).status_code == 201
    _mode(admin, "closed")
    asked = f"cap-ask-{_uid()}@example.com"
    assert _ask(asked).status_code == 403 and _request_id(asked) is None
    assert _ask(asked, captcha_token="good").status_code == 202
    assert seen.count("good") == 2


def test_no_captcha_when_not_set_up(admin):
    assert captcha.signup_configured() is False
    assert client.get("/api/auth/sign-up-open").json()["captcha"] is None


# --- team invites unchanged; legacy sign-up-open shape kept --------------------------------------------------------

def test_team_invites_are_unchanged(admin):
    """A team invite still joins the INVITER's organisation, also while sign-up is Closed."""
    from tests.test_team_api import _accept, _invite, _owner
    owner, me = _owner(f"team-owner-{_uid()}@example.com")
    _mode(admin, "closed")
    created = _invite(owner, f"mate-{_uid()}@example.com")
    assert created.status_code == 201, created.text
    joined = _accept(created.json()["invite_url"])
    assert joined.status_code in (200, 201), joined.text
    mate = client.get("/api/auth/me", headers={"Authorization": f"Bearer {joined.json()['access_token']}"}).json()
    assert mate["tenant_id"] == me["tenant_id"]


def test_invitation_sign_up_does_not_need_the_self_signup_flag_in_code(admin, outbox, monkeypatch):
    """The admin-approved link works whatever the setting is - even in Code mode, without a beta code."""
    _mode(admin, "code")
    email = f"code-invite-{_uid()}@example.com"
    _ask(email)
    body = client.post(f"{REQUESTS}/{_request_id(email)}/approve", headers=admin).json()
    made = client.post(f"/api/auth/signup-invitation/{_token(body['link'])}/accept", json={"password": PASSWORD})
    assert made.status_code == 201, made.text

    async def tenants():
        async with _session_factory() as session:
            user = await session.scalar(select(User).where(User.email == email))
            return await session.get(Tenant, user.tenant_id)
    assert _run(tenants()).name == email
    assert auth_routes  # the module is the one sign-up path


def test_approve_refuses_an_address_that_has_an_account(admin):
    _mode(admin, "open")
    email = f"taken-{_uid()}@example.com"
    client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
    _mode(admin, "closed")
    _ask(email)
    assert client.post(f"{REQUESTS}/{_request_id(email)}/approve", headers=admin).status_code == 409


# --- migration -----------------------------------------------------------------------------------------------------

def _module(name: str):
    spec = importlib.util.spec_from_file_location(name, MIGRATION)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_the_migration_is_additive_rollback_safe_and_the_one_head():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from scripts.migration_rollback_safety import lint, risky_operations
    module = _module("signup_invitations_migration")
    assert module.revision == "c8e2f4a6b9d1" and module.down_revision == "e3a5c7e9f1b2" and module.ROLLBACK_SAFE is True
    assert risky_operations(MIGRATION.read_text(encoding="utf-8")) == []
    assert not [p for p in lint() if p.startswith(MIGRATION.name)]
    script = ScriptDirectory.from_config(Config(str(BACKEND / "alembic.ini")))
    heads = script.get_heads()
    assert len(heads) == 1 and "c8e2f4a6b9d1" in {r.revision for r in script.walk_revisions("base", heads[0])}


def test_the_migration_runs_up_and_down_on_sqlite(tmp_path):
    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    module = _module("signup_invitations_migration_run")
    eng = sa.create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    with eng.begin() as conn:
        conn.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
        conn.execute(sa.text("CREATE TABLE invite_requests (id INTEGER PRIMARY KEY, email VARCHAR(320))"))
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            module.upgrade()
            names = set(sa.inspect(conn).get_table_names())
            assert "signup_invitations" in names
            assert "name" in {c["name"] for c in sa.inspect(conn).get_columns("invite_requests")}
            module.downgrade()
            assert "signup_invitations" not in set(sa.inspect(conn).get_table_names())


# --- mail not set up: a public boolean, and the support desk's own contact instead of a promised e-mail -------------

def test_sign_up_open_says_whether_mail_is_set_up_and_never_a_secret(admin, monkeypatch):
    from app.support import desk
    monkeypatch.setattr(config, "PLATFORM_SMTP_HOST", "smtp.internal.example")
    monkeypatch.setattr(config, "PLATFORM_SMTP_FROM", "noreply@example.com")
    on = client.get("/api/auth/sign-up-open")
    assert on.json()["mail"] is True and on.json()["help"] is None
    assert "smtp.internal.example" not in on.text and "noreply@example.com" not in on.text
    monkeypatch.setattr(config, "PLATFORM_SMTP_HOST", "")
    assert client.get("/api/auth/sign-up-open").json()["mail"] is False

    async def contact(session, now=None):
        return {"configured": True, "market_open": True, "next_open": None, "whatsapp_url": "https://wa.me/911234567890",
                "email": "help@example.com"}
    monkeypatch.setattr(desk, "contact", contact)
    body = client.get("/api/auth/sign-up-open").json()
    assert body["mail"] is False and body["help"]["whatsapp_url"] == "https://wa.me/911234567890"

    async def none_set(session, now=None):
        return {"configured": False, "market_open": True, "next_open": None, "whatsapp_url": None, "email": None}
    monkeypatch.setattr(desk, "contact", none_set)
    assert client.get("/api/auth/sign-up-open").json()["help"] is None
