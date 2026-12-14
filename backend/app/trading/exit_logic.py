from typing import Optional, Tuple

from app.db.models import TradeRecord
from app.trading.trigger_rules import ABOVE, BELOW, touched


def determine_exit_price(
    direction: str, stop_loss: float, target1: Optional[float], target2: Optional[float], low: float, high: float,
    open_price: Optional[float] = None,
) -> Optional[Tuple[str, float]]:
    """The single source of truth for exit priority (stop loss, then target2 - the more
    ambitious level, so it wins if somehow both are already crossed within the same bar/tick -
    then target1), shared by the backtest engine (which knows a bar's full low/high range) and
    `check_exit` below (which only ever has one current price, passed as `low == high ==
    current_price`). Before this was extracted, the backtest engine had its own independently
    written copy of this exact priority order - a comment claimed it "matched" this function, but
    nothing enforced that, so a future change to one could silently drift from the other. Kept as
    one function so that's no longer possible.

    A missing target (None) is never hit: a strategy-template signal carries only its invalidation (the stop) unless
    the user chose a target (owner order STRATEGY_TEMPLATES R4).
    """
    is_long = direction == "LONG"

    # P0.6 / B4: a bar that *opens* beyond a level (an overnight or news gap) fills at the open, not at the
    # level - a stop cannot fill above where the market reopened, and a target does not fill better than
    # the open either. Without the open (a single live price) the level itself is the fill, as before.
    def fill(level: float, *, stop: bool) -> float:
        if open_price is None:
            return level
        if is_long:
            gapped = open_price <= level if stop else open_price >= level
        else:
            gapped = open_price >= level if stop else open_price <= level
        return open_price if gapped else level

    # TT-7: the touch rule is the shared one (app/trading/trigger_rules.py); the stop is judged first.
    stop_side, target_side = (BELOW, ABOVE) if is_long else (ABOVE, BELOW)
    # DEF-0 D7: a short's stop of 0 (or less) is "no stop set" - a real one sits above the price (a long's 0 is never hit)
    if (is_long or stop_loss > 0) and touched(stop_loss, stop_side, low, high):
        return "Stop Loss", fill(stop_loss, stop=True)
    if target2 is not None and touched(target2, target_side, low, high):
        return "Target 2", fill(target2, stop=False)
    if target1 is not None and touched(target1, target_side, low, high):
        return "Target 1", fill(target1, stop=False)

    return None


def check_exit(trade: TradeRecord, current_price: float) -> Optional[Tuple[str, float]]:
    """Decides whether `current_price` would close this open position, and at what price/reason.
    A single live/paper price point has no low/high range, so it's passed as both bounds.
    """
    return determine_exit_price(
        trade.direction, trade.stop_loss, trade.target1, trade.target2, current_price, current_price,
    )


def underlying_exit(direction: str, stop_loss: Optional[float], target1: Optional[float], target2: Optional[float], price: float) -> Optional[str]:
    """Which of the strategy's *underlying* levels `price` has crossed, if any - the same
    priority as `determine_exit_price` (stop, then the more ambitious target, then target 1),
    tolerant of missing targets (an option deployment's strategy may only have a stop) and of a missing stop (strategy
    templates section 5: a single option whose stop is the premium stop only still exits at its underlying target)."""
    stop_side, target_side = (BELOW, ABOVE) if direction == "LONG" else (ABOVE, BELOW)
    # DEF-0 D7 (as `determine_exit_price`): a short's stop of 0 is "no stop set" (SB-UX SU4: a builder strategy with a
    # blank stop signals one); a long's 0 is never touched
    if stop_loss is not None and (direction == "LONG" or stop_loss > 0) and touched(stop_loss, stop_side, price, price):
        return "Stop Loss"
    if target2 is not None and touched(target2, target_side, price, price):
        return "Target 2"
    if target1 is not None and touched(target1, target_side, price, price):
        return "Target 1"
    return None


def check_contract_exit(trade: TradeRecord, contract_price: float, underlying_price: Optional[float]) -> Optional[Tuple[str, float]]:
    """Exit decision for a derived-contract trade (Phase F4).

    * OPTION: the strategy's levels are on the underlying, so a stop/target crossed by
      `underlying_price` exits at the *contract's* current price (reason suffixed "(underlying)").
      Independently, the premium safety net: a bought option whose premium fell to its floor
      (`trade.stop_loss`), or a written option whose premium rose to its ceiling, exits at the
      contract price. With no underlying quote the premium check still runs.
    * FUTURE / UNDERLYING: the transplanted levels are on the contract's own price - plain
      `check_exit`.
    """
    kind = (trade.instrument_kind or "UNDERLYING").upper()
    if kind != "OPTION":
        return check_exit(trade, contract_price)
    bought = trade.direction == "LONG"
    # DEF-0 D3 / D7: no premium stop set = stop 0 (a written option's real ceiling sits above its premium; a bought
    # option's floor of 0 is never reached)
    # PREMIUM-FLOOR hotfix (owner 14 Dec): a stop of 0 is "no stop" on a bought option too - never an exit at a 0 price.
    if trade.stop_loss > 0 and ((bought and contract_price <= trade.stop_loss) or (not bought and contract_price >= trade.stop_loss)):
        return ("Premium floor" if bought else "Premium ceiling"), contract_price
    if underlying_price is not None and trade.underlying_direction:
        hit = underlying_exit(trade.underlying_direction, trade.underlying_stop_loss, trade.underlying_target1,
                              trade.underlying_target2, underlying_price)
        if hit is not None:
            return f"{hit} (underlying)", contract_price
    return None
