"""SLIP-ZERO item 1 / 4 (owner, 14 Dec): the Positions page's closed positions - one card per position (structure, not
leg), with the stop the user set, the value it fired at, the realised NET P&L and the slippage split from the exit's own
record; an exit fired before the record existed shows what exists and None ("not recorded") for the rest."""
from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

from app.db.models import GroupExitRecord, TradeRecord
from app.execution import group_exits as gx
from app.trading import closed_positions as cp
from tests.test_auth_api import _session_factory, client
from tests.test_slip_zero import NOW, _fire_paper, _get, _org, _run
from tests.test_trading_worker import STRATEGY


def _closed(t, symbol, direction, entry, exit_, *, at, quantity=325, group=None, basket=None, stop=0.0, charges=10.0,
            kind="OPTION", mode="PAPER", reason="Exit now") -> int:
    sign = 1 if direction == "LONG" else -1

    async def go():
        async with _session_factory() as session:
            trade = TradeRecord(tenant_id=t["tenant_id"], user_id=t["user_id"], mode=mode, strategy_id=STRATEGY, symbol=symbol,
                                exchange="NFO", direction=direction, entry_price=entry, quantity=quantity, stop_loss=stop,
                                leg_role="SHORT" if direction == "SHORT" else "LONG", leg_group_id=group,
                                group_meta=json.dumps({"basket_group": basket}) if basket else None,
                                instrument_kind=kind, underlying_symbol="NIFTY", entry_time=at - timedelta(hours=1),
                                exit_time=at, exit_price=exit_, exit_reason=reason, charges=charges,
                                pnl=round(sign * (exit_ - entry) * quantity - charges, 2))
            session.add(trade)
            await session.commit()
            return trade.id
    return _run(go())


def _cards(t, period, now):
    async def go():
        async with _session_factory() as session:
            return await cp.closed_cards(session, t["tenant_id"], period, now=now)
    return _run(go())


def test_a_fired_combined_exit_is_one_card_with_its_stop_fire_net_and_a_split_that_adds_up(monkeypatch):
    t = _org()
    short, hedge, done = _fire_paper(monkeypatch, t, "SZC", depth={"SZCS": (114.9, 115.1), "SZCH": (45.9, 46.1)})
    answer = _cards(t, "today", NOW + timedelta(minutes=5))
    assert len(answer["cards"]) == 1                                           # one card per structure, not per leg
    card = answer["cards"][0]
    s, h = _get(TradeRecord, short), _get(TradeRecord, hedge)
    assert card["kind"] == "combined" and card["exit_reason"] == "Combined stop-loss"
    assert card["stop"]["measure"] == gx.MTM_INR and card["stop"]["set"] == 2500.0 and card["fired_value"] == -2700.0
    assert card["net_pnl"] == round(s.pnl + h.pnl, 2)
    split = card["slippage"]
    assert split["recorded"] is True and split["software"] == 0.0 and split["fill_label"] == "fill model"
    assert round(split["stop"] + split["market"] + split["software"] + split["fill"] - split["charges"], 2) == card["net_pnl"]
    assert split["slippage"] == round(card["gross"] - (-2500.0), 2)       # owner 24 Dec: charges are not slippage
    assert round(split["market"] + split["software"] + split["fill"], 2) == split["slippage"]
    assert [leg["trade_id"] for leg in card["legs"]] == [short, hedge]          # the sold leg first, as sent
    assert [leg["fill_source"] for leg in card["legs"]] == ["ASK", "BID"]
    assert card["times"]["crossed"] and card["times"]["fired"] and card["times"]["first_sent"] and card["times"]["last_filled"]


def test_an_exit_fired_before_the_record_shows_what_exists_and_nothing_made_up():
    t = _org()
    at = datetime(2026, 12, 14, 6, 34, 53, tzinfo=UTC)
    short = _closed(t, "NIFTY 25800 PE", "SHORT", 60.25, 76.90, at=at, charges=96.06, reason="Combined stop-loss")
    hedge = _closed(t, "NIFTY 25650 PE", "LONG", 25.35, 32.10, at=at, charges=70.95, reason="Combined stop-loss")

    async def go():
        async with _session_factory() as session:
            row = GroupExitRecord(tenant_id=t["tenant_id"], user_id=t["user_id"], client_ref=uuid.uuid4().hex, mode="PAPER",
                                  origin="SX", scope="GROUP", measure=gx.MTM_INR, sl_value=2500.0, check_mode=gx.TOUCH,
                                  status=gx.DONE, fired_kind=gx.SL, fired_at=at, fired_value=-3217.5,
                                  legs_json=json.dumps([{"trade_id": short, "role": "SHORT"}, {"trade_id": hedge, "role": "LONG"}]))
            session.add(row)
            await session.commit()
    _run(go())
    cards = _cards(t, "today", at + timedelta(hours=1))["cards"]
    assert len(cards) == 1
    card = cards[0]
    assert card["title"] == "Strategy exit" and card["stop"]["set"] == 2500.0 and card["fired_value"] == -3217.5
    assert card["net_pnl"] == -3384.51 and card["charges"] == 167.01            # the owner's 14 Dec exit, Step 0 numbers
    split = card["slippage"]
    # realised before charges - set stop: both stored (owner 24 Dec: the charges 167.01 are not slippage)
    assert split["recorded"] is False and split["slippage"] == round(-884.51 + 167.01, 2)
    assert split["market"] is None and split["software"] is None and split["fill"] is None     # never invented
    assert card["times"]["crossed"] is None and card["times"]["fired"] == at.isoformat()
    assert all(leg["fill_source"] is None for leg in card["legs"])


