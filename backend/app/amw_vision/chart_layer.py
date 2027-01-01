"""Owner decision 8 Dec: the "Vision plan" chart layer - the CURRENT plan the vision analyst already stored, display only.

GET /api/charts/layers/vision-plan?symbol=NIFTY
  * Only for the owner's organisation with flag `amw_vision` ON (the same check as `app.amw_vision.live.owner`); any other
    organisation or the flag OFF: 200 {"on": false, "reason": ...} (never an error page), like the AMW A1 layer.
  * NIFTY only: another symbol is {"on": false, "reason": NIFTY_ONLY}.
  * The data is `live_store.current_plan` as stored: its status, approval, time, mode and the numbers of its `levels`
    (areas, the plan invalidation, the deciding level, the first projection per plan, each plan's invalidation).
    Never in an answer: the model's raw json, its report text, the plan id, the reference close, fired events.
  * Order "terminal waves" (`tf`=5m|15m|1h|1D): `draw` = what the read's Telegram chart of that timeframe drew (stored
    with the plan by the read): labels {time, at, text, degree}, lines {t1, p1, t2, p2, extend, kind, value_at_last_bar},
    zones {kind, proximal, distal, from_time, role}, levels {kind sl|t1|t2|t3|invalid|decides|exp_open|level, price}.
    A higher timeframe's labels also come on a lower one, on the lower-timeframe candle inside that period holding the
    same high / low (outside the read's lower-timeframe table: the period, `end`, for the chart to place); a lower
    timeframe's labels never on a higher one. The model's own texts are never sent (the chart writes the short tags).
  * AMW-SCN S5 (a plan with a scenario set): "active" (the scenario id live now, None = no active plan), "broken" (ids),
    "live" (the active scenario's area, SL, T1, T2) and per area / drawn zone its "scenario" id where the price range is a
    scenario's area. Without a scenario set: none of these keys.
  * No new AI read: nothing here reads a chart or calls a model. Nothing here places, blocks or changes an order.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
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
NO_PLAN = "No vision plan yet - the next FULL read runs at 08:00 IST."
NOT_NOW = "The vision plan could not be read just now."
ENGINE_TAG = "ENGINE READ (AI unavailable)"     # = app.amw_vision.fallback.TAG

TF_MINUTES = {"5m": 5, "15m": 15, "1h": 60, "1d": 1440}
TF_ALIASES = {"5m": "5m", "5min": "5m", "15m": "15m", "15min": "15m", "1h": "1h", "60m": "1h", "1d": "1d", "d": "1d",
              "1day": "1d", "day": "1d"}
LEVEL_TAGS = {"sl": "sl", "t1": "t1", "t2": "t2", "t3": "t3", "void": "invalid", "invalid": "invalid", "decides": "decides",
              "deciding": "decides",
              "risk": "sl", "trigger": "trigger"}           # TG-GRADE: the plan of record's levels (engine_chart.grade_levels)
KIND_LEVELS = {"invalidation": "invalid", "deciding": "decides", "support": "support", "resistance": "resistance"}
SR_KINDS = ("support", "resistance")                                      # prompt v2.9 (owner 11 Dec): horizontal S/R
LINE_FAMILIES = ("elliott", "trendline", "channel_upper", "channel_lower")
PRICE_TOL = 1e-6                     # a share of the price: "the same high / low"
MAX_LABELS = 60                      # every timeframe's labels on the lowest one (20 per chart, prompt budget)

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


SCENARIO_IDS = ("A", "B", "C")


def _scenarios(levels: Mapping[str, Any]) -> list[dict[str, Any]]:
    """AMW-SCN S5: the plan's scenario set as the chart needs it (id, side, area, SL, T1, T2); [] = no scenario set."""
    out = []
    for x in _list(levels.get("scenarios"))[:3]:
        sid = str(x.get("id") or "")
        if sid not in SCENARIO_IDS:
            continue
        lo, hi = _num(x.get("low")), _num(x.get("high"))
        out.append({"id": sid, "side": _side(x.get("side")), "low": min(lo, hi) if lo is not None and hi is not None else None,
                    "high": max(lo, hi) if lo is not None and hi is not None else None,
                    **{k: _num(x.get(k)) for k in ("sl", "t1", "t2")}})
    return out


