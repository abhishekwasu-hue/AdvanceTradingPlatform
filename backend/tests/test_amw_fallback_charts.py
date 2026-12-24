"""AMW-FALLBACK charts (owner 15 Dec): the engine read's Telegram charts and plan layer show only the reading of record's
count, its wave lines, the LIVE areas and the invalidation / deciding levels; the note names the live areas it draws."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS

import pytest

from app.amw_vision import engine_chart as EC
from app.amw_vision import fallback as FB
from app.signals.language import is_clean

T0 = datetime(2030, 1, 8, 4, 0, tzinfo=UTC)



def _note(*a, **k):
    """TG-READ: the note's lines without their colour / step marks (what each line says)."""
    return "\n".join(FB.unmarked(x) for x in FB.note_text(*a, **k).splitlines())

def _bars(n=40, minutes=5):
    out = []
    for i in range(n):
        start = T0 - timedelta(minutes=minutes * (n - i))
        c = 100.0 + (i % 10) - (5 if i >= 20 else 0)
        out.append(NS(start=start, end=start + timedelta(minutes=minutes), open=c - 0.5, high=c + 1.0, low=c - 1.0, close=c))
    return tuple(out)


BARS = _bars()


def _at(i):
    return BARS[i].end.isoformat()


def _d(concept, kind, label, prices, style="solid", i=(3, -1)):
    return {"concept": concept, "kind": kind, "timeframe": "5m", "style": style, "label": label, "light_from": None,
            "points": [{"at": _at(j), "price": p} for j, p in zip(i, prices)]}


LIVE_FRESH = _d("zone_demand", "box", "Demand fresh RBR", (96.0, 94.0))
LIVE_TESTED = _d("zone_supply", "box", "Supply tested DBD", (106.0, 108.0))
LIVE_SPRING = _d("zone_demand", "box", "Demand spring (back inside) DBR", (93.0, 95.0))
DEAD = _d("zone_demand", "box", "Demand dead", (97.0, 98.0), style="light")
BROKEN = _d("zone_supply", "box", "Supply broken, awaiting return", (103.0, 104.0), style="light")
SWAP = _d("zone_supply", "box", "Swap level (was Demand)", (101.0, 102.0))
SPRING_MARK = _d("zone_demand", "marker", "spring", (92.0,), i=(5,))
GUIDES = [
    _d("wave_alt", "label", "alt A 105", (105.0,), i=(9,)),
    _d("wave_alt", "polyline", None, (100.0, 105.0, 99.0), i=(2, 9, 15)),
    _d("wave", "label", "(0) 109 zigzag", (109.0,), i=(9,)),
    _d("wave", "polyline", None, (100.0, 105.0), i=(2, 9)),
    _d("wave", "box", "PR 0.84 | TR 0.37 | PRICE", (100.0, 105.0), i=(2, 9)),
    _d("wave", "level", "confirmation: close beyond 99", (99.0, 99.0), i=(9, -1)),
    _d("fib", "level", "conditional C 0.618 ~95", (95.0, 95.0), style="dashed", i=(9, -1)),
    _d("setup", "level", "S6 LONG ARMED trigger 104", (104.0, 104.0), style="dashed", i=(9, -1)),
    _d("channel", "polyline", "A-B base 103", (103.0, 103.0, 103.0), i=(2, 9, -1)),
    _d("structure", "label", "HH", (110.0,), i=(9,)),
    _d("structure", "level", "MSS", (99.0, 99.0), i=(12, 14)),
    _d("structure", "marker", "sweep", (98.0,), i=(13,)),
]
ALL = [LIVE_FRESH, LIVE_TESTED, LIVE_SPRING, DEAD, BROKEN, SWAP, SPRING_MARK, *GUIDES]
READING = {"status": "UNVERIFIED", "trend": "range", "area": None, "invalidation": 93.0, "deciding_level": 109.0,
           "next": [111.0], "labels": [{"at": _at(9), "price": BARS[9].high, "label": "A", "degree": 0},
                                       {"at": _at(15), "price": BARS[15].low, "label": "B", "degree": 0},
                                       {"at": _at(29), "price": BARS[29].high, "label": "C?", "degree": 0}]}


