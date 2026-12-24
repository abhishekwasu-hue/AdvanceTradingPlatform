"""ADR-0028 (owner approved 24 Dec): which requests come from the Android app, and the app's kill switch.

A request is an app ("native") request only when its Origin header is exactly one of NATIVE_APP_ORIGINS; anything else,
a missing Origin included, is web. The Origin is chosen by the caller, so it only ever selects how the refresh token
travels (body for the app, cookie for the web) - it never grants access, and nothing in login protection keys on it.
"""
from fastapi import HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import config

FLAG = "native_app_signin"
FINISH_ON_WEB = "finish_on_web"
NATIVE_DISABLED = "native_app_signin_disabled"


def is_native(request: Request | None) -> bool:
    if request is None or not config.NATIVE_APP_ORIGINS:
        return False
    origin = request.headers.get("origin")
    return origin is not None and origin in config.NATIVE_APP_ORIGINS


def refuse_in_app(request: Request | None) -> None:
    """Register, invite accept, password reset and the sign-in-provider forms are finished on the web (decision 4)."""
    if is_native(request):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=FINISH_ON_WEB)


async def allowed(session: AsyncSession, tenant_id: int) -> bool:
    from app.platform.controls import flag_enabled  # local: controls imports far more than auth needs

    return await flag_enabled(session, FLAG, tenant_id)


def disabled() -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NATIVE_DISABLED)
