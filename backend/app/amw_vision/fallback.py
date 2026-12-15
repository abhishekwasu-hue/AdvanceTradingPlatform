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
- `engine_full`: the engine read of the vision timeframes, rendered with the engine chart renderer, saved as the current
  plan (source engine) with its drawing as the plan layer; one Telegram album + one note in structure words + the plan
  buttons.
- `engine_check`: the entry check during the outage - the engine's own signal on the last closed bar of its signal
  timeframe on the plan's side is the TRADE_NOW; it goes through the vision auto-trade's own gates (auto.on_check with
  source engine: PAPER only, the method fit's hedged net-credit structure, every execute_structure gate). Numbers, lots and
  exits come only from his settings; nothing here adds a trading rule.
Nothing here blocks or changes an order or an exit (ADR-0004); the AI is never involved (ADR-0006).
"""
from __future__ import annotations

import asyncio
import html
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

logger = logging.getLogger(__name__)

TAG = "ENGINE READ (AI unavailable)"
ENGINE = "engine"                       # the plan's / the trade's read source
STATE_KEY = "ai_outage"                 # live store row while the AI read is not available
ENGINE_EVENT = "engine"                 # a CHECK queued by the outage tick for a newly closed signal-timeframe bar
LASTING = ("no_credit", "auth")         # no retry: the AI stays unavailable until it is fixed
TRANSIENT = ("rate", "unreachable")     # one retry first
RETRY_PAUSE_SECONDS = 20.0              # operational: the pause before the one retry of a busy / unreachable AI
PLAIN = {"no_credit": "the AI credit balance is used up", "auth": "the AI key is not accepted or not connected",
         "rate": "the AI service is busy", "unreachable": "the AI service could not be reached",
         "model": "the AI model is not available", "other": "the AI call failed"}
TF_WORDS = {"1d": "Daily", "1h": "1 hour", "15m": "15 min", "5m": "5 min"}
DEFAULT_BARS_SHOWN = 120                # display only, when the private package gives no bar count per timeframe
BACK_LINE = "AI read is back - this FULL read is the read of record again; the engine read stops."
_TYPE_KINDS = {"AuthenticationError": "auth", "PermissionDeniedError": "auth", "RateLimitError": "rate",
               "OverloadedError": "rate", "NotFoundError": "model", "APIConnectionError": "unreachable",
               "APITimeoutError": "unreachable", "InternalServerError": "unreachable", "ServiceUnavailableError": "unreachable"}
_LOG_REASON = re.compile(r"model call failed: (\w+)(?: (\d{3}))?: ?(.*)")
_NOTE_REASON = re.compile(r"model call failed \((\w+)\)")


# ------------------------------------------------------------------ detect
def _kind(name: str, status: int, text: str) -> str:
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
    return (got or str(res.get("note") or ""))[:500]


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
    await S.put(s, STATE_KEY, {**(old or {}), "since": (old or {}).get("since") or now.isoformat(), "kind": kind,
                               "reason": reason[:300], "last_failed": now.isoformat()})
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


def alert_text(kind: str) -> str:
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


async def signal_timeframe(s: Any, tid: int) -> str:
    """The engine's signal timeframe from his AMW A1 runner settings (the runner's default when none is stored)."""
    from app.amw_a1.chart import stored_settings
    from app.workers import engine_runner as R
    try:
        return R.parse_settings(tid, await stored_settings(s, tid) or {}).signal_timeframe
    except R.SettingsProblem:
        return str(R.DEFAULTS["signal_timeframe"])


async def engine_frames(s: Any, user: Any, now: datetime, tfs: Sequence[str] | None = None
                        ) -> tuple[list[EngineFrame], str | None, str]:
    """(one EngineFrame per timeframe the engine read, a plain problem when none could be read, the signal timeframe).
    The same request path as the AMW A1 chart layer (app/amw_a1/chart.build: closed bars only, no look-ahead), without
    its bot switch (D1: the outage lifts it)."""
    from app.ai.tools.copilot import lake_key
    from app.amw_a1 import chart as C
    from app.amw_a1 import loader
    from app.amw_vision import supply as D
    from app.amw_vision.live import INSTRUMENT
    from app.engine_provider.contract import INTERFACE_VERSION, EngineResult
    from app.workers import engine_runner as R
    engine = loader.load()
    if engine is None:
        return [], "the AMW A1 engine is not installed", str(R.DEFAULTS["signal_timeframe"])
    cfg = await C.runner_settings(s, user)
    settings = dict(cfg.engine_settings)
    have = C.engine_timeframes(engine, settings)
    watch = R.Watch(key=lake_key(INSTRUMENT), exchange="NSE", broker_symbol=INSTRUMENT, name=INSTRUMENT)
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
            result = await asyncio.wait_for(asyncio.to_thread(engine.read, request), timeout=cfg.read_timeout_seconds)
        except Exception as exc:  # noqa: BLE001 - a failing or slow read is "not read now"
            logger.info("engine read %s failed (%s)", tf, exc.__class__.__name__)
            continue
        if not isinstance(result, EngineResult) or result.interface != INTERFACE_VERSION:
            continue
        frame = request.frames.get(tf)
        signals = () if result.data_problems else tuple(x for x in result.signals if x.timeframe == tf)
        out.append(EngineFrame(tf=tf, bars=tuple(frame.bars) if frame is not None else (), as_of=request.as_of,
                               drawables=C.drawables_of(result, tf), reading=C.reading_of(result, tf), signals=signals,
                               note=C.gaps_reason(gaps) if gaps else None))
    return out, (None if out else "the engine could not read the NIFTY bars now"), cfg.signal_timeframe


def _f(x: Any) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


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
                                         "status": r.get("status"), "trend": r.get("trend")},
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
    """The bar a point belongs to: the bar closing at `at`, else the bar holding it."""
    for i, b in enumerate(bars):
        if b.end == at:
            return i
    for i, b in enumerate(bars):
        if b.start <= at < b.end:
            return i
    return None


def _when(x: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(x).replace("Z", "+00:00"))
    except ValueError:
        return None


def layer_item(fr: EngineFrame, n: int) -> dict:
    """One timeframe's drawing in the stored vision layer shape (chart_layer.draw_of reads it): bar start times with high /
    low, the count labels at their bars, the wave lines (not extended), the demand / supply areas, the reading's levels."""
    bars = list(fr.bars)[-n:]
    item: dict = {"bars": [[b.start.isoformat(), b.high, b.low] for b in bars], "labels": [], "lines": [], "zones": [],
                  "levels": [], "own_only": True}         # timeframes are never merged: no higher-timeframe labels on it
    r = fr.reading or {}
    for x in r.get("labels") or []:
        t, price = _when(x.get("at")), _f(x.get("price"))
        i = _bar_index(bars, t) if t is not None else None
        if i is None or price is None:
            continue
        low = abs(price - bars[i].low) <= abs(price - bars[i].high)
        item["labels"].append({"bar": i, "text": str(x.get("label") or "")[:8], "price": price, "at": "low" if low else "high",
                               "degree": "larger" if x.get("degree") == 0 else "current"})
    for d in fr.drawables:
        pts = [(_when(p.get("at")), _f(p.get("price"))) for p in d.get("points") or []]
        idx = [(_bar_index(bars, t), p) for t, p in pts if t is not None and p is not None]
        idx = [(i, p) for i, p in idx if i is not None]
        concept, kind = d.get("concept"), d.get("kind")
        if concept in ("zone_demand", "zone_supply") and len(idx) >= 1 and len(pts) >= 2:
            prices = [p for _, p in pts if p is not None]
            demand = concept == "zone_demand"
            item["zones"].append({"kind": "demand" if demand else "supply", "proximal": max(prices) if demand else min(prices),
                                  "distal": min(prices) if demand else max(prices), "from_bar": idx[0][0]})
        elif concept == "wave" and kind in ("polyline", "line") and len(idx) >= 2:
            for (i0, p0), (i1, p1) in zip(idx, idx[1:]):
                if i1 > i0:
                    item["lines"].append({"from_bar": i0, "to_bar": i1, "p0": p0, "p1": p1, "kind": "wave",
                                          "family": "elliott", "extend": False})
    for kind, v in (("invalidation", r.get("invalidation")), ("deciding", r.get("deciding_level"))):
        if _f(v) is not None:
            item["levels"].append({"kind": kind, "price": float(v)})
    item["levels"] += [{"kind": "projection", "price": float(v)} for v in r.get("next") or [] if _f(v) is not None]
    return item


