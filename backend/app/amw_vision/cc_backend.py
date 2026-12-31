"""AMW-CC (owner order 15): the platform side of the Claude Code backend of the AMW A1 vision read (vision_backend =
claude_code), beside the one seam in live.py. Plan billing, not API billing: no $ / rupee cost on any line.

- `settings_of(ls)`: the private package's CCSettings from the owner's live settings (model, max turns, time limit, job
  folder days); None when the private package has no Claude Code module yet (the read is then skipped, never the API).
- `cost_line(res, day, ls)`: the read message's cost line - this read's minutes, today's reads and minutes, the caps.
- `total_text(day, ls)`: the daily total line for this backend ("Claude plan: n reads, total m min").
- `record(s, key, res)`: per read, the run's duration, turns, usage, skill version, job folder and failure, in the vision
  live store (key `cc_read:<job key>`, no migration) + one log line.
- `maybe_prune(s, now, ls)`: once a day, the job folders older than the owner's days are deleted.
The callers commit the session (as with the other live-store writes)."""
from __future__ import annotations

import asyncio
import importlib
import logging
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

BACKEND = "claude_code"
RECORD_PREFIX = "cc_read:"              # live-store key of one read's run record
PRUNE_KEY = "cc_prune"                  # live-store row: the day the job folders were last pruned
# the contract defaults (docs/AMW_CC_CONTRACT.md), used when the live settings do not carry the field
DEFAULTS: dict[str, Any] = {"backend": "api", "cc_model": "opus", "cc_max_turns": 40, "cc_time_limit_min": 15, "cc_keep_days": 14}


def _module() -> Any:
    """atp_private.amw_vision.claude_code, or None when the private package is older."""
    try:
        return importlib.import_module("atp_private.amw_vision.claude_code")
    except ImportError:
        return None


def _field(ls: Any, name: str) -> Any:
    return getattr(ls, name, DEFAULTS[name])


def _positive(x: Any, default: int) -> int:
    try:
        v = int(x)
    except (TypeError, ValueError):
        return default
    return v if v > 0 and not isinstance(x, bool) else default


def settings_of(ls: Any) -> Any:
    """The CCSettings of one read from the owner's live settings; the rest (Unix user, wrapper, jobs root, skill) are the
    private package's VPS defaults. None when the private package has no Claude Code module."""
    C = _module()
    if C is None:
        return None
    model = str(_field(ls, "cc_model") or DEFAULTS["cc_model"]).strip() or DEFAULTS["cc_model"]
    return C.CCSettings(model=model,
                        max_turns=_positive(_field(ls, "cc_max_turns"), DEFAULTS["cc_max_turns"]),
                        time_limit_s=_positive(_field(ls, "cc_time_limit_min"), DEFAULTS["cc_time_limit_min"]) * 60,
                        keep_days=_positive(_field(ls, "cc_keep_days"), DEFAULTS["cc_keep_days"]))


def job_folder(key: str) -> str:
    """The Claude Code job folder name for a queue row key. Row keys are "q:<stamp>"; the private runner takes only a plain
    folder name (letters, digits, ".", "_", "-"), so the ":" becomes "-" (VPS 31 Dec: every read stopped with ValueError)."""
    name = "".join(c if c.isalnum() or c in "._-" else "-" for c in str(key)).lstrip("._-")
    return name[:128] or "read"


def _minutes(seconds: Any) -> str:
    try:
        m = float(seconds or 0.0) / 60.0
    except (TypeError, ValueError):
        m = 0.0
    return f"{m:.1f}" if m < 10 else f"{m:.0f}"


