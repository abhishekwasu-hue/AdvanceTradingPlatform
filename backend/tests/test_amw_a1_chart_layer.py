"""AMW-BOT B3 / B4: GET /api/charts/layers/amw-a1 - the AMW A1 drawing of a chart, read-only.

* Flag `amw_a1_bot` off (or not stored while unregistered): an empty answer with a plain reason; the engine is never read.
* Engine absent: empty, plain reason. A timeframe the engine does not read: empty, plain reason.
* Only the drawables of the chart's timeframe, as plain JSON; a label with trade-call words is left out (the shape stays).
* One engine read per (user, symbol, timeframe, last closed bar); a newer closed bar reads again.
* rsi_period comes from the organisation's AMW A1 settings, None when not set (never assumed).
* The request is built for the asking user (his own bars): the build sees his user.
A synthetic provider double only - public CI never needs atp-private. Nothing here places, blocks or changes an order.
"""
import dataclasses
import json
from datetime import UTC, datetime, timedelta

import pytest

from app.amw_a1 import chart as AC
from app.amw_a1 import loader
from app.core import rate_limit
from app.db.models import PlatformControlRecord, User
from app.engine_provider import contract as c
from app.signals.language import is_clean
from tests.test_auth_api import _session_factory, client  # noqa: F401 - the app client
from tests.test_m72_pr1a_safety import _org
from tests.test_m72_pr1c_planner import _flag, _run

T0 = datetime(2026, 11, 2, 4, 0, tzinfo=UTC)
T1 = T0 + timedelta(minutes=5)
T2 = T0 + timedelta(minutes=10)


def _pts(*pairs):
    return tuple(c.DrawPoint(at=t, price=p) for t, p in pairs)


DRAWN = (
    c.Drawable(concept="wave", kind="polyline", timeframe="5m", points=_pts((T0, 100.0), (T1, 110.0), (T2, 104.0)), label="3?", light_from=1),
    c.Drawable(concept="zone_demand", kind="box", timeframe="5m", points=_pts((T0, 98.0), (T2, 99.5))),
    c.Drawable(concept="trade_target", kind="level", timeframe="5m", points=_pts((T1, 120.0), (T2, 120.0)), label="Target 1"),
    c.Drawable(concept="divergence", kind="line", timeframe="5m", points=_pts((T0, 100.0), (T2, 96.0)), style="dashed"),
    c.Drawable(concept="wave", kind="polyline", timeframe="1h", points=_pts((T0, 90.0), (T2, 130.0)), label="C"),
)


class FakeEngine:
    name = "test-double"
    version = "0.0.0-secret"
    interface = 1
    timeframes = ("1h", "15m", "5m")

    def __init__(self):
        self.requests = []

    def read(self, request):
        self.requests.append(request)
        return c.EngineResult(interface=1, version=self.version, drawables=DRAWN)


class Req:
    def __init__(self, as_of):
        self.as_of = as_of


@pytest.fixture
def org(monkeypatch):
    AC.cache_clear()
    rate_limit.reset("chart_amw_a1_layer")
    fake = FakeEngine()
    loader.set_for_tests(fake)
    seen = {"users": [], "as_of": T2}

    async def fake_build(session, user, cfg, watch, timeframes, tf, now):
        seen["users"].append((user.id, watch.key, tuple(timeframes), tf))
        return Req(seen["as_of"]), ()
    monkeypatch.setattr(AC, "build", fake_build)
    tenant_id, a, b = _org(f"amwb3-{datetime.now().timestamp()}")
    from app.platform import phase0_lock

    async def owner_is(_session):
        return owner["id"]
    owner = {"id": tenant_id}                                     # this organisation is the owner's unless a test says not
    monkeypatch.setattr(phase0_lock, "owner_tenant_id", owner_is)
    seen["owner"] = owner
    yield fake, seen, tenant_id, a, b
    loader.reset_for_tests()
    AC.cache_clear()
    _run(_flag(AC.FLAG, False))


