"""BOT-VISION V1: one bot's logic as chart marks (docs/plans/BOT-VISION-PLAN.md, step 2).

`for_deployment` reads the bot's own bars (the store, closed bars only) and walks the bot's own strategy over them with
the producers the platform already uses, so a mark here is what the bot itself saw:
* a strategy built in the strategy builder (`custom:<id>`, v2): `strategy_v2.plot` - the indicators his conditions read,
  every signal / entry / exit marker, his fixed levels, the price-action shapes, the open trade;
* any other strategy (built-in, template, older custom): `strategy_engine.chart_routes.evaluate_on_candles` - the trades
  of the bot-by-bar walk (entry / exit and the stop / target his settings gave) and the signal on the last bar.
The result has one shape for every bot (`series`, `markers`, `levels`, `zones`, `position`, `last_signal`, `bars`), so
the chart layer and the server chart (V3) draw it the same way. A stop / target is his bot's own setting, labelled
"Your stop" / "Your target" (OPEN_QUESTIONS BOT-VISION-Q2), never a level the platform made up.
"""
from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd

MAX_BARS = 300                                    # what the chart and the server PNG draw (the walk reads more)
DAYS: dict[str, int] = {"1m": 7, "3m": 15, "5m": 45, "15m": 120, "30m": 200, "1h": 365, "1d": 1500}
TF_KEY: dict[str, str] = {"1min": "1m", "3min": "3m", "5min": "5m", "15min": "15m", "30min": "30m", "60min": "1h",
                          "day": "1d", "1m": "1m", "3m": "3m", "5m": "5m", "15m": "15m", "30m": "30m", "1h": "1h", "1d": "1d"}


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        ts = ts.tz_localize(UTC)
    return ts.isoformat()


def _num(value: Any) -> float | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return round(v, 2) if math.isfinite(v) else None


def bars_of(frame: pd.DataFrame) -> list[dict[str, Any]]:
    """The newest MAX_BARS closed bars as {t, open, high, low, close}."""
    out = []
    for ts, row in frame.iloc[-MAX_BARS:].iterrows():
        out.append({"t": _iso(ts), "open": _num(row["open"]), "high": _num(row["high"]), "low": _num(row["low"]),
                    "close": _num(row["close"])})
    return out


def trade_marks(trades: list[Any], first_t: str | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any] | None]:
    """Entry / exit markers of the walk's trades (inside the drawn bars) and the open trade's own levels."""
    from app.core.enums import SignalDirection
    markers: list[dict[str, Any]] = []
    levels: list[dict[str, Any]] = []
    position = None
    for tr in trades:
        side = "long" if tr.direction == SignalDirection.LONG else "short"
        entry_t = _iso(tr.entry_time)
        if first_t is None or (entry_t and entry_t >= first_t):
            markers.append({"t": entry_t, "price": _num(tr.entry_price), "kind": "entry", "side": side, "text": "Entry"})
        exit_t = _iso(getattr(tr, "exit_time", None))
        if exit_t and getattr(tr, "exit_reason", None) not in (None, "END_OF_DATA") and (first_t is None or exit_t >= first_t):
            markers.append({"t": exit_t, "price": _num(tr.exit_price), "kind": "exit", "side": side,
                            "text": f"Exit: {str(tr.exit_reason).replace('_', ' ').lower()}"})
    open_trades = [tr for tr in trades if getattr(tr, "exit_reason", None) in (None, "END_OF_DATA")]
    if open_trades:
        tr = open_trades[-1]
        side = "long" if tr.direction == SignalDirection.LONG else "short"
        position = {"side": side, "entry_time": _iso(tr.entry_time), "entry": _num(tr.entry_price),
                    "stop": _num(tr.stop_loss), "target": _num(getattr(tr, "target1", None))}
        levels.append({"price": position["entry"], "kind": "entry", "text": "Entry"})
        if position["stop"] is not None:
            levels.append({"price": position["stop"], "kind": "stop", "text": "Your stop"})
        if position["target"] is not None:
            levels.append({"price": position["target"], "kind": "target", "text": "Your target"})
    return markers, levels, position


def _signal(sig: Any) -> dict[str, Any] | None:
    if sig is None:
        return None
    direction = str(getattr(getattr(sig, "direction", None), "value", getattr(sig, "direction", "")) or "").lower()
    if direction not in ("long", "short"):
        return None
    return {"side": direction, "t": _iso(getattr(sig, "timestamp", None)), "price": _num(getattr(sig, "entry", None)),
            "stop": _num(getattr(sig, "stop_loss", None)), "target": _num(getattr(sig, "target1", None))}


