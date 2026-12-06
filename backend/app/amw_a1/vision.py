"""AMW-BOT B8 (owner 4 Dec: "Amw A1 1day, 1 hr, 15 minute chart telegram war aale pahijet, vision AI, through"): each new
AMW A1 signal sends three charts - Daily, 1H and 15M, each with the AMW A1 engine's own drawing - through Vision AI to
the bot user's own Telegram chat.

`enqueue_signals` (the trading worker, each cycle; rows only, no network): for every AMW A1 signal written within
FRESH_FOR (the runner's dedupe rows, `amw_a1_bot.DEDUPE`), one `vision_reports` row, subject `amw_charts`, for the bot's
runner user, keyed by the signal - written once, never twice. Only while the bot is on for his organisation
(`chart.bot_on`) and his Vision is on with its Telegram channel on (his own Vision settings: the switch). An older
signal is never queued (no flood of old charts after a deploy).

`audit` (the Vision drain, app/ai/vision_audit._audit): for each of TIMEFRAMES -
1. the AMW A1 drawing of that chart (`chart.layer`: the same read as the chart's AMW A1 layer - his bars, as of the last
   closed bar of that timeframe, nothing after it; a timeframe the engine does not read is said, not drawn);
2. a server PNG of his own closed bars with that drawing (`render`, the study renderer - never a browser screenshot);
3. ONE Vision call on HIS key with the chart (the same gate as every Vision call: Vision on, his key, his caps); the
   answer is a reading in structure words with a verdict on the drawing (agrees / unsure / disagrees); digits and any
   instruction are dropped (`bot_vision.ai.clean`), a reading with buy / sell / target / stop words is withheld;
4. the photo + caption to his own linked private chat (`vision_audit` delivery rules). Without a key or with the cap
   reached, the chart still goes, with the plain reason instead of the AI reading (BOT-VISION-Q1 default).
Information only: nothing here places, blocks or changes an order or an exit (ADR-0004 / ADR-0006); the signal and the
bot's order path never wait for it.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

KIND = "amw_charts"
TIMEFRAMES: tuple[str, ...] = ("1d", "1h", "15m")
TF_WORDS = {"1d": "Daily", "1h": "1H", "15m": "15M"}
FRESH_FOR = timedelta(minutes=30)          # a signal older than this (by when it was written) is not queued
STALE_AFTER = timedelta(minutes=45)        # a row not audited within this is closed (the charts have moved on)
PROMPT_VERSION = "amw-charts-v1"
MAX_TOKENS = 400
EST_INPUT_TOKENS, EST_OUTPUT_TOKENS = 2000, 400
PNG_W, PNG_H = 1600, 900
VERDICTS = {"agree": "✅", "unsure": "⚠️", "disagree": "❌"}
COLOURS = {"wave": "#2563eb", "wave_alt": "#94a3b8", "fib": "#a855f7", "channel": "#0891b2", "triangle": "#d97706",
           "setup": "#7c3aed", "structure": "#64748b", "divergence": "#db2777"}
LEFT_OUT = ("trade_entry", "trade_stop", "trade_target")     # the bot's own levels are not part of the chart reading
# Owner G0 round 2b (6 Dec, DECISIONS): the coded AMW A1 engine stays in SHADOW - its signals are stored (the runner's
# dedupe rows), never sent; the vision analyst (app/amw_vision) is the live AMW A1 path. While SHADOW is True nothing is
# queued here, so no coded-engine chart reaches Telegram. Set it to False only on the owner's words.
SHADOW = True

SYSTEM = (
    "You read one price chart image. The chart shows candles and the marks of a rule-based strategy: an Elliott Wave "
    "count (labels such as 1-5 and A-C, a '?' means not yet confirmed), demand and supply areas (green / red boxes), "
    "Fibonacci levels, channels and triangles. Read the chart yourself and say whether the drawn count and areas fit "
    "what the candles show. Use structure words only: trend, swing, wave, area, pullback, correction, commitment. Never "
    "write buy, sell, entry, exit, target, stop or any instruction; never write a number. Answer with one JSON object: "
    '{"verdict": "agree" | "unsure" | "disagree", "reading": "<at most 3 short sentences>", "note": "<what does not fit, '
    'or empty>"}'
)


# --- queueing (the trading worker) -----------------------------------------------------------------------------------

def subject_key(signal_key: str) -> str:
    return "amw:" + hashlib.sha256(signal_key.encode()).hexdigest()[:40]


async def _runner_user(session: AsyncSession, tenant_id: int) -> int | None:
    from app.amw_a1 import chart
    raw = await chart.stored_settings(session, tenant_id) or {}
    uid = raw.get("user_id")
    return int(uid) if isinstance(uid, int) or (isinstance(uid, str) and uid.isdigit()) else None


async def wants(session: AsyncSession, user: Any) -> bool:
    """His own switch: Vision on with its Telegram channel on."""
    from app.db.models import UserVisionPrefsRecord
    prefs = await session.scalar(select(UserVisionPrefsRecord).where(UserVisionPrefsRecord.user_id == user.id))
    return bool(prefs is not None and prefs.enabled and prefs.channel_telegram)


async def enqueue_signals(session: AsyncSession, now: datetime | None = None) -> int:
    """Rows only, no network (see the module text). Returns how many rows it added; commits. Nothing while SHADOW."""
    if SHADOW:
        return 0
    from app.ai import vision_audit as VA
    from app.amw_a1 import chart
    from app.db.models import RuntimeCounterRecord, VisionReportRecord
    from app.workers.amw_a1_bot import DEDUPE
    now = (now or datetime.now(UTC)).astimezone(UTC)
    rows = list(await session.scalars(select(RuntimeCounterRecord).where(RuntimeCounterRecord.name == DEDUPE,
                                                                         RuntimeCounterRecord.updated_at >= now - FRESH_FOR)))
    added = 0
    for row in rows:
        try:
            internal = json.loads(row.value or "{}")
        except ValueError:
            continue
        tenant = internal.get("tenant_id")
        if not isinstance(tenant, int) or not await chart.bot_on(session, tenant):
            continue
        uid = await _runner_user(session, tenant)
        user = await VA._active_member(session, uid, tenant) if uid is not None else None
        if user is None or not await wants(session, user):
            continue
        key = subject_key(str(row.key))
        if await session.scalar(select(VisionReportRecord.id).where(VisionReportRecord.user_id == user.id,
                                                                    VisionReportRecord.subject_key == key)) is not None:
            continue
        session.add(VisionReportRecord(tenant_id=tenant, user_id=user.id, subject_kind=KIND, subject_key=key,
                                       symbol=str(internal.get("shown") or internal.get("symbol") or "")[:40],
                                       exchange=str(internal.get("exchange") or "NSE")[:10],
                                       timeframe=",".join(TIMEFRAMES)[:10], status=VA.STATUS_PENDING))
        added += 1
    await session.commit()
    return added


# --- the chart ---------------------------------------------------------------------------------------------------------

def _epoch(iso: str | None) -> float | None:
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp() if iso else None
    except ValueError:
        return None


def drawings_of(drawables: Sequence[Mapping[str, Any]], first: float | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(areas, drawings) for the study renderer from the layer's drawables: boxes -> areas / rectangles, polylines ->
    joined trendlines, lines -> trendlines, levels -> horizontal lines, labels / markers -> text. Pure."""
    areas: list[dict[str, Any]] = []
    out: list[dict[str, Any]] = []
    for d in drawables:
        concept = str(d.get("concept") or "")
        if concept in LEFT_OUT:
            continue
        pts = [(_epoch(p.get("at")), p.get("price")) for p in d.get("points") or ()]
        pts = [(t, float(p)) for t, p in pts if t is not None and isinstance(p, (int, float)) and (first is None or t >= first)]
        if not pts:
            continue
        colour = COLOURS.get(concept, "#64748b")
        style = {"color": colour, "width": 2, **({"line": "dashed"} if d.get("style") in ("projected", "dashed") else {})}
        kind = d.get("kind")
        label = str(d.get("label") or "")
        if concept in ("zone_demand", "zone_supply") and len(pts) >= 2:
            prices = [p for _, p in pts]
            areas.append({"low": min(prices), "high": max(prices), "label": "",
                          "role": "demand" if concept == "zone_demand" else "supply"})
        elif kind == "box" and len(pts) >= 2:
            (t0, p0), (t1, p1) = pts[0], pts[-1]
            out.append({"kind": "rectangle", "anchors": [{"t": t0, "p": p0}, {"t": t1, "p": p1}], "style": style})
        elif kind in ("polyline", "line") and len(pts) >= 2:
            for (t0, p0), (t1, p1) in zip(pts, pts[1:]):
                out.append({"kind": "trendline", "anchors": [{"t": t0, "p": p0}, {"t": t1, "p": p1}], "style": style})
        elif kind == "level":
            out.append({"kind": "hline", "anchors": [{"p": pts[0][1]}], "style": style})
        if label and kind in ("label", "marker", "box", "level"):
            t, p = pts[-1] if kind != "level" else ((first or pts[0][0]), pts[0][1])
            out.append({"kind": "text", "anchors": [{"t": t, "p": p}], "text": label[:24], "style": {"color": colour}})
    return areas, out


