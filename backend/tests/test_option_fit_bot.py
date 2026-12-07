"""OPT-FIT P3a: the AMW A1 bot's "STRUCTURE" instrument and its Approve.

- an approved AMW A1 bot proposal (the bot has no deployment row) is placed on PAPER - before, every Approve ended
  FAILED "The trading bot of this proposal is gone" (regression);
- STRUCTURE: the structure the cross-check names, on exactly the method fit's legs (panel = proposal = executor legs),
  always as a proposal; Approve places those legs through execute_structure (several legs) or the single-option path
  (one leg); the lots are his own; LIVE, the flag off, a direction the read does not share and nothing fitting propose
  nothing and say why;
- the instrument setting changed after the proposal: nothing is placed;
- SENSEX: in a new row, added once to an older row (a symbol he removes afterwards stays removed); BSE as its exchange.
"""
from __future__ import annotations

import asyncio
import json
from dataclasses import replace

import pytest

from app.core.enums import OptionStrategy, SignalDirection
from app.db.models import AiActionRecord, OrderRecord, TradeRecord, User
from app.execution import approval
from app.option_fit import order as O
from app.option_fit import panel as P
from app.workers import amw_a1_bot as B
from app.workers import engine_runner as R
from tests.test_amw2_watchlists import _set_flag
from tests.test_amw_bot_runner import D1, Double, _bot_settings, _due, _fresh, _own_settings, _rows, _run, _seed, at  # noqa: F401
from tests.test_auth_api import _session_factory
from tests.test_contract_execution import _FnoBroker

pytestmark = [pytest.mark.real_option_defaults, pytest.mark.real_automation, pytest.mark.real_order_defaults,
              pytest.mark.real_position_size]

EXPIRY = "2026-10-01"


@pytest.fixture(autouse=True)
def _only_this_tests_signals(_fresh):  # noqa: F811 - runs after the runner tests' own fixture
    """The bot acts on every unhandled signal row; rows other tests left behind are cleared first."""
    from sqlalchemy import delete

    from app.db.models import RuntimeCounterRecord

    async def go():
        async with _session_factory() as session:
            await session.execute(delete(RuntimeCounterRecord).where(RuntimeCounterRecord.name == B.DEDUPE))
            await session.commit()
    _run(go())


def _leg(direction, right, strike, premium, lots=1):
    return {"direction": direction, "option_type": right, "strike": float(strike), "premium": premium, "lots": lots,
            "lot_size": 75, "expiry": EXPIRY, "iv": 0.14}


BULL_PUT = {"structure": "Bull Put Spread", "legs": [_leg("SELL", "PE", 24400, 40.0), _leg("BUY", "PE", 24350, 25.0)],
            "metrics": {"net_per_lot": 1125.0}}
SHORT_PUT = {"structure": "Short Put", "legs": [_leg("SELL", "PE", 24400, 40.0)], "metrics": {"net_per_lot": 3000.0}}
PUT_RATIO = {"structure": "Put Ratio Spread",
             "legs": [_leg("BUY", "PE", 24450, 60.0), _leg("SELL", "PE", 24350, 25.0, lots=2)], "metrics": {}}


def _computed(rows, approve, direction="up"):
    res = {"view": {"direction": direction}, "structures": rows, "left_out": []}
    cross = {"approve": "vision" if approve else None, "approve_structure": approve}
    return P.Computed(symbol="NIFTY", result=res, cross=cross, chain={}, stored_at=None)


def _stub_fit(monkeypatch, got):
    async def compute(session, tenant_id, symbol, now):
        assert symbol == "NIFTY"                           # the chain's name, not the signal's "NIFTY 50"
        return got
    monkeypatch.setattr(P, "compute", compute)


def _structure_bot(monkeypatch, got, **bot):
    tenant_id, user_id, token = _seed(monkeypatch, instrument=B.STRUCTURE, **bot)
    _own_settings(token)                                   # his "Place for me" - a structure is still only proposed
    _set_flag(P.FLAG, tenant_id)
    _stub_fit(monkeypatch, got)
    return tenant_id, user_id, token


