import gzip
import json
import logging
import re
import time
from datetime import date, datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import httpx

from app.brokers import master_cache, upstox_analytics
from app.brokers.base import BrokerCapabilities, BrokerInterface
from app.brokers.exceptions import BrokerAPIError, BrokerAuthenticationError
from app.brokers.models import (
    BasketMargin,
    BrokerCredentials,
    BrokerHolding,
    BrokerOrderRequest,
    BrokerOrderResponse,
    BrokerOrderStatus,
    BrokerPosition,
    BrokerProfile,
    BrokerTradeEntry,
    Instrument,
    MarginInfo,
    OptionChain,
    OptionChainRow,
    Quote,
    circuit_limits,
    lot_or_none,
)
from app.brokers.timestamps import parse_broker_timestamp
from app.core import config
from app.core.enums import OrderSide
from app.core.models import OHLCVBar, candle_oi
from app.execution.order_safety import apply_market_protection
from app.instruments.master import normalise_expiry
from app.instruments.ticks import rupee_tick_from_paise

UPSTOX_INTERVAL_MAP = {
    "1min": "1minute", "30min": "30minute", "day": "day", "week": "week", "month": "month",
}

# Static, unauthenticated per-exchange instrument master published by Upstox.
INSTRUMENTS_URL_TEMPLATE = "https://assets.upstox.com/market-quote/instruments/exchange/{exchange}.json.gz"
# The derivatives "exchanges" AiAlgoDesk names (instruments/master.py) -> the Upstox file that holds them and their segment.
_DERIVATIVE_FILES: Dict[str, Tuple[str, str]] = {"NFO": ("NSE", "NSE_FO"), "BFO": ("BSE", "BSE_FO")}
# TODAY-GIFT (owner 7 Dec): Upstox's global instruments (GIFT NIFTY, world indices) are one lower-case file,
# "global.json.gz" ("GLOBAL.json.gz" is refused); GIFT NIFTY is its row "GIFT NIFTY" (key GLOBAL_INDEX|SGX NIFTY).
GLOBAL = "GLOBAL"
_MASTER_FILES: Dict[str, str] = {GLOBAL: "global"}

# The instrument master is a multi-MB file that changes at most once a day; re-downloading and
# re-parsing it on every historical-data/option-chain/place-order call would add seconds of
# needless latency per request, so each adapter instance caches it per exchange for a while.
_INSTRUMENT_CACHE_TTL_SECONDS = 6 * 3600
# Upstox order-book product codes -> platform products. "D" (delivery) covers both CNC and NRML, so it is left as is (it
# never matches a platform product - an untagged order is then not taken for this platform's exit).
_UPSTOX_PRODUCT_BACK = {"I": "MIS"}
# Upstox's place-order API takes only "I" (intraday), "D" (delivery / carry-forward: NRML for F&O, CNC for cash) and
# "MTF". AiAlgoDesk's order carries the trader's own product word (MIS / NRML / CNC); sending "NRML" as is gets "The 'product'
# is invalid" back (owner's LIVE order, 19 Nov). The margin calls below already map it the same way.
_UPSTOX_PRODUCT = {"MIS": "I", "I": "I", "NRML": "D", "CNC": "D", "D": "D", "MTF": "MTF"}


def upstox_product(product: str | None) -> str:
    """AiAlgoDesk's product word -> Upstox's code. An unknown or empty word is carry-forward ("D"), the same rule the margin
    calls use (`"I" if MIS else "D"`)."""
    return _UPSTOX_PRODUCT.get(str(product or "").strip().upper(), "D")


logger = logging.getLogger(__name__)

_IST = ZoneInfo("Asia/Kolkata")

# Index spellings other brokers (and this platform's UI) use, mapped to the trading symbol Upstox's
# instrument master gives the same index. Upstox lists indices under segment NSE_INDEX with a
# display name ("Nifty 50") that differs from Kite's tradingsymbol ("NIFTY 50").
_INDEX_ALIASES = {
    "NIFTY 50": "NIFTY", "NIFTY50": "NIFTY", "NIFTY BANK": "BANKNIFTY", "BANK NIFTY": "BANKNIFTY",
    "NIFTY FIN SERVICE": "FINNIFTY", "NIFTY FINANCIAL SERVICES": "FINNIFTY",
    "NIFTY MID SELECT": "MIDCPNIFTY", "NIFTY MIDCAP SELECT": "MIDCPNIFTY",
}