def scenario_at(scs: list[dict[str, Any]], lo: float | None, hi: float | None) -> str | None:
    """The scenario whose area is this price range (the same low / high), or None."""
    if lo is None or hi is None:
        return None
    a, b = min(lo, hi), max(lo, hi)
    return next((x["id"] for x in scs if x["low"] is not None and x["high"] is not None
                 and _same(x["low"], a) and _same(x["high"], b)), None)


def scenario_state(plan: Mapping[str, Any], levels: Mapping[str, Any]) -> dict[str, Any] | None:
    """{"active": id | None, "broken": [ids], "live": the active scenario (its area, SL, T1, T2) | None, "scenarios"} of a plan
    with a scenario set (contract 3-4: the plan row's `active`, else the read's); None without one."""
    scs = _scenarios(levels)
    if not scs:
        return None
    ids = {x["id"] for x in scs}
    act = plan.get("active") if "active" in plan else levels.get("active")
    act = act if act in ids else None
    broken = [str(b.get("id")) for b in _list(plan.get("scenarios_broken")) if b.get("id") in ids]
    if act in broken:
        act = None
    return {"active": act, "broken": broken, "live": next((x for x in scs if x["id"] == act), None), "scenarios": scs}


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
    engine = plan.get("source") == "engine"          # AMW-FALLBACK: the engine read of record while the AI is unavailable
    scn = scenario_state(plan, levels or {})
    areas = areas_of(levels)
    if scn is not None:                              # AMW-SCN S5: each area's scenario; the active / broken scenarios
        for a in areas:
            a["scenario"] = scenario_at(scn["scenarios"], a["low"], a["high"])
    out = {
        "on": True, "reason": None,
        "source": "engine" if engine else "vision", "tag": ENGINE_TAG if engine else None,
        "status": status, "approved": plan.get("approved") is True,
        "created_at": created if isinstance(created, str) and len(created) <= 40 else None,
        "mode": plan.get("mode") if plan.get("mode") in MODES else None,
        "areas": areas,
        "invalidation": _num(levels.get("invalidation")),
        "deciding": _num(levels.get("deciding")),
        "next": prices_of(levels.get("projections"), first_per_plan=True),
        "plan_inval": prices_of(levels.get("plan_inval"), first_per_plan=False),
    }
    if scn is not None:
        out.update(active=scn["active"], broken=scn["broken"], live=scn["live"])
    return out


def mark_zones(draw: dict[str, Any] | None, plan: Mapping[str, Any]) -> dict[str, Any] | None:
    """AMW-SCN S5: each drawn zone whose range is a scenario's area carries that scenario's id."""
    got = plan.get("levels")
    levels: Mapping[str, Any] = got if isinstance(got, Mapping) else {}
    scs = _scenarios(levels)
    if draw is None or not scs:
        return draw
    for z in draw.get("zones") or []:
        z["scenario"] = scenario_at(scs, z.get("proximal"), z.get("distal"))
    return draw


def norm_tf(tf: str | None) -> str | None:
    return TF_ALIASES.get(str(tf or "").strip().lower())


def _t(x: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(x))
    except (TypeError, ValueError):
        return None


def _bars(item: Mapping[str, Any]) -> list[tuple[datetime, float, float]]:
    out = []
    for b in item.get("bars") or []:
        if isinstance(b, list | tuple) and len(b) == 3:
            t, hi, lo = _t(b[0]), _num(b[1]), _num(b[2])
            if t is not None and hi is not None and lo is not None:
                out.append((t, hi, lo))
    return out


def _at(bars: list[tuple[datetime, float, float]], n: Any) -> datetime | None:
    i = int(n) if isinstance(n, int | float) and not isinstance(n, bool) else -1
    return bars[i][0] if 0 <= i < len(bars) else None


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= PRICE_TOL * max(abs(a), abs(b), 1.0)


def _label(x: Mapping[str, Any], time: datetime, end: datetime | None = None, tf: str | None = None) -> dict[str, Any] | None:
    text, price = str(x.get("text") or "").strip(), _num(x.get("price"))
    if not text or len(text) > 8 or price is None:
        return None
    out = {"time": time.isoformat(), "at": "low" if x.get("at") == "low" else "high", "text": text,
           "degree": str(x.get("degree") or "current")[:12], "price": price}
    if end is not None:
        out["end"] = end.isoformat()                             # not placed: the chart puts it inside [time, end)
    if tf is not None:
        out["tf"] = tf
    return out