def _frame(drawables=ALL, reading=READING, tf="5m", bars=BARS):
    return FB.EngineFrame(tf=tf, bars=bars, as_of=bars[-1].end if bars else None, drawables=list(drawables), reading=reading)


# ------------------------------------------------------------------ what is drawn
@pytest.mark.parametrize("d", [DEAD, BROKEN, SWAP, SPRING_MARK, *GUIDES])
def test_dead_broken_swap_and_every_guide_is_not_an_area(d):
    assert EC.live_area(d) is None


@pytest.mark.parametrize("d,side", [(LIVE_FRESH, "buyer"), (LIVE_TESTED, "seller"), (LIVE_SPRING, "buyer")])
def test_a_live_area_is_drawn_as_the_engine_drew_it(d, side):
    got = EC.live_area(d)
    prices = [p["price"] for p in d["points"]]
    assert got["side"] == side and (got["low"], got["high"]) == (min(prices), max(prices))


def test_a_label_free_or_unknown_area_is_not_taken_as_live():
    assert EC.live_area({**LIVE_FRESH, "label": None}) is None
    assert EC.live_area({**LIVE_FRESH, "label": "Demand rejected RBR"}) is None


def test_the_drawing_is_the_reading_count_its_lines_the_live_areas_and_two_levels_only():
    dr = EC.drawing(BARS, ALL, READING)
    assert [x["text"] for x in dr.labels] == ["A", "B", "C?"]                    # one count: no alt / (0) / HH / guide text
    assert [(x["from_bar"], x["to_bar"]) for x in dr.lines] == [(9, 15), (15, 29)]
    assert sorted((a["side"], a["low"]) for a in dr.areas) == [("buyer", 93.0), ("buyer", 94.0), ("seller", 106.0)]
    assert [(x["kind"], x["price"]) for x in dr.levels] == [("invalidation", 93.0), ("deciding", 109.0)]
    assert not dr.empty


def test_areas_are_never_merged_even_when_they_overlap():
    a = _d("zone_demand", "box", "Demand tested DBR", (94.0, 96.0))
    b = _d("zone_demand", "box", "Demand fresh RBR", (95.5, 97.0))
    dr = EC.drawing(BARS, [a, b], READING)
    assert sorted((x["low"], x["high"]) for x in dr.areas) == [(94.0, 96.0), (95.5, 97.0)]


def test_a_far_live_area_is_left_out_but_the_nearest_on_each_side_always_stays():
    far_below = _d("zone_demand", "box", "Demand fresh RBR", (40.0, 42.0))
    farther = _d("zone_demand", "box", "Demand tested RBR", (30.0, 32.0))
    far_above = _d("zone_supply", "box", "Supply fresh DBD", (190.0, 192.0))
    dr = EC.drawing(BARS, [far_below, farther, far_above], {**READING, "invalidation": None, "deciding_level": None})
    assert sorted(a["low"] for a in dr.areas) == [40.0, 190.0]                  # the nearest below / above (the note names them)
    assert EC.nearest(EC.live_areas([far_below, farther, far_above]), BARS[-1].close)[0]["low"] == 40.0


def test_zone_ltp_a_demand_area_above_the_last_close_or_a_supply_below_it_is_not_drawn():
    # owner 16 Dec ("demand blocks shown above the LTP"): last close 104 - demand 105-107 and supply 98-100 are not drawn,
    # an area holding the close (demand 103-105, supply 103.5-104.5) stays; the plan drawing follows the same rule
    close = BARS[-1].close
    above_d = _d("zone_demand", "box", "Demand fresh RBR", (105.0, 107.0))
    below_s = _d("zone_supply", "box", "Supply tested DBD", (98.0, 100.0))
    hold_d = _d("zone_demand", "box", "Demand tested RBR", (103.0, 105.0))
    hold_s = _d("zone_supply", "box", "Supply fresh DBD", (103.5, 104.5))
    assert close == 104.0
    dr = EC.drawing(BARS, [above_d, below_s, hold_d, hold_s, LIVE_FRESH, LIVE_TESTED], READING)
    assert sorted((a["side"], a["low"]) for a in dr.areas) == [("buyer", 94.0), ("buyer", 103.0), ("seller", 103.5), ("seller", 106.0)]
    plan = [_d("zone_demand", "box", "Demand area", (105.0, 107.0)), _d("zone_supply", "box", "Supply area", (98.0, 100.0)),
            _d("zone_demand", "box", "Demand area", (94.0, 96.0))]
    assert [(a["side"], a["low"]) for a in EC.drawing(BARS, plan, READING, plan=True).areas] == [("buyer", 94.0)]
    assert EC.on_own_side({"side": "buyer", "low": 105.0, "high": 107.0}, None) is True


