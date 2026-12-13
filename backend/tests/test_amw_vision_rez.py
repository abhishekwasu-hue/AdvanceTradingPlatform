"""VISION LIVE owner addendum 6 (prompt v2.3): the refined entry zone (REZ). The watcher's event a is the price touching a
REZ proximal line (the plan area when there is no REZ); a closed 5m bar beyond a REZ distal line is a break (a note, as every
break); the terminal layer keeps the REZ; the 08:00 skip check counts it; the owner's chart corrections go to the history
as references; the 5m zoom is an owner setting. Made-up numbers; the private package is a fake."""
from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace as NS

from app.amw_vision import chart_layer as V
from app.amw_vision import live as L
from app.amw_vision import live_store as S
from app.amw_vision import watcher as W
from tests.test_amw_vision_chart_layer import M15, _iso
from tests.test_amw_vision_live import LEVELS, _clean, _run, bars, ist  # noqa: F401 - _clean: autouse
from tests.test_amw_vision_skip import _decide, _plan
from tests.test_auth_api import _session_factory

REZ = {**LEVELS, "zones": [], "lines": [], "rez": [{"tf": "5m", "side": "buy", "proximal": 108.0, "distal": 105.0}]}


def plan(levels, ref=125.0, fired=()):
    return {"id": "p1", "levels": levels, "ref_close": ref, "created_at": ist(15, 40, day=7).isoformat(),
            "fired": list(fired)}


# ------------------------------------------------------------------ event a: the REZ proximal line
def test_with_a_rez_the_area_alone_is_not_event_a():
    b = bars((9, 15), [120.0] * 5 + [109.0] * 5, day=8, spread=0.5)          # inside the area 100-110, above the REZ 108
    assert W.events(plan(REZ), bars_1m=b, ltp=109.0, now=ist(9, 25, day=8)) == []


def test_touching_the_rez_proximal_is_event_a():
    b = bars((9, 15), [120.0] * 5 + [109.0] * 5 + [108.4] * 3, day=8, spread=0.5)   # low 107.9 touches 108
    ev = W.events(plan(REZ), bars_1m=b, ltp=108.4, now=ist(9, 27, day=8))
    assert [(e["event"], e["kind"], e["level"]) for e in ev] == [("a", "rez", 108.0)]
    assert ev[0]["text"] == "a: price touched the REZ proximal 108 (REZ 108-105, 5m)"


def test_without_a_rez_the_plan_area_is_event_a_as_before():
    b = bars((9, 15), [120.0] * 5 + [109.0] * 5, day=8, spread=0.5)
    ev = W.events(plan({**REZ, "rez": []}), bars_1m=b, ltp=109.0, now=ist(9, 25, day=8))
    assert [(e["event"], e["kind"]) for e in ev] == [("a", "area")]


# ------------------------------------------------------------------ the REZ break: a closed 5m bar beyond its distal line
def test_a_closed_5m_bar_beyond_the_rez_distal_is_a_break_once():
    b = bars((9, 15), [120.0] * 5 + [104.0] * 5, day=8, spread=0.5)          # the 9:20 5m bar closes 104 < distal 105
    early = W.events(plan(REZ), bars_1m=b, ltp=104.0, now=ist(9, 25, day=8))    # not closed yet (grace)
    assert all(e["event"] != "z" for e in early)
    ev = W.events(plan(REZ), bars_1m=b, ltp=104.0, now=ist(9, 26, day=8))
    assert [(e["event"], e["kind"], e["item"], e["level"], e["close"]) for e in ev] == [("z", "REZ zone", "rez:105", 105.0, 104.0)]
    assert ev[0]["text"] == "z: closed 5m bar 104 beyond the REZ distal 105 (5m)"
    again = W.events(plan(REZ, fired=["rez:105"]), bars_1m=b, ltp=104.0, now=ist(9, 31, day=8))
    assert [e["event"] for e in again] == ["a"]                            # no second break, not on the 15m bar either


def test_a_close_inside_the_rez_is_not_a_break():
    b = bars((9, 15), [120.0] * 5 + [106.0] * 5, day=8, spread=0.5)
    assert all(e["event"] != "z" for e in W.events(plan(REZ), bars_1m=b, ltp=106.0, now=ist(9, 26, day=8)))


