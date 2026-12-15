"""OPT-FIT P3: the structure Approve would take -> the order path's own legs (order 16: "Approve takes the vision structure
when the cross-check passes, else option_fit's top"; the legs placed are exactly the legs shown - panel = Telegram =
executor parity).

- `chosen`: the ranked row the cross-check names (`approve_structure`), else None (nothing fits: no proposal).
- `executor_strategy`: the executor's strategy for a method structure. A structure the executor already knows under the
  same shape (the four winged credit structures, the written / bought straddles and strangles) keeps that name, so the
  executor's own economics, holding and exit rules apply; every other several-leg structure is a CUSTOM leg set, priced
  off its expiry payoff. A one-leg structure is not a structure: it goes the single-option path the bot's OPTION
  instrument already uses (`resolve` returns a ResolvedContract).
- `resolve`: each leg -> the instrument master's contract at exactly that strike, right and expiry; nothing is
  re-chosen. A missing contract raises ContractResolutionError (nothing is proposed).

No sizing here: the number of lots comes from the owner's own settings when the order is placed (execute_structure /
execute_signal_for_user read the bot's lots, else his Position size). Pure apart from the master lookups.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any

from app.core.enums import InstrumentKind, OptionPosition, OptionStrategy, OrderSide, SignalDirection
from app.instruments import master
from app.instruments.contracts import ContractResolutionError, ContractRules, ResolvedContract
from app.instruments.spreads import MAX_CUSTOM_LEGS, ResolvedLeg, ResolvedStructure

# The method structures the executor knows under the same shape (app/core/enums.py OptionStrategy).
SAME_SHAPE: dict[str, OptionStrategy] = {
    "Bull Put Spread": OptionStrategy.BULL_PUT_SPREAD,
    "Bear Call Spread": OptionStrategy.BEAR_CALL_SPREAD,
    "Iron Condor": OptionStrategy.IRON_CONDOR,
    "Iron Butterfly": OptionStrategy.IRON_BUTTERFLY,
    "Short Straddle": OptionStrategy.SHORT_STRADDLE,
    "Short Strangle": OptionStrategy.SHORT_STRANGLE,
    "Long Straddle": OptionStrategy.LONG_STRADDLE,
    "Long Strangle": OptionStrategy.LONG_STRANGLE,
}


def chosen(result: Mapping[str, Any], cross: Mapping[str, Any]) -> dict[str, Any] | None:
    """The ranked structure Approve would take (the cross-check's `approve_structure`), or None."""
    name = cross.get("approve_structure")
    if not name:
        return None
    return next((dict(r) for r in result.get("structures") or [] if r.get("structure") == name), None)


def executor_strategy(name: str, legs: Sequence[Mapping[str, Any]]) -> OptionStrategy | None:
    """None for a one-leg structure (the single-option path), else the executor's strategy."""
    if len(legs) < 2:
        return None
    return SAME_SHAPE.get(name, OptionStrategy.CUSTOM)


def _expiry(raw: Any) -> date:
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    try:
        return datetime.strptime(str(raw)[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError) as exc:
        raise ContractResolutionError(f"The leg's expiry is not a date ({raw!r})") from exc


def _width(legs: Sequence[ResolvedLeg]) -> float:
    """The widest distance between a sold and a bought strike of one right (a winged structure's wing); 0 without."""
    out = 0.0
    for right in ("CE", "PE"):
        shorts = [float(l.contract.strike or 0) for l in legs if l.contract.right == right and l.role == "SHORT"]
        longs = [float(l.contract.strike or 0) for l in legs if l.contract.right == right and l.role == "LONG"]
        for s in shorts:
            for b in longs:
                out = max(out, abs(s - b))
    return round(out, 2)


async def _contract(session: Any, symbol: str, leg: Mapping[str, Any], *, direction: SignalDirection, today: date,
                    single: bool) -> ResolvedContract:
    right = str(leg.get("option_type") or "").upper()
    if right not in ("CE", "PE"):
        raise ContractResolutionError(f"The leg's right is not CE / PE ({leg.get('option_type')!r})")
    expiry, strike = _expiry(leg.get("expiry")), float(leg["strike"])
    underlying = master.underlying_of(symbol)
    record = await master.find_option(session, underlying, expiry, strike, right)
    if record is None:
        raise ContractResolutionError(f"{underlying} {strike:g} {right} {expiry} is not in the instrument master - is it synced?")
    sell = str(leg.get("direction") or "").upper() == "SELL"
    return ResolvedContract(
        kind=InstrumentKind.OPTION, underlying=underlying, underlying_symbol=master.INDEX_SYMBOLS.get(underlying, underlying),
        tradingsymbol=record.tradingsymbol, exchange=record.exchange, instrument_key=record.instrument_key,
        lot_size=int(record.lot_size or 1), tick_size=float(record.tick_size or 0.05), expiry=record.expiry or expiry,
        strike=record.strike, right=right, entry_side=OrderSide.SELL if sell else OrderSide.BUY,
        # A single option keeps the signal's direction (a sold put on an up read); a structure leg is its own side.
        trade_direction=direction if single else (SignalDirection.SHORT if sell else SignalDirection.LONG),
        position=OptionPosition.WRITE if sell else OptionPosition.BUY, resolved_for=today)


async def resolve(session: Any, symbol: str, row: Mapping[str, Any], *, direction: SignalDirection,
                  today: date) -> ResolvedStructure | ResolvedContract:
    """The chosen row's legs as the order path places them. Raises ContractResolutionError (nothing proposed)."""
    legs = [g for g in row.get("legs") or [] if isinstance(g, Mapping)]
    if not legs:
        raise ContractResolutionError("The structure has no legs")
    if len(legs) > MAX_CUSTOM_LEGS:
        raise ContractResolutionError(f"The structure has {len(legs)} legs; one basket takes at most {MAX_CUSTOM_LEGS}")
    strategy = executor_strategy(str(row.get("structure") or ""), legs)
    if strategy is None:
        return await _contract(session, symbol, legs[0], direction=direction, today=today, single=True)
    resolved: list[ResolvedLeg] = []
    seen: set[str] = set()
    for leg in legs:
        c = await _contract(session, symbol, leg, direction=direction, today=today, single=False)
        if c.tradingsymbol in seen:
            raise ContractResolutionError(f"Two legs are the same contract {c.tradingsymbol}")
        seen.add(c.tradingsymbol)
        ratio = int(leg.get("lots") or 1)
        resolved.append(ResolvedLeg("SHORT" if c.entry_side == OrderSide.SELL else "LONG", c, max(ratio, 1)))
    first = resolved[0].contract
    return ResolvedStructure(strategy=strategy, legs=resolved, underlying_symbol=first.underlying_symbol,
                             lot_size=first.lot_size, expiry=min(l.contract.expiry for l in resolved),
                             width_points=_width(resolved), notes=[f"{row.get('structure')}: the method fit's legs"])


def single_rules(contract: ResolvedContract, *, max_lots: int | None, premium_stop_pct: float | None) -> ContractRules:
    """The single-option path's rules for a one-leg structure: its side and the bot's lots. Owner order EXIT-ONLY:
    `premium_stop_pct` is accepted for the callers and ignored - no premium floor / ceiling of any kind."""
    del premium_stop_pct
    return ContractRules(kind=InstrumentKind.OPTION, position=contract.position, max_lots=max_lots, premium_stop_pct=None)


def structure_rules(*, max_lots: int | None) -> ContractRules:
    """execute_structure's rules: only the lots ceiling is read from them (the legs are already exact)."""
    return ContractRules(kind=InstrumentKind.OPTION, max_lots=max_lots)


__all__ = ["SAME_SHAPE", "chosen", "executor_strategy", "resolve", "single_rules", "structure_rules"]