def test_a_larger_count_label_goes_on_the_candle_holding_its_high():
    r = {**READING, "labels": [{"at": _at(12), "price": BARS[9].high, "label": "W", "degree": 0}]}
    assert [(x["bar"], x["at"]) for x in EC.count_labels(r, BARS)] == [(9, "high")]


def test_the_plan_layer_uses_the_same_drawing():
    item = FB.layer_item(_frame(), 40)
    assert [x["text"] for x in item["labels"]] == ["A", "B", "C?"] and len(item["lines"]) == 2
    assert all(x["extend"] is False and x["kind"] == "wave" for x in item["lines"])
    assert sorted((z["kind"], z["distal"]) for z in item["zones"]) == [("demand", 93.0), ("demand", 94.0), ("supply", 108.0)]
    assert {x["kind"] for x in item["levels"]} == {"invalidation", "deciding"} and item["own_only"] is True


# ------------------------------------------------------------------ the PNG
def _texts(monkeypatch):
    from PIL import ImageDraw
    seen = {"text": [], "chips": [], "candles": [], "boxes": []}
    real_text, real_chip, real_rect = ImageDraw.ImageDraw.text, ImageDraw.ImageDraw.rounded_rectangle, ImageDraw.ImageDraw.rectangle

    def text(self, xy, t, *a, **kw):
        seen["text"].append(str(t))
        if kw.get("stroke_width"):                     # ENG-COUNT R5: a wave label - bold coloured text, no box
            x0, y0, x1, y1 = self.textbbox(xy, t, font=kw.get("font"), anchor=kw.get("anchor"),
                                           stroke_width=kw["stroke_width"])
            seen["chips"].append(EC.Box(x0, y0, x1 - x0, y1 - y0))
        return real_text(self, xy, t, *a, **kw)

    def chip(self, box, *a, **kw):
        seen["boxes"].append(EC.Box(box[0], box[1], box[2] - box[0], box[3] - box[1]))
        return real_chip(self, box, *a, **kw)

    def rect(self, box, *a, **kw):
        if kw.get("outline") is None and isinstance(kw.get("fill"), tuple) and len(kw["fill"]) == 3:     # a candle body
            seen["candles"].append(EC.Box(box[0], box[1], box[2] - box[0], box[3] - box[1]))
        return real_rect(self, box, *a, **kw)
    monkeypatch.setattr(ImageDraw.ImageDraw, "text", text)
    monkeypatch.setattr(ImageDraw.ImageDraw, "rounded_rectangle", chip)
    monkeypatch.setattr(ImageDraw.ImageDraw, "rectangle", rect)
    return seen


def test_the_png_shows_no_guide_text_and_no_label_overprints_another_or_a_candle(monkeypatch):
    seen = _texts(monkeypatch)
    png = FB.chart_png(_frame(), 40, "ENGINE READ · NIFTY 5 min")
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    joined = " ".join(seen["text"])
    for word in ("alt", "conditional", "ARMED", "trigger", "TR ", "zigzag", "dead", "sweep", "MSS", "HH", "Swap", "confirmation"):
        assert word not in joined
    assert {"A", "B", "C?", "Invalidation", "Deciding level", "Buyer area", "Seller area"} <= set(seen["text"])
    chips = seen["chips"]
    assert len(chips) == 3
    assert seen["boxes"] == []                                           # ENG-COUNT R5: no box around a wave label
    assert not any(a.hits(b) for i, a in enumerate(chips) for b in chips[i + 1:])
    bodies = [c for c in seen["candles"] if c.w < 40]
    assert bodies and not any(c.hits(b) for c in chips for b in bodies)


