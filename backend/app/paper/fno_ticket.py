"""FNO-1 (owner order ATP_SESSION_FNO_WORKSPACE.md, sections 3 and 6): the ONE order ticket for an option contract the
user picked himself on the chain. M96-Q1 (changed, owner): PAPER or LIVE on this same code path - PAPER by default; LIVE
only where the owner's switches allow it (see "LIVE" below).

The ticket is the user's own manual order: side, quantity in LOTS (units = lots x the instrument master's lot size),
Market / Limit / SL / SL-M, MIS / NRML, and a stop-loss for the position. Every number the confirm step shows comes from
here, before anything is placed:

* **the contract** - from the instrument master (trading symbol, lot size, tick size); a contract the master does not
  hold is not traded (the master syncs daily);
* **the price** - the live price on the user's own broker session (`price_lookup_for_user`, never a teammate's); a
  preview without one uses the price the chain showed, labelled so. PAPER fills at once only what the price reaches
  now: a market order at the live price, a limit order that is marketable, an SL / SL-M order whose trigger the price
  has passed. TM-2: with "wait for my price" (`rest_if_waiting`) a limit / stop order the price has not reached RESTS
  in the resting book (app/execution/resting_book.py) and the one trigger engine places it - through this same `place`,
  every check again - when the price reaches it; without it, such an order is refused with plain words, as before;
* **the margin** - the Options Builder's labelled estimate (`options_builder.metrics.margin_estimate`): a bought option
  needs its premium; a sold one needs the broker's SPAN margin, which PAPER does not have (said so, never invented);
* **the max loss** - a bought option: the premium (or down to its stop); a sold option: up to its stop, which is
  required (without one the loss has no limit);
* **the risk checks** - the same ones every entry passes (kill switches, platform controls, the PAPER pause, the daily
  loss lockout and entries-per-day limit, approval-only mode, experience gates, the F&O ban, the Risk Guardian, the
  risk engine's size within the risk per trade), in plain words. The order pipeline runs them again when it places.

M96 Q2: an optional TARGET of the user's own (empty by default, never a platform value) is checked only as a price on
the profitable side of the entry, named in the confirm step, and armed after the fill as a TARGET exit through the
resting-exit route's own function (`resting_book.arm_exit`); a waiting order carries it and arms it when it fills.

FNO-3: the same ticket takes a FUTURE (`right` "FUT", no strike): the contract is the instrument master's future (lot
and tick size), a future needs a stop-loss on both sides (its loss has no limit without one), and its margin is the
broker's SPAN margin, which PAPER does not have (said so, with the contract value; never invented).

Placing sends ONE PAPER order through the ordinary pipeline (`execute_signal_for_user`, mode PAPER, the order state
machine and trail) with the asked lots as the ceiling; TM-1: the fill goes through the PaperExecutionAdapter
(`app/execution/paper_adapter.py`), the same BrokerInterface a LIVE order uses. `phase0_lock.assert_paper` is asserted right before it. A PAPER
order never reaches a broker's order API, the AI never calls this (ADR-0006), and nothing here touches an exit
(ADR-0004): exits go through `POST /api/positions/{id}/exit-now` (PAPER) and the F&O exit actions.

LIVE (M96-Q1): the user picks LIVE on the ticket (never pre-selected). The same checks, preview and confirm run with mode
LIVE (`entry_refusals` adds the plan / LIVE grant, the SEBI algo id and the broker-uncertain checks), and:
* the owner's switches decide first - `live_owner.org_live_open` (`live_trading` on and granted to the organisation, the
  Phase 0 lock off), read fresh; otherwise "Live trading is switched off by the admin." and nothing is sent. At Place,
  `phase0_lock.assert_paper` is asserted as before (it raises for LIVE while the lock holds);
* the order goes through the same pipeline (`execute_signal_for_user`, mode LIVE) to HIS OWN broker session (one
  signed-in credential of his, never a teammate's) wrapped in the order chokepoint `RateLimitedBroker` (an ENTRY is
  refused there too under the lock), with the ticket's idempotency key and the order record / trail of every order;
* a LIVE order from the ticket is a Market or a Limit order (owner 24 Nov): a Limit goes to his broker at HIS price and
  only when it can fill now (it fills there or better; unfilled in the router's poll window it is cancelled at the
  broker, P0.5 / T1); SL / SL-M are not sent, and a waiting LIVE order is not kept in AiAlgoDesk. All said in plain words;
* exits of a LIVE position go through the existing exit paths at the account that holds it (never blocked, ADR-0004).
"""
from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import AssetClass, SignalDirection, SignalGrade
from app.core.models import RiskConfig, Signal
from app.db.models import InstrumentRecord, Tenant, TradeRecord, User
from app.execution import order_defaults
from app.execution.approval import ORIGIN_AUTOMATIC
from app.instruments import master
from app.instruments.models import ContractSpec
from app.market_data.calendar import to_ist

if TYPE_CHECKING:
    from app.execution.resting_book import Trigger

logger = logging.getLogger(__name__)
PriceLookup = Callable[..., Awaitable[float]]

MODE = "PAPER"                 # the default mode (trigger plans and waiting orders send PAPER only; LIVE-2: the basket and
                               # Reverse send LIVE only when the user picks it, through `live_route`)
LIVE = "LIVE"
MODES = (MODE, LIVE)
STRATEGY_ID = "manual_fno"
SIDES = ("BUY", "SELL")
RIGHTS = ("CE", "PE")
FUTURE = "FUT"
ORDER_TYPES = ("MARKET", "LIMIT", "SL", "SL-M")
PRODUCTS = ("MIS", "NRML")
# M68 PR-4 (TS1-046): no AiAlgoDesk ceiling on the lots - an order above the exchange's freeze quantity is split (TS1-087).
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
PRACTICE = "Practice mode (PAPER): no real order is sent and no money moves."
# M96-Q1 (changed, owner): the LIVE path of the ticket, on the same code path as PAPER. The owner's switches decide.
LIVE_TEXT = "LIVE: a real order goes to your own broker and real money moves."
LIVE_OFF = "Live trading is switched off by the admin."
LIVE_NO_BROKER = "Sign in to your own broker (Settings > Broker) to place a LIVE order."
LIVE_MANY_BROKERS = "More than one of your brokers is signed in: a LIVE order from the ticket needs exactly one signed in."
LIVE_MARKET_ONLY = "A LIVE order from the ticket is a Market or a Limit order: SL and SL-M are not sent to the broker from here yet."
LIVE_TYPES = ("MARKET", "LIMIT")
LIVE_NO_WAIT = "A LIVE order cannot wait for its price in AiAlgoDesk: send it as a Market order, or a Limit the price has reached."
LIVE_NO_REF = "A LIVE order needs the ticket's reference (refresh the page and try again)."
# TM-1: the ticket's PAPER order fills through the PaperExecutionAdapter (a BrokerInterface), the first path moved onto it;
# parity with the direct PaperBroker fill is tests/test_tm1_paper_adapter.py.
PAPER_EXECUTION = "adapter"