def render(bars: Sequence[Mapping[str, Any]], drawables: Sequence[Mapping[str, Any]], *, tf: str, title: str) -> bytes:
    """PNG of his closed bars with the AMW A1 drawing of this timeframe."""
    from PIL import Image, ImageDraw

    from app.study import fonts
    from app.study.chart import render_chart
    from app.study.palette import palette
    pal = palette()
    rows = [[_epoch(b.get("t")), b["open"], b["high"], b["low"], b["close"], 0] for b in bars
            if b.get("t") and None not in (b.get("open"), b.get("high"), b.get("low"), b.get("close"))]
    first = rows[0][0] if rows else None
    areas, drawings = drawings_of(drawables, first)
    img, _ = render_chart({"bars": rows, "tf": tf, "reason": "no bars", "swings": []}, areas=areas, drawings=drawings,
                          protected=None, reference=None, pal=pal, width=PNG_W, height=PNG_H, font_px=18)
    head = 44
    canvas = Image.new("RGB", (PNG_W, PNG_H + head), pal.background)
    ImageDraw.Draw(canvas).text((16, 10), title, font=fonts.regular(22), fill=pal.text)
    canvas.paste(img, (0, head))
    buf = io.BytesIO()
    canvas.save(buf, format="PNG", compress_level=9, optimize=False)
    return buf.getvalue()


