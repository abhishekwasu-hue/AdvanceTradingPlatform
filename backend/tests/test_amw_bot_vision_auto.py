"""Vision auto-trade settings card (AT-Q6): owner only, validated on the server, Vision mode LIVE only with a fresh
authenticator check, independent of the account LIVE switch, stored where `auto.parse_auto` reads it."""
from __future__ import annotations

import pytest

from app.amw_bot import vision_auto as VA
from app.amw_vision import auto as A
from app.workers import amw_a1_bot as B
from tests.test_amw_bot_page import URL, _fresh, _h, _member, _org, _put, _stored  # noqa: F401 - _fresh is autouse
from tests.test_auth_api import client

pytestmark = [pytest.mark.real_option_defaults, pytest.mark.real_automation, pytest.mark.real_order_defaults,
              pytest.mark.real_position_size]
V = f"{URL}/vision-auto"


def _owner(monkeypatch):
    tenant_id, user_id, token = _org(monkeypatch)
    monkeypatch.setattr(VA, "_is_owner", lambda u: u.id == user_id)
    assert _put(token, on=True).status_code == 200              # the AMW A1 row exists (the bot's own seed)
    return tenant_id, token


def _vput(token, **values):
    return client.put(V, headers=_h(token), json={"values": values})


def test_defaults_and_the_rule_text_are_shown_to_the_owner(monkeypatch):
    _, token = _owner(monkeypatch)
    body = client.get(V, headers=_h(token)).json()
    assert body["available"] is True and body["can_edit"] is True and body["rule"] == A.SETTINGS_TEXT
    assert body["settings"] == {"on": True, "mode": "PAPER", "credit_slippage_pct": 20.0, "expiry_cutoff": "14:00",
                                "exit_on_void": True, "premium_stop_pct": None, "premium_target_pct": None,
                                "exit_plan": "T1_HALF", "profit_cap_pct": 90.0}
    assert "Ask me first" in body["rule"] and "APPROVED" in body["rule"]


def test_save_validates_and_stores_where_the_vision_bot_reads(monkeypatch):
    tenant_id, token = _owner(monkeypatch)
    out = _vput(token, credit_slippage_pct=15, expiry_cutoff="13:30", exit_on_void=False, premium_stop_pct="150")
    assert out.status_code == 200, out.text
    s = out.json()["settings"]
    assert (s["credit_slippage_pct"], s["expiry_cutoff"], s["exit_on_void"], s["premium_stop_pct"]) == (15.0, "13:30", False, 150.0)
    row = _stored()[str(tenant_id)]
    a = A.parse_auto(row)
    assert a.credit_slippage_pct == 15.0 and a.expiry_cutoff.strftime("%H:%M") == "13:30" and a.exit_on_void is False
    assert row["bot"]["on"] is True                                       # the bot's own settings are untouched
    assert _vput(token, premium_stop_pct="").json()["settings"]["premium_stop_pct"] is None   # empty = off
    assert _vput(token, exit_plan="T2_FULL").json()["settings"]["exit_plan"] == "T2_FULL"
    assert A.parse_auto(_stored()[str(tenant_id)]).exit_plan == "T2_FULL"
    assert _vput(token, profit_cap_pct=85).json()["settings"]["profit_cap_pct"] == 85.0
    assert A.parse_auto(_stored()[str(tenant_id)]).profit_cap_pct == 85.0
    for bad in ({"credit_slippage_pct": 120}, {"expiry_cutoff": "8:00"}, {"expiry_cutoff": "25:00"}, {"mode": "AUTO"},
                {"on": "yes"}, {"premium_target_pct": 0}, {"lots": 5}, {"exit_plan": "T3"},
                {"profit_cap_pct": 0}, {"profit_cap_pct": 101}, {"profit_cap_pct": ""}):
        out = _vput(token, **bad)
        assert out.status_code == 422 and out.json()["detail"]["field"] == next(iter(bad)), (bad, out.text)


def test_live_needs_a_fresh_authenticator_check_and_the_account_switch_never_sets_it(monkeypatch):
    tenant_id, token = _owner(monkeypatch)

    async def on(session, tenant_id=None):
        return True
    monkeypatch.setattr("app.platform.live_switch.live_allowed", on)     # the account LIVE switch is ON
    body = client.get(V, headers=_h(token)).json()
    assert body["account_live_on"] is True and body["settings"]["mode"] == "PAPER"   # still PAPER (owner)
    out = _vput(token, mode="LIVE")                                       # no two-factor on this account
    assert out.status_code == 403 and "Vision mode LIVE" in out.text
    assert A.parse_auto(_stored()[str(tenant_id)]).mode == "PAPER"
    seen = []

    async def checked(session, user, session_id, why, *, within_minutes=None):
        seen.append((why, within_minutes))
    monkeypatch.setattr("app.auth.dependencies.ensure_mfa_session", checked)
    out = _vput(token, mode="LIVE")
    assert out.status_code == 200 and out.json()["settings"]["mode"] == "LIVE" and seen and seen[0][1]
    assert A.parse_auto(_stored()[str(tenant_id)]).mode == "LIVE"
    seen.clear()
    assert _vput(token, mode="PAPER").json()["settings"]["mode"] == "PAPER" and seen == []   # back to PAPER: no code


def test_not_the_owner_sees_nothing_and_cannot_save(monkeypatch):
    tenant_id, _, token = _org(monkeypatch)
    monkeypatch.setattr(VA, "_is_owner", lambda u: False)
    assert client.get(V, headers=_h(token)).json() == {"available": False, "reason": VA.NOT_OWNER}
    assert _vput(token, mode="PAPER").status_code == 403
    member = _member(tenant_id, "USER")
    assert _vput(member, mode="PAPER").status_code == 403
    assert str(tenant_id) not in _stored() or "vision" not in _stored()[str(tenant_id)]


def test_no_order_path_here():
    src = (__import__("pathlib").Path(VA.__file__)).read_text()
    for word in ("execute_structure", "place_order", "close_position", "exit_now"):
        assert word not in src
    assert B.SETTINGS_KEY == "amw_a1_runner"
