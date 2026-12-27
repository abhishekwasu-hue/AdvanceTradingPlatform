"""CP-AMW-AI (owner 13 Dec, "keep both"): the AI read with the owner's AMW A1 method in the Copilot chart reader.

POST /api/copilot/amw-vision/read
  * The AI read IS the existing AMW A1 vision analyst (OPEN_QUESTIONS CP-AMW-Q3): the private prompt, its daily caps and
    budget, NIFTY only. This route only queues ONE FULL read on the same queue as the Telegram "Re-read now" button
    (`inbound._queue`, which keeps the daily cap); the worker runs it, stores the plan and sends the report to the owner's
    Telegram as always. The Copilot card shows the stored plan through GET /api/charts/layers/vision-plan.
  * Only the owner account itself (live_owner.is_owner) in the owner's organisation with flag `amw_vision` ON; anyone else
    gets 200 {"ok": false, "text": ...} (never an error page). NIFTY only.
  * No new prompt, no new AI path, no order: nothing here reads a chart, calls a model, or places, blocks or changes an order.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.core.rate_limit import user_rate_limit
from app.db.models import User
from app.db.session import get_session

router = APIRouter(prefix="/api/copilot/amw-vision", tags=["copilot"])

OFF = "The AI read is open for the owner's own account only."
NIFTY_ONLY = "The AI read covers NIFTY only."
TRIGGER = "owner pressed Read in the Copilot"
SYMBOLS = ("NIFTY", "NIFTY 50", "NIFTY50")

rate_limited = user_rate_limit("copilot_amw_vision_read", limit=6, window_seconds=60)


class ReadBody(BaseModel):
    symbol: str = Field("NIFTY", min_length=1, max_length=60)


async def queue_read(session: AsyncSession, user: Any, symbol: str, now: datetime | None = None,
                     trigger: str = TRIGGER) -> dict[str, Any]:
    from app.amw_vision import inbound
    from app.amw_vision import live as L
    from app.amw_vision import live_store as S
    from app.platform import live_owner
    who = await L.owner(session)
    if (who is None or user is None or user.tenant_id is None or int(user.tenant_id) != int(who[0])
            or not live_owner.is_owner(user)):
        return {"ok": False, "text": OFF}
    if symbol.strip().upper() not in SYMBOLS:
        return {"ok": False, "text": NIFTY_ONLY}
    plan = await S.current_plan(session)
    text = await inbound._queue(session, int(who[0]), "FULL", trigger=trigger, event=None,
                                plan_id=(plan or {}).get("id"), now=now or datetime.now(UTC))
    await session.commit()
    return {"ok": text.startswith("FULL read queued") or text.startswith("A FULL read is already queued"), "text": text}


@router.post("/read", dependencies=[Depends(rate_limited)])
async def copilot_vision_read(body: ReadBody, user: User = Depends(get_current_user),
                              session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Queues one FULL AMW A1 vision read for NIFTY (owner only; the daily cap applies). The report goes to Telegram."""
    return await queue_read(session, user, body.symbol)


__all__ = ["router", "queue_read", "OFF", "NIFTY_ONLY", "TRIGGER"]