def test_structures_and_baskets_are_one_card_and_a_single_trade_its_own_with_no_stop_as_none():
    t = _org()
    at = datetime(2026, 12, 15, 5, 0, tzinfo=UTC)
    group = f"g-{uuid.uuid4().hex[:6]}"
    _closed(t, "A1", "SHORT", 100.0, 90.0, at=at, group=group)
    _closed(t, "A2", "LONG", 40.0, 35.0, at=at + timedelta(seconds=1), group=group)
    _closed(t, "B1", "SHORT", 50.0, 45.0, at=at, basket="bk1")
    _closed(t, "B2", "LONG", 20.0, 18.0, at=at, basket="bk1")
    one = _closed(t, "C1", "LONG", 30.0, 33.0, at=at, stop=0.0)
    two = _closed(t, "D1", "SHORT", 30.0, 25.0, at=at, stop=45.0)
    cards = _cards(t, "today", at + timedelta(hours=1))["cards"]
    kinds = sorted((c["kind"], len(c["legs"])) for c in cards)
    assert kinds == [("single", 1), ("single", 1), ("structure", 2), ("structure", 2)]
    by_trade = {c["legs"][0]["trade_id"]: c for c in cards if c["kind"] == "single"}
    assert by_trade[one]["stop"]["set"] is None                                # stop 0 = no stop, never "0.00"
    assert by_trade[two]["stop"]["set"] == 45.0 and by_trade[two]["stop"]["measure"] == "PREMIUM"
    assert all(c["slippage"]["recorded"] is False and c["fired_value"] is None for c in cards)


def test_the_period_filter_today_week_all():
    t = _org()
    now = datetime(2026, 12, 16, 8, 0, tzinfo=UTC)                            # a Wednesday (IST)
    _closed(t, "T", "LONG", 10.0, 11.0, at=now - timedelta(hours=1))           # today
    _closed(t, "W", "LONG", 10.0, 11.0, at=now - timedelta(days=2))            # Monday: this week
    _closed(t, "O", "LONG", 10.0, 11.0, at=now - timedelta(days=9))            # earlier
    names = {p: [c["legs"][0]["symbol"] for c in _cards(t, p, now)["cards"]] for p in cp.PERIODS}
    assert names == {"today": ["T"], "week": ["T", "W"], "all": ["T", "W", "O"]}
    assert cp.since("week", now).isoformat() == "2026-12-13T18:30:00+00:00"    # Monday 00:00 IST


def test_the_route_answers_the_callers_organisation_only_and_checks_the_period():
    t, other = _org(), _org()
    mine = _closed(t, "MINE", "LONG", 10.0, 12.0, at=datetime.now(UTC) - timedelta(minutes=5))
    _closed(other, "THEIRS", "LONG", 10.0, 12.0, at=datetime.now(UTC) - timedelta(minutes=5))
    answer = client.get("/api/positions/closed?period=all", headers=t["headers"])
    assert answer.status_code == 200
    ids = [leg["trade_id"] for c in answer.json()["cards"] for leg in c["legs"]]
    assert ids == [mine]
    assert client.get("/api/positions/closed?period=year", headers=t["headers"]).status_code == 422
    assert client.get("/api/positions/closed").status_code == 401


def test_the_card_shows_the_last_reading_before_the_stop_with_its_value(monkeypatch):
    """The reading before the stop was crossed (time + the value it measured) and the first one beyond it, as recorded."""
    t = _org()
    _, _, done = _fire_paper(monkeypatch, t, "SZN", depth={})
    slip = gx.slip_state(done)
    slip["before"] = {"at": (NOW - timedelta(seconds=1.1)).isoformat(), "value": -2480.0}

    async def go():
        async with _session_factory() as session:
            row = await session.get(GroupExitRecord, done.id)
            row.slip_json = json.dumps(slip)
            await session.commit()
    _run(go())
    card = _cards(t, "today", NOW + timedelta(minutes=5))["cards"][0]
    assert card["times"]["before"] == (NOW - timedelta(seconds=1.1)).isoformat()
    assert card["times"]["before_value"] == -2480.0 and card["times"]["crossed_value"] == -2700.0


def test_no_reading_before_recorded_shows_none_never_a_made_up_value(monkeypatch):
    t = _org()
    _fire_paper(monkeypatch, t, "SZO", depth={})
    card = _cards(t, "today", NOW + timedelta(minutes=5))["cards"][0]
    assert card["times"]["before"] is None and card["times"]["before_value"] is None
