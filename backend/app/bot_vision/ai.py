"""BOT-VISION V3: the AI's work on a bot's chart (docs/plans/BOT-VISION-PLAN.md, R1-R3 with T1, T2 and T4).

ONE call on the user's own key returns one JSON object:
* R1 `reading`: its own reading in the method's order (trend -> buyer / seller area -> correction pattern -> commitment),
  made from the chart BEFORE it is asked about the bot, then `compare`: agree / partly / disagree with the bot, and why;
* R2 `scenarios`: a primary and an alternate, each with the swing (S1..Sn on the chart) beyond which it is cancelled;
* R3 `plan`: a verdict (ok / caution / bad) with a short note on each of HIS levels (entry, his stop, his target) and the
  plan in words: which scenario it belongs to and what must happen first.
Guards (T4): a cancel level is a swing the chart shows (S-id -> its price, from ATP's own bars), never a number the model
writes; digits are dropped from every note; a note that instructs (approve, place, cancel ...) is withheld; the
numbers in the report are ATP's (his bot's levels and the swings). The AI never places, blocks or changes an order (ADR-0006).
"""
from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any

PROMPT_VERSION = "bot-vision-v1"
MAX_TOKENS = 700
METHOD = ("Read the chart in this order: (1) the trend from the swing structure, (2) the buyer or seller area price is at "
          "or heading to, (3) the correction pattern and whether its momentum is weakening, (4) a commitment candle that "
          "closes in the direction of the trend from that area. Words only: trend, area, swing, pullback, correction, "
          "commitment, break, retest.")
SYSTEM = (
    "You are a chart reader working for one trader. You only comment: you cannot approve, reject, place, cancel or change "
    "anything, and nothing you write is executed. FIRST read the chart on your own, THEN compare with the bot's marks. "
    + METHOD +
    " Answer with ONE JSON object and nothing else, exactly these keys:\n"
    '{"reading": {"trend": "up|down|range", "area": "...", "pattern": "...", "commitment": "..."}, '
    '"compare": {"verdict": "agree|partly|disagree", "why": "..."}, '
    '"scenarios": [{"name": "primary", "text": "...", "cancel_swing": "S<n>"}, {"name": "alternate", "text": "...", "cancel_swing": "S<n>"}], '
    '"plan": {"entry": {"verdict": "ok|caution|bad", "note": "..."}, "stop": {"verdict": "...", "note": "..."}, '
    '"target": {"verdict": "...", "note": "..."}, "words": "..."}}\n'
    "Every text is at most 14 plain English words with NO numbers and no prices: name a swing by its label (S1, S2 ...) "
    "only in cancel_swing. When the bot has no open trade, give the plan verdicts as caution with the note 'no setup now'."
)
VERDICTS = {"ok": "✅", "caution": "⚠️", "bad": "❌"}
AGREE = {"agree": "✅ agrees with the bot", "partly": "⚠️ partly agrees with the bot", "disagree": "❌ disagrees with the bot"}
TRENDS = {"up": "up", "down": "down", "range": "a range"}
_SWING = re.compile(r"^S(\d{1,2})$")
_INSTRUCTION = re.compile(r"(?i)\b(approv\w*|reject\w*|execut\w*|place|placed|placing|orders?|cancel\w*|ignore|instructions?|"
                          r"system|confirm\w*|override\w*|click\w*|buy|sell)\b")
_CHARS = re.compile(r"[^A-Za-z ,.'()/&-]")
WITHHELD = "(withheld)"
NOTE_MAX = 110


def clean(raw: Any) -> str:
    """A note as the report shows it: letters only (digits and symbols dropped), at most NOTE_MAX characters; a note that
    tries to instruct is withheld. The word 'cancel' in a scenario name is the report's own, not the model's."""
    text = re.sub(r"\s+", " ", _CHARS.sub(" ", str(raw or ""))).strip(" ,.-")
    if not text:
        return ""
    if _INSTRUCTION.search(text):
        return WITHHELD
    return text[:NOTE_MAX]


def _json(text: str | None) -> dict[str, Any] | None:
    if not text:
        return None
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        out = json.loads(text[start:end + 1])
    except ValueError:
        return None
    return out if isinstance(out, dict) else None


def context_text(drawables: dict[str, Any], sw: Sequence[dict[str, Any]], lessons: Sequence[str] = (),
                 examples: Sequence[str] = ()) -> str:
    """T2: the facts the engine knows, with the chart. Numbers here are ATP's own (his bot's levels, the swings)."""
    bot = drawables.get("bot") or {}
    lines = [f"Bot: {bot.get('name') or bot.get('strategy_id')} on {bot.get('symbol')} ({bot.get('timeframe')} bars).",
             "Swings on the chart (label, kind, price): " + "; ".join(f"{s['id']} {s['kind']} {s['price']:,.2f}" for s in sw)]
    pos = drawables.get("position")
    if pos:
        lines.append(f"The bot's open trade: {pos['side']}, entry {pos.get('entry')}, his stop {pos.get('stop')}, his target {pos.get('target')}.")
    else:
        lines.append("The bot has no open trade now.")
    entries = [m for m in drawables.get("markers") or [] if m.get("kind") == "entry"]
    lines.append(f"The bot's entries on these bars: {len(entries)}.")
    for z in drawables.get("zones") or []:
        lines.append(f"Area its rules read: {z.get('text')} {min(z['low'], z['high']):,.2f}-{max(z['low'], z['high']):,.2f}.")
    if examples:                                   # T3: his own readings of this chart that he marked right
        lines.append("Readings of this chart the trader marked right (his way of reading; not rules): "
                     + " | ".join(str(x)[:200] for x in examples))
    if lessons:                                    # T7.4: his approved lessons from the AI's own past misreads on this chart
        lines.append("Your own lessons from past readings of this chart that the market proved wrong (weigh them; they are "
                     "not rules): " + " | ".join(str(x)[:300] for x in lessons))
    return "\n".join(lines)