def chart_png(fr: EngineFrame, n: int, title: str) -> bytes | None:
    from app.amw_a1.vision import render
    bars = [{"t": b.start.isoformat(), "open": b.open, "high": b.high, "low": b.low, "close": b.close} for b in list(fr.bars)[-n:]]
    return render(bars, fr.drawables, tf=fr.tf, title=title) if bars else None


def _n(x: Any) -> str:
    from app.amw_vision.watcher import _num
    return _num(float(x))


def note_text(obj: Mapping[str, Any], frames: Sequence[EngineFrame], *, label: str, kind: str | None) -> str:
    """The engine read's one Telegram note in structure words (signals, not advice: no call words, no single entry price)."""
    from app.amw_vision.watcher import ist
    from app.signals.language import is_clean
    eng = obj.get("engine") or {}
    tf = str(eng.get("timeframe") or "")
    plans = (obj.get("q") or {}).get("plans") or []
    p = plans[0] if plans else None
    at = _when(eng.get("as_of"))
    lines = [" · ".join(x for x in (TAG, label) if x)]
    if kind:
        lines.append(f"AI read not available: {plain(kind)}.")
    lines.append(f"Read of record: AMW A1 engine, {TF_WORDS.get(tf, tf)}" + (f", as of {ist(at):%d %b %H:%M} IST" if at else ""))
    if eng.get("trend"):
        lines.append(f"Trend: {eng['trend']}")
    if p:
        lines.append(f"Area ({'buyer' if p['side'] == 'buy' else 'seller'} side): {_n(p['area']['low'])} - {_n(p['area']['high'])}")
        if p.get("invalidation") is not None:
            lines.append(f"Invalidation: {_n(p['invalidation'])}")
        if p.get("projections"):
            lines.append("Next levels: " + " · ".join(_n(x) for x in p["projections"]))
    else:
        lines.append("Area: none on the engine read - nothing to trade from it.")
    dec = (obj.get("q") or {}).get("deciding")
    if dec is not None:
        lines.append(f"Deciding level: {_n(dec)}")
    others = [f"{TF_WORDS.get(f.tf, f.tf)} {(f.reading or {}).get('trend') or 'no count'}" for f in frames if f.tf != tf]
    if others:
        lines.append("Other timeframes: " + " · ".join(others))
    lines.append("PAPER only while the AI read is not available. Corrections are saved for the next AI read.")
    text = "\n".join(lines)
    return text if is_clean(text) else "\n".join(x for x in lines if is_clean(x))