def _approve(proposal_id, user_id, premiums=None):
    async def go():
        async with _session_factory() as session:
            action = await session.get(AiActionRecord, proposal_id)
            action.status = "APPROVED"
            await session.commit()
            user = await session.get(User, user_id)
            evidence = json.loads(action.evidence_json)
            legs = (evidence["structure"].get("data") or {}).get("legs") or evidence["structure"].get("legs") or []
            prices = {g["tradingsymbol"]: (premiums or {}).get(float(g.get("strike") or 0), 120.0) for g in legs}

            async def lookup(symbol, exchange):
                return prices.get(symbol, float(evidence["proposal_price"]))
            action = await approval.execute_entry(session, action, user, price_lookup=lookup, now=at(D1, 10, 1, 0))
            return action.status, action.result, evidence
    return _run(go())


# --- the regression: an approved AMW A1 bot proposal is placed ------------------------------------------------------------

def test_an_approved_amw_proposal_is_placed_on_paper(monkeypatch):
    tenant_id, user_id, token = _seed(monkeypatch, instrument="FUTURE", expiry_rule="MONTHLY", lots=1)
    _own_settings(token, **{"automation.approval_mode": "APPROVAL"})
    report, _ = _due(Double(), at(D1, 10, 0, 10), quote=_FnoBroker(premium=120.0))
    [handled] = report.handled
    status, result, _ = _approve(handled["proposal_id"], user_id)
    assert status == "EXECUTED" and result.startswith("PAPER order #"), result
    [trade] = _rows(TradeRecord, tenant_id=tenant_id)
    assert trade.mode == "PAPER" and trade.instrument_kind == "FUTURE" and trade.broker_order_id is None


def test_instrument_changed_after_the_proposal_places_nothing(monkeypatch):
    tenant_id, user_id, token = _seed(monkeypatch, instrument="FUTURE", expiry_rule="MONTHLY", lots=1)
    _own_settings(token, **{"automation.approval_mode": "APPROVAL"})
    report, _ = _due(Double(), at(D1, 10, 0, 10), quote=_FnoBroker(premium=120.0))
    _bot_settings(tenant_id, instrument="OPTION")
    status, result, _ = _approve(report.handled[0]["proposal_id"], user_id)
    assert status == "FAILED" and "instrument setting changed" in result
    assert _rows(TradeRecord, tenant_id=tenant_id) == []


# --- STRUCTURE -------------------------------------------------------------------------------------------------------------

def test_structure_is_proposed_on_the_fit_legs_and_approve_places_exactly_them(monkeypatch):
    tenant_id, user_id, _ = _structure_bot(monkeypatch, _computed([SHORT_PUT, BULL_PUT], "Bull Put Spread"), lots=2)
    report, _ = _due(Double(), at(D1, 10, 0, 10), quote=_FnoBroker(premium=120.0))
    [handled] = report.handled
    assert handled["status"] == B.PROPOSED and handled["structure"] == "Bull Put Spread", handled
    assert _rows(OrderRecord, tenant_id=tenant_id) == []                       # nothing before his Approve
    status, result, evidence = _approve(handled["proposal_id"], user_id, premiums={24400.0: 40.0, 24350.0: 25.0})
    payload = evidence["structure"]
    assert payload["kind"] == approval.STRUCTURE_KIND and payload["strategy"] == "BULL_PUT_SPREAD"
    assert payload["fit"]["structure"] == "Bull Put Spread" and payload["fit"]["approve"] == "vision"
    shown = [(g["direction"], g["option_type"], g["strike"]) for g in BULL_PUT["legs"]]
    proposed = [(g["side"], g["right"], g["strike"]) for g in payload["data"]["legs"]]
    assert proposed == shown                                                   # parity: the panel's legs
    assert status == "EXECUTED" and "bull put spread placed (2 legs)" in result, result
    trades = _rows(TradeRecord, tenant_id=tenant_id)
    assert sorted((t.symbol, t.leg_role) for t in trades) == [("NIFTY 24350 PE 01 OCT 26", "LONG"), ("NIFTY 24400 PE 01 OCT 26", "SHORT")]
    assert len({t.leg_group_id for t in trades}) == 1
    assert {t.quantity for t in trades} == {150} and {t.mode for t in trades} == {"PAPER"}      # 2 lots x 75: his lots


