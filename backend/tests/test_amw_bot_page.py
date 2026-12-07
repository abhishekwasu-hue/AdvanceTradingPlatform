"""AMW-BOT B6: the AMW A1 bot page's API (app/amw_bot/page.py, app/amw_bot/routes.py). Every value is made up.

Covered: `ui_v2` off => 404; the owner's organisation reads its status (engine installed or not, the bot on / off, what his
settings still lack) and saves its bot settings (validated on the server; an empty field is removed, so the bot falls back to
his Trade settings); LIVE refused while the PAPER lock holds; a USER-role member reads but cannot save; another organisation
(no `amw_a1_bot_users`) sees "not open" and cannot change the owner's row; the flag off closes it; the recent signals carry the
bot's outcome and their own words (advice wording withheld), the trades are the organisation's `amw_a1` rows only, and the
internal levels are never sent.
"""
import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete

from app.ai.compliance_terms import ACK_VERSION
from app.amw_a1 import loader as amw_loader
from app.amw_bot import page
from app.auth.security import hash_password
from app.db.models import PlatformControlRecord, RuntimeCounterRecord, SignalHistoryRecord, TradeRecord, User
from app.platform import controls
from app.workers import amw_a1_bot as B
from app.workers import engine_runner as R
from tests.test_amw2_watchlists import _set_flag
from tests.test_auth_api import _register, _session_factory, client

pytestmark = [pytest.mark.real_option_defaults, pytest.mark.real_automation, pytest.mark.real_order_defaults,
              pytest.mark.real_position_size]

URL = "/api/amw-a1-bot"


def _run(coro):
    return asyncio.run(coro)


class Engine:
    """Stands in for the installed private engine (only `load() is not None` is read here)."""
    name, version = "amw_a1", "0.0.0-test"


@pytest.fixture(autouse=True)
def _fresh():
    amw_loader.reset_for_tests()

    async def forget():
        async with _session_factory() as session:
            await session.execute(delete(PlatformControlRecord).where(PlatformControlRecord.key == B.SETTINGS_KEY))
            await session.execute(delete(RuntimeCounterRecord).where(RuntimeCounterRecord.name == B.DEDUPE))
            await session.commit()
    _run(forget())
    amw_loader.set_for_tests(Engine())
    yield
    amw_loader.reset_for_tests()


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _org(monkeypatch, *, owner: bool = True) -> tuple[int, int, str]:
    """A new organisation with `ui_v2` on; the owner's organisation when `owner`."""
    email = f"amwpage-{uuid.uuid4().hex[:8]}@example.com"
    token = _register(email)
    me = client.get("/api/auth/me", headers=_h(token)).json()
    tenant_id, user_id = me["tenant_id"], me["id"]
    _set_flag("ui_v2", tenant_id)
    if owner:
        async def owner_tenant(session):
            return tenant_id
        monkeypatch.setattr(B, "owner_tenant", owner_tenant)
        from app.platform import live_owner
        monkeypatch.setattr(live_owner, "owner_user_id", lambda: user_id)
    return tenant_id, user_id, token


def _member(tenant_id: int, role: str) -> str:
    email = f"amwpage-{role.lower()}-{uuid.uuid4().hex[:6]}@example.com"

    async def create():
        async with _session_factory() as session:
            session.add(User(tenant_id=tenant_id, email=email, hashed_password=hash_password("S3cur3Pass!"), role=role))
            await session.commit()
    _run(create())
    out = client.post("/api/auth/login", json={"email": email, "password": "S3cur3Pass!"})
    assert out.status_code == 200, out.text
    token = out.json()["access_token"]
    assert client.post("/api/ai/acknowledgement", headers=_h(token), json={"version": ACK_VERSION}).status_code == 200
    return token


def _stored() -> dict:
    async def go():
        async with _session_factory() as session:
            return await R._stored_settings(session, B.SETTINGS_KEY)
    return _run(go())


def _put(token: str, **values):
    return client.put(f"{URL}/settings", headers=_h(token), json={"values": values})


def _flag_off(name: str) -> None:
    async def go():
        async with _session_factory() as session:
            current = await controls._get(session, controls.KEY_FEATURE_FLAGS)
            flags = dict(current.get("flags") or {})
            flags[name] = {"on": False, "tenants": []}
            await controls._set(session, controls.KEY_FEATURE_FLAGS, {"flags": flags}, None)
            await session.commit()
    _run(go())


def _flag_default(name: str) -> None:
    async def go():
        async with _session_factory() as session:
            current = await controls._get(session, controls.KEY_FEATURE_FLAGS)
            flags = dict(current.get("flags") or {})
            flags.pop(name, None)
            await controls._set(session, controls.KEY_FEATURE_FLAGS, {"flags": flags}, None)
            await session.commit()
    _run(go())


# --- the page's gate and status ----------------------------------------------------------------------------------------------