def details_text(plan: Mapping[str, Any]) -> str:
    """[Details] on an engine plan: its note, HTML-escaped (the engine has no details tables)."""
    obj = plan.get("json") if isinstance(plan.get("json"), Mapping) else {}
    return html.escape(note_text(obj, [], label="", kind=None))[:4000]


async def engine_full(s: Any, P: Any, *, tid: int, user: Any, token: str, chat: str, now: datetime, label: str,
                      kind: str | None) -> dict | None:
    """The engine read of record: plan (source engine) + its drawing as the plan layer + one tagged album + one note with
    the plan buttons. Returns the new plan, or None when the engine could not read (one note says so; the plan stays)."""
    from app.amw_vision import live as L
    from app.amw_vision import live_store as S
    frames, problem, sig_tf = await engine_frames(s, user, now)
    main = next((f for f in frames if f.tf == sig_tf), None)
    if main is None:
        why = problem or f"the engine gave no {TF_WORDS.get(sig_tf, sig_tf)} reading"
        await s.commit()
        await L.send(P.tg.send_note, token, chat, f"{TAG}\nThe engine read could not run: {why}. The current plan stays.")
        return None
    last = main.bars[-1].close if main.bars else None
    obj = engine_answer(main.reading, tf=sig_tf, as_of=main.as_of, last=last)
    plan = await S.save_plan(s, obj=obj, mode="FULL", levels=P.live.plan_levels(obj), ref_close=last, now=now, source=ENGINE)
    await S.save_layer(s, plan["id"], {f.tf: layer_item(f, bars_shown(P, f.tf)) for f in frames}, now)
    kb = await L.keyboard(s, tid, plan["id"], chat, ("details", "approve", "correct", "reread"), now)
    await s.commit()
    charts = []
    for f in frames:
        try:
            png = await asyncio.to_thread(chart_png, f, bars_shown(P, f.tf), f"{TAG} · NIFTY {TF_WORDS.get(f.tf, f.tf)}")
        except Exception as exc:  # noqa: BLE001 - a chart that cannot be drawn is left out; the note still goes
            logger.warning("engine read: %s chart not drawn (%s)", f.tf, exc.__class__.__name__)
            png = None
        if png:
            charts.append((f.tf, png))
    if charts:
        await L.send(L._plain_charts, token, chat, charts, " · ".join(x for x in (TAG, label, "NIFTY") if x),
                     getattr(P.tg, "API", L.TG_API))
    await L.send(P.tg.send_note, token, chat, note_text(obj, frames, label=label, kind=kind), keyboard=kb)
    await L._void_exit(s, tid, "new engine plan against the trade", new_plan=obj)
    return plan