def test_the_earlier_break_comes_first():
    lv = {**REZ, "zones": [{"tf": "15m", "kind": "demand", "proximal": 112.0, "distal": 111.0}]}
    b = bars((9, 15), [120.0] * 5 + [104.0] * 10, day=8, spread=0.5)         # 5m at 9:25 (REZ), 15m at 9:30 (zone)
    ev = W.events(plan(lv), bars_1m=b, ltp=104.0, now=ist(9, 31, day=8))
    assert [e["item"] for e in ev] == ["rez:105"]


def test_a_gap_beyond_the_rez_distal_is_judged_by_the_first_5m_close():
    lv = {"levels": [], "rez": [{"tf": "5m", "side": "buy", "proximal": 118.0, "distal": 116.0}]}
    b = bars((9, 15), [115.0] * 5, day=8, spread=0.5)
    assert W.events(plan(lv), bars_1m=b, ltp=115.0, now=ist(9, 16, day=8), prev_close=120.0, first_tick=True) == []
    ev = W.events(plan(lv), bars_1m=b, ltp=115.0, now=ist(9, 21, day=8), prev_close=120.0)
    assert [(e["event"], e["what"], e["minutes"]) for e in ev] == [("z", "REZ distal 116 (5m)", 5)]


# ------------------------------------------------------------------ the terminal layer
def test_the_layer_keeps_the_rez_with_its_side():
    tf = {**M15, "zones": [{"side": "buy", "kind": "rez", "proximal": 106.0, "distal": 104.5, "from_bar": 3},
                           {"kind": "rez", "proximal": 116.0, "distal": 117.0}]}
    d = V.draw_of({"15m": tf}, "15m")
    assert d["zones"] == [{"kind": "rez", "proximal": 106.0, "distal": 104.5, "from_time": _iso(5, 30), "role": "demand"},
                          {"kind": "rez", "proximal": 116.0, "distal": 117.0, "from_time": None, "role": "supply"}]


# ------------------------------------------------------------------ the 08:00 skip check
def test_skip_counts_the_rez_distal_and_a_crossed_item():
    lv = {**LEVELS, "rez": [{"tf": "5m", "side": "buy", "proximal": 127.0, "distal": 126.5}]}
    d = _decide(_plan(levels=lv))
    assert d["failed"] == "previous close 128 is beyond the REZ distal 126.5"
    assert _decide(_plan(fired=["rez:105"]))["failed"] == "plan broken (REZ distal 105)"
    assert _decide(_plan(fired=["zone:demand:112"]))["failed"] == "plan broken (demand zone distal 112)"
    assert _decide(_plan(fired=["a"]))["skip"] is True


# ------------------------------------------------------------------ the corrections history and the zoom setting
def test_chart_corrections_are_references_with_their_image():
    async def go():
        now = ist(10, 0)
        async with _session_factory() as s:
            await S.save_correction(s, plan_id="p1", text="count from the low", image=None, media_type=None, now=now)
            k = await S.save_correction(s, plan_id="p1", text="see this base", image=b"png1", media_type="image/png",
                                        now=now + timedelta(seconds=1))
            h = await S.history(s)
            assert h[0] == {"at": h[0]["at"], "text": "count from the low"}
            assert (h[1]["chart"], h[1]["image"], h[1]["media_type"]) == (True, b"png1", "image/png")
            h2 = await S.history(s, skip_key=k)                 # the REVISE read carries this chart already
            assert h2[1]["chart"] is True and "image" not in h2[1]
            await s.commit()
    _run(go())


def test_zoom_5m_setting_reaches_the_private_settings():
    import dataclasses

    @dataclasses.dataclass
    class Settings:
        effort_check: str = "medium"
        zoom_tfs: tuple = ("5m",)
    P = NS(run=NS(Settings=Settings))
    assert S.parse_live({}).zoom_5m is True
    off = S.parse_live({"vision": {"zoom_5m": "off"}})
    assert off.zoom_5m is False
    assert L.read_settings(P, off).zoom_tfs == ()
    assert L.read_settings(P, S.parse_live({})).zoom_tfs == ("5m",)

    @dataclasses.dataclass
    class Old:                                              # an older private package without the setting
        effort_check: str = "medium"
    assert L.read_settings(NS(run=NS(Settings=Old)), off) == Old()
