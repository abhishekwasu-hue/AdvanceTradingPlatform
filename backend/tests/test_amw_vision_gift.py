"""VISION LIVE owner addendum 4 (prompt v2.2): the FULL read at 08:00 IST gets GIFT Nifty from the existing TODAY-GIFT path
(owner: GIFT data of the same time, no 15:30 snapshot: gap = GIFT now - GIFT's own previous close from the same quote,
implied open = previous NIFTY close + gap; "GIFT not available" when a piece is missing), the setting `full_at`, and the opening-bar break (a gap beyond a zone distal starts the break read). Made-up numbers."""
from __future__ import annotations

from datetime import UTC
from types import SimpleNamespace as NS

from app.amw_vision import live as L
from app.amw_vision import live_store as S
from app.amw_vision import supply as D
from tests.test_amw_vision_breaks import ZONES, _market
from tests.test_amw_vision_live import _clean, _run, ist  # noqa: F401
from tests.test_auth_api import _session_factory


def test_gift_input_gap_and_implied_open():
    q = {"last": 26150.0, "prev_close": 26050.0, "at": "2030-01-09T08:00:00+05:30"}
    g = D.gift_input(q, 25900.0)
    assert g == {"last": 26150.0, "quote_at": "09 Jan 08:00 IST", "gift_prev_close": 26050.0, "gap_points": 100.0,
                 "gap_pct": 0.38, "prev_close": 25900.0, "implied_open": 26000.0}
    assert D.gift_input(None, 2.0) == {"note": "no GIFT NIFTY quote"}
    assert D.gift_input({"last": 5.0, "prev_close": None}, 2.0) == {"note": "no GIFT NIFTY previous close in the quote"}
    assert D.gift_input({"last": 5.0, "prev_close": 1.0}, None) == {"note": "no previous NIFTY close"}


def test_gift_quote_reuses_the_today_gift_quote(monkeypatch):
    from app.market_data import strip_routes
    seen = []

    async def live(session, user, indices):
        seen.append(indices)
        return {"GIFT NIFTY": {"ltp": 26123.5, "prev_close": 26000.0, "timestamp": "t"}}, "upstox"
    monkeypatch.setattr(strip_routes, "_live", live)
    assert _run(D.gift_quote(None, NS(id=1))) == {"last": 26123.5, "prev_close": 26000.0, "at": "t"}
    assert seen == [(strip_routes.GIFT,)] and strip_routes.GIFT[2] == "GLOBAL"

    async def missing(session, user, indices):
        return {"GIFT NIFTY": {"missing": True}}, None
    monkeypatch.setattr(strip_routes, "_live", missing)
    assert _run(D.gift_quote(None, NS(id=1))) is None


def test_full_at_setting():
    assert S.parse_live({}).full_at == "08:00"
    assert S.parse_live({"vision": {"full_at": "7:45"}}).full_at == "07:45"
    assert S.parse_live({"vision": {"full_at": "25:00"}}).full_at == "08:00"
    assert S.parse_live({"vision": {"full_at": "x"}}).full_at == "08:00"


def test_the_pre_open_full_gets_gift_and_a_later_full_does_not(monkeypatch):
    async def saved(user, s):
        return {}

    async def stored(s, tid):
        return {}

    async def track(s, inst):
        return []

    async def gift(s, user):
        return {"last": 26150.0, "prev_close": 26050.0, "at": "2030-01-09T08:00:00+05:30"}
    monkeypatch.setattr("app.me.trade_settings.saved_values", saved)
    monkeypatch.setattr("app.amw_a1.chart.stored_settings", stored)
    monkeypatch.setattr(D, "track_items", track)
    monkeypatch.setattr(D, "gift_quote", gift)

    async def go():
        async with _session_factory() as s:
            vs = D.parse_vision({})
            c = {D.TRADING_TF: [{"close": 25900.0}]}
            pre, _ = await L.build_data(s, NS(tenant_id=1), None, vs, c, "FULL", None, ist(8, 0, day=9).astimezone(UTC))
            later, _ = await L.build_data(s, NS(tenant_id=1), None, vs, c, "FULL", None, ist(11, 0, day=9).astimezone(UTC))
            return pre, later
    pre, later = _run(go())
    assert pre["gift"]["implied_open"] == 26000.0 and pre["gift"]["quote_at"] == "09 Jan 08:00 IST"
    assert "gift" not in later


def test_an_opening_gap_beyond_a_zone_distal_starts_the_break_read(monkeypatch):
    P = _market(monkeypatch, [110.0, 110.0])                     # opens 110; the plan's close 125; demand distal 112

    async def go():
        async with _session_factory() as s:
            await S.save_plan(s, obj={}, mode="FULL", levels=ZONES, ref_close=125.0, now=ist(8, 6, day=8))
            await s.commit()
        did = await L.tick(_session_factory, ist(9, 16, day=8))
        async with _session_factory() as s:
            return did, [v for _, v in await S.rows(s, "q:")]
    did, queue = _run(go())
    assert did == "d" and [(q["mode"], q["break"]["item"]) for q in queue] == [("FULL", "gap:112")]
    assert P.tg.calls[0][1][2] == "BREAK: demand zone distal 112 (15m) at 110 - re-reading"
