"""VISION LIVE (owner order "vision live first"): the stored state of the live vision analyst, as JSON rows in
`runtime_counters` (name `amw_vision_live`; no migration). Nothing here reads a chart, decides or touches an order.

Keys (one row each):
- `plan`            the current plan {id, json, mode, status APPROVED | NOT_REVIEWED | BROKEN, approved, created_at,
                    ref_close, levels, broken {kind, level, at}, fired [events]}
- `corr:<stamp>`    one owner correction {at, plan_id, text, image_b64, media_type}; the newest IMAGES_KEPT keep their image
- `await`           the owner pressed [Correct]: {plan_id, until} - his next text / photo is the correction
- `day:<IST date>`  caps and cost of that IST day {used {FULL, REVISE, CHECK}, cost, reads}
- `q:<stamp>`       one queued read {mode, trigger, event, plan_id, correction, then_total, status, at, note}
- `watch`           the watcher's own memory {last_price, last_day, gap_day, close_day}
- `live_days`       the IST days with a message (the first 3 are labelled VISION LIVE TEST)
- `cb:<nonce>`      one Telegram button (one-time nonce + HMAC, the chat it was sent to, expiry, used_at)
Settings (the AMW A1 runner settings' `vision` sub-dict, as parse_vision): caps {full, revise, check}, typical_move,
effort_check, correct_window_minutes; AMW-CC (order 15): vision_backend (claude_code | api | engine, owner org only),
cc_model, cc_max_turns, cc_time_limit_min, cc_keep_days; AMW-SCN S2: preopen_gap_points.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import secrets
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.amw_vision.supply import VISION_KEY

logger = logging.getLogger(__name__)

NAME = "amw_vision_live"
MODES = ("FULL", "REVISE", "CHECK")
DEFAULT_CAPS = {"FULL": 1, "REVISE": 3, "CHECK": 4}
BREAK = "BREAK"                    # addendum 3: automatic FULL reads after a break, counted on their own
LOCAL = "LOCAL"                    # addendum 7: the LOCAL read after a confirmed break (counted with the break reads)
JOB_MODES = (*MODES, LOCAL)
TYPES = (*MODES, BREAK, LOCAL)     # read types counted per day / week
DEFAULT_BREAK_CAP = 3
DEFAULT_CONFIRM_BARS = 1           # owner (confirmed breaks): closed bars beyond after the suspected one
DEFAULT_EFFORT_BREAK = "medium"
DEFAULT_RELEVANCE_MULTIPLIER = 1.0
DEFAULT_SR_TOLERANCE_PCT = 0.1    # owner 11 Dec: provisional until he gives his value (a setting, not a book rule)
DEFAULT_RELEVANCE_PCT = 2.0        # owner: "Relevance 2 percent" (VL-Q18); his setting decides
DEFAULT_MAX_AGE = 3                # addendum 5: a plan is used for at most this many sessions before a FULL read (his setting)
DEFAULT_FULL_AT = "08:00"          # addendum 4: the daily FULL read (IST, trading days), so it knows the expected open
DEFAULT_TYPICAL_MOVE = "100-200"
EFFORTS = ("low", "medium", "high", "xhigh", "max")
DEFAULT_CORRECT_WINDOW_MIN = 30
HISTORY = 20                      # corrections handed to every later read (text only)
IMAGES_KEPT = 3                   # the newest corrections keep their chart image
CALLBACK_PREFIX = "av:"           # Telegram callback_data of the vision buttons: av:<nonce> (well inside 64 bytes)
CALLBACK_DAYS = 3                 # a button older than this answers "expired"
QUEUE_KEEP_DAYS = 7
APPROVED, NOT_REVIEWED, BROKEN = "APPROVED", "NOT_REVIEWED", "BROKEN"
# AMW-CC (owner order 15): which backend answers a read. `api` = today's path (the default until the owner accepts the proof);
# `claude_code` = Claude Code on the VPS with the owner's Claude plan; `engine` = the engine read only (no AI). Owner org only.
CLAUDE_CODE, API, ENGINE = "claude_code", "api", "engine"
BACKENDS = (CLAUDE_CODE, API, ENGINE)
DEFAULT_BACKEND = API
DEFAULT_CC_MODEL = "opus"          # owner setting (Opus)
DEFAULT_CC_MAX_TURNS = 40          # provisional
DEFAULT_CC_TIME_LIMIT_MIN = 15     # provisional (order section 3)
DEFAULT_CC_KEEP_DAYS = 14          # provisional (order section 4)
# AMW-SCN S2: the 08:00 FULL read always runs when GIFT moved more than this (points, against its own previous close);
# 0 = provisional: the distance from the previous close to the nearest plan level (computed by skip.decide)
DEFAULT_PREOPEN_GAP_POINTS = 0
PREOPEN_GAP_MAX = 5000
CC_MODEL_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-.[]")


# ------------------------------------------------------------------ settings
@dataclass(frozen=True)
class LiveSettings:
    caps: Mapping[str, int] = field(default_factory=lambda: dict(DEFAULT_CAPS))
    typical_move: str | None = DEFAULT_TYPICAL_MOVE
    effort_check: str | None = None                         # None = the private package's own default
    correct_window_minutes: int = DEFAULT_CORRECT_WINDOW_MIN
    caps_on: bool = True           # owner 9 Dec (fix 1, 7): caps ON by default, FULL 1 / REVISE 3 / CHECK 4 per day; his
                                   # setting `caps_on` false turns them off (8 Dec testing default superseded)
    break_cap: int = DEFAULT_BREAK_CAP                      # addendum 3: automatic break FULL reads per day
    effort_break: str = DEFAULT_EFFORT_BREAK                # addendum 3: break re-reads run at this effort
    relevance_multiplier: float = DEFAULT_RELEVANCE_MULTIPLIER   # addendum 2: x the 10-day average daily range
    relevance_pct: float = DEFAULT_RELEVANCE_PCT                 # addendum 3: % of the last price
    full_at: str = DEFAULT_FULL_AT                               # addendum 4: "HH:MM" IST
    plan_max_age: int = DEFAULT_MAX_AGE                          # addendum 5: sessions
    full_after_expiry: bool = True                               # addendum 5: always a FULL read after an expiry
    zoom_5m: bool = True                                         # addendum 6: the 5m image starts at the plan area / REZ base
    break_confirm_bars: int = DEFAULT_CONFIRM_BARS               # owner: a zone / REZ / line break is confirmed by these bars
    patterns: Mapping[str, Any] = field(default_factory=dict)    # addendum 7: candle-pattern thresholds (patterns.Thresholds)
    review_on: bool = True          # owner 11 Dec (prompt v2.9 0b): every read reviewed before Telegram; `review` false = off
    sr_tolerance_pct: float = DEFAULT_SR_TOLERANCE_PCT           # owner 11 Dec (8f): "S/R tolerance %" (provisional 0.1)
    backend: str = DEFAULT_BACKEND                               # AMW-CC: `vision_backend` (owner org only, backend_for)
    cc_model: str = DEFAULT_CC_MODEL                             # AMW-CC: the Claude Code model
    cc_max_turns: int = DEFAULT_CC_MAX_TURNS                     # AMW-CC: max turns of one `claude -p` run
    cc_time_limit_min: int = DEFAULT_CC_TIME_LIMIT_MIN           # AMW-CC: time limit of one run (minutes)
    cc_keep_days: int = DEFAULT_CC_KEEP_DAYS                     # AMW-CC: job folders kept this many days
    preopen_gap_points: int = DEFAULT_PREOPEN_GAP_POINTS         # AMW-SCN S2: 0 = the nearest plan level's distance


def parse_live(raw: Any) -> LiveSettings:
    """The live settings from the stored AMW A1 runner settings (`vision` sub-dict); a missing / bad value = default."""
    v = raw.get(VISION_KEY) if isinstance(raw, Mapping) else None
    v = v if isinstance(v, Mapping) else {}
    caps = dict(DEFAULT_CAPS)
    if isinstance(v.get("caps"), Mapping):
        for k, x in v["caps"].items():
            m = str(k).upper()
            try:
                if m in caps and int(x) >= 0:
                    caps[m] = int(x)
            except (TypeError, ValueError):
                continue
    tm = v.get("typical_move")
    tm = str(tm).strip() if tm not in (None, "") else DEFAULT_TYPICAL_MOVE
    eff = str(v.get("effort_check") or "").lower()
    try:
        win = int(v.get("correct_window_minutes") or DEFAULT_CORRECT_WINDOW_MIN)
    except (TypeError, ValueError):
        win = DEFAULT_CORRECT_WINDOW_MIN
    off = v.get("caps_on") is False or str(v.get("caps_on")).strip().lower() in ("false", "off", "no", "0")
    caps_on = not off
    brk = _num_or(v.get("break_cap"), DEFAULT_BREAK_CAP, low=0)
    eb = str(v.get("effort_break") or "").lower()
    return LiveSettings(caps, tm, eff if eff in EFFORTS else None, max(1, win), caps_on, int(brk),
                        eb if eb in EFFORTS else DEFAULT_EFFORT_BREAK,
                        float(_num_or(v.get("relevance_multiplier"), DEFAULT_RELEVANCE_MULTIPLIER, low=0, strict=True)),
                        float(_num_or(v.get("relevance_pct"), DEFAULT_RELEVANCE_PCT, low=0, strict=True)),
                        _hhmm(v.get("full_at")), max(1, int(_num_or(v.get("plan_max_age"), DEFAULT_MAX_AGE, low=1))),
                        not _off(v.get("full_after_expiry")), not _off(v.get("zoom_5m")),
                        max(1, int(_num_or(v.get("break_confirm_bars"), DEFAULT_CONFIRM_BARS, low=1))),
                        dict(v["patterns"]) if isinstance(v.get("patterns"), Mapping) else {},
                        not _off(v.get("review")),
                        float(_num_or(v.get("sr_tolerance_pct"), DEFAULT_SR_TOLERANCE_PCT, low=0, strict=True)),
                        _backend(v.get("vision_backend")), _cc_model(v.get("cc_model")),
                        _whole_or(v.get("cc_max_turns"), DEFAULT_CC_MAX_TURNS),
                        _whole_or(v.get("cc_time_limit_min"), DEFAULT_CC_TIME_LIMIT_MIN),
                        _whole_or(v.get("cc_keep_days"), DEFAULT_CC_KEEP_DAYS),
                        _gap_points(v.get("preopen_gap_points")))


def _backend(x: Any) -> str:
    """The stored `vision_backend` when it is one of BACKENDS, else the default (`api`)."""
    b = str(x or "").strip().lower()
    return b if b in BACKENDS else DEFAULT_BACKEND


def _cc_model(x: Any) -> str:
    """A model name (an alias such as `opus` or a model id: lower-case letters, digits, - . [ ]), else the default."""
    m = str(x or "").strip().lower()
    return m if m and len(m) <= 64 and set(m) <= CC_MODEL_CHARS else DEFAULT_CC_MODEL


def _whole_or(x: Any, default: int) -> int:
    """A whole number >= 1 from the stored value (bool refused), else the default."""
    if isinstance(x, bool):
        return default
    f = _num_or(x, float(default), low=1)
    return int(f) if f == int(f) else default


def _gap_points(x: Any) -> int:
    """AMW-SCN S2: a whole number 0..PREOPEN_GAP_MAX from the stored `preopen_gap_points` (bool refused), else the default."""
    if isinstance(x, bool):
        return DEFAULT_PREOPEN_GAP_POINTS
    f = _num_or(x, float(DEFAULT_PREOPEN_GAP_POINTS), low=0)
    return int(f) if f == int(f) and f <= PREOPEN_GAP_MAX else DEFAULT_PREOPEN_GAP_POINTS


def backend_for(ls: LiveSettings, owner_org: bool) -> str:
    """AMW-CC owner-only guard (order section 6): `claude_code` / `engine` run only for the owner's organisation (the Claude
    plan login is the owner's own); any other organisation always gets `api`, and the refusal is logged."""
    b = ls.backend if ls.backend in BACKENDS else DEFAULT_BACKEND
    if b != API and not owner_org:
        logger.warning("vision live: backend %s refused for an organisation that is not the owner's - api", b)
        return API
    return b