def from_plot(plot: dict[str, Any], frame: pd.DataFrame) -> dict[str, Any]:
    """The v2 plot (strategy_v2.plot) in the common shape."""
    first_t = _iso(frame.index[-MAX_BARS:][0]) if len(frame) else None
    markers = []
    for m in plot.get("markers", []):
        if first_t and m.get("t") and m["t"] < first_t:
            continue
        markers.append({"t": m.get("t"), "price": None, "kind": m.get("kind"), "side": m.get("side"),
                        "text": {"entry": "Entry", "exit": f"Exit: {m.get('rule') or ''}".rstrip(": "),
                                 "skipped": "Signal (already in a trade)"}.get(m.get("kind"), "Signal")})
    levels = [{"price": _num(lv.get("value", lv.get("price"))), "kind": "level", "text": str(lv.get("label") or "Level"),
               "pane": lv.get("pane", "price")} for lv in plot.get("levels") or [] if isinstance(lv, dict)]
    pos = plot.get("position")
    if isinstance(pos, dict):
        for key, kind, text in (("entry", "entry", "Entry"), ("stop", "stop", "Your stop"), ("target", "target", "Your target")):
            if pos.get(key) is not None:
                levels.append({"price": _num(pos[key]), "kind": kind, "text": text})
    zones = [{"text": str(p.get("label") or p.get("kind") or "Area"), **{k: p[k] for k in ("t0", "t1", "low", "high") if k in p}}
             for p in (plot.get("pa") or []) if isinstance(p, dict) and "low" in p and "high" in p]
    return {"series": plot.get("series") or [], "markers": markers, "levels": levels, "zones": zones,
            "position": pos if isinstance(pos, dict) else None, "last_signal": plot.get("last_signal")}


async def load_frame(session: Any, user: Any, symbol: str, exchange: str, tf: str, now: datetime | None = None) -> tuple[pd.DataFrame, str | None]:
    """The bot's own closed bars from the store (the same read the builder's chart uses)."""
    from app.market_store import read_bars
    from app.market_store.sources import own_rest
    end = now or datetime.now(UTC)
    start = end - timedelta(days=DAYS.get(tf, 120))
    rest = None if tf in ("1d", "1w") else await own_rest(session, user, symbol, exchange)
    got = await read_bars(session, symbol, tf, start, end, user=user, purpose="chart", exchange=exchange, rest=rest, dh3=False)
    if got.frame.empty:
        return got.frame, (got.gap_lines() or ["No bars are stored for this symbol yet"])[0]
    return got.frame, None


async def for_deployment(session: Any, user: Any, record: Any, *, now: datetime | None = None,
                         frame: pd.DataFrame | None = None) -> dict[str, Any]:
    """The bot's drawables. `frame` (tests) replaces the store read."""
    from fastapi.concurrency import run_in_threadpool

    from app.core.models import RiskConfig
    from app.custom_strategies.resolver import resolve_strategy
    tf = TF_KEY.get(str(record.timeframe), str(record.timeframe))
    head: dict[str, Any] = {"bot": {"id": record.id, "strategy_id": record.strategy_id, "symbol": record.symbol, "exchange": record.exchange,
                    "timeframe": tf, "mode": record.mode, "status": record.status},
            "available": False, "reason": None, "series": [], "markers": [], "levels": [], "zones": [], "position": None,
            "last_signal": None, "bars": [], "as_of": None, "source": None}
    try:
        strategy = await resolve_strategy(record.strategy_id, user, session)
    except (KeyError, PermissionError, ValueError) as exc:
        return {**head, "reason": f"This bot's strategy cannot be read now ({str(exc)[:80]})"}
    head["bot"]["name"] = getattr(strategy, "name", record.strategy_id)
    if frame is None:
        frame, why = await load_frame(session, user, record.symbol, record.exchange, tf, now)
        if why:
            return {**head, "reason": why}
    from app.paper import paper_settings
    risk, charges = await paper_settings.backtest_inputs(session, user, RiskConfig())
    if getattr(risk, "capital", None) is None:
        risk = RiskConfig()
    from app.strategy_v2.adapter import StrategyV2Strategy
    if isinstance(strategy, StrategyV2Strategy):
        from app.strategy_v2.plot import plot
        raw = await run_in_threadpool(plot, strategy, frame, record.symbol, risk, charges)
        body = from_plot(raw, frame)
        source = "builder"
    else:
        from app.strategy_engine.chart_routes import evaluate_on_candles
        label = {"1m": "1min", "3m": "3min", "5m": "5min", "15m": "15min", "30m": "30min", "1h": "60min", "1d": "day"}.get(tf, tf)
        run = await run_in_threadpool(evaluate_on_candles, strategy, frame, label, record.symbol, risk, charges)
        if not run.compatible or run.reason:
            return {**head, "reason": run.reason or "This bot cannot be drawn on its own bars"}
        first_t = _iso(frame.index[-MAX_BARS:][0]) if len(frame) else None
        markers, levels, position = trade_marks(list(run.trades), first_t)
        body = {"series": [], "markers": markers, "levels": levels, "zones": [], "position": position,
                "last_signal": _signal(run.last_signal)}
        source = "walk"
    bars = bars_of(frame)
    return {**head, **body, "available": True, "bars": bars, "as_of": bars[-1]["t"] if bars else None, "source": source}
