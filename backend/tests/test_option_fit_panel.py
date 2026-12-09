"""OPT-FIT P2: the Conclusion panel's "Option structures" section (app/option_fit/panel.py).

- the pure section: the facts line, one line per ranked structure, the cross-check lines, the legs for the drawer;
- the gather path with the broker / settings stubbed: off when the flag is off or not the owner's organisation; NIFTY
  from the read; SENSEX levels mapped by the ratio of the two current prices; a symbol outside the read says so;
- the stored answer: the newest ok vision row of the organisation's read instrument, never another organisation's.
"""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta

import pytest

from app.option_fit import panel as P
from app.option_fit.check import cross_check
from app.option_fit import method as M
from app.option_fit.fit import FitSettings, fit
from app.option_fit.vision import fit_input
from tests.test_option_fit import ANSWER, AS_OF, _chain, _vision_option


# The method's full catalogue, listed as the owner's own allowed structures for every DTE bucket: these tests cover the
# whole method; the default (nothing listed) is the owner's hedged net-credit set, tested in test_option_fit_hedged.py.
ALL = {b: [s.name for s in M.METHOD] for b in ("0", "1", "2+")}


def _S(**k):
    return FitSettings(**{"allowed_structures": ALL, **k})


@pytest.fixture(autouse=True)
def _fresh_cache():
    P._cache.clear()
    yield
    P._cache.clear()


def _res(settings=None):
    inp, _ = fit_input(ANSWER, chain={**_chain(), "vol": {"atm_iv": 14.0, "atm_iv_percentile": 70.0}},
                       settings=settings or _S(lots=2, spread_width=20.0), as_of=AS_OF)
    return fit(inp)


def _texts(sec):
    return [ln["text"] for ln in sec["lines"]]


def test_section_lines_and_drawer_rows():
    res = _res()
    cross = cross_check(_vision_option(res, "Bull Put Spread"), res)
    sec = P.build_section(res, cross, symbol="NIFTY", as_of="t", read_at="r")
    assert sec["key"] == "option_structures" and sec["title"] == "Option structures" and sec["status"] == "ok"
    t = _texts(sec)
    assert t[0].startswith("direction up · IV 70 percentile (high)") and sec["lines"][0]["tone"] == "up"
    assert t[1].startswith("1. Short Put · credit ₹") and "fits 3 of 3" in t[1]
    assert any(x.startswith("2. Bull Put Spread · credit ₹") and "max loss ₹" in x and "breakeven" in x for x in t)
    assert "Vision's structure Bull Put Spread: same structure, strikes and numbers as the method fit." in t
    assert "Approve would take the vision's structure: Bull Put Spread." in t
    assert all(ln["kind"] == "data" for ln in sec["lines"])
    assert [s["structure"] for s in sec["structures"]] == [r["structure"] for r in res["structures"]]
    assert sec["structures"][1]["legs"][0].keys() >= {"direction", "option_type", "strike", "premium", "lots", "expiry"}
    assert sec["cross_check"]["approve"] == "vision" and "Vision reading of r." in sec["note"]


def test_mismatch_lines_are_warnings_and_approve_takes_option_fits_first():
    res = _res()
    cross = cross_check(_vision_option(res, "Bull Put Spread", net_per_lot=1.0), res)
    sec = P.build_section(res, cross, symbol="NIFTY", as_of="t", read_at=None)
    warn = [ln["text"] for ln in sec["lines"] if ln["tone"] == "warn"]
    assert warn and warn[0].startswith("Calc mismatch: net per lot: vision 1 vs the method fit")
    assert "Approve would take the method fit's first structure: Short Put." in _texts(sec)
    none = P.build_section(res, cross_check(None, res), symbol="NIFTY", as_of="t", read_at=None)
    assert "Method mismatch: the vision gave no option trade." in _texts(none)


def test_no_lots_and_nothing_fits_are_said():
    res = _res(_S(spread_width=20.0))
    sec = P.build_section(res, cross_check(None, res), symbol="NIFTY", as_of="t", read_at=None)
    assert "Lots are not set in your settings: totals are not shown." in _texts(sec)
    empty = {**res, "structures": [], "left_out": [{"structure": "all", "reason": "no direction decided"}]}
    sec = P.build_section(empty, cross_check(None, empty), symbol="NIFTY", as_of="t", read_at=None)
    assert "No structure fits now: no direction decided." in _texts(sec)


def test_vision_option_per_symbol():
    plan = {"option": {"legs": [1]}, "options": {"SENSEX": {"legs": [2]}}}
    assert P.vision_option(plan, "NIFTY") == {"legs": [1]}
    assert P.vision_option(plan, "SENSEX") == {"legs": [2]}
    assert P.vision_option(plan, "OTHER") is None and P.vision_option(None, "NIFTY") is None


# ------------------------------------------------------------------ the gather path (broker and settings stubbed)
class _User:
    tenant_id = 7
    id = 70