def refused_backend(values: Any, owner_org: bool) -> str | None:
    """The settings write guard: the reason when `values` (an AMW A1 runner row) stores a `vision_backend` other than `api`
    for an organisation that is not the owner's; None when the row may be stored."""
    v = values.get(VISION_KEY) if isinstance(values, Mapping) else None
    if not isinstance(v, Mapping) or "vision_backend" not in v or owner_org:
        return None
    if str(v.get("vision_backend") or "").strip().lower() in ("", API):
        return None
    return "the analysis engine can be changed for the owner's organisation only"


def _off(x: Any) -> bool:
    """An owner on / off setting turned off (False or an off word); missing = on."""
    return x is False or str(x).strip().lower() in ("false", "off", "no", "0")


def _hhmm(x: Any) -> str:
    """'HH:MM' (00:00-23:59) from the stored value, else the 08:00 default."""
    try:
        h, m = (int(p) for p in str(x).strip().split(":"))
    except (TypeError, ValueError):
        return DEFAULT_FULL_AT
    return f"{h:02d}:{m:02d}" if 0 <= h < 24 and 0 <= m < 60 else DEFAULT_FULL_AT


async def save_gift(session: AsyncSession, d: date, price: float, at: datetime, broker_prev: float | None = None) -> None:
    """Addendum 4: GIFT Nifty's price at the NIFTY close of day `d` (the gap baseline of the next 08:00 read); `broker_prev` =
    the quote's own "previous close" at that time, kept for the owner's check (VL-Q20, choice C)."""
    await put(session, f"gift:{d.isoformat()}", {"price": float(price), "at": _iso(at), "broker_prev_close": broker_prev})


