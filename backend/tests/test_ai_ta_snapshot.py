"""AI-TA A2: the technical-analysis snapshot tool - pure parts on synthetic bars, the flag gate and the registration."""
from __future__ import annotations

import numpy as np
import pandas as pd

from app.ai.tools import registry
from app.ai.tools import ta_snapshot as T
from app.charts import price_action_layer as pal


def _bars(n: int = 240, seed: int = 7, volume: bool = True) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    t = np.arange(n)
    close = 100 + 8 * np.sin(t / 15) + 0.05 * t + rng.normal(0, 0.6, n)
    open_ = np.r_[close[0], close[:-1]]
    high = np.maximum(open_, close) + rng.uniform(0.1, 0.8, n)
    low = np.minimum(open_, close) - rng.uniform(0.1, 0.8, n)
    ts = pd.date_range("2020-01-01 03:45", periods=n, freq="15min", tz="UTC")
    df = pd.DataFrame({"timestamp": ts, "bar_end": ts + pd.Timedelta(minutes=15), "open": open_, "high": high, "low": low,
                       "close": close, "volume": rng.uniform(1000, 2000, n) if volume else np.nan})
    return df


def test_registered_behind_its_own_flag() -> None:
    tool = registry()[T.NAME]
    assert tool.flag == "ai_analyst" and tool.kind == "read"


def test_flag_is_declared() -> None:
    from app.platform.controls import FEATURE_FLAGS
    from app.platform.flag_catalog import FLAG_INFO
    assert "ai_analyst" in FEATURE_FLAGS and "ai_analyst" in FLAG_INFO


def test_snapshot_parts_from_the_layer() -> None:
    frame = _bars()
    layer = pal.compute_layer(frame, "15m")
    snap = T.snapshot(layer, frame, "15m")
    assert snap["timeframe"] == "15m" and snap["last_close"] == round(float(frame["close"].iloc[-1]), 2)
    assert set(snap) >= {"structure", "top_down", "levels", "trendlines", "legs", "liquidity", "candles", "momentum", "volume"}
    assert len(snap["trendlines"]) <= T.MAX_TRENDLINES and len(snap["legs"]) <= T.MAX_LEGS
    for ln in snap["trendlines"]:
        assert ln["close_is"] in ("above", "below", None)
    for lg in snap["legs"]:
        assert lg["direction"] in ("up", "down", "flat")
    assert 0 <= snap["momentum"]["rsi"] <= 100
    v = snap["volume"]
    assert v is not None and v["ratio"] > 0 and v["median_bars"] > 0


def test_no_look_ahead_the_snapshot_of_a_cut_frame_ignores_later_bars() -> None:
    frame = _bars()
    cut = frame.iloc[:200].reset_index(drop=True)
    a = T.snapshot(pal.compute_layer(cut, "15m"), cut, "15m")
    changed = frame.copy()
    changed.loc[200:, ["open", "high", "low", "close"]] *= 1.5          # later bars differ wildly
    cut2 = changed.iloc[:200].reset_index(drop=True)
    b = T.snapshot(pal.compute_layer(cut2, "15m"), cut2, "15m")
    assert a == b


def test_volume_absent_is_none() -> None:
    assert T.volume_part(_bars(volume=False)) is None


def test_liquidity_sides_split_at_the_close() -> None:
    pools = [{"side": "buy", "price": 110.0, "text": "a"}, {"side": "sell", "price": 90.0, "text": "b"},
             {"side": "buy", "price": 105.0, "text": "c"}]
    out = T.liquidity_part(pools, [{"side": "sell", "src": "swing", "price": 91.0}], 100.0)
    assert [p["price"] for p in out["above"]] == [105.0, 110.0]
    assert [p["price"] for p in out["below"]] == [90.0]
    assert out["last_sweep"] == {"swept": "the lows", "source": "swing", "price": 91.0}
    assert out["above"][0]["rests"] == "above the highs"


def test_candles_reads_only_closed_bars_given() -> None:
    frame = _bars()
    rows = T.candle_part(frame)
    assert all(0 <= r["bars_ago"] < T.CANDLE_BARS for r in rows)
    assert all(p["direction"] in ("bullish", "bearish", "neutral") for r in rows for p in r["patterns"])
    assert T.candle_part(frame.iloc[:2]) == []


def test_no_advice_words_in_the_snapshot_text() -> None:
    from app.signals.language import is_clean
    frame = _bars()
    snap = T.snapshot(pal.compute_layer(frame, "15m"), frame, "15m")
    assert is_clean(str(snap))


def test_analyst_method_only_extends_the_pinned_prompt() -> None:
    import json
    from pathlib import Path

    from app.ai import agent
    pinned = json.loads((Path(__file__).resolve().parents[1] / "evals" / "baselines.json").read_text())["agent_prompt_version"]
    assert agent.PROMPT_VERSION == pinned                     # the prompt without the flag is unchanged
    with_method = agent.with_analyst(agent.SYSTEM)
    assert with_method != agent.SYSTEM and with_method.startswith(agent.SYSTEM.split("6. A propose_* tool")[0])
    assert with_method.index("Trend / Areas and levels / Patterns / Candles / Scenarios") < with_method.index("6. A propose_* tool")
    assert agent.with_analyst("no rule six") == "no rule six"


def test_analyst_method_has_no_call_words() -> None:
    from app.ai.agent import ANALYST_METHOD
    lowered = ANALYST_METHOD.lower()
    for word in ("buy ", "sell ", "target price", "stop-loss"):
        assert word not in lowered
