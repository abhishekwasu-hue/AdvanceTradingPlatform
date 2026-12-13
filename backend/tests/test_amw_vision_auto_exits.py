"""Vision auto-trade, part 2 (owner order points 4-6): the exit on the plan void, [Pause bot], the day's summary line and
the track record with real results. PAPER only; the option_fit computation is the same fake as in test_amw_vision_auto."""
from __future__ import annotations

from datetime import date, timezone

import pytest
from sqlalchemy import select

from app.amw_vision import auto as A
from app.amw_vision import supply as D
from app.amw_vision.watcher import ist
from app.db.models import TradeRecord, User
from tests.test_amw_vision_auto import _fakes, _place, _run
from tests.test_amw_vision_live import _clean  # noqa: F401 - the vision store is wiped around each test
from tests.test_auth_api import _session_factory
from tests.test_contract_rules import _load_master
from tests.test_trading_worker import _tenant

pytestmark = pytest.mark.usefixtures("no_open_positions_from_earlier_tests")
DAY = date(2026, 9, 28)
AGAINST = {"q": {"plans": [{"type": "A", "side": "sell"}]}}
WITH = {"q": {"plans": [{"type": "A", "side": "buy"}]}}


def _legs(t):
    async def go():
        async with _session_factory() as s:
            return list(await s.scalars(select(TradeRecord).where(TradeRecord.tenant_id == t["tenant_id"])))
    return _run(go())


def _void(t, raw, why, new_plan=None):
    async def go():
        async with _session_factory() as s:
            user = await s.get(User, t["user_id"])
            return await A.exit_on_void(s, user, raw, why, new_plan=new_plan)
    return _run(go())


def test_voids_is_the_new_plans_side_against_the_trade():
    assert A.voids("LONG", AGAINST) and A.voids("SHORT", WITH)
    assert not A.voids("LONG", WITH) and not A.voids("SHORT", AGAINST)
    assert not A.voids("LONG", {"q": {"plans": []}}) and not A.voids(None, AGAINST) and not A.voids("LONG", None)


def test_premium_sl_and_target_are_the_owners_own_settings_default_off():
    a = A.parse_auto({})
    assert a.premium_stop_pct is None and a.premium_target_pct is None and a.exit_on_void is True
    b = A.parse_auto({"vision": {"auto": {"premium_stop_pct": 50, "premium_target_pct": "80", "exit_on_void": False}}})
    assert b.premium_stop_pct == 50.0 and b.premium_target_pct == 80.0 and b.exit_on_void is False
    assert A.parse_auto({"vision": {"auto": {"premium_stop_pct": -5}}}).premium_stop_pct is None


def test_plan_void_closes_the_open_paper_trade_and_the_track_record_gets_its_real_result(monkeypatch):
    _load_master()
    _fakes(monkeypatch)
    t = _tenant("vision-auto-void@example.com", with_credentials=False)
    assert _place(t)[0][0].startswith("ENTRY placed")
    assert _void(t, {}, "new FULL plan against the trade", new_plan=WITH) is None            # same side: stays open
    assert _void(t, {"vision": {"auto": {"exit_on_void": False}}}, "plan void broken") is None   # setting OFF: stays open
    assert all(x.exit_time is None for x in _legs(t))
    line = _void(t, {}, "plan void broken")
    assert line.startswith("EXIT vision trade (plan void broken): CLOSED"), line
    legs = _legs(t)
    assert len(legs) == 2 and all(x.exit_time is not None and x.pnl is not None for x in legs)
    assert _void(t, {}, "plan void broken") is None                                              # nothing open any more

    async def track():
        async with _session_factory() as s:
            n1 = await A.track_closed(s, t["tenant_id"])
            n2 = await A.track_closed(s, t["tenant_id"])                                         # idempotent
            await s.commit()
            mine = {f"auto:{A.base_group(x)}" for x in legs}                                  # this trade only: other modules share the DB
            items = [x for x in await D.track_items(s, A.READ) if x.get("key") in mine]
            return n1, n2, items, await A.day_summary(s, t["tenant_id"], ist(legs[0].entry_time.replace(tzinfo=legs[0].entry_time.tzinfo or timezone.utc)).date())
    n1, n2, items, summary = _run(track())
    pnl = round(sum(x.pnl for x in legs), 2)
    assert (n1, n2) == (1, 0) and len(items) == 1
    it = items[0]
    assert it["mode"] == "PAPER" and it["pnl"] == pnl == it["option_pnl"] and it["kind"] == "auto_trade"
    assert it["outcome"] == ("WIN" if pnl > 0 else "LOSS" if pnl < 0 else "FLAT")
    assert summary == f"Vision trades today (PAPER): 1 entered · closed P&L {pnl:+.2f} · 0 open"


def test_pause_engages_the_vision_kill_switch_and_the_next_entry_is_refused(monkeypatch):
    _load_master()
    _fakes(monkeypatch)
    t = _tenant("vision-auto-pause@example.com", with_credentials=False)

    async def go():
        async with _session_factory() as s:
            return await A.pause(s, await s.get(User, t["user_id"]))
    assert _run(go()).startswith("Vision bot paused: no new vision entries")
    (line,), trades, orders, _ = _place(t)
    assert line.startswith("REFUSED vision trade NIFTY 2026-10-01 (PAPER)") and "kill switch" in line.lower(), line
    assert trades == [] and all(o.status == "REJECTED" for o in orders), [(o.status, o.reject_reason) for o in orders]


def test_no_summary_without_a_vision_trade():
    t = _tenant("vision-auto-none@example.com", with_credentials=False)

    async def go():
        async with _session_factory() as s:
            return await A.day_summary(s, t["tenant_id"], DAY)
    assert _run(go()) is None


def test_the_live_loop_wires_the_exit_pause_and_summary():
    root = __import__("pathlib").Path(__file__).resolve().parents[1] / "app" / "amw_vision"
    live, inbound = (root / "live.py").read_text(), (root / "inbound.py").read_text()
    assert '"pause": "⏸ Pause bot"' in live and 'ln.startswith("ENTRY placed")' in live
    assert "await _void_exit(s, tid, break_line(ev)[:-1])" in live and 'new_plan=res["json"]' in live
    assert "A.track_closed" in live and "A.day_summary" in live
    assert 'kind == "pause"' in inbound and "A.pause(session" in inbound
