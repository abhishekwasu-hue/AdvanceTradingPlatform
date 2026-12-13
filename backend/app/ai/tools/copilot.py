"""Item 5 (owner's handover, AI Copilot as a trader's brain, first slice): the read tools behind the chat-first Copilot's
jobs 1 (pre-market brief), 2 (chart reader) and 7 (option chain and risk).

Each tool wraps a read the platform already serves to the same user, so the Copilot sees exactly what the page would:

* `get_market_context`   - the market context panel (`GET /api/context/panel`, app/context_panel/service.py): the NIFTY 50
                           Dow structure on daily / weekly bars, breadth, India VIX with its rank, FII / DII, global cues
                           (US markets, the US 10-year yield, the dollar) and this week's events. Flag `context_panel`.
* `get_chart_structure`  - AiAlgoDesk's price-action layer (`GET /api/charts/layers/price-action`, app/charts/price_action_layer.py):
                           the structure state per timeframe (W / D / 1H / 15m), the protected level, the last BOS / CHoCH
                           and the nearest unbroken swing levels. Shared lake bars only. Flag `chart_price_action`.
* `get_market_zones`     - AiAlgoDesk's market-zones layer (`GET /api/charts/layers/market-zones`, app/charts/zones_layer.py): the
                           stored demand / supply, order-block, S/R and gap zones nearest the price. Flag `market_zones`.
* `get_sd_zones`         - M97 PR-5 (Z7, M97-Q5): the Supply & Demand zones (`GET /api/charts/layers/sd-zones`,
                           app/charts/sd_zones_layer.py) of one symbol and timeframe, computed on the server - only while
                           the user's own chart overlay is on (`ChartPrefs.sd_zones`). Flag `sd_pack`.
* `get_option_chain_analyses` - the six built-in option chain analyses (`GET /api/option-chain/analyses`,
                           app/option_chain/analyses_routes.py) on the user's own broker chain. Flag `ui_v2`.

Until the Trade reader is ported, the chart reading is "structure reading from AiAlgoDesk's zone layers" - the answer says so.
All four are `read` tools: none writes, none places / blocks / changes an order (ADR-0006). The outputs stay small.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Dict, List, Literal, Optional

import pandas as pd
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.ai.tools import Tool, ToolContext, ToolResult, register

SYMBOL = Field(default="NIFTY", min_length=1, max_length=40, pattern=r"^[A-Za-z0-9 &._:-]+$",
               description="An index (NIFTY, BANKNIFTY, FINNIFTY) or an NSE stock symbol")
MAX_EVENTS = 8
MAX_LEVELS = 6
MAX_BANDS = 6
STRUCTURE_MIN_BARS = 30    # DH5: bars a timeframe's structure read needs before the Copilot states it
TF_WORDS = {"1w": "weekly", "1d": "daily", "1h": "1-hour", "15m": "15-minute"}
# The NSE index names the shared lake keys indices by (app/context_panel/service.index_key).
INDEX_NAMES = {"NIFTY": "NIFTY 50", "NIFTY 50": "NIFTY 50", "NIFTY50": "NIFTY 50", "BANKNIFTY": "NIFTY BANK", "NIFTY BANK": "NIFTY BANK",
               "NIFTYBANK": "NIFTY BANK", "FINNIFTY": "NIFTY FINANCIAL SERVICES", "NIFTY FIN SERVICE": "NIFTY FINANCIAL SERVICES",
               "MIDCPNIFTY": "NIFTY MIDCAP SELECT", "INDIA VIX": "INDIA VIX"}


class _NoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _ChartArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = SYMBOL
    # owner 13 Nov ("timeframe nivadlya nusar analysis"): omitted = the timeframe of the chart the user has open, else daily
    timeframe: Literal["15m", "1h", "1d"] | None = Field(
        default=None, description="The chart timeframe the levels are read on; omit for the chart the user has open")


class _ZoneArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = SYMBOL
    price: Optional[float] = Field(default=None, gt=0,
                                   description="The reference price; omit for the live price (market open), else the last close")
    timeframe: Literal["15m", "1h", "1d"] | None = Field(
        default=None, description="The chart timeframe whose areas are read (higher ones come as context); omit for the chart "
                                  "the user has open")


def read_timeframe(asked: str | None) -> str:
    """The timeframe a chart read uses (owner 13 Nov): the one asked, else the chart the user has open, else daily (the
    answer then says so - `copilot_chat.timeframe_note`)."""
    from app.ai.copilot_chat import CONTEXT_TIMEFRAME
    return asked or CONTEXT_TIMEFRAME.get() or "1d"


class _ChainArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = SYMBOL
    expiry: Optional[date] = Field(default=None, description="YYYY-MM-DD; omit for the nearest expiry")


def lake_key(symbol: str) -> str:
    """The shared lake's instrument key for an index name or an NSE stock symbol ("NIFTY" -> "NSE_INDEX:NIFTY50"); a
    BSE index (SENSEX, BANKEX) -> "BSE_INDEX:SENSEX" (DATA-H: the key its history is stored under)."""
    from app.context_panel.service import index_key
    from app.instruments.master import INDEX_EXCHANGE
    value = " ".join(symbol.strip().upper().split())
    if ":" in value:
        return value
    if INDEX_EXCHANGE.get(value) == "BSE":
        return f"BSE_INDEX:{value}"
    if value in INDEX_NAMES:
        return index_key(INDEX_NAMES[value])
    return f"NSE:{value.replace(' ', '')}"


def _refused(source: str, exc: HTTPException) -> ToolResult:
    return ToolResult(False, None, None, source, error=str(exc.detail)[:300])


# --- job 1: the market context panel ------------------------------------------------------------------------------------

def _tile(tiles: Dict[str, Any], key: str) -> Dict[str, Any]:
    tile = tiles.get(key) or {}
    return tile if isinstance(tile, dict) else {}


def summarise_context(panel: Dict[str, Any]) -> Dict[str, Any]:
    """The panel's tiles, trimmed for the model: every number kept, the method lines dropped."""
    tiles = panel.get("tiles") or {}
    regime, vix, flows, glob, events, breadth = (_tile(tiles, k) for k in ("regime", "vix", "fii_dii", "global", "events", "breadth"))
    out: Dict[str, Any] = {"as_of": panel.get("as_of")}
    out["structure"] = ({"status": regime.get("status"), "market": regime.get("market"), "close": regime.get("close"), "as_of": regime.get("as_of"),
                         "daily": (regime.get("daily") or {}).get("trend"), "weekly": (regime.get("weekly") or {}).get("trend")}
                        if regime.get("status") != "na" else {"status": "na", "reason": regime.get("reason")})
    out["vix"] = ({"status": vix.get("status"), "close": vix.get("close"), "change_pct": vix.get("change_pct"), "percentile": vix.get("percentile"),
                   "as_of": vix.get("as_of")} if vix.get("status") != "na" else {"status": "na", "reason": vix.get("reason")})
    out["fii_dii"] = ({k: v for k, v in flows.items() if k not in ("source",)} if flows.get("status") != "na"
                      else {"status": "na", "reason": flows.get("reason")})
    out["breadth"] = ({k: breadth.get(k) for k in ("status", "advances", "declines", "unchanged", "ratio", "as_of")} if breadth.get("status") != "na"
                      else {"status": "na", "reason": breadth.get("reason")})
    out["global"] = ({"status": glob.get("status"), "as_of": glob.get("as_of"),
                      "markets": [{k: m.get(k) for k in ("key", "name", "group", "last", "change_pct")} for m in (glob.get("markets") or [])]}
                     if glob.get("status") != "na" else {"status": "na", "reason": glob.get("reason")})
    if events.get("status") == "ok":
        items = list(events.get("today") or []) + list(events.get("this_week") or [])
        out["events"] = {"status": "ok", "count": len(items),
                         "items": [{k: e.get(k) for k in ("date", "start_time", "kind", "scope", "description", "today")} for e in items[:MAX_EVENTS]]}
    else:
        out["events"] = {"status": "na", "reason": events.get("reason")}
    return out