async def gift_before(session: AsyncSession, d: date) -> dict | None:
    """The newest stored close snapshot of a day before `d`: {"day", "price", "at"} or None."""
    snaps = [(k[5:], v) for k, v in await rows(session, "gift:") if isinstance(v, dict) and k[5:] < d.isoformat()]
    if not snaps:
        return None
    day, v = max(snaps, key=lambda kv: kv[0])
    return {"day": day, **v}


def _num_or(x: Any, default: float, *, low: float, strict: bool = False) -> float:
    """A number >= low (> low when strict) from the stored value, else the default."""
    try:
        f = float(x)
    except (TypeError, ValueError):
        return default
    return f if (f > low if strict else f >= low) and f == f and f != float("inf") else default


# ------------------------------------------------------------------ rows
def _iso(t: datetime) -> str:
    return t.astimezone(UTC).isoformat()


def parse_at(v: Any) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(v))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=UTC)


async def _row(session: AsyncSession, key: str) -> Any:
    from app.db.models import RuntimeCounterRecord
    return await session.scalar(select(RuntimeCounterRecord).where(RuntimeCounterRecord.name == NAME,
                                                                     RuntimeCounterRecord.key == key[:80]))


def _load(text: str | None) -> Any:
    try:
        return json.loads(text or "null")
    except ValueError:
        return None


async def get(session: AsyncSession, key: str) -> Any:
    row = await _row(session, key)
    return _load(row.value) if row is not None else None


async def put(session: AsyncSession, key: str, value: Any) -> None:
    from app.db.models import RuntimeCounterRecord
    row = await _row(session, key)
    text = json.dumps(value, default=str, ensure_ascii=False)
    if row is None:
        session.add(RuntimeCounterRecord(name=NAME, key=key[:80], value=text, updated_at=datetime.now(UTC)))
    else:
        row.value, row.updated_at = text, datetime.now(UTC)
    await session.flush()


