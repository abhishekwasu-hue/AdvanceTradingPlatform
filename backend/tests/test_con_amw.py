"""CON-AMW (owner 16 Dec): the AMW A1 read as its own Terminal Conclusion section - the same areas the chart layer shows
(the reading's area, else the nearest live zone on each side, none beyond the invalidation), price ranges only, no single
price, and the ladder marks them."""
from __future__ import annotations

import asyncio
from typing import Any

from app.conclusion import gather as G
from app.conclusion import sections as S
from app.signals import language as L


def _zone(concept: str, lo: float, hi: float, label: str = "Demand fresh", style: str = "solid") -> dict[str, Any]:
    return {"concept": concept, "kind": "box", "timeframe": "5m", "style": style, "label": label, "light_from": None,
            "points": [{"at": "2026-01-01T03:45:00Z", "price": hi}, {"at": "2026-01-01T05:00:00Z", "price": lo}]}


def _ans(reading: dict[str, Any] | None, drawables: list[dict[str, Any]]) -> dict[str, Any]:
    return {"schema": 1, "on": True, "reason": None, "timeframe": "5m", "as_of": "2026-01-01T05:00:00Z", "rsi_period": None,
            "timeframes": ["5m"], "drawables": drawables, "note": None, "drawn_on": ["5m"], "reading": reading}


ZONES = [
    _zone("zone_demand", 25800, 25820),                                       # nearest live below
    _zone("zone_demand", 25700, 25720),                                       # farther below
    _zone("zone_supply", 26010, 26030, "Supply fresh"),                       # nearest live above
    _zone("zone_supply", 25950, 25960, "Supply dead"),                        # ended: never offered
    _zone("zone_demand", 25880, 25890, "Demand broken, awaiting return"),     # ended
    _zone("zone_supply", 25930, 25940, "Supply", style="light"),              # faded
]


def test_without_a_reading_area_the_nearest_live_zone_on_each_side_only():
    got = S.amw_areas(_ans({"trend": "up", "invalidation": None}, ZONES), 25900.0)
    assert [(s, lo, hi) for s, lo, hi, _ in got] == [("seller", 26010, 26030), ("buyer", 25800, 25820)]


def test_a_zone_beyond_the_invalidation_is_not_offered():
    got = S.amw_areas(_ans({"trend": "up", "invalidation": 25815.0}, ZONES), 25900.0)
    assert [(s, lo) for s, lo, _, _ in got] == [("seller", 26010)]


def test_the_reading_area_alone_when_the_read_has_one():
    r = {"trend": "down", "area": {"side": "supply", "low": 25960.0, "high": 25990.0}, "invalidation": 26100.0}
    got = S.amw_areas(_ans(r, ZONES), 25900.0)
    assert got == [("seller", 25960.0, 25990.0, "the reading's area")]


def test_the_section_reads_in_structure_words_with_ranges_and_a_marked_ladder():
    r = {"trend": "down", "wave": {"label": "C", "state": "forming", "pattern": "zigzag", "b_pct": 84.0},
         "area": {"side": "supply", "low": 25960.0, "high": 25990.0}, "invalidation": 26100.0, "deciding_level": 26050.0,
         "pending": None}
    sec = S.amw_section(_ans(r, ZONES), "NIFTY", "5m", 25900.0)
    texts = [x["text"] for x in sec["lines"]]
    assert sec["key"] == "amw" and sec["status"] == "ok"
    assert texts[0] == "5-minute trend down." and "Wave C forming (zigzag)." in texts
    assert any(t.startswith("Seller area: 25,960") and "the reading's area" in t for t in texts)
    for t in texts:                                     # signals, not advice: no trade word, no single price
        assert not L.check(t, "signal_own", own_symbols=["NIFTY"]), t
        assert "26,100" not in t and "26,050" not in t
    v = sec["view"]
    assert v["direction"] == "down" and [a["next"] for a in v["areas"]] == [True] and v["areas"][0]["where"] == "above"
    assert v["trend"] == {"words": "Wave C forming (zigzag)", "direction": "down"}
    assert S.amw_reading(_ans(r, ZONES), "5m")["direction"] == "down"


def test_nothing_read_is_not_available_with_its_own_reason():
    sec = S.amw_section({**_ans(None, []), "reason": "No closed bars for this chart yet."}, "NIFTY", "5m", None)
    assert sec["status"] == "na" and sec["note"] == "No closed bars for this chart yet."
    assert S.amw_reading(_ans(None, []), "5m") is None