def test_crowded_labels_are_moved_or_left_out_never_overprinted(monkeypatch):
    seen = _texts(monkeypatch)
    many = {**READING, "labels": [{"at": _at(i), "price": BARS[i].high, "label": str(i % 9), "degree": 0} for i in range(40)]}
    FB.chart_png(_frame(reading=many), 40, "t")
    chips = seen["chips"]
    assert chips and not any(a.hits(b) for i, a in enumerate(chips) for b in chips[i + 1:])


def test_a_timeframe_with_nothing_to_draw_says_so_in_one_plain_line(monkeypatch):
    seen = _texts(monkeypatch)
    png = FB.chart_png(_frame(drawables=[], reading=None, tf="1d", bars=_bars(30, 1440)), 30, "ENGINE READ · NIFTY Daily")
    assert png and f"Daily: {EC.NOTHING}." in seen["text"]
    assert EC.drawing(BARS, [DEAD, SWAP, *GUIDES], None).empty


# ------------------------------------------------------------------ the note
def _obj(reading):
    return FB.engine_answer(reading, tf="5m", as_of=T0, last=BARS[-1].close)


def test_the_note_keeps_no_area_and_names_the_live_areas_it_draws():
    text = _note(_obj(READING), [_frame()], label="VISION LIVE", kind=None)
    assert "Area: none on the engine read - nothing to trade from it." in text
    assert ("Live areas on the 5 min chart (information only):\nBuyer area 94 - 96 (nearest below)\n"
            "Seller area 106 - 108 (nearest above)") in text
    assert "dead" not in text.lower() and "swap" not in text.lower() and is_clean(text)


def test_the_note_has_no_area_line_when_nothing_live_is_drawn():
    text = _note(_obj(READING), [_frame(drawables=[DEAD, BROKEN, SWAP, *GUIDES])], label="", kind=None)
    assert "Live areas" not in text and "Area: none on the engine read" in text


def test_the_note_with_a_reading_area_keeps_it_and_adds_the_live_areas():
    r = {**READING, "area": {"side": "demand", "low": 94.0, "high": 96.0}}
    text = _note(_obj(r), [_frame(reading=r)], label="", kind=None)
    assert "Area (buyer side): 94 - 96" in text and "Buyer area 94 - 96 (nearest below)" in text and is_clean(text)


# ------------------------------------------------------------------ AMW-PARITY: the plan drawables (PAR-D1)
EARLY = (BARS[0].start - timedelta(hours=2)).isoformat()             # a point before the first shown bar


def _p(concept, kind, label, pts, style="solid"):
    return {"concept": concept, "kind": kind, "timeframe": "5m", "style": style, "label": label, "light_from": None,
            "points": [{"at": at, "price": p} for at, p in pts]}


PLAN = [
    _p("wave", "label", "W", [(_at(9), BARS[9].high)]),
    _p("wave", "label", "X", [(_at(15), BARS[15].low)]),
    _p("wave", "label", "Y?", [(_at(29), BARS[29].high)]),
    _p("zone_demand", "box", "Demand area", [(EARLY, 94.0), (_at(-1), 96.0)]),
    _p("zone_demand", "box", "REZ", [(_at(20), 94.5), (_at(-1), 95.2)]),
    _p("wave", "level", "Invalid", [(EARLY, 93.0), (_at(-1), 93.0)]),
    _p("wave", "level", "Decides", [(_at(30), 109.0), (_at(-1), 109.0)]),
]
PENDING = ("Trend: EW up, price structure range, decides 108; WAIT: no area; correction pattern not near completion; "
           "no commitment candle closing up out of the area yet")
PLAN_READING = {**READING, "trend": "up", "pending": PENDING, "invalidation": 93.0, "deciding_level": 109.0,
                "labels": [{"at": _at(9), "price": BARS[9].high, "label": "W", "degree": 0}]}


def _plan_frame(drawables=PLAN, reading=PLAN_READING, tf="5m", bars=BARS):
    return FB.EngineFrame(tf=tf, bars=bars, as_of=bars[-1].end if bars else None, drawables=list(drawables), reading=reading,
                          plan=True)