def test_a_ratio_structure_is_a_custom_leg_set_with_its_ratios(monkeypatch):
    tenant_id, user_id, _ = _structure_bot(monkeypatch, _computed([PUT_RATIO], "Put Ratio Spread"), lots=1)
    report, _ = _due(Double(), at(D1, 10, 0, 10), quote=_FnoBroker(premium=120.0))
    payload = json.loads(_rows(AiActionRecord, id=report.handled[0]["proposal_id"])[0].evidence_json)["structure"]
    assert payload["strategy"] == OptionStrategy.CUSTOM.value
    assert [(g["side"], g["strike"], g["ratio"]) for g in payload["data"]["legs"]] == [("BUY", 24450.0, 1), ("SELL", 24350.0, 2)]


def test_a_one_leg_structure_goes_the_single_option_path(monkeypatch):
    tenant_id, user_id, _ = _structure_bot(monkeypatch, _computed([SHORT_PUT], "Short Put"), lots=1)
    report, _ = _due(Double(), at(D1, 10, 0, 10), quote=_FnoBroker(premium=120.0))
    status, result, evidence = _approve(report.handled[0]["proposal_id"], user_id, premiums={24400.0: 40.0})
    data = evidence["structure"]["data"]
    assert evidence["structure"]["kind"] == approval.CONTRACT_KIND and data["position"] == "WRITE" and data["right"] == "PE"
    assert data["trade_direction"] == "LONG" and data["strike"] == 24400.0          # a sold put on an up read
    assert status == "EXECUTED", result
    [trade] = _rows(TradeRecord, tenant_id=tenant_id)
    assert trade.symbol == "NIFTY 24400 PE 01 OCT 26" and trade.instrument_kind == "OPTION" and trade.quantity == 75


@pytest.mark.parametrize("case", ["flag_off", "direction", "nothing_fits", "missing"])
def test_structure_proposes_nothing_and_says_why(monkeypatch, case):
    got = {"direction": _computed([BULL_PUT], "Bull Put Spread", direction="down"),
           "nothing_fits": P.Computed(symbol="NIFTY", result={"view": {"direction": "up"}, "structures": [],
                                                              "left_out": [{"structure": "all", "reason": "no direction decided"}]},
                                      cross={"approve_structure": None}, chain={}, stored_at=None),
           "missing": "answer"}.get(case, _computed([BULL_PUT], "Bull Put Spread"))
    tenant_id, user_id, token = _seed(monkeypatch, instrument=B.STRUCTURE, lots=1, mode="PAPER")
    _own_settings(token)
    if case != "flag_off":
        _set_flag(P.FLAG, tenant_id)
    _stub_fit(monkeypatch, got)
    report, _ = _due(Double(), at(D1, 10, 0, 10), quote=_FnoBroker(premium=120.0))
    [handled] = report.handled
    assert handled["status"] == B.NO_ENTRY, handled
    words = {"flag_off": "not switched on", "direction": "differs from this signal",
             "nothing_fits": "No structure fits now: no direction decided", "missing": P.NOTES["answer"]}[case]
    assert words in handled["reason"]
    assert _rows(AiActionRecord, tenant_id=tenant_id) == [] and _rows(OrderRecord, tenant_id=tenant_id) == []


def test_structure_on_a_live_bot_is_still_a_proposal_its_card_says_paper(monkeypatch):
    """LIVE-1: no per-feature mode refusal; the proposal is made and its card says the legs are placed on Paper."""
    tenant_id, user_id, token = _seed(monkeypatch, instrument=B.STRUCTURE, lots=1, mode="LIVE")
    _own_settings(token)
    _set_flag(P.FLAG, tenant_id)
    _stub_fit(monkeypatch, _computed([BULL_PUT], "Bull Put Spread"))
    report, _ = _due(Double(), at(D1, 10, 0, 10), quote=_FnoBroker(premium=120.0))
    [handled] = report.handled
    assert handled["status"] == B.PROPOSED, handled
    [action] = _rows(AiActionRecord, tenant_id=tenant_id)
    assert "as a PAPER order" in action.reason and _rows(OrderRecord, tenant_id=tenant_id) == []