@dataclass
class OrderAsk:
    underlying: str
    expiry: date
    strike: Optional[float]          # None for a future
    right: str                       # CE | PE | FUT
    side: str                        # BUY | SELL
    lots: int
    # M68 PR-1 (TS1-001): no pre-chosen order type or product - the ticket's own value, else his Trade settings
    # (resolve_ask); Not set = the ticket asks at that field ("Choose ...", `missing`), nothing is placed.
    order_type: str | None = None  # MARKET | LIMIT | SL | SL-M
    product: str | None = None     # MIS (intraday) | NRML (carry forward)
    price: Optional[float] = None    # LIMIT and SL: the limit price
    trigger_price: Optional[float] = None   # SL and SL-M
    stop_loss: Optional[float] = None       # the position's stop (premium); DEF-0 D7: the trader's choice on every side
    # M96 Q2: the user's own optional target (premium). Never a platform value: empty = no target. Armed after the fill as a
    # TARGET exit through the resting-exit route (resting_book.arm_exit); no R:R or other check reads it.
    target: float | None = None
    chain_ltp: Optional[float] = None       # what the chain showed: a preview's price when no live price can be read
    client_ref: Optional[str] = None        # the ticket's own id: a second tap on Place never places twice
    rest_if_waiting: bool = False           # TM-2: a limit / stop the price has not reached waits for it (needs client_ref)
    trigger_mode: str | None = None      # TT-7: TOUCH (any print) or CLOSE (a closed candle); M68 TS1-015: his own
    timeframe_minutes: Optional[int] = None
    # M76 MP-5: the check-card types shown when he pressed Place (journaled on the fill; never read by any check) and
    # that moment (a waiting order keeps it in its payload, so a later fill records the time he pressed Place).
    accepted_warnings: tuple[str, ...] = ()
    accepted_at: str | None = None
    # M96-Q1 (changed): PAPER (the default; nothing pre-selects LIVE) or LIVE - the user's own choice on the ticket.
    mode: str = MODE


@dataclass
class Contract:
    underlying: str
    tradingsymbol: str
    exchange: str
    instrument_key: str
    expiry: date
    strike: Optional[float]          # None for a future
    right: str                       # CE | PE | FUT
    lot_size: int
    tick_size: float

    @property
    def is_future(self) -> bool:
        return self.right == FUTURE

    @property
    def label(self) -> str:
        return contract_label(self.underlying, self.expiry, self.strike, self.right)

    def as_dict(self) -> Dict[str, Any]:
        return {"underlying": self.underlying, "tradingsymbol": self.tradingsymbol, "exchange": self.exchange,
                "instrument_key": self.instrument_key, "expiry": self.expiry.isoformat(), "strike": self.strike,
                "right": self.right, "lot_size": self.lot_size, "tick_size": self.tick_size, "label": self.label,
                "freeze_quantity": None}


def contract_label(underlying: str, expiry: date, strike: Optional[float], right: str) -> str:
    """The contract as traders write it: "NIFTY 28 OCT 22800 CE", a future "NIFTY 28 OCT FUT"."""
    if right.upper() == FUTURE or strike is None:
        return f"{underlying} {expiry.day:02d} {MONTHS[expiry.month - 1]} FUT"
    k = int(strike) if float(strike).is_integer() else round(float(strike), 2)
    return f"{underlying} {expiry.day:02d} {MONTHS[expiry.month - 1]} {k} {right}"


class ContractNotFound(LookupError):
    """The instrument master holds no such contract (not synced yet, or no such strike / expiry)."""


async def find_contract(session: AsyncSession, underlying: str, expiry: date, strike: Optional[float], right: str) -> Contract:
    """The contract from the instrument master: Upstox's master first (AiAlgoDesk's own data connection), else any broker's."""
    name = master.underlying_of(underlying)
    if right.upper() == FUTURE:
        from app.option_chain.futures_chain import find_future
        fut = await find_future(session, name, expiry)
        if fut is None:
            retry, why = await _refresh(contract_label(name, expiry, None, FUTURE))
            fut = await find_future(session, name, expiry) if retry else None
            if fut is None:
                raise ContractNotFound(why)
        return Contract(underlying=name, tradingsymbol=fut.tradingsymbol, exchange=fut.exchange, instrument_key=fut.instrument_key,
                        expiry=fut.expiry, strike=None, right=FUTURE, lot_size=fut.lot_size, tick_size=fut.tick_size)
    if strike is None:
        raise ContractNotFound("An option needs a strike.")
    row = await _option_row(session, name, expiry, strike, right)
    if row is None or row.expiry is None:
        retry, why = await _refresh(contract_label(name, expiry, strike, right))
        row = await _option_row(session, name, expiry, strike, right) if retry else None   # owner 11 Dec: looked up again
        if row is None or row.expiry is None:
            raise ContractNotFound(why)
    return Contract(underlying=name, tradingsymbol=row.tradingsymbol, exchange=row.exchange or master.derivatives_exchange(name),
                    instrument_key=row.instrument_key, expiry=row.expiry, strike=float(row.strike or strike), right=right.upper(),
                    lot_size=int(row.lot_size or 1), tick_size=float(row.tick_size or 0.05))


async def _option_row(session: AsyncSession, name: str, expiry: date, strike: float, right: str) -> Any:
    row = await master.find_option(session, name, expiry, strike, right)
    if row is None:
        row = await session.scalar(select(InstrumentRecord).where(
            InstrumentRecord.underlying == name, InstrumentRecord.instrument_type == right.upper(), InstrumentRecord.expiry == expiry,
            func.abs(InstrumentRecord.strike - strike) < 1e-6,
        ).order_by(InstrumentRecord.broker).limit(1))
    return row


async def _refresh(label: str) -> tuple[bool, str]:
    """Owner 11 Dec ("those foolish messages ... confuse"): a contract the chain shows but our master lacks no longer
    answers "being refreshed now - try again in about a minute". The refresh runs and is waited for (bounded), and the
    caller looks the contract up once more. Returns (look up again, the user's line if it is still missing)."""
    from app.core.config import INSTRUMENT_SYNC_EXCHANGES
    from app.db.session import _session_factory
    from app.instruments import master_sync
    try:
        result = await master_sync.refresh_and_wait(_session_factory, INSTRUMENT_SYNC_EXCHANGES or ["NSE"])
    except Exception:  # noqa: BLE001 - the refusal is still honest without the refresh
        logger.exception("On-demand instrument master refresh not started")
        return False, f"{label}: the contract list could not be refreshed just now."
    return True, master_sync.missing_text(label, result)


async def _missing(label: str) -> str:
    """P1 (27 Oct): the contract is not in our master (the chain, live from the broker, may already show it). One refresh
    of the master starts in the background (rate-limited across processes); the text says what is actually happening."""
    from app.core.config import INSTRUMENT_SYNC_EXCHANGES
    from app.db.session import _session_factory
    from app.instruments import master_sync
    try:
        why = await master_sync.refresh_on_demand(_session_factory, INSTRUMENT_SYNC_EXCHANGES or ["NSE"])
    except Exception:  # noqa: BLE001 - the refusal is still honest without the refresh
        logger.exception("On-demand instrument master refresh not started")
        why = "The contract list could not be refreshed just now."
    return f"{label} is not in AiAlgoDesk's contract list yet. {why}"


# --- pure parts (tested directly) ---------------------------------------------------------------------------------------

def on_tick(value: float, tick: float) -> bool:
    return tick > 0 and abs(value / tick - round(value / tick)) < 1e-6


