"""TG-CAT: every sender outside the outbox asks `tg_filter.allows` right before its Telegram send.

Per sender: False -> no Telegram send, the non-Telegram effect (stored card / notification / mark) still happens;
True -> the Telegram send is made. Fakes only (no database): the senders' own imports are patched at their source."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from app.alerts import tg_filter


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


class Rig:
    """Records the category asked, every Telegram send and every stored notification."""

    def __init__(self) -> None:
        self.allowed = True
        self.asked: list[str] = []
        self.sent: list[Any] = []
        self.notified: list[Any] = []


@pytest.fixture
def rig(monkeypatch) -> Rig:
    r = Rig()

    async def allows(session, tenant_id, category, *, severity=None, now=None):
        r.asked.append(category)
        return r.allowed

    async def send_telegram(config, text, client=None, chat_id=None, **kw):
        r.sent.append((chat_id, text))

    async def destination(session, user):
        return (SimpleNamespace(), "chat-1")

    async def notify(session, tenant_id, event_type, **kw):
        r.notified.append((event_type, kw.get("title")))

    monkeypatch.setattr("app.alerts.tg_filter.allows", allows)
    monkeypatch.setattr("app.alerts.dispatcher.send_telegram", send_telegram)
    monkeypatch.setattr("app.alerts.channels.decrypt_config", lambda channel: SimpleNamespace(bot_token="t"))
    monkeypatch.setattr("app.rhythm.deliver.destination", destination)
    monkeypatch.setattr("app.notifications.service.notify", notify)
    return r


class _UserSession:
    """A session whose `get` answers a user of tenant 7."""

    async def get(self, model, ident):
        return SimpleNamespace(id=ident, tenant_id=7, role="USER", email=None)


# --- 3. live price stream (ACCOUNT) and 5. runner offline (ACCOUNT) ---------------------------------------------------

@pytest.mark.parametrize("allowed", [False, True])
def test_stream_alert_telegram(rig, allowed):
    from app.market_data import stream_alert
    rig.allowed = allowed
    _run(stream_alert._telegram_to_user(_UserSession(), 7, 1, "Live prices stopped", "msg", None, None))
    assert rig.asked == [tg_filter.ACCOUNT]
    assert len(rig.sent) == (1 if allowed else 0)


@pytest.mark.parametrize("allowed", [False, True])
def test_runner_offline_telegram(rig, allowed):
    from app.runner_link import service
    rig.allowed = allowed
    _run(service._telegram(_UserSession(), 7, 1, "Runner offline", "msg", None))
    assert rig.asked == [tg_filter.ACCOUNT]
    assert len(rig.sent) == (1 if allowed else 0)


# --- 4. watchlist screen match (WATCH) ---------------------------------------------------------------------------------

@pytest.mark.parametrize("allowed", [False, True])
def test_watchlist_screen_alert(rig, allowed):
    from app.screener import watch_screen_routes as R
    rig.allowed = allowed
    user = SimpleNamespace(id=1, tenant_id=7)
    body = SimpleNamespace(list_key="k", screen_id=3, list_name="My list")
    _run(R._deliver(None, user, body, "My screen", ["ABC"], True))
    assert len(rig.notified) == 1                                  # the in-app alert is unchanged
    assert rig.asked == [tg_filter.WATCH]
    assert len(rig.sent) == (1 if allowed else 0)


# --- 6. journal digest (REPORTS) ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("allowed", [False, True])
def test_journal_digest(rig, allowed):
    from app.journal import deliver
    rig.allowed = allowed
    user = SimpleNamespace(id=1, tenant_id=7, role="USER", email=None)
    result = _run(deliver._send(None, user, {"telegram": True}, "Journal", ["a line"], None))
    assert rig.asked == [tg_filter.REPORTS]
    assert len(rig.sent) == (1 if allowed else 0)
    assert result is allowed


def test_journal_digest_email_still_goes_when_telegram_is_filtered(rig, monkeypatch):
    from app.journal import deliver
    from app.notifications import mailer
    mails: list[str] = []

    async def fake_mail(to, subject, body):
        mails.append(to)
        return True
    monkeypatch.setattr(mailer, "send", fake_mail)
    rig.allowed = False
    user = SimpleNamespace(id=1, tenant_id=7, role="USER", email="a@example.com")
    assert _run(deliver._send(None, user, {"telegram": True, "email": True}, "Journal", ["x"], None)) is True
    assert mails == ["a@example.com"] and not rig.sent


# --- 7. daily rhythm briefs (REPORTS) ----------------------------------------------------------------------------------

@pytest.mark.parametrize("allowed", [False, True])
def test_daily_rhythm_brief(rig, monkeypatch, allowed):
    from app.rhythm import build, deliver
    rig.allowed = allowed
    marks: dict[str, Any] = {}
    built: list[str] = []

    async def read_marks(session, me):
        return None, dict(marks)

    async def write_mark(session, me, row, new, now):
        marks.update(new)
        return row

    async def build_brief(session, me, kind, now):
        built.append(kind)
        return {"has_content": True}
    monkeypatch.setattr(deliver, "read_marks", read_marks)
    monkeypatch.setattr(deliver, "write_mark", write_mark)
    monkeypatch.setattr(deliver, "render_html", lambda brief, base: "brief")
    monkeypatch.setattr(deliver, "open_button", lambda base: None)
    monkeypatch.setattr(build, "build", build_brief)
    user = SimpleNamespace(id=1, tenant_id=7, role="USER")
    sent = _run(deliver._send_user(None, user, ["pre_market"], datetime(2026, 1, 5, 4, 0, tzinfo=UTC), None, None))
    assert rig.asked == [tg_filter.REPORTS]
    assert sent == (1 if allowed else 0) and len(rig.sent) == sent
    assert marks                                                   # the period is marked either way


# --- 8. daily market report (REPORTS) ----------------------------------------------------------------------------------

@pytest.mark.parametrize("allowed", [False, True])
def test_daily_report_send_pending(rig, monkeypatch, allowed):
    from app.daily_report import telegram as T
    rig.allowed = allowed
    report = SimpleNamespace(status="ok", content_json='{"trade_date": "2026-01-05", "info_line": "i"}')
    send_row = SimpleNamespace(id=1, tenant_id=7, user_id=1, status="queued", attempts=0, error=None, sent_at=None)
    calls: list[str] = []

    class Session:
        async def get(self, model, ident):
            return report if model is T.SharedDailyReportRecord else send_row

        async def scalars(self, stmt):
            return [send_row]

        async def commit(self):
            pass

    async def flag_on(session, tenant_id, memo=None):
        return True

    async def wants(session, tenant_id, user_id):
        return True

    async def own_chat(session, tenant_id, user_id):
        return SimpleNamespace(bot_token="tok"), "chat-1"

    async def call_paced(client, token, method, sleep, **kw):
        calls.append(method)
        return {}

    async def no_sleep(_):
        return None
    monkeypatch.setattr(T, "flag_on", flag_on)
    monkeypatch.setattr(T, "wants", wants)
    monkeypatch.setattr(T, "own_chat", own_chat)
    monkeypatch.setattr(T, "_call_paced", call_paced)
    monkeypatch.setattr(T, "message_html", lambda r: "text")
    out = _run(T.send_pending(Session(), 1, client=SimpleNamespace(aclose=None), sleep=no_sleep, pdf=b"%PDF"))
    assert rig.asked == [tg_filter.REPORTS]
    if allowed:
        assert out["sent"] == 1 and send_row.status == "sent" and calls == ["sendMessage", "sendDocument"]
    else:
        assert out["skipped"] == 1 and send_row.status == "skipped" and not calls     # like "turned off"


# --- 9. Vision scan alert / daily review (ALERTS) ----------------------------------------------------------------------

@pytest.mark.parametrize("allowed", [False, True])
def test_vision_report_photo(rig, monkeypatch, allowed):
    from app.ai import vision_audit as V
    rig.allowed = allowed
    photos: list[str] = []

    async def linked_chat(session, tenant_id, user_id):
        return SimpleNamespace(chat_id="c1")

    async def ensure_key(session, tenant_id):
        return None

    async def send_photo(token, chat, png, caption, client=None):
        photos.append(chat)

    class Session:
        async def scalar(self, stmt):
            return SimpleNamespace(enabled=True)
    monkeypatch.setattr("app.alerts.links.linked_chat", linked_chat)
    monkeypatch.setattr("app.secrets_store.envelope.ensure_tenant_key", ensure_key)
    monkeypatch.setattr(V, "send_photo", send_photo)
    row = SimpleNamespace(telegram_status="off", telegram_error=None)
    owner = SimpleNamespace(id=1, tenant_id=7)
    prefs = SimpleNamespace(channel_telegram=True)
    _run(V._deliver_telegram(Session(), row, owner, prefs, b"png", "cap", None))
    assert rig.asked == [tg_filter.ALERTS]
    assert photos == (["c1"] if allowed else [])
    assert row.telegram_status == ("sent" if allowed else "off")    # a skipped one leaves the row as it was


# --- 10. pre-open charts (REPORTS) -------------------------------------------------------------------------------------

@pytest.mark.parametrize("allowed", [False, True])
def test_preopen_charts(rig, monkeypatch, allowed):
    from app.workers import preopen_charts as P
    rig.allowed = allowed

    async def target(session, user):
        return "chat-1", "tok", None
    monkeypatch.setattr("app.screener.evidence_store._telegram_target", target)
    user = SimpleNamespace(id=1, tenant_id=7)
    out = _run(P.run_tenant(None, SimpleNamespace(symbols=[]), user, None, None, datetime.now(UTC)))
    assert rig.asked == [tg_filter.REPORTS]
    if allowed:
        assert "reason" not in out
    else:
        assert out == {"sent": 0, "reason": "telegram_not_ticked"}


# --- 1. Copilot watch card (WATCH) and 2. watched chart area card (WATCH) -----------------------------------------------

def _card(i: int = 1) -> SimpleNamespace:
    return SimpleNamespace(key=f"k{i}", kind="near", title="T", message="M", symbol="ABC", holds=False, trade_id=None)


@pytest.mark.parametrize("module_name", ["app.ai.watch", "app.charts.workspace_watch"])
@pytest.mark.parametrize("allowed", [False, True])
def test_watch_cards(rig, monkeypatch, module_name, allowed):
    import importlib
    mod = importlib.import_module(module_name)
    watch = importlib.import_module("app.ai.watch")
    rig.allowed = allowed
    written: list[Any] = []

    async def read_marks(session, user, *a):
        return SimpleNamespace(), {"since": "2026-01-01T00:00:00+00:00"}

    async def write_marks(session, user, row, value, now, *a):
        written.append(value)

    async def evaluate(session, user, choice, now, *a):
        return [_card()]
    monkeypatch.setattr(watch, "read_marks", read_marks)
    monkeypatch.setattr(watch, "write_marks", write_marks)
    monkeypatch.setattr(mod, "evaluate", evaluate)
    monkeypatch.setattr(mod, "metadata", lambda card: "{}")
    monkeypatch.setattr(mod, "telegram_html", lambda card: "card")
    user = SimpleNamespace(id=1, tenant_id=7)
    _run(mod._run_user(None, user, {"telegram": True}, datetime(2026, 1, 5, tzinfo=UTC), None))
    assert len(rig.notified) == 1                                  # the card stays in the app
    assert rig.asked == [tg_filter.WATCH]
    assert len(rig.sent) == (1 if allowed else 0)
    assert written                                                 # bookkeeping unchanged
