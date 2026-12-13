"""INV-A item 2 (owner 12 Dec): the stored delivery figures in ScreenQL - `DeliveryPct()` and `Trades()`.

Daily bars only. The value of a bar is the figure the exchange's full bhavcopy printed for that bar's session date
(`app.market_lake.delivery`, table md_delivery_daily); NaN where the file of that day is not held or the exchange
printed no figure ("-"). The file is published after the close of that session, so a daily bar - itself known only
at its close - never reads a later day (no look-ahead); a run made between the close and the file's publication sees
NaN for the newest bar. NSE cash instruments only (the key is NSE:<SYMBOL>). Research only - matches, never orders.
"""
from __future__ import annotations

from datetime import UTC, date, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import select

from app.screener import nodes

FUNCTIONS = ("DeliveryPct", "Trades")
COLUMN = {"DeliveryPct": "deliv_pct", "Trades": "trades"}
NEED = "delivery"


def calls(ast: Any) -> list[str]:
    out: list[str] = []
    if ast is None:
        return out
    for node in nodes.walk(ast):
        if isinstance(node, nodes.Call) and node.name in FUNCTIONS and node.name not in out:
            out.append(node.name)
    return out


def _session_dates(index: pd.DatetimeIndex) -> list[date]:
    from app.market_data.calendar import IST
    idx = index if index.tz is not None else index.tz_localize(UTC)
    return [t.date() for t in idx.tz_convert(IST)]


async def attach(session: Any, universe: list[Any], exchange: str = "NSE", base_tf: str = "1d") -> None:
    """Each symbol's stored rows over the dates its daily frame covers (one batched read), onto `SymbolData.delivery`
    as a DataFrame indexed by trade date. A non-NSE exchange gets an empty frame (all NaN)."""
    from app.db.models import MdDeliveryDailyRecord as R
    empty = pd.DataFrame(columns=["deliv_pct", "trades"])
    if (exchange or "NSE").upper() != "NSE":
        for data in universe:
            data.delivery = empty
        return
    first: date | None = None
    for data in universe:
        frame = data.frames.get("1d", data.frames.get(base_tf))
        if frame is not None and len(frame):
            d0 = _session_dates(frame.index[:1])[0]
            first = d0 if first is None or d0 < first else first
    keys = {f"NSE:{d.symbol.strip().upper()}": d for d in universe}
    rows: dict[str, list] = {k: [] for k in keys}
    if first is not None and keys:
        for r in await session.scalars(select(R).where(R.instrument_key.in_(list(keys)), R.trade_date >= first - timedelta(days=1))):
            rows[r.instrument_key].append((r.trade_date, r.deliv_pct, r.trades))
    for key, data in keys.items():
        got = rows.get(key) or []
        data.delivery = (pd.DataFrame([(p, t) for _, p, t in got], index=[d for d, _, _ in got], columns=["deliv_pct", "trades"])
                         if got else empty)


def series(data: Any, f: pd.DataFrame, name: str) -> pd.Series:
    """The figure of each bar's session date (NaN where none)."""
    table = getattr(data, "delivery", None)
    col = COLUMN[name]
    if table is None or table.empty or not len(f):
        return pd.Series(float("nan"), index=f.index, dtype="float64")
    lookup = {d: v for d, v in zip(table.index, table[col])}
    vals = [lookup.get(d) for d in _session_dates(f.index)]
    return pd.Series([float("nan") if v is None or pd.isna(v) else float(v) for v in vals], index=f.index, dtype="float64")