def _layer(user_id, tf="5m", symbol="NIFTY"):
    async def go():
        async with _session_factory() as session:
            user = await session.get(User, user_id)
            return await AC.layer(session, user, symbol, "NSE", tf)
    return _run(go())


def _settings(tenant_id, user_id, engine_settings):
    async def go():
        async with _session_factory() as session:
            row = await session.get(PlatformControlRecord, AC.SETTINGS_KEY)
            if row is None:
                row = PlatformControlRecord(key=AC.SETTINGS_KEY)
                session.add(row)
            row.value_json = json.dumps({"tenants": {str(tenant_id): {"user_id": user_id, "symbols": [], "engine_settings": engine_settings}}})
            await session.commit()
    _run(go())


def test_flag_off_or_not_stored_is_empty_and_reads_nothing(org):
    fake, seen, tenant_id, a, _ = org
    _run(_flag(AC.FLAG, False))
    out = _layer(a)
    assert out["on"] is False and out["drawables"] == [] and out["reason"] == AC.OFF
    assert not fake.requests and not seen["users"]


def test_not_stored_is_on_for_the_owners_organisation_by_default(org):
    # owner 2 Dec: "default active on paper mode, default on" - the registered flag with no stored entry is ON
    from app.platform import controls
    _, _, _, a, _ = org
    assert AC.FLAG in controls.DEFAULT_ON_FLAGS and AC.USERS_FLAG not in controls.DEFAULT_ON_FLAGS
    _run(_flag(AC.FLAG, True))                                    # the default value (the test database is shared)
    assert _layer(a)["on"] is True


def test_a_user_organisation_needs_the_users_flag_and_the_bot_not_switched_off(org):
    fake, seen, tenant_id, a, _ = org
    _run(_flag(AC.FLAG, False, [tenant_id]))
    seen["owner"]["id"] = tenant_id + 10_000                     # not the owner's organisation
    assert _layer(a)["on"] is False and not fake.requests
    _run(_flag(AC.USERS_FLAG, False, [tenant_id]))
    assert _layer(a)["on"] is True
    seen["owner"]["id"] = tenant_id
    _settings(tenant_id, None, {})
    _run(_bot_off(tenant_id))
    AC.cache_clear()
    assert _layer(a)["on"] is False


async def _bot_off(tenant_id):
    async with _session_factory() as session:
        row = await session.get(PlatformControlRecord, AC.SETTINGS_KEY)
        value = json.loads(row.value_json)
        value["tenants"][str(tenant_id)]["bot"] = {"on": False}
        row.value_json = json.dumps(value)
        await session.commit()


def test_engine_absent_is_empty_with_a_plain_reason(org):
    _, _, tenant_id, a, _ = org
    _run(_flag(AC.FLAG, False, [tenant_id]))
    loader.set_for_tests(None)
    out = _layer(a)
    assert out["on"] is False and out["reason"] == AC.ABSENT and out["drawables"] == []


def test_only_the_charts_timeframe_as_plain_json_with_clean_labels(org):
    fake, seen, tenant_id, a, _ = org
    _run(_flag(AC.FLAG, False, [tenant_id]))
    out = _layer(a)
    assert out["on"] is True and out["reason"] is None and out["timeframe"] == "5m" and out["as_of"] == "2026-11-02T04:10:00Z"
    assert [d["timeframe"] for d in out["drawables"]] == ["5m"] * 4
    wave = out["drawables"][0]
    assert wave == {"concept": "wave", "kind": "polyline", "timeframe": "5m", "style": "solid", "light_from": 1, "label": "3?",
                    "points": [{"at": "2026-11-02T04:00:00Z", "price": 100.0}, {"at": "2026-11-02T04:05:00Z", "price": 110.0},
                               {"at": "2026-11-02T04:10:00Z", "price": 104.0}]}
    target = next(d for d in out["drawables"] if d["concept"] == "trade_target")
    assert target["label"] is None and len(target["points"]) == 2               # "Target 1" fails the word check; the line stays
    assert all(is_clean(d["label"]) for d in out["drawables"] if d["label"])
    text = json.dumps(out)
    assert "0.0.0-secret" not in text and "test-double" not in text
    assert seen["users"][0] == (a, "NSE_INDEX:NIFTY50", ("1h", "15m", "5m"), "5m")   # his own read, the engine's timeframes


