"""VISION AUTO-TRADE (owner order "automatic trading on the vision decision", PAPER first): a CHECK read that answers
decision TRADE_NOW places that plan's hedged net-credit option trade by itself, no tap needed.

Owner rules (binding):
- Vision mode: the vision bot has its OWN setting "Vision mode: PAPER / LIVE" (`vision.auto.mode`), default PAPER,
  independent of the account LIVE switch. This module never reads the account switch to choose its mode: it hands its own
  mode to the order path (`execute_structure(mode=...)`), so with the account LIVE switch ON a vision trade still goes to
  PAPER. LIVE only when the owner sets Vision mode = LIVE himself and the plan is owner-APPROVED (setting
  `live_needs_approved_plan`, default ON). LIVE (owner "Live cha part bandhun ghe"): the SAME order path with his own
  broker session (`live_broker`), entry legs as LIMIT orders at his own price-protection band (`entry_limit`), exits at
  market by the position monitor; every LIVE gate first - the account LIVE switch and the owner-organisation rule
  (`live_switch.live_refusal`), a usable broker session of his own, the broker not switched off by the platform, the
  account ACTIVE; the broker-uncertain flag, kill switch and risk caps are `execute_structure`'s.
- ONE trade (AT answers): the plan is read from NIFTY; the code chooses ONE instrument and expiry by the real exchange
  expiry dates (operational rule, setting `expiry_cutoff`, default 14:00 IST) - `choose_expiry`. SENSEX: the levels are
  mapped by the NIFTY / SENSEX LTP ratio and the strikes come from the SENSEX chain (option_fit's panel). At most ONE open
  vision position in total.
- Approval-only / "Ask me first" stays for his other bots but not for the vision path (origin "vision"): PAPER =
  automatic entry; LIVE = automatic entry only on an owner-APPROVED plan.
- Credit slippage (setting `credit_slippage_pct`, default 20): refuse when the live re-quoted net credit is more than that %
  below the credit the vision answer used.
- Timing: every entry logs the pattern bar close -> CHECK answer -> fill times (averages in the weekly report).

Refusals (each one Telegram line, nothing placed): no TRADE_NOW option for the chosen instrument, not a hedged net credit,
the vision answer's own calc mismatch, option_fit method mismatch on the live chain (no fall-back to another structure),
the credit slippage, a known event before expiry, a vision position already open, another read waiting / running, the plan
changed meanwhile, and every gate of `execute_structure` (kill switch, risk caps). Lots from the owner's setting. Wings
first and the unwind are `execute_structure`'s. Exits are never blocked (ADR-0004); this module only adds entries.
"""
from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from typing import Any

logger = logging.getLogger(__name__)

PAPER, LIVE = "PAPER", "LIVE"
READ = "NIFTY"
TRADE = "SENSEX"
STRATEGY_ID = "amw_vision"               # ONE vision position in total (owner AT-Q3 answer)
CREDIT_STRUCTURES = ("Bull Put Spread", "Bear Call Spread", "Iron Condor", "Iron Butterfly")   # hedged net credit
AUTO_KEY = "auto"
VISION, ENGINE = "vision", "engine"     # AMW-FALLBACK: who read the plan of a CHECK (the engine only while the AI is unavailable)
ENGINE_TAG = "ENGINE READ (AI unavailable)"
DEFAULT_CUTOFF = time(14, 0)
DEFAULT_SLIPPAGE_PCT = 20.0
T1_HALF, T2_FULL = "T1_HALF", "T2_FULL"    # owner AT-Q4: (A) T1 half, rest T2 (DEFAULT); (B) T2 full
EXIT_PLANS = (T1_HALF, T2_FULL)
DEFAULT_PROFIT_CAP_PCT = 90.0             # owner: "full exit at % of credit" - all lots close at 90 % of the credit captured
SETTINGS_TEXT = ("Vision mode PAPER: a CHECK TRADE_NOW is entered automatically. Vision mode LIVE: entered automatically "
                 "only on a plan you APPROVED. Your account \"Ask me first\" setting applies to your other bots, not to "
                 "the vision bot. LIVE entries go as LIMIT orders; exits at market.")


@dataclass(frozen=True)
class AutoSettings:
    on: bool = True                              # the owner order: TRADE_NOW places the trade (his setting can stop it)
    mode: str = PAPER                            # owner: "Vision mode", default PAPER, NOT the account LIVE switch
    live_needs_approved_plan: bool = True        # the order point 3, default ON
    exit_on_void: bool = True                    # the order point 4, default ON (the exits come in the next step)
    credit_slippage_pct: float = DEFAULT_SLIPPAGE_PCT
    expiry_cutoff: time = DEFAULT_CUTOFF
    premium_stop_pct: float | None = None        # the owner's own premium SL on the credit (% of it); None = off
    premium_target_pct: float | None = None      # the owner's own premium target on the credit; None = off
    exit_plan: str = T1_HALF                     # owner AT-Q4: T1_HALF (default) or T2_FULL
    profit_cap_pct: float = DEFAULT_PROFIT_CAP_PCT   # owner: all lots close once this % of the entry credit is captured


