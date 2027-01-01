"""AMW-CC (owner order 15): the vision reads' analysis engine card - which backend answers the AMW A1 vision reads, stored
at the top of the `vision` sub-dict of the owner's AMW A1 runner row (`app.amw_vision.live_store.parse_live` reads it).

* `vision_backend`: claude_code (Claude Code on the server with the owner's Claude plan) | api (the Anthropic API key) |
  engine (the engine read only). Default api (today's value) until the owner accepts the proof.
* Advanced: cc_model, cc_max_turns, cc_time_limit_min, cc_keep_days; AMW-SCN S2: preopen_gap_points (0 = the distance
  from the previous close to the nearest plan level). Operational values (how the server runs it, users,
  folders) are never shown or stored here.
* The platform owner only (the Claude plan login is his own); everyone else: not available. The settings write
  (`engine_runner.save_settings`) refuses a non-API backend for any other organisation too.

Nothing here places, changes or exits an order.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.amw_vision import live_store as S
from app.db.models import User

EVENT = "vision_engine_settings"
NOT_OWNER = "The analysis engine is the owner's setting only."
KEYS = ("vision_backend", "cc_model", "cc_max_turns", "cc_time_limit_min", "cc_keep_days", "preopen_gap_points")
MODELS = ("opus", "sonnet")
LIMITS = {"cc_max_turns": (1, 200), "cc_time_limit_min": (1, 60), "cc_keep_days": (1, 365),
          "preopen_gap_points": (0, S.PREOPEN_GAP_MAX)}


class CardError(Exception):
    def __init__(self, status: int, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.status, self.message, self.field = status, message, field


def validate(values: Mapping[str, Any]) -> dict[str, Any]:
    """Only the keys sent; each checked. Returns the clean values."""
    clean: dict[str, Any] = {}
    unknown = [k for k in values if k not in KEYS]
    if unknown:
        raise CardError(422, f"Unknown setting: {unknown[0]}", unknown[0])
    if "vision_backend" in values:
        b = str(values["vision_backend"] or "").strip().lower()
        if b not in S.BACKENDS:
            raise CardError(422, "Claude Code, API key or Engine only.", "vision_backend")
        clean["vision_backend"] = b
    if "cc_model" in values:
        m = str(values["cc_model"] or "").strip().lower()
        if m not in MODELS:
            raise CardError(422, "Opus or Sonnet.", "cc_model")
        clean["cc_model"] = m
    for k, (low, high) in LIMITS.items():
        if k not in values:
            continue
        v = values[k]
        try:
            n = float(v) if not isinstance(v, bool) else float("nan")
        except (TypeError, ValueError) as exc:
            raise CardError(422, "Enter a whole number.", k) from exc
        if not (n == n and n == int(n) and low <= n <= high):
            raise CardError(422, f"A whole number from {low} to {high}.", k)
        clean[k] = int(n)
    return clean


def shown(ls: S.LiveSettings) -> dict[str, Any]:
    return {"vision_backend": ls.backend, "cc_model": ls.cc_model, "cc_max_turns": ls.cc_max_turns,
            "cc_time_limit_min": ls.cc_time_limit_min, "cc_keep_days": ls.cc_keep_days,
            "preopen_gap_points": ls.preopen_gap_points}


async def _row(session: AsyncSession, tenant_id: int) -> dict[str, Any] | None:
    from app.workers import amw_a1_bot as B
    from app.workers import engine_runner as R
    raw = (await R._stored_settings(session, B.SETTINGS_KEY)).get(str(int(tenant_id)))
    return dict(raw) if isinstance(raw, Mapping) else None


def _is_owner(user: User) -> bool:
    from app.platform import live_owner
    return live_owner.is_owner(user)


async def read(session: AsyncSession, user: User) -> dict[str, Any]:
    if not _is_owner(user):
        return {"available": False, "reason": NOT_OWNER}
    row = await _row(session, int(user.tenant_id))
    return {"available": True, "settings": shown(S.parse_live(row or {})), "can_edit": row is not None}


async def save(session: AsyncSession, user: User, values: Mapping[str, Any]) -> list[str]:
    """Stores the changed values at the top of `vision` (owner only)."""
    from app.audit.log import write_audit_log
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
    before = shown(S.parse_live(row))
    changed = [k for k, v in clean.items() if before.get(k) != v]
    vision.update(clean)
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