async def cas(session: AsyncSession, key: str, change: Callable[[Any], Any], tries: int = 3) -> Any:
    """Compare-and-set: the backend (buttons) and the worker (watcher, reads) write the same rows. `change(old)` returns the
    new value, or None to leave the row as it is. Returns the stored value (None when nothing was written)."""
    from app.db.models import RuntimeCounterRecord
    for _ in range(tries):
        row = await _row(session, key)
        if row is None:
            return None
        old_text = row.value
        new = change(_load(old_text))
        if new is None:
            return None
        text = json.dumps(new, default=str, ensure_ascii=False)
        got = await session.execute(update(RuntimeCounterRecord)
                                    .where(RuntimeCounterRecord.id == row.id, RuntimeCounterRecord.value == old_text)
                                    .values(value=text, updated_at=datetime.now(UTC))
                                    .execution_options(synchronize_session=False))
        if got.rowcount == 1:
            await session.flush()
            session.expire(row)
            return new
        session.expire(row)
    return None


async def rows(session: AsyncSession, prefix: str) -> list[tuple[str, Any]]:
    from app.db.models import RuntimeCounterRecord
    got = (await session.execute(select(RuntimeCounterRecord.key, RuntimeCounterRecord.value)
                                 .where(RuntimeCounterRecord.name == NAME, RuntimeCounterRecord.key.like(f"{prefix}%"))
                                 .order_by(RuntimeCounterRecord.key))).all()
    return [(k, _load(v)) for k, v in got]


def _stamp() -> str:
    """Row keys sort in the order the rows were written (the wall clock, whatever `now` a caller passes)."""
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f") + secrets.token_hex(2)


# ------------------------------------------------------------------ plan
async def current_plan(session: AsyncSession) -> dict | None:
    p = await get(session, "plan")
    return p if isinstance(p, dict) and p.get("id") else None


async def save_plan(session: AsyncSession, *, obj: Any, mode: str, levels: Mapping[str, Any] | None, ref_close: float | None,
                    now: datetime, update: Mapping[str, Any] | None = None, source: str | None = None) -> dict:
    """A new FULL / REVISE plan replaces the current one: NOT_REVIEWED until the owner approves (approval is optional).
    `update` (owner 10 Dec, a LOCAL read keeps the plan): the current plan it updates - its id and the events already sent
    stay, and its approval stays unless the trade side changed (side_changed). `source` (AMW-FALLBACK): "engine" for the
    engine read of record while the AI is unavailable; a vision read has none."""
    plan = {"id": secrets.token_hex(6), "json": obj, "mode": mode, "status": NOT_REVIEWED, "approved": False,
            "created_at": _iso(now), "ref_close": ref_close, "levels": dict(levels or {}), "broken": None, "fired": []}
    if source:
        plan["source"] = source
    if isinstance(levels, Mapping) and isinstance(levels.get("scenarios"), list) and levels.get("scenarios"):
        plan.update(active=levels.get("active"), scenarios_broken=[])    # AMW-SCN (contract 3): the scenario live now
    if isinstance(update, Mapping) and update.get("id"):
        plan.update(id=update["id"], fired=list(update.get("fired") or []))
        if update.get("approved") and not side_changed(update.get("levels"), levels):
            plan.update(status=APPROVED, approved=True, approved_at=update.get("approved_at"))
    await put(session, "plan", plan)
    return plan


def _sides(levels: Mapping[str, Any] | None) -> set[str]:
    return {str(a.get("side")).lower() for a in (levels or {}).get("areas") or [] if isinstance(a, Mapping) and a.get("side")}


def side_changed(old: Mapping[str, Any] | None, new: Mapping[str, Any] | None) -> bool:
    """Owner 10 Dec: the trade side of the plan (its areas' buy / sell) is not the same any more - approval is asked again."""
    a, b = _sides(old), _sides(new)
    return bool(a and b and a != b)


async def save_layer(session: AsyncSession, plan_id: str, layer: Mapping[str, Any], now: datetime) -> None:
    """Order "terminal waves": the read's drawing (per timeframe its bar times and the elements its Telegram charts draw),
    kept beside the plan it belongs to (one row; the next FULL / REVISE read replaces it, a CHECK replaces the timeframes it
    drew on) - display only."""
    await put(session, "layer", {"plan_id": plan_id, "at": _iso(now), "tfs": dict(layer)})


REVIEW_FIELDS = ("verdict", "findings", "recomputed", "response", "fixed", "kept", "line", "note", "entry_ok", "analyst",
                 "calls", "cost_usd", "review_seconds", "fix_seconds")


async def save_review(session: AsyncSession, job_key: str, *, mode: str, review: Mapping[str, Any], final: Any,
                      now: datetime) -> None:
    """Owner 11 Dec (prompt v2.9 0b, item 7): one row per reviewed read - the analyst's answer (when FIX replaced it), the
    reviewer's findings and the final answer, for the track record (later: which review items catch most errors). Kept."""
    row = {k: review.get(k) for k in REVIEW_FIELDS if k in review}
    await put(session, f"rv:{job_key[2:] if job_key.startswith('q:') else job_key}",
              {**row, "mode": mode, "at": _iso(now), "final": final})


async def reviews(session: AsyncSession) -> list[dict]:
    """The stored reviews, oldest first."""
    return [v for _, v in await rows(session, "rv:") if isinstance(v, dict)]


async def layer_of(session: AsyncSession, plan_id: str | None) -> dict | None:
    """The stored drawing of this plan (None: none stored, or it belongs to another plan)."""
    row = await get(session, "layer")
    return row if isinstance(row, dict) and plan_id and row.get("plan_id") == plan_id else None


def check_status(plan: Mapping[str, Any] | None) -> str:
    """The plan status a CHECK read and its message carry: APPROVED or NOT_REVIEWED (a broken plan keeps its approval)."""
    return APPROVED if plan and plan.get("approved") else NOT_REVIEWED


