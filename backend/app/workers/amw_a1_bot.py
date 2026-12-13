"""AMW-BOT B2 (owner 2 Dec, "Ha plugin as a trading bot, atp mdhe ghyaycha ahe default active on paper mode, default on"):
the AMW A1 engine as a bot.

B2a - signals. The engine of the private package (app/amw_a1/loader.py) is a second engine on the closed-bar runner
(app/workers/engine_runner.py, spec `ENGINE`): the same scheduling, due bar, per-symbol lock, data gaps, holiday calendar
and AiAlgoDesk's own data path, with its own settings row, run-state / dedupe / day-log names, lock prefix and dedupe model id.
Its signals go into the existing signals table through `persist_signal_history` (the Signals inbox shows them as
"AMW A1 bot"), with the runner's own structure-word card text (`language.check`).

Who runs it: flag `amw_a1_bot` (ON by default, the owner's order) for the owner's organisation; a user organisation also
needs `amw_a1_bot_users` (OFF by default, OPEN_QUESTIONS AMW-BOT-Q1). Symbols NIFTY and BANKNIFTY (Q2). The runner
settings row of an eligible organisation is created once, in code, when it has none (`seed`): its owner account, the two
symbols, the bot ON in PAPER. Nothing else is chosen there; an existing row is never changed. The user switches the bot
off with `bot.on = false` in that row. No new table and no migration.

B2b - the bot side (OPEN_QUESTIONS AMW-BOT-Q7 / Q8). Each new AMW signal (its internal row's `bot` is still empty) is
handled once, right after the read that wrote it:

* What it trades comes only from the user's own settings: the bot's instrument (an index is traded through its future
  or an option - `bot.instrument`), the option side / expiry / strike from the bot's own values, else his Trade settings
  > Options; the lots from the bot's own `bot.lots`, else his Trade settings > Position size (the pipeline reads it); the
  holding / product and order type from his Trade settings > Order defaults (the pipeline reads them). While a needed
  setting says nothing, the signal stays shown and recorded and no entry is made; `bot.reason` says what is missing in
  plain words (the bot page shows it later).
* The levels on the order are the engine's own: the read bar's close as the price reference and the engine's structural
  invalidation as the stop (AMW-BOT-Q9). No target is added (no rule nobody stated).
* Approval-only (the organisation's flag or his own "Ask me first"): an ENTRY proposal (`approval.propose_entry`), placed
  only after his Approve through the existing approval path. His New entries setting not chosen: nothing is placed and
  the reason says so (as every bot). Otherwise one order through `execute_signal_for_user` - the kill switches, the
  platform controls, the PAPER-only lock, the risk engine and the order trail, PAPER into his paper account.
* LIVE: never seeded and never switched here. A bot row that says LIVE goes through the same pipeline, which refuses it
  while `live_trading` is off (and this bot hands in no broker session, so no broker order can come from here).
* Exits are never blocked (ADR-0004): nothing here reads or touches an exit. The AI is never involved (ADR-0006).
"""
from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.amw_a1 import loader
from app.workers import engine_runner as R

logger = logging.getLogger(__name__)

FLAG = "amw_a1_bot"
USERS_FLAG = "amw_a1_bot_users"
STRATEGY_ID = "amw_a1"                       # signal_history.strategy_id / the order's strategy id
DISPLAY_NAME = "AMW A1 bot"                  # what the Signals inbox shows
SETTINGS_KEY = "amw_a1_runner"               # platform_controls: {"tenants": {"<tenant id>": {...runner settings, "bot": {...}}}}
STATE = "amw_a1_run_state"
DEDUPE = "amw_a1_signal"
DAY_LOG = "amw_a1_run_day"
LOCK_PREFIX = "atp:amw_a1:symbol:"
MODEL_PREFIX = "amw_a1/"                     # the bot's own dedupe model id: never equal to a trade engine model id
SYMBOLS = "NIFTY,BANKNIFTY,SENSEX"           # OPEN_QUESTIONS AMW-BOT-Q2; SENSEX: OPT-FIT order (NIFTY read, SENSEX traded)
ADDED_SYMBOLS = ("SENSEX",)                  # OPT-FIT P3: added once to a row seeded before (marker SYMBOLS_ADDED)
SYMBOLS_ADDED = "symbols_added"
SOURCE = "amw_a1"                            # the proposal's source (approval.SOURCE_LABELS)
EXCHANGE = "NSE"                             # the underlying's exchange: `exchange_of` (SENSEX is BSE)
MODES = ("PAPER", "LIVE")
STRUCTURE = "STRUCTURE"                      # OPT-FIT P3: the option structure the method fit names, on his Approve
INSTRUMENTS = ("FUTURE", "OPTION", STRUCTURE)
ACT_SLACK_SECONDS = 60                       # a signal not acted on within its grace window + this is not entered late
LOOKBACK = timedelta(days=2)                 # how far back the bot looks for a signal it has not handled

