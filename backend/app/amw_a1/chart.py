"""AMW-BOT B3 / B4: the AMW A1 engine's drawing of one symbol's chart, read-only.

GET /api/charts/layers/amw-a1?symbol=NIFTY&exchange=NSE&timeframe=5m
  * The engine is `app.amw_a1.loader.load()` (the only module naming the private package). The request is built exactly
    as the signal engine's chart reading builds it (`ai.tools.engine_read.build_request`): the calendar, the last closed
    bar of the chart's timeframe (`engine_runner.due_bar`), the runner's windows, the user's OWN stored rows
    (`own_bars.scope_for`) and his own session's newest bars (`engine_runner.store_read`), `frames.build_request` - nothing
    after that bar (no look-ahead).
  * One engine read per (organisation, user, symbol, timeframe, last closed bar); a newer closed bar reads again.
  * The answer carries only the drawables (and, P13, the engine's `reading`) of the chart's own timeframe (areas / bases / timeframes never merged), as
    plain JSON, and the owner's `rsi_period` from his AMW A1 settings (None when he has not set one - never assumed).
  * Flag `amw_a1_bot` off, engine absent, no bars to read or a failing read: an empty answer with a short plain reason
    (never an error page). A timeframe the engine does not read: the timeframes it counts on, in plain words (owner 5 Dec:
    never a refusal). Missing bars never stop the count (owner 5 Dec): the engine reads what is there and the gaps come
    as a short data `note` beside the drawing.

GET /api/charts/layers/amw-a1/timeframes - the timeframes AMW A1 counts on with the organisation's settings (no read).
Settings source: the organisation's AMW A1 runner settings (platform control `SETTINGS_KEY`, the signal engine runner's
shape: user_id, symbols, windows, engine_settings). Labels pass the signals-not-advice word check (`language.is_clean`);
a label that fails it is left out (the shape stays). Never in an answer: model ids, instance ids, evidence, the
invalidation reference, settings other than rsi_period, the engine's name or version.
Signals only: nothing here places, blocks or changes an order.
"""
from __future__ import annotations

import json
import time
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.core.rate_limit import user_rate_limit
from app.db.models import PlatformControlRecord, User
from app.db.session import get_session

router = APIRouter(prefix="/api/charts/layers", tags=["charts"])

FLAG = "amw_a1_bot"
USERS_FLAG = "amw_a1_bot_users"
SETTINGS_KEY = "amw_a1_runner"          # platform_controls: {"tenants": {"<tenant id>": {...runner settings...}}}
SCHEMA = "amw-a1-layer/1"
TIMEFRAMES: tuple[str, ...] = ("1m", "3m", "5m", "15m", "30m", "1h", "1d")
RSI_LIMITS = (2, 200)
CACHE_SECONDS = 15 * 60
CACHE_SIZE = 256
GAP_CACHE_SECONDS = 60                               # a read made on bars with gaps is kept briefly: the gaps may fill
MAX_DRAWABLES = 400

# Short plain reasons (labels, never developer text).
OFF = "AMW A1 is off"
ABSENT = "AMW A1 is not available"
NOT_READ = "AMW A1 counts on"                        # + its timeframes in plain words (owner 5 Dec: not a refusal)
NO_BARS = "Waiting for closed bars"
GAPS = "Some bars are missing"                       # + the gaps in plain words (owner 4 Dec: say what is missing); a note only
NEEDS = "Needs more bars"                            # + which: nothing to read at all (the count cannot start)
TF_WORDS = {"1m": "1 min", "3m": "3 min", "5m": "5 min", "15m": "15 min", "30m": "30 min", "1h": "1 hour", "4h": "4 hours",
            "1d": "Daily", "1w": "Weekly"}
MAX_GAPS_SHOWN = 2
NOT_NOW = "AMW A1 could not be read just now"

rate_limited = user_rate_limit("chart_amw_a1_layer", limit=60, window_seconds=60)

_CACHE: OrderedDict[tuple, tuple[float, Any]] = OrderedDict()


def cache_clear() -> None:
    _CACHE.clear()


# --- the flag and the settings ------------------------------------------------------------------------------------------

