"""TT12-1 (owner, DECISIONS 24 Oct): one-time notices for the signed-in user, shown once in the v2 shell.

* `GET /api/me/notices` - the notices due for the caller now (an empty list when none).
* `POST /api/me/notices/{notice_id}/seen` - the caller dismissed it; it never shows again on any device.

The one notice today: "limits_not_set". TT-12 made every platform-default risk limit "Not set" (an old stored value equal
to the former default counts as unset, app/risk_engine/by_default.py). An existing user whose limits became "Not set" that
way is told once. It is due only when all of these hold:
- the organisation has `ui_v2` on (the notice lives in the v2 shell) and `risk_by_default` on (the page it points to);
- his stored PAPER risk settings are a row from before TT-12 whose limits were the old defaults
  (`by_default.reset_by_tt12`): a new user (no row) or a user who had his own values never gets it;
- it was not seen yet: the mark `limits_not_set_seen_at` in the prefs namespace `notices` (app/me/prefs.py; no table, no
  migration). Dismissing sets the mark; so does saving any risk limit (app/paper/ticket_routes.py), and that save also
  writes `_set`, so the row stops qualifying.

M68 TS-6 (owner order M68): "no_presets_review" - "AiAlgoDesk no longer pre-sets trading values — review your Trade
settings", once, for an EXISTING user (M68's migrations kept exactly what he saved; every value he never saved is now
"Not set"). Existing = his data holds a value from before M68 (no migration; read from what the M68 PRs left):
- a PAPER account an earlier release made: its starting capital is stored but not marked as his own choice
  (`capital_saved` off - the M68 PR-7 migration's mark: that capital was AiAlgoDesk's start value), or
- a value he saved in the older store "My trading defaults" (prefs namespace `trading_defaults`, version > 0).
A new user (no such footprint) never gets it. Behind `ui_v2` like the others. Seen = dismissed, or he saved his Trade
settings (the Settings > Trade settings save route), mark `no_presets_review_seen_at`.
Per user and tenant (the prefs and the account rows are filtered on both). Reads and one mark; places nothing.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.db.models import User
from app.db.session import get_session
from app.me import prefs
from app.risk_engine import by_default

NAMESPACE = "notices"
LIMITS_NOT_SET = "limits_not_set"
# M64 (owner amendment, 30 Oct): every order-time risk check is now a switch, OFF unless the trader saved it himself. The
# users of an organisation whose risk limits row existed before the change (the M64 migration marks it) are told once;
# dismissing it, or saving Settings > Risk limits, ends it.
RISK_LIMITS_OFF = "risk_limits_off"
NO_PRESETS_REVIEW = "no_presets_review"         # M68 TS-6
TEXT = {LIMITS_NOT_SET: "Your risk limits are now OFF by default — set your own in Settings → Risk",
        RISK_LIMITS_OFF: "Risk limits are now off by default — turn on the ones you want",
        NO_PRESETS_REVIEW: "AiAlgoDesk no longer pre-sets trading values — review your Trade settings"}
LINK = {LIMITS_NOT_SET: "/risk-management", RISK_LIMITS_OFF: "/settings/risk-limits",
        NO_PRESETS_REVIEW: "/settings/trade-settings"}
# The words of the link; a notice without one keeps the shell's "Open Risk limits" (src/notices/OneTimeNoticesV2.tsx).
LABEL = {NO_PRESETS_REVIEW: "Open Trade settings"}
MARK = {LIMITS_NOT_SET: "limits_not_set_seen_at", RISK_LIMITS_OFF: "risk_limits_off_seen_at",
        NO_PRESETS_REVIEW: "no_presets_review_seen_at"}
PAGE_FLAG = "ui_v2"

router = APIRouter(prefix="/api/me", tags=["me"])


async def _seen(session: AsyncSession, user: User, notice_id: str) -> bool:
    value, _version = await prefs.read_one(NAMESPACE, user, session)
    return bool(value.get(MARK[notice_id]))


async def _risk_limits_changed(session: AsyncSession, user: User) -> bool:
    """Whether the M64 migration switched this organisation's existing risk limits row over to switches."""
    from sqlalchemy import select

    from app.db.models import RiskSettingsRecord
    from app.risk_engine import risk_limits
    row = await session.scalar(select(RiskSettingsRecord).where(RiskSettingsRecord.tenant_id == user.tenant_id))
    return risk_limits.migrated_notice(row)