async def approve(session: AsyncSession, plan_id: str, now: datetime) -> str:
    """The [Approve plan] button: the reply line."""
    cur = await current_plan(session)
    if cur is None or cur.get("id") != plan_id:
        return "This plan is no longer the current one - nothing changed."
    if cur.get("status") == BROKEN:
        return "This plan is already broken - press Re-read now for a new plan."
    if cur.get("approved"):
        return "Plan already approved."

    def change(p):
        if not isinstance(p, dict) or p.get("id") != plan_id or p.get("status") == BROKEN:
            return None
        return {**p, "status": APPROVED, "approved": True, "approved_at": _iso(now)}
    return "Plan approved." if await cas(session, "plan", change) else "Could not approve - try again."


async def mark_fired(session: AsyncSession, plan_id: str, event: str) -> bool:
    """Records an event on the plan (each event once per plan). False when it was already fired or the plan changed."""
    def change(p):
        if not isinstance(p, dict) or p.get("id") != plan_id or event in (p.get("fired") or []):
            return None
        return {**p, "fired": [*(p.get("fired") or []), event]}
    return await cas(session, "plan", change) is not None


async def set_trigger(session: AsyncSession, plan_id: str, trigger: Mapping[str, Any] | None, now: datetime) -> bool:
    """Owner 10 Dec ("Ho"): a CHECK read's trigger_level replaces the plan's watched trigger (None = nothing to watch);
    `set_at` = from when closed 5m bars count. False when the plan changed."""
    def change(p):
        if not isinstance(p, dict) or p.get("id") != plan_id:
            return None
        t = {**trigger, "set_at": _iso(now)} if trigger else None
        return {**p, "levels": {**(p.get("levels") or {}), "trigger": t}}
    return await cas(session, "plan", change) is not None


async def set_pending(session: AsyncSession, plan_id: str, item: str, data: Mapping[str, Any]) -> bool:
    """Owner (confirmed breaks): a SUSPECTED break waits on the plan for its confirmation. False when the item was already
    pending or fired, or the plan changed."""
    def change(p):
        if not isinstance(p, dict) or p.get("id") != plan_id or item in (p.get("pending") or {}) \
                or item in (p.get("fired") or []):
            return None
        return {**p, "pending": {**(p.get("pending") or {}), item: dict(data)}}
    return await cas(session, "plan", change) is not None


async def resolve_pending(session: AsyncSession, plan_id: str, item: str, *, confirmed: bool, judged_at: str) -> bool:
    """The suspected break is judged: confirmed -> the item is fired (never looked at again); false -> it stays valid and
    is looked at again only on bars after `judged_at`. False when it was not pending or the plan changed."""
    def change(p):
        if not isinstance(p, dict) or p.get("id") != plan_id or item not in (p.get("pending") or {}):
            return None
        pending = {k: v for k, v in (p.get("pending") or {}).items() if k != item}
        out = {**p, "pending": pending, "judged": {**(p.get("judged") or {}), item: judged_at}}
        if confirmed:
            out["fired"] = [*(p.get("fired") or []), item]
        return out
    return await cas(session, "plan", change) is not None


async def mark_broken(session: AsyncSession, plan_id: str, event: str, kind: str, level: float, at: datetime) -> bool:
    def change(p):
        if not isinstance(p, dict) or p.get("id") != plan_id or p.get("status") == BROKEN:
            return None
        return {**p, "status": BROKEN, "broken": {"kind": kind, "level": level, "at": _iso(at)},
                "fired": [*(p.get("fired") or []), event]}
    return await cas(session, "plan", change) is not None


async def switch_scenario(session: AsyncSession, plan_id: str, switches: Sequence[Mapping[str, Any]], *, exhausted: bool,
                          keep_approval: bool, at: datetime) -> dict | None:
    """AMW-SCN S3 (contract 3): the watcher's scenario switches on the plan row - `active` = the last switch's, each broken
    scenario appended to `scenarios_broken` ({"id", "at", "price", "why"}, append-only), `scenario_at` = the last switch's
    bar. The approval stays only when the trade side did not change (`keep_approval`, as side_changed). `exhausted` (no
    scenario left): the plan is BROKEN. None when the plan changed or was broken meanwhile."""
    if not switches:
        return None
    last = switches[-1]

    def change(p):
        if not isinstance(p, dict) or p.get("id") != plan_id or p.get("status") == BROKEN:
            return None
        if p.get("scenario_at") and str(p["scenario_at"]) >= str(last["at"]):
            return None                                   # another writer stored these bars already
        done = {b.get("id") for b in p.get("scenarios_broken") or [] if isinstance(b, dict)}
        add = [{"id": x["broken"], "at": x["at"], "price": x.get("price"), "why": x.get("why")} for x in switches
               if x.get("broken") and x["broken"] not in done]
        out = {**p, "active": last.get("active"), "scenarios_broken": [*(p.get("scenarios_broken") or []), *add],
               "scenario_at": last["at"]}
        if not keep_approval and p.get("approved"):
            out.update(status=NOT_REVIEWED, approved=False, approved_at=None)
        if exhausted:
            out.update(status=BROKEN, broken={"kind": "scenario", "level": last.get("price"), "at": _iso(at)})
        return out
    return await cas(session, "plan", change)