def _opt_pct(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if 0 < v < 1000 else None


def _cap(x: Any) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return DEFAULT_PROFIT_CAP_PCT
    return v if 0 < v <= 100 else DEFAULT_PROFIT_CAP_PCT


def _off(x: Any) -> bool:
    return x is False or str(x).strip().lower() in ("false", "off", "no", "0")


def _flag(a: Mapping[str, Any], key: str) -> bool:
    return not _off(a.get(key)) if key in a else True


def _cutoff(x: Any) -> time:
    try:
        h, m = str(x).strip().split(":")
        return time(int(h), int(m))
    except (AttributeError, TypeError, ValueError):
        return DEFAULT_CUTOFF


def _pct(x: Any) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return DEFAULT_SLIPPAGE_PCT
    return v if 0 <= v <= 100 else DEFAULT_SLIPPAGE_PCT


def parse_auto(raw: Any) -> AutoSettings:
    """`vision.auto` of the stored runner settings; a missing or bad value = the default (PAPER, 20 %, 14:00)."""
    v = raw.get("vision") if isinstance(raw, Mapping) else None
    a = v.get(AUTO_KEY) if isinstance(v, Mapping) else None
    a = a if isinstance(a, Mapping) else {}
    mode = LIVE if str(a.get("mode") or "").strip().upper() == LIVE else PAPER
    return AutoSettings(on=_flag(a, "on"), mode=mode, live_needs_approved_plan=_flag(a, "live_needs_approved_plan"),
                        exit_on_void=_flag(a, "exit_on_void"),
                        credit_slippage_pct=_pct(a.get("credit_slippage_pct", DEFAULT_SLIPPAGE_PCT)),
                        expiry_cutoff=_cutoff(a.get("expiry_cutoff")) if a.get("expiry_cutoff") else DEFAULT_CUTOFF,
                        premium_stop_pct=_opt_pct(a.get("premium_stop_pct")),
                        premium_target_pct=_opt_pct(a.get("premium_target_pct")),
                        exit_plan=T2_FULL if str(a.get("exit_plan") or "").strip().upper() == T2_FULL else T1_HALF,
                        profit_cap_pct=_cap(a.get("profit_cap_pct")))


# ------------------------------------------------------------------ the expiry choice (operational rule, pure)
def choose_expiry(now_ist: datetime, nifty: Sequence[date], sensex: Sequence[date], cutoff: time) -> tuple[str, date] | None:
    """The ONE instrument + expiry of the trade (owner AT answers), by the real exchange expiry dates:
    an expiry counts until its own day's cut-off. Before the NIFTY weekly expiry day's cut-off -> NIFTY current weekly;
    from then until the SENSEX expiry day's cut-off -> SENSEX current weekly; after that -> NIFTY next weekly. (On the
    NIFTY expiry day before the cut-off: NIFTY current.) Owner AT-Q5: final."""
    t = now_ist.replace(tzinfo=None)

    def first(exps: Sequence[date]) -> date | None:
        return next((e for e in sorted(exps) if t < datetime.combine(e, cutoff)), None)
    n, s = first(nifty), first(sensex)
    if s is not None and (n is None or s < n):
        return TRADE, s
    return (READ, n) if n is not None else None


async def chosen_expiry(session: Any, now: datetime, cutoff: time) -> tuple[str, date] | None:
    from app.amw_vision.watcher import ist
    from app.instruments import master
    today = ist(now).date()
    return choose_expiry(ist(now), await master.expiries(session, READ, on_or_after=today),
                         await master.expiries(session, TRADE, on_or_after=today), cutoff)


# ------------------------------------------------------------------ pure checks
def trade_now(answer: Any) -> bool:
    return isinstance(answer, Mapping) and str(((answer.get("decision") or {}).get("action")) or "").upper() == "TRADE_NOW"


def mode_refusal(a: AutoSettings, plan_status: str) -> str | None:
    """Why this Vision mode places nothing now, or None. PAPER trades every plan (approved or not reviewed)."""
    if a.mode == PAPER:
        return None
    if a.live_needs_approved_plan and plan_status != "APPROVED":
        return "Vision mode LIVE trades only an APPROVED plan - this plan is not approved"
    return None


async def live_broker(s: Any, user: Any, now: datetime) -> tuple[Any, int | None, str | None]:
    """(broker adapter, broker account id, refusal) for a LIVE vision entry, read fresh just before the order: the account
    LIVE switch and the owner-organisation rule (B1), his OWN usable broker session (the owner's, as the vision reads
    use), the broker not switched off by the platform operator, its account ACTIVE. Any refusal = nothing is sent."""
    from app.accounts.service import ensure_account_for_credential
    from app.brokers.token_lifecycle import build_adapter
    from app.market_lake.intraday_history import owner_session
    from app.platform import controls as platform_controls
    from app.platform import live_switch
    tid = int(user.tenant_id)
    why = await live_switch.live_refusal(s, tid)
    if why:
        return None, None, why
    got = await owner_session(s, tid, now, user_id=getattr(user, "id", None))
    if got is None:
        return None, None, "no usable broker session of yours - log in again on the Broker page"
    record = got[1]
    if (record.broker_name or "").lower() in (await platform_controls.status(s))["disabled_brokers"]:
        return None, None, f"broker {record.broker_name} is switched off by the platform operator"
    account = await ensure_account_for_credential(s, record)
    if account.status != "ACTIVE":
        return None, account.id, f"broker account {account.display_name} is {account.status}"
    return build_adapter(record), account.id, None


def _legs(option: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [g for g in option.get("legs") or [] if isinstance(g, Mapping)]


def vision_credit(option: Mapping[str, Any]) -> float | None:
    """The net credit a lot the vision answer used: its `net_per_lot`, else sold minus bought leg prices."""
    try:
        v = float(option.get("net_per_lot"))
        return abs(v)
    except (TypeError, ValueError):
        pass
    try:
        legs = _legs(option)
        return (sum(float(g["price"]) for g in legs if str(g.get("action")).upper() == "SELL")
                - sum(float(g["price"]) for g in legs if str(g.get("action")).upper() == "BUY"))
    except (KeyError, TypeError, ValueError):
        return None


def engine_option(row: Mapping[str, Any] | None) -> dict | None:
    """option_fit's ranked row in the vision option's shape (structure, legs with action, net_per_lot) for credit_refusal."""
    if not isinstance(row, Mapping):
        return None
    legs = [{"action": g.get("direction"), "price": g.get("premium")} for g in row.get("legs") or [] if isinstance(g, Mapping)]
    return {"structure": row.get("structure"), "legs": legs, "net_per_lot": (row.get("metrics") or {}).get("net_per_lot")}


def credit_refusal(option: Mapping[str, Any] | None) -> str | None:
    """The method rule: a hedged net-credit structure (both sold and bought legs, sold premium above bought), else why not."""
    from app.option_fit import method as M
    if not isinstance(option, Mapping) or not option.get("legs"):
        return "the TRADE_NOW plan has no option trade for the chosen expiry"
    name = M.canonical(option.get("structure"))
    if name not in CREDIT_STRUCTURES:
        return f"'{option.get('structure')}' is not a hedged net-credit structure"
    if {str(g.get("action") or "").upper() for g in _legs(option)} != {"BUY", "SELL"}:
        return "the structure is not hedged (it needs sold and bought legs)"
    c = vision_credit(option)
    return "the structure is not a net credit" if c is not None and c <= 0 else None


def check_refusal(cross: Mapping[str, Any], result: Mapping[str, Any], *, calc_lines: Sequence[str],
                  vision: float | None, live: float | None, slippage_pct: float) -> str | None:
    """The option_fit cross-check: the vision answer's own arithmetic (its calc mismatch lines), the method fit on the
    live chain (no fall-back to another structure), the credit slippage (live re-quote vs the vision's credit), and short
    premium with a known event before expiry."""
    if calc_lines:
        return "calc mismatch in the vision answer: " + "; ".join(calc_lines)
    if not cross.get("method_ok"):
        return f"method mismatch: {cross.get('method_mismatch') or 'the vision trade is not in the method fit'}"
    if vision is not None and vision > 0:
        if live is None:
            return "the live re-quote gave no net credit"
        if live < vision * (1 - slippage_pct / 100.0):
            drop = (1 - live / vision) * 100.0
            return (f"credit slippage: live net credit {live:g} is {drop:.0f} % below the vision's {vision:g} "
                    f"(your limit {slippage_pct:g} %)")
    if result.get("event_before_expiry") is True:
        return "a known event falls before the expiry (short premium refused)"
    return None


def exits_of(levels: Any, direction: Any) -> dict[str, dict[str, Any]] | None:
    """The plan's SL (invalidation) and T1 (first projection) on the underlying (scaled for SENSEX), as the position
    monitor's chart exits. Information for the monitor; exits are never blocked. (Kept for the read levels; the entry
    uses `book_exits`, owner AT-Q4.)"""
    sides = {"up": ("below", "above"), "down": ("above", "below")}.get(str(direction))
    if sides is None:
        return None
    out: dict[str, dict[str, Any]] = {}
    for side, name, why in zip(sides, ("invalidation", "projection"), ("plan SL", "plan T1")):
        v = getattr(levels, name, None)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[side] = {"level": float(v), "why": why}
    return out or None


def book_levels(vplan: Mapping[str, Any] | None) -> tuple[float | None, float | None, float | None]:
    """(SL, T1, T2) of the vision plan as the model wrote them on the read instrument (prompt section 8b / 8e): SL = the
    plan's stop ("stop" / "sl" / "stop_loss" - the REZ SL when there is a REZ), else its invalidation; T1 / T2 = its first
    two book projections, nearest first."""
    from app.option_fit.vision import price_of
    p = vplan or {}
    sl = next((x for x in (price_of(p.get(k)) for k in ("stop", "sl", "stop_loss", "invalidation")) if x is not None), None)
    proj = [x for x in (price_of(v) for v in (p.get("projections") or [])) if x is not None]
    return sl, (proj[0] if proj else None), (proj[1] if len(proj) > 1 else None)


def book_exits(vplan: Mapping[str, Any] | None, direction: Any, plan: str, k: float = 1.0,
               cap_pct: float | None = DEFAULT_PROFIT_CAP_PCT) -> tuple[dict[str, dict[str, Any]] | None, dict[str, Any] | None]:
    """Owner AT-Q4: (chart exits, the T1-half step) on the trade instrument (levels x `k`, the SENSEX / NIFTY ratio).
    Both plans: the SL closes all, and the last target closes what is left - T2, or T1 when the plan has no T2 (AT-Q8).
    Plan T1_HALF with a T2: at T1 half the lots close and the rest's stop moves to cost (`vision_exit_plan`). Both plans:
    the profit cap (owner) - all remaining lots close once `cap_pct` % of the entry credit is captured."""
    sides = {"up": ("below", "above"), "down": ("above", "below")}.get(str(direction))
    if sides is None:
        return None, None
    sl, t1, t2 = (None if x is None else round(x * k, 2) for x in book_levels(vplan))
    out: dict[str, dict[str, Any]] = {}
    if sl is not None:
        out[sides[0]] = {"level": sl, "why": "plan SL"}
    last = t2 if t2 is not None else t1
    if last is not None:
        out[sides[1]] = {"level": last, "why": "plan T2" if t2 is not None else "plan T1"}
    half = plan == T1_HALF and t1 is not None and t2 is not None
    step: dict[str, Any] = {"plan": T1_HALF if half else T2_FULL, "t1": t1 if half else None, "side": sides[1], "t1_done": False,
                            "cap_pct": cap_pct}
    return out or None, step


def _ratio(vplan: Mapping[str, Any] | None, trade: Any) -> float:
    """Trade-instrument level per read-instrument level: the plan's own invalidation / first projection against the same
    level option_fit mapped for the trade instrument (1 for NIFTY; the LTP ratio for SENSEX)."""
    from app.option_fit.vision import price_of
    p = vplan or {}
    for raw, name in ((p.get("invalidation"), "invalidation"), (p.get("projections"), "projection")):
        a, b = price_of(raw), getattr(trade, name, None)
        if a and isinstance(b, (int, float)) and not isinstance(b, bool):
            return float(b) / float(a)
    return 1.0


def timing(bar: Any, answered: datetime, filled: datetime, minutes: int = 5) -> dict[str, float] | None:
    """Seconds from the pattern bar's close (its start + 5 minutes) to the CHECK answer and to the fill."""
    from app.amw_vision.watcher import ist
    if not bar:
        return None
    try:
        close = ist(bar) + timedelta(minutes=minutes)
    except (TypeError, ValueError):
        return None
    return {"to_answer_s": round((answered - close).total_seconds(), 1), "to_fill_s": round((filled - close).total_seconds(), 1)}


# ------------------------------------------------------------------ placement
async def _other_read_busy(s: Any, job_key: str | None) -> bool:
    from app.amw_vision import live_store as S
    return any(isinstance(v, dict) and v.get("status") in ("queued", "running") and k != job_key
               for k, v in await S.rows(s, "q:"))


async def _open_position(s: Any, tenant_id: int) -> bool:
    from sqlalchemy import select

    from app.db.models import TradeRecord
    row = await s.scalar(select(TradeRecord.id).where(TradeRecord.tenant_id == tenant_id, TradeRecord.strategy_id == STRATEGY_ID,
                                                      TradeRecord.exit_time.is_(None)).limit(1))
    return row is not None


async def place(s: Any, user: Any, *, choice: tuple[str, date], answer: Mapping[str, Any], plan: Mapping[str, Any],
                a: AutoSettings, lots: int | None, now: datetime, calc: Mapping[Any, Sequence[str]] | None = None,
                quotes: Any = None, job_key: str | None = None, pattern: Mapping[str, Any] | None = None,
                source: str = VISION) -> str:
    """The ONE trade's entry: the Telegram line ("ENTRY placed ..." / "REFUSED ...").
    AMW-FALLBACK (owner D2): `source` ENGINE = the engine read stands in while the AI is unavailable - always PAPER (never
    LIVE, whatever his Vision mode), the structure is option_fit's own method pick on the engine read's levels (there is
    no model trade to cross-check), then the same checks: hedged net credit, one position, no other read, plan unchanged,
    the event before expiry and every execute_structure gate. The trade's group carries read_source "engine"."""
    from app.amw_vision import live_store as S
    from app.amw_vision.watcher import ist
    from app.core.enums import SignalDirection
    from app.core.models import Signal
    from app.execution.approval import ORIGIN_VISION
    from app.execution.multileg import execute_structure
    from app.instruments.contracts import ContractResolutionError
    from app.option_fit import order as O
    from app.option_fit import panel as PN
    from app.option_fit import vision as V

    answered = datetime.now(now.tzinfo) if now.tzinfo else now   # the CHECK answer is in hand
    engine = source == ENGINE
    if engine:
        a = replace(a, mode=PAPER)               # D2: an engine read trades PAPER only
    inst, expiry = choice
    head = f"vision trade {inst} {expiry.isoformat()} ({a.mode}{', ' + ENGINE_TAG if engine else ''})"
    why = mode_refusal(a, S.check_status(plan))
    if why:
        return f"REFUSED {head}: {why}"
    idx, vplan = V.pick_plan(answer)
    option = PN.vision_option(vplan, inst)
    why = None if engine else credit_refusal(option)
    if why:
        return f"REFUSED {head}: {why}"
    if await _open_position(s, int(user.tenant_id)):
        return f"REFUSED {head}: a vision position is already open (one at a time)"
    if await _other_read_busy(s, job_key):
        return f"REFUSED {head}: another vision read is waiting or running - no entry until it is done"
    cur = await S.current_plan(s)
    if cur is None or cur.get("id") != plan.get("id"):
        return f"REFUSED {head}: the plan changed while this read ran"
    got = await PN.compute(s, int(user.tenant_id), inst, now, answer=answer, expiry=expiry)
    if isinstance(got, str):
        return f"REFUSED {head}: {PN.note_for(got, inst)}"
    if engine:                                    # the method's own pick on the engine levels (no model trade)
        row = O.chosen(got.result, got.cross)
        option = engine_option(row)
        why = credit_refusal(option) if row is not None else "no method structure fits the engine read"
        if why:
            return f"REFUSED {head}: {why}"
        cross, calc_lines, vision = {"method_ok": True}, [], None
    else:
        row = next((r for r in got.result.get("structures") or [] if got.cross.get("method_ok")
                    and r.get("structure") == (got.cross.get("option_fit") or {}).get("structure")), None)
        cross, calc_lines = got.cross, list((calc or {}).get(idx) or (calc or {}).get(str(idx)) or [])
        vision = vision_credit(option)
    live = (row or {}).get("metrics", {}).get("net_per_lot")
    why = check_refusal(cross, got.result, calc_lines=calc_lines, vision=vision,
                        live=abs(float(live)) if isinstance(live, (int, float)) else None, slippage_pct=a.credit_slippage_pct)
    if why or row is None:
        return f"REFUSED {head}: {why or 'no method structure matches the vision trade'}"
    direction = (got.result.get("view") or {}).get("direction")
    side = SignalDirection.LONG if direction == "up" else SignalDirection.SHORT
    try:
        structure = await O.resolve(s, inst, row, direction=side, today=ist(now).date())
    except ContractResolutionError as exc:
        return f"REFUSED {head}: contract not resolved: {exc}"
    if not hasattr(structure, "legs"):
        return f"REFUSED {head}: one-leg trades are not vision credit structures"
    ref = str(((answer.get("decision") or {}).get("plan_ref")) or idx)
    broker, account_id = None, None
    if a.mode == LIVE:                            # read fresh right before the order: the switch may have changed
        broker, account_id, why = await live_broker(s, user, now)
        if why:
            return f"REFUSED {head}: {why}"
    chart, step = book_exits(vplan, direction, a.exit_plan, k=_ratio(vplan, got.levels), cap_pct=a.profit_cap_pct)
    signal = Signal(symbol=structure.underlying_symbol, strategy_id=STRATEGY_ID, strategy_name="AMW vision", direction=side,
                    timestamp=now, reasons=[f"{ENGINE_TAG}: engine signal, plan {ref}: {row.get('structure')}" if engine
                                            else f"Vision CHECK TRADE_NOW, plan {ref}: {row.get('structure')}"])
    result = await execute_structure(
        s, user, mode=a.mode,                     # the vision bot's OWN mode - never the account LIVE switch
        strategy_id=STRATEGY_ID, signal=signal, structure=structure, rules=O.structure_rules(max_lots=lots),
        target_credit_pct=a.premium_target_pct, stop_credit_pct=a.premium_stop_pct, idempotency_key=f"{source}:{plan.get('id')}:{ref}:{job_key or now.isoformat()}",   # one per CHECK read
        broker=broker, account_id=account_id, quote_broker=quotes, origin=ORIGIN_VISION, chart_exits=chart, exit_plan=step,
        entry_limit=a.mode == LIVE, read_source=ENGINE if engine else None)
    if not result.executed:
        if result.trades:                         # SE-7 INCOMPLETE: some legs filled - real positions, never "refused"
            got_legs = ", ".join(f"{_side(x)} {x.symbol} @ {float(x.entry_price):g}" for x in result.trades)
            return (f"PARTIAL ENTRY {head}: {len(result.trades)} of {len(structure.legs)} legs filled ({got_legs}) - "
                    + ("; ".join(result.reasons[-1:]) or "the rest was not filled"))
        return f"REFUSED {head}: " + ("; ".join(result.reasons) or "the structure was refused")
    filled = datetime.now(now.tzinfo) if now.tzinfo else now
    t = timing((pattern or {}).get("bar"), answered, filled)
    if t is not None:
        await S.count_entry(s, ist(now).date(), t)
        logger.info("vision auto-trade timing: pattern bar close -> CHECK answer %.0f s, -> fill %.0f s",
                    t["to_answer_s"], t["to_fill_s"])
    return entry_line(head, str(row.get("structure")), result.trades, row.get("metrics") or {}, vision_credit(option),
                      levels_line(vplan, _ratio(vplan, got.levels)), await entry_margin(quotes, result.trades), inst,
                      vision_word="engine" if engine else "vision")


def _side(trade: Any) -> str:
    return "Sell" if str(getattr(trade, "leg_role", "") or "").upper() == "SHORT" else "Buy"


def entry_line(head: str, structure: str, trades: Sequence[Any], metrics: Mapping[str, Any], vision: float | None,
               levels: str, margin: float | None, inst: str, vision_word: str = "vision") -> str:
    """Order point 5: ENTRY placed (mode, structure, strikes with their fills, lots, credit, margin, SL, T1-T3)."""
    import json
    meta: dict = {}
    if trades:
        try:
            meta = json.loads(trades[0].group_meta or "{}")
        except ValueError:
            meta = {}
    lots = meta.get("lots")
    credit = sum((1 if _side(x) == "Sell" else -1) * float(x.entry_price) * float(x.quantity) for x in trades)
    fills = ", ".join(f"{_side(x)} {x.symbol} @ {float(x.entry_price):g}" for x in trades)
    per_lot = f"{credit / float(lots):,.2f}" if isinstance(lots, (int, float)) and lots else "n/a"
    return (f"ENTRY placed {head}: {structure} - {fills}; lots {lots if lots else 'n/a'}; credit at fills {credit:,.2f} "
            f"({per_lot} a lot; quoted {metrics.get('net_per_lot')} a lot, {vision_word} {vision}); max loss "
            f"{metrics.get('max_loss_per_lot')} a lot; margin {f'{margin:,.0f}' if margin is not None else 'n/a'}; "
            f"{levels} ({inst})")


def levels_line(vplan: Mapping[str, Any] | None, k: float) -> str:
    """SL and T1-T3 of the vision plan on the trade instrument (levels x `k`)."""
    from app.option_fit.vision import price_of
    sl = book_levels(vplan)[0]
    proj = [x for x in (price_of(v) for v in ((vplan or {}).get("projections") or [])) if x is not None][:3]
    parts = [f"SL {sl * k:g}" if sl is not None else "SL n/a"]
    parts += [f"T{i + 1} {v * k:g}" for i, v in enumerate(proj)] or ["T1 n/a"]
    return " · ".join(parts)


async def entry_margin(adapter: Any, trades: Sequence[Any]) -> float | None:
    """The broker's basket margin of the filled legs (information only; None when the broker cannot say)."""
    from app.brokers.models import BrokerOrderRequest
    from app.core.enums import OrderSide
    if adapter is None or not trades or not hasattr(adapter, "get_basket_margin"):
        return None
    orders = [BrokerOrderRequest(symbol=x.symbol, exchange=getattr(x, "exchange", None) or "NFO",
                                 transaction_type=OrderSide.SELL if _side(x) == "Sell" else OrderSide.BUY,
                                 quantity=float(x.quantity), product="NRML") for x in trades]
    try:
        got = await adapter.get_basket_margin(orders)
    except Exception as exc:  # noqa: BLE001 - margin is information only
        logger.info("vision entry margin not available (%s)", exc.__class__.__name__)
        return None
    for key in ("final", "required", "total"):
        v = got.get(key) if isinstance(got, Mapping) else getattr(got, key, None)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v)
    return None


async def on_check(s: Any, user: Any, *, answer: Any, plan: Mapping[str, Any] | None, raw_settings: Any,
                   choice: tuple[str, date] | None, lots: int | None, now: datetime, calc: Mapping[Any, Any] | None = None,
                   quotes: Any = None, job_key: str | None = None, pattern: Mapping[str, Any] | None = None,
                   review: Mapping[str, Any] | None = None, source: str = "vision") -> list[str]:
    """After a CHECK read: TRADE_NOW -> the ONE trade on the chosen expiry (a Telegram line); anything else -> nothing.
    Owner 11 Dec (prompt v2.9 0b): a reviewed CHECK enters only when the review passed (PASS, or the FIX answer still
    TRADE_NOW - `entry_ok`); a review that did not run or failed is one Telegram line and no entry."""
    a = parse_auto(raw_settings)
    if not a.on or plan is None or not trade_now(answer):
        return []
    if review is not None and not review.get("entry_ok"):
        return [f"NO ENTRY vision trade ({a.mode}): {review.get('line') or 'the review did not pass'}"]
    if source == ENGINE:
        a = replace(a, mode=PAPER)                  # D2: an engine read trades PAPER only
    if choice is None:
        return [f"REFUSED vision trade ({a.mode}): no NIFTY / SENSEX expiry found in the instrument list"]
    try:
        return [await place(s, user, choice=choice, answer=answer, plan=plan, a=a, lots=lots, now=now, calc=calc,
                            quotes=quotes, job_key=job_key, pattern=pattern, source=source)]
    except Exception as exc:                    # a failure never stops the read loop
        logger.exception("vision auto-trade failed")
        return [f"REFUSED vision trade {choice[0]} ({a.mode}): {type(exc).__name__}"]


# ------------------------------------------------------------------ exits, pause, summary, track record
PAUSE_REASON = "Vision bot paused by the owner (Telegram)"


async def open_legs(s: Any, tenant_id: int) -> list:
    from sqlalchemy import select

    from app.db.models import TradeRecord
    return list(await s.scalars(select(TradeRecord).where(TradeRecord.tenant_id == tenant_id, TradeRecord.strategy_id == STRATEGY_ID,
                                                          TradeRecord.exit_time.is_(None)).order_by(TradeRecord.id)))


def voids(open_direction: str | None, new_plan: Mapping[str, Any] | None) -> bool:
    """A new FULL / REVISE / LOCAL plan voids the open trade when its first plan's side is against the trade's direction
    (OPEN_QUESTIONS AT-Q7). No side in the new plan = not void."""
    plans = [p for p in (((new_plan or {}).get("q") or {}).get("plans") or []) if isinstance(p, Mapping)]
    side = str((plans[0] if plans else {}).get("side") or "").lower()
    want = {"LONG": "buy", "SHORT": "sell"}.get(str(open_direction or "").upper())
    return bool(side in ("buy", "sell") and want and side != want)


async def exit_on_void(s: Any, user: Any, raw_settings: Any, why: str, *, new_plan: Mapping[str, Any] | None = None) -> str | None:
    """Owner order point 4: the plan void -> the open vision trade closes whole ("Exit now": sold legs first,
    `close_group`), when the owner setting `exit_on_void` is ON. `new_plan` given: only when that plan is against the
    trade's direction (`voids`, on the underlying direction). Returns the Telegram line, or None when nothing was open /
    to do. Exits are never blocked (ADR-0004): no kill switch stops this. LIVE: squared off at his broker (market, sold
    legs first) through the position monitor's `close_group`; no usable session = the line says so and the monitor keeps
    its exits."""
    a = parse_auto(raw_settings)
    legs = await open_legs(s, int(user.tenant_id))
    if not legs or not a.exit_on_void:
        return None
    if new_plan is not None and not voids(legs[0].underlying_direction, new_plan):
        return None
    from app.execution.approval import exit_now
    try:
        out = (await _exit_live(s, legs, user, why) if any(leg.mode == LIVE for leg in legs)
               else await exit_now(s, legs[0], user, via="vision"))
    except Exception as exc:                      # LIVE in Phase 0, or a close error: say it, the monitor keeps watching
        return f"EXIT vision trade FAILED ({why}): {exc} - the position monitor keeps its exits"
    await s.commit()
    closed = sum(1 for o in out if o.closed)
    status = "CLOSED" if closed == len(out) else ("PARTIAL" if closed else "NOT CLOSED")
    pnl = await group_pnl(s, int(user.tenant_id), legs[0].leg_group_id)
    return f"EXIT vision trade ({why}): {status}" + (f", P&L {pnl:+.2f}" if pnl is not None else "")


async def _exit_live(s: Any, legs: list, user: Any, why: str) -> list:
    """The plan-void exit of a LIVE vision group: every open leg at its broker (`broker_for_trade`, the account it sits
    in), priced as "Exit now" prices (never refused for a missing price). Raises ValueError when no usable session."""
    from app.ai.worker_bridge import price_lookup_for_user
    from app.execution.approval import exit_now_price
    from app.trading.position_monitor import broker_for_trade, close_group
    broker = await broker_for_trade(s, legs[0])
    if broker is None:
        raise ValueError("no usable broker session for the LIVE exit")
    lookup = await price_lookup_for_user(s, user)
    prices = {leg.id: (await exit_now_price(s, leg, lookup))[0] for leg in legs}
    return await close_group(s, legs, prices, f"Vision plan void ({why})", broker=broker, user_id=user.id)


async def group_pnl(s: Any, tenant_id: int, group: str | None) -> float | None:
    from sqlalchemy import select

    from app.db.models import TradeRecord
    if not group:
        return None
    rows = list(await s.scalars(select(TradeRecord).where(TradeRecord.tenant_id == tenant_id, TradeRecord.leg_group_id == group)))
    vals = [r.pnl for r in rows if r.pnl is not None]
    return round(sum(vals), 2) if rows and len(vals) == len(rows) else None


async def pause(s: Any, user: Any) -> str:
    """[Pause bot]: the vision strategy's kill switch - no new vision entry; open positions keep their exits. A pause never
    needs the authenticator; resuming is in the web app (Kill switch)."""
    from app.core.enums import KillSwitchScope
    from app.kill_switch.checks import engage
    await engage(s, KillSwitchScope.STRATEGY, int(user.tenant_id), user, PAUSE_REASON, strategy_id=STRATEGY_ID)
    return "Vision bot paused: no new vision entries. Open positions keep their exits. Resume in the web app (Kill switch)."


def base_group(r: Any) -> str:
    """The vision trade a leg belongs to: its group id without the T1-half suffix (`vision_exit_plan`: "<group>:t1")."""
    return str(r.leg_group_id or r.id).split(":")[0]


async def day_summary(s: Any, tenant_id: int, d: date) -> str | None:
    """The day's vision trades for the daily line: entries, closed P&L, open positions (None when no vision trade)."""
    from datetime import UTC

    from sqlalchemy import select

    from app.amw_vision.watcher import ist
    from app.db.models import TradeRecord

    def on_day(t: Any) -> bool:                            # stored UTC; a driver without tz support returns it naive
        return ist(t if t.tzinfo is not None else t.replace(tzinfo=UTC)).date() == d

    rows = list(await s.scalars(select(TradeRecord).where(TradeRecord.tenant_id == tenant_id, TradeRecord.strategy_id == STRATEGY_ID)))
    today = [r for r in rows if r.entry_time is not None and on_day(r.entry_time)]
    closed = [r for r in rows if r.exit_time is not None and on_day(r.exit_time) and r.pnl is not None]
    still = {base_group(r) for r in rows if r.exit_time is None}
    if not today and not closed and not still:
        return None
    entries = len({base_group(r) for r in today})
    mode = (today or rows)[0].mode
    return (f"Vision trades today ({mode}): {entries} entered · closed P&L {sum(r.pnl for r in closed):+.2f} · "
            f"{len(still)} open")


async def track_closed(s: Any, tenant_id: int) -> int:
    """Order 16 A4 / auto-trade point 6: every closed vision trade (all its legs closed) goes into the track record with
    its real result (PAPER / LIVE). Idempotent (key "auto:<group>"). Returns how many were written."""
    from sqlalchemy import select

    from app.amw_vision import supply as D
    from app.db.models import TradeRecord
    rows = list(await s.scalars(select(TradeRecord).where(TradeRecord.tenant_id == tenant_id, TradeRecord.strategy_id == STRATEGY_ID)))
    groups: dict[str, list] = {}
    for r in rows:
        groups.setdefault(base_group(r), []).append(r)      # the T1 half is part of its trade, never a trade of its own
    have = {str(x.get("key")) for x in await D.track_items(s, READ)}
    n = 0
    for g, legs in groups.items():
        key = f"auto:{g}"
        if key in have or any(r.exit_time is None or r.pnl is None for r in legs):
            continue
        pnl = round(sum(r.pnl for r in legs), 2)
        await D.save_item(s, key, {"key": key, "instrument": READ, "kind": "auto_trade", "mode": legs[0].mode,
                                   "legs": [r.symbol for r in legs], "entry": min(r.entry_time for r in legs),
                                   "exit": max(r.exit_time for r in legs), "pnl": pnl, "option_pnl": pnl,
                                   "outcome": "WIN" if pnl > 0 else ("LOSS" if pnl < 0 else "FLAT"),
                                   "exit_reason": max(legs, key=lambda r: r.exit_time).exit_reason})
        n += 1
    return n


__all__ = ["EXIT_PLANS", "T1_HALF", "T2_FULL", "book_exits", "book_levels", "PAUSE_REASON", "day_summary", "exit_on_void", "group_pnl", "open_legs", "pause", "track_closed", "voids",
           "AutoSettings", "LIVE", "PAPER", "SETTINGS_TEXT", "STRATEGY_ID", "check_refusal", "choose_expiry",
           "chosen_expiry", "credit_refusal", "exits_of", "mode_refusal", "on_check", "parse_auto", "place", "timing",
           "trade_now", "vision_credit"]