# Bot outcomes (the internal row's `bot.status`; the bot page words them).
ENTERED, NOT_ENTERED, PROPOSED, NO_ENTRY, LATE, OFF = "entered", "not_entered", "proposed", "no_entry", "late", "off"

QuoteBrokerFor = Callable[..., Awaitable[Any]]


def _needs(words: str) -> str:
    from app.execution.order_defaults import NEEDS_PREFIX
    return f"{NEEDS_PREFIX}{words}"


NEEDS_INSTRUMENT = _needs("Instrument - its future, an option or an option structure (AMW A1 bot settings)")


def exchange_of(symbol: str) -> str:
    """The underlying's exchange (SENSEX / BANKEX: BSE, else NSE)."""
    from app.instruments.master import INDEX_EXCHANGE, underlying_of
    return INDEX_EXCHANGE.get(underlying_of(symbol), EXCHANGE)


# --- who runs it ------------------------------------------------------------------------------------------------------------

def bot_values(raw: Any) -> dict[str, Any]:
    bot = raw.get("bot") if isinstance(raw, Mapping) else None
    return dict(bot) if isinstance(bot, Mapping) else {}


async def owner_tenant(session: Any) -> int | None:
    from app.platform import phase0_lock
    return await phase0_lock.owner_tenant_id(session)


async def enabled(session: Any, tenant_id: int, raw: Any = None, *, owner: int | None | object = ...) -> bool:
    """The organisation runs the bot: `amw_a1_bot` on for it; the owner's organisation, or `amw_a1_bot_users` on for it;
    and the bot not switched off in its settings (`bot.on` false)."""
    from app.platform.controls import flag_enabled
    if not await flag_enabled(session, FLAG, tenant_id):
        return False
    owner_id = await owner_tenant(session) if owner is ... else owner
    if tenant_id != owner_id and not await flag_enabled(session, USERS_FLAG, tenant_id):
        return False
    return bot_values(raw).get("on") is not False


async def _eligible(session: Any) -> list[tuple[int, int]]:
    """[(organisation, the account its settings are for)] of every organisation that runs the bot: the owner's (his own
    account) and, with `amw_a1_bot_users` on, each user organisation (its first active OWNER-role member)."""
    from app.core.enums import UserRole
    from app.db.models import Tenant, User
    from app.platform import live_owner
    from app.platform.controls import feature_flags
    flags = await feature_flags(session)
    out: list[tuple[int, int]] = []
    owner = await owner_tenant(session)
    if owner is not None and await enabled(session, owner, owner=owner):
        out.append((owner, live_owner.owner_user_id()))
    users = flags.get(USERS_FLAG) or {}
    if users.get("on"):
        candidates = list(await session.scalars(select(Tenant.id).order_by(Tenant.id)))
    else:
        candidates = sorted(int(t) for t in users.get("tenants") or [])
    for tenant_id in candidates:
        if tenant_id == owner or not await enabled(session, tenant_id, owner=owner):
            continue
        member = (await session.scalars(select(User.id).where(User.tenant_id == tenant_id, User.is_active.is_(True),
                                                              User.role == UserRole.OWNER.value).order_by(User.id).limit(1))).first()
        if member is not None:
            out.append((tenant_id, int(member)))
    return out


