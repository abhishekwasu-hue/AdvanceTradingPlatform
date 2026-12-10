"""BOT-VISION V3: the server chart of a bot's drawables (the image the AI reads and Telegram shows).

Drawn with the study renderer (app/study/chart.py) from AiAlgoDesk's own closed bars - never a browser screenshot, so what the
AI sees is exactly what the bot read. The swings are numbered S1..Sn on the chart and listed with their prices in the
AI's context (T2); the AI may name a swing, never a number of its own (T4). The AI's scenario cancel levels are drawn
back on the same chart as dashed lines ("the AI-annotated chart").
"""
from __future__ import annotations

import io
from collections.abc import Sequence
from datetime import datetime
from typing import Any

PNG_W, PNG_H = 1600, 900
SWING_WIDTH = 3                 # bars on each side that make a swing on this chart (display + the AI's list only)
MAX_SWINGS = 12


def _epoch(iso: str | None) -> float | None:
    if not iso:
        return None
    return datetime.fromisoformat(str(iso)).timestamp()


def swings(bars: Sequence[dict[str, Any]], width: int = SWING_WIDTH, limit: int = MAX_SWINGS) -> list[dict[str, Any]]:
    """The newest confirmed swing highs / lows (closed bars; a swing needs `width` bars on each side), numbered from the
    oldest shown: [{id: "S1", kind: "high"|"low", t, price}]. Equal extremes: the later bar."""
    out: list[dict[str, Any]] = []
    for i in range(width, len(bars) - width):
        hi, lo = bars[i]["high"], bars[i]["low"]
        window = bars[i - width:i + width + 1]
        if hi is not None and hi >= max(b["high"] for b in window) and all(b["high"] < hi for b in bars[i + 1:i + width + 1]):
            out.append({"kind": "high", "t": bars[i]["t"], "price": float(hi)})
        elif lo is not None and lo <= min(b["low"] for b in window) and all(b["low"] > lo for b in bars[i + 1:i + width + 1]):
            out.append({"kind": "low", "t": bars[i]["t"], "price": float(lo)})
    out = out[-limit:]
    for k, s in enumerate(out, start=1):
        s["id"] = f"S{k}"
    return out


def render(drawables: dict[str, Any], *, sw: Sequence[dict[str, Any]] = (), ai_levels: Sequence[dict[str, Any]] = (),
           title: str = "") -> bytes:
    """PNG of the bot's bars with its marks, the numbered swings and (after the AI answered) its cancel levels."""
    from PIL import Image, ImageDraw

    from app.study import fonts
    from app.study.chart import render_chart
    from app.study.palette import palette
    pal = palette()
    bars = [[_epoch(b["t"]), b["open"], b["high"], b["low"], b["close"], 0] for b in drawables.get("bars") or []
            if b.get("t") and None not in (b.get("open"), b.get("high"), b.get("low"), b.get("close"))]
    times = [b[0] for b in bars]
    first = times[0] if times else None
    lift = (max((b[2] for b in bars), default=0) - min((b[3] for b in bars), default=0)) * .012   # a label sits just above its line
    areas = [{"low": min(z["low"], z["high"]), "high": max(z["low"], z["high"]),
              "label": "" if any(w in str(z.get("text", "")).lower() for w in ("buyer", "seller")) else (z.get("text") or "Area"),
              "role": "demand" if "buyer" in str(z.get("text", "")).lower() else "supply" if "seller" in str(z.get("text", "")).lower() else None}
             for z in drawables.get("zones") or [] if z.get("low") is not None and z.get("high") is not None]
    colours = {"stop": "#dc2626", "target": "#16a34a", "entry": "#64748b", "level": "#64748b"}
    drawings: list[dict[str, Any]] = []
    for lv in drawables.get("levels") or []:
        if lv.get("price") is None or lv.get("pane", "price") != "price":
            continue
        drawings.append({"kind": "hline", "anchors": [{"p": lv["price"]}], "style": {"color": colours.get(lv.get("kind"), "#64748b"), "width": 2}})
        if first is not None:
            drawings.append({"kind": "text", "anchors": [{"t": first, "p": lv["price"] + lift}], "text": f"{lv['text']} {lv['price']:,.2f}",
                             "style": {"color": colours.get(lv.get("kind"), "#64748b")}})
    for m in drawables.get("markers") or []:
        t = _epoch(m.get("t"))
        if t is None or first is None or t < first:
            continue
        at = min(times, key=lambda x: abs(x - t))
        bar = bars[times.index(at)]
        up = (m.get("kind") == "exit") == (m.get("side") == "short")
        drawings.append({"kind": "text", "anchors": [{"t": at, "p": bar[3] if up else bar[2]}], "text": str(m.get("text") or ""),
                         "style": {"color": "#16a34a" if up else "#dc2626"}})
    for lv in ai_levels:
        drawings.append({"kind": "hline", "anchors": [{"p": lv["price"]}], "style": {"color": "#7c3aed", "width": 2, "line": "dashed"}})
        if first is not None:
            drawings.append({"kind": "text", "anchors": [{"t": first, "p": lv["price"] + lift}], "text": str(lv["label"]), "style": {"color": "#7c3aed"}})
    chart = {"bars": bars, "tf": str((drawables.get("bot") or {}).get("timeframe") or ""), "reason": drawables.get("reason") or "no bars",
             "swings": [{"time": _epoch(s["t"]), "price": s["price"], "kind": s["kind"].upper(), "label": s["id"]} for s in sw]}
    img, _ = render_chart(chart, areas=areas, drawings=drawings, protected=None, reference=None, pal=pal, width=PNG_W, height=PNG_H,
                          font_px=18)
    if title:
        head = 44
        canvas = Image.new("RGB", (PNG_W, PNG_H + head), pal.background)
        ImageDraw.Draw(canvas).text((16, 10), title, font=fonts.regular(22), fill=pal.text)
        canvas.paste(img, (0, head))
        img = canvas
    buf = io.BytesIO()
    img.save(buf, format="PNG", compress_level=9, optimize=False)
    return buf.getvalue()