def test_one_read_per_closed_bar_and_a_new_bar_reads_again(org):
    fake, seen, tenant_id, a, b = org
    _run(_flag(AC.FLAG, False, [tenant_id]))
    first, second = _layer(a), _layer(a)
    assert first == second and len(fake.requests) == 1
    _layer(b)
    assert len(fake.requests) == 2                                               # another user: his own read
    seen["as_of"] = T2 + timedelta(minutes=5)
    assert _layer(a)["as_of"] == "2026-11-02T04:15:00Z" and len(fake.requests) == 3


def test_a_timeframe_the_engine_does_not_read(org):
    fake, _, tenant_id, a, _ = org
    _run(_flag(AC.FLAG, False, [tenant_id]))
    out = _layer(a, tf="1d")
    assert out["on"] is True and out["drawables"] == [] and not fake.requests
    assert out["timeframes"] == ["1h", "15m", "5m"]
    assert out["reason"] == "AMW A1 counts on 1 hour, 15 min and 5 min"              # owner 5 Dec: its timeframes, not a refusal
    assert "not" not in out["reason"].lower() and "cannot" not in out["reason"].lower()


def test_rsi_period_from_his_settings_never_assumed(org):
    _, _, tenant_id, a, _ = org
    _run(_flag(AC.FLAG, False, [tenant_id]))
    assert _layer(a)["rsi_period"] is None                                       # nothing stored: not set
    AC.cache_clear()
    _settings(tenant_id, a, {"rsi_period": 9})
    assert _layer(a)["rsi_period"] == 9
    AC.cache_clear()
    _settings(tenant_id, a, {"rsi_period": "14"})
    assert _layer(a)["rsi_period"] is None                                       # not a whole number: not set


def test_data_problems_and_a_failing_read_are_empty(org, monkeypatch):
    fake, _, tenant_id, a, _ = org
    _run(_flag(AC.FLAG, False, [tenant_id]))
    monkeypatch.setattr(fake, "read", lambda r: c.EngineResult(interface=1, version="x", data_problems=("missing_bars:5m",)))
    assert _layer(a)["reason"] == f"{AC.NEEDS}: missing bars 5 min."           # a needed frame with no bars at all: said in words

    def boom(r):
        raise RuntimeError("x")
    monkeypatch.setattr(fake, "read", boom)
    out = _layer(a)
    assert out["reason"] == AC.NOT_NOW and out["drawables"] == []


