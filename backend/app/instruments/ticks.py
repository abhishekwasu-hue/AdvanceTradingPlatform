"""TICK-FIX (owner order): one place that turns a broker master's tick size into RUPEES, and a sanity guard on the result.

Units, as the brokers' own files carry them (checked against the live public masters and the brokers' docs):

* **paise** (5.0 = Rs 0.05): Upstox (instrument JSON and option-contract API; NIFTY options 5.0, NIFTY FUT 10.0, BANKNIFTY
  FUT 20.0, stock options 1.0 / 5.0, USDINR 0.25), Dhan (scrip master SEM_TICK_SIZE; "the Tick Size value should be read in
  Paisa"), Angel One (OpenAPIScripMaster tick_size "5.000000"). Kotak Neo's dTickSize is read by its own rule (>= 1 is paise).
* **rupees** (0.05): Zerodha / Kite, Fyers, Shoonya, Groww; CoinDCX derives its tick from the pair's precision.

The guard (`guard_tick`): on NSE / BSE (cash NSE / BSE and F&O NFO / BFO), an option or an index future whose tick in rupees is
above Rs 1, or a tick below 0.25 paise (the smallest NSE / BSE tick, currency derivatives), is a unit error. It is refused:
the row keeps the platform's NSE / BSE tick (Rs 0.05) and the refusal is logged once per (broker, exchange, type, reason).
The row is never dropped - a contract that vanished from the master could not be found by a ticket or an exit, and exits
are never blocked (ADR-0004); Rs 0.05 is the tick the order paths already use on NSE / BSE when none is known, and a price
on the Rs 0.05 grid is also on a Rs 0.01 grid.
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

PAISE_PER_RUPEE = 100.0
DEFAULT_TICK = 0.05                       # the NSE / BSE tick the order paths use when none is known (brokers/base.py)
MAX_OPTION_TICK = 1.0                     # Rs: no NSE / BSE option or index future has a larger tick
MIN_TICK = 0.0025                         # Rs: 0.25 paise, the smallest NSE / BSE tick (currency derivatives)
GUARDED_EXCHANGES = frozenset({"NSE", "BSE", "NFO", "BFO"})
OPTION_TYPES = frozenset({"CE", "PE", "OPTIDX", "OPTSTK"})
INDEX_FUTURE_TYPES = frozenset({"FUTIDX"})
# The F&O index underlyings (app/instruments/master.py INDEX_SYMBOLS; a test keeps the two equal - not imported here, the
# master imports this module).
INDEX_UNDERLYINGS = frozenset({"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX"})

_logged: set[tuple[str, str, str, str]] = set()


def _number(raw: Any) -> float | None:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if value > 0 and value == value and value != float("inf") else None


def paise_to_rupees(raw: Any) -> float | None:
    """A master's tick in paise (5.0) -> rupees (0.05); None when the row carries no usable tick (missing, 0, text)."""
    value = _number(raw)
    return None if value is None else round(value / PAISE_PER_RUPEE, 6)


def _guarded(exchange: str, instrument_type: str, underlying: str) -> tuple[bool, bool]:
    """(any NSE / BSE row, an option or an index future)."""
    if exchange not in GUARDED_EXCHANGES:
        return False, False
    future_on_index = instrument_type in INDEX_FUTURE_TYPES or (instrument_type == "FUT" and underlying in INDEX_UNDERLYINGS)
    return True, instrument_type in OPTION_TYPES or future_on_index


def guard_tick(tick: float | None, *, broker: str, exchange: str | None, instrument_type: str | None,
               underlying: str | None = None, symbol: str | None = None) -> float:
    """The tick in rupees, sanity-checked (see the module text). A missing tick gives DEFAULT_TICK, as before."""
    if tick is None or not tick > 0:
        return DEFAULT_TICK
    exch, itype, under = (exchange or "").upper(), (instrument_type or "").upper(), (underlying or "").upper()
    nse_bse, option_or_index_future = _guarded(exch, itype, under)
    reason = ""
    if option_or_index_future and tick > MAX_OPTION_TICK:
        reason = f"above Rs {MAX_OPTION_TICK:g}"
    elif nse_bse and tick < MIN_TICK:
        reason = f"below Rs {MIN_TICK:g}"
    if not reason:
        return float(tick)
    key = (broker, exch, itype, reason)
    if key not in _logged:
        _logged.add(key)
        logger.warning("Instrument master (%s): %s %s tick %g is %s - not a tick in rupees; Rs %g used instead (first: %s; "
                       "logged once)", broker, exch, itype, tick, reason, DEFAULT_TICK, symbol or "?")
    return DEFAULT_TICK


def rupee_tick_from_paise(raw: Any, *, broker: str, exchange: str | None, instrument_type: str | None,
                          underlying: str | None = None, symbol: str | None = None) -> float:
    """A paise-unit master's tick (Upstox, Dhan, Angel One) -> rupees, guarded."""
    return guard_tick(paise_to_rupees(raw), broker=broker, exchange=exchange, instrument_type=instrument_type,
                      underlying=underlying, symbol=symbol)


def rupee_tick(raw: Any, *, broker: str, exchange: str | None, instrument_type: str | None,
               underlying: str | None = None, symbol: str | None = None) -> float:
    """A rupee-unit master's tick (Zerodha, Fyers, Shoonya, Groww, an adapter's Instrument) -> guarded."""
    return guard_tick(_number(raw), broker=broker, exchange=exchange, instrument_type=instrument_type,
                      underlying=underlying, symbol=symbol)