# ------------------------------------------------------------------ corrections
async def save_correction(session: AsyncSession, *, plan_id: str | None, text: str | None, image: bytes | None,
                          media_type: str | None, now: datetime) -> str:
    key = f"corr:{_stamp()}"
    await put(session, key, {"at": _iso(now), "plan_id": plan_id, "text": (text or None),
                             "image_b64": base64.b64encode(image).decode("ascii") if image else None,
                             "media_type": media_type if image else None})
    with_image = [(k, v) for k, v in await rows(session, "corr:") if isinstance(v, dict) and v.get("image_b64")]
    for k, v in with_image[:-IMAGES_KEPT]:
        await put(session, k, {**v, "image_b64": None, "media_type": None, "image_dropped": True})
    return key


async def correction(session: AsyncSession, key: str | None) -> dict | None:
    """{"text", "image", "media_type"} for run.read(correction=...), or None."""
    v = await get(session, key) if key else None
    if not isinstance(v, dict):
        return None
    img = base64.b64decode(v["image_b64"]) if v.get("image_b64") else None
    return {"text": v.get("text"), "image": img, "media_type": v.get("media_type") if img else None}


async def history(session: AsyncSession, limit: int = HISTORY, *, skip_key: str | None = None) -> list[dict]:
    """The last `limit` corrections, newest last: [{"at", "text"}] ("(chart image)" for an image without text). Addendum 6:
    a correction that came with a chart is the owner's chart example (a reference, never a rule): "chart": True, and the
    ones that still keep their image (the newest IMAGES_KEPT) carry it ("image", "media_type"). `skip_key`: the correction
    a REVISE read already carries (its chart is not sent twice)."""
    out = []
    for k, v in await rows(session, "corr:"):
        if isinstance(v, dict):
            chart = bool(v.get("image_b64") or v.get("image_dropped"))
            t = v.get("text") or ("(chart image)" if chart else None)
            if t:
                item: dict = {"at": v.get("at"), "text": t}
                if chart:
                    item["chart"] = True
                if v.get("image_b64") and k != skip_key:
                    item["image"] = base64.b64decode(v["image_b64"])
                    item["media_type"] = v.get("media_type") or "image/jpeg"
                out.append(item)
    return out[-limit:]


# ------------------------------------------------------------------ caps and cost per IST day
def _day_key(day: date) -> str:
    return f"day:{day.isoformat()}"


async def day(session: AsyncSession, d: date) -> dict:
    v = await get(session, _day_key(d))
    v = v if isinstance(v, dict) else {}
    used = {m: int((v.get("used") or {}).get(m) or 0) for m in TYPES}
    by = {k: {m: float((v.get(k) or {}).get(m) or 0.0) for m in TYPES} for k in ("cost_by", "secs_by")}
    return {"used": used, "cost": float(v.get("cost") or 0.0), "reads": int(v.get("reads") or 0),
            "skipped": int(v.get("skipped") or 0), **by,
            "patterns": [x for x in v.get("patterns") or [] if isinstance(x, dict)],
            "entries": [x for x in v.get("entries") or [] if isinstance(x, dict)]}


async def count_read(session: AsyncSession, d: date, mode: str, cost_usd: float, seconds: float | None = None, *,
                     uses_cap: bool = True) -> dict:
    """One read of the day: its count, its cost and (addendum 5, the weekly report) its cost and time by type.
    Owner 11 Dec: a read that failed (no plan, no charts) keeps its cost but does not use the day's cap (`uses_cap`
    False), so "Re-read now" can still run it."""
    cur = await day(session, d)
    if uses_cap:
        cur["used"][mode] = cur["used"].get(mode, 0) + 1
    cur["cost"] = round(cur["cost"] + float(cost_usd or 0.0), 4)
    cur["reads"] += 1
    cur["cost_by"][mode] = round(cur["cost_by"].get(mode, 0.0) + float(cost_usd or 0.0), 4)
    cur["secs_by"][mode] = round(cur["secs_by"].get(mode, 0.0) + float(seconds or 0.0), 1)
    await put(session, _day_key(d), cur)
    return cur


async def count_entry(session: AsyncSession, d: date, t: Mapping[str, float]) -> dict:
    """Owner (auto-trade timing): one vision entry's seconds from the pattern bar close to the CHECK answer and to the fill."""
    cur = await day(session, d)
    cur["entries"] = [*cur.get("entries", []), {k: float(v) for k, v in t.items()}]
    await put(session, _day_key(d), cur)
    return cur


def entry_line(items: list[dict]) -> str:
    """The averages of the entries' times, e.g. "Entries 3: pattern bar close -> CHECK answer 2.1 min, -> fill 2.2 min"."""
    def avg(k: str) -> float:
        xs = [float(x[k]) for x in items if isinstance(x.get(k), (int, float))]
        return sum(xs) / len(xs) / 60 if xs else 0.0
    return (f"Entries {len(items)}: pattern bar close -> CHECK answer {avg('to_answer_s'):.1f} min, "
            f"-> fill {avg('to_fill_s'):.1f} min")


async def count_pattern(session: AsyncSession, d: date, pattern: str, decision: str | None) -> dict:
    """Addendum 7, the report: a pattern event's CHECK answer (TRADE_NOW / WAIT / NO_TRADE, or None when the read failed)."""
    cur = await day(session, d)
    cur["patterns"] = [*cur["patterns"], {"pattern": pattern, "decision": decision}]
    await put(session, _day_key(d), cur)
    return cur


async def count_skip(session: AsyncSession, d: date) -> dict:
    """Addendum 5: the day's 08:00 FULL read was skipped (the plan still holds)."""
    cur = await day(session, d)
    cur["skipped"] += 1
    await put(session, _day_key(d), cur)
    return cur


