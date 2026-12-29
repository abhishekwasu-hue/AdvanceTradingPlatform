"""AMW-FALLBACK (owner 15 Dec: "the AI credit balance ran out and trading stopped - that must not happen"): while the AI
read is not available, the AMW A1 engine's own read (no AI cost) is the read of record, drawn on the chart and sent to
Telegram tagged TAG, and PAPER trading goes on from it.

Owner decisions: D1 YES - only while the AI is unavailable the engine read is drawn and sent (this lifts the engine's
SHADOW / "count off by default" for the outage only); D2 YES, PAPER only - an engine read never trades LIVE; D3 (default)
- when the AI comes back the next read is a FULL vision read and the engine read stops being the read of record; an open
engine-sourced position keeps his own exit settings.

- Detect (`error_kind`): a failed vision read whose model call failed is read for its kind from the provider's own reason
  (the private package logs it): no_credit / auth -> no retry; rate / unreachable -> one retry, then the fallback; any other
  call failure -> the fallback. The real reason goes to the log, a plain one to Telegram. A read that was answered but could
  not be used (declined, unreadable) is not an outage - it keeps the existing failed-read message.
- The outage state (`STATE_KEY`, one row of the vision live store) lasts until a read succeeds: one alert when it starts,
  one "AI read is back" line when it ends.
- `engine_full`: the engine read of the vision timeframes, saved as the current plan (source engine) with its drawing as
  the plan layer; one Telegram album + one note in structure words + the plan buttons. The charts and the plan layer
  show one drawing (`engine_chart`, owner 15 Dec): the reading of record's count and wave lines, the LIVE areas only and
  the invalidation / deciding levels; the note names the live areas the read timeframe's chart draws.
- `engine_check`: the entry check during the outage - the engine's own signal on the last closed bar of its signal
  timeframe on the plan's side is the TRADE_NOW; it goes through the vision auto-trade's own gates (auto.on_check with
  source engine: PAPER only, the method fit's hedged net-credit structure, every execute_structure gate). Numbers, lots and
  exits come only from his settings; nothing here adds a trading rule.

AMW-PARITY (owner decisions PAR-D1 / D4 / D5): every engine read asks for the plan (`PLAN_SETTINGS`: {"drawables":
"plan", "plan_signals": true}). The 15 min reading is the plan of record (`PLAN_TF`: its area, invalidation, deciding level
and its READY / WAIT words with the missing steps in the note); the charts draw only the plan's drawables. The entry check
reads the 5 min trigger timeframe (`TRIGGER_TF`) for the trigger only: a READY `amw_a1.plan_ready` signal on its last
closed bar on the plan side is the TRADE_NOW, whose answer is the 15 min plan of record read at that moment - through the
same gates as before (PAPER only, source engine).
Nothing here blocks or changes an order or an exit (ADR-0004); the AI is never involved (ADR-0006).

AMW-CC (owner order 15, section 5): the Claude Code backend's failures are kinds of their own (`CC_KINDS`, from the error
names, read before the API mapping) and never retried on the API key. cc_auth is an outage until the next good read;
cc_limit too, and when the CLI names its reset time `engine_tick` queues one FULL Claude read after it. cc_timeout /
cc_crash / cc_bad_output (`ONE_READ`) give the engine read for that read only, with the plain reason. The owner's setting
vision_backend = engine (`SETTING`) is not an outage: the engine read, tagged `SETTING_TAG`, no alert, no outage state.
"""
from __future__ import annotations

import asyncio
import contextlib
import html
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

logger = logging.getLogger(__name__)

TAG = "ENGINE READ (AI unavailable)"
ENGINE = "engine"                       # the plan's / the trade's read source
STATE_KEY = "ai_outage"                 # live store row while the AI read is not available
ENGINE_EVENT = "engine"                 # a CHECK queued by the outage tick for a newly closed signal-timeframe bar
LASTING = ("no_credit", "auth", "cc_auth", "cc_limit")   # no retry: the AI stays unavailable until it is fixed (cc_limit:
                                        # until its reset time, `engine_tick` then queues one FULL Claude read)
TRANSIENT = ("rate", "unreachable")     # one retry first (never a Claude Code kind: no API retry, ever)
# AMW-CC (owner order 15, section 5): the Claude Code backend's failures, from the private package's error names in the
# "model call failed: <Name>: <reason>" log line. Never a path to the API key: every one of them is an engine read.
CC_KINDS = {"ClaudeLimitError": "cc_limit", "ClaudeAuthError": "cc_auth", "ClaudeTimeoutError": "cc_timeout",
            "ClaudeCrashError": "cc_crash", "ClaudeBadOutputError": "cc_bad_output"}
ONE_READ = ("cc_timeout", "cc_crash", "cc_bad_output")   # this read only: the engine read + the reason, no outage state
SETTING = "engine"                      # kind of the owner's setting vision_backend = engine: not an outage (no alert,
                                        # no outage state, no "AI read is back" line)
SETTING_TAG = "ENGINE READ"             # the Telegram tag of an engine read chosen in the settings
RETRY_PAUSE_SECONDS = 20.0              # operational: the pause before the one retry of a busy / unreachable AI
PLAIN = {"no_credit": "the AI credit balance is used up", "auth": "the AI key is not accepted or not connected",
         "rate": "the AI service is busy", "unreachable": "the AI service could not be reached",
         "model": "the AI model is not available", "other": "the AI call failed",
         "cc_limit": "the Claude plan limit is reached", "cc_auth": "Claude Code needs a new login on the VPS",
         "cc_timeout": "the Claude read stopped at the time limit", "cc_crash": "the Claude read failed",
         "cc_bad_output": "Claude's plan could not be read after one retry",
         SETTING: "the engine read is chosen in the settings"}
CC_LINES = {"cc_auth": "Claude Code needs a new login on the VPS - engine read until then.",
            "cc_timeout": "Claude read stopped at the time limit - engine read.",
            "cc_crash": "Claude read failed - engine read.",
            "cc_bad_output": "Claude's plan could not be read after one retry - engine read."}
TF_WORDS = {"1d": "Daily", "1h": "1 hour", "15m": "15 min", "5m": "5 min"}
PLAN_TF = "15m"                          # PAR-D4: the plan of record is the engine's 15 min reading (its plan timeframe)
TRIGGER_TF = "5m"                        # PAR-D4: the plan's trigger timeframe - read for the READY trigger only
PLAN_MODEL = "amw_a1.plan_ready"         # the engine's signal: the reading's plan READY on the last closed trigger bar
PLAN_SETTINGS = {"drawables": "plan", "plan_signals": True}   # PAR-D1 / D5: the plan drawables + the plan READY signal
_PLAN_WORDS = re.compile(r"\b(READY|WAIT|NO TRADE)\s*:\s*(.*)$")
DEFAULT_BARS_SHOWN = 120                # display only, when the private package gives no bar count per timeframe
BACK_LINE = "AI read is back - this FULL read is the read of record again; the engine read stops."
_TYPE_KINDS = {"AuthenticationError": "auth", "PermissionDeniedError": "auth", "RateLimitError": "rate",
               "OverloadedError": "rate", "NotFoundError": "model", "APIConnectionError": "unreachable",
               "APITimeoutError": "unreachable", "InternalServerError": "unreachable", "ServiceUnavailableError": "unreachable"}
_LOG_REASON = re.compile(r"model call failed: (\w+)(?: (\d{3}))?: ?(.*)")
_NOTE_REASON = re.compile(r"model call failed \((\w+)\)")


# ------------------------------------------------------------------ detect
def _kind(name: str, status: int, text: str) -> str:
    if name in CC_KINDS:                 # AMW-CC: before the API mapping (its words, e.g. "limit", would read as rate)
        return CC_KINDS[name]
    from app.ai.providers import _anthropic_status_kind
    k = _anthropic_status_kind(SimpleNamespace(status_code=status, type=name, message=text))
    if k in ("no_credit", "auth", "rate", "model"):
        return k
    if name in _TYPE_KINDS:
        return _TYPE_KINDS[name]
    return "unreachable" if status >= 500 else "other"