def _stub(monkeypatch, *, visible=True, answer=ANSWER, chains=None):
    from app.amw_a1 import chart
    from app.amw_vision import supply as D
    from app.brokers import token_lifecycle
    from app.market_lake import intraday_history
    from app.me import trade_settings

    async def vis(session, user):
        return visible

    async def latest(session, tenant_id, instrument="NIFTY"):
        return (answer, datetime(2030, 1, 7, 4, 0, tzinfo=UTC)) if answer else (None, None)

    async def owner_session(session, tenant, now):
        return (_User(), object())

    async def stored(session, tenant_id):
        return {}

    async def saved(user, session):
        return {"position_size.lots": 2, "options.spread_width": 20.0}

    chains = chains or {"NIFTY": _chain()}

    async def chain(session, adapter, sym, rule, today):
        return chains.get(sym), None

    async def vix(adapter):
        return 13.0

    async def with_vol(session, adapter, tenant_id, sym, cd, daily, now, v):
        return {**cd, "vol": {"atm_iv": 14.0, "atm_iv_percentile": 70.0}, "events": None}

    monkeypatch.setattr(P, "_visible", vis)
    monkeypatch.setattr(P, "latest_answer", latest)
    monkeypatch.setattr(intraday_history, "owner_session", owner_session)
    monkeypatch.setattr(token_lifecycle, "build_adapter", lambda rec: object())
    monkeypatch.setattr(chart, "stored_settings", stored)
    monkeypatch.setattr(trade_settings, "saved_values", saved)
    monkeypatch.setattr(D, "chain", chain)
    monkeypatch.setattr(D, "india_vix", vix)
    monkeypatch.setattr(D, "with_vol", with_vol)


def _section(symbol):
    from tests.test_trading_worker import _run
    return _run(P.section(None, _User(), symbol, AS_OF))


def test_off_without_the_flag_or_outside_the_owners_organisation(monkeypatch):
    _stub(monkeypatch, visible=False)
    assert _section("NIFTY") is None


def test_nifty_from_the_read(monkeypatch):
    _stub(monkeypatch)
    sec = _section("nifty")
    assert sec["status"] == "ok" and sec["structures"] and sec["structures"][0]["structure"] == "Bull Put Spread"
    assert sec["structures"][0]["metrics"]["lots"] == 2                       # lots from his settings
    assert [s["structure"] for s in sec["structures"]] == ["Bull Put Spread"]  # his settings list none: the hedged credit set
    b = sec["structures"][0]["builder"]                                       # the Options Builder hand-off
    assert b["underlying"] == "NIFTY" and b["spot"] == 1000.0 and b["step"] == 10.0 and b["lot_size"] == 50
    assert b["near_expiry"] == "2030-01-17" and len(b["legs"]) == 2
    assert all(0 < g["iv"] < 1 and g["lot_size"] == 50 and g["premium"] > 0 for g in b["legs"])
    assert "Vision reading of 07 Jan 09:30." in sec["note"] and "option_fit" not in " ".join(_texts(sec))
    assert _section("NIFTY") is sec                                           # within a minute: the same read
    assert "Method mismatch: the vision gave no option trade." in _texts(sec)  # the fixture's plan has no option


def test_sensex_levels_by_the_ratio_of_the_current_prices(monkeypatch):
    sensex = _chain(spot=3000.0, step=30.0)
    _stub(monkeypatch, chains={"NIFTY": _chain(), "SENSEX": sensex})
    sec = _section("SENSEX")
    assert sec["status"] == "ok" and "by the price ratio 3.0000" in sec["note"]
    short_put = sec["structures"][0]
    assert short_put["structure"] == "Bull Put Spread" and short_put["legs"][0]["strike"] < 955.0 * 3   # beyond the mapped invalidation
    P._cache.clear()
    _stub(monkeypatch, chains={"SENSEX": sensex})                             # no NIFTY price now: nothing is mapped
    assert _section("SENSEX")["note"].startswith("The NIFTY and SENSEX prices are not both available")


def test_symbols_outside_the_read_and_missing_inputs_say_so(monkeypatch):
    _stub(monkeypatch)
    assert _section("BANKNIFTY")["note"] == P.NOTES["symbol"]
    _stub(monkeypatch, answer=None)
    P._cache.clear()
    assert _section("NIFTY")["note"] == P.NOTES["answer"]
    _stub(monkeypatch, chains={"NIFTY": None})
    P._cache.clear()
    assert _section("NIFTY")["note"] == P.NOTES["chain"]


# ------------------------------------------------------------------ the stored answer (database)
def _row(tenant_id, user_text, answer, at, status="ok", feature="amw_vision_proof"):
    from app.db.models import LlmCallRecord
    h = hashlib.sha256(b"x").hexdigest()
    return LlmCallRecord(tenant_id=tenant_id, feature=feature, provider="anthropic", model="m", system_sha256=h,
                         user_sha256=h, system_text="amw vision prompt", user_text=user_text,
                         response_text=None if answer is None else json.dumps(answer), status=status, created_at=at)


def test_latest_answer_newest_ok_row_of_the_read_instrument_own_organisation_only():
    from tests.test_auth_api import _session_factory  # noqa: F401 - the database fixture module
    from tests.test_trading_worker import _run, _tenant
    a = _tenant("optfit-a@example.com", with_credentials=False)["tenant_id"]
    b = _tenant("optfit-b@example.com", with_credentials=False)["tenant_id"]
    t0 = datetime(2030, 1, 7, 4, 0, tzinfo=UTC)

    async def go():
        from tests.test_auth_api import _session_factory as sf
        async with sf() as session:
            session.add_all([
                _row(a, "NIFTY proof run 1", {"n": 1}, t0),
                _row(a, "NIFTY proof run 2", {"n": 2}, t0 + timedelta(minutes=5)),
                _row(a, "NIFTY proof run 3", {"n": 3}, t0 + timedelta(minutes=9), status="error: refused"),
                _row(a, "SENSEX proof run 1", {"n": 4}, t0 + timedelta(minutes=10)),
                _row(a, "NIFTY chat", {"n": 5}, t0 + timedelta(minutes=11), feature="copilot"),
                _row(b, "NIFTY proof run 1", {"n": 6}, t0 + timedelta(minutes=12)),
            ])
            await session.commit()
            return (await P.latest_answer(session, a)), (await P.latest_answer(session, a + b + 1000))
    (got, at), (none, _) = _run(go())
    assert got == {"n": 2} and at is not None and none is None