async def get_market_context(ctx: ToolContext, args: _NoArgs) -> ToolResult:
    """The market context panel: NIFTY 50 structure (daily / weekly), India VIX and its percentile, FII / DII flows,
    breadth, global cues (US markets, US 10-year, dollar, crude) and this week's market events, each with its own date."""
    from app.context_panel import service
    panel = await service.panel(ctx.session, ctx.user, now=ctx.now)
    data = summarise_context(panel)
    return ToolResult(True, data, panel.get("as_of"), "context_panel", {"read_at": panel.get("as_of")})


# --- job 2: the price-action layer and the market zones -------------------------------------------------------------------

def summarise_structure(layer: Dict[str, Any]) -> Dict[str, Any]:
    """Per timeframe the structure direction, the protected level and the last BOS / CHoCH; the nearest live levels.
    DH5: a timeframe with fewer than STRUCTURE_MIN_BARS bars is marked `short` (its direction is not a reading)."""
    from app.context_panel.service import short_history
    rows: List[Dict[str, Any]] = []
    for row in layer.get("mtf") or []:
        last = row.get("last_event") or {}
        bars = int(row.get("bars") or 0)
        short = bars < STRUCTURE_MIN_BARS
        note = short_history(bars, STRUCTURE_MIN_BARS, f"{TF_WORDS.get(str(row.get('tf')), row.get('tf'))} bars",
                             str(layer.get("instrument") or "")) if short else None
        rows.append({"tf": row.get("tf"), "direction": row.get("direction"), "protected": row.get("protected"), "bars": bars,
                     "needed": STRUCTURE_MIN_BARS, "short": short, "note": note, "source": row.get("source"),
                     "as_of": row.get("as_of"), "last_event": last.get("name"), "last_event_price": last.get("price"),
                     # owner 15 Nov: the break's own bar (epoch seconds) and direction, so the answer chart marks it there
                     "last_event_time": last.get("time"), "last_event_direction": last.get("direction")})
    state = layer.get("structure_state") or {}
    levels = [{"kind": lv.get("kind"), "price": lv.get("price"), "degree": lv.get("degree"), "status": lv.get("status")}
              for lv in (layer.get("levels") or [])[:MAX_LEVELS]]
    return {"instrument": layer.get("instrument"), "tf": layer.get("tf"), "as_of": layer.get("as_of"), "bars": layer.get("bars"),
            "last_close": layer.get("last_close"), "reason": layer.get("reason"),
            "chart_state": {"direction": state.get("direction"), "protected": state.get("protected"),
                            "range_high": state.get("range_high"), "range_low": state.get("range_low"),
                            "last_event": (state.get("last_event") or {}).get("name"),
                            "last_event_price": (state.get("last_event") or {}).get("price")} if state else None,
            "timeframes": rows, "levels": levels}