def error_kind(res: Any) -> str | None:
    """The kind of a failed read's model-call failure (no_credit, auth, rate, unreachable, model, other); None when the
    read did not fail on the model call (it succeeded, or it was answered but could not be used)."""
    if not isinstance(res, Mapping) or res.get("ok"):
        return None
    for line in reversed([str(x) for x in res.get("log") or []]):
        m = _LOG_REASON.search(line)
        if m:
            return _kind(m.group(1), int(m.group(2) or 0), m.group(3))
    m = _NOTE_REASON.search(str(res.get("note") or ""))
    return _kind(m.group(1), 0, "") if m else None


def reason_of(res: Any) -> str:
    """The provider's own reason for the log (never sent to Telegram)."""
    if not isinstance(res, Mapping):
        return str(res)[:500]
    got = next((str(x) for x in reversed(res.get("log") or []) if "model call failed" in str(x)), None)
    text = got or str(res.get("note") or "")
    cc = res.get("cc")
    fail = cc.get("failure") if isinstance(cc, Mapping) else None
    reset = str(fail.get("reset_at") or "").strip() if isinstance(fail, Mapping) else ""
    if reset and reset_at(text, datetime.now(UTC)) is None:   # AMW-CC: the limit's reset time, when the CLI named it
        text = f"{text} (resets {reset})"
    return text[:500]


