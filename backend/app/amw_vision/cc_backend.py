"""AMW-CC (owner order 15): the ATP side of the Claude Code backend - settings, the day's line, the per-read record and the
job-folder retention.

MINIMAL STUB written by workstream A1 so the seam in live.py imports and runs. WORKSTREAM A3 REPLACES THIS FILE (same four
names and signatures, docs/AMW_CC_CONTRACT.md): settings_of, cost_line, record, maybe_prune.
"""
from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import datetime
from typing import Any

logger = logging.getLogger(__name__)


def settings_of(ls: Any) -> Any:
    """CCSettings from the owner's live settings (model, max turns, time limit, keep days); None when the private package
    has no Claude Code module (the seam then skips the read, never the API). Operational values (via, run_as, paths) stay
    the private package's defaults."""
    try:
        from atp_private.amw_vision.claude_code import CCSettings
    except ImportError:
        return None
    return CCSettings(model=ls.cc_model, max_turns=int(ls.cc_max_turns), time_limit_s=int(ls.cc_time_limit_min) * 60,
                      keep_days=int(ls.cc_keep_days))


def cost_line(res: Mapping[str, Any], day: Mapping[str, Any], ls: Any) -> str:
    """The day's line for a Claude Code read: no rupee / $ cost (the owner's Claude plan)."""
    from app.amw_vision import live_store as S
    minutes = float(res.get("seconds") or 0.0) / 60
    return (f"Claude plan: {int(day.get('reads') or 0)} reads today · this read {minutes:.1f} min · "
            f"{S.caps_line(dict(day.get('used') or {}), S.shown_caps(ls))}")


async def record(s: Any, key: str, res: Mapping[str, Any]) -> None:
    """Stub: logs the read's Claude Code run (A3 stores duration, turns, usage, skill version, job folder)."""
    cc: Mapping[str, Any] = res["cc"] if isinstance(res.get("cc"), Mapping) else {}
    logger.info("vision live cc read %s: %s s, %s turns, job %s", key, cc.get("seconds"), cc.get("turns"), cc.get("job_dir"))


async def maybe_prune(s: Any, now: datetime, ls: Any) -> int:
    """Stub: no pruning (A3 deletes job folders older than cc_keep_days, once a day)."""
    return 0


__all__ = ["settings_of", "cost_line", "record", "maybe_prune"]
