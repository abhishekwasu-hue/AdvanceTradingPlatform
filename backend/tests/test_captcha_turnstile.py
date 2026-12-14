"""Owner order CAPTCHA (Cloudflare Turnstile), items 2-5: the site key is public (GET /auth/sign-up-open), the secret
never leaves the server; Create account, Request access, the social finish step and Forgot password need a token when
the widget is set up (provider + secret + site key), checked with the provider's siteverify and the caller's IP; login
keeps the after-failures rule; a missing / bad / spent token is 403 `captcha_required` with a plain message, a provider
outage is 503 `captcha_unavailable` (never skipped); not set up = exactly as before.

The provider is Cloudflare's siteverify answering as it documents for its TEST secrets (always pass / always fail /
token already spent) - a mock transport, so the suite never reaches the network."""
import asyncio
import uuid
from urllib.parse import parse_qs

import httpx
import pytest

from app.auth import captcha, social
from app.auth import routes as auth_routes
from app.core import config
from app.core import rate_limit as core_rate_limit
from tests.test_auth_api import _register, client
from tests.test_phase_n_hardening import _reset_controls

PASSWORD = "".join(["S3cur", "3Pass!"])
TEST_SITE_KEY = "1x00000000000000000000AA"            # Cloudflare's documented always-pass (visible) site key
DUMMY_TOKEN = "XXXX.DUMMY.TOKEN.XXXX"                 # what the widget hands back with a test site key


def _uid() -> str:
    return uuid.uuid4().hex[:8]


class Siteverify:
    """Cloudflare's siteverify as documented for the test secrets; `down` = the provider cannot be reached."""

    def __init__(self) -> None:
        self.calls: list[dict[str, str]] = []
        self.down = False
        self.internal_error = False

    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("unreachable")
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.calls.append(form)
        assert str(request.url) == captcha.VERIFY_URLS["turnstile"]
        if self.internal_error:
            return httpx.Response(200, json={"success": False, "error-codes": ["internal-error"]})
        secret = form.get("secret")
        if secret == captcha.TEST_SECRET_PASS:
            return httpx.Response(200, json={"success": True, "error-codes": []})
        if secret == captcha.TEST_SECRET_SPENT:
            return httpx.Response(200, json={"success": False, "error-codes": ["timeout-or-duplicate"]})
        return httpx.Response(200, json={"success": False, "error-codes": ["invalid-input-response"]})