async def week(session: AsyncSession, days: list[date]) -> dict:
    """Addendum 5: the week's totals - {"used", "skipped", "cost_by", "secs_by"} summed over `days`."""
    out: dict = {"used": dict.fromkeys(TYPES, 0), "skipped": 0, "cost_by": dict.fromkeys(TYPES, 0.0),
                 "secs_by": dict.fromkeys(TYPES, 0.0), "patterns": [], "entries": []}
    for d in days:
        cur = await day(session, d)
        out["skipped"] += cur["skipped"]
        out["patterns"] += cur["patterns"]
        out["entries"] += cur["entries"]
        for m in TYPES:
            out["used"][m] += cur["used"][m]
            out["cost_by"][m] = round(out["cost_by"][m] + cur["cost_by"][m], 4)
            out["secs_by"][m] = round(out["secs_by"][m] + cur["secs_by"][m], 1)
    return out


def week_text(label: str, w: Mapping[str, Any]) -> str:
    """The weekly Telegram report: FULL run / skipped, CHECK reads, cost and average time by type."""
    u, c, t = w["used"], w["cost_by"], w["secs_by"]
    full = u["FULL"] + u[BREAK]
    avg = lambda m: f"{t[m] / u[m] / 60:.1f} min" if u[m] else "-"   # noqa: E731
    kinds = [m for m in TYPES if u[m]]
    return "\n".join([
        f"Vision week {label}: FULL {full} run / {w['skipped']} skipped · LOCAL {u[LOCAL]} · REVISE {u['REVISE']} · "
        f"CHECK {u['CHECK']}",
        "Cost: " + " · ".join(f"{m} ${c[m]:.2f}" for m in kinds) + f" · total ${sum(c.values()):.2f}" if kinds
        else "Cost: no reads",
        "Average time: " + " · ".join(f"{m} {avg(m)}" for m in kinds) if kinds else "Average time: -",
        *([pattern_line(w.get("patterns") or [])] if w.get("patterns") else []),
        *([entry_line(w.get("entries") or [])] if w.get("entries") else [])])


def pattern_line(items: list[dict]) -> str:
    """Addendum 7: per pattern the CHECK answers, e.g. "Patterns: hammer 2 (TRADE_NOW 1 · WAIT 1) · tweezer top 1 (WAIT 1)"."""
    by: dict[str, dict[str, int]] = {}
    for x in items:
        d = by.setdefault(str(x.get("pattern")), {})
        k = str(x.get("decision") or "no answer")
        d[k] = d.get(k, 0) + 1
    return "Patterns: " + " · ".join(f"{p} {sum(d.values())} (" + " · ".join(f"{k} {n}" for k, n in d.items()) + ")"
                                     for p, d in by.items())


def over_cap(used: Mapping[str, int], caps: Mapping[str, int], mode: str) -> bool:
    return int(used.get(mode, 0)) >= int(caps.get(mode, 0))


def capped(ls: LiveSettings, used: Mapping[str, int], mode: str) -> bool:
    """The cap stops a read only while the owner has the caps ON (`caps_on`); off = counted and shown, never stopped.
    Owner 31 Dec: a FULL read answered by Claude Code (his Claude plan, no API credits) has no daily limit; the API caps,
    and the CHECK / REVISE / break caps, stay. Only the owner can save `claude_code` (owner-only route and guard)."""
    if mode == "FULL" and ls.backend == CLAUDE_CODE:
        return False
    return bool(ls.caps_on) and over_cap(used, ls.caps, mode)


def break_capped(ls: LiveSettings, used: Mapping[str, int]) -> bool:
    """Addendum 3: the day's automatic break FULL reads are used up (only while the caps are ON)."""
    return bool(ls.caps_on) and int(used.get(BREAK, 0)) + int(used.get(LOCAL, 0)) >= int(ls.break_cap)


def shown_caps(ls: LiveSettings) -> dict:
    """The caps as the messages show them: the numbers while ON, "∞" while OFF (testing)."""
    return {m: int(ls.caps.get(m, 0)) for m in MODES} if ls.caps_on else {m: "∞" for m in MODES}


def caps_line(used: Mapping[str, int], caps: Mapping[str, Any]) -> str:
    return " ".join(f"{m} {int(used.get(m, 0))}/{caps.get(m, 0)}" for m in MODES)


# ------------------------------------------------------------------ the read queue (the webhook queues; the worker runs)
async def busy(session: AsyncSession, mode: str = "FULL") -> bool:
    """A read of this mode is queued or running."""
    return any(isinstance(v, dict) and v.get("status") in ("queued", "running") and v.get("mode") == mode
               for _, v in await rows(session, "q:"))


async def enqueue(session: AsyncSession, mode: str, *, trigger: str, event: str | None, plan_id: str | None, now: datetime,
                  correction_key: str | None = None, then_total: bool = False, brk: Mapping[str, Any] | None = None,
                  pattern: Mapping[str, Any] | None = None) -> str | None:
    """Queues one read (addendum 7: a CHECK may carry the candle-pattern event). A second read of the same mode while one is still queued is not added (None) - except REVISE,
    which carries its own correction."""
    if mode != "REVISE":
        for k, v in await rows(session, "q:"):
            if isinstance(v, dict) and v.get("status") == "queued" and v.get("mode") == mode:
                if brk:                  # owner: one break read waits - the newest break replaces the queued one
                    await cas(session, k, lambda o: {**o, "trigger": trigger, "event": event, "plan_id": plan_id,
                                                     "break": dict(brk)} if isinstance(o, dict) and o.get("status") == "queued"
                              else None)
                    return k
                return None
    key = f"q:{_stamp()}"
    await put(session, key, {"mode": mode, "trigger": trigger, "event": event, "plan_id": plan_id, "at": _iso(now),
                             "correction": correction_key, "then_total": then_total, "status": "queued", "note": None,
                             "break": dict(brk) if brk else None, "pattern": dict(pattern) if pattern else None})
    return key


