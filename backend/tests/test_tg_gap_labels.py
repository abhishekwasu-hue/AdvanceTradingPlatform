"""TG-READ: the Daily engine-read chart marks each unfilled price gap as a neutral "Gap" band, and the right-gutter labels
read in the same vertical order as their lines (synthetic bars only)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS

from app.amw_vision import engine_chart as EC
from app.amw_vision import fallback as FB
from app.price_action.zones.settings import ZoneSettings

D0 = datetime(2030, 1, 1, 3, 45, tzinfo=UTC)


def _day(i, o, h, lo, c):
    start = D0 + timedelta(days=i)
    return NS(start=start, end=start + timedelta(hours=6, minutes=15), open=o, high=h, low=lo, close=c)


def _daily(fill=False):
    """Flat bars near 100, an up gap between bar 9 (high 101) and bar 10 (low 105), then bars above it; with `fill` a
    later bar trades back through the whole gap."""
    out = [_day(i, 100.0, 101.0, 99.0, 100.5) for i in range(10)]
    out += [_day(10 + i, 106.0, 108.0, 105.0, 107.0) for i in range(5)]
    if fill:
        out.append(_day(15, 106.0, 106.5, 100.0, 100.5))
    else:
        out.append(_day(15, 106.0, 107.0, 103.0, 106.0))      # trades into the gap: its top is cut to 103
    return tuple(out)


def test_unfilled_gap_found_and_cut_to_remainder():
    gaps = EC.price_gaps(_daily(), None, ZoneSettings())
    assert gaps == [{"kind": "up", "low": 101.0, "high": 103.0, "at": D0 + timedelta(days=10)}]


def test_gap_filled_by_later_bar_is_gone():
    assert EC.price_gaps(_daily(fill=True), None, ZoneSettings()) == []


def test_gap_min_pct_comes_from_settings():
    assert EC.price_gaps(_daily(), None, ZoneSettings(gap_min_pct=50.0)) == []


def test_no_look_ahead_cut_at_as_of():
    bars = _daily(fill=True)
    as_of = bars[12].end
    assert EC.price_gaps(bars, as_of, ZoneSettings()) == EC.price_gaps(bars[:13], None, ZoneSettings())
    assert EC.price_gaps(bars, as_of, ZoneSettings())[0]["low"] == 101.0     # the filling bar is after as_of


def test_gap_drawn_on_daily_frame_and_layer():
    bars = _daily()
    fr = FB.EngineFrame(tf="1d", bars=bars, as_of=bars[-1].end, plan=True,
                        price_gaps=tuple(EC.price_gaps(bars, bars[-1].end, ZoneSettings())))
    dr = EC.drawing(list(bars), [], None, True, gaps=fr.price_gaps)
    assert len(dr.gaps) == 1 and not dr.empty
    zones = FB.layer_item(fr, len(bars))["zones"]
    assert zones == [{"kind": "gap", "side": "up", "proximal": 103.0, "distal": 101.0, "from_bar": 10}]
    png = FB.chart_png(fr, len(bars), "Daily")
    assert png and png[:4] == b"\x89PNG"


def test_gap_outside_price_span_not_drawn():
    bars = _daily()
    far = [{"kind": "up", "low": 10.0, "high": 11.0, "at": bars[0].start}]
    assert EC.drawing(list(bars), [], None, True, gaps=far).gaps == []


def test_gutter_labels_keep_price_order():
    # crowded lines: the input order is not the price order (levels first, then areas, then S/R in render)
    want = [(500.0, 100, 70), (505.0, 100, 70), (495.0, 100, 70), (510.0, 100, 70), (900.0, 100, 70), (1290.0, 100, 70)]
    boxes = EC.gutter_boxes(want, 800, 112, 1296)
    assert all(b is not None for b in boxes)
    by_line = [boxes[k] for k in sorted(range(len(want)), key=lambda k: want[k][0])]
    ys = [b.y for b in by_line]
    assert ys == sorted(ys)
    assert all(a.y + a.h <= b.y for a, b in zip(by_line, by_line[1:], strict=False))   # never overlapping
    assert boxes[4].y + 35 == 900.0                                                  # a free label stays on its line
    assert boxes[5].y + boxes[5].h <= 1296                                           # pushed back up inside the plot


def test_gutter_label_left_out_only_when_no_room():
    want = [(150.0, 100, 600), (160.0, 100, 600), (170.0, 100, 600)]
    boxes = EC.gutter_boxes(want, 800, 100, 1300)
    assert boxes[0] is None and boxes[1] is not None and boxes[2] is not None