async def _add_symbols(session: Any, tenant_id: int, raw: Any) -> None:
    """OPT-FIT P3 (order: "add SENSEX to the AMW A1 bot symbols"): a row seeded before gets ADDED_SYMBOLS once. The marker
    keeps a symbol he removes afterwards removed; nothing else in the row changes."""
    from app.workers.runner_settings import symbols_of
    if not isinstance(raw, dict) or raw.get(SYMBOLS_ADDED):
        return
    names = {str((s or {}).get("name") or "").upper() for s in raw.get("symbols") or [] if isinstance(s, Mapping)}
    values = {**raw, "symbols": list(raw.get("symbols") or []) + [s for s in symbols_of(",".join(ADDED_SYMBOLS))
                                                                   if s["name"] not in names],
              SYMBOLS_ADDED: list(ADDED_SYMBOLS)}
    try:
        await R.save_settings(session, tenant_id, values, None, key=SETTINGS_KEY)
    except R.SettingsProblem:            # a row that cannot be read stays as it is (the runner reports it)
        await session.rollback()
        return
    raw.clear()
    raw.update(values)
    logger.info("AMW A1 bot: %s added to organisation %s's symbols (once)", ",".join(ADDED_SYMBOLS), tenant_id)


async def seed(session: Any) -> list[int]:
    """Create the runner settings row of each eligible organisation that has none (idempotent; never LIVE); a stored row
    only gets ADDED_SYMBOLS once (`_add_symbols`). Returns the organisations seeded."""
    from app.workers.runner_settings import symbols_of
    stored = await R._stored_settings(session, SETTINGS_KEY)
    done: list[int] = []
    for tenant_id, user_id in await _eligible(session):
        if str(tenant_id) in stored:
            await _add_symbols(session, tenant_id, stored[str(tenant_id)])
            continue
        values = {"user_id": user_id, "symbols": symbols_of(SYMBOLS), "bot": {"on": True, "mode": "PAPER"},
                  SYMBOLS_ADDED: list(ADDED_SYMBOLS)}
        await R.save_settings(session, tenant_id, values, None, key=SETTINGS_KEY)
        stored[str(tenant_id)] = values
        done.append(tenant_id)
        logger.info("AMW A1 bot: settings created for organisation %s (PAPER)", tenant_id)
    return done


ENGINE = R.Engine(flag=FLAG, strategy_id=STRATEGY_ID, display_name=DISPLAY_NAME, settings_key=SETTINGS_KEY, state=STATE,
                  dedupe=DEDUPE, day_log=DAY_LOG, lock_prefix=LOCK_PREFIX, load=lambda: loader.load(), enabled=enabled,
                  model_prefix=MODEL_PREFIX, keep_close=True, label="AMW A1 bot",
                  context_timeframes=("1d",))           # AMW P13 (owner D2): the Daily is context for the chart reading only


# --- the bot side --------------------------------------------------------------------------------------------------------------

@dataclass
class BotReport:
    skipped: str | None = None
    seeded: list[int] = field(default_factory=list)
    runner: R.RunReport | None = None
    handled: list[dict[str, Any]] = field(default_factory=list)


def _outcome(status: str, reason: str | None, now: datetime, **extra: Any) -> dict[str, Any]:
    return {"status": status, "reason": reason, "at": now.astimezone(UTC).isoformat(), **extra}


async def contract_rules(session: Any, user: Any, bot: Mapping[str, Any]) -> tuple[Any | None, str | None]:
    """(ContractRules, None) from the bot's own values, else his Trade settings > Options; (None, the plain reason) when a
    needed one says nothing. Nothing here is chosen by AiAlgoDesk."""
    from app.core.enums import ExpiryRule, InstrumentKind, OptionPosition, StrikeRule
    from app.instruments import option_defaults
    from app.instruments.contracts import ContractRules
    instrument = str(bot.get("instrument") or "").upper()
    if instrument not in INSTRUMENTS:
        return None, NEEDS_INSTRUMENT
    mine = await option_defaults.load(session, user)

    def own(name: str, allowed: tuple[str, ...]) -> str | None:
        value = str(bot.get(name) or "").upper() or None
        return value if value in allowed else (getattr(mine, name) if getattr(mine, name) in allowed else None)

    expiry = own("expiry_rule", tuple(e.value for e in ExpiryRule))
    if expiry is None:
        return None, option_defaults.needs_setting("expiry_rule")
    lots = bot.get("lots")
    lots = int(lots) if isinstance(lots, int) and not isinstance(lots, bool) and lots >= 1 else None
    if instrument == "FUTURE":
        return ContractRules(kind=InstrumentKind.FUTURE, expiry_rule=ExpiryRule(expiry), max_lots=lots), None
    position = own("option_position", option_defaults.POSITIONS)
    if position is None:
        return None, option_defaults.needs_setting("option_position")
    strike = own("strike_rule", option_defaults.STRIKE_RULES)
    if strike is None:
        return None, option_defaults.needs_setting("strike_rule")
    offset = bot.get("strike_offset")
    offset = offset if isinstance(offset, int) and not isinstance(offset, bool) and offset >= 0 else mine.strike_offset
    if strike != "ATM" and not offset:
        return None, option_defaults.needs_setting("strike_offset")
    stop_pct = bot.get("premium_stop_pct")
    stop_pct = float(stop_pct) if isinstance(stop_pct, (int, float)) and not isinstance(stop_pct, bool) and 0 < stop_pct < 100 else None
    return ContractRules(kind=InstrumentKind.OPTION, position=OptionPosition(position), expiry_rule=ExpiryRule(expiry),
                         strike_rule=StrikeRule(strike), strike_offset=int(offset or 0), premium_stop_pct=stop_pct, max_lots=lots), None


