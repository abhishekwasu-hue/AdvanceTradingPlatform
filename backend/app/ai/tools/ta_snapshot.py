"""AI-TA A2 (owner order 24 Dec, docs/design/AI_TA_AUDIT.md): ONE technical-analysis snapshot for the Copilot's planner,
built only from readers AiAlgoDesk already has - the model explains code-computed evidence, it never "eyeballs" a chart.

`get_ta_snapshot(symbol, timeframe)` bundles, for the chart timeframe (the one asked, else the chart the user has open,
else daily) and as of the last CLOSED bar (nothing after it - no look-ahead):

* structure - the price-action layer (`charts.price_action_layer`): the chart's structure state with its protected level,
  the top-down rows (weekly / daily / 1-hour / 15-minute) and the nearest live swing levels above and below (support /
  resistance from confirmed swings);
* trend lines - the newest falling resistance / rising support line with its touches and its value on the next bar, and
  whether price is above or below it (`price_action.trendlines`, via the layer);
* legs - the newest legs between confirmed swings with their class (impulse / corrective, `price_action.legs`);
* liquidity - the nearest buy-side / sell-side pools and the newest sweep (`price_action.liquidity`, via the layer);
* candles - the candlestick patterns on the newest closed bars (`price_action.candlestick_patterns`, unchanged);
* momentum - RSI on the screener's own period and the newest regular RSI divergence on the chart's swings
  (`charts.workspace_reading.divergence_part`, the screener's reader unchanged);
* volume - the last closed bar's volume against the median of the bars before it (when the bars carry volume).

Elliott wave counts and the owner's areas are NOT here: they come from `get_amw_a1_read` (the owner's own method) and
`get_market_zones`, unchanged. Nothing here is a new rule; every number is one a reader computed. Kind "read": nothing
here places, blocks or changes an order (ADR-0004 / ADR-0006). Flag `ai_analyst`.
"""
from __future__ import annotations

import math
from datetime import timedelta, timezone
from typing import Any, Literal, Mapping, Sequence

import pandas as pd
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.ai.tools import Tool, ToolContext, ToolResult, register
from app.ai.tools.copilot import SYMBOL, TF_WORDS, fill_intraday, lake_key, read_timeframe, summarise_structure

FLAG = "ai_analyst"
NAME = "get_ta_snapshot"
SOURCE = "ta_snapshot"
# display caps only (how much of each reader's output reaches the model) - never a trading threshold
MAX_TRENDLINES = 2
MAX_LEGS = 4
MAX_POOLS = 4
CANDLE_BARS = 3
TFS = ("5m", "15m", "1h", "1d")
WORDS = {**TF_WORDS, "5m": "5-minute"}


class _SnapshotArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = SYMBOL
    timeframe: Literal["5m", "15m", "1h", "1d"] | None = Field(
        default=None, description="The chart timeframe to analyse; omit for the chart the user has open")


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return round(v, 2) if math.isfinite(v) else None


def trendline_part(lines: Sequence[Mapping[str, Any]], last_close: float | None) -> list[dict[str, Any]]:
    """The layer's trend lines, newest kept, with where the last close sits against each. Pure."""
    out = []
    for ln in list(lines)[:MAX_TRENDLINES]:
        nxt = _f(ln.get("next_price"))
        where = None if nxt is None or last_close is None else ("above" if last_close > nxt else "below")
        out.append({"side": ln.get("side"), "touches": ln.get("touches"), "value_next_bar": nxt, "close_is": where,
                    "words": ln.get("text")})
    return out