def test_ui_v2_off_answers_not_found(monkeypatch):
    tenant_id, _, token = _org(monkeypatch)
    _set_flag("ui_v2", tenant_id, on=False)
    out = client.get(URL, headers=_h(token))
    assert out.status_code == 404 and out.headers.get("X-Feature-Disabled") == "ui_v2"
    assert _put(token, on=False).status_code == 404


def test_status_engine_missing_then_installed_and_what_his_settings_lack(monkeypatch):
    _, _, token = _org(monkeypatch)
    amw_loader.set_for_tests(None)
    body = client.get(URL, headers=_h(token)).json()
    assert body["available"] is True and body["can_edit"] is True
    assert body["status"]["state"] == "no_engine" and body["status"]["engine_installed"] is False
    assert "not installed" in body["status"]["reason"]
    amw_loader.set_for_tests(Engine())
    body = client.get(URL, headers=_h(token)).json()
    assert body["status"]["state"] == "waiting" and body["status"]["engine_installed"] is True
    assert body["settings"]["instrument"] is None and body["settings"]["mode"] == "PAPER"
    assert body["live_refusal"]                               # the PAPER lock holds (live_trading off)
    # His first save creates the row through the bot's own seed (PAPER, his account), then stores his value.
    out = _put(token, on=True)
    assert out.status_code == 200, out.text
    body = out.json()
    assert body["status"]["state"] == "on" and body["status"]["bot_on"] is True
    assert body["status"]["symbols"] == ["NIFTY", "BANKNIFTY", "SENSEX"]
    # Nothing chosen for him: no instrument => the bot's own reason; no New entries => the Automation reason.
    assert B.NEEDS_INSTRUMENT in body["status"]["needs"]
    assert any("Needs your setting" in n and "Automation" in n for n in body["status"]["needs"])


def test_save_validates_on_the_server_and_an_empty_field_is_removed(monkeypatch):
    tenant_id, user_id, token = _org(monkeypatch)
    for values, field in ((dict(instrument="SWAP"), "instrument"), (dict(lots=0), "lots"), (dict(lots="2"), "lots"),
                          (dict(lots=True), "lots"), (dict(strike_offset=-1), "strike_offset"), (dict(premium_stop_pct=100), "premium_stop_pct"),
                          (dict(expiry_rule="WEEKLYISH"), "expiry_rule"), (dict(mode="SHADOW"), "mode"), (dict(on="yes"), "on"),
                          (dict(target=5), "target")):
        out = _put(token, **values)
        assert out.status_code == 422 and out.json()["detail"]["field"] == field, (values, out.text)
    assert str(tenant_id) not in _stored()                    # nothing was stored by a refused save
    out = _put(token, instrument="option", lots=2, expiry_rule="NEAREST", option_position="BUY", strike_rule="OTM", strike_offset=1,
               premium_stop_pct=30)
    assert out.status_code == 200, out.text
    row = _stored()[str(tenant_id)]
    assert row["user_id"] == user_id and row["bot"] == {"on": True, "mode": "PAPER", "instrument": "OPTION", "lots": 2,
                                                         "expiry_rule": "NEAREST", "option_position": "BUY", "strike_rule": "OTM",
                                                         "strike_offset": 1, "premium_stop_pct": 30}
    assert not [n for n in out.json()["status"]["needs"] if "Options" in n or "Instrument" in n]
    out = _put(token, lots=None, premium_stop_pct=None, on=False)
    assert out.status_code == 200
    bot = _stored()[str(tenant_id)]["bot"]
    assert "lots" not in bot and "premium_stop_pct" not in bot and bot["on"] is False and bot["instrument"] == "OPTION"
    assert out.json()["status"]["state"] == "off"


def test_live_is_refused_while_the_paper_lock_holds(monkeypatch):
    tenant_id, _, token = _org(monkeypatch)
    assert _put(token, on=True).status_code == 200
    out = _put(token, mode="LIVE")
    assert out.status_code == 409 and out.json()["detail"]["field"] == "mode"
    assert "paper" in out.json()["detail"]["message"].lower()
    assert _stored()[str(tenant_id)]["bot"]["mode"] == "PAPER"


def test_a_user_role_member_reads_but_cannot_save(monkeypatch):
    tenant_id, _, owner_token = _org(monkeypatch)
    assert _put(owner_token, instrument="FUTURE").status_code == 200
    user = _member(tenant_id, "USER")
    body = client.get(URL, headers=_h(user)).json()
    assert body["available"] is True and body["can_edit"] is False and body["settings"]["instrument"] == "FUTURE"
    assert _put(user, instrument="OPTION").status_code == 403
    viewer = _member(tenant_id, "VIEWER")
    assert _put(viewer, on=False).status_code == 403
    assert _stored()[str(tenant_id)]["bot"]["instrument"] == "FUTURE"


