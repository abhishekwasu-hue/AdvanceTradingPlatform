"""Order 16: the ATM IV history the percentile reads - the chain recorder's own rows for the organisation, the last
capture of each past session, the strike nearest the spot, quoted IVs read as percent."""
from __future__ import annotations

from datetime import date, datetime, timezone

from app.amw_vision import supply as D
from app.db.models import OptionChainSnapshotRecord as Row
from tests.test_auth_api import _session_factory, client  # noqa: F401 - fixtures
from tests.test_trading_worker import _run, _tenant

UTC = timezone.utc


def _add(tenant_id, at, strike, right, iv, spot=20010.0, underlying="IVHIDX"):
    async def go():
        async with _session_factory() as session:
            session.add(Row(tenant_id=tenant_id, underlying=underlying, expiry=date(2026, 11, 26), captured_at=at,
                            strike=strike, right=right, ltp=10.0, iv=iv, underlying_ltp=spot, source="worker"))
            await session.commit()
    _run(go())


def _hist(tenant_id, today, underlying="IVHIDX"):
    async def go():
        async with _session_factory() as session:
            return await D.atm_iv_history(session, tenant_id, underlying, today)
    return _run(go())


def test_atm_iv_history_last_capture_per_session_own_rows_only():
    a = _tenant("ivh-a@example.com", with_credentials=False)["tenant_id"]
    b = _tenant("ivh-b@example.com", with_credentials=False)["tenant_id"]
    d1_early, d1_late = datetime(2026, 11, 2, 4, 0, tzinfo=UTC), datetime(2026, 11, 2, 9, 0, tzinfo=UTC)
    d2 = datetime(2026, 11, 3, 9, 0, tzinfo=UTC)
    today = datetime(2026, 11, 4, 5, 0, tzinfo=UTC)
    for at, ce, pe in ((d1_early, 30.0, 32.0), (d1_late, 12.0, 14.0), (d2, 0.15, 0.17), (today, 50.0, 50.0)):
        for strike, k in ((20000.0, 0.0), (20100.0, 5.0)):           # 20000 is nearest the spot
            _add(a, at, strike, "CE", ce + k)
            _add(a, at, strike, "PE", pe + k)
    _add(b, d1_late, 20000.0, "CE", 99.0)                              # another organisation: never read
    # session 1: last capture (12, 14) -> 13; session 2: fractions (0.15, 0.17) -> 16; today's capture is left out
    assert _hist(a, date(2026, 11, 4)) == [13.0, 16.0]
    assert _hist(b, date(2026, 11, 4)) == [99.0]
    assert _hist(a, date(2026, 11, 4), "NOSUCH") == []
