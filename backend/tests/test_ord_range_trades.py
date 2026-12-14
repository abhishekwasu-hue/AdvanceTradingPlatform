"""ORD-RANGE: GET /api/trades?from=&to= and GET /api/trades/counts - IST days, a fill on the day of its own time."""
import asyncio
from datetime import UTC, datetime

from app.db.models import TradeRecord
from tests.test_auth_api import _session_factory, client
from tests.test_trading_api import _register_user_and_get_id


def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def _seed(tenant_id: int, user_id: int, rows: list[tuple[str, str, str | None]]) -> None:
    async def _go():
        async with _session_factory() as session:
            for symbol, entry, exit_ in rows:
                session.add(TradeRecord(
                    tenant_id=tenant_id, user_id=user_id, mode="PAPER", symbol=symbol, strategy_id="s",
                    direction="LONG", entry_time=_utc(entry), entry_price=100.0, quantity=1, stop_loss=98.0,
                    target1=None, exit_time=_utc(exit_) if exit_ else None, exit_price=101.0 if exit_ else None,
                    pnl=1.0 if exit_ else None,
                ))
            await session.commit()
    asyncio.run(_go())


# IST midnight is 18:30 UTC of the previous calendar day.
TRADES = [
    ("A", "2026-03-09T09:30:00", "2026-03-09T18:40:00"),   # entry 9 Mar 15:00 IST, exit 10 Mar 00:10 IST
    ("B", "2026-03-09T18:25:00", None),                    # entry 9 Mar 23:55 IST, still open
    ("C", "2026-03-09T18:35:00", "2026-03-10T04:30:00"),   # entry 10 Mar 00:05 IST, exit 10 Mar 10:00 IST
]


def _setup(email: str) -> dict:
    token, user_id, tenant_id = asyncio.run(_register_user_and_get_id(email))
    _seed(tenant_id, user_id, TRADES)
    return {"Authorization": f"Bearer {token}"}


def test_range_filters_each_fill_by_its_own_ist_day_across_midnight():
    headers = _setup("ordrange-filter@example.com")
    day9 = client.get("/api/trades?from=2026-03-09&to=2026-03-09", headers=headers)
    assert day9.status_code == 200
    assert [t["symbol"] for t in day9.json()] == ["B", "A"]          # A's entry is on the 9th, its exit on the 10th
    assert day9.headers["X-Total-Count"] == "2"

    day10 = client.get("/api/trades?from=2026-03-10&to=2026-03-10", headers=headers)
    assert [t["symbol"] for t in day10.json()] == ["C", "A"]          # placed by the newest fill in the range
    both = client.get("/api/trades?from=2026-03-09&to=2026-03-10", headers=headers).json()
    assert [t["symbol"] for t in both] == ["C", "A", "B"]
    assert client.get("/api/trades?from=2026-03-11&to=2026-03-11", headers=headers).json() == []


def test_range_pages_inside_the_range():
    headers = _setup("ordrange-pages@example.com")
    first = client.get("/api/trades?from=2026-03-09&to=2026-03-10&limit=2", headers=headers)
    second = client.get("/api/trades?from=2026-03-09&to=2026-03-10&limit=2&offset=2", headers=headers)
    assert first.headers["X-Total-Count"] == "3"
    assert [t["symbol"] for t in first.json()] == ["C", "A"]
    assert [t["symbol"] for t in second.json()] == ["B"]


def test_one_end_means_that_single_day_and_a_reversed_range_is_refused():
    headers = _setup("ordrange-ends@example.com")
    assert [t["symbol"] for t in client.get("/api/trades?from=2026-03-10", headers=headers).json()] == ["C", "A"]
    assert [t["symbol"] for t in client.get("/api/trades?to=2026-03-09", headers=headers).json()] == ["B", "A"]
    assert client.get("/api/trades?from=2026-03-10&to=2026-03-09", headers=headers).status_code == 422
    assert client.get("/api/trades?from=not-a-day", headers=headers).status_code == 422
    assert client.get("/api/trades/counts?from=2026-03-10&to=2026-03-09", headers=headers).status_code == 422


def test_without_a_range_the_answer_is_unchanged():
    headers = _setup("ordrange-default@example.com")
    plain = client.get("/api/trades", headers=headers)
    assert plain.headers["X-Total-Count"] == "3"
    assert [t["symbol"] for t in plain.json()] == ["C", "B", "A"]     # entry time, newest first, as before


def test_counts_are_exact_for_the_range_and_open_now_is_not_range_bound():
    headers = _setup("ordrange-counts@example.com")
    count = lambda q: client.get(f"/api/trades/counts{q}", headers=headers).json()  # noqa: E731
    assert count("?from=2026-03-09&to=2026-03-09") == {"fills": 2, "entries": 2, "exits": 0, "open_now": 1}
    assert count("?from=2026-03-10&to=2026-03-10") == {"fills": 3, "entries": 1, "exits": 2, "open_now": 1}
    assert count("?from=2026-03-09&to=2026-03-10") == {"fills": 5, "entries": 3, "exits": 2, "open_now": 1}
    assert count("?from=2026-03-11&to=2026-03-11") == {"fills": 0, "entries": 0, "exits": 0, "open_now": 1}
    assert count("")["fills"] == 0 and count("")["open_now"] == 1   # no range: today (IST); these trades are older


def test_range_and_counts_see_only_the_callers_tenant():
    headers = _setup("ordrange-tenant-a@example.com")
    token_b, user_b, tenant_b = asyncio.run(_register_user_and_get_id("ordrange-tenant-b@example.com"))
    _seed(tenant_b, user_b, [("Z", "2026-03-10T04:00:00", None)])
    other = {"Authorization": f"Bearer {token_b}"}
    assert [t["symbol"] for t in client.get("/api/trades?from=2026-03-10", headers=other).json()] == ["Z"]
    assert client.get("/api/trades/counts?from=2026-03-10", headers=other).json() == {
        "fills": 1, "entries": 1, "exits": 0, "open_now": 1}
    assert client.get("/api/trades/counts?from=2026-03-10", headers=headers).json()["open_now"] == 1