async def bot_on(session: AsyncSession, tenant_id: int | None) -> bool:
    """The organisation runs the AMW A1 bot - the same rule as the runner (app/workers/amw_a1_bot.enabled), read here
    without importing any order path: `amw_a1_bot` on for it; the owner's organisation, or `amw_a1_bot_users` on for it;
    and the bot not switched off in its own settings (`bot.on` false). An unregistered flag is OFF here (controls treats
    an unknown name as ON, which must not open this layer)."""
    from app.platform import controls, phase0_lock
    if tenant_id is None or FLAG not in controls.FEATURE_FLAGS:
        return False
    if not await controls.flag_enabled(session, FLAG, tenant_id):
        return False
    owner = await phase0_lock.owner_tenant_id(session)
    if int(tenant_id) != owner and not await controls.flag_enabled(session, USERS_FLAG, tenant_id):
        return False
    own = await stored_settings(session, int(tenant_id)) or {}
    bot = own.get("bot") if isinstance(own.get("bot"), Mapping) else {}
    return bot.get("on") is not False


async def stored_settings(session: AsyncSession, tenant_id: int) -> Mapping[str, Any] | None:
    row = await session.get(PlatformControlRecord, SETTINGS_KEY)
    try:
        value = json.loads(row.value_json or "{}") if row is not None else {}
    except ValueError:
        value = {}
    tenants = value.get("tenants") if isinstance(value, dict) else None
    raw = tenants.get(str(int(tenant_id))) if isinstance(tenants, dict) else None
    return raw if isinstance(raw, Mapping) else None


async def runner_settings(session: AsyncSession, user: User) -> Any:
    """The organisation's AMW A1 runner settings (`engine_runner.RunnerSettings`); the runner's defaults with empty
    engine settings when none are stored or they cannot be used."""
    from app.workers import engine_runner as R
    raw = await stored_settings(session, user.tenant_id)
    if raw is not None:
        try:
            return R.parse_settings(user.tenant_id, raw)
        except R.SettingsProblem:
            pass
    return R.RunnerSettings(tenant_id=int(user.tenant_id), user_id=int(user.id), symbols=())


def rsi_period(engine_settings: Mapping[str, Any]) -> int | None:
    """The owner's own RSI period from his AMW A1 settings; None when not set (never a default)."""
    value = engine_settings.get("rsi_period")
    if isinstance(value, bool) or not isinstance(value, int) or not RSI_LIMITS[0] <= value <= RSI_LIMITS[1]:
        return None
    return value


def engine_timeframes(engine: Any, settings: Mapping[str, Any]) -> tuple[str, ...]:
    """The timeframes the engine reads with these settings (`timeframes_for(settings)` when it has one)."""
    pick = getattr(engine, "timeframes_for", None)
    if callable(pick):
        try:
            return tuple(str(t) for t in pick(dict(settings)))
        except Exception:  # noqa: BLE001 - a package that cannot answer falls back to its fixed list
            pass
    return tuple(str(t) for t in getattr(engine, "timeframes", ()) or ())


# --- serialising (pure) --------------------------------------------------------------------------------------------------

def _iso(ts: datetime) -> str:
    return ts.astimezone(UTC).isoformat().replace("+00:00", "Z")


def drawable_json(d: Any) -> dict[str, Any]:
    from app.signals.language import is_clean
    label = d.label if isinstance(d.label, str) and d.label.strip() and is_clean(d.label) else None
    return {"concept": d.concept, "kind": d.kind, "timeframe": d.timeframe, "style": d.style, "light_from": d.light_from,
            "label": label[:40] if label else None,
            "points": [{"at": _iso(p.at), "price": float(p.price)} for p in d.points]}


def drawables_of(result: Any, tf: str) -> list[dict[str, Any]]:
    """The result's drawables of `tf` only, as plain JSON (a shape that is not a contract Drawable is left out)."""
    from app.engine_provider.contract import Drawable
    out = [drawable_json(d) for d in getattr(result, "drawables", ()) or () if isinstance(d, Drawable) and d.timeframe == tf]
    return out[:MAX_DRAWABLES]


def _readings(result: Any) -> list[Any]:
    from app.engine_provider.contract import ChartReading
    return [r for r in getattr(result, "chart_readings", ()) or () if isinstance(r, ChartReading)]