def test_another_organisation_sees_not_open_and_never_changes_the_owner_row(monkeypatch):
    tenant_id, _, owner_token = _org(monkeypatch)
    assert _put(owner_token, instrument="FUTURE").status_code == 200
    other_tenant, _, other = _org(monkeypatch, owner=False)
    body = client.get(URL, headers=_h(other)).json()
    assert body["available"] is False and body["status"]["state"] == "unavailable" and body["status"]["reason"] == page.NOT_OPEN
    assert body["signals"] == [] and body["trades"] == [] and body["can_edit"] is False
    out = _put(other, instrument="OPTION", lots=9)
    assert out.status_code == 403
    stored = _stored()
    assert stored[str(tenant_id)]["bot"]["instrument"] == "FUTURE" and str(other_tenant) not in stored
    # With amw_a1_bot_users on for it, the user organisation gets its own row (its own OWNER), never the owner's.
    _set_flag(B.USERS_FLAG, other_tenant)
    try:
        assert _put(other, instrument="OPTION").status_code == 200
        stored = _stored()
        assert stored[str(other_tenant)]["bot"]["instrument"] == "OPTION" and stored[str(tenant_id)]["bot"]["instrument"] == "FUTURE"
    finally:
        _set_flag(B.USERS_FLAG, other_tenant, on=False)


def test_flag_off_closes_the_page(monkeypatch):
    _, _, token = _org(monkeypatch)
    _flag_off(B.FLAG)
    try:
        body = client.get(URL, headers=_h(token)).json()
        assert body["available"] is False and body["status"]["reason"] == page.FLAG_OFF and body["status"]["flag_on"] is False
        assert _put(token, on=True).status_code == 403
    finally:
        _flag_default(B.FLAG)


# --- signals and trades ---------------------------------------------------------------------------------------------------------

def _plant(tenant_id: int, user_id: int, *, text: str, bot: dict | None, side: str = "buyer", strategy: str = B.STRATEGY_ID) -> None:
    async def go():
        async with _session_factory() as session:
            now = datetime.now(UTC)
            history = SignalHistoryRecord(tenant_id=tenant_id, user_id=user_id, strategy_id=B.STRATEGY_ID, symbol="NIFTY",
                                          direction="LONG", signal_time=now, grade="VALID", reasons_json=json.dumps([text]))
            session.add(history)
            await session.flush()
            internal = {"tenant_id": tenant_id, "symbol": "NSE_INDEX:NIFTY50", "timeframe": "5m", "bar_end": now.isoformat(),
                        "side": side, "invalidation": 98.765, "entry_zone": [99.0, 100.0], "history_id": history.id, "shown": "NIFTY",
                        "bar_close": 100.1, "bot": bot}
            session.add(RuntimeCounterRecord(name=B.DEDUPE, key=f"k-{uuid.uuid4().hex[:12]}", value=json.dumps(internal)))
            session.add(TradeRecord(tenant_id=tenant_id, user_id=user_id, mode="PAPER", symbol="NIFTY26OCTFUT", strategy_id=strategy,
                                    direction="LONG", entry_time=now - timedelta(minutes=5), entry_price=100.0, quantity=75,
                                    stop_loss=98.0, instrument_kind="FUTURE"))
            await session.commit()
    _run(go())


def test_signals_carry_the_outcome_and_their_own_words_and_trades_are_the_bots_only(monkeypatch):
    tenant_id, user_id, token = _org(monkeypatch)
    other_tenant, other_user, _ = _org(monkeypatch, owner=False)
    _plant(tenant_id, user_id, text="NIFTY 5-minute: Buyer area: 99–100, pullback reached the area.",
           bot={"status": B.ENTERED, "reason": None, "at": datetime.now(UTC).isoformat(), "mode": "PAPER", "order_id": 1})
    _plant(tenant_id, user_id, text="Buy NIFTY now with a target", bot={"status": B.NO_ENTRY, "reason": B.NEEDS_INSTRUMENT,
                                                                      "at": datetime.now(UTC).isoformat()},
           side="seller", strategy="someone_else")
    _plant(other_tenant, other_user, text="NIFTY 5-minute: Seller area: 99–100.", bot=None)
    body = client.get(URL, headers=_h(token)).json()
    signals = body["signals"]
    assert len(signals) == 2                                  # the other organisation's signal is not here
    newest, older = signals
    assert newest["status"] == B.NO_ENTRY and newest["reason"] == B.NEEDS_INSTRUMENT and newest["side"] == "seller"
    assert newest["text"] == "(This text was withheld: it read as advice rather than a description.)"
    assert older["status"] == B.ENTERED and older["mode"] == "PAPER" and older["timeframe"] == "5-minute"
    assert older["text"].startswith("NIFTY 5-minute: Buyer area")
    raw = json.dumps(body)
    assert "98.765" not in raw and "invalidation" not in raw and "entry_zone" not in raw
    assert len(body["trades"]) == 1                          # the "someone_else" strategy's trade is not the bot's and body["trades"][0]["mode"] == "PAPER" and body["trades"][0]["exit_time"] is None
