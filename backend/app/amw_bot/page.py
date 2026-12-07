"""AMW-BOT B6 (owner 2 Dec; "Ho, AMW-BOT che baki kaam suru kar"): the AMW A1 bot page's data, in the Trading bot area.

What the page shows for the caller's own organisation (never another one's):

* Status: the flag `amw_a1_bot` (and, for a user organisation, `amw_a1_bot_users`), the row's own `bot.on`, whether the
  engine (private package) is installed here (`controls.engine_missing_flags`), one plain reason, and what his own
  settings still lack before an entry can be made - the same checks the bot itself runs (`amw_a1_bot.contract_rules`,
  `automation.entry_mode`, `approval.required`), read only.
* His bot settings: the `bot` part of his organisation's `amw_a1_runner` row (app/workers/amw_a1_bot.py): on / off, mode,
  instrument, lots and the option fields, exactly as `contract_rules` reads them. Nothing is filled in for him: a field he
  leaves empty is removed from the row, so the bot falls back to his Trade settings (or records "Needs your setting").
  LIVE is refused while LIVE is not open for his organisation (`live_switch.live_refusal`: the PAPER lock / the B1 owner
  rule); even when it is open this bot hands in no broker session (OPEN_QUESTIONS AMW-BOT-Q10).
* The bot's recent signals with their outcome (`bot.status`, `bot.reason` on each signal's internal row) and the signal's
  own card text (structure words; checked again with `language.check`, else the fixed withheld line).
* Its PAPER positions and trades: the organisation's trades of strategy `amw_a1` (the existing trade rows, read only).

Nothing here places, changes or exits an order (ADR-0004 / ADR-0006); exits stay on My trades. No new table: the settings
live in `platform_controls` (no migration).
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import RuntimeCounterRecord, SignalHistoryRecord, TradeRecord, User
from app.workers import amw_a1_bot as B
from app.workers import engine_runner as R

EVENT = "amw_a1_bot.settings"
SIGNALS_SHOWN = 20
SIGNAL_ROWS_READ = 1000                       # the newest internal rows read to find this organisation's signals
TRADES_SHOWN = 50

# The fields of the `bot` part of the row the page edits (everything else in the row is kept as stored).
# OPT-FIT P4 (order 16 point 9): `chart_exit` - an option structure also closes when the underlying reaches the vision
# reading's invalidation or first projection. His switch; not set = off.
FIELDS = ("on", "mode", "instrument", "lots", "expiry_rule", "option_position", "strike_rule", "strike_offset", "premium_stop_pct",
          "chart_exit")
OPTIONAL = FIELDS[2:]                         # empty = not set (removed from the row)

NOT_OPEN = "The AMW A1 bot is not open for your organisation."
FLAG_OFF = "The AMW A1 bot is switched off by the admin."
BOT_OFF = "You switched the bot off. Its signals are not read and nothing is entered."
RUNNING = "On: each new signal is handled once, from your own settings."
NO_ROW = "The bot's settings are created on its first run."
NO_ACCOUNT = "The bot has no active owner account in your organisation yet."


class PageError(Exception):
    def __init__(self, status: int, message: str, field: str | None = None):
        super().__init__(message)
        self.status, self.message, self.field = status, message, field


def choices() -> dict[str, list[list[str]]]:
    """The allowed values of each choice field and their plain labels (the option labels are Trade settings' own)."""
    from app.core.enums import ExpiryRule
    from app.instruments import option_defaults as O
    from app.me import trade_settings as T

    def own(name: str) -> list[list[str]]:
        return [[v, label] for v, label in T.BY_KEY[f"{O.SECTION}.{name}"].choices]
    expiry = {v: label for v, label in own("expiry_rule")}
    expiry.setdefault(ExpiryRule.ROLL.value, "Nearest; the next one on its expiry day")
    return {
        "mode": [["PAPER", "Paper"], ["LIVE", "Live"]],
        "instrument": [["FUTURE", "Future"], ["OPTION", "Option"], [B.STRUCTURE, "Option structure (you approve each one)"]],
        "expiry_rule": [[e.value, expiry.get(e.value, e.value.title())] for e in ExpiryRule],
        "option_position": [c for c in own("option_position") if c[0] in O.POSITIONS],
        "strike_rule": [c for c in own("strike_rule") if c[0] in O.STRIKE_RULES],
    }


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate(values: Mapping[str, Any]) -> dict[str, Any]:
    """The page's values -> the clean `bot` values (None = not set). Raises PageError(422) with the field and plain words.
    The bounds are the bot's own (`amw_a1_bot.contract_rules`): a value it would ignore is refused here instead."""
    unknown = sorted(set(values) - set(FIELDS))
    if unknown:
        raise PageError(422, f"Not a bot setting: {', '.join(unknown)}", unknown[0])
    allowed = {k: {v for v, _ in c} for k, c in choices().items()}
    out: dict[str, Any] = {}
    if "on" in values:
        if not isinstance(values["on"], bool):
            raise PageError(422, "On / off must be on or off", "on")
        out["on"] = values["on"]
    if "mode" in values:
        mode = str(values["mode"] or "").upper()
        if mode not in B.MODES:
            raise PageError(422, "Mode must be Paper or Live", "mode")
        out["mode"] = mode
    for name in ("instrument", "expiry_rule", "option_position", "strike_rule"):
        if name in values:
            value = values[name]
            if value in (None, ""):
                out[name] = None
                continue
            value = str(value).upper()
            if value not in allowed[name]:
                raise PageError(422, f"{name.replace('_', ' ').capitalize()}: not one of the choices", name)
            out[name] = value
    if "lots" in values:
        lots = values["lots"]
        if lots is not None and (not _whole(lots) or lots < 1):
            raise PageError(422, "Lots must be a whole number of 1 or more", "lots")
        out["lots"] = lots
    if "strike_offset" in values:
        offset = values["strike_offset"]
        if offset is not None and (not _whole(offset) or offset < 0):
            raise PageError(422, "Strikes away from ATM must be a whole number of 0 or more", "strike_offset")
        out["strike_offset"] = offset
    if "premium_stop_pct" in values:
        pct = values["premium_stop_pct"]
        if pct is not None and (isinstance(pct, bool) or not isinstance(pct, (int, float)) or not 0 < pct < 100):
            raise PageError(422, "Premium stop must be a percent above 0 and below 100", "premium_stop_pct")
        out["premium_stop_pct"] = pct
    if "chart_exit" in values:
        flag = values["chart_exit"]
        if flag is not None and not isinstance(flag, bool):
            raise PageError(422, "Exit at the reading's levels must be on or off", "chart_exit")
        out["chart_exit"] = True if flag else None          # off = not set (removed from the row)
    return out


# --- reads ------------------------------------------------------------------------------------------------------------------

async def _row(session: AsyncSession, tenant_id: int) -> dict[str, Any] | None:
    raw = (await R._stored_settings(session, B.SETTINGS_KEY)).get(str(int(tenant_id)))
    return dict(raw) if isinstance(raw, Mapping) else None


async def _open(session: AsyncSession, tenant_id: int) -> tuple[bool, str | None]:
    """(the organisation may use the bot, the plain reason when not) - the bot's own rule without its `bot.on`."""
    from app.platform.controls import flag_enabled
    if not await flag_enabled(session, B.FLAG, tenant_id):
        return False, FLAG_OFF
    if not await B.enabled(session, tenant_id, None):
        return False, NOT_OPEN
    return True, None


def _engine_missing() -> str | None:
    from app.platform.controls import engine_missing_flags
    return engine_missing_flags().get(B.FLAG)


async def _needs(session: AsyncSession, row: Mapping[str, Any] | None) -> list[str]:
    """What his own settings still lack before the bot can enter (the bot's own checks, read only)."""
    if row is None:
        return []
    user_id = row.get("user_id")
    user = await session.get(User, user_id) if _whole(user_id) else None
    if user is None or not user.is_active:
        return [NO_ACCOUNT]
    from app.execution import approval, automation
    bot = B.bot_values(row)
    out: list[str] = []
    _rules, missing = await B.contract_rules(session, user, bot)
    if missing:
        out.append(missing)
    if not await approval.required(session, user.tenant_id, None, user.id) and await automation.entry_mode(session, None, user.id) is None:
        out.append(automation.needs_setting("approval_mode"))
    return out


def settings_of(row: Mapping[str, Any] | None) -> dict[str, Any]:
    bot = B.bot_values(row)
    out: dict[str, Any] = {name: bot.get(name) for name in OPTIONAL}
    out["on"] = bot.get("on") is not False
    out["mode"] = str(bot.get("mode") or "PAPER").upper()
    out["chart_exit"] = bot.get("chart_exit") is True
    return out


async def signals(session: AsyncSession, tenant_id: int) -> list[dict[str, Any]]:
    """The organisation's newest AMW signals with the bot's outcome. The internal levels are never sent."""
    from app.signals import language
    rows = list(await session.scalars(select(RuntimeCounterRecord).where(RuntimeCounterRecord.name == B.DEDUPE)
                                      .order_by(RuntimeCounterRecord.id.desc()).limit(SIGNAL_ROWS_READ)))
    mine = [(r.id, R._load(r)) for r in rows]
    mine = [(i, v) for i, v in mine if v.get("tenant_id") == tenant_id][:SIGNALS_SHOWN]
    ids = [int(v["history_id"]) for _, v in mine if _whole(v.get("history_id"))]
    texts: dict[int, str | None] = {}
    if ids:
        for h in await session.scalars(select(SignalHistoryRecord).where(SignalHistoryRecord.id.in_(ids),
                                                                         SignalHistoryRecord.tenant_id == tenant_id)):
            try:
                reasons = json.loads(h.reasons_json or "[]")
            except ValueError:
                reasons = []
            texts[h.id] = reasons[0] if reasons and isinstance(reasons[0], str) else None
    out = []
    for row_id, v in mine:
        shown = str(v.get("shown") or str(v.get("symbol") or "").split(":")[-1])
        text = texts.get(v.get("history_id")) if _whole(v.get("history_id")) else None
        if text:
            text = language.withheld(text, "signal_own", own_symbols=[shown])
        bot = v.get("bot") if isinstance(v.get("bot"), Mapping) else None
        out.append({
            "id": row_id, "symbol": shown, "side": v.get("side") if v.get("side") in language.SIDES else None,
            "timeframe": language.TIMEFRAMES.get(str(v.get("timeframe") or ""), v.get("timeframe")), "bar_end": v.get("bar_end"),
            "text": text, "status": bot.get("status") if bot else None, "reason": bot.get("reason") if bot else None,
            "handled_at": bot.get("at") if bot else None, "mode": bot.get("mode") if bot else None,
        })
    return out


async def trades(session: AsyncSession, tenant_id: int) -> list[dict[str, Any]]:
    """The bot's positions and trades (strategy `amw_a1`) of the organisation, newest first - the existing trade rows."""
    from app.trading.routes import TradeRecordResponse
    rows = await session.scalars(select(TradeRecord).where(TradeRecord.tenant_id == tenant_id, TradeRecord.strategy_id == B.STRATEGY_ID)
                                 .order_by(TradeRecord.entry_time.desc(), TradeRecord.id.desc()).limit(TRADES_SHOWN))
    keep = ("id", "mode", "symbol", "direction", "entry_time", "entry_price", "quantity", "exit_time", "exit_price", "exit_reason",
            "pnl", "instrument_kind", "lot_size", "expiry", "option_position", "underlying_symbol")
    return [{k: getattr(TradeRecordResponse.from_record(r), k) for k in keep} for r in rows]


async def read(session: AsyncSession, user: User) -> dict[str, Any]:
    """Everything the page shows for the caller's organisation."""
    from app.core.enums import UserRole
    from app.platform import live_switch
    tenant_id = int(user.tenant_id)
    available, closed = await _open(session, tenant_id)
    missing_engine = _engine_missing()
    row = await _row(session, tenant_id) if available else None
    settings = settings_of(row)
    if not available:
        state, reason = "unavailable", closed
    elif missing_engine:
        state, reason = "no_engine", missing_engine
    elif row is None:
        state, reason = "waiting", NO_ROW
    elif not settings["on"]:
        state, reason = "off", BOT_OFF
    else:
        state, reason = "on", RUNNING
    symbols = [str((s or {}).get("name") or (s or {}).get("key") or "") for s in (row or {}).get("symbols") or [] if isinstance(s, Mapping)]
    can_edit = available and user.role in (UserRole.OWNER.value, UserRole.SUPER_ADMIN.value)
    return {
        "available": available,
        "status": {"state": state, "reason": reason, "flag_on": closed != FLAG_OFF, "bot_on": settings["on"] if row is not None else None,
                   "engine_installed": missing_engine is None, "symbols": symbols,
                   "needs": await _needs(session, row) if available else []},
        "settings": settings,
        "choices": choices(),
        "can_edit": can_edit,
        "live_refusal": await live_switch.live_refusal(session, tenant_id) if available else None,
        "signals": await signals(session, tenant_id) if available else [],
        "trades": await trades(session, tenant_id) if available else [],
    }


# --- the one write ------------------------------------------------------------------------------------------------------------

async def save(session: AsyncSession, user: User, values: Mapping[str, Any]) -> list[str]:
    """Store his bot settings in his organisation's row (validated; LIVE refused while it is not open for him). Returns the
    keys changed. Commits through `engine_runner.save_settings`; the caller checks the role."""
    from app.audit.log import write_audit_log
    from app.platform import live_switch
    tenant_id = int(user.tenant_id)
    available, closed = await _open(session, tenant_id)
    if not available:
        raise PageError(403, closed or NOT_OPEN)
    clean = validate(values)
    if clean.get("mode") == "LIVE":
        refusal = await live_switch.live_refusal(session, tenant_id)
        if refusal:
            raise PageError(409, refusal, "mode")
    row = await _row(session, tenant_id)
    if row is None:
        await B.seed(session)                     # the bot's own once-only creation of the row (never LIVE)
        row = await _row(session, tenant_id)
        if row is None:
            raise PageError(409, NO_ACCOUNT)
    bot = B.bot_values(row)
    changed = [k for k, v in clean.items() if bot.get(k) != v]
    for name, value in clean.items():
        if value is None:
            bot.pop(name, None)
        else:
            bot[name] = value
    row["bot"] = bot
    if changed:
        await write_audit_log(session, tenant_id, user.id, EVENT, f"changed: {', '.join(sorted(changed))}")
    try:
        await R.save_settings(session, tenant_id, row, user, key=B.SETTINGS_KEY)
    except R.SettingsProblem as exc:
        await session.rollback()
        raise PageError(409, f"The bot's settings cannot be used: {exc}") from exc
    return changed


__all__ = ["EVENT", "FIELDS", "PageError", "choices", "validate", "settings_of", "signals", "trades", "read", "save"]
