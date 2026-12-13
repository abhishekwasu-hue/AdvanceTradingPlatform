"""VISION LIVE addendum 7 (owner): the entry watch - classic candle patterns (Nison) on CLOSED 5m bars, found by code (no AI).

Bullish (buy plans): hammer, bullish engulfing, piercing pattern, morning star (doji star included), tweezer bottom.
Bearish (sell plans): shooting star, bearish engulfing, dark cloud cover, evening star (doji star included), tweezer top.
Criteria (owner, after Nison); every number is an owner setting (`Thresholds`, defaults below):
- hammer / shooting star: a small real body at the top / bottom of the bar's range, the long shadow >= `shadow_ratio` x the
  real body, little or no opposite shadow, after a decline / rise;
- engulfing: the real body wraps the prior real body of the opposite colour;
- piercing: opens below the prior close (or low) and closes more than `pierce_pct` % into the prior black body, below its open
  (dark cloud cover: the mirror);
- morning / evening star: a long body, then a small body (or doji) beyond it, then a long opposite body closing more than
  `star_close_pct` % into the first body;
- tweezer bottom / top: two bars with the same low / high (within `tweezer_pct` % of price), the second of the plan's colour.
"After a decline / rise": the close before the pattern is below / above the close `trend_bars` bars earlier.
Nothing here decides a trade: an event only queues a CHECK read, the model judges it."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from typing import Any

BULLISH = ("hammer", "bullish engulfing", "piercing pattern", "morning star", "morning doji star", "tweezer bottom")
BEARISH = ("shooting star", "bearish engulfing", "dark cloud cover", "evening star", "evening doji star", "tweezer top")


@dataclass(frozen=True)
class Thresholds:
    shadow_ratio: float = 2.0          # owner: the long shadow at least 2x the real body
    small_body_pct: float = 35.0       # a small real body: at most this % of the bar's range
    opposite_shadow_pct: float = 10.0  # little or no opposite shadow: at most this % of the bar's range
    long_body_pct: float = 60.0        # a long body: at least this % of the bar's range
    doji_pct: float = 10.0             # a doji: the real body at most this % of the bar's range
    pierce_pct: float = 50.0           # owner: piercing / dark cloud close more than 50 % into the prior body
    star_close_pct: float = 50.0       # the third star bar closes more than this % into the first body
    tweezer_pct: float = 0.02          # the same low / high: within this % of price
    trend_bars: int = 3                # the decline / rise before the pattern: close vs the close this many bars earlier

    @classmethod
    def of(cls, raw: Any) -> Thresholds:
        """The owner's numbers (a dict of positive values); a missing / bad value = the default."""
        d, out = cls(), {}
        for f in fields(cls):
            v = (raw or {}).get(f.name) if isinstance(raw, Mapping) else None
            try:
                x = f.type == "int" and int(v) or float(v)
            except (TypeError, ValueError):
                x = None
            out[f.name] = x if x is not None and x > 0 else getattr(d, f.name)
        return cls(**out)


def _o(b: Mapping[str, Any]) -> tuple[float, float, float, float]:
    return float(b["open"]), float(b["high"]), float(b["low"]), float(b["close"])


def _rng(b) -> float:
    o, h, lo, c = _o(b)
    return h - lo


def _body(b) -> float:
    o, h, lo, c = _o(b)
    return abs(c - o)


def _up(b) -> bool:
    o, h, lo, c = _o(b)
    return c > o


def _down(b) -> bool:
    o, h, lo, c = _o(b)
    return c < o


def _pct(x: float, of: float) -> float:
    return 100.0 * x / of if of > 0 else 0.0


def _trend(bars: Sequence[Mapping[str, Any]], i: int, t: Thresholds, down: bool) -> bool:
    """The decline (down) / rise before bar i: the close of bar i-1 vs the close `trend_bars` bars before it."""
    a, b = i - 1, i - 1 - int(t.trend_bars)
    if b < 0:
        return False
    ca, cb = float(bars[a]["close"]), float(bars[b]["close"])
    return ca < cb if down else ca > cb


def _hammer(b, t: Thresholds, bull: bool) -> bool:
    o, h, lo, c = _o(b)
    r, body = h - lo, abs(c - o)
    if r <= 0 or _pct(body, r) > t.small_body_pct:
        return False
    top, bottom = max(o, c), min(o, c)
    long_shadow, opposite = (bottom - lo, h - top) if bull else (h - top, bottom - lo)
    return long_shadow >= t.shadow_ratio * max(body, r * 0.01) and _pct(opposite, r) <= t.opposite_shadow_pct


