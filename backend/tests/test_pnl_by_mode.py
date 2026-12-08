"""PNL-MODE (owner 3 Dec: "Pnl creates confusion"): Paper and Live money of the day are kept apart - the Today page's
exposure carries each mode's booked / open P&L, the Terminal carries his live figure beside the paper one."""
from app.db.models import TradeRecord, User
from app.terminal.status import terminal_status
from tests.test_auth_api import _session_factory, client
from tests.test_phase_m_closure import _owner, _run, _seed_trade


def _to_live(trade_id: int) -> None:
    async def go():
        async with _session_factory() as session:
            (await session.get(TradeRecord, trade_id)).mode = "LIVE"
            await session.commit()
    _run(go())


def _status(user_id: int) -> dict:
    async def go():
        async with _session_factory() as session:
            return await terminal_status(session, await session.get(User, user_id))
    return _run(go())


def test_paper_and_live_booked_today_are_kept_apart():
    headers, me = _owner("pnl-mode@example.com")
    _seed_trade(me["tenant_id"], me["id"], pnl=20_938.54, closed=True)
    _to_live(_seed_trade(me["tenant_id"], me["id"], pnl=-10_365.31, closed=True))
    body = client.get("/api/portfolio/exposure?mine=true", headers=headers).json()
    assert body["realised_today_by_mode"] == {"PAPER": 20_938.54, "LIVE": -10_365.31}
    assert body["realised_today"] == 10_573.23                      # the old total stays for older readers
    status = _status(me["id"])
    assert status["today"]["booked"] == 20_938.54                   # the Terminal's paper figure: paper only
    assert status["live_today"]["booked"] == -10_365.31 and status["live_today"]["mtm"] == -10_365.31


def test_no_live_trades_no_live_figure():
    _, me = _owner("pnl-mode-paper@example.com")
    _seed_trade(me["tenant_id"], me["id"], pnl=500.0, closed=True)
    assert _status(me["id"])["live_today"] is None


def test_a_trade_seeded_just_after_midnight_ist_still_counts_as_today(monkeypatch):
    """CI flake (a suite running across 00:00 IST): a trade closed "5 minutes ago" fell into the previous IST day."""
    from datetime import datetime as real_datetime
    from datetime import timedelta

    import tests.test_phase_m_closure as closure
    from app.portfolio.engine import _ist_day_start

    class _JustAfterMidnight(real_datetime):
        @classmethod
        def now(cls, tz=None):
            return _ist_day_start() + timedelta(minutes=2)
    monkeypatch.setattr(closure, "datetime", _JustAfterMidnight)
    headers, me = _owner("pnl-mode-midnight@example.com")
    _seed_trade(me["tenant_id"], me["id"], pnl=750.0, closed=True)
    body = client.get("/api/portfolio/exposure?mine=true", headers=headers).json()
    assert body["realised_today_by_mode"] == {"PAPER": 750.0}