async def claim_next(session: AsyncSession) -> tuple[str, dict] | None:
    for key, v in await rows(session, "q:"):
        if isinstance(v, dict) and v.get("status") == "queued":
            got = await cas(session, key, lambda o: {**o, "status": "running"} if isinstance(o, dict) and o.get("status") == "queued" else None)
            if got is not None:
                return key, got
    return None


async def finish(session: AsyncSession, key: str, status: str, note: str | None = None) -> None:
    await cas(session, key, lambda o: {**(o or {}), "status": status, "note": (note or None)})


async def recover_and_prune(session: AsyncSession, now: datetime) -> None:
    """At the loop's start: a read left `running` by a stopped worker is `interrupted`; finished rows older than
    QUEUE_KEEP_DAYS and used / expired buttons are dropped."""
    from sqlalchemy import delete

    from app.db.models import RuntimeCounterRecord
    old: list[str] = []
    for key, v in await rows(session, "q:"):
        if not isinstance(v, dict):
            continue
        if v.get("status") == "running":
            await finish(session, key, "interrupted", "the worker stopped during the read")
        elif v.get("status") != "queued" and (parse_at(v.get("at")) or now) < now - timedelta(days=QUEUE_KEEP_DAYS):
            old.append(key)
    for key, v in await rows(session, "cb:"):
        exp = parse_at((v or {}).get("expires")) if isinstance(v, dict) else None
        if exp is None or exp < now - timedelta(days=1):
            old.append(key)
    if old:
        await session.execute(delete(RuntimeCounterRecord).where(RuntimeCounterRecord.name == NAME, RuntimeCounterRecord.key.in_(old)))
        await session.flush()


# ------------------------------------------------------------------ one-time buttons (nonce + HMAC, as telegram_inbound)
def _sig(tenant_id: int, kind: str, plan_id: str, nonce: str, chat_id: str) -> str:
    from app.core import config as app_config
    key = (app_config.JWT_SECRET_KEY or "atp").encode("utf-8")
    return hmac.new(key, f"amw_vision:{tenant_id}:{kind}:{plan_id}:{nonce}:{chat_id}".encode(), hashlib.sha256).hexdigest()


async def mint_button(session: AsyncSession, tenant_id: int, kind: str, plan_id: str | None, chat_id: str, now: datetime) -> str:
    """A new one-time nonce for one button; returns its callback_data."""
    nonce = secrets.token_urlsafe(12)
    pid = plan_id or ""
    await put(session, f"cb:{nonce}", {"tenant_id": tenant_id, "kind": kind, "plan_id": pid, "chat_id": str(chat_id),
                                       "sig": _sig(tenant_id, kind, pid, nonce, str(chat_id)),
                                       "expires": _iso(now + timedelta(days=CALLBACK_DAYS)), "used_at": None})
    return f"{CALLBACK_PREFIX}{nonce}"


async def claim_button(session: AsyncSession, tenant_id: int, data: str, chat_id: str, now: datetime) -> tuple[dict | None, str]:
    """(button row, "") once; else (None, why). Unknown / foreign / bad signature / other chat / expired / used."""
    nonce = data[len(CALLBACK_PREFIX):] if data.startswith(CALLBACK_PREFIX) else ""
    v = await get(session, f"cb:{nonce}") if nonce else None
    if not isinstance(v, dict) or v.get("tenant_id") != tenant_id:
        return None, "This button is not valid here."
    if not hmac.compare_digest(str(v.get("sig")), _sig(tenant_id, str(v.get("kind")), str(v.get("plan_id")), nonce, str(v.get("chat_id")))):
        return None, "This button is not valid here."
    if str(v.get("chat_id")) != str(chat_id):
        return None, "This button belongs to another chat."
    if (parse_at(v.get("expires")) or now) <= now:
        return None, "This button has expired."
    if v.get("used_at"):
        return None, "This button was already used."
    got = await cas(session, f"cb:{nonce}", lambda o: {**o, "used_at": _iso(now)} if isinstance(o, dict) and not o.get("used_at") else None)
    if got is None:
        return None, "This button was already used."
    return got, ""


__all__ = ["NAME", "MODES", "JOB_MODES", "TYPES", "LOCAL", "count_pattern", "pattern_line", "count_entry", "entry_line", "DEFAULT_CAPS", "LiveSettings", "parse_live", "get", "put", "cas", "rows", "current_plan",
           "save_plan", "check_status", "approve", "mark_fired", "mark_broken", "set_pending", "resolve_pending", "save_correction", "correction", "history",
           "day", "count_read", "save_review", "reviews", "over_cap", "capped", "shown_caps", "caps_line", "enqueue", "claim_next", "finish", "recover_and_prune",
           "mint_button", "claim_button", "CALLBACK_PREFIX", "APPROVED", "NOT_REVIEWED", "BROKEN", "parse_at",
           "BACKENDS", "CLAUDE_CODE", "API", "ENGINE", "DEFAULT_BACKEND", "backend_for", "refused_backend"]