def test_the_plan_drawing_is_the_plan_items_only_with_their_own_labels():
    dr = EC.drawing(BARS, PLAN, PLAN_READING, plan=True)
    assert [x["text"] for x in dr.labels] == ["W", "X", "Y?"]           # from the plan items, not the reading's one label
    assert [x["degree"] for x in dr.labels] == ["larger", "current", "current"]   # the reading's degree where it has the label
    assert [(a["label"], a["low"], a["high"]) for a in dr.areas] == [("Demand area", 94.0, 96.0), ("REZ", 94.5, 95.2)]
    assert [(x["kind"], x["price"]) for x in dr.levels] == [("invalidation", 93.0), ("deciding", 109.0)]
    assert EC.area_text(dr.areas[1]) == "REZ 94.5 - 95.2"


def test_a_point_before_the_first_shown_bar_is_clipped_to_it_not_dropped():
    assert EC.clip_index(BARS, BARS[0].start - timedelta(days=3)) == 0
    assert EC.clip_index(BARS, BARS[-1].end + timedelta(days=1)) == len(BARS) - 1
    assert EC.clip_index(BARS, BARS[7].end) == 7 and EC.clip_index([], BARS[0].end) is None
    dr = EC.drawing(BARS[10:], PLAN, PLAN_READING, plan=True)
    assert {a["label"] for a in dr.areas} == {"Demand area", "REZ"}       # the area that starts earlier stays
    assert dr.levels[0]["from_bar"] == 0                                  # Invalid starts before the shown bars: bar 0
    item = FB.layer_item(_plan_frame(), 30)                               # the last 30 bars: the area starts earlier
    assert sorted((z["kind"], z["from_bar"]) for z in item["zones"]) == [("demand", 0), ("rez", 10)]
    assert item["levels"] == [{"kind": "invalidation", "price": 93.0}, {"kind": "deciding", "price": 109.0}]


def test_the_plan_png_shows_the_own_labels_without_overlaps(monkeypatch):
    seen = _texts(monkeypatch)
    png = FB.chart_png(_plan_frame(), 40, "ENGINE READ · NIFTY 5 min")
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert {"W", "X", "Y?", "Demand area", "REZ", "Invalidation", "Deciding level"} <= set(seen["text"])
    assert "Buyer area" not in seen["text"]
    chips = seen["chips"]
    assert len(chips) == 3 and not any(a.hits(b) for i, a in enumerate(chips) for b in chips[i + 1:])
    bodies = [c for c in seen["candles"] if c.w < 40]
    assert bodies and not any(c.hits(b) for c in chips for b in bodies)
    import io

    from PIL import Image
    assert Image.open(io.BytesIO(png)).size == (EC.PNG_W, EC.PNG_H) and EC.PNG_H > EC.PNG_W      # phone portrait


def test_a_plan_frame_with_no_items_says_so_in_one_plain_line(monkeypatch):
    seen = _texts(monkeypatch)
    FB.chart_png(_plan_frame(drawables=[], tf="1d", bars=_bars(30, 1440)), 30, "ENGINE READ · NIFTY Daily")
    assert f"Daily: {EC.NOTHING}." in seen["text"]
    assert EC.drawing(BARS, [], PLAN_READING, plan=True).empty           # the reading alone draws nothing in plan mode


def _plan_obj(reading=PLAN_READING, tf="15m"):
    return FB.engine_answer(reading, tf=tf, as_of=T0, last=BARS[-1].close)


def test_the_note_has_the_plan_wait_line_its_missing_steps_and_matches_the_charts():
    frames = [_plan_frame(tf="15m", drawables=[d for d in PLAN if d["concept"] == "wave"]),
              _plan_frame(tf="5m", drawables=PLAN)]
    text = _note(_plan_obj(), frames, label="VISION LIVE", kind=None)
    assert "Read of record: AMW A1 engine, 15 min" in text
    assert "Plan (15 min): WAIT" in text
    assert ("Missing: no area\nMissing: correction pattern not near completion\n"
            "Missing: no commitment candle closing up out of the area yet") in text
    assert "Area: none on the engine read - nothing to trade from it." in text
    assert "Invalidation: 93" in text and "Deciding level: 109" in text                 # the two levels the 15 min chart draws
    assert "Areas on the other charts (information only):\n5 min Demand area 94 - 96\n5 min REZ 94.5 - 95.2" in text
    assert "decides 108" not in text and is_clean(text)                                # only the plan words of the pending


