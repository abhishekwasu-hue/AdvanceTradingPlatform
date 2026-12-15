"""Order 15 (AMW vision round 2): the data the app supplies to the vision read - pure parts only (no broker, no AI)."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from app.amw_vision import proof as vision_proof
from app.amw_vision import supply as D


def test_parse_vision_defaults_when_nothing_stored():
    vs = D.parse_vision({})
    assert vs.instruments == ("NIFTY",)            # order 16: read NIFTY only
    assert vs.trades == ("SENSEX",)                # order 16: SENSEX traded from the NIFTY read
    assert vs.method == {}
    assert vs.horizon_sessions == 2
    assert vs.rule_for("NIFTY") == "NEAREST"


def test_parse_vision_reads_stored_values_and_rejects_unknown_rule():
    vs = D.parse_vision({"vision": {"instruments": ["nifty"], "horizon_sessions": "3",
                                    "expiry_rule": {"nifty": "next", "sensex": "weird"}}})
    assert vs.instruments == ("NIFTY",)
    assert vs.horizon_sessions == 3
    assert vs.rule_for("nifty") == "NEXT"
    assert vs.rule_for("SENSEX") == "NEAREST"
    assert D.parse_vision({"vision": {"horizon_sessions": "x"}}).horizon_sessions == 2
    assert D.parse_vision({"vision": "bad"}).instruments == ("NIFTY",)


def test_horizon_is_sessions_as_trading_bars():
    assert D.horizon(D.VisionSettings(horizon_sessions=2)) == (150, "5m")
    assert D.horizon(D.VisionSettings(horizon_sessions=1), "15m") == (25, "15m")


def test_owner_settings_only_stored_values():
    out = D.owner_settings({}, {})
    assert out == {"lots": None, "stop_loss_rule": None, "risk_reward": None, "exit_rules": None, "spread_width": None,
                   "iv_high_threshold": None, "strike_rule": None, "allowed_structures": None}
    out = D.owner_settings({"position_size.lots": 2, "exits.stop_loss_kind": "points", "exits.stop_loss_value": 40,
                            "exits.target_kind": "points", "exits.target_value": 80, "options.spread_width": 100},
                           {"premium_stop_pct": 30})
    assert out["lots"] == 2
    # owner order EXIT-ONLY: the bot's premium stop % is no exit any more - not named (was "premium stop 30%")
    assert "points 40" in out["stop_loss_rule"] and "premium stop" not in out["stop_loss_rule"]
    assert "target points 80" in out["exit_rules"]
    assert out["risk_reward"] is None            # AiAlgoDesk has no R:R setting: "not given", never invented
    assert out["spread_width"] == 100
    assert D.owner_settings({"position_size.lots": 2}, {"lots": 4})["lots"] == 4


def test_chain_dict_reads_flat_broker_rows():
    row = SimpleNamespace(strike=24000, call_bid=10.0, call_ask=10.5, call_ltp=10.2, call_iv=12.0, call_delta=0.5,
                          call_oi=1000, put_bid=9.0, put_ask=9.5, put_ltp=9.2, put_iv=13.0, put_delta=-0.5, put_oi=900)
    ch = SimpleNamespace(underlying_ltp=24010.0, rows=[row])
    d = D.chain_dict(ch, lot_size=75, sessions_to_expiry=3, expiry=date(2030, 1, 3))
    assert d["expiry"] == "2030-01-03" and d["lot_size"] == 75 and d["sessions_to_expiry"] == 3
    assert d["rows"][0] == {"strike": 24000.0,
                            "call": {"bid": 10.0, "ask": 10.5, "ltp": 10.2, "iv": 12.0, "delta": 0.5, "oi": 1000},
                            "put": {"bid": 9.0, "ask": 9.5, "ltp": 9.2, "iv": 13.0, "delta": -0.5, "oi": 900}}
    assert D.chain_dict(SimpleNamespace(), lot_size=None, sessions_to_expiry=None, expiry=None)["rows"] == []


def test_proof_rejects_bad_run_count(capsys):
    assert vision_proof.main(["--out", "/tmp/x", "--runs", "9"]) == 2
    assert "--runs" in capsys.readouterr().err


def test_as_date_reads_the_broker_chain_expiry_text():
    from datetime import datetime
    assert D.as_date("2030-01-03") == date(2030, 1, 3)
    assert D.as_date(date(2030, 1, 3)) == date(2030, 1, 3)
    assert D.as_date(datetime(2030, 1, 3, 10, 0)) == date(2030, 1, 3)
    assert D.as_date(None) is None and D.as_date("") is None and D.as_date("soon") is None


def test_chain_queries_the_master_with_a_date_not_text(monkeypatch):
    """Host bug (order 15 proof): the chain's expiry is text; the master is queried with a date."""
    import asyncio

    from app.instruments import master
    from app.market_data import calendar
    seen = {}

    async def expiries(session, sym, on_or_after=None):
        return [date(2030, 1, 3)]

    async def find_option(session, sym, expiry, strike, right):
        seen["expiry"] = expiry
        return SimpleNamespace(lot_size=75)

    async def holidays(session, exchange):
        return set()

    monkeypatch.setattr(master, "expiries", expiries)
    monkeypatch.setattr(master, "find_option", find_option)
    monkeypatch.setattr(calendar, "family_holidays", holidays)
    row = SimpleNamespace(strike=24000)

    class Adapter:
        async def get_option_chain(self, sym, expiry):
            return SimpleNamespace(expiry="2030-01-03", underlying_ltp=24010.0, rows=[row])

    got, problem = asyncio.run(D.chain(None, Adapter(), "NIFTY", "NEAREST", date(2030, 1, 1)))
    assert problem is None and isinstance(seen["expiry"], date) and seen["expiry"] == date(2030, 1, 3)
    assert got["lot_size"] == 75 and got["expiry"] == "2030-01-03" and got["sessions_to_expiry"] is not None


