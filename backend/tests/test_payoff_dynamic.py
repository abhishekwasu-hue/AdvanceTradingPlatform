"""Owner 4 Dec ("Smjle nahi, and make it attractive and colourfull, dynamic pay off"): the Terminal's Payoff panel reads
his own open PAPER legs through the basket's own engine - at expiry, today (T+0) and a later day.

* P&L counts from each leg's entry price; the curves before expiry use each leg's IV solved from its live price when the
  panel sends one for every leg (`marked`), so today's line at the spot is his open P&L now;
* the expiry payoff does not depend on the live prices; a later day is the engine's own `days_forward`;
* nothing open there: `ok` false; reads only (no order), and only the caller's own legs.
"""
from __future__ import annotations

import pytest

from tests.test_auth_api import client
from tests.test_fno2_basket import LOT, _org_tenant
from tests.test_term2_r1_r4 import _count_orders, _open_spread, spread  # noqa: F401, F811 - fixture


def _payoff(t, body, status=200) -> dict:
    out = client.post("/api/paper/fno/positions/payoff", headers=t["headers"], json=body)
    assert out.status_code == status, out.text
    return out.json()


def _at(out: dict, price: float, key: str) -> float:
    xs = out["prices"]
    i = min(range(len(xs)), key=lambda k: abs(xs[k] - price))
    return out[key][i]


def test_the_payoff_of_his_open_legs_at_expiry_today_and_later(spread):  # noqa: F811 - the imported fixture
    expiry, _, base, names = spread
    t = _org_tenant("pod")
    _open_spread(t, expiry, base)
    orders = _count_orders(t["tenant_id"])
    body = {"underlying": "NIFTY", "expiry": expiry.isoformat(), "spot": base}
    plain = _payoff(t, body)
    assert plain["ok"] is True and plain["marked"] is False and len(plain["open"]) == 2
    assert [leg["id"] for leg in plain["open_legs"]] == [f"open-{o['trade_id']}" for o in plain["open"]]
    assert plain["net_premium"] == pytest.approx((80 - 40) * LOT, rel=1e-3)
    assert plain["at_expiry"] and plain["today"] and plain["breakevens"] and plain["days_forward"] == 0
    # No live price: today's line is valued at the entry prices, so it reads about zero at the spot.
    assert abs(_at(plain, base, "today")) < 0.05 * 40 * LOT

    marks = {names[(expiry, "short")]: 60.0, names[(expiry, "long")]: 25.0}
    live = _payoff(t, {**body, "marks": marks})
    assert live["marked"] is True
    open_now = ((80 - 60) - (40 - 25)) * LOT                                # his open P&L at the live prices
    assert _at(live, base, "today") == pytest.approx(open_now, abs=0.05 * 40 * LOT)
    assert live["at_expiry"] == plain["at_expiry"]                         # the expiry payoff does not use the live prices
    later = _payoff(t, {**body, "marks": marks, "days_forward": 1})
    assert later["days_forward"] == 1 and later["on_date"] != later["today"]
    assert _count_orders(t["tenant_id"]) == orders                          # reads only


def test_nothing_open_there_and_only_his_own_legs(spread):  # noqa: F811 - the imported fixture
    expiry, nxt, base, _ = spread
    t = _org_tenant("pod2")
    _open_spread(t, expiry, base)
    assert _payoff(t, {"underlying": "NIFTY", "expiry": nxt.isoformat(), "spot": base})["ok"] is False
    other = _org_tenant("pod3")
    assert _payoff(other, {"underlying": "NIFTY", "expiry": expiry.isoformat(), "spot": base}) == {"ok": False, "open": [], "errors": []}
    _payoff(t, {"underlying": "NIFTY", "expiry": expiry.isoformat(), "spot": base, "days_forward": 999}, status=422)