def paper_fill(order_type: str, side: str, ltp: float, price: Optional[float], trigger: Optional[float]) -> Tuple[Optional[float], str]:
    """Where a PAPER order fills now at the live price `ltp`, or (None, why not). PAPER keeps no resting order."""
    buy = side == "BUY"
    if order_type == "MARKET":
        return ltp, f"Fills at the live price {ltp:,.2f}"
    if order_type == "LIMIT":
        assert price is not None
        if (buy and ltp <= price) or (not buy and ltp >= price):
            return ltp, f"Your limit {price:,.2f} is reached now: fills at {ltp:,.2f}"
        return None, (f"The price ({ltp:,.2f}) has not reached your limit {price:,.2f}. Practice mode fills an order only when "
                      "the price reaches it now; it does not keep a waiting order yet.")
    assert trigger is not None
    triggered = (buy and ltp >= trigger) or (not buy and ltp <= trigger)
    if not triggered:
        return None, (f"The price ({ltp:,.2f}) has not reached your trigger {trigger:,.2f}. Practice mode does not keep a waiting "
                      "stop order yet.")
    if order_type == "SL":
        assert price is not None
        if (buy and ltp > price) or (not buy and ltp < price):
            return None, f"Triggered, but the price ({ltp:,.2f}) is past your limit {price:,.2f}: it would not fill now."
        return ltp, f"Triggered at {trigger:,.2f}: fills at {ltp:,.2f}"
    return ltp, f"Triggered at {trigger:,.2f}: fills at {ltp:,.2f}"


def ask_errors(ask: OrderAsk, tick: float, *, stop_required: bool = False) -> List[str]:
    """What is wrong with the ticket itself, in plain words. `stop_required` (DEF-0 D7): the trader's own setting "A sold
    option or a future needs a stop-loss" - off by default, then a stop is his choice."""
    errors: List[str] = []
    if ask.side not in SIDES:
        errors.append("Choose Buy or Sell")
    if ask.order_type not in ORDER_TYPES:
        errors.append("Choose Market, Limit, SL or SL-M")
    if ask.product not in PRODUCTS:
        errors.append("Choose MIS (intraday) or NRML (carry forward)")
    if int(ask.lots) < 1:
        errors.append("Lots must be 1 or more")
    if ask.order_type in ("LIMIT", "SL") and not ask.price:
        errors.append("Enter the limit price")
    if ask.order_type in ("SL", "SL-M") and not ask.trigger_price:
        errors.append("Enter the trigger price")
    for name, value in (("Limit price", ask.price), ("Trigger price", ask.trigger_price), ("Stop-loss", ask.stop_loss),
                        ("Target", ask.target)):
        if value is not None and not on_tick(float(value), tick):
            errors.append(f"{name} {value:g} is not a multiple of the tick size {tick:g}")
    if ask.order_type == "SL" and ask.price and ask.trigger_price:
        if ask.side == "BUY" and ask.price < ask.trigger_price:
            errors.append("For a buy SL order the limit price must be at or above the trigger")
        if ask.side == "SELL" and ask.price > ask.trigger_price:
            errors.append("For a sell SL order the limit price must be at or below the trigger")
    if stop_required and ask.right == FUTURE and ask.stop_loss is None:
        errors.append("Your setting asks for a stop-loss on a future: add one, or change the setting in My limits")
    elif stop_required and ask.side == "SELL" and ask.stop_loss is None:
        errors.append("Your setting asks for a stop-loss on a sold option: add one, or change the setting in My limits")
    return errors


def stop_errors(side: str, fill: float, stop: Optional[float], what: str = "option") -> List[str]:
    if stop is None:
        return []
    if side == "BUY" and not stop < fill:
        return [f"The stop-loss ({stop:,.2f}) must be below the price ({fill:,.2f}) for a bought {what}"]
    if side == "SELL" and not stop > fill:
        return [f"The stop-loss ({stop:,.2f}) must be above the price ({fill:,.2f}) for a sold {what}"]
    return []


def target_errors(side: str, fill: float, target: float | None, what: str = "option") -> list[str]:
    """M96 Q2: the user's own target only has to be a price on the profitable side of the entry (no other check)."""
    if target is None:
        return []
    if side == "BUY" and not target > fill:
        return [f"The target ({target:,.2f}) must be above the price ({fill:,.2f}) for a bought {what}"]
    if side == "SELL" and not target < fill:
        return [f"The target ({target:,.2f}) must be below the price ({fill:,.2f}) for a sold {what}"]
    return []


def target_trigger(ask: OrderAsk) -> Trigger:
    """M96 Q2: how the target exit watches its price - the option's own price (the target is a premium), on the ticket's
    / his Trade settings' trigger (touch or candle close), else a touch, as the resting-exit route does."""
    from app.execution import resting_book
    return resting_book.Trigger(source=resting_book.PREMIUM, mode=ask.trigger_mode or resting_book.TOUCH,
                                timeframe_minutes=ask.timeframe_minutes)


def target_ref(ask: OrderAsk, trade_id: int) -> str:
    """The armed target's own id: from the ticket's id (a second Place never arms twice), else the position's."""
    return f"exit:target:{ask.client_ref}" if ask.client_ref else f"exit:target:t{trade_id}"


def position_stop(side: str, stop: Optional[float], tick: float) -> float:
    """The stop stored on the position: the user's own, else 0 - "no stop" (DEF-0 D7, app/trading/exit_logic.py).

    Owner order EXIT-ONLY: a bought position without a stop of his own used to store one tick here as a stand-in; the
    position monitor then read it as a premium floor and could close the leg (and, on a basket hedge, the basket) on a
    stop the user never set. It stores 0 now, for either side. The risk engine still sizes a bought option against the
    whole premium: its risk per unit is the entry less a stop of 0 (risk_manager.validate_and_size); `side` and `tick`
    stay in the signature for the callers."""
    return float(stop) if stop is not None else 0.0


def max_loss(side: str, fill: float, stop: Optional[float], units: float, future: bool = False) -> Dict[str, Any]:
    if future:
        if stop is None:          # DEF-0 D7: allowed unless his own setting asks for a stop - the fact, said plainly
            return {"value": None, "basis": "No stop-loss: the loss on a future has no fixed limit."}
        value = (fill - stop) if side == "BUY" else (stop - fill)
        return {"value": round(value * units, 2), "basis": f"Down to your stop-loss {stop:,.2f}. A gap past the stop can lose more."
                if side == "BUY" else f"Up to your stop-loss {stop:,.2f}. A gap past the stop can lose more."}
    if side == "BUY":
        if stop is None:
            return {"value": round(fill * units, 2), "basis": "The premium you pay, if the option expires worthless."}
        return {"value": round((fill - stop) * units, 2), "basis": f"Down to your stop-loss {stop:,.2f}. At most the premium you pay."}
    if stop is None:              # DEF-0 D7: a sold option without a stop - the fact, said plainly
        return {"value": None, "basis": "No stop-loss: the loss on a sold option has no fixed limit."}
    return {"value": round((stop - fill) * units, 2), "basis": f"Up to your stop-loss {stop:,.2f}. A gap past the stop can lose more."}


def future_margin(fill: float, units: float) -> Dict[str, Any]:
    """A future's margin is the broker's SPAN + exposure margin, which PAPER does not have: not estimated (never made
    up); the contract value is shown next to it."""
    return {"value": None, "estimated": True, "basis": "A future needs your broker's SPAN and exposure margin, which practice mode "
            "does not have.", "note": f"Contract value ₹{fill * units:,.0f}"}


NO_MARGIN = "Margin not available: log in to your broker to see its estimate for this order."