# --- the pure parts --------------------------------------------------------------------------------------------------------

def test_executor_strategy_and_chosen():
    assert O.executor_strategy("Short Put", SHORT_PUT["legs"]) is None
    assert O.executor_strategy("Bull Put Spread", BULL_PUT["legs"]) == OptionStrategy.BULL_PUT_SPREAD
    assert O.executor_strategy("Call Ratio Spread", PUT_RATIO["legs"]) == OptionStrategy.CUSTOM       # not the enum's shape
    got = _computed([SHORT_PUT, BULL_PUT], "Bull Put Spread")
    assert O.chosen(got.result, got.cross)["structure"] == "Bull Put Spread"
    assert O.chosen(got.result, {"approve_structure": None}) is None


def test_resolve_refuses_a_strike_not_in_the_master():
    async def go():
        async with _session_factory() as session:
            row = {"structure": "Bull Put Spread", "legs": [_leg("SELL", "PE", 24425, 40.0), _leg("BUY", "PE", 24350, 25.0)]}
            await O.resolve(session, "NIFTY", row, direction=SignalDirection.LONG, today=D1)
    from app.instruments.contracts import ContractResolutionError
    with pytest.raises(ContractResolutionError, match="not in the instrument master"):
        _run(go())


# --- SENSEX ----------------------------------------------------------------------------------------------------------------

def test_sensex_is_added_once_and_its_exchange_is_bse(monkeypatch):
    from app.workers.runner_settings import symbols_of
    tenant_id, user_id, _ = _seed(monkeypatch)

    def names():
        async def go():
            async with _session_factory() as session:
                return (await R._stored_settings(session, B.SETTINGS_KEY))[str(tenant_id)]
        row = _run(go())
        return [s["name"] for s in row["symbols"]], row

    async def older_row(symbols):
        async with _session_factory() as session:
            values = {"user_id": user_id, "symbols": symbols_of(symbols), "bot": {"on": True, "mode": "PAPER"}}
            await R.save_settings(session, tenant_id, values, None, key=B.SETTINGS_KEY)

    async def seed():
        async with _session_factory() as session:
            await B.seed(session)
    _run(older_row("NIFTY,BANKNIFTY"))                     # a row seeded before SENSEX
    _run(seed())
    got, row = names()
    assert got == ["NIFTY", "BANKNIFTY", "SENSEX"] and row[B.SYMBOLS_ADDED] == ["SENSEX"]
    assert row["symbols"][-1]["exchange"] == "BSE"

    async def remove():
        async with _session_factory() as session:
            values = {**row, "symbols": symbols_of("NIFTY")}
            await R.save_settings(session, tenant_id, values, None, key=B.SETTINGS_KEY)
    _run(remove())
    _run(seed())
    assert names()[0] == ["NIFTY"]                         # he removed it: it stays removed
    assert "SENSEX" in B.SYMBOLS and B.exchange_of("SENSEX") == "BSE" and B.exchange_of("NIFTY") == "NSE"


# --- P3b: the card and its Details button ---------------------------------------------------------------------------------

def _fit_row(**extra):
    row = dict(BULL_PUT)
    row["metrics"] = {"net_per_lot": 1125.0, "max_profit_per_lot": 1125.0, "max_loss_per_lot": 2625.0, "breakevens": [24385.0]}
    row["why"] = ["sold strike beyond the invalidation", "IV high: premium is sold"]
    return {**row, **extra}


def _card_computed():
    got = _computed([_fit_row()], "Bull Put Spread")
    got.result.update({"iv_state": {"percentile": 70.0, "high": True}, "dte": {"sessions": 2}, "event_before_expiry": False,
                       "left_out": [{"structure": "Long Call", "reason": "IV high"}]})
    got.cross.update({"method_ok": True, "calc_ok": True, "vision": {"structure": "Bull Put Spread"}})
    return got


