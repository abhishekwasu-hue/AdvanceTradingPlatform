"""Owner decision 8 Dec: the "Vision plan" chart layer - GET /api/charts/layers/vision-plan, the stored current plan only.
Owner's organisation + flag amw_vision; NIFTY only; never the model's json / report text; no read, no order."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace as NS

import pytest

from app.amw_vision import chart_layer as V
from app.amw_vision import live as L
from app.amw_vision import live_store as S
from app.core import rate_limit
from app.signals.language import is_clean
from tests.test_amw_vision_live import LEVELS, _clean  # noqa: F401 - wipes the live store around each test
from tests.test_auth_api import _session_factory, client  # noqa: F401 - the app client
from tests.test_m72_pr1c_planner import _run

TID = 515151
NOW = datetime(2030, 1, 7, 10, 5, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _limits():
    rate_limit.reset("chart_vision_plan_layer")
    yield
    rate_limit.reset("chart_vision_plan_layer")


def _owner_is(monkeypatch, tid):
    async def owner(_session):
        return None if tid is None else (tid, NS(id=1, tenant_id=tid))
    monkeypatch.setattr(L, "owner", owner)


def _save(levels=LEVELS, obj=None):
    async def go():
        async with _session_factory() as s:
            p = await S.save_plan(s, obj=obj or {"report": "SECRET REPORT TEXT", "raw": "model json"}, mode="FULL",
                                  levels=levels, ref_close=125.0, now=NOW)
            await s.commit()
            return p
    return _run(go())


def _layer(tenant_id, symbol="NIFTY"):
    async def go():
        async with _session_factory() as s:
            return await V.layer(s, NS(id=7, tenant_id=tenant_id), symbol)
    return _run(go())


def test_not_the_owners_organisation_or_flag_off_is_on_false(monkeypatch):
    _save()
    _owner_is(monkeypatch, None)                                    # flag OFF (owner() is None)
    assert _layer(TID) == {"on": False, "reason": V.OFF}
    _owner_is(monkeypatch, TID)
    assert _layer(TID + 1) == {"on": False, "reason": V.OFF}         # another organisation
    assert _layer(None) == {"on": False, "reason": V.OFF}


def test_nifty_only(monkeypatch):
    _owner_is(monkeypatch, TID)
    assert _layer(TID, "BANKNIFTY") == {"on": False, "reason": V.NIFTY_ONLY}
    assert _layer(TID, "RELIANCE") == {"on": False, "reason": V.NIFTY_ONLY}
    for sym in ("NIFTY", "nifty", "NIFTY 50"):
        assert _layer(TID, sym)["on"] is True


def test_no_plan_yet(monkeypatch):
    _owner_is(monkeypatch, TID)
    assert _layer(TID) == {"on": True, "plan": None, "reason": V.NO_PLAN}


def test_the_stored_plan_levels_only_never_the_json_or_report(monkeypatch):
    _owner_is(monkeypatch, TID)
    _save()
    out = _layer(TID)
    assert out == {
        "on": True, "reason": None, "status": "NOT_REVIEWED", "approved": False, "created_at": NOW.isoformat(), "mode": "FULL",
        "areas": [{"plan": 0, "side": "buyer", "low": 100.0, "high": 110.0}],
        "invalidation": 90.0, "deciding": 140.0,
        "next": [{"plan": 0, "price": 160.0}], "plan_inval": [{"plan": 0, "price": 90.0}],
    }
    text = json.dumps(out)
    for hidden in ("SECRET REPORT TEXT", "model json", "ref_close", "fired", '"id"', '"json"', '"levels"'):
        assert hidden not in text


def test_approved_and_broken_status(monkeypatch):
    _owner_is(monkeypatch, TID)
    p = _save()

    async def approve():
        async with _session_factory() as s:
            await S.approve(s, p["id"], NOW)
            await s.commit()
    _run(approve())
    out = _layer(TID)
    assert out["status"] == "APPROVED" and out["approved"] is True

    async def broken():
        async with _session_factory() as s:
            await S.mark_broken(s, p["id"], "b", "invalidation", 90.0, NOW)
            await s.commit()
    _run(broken())
    out = _layer(TID)
    assert out["status"] == "BROKEN" and out["approved"] is True


def test_levels_are_cleaned_first_projection_per_plan_and_bad_values_left_out(monkeypatch):
    _owner_is(monkeypatch, TID)
    _save({"areas": [{"plan": "A", "side": "sell", "low": 210.0, "high": 200.0}, {"plan": 1, "side": "x", "low": "bad", "high": 5},
                     {"plan": 1, "side": "demand", "low": "150", "high": 155}],
           "invalidation": None, "deciding": "nan",
           "projections": [{"plan": "A", "price": 180.0}, {"plan": "A", "price": 170.0}, {"plan": 1, "price": 230.0},
                           {"plan": 2, "price": None}],
           "plan_inval": [{"plan": "A", "price": 215.0}, {"plan": 1, "price": 145.0}, "junk"]})
    out = _layer(TID)
    assert out["areas"] == [{"plan": "A", "side": "seller", "low": 200.0, "high": 210.0},
                            {"plan": 1, "side": "buyer", "low": 150.0, "high": 155.0}]
    assert out["invalidation"] is None and out["deciding"] is None
    assert out["next"] == [{"plan": "A", "price": 180.0}, {"plan": 1, "price": 230.0}]
    assert out["plan_inval"] == [{"plan": "A", "price": 215.0}, {"plan": 1, "price": 145.0}]


def test_answer_with_no_levels_is_empty_lists():
    out = V.answer({"id": "p", "status": "WEIRD", "mode": "OTHER", "approved": "yes", "levels": None})
    assert out["status"] == "NOT_REVIEWED" and out["mode"] is None and out["approved"] is False
    assert out["areas"] == [] and out["next"] == [] and out["plan_inval"] == []
    assert V.answer(None) == {"on": True, "plan": None, "reason": V.NO_PLAN}


def test_reasons_are_plain_words():
    for reason in (V.OFF, V.NIFTY_ONLY, V.NO_PLAN, V.NOT_NOW):
        assert is_clean(reason) and len(reason) < 80


def test_the_route_needs_a_user_and_answers_200(monkeypatch):
    from tests.test_phase_l_ai import _owner
    assert client.get("/api/charts/layers/vision-plan", params={"symbol": "NIFTY"}).status_code == 401
    headers, me = _owner(f"vplan-route-{datetime.now().timestamp()}@example.com")
    r = client.get("/api/charts/layers/vision-plan", params={"symbol": "NIFTY"}, headers=headers)
    assert r.status_code == 200 and r.json()["on"] is False                       # the flag is off by default
    _owner_is(monkeypatch, me["tenant_id"])
    _save()
    r = client.get("/api/charts/layers/vision-plan", params={"symbol": "NIFTY"}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["on"] is True and r.json()["areas"][0]["side"] == "buyer"
    r = client.get("/api/charts/layers/vision-plan", params={"symbol": "BANKNIFTY"}, headers=headers)
    assert r.json() == {"on": False, "reason": V.NIFTY_ONLY}


def test_the_layer_reads_nothing_and_touches_no_order():
    code = open(V.__file__, encoding="utf-8").read().split('"""', 2)[2]          # the code after the module docstring
    for word in ("order", "anthropic", "private(", "queue", "save_plan", "put("):
        assert word not in code.lower()