async def engine_check(s: Any, P: Any, *, tid: int, user: Any, token: str, chat: str, plan: Mapping[str, Any] | None,
                       job: Mapping[str, Any], key: str, now: datetime, raw: Mapping[str, Any]) -> str:
    """The entry check while the AI is unavailable: the engine's own signal on the last closed bar of its signal timeframe
    on the plan's side -> TRADE_NOW through the vision auto-trade's gates (PAPER only, source engine). A CHECK queued by the
    outage tick says nothing on WAIT; one asked by a watcher event or by the owner answers in one line."""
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
        if not quiet:
            await L.send(P.tg.send_note, token, chat, f"{TAG}\n{text}")
        return status

    if plan is None or plan.get("status") == S.BROKEN:
        return await say("CHECK: no plan to check - tap Re-read now for an engine read.", "skipped")
    side = plan_side(plan)
    tf = await signal_timeframe(s, tid)
    frames, problem, tf = await engine_frames(s, user, now, tfs=(tf,))
    fr = frames[0] if frames else None
    if fr is None:
        return await say(f"CHECK: the engine read could not run ({problem or 'no reading'}).", "failed")
    try:
        cfg = parse_settings(tid, raw)
        late = timedelta(seconds=cfg.delay_seconds + cfg.grace_seconds + ACT_SLACK_SECONDS)
    except Exception:  # noqa: BLE001 - the runner's own defaults
        late = timedelta(seconds=ACT_SLACK_SECONDS)
    fresh = [x for x in fr.signals if fr.as_of is not None and x.bar_end == fr.as_of and now - x.bar_end <= late]
    hit = next((x for x in fresh if side_word(x.side) == side), None)
    words = TF_WORDS.get(tf, tf)
    if side is None or hit is None:
        return await say(f"CHECK: no engine signal on the plan side on the last closed {words} bar - waiting.", "done")
    last = fr.bars[-1].close if fr.bars else None
    answer = engine_answer(fr.reading, tf=tf, as_of=fr.as_of, last=last, trade_now=True)
    if plan_side({"levels": P.live.plan_levels(answer)}) != side:
        return await say(f"CHECK: the engine signal is on the plan side but the {words} engine read changed side since the "
                         "plan of record - no trade; tap Re-read now for a new engine read.", "done")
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
        await L.send(P.tg.send_note, token, chat, ln, keyboard=pk)
    return "done"


async def engine_tick(s: Any, tid: int, plan: Mapping[str, Any], bars: Sequence[Mapping[str, Any]], now: datetime) -> str | None:
    """While the AI is unavailable and the plan is the engine's: one engine CHECK per newly closed bar of the engine's signal
    timeframe (the engine reads every closed bar, as its runner does). Returns "engine" when one was queued."""
    from app.amw_vision import live_store as S
    from app.amw_vision import watcher as W
    from app.engine_provider.frames import MINUTES
    st = await state(s)
    if st is None or plan.get("source") != ENGINE or plan.get("status") == S.BROKEN:
        return None
    minutes = MINUTES.get(await signal_timeframe(s, tid))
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
    CHECK also gets the engine's entry check."""
    from app.amw_vision import live as L
    from app.amw_vision import live_store as S
    logger.warning("vision live %s read: AI unavailable (%s) - %s; the engine read stands in", mode, kind, reason)
    started = await begin(s, kind, reason, now)
    await S.finish(s, key, "failed", f"AI unavailable ({kind}) - engine read")
    await s.commit()
    if started:
        kb = await L.keyboard(s, tid, (plan or {}).get("id"), chat, ("reread",), now)
        await s.commit()
        await L.send(P.tg.send_note, token, chat, alert_text(kind), keyboard=kb)
    new = await engine_full(s, P, tid=tid, user=user, token=token, chat=chat, now=now, label=label,
                            kind=None if started else kind)
    if mode == "CHECK" and new is not None:
        await engine_check(s, P, tid=tid, user=user, token=token, chat=chat, plan=new, job=job, key=key, now=now, raw=raw)
    return "failed"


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


__all__ = ["TAG", "ENGINE", "STATE_KEY", "ENGINE_EVENT", "LASTING", "TRANSIENT", "error_kind", "plain", "state", "begin",
           "end", "keep_revise", "engine_frames", "engine_answer", "layer_item", "note_text", "details_text", "engine_full",
           "engine_check", "engine_tick", "fallback", "recovered"]
