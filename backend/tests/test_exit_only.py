"""Owner order EXIT-ONLY: the platform-made "Premium floor" / "Premium ceiling" and the whole-basket rule are gone.

A bought option placed from the F&O ticket / basket without a stop of the user's own used to store one tick as a "no
stop" stand-in (`fno_ticket.position_stop`); the position monitor read it as a premium floor and closed the leg - on a
basket hedge, the whole basket. It stores 0 ("no stop") now, so nothing fires for a leg the user gave no stop. A stop the
user set himself keeps working exactly as before (the data reset of open PAPER legs is the PREMIUM-FLOOR hotfix migration).
"""
import uuid
from datetime import UTC, date, datetime, time, timedelta

import pytest

from app.paper import fno_ticket
from app.risk_engine.risk_manager import RiskManager
from app.trading import position_monitor as pm
from app.trading.exit_logic import check_contract_exit
from tests.test_auth_api import _session_factory
from tests.test_fno2_basket import condor  # noqa: F401 - the fixture
from tests.test_hedge_short_first_linked import _leg, _rows, _run, _sweep
from tests.test_live_margin_recon_basket import _set
from tests.test_live_margin_recon_basket import _sweep as _basket_sweep
from tests.test_terminal_t1 import _trade, _who
from tests.test_tt8_basket_group import _basket, _trades

# --- position_stop: no stand-in --------------------------------------------------------------------------------------

def test_a_bought_position_without_his_stop_stores_no_stop():
    assert fno_ticket.position_stop("BUY", None, 0.05) == 0.0
    assert fno_ticket.position_stop("BUY", None, 5.0) == 0.0                 # whatever the contract's tick size
    assert fno_ticket.position_stop("SELL", None, 0.05) == 0.0
    assert fno_ticket.position_stop("BUY", 30.0, 0.05) == 30.0               # his own stop: as typed
    assert fno_ticket.position_stop("SELL", 120.0, 0.05) == 120.0


def test_a_bought_option_without_a_stop_still_sizes_against_the_whole_premium():
    from app.core.enums import SignalDirection, SignalGrade
    from app.core.models import RiskConfig, Signal
    from app.risk_engine.risk_manager import TradingDayState

    cfg = RiskConfig(capital=1_000_000.0, risk_per_trade_pct=1.0)            # ₹10,000 risk per trade
    signal = Signal(symbol="NIFTY 25450 PE", strategy_id="manual_fno", strategy_name="t", direction=SignalDirection.LONG,
                    timestamp=datetime.now(UTC), entry=50.0, stop_loss=fno_ticket.position_stop("BUY", None, 0.05), grade=SignalGrade.VALID)
    decision = RiskManager(cfg).validate_and_size(signal, TradingDayState())
    assert decision.approved and decision.quantity == pytest.approx(10_000 / 50.0)     # risk per unit = the premium
    assert fno_ticket.max_loss("BUY", 50.0, None, 75)["value"] == 50.0 * 75


# --- no platform floor: nothing closes for a leg he gave no stop -------------------------------------------------------

def test_a_manual_baskets_bought_hedge_without_his_stop_closes_nothing_at_any_premium(condor):  # noqa: F811 - the fixture
    t, _, legs = _basket(condor, "exit-only")
    sym = {k: v[2] for k, v in legs.items()}
    hedges = [tr for tr in _trades(t["tenant_id"]) if tr.leg_role == "LONG"]
    assert hedges and all(float(h.stop_loss) == 0.0 for h in hedges)           # no stand-in stored
    for premium in (0.05, 0.0):
        _basket_sweep(t["tenant_id"], {sym["long_put"]: premium, sym["long_call"]: premium,
                                       sym["short_put"]: 80.0, sym["short_call"]: 80.0})
        assert all(tr.exit_time is None for tr in _trades(t["tenant_id"]))     # no leg, no basket


def test_a_separate_order_hedge_without_his_stop_closes_nothing():
    who = _who("xo-sep")
    short, s_sym = _leg(who, 83500, "CE", "SHORT", stop=0.0, price=60.0)
    hedge, h_sym = _leg(who, 83800, "CE", "LONG", stop=0.0, price=12.0)
    _sweep(who["tenant_id"], {s_sym: 30.0, h_sym: 0.05})
    rows = _rows(who["tenant_id"])
    assert rows[short].exit_time is None and rows[hedge].exit_time is None


