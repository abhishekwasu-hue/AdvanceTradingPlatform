"""TG-CAT (owner 18 Dec): Telegram message categories he ticks in Settings, and in trading hours only signals and
entries / exits. app/alerts/tg_filter + the outbox gate (dispatcher._telegram_choice_gate) + the choice routes."""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.alerts import dispatcher, tg_filter
from app.core.enums import AlertChannelType, NotificationSeverity, NotificationType
from tests.test_auth_api import _session_factory, client
from tests.test_phase_l_ai import _owner

# --- the rule (pure) ------------------------------------------------------------------------------------------------------

def test_every_category_and_no_hours_rule_lets_everything_through():
    choice = {"categories": None, "trading_hours_only": False}
    assert all(tg_filter.wanted(choice, c, market_open=True) for c in tg_filter.CATEGORIES)


def test_only_ticked_categories_go():
    choice = {"categories": ["signals", "trades", "reports"], "trading_hours_only": False}
    assert tg_filter.wanted(choice, "reports", market_open=False)
    assert not tg_filter.wanted(choice, "reads", market_open=False)
    assert "not ticked" in tg_filter.reason(choice, "reads", market_open=False)


def test_trading_hours_only_signals_and_entries_exits():
    choice = {"categories": None, "trading_hours_only": True}
    for c in tg_filter.CATEGORIES:
        assert tg_filter.wanted(choice, c, market_open=True) == (c in ("signals", "trades"))
        assert tg_filter.wanted(choice, c, market_open=False)                 # after the close: every ticked kind
    assert "trading hours" in tg_filter.reason(choice, "reads", market_open=True)


def test_an_emergency_always_goes():
    choice = {"categories": [], "trading_hours_only": True}
    assert tg_filter.wanted(choice, "account", market_open=True, severity=NotificationSeverity.EMERGENCY.value)
    assert not tg_filter.wanted(choice, "trades", market_open=True, severity=NotificationSeverity.CRITICAL.value)


def test_categories_of_the_stored_notifications():
    assert tg_filter.category_of(NotificationType.ENTRY.value) == "trades"
    assert tg_filter.category_of(NotificationType.AI_PROPOSAL.value) == "trades"
    assert tg_filter.category_of(NotificationType.SCREEN_ALERT.value) == "alerts"
    assert tg_filter.category_of(NotificationType.SCREEN_ALERT.value, json.dumps({"execution_intent_id": 7})) == "trades"
    assert tg_filter.category_of(NotificationType.EOD_SUMMARY.value) == "reports"
    assert tg_filter.category_of("SOMETHING_NEW") == "account"


def test_a_stored_config_before_tg_cat_reads_every_category_with_the_hours_rule_on():
    assert tg_filter.choice_of({"chat_id": "1"}) == {"categories": None, "trading_hours_only": True}
    with pytest.raises(ValueError):
        tg_filter.clean_categories(["signals", "nonsense"])


# --- the outbox gate --------------------------------------------------------------------------------------------------------

def _channel(raw):
    return SimpleNamespace(channel_type=AlertChannelType.TELEGRAM.value, raw=raw)


def _gate(monkeypatch, raw, event, *, is_open, severity=NotificationSeverity.WARNING.value, meta=None):
    monkeypatch.setattr(dispatcher, "decrypt_raw", lambda ch: ch.raw)

    async def _open(session, now=None):
        return is_open
    monkeypatch.setattr(tg_filter, "market_open", _open)
    note = SimpleNamespace(event_type=event, metadata_json=meta, severity=severity)
    return asyncio.run(dispatcher._telegram_choice_gate(None, _channel(raw), note))


def test_the_outbox_skips_a_report_in_trading_hours_and_keeps_an_entry(monkeypatch):
    raw = {"chat_id": "1", "trading_hours_only": True}
    with pytest.raises(dispatcher.DeliverySkipped) as skipped:
        _gate(monkeypatch, raw, NotificationType.EOD_SUMMARY.value, is_open=True)
    assert skipped.value.reason_code == "telegram_choice"
    assert _gate(monkeypatch, raw, NotificationType.ENTRY.value, is_open=True) is None
    assert _gate(monkeypatch, raw, NotificationType.EOD_SUMMARY.value, is_open=False) is None


def test_the_outbox_skips_an_unticked_category_any_time(monkeypatch):
    raw = {"chat_id": "1", "categories": ["signals", "trades"], "trading_hours_only": False}
    with pytest.raises(dispatcher.DeliverySkipped):
        _gate(monkeypatch, raw, NotificationType.BROKER_DISCONNECT.value, is_open=False)
    assert _gate(monkeypatch, raw, NotificationType.EMERGENCY_EXIT.value, is_open=False,
                 severity=NotificationSeverity.EMERGENCY.value) is None


# --- the routes -------------------------------------------------------------------------------------------------------------

async def _link(tenant_id: int, user_id: int, chat: str) -> None:
    from app.alerts import platform_bot
    async with _session_factory() as session:
        code, _ = await platform_bot.new_code(session, tenant_id, user_id)
        record, why = await platform_bot.consume(session, code, chat, chat)
        assert record is not None and why == "linked"
        await session.commit()


def test_the_choice_is_saved_shown_and_kept_on_a_reconnect():
    headers, me = _owner(f"tgcat-{uuid.uuid4().hex[:8]}@example.com")
    off = client.get("/api/alerts/telegram/choice", headers=headers).json()
    assert off["connected"] is False
    assert client.put("/api/alerts/telegram/choice", headers=headers, json={"categories": None}).status_code == 409
    chat = str(700000000 + uuid.uuid4().int % 99999999)
    asyncio.run(_link(me["tenant_id"], me["id"], chat))
    got = client.get("/api/alerts/telegram/choice", headers=headers).json()
    assert got["connected"] and got["trading_hours_only"] is True and all(c["on"] for c in got["categories"])
    assert [c["key"] for c in got["categories"] if c["trading"]] == ["signals", "trades"]
    saved = client.put("/api/alerts/telegram/choice", headers=headers,
                       json={"categories": ["trades", "signals"], "trading_hours_only": False})
    assert saved.status_code == 200, saved.text
    on = {c["key"]: c["on"] for c in saved.json()["categories"]}
    assert on["signals"] and on["trades"] and not on["reads"] and saved.json()["trading_hours_only"] is False
    assert client.put("/api/alerts/telegram/choice", headers=headers, json={"categories": ["nope"]}).status_code == 422
    asyncio.run(_link(me["tenant_id"], me["id"], chat))                       # Connect Telegram again
    again = client.get("/api/alerts/telegram/choice", headers=headers).json()
    assert {c["key"] for c in again["categories"] if c["on"]} == {"signals", "trades"} and again["trading_hours_only"] is False

    async def allowed(category):
        async with _session_factory() as session:
            return await tg_filter.allows(session, me["tenant_id"], category, now=datetime.now(timezone.utc))
    assert asyncio.run(allowed("trades")) and not asyncio.run(allowed("reads"))
