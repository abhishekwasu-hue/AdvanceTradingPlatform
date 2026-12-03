"""AMW-BOT B6: the AMW A1 bot page's API (app/amw_bot/page.py). Behind `ui_v2` (404 with X-Feature-Disabled while it is off).

* `GET /api/amw-a1-bot`          - any member of the organisation: status, his bot settings, the bot's recent signals with
                                   their outcome, its PAPER positions / trades. Only the caller's own organisation.
* `PUT /api/amw-a1-bot/settings` - the organisation's OWNER (or a platform admin, in his own organisation): stores the bot
                                   settings (validated on the server; LIVE refused while LIVE is not open for it).

Nothing here places, changes or exits an order.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.amw_bot import page
from app.auth.dependencies import get_current_user, require_role
from app.core.enums import UserRole
from app.db.models import User
from app.db.session import get_session

router = APIRouter(prefix="/api/amw-a1-bot", tags=["amw-a1-bot"])
PAGE_FLAG = "ui_v2"

# The bot's settings trade for the organisation's own account: its OWNER sets them (a platform admin passes require_role).
require_bot_owner = require_role(UserRole.OWNER, active_tenant=True, scope="trading:write")


class BotSettingsBody(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)


async def _require_page(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> None:
    from app.platform.controls import flag_enabled
    if not await flag_enabled(session, PAGE_FLAG, user.tenant_id):
        raise HTTPException(status_code=404, detail="Not found", headers={"X-Feature-Disabled": PAGE_FLAG})


@router.get("", dependencies=[Depends(_require_page)])
async def get_bot_page(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict:
    return await page.read(session, user)


@router.put("/settings", dependencies=[Depends(_require_page)])
async def put_bot_settings(body: BotSettingsBody, user: User = Depends(require_bot_owner),
                           session: AsyncSession = Depends(get_session)) -> dict:
    try:
        await page.save(session, user, body.values)
    except page.PageError as exc:
        detail: Any = {"message": exc.message, "field": exc.field} if exc.field else exc.message
        raise HTTPException(status_code=exc.status, detail=detail) from exc
    return await page.read(session, user)