def legs_part(legs: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The newest legs between confirmed swings with their class (impulse / corrective role, class words). Pure."""
    out = []
    for lg in list(legs)[-MAX_LEGS:]:
        a: Mapping[str, Any] = lg["from"] if isinstance(lg.get("from"), Mapping) else {}
        b: Mapping[str, Any] = lg["to"] if isinstance(lg.get("to"), Mapping) else {}
        out.append({"direction": lg.get("direction"), "from": _f(a.get("price")), "to": _f(b.get("price")),
                    "change_pct": _f(lg.get("change_pct")), "bars": lg.get("bars"), "role": lg.get("role"),
                    "class": lg.get("class_text"), "words": lg.get("text")})
    return out


def liquidity_part(pools: Sequence[Mapping[str, Any]], sweeps: Sequence[Mapping[str, Any]], last_close: float | None) -> dict[str, Any]:
    """The pools nearest the last close on each side and the newest sweep. Pure."""
    def price(p: Mapping[str, Any]) -> float | None:
        return _f(p.get("price"))
    live = [p for p in pools if price(p) is not None]
    if last_close is None:
        return {"above": [], "below": [], "last_sweep": None}
    above = sorted((p for p in live if (price(p) or 0) >= last_close), key=lambda p: price(p) or 0)[:MAX_POOLS // 2]
    below = sorted((p for p in live if (price(p) or 0) < last_close), key=lambda p: -(price(p) or 0))[:MAX_POOLS // 2]
    def row(p: Mapping[str, Any]) -> dict[str, Any]:
        # structure words only (no call words): a pool rests above the highs or below the lows
        return {"rests": "above the highs" if p.get("side") == "buy" else "below the lows", "source": p.get("src"),
                "price": price(p)}
    last = list(sweeps)[-1] if sweeps else None
    return {"above": [row(p) for p in above], "below": [row(p) for p in below],
            "last_sweep": None if last is None else {"swept": "the highs" if last.get("side") == "buy" else "the lows",
                                                  "source": last.get("src"), "price": _f(last.get("price"))}}


def candle_part(frame: pd.DataFrame) -> list[dict[str, Any]]:
    """The candlestick patterns on the newest closed bars (the pattern reader unchanged), newest first. Pure."""
    from app.price_action.candlestick_patterns import detect_patterns_at
    if frame is None or len(frame) < 3:
        return []
    df = frame.set_index(pd.to_datetime(frame["timestamp"], utc=True))[["open", "high", "low", "close"]].astype(float)
    out = []
    for back in range(CANDLE_BARS):
        i = len(df) - 1 - back
        if i < 2:
            break
        names = [{"pattern": m.pattern, "direction": m.direction.lower()} for m in detect_patterns_at(df, i)]
        if names:
            out.append({"bars_ago": back, "patterns": names})
    return out


def momentum_part(frame: pd.DataFrame, tf: str) -> dict[str, Any]:
    """RSI on the screener's own period (last closed bar) and the newest regular RSI divergence on the chart's swings. Pure."""
    from app.charts.workspace_reading import divergence_part
    from app.indicators.momentum import rsi
    from app.screener.runtime import RSI_DIVERGENCE_PERIOD
    if frame is None or len(frame) <= RSI_DIVERGENCE_PERIOD:
        return {"rsi": None, "rsi_period": RSI_DIVERGENCE_PERIOD, "divergence": None}
    value = _f(rsi(frame["close"].astype(float), RSI_DIVERGENCE_PERIOD).iloc[-1])
    div = divergence_part(frame.reset_index(drop=True), tf)
    return {"rsi": value, "rsi_period": RSI_DIVERGENCE_PERIOD,
            "divergence": None if div is None else {"side": div["side"], "words": div["words"],
                                                    "first_swing": div["first"]["price"], "second_swing": div["second"]["price"]}}


def volume_part(frame: pd.DataFrame) -> dict[str, Any] | None:
    """The last closed bar's volume against the median of the bars before it (the layer's own median window). None
    when the bars carry no volume. Pure."""
    from app.price_action.pa_settings import settings as pa_defaults
    if frame is None or "volume" not in frame or len(frame) < 3:
        return None
    vol = pd.to_numeric(frame["volume"], errors="coerce")
    if not vol.notna().any() or float(vol.fillna(0).sum()) <= 0:
        return None
    window = int(pa_defaults()["median_range_n"])
    before = vol.iloc[-1 - window:-1].dropna()
    last = _f(vol.iloc[-1])
    med = _f(before.median()) if len(before) else None
    ratio = round(last / med, 2) if last is not None and med else None
    return {"last_bar": last, "median_before": med, "median_bars": len(before), "ratio": ratio}


def snapshot(layer: Mapping[str, Any], frame: pd.DataFrame, tf: str) -> dict[str, Any]:
    """The whole snapshot from the layer and the chart's closed bars. Pure."""
    s = summarise_structure(dict(layer))
    last_close = _f(layer.get("last_close"))
    return {"timeframe": tf, "timeframe_words": WORDS.get(tf, tf), "as_of": layer.get("as_of"), "bars": layer.get("bars"),
            "last_close": last_close, "structure": s.get("chart_state"), "top_down": s.get("timeframes"),
            "levels": s.get("levels"), "trendlines": trendline_part(layer.get("trendlines") or [], last_close),
            "legs": legs_part(layer.get("legs") or []),
            "liquidity": liquidity_part(layer.get("liquidity") or [], layer.get("sweeps") or [], last_close),
            "candles": candle_part(frame), "momentum": momentum_part(frame, tf), "volume": volume_part(frame),
            "not_here": "Elliott wave count and the owner's areas: get_amw_a1_read; stored demand / supply areas: get_market_zones"}