async def due(session: AsyncSession, user: User) -> List[Dict[str, Any]]:
    """The notices due for `user` now (see the module docstring)."""
    from app.platform.controls import flag_enabled
    if not await flag_enabled(session, PAGE_FLAG, user.tenant_id):
        return []
    out: list[dict[str, Any]] = []
    if await _risk_limits_changed(session, user) and not await _seen(session, user, RISK_LIMITS_OFF):
        out.append({"id": RISK_LIMITS_OFF, "text": TEXT[RISK_LIMITS_OFF], "link": LINK[RISK_LIMITS_OFF]})
    return out + await _limits_not_set(session, user) + await _no_presets_review(session, user)


async def _had_values_before_m68(session: AsyncSession, user: User) -> bool:
    """Whether `user` existed before M68: a PAPER account an earlier release made (its capital stored, not marked as his
    own choice - the M68 PR-7 migration's mark), or a value he saved in the older "My trading defaults" store."""
    from sqlalchemy import select

    from app.db.models import PaperAccountRecord
    account = await session.scalar(select(PaperAccountRecord).where(PaperAccountRecord.tenant_id == user.tenant_id,
                                                                    PaperAccountRecord.user_id == user.id))
    if account is not None and account.starting_capital is not None and not account.capital_saved:
        return True
    _value, version = await prefs.read_one("trading_defaults", user, session)
    return version > 0


async def _no_presets_review(session: AsyncSession, user: User) -> list[dict[str, Any]]:
    """M68 TS-6's notice (see the module docstring)."""
    if await _seen(session, user, NO_PRESETS_REVIEW) or not await _had_values_before_m68(session, user):
        return []
    n = NO_PRESETS_REVIEW
    return [{"id": n, "text": TEXT[n], "link": LINK[n], "label": LABEL[n]}]


async def _limits_not_set(session: AsyncSession, user: User) -> list[dict[str, Any]]:
    """TT12-1's notice (see the module docstring)."""
    if not await by_default.enabled(session, user.tenant_id):
        return []
    account = await by_default._account(session, user)
    if account is None or not by_default.reset_by_tt12(account.risk_settings_json):
        return []
    if await _seen(session, user, LIMITS_NOT_SET):
        return []
    return [{"id": LIMITS_NOT_SET, "text": TEXT[LIMITS_NOT_SET], "link": LINK[LIMITS_NOT_SET]}]


async def mark_seen(session: AsyncSession, user: User, notice_id: str) -> None:
    """Stores that `user` has seen the notice (once: an existing mark is kept, so the prefs version does not move)."""
    value, _version = await prefs.read_one(NAMESPACE, user, session)
    if value.get(MARK[notice_id]):
        return
    value[MARK[notice_id]] = datetime.now(timezone.utc).isoformat()
    await prefs.save(NAMESPACE, json.dumps(value).encode(), None, user, session)


@router.get("/notices")
async def get_notices(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> Dict[str, Any]:
    return {"notices": await due(session, user)}


@router.post("/notices/{notice_id}/seen")
async def notice_seen(notice_id: str, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> Dict[str, Any]:
    if notice_id not in MARK:
        raise HTTPException(status_code=404, detail="Unknown notice")
    await mark_seen(session, user, notice_id)
    return {"notices": await due(session, user)}


__all__ = ["router", "due", "mark_seen", "LIMITS_NOT_SET", "RISK_LIMITS_OFF", "NO_PRESETS_REVIEW", "TEXT"]