# ------------------------------------------------------------------ order 16
def test_parse_vision_reads_trade_instruments_and_method_settings():
    vs = D.parse_vision({"vision": {"trade_instruments": ["sensex", "banknifty"], "iv_high_threshold": 70,
                                    "strike_rule": "", "allowed_structures": {"0-1": ["credit_spread"]}}})
    assert vs.trades == ("SENSEX", "BANKNIFTY")
    assert vs.method == {"iv_high_threshold": 70, "allowed_structures": {"0-1": ["credit_spread"]}}
    assert D.parse_vision({"vision": {"trade_instruments": []}}).trades == ()
    out = D.owner_settings({}, {}, vs.method)
    assert out["iv_high_threshold"] == 70 and out["strike_rule"] is None
    assert out["allowed_structures"] == {"0-1": ["credit_spread"]}


def _daily(closes):
    return [{"close": c} for c in closes]


def test_hv_close_to_close_annualised():
    import math
    closes = [100 * (1.01 if i % 2 else 0.99) ** 0 for i in range(21)]
    assert D.hv(_daily(closes)) == 0.0
    closes = [100.0]
    for i in range(20):
        closes.append(closes[-1] * (1.01 if i % 2 == 0 else 1 / 1.01))
    r = [math.log(b / a) for a, b in zip(closes, closes[1:])]
    m = sum(r) / len(r)
    want = math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1)) * math.sqrt(252) * 100
    assert D.hv(_daily(closes)) == round(want, 2)
    assert D.hv(_daily(closes[:20])) is None            # fewer than 20 returns -> not given


def test_quoted_pct_fraction_or_percent():
    assert D.quoted_pct(0.15) == 15.0
    assert D.quoted_pct(15.0) == 15.0
    assert D.quoted_pct(None) is None and D.quoted_pct(0) is None


def _chain(spot=24000.0, step=50, n=6):
    rows = []
    for k in range(-n, n + 1):
        k_strike = spot + k * step
        # put IV rises below ATM, call IV falls above ATM: a positive skew
        rows.append({"strike": k_strike, "call": {"ltp": None, "iv": 14.0 - max(k, 0) * 0.5},
                     "put": {"ltp": None, "iv": 14.0 + max(-k, 0) * 0.5}})
    return {"underlying_ltp": spot + 10, "expiry": None, "rows": rows}