async def read_broker_margin(session: AsyncSession, user: User, contract: Contract, side: str, units: float,
                             product: str) -> Optional[Tuple[float, str]]:
    """The broker's own margin for this order through the user's OWN session (its margin API): (value, broker name), or
    None without a session or an answer. Never raises."""
    from app.brokers.models import BrokerOrderRequest
    from app.core.enums import OrderSide
    from app.paper.fno_basket import own_broker
    try:
        broker = await own_broker(session, user)
        if broker is None:
            return None
        symbol = contract.instrument_key if getattr(broker, "name", "") == "upstox" and "|" in (contract.instrument_key or "") \
            else contract.tradingsymbol
        value = await broker.get_order_margin(BrokerOrderRequest(
            symbol=symbol, exchange=contract.exchange, transaction_type=OrderSide.BUY if side == "BUY" else OrderSide.SELL,
            quantity=float(units), order_type="MARKET", product=product))
        return (float(value), str(getattr(broker, "name", "broker"))) if value is not None and float(value) > 0 else None
    except Exception as exc:  # noqa: BLE001 - a margin read never stands in the way of the ticket
        logger.info("FNO ticket: broker margin not read (%s)", type(exc).__name__)
        return None


MarginReader = Callable[..., Awaitable[Optional[Tuple[float, str]]]]


async def _broker_margin(session: AsyncSession, user: User, contract: Contract, side: str, units: float, product: str,
                         fallback: Dict[str, Any], reader: Optional[MarginReader], mode: str = "PAPER") -> Dict[str, Any]:
    """DEF-0 D8: the broker's margin for this order, labelled an estimate - on PAPER too, where nothing is blocked.
    Without it: the Builder's estimate when it has one, else one honest line (never a "-" beside "comes with the order
    ticket")."""
    # Z10-c rule 0: the broker read is HANDED IN (`margin_reader`) by the trader's own ticket routes; a path that runs
    # without a broker (the AI monitor's approved entry, a trigger plan's approved fire) passes none and shows AiAlgoDesk's
    # labelled estimate - it never builds a broker session itself.
    read = await reader(session, user, contract, side, units, product) if reader is not None else None
    if read is not None:
        value, name = read
        return {"value": round(value, 2), "estimated": True, "basis": f"Your broker's margin for this order ({name})." + ("" if mode == LIVE else " PAPER blocks nothing."),
                "note": None, "source": "broker"}
    note = fallback.get("note")
    note = None if note and "comes with the order ticket" in note else note       # never "-" beside that promise
    if fallback.get("value") is None:
        return {"value": None, "estimated": True, "basis": NO_MARGIN, "note": note, "source": None}
    return {**fallback, "note": note, "source": "estimate"}


def margin(side: str, right: str, strike: float, fill: float, lots: int, lot_size: int, expiry: date) -> Dict[str, Any]:
    """The Options Builder's labelled estimate for this one leg."""
    from app.options_builder.metrics import margin_estimate
    leg = {"direction": side, "option_type": right, "strike": strike, "premium": fill, "lots": lots, "lot_size": lot_size,
           "expiry": expiry.isoformat()}
    units = lots * lot_size
    extremes = {"unbounded_loss": False, "max_loss": -fill * units} if side == "BUY" else {"unbounded_loss": right == "CE",
                                                                                           "max_loss": None}
    out = margin_estimate([leg], extremes)
    if side == "SELL":
        out["basis"] = "A sold option needs your broker's SPAN and exposure margin, which practice mode does not have."
    return out


PLAIN = (
    (re.compile(r"^Max trades per day reached \((\d+)\)"), "You have reached your limit of {0} trades for today."),
    (re.compile(r"^Max open positions reached \((\d+)\)"), "You already hold {0} positions, your limit. Exit one before a new entry."),
    (re.compile(r"^Max consecutive losses reached \((\d+)\)"), "{0} losses in a row: new entries pause for a cool-down."),
    (re.compile(r"^Daily loss limit breached"), "Today's loss limit is reached: no new entries today. Exits still work."),
    (re.compile(r"^Computed position size is below one lot"), "One lot risks more than your risk per trade allows. Set a closer "
                                                               "stop-loss or a smaller position."),
    (re.compile(r"^Approval-only mode"), "Your organisation approves every automatic entry first (approval-only mode). "
                                         "Place this order yourself from the order ticket or the basket."),
)


def plain(reason: str) -> str:
    """A risk check's reason in plain words (the reasons already written for people pass unchanged)."""
    for pattern, text in PLAIN:
        m = pattern.match(reason)
        if m:
            return text.format(*m.groups())
    return reason


# --- the ticket ----------------------------------------------------------------------------------------------------

def _signal(contract: Contract, side: str, fill: float, stop: float, now: datetime, note: str) -> Signal:
    name = "Manual order (futures chain)" if contract.is_future else "Manual order (option chain)"
    return Signal(symbol=contract.tradingsymbol, strategy_id=STRATEGY_ID, strategy_name=name,
                  direction=SignalDirection.LONG if side == "BUY" else SignalDirection.SHORT, timestamp=now, entry=fill, stop_loss=stop,
                  target1=None, risk_reward=None, score=0, grade=SignalGrade.VALID, reasons=[f"Manual order: {side} {contract.label}", note],
                  timeframe_combo="manual")


def _spec(contract: Contract) -> ContractSpec:
    # Sized in whole lots of the master's lot size, an option or a future alike (INDEX_OPTION is the lot-sized class).
    return ContractSpec(symbol=contract.tradingsymbol, exchange=contract.exchange, asset_class=AssetClass.INDEX_OPTION,
                        description=f"{contract.label} ({contract.exchange})", lot_size=float(contract.lot_size),
                        tick_size=contract.tick_size)


def _meta(contract: Contract, side: str) -> Dict[str, Any]:
    from app.option_chain.chain_view import spot_instrument
    if contract.is_future:
        return {"instrument_kind": "FUTURE", "exchange": contract.exchange, "instrument_key": contract.instrument_key,
                "lot_size": contract.lot_size, "expiry": contract.expiry, "underlying_symbol": spot_instrument(contract.underlying)[0]}
    return {"instrument_kind": "OPTION", "exchange": contract.exchange, "instrument_key": contract.instrument_key,
            "lot_size": contract.lot_size, "expiry": contract.expiry, "option_position": "BUY" if side == "BUY" else "WRITE",
            "underlying_symbol": spot_instrument(contract.underlying)[0]}


async def _effective_config(session: AsyncSession, user: User, direction: str, underlying: str, now: datetime) -> Tuple[RiskConfig, List[str], List[str]]:
    """The risk config the pipeline sizes with (organisation, clamped, the user's own cap, the guardian's cut), and the
    guardian's refusals and notes - the same steps as `execute_signal_for_user`, read only."""
    from app.platform.controls import clamp_config, risk_ceilings
    from app.risk_engine import by_default
    from app.risk_engine.guardian import apply_multiplier, guard_entry
    from app.risk_engine.routes import user_risk_config
    cfg = await user_risk_config(session, user)          # DEF-0: limits not set are off; capital = own, else PAPER balance
    cfg, notes = clamp_config(cfg, await risk_ceilings(session, user.tenant_id))
    if await by_default.enabled(session, user.tenant_id):
        cfg, cap_notes = await by_default.apply_user_cap(session, user, cfg)
        notes = list(notes) + list(cap_notes)
    guard = await guard_entry(session, user.tenant_id, mode=MODE, underlying=underlying, cfg=cfg, direction=direction, user_id=user.id)
    return apply_multiplier(cfg, guard.size_multiplier), list(guard.reasons), list(notes) + list(guard.notes)