async def _frame(ctx: ToolContext, symbol: str, key: str, tf: str) -> pd.DataFrame:
    """The chart's closed bars: the stored bars (the reader's own, else the shared lake's), else - an intraday chart of a
    stock - his own broker's 1-minute bars built into `tf` (closed buckets only)."""
    from app.ai.tools.copilot import broker_frame, own_minute_bars
    from app.charts import price_action_layer as pal
    from app.market_lake import own_bars
    now = ctx.now.astimezone(timezone.utc).replace(second=0, microsecond=0)
    private = await own_bars.scope_for(ctx.session, ctx.user, key)
    frame, _src = await pal.load_frame(ctx.session, key, tf, now - timedelta(days=pal.DEFAULT_DAYS[tf]), now, private=private,
                                       provisional=True)
    if len(frame) or tf == "1d":
        return frame
    try:
        minutes, _src = await own_minute_bars(ctx, symbol)
    except HTTPException:
        return frame
    from app.ai.copilot_chat import exchange_of
    return broker_frame(minutes, tf, ctx.now, exchange_of(symbol.strip().upper()))


async def get_ta_snapshot(ctx: ToolContext, args: _SnapshotArgs) -> ToolResult:
    """One technical-analysis snapshot of a chart, computed by AiAlgoDesk's own readers on closed bars: structure and its
    protected level, the top-down rows (weekly to 15-minute), support / resistance from confirmed swings, the newest trend
    lines (and whether price is above or below each), the newest legs with their impulse / corrective class, liquidity
    pools and the newest sweep, candlestick patterns on the newest bars, RSI with the newest RSI divergence, and the last
    bar's volume against its median. Use it for any chart / technical-analysis question; explain only what it returns."""
    from app.charts import price_action_layer as pal
    key = lake_key(args.symbol)
    asked = read_timeframe(args.timeframe)
    tf: Literal["5m", "15m", "1h", "1d"] = asked if asked in TFS else "1d"     # type: ignore[assignment]
    try:
        layer = await pal.price_action_layer(instrument=key, tf=tf, at=None, start=None, degree=pal.DEFAULT_DEGREE, debug=False,
                                             mtf=True, user=ctx.user, session=ctx.session)
    except HTTPException as exc:
        return ToolResult(False, None, None, SOURCE, error=str(exc.detail)[:300])
    if tf in ("1h", "15m"):
        layer, _note = await fill_intraday(ctx, args.symbol, tf, layer)
    frame = await _frame(ctx, args.symbol, key, tf)
    if not layer.get("bars") or not len(frame):
        return ToolResult(False, None, None, SOURCE, error=f"no {WORDS.get(tf, tf)} bars of {args.symbol.upper()} could be read")
    data = {"symbol": args.symbol.upper(), **snapshot(layer, frame, tf)}
    return ToolResult(True, data, data["as_of"], f"{SOURCE}:{layer.get('source') or 'lake'}", {"last_bar": data["as_of"]})


register(Tool(NAME, get_ta_snapshot.__doc__ or "", _SnapshotArgs, get_ta_snapshot, cost_units=2, timeout_seconds=25, flag=FLAG))

__all__ = ["get_ta_snapshot", "snapshot", "trendline_part", "legs_part", "liquidity_part", "candle_part", "momentum_part",
           "volume_part"]
