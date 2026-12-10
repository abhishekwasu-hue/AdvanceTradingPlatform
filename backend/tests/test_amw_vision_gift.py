"""VISION LIVE owner addendum 4 (prompt v2.2): the FULL read at 08:00 IST gets GIFT Nifty from the existing TODAY-GIFT path
(gap = GIFT now - GIFT at the previous NIFTY close, implied open = previous close + gap; "GIFT not available" when a piece is
missing), the setting `full_at`, and the opening-bar break (a gap beyond a zone distal starts the break read). Made-up numbers."""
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
    g = D.gift_input(26150.0, "08:00", {"price": 26050.0, "at": "2030-01-08T15:31:00+05:30"}, 25900.0)
    assert g == {"last": 26150.0, "quote_at": "08:00", "at_prev_close": 26050.0, "snapshot_at": "08 Jan 15:31 IST",
                 "gap_points": 100.0, "gap_pct": 0.38, "prev_close": 25900.0, "implied_open": 26000.0}
    assert D.gift_input(None, None, {"price": 1.0}, 2.0) == {"note": "no GIFT NIFTY quote"}
    assert D.gift_input(5.0, None, None, 2.0) == {"note": "no GIFT snapshot at the previous NIFTY close"}
    assert D.gift_input(5.0, None, {"price": 1.0}, None) == {"note": "no previous NIFTY close"}


def test_gift_without_a_snapshot_still_reaches_the_read():
    # owner 10 Dec ("Gift Niftycha data ha Vision kade gela pahije"): no snapshot at the previous NIFTY close -> the quote and its
    # change against GIFT's own broker previous close still go (no implied open)
    g = D.gift_input(26000.0, None, None, 25900.0, 26100.0)
    assert g == {"note": "no GIFT snapshot at the previous NIFTY close", "last": 26000.0, "quote_at": None,
                 "broker_prev_close": 26100.0, "change_points": -100.0, "change_pct": -0.38, "prev_close": 25900.0}
    assert "implied_open" not in g
    assert D.gift_input(5.0, None, None, 2.0, None) == {"note": "no GIFT snapshot at the previous NIFTY close"}
    assert D.gift_input(5.0, None, {"price": 4.0}, 2.0, 9.0)["implied_open"] == 3.0          # a snapshot wins: unchanged


def test_gift_price_reuses_the_today_gift_quote(monkeypatch):
    from app.market_data import strip_routes
    seen = []

    async def live(session, user, indices):
        seen.append(indices)
        return {"GIFT NIFTY": {"ltp": 26123.5, "timestamp": "t", "prev_close": 26000.0}}, "upstox"
    monkeypatch.setattr(strip_routes, "_live", live)
    assert _run(D.gift_price(None, NS(id=1))) == (26123.5, "t", 26000.0)
    assert seen == [(strip_routes.GIFT,)] and strip_routes.GIFT[2] == "GLOBAL"

    async def missing(session, user, indices):
        return {"GIFT NIFTY": {"missing": True}}, None
    monkeypatch.setattr(strip_routes, "_live", missing)
    assert _run(D.gift_price(None, NS(id=1))) == (None, None, None)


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
        return 26150.0, "08:00", 26090.0
    monkeypatch.setattr("app.me.trade_settings.saved_values", saved)
    monkeypatch.setattr("app.amw_a1.chart.stored_settings", stored)
    monkeypatch.setattr(D, "track_items", track)
    monkeypatch.setattr(D, "gift_price", gift)

    async def go():
        async with _session_factory() as s:
            await S.save_gift(s, ist(15, 31, day=8).date(), 26050.0, ist(15, 31, day=8), 25980.0)
            await s.commit()
            vs = D.parse_vision({})
            c = {D.TRADING_TF: [{"close": 25900.0}]}
            pre, _ = await L.build_data(s, NS(tenant_id=1), None, vs, c, "FULL", None, ist(8, 0, day=9).astimezone(UTC))
            later, _ = await L.build_data(s, NS(tenant_id=1), None, vs, c, "FULL", None, ist(11, 0, day=9).astimezone(UTC))
            return pre, later, await S.get(s, "giftcheck:2030-01-09")
    pre, later, check = _run(go())
    # owner VL-Q20 choice C: the broker's own "previous close" is kept beside the snapshot (the read still uses the snapshot)
    assert (check["last"], check["broker_prev_close"], check["snapshot"], check["snapshot_broker_prev_close"]) == (
        26150.0, 26090.0, 26050.0, 25980.0)
    assert pre["gift"]["implied_open"] == 26000.0 and pre["gift"]["snapshot_at"] == "08 Jan 15:31 IST"
    assert "gift" not in later


def test_an_opening_gap_beyond_a_zone_distal_is_judged_by_the_first_bars_close(monkeypatch):
    # owner (confirmed breaks): no plan break at the open; the first 15m close beyond the distal is a suspected break
    P = _market(monkeypatch, [110.0, 110.0])                     # opens 110; the plan's close 125; demand distal 112

    async def go():
        async with _session_factory() as s:
            await S.save_plan(s, obj={}, mode="FULL", levels=ZONES, ref_close=125.0, now=ist(8, 6, day=8))
            await s.commit()
        first = await L.tick(_session_factory, ist(9, 16, day=8))
        later = await L.tick(_session_factory, ist(9, 31, day=8))
        async with _session_factory() as s:
            return first, later, await S.current_plan(s), [v for _, v in await S.rows(s, "q:") if v["mode"] == "FULL"]
    first, later, cur, full = _run(go())
    assert "d" not in first.split(",") and later == "z" and full == [] and cur["status"] == S.NOT_REVIEWED
    assert "zone:demand:112" in cur["pending"]
    assert P.tg.calls[-1][1][2] == "BREAK? demand zone distal 112 (15m) 110 - waiting for confirmation"