def drawn_on(result: Any, timeframes: Sequence[str]) -> list[str]:
    """The timeframes the read drew anything on, in the engine's order (owner 5 Dec screenshot: a 15 min chart said
    "Nothing drawn yet" while the drawing was on 1 hour and 5 min). A reading with count labels counts as drawn (P13)."""
    from app.engine_provider.contract import Drawable
    seen = {d.timeframe for d in getattr(result, "drawables", ()) or () if isinstance(d, Drawable)}
    seen |= {r.timeframe for r in _readings(result) if r.labels}
    return [t for t in timeframes if t in seen] + sorted(seen.difference(timeframes))


def _text(value: Any) -> str | None:
    """A short text of the reading, or None when it is empty or fails the signals-not-advice word check."""
    from app.signals.language import is_clean
    return value if isinstance(value, str) and value.strip() and is_clean(value) else None


def _num(value: Any) -> float | None:
    return None if value is None else float(value)


def reading_json(r: Any) -> dict[str, Any]:
    """One ChartReading as plain JSON (times ISO UTC "Z" like the drawables); a label or text that fails the word check is
    left out."""
    larger = ({"pattern": _text(r.larger_pattern), "direction": r.larger_direction, "timeframe": r.larger_timeframe}
              if r.larger_pattern or r.larger_direction or r.larger_timeframe else None)
    wave = ({"label": _text(r.wave_label), "state": r.wave_state, "pattern": _text(r.wave_pattern), "b_pct": _num(r.b_pct)}
            if r.wave_label or r.wave_state or r.wave_pattern or r.b_pct is not None else None)
    alternate = ({"pattern": _text(r.alternate_pattern), "b_pct": _num(r.alternate_b_pct)}
                 if r.alternate_pattern or r.alternate_b_pct is not None else None)
    context = ({"timeframe": r.context_timeframe, "pattern": _text(r.context_pattern), "leg": _text(r.context_leg)}
               if r.context_timeframe or r.context_pattern or r.context_leg else None)
    return {"status": r.status, "trend": r.trend, "larger": larger, "wave": wave,
            "labels": [{"at": _iso(x.at), "price": float(x.price), "label": x.label, "degree": x.degree,
                        **({"beside": x.beside} if _text(getattr(x, "beside", None)) else {}),
                        **({"kind": x.kind} if getattr(x, "kind", None) else {}),
                        **({"pivot_id": x.pivot_id} if getattr(x, "pivot_id", None) else {})}
                       for x in r.labels if _text(x.label)],
            "invalidation": _num(r.invalidation), "next": [float(v) for v in r.next_levels],
            "deciding_level": _num(r.deciding_level), "alternate": alternate, "reasons": list(r.reasons),
            "key_highs": [{"at": _iso(p.at), "price": float(p.price)} for p in r.key_highs],
            "key_lows": [{"at": _iso(p.at), "price": float(p.price)} for p in r.key_lows],
            "context": context, "pending": _text(r.pending),
            "next_note": getattr(r, "next_note", None),
            "area": ({"side": r.area_side, "low": float(r.area_low), "high": float(r.area_high)}
                     if getattr(r, "area_side", None) else None),
            "unresolved": ({"pattern": _text(r.unresolved_pattern), "direction": r.unresolved_direction,
                            "legs": [x for x in (_text(n) for n in r.unresolved_legs) if x]}
                           if getattr(r, "unresolved_pattern", None) else None),
            "count_invalidation": _num(getattr(r, "count_invalidation", None)),
            "move": ({"direction": r.move_direction, "wave": _text(r.move_wave), "pattern": _text(r.move_pattern),
                      "timeframe": r.move_timeframe, "legs": [x for x in (_text(n) for n in r.move_legs) if x]}
                     if getattr(r, "move_wave", None) else None),
            # G0 round 6 fix 2: the new move's pivots - whole or none (a label that fails the word check drops them all)
            "move_points": ([{"at": _iso(x.at), "price": float(x.price), "label": x.label} for x in r.move_points]
                            if all(_text(x.label) for x in getattr(r, "move_points", ())) else []),
            "review_note": _text(getattr(r, "review_note", None)),     # AMW-SELFREVIEW: the engine's own review line
            "count_note": _text(getattr(r, "count_note", None)),       # ENG-COUNT: the drawn count's rule check
            # AMW-MAP: support / resistance, trend lines (two points, drawn extended right) and the trade map's steps (a
            # step's text that fails the word check is left out; the step and its state stay)
            "sr_levels": [{"kind": x.kind, "price": float(x.price), "touches": int(x.touches),
                           "note": _text(getattr(x, "note", None))}             # AMW-CHECK: "was resistance" / ...
                          for x in getattr(r, "sr_levels", ())],
            "trend_lines": [{"kind": x.kind, "at1": _iso(x.at1), "price1": float(x.price1), "at2": _iso(x.at2),
                             "price2": float(x.price2), "touches": int(x.touches), "valid": bool(x.valid)}
                            for x in getattr(r, "trend_lines", ())],
            "trade_map": [{"step": x.step, "ok": x.ok, "text": _text(x.text)} for x in getattr(r, "trade_map", ())],
            # AMW-CHECK (CHK-Q1..Q3): the checklist (an item whose text fails the word check keeps its id and state, with
            # empty text) and plan B - the counter-trend plan on its own READY / WAIT line, never mixed with plan A
            "checklist": [{"id": x.id, "state": x.state, "text": _text(x.text) or ""} for x in getattr(r, "checklist", ())],
            "plan_b": plan_b_json(getattr(r, "plan_b", None)),
            # TG-GRADE (order 14): the one count tree line, the plan of record (decision chart) and the fresh zones
            "tree_line": _text(getattr(r, "tree_line", None)),
            "grade": grade_json(getattr(r, "grade", None)),
            "zones": [{"kind": z.kind, "low": float(z.low), "high": float(z.high), "strength": z.strength}
                      for z in getattr(r, "zones", ())]}


