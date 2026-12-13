"""VP-OI (owner 13 Dec): the open interest of each candle, where the broker sends it, carried to the chart."""
from datetime import datetime, timedelta, timezone

from app.core.models import OHLCVBar, candle_oi
from app.market_data import candles_store, index_volume
from app.market_data.candles_routes import _shaped

IST = timezone(timedelta(hours=5, minutes=30))
T0 = datetime(2026, 3, 2, 9, 15, tzinfo=IST)


def _bars(n: int, oi: bool = True, start: datetime = T0) -> list[OHLCVBar]:
    return [OHLCVBar(timestamp=start + timedelta(minutes=i), open=100 + i, high=101 + i, low=99 + i, close=100.5 + i,
                     volume=10, oi=(1000 + i) if oi else None) for i in range(n)]


def test_candle_oi_reads_the_seventh_field_or_none():
    assert candle_oi(["t", 1, 2, 0.5, 1.5, 10, 2500]) == 2500.0
    assert candle_oi(["t", 1, 2, 0.5, 1.5, 10, 0]) == 0.0
    assert candle_oi(["t", 1, 2, 0.5, 1.5, 10]) is None
    assert candle_oi(["t", 1, 2, 0.5, 1.5, 10, None]) is None
    assert candle_oi(["t", 1, 2, 0.5, 1.5, 10, "x"]) is None


def test_resampled_bars_keep_the_last_open_interest_of_each_period():
    bars, shaped = _shaped(_bars(15), "5min")
    assert [b.oi for b in bars] == [1004.0, 1009.0, 1014.0]      # the last minute of each 5-minute bar, not a sum
    assert [row["oi"] for row in shaped] == [1004.0, 1009.0, 1014.0]
    assert [row["volume"] for row in shaped] == [50.0, 50.0, 50.0]


def test_no_open_interest_leaves_the_response_as_before():
    bars, shaped = _shaped(_bars(10, oi=False), "5min")
    assert all(b.oi is None for b in bars) and all("oi" not in row for row in shaped)
    _, raw = _shaped(_bars(3, oi=False), "1min")
    assert all("oi" not in row for row in raw) and set(raw[0]) == {"timestamp", "open", "high", "low", "close", "volume"}


def test_an_index_takes_its_futures_open_interest_with_its_volume():
    index = _bars(10, oi=False)
    fut = [b.model_copy(update={"volume": 500.0}) for b in _bars(10)]
    bars, shaped = _shaped(index, "5min", fut)
    assert [b.volume for b in bars] == [2500.0, 2500.0] and [b.oi for b in bars] == [1004.0, 1009.0]
    missing = index_volume.replace_volume(index[:2], fut[:1])
    assert missing[0].oi == 1000.0 and missing[1].oi is None


def test_carry_oi_ignores_source_bars_outside_a_bar():
    shaped = [OHLCVBar(timestamp=T0, open=1, high=1, low=1, close=1), OHLCVBar(timestamp=T0 + timedelta(minutes=10), open=1, high=1, low=1, close=1)]
    src = [OHLCVBar(timestamp=T0 + timedelta(minutes=11), open=1, high=1, low=1, close=1, oi=7)]
    out = index_volume.carry_oi(shaped, src)
    assert out[0].oi is None and out[1].oi == 7.0


def test_store_path_json_and_future_merge_carry_open_interest():
    rows = candles_store.to_json(_bars(2))
    assert rows[0]["oi"] == 1000.0
    assert "oi" not in candles_store.to_json(_bars(1, oi=False))[0]
    merged = candles_store.future_volume(_bars(2, oi=False), _bars(2))
    assert [b.oi for b in merged] == [1000.0, 1001.0]