def order_signal(internal: Mapping[str, Any], text: str | None) -> Any:
    """The order's signal: the underlying, the side, the read bar's END, its close as the price reference and the
    engine's structural invalidation as the stop (AMW-BOT-Q9). No target."""
    from app.core.enums import SignalGrade
    from app.core.models import Signal
    return Signal(symbol=str(internal.get("shown") or ""), strategy_id=STRATEGY_ID, strategy_name=DISPLAY_NAME,
                  direction=R.DIRECTION_OF_SIDE[str(internal.get("side"))],
                  timestamp=datetime.fromisoformat(str(internal["bar_end"])).astimezone(UTC),
                  entry=internal.get("bar_close"), stop_loss=internal.get("invalidation"), grade=SignalGrade.VALID,
                  reasons=[text] if text else [], timeframe_combo=str(internal.get("timeframe") or ""))


async def decide(session: Any, key: str, internal: Mapping[str, Any], raw: Any, now: datetime, *,
                 quote_broker_for: QuoteBrokerFor | None = None) -> dict[str, Any]:
    """One new AMW signal -> its bot outcome (and at most one entry or one proposal). Commits through the pipelines."""
    from app.db.models import SignalHistoryRecord, User
    from app.execution import approval, automation
    from app.execution.signal_execution import execute_signal_for_user
    from app.instruments.contracts import ContractResolutionError, resolve_contract
    tenant_id = int(internal["tenant_id"])
    try:
        cfg = R.parse_settings(tenant_id, raw)
    except R.SettingsProblem as exc:
        return _outcome(OFF, f"The bot's settings cannot be used: {exc}", now)
    if not await enabled(session, tenant_id, raw):
        return _outcome(OFF, "The bot is off", now)
    bar_end = datetime.fromisoformat(str(internal["bar_end"])).astimezone(UTC)
    if now - bar_end > timedelta(seconds=cfg.delay_seconds + cfg.grace_seconds + ACT_SLACK_SECONDS):
        return _outcome(LATE, "This signal was reached after its time; no entry is made late", now)
    user = await session.get(User, cfg.user_id)
    if user is None or user.tenant_id != tenant_id or not user.is_active:
        return _outcome(NO_ENTRY, "The bot's account is not an active member", now)
    bot = bot_values(raw)
    mode = str(bot.get("mode") or "PAPER").upper()
    if mode not in MODES:
        return _outcome(NO_ENTRY, _needs("Paper or Live (AMW A1 bot settings)"), now)
    if internal.get("bar_close") is None:
        return _outcome(NO_ENTRY, "The read bar's price is not known; no entry", now)
    if internal.get("invalidation") is None:
        # Every order in AiAlgoDesk carries its strategy's stop level (the risk check and the contract plan refuse one without).
        return _outcome(NO_ENTRY, "The signal has no invalidation level; no entry", now)
    history = await session.get(SignalHistoryRecord, internal.get("history_id")) if internal.get("history_id") else None
    text = (json.loads(history.reasons_json or "[]") or [None])[0] if history is not None else None
    signal = order_signal(internal, text)
    exchange = exchange_of(signal.symbol)
    if str(bot.get("instrument") or "").upper() == STRUCTURE:
        return await _propose_structure(session, key, signal, user, bot, mode, exchange, now)
    rules, missing = await contract_rules(session, user, bot)
    if rules is None:
        return _outcome(NO_ENTRY, missing, now)
    try:
        contract = await resolve_contract(session, signal.symbol, rules, signal.direction, spot=float(signal.entry),
                                          today=now.astimezone(R.F.IST).date())
    except ContractResolutionError as exc:
        return _outcome(NO_ENTRY, f"Contract not resolved: {exc}", now)
    idempotency_key = f"{SOURCE}:{key}"
    if mode == "PAPER" and await approval.required(session, tenant_id, None, user.id):
        try:
            row = await approval.propose_entry(session, tenant_id, signal=signal, strategy_id=STRATEGY_ID, source=SOURCE,
                                               idempotency_key=idempotency_key, requested_mode=mode, user_id=user.id, now=now,
                                               exchange=exchange, structure=approval.structure_payload(contract=contract,
                                                                                                        max_lots=rules.max_lots))
        except approval.EntriesPaused as exc:
            return _outcome(NO_ENTRY, f"Not proposed: {exc}", now)
        if row is None:
            return _outcome(PROPOSED, "Already proposed", now)
        return _outcome(PROPOSED, f"Waiting for approval: entry proposal #{row.id}", now, proposal_id=row.id)
    if mode == "PAPER" and await automation.entry_mode(session, None, user.id) is None:
        return _outcome(NO_ENTRY, automation.needs_setting("approval_mode"), now)
    quote = None
    if quote_broker_for is not None:
        try:
            quote = await quote_broker_for(session, tenant_id, user, now)
        except Exception as exc:  # noqa: BLE001 - no quote session: the pipeline records the refusal on the order trail
            await session.rollback()
            logger.info("AMW A1 bot: no quote session for organisation %s (%s)", tenant_id, exc.__class__.__name__)
    # broker=None: no broker order can come from this bot; a LIVE row is refused by the pipeline's own checks.
    result, order = await execute_signal_for_user(session, user, mode=mode, strategy_id=STRATEGY_ID, signal=signal,
                                                  idempotency_key=idempotency_key, contract=contract, rules=rules,
                                                  quote_broker=quote, exchange=exchange)
    if result.executed:
        return _outcome(ENTERED, None, now, order_id=order.id, trade_id=order.trade_id, mode=mode)
    return _outcome(NOT_ENTERED, "; ".join(result.reasons) or str(order.status), now, order_id=order.id, mode=mode)


