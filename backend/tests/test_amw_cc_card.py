"""AMW-CC (owner order 15): the owner's "Analysis engine" card over the API (GET / PUT /api/amw-a1-bot/vision-engine) -
owner only, stored where live_store.parse_live reads it, a non-API backend refused for any other organisation."""
from __future__ import annotations

import pytest

from app.amw_bot import vision_engine as VE
from app.amw_vision import live_store as S
from tests.test_amw_bot_page import URL, _fresh, _h, _org, _put, _stored  # noqa: F401 - _fresh is autouse
from tests.test_auth_api import client

pytestmark = [pytest.mark.real_option_defaults, pytest.mark.real_automation, pytest.mark.real_order_defaults,
              pytest.mark.real_position_size]


def test_engine_card_route_owner_saves_where_parse_live_reads_others_are_refused(monkeypatch):
    tenant_id, user_id, token = _org(monkeypatch)
    monkeypatch.setattr(VE, "_is_owner", lambda u: u.id == user_id)
    assert _put(token, on=True).status_code == 200                       # the AMW A1 row exists (the bot's own seed)

    async def owner_tid(session):
        return tenant_id
    monkeypatch.setattr("app.platform.phase0_lock.owner_tenant_id", owner_tid)
    url = f"{URL}/vision-engine"
    body = client.get(url, headers=_h(token)).json()
    assert body == {"available": True, "can_edit": True, "settings": {"vision_backend": "api", "cc_model": "opus",
                    "cc_max_turns": 40, "cc_time_limit_min": 15, "cc_keep_days": 14,
                    "preopen_gap_points": 0}}
    out = client.put(url, headers=_h(token), json={"values": {"vision_backend": "claude_code", "cc_time_limit_min": 20}})
    assert out.status_code == 200, out.text
    ls = S.parse_live(_stored()[str(tenant_id)])
    assert ls.backend == "claude_code" and ls.cc_time_limit_min == 20 and _stored()[str(tenant_id)]["bot"]["on"] is True
    assert client.put(url, headers=_h(token), json={"values": {"cc_max_turns": 999}}).status_code == 422
    assert client.put(url, headers=_h(token), json={"values": {"preopen_gap_points": 80}}).status_code == 200
    assert S.parse_live(_stored()[str(tenant_id)]).preopen_gap_points == 80             # AMW-SCN S2
    assert client.put(url, headers=_h(token), json={"values": {"preopen_gap_points": 5001}}).status_code == 422

    async def other_tid(session):
        return tenant_id + 1                                             # the same request, not the owner's organisation
    monkeypatch.setattr("app.platform.phase0_lock.owner_tenant_id", other_tid)
    out = client.put(url, headers=_h(token), json={"values": {"cc_keep_days": 7}})
    assert out.status_code == 409 and "owner" in out.text                # the stored claude_code is refused there
    monkeypatch.setattr(VE, "_is_owner", lambda u: False)
    assert client.get(url, headers=_h(token)).json() == {"available": False, "reason": VE.NOT_OWNER}
    assert client.put(url, headers=_h(token), json={"values": {"vision_backend": "api"}}).status_code == 403
