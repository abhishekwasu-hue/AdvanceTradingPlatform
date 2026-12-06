"""Order 15 (AMW vision round 2): the data the app supplies to the vision read - pure parts only (no broker, no AI)."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from app.amw_vision import proof as vision_proof
from app.amw_vision import supply as D


def test_parse_vision_defaults_when_nothing_stored():
    vs = D.parse_vision({})
    assert vs.instruments == ("NIFTY", "SENSEX")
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
    assert D.parse_vision({"vision": "bad"}).instruments == ("NIFTY", "SENSEX")


def test_horizon_is_sessions_as_trading_bars():
    assert D.horizon(D.VisionSettings(horizon_sessions=2)) == (150, "5m")
    assert D.horizon(D.VisionSettings(horizon_sessions=1), "15m") == (25, "15m")


def test_owner_settings_only_stored_values():
    out = D.owner_settings({}, {})
    assert out == {"lots": None, "stop_loss_rule": None, "risk_reward": None, "exit_rules": None, "spread_width": None}
    out = D.owner_settings({"position_size.lots": 2, "exits.stop_loss_kind": "points", "exits.stop_loss_value": 40,
                            "exits.target_kind": "points", "exits.target_value": 80, "options.spread_width": 100},
                           {"premium_stop_pct": 30})
    assert out["lots"] == 2
    assert "points 40" in out["stop_loss_rule"] and "premium stop 30%" in out["stop_loss_rule"]
    assert "target points 80" in out["exit_rules"]
    assert out["risk_reward"] is None            # ATP has no R:R setting: "not given", never invented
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