def _period_end(bars: list[tuple[datetime, float, float]], i: int, minutes: int) -> datetime:
    return bars[i + 1][0] if i + 1 < len(bars) else bars[i][0] + timedelta(minutes=minutes)


def mapped_labels(tfs: Mapping[str, Any], tf: str) -> list[dict[str, Any]]:
    """This timeframe's labels at their candles, and every higher timeframe's labels on the candle of this timeframe inside
    that period holding the same high / low."""
    own = _bars(tfs.get(tf) or {})
    out: list[dict[str, Any]] = []
    for x in _list((tfs.get(tf) or {}).get("labels")):
        t = _at(own, x.get("bar"))
        lab = _label(x, t) if t is not None else None
        if lab:
            out.append(lab)
    own_only = bool((tfs.get(tf) or {}).get("own_only"))   # AMW-FALLBACK: an engine chart shows its own timeframe's count only
    for htf, minutes in sorted(TF_MINUTES.items(), key=lambda kv: -kv[1]):
        if own_only or minutes <= TF_MINUTES[tf] or not isinstance(tfs.get(htf), Mapping):
            continue
        hb = _bars(tfs[htf])
        for x in _list(tfs[htf].get("labels")):
            i = int(x["bar"]) if isinstance(x.get("bar"), int) and 0 <= x["bar"] < len(hb) else -1
            price = _num(x.get("price"))
            if i < 0 or price is None:
                continue
            start, end = hb[i][0], _period_end(hb, i, minutes)
            low = x.get("at") == "low"
            inside = [b for b in own if start <= b[0] < end]
            hit = next((b for b in inside if _same(b[2] if low else b[1], price)), None)
            if hit is not None:
                lab = _label(x, hit[0], tf=htf)
            elif inside and own and own[0][0] <= start:
                lab = None                         # the lower timeframe covers the period and no candle holds it: left out
            else:
                lab = _label(x, start, end, tf=htf)                     # before the read's lower-timeframe table
            if lab:
                out.append(lab)
    seen: set = set()                              # owner 10 Dec ("repeated marking"): the same text on the same candle
    once = []                                      # from two timeframes is drawn once (this timeframe's own first)
    for lab in out:
        key = (lab["time"], lab.get("end"), lab["at"], lab["text"])
        if key not in seen:
            seen.add(key)
            once.append(lab)
    return once[:MAX_LABELS]


def _tag(x: Mapping[str, Any]) -> str | None:
    """The level's own short tag ("SL 25,802" -> sl, "T2 ..." -> t2, "Void ..." -> invalid), None without one."""
    return LEVEL_TAGS.get(str(x.get("text") or "").strip().split(" ")[0].lower().rstrip(".:"))


def level_kinds(items: list[Mapping[str, Any]]) -> list[str]:
    """Each level's kind: its tag; else invalidation -> invalid, deciding -> decides, a projection -> the next free T1-T3
    (the tagged ones first), anything else "level"."""
    used = {t for t in (_tag(x) for x in items) if t in ("t1", "t2", "t3")}
    out = []
    for x in items:
        tag = _tag(x)
        kind = str(x.get("kind") or "").lower()
        if tag is None and kind == "projection":
            tag = next((f"t{n}" for n in (1, 2, 3) if f"t{n}" not in used), "level")
            used.add(tag)
        out.append(tag or KIND_LEVELS.get(kind, "level"))
    return out