def grade_json(g: Any) -> dict[str, Any] | None:
    """TG-GRADE: the plan of record as plain JSON (None without one). Prices as numbers; a text that fails the word
    check is left out (its numbers stay)."""
    if g is None:
        return None
    return {"side": g.side, "state": g.state,
            "area": {"low": float(g.area_low), "high": float(g.area_high), "line": _text(g.area_line)}
            if g.area_low is not None else None,
            "context": {"low": float(g.context_low), "high": float(g.context_high), "timeframe": g.context_timeframe}
            if g.context_low is not None else None,
            "trigger": {"price": _num(g.trigger_price), "rule": _text(g.trigger_rule), "planned": bool(g.trigger_planned)},
            "entry": {"price": _num(g.entry_price), "rule": _text(g.entry_rule)},
            "sl": {"price": _num(g.sl_price), "points": _num(g.sl_points)}, "invalid": _num(g.invalid),
            "targets": [{"name": t.name, "formula": t.formula, "price": float(t.price), "points": _num(t.points)}
                        for t in g.targets],
            "r_multiple": _num(g.r_multiple), "horizon": {"verdict": g.horizon_verdict, "reason": _text(g.horizon_reason)},
            "option": ({"structure": g.option_structure, "sold": _num(g.option_sold_strike),
                        "bought": _num(g.option_bought_strike), "note": _text(g.option_note)}
                       if g.option_structure else None),
            "confluence": _text(g.confluence), "missing": [x for x in (_text(n) for n in g.missing) if x],
            "review": {"result": g.review_result, "items": [x for x in (_text(n) for n in g.review_items) if x]},
            "settings": [{"name": x.name, "value": x.value, "provisional": x.provisional} for x in g.settings],
            "cases": [x for x in (_text(n) for n in getattr(g, "cases", ())) if x]}


def plan_b_json(b: Any) -> dict[str, Any] | None:
    """AMW-CHECK: plan B as plain JSON (None without one); a missing step's words that fail the word check are left out."""
    if b is None:
        return None
    return {"setup": b.setup if _text(b.setup) else "", "side": b.side, "state": b.state, "trigger": _num(b.trigger),
            "invalidation": _num(b.invalidation), "projections": [float(v) for v in b.projections],
            "missing": [x for x in (_text(n) for n in b.missing) if x]}


