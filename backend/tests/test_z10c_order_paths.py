"""Z10-c (G6): "no API order path reachable" (Phase 0 exit criterion, docs/specs/ATP_PHASE0_FREEZE.md §5) - the static guard.

A call graph of `app/` and `scripts/` (tests/order_path_graph.py, built from the source) answers which API routes and
which process entry points can reach a broker order method (`place_order`, `modify_order`, `place_stop_loss_order`,
`exit_position`). Four rules, each failing the build when the code drifts:

1. Every direct call of a broker order method outside `app/brokers/` is in ORDER_CALL_SITES, classified ENTRY, EXIT or
   PROTECTIVE with a reason. A new call site fails until someone classifies it.
2. No API route reaches an ENTRY call site, except the ones in ROUTES_REACHING_BROKER_ENTRY (each with the owner order
   that allows it). This was the Phase 0 criterion "a new LIVE position can only be opened by the trading worker";
   M96-Q1 (owner, changed): the F&O order ticket's own order route sends the user's own LIVE order - refused at runtime
   while `phase0_paper_only` is on or `live_trading` is off / not granted (fno_ticket.live_status, phase0_lock.assert_paper
   and the RateLimitedBroker chokepoint), tests/test_m96_ticket_live.py.
3. The API routes that reach an EXIT / PROTECTIVE call site are exactly ROUTES_REACHING_BROKER_ORDERS, each with its
   reason. Exits of an existing LIVE position must stay possible (ADR-0004); a new route that reaches the broker - or
   one that stops reaching it - fails until the table says so.
4. The process entry points (modules run as `python -m`, scripts, the app's lifespan) that reach any call site are
   exactly PROCESS_ENTRY_POINTS.

Broker-gated callables (GATED) take their broker as an argument; a call without one cannot reach a broker through
them (PAPER pipelines call them that way). Rule 0 keeps that honest: none of them can obtain a broker by itself.
The runtime guard (flag `phase0_paper_only`) is tested in tests/test_z10c_phase0_lock.py.
"""
from typing import Dict, Set, Tuple

import pytest

from app.main import app
from tests.order_path_graph import CallGraph, endpoint_node
from tests.route_inventory import dependency_calls, iter_api_routes

ENTRY, EXIT, PROTECTIVE = "ENTRY", "EXIT", "PROTECTIVE"

# (function, broker method) -> (kind, why it is there)
ORDER_CALL_SITES: Dict[Tuple[str, str], Tuple[str, str]] = {
    # M55 S3: the one entry path for PAPER and LIVE (the paper venue or the broker handed in by the trading worker).
    ("app.execution.router.OrderRouter._place_one", "place_order"):
        (ENTRY, "the single-leg entry (one path for PAPER and LIVE); a broker only when the trading worker hands one in"),
    ("app.execution.router.OrderRouter._route", "place_stop_loss_order"):
        (PROTECTIVE, "the broker-side stop placed right after a LIVE fill"),
    ("app.execution.multileg._place_live_legs", "place_order"):
        (ENTRY, "the legs of a LIVE option structure; reached only from the trading worker"),
    ("app.execution.multileg._unwind", "place_order"):
        (EXIT, "reverses the filled legs of a structure that failed half way"),
    ("app.execution.multileg_smart.place_legs", "place_order"):
        (ENTRY, "SE-7: the legs of a structure on the smart-execution engine (hedges first); from the trading worker only "
                "(execute_structure, and \"Complete the rest\" which the route only records)"),
    ("app.trading.position_monitor._square_off_live", "place_order"):
        (EXIT, "closes an open LIVE position (stop, target, square-off, emergency exit, approved exit)"),
    ("app.trading.position_monitor._apply_trade_exit_rules", "modify_order"):
        (PROTECTIVE, "moves the broker-side stop of an open LIVE position (trailing / break-even)"),
    ("app.trading.stop_guard._guard_one", "place_stop_loss_order"):   # (per position, from verify_protective_stops)
        (PROTECTIVE, "re-arms a missing broker-side stop of an open LIVE position"),
    # TM-3: re-prices a marketable LIMIT that is already working (entry or exit) through the adapter it is handed; places
    # nothing new. Classed ENTRY - the strictest - so rule 2 proves no API route reaches it.
    # SLIP-ZERO 2b: re-prices the working marketable-limit EXIT of a firing combined exit at his own price protection.
    ("app.execution.trigger_engine._reprice_live_limits", "modify_order"):
        (EXIT, "re-prices the working exit limits of a firing LIVE combined exit (SLIP-ZERO 2b); places nothing new"),
    ("app.execution.marketable_limit.reprice_until_filled", "modify_order"):
        (ENTRY, "re-prices an already-placed marketable limit at a broker without market orders (TM-3)"),
}