# AMW-CC: the reset time of a Claude plan limit, from the reason ("...|1735000000", "resets 3pm (Asia/Kolkata)",
# "resets 2030-01-08T10:00:00+00:00")
_EPOCH = re.compile(r"\|\s*(\d{10})\b")
_RESETS = re.compile(r"\bresets?\s+(?:at\s+)?([^|·;\n]+)", re.IGNORECASE)
_CLOCK = re.compile(r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*(?:\(([\w/+-]+)\))?$", re.IGNORECASE)


def _reset_words(raw: str) -> str:
    raw = raw.strip().rstrip(".").strip()
    while raw.endswith(")") and raw.count(")") > raw.count("("):
        raw = raw[:-1].strip()
    return raw


def reset_at(reason: str, now: datetime) -> datetime | None:
    """The limit's reset as a time (an epoch, an ISO time, or a clock time with its time zone named); None when not given
    or not certain (a clock time without a zone)."""
    from zoneinfo import ZoneInfo
    m = _EPOCH.search(reason or "")
    if m:
        return datetime.fromtimestamp(int(m.group(1)), tz=now.tzinfo or UTC)
    m = _RESETS.search(reason or "")
    if not m:
        return None
    raw = _reset_words(m.group(1))
    try:
        got = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return got if got.tzinfo else None
    except ValueError:
        pass
    c = _CLOCK.match(raw)
    if not c or not c.group(4):
        return None
    try:
        zone = ZoneInfo(c.group(4))
    except Exception:  # noqa: BLE001 - an unknown zone name: the reset is not certain
        return None
    hh, mm, ap = int(c.group(1)), int(c.group(2) or 0), (c.group(3) or "").lower()
    if ap:
        hh = hh % 12 + (12 if ap == "pm" else 0)
    if hh > 23 or mm > 59:
        return None
    local = now.astimezone(zone)
    at = local.replace(hour=hh, minute=mm, second=0, microsecond=0)
    return at if at > local else at + timedelta(days=1)


def reset_text(reason: str, now: datetime | None = None) -> str | None:
    """The reset time as the Telegram line shows it (IST when it is a known time, else the CLI's own words)."""
    from app.amw_vision.watcher import ist
    at = reset_at(reason, now or datetime.now(UTC))
    if at is not None:
        return f"{ist(at):%d %b %H:%M} IST"
    m = _RESETS.search(reason or "")
    return _reset_words(m.group(1))[:40] or None if m else None


def cc_line(kind: str, reason: str = "", now: datetime | None = None) -> str | None:
    """The plain Telegram reason of a Claude Code failure (order section 5); None for any other kind."""
    if kind == "cc_limit":
        reset = reset_text(reason, now)
        return ("Claude limit reached - engine read; " + (f"next Claude read after {reset}." if reset else
                "Claude is tried again at the next FULL read (or tap Re-read now)."))
    return CC_LINES.get(kind)


def plain(kind: str | None) -> str:
    return PLAIN.get(str(kind), PLAIN["other"])


# ------------------------------------------------------------------ the outage state
async def state(s: Any) -> dict | None:
    from app.amw_vision import live_store as S
    got = await S.get(s, STATE_KEY)
    return got if isinstance(got, dict) and got.get("since") else None


async def begin(s: Any, kind: str, reason: str, now: datetime) -> bool:
    """Marks the AI unavailable (keeps the first start time). True when this starts a new outage (one alert)."""
    from app.amw_vision import live_store as S
    old = await state(s)
    row = {**(old or {}), "since": (old or {}).get("since") or now.isoformat(), "kind": kind, "reason": reason[:300],
           "last_failed": now.isoformat()}
    row.pop("until", None)
    row.pop("retry", None)
    until = reset_at(reason, now) if kind == "cc_limit" else None
    if until is not None:                # AMW-CC: the Claude plan limit's reset - one FULL Claude read is queued after it
        row["until"] = until.isoformat()
    await S.put(s, STATE_KEY, row)
    return old is None


async def end(s: Any) -> dict | None:
    """Clears the outage; returns what it was (None when there was none)."""
    from app.amw_vision import live_store as S
    old = await state(s)
    if old is not None:
        await S.put(s, STATE_KEY, None)
    return old


async def keep_revise(s: Any, correction_key: str | None) -> None:
    """A correction saved during the outage: its REVISE read runs when the AI read is back (the newest one)."""
    from app.amw_vision import live_store as S
    old = await state(s)
    if old is not None and correction_key:
        await S.put(s, STATE_KEY, {**old, "revise": correction_key})


def alert_text(kind: str, reason: str = "", now: datetime | None = None) -> str:
    cc = cc_line(kind, reason, now)
    if cc is not None:                   # AMW-CC (order section 5): the plain Claude Code reason first
        return (f"{cc} Until Claude is back, the engine read (no AI cost) is drawn on the chart and sent here tagged {TAG}; "
                "PAPER trading goes on from it (never LIVE). Corrections and chart photos are saved for the next Claude read.")
    return (f"AI read not available: {plain(kind)}. Until it is back, the engine read (no AI cost) is drawn on the chart "
            f"and sent here tagged {TAG}; PAPER trading goes on from it (never LIVE). Corrections and chart photos are "
            "saved for the next AI read. Tap Re-read now to try the AI read again.")


# ------------------------------------------------------------------ the engine read
@dataclass
class EngineFrame:
    tf: str
    bars: tuple = ()                     # the closed contract Bars the engine read (as of `as_of`)
    as_of: datetime | None = None
    drawables: list = field(default_factory=list)
    reading: dict | None = None
    signals: tuple = ()                  # the engine's signals on this read's last closed bar (none when data problems)
    note: str | None = None
    plan: bool = False                   # read with PLAN_SETTINGS: `drawables` are the plan's drawables only
    gaps: tuple = ()                     # AMW-CHECK engine proof: the missing-bar stretches of this read (DataGap)
    price_gaps: tuple = ()               # TG-READ: the Daily frame's unfilled price gaps (engine_chart.price_gaps)
    version: str | None = None           # TG-GRADE section 11: the engine version that read it (deploy parity)


async def signal_timeframe(s: Any, tid: int) -> str:
    """The engine's signal timeframe from his AMW A1 runner settings (the runner's default when none is stored)."""
    from app.amw_a1.chart import stored_settings
    from app.workers import engine_runner as R
    try:
        return R.parse_settings(tid, await stored_settings(s, tid) or {}).signal_timeframe
    except R.SettingsProblem:
        return str(R.DEFAULTS["signal_timeframe"])


async def _zone_settings(s: Any, user: Any, key: str) -> Any:
    """His zone settings for the instrument (gap_min_pct for the Daily gaps); the platform settings when they cannot be
    read now."""
    from app.price_action.zones import store
    try:
        return await store.settings_for(s, int(user.tenant_id), key)
    except Exception as exc:  # noqa: BLE001 - a settings problem never stops the read
        with contextlib.suppress(Exception):
            await s.rollback()
        logger.info("zone settings not read (%s) - the platform settings are used", exc.__class__.__name__)
        return store.platform_settings()


async def engine_frames(s: Any, user: Any, now: datetime, tfs: Sequence[str] | None = None
                        ) -> tuple[list[EngineFrame], str | None, str]:
    """(one EngineFrame per timeframe the engine read, a plain problem when none could be read, the signal timeframe).
    The same request path as the AMW A1 chart layer (app/amw_a1/chart.build: closed bars only, no look-ahead), without
    its bot switch (D1: the outage lifts it)."""
    from app.ai.tools.copilot import lake_key
    from app.amw_a1 import chart as C
    from app.amw_a1 import loader
    from app.amw_vision import engine_chart as EC
    from app.amw_vision import supply as D
    from app.amw_vision.live import INSTRUMENT
    from app.engine_provider.contract import INTERFACE_VERSION, EngineResult
    from app.workers import engine_runner as R
    engine = loader.load()
    if engine is None:
        return [], "the AMW A1 engine is not installed", str(R.DEFAULTS["signal_timeframe"])
    cfg = await C.runner_settings(s, user)
    settings = {**dict(cfg.engine_settings), **PLAN_SETTINGS}     # PAR-D1 / D5: the plan drawables + the plan READY signal
    try:                                                           # the read never fails on his settings' read
        grade = grade_settings(await C.stored_settings(s, user.tenant_id))
    except Exception:  # noqa: BLE001
        grade = {}
    if grade:
        settings["grade_settings"] = grade                         # TG-GRADE section 2: only what he set
    cfg = replace(cfg, engine_settings=settings)
    have = C.engine_timeframes(engine, settings)
    watch = R.Watch(key=lake_key(INSTRUMENT), exchange="NSE", broker_symbol=INSTRUMENT, name=INSTRUMENT)
    zone_settings = await _zone_settings(s, user, lake_key(INSTRUMENT))
    out: list[EngineFrame] = []
    for tf in tfs or D.TIMEFRAMES:
        if tf not in have:
            continue
        try:
            request, gaps = await C.build(s, user, cfg, watch, have, tf, now)
        except Exception as exc:  # noqa: BLE001 - this timeframe is not read now; the others go on
            await s.rollback()
            logger.info("engine read %s: request not built (%s)", tf, exc.__class__.__name__)
            continue
        if request is None:
            continue
        try:
            result = await R.read_engine(engine, request, cfg)
        except Exception as exc:  # noqa: BLE001 - a failing or slow read is "not read now"
            logger.info("engine read %s failed (%s)", tf, exc.__class__.__name__)
            continue
        if not isinstance(result, EngineResult) or result.interface != INTERFACE_VERSION:
            continue
        frame = request.frames.get(tf)
        signals = () if result.data_problems else tuple(x for x in result.signals if x.timeframe == tf)
        bars = tuple(frame.bars) if frame is not None else ()
        price_gaps = tuple(EC.price_gaps(bars, request.as_of, zone_settings)) if tf == EC.GAP_TIMEFRAME else ()
        out.append(EngineFrame(tf=tf, bars=bars, as_of=request.as_of,
                               drawables=C.drawables_of(result, tf), reading=C.reading_of(result, tf), signals=signals,
                               note="; ".join(x for x in (C.gaps_reason(gaps) if gaps else None, C.history_note(request)) if x) or None, plan=True, gaps=tuple(gaps or ()),
                               price_gaps=price_gaps, version=str(result.version)))
    return out, (None if out else "the engine could not read the NIFTY bars now"), cfg.signal_timeframe


def _f(x: Any) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


GRADE_KEYS = {"typical_move": "typical_move_points", "horizon_sessions": "horizon_sessions"}


def grade_settings(raw: Any) -> dict:
    """TG-GRADE (order 14, section 2): the owner settings the plan of record uses, from his stored vision settings - only
    the ones he actually set (a code default is never passed as his: the engine then flags its provisional value)."""
    from app.amw_vision.supply import VISION_KEY
    v = raw.get(VISION_KEY) if isinstance(raw, Mapping) else None
    if not isinstance(v, Mapping):
        return {}
    return {name: v[key] for key, name in GRADE_KEYS.items() if v.get(key) not in (None, "")}


def side_word(x: Any) -> str | None:
    """The plan's internal side ("buy" / "sell", as the vision plan json) of an engine area or signal side."""
    return {"demand": "buy", "buyer": "buy", "supply": "sell", "seller": "sell"}.get(str(x or "").lower())


def engine_answer(reading: Mapping[str, Any] | None, *, tf: str, as_of: datetime | None, last: float | None,
                  trade_now: bool = False) -> dict:
    """The engine reading as a plan json in the vision answer's shape (q.plans[0]: side, area, invalidation, projections;
    q.plan_invalidation; q.deciding; decision), so the plan levels, the watcher, option_fit and the auto-trade read it
    as they read a vision plan. Only the reading's own values; a reading without an area has no plan (no trade)."""
    r = dict(reading or {})
    area = r.get("area") if isinstance(r.get("area"), Mapping) else None
    side = side_word((area or {}).get("side"))
    plans = []
    if side and _f(area.get("low")) is not None and _f(area.get("high")) is not None:
        plans.append({"type": "0", "side": side, "area": {"low": float(area["low"]), "high": float(area["high"])},
                      "invalidation": _f(r.get("invalidation")),
                      "projections": [float(x) for x in r.get("next") or [] if _f(x) is not None],
                      "Q4_status": "READY" if trade_now else "WAIT"})
    return {"source": ENGINE, "engine": {"timeframe": tf, "as_of": as_of.isoformat() if as_of else None,
                                         "status": r.get("status"), "trend": r.get("trend"),
                                         "pending": r.get("pending") if isinstance(r.get("pending"), str) else None,
                                         "review": r.get("review_note") if isinstance(r.get("review_note"), str) else None,
                                         # AMW-CHECK: the checklist and plan B, information only (plan B never a plan here)
                                         "checklist": [x for x in r.get("checklist") or [] if isinstance(x, Mapping)],
                                         "plan_b": r.get("plan_b") if isinstance(r.get("plan_b"), Mapping) else None},
            "q": {"plans": plans, "plan_invalidation": _f(r.get("invalidation")), "deciding": _f(r.get("deciding_level"))},
            "decision": {"action": "TRADE_NOW" if trade_now and plans else "WAIT", "plan_ref": "0"},
            "readings": [{"direction": r.get("trend")}] if r.get("trend") else [],
            "last": {"price": last}}


def plan_side(plan: Mapping[str, Any] | None) -> str | None:
    areas = ((plan or {}).get("levels") or {}).get("areas") or []
    return side_word({"buy": "buyer", "sell": "seller"}.get(str((areas[0] if areas else {}).get("side") or "").lower()))


def bars_shown(P: Any, tf: str) -> int:
    st = P.run.Settings() if P is not None else None
    got = (getattr(st, "bars", None) or {}).get(tf) if isinstance(getattr(st, "bars", None), Mapping) else None
    n = got or getattr(st, "default_bars", None) or DEFAULT_BARS_SHOWN
    return max(int(n), 10)


def _bar_index(bars: Sequence[Any], at: datetime) -> int | None:
    from app.amw_vision.engine_chart import bar_index
    return bar_index(bars, at)


def _when(x: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(x).replace("Z", "+00:00"))
    except ValueError:
        return None


def layer_item(fr: EngineFrame, n: int) -> dict:
    """One timeframe's drawing in the stored vision layer shape (chart_layer.draw_of reads it): bar start times with high /
    low and the same drawing as the Telegram chart (`engine_chart.drawing`: the reading of record's count labels at their
    bars and its wave lines (not extended), the live areas only, the invalidation and deciding levels)."""
    from app.amw_vision.engine_chart import clip_index, drawing
    dr = drawing(list(fr.bars)[-n:], fr.drawables, fr.reading, fr.plan, gaps=fr.price_gaps)
    return {"bars": [[b.start.isoformat(), b.high, b.low] for b in dr.bars], "own_only": True,   # timeframes never merged
            "labels": [dict(x) for x in dr.labels],
            "lines": [{**x, "kind": "wave", "family": "elliott", "extend": False} for x in dr.lines],
            "zones": [{"kind": "rez" if str(a.get("label") or "").upper().startswith("REZ")
                       else "demand" if a["side"] == "buyer" else "supply",
                       "side": a["side"],
                       "proximal": a["high"] if a["side"] == "buyer" else a["low"],
                       "distal": a["low"] if a["side"] == "buyer" else a["high"],
                       "from_bar": clip_index(dr.bars, a["at"]) or 0}          # clipped to the first shown bar, never dropped
                      for a in dr.areas]
            + [{"kind": "gap", "side": g["kind"], "proximal": g["high"] if g["kind"] == "up" else g["low"],
                "distal": g["low"] if g["kind"] == "up" else g["high"], "from_bar": clip_index(dr.bars, g["at"]) or 0}
               for g in dr.gaps],                                          # TG-READ: the Daily unfilled gaps
            "levels": [{"kind": x["kind"], "price": x["price"]} for x in dr.levels]
            # TG-GRADE section 8: the plan's levels, dashed while planned (the Terminal draws them as the PNG does)
            + [{"kind": f"grade_{x['kind']}", "price": x["price"], "text": x["text"], "solid": x["solid"]}
               for x in dr.grade]}                       # all of them: the Terminal scales its own price axis


def chart_png(fr: EngineFrame, n: int, title: str) -> bytes | None:
    from app.amw_vision.engine_chart import render
    return render(fr, n, title, TF_WORDS.get(fr.tf, fr.tf)) if fr.bars else None


def _n(x: Any) -> str:
    from app.amw_vision.watcher import _num
    return _num(float(x))


def review_words(note: Any) -> str | None:
    """AMW-SELFREVIEW: the engine's review line in user words - "Review: PASS" or "Review: FIX (n fixed)"; the engine's
    item ids stay out of the user's text. None when the reading carries no review line."""
    text = str(note or "")
    if text in ("Review: PASS", "Review: PASS (note reworded)"):    # REV-Q2: a fix that only reworded a note
        return text
    if text.startswith("Review: FIX"):
        items = [x for x in text.partition(" - ")[2].split(";") if x.strip()]
        return f"Review: FIX ({len(items)} fixed)" if items else "Review: FIX"
    return None


def count_lines(frames: Sequence[EngineFrame]) -> list[str]:
    """ENG-COUNT R1 / R3 / R4 (owner 22 Dec): one "Count (<timeframe>): ..." line per timeframe from the engine's own count
    line - the drawn count's rule check, the counts a rule removed, the forming wave's sub-count; a timeframe whose
    reading carries none says "UNVERIFIED - no count line from the engine"."""
    out = []
    for f in frames:
        note = (f.reading or {}).get("count_note") if isinstance(f.reading, Mapping) else None
        text = str(note)[len("Count: "):] if isinstance(note, str) and note.startswith("Count: ") else \
            "UNVERIFIED - no count line from the engine"
        out.append(f"Count ({TF_WORDS.get(f.tf, f.tf)}): {text}")
    return out


def plan_words(pending: Any) -> tuple[str, list[str]] | None:
    """(READY / WAIT / NO TRADE, the engine's words after it - for WAIT each missing step) from the reading's pending text;
    None when it carries none of the three words."""
    got = _PLAN_WORDS.search(str(pending or ""))
    if got is None:
        return None
    rest = got.group(2).strip()
    return got.group(1), ([x.strip() for x in rest.split(";") if x.strip()] if got.group(1) == "WAIT" else ([rest] if rest else []))


def plan_status_lines(obj: Mapping[str, Any]) -> list[str]:
    """The plan of record's READY / WAIT line and its missing steps (the engine's own words); the reading's pending text
    as it is when it has no plan words."""
    eng = obj.get("engine") or {}
    pending = eng.get("pending")
    if not pending:
        return []
    got = plan_words(pending)
    words = TF_WORDS.get(str(eng.get("timeframe") or ""), str(eng.get("timeframe") or ""))
    if got is None:
        return [f"Reading waits for: {pending}"]
    status, rest = got
    head = f"Plan ({words}): {status}" + (f" - {rest[0]}" if status != "WAIT" and rest else "")
    return [head] + (["Missing: " + " · ".join(rest)] if status == "WAIT" and rest else [])


def chart_area_line(frames: Sequence[EngineFrame], tf: str) -> str | None:
    """PAR-D1: the plan areas the other timeframes' charts draw, named as on the chart (information only)."""
    from app.amw_vision.engine_chart import area_text, plan_areas
    got = [f"{TF_WORDS.get(f.tf, f.tf)} {area_text(a)}" for f in frames if f.plan and f.tf != tf
           for a in sorted(plan_areas(f.drawables), key=lambda a: -a["high"])]
    return "Areas on the other charts (information only): " + " · ".join(got) if got else None


def live_area_line(fr: EngineFrame | None) -> str | None:
    """The live areas the chart of the read timeframe draws, named as on the chart (information only): the buyer area
    nearest below and the seller area nearest above the last close; None when there is none."""
    from app.amw_vision.engine_chart import area_text, live_areas, nearest
    if fr is None or not fr.bars:
        return None
    below, above = nearest(live_areas(fr.drawables), fr.bars[-1].close)
    got = [f"{area_text(a)} ({where})" for a, where in ((below, "nearest below"), (above, "nearest above")) if a is not None]
    words = TF_WORDS.get(fr.tf, fr.tf)
    return f"Live areas on the {words} chart (information only): " + " · ".join(got) if got else None


def _last_two(points: Any) -> list[float]:
    """The prices of the last two points in time order (key highs or key lows of one reading)."""
    got: list[tuple[datetime, float]] = []
    for x in points or []:
        t, p = (_when(x.get("at")), _f(x.get("price"))) if isinstance(x, Mapping) else (None, None)
        if t is not None and p is not None:
            got.append((t, p))
    return [p for _, p in sorted(got, key=lambda g: g[0])[-2:]]


def structure_words(reading: Mapping[str, Any] | None) -> str:
    """MAP-Q9: one timeframe's OWN swing structure from its reading's key highs / lows (never the top count's shared trend
    word): the last two highs and the last two lows both higher -> "higher highs / higher lows", both lower -> "lower
    highs / lower lows", otherwise "range"; fewer than two of either -> "no structure yet". A plain comparison only."""
    highs, lows = _last_two((reading or {}).get("key_highs")), _last_two((reading or {}).get("key_lows"))
    if len(highs) < 2 or len(lows) < 2:
        return "no structure yet"
    if highs[1] > highs[0] and lows[1] > lows[0]:
        return "higher highs / higher lows"
    if highs[1] < highs[0] and lows[1] < lows[0]:
        return "lower highs / lower lows"
    return "range"


# TG-READ (owner 24 Dec): the note step by step - trend -> count -> area -> correction / commitment -> checklist -> levels
# last - each line marked by meaning (green up / buyer, red down / seller, yellow wait / range). Plain text (the note is
# sent without parse mode), so the colour is the mark at the start of a line.
UP_MARK, DOWN_MARK, WAIT_MARK, NONE_MARK, COUNT_MARK = "🟢", "🔴", "🟡", "⚪", "🔵"
STEP_MARKS = ("1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣")
STATUS_MARK = {"READY": UP_MARK, "WAIT": WAIT_MARK, "NO TRADE": DOWN_MARK}


def direction_mark(words: str) -> str:
    """The colour mark of a direction / structure phrase: up words green, down words red, range yellow, none white."""
    w = str(words or "").lower()
    if not w or "no structure" in w or "none" in w or "unverified" in w:
        return NONE_MARK
    if "higher highs" in w or w.startswith("up") or "buyer" in w or "demand" in w:
        return UP_MARK
    if "lower highs" in w or w.startswith("down") or "seller" in w or "supply" in w:
        return DOWN_MARK
    return WAIT_MARK


def unmarked(line: str) -> str:
    """A note line without its colour / step mark and indent (what the line says)."""
    words = line.strip()
    head, _, rest = words.partition(" ")
    return rest if head and rest and not any(ch.isalnum() for ch in head.replace("\ufe0f", "").replace("\u20e3", "")) else words


def _section(lines: list[str], title: str, rows: Sequence[str]) -> None:
    """Adds one step with its rows (a step with no rows is left out; the shown steps are numbered in order)."""
    rows = [r for r in rows if r]
    if rows:
        shown = sum(1 for x in lines if x[:1].isdigit() and "\u20e3" in x[:3])
        lines += ["", f"{STEP_MARKS[min(shown, len(STEP_MARKS) - 1)]} {title}"] + list(rows)


def grade_frame(frames: Sequence[EngineFrame]) -> tuple[EngineFrame, Mapping[str, Any]] | None:
    """TG-GRADE: the decision chart's frame and its plan of record (the first reading that carries one)."""
    for f in frames:
        g = (f.reading or {}).get("grade") if isinstance(f.reading, Mapping) else None
        if isinstance(g, Mapping) and g.get("state"):
            return f, g
    return None


def read_id(frames: Sequence[EngineFrame]) -> str | None:
    """TG-GRADE section 11: a short id of this read (engine version + the bars' as-of per timeframe), printed in the note
    header so the live note and the proof can be matched."""
    import hashlib
    parts = [f"{f.tf}:{f.as_of.isoformat() if f.as_of else ''}:{f.version or ''}" for f in frames]
    return hashlib.sha1("|".join(parts).encode(), usedforsecurity=False).hexdigest()[:8] if parts else None


SETTING_WORDS = {"typical_move_points": "typical move (points)", "horizon_sessions": "horizon (sessions)",
                 "sl_buffer_points": "risk-level buffer (points)", "commitment_timeframe": "commitment chart",
                 "commitment_rule": "commitment rule", "refine_timeframe": "refine chart", "rsi_period": "RSI period",
                 "spread_width": "spread width", "strike_step": "strike step", "expiry_rule": "expiry",
                 "cluster_tolerance": "cluster tolerance", "sr_tolerance_pct": "S/R tolerance %"}
STATE_MARK = {"WATCH": WAIT_MARK, "ARMED": WAIT_MARK, "READY": UP_MARK, "IN TRADE": UP_MARK, "DONE": NONE_MARK,
              "VOID": DOWN_MARK}


def _pts(x: Any) -> str:
    v = _f(x)
    return "" if v is None else f"{v:,.0f} pts"


def grade_sections(lines: list[str], f: EngineFrame, g: Mapping[str, Any]) -> None:
    """TG-GRADE section 9, steps 3-7: the area of record (+ the measurements that meet there, the context area), the state
    with its missing step and trigger, the plan (entry rule, risk points, T1 / T2 with formula and points, the horizon
    verdict), the option block and the review. Information only: the levels of the user's own plan, PAPER."""
    words = TF_WORDS.get(f.tf, f.tf)
    side = "buyer" if g.get("side") == "up" else "seller"
    area, ctx = g.get("area") or None, g.get("context") or None
    rows = []
    if area:
        rows.append(f"{direction_mark(side)} Area of record ({words}, {side} side): {_n(area['low'])} - {_n(area['high'])}")
        if area.get("line"):
            rows.append(f"   🎯 Meets: {area['line']}")
    else:
        rows.append(f"{NONE_MARK} Area of record: none near price on the {words} chart")
    if g.get("confluence") and " · " in g["confluence"]:     # the confluence adds REZ / S/R / lines to the area
        rows.append(f"   ℹ️ {g['confluence']}")
    if ctx:
        ctf = TF_WORDS.get(str(ctx.get("timeframe") or ""), str(ctx.get("timeframe") or ""))
        rows.append(f"ℹ️ Context area ({ctf}, not a trade): {_n(ctx['low'])} - {_n(ctx['high'])}")
    _section(lines, "Area", rows)
    trig = g.get("trigger") or {}
    state = str(g.get("state"))
    rows = [f"{STATE_MARK.get(state, WAIT_MARK)} State ({words}): {state}"]
    rows += [f"⏳ Missing: {x}" for x in g.get("missing") or []]
    if _f(trig.get("price")) is not None:
        rows.append(f"🔔 Trigger {'(planned) ' if trig.get('planned') else ''}{'>' if g.get('side') == 'up' else '<'}"
                    f"{_n(trig['price'])}" + (f" - {trig['rule']}" if trig.get("rule") else ""))
    _section(lines, "State and trigger", rows)
    entry, risk = g.get("entry") or {}, g.get("sl") or {}
    rows = []
    if entry.get("rule"):
        rows.append(f"▶️ Entry: {entry['rule']}" + (f" ({_n(entry['price'])})" if _f(entry.get("price")) is not None else ""))
    if _f(risk.get("price")) is not None:
        rows.append(f"🛡️ Risk level: {_n(risk['price'])}" + (f" ({_pts(risk.get('points'))})" if _f(risk.get("points")) else ""))
    if _f(g.get("invalid")) is not None:
        rows.append(f"❌ Count invalid beyond: {_n(g['invalid'])}")
    for t in (g.get("targets") or [])[:2]:
        rows.append(f"🏁 {t['name']}: {_n(t['price'])}" + (f" ({_pts(t.get('points'))})" if _f(t.get("points")) else "")
                    + f" - {t['formula']}")
    if _f(g.get("r_multiple")) is not None:
        rows.append(f"   ℹ️ T1 = {float(g['r_multiple']):.1f} R (information)")
    hz = g.get("horizon") or {}
    if hz.get("verdict"):
        rows.append(f"{UP_MARK if hz['verdict'] == 'trade' else WAIT_MARK} Horizon: {hz['verdict']}"
                    + (f" - {hz['reason']}" if hz.get("reason") else ""))
    rows += [f"🔀 Case: {x}" for x in g.get("cases") or []]
    _section(lines, "Plan (information, PAPER)", rows)
    opt = g.get("option") or None
    if opt:
        legs = " / ".join(x for x in (f"short {_n(opt['sold'])}" if _f(opt.get("sold")) is not None else "",
                                       f"long {_n(opt['bought'])}" if _f(opt.get("bought")) is not None else "") if x)
        _section(lines, "Option block", [f"🧩 {opt['structure']}" + (f": {legs}" if legs else "")
                                         + (f" · {opt['note']}" if opt.get("note") else "")])
    rev = g.get("review") or {}
    provisional = [f"{SETTING_WORDS.get(x['name'], x['name'].replace('_', ' '))} {x['value']}"
                   for x in g.get("settings") or [] if x.get("provisional")]
    rows = []
    if rev.get("result"):
        rows.append(f"{'✅' if rev['result'] == 'PASS' or rev['result'].endswith('fixed') else '⚠️'} Review: {rev['result']}")
        rows += [f"   ⚠️ {x}" for x in rev.get("items") or []]
    if provisional:
        rows.append("⚙️ Settings not given (provisional used): " + ", ".join(provisional))
    _section(lines, "Review", rows)


def note_text(obj: Mapping[str, Any], frames: Sequence[EngineFrame], *, label: str, kind: str | None,
              tag: str = TAG) -> str:
    """The engine read's one Telegram note in structure words (signals, not advice: no call words, no single entry price),
    laid out step by step with colour marks (TG-READ)."""
    from app.amw_vision.watcher import ist
    from app.signals.language import is_clean
    eng = obj.get("engine") or {}
    tf = str(eng.get("timeframe") or "")
    plans = (obj.get("q") or {}).get("plans") or []
    p = plans[0] if plans else None
    at = _when(eng.get("as_of"))
    own = next((f for f in frames if f.tf == tf), None)
    lines = [" · ".join(x for x in (tag, label) if x)]       # the tag first, as on every engine note
    if kind in CC_LINES:                                     # AMW-CC: the Claude Code reason (order section 5)
        lines.append(f"⚠️ {CC_LINES[kind]}")
    elif kind and kind != SETTING:
        lines.append(f"⚠️ AI read not available: {plain(kind)}.")
    version = next((f.version for f in frames if f.version), None)
    rid = read_id(frames)
    lines.append(f"🕒 Read of record: AMW A1 engine{' ' + version if version else ''}, {TF_WORDS.get(tf, tf)}"
                 + (f", as of {ist(at):%d %b %H:%M} IST" if at else "") + (f" · read {rid}" if rid and version else ""))
    graded = grade_frame(frames)
    # 1 - trend: the top count's trend, then each timeframe's own swing structure (MAP-Q9)
    trend: list[str] = []
    if eng.get("trend"):
        ctx = ((own.reading if own is not None else None) or {}).get("context")
        top = str((ctx.get("timeframe") if isinstance(ctx, Mapping) else None) or tf)
        trend.append(f"{direction_mark(str(eng['trend']))} Trend ({TF_WORDS.get(top, top)} count): {eng['trend']}")
    for f in frames:
        words = structure_words(f.reading)
        trend.append(f"{direction_mark(words)} {TF_WORDS.get(f.tf, f.tf)}: {words}")
    _section(lines, "Trend and structure", trend)
    # 2 - the wave count per timeframe (ENG-COUNT R1 / R4)
    counts = []
    tree = next((f.reading.get("tree_line") for f in frames if isinstance(f.reading, Mapping) and f.reading.get("tree_line")),
                None)
    if tree:                                          # TG-GRADE: one count tree, one line
        counts.append(f"{COUNT_MARK} {tree}")
    for ln in ([] if tree else count_lines(frames)):
        counts.append(f"{NONE_MARK if 'UNVERIFIED' in ln.partition(': ')[2][:12] else COUNT_MARK} {ln}")
    _section(lines, "Wave count", counts)
    if graded is not None:                            # TG-GRADE: steps 3-7 from the plan of record
        grade_sections(lines, *graded)
        lines += ["", "🧪 PAPER only. Levels are information from your own settings; you decide every trade."]
        text = "\n".join(lines)
        return text if is_clean(text) else "\n".join(x for x in lines if is_clean(x))
    # 3 - the area of the plan of record, and the other charts' areas (information only)
    areas = []
    if p:
        side = "buyer" if p["side"] == "buy" else "seller"
        areas.append(f"{direction_mark(side)} Area ({side} side): {_n(p['area']['low'])} - {_n(p['area']['high'])}")
    else:
        areas.append(f"{NONE_MARK} Area: none on the engine read - nothing to trade from it.")
    near = chart_area_line(frames, tf) if own is not None and own.plan else live_area_line(own)
    if near:
        head, _, rest = near.partition(": ")
        areas.append(f"ℹ️ {head}:")
        areas += [f"   {direction_mark(x)} {x}" for x in rest.split(" · ") if x]
    _section(lines, "Area", areas)
    # 4 - correction and commitment: READY / WAIT / NO TRADE and each missing step on its own line
    status = []
    for ln in plan_status_lines(obj):
        if ln.startswith("Missing: "):
            status += [f"⏳ Missing: {x}" for x in ln[len("Missing: "):].split(" · ") if x]
        else:
            got = plan_words(eng.get("pending"))
            status.append(f"{STATUS_MARK.get(got[0], WAIT_MARK) if got else WAIT_MARK} {ln}")
    _section(lines, "Correction and commitment", status)
    # 5 - the engine's own checks
    checks = []
    chk = checklist_line(eng.get("checklist"))
    if chk:
        checks.append(f"{'✅' if ' · open: ' not in chk else '⚠️'} {chk}")
    rev = review_words(eng.get("review"))             # AMW-SELFREVIEW: the engine's own review of the read of record
    if rev:
        checks.append(f"{'✅' if rev.startswith('Review: PASS') else '⚠️'} {rev}")
    _section(lines, "Checks", checks)
    # 6 - levels last (PAR-D1: as the plan chart draws them, the engine's own)
    q = obj.get("q") or {}
    if own is not None and own.plan:
        from app.amw_vision.engine_chart import plan_levels
        drawn = {x["kind"]: x["price"] for x in plan_levels(own.drawables)}
        inval, dec = drawn.get("invalidation"), drawn.get("deciding")
    else:
        inval, dec = (p or {}).get("invalidation") if p else None, q.get("deciding")
    levels = []
    if p:
        side = "buyer" if p["side"] == "buy" else "seller"
        levels.append(f"{direction_mark(side)} Area: {_n(p['area']['low'])} - {_n(p['area']['high'])}")
    if inval is not None:
        levels.append(f"❌ Invalidation: {_n(inval)}")
    if dec is not None:
        levels.append(f"⚖️ Deciding level: {_n(dec)}")
    if p and p.get("projections"):
        levels.append("➡️ Next levels: " + " · ".join(_n(x) for x in p["projections"]))
    b = plan_b_line(eng.get("plan_b"))
    if b:
        levels.append(f"↩️ {b}")
    _section(lines, "Levels", levels)
    lines += ["", "🧪 PAPER only while the AI read is not available. Corrections are saved for the next AI read."]
    text = "\n".join(lines)
    return text if is_clean(text) else "\n".join(x for x in lines if is_clean(x))


# AMW-CHECK (CHK-Q2): the checklist items' short step names for the one Telegram line (only failing items are named).
CHECK_NAMES = {
    "C1": "last closed bar", "C2": "enough bars", "C3": "top-down count", "C4": "swing readings", "C5": "correction forms",
    "C6": "count rules", "C7": "guides", "C8": "primary count", "C9": "labels on extremes", "C10": "inner waves",
    "C11": "trend", "C12": "area", "C13": "fresh zones", "C14": "weakening", "C15": "commitment candle",
    "C16": "ready rule", "C17": "not at a breakout", "C18": "counter-trend plan", "C19": "invalidation",
    "C20": "projections", "C21": "horizon", "C22": "support / resistance", "C23": "trend lines", "C24": "role reversal",
    "C25": "Elliott channels", "C26": "self-review", "C27": "plan drawing", "C28": "bars only"}


def checklist_line(items: Any) -> str | None:
    """AMW-CHECK: "Checklist: N of M pass · open: C14 weakening, C15 commitment candle" (M: the items that apply), None
    without a checklist."""
    got = [x for x in items or () if isinstance(x, Mapping) and x.get("state") in ("pass", "fail", "na")]
    if not got:
        return None
    applies = [x for x in got if x["state"] != "na"]
    passed = sum(1 for x in applies if x["state"] == "pass")
    failed = [f"{x.get('id')} {CHECK_NAMES.get(str(x.get('id')), '')}".strip() for x in applies if x["state"] == "fail"]
    return f"Checklist: {passed} of {len(applies)} pass" + (f" · open: {', '.join(failed)}" if failed else "")


def plan_b_line(b: Any) -> str | None:
    """AMW-CHECK (CHK-Q3): plan B on its own line - "Counter-trend (book setup S6): WAIT - missing weakening, ...", with its
    invalidation and next levels as the plan A lines show them; PAPER only. None without plan B."""
    if not isinstance(b, Mapping) or b.get("state") not in ("READY", "WAIT"):
        return None
    setup = str(b.get("setup") or "").strip()
    text = f"Counter-trend ({'book setup ' + setup if setup else 'book setup'}): {b['state']}"
    missing = [str(x) for x in b.get("missing") or () if isinstance(x, str) and x.strip()]
    if b["state"] == "WAIT" and missing:
        text += " - missing " + ", ".join(missing)
    if _f(b.get("invalidation")) is not None:
        text += f" · Invalidation {_n(float(b['invalidation']))}"
    nxt = [_n(float(x)) for x in b.get("projections") or () if _f(x) is not None]
    if nxt:
        text += " · Next levels " + " · ".join(nxt)
    return text + " · PAPER only"


def details_text(plan: Mapping[str, Any]) -> str:
    """[Details] on an engine plan: its note, HTML-escaped (the engine has no details tables)."""
    obj = plan.get("json") if isinstance(plan.get("json"), Mapping) else {}
    return html.escape(note_text(obj, [], label="", kind=None))[:4000]


async def engine_full(s: Any, P: Any, *, tid: int, user: Any, token: str, chat: str, now: datetime, label: str,
                      kind: str | None, tag: str = TAG) -> dict | None:
    """The engine read of record: plan (source engine) + its drawing as the plan layer + one tagged album + one note with
    the plan buttons. Returns the new plan, or None when the engine could not read (one note says so; the plan stays)."""
    from app.amw_vision import live as L
    from app.amw_vision import live_store as S
    frames, problem, _sig = await engine_frames(s, user, now)
    sig_tf = PLAN_TF                                   # PAR-D4: the 15 min reading is the plan of record
    main = next((f for f in frames if f.tf == sig_tf), None)
    reads_ok = await L.tg_ok(s, tid, "reads")          # TG-CAT: the engine read notes follow his Telegram choice
    if main is None:
        why = problem or f"the engine gave no {TF_WORDS.get(sig_tf, sig_tf)} reading"
        await s.commit()
        if reads_ok:
            await L.send(P.tg.send_note, token, chat, f"{tag}\nThe engine read could not run: {why}. The current plan stays.")
        return None
    last = main.bars[-1].close if main.bars else None
    obj = engine_answer(main.reading, tf=sig_tf, as_of=main.as_of, last=last)
    plan = await S.save_plan(s, obj=obj, mode="FULL", levels=P.live.plan_levels(obj), ref_close=last, now=now, source=ENGINE)
    await S.save_layer(s, plan["id"], {f.tf: layer_item(f, bars_shown(P, f.tf)) for f in frames}, now)
    kb = await L.keyboard(s, tid, plan["id"], chat, ("details", "approve", "correct", "reread"), now)
    await s.commit()
    charts = []
    for f in frames if reads_ok else ():                 # no Telegram for these now: no charts drawn for it
        try:
            png = await asyncio.to_thread(chart_png, f, bars_shown(P, f.tf), f"{tag} · NIFTY {TF_WORDS.get(f.tf, f.tf)}")
        except Exception as exc:  # noqa: BLE001 - a chart that cannot be drawn is left out; the note still goes
            logger.warning("engine read: %s chart not drawn (%s)", f.tf, exc.__class__.__name__)
            png = None
        if png:
            charts.append((f.tf, png))
    if charts and reads_ok:
        await L.send(L._plain_charts, token, chat, charts, " · ".join(x for x in (tag, label, "NIFTY") if x),
                     getattr(P.tg, "API", L.TG_API))
    if reads_ok:
        await L.send(P.tg.send_note, token, chat, note_text(obj, frames, label=label, kind=kind, tag=tag), keyboard=kb)
    await L._void_exit(s, tid, "new engine plan against the trade", new_plan=obj)
    return plan


async def engine_check(s: Any, P: Any, *, tid: int, user: Any, token: str, chat: str, plan: Mapping[str, Any] | None,
                       job: Mapping[str, Any], key: str, now: datetime, raw: Mapping[str, Any], tag: str = TAG) -> str:
    """The entry check while the AI is unavailable: the engine's plan READY signal (`PLAN_MODEL`) on the last closed bar of
    the trigger timeframe (5 min, read for the trigger only) on the plan's side -> TRADE_NOW, its answer the 15 min plan of
    record read now, through the vision auto-trade's gates (PAPER only, source engine). A CHECK queued by the outage tick
    says nothing on WAIT; one asked by a watcher event or by the owner answers in one line."""
    from app.amw_vision import auto as A
    from app.amw_vision import live as L
    from app.amw_vision import live_store as S
    from app.amw_vision import supply as D
    from app.me.trade_settings import saved_values
    from app.workers.amw_a1_bot import ACT_SLACK_SECONDS, bot_values
    from app.workers.engine_runner import parse_settings

    quiet = job.get("event") == ENGINE_EVENT

    async def say(text: str, status: str) -> str:
        await S.finish(s, key, status, text[:200])
        await s.commit()
        if not quiet and await L.tg_ok(s, tid, "reads"):
            await L.send(P.tg.send_note, token, chat, f"{tag}\n{text}")
        return status

    if plan is None or plan.get("status") == S.BROKEN:
        return await say("CHECK: no plan to check - tap Re-read now for an engine read.", "skipped")
    side = plan_side(plan)
    tf = TRIGGER_TF                                    # PAR-D4: the 5 min read is for the trigger only
    frames, problem, _sig = await engine_frames(s, user, now, tfs=(tf,))
    fr = next((f for f in frames if f.tf == tf), None)
    if fr is None:
        return await say(f"CHECK: the engine read could not run ({problem or 'no reading'}).", "failed")
    try:
        cfg = parse_settings(tid, raw)
        late = timedelta(seconds=cfg.delay_seconds + cfg.grace_seconds + ACT_SLACK_SECONDS)
    except Exception:  # noqa: BLE001 - the runner's own defaults
        late = timedelta(seconds=ACT_SLACK_SECONDS)
    fresh = [x for x in fr.signals if fr.as_of is not None and x.bar_end == fr.as_of and now - x.bar_end <= late]
    hit = next((x for x in fresh if getattr(x, "model_id", None) == PLAN_MODEL and side_word(x.side) == side), None)
    words = TF_WORDS.get(tf, tf)
    if side is None or hit is None:
        return await say(f"CHECK: no engine signal on the plan side on the last closed {words} bar (plan not READY) - "
                         "waiting.", "done")
    got, problem, _sig = await engine_frames(s, user, now, tfs=(PLAN_TF,))   # the 15 min plan of record, read now
    pf = next((f for f in got if f.tf == PLAN_TF), None)
    plan_words_tf = TF_WORDS.get(PLAN_TF, PLAN_TF)
    if pf is None:
        return await say(f"CHECK: the {plan_words_tf} plan read could not run ({problem or 'no reading'}).", "failed")
    last = fr.bars[-1].close if fr.bars else None
    answer = engine_answer(pf.reading, tf=PLAN_TF, as_of=pf.as_of, last=last, trade_now=True)
    if plan_side({"levels": P.live.plan_levels(answer)}) != side:
        return await say(f"CHECK: the engine signal is on the plan side but the {plan_words_tf} engine read changed side "
                         "since the plan of record - no trade; tap Re-read now for a new engine read.", "done")
    vs = D.parse_vision(raw)
    lots = D.owner_settings(await saved_values(user, s), bot_values(raw), vs.method).get("lots")
    choice = await A.chosen_expiry(s, now, A.parse_auto(raw).expiry_cutoff)
    adapter = await L.owner_adapter(s, tid, now)
    lines = await A.on_check(s, user, answer=answer, plan=plan, raw_settings=raw, choice=choice, now=now, quotes=adapter,
                             job_key=key, lots=int(lots) if isinstance(lots, int) and not isinstance(lots, bool) else None,
                             source=ENGINE)
    await S.finish(s, key, "done", "engine TRADE_NOW")
    await s.commit()
    for ln in lines:
        logger.info("vision auto-trade (engine read): %s", ln)
        pk = await L.keyboard(s, tid, plan["id"], chat, ("pause",), now) if ln.startswith("ENTRY placed") else None
        await s.commit()
        if await L.tg_ok(s, tid, "trades"):           # TG-CAT: an entry / exit line is a trading message
            await L.send(P.tg.send_note, token, chat, ln, keyboard=pk)
    return "done"


async def engine_tick(s: Any, tid: int, plan: Mapping[str, Any], bars: Sequence[Mapping[str, Any]], now: datetime) -> str | None:
    """While the AI is unavailable and the plan is the engine's: one engine CHECK per newly closed bar of the plan's trigger
    timeframe (5 min; the engine reads every closed bar, as its runner does). Returns "engine" when one was queued."""
    from app.amw_vision import live_store as S
    from app.amw_vision import watcher as W
    from app.engine_provider.frames import MINUTES
    st = await state(s)
    until = _when(st.get("until")) if st is not None and st.get("until") else None
    if st is not None and until is not None and not st.get("retry") and now >= until:
        # AMW-CC: the Claude plan limit has reset - one FULL Claude read
        if await S.enqueue(s, "FULL", trigger="Claude limit reset - Claude read again", event=None, plan_id=plan.get("id"),
                           now=now) is not None:
            await S.put(s, STATE_KEY, {**st, "retry": now.isoformat()})
            await s.commit()
            return "claude"
    if st is None or plan.get("source") != ENGINE or plan.get("status") == S.BROKEN:
        return None
    minutes = MINUTES.get(TRIGGER_TF)                  # PAR-D4: the plan's trigger timeframe
    closed = W.closed_bars(list(bars), now, minutes) if minutes else []
    if not closed:
        return None
    last = closed[-1]["t"].isoformat()
    if st.get("engine_bar") == last:
        return None
    if await S.enqueue(s, "CHECK", trigger="Engine read: a bar closed", event=ENGINE_EVENT, plan_id=plan["id"], now=now) is None:
        return None
    await S.put(s, STATE_KEY, {**st, "engine_bar": last})
    await s.commit()
    return ENGINE


async def fallback(s: Any, P: Any, *, tid: int, user: Any, token: str, chat: str, mode: str, job: Mapping[str, Any],
                   key: str, plan: Mapping[str, Any] | None, kind: str, reason: str, now: datetime, label: str,
                   raw: Mapping[str, Any]) -> str:
    """A read the AI could not answer: the outage starts (one alert), the engine read becomes the read of record, and a
    CHECK also gets the engine's entry check.

    AMW-CC: `kind` SETTING (the owner chose vision_backend = engine) and the one-read Claude Code failures (`ONE_READ`)
    are not an outage: no outage state, no alert, no "AI read is back" line; this read only is the engine's (a CHECK: the
    engine's entry check on the current plan; any other read: the engine read of record). A one-read failure says its
    plain reason. Nothing here ever calls the API key."""
    from app.amw_vision import live as L
    from app.amw_vision import live_store as S
    if kind == SETTING or kind in ONE_READ:
        return await _one_read(s, P, tid=tid, user=user, token=token, chat=chat, mode=mode, job=job, key=key, plan=plan,
                               kind=kind, reason=reason, now=now, label=label, raw=raw)
    logger.warning("vision live %s read: AI unavailable (%s) - %s; the engine read stands in", mode, kind, reason)
    started = await begin(s, kind, reason, now)
    await S.finish(s, key, "failed", f"AI unavailable ({kind}) - engine read")
    await s.commit()
    if started:
        kb = await L.keyboard(s, tid, (plan or {}).get("id"), chat, ("reread",), now)
        await s.commit()
        if await L.tg_ok(s, tid, "reads"):            # TG-CAT: the AI outage note is a chart-read message
            await L.send(P.tg.send_note, token, chat, alert_text(kind, reason, now), keyboard=kb)
    new = await engine_full(s, P, tid=tid, user=user, token=token, chat=chat, now=now, label=label,
                            kind=None if started else kind)
    if mode == "CHECK" and new is not None:
        await engine_check(s, P, tid=tid, user=user, token=token, chat=chat, plan=new, job=job, key=key, now=now, raw=raw)
    return "failed"


async def _one_read(s: Any, P: Any, *, tid: int, user: Any, token: str, chat: str, mode: str, job: Mapping[str, Any],
                    key: str, plan: Mapping[str, Any] | None, kind: str, reason: str, now: datetime, label: str,
                    raw: Mapping[str, Any]) -> str:
    """AMW-CC: the engine read for this read only (the setting, or a Claude Code run that gave no plan this time)."""
    from app.amw_vision import live as L
    from app.amw_vision import live_store as S
    setting = kind == SETTING
    tag = SETTING_TAG if setting else TAG
    if setting:
        logger.info("vision live %s read: %s - the engine read", mode, reason)
    else:
        logger.warning("vision live %s read: Claude Code gave no plan (%s) - %s; the engine read for this read", mode, kind,
                       reason)
    if mode == "CHECK" and plan is not None:
        if not setting and await L.tg_ok(s, tid, "reads"):
            await L.send(P.tg.send_note, token, chat, f"{tag}\n{CC_LINES[kind]}")
        got = await engine_check(s, P, tid=tid, user=user, token=token, chat=chat, plan=plan, job=job, key=key, now=now,
                                 raw=raw, tag=tag)
        return got if setting else "failed"
    await S.finish(s, key, "done" if setting else "failed", "engine read (setting)" if setting else
                   f"Claude Code ({kind}) - engine read")
    await s.commit()
    await engine_full(s, P, tid=tid, user=user, token=token, chat=chat, now=now, label=label,
                      kind=None if setting else kind, tag=tag)
    return "done" if setting else "failed"


async def recovered(s: Any, P: Any, *, token: str, chat: str, now: datetime) -> None:
    """The first successful read after an outage: the state ends, one "AI read is back" line, and the correction saved
    during the outage gets its REVISE read (queued behind this read)."""
    from app.amw_vision import live as L
    from app.amw_vision import live_store as S
    old = await end(s)
    if old is None:
        return
    text = BACK_LINE
    if old.get("revise"):
        got = await S.enqueue(s, "REVISE", trigger="owner correction (saved during the AI outage)", event=None, plan_id=None,
                              now=now, correction_key=str(old["revise"]))
        text += " Your saved correction: REVISE read queued." if got else ""
    await s.commit()
    logger.info("vision live: AI read is back (outage since %s, %s)", old.get("since"), old.get("kind"))
    await L.send(P.tg.send_note, token, chat, text)


__all__ = ["TAG", "ENGINE", "STATE_KEY", "ENGINE_EVENT", "LASTING", "TRANSIENT", "CC_KINDS", "ONE_READ", "SETTING",
           "SETTING_TAG", "cc_line", "reset_at", "reset_text", "alert_text", "reason_of", "error_kind", "plain", "state", "begin",
           "end", "keep_revise", "engine_frames", "engine_answer", "layer_item", "note_text", "details_text", "engine_full",
           "engine_check", "engine_tick", "fallback", "recovered", "PLAN_TF", "TRIGGER_TF", "PLAN_MODEL", "PLAN_SETTINGS",
           "plan_words", "plan_status_lines", "chart_area_line"]