def test_vol_facts_atm_skew_percentile_vix():
    from datetime import UTC, datetime
    now = datetime(2030, 1, 1, 6, 0, tzinfo=UTC)
    daily = _daily([100.0 + i for i in range(21)])
    v = D.vol_facts(_chain(), now, daily=daily, history=[10.0, 12.0, 14.0, 16.0], vix=13.5)
    assert v["atm_iv"] == 14.0                      # no expiry -> quoted IV read as percent
    assert v["skew"] == 3.0                          # mean of 5 pairs: (0.5k) - (-0.5k) = k for k=1..5 -> 3
    assert v["atm_iv_percentile"] == 75.0 and v["percentile_sessions"] == 4
    assert v["hv"] == D.hv(daily) and v["hv_sessions"] == 20
    assert v["iv_minus_hv"] == round(14.0 - v["hv"], 2)
    assert v["india_vix"] == 13.5
    empty = D.vol_facts({"rows": [], "underlying_ltp": None}, now, daily=[], history=[], vix=None)
    assert empty["atm_iv"] is None and empty["skew"] is None and empty["atm_iv_percentile"] is None
    assert D.vol_facts(_chain(), now, daily=[], history=[], vix=None)["percentile_sessions"] is None


def test_india_vix_never_raises():
    import asyncio

    class Bad:
        async def get_ltp_for_symbol(self, s, e):
            raise RuntimeError("x")

    class Good:
        async def get_ltp_for_symbol(self, s, e):
            assert (s, e) == ("INDIA VIX", "NSE")
            return 12.3
    assert asyncio.run(D.india_vix(Bad())) is None
    assert asyncio.run(D.india_vix(Good())) == 12.3


def test_proof_help_names_trades(capsys):
    import pytest
    with pytest.raises(SystemExit):
        vision_proof.main(["--help"])
    assert "--trades" in capsys.readouterr().out


def test_review_proof_writes_the_real_and_the_broken_read(tmp_path, monkeypatch, capsys):
    """Owner 11 Dec (prompt v2.9 0b): `vision-proof review` - the real reviewed read and the planted answer's REVIEW / FIX."""
    import asyncio
    import json
    import sys
    import types

    from app.ai import byok

    def read(verdict, fixed):
        rv = {"verdict": verdict, "line": f"Review: {verdict}", "fixed": fixed, "kept": 0, "entry_ok": True,
              "findings": [{"item": "R1"}, {"item": "R6"}, {"item": "R8"}][:fixed], "cost_usd": 0.5, "review_seconds": 30}
        return {"ok": True, "json": {"card_mr": "x", "review": rv}, "review": rv, "charts": [("15m", b"png")], "cost_usd": 1.5,
                "calls": 0, "mismatch": {}, "log": ["attempt 1: model call failed: BadRequestError 400: credit too low"]}

    st = types.SimpleNamespace(run_test=lambda *a, **k: {"real": read("PASS", 0), "replay": read("FIX", 3),
                                                         "broken": {"planted": True}, "planted": ["R1 a", "R6 b", "R8 c"],
                                                         "replayed_calls": 1})
    tg = types.SimpleNamespace(review_head=lambda obj: obj["review"]["line"] + "\n")
    monkeypatch.setitem(sys.modules, "atp_private.amw_vision.selftest", st)
    monkeypatch.setitem(sys.modules, "atp_private.amw_vision.telegram", tg)
    pkg = sys.modules.get("atp_private.amw_vision") or types.ModuleType("atp_private.amw_vision")
    monkeypatch.setattr(pkg, "selftest", st, raising=False)
    monkeypatch.setattr(pkg, "telegram", tg, raising=False)
    monkeypatch.setitem(sys.modules, "atp_private.amw_vision", pkg)
    monkeypatch.setitem(sys.modules, "atp_private", sys.modules.get("atp_private") or types.ModuleType("atp_private"))

    async def allowed(*a, **k):
        return True, None
    monkeypatch.setattr(byok, "byok_allowed", allowed)
    user, summary = types.SimpleNamespace(id=1, tenant_id=1), []
    asyncio.run(vision_proof.review_proof(None, user, None, "NIFTY", {}, None, {}, tmp_path, summary))
    got = json.loads((tmp_path / "review_proof.json").read_text())
    assert got["planted"] == ["R1 a", "R6 b", "R8 c"] and got["replayed_calls"] == 1
    assert (got["real"]["line"], got["replay"]["line"]) == ("Review: PASS", "Review: FIX")
    assert got["replay"]["findings"] == ["R1", "R6", "R8"] and got["replay"]["card_line"] == "Review: FIX\n"
    assert (tmp_path / "real" / "15m.png").exists() and (tmp_path / "broken" / "review.json").exists()
    assert got["real"]["log"] == ["attempt 1: model call failed: BadRequestError 400: credit too low"]   # the reason is kept
    assert (tmp_path / "broken" / "planted_answer.json").exists()
