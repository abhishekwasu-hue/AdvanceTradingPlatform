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
        "source": "vision", "tag": None,                     # AMW-FALLBACK: a vision read carries no engine tag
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


# ------------------------------------------------------------------ order "terminal waves": the read's drawing per timeframe
def _iso(h, m, day=8):
    return datetime(2030, 1, day, h, m, tzinfo=UTC).isoformat()


H1 = {"bars": [[_iso(3, 45), 110.0, 100.0], [_iso(4, 45), 120.0, 108.0], [_iso(5, 45), 118.0, 104.0]],
      "labels": [{"bar": 1, "at": "high", "text": "(3)", "degree": "larger", "price": 120.0},
                 {"bar": 0, "at": "low", "text": "(2)", "degree": "larger", "price": 100.0}],
      "lines": [], "zones": [], "levels": [], "expected_open": None}
M15 = {"bars": [[_iso(4, 45), 112.0, 108.0], [_iso(5, 0), 120.0, 111.0], [_iso(5, 15), 117.0, 113.0],
                [_iso(5, 30), 116.0, 112.0], [_iso(5, 45), 115.0, 104.0]],
       "labels": [{"bar": 4, "at": "low", "text": "iv", "degree": "forming", "price": 104.0, "why": "SECRET"}],
       "lines": [{"from_bar": 1, "from_at": "high", "to_bar": 3, "to_at": "high", "p0": 120.0, "p1": 116.0, "kind": "wave_line",
                  "text": "Buy below"}],
       "zones": [{"side": "buy", "kind": "demand", "proximal": 105.0, "distal": 103.0, "from_bar": 2, "text": "Buy 103-105"},
                 {"side": "buy", "kind": "plan_area", "low": 100.0, "high": 102.0, "from_bar": None}],
       "levels": [{"kind": "invalidation", "price": 99.0, "text": "SL 99"}, {"kind": "projection", "price": 130.0, "text": "T1 130"},
                  {"kind": "projection", "price": 140.0, "text": "next 140"}, {"kind": "deciding", "price": 109.0, "text": "Decides 109"},
                  {"kind": "invalidation", "price": 95.0, "text": "Void 95"}],
       "expected_open": 114.5}


def test_draw_of_the_asked_timeframe_in_chart_time():
    d = V.draw_of({"1h": H1, "15m": M15}, "15m")
    assert d["tf"] == "15m" and d["last_time"] == _iso(5, 45)
    own, h3, h2 = d["labels"][:1], d["labels"][1], d["labels"][2]
    assert own == [{"time": _iso(5, 45), "at": "low", "text": "iv", "degree": "forming", "price": 104.0}]
    # the 1h (3) at 120 sits on the 15m candle inside its hour holding that high; the 1h (2) is before the 15m table: its period
    assert h3 == {"time": _iso(5, 0), "at": "high", "text": "(3)", "degree": "larger", "price": 120.0, "tf": "1h"}
    assert h2 == {"time": _iso(3, 45), "end": _iso(4, 45), "at": "low", "text": "(2)", "degree": "larger", "price": 100.0,
                  "tf": "1h"}
    assert d["lines"] == [{"t1": _iso(5, 0), "p1": 120.0, "t2": _iso(5, 30), "p2": 116.0, "extend": True, "kind": "wave_line",
                           "value_at_last_bar": 114.0, "family": "elliott", "touches": None, "valid": True}]
    assert d["zones"] == [{"kind": "demand", "proximal": 105.0, "distal": 103.0, "from_time": _iso(5, 15), "role": "demand"},
                          {"kind": "plan_area", "proximal": 102.0, "distal": 100.0, "from_time": None, "role": "demand"}]
    assert [(lv["kind"], lv["price"]) for lv in d["levels"]] == [
        ("sl", 99.0), ("t1", 130.0), ("t2", 140.0), ("decides", 109.0), ("invalid", 95.0), ("exp_open", 114.5)]
    blob = json.dumps(d)
    assert "SECRET" not in blob and "Buy" not in blob                 # the model's texts are never sent


