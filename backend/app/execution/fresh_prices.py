"""SLIP-ZERO 2a / 2c (owner order docs/owner-orders/ATP_ORDER_SLIP_ZERO.md, build approved): the prices an armed stop is
judged on and the price a PAPER exit fills at.

2a - never judged on an old price. An armed combined exit (and every armed resting exit) is judged on a reading that is
at most TRIGGER_TICK_MAX_AGE_SECONDS old: the organisation's live tick when it is that fresh, else a fresh quote read AT
ONCE through the same market-data source the worker cycle uses (`quote_source`: its broker session's REST quote, or the
newest stored tick within the same age when the organisation has no session). There is no silent wait for the next
60-second cycle: the worker registers the organisation's source every cycle (`register`) and the 1-second tick pass
reads through it for every symbol without a fresh tick. When no fresh reading exists the symbol has no price this pass
(the caller does not judge, and tells the user - app/execution/trigger_engine.py).

2c - a PAPER exit fills where a real order would: a buy-back at the ASK, a sale at the BID of the quote at fire time,
the LTP only when the source gives no depth, then the user's own paper slippage ONLY if he saved one
(app/execution/paper_charges.py) - nothing else (`paper_exit_fill`). The fill source is returned for the record.

Every reading is kept with what it was (`FreshPrices.readings`: source tick / quote / price, its age in seconds, and the
quote's bid / ask) so a fired exit stores the time, value, source and age it fired on. No number here is a trading rule:
the age limit is the existing operational setting, the slippage is the user's own. Nothing here places an order.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, Optional, Tuple

from app.core import config

SOURCE_TICK, SOURCE_QUOTE, SOURCE_PRICE = "tick", "quote", "price"
PASS_TICK, PASS_CYCLE = "tick", "cycle"
FILL_BID, FILL_ASK, FILL_LTP = "BID", "ASK", "LTP"
FILL_LAST_TRADED = "LAST TRADED"          # a later FIRING pass with no fresh quote for the leg (CX-F1, display-labelled)

QuoteFn = Callable[..., Awaitable[Dict[str, Any]]]      # (symbol, exchange, now, depth=False) -> a reading

_sources: Dict[int, QuoteFn] = {}


def max_age() -> float:
    """TRIGGER_TICK_MAX_AGE_SECONDS, read at call time (an operational setting, not a trading rule)."""
    return float(config.TRIGGER_TICK_MAX_AGE_SECONDS)


def quote_source(market_data: Any) -> Optional[QuoteFn]:
    """A fresh-quote reader through the worker cycle's own market-data object. MarketDataService and StoredTickPrices
    read with their `exit_reading` (a tick only while it is at most `max_age()` old, else the session's REST quote /
    nothing); any other price object (a test double, a replay) is read through its own `get_ltp`, labelled "price"
    (its age is not known). None: no price object."""
    if market_data is None:
        return None
    from app.market_data.exit_prices import StoredTickPrices
    from app.market_data.service import MarketDataService
    cls = type(market_data)
    stock = getattr(cls, "get_ltp", None) in (MarketDataService.get_ltp, StoredTickPrices.get_ltp)
    reading = getattr(market_data, "exit_reading", None) if stock else None
    if reading is not None:
        async def read(symbol: str, exchange: str, now: datetime, depth: bool = False) -> Dict[str, Any]:
            return dict(await reading(symbol, exchange, max_age=max_age(), now=now, depth=depth))
        return read
    get_ltp = getattr(market_data, "get_ltp", None)
    if get_ltp is None:
        return None

    async def plain(symbol: str, exchange: str, now: datetime, depth: bool = False) -> Dict[str, Any]:
        del now, depth
        return {"price": float(await get_ltp(symbol, exchange)), "source": SOURCE_PRICE, "age": None, "bid": None, "ask": None,
                "trade_age": None}
    return plain


def register(tenant_id: int, source: Optional[QuoteFn]) -> None:
    """The worker cycle hands in the organisation's fresh-quote reader for the tick pass (None removes it: no session to
    read through in this process, or another replica's turn)."""
    if source is None:
        _sources.pop(int(tenant_id), None)
    else:
        _sources[int(tenant_id)] = source


def source_for(tenant_id: int) -> Optional[QuoteFn]:
    return _sources.get(int(tenant_id))