def _engulfing(p, b, bull: bool) -> bool:
    po, _, _, pc = _o(p)
    o, _, _, c = _o(b)
    if bull:
        return _down(p) and _up(b) and o <= pc and c >= po and (o < pc or c > po)
    return _up(p) and _down(b) and o >= pc and c <= po and (o > pc or c < po)


def _piercing(p, b, t: Thresholds, bull: bool) -> bool:
    po, ph, pl, pc = _o(p)
    o, _, _, c = _o(b)
    body = abs(pc - po)
    if body <= 0:
        return False
    if bull:
        return _down(p) and _up(b) and o < pc and c < po and c > pc + body * t.pierce_pct / 100.0
    return _up(p) and _down(b) and o > pc and c > po and c < pc - body * t.pierce_pct / 100.0


def _star(a, s, b, t: Thresholds, bull: bool) -> str | None:
    ao, _, _, ac = _o(a)
    so, _, _, sc = _o(s)
    _, _, _, c = _o(b)
    if _pct(_body(a), _rng(a)) < t.long_body_pct or _pct(_body(b), _rng(b)) < t.long_body_pct:
        return None
    if _pct(_body(s), _rng(s) or 1.0) > t.small_body_pct:
        return None
    first = abs(ac - ao)
    if bull:
        ok = _down(a) and _up(b) and max(so, sc) <= ac and c > ac + first * t.star_close_pct / 100.0
    else:
        ok = _up(a) and _down(b) and min(so, sc) >= ac and c < ac - first * t.star_close_pct / 100.0
    if not ok:
        return None
    doji = _pct(_body(s), _rng(s) or 1.0) <= t.doji_pct
    return ("morning" if bull else "evening") + (" doji star" if doji else " star")


def _tweezer(p, b, t: Thresholds, bull: bool) -> bool:
    _, ph, pl, _ = _o(p)
    _, h, lo, c = _o(b)
    tol = abs(c) * t.tweezer_pct / 100.0
    return (abs(pl - lo) <= tol and _up(b)) if bull else (abs(ph - h) <= tol and _down(b))


def found(bars: Sequence[Mapping[str, Any]], i: int, side: str, t: Thresholds | None = None) -> list[dict]:
    """The patterns of the plan's side ("buy" bullish / "sell" bearish) completed by CLOSED bar i of `bars` (5m, oldest
    first): [{"pattern", "bars": [first, ..., i]}], in the order of the module docstring."""
    t = t or Thresholds()
    bull = str(side).lower().startswith(("buy", "long", "demand", "bull"))
    if not bull and not str(side).lower().startswith(("sell", "short", "supply", "bear")):
        return []
    out: list[dict] = []
    b = bars[i]
    if _rng(b) <= 0:
        return out
    trend = _trend(bars, i, t, down=bull)
    if trend and _hammer(b, t, bull):
        out.append({"pattern": "hammer" if bull else "shooting star", "bars": [i]})
    if i >= 1:
        p = bars[i - 1]
        trend2 = _trend(bars, i - 1, t, down=bull)
        if trend2 and _engulfing(p, b, bull):
            out.append({"pattern": "bullish engulfing" if bull else "bearish engulfing", "bars": [i - 1, i]})
        if trend2 and _piercing(p, b, t, bull):
            out.append({"pattern": "piercing pattern" if bull else "dark cloud cover", "bars": [i - 1, i]})
    if i >= 2:
        name = _star(bars[i - 2], bars[i - 1], b, t, bull) if _trend(bars, i - 2, t, down=bull) else None
        if name:
            out.append({"pattern": name, "bars": [i - 2, i - 1, i]})
    if i >= 1 and _trend(bars, i - 1, t, down=bull) and _tweezer(bars[i - 1], b, t, bull):
        out.append({"pattern": "tweezer bottom" if bull else "tweezer top", "bars": [i - 1, i]})
    return out


def touches(bars: Sequence[Mapping[str, Any]], idx: Sequence[int], low: float, high: float) -> bool:
    """A pattern is "inside" the area / REZ when one of its bars reaches it (a false break back into it included)."""
    lo, hi = min(low, high), max(low, high)
    return any(float(bars[k]["low"]) <= hi and float(bars[k]["high"]) >= lo for k in idx)


__all__ = ["BULLISH", "BEARISH", "Thresholds", "found", "touches"]
