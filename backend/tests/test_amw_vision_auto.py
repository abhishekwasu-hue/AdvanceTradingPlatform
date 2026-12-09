"""VISION AUTO-TRADE (owner order, PAPER first): a CHECK TRADE_NOW places the plan's hedged net-credit structure by itself.
Owner rule: the vision bot has its OWN "Vision mode" (default PAPER), independent of the account LIVE switch - the proof
below turns the account LIVE switch ON and shows the TRADE_NOW still placed a PAPER order (nothing reached a broker).
Made-up numbers; the option_fit computation is a fake, the legs come from the master fixture."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.amw_vision import auto as A
from app.amw_vision import live_store as S
from app.core.enums import OptionStrategy, SignalDirection
from app.db.models import OrderRecord, TradeRecord, User
from app.instruments.spreads import resolve_structure
from app.option_fit import order as O
from app.option_fit import panel as PN
from app.option_fit.fit import ReadLevels
from tests.test_amw_vision_live import _clean  # noqa: F401 - the vision store is wiped around each test
from tests.test_auth_api import _session_factory
from tests.test_contract_execution import BIG
from tests.test_contract_rules import TODAY, _load_master
from tests.test_multileg import SPOT, _OptionBroker, _rules
from tests.test_trading_worker import _tenant

pytestmark = pytest.mark.usefixtures("no_open_positions_from_earlier_tests")
NOW = datetime(2026, 9, 28, 5, 0, tzinfo=UTC)          # the master fixture's day (10:30 IST)


def _run(coro):
    return asyncio.run(coro)


OPTION = {"structure": "Bull Put Spread", "legs": [{"action": "SELL", "type": "PE", "strike": 24400, "price": 60.0},
                                                   {"action": "BUY", "type": "PE", "strike": 24300, "price": 30.0}],
          "net_per_lot": 30.0}
ANSWER = {"decision": {"action": "TRADE_NOW", "plan_ref": "A"},
          "q": {"plans": [{"type": "A", "side": "buy", "option": OPTION, "options": {"SENSEX": OPTION}}]}}


# ------------------------------------------------------------------ settings and pure checks
def test_vision_mode_is_its_own_setting_default_paper():
    d = A.parse_auto({})
    assert (d.on, d.mode, d.live_needs_approved_plan, d.exit_on_void) == (True, "PAPER", True, True)
    assert A.parse_auto({"vision": {"auto": {"mode": "live"}}}).mode == "LIVE"
    assert A.parse_auto({"vision": {"auto": {"mode": "anything"}}}).mode == "PAPER"
    assert A.parse_auto({"vision": {"auto": {"on": False}}}).on is False
    # the account LIVE switch is not a vision setting: no stored account value changes the vision mode
    assert A.parse_auto({"live_trading": True, "mode": "LIVE", "vision": {}}).mode == "PAPER"


def test_live_needs_an_approved_plan_and_is_not_built_yet():
    live = A.AutoSettings(mode="LIVE")
    assert A.mode_refusal(A.AutoSettings(), "NOT_REVIEWED") is None
    assert "only an APPROVED plan" in A.mode_refusal(live, "NOT_REVIEWED")
    assert "not built yet" in A.mode_refusal(live, "APPROVED")


def test_only_hedged_net_credit_structures():
    assert A.credit_refusal(OPTION) is None
    assert "no option trade" in A.credit_refusal(None)
    assert "not a hedged net-credit" in A.credit_refusal({**OPTION, "structure": "Long Straddle"})
    debit = {**OPTION, "legs": [{**OPTION["legs"][0], "price": 20.0}, OPTION["legs"][1]]}
    assert A.credit_refusal(debit) == "the structure is not a net credit"


def test_cross_check_refuses_instead_of_falling_back():
    ok = {"method_ok": True, "calc_ok": True}
    assert A.cross_refusal(ok, {}) is None
    assert A.cross_refusal({"method_ok": False, "method_mismatch": "strikes differ"}, {}) == "method mismatch: strikes differ"
    assert A.cross_refusal({"method_ok": True, "calc_ok": False, "calc_mismatch": ["net per lot: vision 30 vs option_fit 12"]},
                           {}).startswith("calc mismatch on the live re-quote: net per lot")
    assert "event" in A.cross_refusal(ok, {"event_before_expiry": True})


def test_exits_are_the_plan_sl_and_t1_on_the_underlying():
    lv = ReadLevels(invalidation=24200.0, projection=24900.0)
    assert A.exits_of(lv, "up") == {"below": {"level": 24200.0, "why": "plan SL"}, "above": {"level": 24900.0, "why": "plan T1"}}
    assert A.exits_of(lv, None) is None


# ------------------------------------------------------------------ placement (PAPER), the owner's proof
def _fakes(monkeypatch, *, cross=None, live_switch_on=True):
    async def compute(session, tenant_id, symbol, now, answer=None):
        row = {"structure": "Bull Put Spread", "metrics": {"net_per_lot": 30.0, "max_loss_per_lot": 70.0}, "legs": []}
        return PN.Computed(symbol=symbol, result={"view": {"direction": "up"}, "structures": [row], "left_out": []},
                           cross=cross or {"method_ok": True, "calc_ok": True, "approve": "vision",
                                           "approve_structure": "Bull Put Spread"},
                           chain={}, stored_at=now, levels=ReadLevels(invalidation=24200.0, projection=24900.0))

    async def resolve(session, symbol, row, *, direction, today):
        return await resolve_structure(session, "NIFTY 50", _rules(), OptionStrategy.BULL_PUT_SPREAD, SignalDirection.LONG,
                                       spread_width=2, spot=SPOT, today=TODAY)

    async def big(tenant_id, session):
        return BIG

    async def allowed(session, tenant_id=None):
        return live_switch_on

    async def locked(session, tenant_id=None):
        return not live_switch_on
    monkeypatch.setattr(PN, "compute", compute)
    monkeypatch.setattr(O, "resolve", resolve)
    monkeypatch.setattr("app.execution.multileg.get_tenant_risk_config", big)
    monkeypatch.setattr("app.platform.live_switch.live_allowed", allowed)     # the ACCOUNT LIVE switch: ON
    monkeypatch.setattr("app.platform.phase0_lock.is_on", locked)


def _place(t, *, raw=None, plan_status=False, instruments=("NIFTY",), answer=ANSWER):
    async def go():
        async with _session_factory() as s:
            user = await s.get(User, t["user_id"])
            plan = await S.save_plan(s, obj=answer, mode="FULL", levels={}, ref_close=None, now=NOW)
            if plan_status:
                plan = {**plan, "approved": True}
            lines = await A.on_check(s, user, answer=answer, plan=plan, raw_settings=raw or {}, instruments=instruments,
                                     lots=1, now=NOW, quotes=_OptionBroker(), job_key="q:this")
            await s.commit()
            trades = list(await s.scalars(select(TradeRecord).where(TradeRecord.tenant_id == t["tenant_id"])))
            orders = list(await s.scalars(select(OrderRecord).where(OrderRecord.tenant_id == t["tenant_id"])))
            return lines, trades, orders
    return _run(go())


def test_proof_trade_now_with_the_account_live_switch_on_places_a_paper_order(monkeypatch):
    from app.platform import live_switch
    _load_master()
    _fakes(monkeypatch, live_switch_on=True)
    t = _tenant("vision-auto-proof@example.com", with_credentials=False)
    assert _run(live_switch.live_allowed(None, t["tenant_id"])) is True          # the account LIVE switch is ON
    lines, trades, orders = _place(t)
    (line,) = lines
    assert line.startswith("ENTRY placed NIFTY vision trade (PAPER): Bull Put Spread"), line
    assert len(trades) == 2 and {x.mode for x in trades} == {"PAPER"} and {x.strategy_id for x in trades} == {"amw_vision_nifty"}
    assert orders and {o.mode for o in orders} == {"PAPER"}                       # no LIVE order row at all
    # a second TRADE_NOW on the same instrument: one open vision position at a time
    again, trades2, _ = _place(t)
    assert again == ["REFUSED NIFTY vision trade (PAPER): a vision position is already open on NIFTY (one at a time)"]
    assert len(trades2) == 2


def test_vision_mode_live_places_nothing_even_with_the_account_switch_on(monkeypatch):
    _load_master()
    _fakes(monkeypatch, live_switch_on=True)
    t = _tenant("vision-auto-live@example.com", with_credentials=False)
    lines, trades, orders = _place(t, raw={"vision": {"auto": {"mode": "LIVE"}}})
    assert lines == ["REFUSED NIFTY vision trade (LIVE): Vision mode LIVE trades only an APPROVED plan - this plan is not approved"]
    assert trades == [] and orders == []


def test_a_mismatch_refuses_with_the_reason_and_nothing_is_placed(monkeypatch):
    _load_master()
    _fakes(monkeypatch, cross={"method_ok": True, "calc_ok": False, "calc_mismatch": ["net per lot: vision 30 vs option_fit 12"]})
    t = _tenant("vision-auto-mismatch@example.com", with_credentials=False)
    lines, trades, _ = _place(t)
    assert lines == ["REFUSED NIFTY vision trade (PAPER): calc mismatch on the live re-quote: net per lot: vision 30 vs option_fit 12"]
    assert trades == []


def test_no_trade_without_trade_now_or_with_auto_off(monkeypatch):
    _load_master()
    _fakes(monkeypatch)
    t = _tenant("vision-auto-wait@example.com", with_credentials=False)
    assert _place(t, answer={**ANSWER, "decision": {"action": "WAIT"}})[0] == []
    assert _place(t, raw={"vision": {"auto": {"on": False}}})[0] == []


def test_another_read_waiting_blocks_the_entry(monkeypatch):
    _load_master()
    _fakes(monkeypatch)
    t = _tenant("vision-auto-busy@example.com", with_credentials=False)

    async def queue():
        async with _session_factory() as s:
            await S.enqueue(s, "FULL", trigger="x", event=None, plan_id=None, now=NOW)
            await s.commit()
    _run(queue())
    lines, trades, _ = _place(t)
    assert lines == ["REFUSED NIFTY vision trade (PAPER): another vision read is waiting or running - no entry until it is done"]
    assert trades == []
