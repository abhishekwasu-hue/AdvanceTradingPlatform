"""VISION AUTO-TRADE (owner order "automatic trading on the vision decision", PAPER first): a CHECK read that answers
decision TRADE_NOW places that plan's hedged net-credit option trade by itself, no tap needed.

Owner rule (binding): the vision bot has its OWN setting "Vision mode: PAPER / LIVE" (`vision.auto.mode`), default PAPER,
independent of the account LIVE switch. This module never reads the account switch to choose its mode: it hands its own
mode to the order path (`execute_structure(mode=...)`), so with the account LIVE switch ON a vision trade still goes to
PAPER. A vision trade is LIVE only when the owner sets Vision mode = LIVE himself and the plan is owner-APPROVED (setting
`live_needs_approved_plan`, default ON); the LIVE leg placement (LIMIT entries) is not built yet, so LIVE refuses with the
reason and places nothing.

Entry, per instrument (the read instrument NIFTY and the vision trade instruments, SENSEX): the plan the decision names
(`plan_ref`), its option block (`option` / `options[<instrument>]`), hedged net credit only; the option_fit cross-check on
the live chain (bid for sold, ask for bought; credit, max loss and breakeven recomputed) must agree on method AND numbers,
else a refusal with the reason (no fall-back to another structure); a known event before expiry refuses short premium;
one open vision position per instrument; no entry while another read waits or runs or when the plan changed meanwhile.
Lots from the owner's setting. Wings first, unwind on failure, kill switch, risk caps, approval-only mode and the margin
rules stay those of `execute_structure`. Exits are never blocked (ADR-0004); this module only adds entries.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Mapping

logger = logging.getLogger(__name__)

PAPER, LIVE = "PAPER", "LIVE"
STRATEGY_PREFIX = "amw_vision"          # one strategy id per instrument: "amw_vision_nifty", "amw_vision_sensex"
CREDIT_STRUCTURES = ("Bull Put Spread", "Bear Call Spread", "Iron Condor", "Iron Butterfly")   # hedged net credit
AUTO_KEY = "auto"


@dataclass(frozen=True)
class AutoSettings:
    on: bool = True                              # the owner order: TRADE_NOW places the trade (his setting can stop it)
    mode: str = PAPER                            # owner: "Vision mode", default PAPER, NOT the account LIVE switch
    live_needs_approved_plan: bool = True        # the order point 3, default ON
    exit_on_void: bool = True                    # the order point 4, default ON (the exits come in the next step)


def _off(x: Any) -> bool:
    return x is False or str(x).strip().lower() in ("false", "off", "no", "0")


def parse_auto(raw: Any) -> AutoSettings:
    """`vision.auto` of the stored runner settings; a missing or bad value = the default (PAPER)."""
    v = raw.get("vision") if isinstance(raw, Mapping) else None
    a = v.get(AUTO_KEY) if isinstance(v, Mapping) else None
    a = a if isinstance(a, Mapping) else {}
    mode = LIVE if str(a.get("mode") or "").strip().upper() == LIVE else PAPER
    return AutoSettings(on=not _off(a.get("on")) if "on" in a else True, mode=mode,
                        live_needs_approved_plan=not _off(a.get("live_needs_approved_plan"))
                        if "live_needs_approved_plan" in a else True,
                        exit_on_void=not _off(a.get("exit_on_void")) if "exit_on_void" in a else True)


def strategy_id(instrument: str) -> str:
    return f"{STRATEGY_PREFIX}_{instrument.strip().lower()}"


# ------------------------------------------------------------------ pure checks
def trade_now(answer: Any) -> bool:
    return isinstance(answer, Mapping) and str(((answer.get("decision") or {}).get("action")) or "").upper() == "TRADE_NOW"


def mode_refusal(a: AutoSettings, plan_status: str) -> str | None:
    """Why this Vision mode places nothing now, or None. PAPER trades every plan (approved or not reviewed)."""
    if a.mode == PAPER:
        return None
    if a.live_needs_approved_plan and plan_status != "APPROVED":
        return "Vision mode LIVE trades only an APPROVED plan - this plan is not approved"
    return "Vision mode LIVE: LIVE vision orders are not built yet (PAPER first) - nothing was placed"


def credit_refusal(option: Mapping[str, Any] | None) -> str | None:
    """The method rule: a hedged net-credit structure (both sold and bought legs, sold premium above bought), else why not."""
    from app.option_fit import method as M
    if not isinstance(option, Mapping) or not option.get("legs"):
        return "the TRADE_NOW plan has no option trade for this instrument"
    name = M.canonical(option.get("structure"))
    if name not in CREDIT_STRUCTURES:
        return f"'{option.get('structure')}' is not a hedged net-credit structure"
    legs = [g for g in option["legs"] if isinstance(g, Mapping)]
    acts = {str(g.get("action") or "").upper() for g in legs}
    if acts != {"BUY", "SELL"}:
        return "the structure is not hedged (it needs sold and bought legs)"
    try:
        sold = sum(float(g["price"]) for g in legs if str(g.get("action")).upper() == "SELL")
        bought = sum(float(g["price"]) for g in legs if str(g.get("action")).upper() == "BUY")
    except (KeyError, TypeError, ValueError):
        return None                                   # no prices in the answer: the live re-quote decides below
    return None if sold > bought else "the structure is not a net credit"


def cross_refusal(cross: Mapping[str, Any], result: Mapping[str, Any]) -> str | None:
    """The option_fit cross-check on the live chain: method and numbers must agree (no fall-back to another structure);
    short premium refused with a known event before expiry."""
    if not cross.get("method_ok"):
        return f"method mismatch: {cross.get('method_mismatch') or 'the vision trade is not in the method fit'}"
    if not cross.get("calc_ok"):
        return "calc mismatch on the live re-quote: " + "; ".join(cross.get("calc_mismatch") or [])
    if result.get("event_before_expiry") is True:
        return "a known event falls before the expiry (short premium refused)"
    return None


def exits_of(levels: Any, direction: Any) -> dict[str, dict[str, Any]] | None:
    """The plan's SL (invalidation) and T1 (first projection) on the underlying (scaled for a trade instrument), as the
    position monitor's chart exits. Information for the monitor; exits are never blocked."""
    sides = {"up": ("below", "above"), "down": ("above", "below")}.get(str(direction))
    if sides is None:
        return None
    out: dict[str, dict[str, Any]] = {}
    for side, name, why in zip(sides, ("invalidation", "projection"), ("plan SL", "plan T1")):
        v = getattr(levels, name, None)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[side] = {"level": float(v), "why": why}
    return out or None