def test_the_card_says_the_structure_its_numbers_the_check_and_the_legs(monkeypatch):
    from app.db.models import NotificationRecord
    tenant_id, user_id, _ = _structure_bot(monkeypatch, _card_computed(), lots=1)
    report, _ = _due(Double(), at(D1, 10, 0, 10), quote=_FnoBroker(premium=120.0))
    [action] = _rows(AiActionRecord, id=report.handled[0]["proposal_id"])
    text = action.reason
    for words in ("AMW A1 bot: Bull Put Spread on NIFTY", "direction up · IV 70 percentile (high) · 2 session(s) to expiry",
                  "credit ₹1,125 per lot", "max loss ₹2,625", "breakeven 24,385",
                  "Vision's structure Bull Put Spread: same structure, strikes and numbers as the method fit.",
                  "Approve would take the vision's structure: Bull Put Spread.", "Legs: Buy 1 lot NIFTY 24350 PE", "Sell 1 lot NIFTY 24400 PE",
                  "Approve to place these legs as a PAPER order"):
        assert words in text, (words, text)
    assert "sold strike beyond the invalidation" not in text                    # the why-lines are behind Details
    [note] = [n for n in _rows(NotificationRecord, tenant_id=tenant_id) if n.ai_action_id == action.id]
    assert note.title == "Entry proposal: Bull Put Spread on NIFTY (PAPER)"


def test_details_button_only_on_a_structure_card_and_its_text(monkeypatch):
    from app.telegram_inbound import service as tg
    tenant_id, user_id, _ = _structure_bot(monkeypatch, _card_computed(), lots=1)
    report, _ = _due(Double(), at(D1, 10, 0, 10), quote=_FnoBroker(premium=120.0))
    [action] = _rows(AiActionRecord, id=report.handled[0]["proposal_id"])

    async def go():
        async with _session_factory() as session:
            row = await session.get(AiActionRecord, action.id)
            keyboard = await tg.keyboard_for(session, row, "555", now=at(D1, 10, 0, 20))
            plain = AiActionRecord(tenant_id=tenant_id, action="ENTRY", rule="ENTRY_SIGNAL", reason="x", status="PROPOSED",
                                   evidence_json=json.dumps({"mode": "PAPER"}), expires_at=row.expires_at, idempotency_key="plain-x")
            session.add(plain)
            await session.flush()
            other = await tg.keyboard_for(session, plain, "555", now=at(D1, 10, 0, 20))
            await session.rollback()
            return keyboard, other
    keyboard, other = _run(go())
    labels = [[b["text"] for b in r] for r in keyboard["inline_keyboard"]]
    assert labels == [["✅ Approve", "❌ Reject"], ["⏰ Snooze 1h", "ℹ️ Details"]]
    assert all("Details" not in b["text"] for r in other["inline_keyboard"] for b in r)
    text = tg.details_text(action)
    assert text.startswith("Bull Put Spread - details") and "- sold strike beyond the invalidation" in text
    assert "Left out:\n- Long Call: IV high" in text and "Approve would take the vision's structure" in text


def test_a_details_press_answers_in_a_new_message_and_leaves_the_card(monkeypatch):
    from app.telegram_inbound import service as tg
    from tests.test_phase_be_telegram_inbound import _post, _setup, _Telegram
    telegram = _Telegram()
    t = _setup("optfit-details@example.com", monkeypatch, telegram)

    async def make():
        async with _session_factory() as session:
            ev = {"mode": "PAPER", "structure": {"kind": "STRUCTURE", "fit": {"structure": "Iron Condor", "why": ["range read"],
                                                                                 "checks": [], "head": "no direction (range)."}}}
            row = AiActionRecord(tenant_id=t["tenant_id"], action="ENTRY", rule="ENTRY_SIGNAL", reason="card", status="PROPOSED",
                                 evidence_json=json.dumps(ev), expires_at=at(D1, 23, 0), idempotency_key="optfit-details")
            session.add(row)
            await session.commit()
            return row.id, tg.details_button(row)["callback_data"]
    action_id, data = _run(make())

    def press(payload):
        return {"update_id": 11, "callback_query": {"id": "cb9", "data": payload, "from": {"id": 987654},
                                                    "message": {"message_id": 7, "chat": {"id": 987654}, "text": "card"}}}
    got = _post(t, press(data)).json()
    assert got["handled"] == "details" and "- range read" in got["reply"]
    methods = [c["method"] for c in telegram.calls]
    assert "editMessageText" not in methods and "sendMessage" in methods               # the card and its buttons stay
    forged = _post(t, press(f"pd:{action_id}:0000000000000000")).json()
    assert forged["handled"] == "details" and forged["reply"] is None


