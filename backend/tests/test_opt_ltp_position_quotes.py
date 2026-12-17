"""OPT-LTP: `GET /api/market-data/position-quotes` - the caller's own open positions priced the way `POST /quotes`
prices a list, for the Terminal's positions to move about once a second while the live push does not carry them.

* the symbols come from HIS open trades (never another member's, never a closed trade, never the request);
* a poll every second costs the broker at most one multi-quote call per BATCH_CACHE_SECONDS (the shared cache);
* fresh ticks of the live feed price a position without any broker call;
* no open position: an empty answer and no broker call; its own per-user rate limit (the watchlist's is untouched).
No network: fake brokers."""
import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.core import rate_limit
from app.db.models import TradeRecord
from app.market_data import api_budget, quotes_routes
from app.market_data.stream import Tick, tick_cache
from tests.test_auth_api import _session_factory, client
from tests.test_phase_aa_market_data_api import _store_credentials
from tests.test_phase_k_commercial import _owner
from tests.test_ui2_4a_quotes import _count_tokens, _MultiBroker, _sym

run = asyncio.run
UTC = timezone.utc


@pytest.fixture(autouse=True)
def _clean():
    api_budget.reset()
    quotes_routes.reset()
    rate_limit.reset("position_quotes")
    yield
    api_budget.reset()
    quotes_routes.reset()
    rate_limit.reset("position_quotes")


def _email(tag: str) -> str:
    return f"optltp-{tag}-{uuid.uuid4().hex[:8]}@example.com"


def _trade(me, symbol, exchange="NFO", closed=False, user_id=None):
    async def go():
        async with _session_factory() as session:
            now = datetime.now(UTC)
            session.add(TradeRecord(tenant_id=me["tenant_id"], user_id=user_id or me["id"], mode="PAPER", symbol=symbol, exchange=exchange,
                                    strategy_id="manual", direction="SHORT", entry_time=now - timedelta(minutes=5), entry_price=120.0,
                                    quantity=75, stop_loss=200.0, instrument_kind="OPTION",
                                    exit_time=now if closed else None, exit_price=110.0 if closed else None))
            await session.commit()
    run(go())


def _get(headers):
    return client.get("/api/market-data/position-quotes", headers=headers)


def test_prices_only_his_own_open_positions_with_one_batch_call(monkeypatch):
    headers, me = _owner(_email("own"))
    _store_credentials(me)
    broker = _MultiBroker()
    monkeypatch.setattr(quotes_routes, "build_adapter", lambda record: broker)
    _count_tokens(monkeypatch)
    ce, pe, gone = _sym("NIFTYCE"), _sym("NIFTYPE"), _sym("NIFTYX")
    _trade(me, ce)
    _trade(me, pe)
    _trade(me, ce)                                   # a second lot of the same contract: asked once
    _trade(me, gone, closed=True)                    # a closed trade is not asked
    res = _get(headers)
    assert res.status_code == 200, res.text
    body = res.json()
    assert broker.batch_calls == [[("NFO", ce), ("NFO", pe)]] and body["broker_calls"] == 1
    assert [(r["symbol"], r["exchange"], r["ltp"]) for r in body["items"]] == [(ce, "NFO", 100.0), (pe, "NFO", 101.0)]


def test_a_poll_every_second_is_served_from_the_shared_cache(monkeypatch):
    headers, me = _owner(_email("cache"))
    _store_credentials(me)
    broker = _MultiBroker()
    monkeypatch.setattr(quotes_routes, "build_adapter", lambda record: broker)
    _count_tokens(monkeypatch)
    _trade(me, _sym("NIFTYCE"))
    for _ in range(5):
        assert _get(headers).status_code == 200
    assert len(broker.batch_calls) == 1              # one broker call; the next four polls read the 8 s cache
    assert quotes_routes.BATCH_CACHE_SECONDS == 8


def test_a_fresh_tick_prices_a_position_without_a_broker_call(monkeypatch):
    headers, me = _owner(_email("tick"))
    _store_credentials(me)
    broker = _MultiBroker()
    monkeypatch.setattr(quotes_routes, "build_adapter", lambda record: broker)
    _count_tokens(monkeypatch)
    ce = _sym("NIFTYCE")
    _trade(me, ce)
    now = datetime.now(UTC)
    feed = tick_cache
    monkeypatch.setattr(quotes_routes, "candles_reader_ticks", lambda record: feed)
    run(feed.put(Tick(broker="upstox", exchange="NFO", symbol=ce, ltp=87.35, exchange_ts=now, received_at=now)))
    body = _get(headers).json()
    assert broker.batch_calls == [] and body["broker_calls"] == 0
    assert body["items"][0]["ltp"] == 87.35 and body["items"][0]["source"] == "tick"


def test_another_members_positions_are_never_asked_and_none_means_no_call(monkeypatch):
    headers, me = _owner(_email("none"))
    _store_credentials(me)
    broker = _MultiBroker()
    monkeypatch.setattr(quotes_routes, "build_adapter", lambda record: broker)
    _count_tokens(monkeypatch)
    other_headers, other = _owner(_email("other"))
    _trade(other, _sym("OTHERCE"))
    body = _get(headers).json()
    assert body["items"] == [] and body["broker_calls"] == 0 and broker.batch_calls == []
    assert _get(other_headers).status_code in (200, 400, 403, 404, 409)   # his own read, through his own broker gate


def test_its_own_rate_limit_and_the_watchlists_is_untouched(monkeypatch):
    headers, me = _owner(_email("limit"))
    _store_credentials(me)
    monkeypatch.setattr(quotes_routes, "build_adapter", lambda record: _MultiBroker())
    monkeypatch.setattr(rate_limit, "redis_backed", lambda: False)
    _count_tokens(monkeypatch)
    rate_limit.reset("market_data_quotes")
    codes = [_get(headers).status_code for _ in range(121)]
    assert codes[:120].count(200) == 120 and codes[120] == 429
    watch = client.post("/api/market-data/quotes", headers=headers, json={"items": [{"symbol": "RELIANCE"}]})
    assert watch.status_code == 200                  # the watchlist's own 30 a minute is not used by the positions
    rate_limit.reset("market_data_quotes")