# Callables that place broker orders only through the broker argument they are given (qualname -> parameter).
GATED: Dict[str, str] = {
    "app.execution.signal_execution.execute_signal_for_user": "broker",
    "app.execution.multileg.execute_structure": "broker",
    "app.execution.multileg_smart.place_legs": "broker",
    "app.execution.incomplete_structures.complete_rest": "broker",
    "app.execution.router.OrderRouter.__init__": "broker",
    "app.trading.position_monitor.close_position": "broker",
    "app.ai.monitor.execute": "broker",
    "app.execution.marketable_limit.reprice_until_filled": "adapter",
    # M96-Q1: the ticket sends LIVE only to the broker its order route hands in (LIVE-2: the basket's and Reverse's
    # routes too); trigger plans and an approved proposal call it without one (the AI never places, ADR-0006).
    "app.paper.fno_ticket.place": "broker",
    # BSK-TRIG: the basket sends LIVE only on the route's own LIVE session (`live`); a trigger plan's basket (worker or his
    # Approve) runs it without one - PAPER (BSK-Q1), and the AI never places (ADR-0006).
    "app.paper.fno_basket.execute": "live",
}
# Where a broker adapter comes from: everything that builds one goes through these.
ADAPTER_FACTORIES = frozenset({"app.brokers.registry.get_broker_adapter", "app.brokers.token_lifecycle.build_adapter"})

# API routes allowed to reach a broker ENTRY (rule 2), each with the owner order. Nothing else may.
ROUTES_REACHING_BROKER_ENTRY: dict[tuple[str, str], str] = {
    ("POST", "/api/paper/fno/order"):
        "M96-Q1 (owner, changed): the F&O order ticket's LIVE choice - the user's own Market order to his own broker "
        "session (fno_ticket.live_broker, behind RateLimitedBroker), refused while phase0_paper_only is on or "
        "live_trading is off / not granted; PAPER never gets a broker",
    ("POST", "/api/paper/fno/basket/execute"):
        "LIVE-2 (owner order LIVE-1, binding): the basket's LIVE choice - every leg one ticket order (fno_ticket.place) to his "
        "own broker session (fno_ticket.live_route: the one live switch first, then live_broker behind RateLimitedBroker), "
        "hedge legs first, the first leg that does not fill stops the rest; PAPER never gets a broker",
    ("POST", "/api/paper/fno/positions/{trade_id}/reverse"):
        "LIVE-2: Reverse - the exit of the caller's own position (a LIVE one at the broker account that holds it, never "
        "blocked) and the new side as one ticket order, LIVE only when he picked it and the one live switch is on "
        "(fno_ticket.live_route); PAPER never gets a broker",
}