def reset() -> None:
    _sources.clear()


def _key(symbol: str, exchange: str) -> Tuple[str, str]:
    return symbol.strip().upper(), exchange.strip().upper()


class FreshPrices:
    """A price function (symbol, exchange) -> price that never returns a reading older than `max_age()`: the live tick
    when that fresh, else `quote` at once; neither -> LookupError (no price this pass, never an old one). `readings`
    keeps each price's record: {"price", "source", "age", "bid", "ask", "trade_age", "at"}; `pass_name` says which pass
    read it (tick / cycle)."""

    def __init__(self, *, now: datetime, ticks: Optional[Dict[str, list]] = None, quote: Optional[QuoteFn] = None,
                 pass_name: str = PASS_TICK) -> None:
        self.now = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
        self.ticks = ticks or {}
        self.quote = quote
        self.pass_name = pass_name
        self.readings: Dict[Tuple[str, str], Dict[str, Any]] = {}

    def _tick(self, key: Tuple[str, str]) -> Optional[Dict[str, Any]]:
        found = self.ticks.get(f"{key[1]}:{key[0]}")
        if not found:
            return None
        try:
            at = datetime.fromisoformat(str(found[1]))
        except (TypeError, ValueError, IndexError):
            return None
        at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
        age = (self.now - at).total_seconds()
        if age > max_age():
            return None                                   # an old tick is never used to judge
        return {"price": float(found[0]), "source": SOURCE_TICK, "age": round(max(0.0, age), 3), "bid": None, "ask": None,
                "trade_age": None}

    async def __call__(self, symbol: str, exchange: str) -> float:
        key = _key(symbol, exchange)
        reading = self._tick(key)
        if reading is None:
            if self.quote is None:
                raise LookupError("no fresh tick and no quote source")
            reading = dict(await self.quote(symbol, exchange, self.now))
        reading["at"] = self.now.isoformat()
        self.readings[key] = reading
        return float(reading["price"])

    def reading(self, symbol: str, exchange: str) -> Optional[Dict[str, Any]]:
        return self.readings.get(_key(symbol, exchange))

    async def depth(self, symbol: str, exchange: str) -> Optional[Dict[str, Any]]:
        """2c: a quote with the best bid / ask read now (a PAPER exit's fill); None when there is no quote source or the
        read fails (the fill then uses the judged reading's LTP, labelled so)."""
        if self.quote is None:
            return None
        try:
            found = dict(await self.quote(symbol, exchange, datetime.now(timezone.utc), depth=True))
        except Exception:  # noqa: BLE001 - no depth: the fill falls back to the LTP it was judged on
            return None
        found["at"] = datetime.now(timezone.utc).isoformat()
        return found


def reading_of(fn: Any, symbol: str, exchange: str) -> Optional[Dict[str, Any]]:
    """The record of the price `fn` returned for this symbol, when `fn` keeps one (FreshPrices); None otherwise."""
    getter = getattr(fn, "reading", None)
    return getter(symbol, exchange) if callable(getter) else None


def pass_of(fn: Any) -> str:
    """Which pass a price function belongs to: a FreshPrices says so; any other price function is the worker cycle's."""
    return str(getattr(fn, "pass_name", PASS_CYCLE))


def paper_exit_fill(direction: str, ltp: float, bid: Optional[float], ask: Optional[float], *, slippage_pct: float = 0.0,
                    slippage_saved: bool = False) -> Tuple[float, str, Optional[float]]:
    """2c: (fill price, fill source, own slippage % applied or None) of a PAPER exit of a position held `direction`
    (LONG / SHORT): a buy-back (closing a SHORT) at the ASK, a sale (closing a LONG) at the BID; the LTP only when the
    quote has no such side; then the user's own slippage only when he saved one (each side, against him)."""
    buy_back = str(direction).upper() == "SHORT"
    side = ask if buy_back else bid
    if side is not None and float(side) > 0:
        base, source = float(side), (FILL_ASK if buy_back else FILL_BID)
    else:
        base, source = float(ltp), FILL_LTP
    pct = float(slippage_pct) if slippage_saved and slippage_pct else 0.0
    if pct:
        base = base * (1 + pct / 100.0) if buy_back else base * (1 - pct / 100.0)
    return base, source, (pct if pct else None)