# --- P4: exit at the reading's levels (his `chart_exit` switch, default off) ----------------------------------------------

def _with_levels(got, invalidation=24300.0, projection=24800.0):
    from app.option_fit.method import Levels
    return replace(got, levels=Levels(strikes=[], spot=24500.0, invalidation=invalidation, area_low=None, area_high=None,
                                      projection=projection, range_low=None, range_high=None, strike_rule="ATM", width=None))


@pytest.mark.parametrize("switch", [True, False])
def test_the_switch_puts_the_readings_levels_on_the_placed_structure(monkeypatch, switch):
    got = _with_levels(_computed([BULL_PUT], "Bull Put Spread"))
    tenant_id, user_id, _ = _structure_bot(monkeypatch, got, lots=1, **({"chart_exit": True} if switch else {}))
    report, _ = _due(Double(), at(D1, 10, 0, 10), quote=_FnoBroker(premium=120.0))
    [handled] = report.handled
    status, _result, evidence = _approve(handled["proposal_id"], user_id, premiums={24400.0: 40.0, 24350.0: 25.0})
    assert status == "EXECUTED"
    assert evidence["structure"]["fit"]["levels"] == {"invalidation": 24300.0, "projection": 24800.0}
    metas = {json.dumps(json.loads(t.group_meta).get("chart_exits"), sort_keys=True) for t in _rows(TradeRecord, tenant_id=tenant_id)}
    want = {"below": {"level": 24300.0, "why": "invalidation"}, "above": {"level": 24800.0, "why": "projection"}} if switch else None
    assert metas == {json.dumps(want, sort_keys=True)}


def test_chart_exits_follow_the_direction_and_need_one(monkeypatch):
    class Owner:
        tenant_id = 0

    def go(direction, bot):
        async def stored(session, key):
            return {"0": {"bot": bot}}
        monkeypatch.setattr(R, "_stored_settings", stored)
        return asyncio.run(B.chart_exits(None, Owner(), {"fit": {"direction": direction,
                                                                 "levels": {"invalidation": 100.0, "projection": 200.0}}}))
    assert go("up", {"chart_exit": True}) == {"below": {"level": 100.0, "why": "invalidation"},
                                              "above": {"level": 200.0, "why": "projection"}}
    assert go("down", {"chart_exit": True}) == {"above": {"level": 100.0, "why": "invalidation"},
                                                "below": {"level": 200.0, "why": "projection"}}
    assert go(None, {"chart_exit": True}) is None                         # no direction: his own exits only
    assert go("up", {}) is None                                           # the switch is off by default


def test_the_monitor_closes_a_credit_and_a_debit_structure_at_the_levels():
    from app.trading.position_monitor import structure_exit_reason
    exits = {"below": {"level": 24300.0, "why": "invalidation"}, "above": {"level": 24800.0, "why": "projection"}}
    credit = {"net_credit": 15.0, "chart_exits": exits}
    assert structure_exit_reason(credit, 10.0, 24500.0) is None
    assert structure_exit_reason(credit, 10.0, 24290.0).startswith("Reading's invalidation 24300 reached")
    debit = {"debit": True, "chart_exits": exits}
    assert structure_exit_reason(debit, -10.0, 24810.0).startswith("Reading's first projection 24800 reached")
    assert structure_exit_reason({"debit": True}, -10.0, 24810.0) is None          # without the switch: unchanged


def test_the_page_takes_the_switch_on_or_off_only():
    from app.amw_bot import page
    assert page.validate({"chart_exit": True}) == {"chart_exit": True}
    assert page.validate({"chart_exit": False}) == {"chart_exit": None}          # off = not set
    with pytest.raises(page.PageError):
        page.validate({"chart_exit": "yes"})
    assert page.settings_of({"bot": {}})["chart_exit"] is False