# API routes that can reach an EXIT / PROTECTIVE call site, and why that is allowed (never an entry - rule 2).
ROUTES_REACHING_BROKER_ORDERS: Dict[Tuple[str, str], str] = {
    ("POST", "/api/positions/{trade_id}/mark-price"):
        "closes the caller's own open position when the supplied price hits its stop/target; a LIVE one is squared off "
        "at its own broker session (exit, ADR-0004)",
    ("POST", "/api/positions/{trade_id}/exit-now"):
        "\"Exit now\" on the caller's own position; LIVE is refused before any close (approval.exit_now), so only a PAPER "
        "close runs - the graph keeps the edge because close_group can look a broker up",
    ("POST", "/api/accounts/mine/paper/exit"):
        "M45 MA-4 \"Exit on every account\": every open child of the caller's own multi-account PAPER order (the query keeps "
        "mode PAPER only) through approval.exit_now, where LIVE is refused before any close - an exit only (ADR-0004); the "
        "graph keeps the edge because close_group can look a broker up",
    ("POST", "/api/paper/fno/positions/{trade_id}/exit-leg"):
        "TT-8 \"Exit this leg\": closes one leg of the caller's own basket (holder or owner only); a LIVE leg is squared off "
        "through its own broker session exactly as every LIVE exit (broker_for_trade) - an exit only (ADR-0004)",
    ("POST", "/api/paper/fno/positions/{trade_id}/exit-part"):
        "M55 S3 \"Exit part\": N lots of the caller's own position through close_position; a LIVE one is squared off at "
        "the session of the broker account that holds it (broker_for_trade) - an exit only (ADR-0004)",
    ("POST", "/api/paper/fno/positions/{trade_id}/exit-group"):
        "TT-8 \"Exit the whole group\": every open leg of the caller's own basket through close_group (sold legs first; a "
        "LIVE short that does not close keeps its hedges) - an exit only (ADR-0004)",
    ("POST", "/api/paper/fno/basket/close-filled"):
        "TM Part 7 \"Close the filled legs\": the caller's own legs through approval.exit_now one by one (shorts first), "
        "so LIVE is refused before any close exactly as for Exit now - an exit only (ADR-0004)",
    ("POST", "/api/trading/incomplete/{group_id}/answer"):
        "SE-7 \"Close the filled legs\" of an incomplete structure: an exit through close_group (sold legs first); the "
        "route closes PAPER legs only and leaves LIVE legs to the worker; \"Complete the rest\" is only recorded here",
    ("POST", "/api/kill-switch/emergency-exit"):
        "the tenant's emergency stop: engages the kill switch, then closes its open positions (exit, ADR-0004)",
    ("POST", "/api/ai/actions/{action_id}/approve"):
        "an approved EXIT_POSITION proposal closes that position at its broker (exit); an approved ENTRY books PAPER only",
    ("POST", "/api/telegram/webhook/{webhook_token}"):
        "the Telegram approve button of a proposal - same monitor.execute path as the web approve (exit only)",
    ("POST", "/api/paper/fno/order"):
        "M96-Q1: the ticket's LIVE order (see ROUTES_REACHING_BROKER_ENTRY) and its broker-side stop when he set one",
    ("POST", "/api/paper/fno/basket/execute"):
        "LIVE-2: the basket's LIVE legs (see ROUTES_REACHING_BROKER_ENTRY) and each leg's broker-side stop when he set one",
    ("POST", "/api/paper/fno/positions/{trade_id}/reverse"):
        "LIVE-2: Reverse's exit of a LIVE position at its own broker session (exit, ADR-0004) and the new LIVE side (see "
        "ROUTES_REACHING_BROKER_ENTRY)",
}

# Process entry points (graph node) that reach a broker order call site.
PROCESS_ENTRY_POINTS: Dict[str, str] = {
    "app.workers.trading_worker.<module>":
        "the trading worker: LIVE deployments (behind the plan, the live_trading flag, entry checks and the "
        "phase0_paper_only lock), protective stops and exits",
    "app.runner.__main__.<module>":
        "Runner S2 / S4 (docs/design/USER_RUNNER.md): the user's OWN runner on his own machine - the same one entry "
        "pipeline and close path as the worker (his LIVE needs the deployment's LIVE choice, AiAlgoDesk's Phase 0 lock and his "
        "own local LIVE switch), exits never blocked; never imported by the server (tests/test_runner_s1_boundary.py)",
}


@pytest.fixture(scope="module")
def graph() -> CallGraph:
    return CallGraph(gated=GATED)


def _route_nodes(route) -> Set[str]:
    return {endpoint_node(route.endpoint)} | {endpoint_node(call) for call in dependency_calls(route.dependant)
                                              if hasattr(call, "__qualname__") and hasattr(call, "__module__")}


def _route_sinks(graph: CallGraph, route) -> Set[Tuple[str, str]]:
    found: Set[Tuple[str, str]] = set()
    reaching = _reaching(graph)
    for node in _route_nodes(route) & reaching:
        found |= graph.sinks_reachable_from(node)
    return found


_REACHING: Dict[int, Set[str]] = {}


def _reaching(graph: CallGraph) -> Set[str]:
    if id(graph) not in _REACHING:
        _REACHING[id(graph)] = graph.reaching()
    return _REACHING[id(graph)]


def test_the_graph_sees_the_known_order_paths(graph):
    """Guards the guard: a broken parser would find nothing and pass every rule below."""
    assert len(graph.functions) > 1000
    worker = graph.sinks_reachable_from("app.workers.trading_worker.<module>")
    assert ("app.execution.router.OrderRouter._place_one", "place_order") in worker
    assert ("app.trading.position_monitor._square_off_live", "place_order") in worker
    assert endpoint_node(iter_api_routes(app)[0].endpoint) in graph.functions


