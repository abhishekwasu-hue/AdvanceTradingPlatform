"""VISION AUTO-TRADE (owner order, PAPER first, with the owner's answers): a CHECK TRADE_NOW places ONE hedged net-credit
trade on the expiry the code chose (NIFTY current / SENSEX current / NIFTY next weekly by the real expiry dates and the
cut-off), in the vision bot's OWN mode (default PAPER, independent of the account LIVE switch), not under approval-only
mode, refused on a credit slippage above his % (default 20), at most one open vision position in total.
The proof below turns the account LIVE switch ON and shows the TRADE_NOW still placed a PAPER order. Made-up numbers; the
option_fit computation is a fake, the legs come from the master fixture."""
from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, time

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
CHOICE = ("NIFTY", date(2026, 10, 1))


def _run(coro):
    return asyncio.run(coro)


OPTION = {"structure": "Bull Put Spread", "legs": [{"action": "SELL", "type": "PE", "strike": 24400, "price": 60.0},
                                                   {"action": "BUY", "type": "PE", "strike": 24300, "price": 30.0}],
          "net_per_lot": 30.0}
ANSWER = {"decision": {"action": "TRADE_NOW", "plan_ref": "A"},
          "q": {"plans": [{"type": "A", "side": "buy", "option": OPTION, "options": {"SENSEX": OPTION}}]}}


# ------------------------------------------------------------------ settings and pure checks
def test_vision_settings_defaults():
    d = A.parse_auto({})
    assert (d.on, d.mode, d.live_needs_approved_plan, d.exit_on_void, d.credit_slippage_pct, d.expiry_cutoff) == \
        (True, "PAPER", True, True, 20.0, time(14, 0))
    o = A.parse_auto({"vision": {"auto": {"mode": "live", "credit_slippage_pct": 15, "expiry_cutoff": "13:30"}}})
    assert (o.mode, o.credit_slippage_pct, o.expiry_cutoff) == ("LIVE", 15.0, time(13, 30))
    bad = A.parse_auto({"vision": {"auto": {"mode": "x", "credit_slippage_pct": -3, "expiry_cutoff": "late"}}})
    assert (bad.mode, bad.credit_slippage_pct, bad.expiry_cutoff) == ("PAPER", 20.0, time(14, 0))
    # the account LIVE switch is not a vision setting: no account value changes the vision mode
    assert A.parse_auto({"live_trading": True, "mode": "LIVE", "vision": {}}).mode == "PAPER"
    assert "not to the vision bot" in A.SETTINGS_TEXT and "only on a plan you APPROVED" in A.SETTINGS_TEXT


NIFTY = [date(2026, 12, 8), date(2026, 12, 15), date(2026, 12, 22)]       # Tuesdays (made-up)
SENSEX = [date(2026, 12, 10), date(2026, 12, 17)]                         # Thursdays (made-up)
CUT = time(14, 0)


@pytest.mark.parametrize("now, want", [
    (datetime(2026, 12, 7, 11, 0), ("NIFTY", date(2026, 12, 8))),         # before the NIFTY expiry day -> NIFTY current
    (datetime(2026, 12, 8, 13, 59), ("NIFTY", date(2026, 12, 8))),        # NIFTY expiry day before the cut-off (AT-Q5)
    (datetime(2026, 12, 8, 14, 0), ("SENSEX", date(2026, 12, 10))),       # NIFTY expiry day from the cut-off -> SENSEX
    (datetime(2026, 12, 9, 10, 0), ("SENSEX", date(2026, 12, 10))),       # after the NIFTY expiry -> SENSEX current
    (datetime(2026, 12, 10, 13, 0), ("SENSEX", date(2026, 12, 10))),      # SENSEX expiry day before the cut-off
    (datetime(2026, 12, 10, 14, 5), ("NIFTY", date(2026, 12, 15))),       # SENSEX expiry day after the cut-off -> NIFTY next
    (datetime(2026, 12, 11, 10, 0), ("NIFTY", date(2026, 12, 15))),       # after the SENSEX expiry -> NIFTY next
])
def test_the_expiry_choice(now, want):
    assert A.choose_expiry(now, NIFTY, SENSEX, CUT) == want


def test_a_holiday_shifted_expiry_moves_the_choice_with_the_real_date():
    shifted = [date(2026, 12, 7), *NIFTY[1:]]                             # the exchange moved the expiry a day earlier
    assert A.choose_expiry(datetime(2026, 12, 7, 15, 0), shifted, SENSEX, CUT) == ("SENSEX", date(2026, 12, 10))
    assert A.choose_expiry(datetime(2026, 12, 7, 15, 0), [], [], CUT) is None