def test_his_own_typed_stop_on_a_bought_option_closes_that_leg_only_as_a_stop_loss():
    who = _who("xo-own")
    short, s_sym = _leg(who, 83500, "CE", "SHORT", stop=0.0, price=60.0)
    hedge, h_sym = _leg(who, 83800, "CE", "LONG", stop=8.0, price=12.0)      # his own stop, typed on the ticket
    _sweep(who["tenant_id"], {s_sym: 30.0, h_sym: 7.5})
    rows = _rows(who["tenant_id"])
    assert rows[hedge].exit_time is not None and rows[hedge].exit_reason == "Stop Loss" and float(rows[hedge].exit_price) == 7.5
    assert rows[short].exit_time is None                                     # never the whole basket


def test_a_basket_legs_typed_stop_closes_that_leg_only(condor):  # noqa: F811 - the fixture
    t, _, legs = _basket(condor, "exit-only-own")
    sym = {k: v[2] for k, v in legs.items()}
    _set(t["tenant_id"], sym["long_put"], stop_loss=30.0)                  # his own stop on one hedge
    _basket_sweep(t["tenant_id"], {sym["long_put"]: 25.0, sym["long_call"]: 40.0, sym["short_put"]: 80.0, sym["short_call"]: 80.0})
    rows = {tr.symbol: tr for tr in _trades(t["tenant_id"])}
    assert rows[sym["long_put"]].exit_time is not None and rows[sym["long_put"]].exit_reason == "Stop Loss"
    assert all(rows[sym[k]].exit_time is None for k in ("long_call", "short_put", "short_call"))


class _T:
    instrument_kind, underlying_direction, underlying_stop_loss = "OPTION", None, None
    underlying_target1 = underlying_target2 = None

    def __init__(self, direction, stop, premium_stop_pct=None):
        self.direction, self.stop_loss, self.premium_stop_pct = direction, stop, premium_stop_pct


def test_no_premium_floor_or_ceiling_only_his_typed_stop():
    assert check_contract_exit(_T("LONG", 0.0), 0.05, None) is None          # no stop: nothing at any premium
    assert check_contract_exit(_T("LONG", 0.05), 0.05, None) is None         # the old one-tick stand-in: not his stop
    assert check_contract_exit(_T("SHORT", 0.0), 500.0, None) is None
    assert check_contract_exit(_T("LONG", 30.0, 25.0), 10.0, None) is None   # a floor from a "premium stop %" setting: gone
    assert check_contract_exit(_T("SHORT", 120.0, 50.0), 200.0, None) is None   # a ceiling from it: gone
    assert check_contract_exit(_T("LONG", 30.0), 29.0, None) == ("Stop Loss", 29.0)      # his typed stop
    assert check_contract_exit(_T("SHORT", 120.0), 121.0, None) == ("Stop Loss", 121.0)
    assert check_contract_exit(_T("LONG", 30.0), 31.0, None) is None
    assert not pm.has_own_stop(_T("LONG", 0.0)) and not pm.has_own_stop(_T("LONG", 30.0, 25.0)) and pm.has_own_stop(_T("SHORT", 120.0))


# --- premium_stop_pct makes no leg stop; structure legs carry none -----------------------------------------------------

def test_a_premium_stop_pct_on_a_deployment_or_bot_makes_no_leg_stop():
    from app.core.enums import ExpiryRule, InstrumentKind, OptionPosition, OrderSide, SignalDirection, SignalGrade, StrikeRule
    from app.core.models import Signal
    from app.execution.contract_execution import build_order_plan
    from app.instruments.contracts import ContractRules, ResolvedContract, describe_rules
    from app.option_fit.order import single_rules
    from app.workers.amw_a1_bot import _premium_stop

    signal = Signal(symbol="NIFTY 50", strategy_id="s", strategy_name="s", direction=SignalDirection.LONG, timestamp=datetime.now(UTC),
                    entry=24500.0, stop_loss=24400.0, target1=24700.0, grade=SignalGrade.VALID)
    for position in (OptionPosition.BUY, OptionPosition.WRITE):
        contract = ResolvedContract(kind=InstrumentKind.OPTION, underlying="NIFTY", underlying_symbol="NIFTY 50", exchange="NFO",
                                    tradingsymbol="NIFTY X CE", instrument_key="NSE_FO|1", lot_size=75, tick_size=0.05,
                                    expiry=date.today() + timedelta(days=7), strike=24500.0, right="CE", position=position,
                                    entry_side=OrderSide.BUY if position == OptionPosition.BUY else OrderSide.SELL,
                                    trade_direction=SignalDirection.LONG if position == OptionPosition.BUY else SignalDirection.SHORT)
        rules = ContractRules(kind=InstrumentKind.OPTION, position=position, expiry_rule=ExpiryRule.NEAREST, strike_rule=StrikeRule.ATM,
                              premium_stop_pct=30.0)
        plan = build_order_plan(signal, contract, rules, 100.0)
        assert plan.order_signal.stop_loss == 0.0 and plan.meta["premium_stop_pct"] is None
        assert "premium stop 30" not in describe_rules(rules)
        assert single_rules(contract, max_lots=1, premium_stop_pct=30.0).premium_stop_pct is None
    assert _premium_stop({"premium_stop_pct": 30}) is None


