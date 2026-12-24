"""ADR-0028 B1 server part (owner approved 24 Dec): sign-in from the Android app, behind `native_app_signin` (OFF)."""
import asyncio
import logging
import uuid

import pyotp
import pytest
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select

from app.auth import native
from app.auth import sessions as sess
from app.core import config, rate_limit
from app.db.models import AuditLogRecord, LoginEventRecord, User, UserSessionRecord
from tests.test_amw2_watchlists import _set_flag
from tests.test_auth_api import _session_factory, client

APP = "https://localhost"
APP_H = {"Origin": APP}
PW = "S3cur3Pass!"


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _app_origin(monkeypatch):
    monkeypatch.setattr(config, "NATIVE_APP_ORIGINS", [APP])
    rate_limit.reset()
    yield
    rate_limit.reset()


def _user(tag: str) -> tuple[str, int]:
    email = f"n28-{tag}-{uuid.uuid4().hex[:6]}@example.com"
    r = client.post("/api/auth/register", json={"email": email, "password": PW})
    assert r.status_code == 201, r.text
    tenant = client.get("/api/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).json()["tenant_id"]
    return email, tenant


def _login(email: str, headers=None):
    return client.post("/api/auth/login", json={"email": email, "password": PW}, headers=headers or {})


async def _session_of(token: str) -> UserSessionRecord:
    async with _session_factory() as s:
        return await s.scalar(select(UserSessionRecord).where(UserSessionRecord.refresh_token_hash == sess.hash_refresh_token(token)))


async def _count(model, *where) -> int:
    async with _session_factory() as s:
        return int(await s.scalar(select(func.count()).select_from(model).where(*where)) or 0)


def _me(access: str) -> int:
    return client.get("/api/auth/me", headers={"Authorization": f"Bearer {access}"}).status_code


# --- config ----------------------------------------------------------------------------------------------------------

def test_config_defaults_and_origin_rules():
    assert config.NATIVE_REFRESH_TOKEN_DAYS == 14 and config.NATIVE_SESSION_MAX_DAYS == 30
    ok = config.native_origin_problems(["https://localhost"], ["https://aialgodesk.tech"], "/")
    assert ok == []
    for bad in ("*", "null", "http://localhost", "https://localhost/app", "https://localhost?x=1", "https://u:p@localhost",
                "https://localhost#f"):
        assert config.native_origin_problems([bad], ["https://aialgodesk.tech"], "/"), bad
    # equal to a web origin after normalising (case, default port, trailing slash)
    assert config.native_origin_problems(["https://AIALGODESK.tech:443/"], ["https://aialgodesk.tech"], "/")
    assert config.native_origin_problems(["https://app.example"], [], "https://APP.example/dashboard")
    # a relative FRONTEND_URL (the default "/") is skipped, not compared or refused
    assert config.native_origin_problems(["https://localhost"], [], "/") == []
    probs = config.config_problems(environment="production", jwt_secret="x" * 40, secrets_key="k", allowed_origins=["https://a.b"],
                                   metrics_token="m", email_verification_required=False, smtp_host="",
                                   native_app_origins=["https://a.b"], frontend_url="/")
    assert any("NATIVE_APP_ORIGINS" in p for p in probs)


def test_cors_never_allows_credentials_and_exposes_the_read_headers():
    from app.main import app
    cors = next(m for m in app.user_middleware if m.cls is CORSMiddleware)
    assert cors.kwargs["allow_credentials"] is False
    for h in ("X-Request-ID", "X-Content-SHA256", "X-Export-Rows", "X-Audit-Chain-Intact", "Content-Disposition"):
        assert h in cors.kwargs["expose_headers"]
    assert set(config.ALLOWED_ORIGINS) <= set(cors.kwargs["allow_origins"])


def test_no_request_is_native_without_configured_origins(monkeypatch):
    monkeypatch.setattr(config, "NATIVE_APP_ORIGINS", [])
    email, _ = _user("empty")
    r = _login(email, APP_H)
    assert r.status_code == 200 and "set-cookie" in {k.lower() for k in r.headers}


# --- flag off (the kill switch) --------------------------------------------------------------------------------------

def test_flag_off_login_is_refused_with_no_session_and_no_failure():
    email, _ = _user("off")
    async def uid():
        async with _session_factory() as s:
            return await s.scalar(select(User.id).where(User.email == email))
    user_id = _run(uid())
    before = _run(_count(UserSessionRecord, UserSessionRecord.user_id == user_id))
    audits = _run(_count(AuditLogRecord, AuditLogRecord.user_id == user_id))
    r = _login(email, APP_H)
    assert r.status_code == 403 and r.json()["detail"] == native.NATIVE_DISABLED
    assert "set-cookie" not in {k.lower() for k in r.headers}
    assert _run(_count(UserSessionRecord, UserSessionRecord.user_id == user_id)) == before
    assert _run(_count(AuditLogRecord, AuditLogRecord.user_id == user_id)) == audits
    assert _run(_count(LoginEventRecord, LoginEventRecord.email == email, LoginEventRecord.reason == "native_disabled")) == 1
    from app.auth.lockout import REFUSED_REASONS
    assert "native_disabled" in REFUSED_REASONS


def test_refused_flows_finish_on_the_web():
    r = client.post("/api/auth/register", json={"email": f"n28-reg-{uuid.uuid4().hex[:6]}@example.com", "password": PW}, headers=APP_H)
    assert r.status_code == 403 and r.json()["detail"] == native.FINISH_ON_WEB
    assert client.post("/api/auth/invite/whatever/accept", json={"password": PW}, headers=APP_H).json()["detail"] == native.FINISH_ON_WEB
    assert client.post("/api/auth/password/reset/whatever", json={"password": PW}, headers=APP_H).json()["detail"] == native.FINISH_ON_WEB
    # the same calls from the web reach their own checks (unknown invite / link), so nothing about them changed
    assert client.post("/api/auth/invite/whatever/accept", json={"password": PW}).status_code == 404


# --- flag on -----------------------------------------------------------------------------------------------------------

def test_app_login_gets_a_body_token_no_cookie_and_a_native_session():
    email, tenant = _user("on")
    _set_flag(native.FLAG, tenant, on=True)
    try:
        r = _login(email, APP_H)
        assert r.status_code == 200, r.text
        assert "set-cookie" not in {k.lower() for k in r.headers}
        token = r.json()["refresh_token"]
        row = _run(_session_of(token))
        assert row.client_kind == "native"
        days = (sess._as_utc(row.expires_at) - sess._as_utc(row.created_at)).total_seconds() / 86400
        assert 13.99 < days <= 14.0
        listed = client.get("/api/auth/sessions", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).json()
        assert [s["client_kind"] for s in listed if s["current"]] == ["native"]
        # refresh from the app: body only, a cookie alone is not read
        nxt = client.post("/api/auth/refresh", json={"refresh_token": token}, headers=APP_H)
        assert nxt.status_code == 200 and "set-cookie" not in {k.lower() for k in nxt.headers}
        client.cookies.set("atp_refresh", nxt.json()["refresh_token"], path="/api")
        assert client.post("/api/auth/refresh", json={}, headers=APP_H).status_code == 401
        client.cookies.clear()
        # logout ends it at once
        acc = nxt.json()["access_token"]
        assert client.post("/api/auth/logout", headers={"Authorization": f"Bearer {acc}"}).status_code == 204
        assert _me(acc) == 401
    finally:
        _set_flag(native.FLAG, tenant, on=False)


def test_kill_switch_on_refresh_keeps_the_token():
    email, tenant = _user("kill")
    _set_flag(native.FLAG, tenant, on=True)
    token = _login(email, APP_H).json()["refresh_token"]
    _set_flag(native.FLAG, tenant, on=False)
    r = client.post("/api/auth/refresh", json={"refresh_token": token}, headers=APP_H)
    assert r.status_code == 403 and r.json()["detail"] == native.NATIVE_DISABLED
    row = _run(_session_of(token))
    assert row is not None and row.revoked_at is None            # not used up, nothing rotated
    _set_flag(native.FLAG, tenant, on=True)
    try:
        assert client.post("/api/auth/refresh", json={"refresh_token": token}, headers=APP_H).status_code == 200
    finally:
        _set_flag(native.FLAG, tenant, on=False)


def test_channel_binding_revokes_a_crossing_token():
    email, tenant = _user("chan")
    _set_flag(native.FLAG, tenant, on=True)
    try:
        app_token = _login(email, APP_H).json()["refresh_token"]
        assert client.post("/api/auth/refresh", json={"refresh_token": app_token}).status_code == 401      # on the web
        assert _run(_session_of(app_token)).revoked_at is not None
        web_token = _login(email).json()["refresh_token"]
        client.cookies.clear()
        assert client.post("/api/auth/refresh", json={"refresh_token": web_token}, headers=APP_H).status_code == 401
        assert _run(_session_of(web_token)).revoked_at is not None
        assert _run(_count(AuditLogRecord, AuditLogRecord.event == "refresh_token_wrong_channel")) >= 2
    finally:
        _set_flag(native.FLAG, tenant, on=False)


def test_native_session_never_passes_its_absolute_cap():
    email, tenant = _user("cap")
    _set_flag(native.FLAG, tenant, on=True)
    try:
        token = _login(email, APP_H).json()["refresh_token"]
        row = _run(_session_of(token))
        from datetime import timedelta

        from sqlalchemy import update

        async def old():
            async with _session_factory() as s:
                await s.execute(update(UserSessionRecord).where(UserSessionRecord.id == row.id).values(
                    created_at=sess._utcnow() - timedelta(days=29, hours=23)))
                await s.commit()
        _run(old())
        nxt = client.post("/api/auth/refresh", json={"refresh_token": token}, headers=APP_H)
        assert nxt.status_code == 200
        after = _run(_session_of(nxt.json()["refresh_token"]))
        assert sess._as_utc(after.expires_at) <= sess._as_utc(after.created_at) + timedelta(days=30, seconds=1)

        async def past():
            async with _session_factory() as s:
                await s.execute(update(UserSessionRecord).where(UserSessionRecord.id == row.id).values(
                    created_at=sess._utcnow() - timedelta(days=31)))
                await s.commit()
        _run(past())
        assert client.post("/api/auth/refresh", json={"refresh_token": nxt.json()["refresh_token"]}, headers=APP_H).status_code == 401
    finally:
        _set_flag(native.FLAG, tenant, on=False)


def test_password_change_takes_the_kind_from_the_session_row():
    email, tenant = _user("pw")
    web = _login(email).json()
    client.cookies.clear()
    r = client.post("/api/auth/password/change", json={"current_password": PW, "new_password": "N3wPass!word9"},
                    headers={"Authorization": f"Bearer {web['access_token']}", **APP_H})
    assert r.status_code == 200, r.text
    assert _run(_session_of(r.json()["refresh_token"])).client_kind == "web"     # a forged app Origin stays web
    # a native session with the flag off: refused before any write
    _set_flag(native.FLAG, tenant, on=True)
    app = client.post("/api/auth/login", json={"email": email, "password": "N3wPass!word9"}, headers=APP_H).json()
    _set_flag(native.FLAG, tenant, on=False)
    refused = client.post("/api/auth/password/change", json={"current_password": "N3wPass!word9", "new_password": "Th1rdPass!word"},
                          headers={"Authorization": f"Bearer {app['access_token']}", **APP_H})
    assert refused.status_code == 403 and refused.json()["detail"] == native.NATIVE_DISABLED
    assert _login(email).status_code == 401                      # the password did not change (PW is not it any more)
    assert client.post("/api/auth/login", json={"email": email, "password": "N3wPass!word9"}).status_code == 200


def test_mfa_verify_with_the_flag_off_spends_no_backup_code():
    email, tenant = _user("mfa")
    headers = {"Authorization": f"Bearer {_login(email).json()['access_token']}"}
    secret = client.post("/api/auth/mfa/enrol", headers=headers).json()["secret"]
    codes = client.post("/api/auth/mfa/confirm", headers=headers, json={"code": pyotp.TOTP(secret).now()}).json()["backup_codes"]
    _set_flag(native.FLAG, tenant, on=True)
    challenge = _login(email, APP_H).json()
    _set_flag(native.FLAG, tenant, on=False)
    assert challenge.get("mfa_required") is True
    r = client.post("/api/auth/mfa/verify", json={"mfa_token": challenge["mfa_token"], "code": codes[0]}, headers=APP_H)
    assert r.status_code == 403 and r.json()["detail"] == native.NATIVE_DISABLED
    status = client.get("/api/auth/mfa/status", headers=headers).json()
    assert status["backup_codes_remaining"] == 8
    # on: the same challenge with that code signs the app in with a body token
    _set_flag(native.FLAG, tenant, on=True)
    try:
        ok = client.post("/api/auth/mfa/verify", json={"mfa_token": challenge["mfa_token"], "code": codes[0]}, headers=APP_H)
        assert ok.status_code == 200 and ok.json()["refresh_token"] and "set-cookie" not in {k.lower() for k in ok.headers}
        assert _run(_session_of(ok.json()["refresh_token"])).client_kind == "native"
    finally:
        _set_flag(native.FLAG, tenant, on=False)


def test_web_login_unchanged_and_no_token_in_logs(caplog):
    caplog.set_level(logging.DEBUG)
    email, tenant = _user("logs")
    web = _login(email)
    assert web.status_code == 200 and "set-cookie" in {k.lower() for k in web.headers}
    client.cookies.clear()
    _set_flag(native.FLAG, tenant, on=True)
    try:
        app = _login(email, APP_H).json()
        nxt = client.post("/api/auth/refresh", json={"refresh_token": app["refresh_token"]}, headers=APP_H).json()
        for value in (app["refresh_token"], nxt["refresh_token"], app["access_token"]):
            assert value not in caplog.text
    finally:
        _set_flag(native.FLAG, tenant, on=False)
