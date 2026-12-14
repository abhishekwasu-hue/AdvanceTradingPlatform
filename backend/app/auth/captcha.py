"""P0.2 / S1: the CAPTCHA hook for the login endpoint (and, owner order CAPTCHA, the sign-up / reset forms - `require`).

Off unless `CAPTCHA_PROVIDER` (turnstile | hcaptcha) and `CAPTCHA_SECRET` are set *and*
`LOGIN_CAPTCHA_AFTER_FAILURES` > 0. Then, once an email has that many recent failures, the login body must
carry `captcha_token`, which is verified with the provider's siteverify endpoint. The frontend learns that a
token is needed from the 403 `captcha_required` answer (header `X-Captcha: required`).
"""
from typing import Literal

import httpx
from fastapi import HTTPException

from app.core import config

VERIFY_URLS = {
    "turnstile": "https://challenges.cloudflare.com/turnstile/v0/siteverify",
    "hcaptcha": "https://hcaptcha.com/siteverify",
}


def provider_ready() -> bool:
    """A provider and its secret are set (the verify call can work)."""
    return bool(config.CAPTCHA_PROVIDER in VERIFY_URLS and config.CAPTCHA_SECRET)


def configured() -> bool:
    """The login CAPTCHA: a provider, its secret and LOGIN_CAPTCHA_AFTER_FAILURES > 0."""
    return provider_ready() and config.LOGIN_CAPTCHA_AFTER_FAILURES > 0


def signup_configured() -> bool:
    """Sign-up access order: "Create account" and "Request access" require a CAPTCHA when the provider, its secret and
    the public site key (CAPTCHA_SITE_KEY, for the page's widget) are set."""
    return provider_ready() and bool(config.CAPTCHA_SITE_KEY)


def public_config() -> dict[str, str] | None:
    """What the sign-up page needs to show the widget (the provider and its public site key), or None."""
    return {"provider": config.CAPTCHA_PROVIDER, "site_key": config.CAPTCHA_SITE_KEY} if signup_configured() else None


def required(recent_failures: int) -> bool:
    return configured() and recent_failures >= config.LOGIN_CAPTCHA_AFTER_FAILURES


# Cloudflare Turnstile's documented test secrets (developers.cloudflare.com/turnstile/troubleshooting/testing): any
# token passes / fails / is reported as already spent. For tests and a staging check only - never set in production.
TEST_SECRET_PASS = "1x0000000000000000000000000000000AA"
TEST_SECRET_FAIL = "2x0000000000000000000000000000000AA"
TEST_SECRET_SPENT = "3x0000000000000000000000000000000AA"
# The provider's own error codes that mean "our side / theirs failed", not "the visitor's token is bad".
_OUTAGE_CODES = {"internal-error"}

# Plain messages (owner order CAPTCHA item 4); the machine code stays "captcha_required" / "captcha_unavailable".
REQUIRED_MESSAGE = "Please complete the security check, then try again."
UNAVAILABLE_MESSAGE = "The security check is not reachable right now. Please try again in a minute."

Outcome = Literal["ok", "bad", "unavailable"]


def http_client() -> httpx.AsyncClient:
    """The client for the provider's siteverify call (one seam tests replace)."""
    return httpx.AsyncClient(timeout=5.0)


async def check(token: str | None, remote_ip: str | None, client: httpx.AsyncClient | None = None) -> Outcome:
    """The outcome of one provider check (the seam tests replace); see `_ask`."""
    return await _ask(token, remote_ip, client)


async def _ask(token: str | None, remote_ip: str | None, client: httpx.AsyncClient | None = None) -> Outcome:
    """"ok" when the provider accepts the token; "bad" when it is missing, malformed, expired, already spent (the
    provider answers every token once - single use) or refused; "unavailable" when the provider cannot be reached or
    answers with its own error - then the caller refuses with a retry message (never skips the check). The secret never
    appears in a log or an error message."""
    if not token or not provider_ready():
        return "bad"
    owns = client is None
    client = client or http_client()
    try:
        data = {"secret": config.CAPTCHA_SECRET, "response": token[:4096]}
        if remote_ip:
            data["remoteip"] = remote_ip
        response = await client.post(VERIFY_URLS[config.CAPTCHA_PROVIDER], data=data)
        if response.status_code != 200:
            return "unavailable"
        answer = response.json()
        if answer.get("success"):
            return "ok"
        codes = set(answer.get("error-codes") or [])
        return "unavailable" if codes & _OUTAGE_CODES else "bad"
    except Exception:  # noqa: BLE001
        return "unavailable"
    finally:
        if owns:
            await client.aclose()


async def verify(token: str | None, remote_ip: str | None, client: httpx.AsyncClient | None = None) -> bool:
    """True when the provider accepts the token (an outage reads as False)."""
    return await _ask(token, remote_ip, client) == "ok"


def refusal(outcome: Outcome) -> HTTPException:
    """The 403 `captcha_required` (missing / bad token) or 503 `captcha_unavailable` (provider outage) answer."""
    if outcome == "unavailable":
        return HTTPException(status_code=503, detail={"code": "captcha_unavailable", "message": UNAVAILABLE_MESSAGE},
                             headers={"X-Captcha": "unavailable", "Retry-After": "60"})
    return HTTPException(status_code=403, detail={"code": "captcha_required", "message": REQUIRED_MESSAGE},
                         headers={"X-Captcha": "required"})


async def require(token: str | None, remote_ip: str | None) -> None:
    """Sign-up access / CAPTCHA order: the check on Create account, Request access, the social finish step and Forgot
    password - only when the widget is set up (provider + secret + public site key); not set up = exactly as before."""
    if not signup_configured():
        return
    outcome = await check(token, remote_ip)
    if outcome != "ok":
        raise refusal(outcome)