def test_a_period_the_lower_table_covers_without_that_high_is_left_out():
    m15 = {**M15, "bars": [[_iso(4, 45), 112.0, 108.0], [_iso(5, 0), 119.0, 111.0]] + M15["bars"][2:]}   # no 15m high of 120
    texts = [x["text"] for x in V.mapped_labels({"1h": H1, "15m": m15}, "15m")]
    assert "(3)" not in texts and "(2)" in texts


def test_the_same_label_from_two_timeframes_on_one_candle_is_drawn_once():
    """Owner 10 Dec ("repeated marking"): the 15m and the 1h both mark (3) on the 15m candle holding 120 - one label."""
    m15 = {**M15, "labels": [*M15["labels"], {"bar": 1, "at": "high", "text": "(3)", "degree": "current", "price": 120.0}]}
    labs = V.mapped_labels({"1h": H1, "15m": m15}, "15m")
    assert [x["text"] for x in labs] == ["iv", "(3)", "(2)"]
    assert "tf" not in labs[1]                                       # this timeframe's own label is the one kept


def test_lower_timeframe_labels_never_on_a_higher_one_and_unknown_timeframe():
    d = V.draw_of({"1h": H1, "15m": M15}, "1h")
    assert [x["text"] for x in d["labels"]] == ["(3)", "(2)"]
    assert V.draw_of({"15m": M15}, "1d") is None
    assert (V.norm_tf("1D"), V.norm_tf("60m"), V.norm_tf("15m"), V.norm_tf("2h")) == ("1d", "1h", "15m", None)


def test_the_route_returns_the_draw_of_the_current_plan_only(monkeypatch):
    p = _save()
    _owner_is(monkeypatch, TID)

    async def put(layer, plan_id):
        async with _session_factory() as s:
            await S.save_layer(s, plan_id, layer, NOW)
            await s.commit()
    _run(put({"15m": M15, "1h": H1}, p["id"]))

    async def go(tf):
        async with _session_factory() as s:
            return await V.layer(s, NS(id=7, tenant_id=TID), "NIFTY", tf)
    r = _run(go("15m"))
    assert r["draw"]["tf"] == "15m" and r["draw"]["labels"][0]["text"] == "iv"
    assert "draw" not in _run(go(None))                                 # no timeframe: the plan levels as before
    _run(put({"15m": M15}, "another-plan"))
    assert _run(go("15m"))["draw"] is None                              # a drawing of another plan is never shown


def test_classic_lines_and_s_r_reach_the_terminal_with_family_touches_and_validity():
    """Prompt v2.9 (owner 11 Dec): the terminal draws a tentative (2 touches) line dashed, a valid one solid, S/R green / red."""
    m = {**M15, "lines": [{"from_bar": 0, "to_bar": 2, "p0": 108.0, "p1": 113.0, "kind": "channel_lower", "family": "channel_lower",
                           "touches": 2}, {"from_bar": 1, "to_bar": 3, "p0": 120.0, "p1": 116.0, "kind": "(4)", "family": "trendline",
                                           "touches": 3, "valid": True}, {"from_bar": 0, "to_bar": 1, "p0": 1, "p1": 2, "family": "odd"}],
         "levels": [{"kind": "support", "price": 104.0, "touches": 3, "text": "S 104"}, {"kind": "resistance", "price": 120.0}]}
    d = V.draw_of({"15m": m}, "15m")
    assert [(x["family"], x["touches"], x["valid"]) for x in d["lines"]] == [
        ("channel_lower", 2, False), ("trendline", 3, True), ("elliott", None, True)]
    assert [lv for lv in d["levels"] if lv["kind"] in ("support", "resistance")] == [
        {"kind": "support", "price": 104.0, "touches": 3}, {"kind": "resistance", "price": 120.0}]