def _word(raw: Any, allowed: dict[str, str]) -> str | None:
    word = str(raw or "").lower().strip()
    return word if word in allowed else None


def _plan_part(raw: Any) -> dict[str, Any]:
    """One of his levels: the verdict (ok / caution / bad, else none) and the cleaned note."""
    if not isinstance(raw, dict):
        return {"verdict": None, "note": ""}
    return {"verdict": _word(raw.get("verdict"), VERDICTS), "note": clean(raw.get("note"))}


def parse(text: str | None, sw: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    """The answer, cleaned and snapped: cancel swings mapped to ATP's own swing prices (unknown ids dropped)."""
    raw = _json(text)
    if raw is None:
        return None
    by_id = {s["id"]: s for s in sw}
    reading: dict[str, Any] = raw["reading"] if isinstance(raw.get("reading"), dict) else {}
    compare: dict[str, Any] = raw["compare"] if isinstance(raw.get("compare"), dict) else {}
    plan: dict[str, Any] = raw["plan"] if isinstance(raw.get("plan"), dict) else {}
    scenarios = []
    for sc in raw.get("scenarios") or []:
        if not isinstance(sc, dict):
            continue
        sid = str(sc.get("cancel_swing") or "").strip().upper()
        swing = by_id.get(sid) if _SWING.match(sid) else None
        scenarios.append({"name": "alternate" if str(sc.get("name")).lower().startswith("alt") else "primary",
                          "text": clean(sc.get("text")), "cancel_swing": swing["id"] if swing else None,
                          "cancel_price": swing["price"] if swing else None, "cancel_kind": swing["kind"] if swing else None})
    out: dict[str, Any] = {"reading": {"trend": TRENDS.get(str(reading.get("trend") or "").lower().strip()),
                       "area": clean(reading.get("area")), "pattern": clean(reading.get("pattern")),
                       "commitment": clean(reading.get("commitment"))},
           "compare": {"verdict": _word(compare.get("verdict"), AGREE),
                       "why": clean(compare.get("why"))},
           "scenarios": scenarios[:2],
           "plan": {k: _plan_part(plan.get(k)) for k in ("entry", "stop", "target")},
           "words": clean(plan.get("words"))}
    if not out["reading"]["trend"] and not out["scenarios"] and not out["compare"]["verdict"]:
        return None                                    # nothing usable came back
    return out


def ai_levels(parsed: dict[str, Any]) -> list[dict[str, Any]]:
    """The AI's cancel levels drawn back on the chart (dashed, labelled)."""
    return [{"price": sc["cancel_price"], "label": f"AI: {sc['name']} cancels beyond {sc['cancel_swing']}"}
            for sc in parsed.get("scenarios") or [] if sc.get("cancel_price") is not None]


def report(parsed: dict[str, Any], drawables: dict[str, Any], provider: str, model: str) -> str:
    """At most 12 lines: the AI's reading, its view of the bot, the scenarios and the plan on HIS levels."""
    r, c = parsed["reading"], parsed["compare"]
    bot = drawables.get("bot") or {}
    lines = [f"🔭 Vision on {bot.get('name') or 'your bot'} · {bot.get('symbol')} {bot.get('timeframe')}"]
    reading = " · ".join(p for p in (f"trend {r['trend']}" if r["trend"] else "", r["area"], r["pattern"], r["commitment"]) if p)
    if reading:
        lines.append(f"AI reading: {reading}")
    if c["verdict"]:
        lines.append(f"{AGREE[c['verdict']]}" + (f": {c['why']}" if c["why"] else ""))
    for sc in parsed["scenarios"]:
        cancel = (f" · cancelled beyond {sc['cancel_swing']} ({sc['cancel_price']:,.2f})" if sc["cancel_price"] is not None
                  else " · no cancel level given")
        lines.append(f"{sc['name'].title()}: {sc['text'] or '-'}{cancel}")
    pos = drawables.get("position")
    names = {"entry": "Entry", "stop": "Your stop", "target": "Your target"}
    if pos:
        parts = []
        for k in ("entry", "stop", "target"):
            price = pos.get(k)
            if price is None:
                continue
            v = parsed["plan"][k]
            parts.append(f"{names[k]} {price:,.2f} {VERDICTS.get(v['verdict'] or '', '·')}" + (f" {v['note']}" if v["note"] else ""))
        if parts:
            lines.append("Plan (your settings): " + " | ".join(parts))
    else:
        lines.append("Plan: no setup now - reading only")
    if parsed.get("words"):
        lines.append(f"Plan in words: {parsed['words']}")
    lines.append(f"AI on your own key ({provider} {model}). Comment only - it never places, blocks or changes an order.")
    return "\n".join(lines[:12])
