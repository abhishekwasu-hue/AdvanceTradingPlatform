"""Vision auto-trade settings card (owner order ATP_AUTO_TRADE_vision.md; OPEN_QUESTIONS AT-Q6) - the vision bot's OWN
settings, stored at `vision.auto` of the owner's AMW A1 runner row (`app.amw_vision.auto.parse_auto` reads them).

* Only the platform owner sees and edits them (the vision bot reads his account only); everyone else: not available.
* Vision mode LIVE is saved only through the web app with a fresh authenticator check (two-factor step-up), whatever
  the account's own "require two-factor for LIVE" setting says; PAPER and every other value need no code.
* Independent of the account LIVE switch (owner): the card shows both, and the account switch never changes the mode.

Nothing here places, changes or exits an order.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.amw_vision import auto as A
from app.db.models import User

EVENT = "vision_auto_settings"
NOT_OWNER = "The vision bot trades the owner's account only."
KEYS = ("on", "mode", "credit_slippage_pct", "expiry_cutoff", "exit_on_void", "premium_stop_pct", "premium_target_pct",
        "exit_plan", "profit_cap_pct")


class CardError(Exception):
    def __init__(self, status: int, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.status, self.message, self.field = status, message, field


def _number(values: Mapping[str, Any], key: str, low: float, high: float, *, optional: bool) -> float | None:
    v = values.get(key)
    if v is None or (isinstance(v, str) and not v.strip()):
        if optional:
            return None
        raise CardError(422, "Enter a number.", key)
    if isinstance(v, bool):
        raise CardError(422, "Enter a number.", key)
    try:
        n = float(v)
    except (TypeError, ValueError) as exc:
        raise CardError(422, "Enter a number.", key) from exc
    if not low <= n <= high or (optional and n == 0):
        raise CardError(422, f"Between {low:g} and {high:g}." if not optional else f"Above 0 and up to {high:g}, or empty for off.", key)
    return n


def validate(values: Mapping[str, Any]) -> dict[str, Any]:
    """Only the keys sent; each checked. Returns the clean values (None = remove = off for the premium SL / target)."""
    clean: dict[str, Any] = {}
    unknown = [k for k in values if k not in KEYS]
    if unknown:
        raise CardError(422, f"Unknown setting: {unknown[0]}", unknown[0])
    for k in ("on", "exit_on_void"):
        if k in values:
            if not isinstance(values[k], bool):
                raise CardError(422, "On or off.", k)
            clean[k] = values[k]
    if "mode" in values:
        mode = str(values["mode"] or "").strip().upper()
        if mode not in (A.PAPER, A.LIVE):
            raise CardError(422, "Paper or Live.", "mode")
        clean["mode"] = mode
    if "exit_plan" in values:                      # owner AT-Q4: T1 half, rest T2 (default) / T2 full
        plan = str(values["exit_plan"] or "").strip().upper()
        if plan not in A.EXIT_PLANS:
            raise CardError(422, "T1 half, rest T2 - or T2 full.", "exit_plan")
        clean["exit_plan"] = plan
    if "credit_slippage_pct" in values:
        clean["credit_slippage_pct"] = _number(values, "credit_slippage_pct", 0, 100, optional=False)
    if "profit_cap_pct" in values:                 # owner: "full exit at % of credit", default 90
        clean["profit_cap_pct"] = _number(values, "profit_cap_pct", 1, 100, optional=False)
    for k in ("premium_stop_pct", "premium_target_pct"):
        if k in values:
            clean[k] = _number(values, k, 0, 999, optional=True)
    if "expiry_cutoff" in values:
        text = str(values["expiry_cutoff"] or "").strip()
        try:
            h, m = (int(x) for x in text.split(":"))
            ok = 9 <= h <= 15 and 0 <= m <= 59 and len(text.split(":")[1]) == 2
        except ValueError:
            ok = False
        if not ok:
            raise CardError(422, "A time between 09:00 and 15:59 (HH:MM).", "expiry_cutoff")
        clean["expiry_cutoff"] = f"{h:02d}:{m:02d}"
    return clean


def shown(a: A.AutoSettings) -> dict[str, Any]:
    return {"on": a.on, "mode": a.mode, "credit_slippage_pct": a.credit_slippage_pct,
            "expiry_cutoff": a.expiry_cutoff.strftime("%H:%M"), "exit_on_void": a.exit_on_void,
            "premium_stop_pct": a.premium_stop_pct, "premium_target_pct": a.premium_target_pct, "exit_plan": a.exit_plan,
            "profit_cap_pct": a.profit_cap_pct}


async def _row(session: AsyncSession, tenant_id: int) -> dict[str, Any] | None:
    from app.workers import amw_a1_bot as B
    from app.workers import engine_runner as R
    raw = (await R._stored_settings(session, B.SETTINGS_KEY)).get(str(int(tenant_id)))
    return dict(raw) if isinstance(raw, Mapping) else None


def _is_owner(user: User) -> bool:
    from app.platform import live_owner
    return live_owner.is_owner(user)


async def read(session: AsyncSession, user: User) -> dict[str, Any]:
    from app.platform import live_switch
    if not _is_owner(user):
        return {"available": False, "reason": NOT_OWNER}
    row = await _row(session, int(user.tenant_id))
    return {"available": True, "settings": shown(A.parse_auto(row or {})), "rule": A.SETTINGS_TEXT,
            "account_live_on": bool(await live_switch.live_allowed(session, int(user.tenant_id))), "can_edit": row is not None}


async def save(session: AsyncSession, user: User, values: Mapping[str, Any], session_id: int | None) -> list[str]:
    """Stores the changed values at `vision.auto`. Vision mode LIVE: a fresh authenticator check first (MfaRequired)."""
    from app.audit.log import write_audit_log
    from app.auth.dependencies import ensure_mfa_session
    from app.core.config import MFA_STEP_UP_MINUTES
    from app.workers import amw_a1_bot as B
    from app.workers import engine_runner as R
    if not _is_owner(user):
        raise CardError(403, NOT_OWNER)
    clean = validate(values)
    tenant_id = int(user.tenant_id)
    row = await _row(session, tenant_id)
    if row is None:
        raise CardError(409, "Turn the AMW A1 bot on first - its settings row holds the vision settings.")
    vision = dict(row.get("vision") or {}) if isinstance(row.get("vision"), Mapping) else {}
    auto = dict(vision.get(A.AUTO_KEY) or {}) if isinstance(vision.get(A.AUTO_KEY), Mapping) else {}
    before = shown(A.parse_auto(row))
    if clean.get("mode") == A.LIVE and before["mode"] != A.LIVE:   # owner: LIVE only with the authenticator, on the web
        await ensure_mfa_session(session, user, session_id, "Vision mode LIVE", within_minutes=MFA_STEP_UP_MINUTES)
    changed = [k for k, v in clean.items() if before.get(k) != v]
    for k, v in clean.items():
        if v is None:
            auto.pop(k, None)
        else:
            auto[k] = v
    vision[A.AUTO_KEY] = auto
    row["vision"] = vision
    if changed:
        await write_audit_log(session, tenant_id, user.id, EVENT, "changed: " + ", ".join(
            f"{k}={clean[k]}" for k in sorted(changed)))
    try:
        await R.save_settings(session, tenant_id, row, user, key=B.SETTINGS_KEY)
    except R.SettingsProblem as exc:
        await session.rollback()
        raise CardError(409, f"The settings cannot be used: {exc}") from exc
    return changed


__all__ = ["CardError", "KEYS", "read", "save", "shown", "validate"]
