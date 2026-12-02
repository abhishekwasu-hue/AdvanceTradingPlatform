"""BOT-VISION V5 (R6 / T6 / T7): the AI's scorecard, his ✅ / ❌ on a reading, and his "Use" / "Remove" on a lesson.

Behind `ui_v2` and `bot_vision_button` (404 while off). Every route reads or changes only the caller's own rows; nothing
here places, blocks or changes an order (ADR-0006).
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.bot_vision import FLAG
from app.bot_vision import learning as L
from app.db.models import BotVisionReadingRecord, User
from app.db.session import get_session
from app.platform.controls import flag_enabled

router = APIRouter(prefix="/api/bot-vision", tags=["bot-vision"])


async def _gate(session: AsyncSession, user: User) -> None:
    for name in ("ui_v2", FLAG):
        if not await flag_enabled(session, name, user.tenant_id):
            raise HTTPException(status_code=404, detail="Not found", headers={"X-Feature-Disabled": name})


async def _own(session: AsyncSession, user: User, reading_id: int) -> BotVisionReadingRecord:
    rec = await session.get(BotVisionReadingRecord, reading_id)
    if rec is None or rec.user_id != user.id or rec.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Not found")
    return rec


class FeedbackIn(BaseModel):
    verdict: Literal["agree", "disagree"]
    note: str | None = Field(default=None, max_length=300)


class LessonIn(BaseModel):
    action: Literal["use", "remove"]


@router.get("/scorecard")
async def scorecard(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict:
    """R6: the caller's own AI readings - calls, cost on his key, agreement with the bot, the market's verdicts (decided
    here on the closed bars after each reading), his own ✅ / ❌ and the lessons."""
    await _gate(session, user)
    if await L.judge(session, user):
        await session.commit()
    return await L.scorecard(session, user)


@router.post("/readings/{reading_id}/feedback")
async def feedback(reading_id: int, body: FeedbackIn, user: User = Depends(get_current_user),
                   session: AsyncSession = Depends(get_session)) -> dict:
    """T6: his ✅ / ❌ on one of his own readings (a short note optional)."""
    await _gate(session, user)
    rec = await _own(session, user, reading_id)
    rec.feedback, rec.feedback_note = body.verdict, (body.note or "").strip()[:300] or None
    await session.commit()
    return L.reading_view(rec) or {}


@router.post("/readings/{reading_id}/lesson")
async def lesson(reading_id: int, body: LessonIn, user: User = Depends(get_current_user),
                 session: AsyncSession = Depends(get_session)) -> dict:
    """T7.6: "Use" a trial lesson in later readings of that chart, or "Remove" it (kept on the row, never used)."""
    await _gate(session, user)
    rec = await _own(session, user, reading_id)
    if rec.lesson_state not in ("trial", "live", "removed"):
        raise HTTPException(status_code=409, detail="This reading has no lesson")
    rec.lesson_state = "live" if body.action == "use" else "removed"
    await session.commit()
    return L.reading_view(rec) or {}


@router.get("/notes")
async def notes(deployment_id: int | None = Query(default=None, ge=1), trade_id: int | None = Query(default=None, ge=1),
                user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict:
    """V6: the caller's own watchman (R4) and trade-review (R5) notes for one bot or one trade, newest first."""
    from app.bot_vision.service import notes_for
    await _gate(session, user)
    return {"notes": await notes_for(session, user, deployment_id=deployment_id, trade_id=trade_id)}
