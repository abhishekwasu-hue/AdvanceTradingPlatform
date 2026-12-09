"""Vision auto-trade exit plan (owner AT-Q4): A "T1 half, rest T2" (default) / B "T2 full"; SL = the plan's stop (REZ SL)
else its invalidation; T1 / T2 = the plan's book projections; the SL and T2 are the group's chart exits, the T1 half and
the stop at cost are the one vision step. PAPER, on the master fixture and the same fakes as test_amw_vision_auto."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.amw_vision import auto as A
from app.db.models import TradeRecord
from app.execution import vision_exit_plan as X
from app.option_fit.fit import ReadLevels
from app.trading import position_monitor as PM
from tests.test_amw_vision_auto import ANSWER, OPTION, _fakes, _place, _run
from tests.test_amw_vision_live import _clean  # noqa: F401 - the vision store is wiped around each test
from tests.test_auth_api import _session_factory
from tests.test_contract_rules import _load_master
from tests.test_trading_worker import _tenant

pytestmark = pytest.mark.usefixtures("no_open_positions_from_earlier_tests")
PLAN = {"type": "A", "side": "buy", "option": OPTION, "options": {"SENSEX": OPTION}, "invalidation": 24200,
        "stop": {"price": 24250}, "projections": [{"price": 24900}, {"price": 25100}, {"price": 25400}]}
BOOK = {**ANSWER, "q": {"plans": [PLAN]}}


# ------------------------------------------------------------------ pure
def test_book_levels_take_the_plans_stop_then_its_invalidation_and_two_projections():
    assert A.book_levels(PLAN) == (24250.0, 24900.0, 25100.0)
    assert A.book_levels({**PLAN, "stop": None}) == (24200.0, 24900.0, 25100.0)
    assert A.book_levels({"projections": [24900]}) == (None, 24900.0, None)


def test_plan_a_and_b_on_the_chart_exits_and_the_step():
    chart, step = A.book_exits(PLAN, "up", A.T1_HALF)
    assert chart == {"below": {"level": 24250.0, "why": "plan SL"}, "above": {"level": 25100.0, "why": "plan T2"}}
    assert step == {"plan": A.T1_HALF, "t1": 24900.0, "side": "above", "t1_done": False, "cap_pct": 90.0}
    chart, step = A.book_exits(PLAN, "up", A.T2_FULL, cap_pct=85.0)
    assert chart["above"] == {"level": 25100.0, "why": "plan T2"}
    assert step == {"plan": A.T2_FULL, "t1": None, "side": "above", "t1_done": False, "cap_pct": 85.0}   # the cap only
    chart, step = A.book_exits({**PLAN, "projections": [24900]}, "up", A.T1_HALF)    # no T2: all at T1 (AT-Q8)
    assert chart["above"] == {"level": 24900.0, "why": "plan T1"} and step["plan"] == A.T2_FULL and step["t1"] is None
    chart, _ = A.book_exits(PLAN, "down", A.T1_HALF, k=3.3)                           # SENSEX by the LTP ratio
    assert chart["above"]["level"] == round(24250 * 3.3, 2) and chart["below"]["level"] == round(25100 * 3.3, 2)
    assert A._ratio(PLAN, ReadLevels(invalidation=24200 * 3.3)) == pytest.approx(3.3)
    assert A.parse_auto({}).profit_cap_pct == 90.0 and A.parse_auto({"vision": {"auto": {"profit_cap_pct": 0}}}).profit_cap_pct == 90.0
    assert A.parse_auto({}).exit_plan == A.T1_HALF and A.parse_auto({"vision": {"auto": {"exit_plan": "t2_full"}}}).exit_plan == A.T2_FULL


def test_the_step_action_and_the_smaller_half():
    assert [X.half_of(n) for n in (1, 2, 3, 5)] == [0, 1, 1, 2]
    short = SimpleNamespace(id=1, leg_role="SHORT", direction="SHORT", entry_price=60.0, quantity=75)
    long_ = SimpleNamespace(id=2, leg_role="LONG", direction="LONG", entry_price=30.0, quantity=75)
    meta, step = {"quantity": 75}, {"plan": "T1_HALF", "t1": 24900.0, "side": "above", "t1_done": False, "cap_pct": 90.0}
    assert X.action(step, meta, [short, long_], {1: 50, 2: 25}, 24899.0) is None
    assert X.action(step, meta, [short, long_], {1: 50, 2: 25}, 24900.0) == "T1"
    done = {**step, "t1_done": True}
    assert X.action(done, meta, [short, long_], {1: 50, 2: 25}, 25000.0) is None        # cost 25 < credit 30
    assert X.action(done, meta, [short, long_], {1: 55, 2: 25}, 24000.0) == "COST"      # back at the entry credit
    # the profit cap (credit 30): closing cost 3 = 10 % of it -> CAP, before T1 / cost, in plan A and plan B
    assert X.action(step, meta, [short, long_], {1: 4, 2: 1}, 24000.0) == "CAP"
    assert X.action(step, meta, [short, long_], {1: 4.1, 2: 1}, 24000.0) is None
    b = {"plan": "T2_FULL", "t1": None, "side": "above", "t1_done": False, "cap_pct": 90.0}
    assert X.action(b, meta, [short, long_], {1: 4, 2: 1}, 24000.0) == "CAP"
    assert X.action(b, meta, [short, long_], {1: 55, 2: 25}, 26000.0) is None            # plan B: no T1 / cost step


# ------------------------------------------------------------------ a PAPER cycle
def _group(t):
    async def go():
        async with _session_factory() as s:
            return list(await s.scalars(select(TradeRecord).where(TradeRecord.tenant_id == t["tenant_id"]).order_by(TradeRecord.id)))
    return _run(go())


def _monitor(t, underlying, leg_price):
    """One monitor pass over the open vision group: every leg at `leg_price(leg)`, the underlying at `underlying`."""
    async def go():
        async with _session_factory() as s:
            legs = list(await s.scalars(select(TradeRecord).where(TradeRecord.tenant_id == t["tenant_id"],
                                                                  TradeRecord.exit_time.is_(None)).order_by(TradeRecord.id)))
            legs = [g for g in legs if g.leg_group_id == legs[0].leg_group_id]

            async def lookup(symbol, exchange=None):
                if symbol == legs[0].underlying_symbol:
                    return underlying
                return leg_price(next(g for g in legs if g.symbol == symbol))
            out = await PM._monitor_group(s, legs, lookup, broker=None, user_id=None)
            await s.commit()
            return out
    return _run(go())


def test_plan_a_paper_cycle_t1_half_then_the_rest_at_cost(monkeypatch):
    _load_master()
    _fakes(monkeypatch)
    lines = []

    async def tell(s, tid, text, kinds=()):
        lines.append(text)
    monkeypatch.setattr("app.amw_vision.live._tell", tell)
    t = _tenant("vision-exit-a@example.com", with_credentials=False)
    (entry,), legs, _, _ = _place(t, answer=BOOK, lots=5)
    assert entry.startswith("ENTRY placed"), entry
    meta = json.loads(legs[0].group_meta)
    assert meta["chart_exits"]["below"]["level"] == 24250.0 and meta["chart_exits"]["above"]["level"] == 25100.0
    lots = meta["lots"]
    half, rest = lots // 2, lots - lots // 2                            # odd lots: the smaller half closes
    assert meta["vision_exit_plan"]["t1"] == 24900.0 and lots >= 2
    entry_px = {g.symbol: g.entry_price for g in legs}
    qty = {g.symbol: g.quantity for g in legs}
    # below T1: nothing
    assert _monitor(t, 24800.0, lambda g: entry_px[g.symbol]) == []
    # T1 reached: half the lots close; the rest keeps its legs and moves its stop to cost
    out = _monitor(t, 24910.0, lambda g: entry_px[g.symbol] * (0.7 if g.leg_role == "SHORT" else 0.8))
    assert len(out) == 2 and all(o.closed for o in out)
    rows = _group(t)
    closed = [r for r in rows if r.exit_time is not None]
    still = [r for r in rows if r.exit_time is None]
    assert {r.symbol: r.quantity for r in closed} == {s: q * half / lots for s, q in qty.items()}
    assert all(r.exit_reason.startswith(f"Vision T1 24900: {half} of {lots} lots closed") for r in closed)
    assert {r.symbol: r.quantity for r in still} == {s: q * rest / lots for s, q in qty.items()}
    m2 = json.loads(still[0].group_meta)
    assert m2["vision_exit_plan"]["t1_done"] is True and m2["lots"] == rest
    assert lines[-1].startswith("EXIT vision trade (Vision T1 24900") and "P&L +" in lines[-1]
    # price drifts but stays better than the entry credit: nothing; back at the entry credit: the rest closes at cost
    assert _monitor(t, 24800.0, lambda g: entry_px[g.symbol] * (0.8 if g.leg_role == "SHORT" else 0.9)) == []
    out = _monitor(t, 24700.0, lambda g: entry_px[g.symbol])
    assert len(out) == 2 and all(o.closed for o in out)
    assert all(r.exit_time is not None for r in _group(t))
    assert lines[-1].startswith("EXIT vision trade (Vision stop at cost")


def test_plan_b_paper_cycle_all_lots_at_t2_and_the_sl_always_applies(monkeypatch):
    _load_master()
    _fakes(monkeypatch)
    lines = []

    async def tell(s, tid, text, kinds=()):
        lines.append(text)
    monkeypatch.setattr("app.amw_vision.live._tell", tell)
    t = _tenant("vision-exit-b@example.com", with_credentials=False)
    (entry,), legs, _, _ = _place(t, answer=BOOK, lots=3, raw={"vision": {"auto": {"exit_plan": "T2_FULL"}}})
    assert entry.startswith("ENTRY placed")
    assert json.loads(legs[0].group_meta)["vision_exit_plan"]["plan"] == A.T2_FULL
    px = {g.symbol: g.entry_price for g in legs}
    assert _monitor(t, 24950.0, lambda g: px[g.symbol]) == []                         # T1 is no exit in plan B
    out = _monitor(t, 25120.0, lambda g: px[g.symbol] * (0.5 if g.leg_role == "SHORT" else 0.6))
    assert len(out) == 2 and all(o.closed for o in out) and "Vision plan T2 25100" in out[0].exit_reason
    assert lines[-1].startswith("EXIT vision trade (Vision plan T2 25100")
    # plan A: the SL closes everything before T1
    t2 = _tenant("vision-exit-sl@example.com", with_credentials=False)
    (entry,), legs, _, _ = _place(t2, answer=BOOK, lots=3)
    px = {g.symbol: g.entry_price for g in legs}
    out = _monitor(t2, 24240.0, lambda g: px[g.symbol] * 1.4)
    assert len(out) == 2 and all(o.closed for o in out) and "Vision plan SL 24250" in out[0].exit_reason


def test_profit_cap_closes_every_lot_in_plan_a_before_t1(monkeypatch):
    _load_master()
    _fakes(monkeypatch)
    lines = []

    async def tell(s, tid, text, kinds=()):
        lines.append(text)
    monkeypatch.setattr("app.amw_vision.live._tell", tell)
    t = _tenant("vision-exit-cap@example.com", with_credentials=False)
    (entry,), legs, _, _ = _place(t, answer=BOOK, lots=5)
    px = {g.symbol: g.entry_price for g in legs}
    credit = sum(px[g.symbol] * (1 if g.leg_role == "SHORT" else -1) for g in legs)
    assert credit > 0
    # the spread can be bought back for 9 % of the credit: all lots close, under T1 (24800 < 24900)
    short = next(g for g in legs if g.leg_role == "SHORT")
    out = _monitor(t, 24800.0, lambda g: (px[short.symbol] - credit * 0.91) if g.leg_role == "SHORT" else px[g.symbol])
    assert len(out) == 2 and all(o.closed for o in out)
    assert all(r.exit_time is not None for r in _group(t)) and "Vision profit cap: 90%" in out[0].exit_reason
    assert lines[-1].startswith("EXIT 90% credit captured, P&L +"), lines[-1]