def read_seconds(res: Mapping[str, Any] | None) -> float:
    """This read's wall time: the Claude Code runs' seconds, else the read's own."""
    if not isinstance(res, Mapping):
        return 0.0
    cc = res.get("cc")
    got = cc.get("seconds") if isinstance(cc, Mapping) else None
    try:
        return float(got or res.get("seconds") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def day_seconds(day: Mapping[str, Any]) -> float:
    by = day.get("secs_by")
    return float(sum(float(v or 0.0) for v in by.values())) if isinstance(by, Mapping) else 0.0


def _caps(day: Mapping[str, Any], ls: Any) -> str:
    from app.amw_vision import live_store as S
    return S.caps_line(dict(day.get("used") or {}), S.shown_caps(ls))


def cost_line(res: Mapping[str, Any] | None, day: Mapping[str, Any], ls: Any) -> str:
    """"Claude plan: read <m> min · today <n> reads, <m> min · <caps>" (plan billing: no money figure)."""
    return (f"Claude plan: read {_minutes(read_seconds(res))} min · today {int(day.get('reads') or 0)} reads, "
            f"{_minutes(day_seconds(day))} min · {_caps(day, ls)}")


def total_text(day: Mapping[str, Any], ls: Any) -> str | None:
    """The daily total line when the backend is Claude Code ("Claude plan: n reads, total m min"); None for the other
    backends (the existing "$" total line stays)."""
    if _field(ls, "backend") != BACKEND:
        return None
    return (f"Claude plan: {int(day.get('reads') or 0)} reads, total {_minutes(day_seconds(day))} min · "
            f"{_caps(day, ls)}")


async def record(s: Any, key: str, res: Mapping[str, Any] | None) -> None:
    """Stores one Claude Code read's run record (order section 4) under `cc_read:<key>`; nothing when the read did not
    run on Claude Code (no res["cc"])."""
    from app.amw_vision import live_store as S
    cc = res.get("cc") if isinstance(res, Mapping) and isinstance(res.get("cc"), Mapping) else None
    if cc is None:
        return
    runs = cc.get("runs") if isinstance(cc.get("runs"), list) else []
    row = {"duration": read_seconds(res), "turns": cc.get("turns"), "usage": cc.get("usage"),
           "skill_version": cc.get("skill_version"), "job_dir": cc.get("job_dir"), "failure": cc.get("failure"),
           "runs": len(runs), "ok": bool(res.get("ok")) if isinstance(res, Mapping) else False}
    await S.put(s, f"{RECORD_PREFIX}{key}", row)
    fail = row["failure"] if isinstance(row["failure"], Mapping) else None
    logger.info("vision claude_code read %s: %.0f s, %s turns, %s runs, skill %s, job %s%s", key, row["duration"],
                row["turns"], row["runs"], row["skill_version"], row["job_dir"],
                f", failed ({fail.get('kind')}: {str(fail.get('reason') or '')[:200]})" if fail else "")


async def maybe_prune(s: Any, now: datetime, ls: Any) -> int:
    """Once a day (IST date, remembered in the live store): deletes the job folders older than the owner's days.
    Returns how many were deleted (0 when already done today or the private package has no Claude Code module)."""
    from app.amw_vision import live_store as S
    from app.amw_vision.watcher import ist
    today = ist(now).date().isoformat()
    last = await S.get(s, PRUNE_KEY)
    if isinstance(last, Mapping) and last.get("day") == today:
        return 0
    C = _module()
    cc = settings_of(ls)
    if C is None or cc is None:
        return 0
    try:
        n = int(await asyncio.to_thread(C.prune, Path(cc.jobs_root), cc.keep_days, now) or 0)
    except Exception as exc:  # noqa: BLE001 - a prune that fails is tried again tomorrow; the reads go on
        logger.warning("vision claude_code: job folder prune failed (%s: %s)", exc.__class__.__name__, exc)
        n = 0
    await S.put(s, PRUNE_KEY, {"day": today, "deleted": n})
    if n:
        logger.info("vision claude_code: %d job folders older than %d days deleted", n, cc.keep_days)
    return n


__all__ = ["BACKEND", "RECORD_PREFIX", "PRUNE_KEY", "DEFAULTS", "settings_of", "cost_line", "total_text", "record",
           "maybe_prune", "read_seconds", "day_seconds"]
