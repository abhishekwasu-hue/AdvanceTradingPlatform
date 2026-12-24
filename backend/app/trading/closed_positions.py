"""SLIP-ZERO item 1 / 4 (owner order, 14 Dec; ATP_ORDER_SLIP_ZERO.md): the closed positions of the Positions page.

`GET /api/positions/closed?period=today|week|all` answers ONE card per position - a structure, not a leg:

- a combined / strategy exit that closed its legs (`GroupExitRecord` DONE) is one card over all its legs, with the stop
  the user set (measure + value), the value it fired at, the realised NET P&L and - from the exit's own record
  (`slip_json`, written by the engine since SLIP-ZERO, PR #1331) - "Slippage = realised - set stop" split into the
  market's move before the first reading beyond the stop, AiAlgoDesk's own reading delay ("software"), the fill (PAPER:
  the fill model; LIVE: "broker / market", never mixed into the software figure) - the charges are shown with the NET
  P&L, never as slippage (owner 24 Dec) - plus the times
  crossed / fired / sent / filled and each leg's fill source;
- legs placed together (one strategy structure, `leg_group_id`, or one manual basket, `group_meta.basket_group`) are
  one card;
- every other closed trade is a card of its own.

Nothing is made up: what the records do not hold is None ("not recorded" on the page) - an exit that fired before the
record existed has no split and no crossing time; a single position's exit reading is not stored at all. Read only;
nothing here places, blocks or changes an order (ADR-0004 / ADR-0006)."""
from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import GroupExitRecord, TradeRecord
from app.execution import group_exits as gx
from app.market_data.calendar import IST

PERIODS = ("today", "week", "all")
#: A guard on the query (not a trading rule): at most this many closed legs are read for one answer.
LEGS_MAX = 400
BASKET_KEY = "basket_group"


def since(period: str, now: datetime) -> datetime | None:
    """The first instant (UTC) of the period in IST calendar days: today from IST midnight, this week from Monday's IST
    midnight; None for all. Pure."""
    if period == "all":
        return None
    day = now.astimezone(IST).date()
    if period == "week":
        day = day - timedelta(days=day.weekday())
    return datetime.combine(day, time(0, 0), tzinfo=IST).astimezone(UTC)


def _iso(at: datetime | None) -> str | None:
    if at is None:
        return None
    return (at if at.tzinfo else at.replace(tzinfo=UTC)).isoformat()