# --- the AI's answer ---------------------------------------------------------------------------------------------------

def user_text(symbol: str, tf: str, drawables: Sequence[Mapping[str, Any]]) -> str:
    labels = [str(d["label"]) for d in drawables if d.get("concept") == "wave" and d.get("label")][-12:]
    parts = sorted({str(d.get("concept")) for d in drawables if d.get("concept") not in LEFT_OUT})
    return (f"Chart: {symbol}, {TF_WORDS.get(tf, tf)} candles, closed bars only.\n"
            f"Drawn parts: {', '.join(parts) or 'none'}.\nWave labels in drawing order: {' '.join(labels) or 'none'}.")


def parse(text: str | None) -> dict[str, str] | None:
    """{verdict mark, reading, note} or None when the answer cannot be read. Digits / instructions dropped; a reading with
    call words is withheld (signals, not advice)."""
    from app.bot_vision.ai import WITHHELD, clean
    from app.signals.language import call_words
    if not text:
        return None
    match = re.search(r"\{.*\}", text, re.DOTALL)
    try:
        raw = json.loads(match.group(0)) if match else None
    except ValueError:
        raw = None
    if not isinstance(raw, dict):
        return None
    mark = VERDICTS.get(str(raw.get("verdict") or "").strip().lower())
    if mark is None:
        return None
    out = {"verdict": mark}
    for field in ("reading", "note"):
        value = clean(raw.get(field))
        out[field] = WITHHELD if value and call_words(value) else value
    return out


def caption(symbol: str, tf: str, parsed: dict[str, str] | None, why: str | None) -> str:
    from app.ai import vision_audit as VA
    head = f"AMW A1 · {symbol} {TF_WORDS.get(tf, tf)}"
    if parsed is None:
        return f"{head}\nVision: {why or 'no reading'}"[:VA.CAPTION_MAX]
    lines = [f"{head} · Vision {parsed['verdict']}", parsed.get("reading") or ""]
    if parsed.get("note"):
        lines.append(f"Note: {parsed['note']}")
    return "\n".join(x for x in lines if x)[:VA.CAPTION_MAX]


# --- one row (the Vision drain) ------------------------------------------------------------------------------------------