def reading_of(result: Any, tf: str) -> dict[str, Any] | None:
    """The reading of the chart's own timeframe only (never another timeframe's), as plain JSON; None when there is none."""
    own = next((r for r in _readings(result) if r.timeframe == tf), None)
    return reading_json(own) if own is not None else None


def answer(*, on: bool, tf: str, reason: str | None = None, as_of: str | None = None, rsi: int | None = None,
           timeframes: Sequence[str] = (), drawables: Sequence[Mapping[str, Any]] = (), note: str | None = None,
           drawn: Sequence[str] = (), reading: Mapping[str, Any] | None = None) -> dict[str, Any]:
    return {"schema": SCHEMA, "on": on, "reason": reason, "timeframe": tf, "as_of": as_of, "rsi_period": rsi,
            "timeframes": list(timeframes), "drawables": list(drawables), "note": note, "drawn_on": list(drawn),
            "reading": dict(reading) if reading is not None else None}


def counts_on(timeframes: Sequence[str]) -> str:
    """'AMW A1 counts on 5 min, 15 min and 1 hour' - the engine's timeframes in plain words."""
    words = [TF_WORDS.get(t, t) for t in timeframes]
    if not words:
        return NOT_READ.replace(" counts on", " has no timeframe set")
    return f"{NOT_READ} " + (words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1])


# --- the read -------------------------------------------------------------------------------------------------------------

async def build(session: AsyncSession, user: User, cfg: Any, watch: Any, timeframes: Sequence[str], tf: str,
                now: datetime) -> tuple[Any, tuple[Any, ...]]:
    """(the EngineRequest as of the last closed `tf` bar or None, the gaps that block it - none when complete) - the signal engine's
    chart-read path (`engine_read.build_request`) with the chart's timeframe as the signal timeframe."""
    from app.engine_provider import frames as F
    from app.engine_provider import sources as S
    from app.market_lake import own_bars
    from app.workers import engine_runner as R
    tfs = list(timeframes)
    back = max([cfg.daily_days, cfg.intraday_days] + [cfg.window_days(t)[1] for t in tfs if t in (*F.MINUTES, F.DAILY)]
               + [min_history_days(t) for t in tfs])
    first = (now.astimezone(F.IST) - timedelta(days=back + R.DUE_LOOKBACK_DAYS + 7)).date()
    cal = await S.load_calendar(session, watch.exchange, first, now.astimezone(F.IST).date() + timedelta(days=1))
    due = R.due_bar(cal, tf, now, cfg.delay_seconds)
    if due is None:
        return None, ()
    # READY-Q2 (owner 17 Dec): the same window as the runner (`engine_runner._attempt`): the gaps of the `days` window
    # block, the frame reaches back into the stored history (`history_days`) and at least the engine's minimum bars
    # (AMW_ENGINE_DAILY_BARS / AMW_ENGINE_HOURLY_BARS); before, the chart read got only the `days` window (273 Daily bars).
    required = R.window_starts(cal, tfs, due, cfg)
    starts = R.history_starts(cal, tfs, due, cfg)
    day = due.astimezone(F.IST).date()
    for t in tfs:
        if min_history_days(t):
            starts[t] = min(starts[t], F.session_open(cal, day - timedelta(days=min_history_days(t))))
    deep = {t: required[t] for t in tfs if starts[t] < required[t]}
    scope = await own_bars.scope_for(session, user, watch.key)
    extra: dict[str, Any] = {"store": await R.store_read(session, user, watch)} if await R.store_on(session, user.tenant_id) else {}
    if deep:
        extra["required"] = deep
    data, _notes = await S.collect(session, key=watch.key, exchange=watch.exchange, timeframes=tfs, starts=starts, now=due,
                                   cal=cal, scope=scope, broker=None, broker_symbol=watch.broker_symbol, **extra)
    built = F.build_request(data, tfs, tf, due, starts, cal, settings=cfg.engine_settings, required=deep or None)
    if built.request is None:
        return None, tuple(built.gaps)
    return built.request, tuple(built.gaps)