def _f(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _r(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


def _meta(trade: TradeRecord) -> dict[str, Any]:
    try:
        meta = json.loads(trade.group_meta or "{}")
    except (TypeError, ValueError):
        return {}
    return meta if isinstance(meta, dict) else {}


def gross(trade: TradeRecord) -> float | None:
    """The leg's booked P&L before charges. Pure."""
    if trade.exit_price is None:
        return None
    sign = 1.0 if trade.direction == "LONG" else -1.0
    return round(sign * (float(trade.exit_price) - float(trade.entry_price)) * float(trade.quantity), 2)


def leg_view(trade: TradeRecord, rec: dict[str, Any] | None = None) -> dict[str, Any]:
    """One leg: entry -> exit, its P&L, and - from a combined exit's record - when it was sent and booked and where its
    fill price came from (None: not recorded)."""
    rec = rec or {}
    sent = rec.get("sent_at") or (_iso(trade.exit_sent_at) if trade.mode == "LIVE" else None)
    return {
        "trade_id": trade.id, "symbol": trade.symbol, "direction": trade.direction, "mode": trade.mode,
        "quantity": float(trade.quantity), "lot_size": trade.lot_size, "entry_price": float(trade.entry_price),
        "exit_price": _f(trade.exit_price), "gross": gross(trade), "charges": _f(trade.charges), "pnl": _f(trade.pnl),
        "exit_reason": trade.exit_reason, "entry_time": _iso(trade.entry_time), "exit_time": _iso(trade.exit_time),
        "sent_at": sent, "filled_at": rec.get("booked_at") or _iso(trade.exit_time),
        "fill_source": rec.get("fill_source"), "reading": _f(rec.get("reading")), "bid": _f(rec.get("bid")),
        "ask": _f(rec.get("ask")), "own_slippage_pct": _f(rec.get("own_slippage_pct")),
        "closed_before_fire": bool(rec.get("closed_before_fire")),
    }


def _totals(legs: Sequence[dict[str, Any]]) -> dict[str, float | None]:
    """Gross, charges and NET over the legs (None when a leg has no booked P&L). Pure."""
    if any(leg["pnl"] is None or leg["gross"] is None for leg in legs):
        return {"gross": None, "charges": None, "net": None}
    g = round(sum(leg["gross"] for leg in legs), 2)
    net = round(sum(leg["pnl"] for leg in legs), 2)
    return {"gross": g, "charges": round(g - net, 2), "net": net}


def _bounds(values: Iterable[str | None]) -> tuple[str | None, str | None]:
    seen = sorted(v for v in values if v)
    return (seen[0], seen[-1]) if seen else (None, None)


def _one_reason(legs: Sequence[dict[str, Any]]) -> str | None:
    reasons = [leg["exit_reason"] for leg in legs if leg.get("exit_reason")]
    if not reasons:
        return None
    first = reasons[0]
    return first if all(r == first for r in reasons) else "; ".join(dict.fromkeys(reasons))


def _no_split(legs: Sequence[dict[str, Any]], totals: dict[str, float | None]) -> dict[str, Any]:
    return {"recorded": False, "unit": None, "stop": None, "first_cross": None, "fired": None,
            "booked_gross": totals["gross"], "charges": totals["charges"], "net": totals["net"], "market": None,
            "software": None, "fill": None, "slippage": None, "fill_label": "broker / market"
            if any(leg["mode"] == "LIVE" for leg in legs) else "fill model"}


def combined_card(row: GroupExitRecord, trades: dict[int, TradeRecord]) -> dict[str, Any] | None:
    """One finished combined / strategy exit as one card. The split comes from the engine's own record
    (`group_exits.slip_split`); an exit that fired before the record existed shows only what its row and its legs hold."""
    ids = gx.trade_ids(row)
    if not ids or any(i not in trades for i in ids) or any(trades[i].exit_time is None for i in ids):
        return None
    slip = gx.slip_state(row)
    recs = slip.get("legs") or {}
    legs = [leg_view(trades[i], recs.get(str(i))) for i in ids]
    legs.sort(key=lambda leg: ((recs.get(str(leg["trade_id"])) or {}).get("order_index", 99), 0 if leg["direction"] == "SHORT" else 1,
                               leg["trade_id"]))
    totals = _totals(legs)
    recorded = bool(slip.get("fired"))
    split = gx.slip_split(row) if recorded else None
    if split is not None:
        split = {"recorded": True, **split}
    else:
        split = _no_split(legs, totals)
        stop_signed = gx.stop_now(row)
        if row.measure == gx.MTM_INR and stop_signed is not None and totals["gross"] is not None:
            split.update({"unit": "INR", "stop": _r(stop_signed), "fired": _r(_f(row.fired_value)),
                          # realised before charges - set stop: both stored facts (owner 24 Dec: charges are not slippage)
                          "slippage": _r(totals["gross"] - stop_signed)})
    stop = slip.get("stop") or {}
    fired = slip.get("fired") or {}
    cross = slip.get("first_cross") or {}
    before = slip.get("before") if isinstance(slip.get("before"), dict) else {}
    first_sent, last_sent = _bounds(leg["sent_at"] for leg in legs)
    _, last_filled = _bounds(leg["filled_at"] for leg in legs)
    kind = row.fired_kind or stop.get("kind")
    return {
        "key": f"exit-{row.id}", "kind": "combined", "origin": row.origin, "mode": row.mode,
        "title": "Strategy exit" if row.origin == "SX" else "Combined exit",
        "exit_reason": "Combined stop-loss" if kind == gx.SL else "Combined target" if kind == gx.TARGET else _one_reason(legs),
        "fired_kind": kind,
        "stop": {"measure": row.measure, "set": _f(stop.get("set_value")) if recorded else _f(row.sl_value),
                 "in_force": _f(stop.get("value")) if recorded else gx.stop_now(row),
                 "trailed": bool(stop.get("trailed")) if recorded else row.current_sl is not None,
                 "target": _f(row.target_value), "check": row.check_mode, "spot_symbol": row.spot_symbol},
        "fired_value": _f(fired.get("value")) if recorded else _f(row.fired_value),
        "net_pnl": totals["net"], "gross": totals["gross"], "charges": totals["charges"],
        "slippage": split,
        "times": {"crossed": cross.get("at") if recorded else None, "fired": fired.get("at") if recorded else _iso(row.fired_at),
                  "crossed_pass": cross.get("pass"), "fired_pass": fired.get("pass"), "tick_age": _f(fired.get("age")),
                  # the last reading before the stop was crossed and the first beyond it, each with the value it
                  # measured (the stop's own unit; None: not recorded)
                  "before": before.get("at"), "before_value": _f(before.get("value")),
                  "crossed_value": _f(cross.get("value")) if recorded else None,
                  "first_sent": first_sent, "last_sent": last_sent, "last_filled": last_filled},
        "closed_at": last_filled, "legs": legs,
    }


def _group_key(trade: TradeRecord) -> str | None:
    if trade.leg_group_id:
        return f"structure-{trade.leg_group_id}"
    basket = _meta(trade).get(BASKET_KEY)
    return f"basket-{basket}" if basket else None


def _leg_stop(trade: TradeRecord) -> dict[str, Any]:
    """A single position's own stop as stored: the price level (0 or less = "no stop", DEF-0 D7 / PREMIUM-FLOOR)."""
    value = _f(trade.stop_loss)
    kind = (trade.instrument_kind or "UNDERLYING").upper()
    measure = ("PREMIUM" if kind == "OPTION" else "PRICE")
    return {"measure": measure, "set": value if value is not None and value > 0 else None, "in_force": None,
            "trailed": False, "target": _f(trade.target1), "check": None, "spot_symbol": None}


def plain_card(group: Sequence[TradeRecord]) -> dict[str, Any]:
    """Legs placed together (or one position) as one card: what the trades hold; the exit reading, the crossing and the
    split are not recorded for these exits."""
    legs = [leg_view(t) for t in sorted(group, key=lambda t: (0 if t.direction == "SHORT" else 1, t.id))]
    totals = _totals(legs)
    first = group[0]
    key = _group_key(first)
    meta = _meta(first)
    if len(group) == 1 and key is None:
        stop = _leg_stop(first)
    else:
        level = _f(meta.get("stop_value"))
        pnl_stop = _f(meta.get("pnl_stop"))
        stop = {"measure": "STRUCTURE_PNL" if pnl_stop is not None else "STRUCTURE_VALUE" if level is not None else None,
                "set": pnl_stop if pnl_stop is not None else level, "in_force": None, "trailed": False,
                "target": _f(meta.get("pnl_target") if pnl_stop is not None else meta.get("target_value")), "check": None,
                "spot_symbol": None}
    first_sent, last_sent = _bounds(leg["sent_at"] for leg in legs)
    _, last_filled = _bounds(leg["filled_at"] for leg in legs)
    title = (first.option_strategy or "").replace("_", " ").capitalize() if first.leg_group_id else "Basket" if key else None
    return {
        "key": key or f"trade-{first.id}", "kind": "structure" if key else "single", "origin": None,
        "mode": "LIVE" if any(t.mode == "LIVE" for t in group) else "PAPER", "title": title or None,
        "exit_reason": _one_reason(legs), "fired_kind": None, "stop": stop, "fired_value": None,
        "net_pnl": totals["net"], "gross": totals["gross"], "charges": totals["charges"], "slippage": _no_split(legs, totals),
        "times": {"crossed": None, "fired": None, "crossed_pass": None, "fired_pass": None, "tick_age": None, "before": None,
                  "before_value": None, "crossed_value": None, "first_sent": first_sent, "last_sent": last_sent, "last_filled": last_filled},
        "closed_at": last_filled, "legs": legs,
    }


def build(trades: Sequence[TradeRecord], exits: Sequence[GroupExitRecord], start: datetime | None) -> list[dict[str, Any]]:
    """The cards, newest close first. A finished combined exit takes its legs; the rest go by structure / basket, else
    one card each. A card belongs to the period by its last leg's close (`start` None: every card). Pure."""
    by_id = {t.id: t for t in trades}
    cards: list[dict[str, Any]] = []
    used: set[int] = set()
    for row in exits:
        ids = gx.trade_ids(row)
        if row.status != gx.DONE or not ids or used.intersection(ids):
            continue
        card = combined_card(row, by_id)
        if card is not None:
            cards.append(card)
            used.update(ids)
    groups: dict[str, list[TradeRecord]] = {}
    for t in trades:
        if t.id in used or t.exit_time is None:
            continue
        groups.setdefault(_group_key(t) or f"trade-{t.id}", []).append(t)
    for key, group in groups.items():
        if not key.startswith("trade-") and any(o.exit_time is None for o in group):
            continue                                       # a structure still partly open is not a closed position
        cards.append(plain_card(group))
    out = [c for c in cards if c["closed_at"] and (start is None or _ts(c["closed_at"]) >= start)]
    out.sort(key=lambda c: _ts(c["closed_at"]), reverse=True)
    return out


def _ts(value: str) -> datetime:
    at = datetime.fromisoformat(value)
    return at if at.tzinfo else at.replace(tzinfo=UTC)


async def closed_cards(session: AsyncSession, tenant_id: int, period: str, now: datetime | None = None) -> dict[str, Any]:
    """The organisation's closed positions of `period` (the same scope as GET /api/trades)."""
    now = now or datetime.now(UTC)
    start = since(period, now)
    scope = (TradeRecord.tenant_id == tenant_id) & TradeRecord.exit_time.is_not(None)
    query = select(TradeRecord).where(scope)
    if start is not None:
        query = query.where(TradeRecord.exit_time >= start)
    trades = list(await session.scalars(query.order_by(TradeRecord.exit_time.desc(), TradeRecord.id.desc()).limit(LEGS_MAX)))
    capped = len(trades) >= LEGS_MAX
    ids = {t.id for t in trades}
    exit_query = select(GroupExitRecord).where(GroupExitRecord.tenant_id == tenant_id, GroupExitRecord.status == gx.DONE)
    if start is not None:
        exit_query = exit_query.where(GroupExitRecord.fired_at >= start - timedelta(days=1))
    exits = [r for r in await session.scalars(exit_query.order_by(GroupExitRecord.id.desc()).limit(LEGS_MAX))
             if ids.intersection(gx.trade_ids(r))]
    # a leg of such an exit that closed before the period (by hand, before the exit fired) still belongs to its card
    missing = {i for r in exits for i in gx.trade_ids(r)} - ids
    if missing:
        trades += list(await session.scalars(select(TradeRecord).where(TradeRecord.tenant_id == tenant_id,
                                                                         TradeRecord.id.in_(missing))))
    # the other legs of a structure / basket closed before the period belong to its card too
    keys = {k for t in trades if (k := _group_key(t))}
    if keys and start is not None:
        older = await session.scalars(select(TradeRecord).where(scope, TradeRecord.exit_time < start,
                                                                TradeRecord.entry_time >= start - timedelta(days=31)))
        trades += [t for t in older if _group_key(t) in keys and t.id not in ids and t.id not in missing]
    return {"period": period, "since": _iso(start), "capped": capped, "cards": build(trades, exits, start)}


__all__ = ["PERIODS", "since", "build", "combined_card", "plain_card", "closed_cards", "leg_view", "gross"]