# ------------------------------------------------------------------ placement
async def _other_read_busy(s: Any, job_key: str | None) -> bool:
    from app.amw_vision import live_store as S
    return any(isinstance(v, dict) and v.get("status") in ("queued", "running") and k != job_key
               for k, v in await S.rows(s, "q:"))


async def _open_position(s: Any, tenant_id: int, sid: str) -> bool:
    from sqlalchemy import select

    from app.db.models import TradeRecord
    row = await s.scalar(select(TradeRecord.id).where(TradeRecord.tenant_id == tenant_id, TradeRecord.strategy_id == sid,
                                                      TradeRecord.exit_time.is_(None)).limit(1))
    return row is not None


async def place_one(s: Any, user: Any, *, instrument: str, answer: Mapping[str, Any], plan: Mapping[str, Any],
                    a: AutoSettings, lots: int | None, now: datetime, quotes: Any = None, job_key: str | None = None) -> str:
    """One instrument's entry: the Telegram line ("ENTRY placed ..." / "REFUSED ...")."""
    from app.amw_vision import live_store as S
    from app.amw_vision.watcher import ist
    from app.core.enums import SignalDirection
    from app.core.models import Signal
    from app.execution.multileg import execute_structure
    from app.instruments.contracts import ContractResolutionError
    from app.option_fit import order as O
    from app.option_fit import panel as PN
    from app.option_fit import vision as V

    inst = instrument.strip().upper()
    head = f"{inst} vision trade ({a.mode})"
    status = S.check_status(plan)
    why = mode_refusal(a, status)
    if why:
        return f"REFUSED {head}: {why}"
    idx, vplan = V.pick_plan(answer)
    why = credit_refusal(PN.vision_option(vplan, inst))
    if why:
        return f"REFUSED {head}: {why}"
    sid = strategy_id(inst)
    if await _open_position(s, int(user.tenant_id), sid):
        return f"REFUSED {head}: a vision position is already open on {inst} (one at a time)"
    if await _other_read_busy(s, job_key):
        return f"REFUSED {head}: another vision read is waiting or running - no entry until it is done"
    cur = await S.current_plan(s)
    if cur is None or cur.get("id") != plan.get("id"):
        return f"REFUSED {head}: the plan changed while this read ran"
    got = await PN.compute(s, int(user.tenant_id), inst, now, answer=answer)
    if isinstance(got, str):
        return f"REFUSED {head}: {PN.note_for(got, inst)}"
    why = cross_refusal(got.cross, got.result)
    if why:
        return f"REFUSED {head}: {why}"
    row = O.chosen(got.result, got.cross)
    direction = (got.result.get("view") or {}).get("direction")
    side = SignalDirection.LONG if direction == "up" else SignalDirection.SHORT
    try:
        structure = await O.resolve(s, inst, row or {}, direction=side, today=ist(now).date())
    except ContractResolutionError as exc:
        return f"REFUSED {head}: contract not resolved: {exc}"
    if not hasattr(structure, "legs"):
        return f"REFUSED {head}: one-leg trades are not vision credit structures"
    ref = str(((answer.get("decision") or {}).get("plan_ref")) or idx)
    signal = Signal(symbol=structure.underlying_symbol, strategy_id=sid, strategy_name="AMW vision", direction=side,
                    timestamp=now, reasons=[f"Vision CHECK TRADE_NOW, plan {ref}: {row.get('structure')}"])
    result = await execute_structure(
        s, user, mode=a.mode,                     # the vision bot's OWN mode - never the account LIVE switch
        strategy_id=sid, signal=signal, structure=structure, rules=O.structure_rules(max_lots=lots),
        target_credit_pct=None, stop_credit_pct=None, idempotency_key=f"vision:{plan.get('id')}:{ref}:{inst}",
        broker=None, quote_broker=quotes, chart_exits=exits_of(got.levels, direction))
    if not result.executed:
        return f"REFUSED {head}: " + ("; ".join(result.reasons) or "the structure was refused")
    m = row.get("metrics") or {}
    legs = ", ".join(f"{'Sell' if g.side == 'SHORT' else 'Buy'} {g.contract.tradingsymbol}" for g in structure.legs)
    lv = got.levels
    return (f"ENTRY placed {head}: {row.get('structure')} - {legs}; lots {lots or 'per your risk'}; credit "
            f"{m.get('net_per_lot')} a lot; max loss {m.get('max_loss_per_lot')} a lot; SL {getattr(lv, 'invalidation', None)}"
            f" · T1 {getattr(lv, 'projection', None)} (underlying)")


async def on_check(s: Any, user: Any, *, answer: Any, plan: Mapping[str, Any] | None, raw_settings: Any,
                   instruments: tuple[str, ...], lots: int | None, now: datetime, quotes: Any = None,
                   job_key: str | None = None) -> list[str]:
    """After a CHECK read: TRADE_NOW -> one entry per instrument (lines for Telegram); anything else -> nothing."""
    a = parse_auto(raw_settings)
    if not a.on or plan is None or not trade_now(answer):
        return []
    out = []
    for inst in instruments:
        try:
            out.append(await place_one(s, user, instrument=inst, answer=answer, plan=plan, a=a, lots=lots, now=now,
                                       quotes=quotes, job_key=job_key))
        except Exception as exc:                    # one instrument's failure never stops the other or the read
            logger.exception("vision auto-trade %s failed", inst)
            out.append(f"REFUSED {inst} vision trade ({a.mode}): {type(exc).__name__}")
    return out


__all__ = ["AutoSettings", "LIVE", "PAPER", "credit_refusal", "cross_refusal", "exits_of", "mode_refusal", "on_check",
           "parse_auto", "place_one", "strategy_id", "trade_now"]
