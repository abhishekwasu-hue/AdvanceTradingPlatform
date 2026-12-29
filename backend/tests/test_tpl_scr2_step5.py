"""TPL-SCR-2 Step 5 (owner 29 Dec, "Build"): one engine - "Scan for this setup" on each card, "Deploy as a bot" on each
screen that has a card, both from the same detector (app/strategy_templates/screen_cards.py).

* every listed card's setup compiles as a screen on each side it runs (the scan is the card's own setup part);
* a screen maps to a card only when the detector calls are the card's (function + kind words, side words folded), with
  the one card choice that makes them so; the card the map names, run with that choice, reads the screen's detector;
* the routes: the scan of a card, the screen -> card map limited to the cards the caller can see; nothing starts.
"""
from __future__ import annotations

import pytest

from app.screener import compile_screen
from app.screener import library as screen_library
from app.screener import taxonomy as tx
from app.strategy_templates import library, pages
from app.strategy_templates import screen_cards as sc
from app.strategy_templates.compile import compile_recipe, resolve_settings
from tests.test_auth_api import client
from tests.test_tpl2_routes import FLAG, _org

LISTED = [t for t in library.templates() if not t.merged_into]
SCREEN_FLAGS = ("intraday_pack", "screener_breakouts", "screener_breakouts_bk4", "screener_breakouts_b5", "screener_waves", "sd_pack",
                "vsa_pack", "wyckoff_pack", "fib_ew_pack", "pa_pack")


@pytest.mark.parametrize("template", LISTED, ids=lambda t: t.id)
def test_every_card_setup_opens_as_a_screen_on_each_side(template):
    scan = pages.scanner(template)
    sides = [s for s in ("long", "short") if scan[s]]
    assert sides, f"{template.id}: no side scans"
    if template.sides_default == "both":
        assert sides == ["long", "short"]
    for side in sides:
        s = scan[side]
        ast, validated = compile_screen(s["text"], base_tf=s["base_tf"], params=s["params"])
        assert ast is not None and validated.ok, (template.id, side, validated.problems)


def test_the_screen_map_is_the_same_detector_and_the_named_choice_reproduces_it():
    found = sc.cards_by_screen(tx.load())
    assert len(found) >= 20                                    # 26 on the day it was built; never silently empty
    by_id = {s.id: s for s in tx.load().screens}
    for screen_id, match in found.items():
        resolved, _ = screen_library.resolve(by_id[screen_id])
        screen_keys = sc.detector_keys(resolved.text, resolved.base_tf, resolved.params)
        t = library.get(match.template)
        tf = match.timeframe or next(tf for tf in t.allowed_timeframes)
        recipe = compile_recipe(t, resolve_settings(t, tf, params=dict(match.settings)))
        sides = ["long", "short"] if match.sides == "both" else [match.sides]
        card_keys = frozenset().union(*(sc.detector_keys(recipe.part("setup", s).text, tf, dict(recipe.part("setup", s).params)) for s in sides))
        assert card_keys == screen_keys, screen_id
        assert match.timeframe in (None, *t.allowed_timeframes)


def test_known_pairs_and_a_screen_without_a_card():
    found = sc.cards_by_screen(tx.load())
    assert found["breakouts_bk3.daily_donchian_20"].template == "B1" and found["breakouts_bk3.daily_donchian_20"].settings == {"level_kind": "donchian"}
    assert found["breakouts_bk3.daily_vcp"].template == "B7" and found["breakouts_bk3.daily_vcp"].settings == {"base_kind": "vcp"}
    assert found["wyckoff.back_up_sos"].template == "K1" and found["wyckoff.back_up_sos"].settings == {"event": "back_up"}
    assert found["supply_demand.zone_reached"].template == "I1" and found["supply_demand.zone_reached"].settings == {}
    # the VSA screens find one event each; no card runs "no demand" (J1 reads stopping volume): no button
    assert "vsa.no_demand" not in found


def test_the_trend_filter_and_numbers_are_not_the_detector():
    a = sc.detector_keys('RangeBreakout("up", 20, 0.2, 1.5, "fixed") AND DowTrend(0)@1d != "DOWN"', "1h", {})
    b = sc.detector_keys('RangeBreakout("up", 55, 0.5, 2.0, "fixed")', "1h", {})
    assert a == b == frozenset({("RangeBreakout", ("long", "fixed"))})
    assert sc.detector_keys("this is not a screen", "1d", {}) is None


def test_the_scan_route_serves_the_cards_own_setup():
    org = _org("scr2-step5-scan", FLAG)
    body = client.get("/api/strategy-templates/D2/scanner", headers=org["headers"])
    assert body.status_code == 200, body.text
    assert body.json()["scanner"] == pages.scanner(library.get("D2"))
    assert body.json()["template"] == {"id": "D2", "name": library.get("D2").name}
    assert client.get("/api/strategy-templates/Z9/scanner", headers=org["headers"]).status_code == 404
    off = _org("scr2-step5-off")
    assert client.get("/api/strategy-templates/D2/scanner", headers=off["headers"]).status_code in (403, 404)


def test_the_screen_card_route_lists_only_the_callers_cards():
    org = _org("scr2-step5-map", FLAG, *SCREEN_FLAGS)
    screens = client.get("/api/strategy-templates/screen-cards", headers=org["headers"]).json()["screens"]
    assert screens["breakouts_bk3.daily_donchian_20"] == {"template": "B1", "name": library.get("B1").name,
                                                          "settings": {"level_kind": "donchian"}, "sides": "both", "timeframe": "1d"}
    # without the wave family's flag, no wave card is offered from a screen
    few = _org("scr2-step5-few", FLAG)
    listed = client.get("/api/strategy-templates/screen-cards", headers=few["headers"]).json()["screens"]
    assert all(v["template"][0] != "G" for v in listed.values())
    assert set(listed) <= set(screens)