async def get_chart_structure(ctx: ToolContext, args: _ChartArgs) -> ToolResult:
    """AiAlgoDesk's price-action layer on shared lake bars (and the reader's own stored history): the structure per timeframe
    (weekly, daily, 1-hour, 15-minute) with the protected level and the last break of structure, the nearest unbroken
    swing levels above and below, and the official last close with its date and source."""
    from app.ai.copilot_chat import CONTEXT_TIMEFRAME
    from app.charts import price_action_layer as pal
    from app.context_panel.service import short_history
    from app.market_lake import own_bars
    key = lake_key(args.symbol)
    try:
        tf = read_timeframe(args.timeframe)
        layer = await pal.price_action_layer(instrument=key, tf=tf, at=None, start=None, degree=pal.DEFAULT_DEGREE, debug=False,
                                             mtf=True, user=ctx.user, session=ctx.session)
    except HTTPException as exc:
        return _refused("price_action_layer", exc)
    layer, broker_note = await fill_intraday(ctx, args.symbol, tf, layer)
    data = summarise_structure(layer)
    data["timeframe"] = tf                            # owner 13 Nov: the timeframe this read used (asked / open chart / daily)
    if args.timeframe is None and tf == "1d" and not CONTEXT_TIMEFRAME.get():
        data["timeframe_note"] = "Read on the daily chart: no timeframe was selected."      # never silently daily
    # DH6: the last close the Copilot states is the session's official close from the stored Daily bars, labelled -
    # never a strike, a chain's spot or a placeholder.
    data["official_close"] = await own_bars.official_close(ctx.session, key, await own_bars.scope_for(ctx.session, ctx.user, key))
    if not data["bars"]:
        error = short_history(0, STRUCTURE_MIN_BARS, f"{TF_WORDS.get(tf, tf)} bars", key)
        return ToolResult(False, None, None, "price_action_layer",
                          error=f"{error}. {broker_note}. {ASK_DAILY}" if broker_note else error)
    if broker_note:
        data["intraday_note"] = f"{broker_note}. {READ_INSTEAD}"
    return ToolResult(True, {"symbol": args.symbol.upper(), **data}, data["as_of"], f"price_action_layer:{layer.get('source') or 'lake'}",
                      {"last_bar": data["as_of"]})


