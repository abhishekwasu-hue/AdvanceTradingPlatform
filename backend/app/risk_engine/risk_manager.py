import math
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Optional

from app.core.enums import SignalDirection
from app.core.models import RiskConfig, RiskDecision, Signal
from app.instruments.models import ContractSpec
from app.risk_engine import risk_limits, risk_options

# M68 PR-2 (TS1-017): no size of the trader's own - one sentence everywhere (app/execution/position_size.py imports it;
# defined here because the execution layer imports this module).
NEEDS_LOTS = "Needs your setting: Lots (Settings › Trade settings › Position size) - nothing was placed"
CASH_UNIT = 1       # fact: a cash share trades in single shares (an int, as the old organisation unit was)


def nonfinite_levels(signal: Signal) -> str:
    """The signal's price levels that are set but not finite numbers (NaN or infinite), as "entry nan, target1 inf";
    empty when every set level is usable. Shared by the risk check and the contract / option plans, which derive their
    own levels from these and store the underlying ones on the trade."""
    levels = (("entry", signal.entry), ("stop loss", signal.stop_loss), ("target1", signal.target1), ("target2", signal.target2))
    return ", ".join(f"{name} {value!r}" for name, value in levels if value is not None and not math.isfinite(value))


@dataclass
class TradingDayState:
    """Mutable counters the risk engine checks before approving every order.

    A real deployment persists this per trading day in Redis/Postgres and updates it
    as fills and closes come back from the broker; this in-memory version is enough
    to drive paper trading and backtests.

    M64: `open_positions` and `trades_today` count a multi-leg structure once (its legs share one group); `last_loss_at`
    is when the newest loss of the current streak closed and `as_of` the time the check runs (the cool-down in minutes).
    """

    trades_today: int = 0
    daily_pnl: float = 0.0
    consecutive_losses: int = 0
    open_positions: int = 0
    last_loss_at: datetime | None = None
    as_of: datetime | None = None
    # M94 R3 (app/risk_engine/giveback.py): today's peak closed + open P&L, and whether the profit give-back stop was
    # reached today (now or earlier). None / False: the check is off or nothing was read.
    day_peak_pnl: float | None = None
    giveback_reached: bool = False
    # M99 P7 (app/risk_engine/risk_options.py, flag `risk_options`): the facts the trader's own options read - today's
    # lowest closed P&L and whether the worker stored the daily loss limit as reached today (the daily loss lock), and the
    # closed trades' P&L newest first (all recent ones, and today's) for the size step-down. Empty: the options are off.
    day_trough_pnl: float = 0.0
    daily_loss_marked: bool = False
    closed_pnls: list[float | None] = field(default_factory=list)
    today_pnls: list[float | None] = field(default_factory=list)


def _aware(value: datetime | None) -> datetime | None:
    return value.replace(tzinfo=UTC) if value is not None and value.tzinfo is None else value


def cooldown_until(cfg: RiskConfig, state: TradingDayState) -> str | None:
    """Why the losses-in-a-row pause holds now, as the end of the sentence ("for 30 minutes, until 14:05 IST"), or None
    when it does not hold (not on, not reached, or its minutes have passed)."""
    limit = cfg.max_consecutive_losses
    if limit is None or state.consecutive_losses < limit:
        return None
    minutes = cfg.loss_cooldown_minutes
    if minutes is not None and minutes > 0:
        last, now = _aware(state.last_loss_at), _aware(state.as_of)
        if last is None or now is None:
            return f"for {minutes} minutes after the last loss"
        ends = last + timedelta(minutes=minutes)
        if now >= ends:
            return None
        from app.market_data.calendar import IST
        return f"for {minutes} minutes, until {ends.astimezone(IST).strftime('%H:%M')} IST"
    return "until you resume" if cfg.loss_streak_pause == "until_resume" else "until the next session"


