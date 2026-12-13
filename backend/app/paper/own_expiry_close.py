"""Owner bug report (11 Dec: SENSEX PAPER legs still open after their expiry): the expiry-day close of an index from the
position owner's OWN private Daily bars, for the PAPER expiry settlement (app/paper/expiry_settlement.py) when the shared
lake has no bar of that day - always for a BSE index (SENSEX / BANKEX), which NSE's close files never carry.

Read with his own scope only (`own_bars.fetch_rows`, tenant_store.holder_visible): his broker's Daily bar first, else his
provisional Daily bar written after the close (app/market_lake/provisional_daily.py); never another user's row, never a
later day's bar (no look-ahead). Server only: the user's runner passes its own broker's Daily close instead.
"""
from __future__ import annotations

from datetime import UTC, date, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.market_data.calendar import IST
from app.paper.expiry_settlement import expiry_close_at

OWN_DAILY_LABELS = ("day", "1d")


async def own_expiry_close(session: AsyncSession, tenant_id: int | None, user_id: int | None, underlying: str,
                           expiry: date) -> float | None:
    """The expiry-day close of `underlying` from the owner's own Daily bars (see the module docstring): only the bar of
    the expiry day itself (END on that day, at or before its close). None when he has no such row."""
    from app.ai.tools.copilot import lake_key
    from app.market_lake.own_bars import PROVISIONAL_LABEL, fetch_rows
    if not tenant_id or not user_id:
        return None
    key = lake_key(underlying)
    end = expiry_close_at(expiry)
    scope = (int(tenant_id), int(user_id))
    for label in (*OWN_DAILY_LABELS, PROVISIONAL_LABEL):
        rows = await fetch_rows(session, scope, key, label, end - timedelta(hours=12), end, dh3=False)
        for row in reversed(rows):
            ts = row[0] if row[0].tzinfo else row[0].replace(tzinfo=UTC)
            if ts.astimezone(IST).date() == expiry and ts <= end:
                return float(row[5])
    return None


__all__ = ["OWN_DAILY_LABELS", "own_expiry_close"]
