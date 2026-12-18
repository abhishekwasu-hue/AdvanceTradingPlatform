"""TG-CAT (owner 18 Dec): Telegram message categories the trader ticks in Settings; only the ticked kinds reach his
Telegram, and while the market is open only trading messages (signals, entries / exits) reach it.

The choice lives on the organisation's Telegram channel (its stored config, like the push categories): `categories` (None =
every category, the state before TG-CAT) and `trading_hours_only` (default True: the owner's rule holds from the deploy
on, also for a channel stored before TG-CAT; he can switch it off in Settings). Operational only: nothing here reads a
chart.

Always delivered, whatever the choice: EMERGENCY messages (kill switch, emergency exit - the same rule the phone push
categories use, app/alerts/deeplink.push_wanted) and replies to what he typed or tapped in Telegram (those never come
through here). A message not sent is still in the app's Notifications list; nothing is deleted.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Mapping, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import NotificationSeverity, NotificationType

logger = logging.getLogger(__name__)

SIGNALS, TRADES, RISK, ALERTS, READS, WATCH, REPORTS, ACCOUNT = (
    "signals", "trades", "risk", "alerts", "reads", "watch", "reports", "account")

# The order is the Settings list's order; the words are the UI's.
CATEGORIES: dict[str, str] = {
    SIGNALS: "Signals",
    TRADES: "Entries, exits and approvals",
    RISK: "Risk limits and loss limit",
    ALERTS: "Screen, OI and news alerts",
    READS: "Chart reads (engine / AI)",
    WATCH: "Watched charts and screens",
    REPORTS: "Reports and briefs",
    ACCOUNT: "Broker, account and system",
}
TRADING = frozenset({SIGNALS, TRADES})            # owner: in trading hours only signals and entry / exit messages

_BY_EVENT: dict[str, str] = {
    NotificationType.ENTRY.value: TRADES,
    NotificationType.EXIT.value: TRADES,
    NotificationType.REJECTION.value: TRADES,
    NotificationType.EMERGENCY_EXIT.value: TRADES,
    NotificationType.AI_PROPOSAL.value: TRADES,           # an approval request is the entry itself, waiting for his tap
    NotificationType.SCREEN_ALERT.value: ALERTS,
    NotificationType.OI_BANNER.value: ALERTS,
    NotificationType.NEWS_ALERT.value: ALERTS,
    NotificationType.RISK_REJECTION.value: RISK,
    NotificationType.DAILY_LOSS_LIMIT.value: RISK,
    NotificationType.SETTLEMENT_WARNING.value: RISK,
    NotificationType.STRUCTURE_INCOMPLETE.value: RISK,
    NotificationType.COPILOT_WATCH.value: WATCH,
    NotificationType.EOD_SUMMARY.value: REPORTS,
    NotificationType.THESIS_REPORT.value: REPORTS,
    NotificationType.MARKETPLACE.value: REPORTS,
}


def category_of(event_type: str, metadata_json: Optional[str] = None) -> str:
    """The category of one stored notification. An automatic entry announced as a screen alert (it carries its
    execution intent) is an entry; an unknown event type is an account / system message."""
    if event_type == NotificationType.SCREEN_ALERT.value and metadata_json:
        try:
            meta = json.loads(metadata_json)
        except ValueError:
            meta = {}
        if isinstance(meta, Mapping) and meta.get("execution_intent_id") is not None:
            return TRADES
    return _BY_EVENT.get(event_type, ACCOUNT)


def clean_categories(value: Any) -> Optional[list[str]]:
    """None (every category) or the known categories in the Settings order; raises ValueError on an unknown one."""
    if value is None:
        return None
    if not isinstance(value, (list, tuple)):
        raise ValueError("categories must be a list")
    unknown = [str(v) for v in value if v not in CATEGORIES]
    if unknown:
        raise ValueError(f"Unknown Telegram categories: {', '.join(unknown)}")
    return [c for c in CATEGORIES if c in set(value)]


def choice_of(raw: Mapping[str, Any] | None) -> dict[str, Any]:
    """{"categories": list | None, "trading_hours_only": bool} from a stored Telegram channel config."""
    raw = raw or {}
    try:
        cats = clean_categories(raw.get("categories"))
    except ValueError:
        cats = None
    return {"categories": cats, "trading_hours_only": bool(raw.get("trading_hours_only", True))}


def wanted(choice: Mapping[str, Any], category: str, *, market_open: bool, severity: Optional[str] = None) -> bool:
    """Pure: may a message of `category` go to his Telegram now?"""
    if severity == NotificationSeverity.EMERGENCY.value:
        return True
    cats = choice.get("categories")
    if cats is not None and category not in set(cats):
        return False
    if choice.get("trading_hours_only") and market_open and category not in TRADING:
        return False
    return True


def reason(choice: Mapping[str, Any], category: str, *, market_open: bool) -> str:
    """Why a message was not sent, in words (kept on the delivery row)."""
    cats = choice.get("categories")
    if cats is not None and category not in set(cats):
        return f"Telegram: '{CATEGORIES.get(category, category)}' is not ticked in Settings"
    return "Telegram: trading hours - only signals and entries / exits are sent"


async def market_open(session: AsyncSession, now: Optional[datetime] = None) -> bool:
    """The NSE regular session is open by the app's calendar (holidays included)."""
    from app.market_data.calendar import market_session_status
    return (await market_session_status(session, now or datetime.now(timezone.utc), "NSE")).is_open


async def tenant_choice(session: AsyncSession, tenant_id: int) -> dict[str, Any]:
    """The organisation's Telegram choice; every category and no hours rule when it has no Telegram channel."""
    from app.alerts.channels import decrypt_raw
    from app.alerts.platform_bot import telegram_channel
    record = await telegram_channel(session, tenant_id)
    if record is None:
        return choice_of(None)
    try:
        return choice_of(decrypt_raw(record))
    except Exception as exc:  # noqa: BLE001 - an unreadable config never blocks a message (the old behaviour)
        logger.warning("Telegram choice of tenant %s not read (%s)", tenant_id, exc.__class__.__name__)
        return choice_of(None)


async def allows(session: AsyncSession, tenant_id: int, category: str, *, severity: Optional[str] = None,
                 now: Optional[datetime] = None) -> bool:
    """One check for a sender outside the outbox (Vision notes, watch cards, reports): may this message go now?"""
    choice = await tenant_choice(session, tenant_id)
    if choice["categories"] is None and not choice["trading_hours_only"]:
        return True                                    # nothing filtered: no calendar read
    is_open = await market_open(session, now) if choice["trading_hours_only"] else False
    ok = wanted(choice, category, market_open=is_open, severity=severity)
    if not ok:
        logger.info("Telegram %s message for tenant %s not sent: %s", category, tenant_id, reason(choice, category, market_open=is_open))
    return ok


__all__ = ["CATEGORIES", "TRADING", "category_of", "clean_categories", "choice_of", "wanted", "reason", "market_open",
           "tenant_choice", "allows"]