def test_the_note_levels_are_the_drawn_ones_only():
    frames = [_plan_frame(tf="15m", drawables=[d for d in PLAN if d["label"] != "Decides"])]
    text = _note(_plan_obj(), frames, label="", kind=None)
    assert "Invalidation: 93" in text and "Deciding level" not in text                # outside the relevance: not drawn


def test_the_note_ready_and_no_trade_lines():
    ready = {**PLAN_READING, "pending": "READY: commitment candle closed up out of the area",
             "area": {"side": "demand", "low": 94.0, "high": 96.0}}
    text = _note(_plan_obj(ready), [_plan_frame(tf="15m")], label="", kind=None)
    assert "Plan (15 min): READY - commitment candle closed up out of the area" in text and "Missing" not in text
    assert "Area (buyer side): 94 - 96" in text and is_clean(text)
    stop = {**PLAN_READING, "pending": "NO TRADE: a close beyond the rule level ended this plan"}
    assert "Plan (15 min): NO TRADE - a close beyond the rule level ended this plan" in _note(
        _plan_obj(stop), [], label="", kind=None)
    assert FB.plan_words("close beyond the deciding level") is None
    assert "Reading waits for: close beyond the deciding level" in _note(
        _plan_obj({**PLAN_READING, "pending": "close beyond the deciding level"}), [], label="", kind=None)


def test_a_wide_area_range_goes_on_two_lines_never_left_out(monkeypatch):
    seen = _texts(monkeypatch)
    wide = [_p("zone_demand", "box", "Demand area", [(_at(3), 25826.75), (_at(-1), 25880.42)])]
    bars = tuple(NS(start=b.start, end=b.end, open=b.open + 25750, high=b.high + 25750, low=b.low + 25750,
                    close=b.close + 25750) for b in BARS)
    FB.chart_png(_plan_frame(drawables=wide, reading=None, bars=bars), 40, "t")
    assert "Demand area" in seen["text"] and "25,826.75 -" in seen["text"] and "25,880.42" in seen["text"]


# ------------------------------------------------------------------ AMW-TG (MAP-Q10 / MAP-Q11)
def test_a_count_label_no_shown_candle_holds_is_left_out_and_lines_join_drawn_labels_only():
    # a larger timeframe's "D?" at a price below every shown candle: not drawn (never at a price where no candle is)
    floor = min(b.low for b in BARS) - 80.0
    r = {**READING, "labels": [*READING["labels"], {"at": _at(35), "price": floor, "label": "D?", "degree": 0}]}
    labels = EC.count_labels(r, BARS)
    assert [x["text"] for x in labels] == ["A", "B", "C?"]
    assert [(x["from_bar"], x["to_bar"]) for x in EC.count_lines(labels)] == [(9, 15), (15, 29)]
    between = {"at": _at(12), "price": 999.0, "label": "X", "degree": 0}          # no candle at all: left out
    assert [x["text"] for x in EC.count_labels({"labels": [between, *READING["labels"]]}, BARS)] == ["A", "B", "C?"]


def test_an_inner_label_on_the_count_label_pivot_is_kept_and_not_joined():
    r = {"labels": [*READING["labels"][:2],
                    {"at": _at(15), "price": BARS[15].low, "label": "c", "degree": 1, "kind": "inner"},
                    {"at": _at(29), "price": BARS[29].high, "label": "C?", "degree": 0, "kind": "provisional"}]}
    labels = EC.count_labels(r, BARS)
    assert [(x["text"], x["bar"], x["kind"]) for x in labels] == [("A", 9, None), ("B", 15, None), ("c", 15, "inner"),
                                                                   ("C?", 29, "provisional")]
    assert [(x["from_bar"], x["to_bar"]) for x in EC.count_lines(labels)] == [(9, 15), (15, 29)]   # inner: no line


def test_the_plan_labels_keep_the_reading_kind():
    pr = {**PLAN_READING, "labels": [{"at": _at(15), "price": BARS[15].low, "label": "X", "degree": 1, "kind": "inner"},
                                     {"at": _at(29), "price": BARS[29].high, "label": "Y?", "degree": 0, "kind": "provisional"}]}
    dr = EC.drawing(BARS, PLAN, pr, plan=True)
    assert [(x["text"], x["kind"]) for x in dr.labels] == [("W", None), ("X", "inner"), ("Y?", "provisional")]