def test_the_route_needs_a_user_and_a_known_timeframe(org):
    from tests.test_phase_l_ai import _owner
    _, seen, tenant_id, _, _ = org
    assert client.get("/api/charts/layers/amw-a1", params={"symbol": "NIFTY"}).status_code == 401
    headers, me = _owner(f"amwb3-route-{datetime.now().timestamp()}@example.com")
    seen["owner"]["id"] = me["tenant_id"]
    assert client.get("/api/charts/layers/amw-a1", params={"symbol": "NIFTY", "timeframe": "7m"}, headers=headers).status_code == 422
    _run(_flag(AC.FLAG, False, [me["tenant_id"]]))
    r = client.get("/api/charts/layers/amw-a1", params={"symbol": "NIFTY", "timeframe": "5m"}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["on"] is True and r.json()["schema"] == AC.SCHEMA and len(r.json()["drawables"]) == 4


def test_reasons_are_plain_words():
    for reason in (AC.OFF, AC.ABSENT, AC.NO_BARS, AC.NOT_NOW, AC.counts_on(("1h", "15m", "5m")), AC.counts_on(("1d",)), AC.counts_on(())):
        assert is_clean(reason) and "engine" not in reason.lower() and len(reason) < 60
    assert AC.counts_on(("1d",)) == "AMW A1 counts on Daily"


def test_the_real_build_with_no_stored_bars_reads_nothing(org, monkeypatch):
    """The build path itself (the signal engine's chart-read path) without any stored bars: no complete request, so the
    engine is never read and the answer says it waits for closed bars."""
    fake, _, tenant_id, a, _ = org
    _run(_flag(AC.FLAG, False, [tenant_id]))
    monkeypatch.undo()                                                           # the fixture's build double goes: the real path
    from app.platform import phase0_lock

    async def owner_is(_session):
        return tenant_id
    monkeypatch.setattr(phase0_lock, "owner_tenant_id", owner_is)               # still the owner's organisation
    out = _layer(a)
    assert out["on"] is True and out["drawables"] == [] and (out["reason"].startswith(AC.NEEDS) or out["reason"] in (AC.NO_BARS, AC.NOT_NOW)) and not fake.requests


def test_the_missing_data_is_named_not_waiting(org, monkeypatch):
    """Owner 4 Dec ("market is closed, bars close every 5 / 15 minutes, yet it says waiting for closed bars"): gaps are
    said in plain words - which timeframe and what is missing - never as "waiting". Owner 5 Dec ("not counting because
    bars are missing is wrong"): the count is still read and drawn; the gaps are a note beside it, not a block."""
    from app.engine_provider import frames as F
    fake, _, tenant_id, a, _ = org
    _run(_flag(AC.FLAG, False, [tenant_id]))
    gaps = (F.DataGap("NIFTY", "5m", F.MISSING_FUTURES_VOLUME, 40), F.DataGap("NIFTY", "1h", F.MISSING_BARS, 3),
            F.DataGap("NIFTY", "1d", F.MISSING_SOURCE, 0))

    async def gappy(session, user, cfg, watch, timeframes, tf, now):
        return Req(T2), gaps
    monkeypatch.setattr(AC, "build", gappy)
    out = _layer(a)
    assert out["note"] == ("Some bars are missing: 5 min: futures volume missing on 40 bars; "
                           "1 hour: 3 bars missing (and 1 more).")
    assert out["reason"] is None and len(out["drawables"]) == 4 and fake.requests      # drawn with the bars that are there
    assert out["as_of"] is not None and is_clean(out["note"]) and "engine" not in out["note"].lower()

    async def nothing(session, user, cfg, watch, timeframes, tf, now):
        return None, gaps
    monkeypatch.setattr(AC, "build", nothing)
    AC.cache_clear()
    out = _layer(a)
    assert out["reason"].startswith(f"{AC.NEEDS}: 5 min") and out["drawables"] == []      # no bar at all to read

    async def none_closed(session, user, cfg, watch, timeframes, tf, now):
        return None, ()
    monkeypatch.setattr(AC, "build", none_closed)
    AC.cache_clear()
    assert _layer(a)["reason"] == AC.NO_BARS                                      # only when no bar has closed at all


def test_gaps_never_show_the_stored_series_key(org, monkeypatch):
    """Owner 5 Dec screenshot: the note read "NSE_INDEX:NIFTY50 15m: ..." - a stored key, developer text. The chart is of
    one symbol, so a gap names only its timeframe in words."""
    from app.engine_provider import frames as F
    fake, _, tenant_id, a, _ = org
    _run(_flag(AC.FLAG, False, [tenant_id]))
    gaps = (F.DataGap("NSE_INDEX:NIFTY50", "15m", F.INCOMPLETE_BARS, 1, T1, T1),
            F.DataGap("NSE_INDEX:NIFTY50", "5m", F.MISSING_FUTURES_VOLUME, 600, T0, T2, "no futures bars were stored"))

    async def gappy(session, user, cfg, watch, timeframes, tf, now):
        return Req(T2), gaps
    monkeypatch.setattr(AC, "build", gappy)
    note = _layer(a, symbol="NSE_INDEX:NIFTY50")["note"]
    assert "NSE_INDEX" not in note and "NIFTY50" not in note
    assert note.startswith("Some bars are missing: 15 min: 1 bar built from incomplete 1-minute bars, at ")
    assert "; 5 min: futures volume missing on 600 bars, from " in note and is_clean(note)
    assert AC.problem_words("missing_15m") == "missing 15 min" and AC.problem_words("missing_bars:1h") == "missing bars 1 hour"


def test_drawn_on_names_where_the_drawing_is(org):
    """Owner 5 Dec screenshot: a 15 min chart said "Nothing drawn yet" while the read drew on 1 hour and 5 min. The answer
    names the timeframes it drew on, in the engine's order, so the chart can say where to look."""
    _, _, tenant_id, a, _ = org
    _run(_flag(AC.FLAG, False, [tenant_id]))
    out = _layer(a, tf="15m")
    assert out["reason"] is None and out["drawables"] == [] and out["drawn_on"] == ["1h", "5m"]
    AC.cache_clear()
    assert _layer(a)["drawn_on"] == ["1h", "5m"] and len(_layer(a)["drawables"]) == 4
    assert AC.answer(on=False, tf="5m", reason=AC.OFF)["drawn_on"] == []


def test_the_timeframes_route_names_them_without_a_read(org):
    from tests.test_phase_l_ai import _owner
    fake, seen, tenant_id, _, _ = org
    assert client.get("/api/charts/layers/amw-a1/timeframes").status_code == 401
    headers, me = _owner(f"amwtf-route-{datetime.now().timestamp()}@example.com")
    seen["owner"]["id"] = me["tenant_id"]
    _run(_flag(AC.FLAG, False, [me["tenant_id"]]))
    r = client.get("/api/charts/layers/amw-a1/timeframes", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == {"on": True, "timeframes": ["1h", "15m", "5m"], "text": "AMW A1 counts on 1 hour, 15 min and 5 min"}
    assert not fake.requests


# --- AMW P13: the engine's chart reading -------------------------------------------------------------------------------

READING_5M = c.ChartReading(
    timeframe="5m", status="AMBIGUOUS", trend="down", larger_pattern="zigzag", larger_direction="down", larger_timeframe="1h",
    wave_label="C", wave_state="forming", wave_pattern="zigzag", b_pct=84.0,
    labels=(c.CountLabel(T0, 110.0, "B", 0), c.CountLabel(T1, 104.0, "(i)", 1), c.CountLabel(T2, 106.0, "Target", 1)),
    invalidation=112.0, next_levels=(96.0, 95.5), deciding_level=108.0, alternate_pattern="flat", alternate_b_pct=96.0,
    reasons=("margin",), key_highs=(c.KeyPoint(T0, 110.0),), key_lows=(c.KeyPoint(T1, 100.0),),
    context_timeframe="1d", context_pattern="zigzag", context_leg="B", pending="sell below 104")
READING_1H = c.ChartReading(timeframe="1h", status="PRIMARY", trend="up", labels=(c.CountLabel(T0, 90.0, "A", 0),))


def _with_readings(fake, monkeypatch, readings, drawables=DRAWN, problems=()):
    monkeypatch.setattr(fake, "read", lambda r: c.EngineResult(interface=1, version="x", drawables=drawables,
                                                               chart_readings=readings, data_problems=problems))


def test_the_reading_of_the_charts_own_timeframe_only_as_plain_json(org, monkeypatch):
    fake, _, tenant_id, a, _ = org
    _run(_flag(AC.FLAG, False, [tenant_id]))
    _with_readings(fake, monkeypatch, (READING_1H, READING_5M))
    out = _layer(a)
    assert out["reading"] == {
        "status": "AMBIGUOUS", "trend": "down", "larger": {"pattern": "zigzag", "direction": "down", "timeframe": "1h"},
        "wave": {"label": "C", "state": "forming", "pattern": "zigzag", "b_pct": 84.0},
        "labels": [{"at": "2026-11-02T04:00:00Z", "price": 110.0, "label": "B", "degree": 0},
                   {"at": "2026-11-02T04:05:00Z", "price": 104.0, "label": "(i)", "degree": 1}],   # "Target" fails the check
        "invalidation": 112.0, "next": [96.0, 95.5], "deciding_level": 108.0, "alternate": {"pattern": "flat", "b_pct": 96.0},
        "reasons": ["margin"], "key_highs": [{"at": "2026-11-02T04:00:00Z", "price": 110.0}],
        "key_lows": [{"at": "2026-11-02T04:05:00Z", "price": 100.0}],
        "context": {"timeframe": "1d", "pattern": "zigzag", "leg": "B"},
        "pending": None, "next_note": None, "area": None, "unresolved": None,
        "count_invalidation": None, "move": None, "move_points": [], "review_note": None, "count_note": None,
        "sr_levels": [], "trend_lines": [], "trade_map": [],                          # "sell below 104" fails the word check
        "checklist": [], "plan_b": None, "tree_line": None, "grade": None, "zones": []}
    AC.cache_clear()
    assert _layer(a, tf="1h")["reading"]["labels"] == [{"at": "2026-11-02T04:00:00Z", "price": 90.0, "label": "A", "degree": 0}]
    AC.cache_clear()
    assert _layer(a, tf="15m")["reading"] is None                                # never another timeframe's reading


def test_no_reading_is_null_and_old_answers_keep_their_shape(org):
    _, _, tenant_id, a, _ = org
    _run(_flag(AC.FLAG, False, [tenant_id]))
    out = _layer(a)
    assert out["reading"] is None and len(out["drawables"]) == 4
    assert AC.answer(on=False, tf="5m", reason=AC.OFF)["reading"] is None


def test_drawn_on_counts_a_reading_with_labels(org, monkeypatch):
    fake, _, tenant_id, a, _ = org
    _run(_flag(AC.FLAG, False, [tenant_id]))
    empty_15m = c.ChartReading(timeframe="15m", status="NONE")
    _with_readings(fake, monkeypatch, (READING_5M, empty_15m), drawables=(DRAWN[-1],))
    out = _layer(a, tf="15m")
    assert out["drawn_on"] == ["1h", "5m"] and out["reading"]["status"] == "NONE" and out["reading"]["labels"] == []


class DailyEngine(FakeEngine):
    """The INTRADAY profile with the Daily as the higher-timeframe context (owner decision D2)."""
    timeframes = ("1h", "15m", "5m")

    def timeframes_for(self, settings):
        return ("1d", "1h", "15m", "5m")


def test_daily_in_the_timeframes_never_blocks_the_intraday_drawing(org, monkeypatch):
    fake, seen, tenant_id, a, _ = org
    _run(_flag(AC.FLAG, False, [tenant_id]))
    daily = DailyEngine()
    loader.set_for_tests(daily)
    out = _layer(a)
    assert out["timeframes"] == ["1d", "1h", "15m", "5m"] and seen["users"][-1][2] == ("1d", "1h", "15m", "5m")
    assert out["reason"] is None and len(out["drawables"]) == 4
    # the engine says the Daily has no bars: this chart still draws, the missing Daily is a note beside it
    AC.cache_clear()
    monkeypatch.setattr(daily, "read", lambda r: c.EngineResult(interface=1, version="x", drawables=DRAWN,
                                                                chart_readings=(READING_5M,), data_problems=("missing_bars:1d",)))
    out = _layer(a)
    assert out["reason"] is None and len(out["drawables"]) == 4 and out["reading"]["status"] == "AMBIGUOUS"
    assert out["note"] == f"{AC.NEEDS}: missing bars Daily." and is_clean(out["note"])
    AC.cache_clear()
    assert _layer(a, tf="1d")["reason"] == f"{AC.NEEDS}: missing bars Daily."    # the Daily chart itself: nothing to draw


def test_the_real_request_with_daily_and_no_daily_bars_still_reads():
    """frames.build_request with "1d" listed and no Daily bars at all (an index, futures volume on 5m only): the request is
    built from the signal timeframe's closed bars; the Daily's gap is listed, it never refuses the read."""
    from app.engine_provider import frames as F
    from tests.test_m66_en2_frames import D1, STARTS, at, cal, data, minute_rows
    cc = cal()
    contract = F.FuturesContract("TESTFUT", D1.replace(day=31), ())
    built = F.build_request(data(minute_rows(D1, to=(11, 0)), cc, futures=[contract]), ["1d", "1h", "15m", "5m"], "5m",
                            at(D1, 11, 0), STARTS, cc)
    assert built.request is not None and set(built.request.frames) == {"1d", "1h", "15m", "5m"}
    assert built.request.frames["1d"].bars == () and built.request.frames["5m"].bars
    assert any(g.timeframe == "1d" for g in built.gaps)


def test_the_reading_carries_its_trend_side_area_and_unverified_status():
    """Owner G0 round 3: the action area goes to the chart as {side, low, high}; an UNVERIFIED reading keeps its reasons."""
    r = c.ChartReading(timeframe="1d", status="UNVERIFIED", trend="down", reasons=("origin_not_visible", "leg_unchecked"),
                       area_side="supply", area_low=101.0, area_high=103.5)
    out = AC.reading_json(r)
    assert out["status"] == "UNVERIFIED"
    assert out["reasons"] == ["origin_not_visible", "leg_unchecked"]
    assert out["area"] == {"side": "supply", "low": 101.0, "high": 103.5}
    assert AC.reading_json(READING_1H)["area"] is None


def test_the_new_move_points_go_to_the_chart_whole_or_not_at_all():
    """Owner G0 round 6 fix 2: the new move's pivots reach the chart as plain labels; one failing the word check drops them all."""
    t = datetime(2026, 11, 2, 4, 0, tzinfo=UTC)
    pts = (c.CountLabel(at=t, price=101.0, label="1", degree=1), c.CountLabel(at=t, price=99.5, label="2", degree=1))
    r = c.ChartReading(timeframe="1h", status="PRIMARY", trend="up", move_direction="up", move_wave="3", move_points=pts)
    assert AC.reading_json(r)["move_points"] == [{"at": "2026-11-02T04:00:00Z", "price": 101.0, "label": "1"},
                                                 {"at": "2026-11-02T04:00:00Z", "price": 99.5, "label": "2"}]
    bad = dataclasses.replace(r, move_points=(pts[0], c.CountLabel(at=t, price=99.5, label="sell", degree=1)))
    assert AC.reading_json(bad)["move_points"] == []


def test_the_engine_review_line_goes_to_the_chart_when_it_passes_the_word_check():
    """AMW-SELFREVIEW: the reading's review line reaches the chart JSON; none when the engine gave none."""
    r = c.ChartReading(timeframe="1h", status="PRIMARY", trend="up", review_note="Review: PASS")
    assert AC.reading_json(r)["review_note"] == "Review: PASS"
    assert AC.reading_json(READING_1H)["review_note"] is None


def test_rev_draw_a_label_written_beside_another_reaches_the_chart():
    """REV-DRAW (owner 16 Dec): the self-review's "beside" (a degree-1 label written beside the degree-0 label on its bar)
    travels in the contract and the reading's JSON; a plain label carries no such key; an empty one is refused."""
    r = c.ChartReading(timeframe="15m", status="PRIMARY", trend="up",
                       labels=(c.CountLabel(T0, 90.0, "C?", 0), c.CountLabel(T0, 90.0, "(v)", 1, beside="C?")))
    labels = AC.reading_json(r)["labels"]
    assert labels[0] == {"at": labels[0]["at"], "price": 90.0, "label": "C?", "degree": 0}
    assert labels[1]["beside"] == "C?"
    with pytest.raises(c.ContractViolation):
        c.CountLabel(T0, 90.0, "(v)", 1, beside=" ")


def test_amw_map_kinds_levels_lines_and_trade_map_reach_the_chart():
    """AMW-MAP: the label kind, S/R levels, trend lines (two points, ISO like labels) and the trade map go to the chart
    JSON; a step text that fails the word check is left out (the step and its state stay)."""
    t = datetime(2026, 11, 2, 4, 0, tzinfo=UTC)
    r = c.ChartReading(
        timeframe="1h", status="PRIMARY", trend="up",
        labels=(c.CountLabel(t, 100.0, "a", 1, kind="inner"), c.CountLabel(t, 101.0, "3?", 0, kind="provisional"),
                c.CountLabel(t, 102.0, "C", 0)),
        sr_levels=(c.SRLevel("support", 95.5, 3),),
        trend_lines=(c.TrendLine("up", t, 90.0, t + timedelta(hours=2), 94.0, 2, False),),
        trade_map=(c.TradeStep("Trend", True, "Trend up on 1 hour"), c.TradeStep("Decision", None, "sell now")))
    out = json.loads(json.dumps(AC.reading_json(r)))
    assert [x.get("kind") for x in out["labels"]] == ["inner", "provisional", None]
    assert "kind" not in out["labels"][2]
    assert out["sr_levels"] == [{"kind": "support", "price": 95.5, "touches": 3, "note": None}]
    assert out["trend_lines"] == [{"kind": "up", "at1": "2026-11-02T04:00:00Z", "price1": 90.0, "at2": "2026-11-02T06:00:00Z",
                                   "price2": 94.0, "touches": 2, "valid": False}]
    assert out["trade_map"] == [{"step": "Trend", "ok": True, "text": "Trend up on 1 hour"},
                                {"step": "Decision", "ok": None, "text": None}]
    empty = AC.reading_json(READING_1H)
    assert (empty["sr_levels"], empty["trend_lines"], empty["trade_map"]) == ([], [], [])


def test_amw_check_checklist_plan_b_and_sr_note_reach_the_chart():
    """AMW-CHECK (CHK-Q1..Q3): the checklist (a text failing the word check keeps id and state, empty text), plan B on its
    own and the S/R level's note go to the chart JSON; an older reading gives an empty checklist and no plan B."""
    r = c.ChartReading(
        timeframe="1h", status="PRIMARY", trend="up", sr_levels=(c.SRLevel("resistance", 110.0, 2, note="was support"),),
        checklist=(c.ChecklistItem("C1", "pass", "Last closed bar read first"), c.ChecklistItem("C14", "fail", "sell here"),
                   c.ChecklistItem("C18", "na", "No book setup")),
        plan_b=c.PlanB("S6", "down", "WAIT", trigger=104.0, invalidation=112.0, projections=(98.0,),
                       missing=("weakening", "sell now")))
    out = json.loads(json.dumps(AC.reading_json(r)))
    assert out["sr_levels"][0]["note"] == "was support"
    assert out["checklist"] == [{"id": "C1", "state": "pass", "text": "Last closed bar read first"},
                                {"id": "C14", "state": "fail", "text": ""}, {"id": "C18", "state": "na", "text": "No book setup"}]
    assert out["plan_b"] == {"setup": "S6", "side": "down", "state": "WAIT", "trigger": 104.0, "invalidation": 112.0,
                             "projections": [98.0], "missing": ["weakening"]}
    empty = AC.reading_json(READING_1H)
    assert (empty["checklist"], empty["plan_b"]) == ([], None)