async def audit(session: AsyncSession, row: Any, *, client: Any = None, telegram: Any = None, now: datetime | None = None,
                frames: Mapping[str, Any] | None = None, layers: Mapping[str, Any] | None = None) -> None:
    """One `amw_charts` row: three charts, three Vision calls on his key, three photos. `frames` / `layers` (tests)
    replace the store read and the engine read per timeframe."""
    from app.ai import byok, pricing
    from app.ai import vision_audit as VA
    from app.amw_a1 import chart
    from app.bot_vision.drawables import bars_of, load_frame
    from app.db.models import User
    now = (now or datetime.now(UTC)).astimezone(UTC)
    owner = await session.get(User, row.user_id)
    if owner is None or owner.tenant_id != row.tenant_id:
        VA._finish(row, VA.STATUS_SKIPPED, reason="user not available")
        return
    created = row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=UTC)
    if now - created > STALE_AFTER:
        VA._finish(row, VA.STATUS_SKIPPED, reason="request too old")
        return
    prefs = await byok.get_prefs(session, owner)
    if prefs is None or not prefs.enabled:
        VA._finish(row, VA.STATUS_SKIPPED, reason=byok.REASON_VISION_OFF)
        return
    keys = await byok.list_keys(session, owner)
    provider = byok.active_provider(prefs, keys)
    model = byok.effective_model(next((k for k in keys if k.provider == provider), None), provider) if provider else ""
    row.provider, row.model = provider, (model or None)
    symbol, exchange = str(row.symbol), str(row.exchange or "NSE")
    lines: list[str] = []
    cost_total, sent, any_ok, last_png = 0.0, 0, False, None
    for tf in TIMEFRAMES:
        layer = (layers or {}).get(tf) or await chart.layer(session, owner, symbol, exchange, tf, now)
        if layer.get("reason") or not layer.get("on"):
            lines.append(f"{TF_WORDS[tf]}: {layer.get('reason') or 'not available'}")
            continue
        if frames is not None and tf in frames:
            frame, why = frames[tf], None
        else:
            from app.ai.tools.copilot import lake_key
            frame, why = await load_frame(session, owner, lake_key(symbol), exchange, tf, now)
        bars = bars_of(frame) if why is None else []
        if not bars:
            lines.append(f"{TF_WORDS[tf]}: {why or 'no bars'}")
            continue
        drawables = layer.get("drawables") or []
        png = render(bars, drawables, tf=tf, title=f"AMW A1 · {symbol} {TF_WORDS[tf]} · Vision")
        last_png = png
        parsed: dict[str, str] | None = None
        why_not: str | None = None
        estimate = (pricing.cost_usd(provider, model, input_tokens=EST_INPUT_TOKENS, output_tokens=EST_OUTPUT_TOKENS).amount
                    if provider else 0.0)
        allowed, reason = await byok.byok_allowed(session, owner.id, provider, now=now, estimate_usd=estimate)
        if provider is None:
            why_not = byok.REASON_NO_KEY
        elif not allowed:
            why_not = reason
        else:
            text, error, cost = await VA._call_provider(session, row, owner, provider, model, None, png, client=client, now=now,
                                                        system=SYSTEM, user_text=user_text(symbol, tf, drawables),
                                                        max_tokens=MAX_TOKENS, prompt_version=PROMPT_VERSION)
            cost_total += float(cost or 0.0)
            parsed = None if error is not None else parse(text)
            why_not = error if error is not None else (None if parsed is not None else "the answer could not be read")
        any_ok = any_ok or parsed is not None
        cap = caption(symbol, tf, parsed, why_not)
        lines.append(cap)
        await VA._deliver_telegram(session, row, owner, prefs, png, cap, telegram)
        sent += int(row.telegram_status == "sent")
    row.cost_usd = cost_total
    if last_png is not None:
        row.image_sha256 = hashlib.sha256(last_png).hexdigest()      # what was drawn last; the images are not kept
    report = "\n\n".join(lines)
    if last_png is None:
        VA._finish(row, VA.STATUS_SKIPPED, reason="no chart could be drawn", report=report)
    else:
        VA._finish(row, VA.STATUS_OK if any_ok else VA.STATUS_SKIPPED, reason=None if any_ok else "no Vision reading",
                   report=report)
    if last_png is not None:
        row.telegram_status = "sent" if sent else (row.telegram_status or "none")


__all__ = ["KIND", "TIMEFRAMES", "SYSTEM", "subject_key", "wants", "enqueue_signals", "drawings_of", "render", "user_text",
           "parse", "caption", "audit"]