# owner 15 Nov ("Copilot mnto 1 hr data nahi", a stock chart on 1H): AiAlgoDesk's server stores intraday bars only for indices
# (the history owner's own index rows); a stock's 1-hour / 15-minute structure is read from the asker's OWN broker
# session (Tier A, his own credential only - M71Q-2 / M86 D4), as the Charts page reads that chart: 1-minute bars over the
# Charts page's intraday window, built into the timeframe with the lake's one resampler, CLOSED buckets only (nothing
# after the read time - no look-ahead), every broker call inside the credential's API budget. Nothing is stored.
INTRADAY_READS = ("1h", "15m")
NO_BROKER_INTRADAY = ("{tf} bars of {symbol} are not stored on AiAlgoDesk's server (it stores intraday history for indices) and "
                      "could not be read from your own broker: {reason}")
READ_INSTEAD = "The daily and weekly structure is read from the stored daily bars"
ASK_DAILY = "The daily chart can be read from the stored daily bars"


def broker_frame(minutes: pd.DataFrame, tf: str, now: datetime, exchange: str = "NSE") -> pd.DataFrame:
    """1-minute START-stamped broker bars (UTC index, OHLCV) -> the CLOSED `tf` bars the chart layer reads (timestamp =
    start, bar_end, OHLCV): only minutes inside the regular session that ended by `now`, bucketed from the session open
    by the market-zones job's resampler (`job.resample_closed`, the one `price_action_layer` rebuilds 1-minute bars with).
    Pure."""
    from app.charts.price_action_layer import FRAME_COLS, INTRADAY_MINUTES
    from app.market_data.calendar import EXCHANGE_SESSIONS, IST, session_family
    from app.price_action.zones import job
    if minutes is None or not len(minutes):
        return pd.DataFrame(columns=FRAME_COLS)
    sess = EXCHANGE_SESSIONS[session_family(exchange)]
    start = pd.DatetimeIndex(pd.to_datetime(minutes.index, utc=True))
    df1 = pd.DataFrame({"timestamp": start, **{c: minutes[c].astype(float).to_numpy() for c in ("open", "high", "low", "close")},
                        "volume": (minutes["volume"].astype(float).to_numpy() if "volume" in minutes else float("nan")),
                        "close_at": start + pd.Timedelta(minutes=1)})
    local = start.tz_convert(IST)
    inside = [sess.always_open or (sess.open <= t.time() < sess.close) for t in local]
    end = pd.Timestamp(now).tz_convert("UTC")
    df1 = df1[pd.Series(inside, index=df1.index) & (df1["close_at"] <= end)].drop_duplicates("timestamp", keep="last")
    df1 = df1.sort_values("timestamp").reset_index(drop=True)
    if not len(df1):
        return pd.DataFrame(columns=FRAME_COLS)
    df = job.resample_closed(df1, INTRADAY_MINUTES[tf], end, sess).rename(columns={"close_at": "bar_end"})
    df = df[pd.to_datetime(df["bar_end"], utc=True) <= end]
    return df[FRAME_COLS].reset_index(drop=True)


async def own_minute_bars(ctx: ToolContext, symbol: str) -> tuple[pd.DataFrame, str]:
    """The asker's own broker 1-minute bars of `symbol` over the Charts page's intraday window -> (frame, source).
    Only a credential he linked himself (`own_only`), inside its API budget (`budgeted`); HTTPException (409 / 502)
    with the plain reason when there is none or the broker refused."""
    from app.ai import evidence
    from app.ai.copilot_chat import exchange_of
    from app.market_data.candles_routes import INTRADAY_MAX_LOOKBACK_DAYS
    sym = symbol.strip().upper()
    return await evidence.server_frame(ctx.session, ctx.tenant_id, sym, exchange_of(sym), "1min", lookback_days=INTRADAY_MAX_LOOKBACK_DAYS,
                                       user=ctx.user, own_only=True, budgeted=True)