# ASCII allowlist for anything placed in an Upstox URL path: letters, digits, `_ | & . : -` and single inner spaces
# (Upstox index keys: "NSE_INDEX|Nifty 50"); no leading/trailing space and no `..` anywhere.
_SAFE_KEY = re.compile(r"[A-Za-z0-9_|&.:-]+(?: [A-Za-z0-9_|&.:-]+)*")


def safe_instrument_key(key: str) -> str:
    """An instrument key (or interval) that is safe to put in an Upstox URL path, by ASCII allowlist. Anything else -
    path, query or escape characters, fullwidth or look-alike dots and slashes, zero-width or other whitespace - is
    refused before a request is built, so a crafted symbol can never steer a GET to another endpoint with either token."""
    text = key if isinstance(key, str) else ""
    if not _SAFE_KEY.fullmatch(text) or ".." in text:
        raise BrokerAPIError(f"Refused an unsafe Upstox instrument key: {text[:40]!r}")
    return text


BSE_INDICES = frozenset({"SENSEX", "BANKEX"})


def find_instrument(instruments: List[Instrument], symbol: str) -> Optional[Instrument]:
    """The instrument a plain symbol names: exact trading symbol first, then case-insensitive,
    then an index by its display name ("NIFTY 50" -> NSE_INDEX|Nifty 50), then a known alias."""
    exact = next((i for i in instruments if i.tradingsymbol == symbol), None)
    if exact is not None:
        return exact
    wanted = " ".join(symbol.split()).upper()
    folded = next((i for i in instruments if (i.tradingsymbol or "").upper() == wanted), None)
    if folded is not None:
        return folded

    def is_index(i: Instrument) -> bool:
        return (i.instrument_type or "").upper() == "INDEX" or (i.segment or "").upper().endswith("_INDEX")

    by_name = next((i for i in instruments if is_index(i) and " ".join((i.name or "").split()).upper() == wanted), None)
    if by_name is not None:
        return by_name
    alias = _INDEX_ALIASES.get(wanted)
    if alias:
        return next((i for i in instruments if is_index(i) and (i.tradingsymbol or "").upper() == alias), None) \
            or next((i for i in instruments if (i.tradingsymbol or "").upper() == alias and i.expiry is None), None)
    return None


