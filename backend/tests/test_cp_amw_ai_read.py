"""CP-AMW-AI (owner 13 Dec, "keep both"): POST /api/copilot/amw-vision/read queues ONE FULL vision read for NIFTY on the
same queue as the Telegram Re-read button. Owner account only (owner's organisation + flag amw_vision + is_owner);
NIFTY only; the daily cap applies; a second press while one is queued adds nothing; no model call, no order."""
from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace as NS

from app.amw_vision import copilot as C
from app.amw_vision import live as L
from app.amw_vision import live_store as S
from app.platform import live_owner
from tests.test_amw_vision_live import _clean  # noqa: F401 - wipes the live store around each test
from tests.test_auth_api import _session_factory
from tests.test_m72_pr1c_planner import _run

TID = 616161
NOW = datetime(2030, 1, 7, 10, 5, tzinfo=UTC)
OWNER = NS(id=1, tenant_id=TID)


def _setup(monkeypatch, *, flag_on=True, owner_ids=(1,)):
    async def owner(_session):
        return (TID, OWNER) if flag_on else None
    monkeypatch.setattr(L, "owner", owner)
    monkeypatch.setattr(live_owner, "is_owner", lambda u: u is not None and u.id in owner_ids)


def _read(user, symbol="NIFTY"):
    async def go():
        async with _session_factory() as s:
            return await C.queue_read(s, user, symbol, now=NOW)
    return _run(go())


def _queued():
    async def go():
        async with _session_factory() as s:
            return [v for _k, v in await S.rows(s, "q:") if isinstance(v, dict) and v.get("status") == "queued"]
    return _run(go())


def test_owner_queues_one_full_read_on_the_telegram_queue(monkeypatch):
    _setup(monkeypatch)
    out = _read(OWNER)
    assert out["ok"] is True and out["text"].startswith("FULL read queued")
    q = _queued()
    assert len(q) == 1 and q[0]["mode"] == "FULL" and q[0]["trigger"] == C.TRIGGER
    again = _read(OWNER, "NIFTY 50")                                  # a second press adds nothing
    assert again["ok"] is True and again["text"] == "A FULL read is already queued."
    assert len(_queued()) == 1


def test_not_the_owner_flag_off_or_other_symbol_queues_nothing(monkeypatch):
    _setup(monkeypatch, flag_on=False)
    assert _read(OWNER) == {"ok": False, "text": C.OFF}
    _setup(monkeypatch)
    assert _read(NS(id=2, tenant_id=TID)) == {"ok": False, "text": C.OFF}          # a colleague in the same organisation
    assert _read(NS(id=1, tenant_id=TID + 1)) == {"ok": False, "text": C.OFF}      # another organisation
    assert _read(None) == {"ok": False, "text": C.OFF}
    assert _read(OWNER, "BANKNIFTY") == {"ok": False, "text": C.NIFTY_ONLY}
    assert _queued() == []


def test_daily_cap_is_kept(monkeypatch):
    _setup(monkeypatch)
    import app.amw_vision.live_store as LS

    monkeypatch.setattr(LS, "capped", lambda *_a, **_k: True)
    out = _read(OWNER)
    assert out["ok"] is False and out["text"].startswith("Daily cap reached")
    assert _queued() == []


def test_the_module_imports_no_order_or_model_path():
    src = open(C.__file__, encoding="utf-8").read()
    for word in ("anthropic", "place_order", "broker", "executor", "atp_private"):
        assert word not in src