def _short(bars: Any) -> bool:
    return int(bars or 0) < STRUCTURE_MIN_BARS


def _broker_build(frames: dict[str, pd.DataFrame], rows: list[dict[str, Any]], tf: str, main: bool, source: str) -> dict[str, Any]:
    """The computing half (pure, in a build slot): the short intraday rows rebuilt from the broker bars (only when
    those hold more bars), and - `main` - the read timeframe's own layer."""
    from app.charts import price_action_concepts as PC
    from app.charts import price_action_layer as pal
    out_rows = []
    for r in rows:
        t = str(r.get("tf"))
        rebuilt = t in frames and _short(r.get("bars")) and len(frames[t]) > int(r.get("bars") or 0)
        out_rows.append(PC.mtf_row(frames[t], t, source) if rebuilt else r)
    if main:
        return pal.build(frames[tf], tf, pal.DEFAULT_DEGREE, False, out_rows)
    return {"mtf": out_rows}


async def fill_intraday(ctx: ToolContext, symbol: str, tf: str, layer: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """Owner 15 Nov: the layer with its short 1-hour / 15-minute reads (fewer than STRUCTURE_MIN_BARS stored bars)
    rebuilt from the asker's own broker bars -> (layer, None); or (the layer unchanged, the plain sentence why) when his
    own broker could not be read. A layer whose intraday reads are all stored comes back as it is, with no broker call."""
    from app.ai.copilot_chat import exchange_of
    from app.charts import price_action_layer as pal
    rows = list(layer.get("mtf") or [])
    wanted = {str(r.get("tf")) for r in rows if r.get("tf") in INTRADAY_READS and _short(r.get("bars"))}
    main = tf in INTRADAY_READS and _short(layer.get("bars"))
    if main:
        wanted.add(tf)
    if not wanted:
        return layer, None
    try:
        minutes, source = await own_minute_bars(ctx, symbol)
    except HTTPException as exc:
        words = " / ".join(TF_WORDS.get(t, t) for t in INTRADAY_READS if t in wanted)
        reason = str(exc.detail).strip().rstrip(".")[:200]
        if re.search(r"[A-Za-z]+Error\b|BudgetUsed|Traceback", reason):
            reason = "your broker did not answer just now"   # never an exception class in the answer (plain_reason's rule)
        return layer, NO_BROKER_INTRADAY.format(tf=words[:1].upper() + words[1:], symbol=symbol.strip().upper(), reason=reason)
    exchange = exchange_of(symbol.strip().upper())
    frames = {t: broker_frame(minutes, t, ctx.now, exchange) for t in wanted}
    if main and len(frames[tf]) <= int(layer.get("bars") or 0):
        main = False                                   # the broker holds no more bars than the store: the stored read stays
    if len(frames.get(tf, ())) > pal.MAX_BARS:
        main = False
    content = await pal._in_slot(ctx.session, getattr(ctx.user, "id", None), _broker_build, frames, rows, tf, main, source)
    if main:
        return {**layer, **content, "source": source, "reason": None}, None
    return {**layer, **content}, None


def _band(b: dict[str, Any], context: bool = False) -> dict[str, Any]:
    # `kind` "line": an S/R level (one price, low = high - Trade stores SUPPORT / RESISTANCE / DYNAMIC_SR the same way)
    return {"role": b.get("role"), "zone_type": b.get("zone_type"), "family": b.get("family"), "kind": b.get("kind"), "low": b.get("low"),
            "high": b.get("high"), "state": b.get("state"), "touches": b.get("touches"), "distance_pct": b.get("distance_pct"),
            "timeframe": b.get("timeframe"), **({"context": True} if context else {})}


def summarise_zones(layer: Dict[str, Any]) -> Dict[str, Any]:
    bands = [_band(b) for b in (layer.get("bands") or [])[:MAX_BANDS]]
    out = {"instrument": layer.get("instrument"), "as_of": layer.get("as_of"), "price": layer.get("price"), "price_source": layer.get("price_source"),
           "live_count": layer.get("live_count"), "fallback": layer.get("fallback"), "reason": layer.get("reason"), "bands": bands}
    if layer.get("timeframe"):
        # owner 13 Nov (M98 T1): the bands are the read timeframe's own; higher timeframes only as labelled context
        out.update(timeframe=layer["timeframe"], context_bands=[_band(b, True) for b in layer.get("context_bands") or []])
    return out


async def get_market_zones(ctx: ToolContext, args: _ZoneArgs) -> ToolResult:
    """AiAlgoDesk's stored market zones (demand / supply, order blocks, S/R, gaps) of one chart timeframe nearest the price (the
    live price while the market is open), with their state and touches; the nearest higher-timeframe zones come as
    labelled context (`context_bands`). Each zone's role (demand below the price, supply above) is read at that price."""
    from app.ai import chart_answer
    from app.ai.copilot_chat import exchange_of
    from app.charts import zones_layer as zl
    from app.price_action.zones import chart
    key = lake_key(args.symbol)
    try:
        tf = read_timeframe(args.timeframe)
        price, live = args.price, None
        if price is None:
            # owner 13 Nov (Trade market_zones.compute_current_role reads the role against the CURRENT LTP): while the
            # market is open the roles and distances are measured from the live price, else from the last close
            live = await chart_answer.live_price(ctx, args.symbol.upper(), exchange_of(args.symbol.upper()))
            price = live["price"] if live else None
        layer = await zl.market_zones_layer(instrument=key, at=None, price=price, family="all", max_bands=chart.MAX_BANDS,
                                            timeframe=tf, user=ctx.user, session=ctx.session)
    except HTTPException as exc:
        return _refused("market_zones", exc)
    data = summarise_zones(layer)
    if live is not None:
        data.update(price_source="live", price_at=live.get("at"))
    if layer.get("as_of") is None:
        return ToolResult(False, None, None, "market_zones", error=layer.get("reason") or "no zones for this instrument")
    return ToolResult(True, {"symbol": args.symbol.upper(), **data}, data["as_of"], "market_zones", {"snapshot": data["as_of"]})


# --- M97 PR-5 (Z7): the Supply & Demand zones of the user's own overlay -----------------------------------------------------

SD_OFF = "the Supply & Demand zones overlay is off on your chart"
MAX_SD_ZONES = 6
SD_FIELDS = ("timeframe", "side", "formation", "state", "tests", "proximal", "distal", "kind")    # M99 P1: + kind, score


class _SdArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = SYMBOL
    timeframe: Literal["1m", "3m", "5m", "10m", "15m", "30m", "1h", "2h", "1d", "1w", "1M"] = Field(
        default="1d", description="The timeframe whose zones are read")


async def sd_overlay_on(ctx: ToolContext) -> bool:
    """The user's own chart setting `sd_zones` (the overlay toggle), read on the server - never sent by the client."""
    from app.me import prefs
    value, _version = await prefs.read_one("chart", ctx.user, ctx.session)
    return bool(value.get("sd_zones"))


def summarise_sd(layer: dict[str, Any]) -> dict[str, Any]:
    """The zones the overlay draws, trimmed for the model: side, formation, state, tests, the proximal / distal lines and
    the timeframe - the nearest first, at most MAX_SD_ZONES (violated ones are not read)."""
    rows = (layer.get("timeframes") or [{}])[0]
    zones = [{**{k: z.get(k) for k in SD_FIELDS}, "score": (z.get("odds") or {}).get("score")}
             for z in rows.get("zones") or []][:MAX_SD_ZONES]
    return {"symbol": layer.get("symbol"), "timeframe": rows.get("timeframe"), "as_of_bar": rows.get("as_of_bar"), "bars": rows.get("bars"),
            "reason": rows.get("reason"), "zones": zones, "settings_note": layer.get("settings_note")}


async def get_sd_zones(ctx: ToolContext, args: _SdArgs) -> ToolResult:
    """The Supply & Demand zones (DBR / RBR / RBD / DBD bases between two strong candles) of one symbol and timeframe on
    its closed bars, computed on the server, with each zone's state (fresh / tested) and its proximal / distal lines -
    only while the user's own chart has the Supply & Demand zones overlay on."""
    from app.charts import sd_zones_layer as szl
    if not await sd_overlay_on(ctx):
        return ToolResult(False, None, None, "sd_zones", error=SD_OFF)
    from app.me import prefs
    value, _version = await prefs.read_one("chart", ctx.user, ctx.session)
    opts = value.get("sd_overlay") or {}                     # M99 P1: the zones his overlay draws (kind, swap levels)
    key = lake_key(args.symbol)
    try:
        layer = await szl.sd_zones_layer(symbol=key, timeframes=args.timeframe, at=None, include_violated=False,
                                         kind=opts.get("kind", "base"), swap=bool(opts.get("swap", False)), user=ctx.user,
                                         session=ctx.session)
    except HTTPException as exc:
        return _refused("sd_zones", exc)
    data = summarise_sd(layer)
    if data["reason"]:
        return ToolResult(False, None, None, "sd_zones", error=data["reason"])
    as_of = layer.get("at")
    return ToolResult(True, {**data, "symbol": args.symbol.upper()}, as_of, "sd_zones", {"read_at": as_of})


# --- job 7: the option chain analyses ------------------------------------------------------------------------------------

def summarise_analyses(out: Dict[str, Any]) -> Dict[str, Any]:
    """The analyses' values, sentences and tables / charts (kept for the page; the model reads values and sentences)."""
    return {"symbol": out.get("symbol"), "expiry": out.get("expiry"), "state": out.get("state"), "message": out.get("message"),
            "spot": out.get("spot"), "data_as_of": out.get("data_as_of"),
            "analyses": [{"key": a.get("key"), "title": a.get("title"), "state": a.get("state"), "values": a.get("values") or {},
                          "sentences": a.get("sentences") or [], "method": a.get("method"), "tables": a.get("tables") or [],
                          "chart": a.get("chart")} for a in out.get("analyses") or []]}


async def get_option_chain_analyses(ctx: ToolContext, args: _ChainArgs) -> ToolResult:
    """The six option chain analyses on the user's own broker chain: support / resistance from OI, OI build-up, PCR,
    max pain, the expected move (ATM straddle) and the IV skew, each with its numbers and fixed sentences."""
    from app.ai.tools.market import teammate_refusal
    from app.option_chain import analyses_routes as oc
    refused = await teammate_refusal(ctx, "option_chain_analyses")      # M72 PR-1a (M71Q-2): never a teammate's credential
    if refused is not None:
        return refused
    try:
        out = await oc.option_chain_analyses(symbol=args.symbol, expiry=args.expiry, user=ctx.user, session=ctx.session)
    except HTTPException as exc:
        return _refused("option_chain_analyses", exc)
    data = summarise_analyses(out)
    if data["state"] != "ok":
        return ToolResult(False, data, None, "option_chain_analyses", error=data["message"] or data["state"])
    return ToolResult(True, data, data["data_as_of"], f"option_chain_analyses:broker:{(out.get('source') or {}).get('broker', '')}",
                      {"read_at": data["data_as_of"], "expiry": data["expiry"]})


for _tool in (
    Tool("get_market_context", get_market_context.__doc__ or "", _NoArgs, get_market_context, cost_units=2, timeout_seconds=20,
         flag="context_panel"),
    Tool("get_chart_structure", get_chart_structure.__doc__ or "", _ChartArgs, get_chart_structure, cost_units=2, timeout_seconds=20,
         flag="chart_price_action"),
    Tool("get_market_zones", get_market_zones.__doc__ or "", _ZoneArgs, get_market_zones, cost_units=1, timeout_seconds=10, flag="market_zones"),
    Tool("get_sd_zones", get_sd_zones.__doc__ or "", _SdArgs, get_sd_zones, cost_units=1, timeout_seconds=20, flag="sd_pack"),
    Tool("get_option_chain_analyses", get_option_chain_analyses.__doc__ or "", _ChainArgs, get_option_chain_analyses, cost_units=3,
         timeout_seconds=20, flag="ui_v2"),
):
    register(_tool)

__all__ = ["broker_frame", "own_minute_bars", "fill_intraday", "INTRADAY_READS", "NO_BROKER_INTRADAY",
           "get_market_context", "get_chart_structure", "get_market_zones", "get_sd_zones", "get_option_chain_analyses", "lake_key",
           "summarise_sd", "sd_overlay_on", "SD_OFF",
           "summarise_context", "summarise_structure", "summarise_zones", "summarise_analyses", "read_timeframe"]
