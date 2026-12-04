"""AMW-BOT B7 (owner 4 Dec: "AI copilot mdhe pn to ghay, chart reading karun baghaychi aahe"): the AMW A1 strategy's own
reading of a chart, for the Copilot's planner - public words only.

`get_amw_a1_read` is offered only while the organisation's `amw_a1_bot` flag is ON and the private AMW A1 package is
installed (`amw_a1.loader.load()`). It is the SAME read as the chart's "AMW A1" layer (`app.amw_a1.chart.layer`: the
organisation's AMW A1 settings, the user's own bars, as of the last closed bar of the asked timeframe, nothing after it -
no look-ahead; one read per closed bar, cached there), so the chat and the chart never disagree.

What reaches the model (and the answer) - `public_reading`, pure:
* the areas (demand = "buyer", supply = "seller") and the setup boxes, each as a PRICE RANGE with its label, newest first;
* the wave count's labels in drawing order (the main count, and whether an alternate count is drawn) - labels only;
* which other parts are drawn (Fibonacci, channel, triangle, RSI divergence) - counts and labels, never a price.
Never: the entry / stop / target shapes (left out whole - signals, not advice, CLAUDE.md section 3), a single price, the
settings, the engine's name or version. Kind "read": nothing here places, blocks or changes an order (ADR-0004 / ADR-0006).
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ai.tools import Tool, ToolContext, ToolResult, register

FLAG = "amw_a1_bot"
NAME = "get_amw_a1_read"
SOURCE = "amw_a1"
MAX_AREAS = 8
MAX_LABELS = 12
LEFT_OUT = ("trade_entry", "trade_stop", "trade_target")       # never in a chat answer (no single price to act on)
SIDES = {"zone_demand": "buyer", "zone_supply": "seller"}
NO_READING = ("there is no AMW A1 reading for {symbol} on {timeframe} now ({reason}); answer from get_chart_structure and "
              "get_market_zones instead")
NOT_READ = "AMW A1 reads only these timeframes: {timeframes}; ask for one of them"


class _AmwArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(..., min_length=1, max_length=60, description="The symbol, e.g. NIFTY")
    timeframe: Literal["1m", "3m", "5m", "15m", "30m", "1h", "1d"] = Field(
        "15m", description="The chart timeframe; AMW A1 reads only some of them")
    exchange: str = Field("NSE", max_length=10)


def _round(value: float) -> float:
    return round(float(value), 2)


def _prices(d: dict[str, Any]) -> list[float]:
    return [float(p["price"]) for p in d.get("points") or () if isinstance(p.get("price"), (int, float))]


def _latest(d: dict[str, Any]) -> str:
    return max((str(p.get("at") or "") for p in d.get("points") or ()), default="")


def _labels(drawables: list[dict[str, Any]], concept: str) -> list[str]:
    return [d["label"] for d in drawables if d.get("concept") == concept and d.get("label")][-MAX_LABELS:]


def public_reading(layer: dict[str, Any], *, symbol: str) -> dict[str, Any]:
    """The chart layer's answer in public words (see the module text). Pure."""
    drawables = [d for d in layer.get("drawables") or () if d.get("concept") not in LEFT_OUT]
    areas = []
    for d in drawables:
        concept = d.get("concept")
        if concept not in SIDES and concept != "setup":
            continue
        prices = _prices(d)
        if len(prices) < 2 or min(prices) == max(prices):      # a range needs two different prices; a single price is left out
            continue
        areas.append({"kind": "setup" if concept == "setup" else "area", "side": SIDES.get(concept),
                      "low": _round(min(prices)), "high": _round(max(prices)), "label": d.get("label"), "_at": _latest(d)})
    areas.sort(key=lambda a: a["_at"], reverse=True)
    for a in areas:
        a.pop("_at")
    count = lambda c: sum(1 for d in drawables if d.get("concept") == c)   # noqa: E731
    return {
        "symbol": symbol, "timeframe": layer.get("timeframe"), "last_closed_bar": layer.get("as_of"),
        "areas": areas[:MAX_AREAS],
        "wave_labels": _labels(drawables, "wave"),
        "alternate_count_drawn": count("wave_alt") > 0,
        "fibonacci_labels": _labels(drawables, "fib"),
        "channels_drawn": count("channel"),
        "triangles_drawn": count("triangle"),
        "divergence_labels": _labels(drawables, "divergence"),
        "structure_labels": _labels(drawables, "structure"),
    }


async def get_amw_a1_read(ctx: ToolContext, args: _AmwArgs) -> ToolResult:
    """The AMW A1 strategy's own reading of one chart (the same drawing as the chart's AMW A1 layer) as of the last closed
    bar of the timeframe, in public words: its demand / supply areas and setup boxes as price ranges, the wave count's
    labels, and which Fibonacci, channel, triangle and RSI divergence parts it drew. Use it when the user asks about AMW A1.
    No single price to act on; not advice."""
    from app.amw_a1 import chart
    symbol = " ".join(args.symbol.strip().upper().split())
    layer = await chart.layer(ctx.session, ctx.user, symbol, args.exchange, args.timeframe, ctx.now)
    if layer.get("reason") == chart.NOT_READ and layer.get("timeframes"):
        return ToolResult(False, None, None, SOURCE, error=NOT_READ.format(timeframes=", ".join(layer["timeframes"])))
    if not layer.get("on") or layer.get("reason"):
        return ToolResult(False, None, None, SOURCE, error=NO_READING.format(
            symbol=symbol, timeframe=args.timeframe, reason=(layer.get("reason") or "off").lower()))
    data = public_reading(layer, symbol=symbol)
    return ToolResult(True, data, layer.get("as_of"), SOURCE, {"last_closed_bar": layer.get("as_of")})


def amw_ready() -> bool:
    """Offered only while the private AMW A1 package is installed (and the flag is on - `Tool.flag`)."""
    try:
        from app.amw_a1 import loader
    except ImportError:
        return False
    return loader.load() is not None


register(Tool(NAME, get_amw_a1_read.__doc__ or "", _AmwArgs, get_amw_a1_read, cost_units=3, timeout_seconds=40, flag=FLAG,
              ready=amw_ready))

__all__ = ["get_amw_a1_read", "public_reading", "amw_ready", "FLAG", "NAME", "LEFT_OUT"]