def test_the_deployment_and_backtest_apis_accept_and_ignore_premium_stop_pct():
    from app.backtest.routes import OptionBacktestBody
    from app.deployments.routes import ContractRulesRequest
    assert ContractRulesRequest(instrument_kind="OPTION", premium_stop_pct=30).premium_stop_pct is None
    assert ContractRulesRequest(instrument_kind="OPTION", premium_stop_pct=400).premium_stop_pct is None   # never a 422 either
    assert OptionBacktestBody(premium_stop_pct=30).premium_stop_pct is None
    assert OptionBacktestBody(premium_stop_pct=30).to_config().premium_stop_pct is None


def test_a_structure_leg_never_carries_its_own_stop():
    from app.execution.multileg import leg_stop
    for role in ("SHORT", "LONG"):
        for debit in (False, True):
            assert leg_stop(100.0, role, debit=debit, stop_credit_pct=150.0) == 0.0
            assert leg_stop(100.0, role, debit=debit, stop_credit_pct=None) == 0.0


def test_the_interview_prefills_no_structure_target_or_stop():
    from app.ai import interview
    a = interview.InterviewAnswers(language="en", symbol="NIFTY", instrument="index", vehicle="option_sell", style="intraday",
                                   experience="learning", capital=300000, risk="moderate", goal="big_trends")
    contract, _, summary = interview.contract_plan(a, "BULLISH")
    assert "target_credit_pct" not in contract and "stop_credit_pct" not in contract and "150" not in summary


# --- expiry at the market close; LIVE sends nothing; his own kill switch still works ------------------------------------

def _structure(who, mode, expiry, *, deployment_id=None, underlying="NIFTY", strikes=(24500, 24300)):
    group = f"xo-{uuid.uuid4().hex[:8]}"
    ids = []
    for strike, d, role in ((strikes[0], "SHORT", "SHORT"), (strikes[1], "LONG", "LONG")):
        ids.append(_trade(who, mode=mode, symbol=f"{underlying} {strike} PE 04 DEC 31", strategy_id="deploy:xo", instrument_kind="OPTION",
                          exchange="NFO", expiry=expiry, direction=d, entry_price=100.0, quantity=75.0, stop_loss=0.0,
                          leg_role=role, leg_group_id=group, holding="SWING", deployment_id=deployment_id))
    return ids


def test_a_held_structure_is_never_closed_at_the_square_off_time_on_its_expiry_day(monkeypatch):
    from app.market_data.calendar import IST
    from app.trading import square_off
    who = _who("xo-expiry")
    expiry = date(2031, 12, 4)
    paper = _structure(who, "PAPER", expiry)
    live = _structure(who, "LIVE", expiry)
    called = []

    async def no_group(*a, **k):
        called.append(("group", a, k))
        return []

    async def no_single(*a, **k):
        called.append(("single", a, k))
        raise AssertionError("no close at expiry")
    monkeypatch.setattr(pm, "close_group", no_group)
    monkeypatch.setattr(pm, "close_position", no_single)

    async def lookup(symbol, exchange):
        return 1.0

    async def go(at):
        async with _session_factory() as session:
            return await square_off.square_off_due(session, who["tenant_id"], lookup, None, who["user_id"], families={"NSE"},
                                                   today=at.date(), settle_families={"NSE"}, now_ist=at)
    for at in (datetime.combine(expiry, time(15, 15), tzinfo=IST), datetime.combine(expiry, time(15, 29), tzinfo=IST)):
        assert _run(go(at)) == 0
    assert called == []                                                     # no order, PAPER or LIVE, by itself
    rows = _rows(who["tenant_id"])
    assert all(rows[i].exit_time is None for i in paper + live)