class UpstoxBroker(BrokerInterface):
    """Upstox API v2 adapter.

    Requires `credentials.api_key` (client_id) and `credentials.api_secret` (client_secret) for
    the OAuth2 code exchange, or an existing `credentials.access_token`. Endpoint paths follow the
    public Upstox v2 docs (https://upstox.com/developer/api-documentation/) - verify against the
    live docs before production use, since broker APIs evolve.
    """

    name = "upstox"
    history_by_date = True   # LD-10: the history API takes dates only (get_historical_data)
    native_intervals = frozenset(UPSTOX_INTERVAL_MAP)   # SCR-FIX A1: v2 API - 1minute / 30minute / day / week / month only
    BASE_URL = "https://api.upstox.com/v2"

    @property
    def capabilities(self) -> BrokerCapabilities:  # type: ignore[override]
        # G-LIVE (LIVE_UPSTOX_OPTION_STOP_LIMIT): the exchanges discontinued SL-M on index options, so option stops go
        # as stop-limit; default off = today's SL-M everywhere.
        return BrokerCapabilities(stop_market_on_options=not config.LIVE_UPSTOX_OPTION_STOP_LIMIT)

    def __init__(self, credentials: BrokerCredentials, client: Optional[httpx.AsyncClient] = None) -> None:
        if not credentials.api_key and not credentials.analytics_token and not credentials.access_token:
            # A row holding only the analytics token can still read market data, and one holding only a pasted daily
            # access token (P2a connect) can use it until it expires; the OAuth login needs the API key.
            raise BrokerAuthenticationError("Upstox adapter requires credentials.api_key (client_id)")
        self.credentials = credentials
        self._access_token = credentials.access_token
        self._client = client or httpx.AsyncClient(base_url=self.BASE_URL, timeout=15.0)
        self._instruments_cache: Dict[str, Tuple[float, List[Instrument]]] = {}
        # UI2-4a2-pre review: built without a client (the app's path, an adapter per request), the instrument master is
        # shared by the process (master_cache) instead of downloaded again for every request.
        self._shared_master = client is None
        # The optional Analytics Token (app/brokers/upstox_analytics.py): used only for GET market-data classes its last
        # probe marked `works`, only until its expiry; everything else goes with the daily login token.
        self._analytics_token = credentials.analytics_token
        self._analytics_classes = upstox_analytics.working_classes(credentials)
        self._analytics_expires_at = upstox_analytics.expires_at(credentials)
        # Set by token_lifecycle.build_adapter: re-probes the class on the stored row after a refusal.
        self.on_analytics_refusal: Optional[Callable[[str], Any]] = None

    def _headers(self, token: Optional[str] = None) -> Dict[str, str]:
        token = token or self._access_token
        if not token:
            raise BrokerAuthenticationError("Not authenticated - call authenticate() first")
        return {"Authorization": f"Bearer {token}", "Accept": "application/json"}

    def analytics_class_for(self, method: str, path: str, now: Optional[datetime] = None) -> Optional[str]:
        """The endpoint class this request may send with the analytics token, or None (use the daily token)."""
        try:
            target = self._client.build_request(method, path).url          # what goes on the wire, dot segments resolved
        except Exception:  # noqa: BLE001 - an unbuildable URL never gets the analytics token
            return None
        if target.scheme != "https" or target.host != httpx.URL(self.BASE_URL).host:
            return None                                                     # only Upstox's own API host ever sees it
        cls = upstox_analytics.classify(method, target)
        if cls is None or not self._analytics_token or cls not in self._analytics_classes:
            return None
        if self._analytics_expires_at is None or self._analytics_expires_at <= (now or datetime.now(timezone.utc)):
            return None
        return cls

    def _analytics_refused(self, cls: str) -> None:
        self._analytics_classes.discard(cls)
        logger.warning("Upstox refused the analytics token for %s; using the daily login token for it", cls)
        if self.on_analytics_refusal is not None:
            try:
                self.on_analytics_refusal(cls)
            except Exception as exc:  # noqa: BLE001 - bookkeeping must never fail the data call
                logger.warning("Upstox analytics re-probe could not be scheduled: %s", type(exc).__name__)

    async def _request(self, method: str, path: str, **kwargs) -> dict:
        cls = self.analytics_class_for(method, path)
        if cls is not None:
            response = await self._client.request(method, path, headers=self._headers(self._analytics_token), **kwargs)
            if response.status_code in (401, 403):
                self._analytics_refused(cls)
                response = await self._client.request(method, path, headers=self._headers(), **kwargs)
        else:
            response = await self._client.request(method, path, headers=self._headers(), **kwargs)
        try:
            payload = response.json()
        except ValueError as exc:
            raise BrokerAPIError(f"Non-JSON response from Upstox: {response.text[:200]}", response.status_code) from exc

        if response.status_code >= 400 or payload.get("status") == "error":
            message = payload.get("errors", [{}])[0].get("message", "Upstox API error") if "errors" in payload else "Upstox API error"
            raise BrokerAPIError(message, response.status_code, response.text)
        return payload.get("data", {})

    async def authenticate(self) -> BrokerProfile:
        if not self._access_token:
            if not (self.credentials.request_token and self.credentials.api_secret and self.credentials.redirect_uri):
                raise BrokerAuthenticationError(
                    "No access_token on file and no request_token/api_secret/redirect_uri to exchange for one"
                )
            response = await self._client.post(
                "/login/authorization/token",
                headers={"Accept": "application/json"},
                data={
                    "code": self.credentials.request_token,
                    "client_id": self.credentials.api_key,
                    "client_secret": self.credentials.api_secret,
                    "redirect_uri": self.credentials.redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
            payload = response.json()
            if response.status_code >= 400:
                raise BrokerAuthenticationError(payload.get("error_description", "Upstox login failed"))
            self._access_token = payload["access_token"]
        return await self.get_profile()

    async def get_profile(self) -> BrokerProfile:
        data = await self._request("GET", "/user/profile")
        return BrokerProfile(broker=self.name, user_id=data["user_id"], name=data.get("user_name"), email=data.get("email"))

    async def get_instruments(self, exchange: Optional[str] = None) -> List[Instrument]:
        exchange = exchange or "NSE"
        if exchange in _DERIVATIVE_FILES:
            # Upstox publishes no NFO / BFO file (403): its options and futures are the NSE_FO / BSE_FO rows of the
            # NSE / BSE file. Without this an F&O position had no price anywhere (open P&L, marks, the stop check).
            file_exchange, segment = _DERIVATIVE_FILES[exchange]
            return [i for i in await self.get_instruments(file_exchange) if (i.segment or "").upper() == segment]
        cached = self._instruments_cache.get(exchange)
        if cached is not None and (time.monotonic() - cached[0]) < _INSTRUMENT_CACHE_TTL_SECONDS:
            return cached[1]
        if self._shared_master:
            instruments = await master_cache.shared(self.name, exchange, lambda: self._download_instruments(exchange),
                                                    ttl=_INSTRUMENT_CACHE_TTL_SECONDS)
        else:
            instruments = await self._download_instruments(exchange)
        self._instruments_cache[exchange] = (time.monotonic(), instruments)
        return instruments

    async def _download_instruments(self, exchange: str) -> List[Instrument]:
        response = await self._client.get(INSTRUMENTS_URL_TEMPLATE.format(exchange=_MASTER_FILES.get(exchange, exchange)))
        if response.status_code >= 400:
            raise BrokerAPIError("Failed to fetch instrument master", response.status_code, response.text)
        raw = json.loads(gzip.decompress(response.content))
        instruments = [
            Instrument(
                instrument_token=row["instrument_key"],
                exchange=row.get("exchange", exchange),
                tradingsymbol=row.get("trading_symbol", row.get("tradingsymbol", "")),
                name=row.get("underlying_symbol") or row.get("name"),
                segment=row.get("segment"),
                instrument_type=row.get("instrument_type"),
                lot_size=lot_or_none(row.get("lot_size")),       # M68 TS1-088: none given = None, never 1
                # TICK-FIX: Upstox's file carries the tick in PAISE (5.0 = Rs 0.05) - rupees here, sanity-guarded.
                tick_size=rupee_tick_from_paise(row.get("tick_size"), broker=self.name, exchange=row.get("exchange") or exchange,
                                                instrument_type=row.get("instrument_type"), underlying=row.get("underlying_symbol"),
                                                symbol=row.get("trading_symbol")),
                # Upstox sends expiry as epoch milliseconds; the Instrument model carries ISO dates.
                expiry=(normalise_expiry(row.get("expiry")).isoformat() if normalise_expiry(row.get("expiry")) else None),
                strike=float(row["strike_price"]) if row.get("strike_price") else None,
            )
            for row in raw
        ]
        return instruments

    async def _resolve_instrument(self, symbol: str, exchange: str) -> Instrument:
        """Plain trading symbol -> the Upstox instrument (with its "NSE_EQ|INE002A01018"-style
        instrument_key) via the cached instrument master. A symbol that already looks like an
        instrument key is passed through untouched."""
        if "|" in symbol:
            safe_instrument_key(symbol)
            return Instrument(instrument_token=symbol, exchange=exchange, tradingsymbol=symbol)
        instruments = await self.get_instruments(exchange)
        match = find_instrument(instruments, symbol)
        if match is None:
            raise BrokerAPIError(f"Instrument {exchange}:{symbol} not found in Upstox instrument master")
        return match

    async def get_ltp(self, symbols: List[str]) -> Dict[str, float]:
        """`symbols` are Upstox instrument keys. Upstox keys its LTP response by
        "EXCHANGE_SEGMENT:TRADINGSYMBOL" (not by the instrument key that was asked for), so the
        result is keyed as the response keys it."""
        data = await self._request("GET", "/market-quote/ltp", params={"instrument_key": ",".join(symbols)})
        return {symbol: entry["last_price"] for symbol, entry in data.items()}

    async def get_ltp_for_symbol(self, symbol: str, exchange: str = "NSE") -> float:
        instrument = await self._resolve_instrument(symbol, exchange)
        data = await self._request(
            "GET", "/market-quote/ltp", params={"instrument_key": instrument.instrument_token}
        )
        for entry in data.values():
            if entry.get("instrument_token") == instrument.instrument_token:
                return float(entry["last_price"])
        if len(data) == 1:
            return float(next(iter(data.values()))["last_price"])
        raise BrokerAPIError(f"No LTP returned for {exchange}:{symbol}")

    async def get_quote_for_symbol(self, symbol: str, exchange: str = "NSE") -> Optional[Quote]:
        """Full quote for one symbol, with Upstox's `last_trade_time`/`timestamp` parsed into
        Quote.timestamp so the staleness gate (Phase G1) can judge it."""
        instrument = await self._resolve_instrument(symbol, exchange)
        data = await self._request("GET", "/market-quote/quotes", params={"instrument_key": instrument.instrument_token})
        entry = next((e for e in data.values() if e.get("instrument_token") == instrument.instrument_token), None)
        if entry is None and len(data) == 1:
            entry = next(iter(data.values()))
        if entry is None:
            raise BrokerAPIError(f"No quote returned for {exchange}:{symbol}")
        ts = parse_broker_timestamp(entry.get("last_trade_time") or entry.get("timestamp"))
        return Quote(symbol=symbol, ltp=float(entry.get("last_price", 0.0)), volume=entry.get("volume", 0.0) or 0.0,
                     oi=entry.get("oi"), timestamp=ts, **circuit_limits(entry))

    async def disconnect(self) -> None:
        """`DELETE /logout` invalidates the access token at Upstox; the local copy is dropped
        whether or not the broker call succeeded (a token we no longer hold cannot be used)."""
        try:
            if self._access_token:
                await self._request("DELETE", "/logout")
        finally:
            self._access_token = None

    async def get_intraday_candles(self, symbol: str, exchange: str, interval: str) -> List[OHLCVBar]:
        """Upstox serves the current trading day only from its separate intraday endpoint - the
        historical endpoint (get_historical_data) returns nothing for today. Only 1minute and
        30minute intervals exist there; everything else is resampled up by the market-data
        service from 1-minute bars."""
        upstox_interval = UPSTOX_INTERVAL_MAP.get(interval, interval)
        instrument = await self._resolve_instrument(symbol, exchange)
        data = await self._request(
            "GET", f"/historical-candle/intraday/{safe_instrument_key(instrument.instrument_token)}/{safe_instrument_key(upstox_interval)}"
        )
        bars = [
            OHLCVBar(timestamp=c[0], open=c[1], high=c[2], low=c[3], close=c[4], volume=c[5] if len(c) > 5 else 0.0, oi=candle_oi(c))
            for c in data.get("candles", [])
        ]
        # Upstox returns newest-first; every consumer here expects ascending time.
        return sorted(bars, key=lambda b: b.timestamp)

    async def get_quote(self, symbols: List[str]) -> Dict[str, Quote]:
        data = await self._request("GET", "/market-quote/quotes", params={"instrument_key": ",".join(symbols)})
        quotes: Dict[str, Quote] = {}
        for symbol, entry in data.items():
            ohlc = entry.get("ohlc", {})
            depth = entry.get("depth", {})
            best_buy = (depth.get("buy") or [{}])[0]
            best_sell = (depth.get("sell") or [{}])[0]
            quotes[symbol] = Quote(
                symbol=symbol,
                ltp=entry.get("last_price", 0.0),
                open=ohlc.get("open", 0.0), high=ohlc.get("high", 0.0),
                low=ohlc.get("low", 0.0), close=ohlc.get("close", 0.0),
                volume=entry.get("volume", 0.0), oi=entry.get("oi"),
                bid=best_buy.get("price"), ask=best_sell.get("price"),
                bid_qty=best_buy.get("quantity"), ask_qty=best_sell.get("quantity"),
                prev_close=_prev_close(entry),
                **circuit_limits(entry),        # M94 PR-3: Upstox `upper_circuit_limit` / `lower_circuit_limit`
            )
        return quotes

    multi_quote = True
    quote_batch_max = 500           # M90 B4: instruments one multi-quote call serves (the route sends one call per this many)
    # M94 PR-3: the v2 Full Market Quote documents `upper_circuit_limit` / `lower_circuit_limit` per instrument
    price_bands = True

    async def get_quotes_batch(self, items):
        """UI2-4a2-pre: one `/market-quote/quotes` call for the whole list (Upstox serves up to 500 instrument keys per
        call). Upstox keys its answer by "EXCHANGE_SEGMENT:TRADINGSYMBOL", so each entry is matched back by its
        `instrument_token`. A symbol the instrument master does not know is left out (the others still load)."""
        by_key: Dict[str, List[Tuple[str, str]]] = {}      # two pairs may name one instrument: each gets the quote
        for exchange, symbol in items:
            try:
                instrument = await self._resolve_instrument(symbol, exchange)
            except BrokerAPIError:
                continue
            by_key.setdefault(instrument.instrument_token, []).append((exchange, symbol))
        if not by_key:
            return {}
        data = await self._request("GET", "/market-quote/quotes", params={"instrument_key": ",".join(by_key)})
        out: Dict[Tuple[str, str], Quote] = {}
        for entry in data.values():
            if entry.get("last_price") is None:
                continue
            ohlc = entry.get("ohlc") or {}
            for pair in by_key.get(entry.get("instrument_token")) or []:
                out[pair] = Quote(symbol=pair[1], ltp=float(entry["last_price"]), open=float(ohlc.get("open") or 0),
                                  high=float(ohlc.get("high") or 0), low=float(ohlc.get("low") or 0), close=float(ohlc.get("close") or 0),
                                  volume=float(entry.get("volume") or 0), oi=entry.get("oi"), prev_close=_prev_close(entry),
                                  timestamp=parse_broker_timestamp(entry.get("last_trade_time") or entry.get("timestamp")),
                                  **circuit_limits(entry))
        return out

    async def get_historical_data(
        self, symbol: str, exchange: str, interval: str, from_date: datetime, to_date: datetime
    ) -> List[OHLCVBar]:
        upstox_interval = UPSTOX_INTERVAL_MAP.get(interval, interval)
        instruments = await self.get_instruments(exchange)
        match = find_instrument(instruments, symbol)
        if match is None:
            raise BrokerAPIError(f"Instrument {exchange}:{symbol} not found in Upstox instrument master")

        data = await self._request(
            "GET",
            f"/historical-candle/{safe_instrument_key(match.instrument_token)}/{safe_instrument_key(upstox_interval)}/"
            f"{to_date.strftime('%Y-%m-%d')}/{from_date.strftime('%Y-%m-%d')}",
        )
        return [
            OHLCVBar(timestamp=c[0], open=c[1], high=c[2], low=c[3], close=c[4], volume=c[5] if len(c) > 5 else 0.0, oi=candle_oi(c))
            for c in data.get("candles", [])
        ]

    async def _nearest_option_expiry(
        self, instruments: List[Instrument], underlying: str, underlying_match: Optional[Instrument], instrument_key: str,
    ) -> date:
        """The nearest option expiry on or after today (IST) for this underlying: from the cached
        instrument master's CE/PE rows, else from Upstox's /option/contract listing."""
        today = datetime.now(_IST).date()
        names = {" ".join(underlying.split()).upper()}
        if underlying_match is not None:
            names.add((underlying_match.tradingsymbol or "").upper())
        alias = _INDEX_ALIASES.get(" ".join(underlying.split()).upper())
        if alias:
            names.add(alias)
        expiries = sorted({
            d for i in instruments
            if (i.instrument_type or "").upper() in ("CE", "PE") and (i.name or "").upper() in names
            and (d := normalise_expiry(i.expiry)) is not None and d >= today
        })
        if not expiries:
            contracts = await self._request("GET", "/option/contract", params={"instrument_key": instrument_key})
            expiries = sorted({d for c in (contracts or []) if (d := normalise_expiry(c.get("expiry"))) is not None and d >= today})
        if not expiries:
            raise BrokerAPIError(f"No upcoming option expiry for {underlying} in the Upstox instrument master")
        return expiries[0]

    async def get_option_chain(self, underlying: str, expiry: Optional[date] = None) -> OptionChain:
        # TM 9.4 / TM-32: SENSEX and BANKEX are BSE indices (their index row is in the BSE master, not NSE's).
        instruments = await self.get_instruments("BSE" if " ".join(underlying.split()).upper() in BSE_INDICES else "NSE")
        underlying_match = find_instrument(instruments, underlying)
        instrument_key = underlying_match.instrument_token if underlying_match else underlying

        if expiry is None:
            # Upstox's /option/chain refuses a call without expiry_date; default to the nearest one.
            expiry = await self._nearest_option_expiry(instruments, underlying, underlying_match, instrument_key)
        params = {"instrument_key": instrument_key, "expiry_date": expiry.isoformat()}
        data = await self._request("GET", "/option/chain", params=params)

        rows = []
        for entry in data:
            call = entry.get("call_options", {}).get("market_data", {}) or {}
            put = entry.get("put_options", {}).get("market_data", {}) or {}
            call_greeks = entry.get("call_options", {}).get("option_greeks", {}) or {}
            put_greeks = entry.get("put_options", {}).get("option_greeks", {}) or {}
            rows.append(
                OptionChainRow(
                    strike=entry["strike_price"],
                    call_oi=call.get("oi"), call_ltp=call.get("ltp"), call_volume=call.get("volume"),
                    call_change_oi=(call.get("oi") - call.get("prev_oi")) if call.get("oi") is not None and call.get("prev_oi") is not None else None,
                    call_bid=call.get("bid_price"), call_ask=call.get("ask_price"),
                    call_iv=call_greeks.get("iv"), call_delta=call_greeks.get("delta"),
                    call_gamma=call_greeks.get("gamma"), call_theta=call_greeks.get("theta"), call_vega=call_greeks.get("vega"),
                    put_oi=put.get("oi"), put_ltp=put.get("ltp"), put_volume=put.get("volume"),
                    put_change_oi=(put.get("oi") - put.get("prev_oi")) if put.get("oi") is not None and put.get("prev_oi") is not None else None,
                    put_bid=put.get("bid_price"), put_ask=put.get("ask_price"),
                    put_iv=put_greeks.get("iv"), put_delta=put_greeks.get("delta"),
                    put_gamma=put_greeks.get("gamma"), put_theta=put_greeks.get("theta"), put_vega=put_greeks.get("vega"),
                )
            )
        return OptionChain(
            underlying=underlying,
            expiry=expiry.isoformat() if expiry else (data[0].get("expiry", "") if data else ""),
            underlying_ltp=next((e.get("underlying_spot_price") for e in data if e.get("underlying_spot_price")), None),
            rows=sorted(rows, key=lambda r: r.strike),
        )

    async def get_option_chain_raw(self, underlying: str, expiry: date) -> list[dict]:
        """SRV2 (owner 18 Nov): Upstox's own /option/chain rows for one expiry, unchanged (strike_price, underlying_spot_price,
        call_options / put_options with instrument_key, market_data, option_greeks) - the shape the 15M SRv2 bot's copied
        code reads (it picks its strikes from them). The same request as get_option_chain; a read only."""
        instruments = await self.get_instruments("BSE" if " ".join(underlying.split()).upper() in BSE_INDICES else "NSE")
        underlying_match = find_instrument(instruments, underlying)
        instrument_key = underlying_match.instrument_token if underlying_match else underlying
        data = await self._request("GET", "/option/chain", params={"instrument_key": instrument_key, "expiry_date": expiry.isoformat()})
        return list(data or [])

    async def get_ltp_by_key(self, instrument_keys: list[str]) -> dict[str, float]:
        """SRV2: last prices keyed by the Upstox instrument key that was asked for (each response entry carries its
        `instrument_token`); a key without a price is left out, never 0. A read only."""
        if not instrument_keys:
            return {}
        data = await self._request("GET", "/market-quote/ltp", params={"instrument_key": ",".join(instrument_keys)})
        out: dict[str, float] = {}
        for entry in (data or {}).values():
            token, price = entry.get("instrument_token"), entry.get("last_price")
            if token and price is not None:
                out[token] = float(price)
        return out

    async def place_order(self, order: BrokerOrderRequest) -> BrokerOrderResponse:
        # BrokerOrderRequest.symbol is a plain trading symbol (the same contract every other
        # adapter uses) - Upstox's own API needs its "instrument_key" format instead
        # (e.g. "NSE_EQ|INE002A01018"), so resolve it here rather than making every caller know
        # Upstox-specific identifiers.
        instruments = await self.get_instruments(order.exchange)
        match = find_instrument(instruments, order.symbol)
        if match is None:
            raise BrokerAPIError(f"Instrument {order.exchange}:{order.symbol} not found in Upstox instrument master")

        data = await self._request(
            "POST",
            "/order/place",
            json=apply_market_protection({
                "instrument_token": match.instrument_token,
                "transaction_type": order.transaction_type.value,
                "order_type": order.order_type,
                "quantity": order.quantity,
                "product": upstox_product(order.product),
                "price": order.price or 0,
                "trigger_price": order.trigger_price or 0,
                "validity": order.validity,
                "disclosed_quantity": 0,
                "is_amo": False,
                "tag": order.tag or "",
            }, config.ORDER_MARKET_PROTECTION_PCT, auto=config.LIVE_MARKET_PROTECTION),
        )
        return BrokerOrderResponse(order_id=data["order_id"], status="OPEN", raw=data)

    async def modify_order(
        self, order_id: str, quantity: Optional[float] = None, price: Optional[float] = None,
        trigger_price: Optional[float] = None, order_type: Optional[str] = None,
    ) -> BrokerOrderResponse:
        payload = {"order_id": order_id}
        payload.update({k: v for k, v in {
            "quantity": quantity, "price": price, "trigger_price": trigger_price, "order_type": order_type,
        }.items() if v is not None})
        data = await self._request("PUT", "/order/modify", json=payload)
        return BrokerOrderResponse(order_id=data["order_id"], status="MODIFIED", raw=data)

    async def cancel_order(self, order_id: str) -> BrokerOrderResponse:
        data = await self._request("DELETE", "/order/cancel", params={"order_id": order_id})
        return BrokerOrderResponse(order_id=data["order_id"], status="CANCELLED", raw=data)

    async def get_order_book(self) -> List[BrokerOrderStatus]:
        data = await self._request("GET", "/order/retrieve-all")
        return [
            BrokerOrderStatus(
                order_id=o["order_id"], symbol=o["trading_symbol"],
                transaction_type=OrderSide(o["transaction_type"]), quantity=o["quantity"],
                filled_quantity=o.get("filled_quantity", 0), order_type=o["order_type"], status=o["status"],
                price=o.get("price"), average_price=o.get("average_price"),
                placed_at=parse_broker_timestamp(o.get("order_timestamp")),   # Upstox: naive IST wall time
                tag=o.get("tag") or None, product=_UPSTOX_PRODUCT_BACK.get(str(o.get("product") or ""), o.get("product") or None),
                exchange=o.get("exchange") or None,
            )
            for o in data
        ]

    async def get_trade_book(self) -> List[BrokerTradeEntry]:
        data = await self._request("GET", "/order/trades/get-trades-for-day")
        return [
            BrokerTradeEntry(
                trade_id=t["trade_id"], order_id=t["order_id"], symbol=t["trading_symbol"],
                transaction_type=OrderSide(t["transaction_type"]), quantity=t["quantity"],
                price=t["average_price"], timestamp=t.get("order_timestamp"),
            )
            for t in data
        ]

    async def get_positions(self) -> List[BrokerPosition]:
        data = await self._request("GET", "/portfolio/short-term-positions")
        return [
            BrokerPosition(
                symbol=p["trading_symbol"], exchange=p["exchange"], product=p["product"],
                quantity=p["quantity"], average_price=p["average_price"], ltp=p["last_price"], pnl=p["pnl"],
            )
            for p in data
        ]

    async def get_holdings(self) -> List[BrokerHolding]:
        data = await self._request("GET", "/portfolio/long-term-holdings")
        return [
            BrokerHolding(
                symbol=h["trading_symbol"], exchange=h["exchange"],
                quantity=h["quantity"], average_price=h["average_price"], ltp=h["last_price"], pnl=h["pnl"],
            )
            for h in data
        ]

    async def get_order_margin(self, order: BrokerOrderRequest) -> Optional[float]:
        """Upstox margin calculator (`POST /charges/margin`): the total margin for the given
        legs. Parsed defensively - the response has carried `required_margin`, `final_margin` and
        per-instrument `total_margin` across versions."""
        instrument = await self._resolve_instrument(order.symbol, order.exchange)
        payload = {"instruments": [{
            "instrument_key": instrument.instrument_token, "quantity": int(order.quantity),
            "transaction_type": order.transaction_type.value, "product": upstox_product(order.product),
        }]}
        try:
            data = await self._request("POST", "/charges/margin", json=payload)
        except Exception as exc:  # noqa: BLE001 - unknown margin is reported as None, never raised
            logger.warning("Upstox margin calculator failed for %s: %s", order.symbol, exc)
            return None
        for key in ("required_margin", "final_margin"):
            if isinstance(data.get(key), (int, float)):
                return float(data[key])
        legs = data.get("margins") or []
        total = sum(float(leg.get("total_margin") or 0) for leg in legs if isinstance(leg, dict))
        return total or None

    async def get_basket_margin(self, orders: List[BrokerOrderRequest]) -> Optional[BasketMargin]:
        """Part 7 / TM-10: the same margin calculator (`POST /charges/margin`) for every leg in one request: Upstox
        answers `final_margin` (the basket, with the hedge benefit) and `required_margin` (the legs on their own).
        None when it gives no number."""
        instruments = []
        for order in orders:
            instrument = await self._resolve_instrument(order.symbol, order.exchange)
            instruments.append({"instrument_key": instrument.instrument_token, "quantity": int(order.quantity),
                                "transaction_type": order.transaction_type.value, "product": upstox_product(order.product)})
        data = await self._request("POST", "/charges/margin", json={"instruments": instruments})
        final = data.get("final_margin") if isinstance(data, dict) else None
        required = data.get("required_margin") if isinstance(data, dict) else None
        if isinstance(final, (int, float)):
            return BasketMargin(required=float(final), without_hedge=float(required) if isinstance(required, (int, float)) else None)
        if isinstance(required, (int, float)):
            return BasketMargin(required=float(required))
        return None

    async def get_margins(self) -> MarginInfo:
        data = await self._request("GET", "/user/get-funds-and-margin")
        equity = data.get("equity", {})
        return MarginInfo(
            available_cash=equity.get("available_margin", 0.0),
            used_margin=equity.get("used_margin", 0.0),
            available_margin=equity.get("available_margin", 0.0),
            total_margin=equity.get("total_margin"),
        )


def _prev_close(entry: dict) -> Optional[float]:
    """The previous session's close from an Upstox full quote: `last_price - net_change` (Upstox documents net_change as
    the change from the previous close); None when either is missing."""
    try:
        value = float(entry["last_price"]) - float(entry["net_change"])
    except (KeyError, TypeError, ValueError):
        return None
    return value if value > 0 else None