@pytest.fixture()
def provider(monkeypatch):
    core_rate_limit.reset("auth_invite_request")
    _reset_controls()
    fake = Siteverify()
    monkeypatch.setattr(captcha, "http_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(fake.handle)))
    monkeypatch.setattr(config, "CAPTCHA_PROVIDER", "turnstile")
    monkeypatch.setattr(config, "CAPTCHA_SITE_KEY", TEST_SITE_KEY)
    monkeypatch.setattr(config, "CAPTCHA_SECRET", captcha.TEST_SECRET_PASS)
    yield fake
    _reset_controls()


def _fail_secret(monkeypatch) -> None:
    monkeypatch.setattr(config, "CAPTCHA_SECRET", captcha.TEST_SECRET_FAIL)


def _closed() -> None:
    """Sign-up Closed (self_signup OFF), written straight into the stored flags (no admin sign-up needed)."""
    from app.platform import controls
    from tests.test_auth_api import _session_factory

    async def go():
        async with _session_factory() as session:
            stored = (await controls._get(session, controls.KEY_FEATURE_FLAGS)).get("flags") or {}
            stored["self_signup"] = {"on": False, "tenants": []}
            await controls._set(session, controls.KEY_FEATURE_FLAGS, {"flags": stored}, None)
            await session.commit()
    asyncio.run(go())


def _pending(email: str) -> str:
    return social.encode_pending(social.Pending(kind="signup", provider="google", subject=f"g-{_uid()}", email=email,
                                                email_verified=True, intent="signup"))


# Each protected form: (name, a callable that posts it with an optional token -> response, the success status).
def _register_call(token):
    body = {"email": f"cap-reg-{_uid()}@example.com", "password": PASSWORD}
    return client.post("/api/auth/register", json={**body, **({"captcha_token": token} if token else {})})


def _request_call(token):
    body = {"email": f"cap-req-{_uid()}@example.com"}
    return client.post("/api/auth/invite-request", json={**body, **({"captcha_token": token} if token else {})})


def _complete_call(token):
    body = {"token": _pending(f"cap-social-{_uid()}@example.com")}
    return client.post("/api/auth/social/complete", json={**body, **({"captcha_token": token} if token else {})})


def _forgot_call(token):
    body = {"email": f"cap-forgot-{_uid()}@example.com"}
    return client.post("/api/auth/password/forgot", json={**body, **({"captcha_token": token} if token else {})})


ENDPOINTS = [("register", _register_call, 201), ("invite-request", _request_call, 202),
             ("social-complete", _complete_call, 201), ("password-forgot", _forgot_call, 202)]


def _refused(response, code: str = "captcha_required", status: int = 403) -> None:
    assert response.status_code == status, response.text
    detail = response.json()["detail"]
    assert detail["code"] == code and detail["message"] and "secret" not in response.text.lower()


@pytest.mark.parametrize("name,call,ok", ENDPOINTS)
def test_each_form_needs_a_valid_token_when_set_up(provider, monkeypatch, name, call, ok):
    if name == "invite-request":
        _closed()
    _refused(call(None))                                                     # missing
    assert provider.calls == []                                              # nothing sent without a token
    good = call(DUMMY_TOKEN)                                                 # valid (the always-pass secret)
    assert good.status_code == ok, good.text
    sent = provider.calls[-1]
    assert sent["response"] == DUMMY_TOKEN and sent["secret"] == captcha.TEST_SECRET_PASS and sent["remoteip"] == "testclient"
    _fail_secret(monkeypatch)                                                # bad (the always-fail secret)
    bad = call(DUMMY_TOKEN)
    _refused(bad)
    assert bad.headers["x-captcha"] == "required"
    monkeypatch.setattr(config, "CAPTCHA_SECRET", captcha.TEST_SECRET_SPENT)  # a token used once already (single use)
    _refused(call(DUMMY_TOKEN))


@pytest.mark.parametrize("name,call,ok", ENDPOINTS)
def test_a_provider_outage_refuses_with_a_retry_message_never_skips(provider, name, call, ok):
    if name == "invite-request":
        _closed()
    provider.down = True
    down = call(DUMMY_TOKEN)
    _refused(down, "captcha_unavailable", 503)
    assert "try again" in down.json()["detail"]["message"].lower() and down.headers["retry-after"] == "60"
    provider.down, provider.internal_error = False, True
    _refused(call(DUMMY_TOKEN), "captcha_unavailable", 503)


@pytest.mark.parametrize("name,call,ok", ENDPOINTS)
def test_not_set_up_works_exactly_as_before(monkeypatch, name, call, ok):
    _reset_controls()
    core_rate_limit.reset("auth_invite_request")
    monkeypatch.setattr(config, "CAPTCHA_SITE_KEY", "")
    monkeypatch.setattr(config, "CAPTCHA_PROVIDER", "turnstile")
    monkeypatch.setattr(config, "CAPTCHA_SECRET", captcha.TEST_SECRET_FAIL)  # even a failing secret: no site key, no check
    if name == "invite-request":
        _closed()
    assert call(None).status_code == ok
    assert client.get("/api/auth/sign-up-open").json()["captcha"] is None
    _reset_controls()


def test_the_site_key_is_public_and_the_secret_never_is(provider):
    answer = client.get("/api/auth/sign-up-open")
    assert answer.json()["captcha"] == {"provider": "turnstile", "site_key": TEST_SITE_KEY}
    assert captcha.TEST_SECRET_PASS not in answer.text
    assert captcha.TEST_SECRET_PASS not in client.get("/api/auth/providers").text


def test_login_keeps_the_after_failures_rule(provider, monkeypatch):
    email = f"cap-login-{_uid()}@example.com"
    monkeypatch.setattr(config, "CAPTCHA_SITE_KEY", "")         # the account itself, made before the widget is set up
    _register(email)
    monkeypatch.setattr(config, "CAPTCHA_SITE_KEY", TEST_SITE_KEY)
    monkeypatch.setattr(config, "LOGIN_CAPTCHA_AFTER_FAILURES", 2)
    monkeypatch.setattr(config, "LOGIN_DELAY_AFTER_FAILURES", 99)
    from app.auth import lockout
    monkeypatch.setattr(lockout, "LOGIN_DELAY_AFTER_FAILURES", 99)
    assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200   # no token needed yet
    for _ in range(2):
        assert client.post("/api/auth/login", json={"email": email, "password": "wrong-pass"}).status_code == 401
    _refused(client.post("/api/auth/login", json={"email": email, "password": PASSWORD}))
    assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD, "captcha_token": DUMMY_TOKEN}).status_code == 200
    provider.down = True
    for _ in range(2):
        client.post("/api/auth/login", json={"email": email, "password": "wrong-pass"})
    _refused(client.post("/api/auth/login", json={"email": email, "password": PASSWORD, "captcha_token": DUMMY_TOKEN}),
             "captcha_unavailable", 503)


def test_the_check_outcomes_directly(provider, monkeypatch):
    run = asyncio.run
    assert run(captcha.check(DUMMY_TOKEN, "1.2.3.4")) == "ok"
    assert run(captcha.check(None, "1.2.3.4")) == "bad" and run(captcha.check("", None)) == "bad"
    _fail_secret(monkeypatch)
    assert run(captcha.check(DUMMY_TOKEN, None)) == "bad"
    provider.down = True
    assert run(captcha.check(DUMMY_TOKEN, None)) == "unavailable"
    assert run(captcha.verify(DUMMY_TOKEN, None)) is False
    assert auth_routes.require_signup_captcha  # the one helper every protected form uses