def test_at_the_close_paper_settles_at_the_settlement_value_and_live_is_left_to_the_exchange():
    from app.market_data.calendar import IST
    from app.paper import expiry_settlement
    who = _who("xo-settle")
    expiry = date(2031, 12, 4)
    paper = _structure(who, "PAPER", expiry)
    live = _structure(who, "LIVE", expiry)

    async def close_of(underlying, day):
        return 24400.0                                                      # the expiry-day close of the index

    async def settle(at):
        async with _session_factory() as session:
            return await expiry_settlement.settle_expired(session, at, tenant_id=who["tenant_id"], close_of=close_of)
    assert _run(settle(datetime.combine(expiry, time(15, 29), tzinfo=IST))).settled == []
    assert sorted(_run(settle(datetime.combine(expiry, time(15, 31), tzinfo=IST))).settled) == sorted(paper)
    rows = _rows(who["tenant_id"])
    short, wing = rows[paper[0]], rows[paper[1]]
    assert short.exit_reason == expiry_settlement.SETTLED_REASON and float(short.exit_price) == 100.0     # 24500 PE at 24400
    assert float(wing.exit_price) == 0.0                                                                   # 24300 PE: worthless
    assert all(rows[i].exit_time is None for i in live)                     # LIVE: the exchange settles it; no order of ours


def test_a_stock_option_structure_settles_at_the_close_like_an_index_one():
    from app.market_data.calendar import IST
    from app.paper import expiry_settlement
    from app.trading import square_off
    who = _who("xo-stock")
    expiry = date(2031, 12, 4)
    index = _structure(who, "PAPER", expiry)
    stock = _structure(who, "PAPER", expiry, underlying="RELIANCE", strikes=(2900, 2800))
    single = _trade(who, mode="PAPER", symbol="RELIANCE 3000 CE 04 DEC 31", instrument_kind="OPTION", exchange="NFO", expiry=expiry,
                    direction="LONG", entry_price=10.0, quantity=250.0, stop_loss=0.0, holding="SWING")

    async def close_of(underlying, day):
        return {"NIFTY": 24400.0, "RELIANCE": 2850.0}[underlying]

    async def lookup(symbol, exchange):
        return 1.0

    async def before(at):
        async with _session_factory() as session:
            closed = await square_off.square_off_due(session, who["tenant_id"], lookup, None, who["user_id"], families={"NSE"},
                                                     today=at.date(), settle_families={"NSE"}, now_ist=at)
            report = await expiry_settlement.settle_expired(session, at, tenant_id=who["tenant_id"], close_of=close_of)
            return closed, report.settled

    async def settle(at):
        async with _session_factory() as session:
            return await expiry_settlement.settle_expired(session, at, tenant_id=who["tenant_id"], close_of=close_of)
    for at in (datetime.combine(expiry, time(15, 15), tzinfo=IST), datetime.combine(expiry, time(15, 29), tzinfo=IST)):
        assert _run(before(at)) == (0, [])                                  # nothing closed before the close
    report = _run(settle(datetime.combine(expiry, time(15, 31), tzinfo=IST)))
    assert sorted(report.settled) == sorted(index + stock)
    assert (single, "stock F&O settles by delivery") in report.waiting      # a single stock option: delivery, unchanged
    rows = _rows(who["tenant_id"])
    assert float(rows[stock[0]].exit_price) == 50.0 and float(rows[stock[1]].exit_price) == 0.0   # 2900 / 2800 PE at 2850
    assert all(rows[i].exit_reason == expiry_settlement.SETTLED_REASON for i in index + stock)
    assert all(rows[i].exit_time == expiry_settlement.expiry_close_at(expiry).replace(tzinfo=None) or
               rows[i].exit_time == expiry_settlement.expiry_close_at(expiry) for i in index + stock)   # booked at 15:30 IST
    assert rows[single].exit_time is None


def test_his_own_kill_switch_emergency_exit_still_closes_everything():
    from tests.test_auth_api import client
    who = _who("xo-kill")
    short, s_sym = _leg(who, 83500, "CE", "SHORT", stop=0.0, price=60.0)
    hedge, h_sym = _leg(who, 83800, "CE", "LONG", stop=0.0, price=12.0)
    body = client.post("/api/kill-switch/emergency-exit", headers=who["headers"],
                       json={"reason": "my own", "prices": {s_sym: 50.0, h_sym: 3.0}}).json()
    assert sorted(body["closed_trade_ids"]) == sorted([short, hedge])
    rows = _rows(who["tenant_id"])
    assert {rows[short].exit_reason, rows[hedge].exit_reason} == {"Emergency Exit"}