class RiskManager:
    """Every order, paper or live, must pass through here before it reaches execution.

    M64 (Settings > Risk limits): each check here runs only when the trader switched it on - a switched-off check reaches
    this class as "not set" (app/risk_engine/risk_limits.apply_switches). With every check off the size is the trader's
    own (`requested_quantity`: the order's, the bot's or his Trade settings > Position size). M68 PR-2 (TS1-017): with no
    size of his own and no risk per trade the entry is refused with "Needs your setting: Lots" - AiAlgoDesk no longer picks one
    lot. `one_lot_if_unsized` keeps the old one lot for a backtest only (a test on past prices that places nothing,
    M68Q-PR2-1). Every refusal is one plain sentence with its numbers (`reasons`) and the same as data (`blocks`) for the
    block message. Exits never come here (ADR-0004)."""

    def __init__(self, config: RiskConfig, *, one_lot_if_unsized: bool = False) -> None:
        self.config = config
        self.one_lot_if_unsized = one_lot_if_unsized
        self._step: float | None = None       # M99 P7: the step-down % of the current check (None = full size)

    def validate_and_size(
        self, signal: Signal, state: TradingDayState, contract_spec: Optional[ContractSpec] = None,
        requested_quantity: Optional[float] = None,
    ) -> RiskDecision:
        """`contract_spec` is only supplied for symbols the instrument registry recognizes
        (MCX commodities, crypto pairs) - see app/instruments/registry.py. Every plain NSE/BSE
        equity or index-option symbol passes None here and sizes exactly as before, off the
        tenant's own configured `RiskConfig.lot_size`, so this stays fully backward compatible.

        DEF-0 (owner, 28 Oct): each limit applies only when the trader set it. With no risk per trade set the size is
        not risk-based: it is `requested_quantity` (the trader's own size) when given, else - M68 PR-2 - no size at all:
        the entry is refused with "Needs your setting: Lots" (a backtest's `one_lot_if_unsized`: one lot, as before).
        """
        self._step = None
        if not signal.is_tradeable:
            return RiskDecision(approved=False, reasons=["This signal says no trade."])
        if signal.entry is None or signal.stop_loss is None:
            return RiskDecision(approved=False, reasons=["This signal has no entry or stop-loss level."])
        # A NaN level (an alert's "nan", a broken quote) would size to NaN and crash the int() below, leaving the order
        # at RISK_CHECK; an infinite target would fill and then fail to store. Refuse it like any other unusable signal.
        bad = nonfinite_levels(signal)
        if bad:
            return RiskDecision(approved=False, reasons=[f"Signal {bad} is not a finite number"])
        cfg = self.config
        blocks: list[dict[str, Any]] = []
        # TT12-4: a minimum reward:risk applies only when the trader set one (0 = not set: no R:R filter at all).
        # Entries only: exits never pass through here (ADR-0004).
        if cfg.min_risk_reward > 0 and signal.risk_reward is not None and signal.risk_reward < cfg.min_risk_reward:
            blocks.append(risk_limits.reward_risk_block(signal.risk_reward, cfg.min_risk_reward))
        if cfg.max_trades_per_day is not None and state.trades_today >= cfg.max_trades_per_day:
            blocks.append(risk_limits.entries_block(state.trades_today, cfg.max_trades_per_day))
        if cfg.max_open_positions is not None and state.open_positions >= cfg.max_open_positions:
            blocks.append(risk_limits.open_positions_block(state.open_positions, cfg.max_open_positions))
        until = cooldown_until(cfg, state)
        if until is not None and cfg.max_consecutive_losses is not None:
            blocks.append(risk_limits.cooldown_block(state.consecutive_losses, cfg.max_consecutive_losses, until))

        daily_limit = cfg.daily_loss_amount()
        if daily_limit is not None and state.daily_pnl <= -daily_limit:
            blocks.append(risk_limits.daily_loss_block(-state.daily_pnl, daily_limit, locked=cfg.daily_loss_lock))
        elif risk_options.lock_holds(cfg, daily_limit, daily_pnl=state.daily_pnl, day_trough=state.day_trough_pnl,
                                     marked=state.daily_loss_marked) and daily_limit is not None:
            # M99 P7: the daily loss lock - the limit was reached earlier today and new entries stay off all day.
            blocks.append(risk_limits.daily_lock_block(state.daily_pnl, daily_limit))
        # M94 R3: the profit give-back stop, only when the trader switched it on (entries only, ADR-0004).
        if cfg.giveback_pct is not None and state.day_peak_pnl is not None:
            from app.risk_engine import giveback
            if state.giveback_reached or giveback.reached(state.day_peak_pnl, state.daily_pnl, cfg.giveback_pct):
                blocks.append(risk_limits.giveback_block(state.day_peak_pnl, state.daily_pnl, cfg.giveback_pct))

        if blocks:
            return self._refused(blocks)
        # M99 P7: the size step-down after losses in a row (the trader's own % of his own size; never above it).
        self._step = risk_options.step_pct(cfg, state.closed_pnls, state.today_pnls)

        risk_amount = cfg.risk_amount()
        # TS1-018: the unit is the contract's lot (a fact); a cash symbol's unit is the organisation's own saved unit, else
        # one share (a fact: a cash share trades in single shares).
        unit = contract_spec.lot_size if contract_spec is not None else (cfg.lot_size or CASH_UNIT)
        typed = float(requested_quantity) if requested_quantity is not None and requested_quantity > 0 else None
        warnings: list[str] = []
        if risk_amount is None:
            # DEF-0 / M64: no risk-based sizing - the trader's own size; the size does not depend on the stop distance (an
            # undefined-risk structure with no stop set sizes too). M68 PR-2: no size of his own - nothing is placed.
            if typed is None and not self.one_lot_if_unsized:
                return RiskDecision(approved=False, reasons=[NEEDS_LOTS])
            quantity = typed if typed is not None else float(unit)
            return self._size_checked(quantity, unit, warnings, typed=True)

        if signal.direction == SignalDirection.SHORT and signal.stop_loss <= 0:
            # M64 RM-2: a short with no stop has no limit to its loss, so risk-based sizing cannot size it - the trader's
            # own lots are used with a WARNING chip (M68 PR-2: none of his own - nothing is placed, "Needs your setting").
            if typed is None and not self.one_lot_if_unsized:
                return RiskDecision(approved=False, reasons=[NEEDS_LOTS])
            quantity = typed if typed is not None else float(unit)
            warnings.append(risk_limits.NO_STOP_WARNING.format(lots=risk_limits.lots_text(quantity / unit if unit else quantity)))
            return self._size_checked(quantity, unit, warnings, typed=True)
        risk_per_unit = abs(signal.entry - signal.stop_loss)
        if risk_per_unit <= 0:
            return self._refused([risk_limits.no_distance_block()])

        raw_qty = risk_amount / risk_per_unit

        if contract_spec is not None and contract_spec.fractional:
            # No such thing as "one lot" of a spot crypto pair - round down to the instrument's
            # own smallest quantity increment instead of flooring to a whole multiple of it.
            increments = int(raw_qty / contract_spec.lot_size)
            quantity = round(increments * contract_spec.lot_size, 8)
        else:
            lots = int(raw_qty // unit)
            quantity = lots * unit

        if quantity <= 0:
            return self._refused([risk_limits.below_one_lot_block(risk_amount, risk_per_unit * float(unit))])

        return self._size_checked(quantity, unit, warnings, typed=False)

    def _size_checked(self, quantity: float, unit: float, warnings: list[str], *, typed: bool) -> RiskDecision:
        """M64: the max lots per order. A size the trader typed above it is refused with the smaller size offered ("place
        N?"); a size risk-based sizing worked out is lowered to it, said in a note (both limits are his own)."""
        limit = self.config.max_lots_per_order
        lot = float(unit) if unit and unit > 0 else 1.0
        # M99 P7: the step-down first (it only lowers the size), then the max lots per order on the stepped size.
        quantity, step_note = risk_options.apply_step(quantity, lot, self._step)
        if step_note:
            warnings.append(step_note)
        if limit is not None and limit > 0 and quantity > limit * lot + 1e-9:
            if typed:
                return self._refused([risk_limits.max_lots_block(int(limit), quantity / lot)], warnings)
            warnings.append(f"Risk-based sizing gave {risk_limits.lots_text(quantity / lot)}; your max lots per order is {limit}, "
                            f"so {risk_limits.lots_text(limit)} {'is' if limit == 1 else 'are'} placed.")
            quantity = float(limit) * lot
        return RiskDecision(approved=True, quantity=quantity, reasons=["Risk checks passed"], warnings=warnings)

    @staticmethod
    def _refused(blocks: list[dict[str, Any]], warnings: list[str] | None = None) -> RiskDecision:
        return RiskDecision(approved=False, reasons=[b["text"] for b in blocks], blocks=blocks, warnings=list(warnings or []))