SR = [{"kind": "support", "price": 96.0, "touches": 3}, {"kind": "resistance", "price": 108.0, "touches": 2},
      {"kind": "support", "price": 40.0, "touches": 4}]               # far below the shown bars: not drawn
TL = [{"kind": "down", "at1": _at(9), "price1": BARS[9].high, "at2": _at(29), "price2": BARS[29].high, "touches": 3,
       "valid": True},
      {"kind": "up", "at1": _at(15), "price1": BARS[15].low, "at2": _at(25), "price2": BARS[25].low, "touches": 2,
       "valid": False}]                                                 # tentative: not drawn


def test_sr_levels_within_the_bars_span_and_valid_trend_lines_are_in_the_drawing():
    dr = EC.drawing(BARS, PLAN, {**PLAN_READING, "sr_levels": SR, "trend_lines": TL}, plan=True)
    assert dr.sr == [{"kind": "support", "price": 96.0}, {"kind": "resistance", "price": 108.0}]
    assert len(dr.trends) == 1 and dr.trends[0]["side"] == "seller"
    t = dr.trends[0]
    slope = (BARS[29].high - BARS[9].high) / 20
    assert (t["from_bar"], t["to_bar"]) == (9, len(BARS) - 1)                  # extended to the last bar
    assert t["p0"] == BARS[9].high and t["p1"] == pytest.approx(BARS[9].high + slope * (len(BARS) - 1 - 9))
    plain = EC.drawing(BARS, PLAN, PLAN_READING, plan=True)
    assert (dr.lo, dr.hi) == (plain.lo, plain.hi)                             # the far support never stretches the span


def test_a_trend_line_starting_before_the_shown_bars_is_clipped_to_the_first_one():
    r = {"trend_lines": [TL[0]]}
    shown = EC.trend_lines(r, BARS[20:], history=BARS)
    slope = (BARS[29].high - BARS[9].high) / 20
    assert shown[0]["from_bar"] == 0 and shown[0]["to_bar"] == 19
    assert shown[0]["p0"] == pytest.approx(BARS[9].high + slope * 11)
    assert EC.trend_lines(r, BARS[20:]) == []                                # its point is not on the given bars
    assert EC.trend_lines({"trend_lines": [{**TL[0], "at2": _at(5)}]}, BARS) == []   # second point not after the first


def test_only_sr_or_trend_lines_is_not_an_empty_drawing():
    assert not EC.drawing(BARS, [], {"sr_levels": SR[:1]}, plan=True).empty
    assert EC.drawing(BARS, [], {"sr_levels": SR[2:]}, plan=True).empty     # the far level only: nothing drawn


def test_clip_keeps_only_the_part_of_a_line_inside_the_price_span():
    assert EC._clip(0, 90.0, 10, 110.0, 95.0, 105.0) == pytest.approx((2.5, 95.0, 7.5, 105.0))
    assert EC._clip(0, 110.0, 10, 90.0, 95.0, 105.0) == pytest.approx((2.5, 105.0, 7.5, 95.0))
    assert EC._clip(0, 120.0, 10, 130.0, 95.0, 105.0) is None
    assert EC._clip(0, 100.0, 10, 100.0, 95.0, 105.0) == (0, 100.0, 10, 100.0)


def test_the_png_draws_sr_tags_trend_lines_and_inner_provisional_labels_smaller_after_the_count(monkeypatch):
    seen = _texts(monkeypatch)
    pr = {**PLAN_READING, "sr_levels": SR, "trend_lines": TL,
          "labels": [{"at": _at(9), "price": BARS[9].high, "label": "W", "degree": 0},
                     {"at": _at(15), "price": BARS[15].low, "label": "X", "degree": 1, "kind": "inner"},
                     {"at": _at(29), "price": BARS[29].high, "label": "Y?", "degree": 0, "kind": "provisional"}]}
    png = FB.chart_png(_plan_frame(reading=pr), 40, "ENGINE READ · NIFTY 5 min")
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert {"W", "X", "Y?", "Support", "Resistance", "96", "108"} <= set(seen["text"])
    assert seen["text"].index("W") < seen["text"].index("X") and seen["text"].index("W") < seen["text"].index("Y?")
    chips = seen["chips"]
    assert len(chips) == 3 and not any(a.hits(b) for i, a in enumerate(chips) for b in chips[i + 1:])
    assert chips[1].h < chips[0].h                                       # the inner label is smaller than the count's