async def _price(lookup: Optional[PriceLookup], contract: Contract) -> Tuple[Optional[float], Optional[str]]:
    """The live price on the user's own session: by trading symbol, then by instrument key (Upstox)."""
    if lookup is None:
        return None, "No live price: connect and log in to your broker"
    problem = "No live price for this contract on your broker session"
    for symbol in dict.fromkeys((contract.tradingsymbol, contract.instrument_key)):
        if not symbol:
            continue
        try:
            value = float(await lookup(symbol, contract.exchange))
        except Exception as exc:  # noqa: BLE001 - no quote: try the next identifier, then say so (never a made-up price)
            logger.info("FNO ticket: no price for %s on %s (%s)", symbol, contract.exchange, type(exc).__name__)
            continue
        if math.isfinite(value) and value > 0:
            return value, None
    return None, problem


async def assess(session: AsyncSession, user: User, ask: OrderAsk, *, price_lookup: Optional[PriceLookup],
                 live_only: bool = False, now: Optional[datetime] = None, origin: str = ORIGIN_AUTOMATIC,
                 approval_action_id: int | None = None, margin_reader: Optional[MarginReader] = None) -> Dict[str, Any]:
    """Everything the confirm step shows, checked. Reads only (no entry slot is taken, nothing is stored).

    TT-2: `origin` is set by the server from the route - "manual" only on the ticket / basket routes, where the user
    confirms the order himself (his approval under approval-only mode). Any other caller stays "automatic" and needs an
    approved proposal, as before."""
    from app.execution import approval
    from app.execution.signal_execution import entry_refusals
    from app.paper import experience
    from app.risk_engine.risk_manager import RiskManager
    from app.trading.persistence import build_trading_day_state
    now = now or datetime.now(timezone.utc)
    errors: List[str] = []
    refusals: List[str] = []
    warnings: List[str] = []
    # M76 MP-2: what kind each warning is (the check card's switch for it), one id per entry of `warnings`, same order.
    # "status" is not a warning (a waiting order's own line). Additive: nothing reads `warnings` differently.
    warning_ids: list[str] = []

    def warn(wid: str, text: str) -> None:
        warnings.append(text)
        warning_ids.append(wid)
    side, right = ask.side.upper(), ask.right.upper()
    mode = (ask.mode or MODE).upper()
    ask.mode = mode
    missing = await resolve_ask(session, user, ask)
    ask.side, ask.right = side, right
    ask.order_type = ask.order_type.upper() if ask.order_type else None
    ask.product = ask.product.upper() if ask.product else None
    future = right == FUTURE
    what = "future" if future else "option"
    try:
        contract: Optional[Contract] = await find_contract(session, ask.underlying, ask.expiry, ask.strike, right)
    except ContractNotFound as exc:
        contract = None
        errors.append(str(exc))
    today = to_ist(now).date()
    if ask.expiry < today:
        errors.append("This expiry has passed. Pick a current expiry.")
    elif ask.expiry == today:
        warn("expiry_day", "This contract expires today.")
    tick = contract.tick_size if contract else 0.05
    from app.me.prefs import own_limits
    errors.extend(ask_errors(ask, tick, stop_required=bool((await own_limits(session, user)).get("stop_required_on_sold"))))
    live: LiveRoute | None = None
    if mode not in MODES:
        errors.append("Choose Paper or Live")
    elif mode == LIVE:
        errors.extend(live_ask_errors(ask))
        live = await live_status(session, user)
        refusals.extend(live.refusals)
    lot_size = contract.lot_size if contract else None
    units = float(ask.lots * lot_size) if lot_size else None

    price, price_source = None, None
    if contract is not None:
        price, problem = await _price(price_lookup, contract)
        price_source = "live" if price is not None else None
        if price is None and not live_only and ask.chain_ltp and ask.chain_ltp > 0:
            price, price_source = float(ask.chain_ltp), "chain"
            warn("price_source", "No live price just now: these figures use the price the chain showed. Placing uses the live price.")
        elif price is None:
            errors.append(f"{problem}. Nothing can be placed without it.")

    fill, fill_note = None, ""
    resting = False
    if price is not None and not errors and ask.order_type is not None:      # errors already asks for a missing order type
        # LIVE: a Market or a Limit order (live_ask_errors) - the figures are at the live price; the broker's fill decides.
        fill, fill_note = paper_fill(ask.order_type, side, price, ask.price, ask.trigger_price)
        if fill is None and ask.rest_if_waiting and rest_errors(ask):
            errors.extend(rest_errors(ask))           # it would wait, but cannot be kept as it is
        elif fill is None:
            if ask.rest_if_waiting:
                # TM-2: it waits for its price in the resting book; the trigger engine places it then, checked again.
                resting = True
                warn("status", f"Waits for your price {rest_level(ask):,.2f} and is placed when the price reaches it "
                                "(every check runs again then). It lasts until today's close; cancel it any time.")
            elif mode == LIVE and ask.order_type == "LIMIT":
                # Owner 24 Nov: a LIVE limit goes to the broker only when it can fill now (AiAlgoDesk leaves no working order there).
                refusals.append(f"The price ({price:,.2f}) has not reached your limit {float(ask.price or 0):,.2f}. A LIVE limit order "
                                "is sent only when it can fill now: AiAlgoDesk does not leave a waiting order at your broker.")
            else:
                refusals.append(fill_note)
    # The figures below are at the fill price, or at the order's own price while it waits (TM-2).
    basis = fill if fill is not None else (rest_level(ask) if resting else None)
    reference = basis if basis is not None else (ask.price or price)
    if reference is not None and not errors:
        errors.extend(stop_errors(side, float(reference), ask.stop_loss, what))
        errors.extend(target_errors(side, float(reference), ask.target, what))
    if ask.target is not None:
        from app.execution import resting_book
        errors.extend(resting_book.trigger_errors(target_trigger(ask)))

    tenant = await session.get(Tenant, user.tenant_id)
    if mode in MODES:
        refusals.extend(plain(r) for r in await entry_refusals(session, tenant, user.tenant_id, mode, STRATEGY_ID, user=user, reserve=False,
                                                               broker_name=live.broker_name if live is not None else None))
    # M75 W-8: a trigger plan's order approved by its owner carries its APPROVED proposal (origin "approval").
    gate = await approval.gate_refusal(session, user.tenant_id, deployment_id=None, origin=origin, approval_action_id=approval_action_id,
                                       user_id=user.id)
    if gate:
        refusals.append(plain(gate))
    direction = SignalDirection.LONG if side == "BUY" else SignalDirection.SHORT
    if contract is not None:
        refusals.extend(await experience.symbol_entry_refusals(session, user, contract.tradingsymbol, direction))
        from app.compliance import fo_limits
        ban, ban_note = await fo_limits.entry_refusal(session, _meta(contract, side)["underlying_symbol"], now)
        if ban:
            refusals.append(ban)
        elif ban_note:
            warn("fo_ban", ban_note)

    risk: Dict[str, Any] = {}
    if contract is not None and basis is not None and not errors and units:
        cfg, guard_reasons, notes = await _effective_config(session, user, direction.value, contract.tradingsymbol, now)
        refusals.extend(plain(r) for r in guard_reasons)
        for n in notes:
            if n:
                warn("own_limits", n)
        stop = position_stop(side, ask.stop_loss, tick)
        decision = RiskManager(cfg).validate_and_size(_signal(contract, side, basis, stop, now, fill_note), await build_trading_day_state(session, user),
                                                      contract_spec=_spec(contract), requested_quantity=units)
        # DEF-0: the risk per trade is the trader's own setting; not set = no risk cap (None) and no refusal for size.
        amount = cfg.risk_amount()
        cap_amount = round(amount, 2) if amount is not None else None
        allowed = int(decision.quantity // contract.lot_size) if decision.approved else 0
        # M64 RM-3: every refusal as a block message (plain sentence, numbers, Change limit link, a smaller size offered)
        blocks = list(decision.blocks)
        for n in decision.warnings:
            warn("own_limits", n)
        if not decision.approved:
            refusals.extend(plain(r) for r in decision.reasons)
        elif cap_amount is not None and decision.quantity + 1e-9 < units and allowed >= 1:
            from app.risk_engine import risk_limits
            item = risk_limits.block("risk_sizing", f"Your risk per trade (₹{cap_amount:,.0f}) allows {risk_limits.lots_text(allowed)} at this "
                                     f"stop-loss - this order is {risk_limits.lots_text(ask.lots)}. Place {risk_limits.lots_text(allowed)}?",
                                     numbers={"risk_per_trade": cap_amount, "asked": ask.lots, "limit": allowed}, smaller_lots=allowed)
            blocks.append(item)
            refusals.append(item["text"])
        risk = {"risk_per_trade": cap_amount, "allowed_lots": allowed, "blocks": blocks}

    loss = max_loss(side, basis, ask.stop_loss, units, future) if basis is not None and units and not errors else None
    margin_line = None
    if contract is not None and basis is not None and not errors and units:
        margin_line = future_margin(basis, units) if future else margin(side, right, float(contract.strike or 0.0), basis, ask.lots,
                                                                          contract.lot_size, contract.expiry)
    if margin_line is not None and contract is not None and basis is not None and units and ask.product is not None:
        margin_line = await _broker_margin(session, user, contract, side, units, ask.product, margin_line, margin_reader, mode)
    charges = None
    if basis is not None and units and not errors:
        from app.execution.india_costs import leg_cost
        from app.paper import paper_settings
        own = await paper_settings.charges_for(session, user)      # M68 PR-7 (TS1-070): his own brokerage; Not set: none
        cost = leg_cost(today, "buy" if side == "BUY" else "sell", basis, units, "FUTURE" if future else "OPTION",
                        brokerage_per_order=own.brokerage_per_order)
        charges = {"total": round(cost["total"], 2), "estimated": True, "words": own.words}
    can_place = not errors and not refusals and basis is not None
    label = contract.label if contract else contract_label(master.underlying_of(ask.underlying), ask.expiry, ask.strike, right)
    contract_view = contract.as_dict() if contract else None
    smart = None
    if contract is not None and units and await smart_on(session, user.tenant_id):
        from app.execution import smart_execution
        from app.instruments.freeze_limits import freeze_limit
        freeze = freeze_limit(contract.underlying)
        assert contract_view is not None
        contract_view["freeze_quantity"] = freeze
        parts = smart_execution.slice_units(int(units), contract.lot_size, freeze)
        smart = {"freeze_quantity": freeze, "slices": [p // contract.lot_size for p in parts],
                 "note": smart_execution.slice_note(int(units), contract.lot_size, freeze, contract.underlying)}
    return {
        "mode": mode if mode in MODES else MODE, "practice": LIVE_TEXT if mode == LIVE else PRACTICE, "contract": contract_view, "label": label, "smart": smart,
        "side": side, "lots": ask.lots, "lot_size": lot_size, "units": units, "order_type": ask.order_type, "product": ask.product,
        "price": price, "price_source": price_source, "fill_price": fill, "fill_note": fill_note or None,
        "resting": resting, "rest_level": rest_level(ask) if resting else None,
        "stop_loss": ask.stop_loss, "target": ask.target, "margin": margin_line, "max_loss": loss, "charges": charges, "risk": risk,
        "errors": errors, "refusals": refusals, "warnings": warnings, "warning_ids": warning_ids, "can_place": can_place,
        # M68 TS-3: the ticket fields still Not set (neither on the ticket nor in his Trade settings): the ticket asks
        # for each one at its field, with "Save as my default" next to it.
        "missing": missing, "trigger_mode": ask.trigger_mode,
        "confirm_label": (f"{'Place waiting' if resting else 'Place'} {mode} order: {side.title()} {ask.lots} lot{'s' if ask.lots != 1 else ''} ({units:g} qty)"
                          + (f", target {ask.target:,.2f}" if ask.target is not None else "")) if can_place and units else None,
        "as_of": now.isoformat(),
    }


async def place(session: AsyncSession, user: User, ask: OrderAsk, *, price_lookup: Optional[PriceLookup],
                now: Optional[datetime] = None, origin: str = ORIGIN_AUTOMATIC, approval_action_id: int | None = None,
                journal_source: str = "MANUAL", margin_reader: Optional[MarginReader] = None, broker: Any = None,
                account_id: int | None = None, margin_checked: bool = False) -> dict[str, Any]:
    """Checks the ticket again at the live price and places ONE order through the ordinary pipeline, or says why not.
    PAPER never reaches a broker. M75 W-8: a trigger plan's fire comes here too (journal source PLAN; an approved plan
    order with its proposal id) - the same checks, PAPER.

    M96-Q1: a LIVE order goes only to the `broker` handed in (his own session behind the order chokepoint, built by the
    ticket's order route with `live_broker`; LIVE-2: the basket's and Reverse's routes with `live_route`, the same session
    and chokepoint); this function never obtains a broker itself, so every other caller (trigger plans, an approved
    proposal - the AI never places, ADR-0006) cannot send a LIVE order."""
    from app.execution.signal_execution import execute_signal_for_user
    from app.platform import phase0_lock
    now = now or datetime.now(timezone.utc)
    if ask.accepted_warnings and not ask.accepted_at:
        ask.accepted_at = now.isoformat()               # M76 MP-5: the moment Place was pressed (kept by a waiting order)
    view = await assess(session, user, ask, price_lookup=price_lookup, live_only=True, now=now, origin=origin,
                        approval_action_id=approval_action_id, margin_reader=margin_reader)
    if not view["can_place"]:
        # M64 RM-3: a Risk limits block on a placing attempt goes to the journal's record (a preview is not logged).
        from app.risk_engine import risk_limits
        for item in (view.get("risk") or {}).get("blocks") or []:
            await risk_limits.log_block(session, tenant_id=user.tenant_id, user_id=user.id, item=item, symbol=view.get("label"),
                                        strategy_id=STRATEGY_ID, mode=MODE, source="ticket")
        await session.commit()
        return {**view, "status": "REFUSED", "reasons": view["errors"] + view["refusals"], "order_id": None, "trade_id": None, "filled": None}
    await phase0_lock.is_on(session, user.tenant_id)            # refreshes the lock state the assertion reads
    try:
        mode = phase0_lock.assert_paper(ask.mode, user.tenant_id)
    except phase0_lock.LiveOrderRefused:
        reason = LIVE_OFF if phase0_lock.switch_locked() else phase0_lock.NOT_OWNER_REASON     # B1: not the owner's organisation
        return {**view, "status": "REFUSED", "reasons": [reason], "order_id": None, "trade_id": None, "filled": None}
    if mode == LIVE:
        # M96-Q1: read again right before sending - the owner's switches and his own broker session decide.
        live = await live_status(session, user)
        if live.refusals or broker is None:
            return {**view, "status": "REFUSED", "reasons": live.refusals or [LIVE_NO_BROKER], "order_id": None, "trade_id": None, "filled": None}
    else:
        broker, account_id = None, None              # a PAPER order never carries a broker
    contract = await find_contract(session, ask.underlying, ask.expiry, ask.strike, ask.right)
    if view.get("resting"):
        return await _rest(session, user, ask, contract, view, mode, now, origin)
    fill = float(view["fill_price"])
    live_limit = mode == LIVE and (ask.order_type or "").upper() == "LIMIT"
    stop = position_stop(ask.side, ask.stop_loss, contract.tick_size)
    key = f"fno:{user.id}:{ask.client_ref}" if ask.client_ref else None
    freeze = (view.get("smart") or {}).get("freeze_quantity")
    band = None
    if view.get("smart") is not None:
        # TM-3: the marketable limit's band, where a venue takes no market order, is the user's own setting.
        from app.execution.smart_execution import settings_for
        band = (await settings_for(session, user)).protection_band_pct
    try:
        result, order = await execute_signal_for_user(
            session, user, mode=mode, strategy_id=STRATEGY_ID, signal=_signal(contract, ask.side, fill, stop, now, view["fill_note"] or ""),
            # M68 PR-1: the holding follows the product HE picked; the fill price is already set by his own order type
            # (paper_fill), so the router books it as a market fill at that price.
            idempotency_key=key, holding=order_defaults.holding_of_product(ask.product),
            # Owner 24 Nov: a LIVE Limit goes to his broker as a limit at HIS price (fills there or better, else cancelled).
            order_style="LIMIT" if live_limit else "MARKET", limit_price=ask.price if live_limit else None,
            max_quantity=float(view["units"]),
            journal_source=journal_source, manual_contract_spec=_spec(contract), manual_contract_meta=_meta(contract, ask.side),
            paper_execution=PAPER_EXECUTION, freeze_quantity=freeze, market_protection_pct=band, origin=origin,
            approval_action_id=approval_action_id,
            # M96-Q1: LIVE goes to his own broker session behind the order chokepoint (RateLimitedBroker: the Phase 0 lock
            # refuses an ENTRY there too), in the broker account that holds the position (its exits go there).
            broker=broker, account_id=account_id,
            # The broker-side stop is his own only: no stop of his on the ticket = no stop order at the broker.
            protective_stop=ask.stop_loss is not None,
            # Owner 1 Dec: LIVE checks his broker's margin for ALL the lots he asked, else refuses - never sends fewer.
            exact_quantity=mode == LIVE, margin_checked=margin_checked and mode == LIVE)
    except Exception as exc:  # noqa: BLE001 - shown to the person; the order trail holds what the pipeline recorded
        logger.exception("FNO ticket order failed for user %s", user.id)
        await session.rollback()
        return {**view, "status": "FAILED", "reasons": [f"Not placed: {type(exc).__name__}"], "order_id": None, "trade_id": None, "filled": None}
    filled = None
    if result.executed and result.trade is not None:
        filled = {"price": float(result.trade.entry_price), "quantity": float(result.trade.quantity),
                  "lots": round(float(result.trade.quantity) / contract.lot_size, 4)}
    if filled is not None and ask.accepted_warnings and order.trade_id:
        # M76 MP-5: after the fill, the lines he pressed Place with go on the journal entry (queued; never raises).
        from app.paper import pretrade_warnings
        await pretrade_warnings.record_accepted(session, user, [order.trade_id], ask.accepted_warnings, ask.accepted_at)
    target_view = None
    if filled is not None and ask.target is not None and order.trade_id:
        target_view = await arm_target(session, user, ask, int(order.trade_id))
    reasons = [plain(r) for r in (result.reasons or [])]
    return {**view, "status": "PLACED" if result.executed else "REFUSED", "reasons": reasons if not result.executed else [],
            "order_id": order.id, "trade_id": order.trade_id, "filled": filled, "mode": order.mode, "target_order": target_view}


async def arm_target(session: AsyncSession, user: User, ask: OrderAsk, trade_id: int) -> dict[str, Any]:
    """M96 Q2: after the fill, the user's own target is armed on the new position through the resting-exit route's own
    function (`resting_book.arm_exit`, kind TARGET, a limit at his price) - the same way `POST /resting/exit` arms one.
    The fill is already committed by the pipeline (as the stop on the position is); a target that cannot be kept is said
    in plain words and never undoes the order. It is an exit: no entry check reads it (ADR-0004)."""
    from app.execution import resting_book
    assert ask.target is not None
    trade = await session.get(TradeRecord, trade_id)
    if trade is None:
        return {"armed": False, "text": "The target was not armed: the position was not found. Arm it from the position."}
    try:
        row = await resting_book.arm_exit(session, user, trade, client_ref=target_ref(ask, trade_id), kind=resting_book.TARGET,
                                          # a premium target waits as a limit (resting_book.arm_exit requires it)
                                          order_type=resting_book.LIMIT, level=float(ask.target), trigger=target_trigger(ask))
    except resting_book.RestingOrderError as exc:
        # arm_exit refuses before it adds anything: nothing to undo (and nothing else of this order is rolled back).
        return {"armed": False, "text": f"The target was not armed: {exc} Arm it from the position."}
    await session.commit()
    return {"armed": True, "text": f"Target armed at {float(ask.target):,.2f}.", "resting_order": resting_book.view(row)}


@dataclass
class LiveRoute:
    """M96-Q1: where a LIVE ticket order would go - his own broker session behind the order chokepoint - or why not."""
    refusals: list[str]
    broker: Any = None
    account_id: int | None = None
    broker_name: str | None = None


def live_ask_errors(ask: OrderAsk) -> list[str]:
    """What the ticket itself cannot send LIVE from here (said plainly; nothing about the trade is decided)."""
    errors: list[str] = []
    if ask.order_type is not None and ask.order_type.upper() not in LIVE_TYPES:
        errors.append(LIVE_MARKET_ONLY)
    if ask.rest_if_waiting:
        errors.append(LIVE_NO_WAIT)
    if not ask.client_ref:
        errors.append(LIVE_NO_REF)
    return errors


async def _own_session(session: AsyncSession, user: User) -> tuple[LiveRoute, Any]:
    from app.brokers import token_lifecycle
    from app.market_data import entitlement
    from app.platform import live_owner, phase0_lock
    if not await live_owner.org_live_open(session, user.tenant_id):
        # B1 (owner 14 Nov): the switch is off, or the organisation is not the owner's - its own plain sentence.
        return LiveRoute(refusals=[LIVE_OFF if phase0_lock.switch_locked() else phase0_lock.NOT_OWNER_REASON]), None
    usable = [r for r in await entitlement.own_records(session, user) if token_lifecycle.token_is_usable(r)]
    if not usable:
        return LiveRoute(refusals=[LIVE_NO_BROKER]), None
    if len(usable) > 1:
        return LiveRoute(refusals=[LIVE_MANY_BROKERS]), None
    return LiveRoute(refusals=[], broker_name=usable[0].broker_name), usable[0]


async def live_status(session: AsyncSession, user: User) -> LiveRoute:
    """Whether a LIVE order can go now (reads only): the owner's switches first (`live_trading` on and granted to the
    organisation, the Phase 0 lock off - `live_owner.org_live_open`, read fresh), then exactly one signed-in broker
    session of HIS OWN (never a teammate's). Never builds a broker."""
    return (await _own_session(session, user))[0]


async def live_broker(session: AsyncSession, user: User) -> LiveRoute:
    """M96-Q1, for the ticket's order route only: his own broker session wrapped in the order chokepoint
    (`RateLimitedBroker`: the Phase 0 lock refuses an ENTRY there too), and the broker account row that will hold the
    position (its exits go to the same session). Refusals as `live_status`; nothing is sent here."""
    from app.accounts.service import ensure_account_for_credential
    from app.brokers import token_lifecycle
    from app.brokers.rate_budget import RateBudget, RateLimitedBroker, limits_for
    status, record = await _own_session(session, user)
    if record is None:
        return status
    account = await ensure_account_for_credential(session, record)
    adapter = token_lifecycle.build_adapter(record)
    wrapped = RateLimitedBroker(adapter, RateBudget(limits_for(adapter.name)), tenant_id=user.tenant_id)
    return LiveRoute(refusals=[], broker=wrapped, account_id=account.id, broker_name=record.broker_name)


async def live_route(session: AsyncSession, user: User, mode: str | None) -> LiveRoute | None:
    """LIVE-2: the one way the basket and Reverse get a LIVE route - None for PAPER (a PAPER order never carries a broker).
    LIVE: the one live switch decides first (`live_switch.live_refusal`, its own plain sentence; nothing is built while it
    is off), then his own broker session behind the order chokepoint, exactly as the ticket's (`live_broker`)."""
    if (mode or MODE).upper() != LIVE:
        return None
    from app.platform import live_switch
    refusal = await live_switch.live_refusal(session, user.tenant_id)
    if refusal:
        return LiveRoute(refusals=[refusal])
    return await live_broker(session, user)


# M68 TS-3: a ticket field -> its Trade settings key (the ticket's "Save as my default" writes it).
ASK_SETTINGS = {"product": "order_defaults.product", "order_type": "order_defaults.order_type"}


async def resolve_ask(session: AsyncSession, user: User, ask: OrderAsk) -> list[str]:
    """M68 PR-1 (TS1-001 / 015): fills each ticket field the user left empty from HIS OWN Trade settings (never an AiAlgoDesk
    value) and returns the fields still Not set - the ticket asks for them (ask_errors says "Choose ..." at that field)."""
    mine = await order_defaults.load(session, user)
    ask.product = ask.product or mine.product
    ask.order_type = ask.order_type or mine.ticket_order_type
    ask.trigger_mode = ask.trigger_mode or mine.trigger_mode
    return [name for name in ASK_SETTINGS if getattr(ask, name) is None]


def rest_level(ask: OrderAsk) -> float:
    """The price a waiting order watches: a limit's price, a stop's trigger."""
    value = ask.price if ask.order_type == "LIMIT" else ask.trigger_price
    return float(value or 0.0)


def rest_errors(ask: OrderAsk) -> List[str]:
    """TM-2: what a waiting order needs before it can be kept."""
    from app.execution import resting_book
    errors: List[str] = []
    if ask.order_type not in resting_book.WAITING_TYPES:
        errors.append("Only a limit or a stop order can wait for its price.")
    if not ask.client_ref:
        errors.append("A waiting order needs the ticket's reference (refresh the page and try again).")
    # M68 TS1-015: a waiting order with no trigger of his own (ticket / Trade settings) asks "touch or candle close".
    errors.extend(resting_book.trigger_errors(resting_book.Trigger(mode=ask.trigger_mode or "", timeframe_minutes=ask.timeframe_minutes)))
    return errors


def ask_payload(ask: OrderAsk) -> Dict[str, Any]:
    out = dict(vars(ask))
    out["expiry"] = ask.expiry.isoformat()
    return out


def ask_from_payload(payload: Dict[str, Any]) -> OrderAsk:
    values = dict(payload)
    values["expiry"] = date.fromisoformat(str(values["expiry"]))
    values["accepted_warnings"] = tuple(values.get("accepted_warnings") or ())   # M76 MP-5 (absent in older payloads)
    return OrderAsk(**values)


async def _rest(session: AsyncSession, user: User, ask: OrderAsk, contract: Contract, view: Dict[str, Any], mode: str,
                now: datetime, origin: str) -> Dict[str, Any]:
    """TM-2: keeps the checked order in the resting book (nothing is sent now)."""
    from app.execution import resting_book
    assert ask.client_ref is not None and ask.order_type is not None and ask.trigger_mode is not None   # checked by assess
    try:
        row = await resting_book.rest_entry(
            session, user, client_ref=f"fno:{ask.client_ref}", symbol=contract.tradingsymbol, exchange=contract.exchange,
            side=ask.side, quantity=float(view["units"]), order_type=ask.order_type, price=ask.price, trigger_price=ask.trigger_price,
            ask=ask_payload(ask), origin=origin, mode=mode,
            trigger=resting_book.Trigger(mode=ask.trigger_mode, timeframe_minutes=ask.timeframe_minutes), now=now)
    except resting_book.RestingOrderError as exc:
        await session.rollback()
        return {**view, "status": "REFUSED", "reasons": [str(exc)], "order_id": None, "trade_id": None, "filled": None}
    await session.commit()
    return {**view, "status": "RESTING", "reasons": [], "order_id": None, "trade_id": None, "filled": None,
            "resting_order": resting_book.view(row)}


async def smart_on(session: AsyncSession, tenant_id: int) -> bool:
    """Part 7 smart execution (flag `smart_execution`): freeze slicing, the sequencing preview, the broker margin."""
    from app.execution.smart_execution import FLAG
    from app.platform.controls import flag_enabled
    return await flag_enabled(session, FLAG, tenant_id)


async def held(session: AsyncSession, user: User, underlying: str, expiry: date) -> List[Dict[str, Any]]:
    """The caller's own open PAPER option positions on this underlying and expiry, by strike and right (the chain's "P"
    marker). Tenant and user scoped: another member's positions never show."""
    name = master.underlying_of(underlying)
    trades = list(await session.scalars(select(TradeRecord).where(
        TradeRecord.tenant_id == user.tenant_id, TradeRecord.user_id == user.id, TradeRecord.mode == MODE,
        TradeRecord.exit_time.is_(None), TradeRecord.instrument_kind == "OPTION", TradeRecord.expiry == expiry)))
    if not trades:
        return []
    symbols = sorted({t.symbol.upper() for t in trades})
    rows = list(await session.scalars(select(InstrumentRecord).where(
        InstrumentRecord.tradingsymbol.in_(symbols), InstrumentRecord.underlying == name, InstrumentRecord.expiry == expiry,
        InstrumentRecord.instrument_type.in_(RIGHTS))))
    by_symbol = {r.tradingsymbol.upper(): r for r in rows}
    out = []
    for t in trades:
        row = by_symbol.get(t.symbol.upper())
        if row is None or row.strike is None:
            continue
        lot = int(t.lot_size or row.lot_size or 1)
        sign = 1.0 if t.direction == "LONG" else -1.0
        pnl = round(sign * (float(t.mark_price) - float(t.entry_price)) * float(t.quantity), 2) if t.mark_price is not None else None
        out.append({"trade_id": t.id, "tradingsymbol": t.symbol, "strike": float(row.strike), "right": row.instrument_type,
                    "side": "BUY" if t.direction == "LONG" else "SELL", "quantity": float(t.quantity), "lots": round(float(t.quantity) / lot, 4),
                    "lot_size": lot, "entry_price": float(t.entry_price), "mark_price": t.mark_price, "pnl": pnl,
                    "stop_loss": float(t.stop_loss) if t.stop_loss is not None else None})
    return out