def _lots(bot: Mapping[str, Any]) -> int | None:
    lots = bot.get("lots")
    return int(lots) if isinstance(lots, int) and not isinstance(lots, bool) and lots >= 1 else None


def _levels_of(levels: Any) -> dict[str, float | None]:
    def num(name: str) -> float | None:
        value = getattr(levels, name, None)
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
    return {"invalidation": num("invalidation"), "projection": num("projection")}


async def chart_exits(session: Any, owner: Any, payload: Mapping[str, Any]) -> dict[str, dict[str, Any]] | None:
    """OPT-FIT P4 (order 16 points 5 and 9): the underlying levels an approved option STRUCTURE also closes at - the
    vision reading's invalidation and first projection - only while his `chart_exit` switch is on (read now, as the
    lots are). An up reading: invalidation below, projection above; a down reading the other way round. No direction
    or no level: nothing (his own exit settings only). Information for the position monitor; exits are never blocked."""
    raw = (await R._stored_settings(session, SETTINGS_KEY)).get(str(owner.tenant_id))
    if bot_values(raw).get("chart_exit") is not True:
        return None
    fit = payload.get("fit") or {}
    levels = fit.get("levels") or {}
    sides = {"up": ("below", "above"), "down": ("above", "below")}.get(str(fit.get("direction")))
    if sides is None:
        return None
    out: dict[str, dict[str, Any]] = {}
    for side, name in zip(sides, ("invalidation", "projection")):
        level = levels.get(name)
        if isinstance(level, (int, float)) and not isinstance(level, bool):
            out[side] = {"level": float(level), "why": name}
    return out or None


def _premium_stop(bot: Mapping[str, Any]) -> float | None:
    pct = bot.get("premium_stop_pct")
    return float(pct) if isinstance(pct, (int, float)) and not isinstance(pct, bool) and 0 < pct < 100 else None


VISION_SIDE = {"up": "LONG", "down": "SHORT"}