def test_an_inner_or_provisional_label_with_no_free_spot_gives_way_to_the_count(monkeypatch):
    seen = _texts(monkeypatch)
    crowd = [{"at": _at(i), "price": BARS[i].high, "label": f"{i % 9}", "degree": 1, "kind": "inner"} for i in range(40)]
    crowd += [{"at": _at(i), "price": BARS[i].high, "label": f"{i % 9}?", "degree": 0, "kind": "provisional"}
              for i in range(40)]
    r = {**READING, "labels": [*crowd, *READING["labels"]]}
    FB.chart_png(_frame(reading=r), 40, "t")
    assert {"A", "B", "C?"} <= set(seen["text"])                        # the count's own labels are placed first
    chips = seen["chips"]
    assert not any(a.hits(b) for i, a in enumerate(chips) for b in chips[i + 1:])


def test_plan_drawing_adds_inner_and_provisional_from_the_reading():
    """MAP-Q11: in plan mode the plan items carry only the count; the inner / "?" labels come from the reading."""
    from datetime import UTC, datetime, timedelta

    from app.amw_vision.engine_chart import drawing

    class B:
        def __init__(self, i, lo, hi):
            self.start = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=15 * i)
            self.end = self.start + timedelta(minutes=15)
            self.low, self.high, self.open, self.close = lo, hi, lo, hi

    bars = [B(i, 100 + i, 110 + i) for i in range(6)]
    at = lambda i: bars[i].end.isoformat()  # noqa: E731
    drawables = [{"concept": "wave", "kind": "label", "label": "C", "points": [{"at": at(5), "price": 115.0}]}]
    reading = {"labels": [{"at": at(5), "price": 115.0, "label": "C", "degree": 0},
                          {"at": at(2), "price": 112.0, "label": "a", "degree": 1, "kind": "inner"},
                          {"at": at(3), "price": 103.0, "label": "1?", "degree": 1, "kind": "provisional"}]}
    dr = drawing(bars, drawables, reading, plan=True)
    assert {(x["text"], x["kind"]) for x in dr.labels} == {("C", None), ("a", "inner"), ("1?", "provisional")}
    # ENG-COUNT R4: the new move after the count (move_points) is drawn with it, as the "?" layer
    moved = drawing(bars, drawables, {**reading, "move_points": [{"at": at(4), "price": 104.0, "label": "b"}]}, plan=True)
    assert ("b", "provisional") in {(x["text"], x["kind"]) for x in moved.labels}


def test_tg_read_the_note_goes_step_by_step_with_levels_last_and_colour_marks():
    """TG-READ (owner 24 Dec): trend -> count -> area -> correction / commitment -> checks -> levels last; each line
    marked by meaning; the tag stays the first line."""
    frames = [_plan_frame(tf="15m"), _plan_frame(tf="5m", drawables=PLAN)]
    raw = FB.note_text(_plan_obj(), frames, label="VISION LIVE", kind="no_credit")
    lines = raw.splitlines()
    assert lines[0] == f"{FB.TAG} · VISION LIVE"
    steps = [x for x in lines if x[:1] in "123456" and "\u20e3" in x[:3]]
    assert steps == ["1\ufe0f\u20e3 Trend and structure", "2\ufe0f\u20e3 Wave count", "3\ufe0f\u20e3 Area",
                     "4\ufe0f\u20e3 Correction and commitment", "5\ufe0f\u20e3 Levels"]        # no checks here: numbered in order
    assert any(x.startswith("🟡 Plan (15 min): WAIT") for x in lines)
    assert any(x.startswith("❌ Invalidation: 93") for x in lines)
    assert lines[-1].startswith("🧪 PAPER only") and is_clean(raw)
    assert FB.direction_mark("higher highs / higher lows") == "🟢" and FB.direction_mark("lower highs / lower lows") == "🔴"
    assert FB.direction_mark("range") == "🟡" and FB.direction_mark("no structure yet") == "⚪"