def test_live_needs_an_approved_plan():
    live = A.AutoSettings(mode="LIVE")
    assert A.mode_refusal(A.AutoSettings(), "NOT_REVIEWED") is None
    assert "only an APPROVED plan" in A.mode_refusal(live, "NOT_REVIEWED")
    assert A.mode_refusal(live, "APPROVED") is None            # the LIVE part is built (tests/test_amw_vision_auto_live.py)
    assert A.mode_refusal(A.AutoSettings(mode="LIVE", live_needs_approved_plan=False), "NOT_REVIEWED") is None


def test_only_hedged_net_credit_structures():
    assert A.credit_refusal(OPTION) is None and A.vision_credit(OPTION) == 30.0
    assert "no option trade" in A.credit_refusal(None)
    assert "not a hedged net-credit" in A.credit_refusal({**OPTION, "structure": "Long Straddle"})
    debit = {"structure": "Bull Put Spread", "legs": [{**OPTION["legs"][0], "price": 20.0}, OPTION["legs"][1]]}
    assert A.credit_refusal(debit) == "the structure is not a net credit"


def test_the_checks_and_the_credit_slippage():
    ok = {"method_ok": True}
    kw = {"calc_lines": [], "vision": 30.0, "slippage_pct": 20.0}
    assert A.check_refusal(ok, {}, live=24.0, **kw) is None                       # 20 % below: still inside
    assert A.check_refusal(ok, {}, live=23.9, **kw).startswith("credit slippage: live net credit 23.9 is 20 % below")
    assert A.check_refusal(ok, {}, live=None, **kw) == "the live re-quote gave no net credit"
    assert A.check_refusal({"method_ok": False, "method_mismatch": "strikes differ"}, {}, live=30.0, **kw) == \
        "method mismatch: strikes differ"
    assert A.check_refusal(ok, {}, live=30.0, calc_lines=["max loss: 70 vs 75"], vision=30.0, slippage_pct=20.0) == \
        "calc mismatch in the vision answer: max loss: 70 vs 75"
    assert "event" in A.check_refusal(ok, {"event_before_expiry": True}, live=30.0, **kw)


def test_exits_are_the_plan_sl_and_t1_on_the_underlying():
    lv = ReadLevels(invalidation=24200.0, projection=24900.0)
    assert A.exits_of(lv, "up") == {"below": {"level": 24200.0, "why": "plan SL"}, "above": {"level": 24900.0, "why": "plan T1"}}
    assert A.exits_of(lv, None) is None


def test_entry_timing_from_the_pattern_bar_close():
    t = A.timing("2026-09-28T10:20:00+05:30", datetime(2026, 9, 28, 4, 57, tzinfo=UTC), datetime(2026, 9, 28, 4, 58, tzinfo=UTC))
    assert t == {"to_answer_s": 120.0, "to_fill_s": 180.0}                     # bar 10:20-10:25 IST, answer 10:27, fill 10:28
    assert S.entry_line([t, {"to_answer_s": 240.0, "to_fill_s": 300.0}]) == \
        "Entries 2: pattern bar close -> CHECK answer 3.0 min, -> fill 4.0 min"