async def _propose_structure(session: Any, key: str, signal: Any, user: Any, bot: Mapping[str, Any], mode: str,
                             exchange: str, now: datetime) -> dict[str, Any]:
    """OPT-FIT P3 (order 16): the bot's instrument "STRUCTURE" - the option structure the cross-check names (the vision's
    when it passes, else the method fit's first) on exactly its legs, as an ENTRY proposal: his Approve places it (the
    entry trigger stays in his hand, whatever his approval mode). No per-feature mode gate (LIVE-1: the one switch
    decides); an approval places its legs on Paper, as every approval does today, and the card says so (OF-Q15, P5)."""
    from app.execution import approval
    from app.instruments.contracts import ContractResolutionError
    from app.instruments.master import underlying_of
    from app.option_fit import order as O
    from app.option_fit import panel as P
    from app.platform.controls import flag_enabled
    tenant_id = int(user.tenant_id)
    if not await flag_enabled(session, P.FLAG, tenant_id):
        return _outcome(NO_ENTRY, "Option structures are not switched on for your organisation", now)
    name = underlying_of(signal.symbol)                              # "NIFTY 50" -> "NIFTY": the chain / master name
    got = await P.compute(session, tenant_id, name, now)
    if isinstance(got, str):
        return _outcome(NO_ENTRY, P.note_for(got, name), now)
    direction = ((got.result.get("view") or {}).get("direction"))
    side = VISION_SIDE.get(str(direction))
    if side is not None and side != signal.direction.value:          # OF-Q12: the read and this signal disagree
        return _outcome(NO_ENTRY, f"The vision reading's direction ({direction}) differs from this signal's; no structure", now)
    row = O.chosen(got.result, got.cross)
    if row is None:
        why = "; ".join(str(x.get("reason")) for x in got.result.get("left_out") or [] if x.get("structure") == "all")
        return _outcome(NO_ENTRY, "No structure fits now" + (f": {why}" if why else ""), now)
    try:
        resolved = await O.resolve(session, name, row, direction=signal.direction,
                                   today=now.astimezone(R.F.IST).date())
    except ContractResolutionError as exc:
        return _outcome(NO_ENTRY, f"Contract not resolved: {exc}", now)
    single = not hasattr(resolved, "legs")
    payload = (approval.structure_payload(contract=resolved, max_lots=_lots(bot)) if single
               else approval.structure_payload(structure=resolved, max_lots=_lots(bot)))
    # P3b: the card's words come from the panel's own line builders (panel = Telegram = executor legs).
    payload["fit"] = {"structure": row["structure"], "approve": got.cross.get("approve"), "metrics": row.get("metrics"),
                      "bot_instrument": STRUCTURE, "head": P.head_line(got.result)[0],
                      "line": P.structure_line(1, row).split(". ", 1)[1],
                      "checks": [t for t, _ in P.check_lines(got.cross)], "why": list(row.get("why") or []),
                      "left_out": [f"{x.get('structure')}: {x.get('reason')}" for x in got.result.get("left_out") or []],
                      # P4: the reading's levels as the fit used them (scaled for a trade instrument) and its direction -
                      # the exit at these levels is his `chart_exit` switch, read when he approves (`chart_exits`).
                      "direction": direction, "levels": _levels_of(got.levels)}
    try:
        proposal = await approval.propose_entry(session, tenant_id, signal=signal, strategy_id=STRATEGY_ID, source=SOURCE,
                                                idempotency_key=f"{SOURCE}:{key}", requested_mode=mode, user_id=user.id,
                                                now=now, exchange=exchange, structure=payload)
    except approval.EntriesPaused as exc:
        return _outcome(NO_ENTRY, f"Not proposed: {exc}", now)
    if proposal is None:
        return _outcome(PROPOSED, "Already proposed", now)
    return _outcome(PROPOSED, f"Waiting for approval: {row['structure']}, entry proposal #{proposal.id}", now,
                    proposal_id=proposal.id, structure=row["structure"])