def draw_of(tfs: Mapping[str, Any], tf: str) -> dict[str, Any] | None:
    """What the read drew on this timeframe's Telegram chart, in chart time (None: the read drew no chart of it)."""
    item = tfs.get(tf)
    if not isinstance(item, Mapping):
        return None
    bars = _bars(item)
    lines = []
    for x in _list(item.get("lines")):
        t1, t2, p1, p2 = _at(bars, x.get("from_bar")), _at(bars, x.get("to_bar")), _num(x.get("p0")), _num(x.get("p1"))
        if t1 is None or t2 is None or p1 is None or p2 is None:
            continue
        extend = x.get("extend") is not False and x.get("to_bar") != x.get("from_bar")   # engine wave legs: not extended
        value = _num(x.get("value_at_last_bar"))
        if value is None and extend and bars:
            slope = (p2 - p1) / (int(x["to_bar"]) - int(x["from_bar"]))
            value = round(p1 + slope * (len(bars) - 1 - int(x["from_bar"])), 2)
        fam = str(x.get("family") or "elliott").lower()      # prompt v2.9 (owner 11 Dec): classic lines kept apart
        touches = x.get("touches") if isinstance(x.get("touches"), int) and not isinstance(x.get("touches"), bool) else None
        lines.append({"t1": t1.isoformat(), "p1": p1, "t2": t2.isoformat(), "p2": p2, "extend": extend,
                      "kind": str(x.get("kind") or "line")[:20], "value_at_last_bar": value,
                      "family": fam if fam in LINE_FAMILIES else "elliott", "touches": touches,
                      "valid": x.get("valid") is not False and not (touches is not None and touches < 3)})   # as Telegram
    zones = []
    for x in _list(item.get("zones")):
        prox, dist = _num(x.get("proximal")), _num(x.get("distal"))
        if prox is None or dist is None:
            lo, hi = _num(x.get("low")), _num(x.get("high"))
            if lo is None or hi is None:
                continue
            prox, dist = (hi, lo) if _side(x.get("side")) == "buyer" else (lo, hi)
        k = str(x.get("kind") or "").lower()
        if k == "gap":                         # TG-READ: a Telegram-only gap band; the plan layer has no gap style yet
            continue
        kind = k if k in ("demand", "supply", "rez") else "plan_area"
        role = "demand" if kind == "demand" else "supply" if kind == "supply" else _side(x.get("side"))
        role = {"buyer": "demand", "seller": "supply"}.get(str(role), role)
        if kind == "rez" and role not in ("demand", "supply") and prox != dist:    # addendum 6: by its edges
            role = "demand" if prox > dist else "supply"
        start = _at(bars, x.get("from_bar"))
        zones.append({"kind": kind, "proximal": prox, "distal": dist, "from_time": start.isoformat() if start else None,
                      "role": role if role in ("demand", "supply") else None})
    items = [x for x in _list(item.get("levels")) if _num(x.get("price")) is not None]
    levels = [{"kind": k, "price": _num(x.get("price")), **({"touches": x["touches"]} if k in SR_KINDS and
              isinstance(x.get("touches"), int) and not isinstance(x.get("touches"), bool) else {})}
              for x, k in zip(items, level_kinds(items), strict=True)]
    eo = _num(item.get("expected_open"))
    if eo is not None:
        levels.append({"kind": "exp_open", "price": eo})
    return {"tf": tf, "labels": mapped_labels(tfs, tf), "lines": lines, "zones": zones, "levels": levels,
            "last_time": bars[-1][0].isoformat() if bars else None}


async def layer(session: AsyncSession, user: User, symbol: str, tf: str | None = None) -> dict[str, Any]:
    from app.amw_vision import live as L
    from app.amw_vision import live_store as S
    who = await L.owner(session)
    if who is None or user.tenant_id is None or int(user.tenant_id) != int(who[0]):
        return {"on": False, "reason": OFF}
    if symbol.strip().upper() not in SYMBOLS:
        return {"on": False, "reason": NIFTY_ONLY}
    try:
        plan = await S.current_plan(session)
        stored = await S.layer_of(session, (plan or {}).get("id")) if plan and norm_tf(tf) else None
    except Exception:  # noqa: BLE001 - a store problem shows a plain line, never an error page
        return {"on": True, "plan": None, "reason": NOT_NOW}
    out = answer(plan)
    if plan and norm_tf(tf):
        tfs = (stored or {}).get("tfs")
        out["draw"] = mark_zones(draw_of(tfs, norm_tf(tf)), plan) if isinstance(tfs, Mapping) else None
    return out


@router.get("/vision-plan", dependencies=[Depends(rate_limited)])
async def vision_plan_layer(symbol: str = Query(..., min_length=1, max_length=60),
                            tf: str | None = Query(None, max_length=8),
                            user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """The current stored vision plan of NIFTY, for the chart (owner's organisation, flag amw_vision). Read-only."""
    return await layer(session, user, symbol, tf)


__all__ = ["router", "OFF", "NIFTY_ONLY", "NO_PLAN", "NOT_NOW", "answer", "areas_of", "prices_of", "layer", "draw_of",
           "mapped_labels", "norm_tf",
           "scenario_state", "scenario_at", "mark_zones"]
