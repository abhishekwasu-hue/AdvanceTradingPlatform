# ruff: noqa: F811 - the shared `setup` fixture is imported from the BSK-TRIG tests
"""BSK-CROSS (owner 18 Dec, "crossed but did not execute"): a crosses-above / below trigger remembers the side of his level
the index stood on when he armed it (the live price his screen showed). When the live feed had a gap and the first fresh
tick already stands beyond the level, the cross happened after arming - it fires on that fresh tick. It still never fires on
a REST or old price, and a trigger armed already beyond its level never fires at once."""
from datetime import timedelta

from app.execution import trigger_plans
from tests.test_auth_api import client
from tests.test_bsk_trig_basket_trigger import NOW, _body, _create, _pass, _plan, _ticks, setup  # noqa: F401


def test_the_side_at_arming_and_the_cross_rule():
    assert trigger_plans.side_at_arming(25000.0, 24950.0) == "below"
    assert trigger_plans.side_at_arming(25000.0, 25010.0) == "above"
    assert trigger_plans.side_at_arming(25000.0, None) is None
    hit = trigger_plans.ltp_hit
    assert hit("CROSS_ABOVE", 25000.0, None, 25050.0, "below") is True        # crossed during a feed gap
    assert hit("CROSS_ABOVE", 25000.0, None, 25050.0, "above") is False       # armed already above: no fire at once
    assert hit("CROSS_ABOVE", 25000.0, None, 25050.0, None) is False          # armed without a live price: as before
    assert hit("CROSS_BELOW", 25000.0, None, 24950.0, "above") is True
    assert hit("CROSS_BELOW", 25000.0, None, 24950.0, "below") is False
    assert hit("CROSS_ABOVE", 25000.0, 24990.0, 25010.0, "below") is True     # the tick-to-tick rule is unchanged


def test_a_cross_during_a_feed_gap_fires_on_the_first_fresh_tick(setup):
    t, expiry, strike = setup
    plan = _create(t, _body(expiry, strike, kind="CROSS_ABOVE", level=25000.0, armed_ltp=24940.0))
    assert _plan(plan["id"]).armed_side == "below"
    assert _pass(t["tenant_id"], {})["triggered"] == 0                         # no live tick: it waits
    later = NOW + timedelta(minutes=5)
    out = _pass(t["tenant_id"], _ticks(25066.0, now=later), now=later)
    assert out["triggered"] == 1 and _plan(plan["id"]).status == trigger_plans.DONE


def test_armed_already_beyond_the_level_waits_for_a_real_cross(setup):
    t, expiry, strike = setup
    plan = _create(t, _body(expiry, strike, kind="CROSS_ABOVE", level=25000.0, armed_ltp=25030.0))
    assert _pass(t["tenant_id"], _ticks(25040.0))["triggered"] == 0
    assert _plan(plan["id"]).status == trigger_plans.ARMED


def test_change_re_arms_on_the_side_his_screen_showed(setup):
    t, expiry, strike = setup
    plan = _create(t, _body(expiry, strike, kind="CROSS_ABOVE", level=25000.0))
    assert _plan(plan["id"]).armed_side is None                               # no price sent: learnt from the first tick
    out = client.patch(f"/api/trigger-plans/{plan['id']}/trigger", headers=t["headers"],
                       json={"underlying": "NIFTY 50", "condition": {"kind": "CROSS_BELOW", "level": 24900.0}, "armed_ltp": 24980.0})
    assert out.status_code == 200, out.text
    assert _plan(plan["id"]).armed_side == "above"