async def approved_rules(session: Any, owner: Any, payload: Mapping[str, Any]) -> Any:
    """The ContractRules an APPROVED proposal of this bot is placed with (it has no deployment): the bot's CURRENT
    settings, as a deployment's proposal reads its current row. Raises ValueError (nothing placed) when its instrument
    setting changed since the proposal or a needed setting says nothing now."""
    from app.execution import approval
    from app.option_fit import order as O
    raw = (await R._stored_settings(session, SETTINGS_KEY)).get(str(owner.tenant_id))
    bot = bot_values(raw)
    now_instrument = str(bot.get("instrument") or "").upper()
    was = STRUCTURE if (payload.get("fit") or {}).get("bot_instrument") == STRUCTURE else (
        "FUTURE" if (payload.get("data") or {}).get("kind") == "FUTURE" else "OPTION")
    if now_instrument != was:
        raise ValueError("The AMW A1 bot's instrument setting changed since this proposal - nothing was placed")
    if was == STRUCTURE:
        if payload.get("kind") == approval.STRUCTURE_KIND:
            return O.structure_rules(max_lots=_lots(bot))
        contract = approval._contract_from(payload["data"], None)
        return O.single_rules(contract, max_lots=_lots(bot), premium_stop_pct=_premium_stop(bot))
    rules, missing = await contract_rules(session, owner, bot)
    if rules is None:
        raise ValueError(f"{missing} - nothing was placed")
    return rules


async def act(session_factory: Any, now: datetime, *, quote_broker_for: QuoteBrokerFor | None = None) -> list[dict[str, Any]]:
    """Every AMW signal whose bot outcome is still empty -> `decide`, once; the outcome is kept on its internal row."""
    from app.db.models import RuntimeCounterRecord
    handled: list[dict[str, Any]] = []
    async with session_factory() as session:
        stored = await R._stored_settings(session, SETTINGS_KEY)
        since = datetime.now(UTC) - LOOKBACK              # wall clock: when the row was written (the bar itself is checked in decide)
        rows = list(await session.scalars(select(RuntimeCounterRecord).where(RuntimeCounterRecord.name == DEDUPE,
                                                                             RuntimeCounterRecord.updated_at >= since)
                                          .order_by(RuntimeCounterRecord.id)))
        pending = [(r.id, r.key, R._load(r)) for r in rows]
        for row_id, key, internal in pending:
            if "bot" not in internal or internal.get("bot") is not None or not internal.get("tenant_id"):
                continue
            try:
                outcome = await decide(session, key, internal, stored.get(str(internal["tenant_id"])), now,
                                       quote_broker_for=quote_broker_for)
            except Exception as exc:  # noqa: BLE001 - one signal's problem stays on it; exits never come here
                await session.rollback()
                logger.exception("AMW A1 bot: a signal could not be handled")
                outcome = _outcome(NOT_ENTERED, f"The entry could not be made ({exc.__class__.__name__})", now)
            row = await session.get(RuntimeCounterRecord, row_id, populate_existing=True)
            if row is None:
                continue
            value = R._load(row)
            value["bot"] = outcome
            row.value = json.dumps(value)
            await session.commit()
            handled.append({"key": key, **outcome})
    return handled


async def run_due(session_factory: Any, now: datetime | None = None, *, broker_for: R.BrokerFor | None = None,
                  quote_broker_for: QuoteBrokerFor | None = None, collect: R.Collect = R.S.collect) -> BotReport:
    """One worker step: seed the eligible organisations' settings, read the due bars (signals), then handle the new
    signals. A no-op (no database read) while the engine is not installed."""
    if loader.load() is None:
        return BotReport(skipped=loader.reason())
    now = (now or datetime.now(UTC)).astimezone(UTC)
    report = BotReport()
    async with session_factory() as session:
        try:
            report.seeded = await seed(session)
        except Exception:  # noqa: BLE001 - seeding is retried next cycle; the runner still reads stored rows
            await session.rollback()
            logger.exception("AMW A1 bot: seeding failed")
    report.runner = await R.run_due(session_factory, now, broker_for=broker_for, collect=collect, spec=ENGINE)
    report.handled = await act(session_factory, now, quote_broker_for=quote_broker_for)
    return report


__all__ = ["FLAG", "USERS_FLAG", "STRATEGY_ID", "DISPLAY_NAME", "SETTINGS_KEY", "STATE", "DEDUPE", "DAY_LOG", "LOCK_PREFIX",
           "MODEL_PREFIX", "SYMBOLS", "ADDED_SYMBOLS", "STRUCTURE", "ENGINE", "NEEDS_INSTRUMENT", "ENTERED", "NOT_ENTERED", "PROPOSED", "NO_ENTRY", "LATE", "OFF",
           "BotReport", "enabled", "seed", "contract_rules", "order_signal", "decide", "approved_rules", "chart_exits", "exchange_of", "act", "run_due"]
