"""Owner decision 8 Dec: the "Vision plan" chart layer - the CURRENT plan the vision analyst already stored, display only.

GET /api/charts/layers/vision-plan?symbol=NIFTY
  * Only for the owner's organisation with flag `amw_vision` ON (the same check as `app.amw_vision.live.owner`); any other
    organisation or the flag OFF: 200 {"on": false, "reason": ...} (never an error page), like the AMW A1 layer.
  * NIFTY only: another symbol is {"on": false, "reason": NIFTY_ONLY}.
  * The data is `live_store.current_plan` as stored: its status, approval, time, mode and the numbers of its `levels`
    (areas, the plan invalidation, the deciding level, the first projection per plan, each plan's invalidation).
    Never in an answer: the model's raw json, its report text, the plan id, the reference close, fired events.
  * No new AI read: nothing here reads a chart or calls a model. Nothing here places, blocks or changes an order.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.core.rate_limit import user_rate_limit
from app.db.models import User
from app.db.session import get_session

router = APIRouter(prefix="/api/charts/layers", tags=["charts"])

SYMBOLS = ("NIFTY", "NIFTY 50", "NIFTY50")
STATUSES = ("NOT_REVIEWED", "APPROVED", "BROKEN")
MODES = ("FULL", "REVISE", "CHECK")
MAX_ITEMS = 20                       # areas / lines per list (a stored plan never needs more)

# Short plain reasons (labels, never developer text).
OFF = "The vision plan is not open for your organisation."
NIFTY_ONLY = "The vision plan covers NIFTY only."
NO_PLAN = "No vision plan yet - the next FULL read runs after the close."
NOT_NOW = "The vision plan could not be read just now."

rate_limited = user_rate_limit("chart_vision_plan_layer", limit=60, window_seconds=60)


def _num(x: Any) -> float | None:
    if isinstance(x, bool):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and v not in (float("inf"), float("-inf")) else None


def _plan(x: Any) -> int | str | None:
    """The plan's own short label (0, 1, "A" ...); anything else is left out."""
    if isinstance(x, bool):
        return None
    if isinstance(x, int):
        return x
    if isinstance(x, str) and 0 < len(x.strip()) <= 12:
        return x.strip()
    return None


def _side(x: Any) -> str | None:
    """The area's side in plain structure words: "buyer" or "seller" (anything else: None)."""
    s = str(x or "").strip().lower()
    if s in ("buy", "buyer", "buyers", "demand", "long", "bull", "bullish", "up", "support"):
        return "buyer"
    if s in ("sell", "seller", "sellers", "supply", "short", "bear", "bearish", "down", "resistance"):
        return "seller"
    return None


def _list(x: Any) -> list[Mapping[str, Any]]:
    return [i for i in x if isinstance(i, Mapping)][:MAX_ITEMS] if isinstance(x, list | tuple) else []


def areas_of(levels: Mapping[str, Any]) -> list[dict[str, Any]]:
    out = []
    for a in _list(levels.get("areas")):
        lo, hi = _num(a.get("low")), _num(a.get("high"))
        if lo is None or hi is None:
            continue
        out.append({"plan": _plan(a.get("plan")), "side": _side(a.get("side")), "low": min(lo, hi), "high": max(lo, hi)})
    return out


def prices_of(items: Any, *, first_per_plan: bool) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[Any] = set()
    for p in _list(items):
        price, plan = _num(p.get("price")), _plan(p.get("plan"))
        if price is None or (first_per_plan and plan in seen):
            continue
        seen.add(plan)
        out.append({"plan": plan, "price": price})
    return out


def answer(plan: Mapping[str, Any] | None) -> dict[str, Any]:
    """The reply for a stored plan (None: no plan yet). Only these fields; never the plan's json or report."""
    if not plan:
        return {"on": True, "plan": None, "reason": NO_PLAN}
    levels = plan.get("levels") if isinstance(plan.get("levels"), Mapping) else {}
    status = plan.get("status") if plan.get("status") in STATUSES else "NOT_REVIEWED"
    created = plan.get("created_at")
    return {
        "on": True, "reason": None,
        "status": status, "approved": plan.get("approved") is True,
        "created_at": created if isinstance(created, str) and len(created) <= 40 else None,
        "mode": plan.get("mode") if plan.get("mode") in MODES else None,
        "areas": areas_of(levels),
        "invalidation": _num(levels.get("invalidation")),
        "deciding": _num(levels.get("deciding")),
        "next": prices_of(levels.get("projections"), first_per_plan=True),
        "plan_inval": prices_of(levels.get("plan_inval"), first_per_plan=False),
    }


async def layer(session: AsyncSession, user: User, symbol: str) -> dict[str, Any]:
    from app.amw_vision import live as L
    from app.amw_vision import live_store as S
    who = await L.owner(session)
    if who is None or user.tenant_id is None or int(user.tenant_id) != int(who[0]):
        return {"on": False, "reason": OFF}
    if symbol.strip().upper() not in SYMBOLS:
        return {"on": False, "reason": NIFTY_ONLY}
    try:
        plan = await S.current_plan(session)
    except Exception:  # noqa: BLE001 - a store problem shows a plain line, never an error page
        return {"on": True, "plan": None, "reason": NOT_NOW}
    return answer(plan)


@router.get("/vision-plan", dependencies=[Depends(rate_limited)])
async def vision_plan_layer(symbol: str = Query(..., min_length=1, max_length=60),
                            user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """The current stored vision plan of NIFTY, for the chart (owner's organisation, flag amw_vision). Read-only."""
    return await layer(session, user, symbol)


__all__ = ["router", "OFF", "NIFTY_ONLY", "NO_PLAN", "NOT_NOW", "answer", "areas_of", "prices_of", "layer"]