# ------------------------------------------------------------------ placement (PAPER), the owner's proof
def _fakes(monkeypatch, *, live_credit=30.0, live_switch_on=True):
    seen = {}

    async def compute(session, tenant_id, symbol, now, answer=None, expiry=None):
        seen.update(symbol=symbol, expiry=expiry)
        row = {"structure": "Bull Put Spread", "metrics": {"net_per_lot": live_credit, "max_loss_per_lot": 70.0}, "legs": []}
        return PN.Computed(symbol=symbol, result={"view": {"direction": "up"}, "structures": [row], "left_out": []},
                           cross={"method_ok": True, "calc_ok": False, "option_fit": {"structure": "Bull Put Spread"}},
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
    return seen


def _place(t, *, raw=None, answer=ANSWER, choice=CHOICE, calc=None, lots=1):
    async def go():
        async with _session_factory() as s:
            user = await s.get(User, t["user_id"])
            plan = await S.save_plan(s, obj=answer, mode="FULL", levels={}, ref_close=None, now=NOW)
            lines = await A.on_check(s, user, answer=answer, plan=plan, raw_settings=raw or {}, choice=choice, lots=lots,
                                     now=NOW, calc=calc, quotes=_OptionBroker(), job_key="q:this",
                                     pattern={"bar": "2026-09-28T10:20:00+05:30"})
            await s.commit()
            trades = list(await s.scalars(select(TradeRecord).where(TradeRecord.tenant_id == t["tenant_id"])))
            orders = list(await s.scalars(select(OrderRecord).where(OrderRecord.tenant_id == t["tenant_id"])))
            return lines, trades, orders, await S.day(s, date(2026, 9, 28))
    return _run(go())


def test_proof_trade_now_with_the_account_live_switch_on_places_a_paper_order(monkeypatch):
    from app.platform import live_switch
    from tests.test_z3_approval_entries import _flag_for
    _load_master()
    seen = _fakes(monkeypatch, live_switch_on=True)
    t = _tenant("vision-auto-proof@example.com", with_credentials=False)
    _flag_for(t["tenant_id"])                                                     # his approval-only mode is ON too
    assert _run(live_switch.live_allowed(None, t["tenant_id"])) is True          # the account LIVE switch is ON
    lines, trades, orders, day = _place(t)
    (line,) = lines
    assert line.startswith("ENTRY placed vision trade NIFTY 2026-10-01 (PAPER): Bull Put Spread"), line
    assert len(trades) == 2 and {x.mode for x in trades} == {"PAPER"} and {x.strategy_id for x in trades} == {"amw_vision"}
    assert orders and {o.mode for o in orders} == {"PAPER"}                       # no LIVE order row at all
    assert seen == {"symbol": "NIFTY", "expiry": date(2026, 10, 1)}              # the chosen expiry's chain only
    assert len(day["entries"]) == 1 and set(day["entries"][0]) == {"to_answer_s", "to_fill_s"}
    # ONE open vision position in total: the next TRADE_NOW (even on SENSEX) is refused
    again, trades2, _, _ = _place(t, choice=("SENSEX", date(2026, 10, 1)))
    assert again == ["REFUSED vision trade SENSEX 2026-10-01 (PAPER): a vision position is already open (one at a time)"]
    assert len(trades2) == 2


def test_vision_mode_live_places_nothing_even_with_the_account_switch_on(monkeypatch):
    _load_master()
    _fakes(monkeypatch, live_switch_on=True)
    t = _tenant("vision-auto-live@example.com", with_credentials=False)
    lines, trades, orders, _ = _place(t, raw={"vision": {"auto": {"mode": "LIVE"}}})
    assert lines == ["REFUSED vision trade NIFTY 2026-10-01 (LIVE): Vision mode LIVE trades only an APPROVED plan - "
                     "this plan is not approved"]
    assert trades == [] and orders == []


def test_credit_slippage_and_a_calc_mismatch_refuse_with_the_reason(monkeypatch):
    _load_master()
    _fakes(monkeypatch, live_credit=20.0)
    t = _tenant("vision-auto-slip@example.com", with_credentials=False)
    lines, trades, _, _ = _place(t)
    assert lines == ["REFUSED vision trade NIFTY 2026-10-01 (PAPER): credit slippage: live net credit 20 is 33 % below the "
                     "vision's 30 (your limit 20 %)"] and trades == []
    lines, trades, _, _ = _place(t, calc={0: ["net per lot: 30 vs 25"]})
    assert lines[0].endswith("calc mismatch in the vision answer: net per lot: 30 vs 25") and trades == []


def test_no_trade_without_trade_now_auto_off_or_no_expiry(monkeypatch):
    _load_master()
    _fakes(monkeypatch)
    t = _tenant("vision-auto-wait@example.com", with_credentials=False)
    assert _place(t, answer={**ANSWER, "decision": {"action": "WAIT"}})[0] == []
    assert _place(t, raw={"vision": {"auto": {"on": False}}})[0] == []
    assert _place(t, choice=None)[0] == ["REFUSED vision trade (PAPER): no NIFTY / SENSEX expiry found in the instrument list"]


def test_another_read_waiting_blocks_the_entry(monkeypatch):
    _load_master()
    _fakes(monkeypatch)
    t = _tenant("vision-auto-busy@example.com", with_credentials=False)

    async def queue():
        async with _session_factory() as s:
            await S.enqueue(s, "FULL", trigger="x", event=None, plan_id=None, now=NOW)
            await s.commit()
    _run(queue())
    lines, trades, _, _ = _place(t)
    assert lines == ["REFUSED vision trade NIFTY 2026-10-01 (PAPER): another vision read is waiting or running - no entry "
                     "until it is done"]
    assert trades == []


def test_the_vision_origin_is_honoured_only_for_the_vision_strategy():
    src = (__import__("pathlib").Path(__file__).resolve().parents[1] / "app" / "execution" / "multileg.py").read_text()
    assert "strategy_id == approval_gate.VISION_STRATEGY and deployment_id is None" in src
    assert A.STRATEGY_ID == __import__("app.execution.approval", fromlist=["x"]).VISION_STRATEGY