def min_bars(timeframe: str) -> int:
    """READY-Q2: the least bars of `timeframe` the engine read gets (0 = no minimum)."""
    from app.core import config
    return {"1d": config.AMW_ENGINE_DAILY_BARS, "1h": config.AMW_ENGINE_HOURLY_BARS}.get(timeframe, 0)


def min_history_days(timeframe: str) -> int:
    """Calendar days back that hold `min_bars(timeframe)` closed bars: 5 sessions a week, 7 one-hour bars a session
    (09:15-15:30), plus a tenth for holidays."""
    bars = min_bars(timeframe)
    if bars <= 0:
        return 0
    sessions = bars if timeframe == "1d" else -(-bars // 7)
    return int(sessions * 7 / 5 * 1.1) + 1


def history_note(request: Any) -> str | None:
    """READY-Q2: "daily history N bars (< 500)" for each timeframe the read got fewer than its minimum bars of; None
    when every one is complete. A note only: the read goes on with what is there."""
    words = {"1d": "daily", "1h": "1 hour"}
    out = []
    for t, name in words.items():
        frame = (getattr(request, "frames", None) or {}).get(t)
        need = min_bars(t)
        if frame is None or need <= 0:
            continue
        n = len(getattr(frame, "bars", ()) or ())
        if n < need:
            out.append(f"{name} history {n} bars (< {need})")
    return "; ".join(out) or None


def gap_words(gap: Any) -> str:
    """One gap without the stored series key (owner 5 Dec screenshot showed "NSE_INDEX:NIFTY50 15m"): the chart is of one
    symbol already, so only its timeframe in words - "15 min: 1 bar built from incomplete 1-minute bars, at ..."."""
    text = str(gap.text).rstrip(".")
    head = f"{gap.symbol} {gap.timeframe}: "
    return TF_WORDS.get(gap.timeframe, gap.timeframe) + ": " + text[len(head):] if text.startswith(head) else text


def problem_words(token: Any) -> str:
    """An engine data problem ("missing_bars:5m", "missing_15m") in words: "missing bars 5 min"."""
    parts = " ".join(str(token).replace(":", " ").replace("_", " ").split()).split(" ")
    return " ".join(TF_WORDS.get(p, p) for p in parts)


def gaps_reason(gaps: Sequence[Any], head: str = GAPS) -> str:
    """The gaps in plain words: the first MAX_GAPS_SHOWN of them and how many more (labels, no ids)."""
    lines = [gap_words(g) for g in gaps[:MAX_GAPS_SHOWN]]
    more = len(gaps) - len(lines)
    return f"{head}: " + "; ".join(lines) + (f" (and {more} more)" if more > 0 else "") + "."


async def layer(session: AsyncSession, user: User, symbol: str, exchange: str, tf: str, now: datetime | None = None) -> dict[str, Any]:
    """The AMW A1 drawing of `symbol` on a `tf` chart as of its last closed bar (see the module text)."""
    from app.ai.tools.copilot import lake_key
    from app.amw_a1 import loader
    from app.engine_provider.contract import INTERFACE_VERSION, EngineResult
    from app.workers import engine_runner as R
    now = (now or datetime.now(UTC)).astimezone(UTC)
    if not await bot_on(session, user.tenant_id):
        return answer(on=False, tf=tf, reason=OFF)
    engine = loader.load()
    if engine is None:
        return answer(on=False, tf=tf, reason=ABSENT)
    cfg = await runner_settings(session, user)
    settings = dict(cfg.engine_settings)
    rsi = rsi_period(settings)
    timeframes = engine_timeframes(engine, settings)
    if tf not in timeframes or tf not in TIMEFRAMES:
        return answer(on=True, tf=tf, reason=counts_on(timeframes), rsi=rsi, timeframes=timeframes)
    name = " ".join(symbol.strip().upper().split())
    watch = R.Watch(key=lake_key(name), exchange=exchange.strip().upper() or "NSE", broker_symbol=name, name=name)
    try:
        request, gaps = await build(session, user, cfg, watch, timeframes, tf, now)
    except Exception:  # noqa: BLE001 - no reading now; the chart stays as it is
        return answer(on=True, tf=tf, reason=NOT_NOW, rsi=rsi, timeframes=timeframes)
    if request is None:                                  # no closed bar to read at all: the count cannot start
        return answer(on=True, tf=tf, reason=gaps_reason(gaps, NEEDS) if gaps else NO_BARS, rsi=rsi, timeframes=timeframes)
    note = gaps_reason(gaps) if gaps else None           # owner 5 Dec: missing bars never stop the count - a note beside it
    note = "; ".join(x for x in (note, history_note(request)) if x) or None   # READY-Q2: a short history is said
    as_of = _iso(request.as_of)
    key = (user.tenant_id, user.id, watch.key, tf, as_of, json.dumps(settings, sort_keys=True, default=str))
    hit = _CACHE.get(key)
    if hit is not None and hit[0] >= time.monotonic():
        _CACHE.move_to_end(key)
        return hit[1]
    try:
        result = await R.read_engine(engine, request, cfg)
    except Exception:  # noqa: BLE001 - a failing or slow read is "no reading now"
        return answer(on=True, tf=tf, reason=NOT_NOW, as_of=as_of, rsi=rsi, timeframes=timeframes)
    if not isinstance(result, EngineResult) or result.interface != INTERFACE_VERSION:
        return answer(on=True, tf=tf, reason=NOT_NOW, as_of=as_of, rsi=rsi, timeframes=timeframes)
    drawables, reading = drawables_of(result, tf), reading_of(result, tf)
    if result.data_problems:                             # a timeframe the engine needs has no bars at all
        missing = ", ".join(problem_words(t) for t in result.data_problems[:MAX_GAPS_SHOWN])
        if not drawables and reading is None:            # nothing to draw on this chart: say what is missing
            return answer(on=True, tf=tf, reason=f"{NEEDS}: {missing}.", as_of=as_of, rsi=rsi, timeframes=timeframes, note=note)
        # P13 D2: a missing higher-timeframe context (e.g. Daily) never stops this chart's drawing - a note beside it
        note = " ".join(x for x in (note, f"{NEEDS}: {missing}.") if x)
    out = answer(on=True, tf=tf, as_of=as_of, rsi=rsi, timeframes=timeframes, drawables=drawables, note=note,
                 drawn=drawn_on(result, timeframes), reading=reading)
    _CACHE[key] = (time.monotonic() + (GAP_CACHE_SECONDS if gaps else CACHE_SECONDS), out)
    _CACHE.move_to_end(key)
    while len(_CACHE) > CACHE_SIZE:
        _CACHE.popitem(last=False)
    return out


@router.get("/amw-a1/timeframes", dependencies=[Depends(rate_limited)])
async def amw_a1_timeframes(session: AsyncSession = Depends(get_session), user: User = Depends(get_current_user)) -> dict[str, Any]:
    """The timeframes AMW A1 counts on with the organisation's settings, in plain words too (no engine read)."""
    from app.amw_a1 import loader
    if not await bot_on(session, user.tenant_id):
        return {"on": False, "timeframes": [], "text": OFF}
    engine = loader.load()
    if engine is None:
        return {"on": False, "timeframes": [], "text": ABSENT}
    cfg = await runner_settings(session, user)
    tfs = engine_timeframes(engine, dict(cfg.engine_settings))
    return {"on": True, "timeframes": list(tfs), "text": counts_on(tfs)}


@router.get("/amw-a1", dependencies=[Depends(rate_limited)])
async def amw_a1_layer(symbol: str = Query(..., min_length=1, max_length=60), exchange: str = Query("NSE", max_length=10),
                       timeframe: str = Query("5m", max_length=4),
                       user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """The AMW A1 drawing of one of the user's charts (his own bars only). Read-only."""
    if timeframe not in TIMEFRAMES:
        raise HTTPException(status_code=422, detail=f"unknown timeframe {timeframe}; use {', '.join(TIMEFRAMES)}")
    return await layer(session, user, symbol, exchange, timeframe)


__all__ = ["router", "FLAG", "SETTINGS_KEY", "SCHEMA", "bot_on", "stored_settings", "runner_settings", "rsi_period",
           "engine_timeframes", "drawable_json", "drawables_of", "reading_json", "reading_of", "answer", "drawn_on", "gap_words", "problem_words", "counts_on", "build", "layer", "cache_clear"]