def test_the_gather_adds_the_section_and_hides_it_when_the_bot_is_off(monkeypatch):
    calls: list[str] = []

    async def amw_on(session, user, symbol, tf, now):
        calls.append(tf)
        return _ans({"trend": "up", "area": {"side": "demand", "low": 25800.0, "high": 25820.0}}, [])

    async def amw_off(session, user, symbol, tf, now):
        return "off"

    async def chart(session, user, symbol, tf):
        return {"bars": [1], "as_of": "x", "close": 25900.0, "structure": {"direction": "up"}, "areas": []}

    async def none(*a, **k):
        return None

    for name in ("_oi", "_positions", "_orders", "_signals", "_broker", "_kill", "_guardian", "_events", "_structures"):
        monkeypatch.setattr(G, name, none)
    monkeypatch.setattr(G, "_chart", chart)

    class U:
        id = 1
        tenant_id = 1

    async def run(fn):
        monkeypatch.setattr(G, "_amw", fn)
        return await G.conclusion(None, U(), "nifty", None, "5m")  # type: ignore[arg-type]

    body = asyncio.run(run(amw_on))
    sec = next(s for s in body["sections"] if s["key"] == "amw")
    assert sec["view"]["areas"][0]["where"] == "below" and calls == ["5m"]
    assert any(r["source"] == "amw" for r in body["readings"])
    off = asyncio.run(run(amw_off))
    assert all(s.get("status") == "off" for s in off["sections"] if s["key"] == "amw")


def test_zone_ltp_the_conclusion_never_names_a_buyer_area_above_the_price_or_a_seller_area_below_it():
    # owner 16 Dec: price 25,705 - the buyer areas 25,733-25,764 / 25,828-25,856 are above it, so neither is offered
    zones = [{"concept": "zone_demand", "kind": "box", "style": "solid", "label": "Demand fresh RBR",
              "points": [{"price": lo}, {"price": hi}]} for lo, hi in ((25733, 25764), (25828, 25856), (25571, 25606))]
    zones.append({"concept": "zone_supply", "kind": "box", "style": "solid", "label": "Supply fresh DBD",
                  "points": [{"price": 25600}, {"price": 25650}]})
    got = S.amw_areas({"reading": {}, "drawables": zones}, 25705.0)
    assert got == [("buyer", 25571.0, 25606.0, "the nearest live area below")]
    area = {"reading": {"area": {"side": "demand", "low": 25733, "high": 25764}}, "drawables": []}
    assert S.amw_areas(area, 25705.0) == [] and S.amw_areas(area, 25750.0)[0][:3] == ("buyer", 25733.0, 25764.0)


def test_amw_map_the_trade_map_steps_are_plain_lines_in_order():
    """AMW-MAP: one line per trade-map step with its state in words; a step without text (failed the word check) is left
    out, and a line that fails the signal language is never shown."""
    r = {"trend": "up", "pending": None, "trade_map": [
        {"step": "Trend", "ok": True, "text": "Trend up on 5 minutes"},
        {"step": "Area", "ok": False, "text": "No buyer area under the wave low yet."},
        {"step": "Commitment", "ok": None, "text": "Waiting for a commitment candle"},
        {"step": "Decision", "ok": None, "text": None}]}
    assert S.amw_trade_map(r) == ["Trend (yes): Trend up on 5 minutes.", "Area (no): No buyer area under the wave low yet.",
                                  "Commitment: Waiting for a commitment candle."]
    texts = [x["text"] for x in S.amw_section(_ans(r, ZONES), "NIFTY", "5m", 25900.0)["lines"]]
    assert all(t in texts for t in S.amw_trade_map(r)[1:])
    for t in texts:
        assert not L.check(t, "signal_own", own_symbols=["NIFTY"]), t
    assert S.amw_trade_map(None) == [] and S.amw_trade_map({"trend": "up"}) == []


def test_amw_check_plan_b_is_its_own_line_after_the_trade_map():
    """AMW-CHECK (CHK-Q3): plan B on its own line in structure words, after the trade map; nothing without it."""
    b = {"setup": "S6", "side": "down", "state": "WAIT", "trigger": 104.0, "invalidation": 112.0, "projections": [98.0],
         "missing": ["weakening", "commitment candle"]}
    r = {"trend": "up", "pending": None, "trade_map": [{"step": "Trend", "ok": True, "text": "Trend up on 5 minutes"}],
         "plan_b": b}
    assert S.amw_plan_b(r) == "Counter-trend (book setup): WAIT - missing weakening, commitment candle."
    assert S.amw_plan_b({"plan_b": {**b, "state": "READY"}}) == "Counter-trend (book setup): READY."
    assert S.amw_plan_b(None) is None and S.amw_plan_b({"plan_b": None}) is None
    texts = [x["text"] for x in S.amw_section(_ans(r, ZONES), "NIFTY", "5m", 25900.0)["lines"]]
    assert S.amw_plan_b(r) in texts
    for t in texts:
        assert not L.check(t, "signal_own", own_symbols=["NIFTY"]), t