def test_rule0_gated_callables_cannot_obtain_a_broker_themselves(graph):
    for qualname, param in GATED.items():
        func = graph.functions.get(qualname)
        assert func is not None, f"{qualname} moved - update GATED"
        args = func.node.args  # type: ignore[attr-defined]
        names = [a.arg for a in args.posonlyargs + args.args + args.kwonlyargs]
        assert param in names, f"{qualname} has no '{param}' parameter any more"
        chain = graph.reaches_any(qualname, set(ADAPTER_FACTORIES))
        assert chain is None, f"{qualname} can build a broker itself, so a broker-less call is not safe: {' > '.join(chain)}"


def test_rule1_every_broker_order_call_site_is_classified(graph):
    found = {(site.function, site.method) for site in graph.sink_sites()}
    unclassified = sorted(found - set(ORDER_CALL_SITES))
    assert not unclassified, ("New broker order call site(s) - classify each in ORDER_CALL_SITES (ENTRY / EXIT / "
                              f"PROTECTIVE) and check no API route reaches an entry: {unclassified}")
    stale = sorted(set(ORDER_CALL_SITES) - found)
    assert not stale, f"ORDER_CALL_SITES lists call sites that no longer exist: {stale}"


def test_rule2_no_api_route_reaches_a_broker_entry(graph):
    entries = {site for site, (kind, _) in ORDER_CALL_SITES.items() if kind == ENTRY}
    offenders = []
    for route in iter_api_routes(app):
        hit = _route_sinks(graph, route) & entries
        if hit and route.key not in ROUTES_REACHING_BROKER_ENTRY:
            chain = graph.path_to_sink(endpoint_node(route.endpoint)) or []
            offenders.append(f"{route.method} {route.path}: {' > '.join(chain)}")
    assert not offenders, "API route(s) can reach a broker ENTRY (only ROUTES_REACHING_BROKER_ENTRY may):\n" + "\n".join(offenders)
    allowed = {route.key for route in iter_api_routes(app) if _route_sinks(graph, route) & entries}
    stale = sorted(set(ROUTES_REACHING_BROKER_ENTRY) - allowed)
    assert not stale, f"ROUTES_REACHING_BROKER_ENTRY lists routes that no longer reach an entry (remove them): {stale}"


def test_rule3_routes_reaching_broker_orders_are_exactly_the_allow_list(graph):
    reaching: Dict[Tuple[str, str], str] = {}
    for route in iter_api_routes(app):
        if _route_sinks(graph, route):
            reaching[route.key] = " > ".join(graph.path_to_sink(endpoint_node(route.endpoint)) or ["(via a dependency)"])
    new = {k: v for k, v in reaching.items() if k not in ROUTES_REACHING_BROKER_ORDERS}
    assert not new, ("Route(s) newly able to reach a broker order method - an exit may be allowed (add it to "
                     "ROUTES_REACHING_BROKER_ORDERS with the reason), an entry never is:\n"
                     + "\n".join(f"{m} {p}: {chain}" for (m, p), chain in sorted(new.items())))
    gone = sorted(set(ROUTES_REACHING_BROKER_ORDERS) - set(reaching))
    assert not gone, f"ROUTES_REACHING_BROKER_ORDERS lists routes that no longer reach a broker (remove them): {gone}"


def test_rule4_process_entry_points_reaching_broker_orders_are_exactly_the_allow_list(graph):
    entry_points = {f"{module}.<module>" for module in graph.main_modules} | {"app.main._lifespan"}
    reaching = {node for node in entry_points if graph.sinks_reachable_from(node)}
    assert reaching == set(PROCESS_ENTRY_POINTS), (
        f"Process entry points reaching a broker order method changed: new {sorted(reaching - set(PROCESS_ENTRY_POINTS))}, "
        f"gone {sorted(set(PROCESS_ENTRY_POINTS) - reaching)}")


def test_a_broker_less_call_is_not_an_order_path():
    """The gating rule on a small example: the same callee is an order path with a broker and none without."""
    source = ("async def place(order, broker=None):\n    if broker is not None:\n        await broker.place_order(order)\n"
              "async def paper(o):\n    await place(o)\n"
              "async def paper_none(o):\n    await place(o, broker=None)\n"
              "async def live(o, b):\n    await place(o, broker=b)\n"
              "async def live_positional(o, b):\n    await place(o, b)\n")
    reaching = CallGraph(roots=(), gated={"m.place": "broker"}, sources={"m": source}).reaching()
    assert {"m.place", "m.live", "m.live_positional"} <= reaching
    assert not {"m.paper", "m.paper_none"} & reaching
    assert {"m.paper", "m.place"} <= CallGraph(roots=(), sources={"m": source}).reaching()   # ungated: an order path
