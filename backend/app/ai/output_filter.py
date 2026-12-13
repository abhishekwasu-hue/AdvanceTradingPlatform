"""H-C1 c: the server-side advice and guarantee filter on every LLM text the platform shows.

Three kinds of finding:

* **blocked words** - guarantee words ("guaranteed", "sure-shot", "risk-free", ...) and advice phrasing ("I
  recommend", "you should buy", ...), read on the normalised text (full-width letters, zero-width characters and
  look-alikes undone). The caller treats a blocked reply like a failed grounding check: one retry that names the words,
  then the rule-based text. The LLM's words are never shown.
* **blocked calls** - a trade call aimed at an instrument or a price level (`app/ai/call_detect.py`, which lists what is
  and is not a call): "Sell RELIANCE", "- Buy: RELIANCE", "Buy 25000 CE above 120", "I'd buy RELIANCE", "RELIANCE is a
  buy", an entry / stop / target set across lines, a level with certainty.
* **not plain English** - AiAlgoDesk answers in English only: an AI text with a letter of another script (Devanagari,
  Cyrillic, Greek, CJK, ...), small caps or an accented letter, a combining mark or a hidden character is withheld, never
  read (`call_detect.not_plain_english`, `SCRIPT_LABEL`; fail closed, no per-language pattern lists). The Copilot strategy
  interview's second-language lines are fixed, stored translations (`app/ai/interview.py`), never AI text, and never pass
  here.
* **framed** - a specific call that is not imperative and names no instrument ("One could buy the 25000 CE above 120"):
  the text is kept, with an educational framing line appended (the spec allows framing here).

The word lists are data (`app/ai/data/advice_terms.json`, or the file named by `AI_ADVICE_TERMS_FILE`): English, plus a
fixed `romanised` list of Hinglish advice in Latin script (read always, not per language).
A term right after a negation ("not a recommendation", "never guaranteed") is allowed. Every finding is counted in
`atp_ai_output_filtered_total{kind}` and returned to the caller to show in the response. `blocked_terms` gives the words
only (the support bot's input guard); `findings` gives words and calls (every AI output check).
"""
import json
import logging
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import List, Optional, Pattern, Tuple

log = logging.getLogger(__name__)

DEFAULT_FILE = Path(__file__).resolve().parent / "data" / "advice_terms.json"
# English only (the owner's ruling): the lists hold no Marathi / Hindi (Devanagari) entries; AI output in another script
# is withheld outright (`call_detect.SCRIPT_LABEL`). The fixed `romanised` lists (Hinglish in Latin script) stay: ASCII
# text is not caught by the script check.
_WORD = "\\w"


@dataclass(frozen=True)
class Terms:
    blocked: Pattern
    negated_before: Pattern
    action: Pattern
    framing: dict


@dataclass
class Screened:
    text: str
    blocked: List[str] = field(default_factory=list)
    framed: bool = False

    @property
    def ok(self) -> bool:
        return not self.blocked

    def flags(self) -> dict:
        return {"blocked": self.blocked, "framed": self.framed}


def _alternation(words: List[str]) -> str:
    return "|".join(re.escape(w) for w in sorted({w.strip() for w in words if w.strip()}, key=len, reverse=True))


def _bounded(words: List[str]) -> str:
    return rf"(?<![{_WORD}])(?:{_alternation(words)})(?![{_WORD}])"


@lru_cache(maxsize=4)
def _load(path: str) -> Terms:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    # English plus the fixed romanised (Latin-script Hinglish) entries, read always: they are ASCII, so the
    # not-plain-English check cannot catch them ("RELIANCE abhi kharido, pakka profit hai").
    blocked = [w for kind in ("guarantee", "advice") for part in ("en", "romanised") for w in data.get(kind, {}).get(part, [])]
    neg = data.get("negations", {})
    verbs = data["action_verbs"]["en"]
    # A specific call: an action verb and, in the same clause and within a few words either side, a price, a strike or an
    # option leg ("buy 25000 CE").
    verb = rf"(?<![{_WORD}])(?:{_alternation(verbs)})(?![{_WORD}-])"
    level = rf"(?:(?<![\d,.])\d[\d,]*(?:\.\d+)?|(?<![{_WORD}])(?:CE|PE|call|put)(?![{_WORD}]))"
    action = rf"{verb}[^.!?\n]{{0,40}}?{level}|{level}[^.!?\n]{{0,40}}?{verb}"
    return Terms(blocked=re.compile(_bounded(blocked), re.IGNORECASE),
                 negated_before=re.compile(rf"(?:{_bounded(neg.get('before', []))})(?:\W+[{_WORD}]+){{0,2}}\W*$", re.IGNORECASE),
                 action=re.compile(action, re.IGNORECASE), framing=data["framing"])


def call_terms(text: str) -> List[str]:
    """Trade calls aimed at an instrument (app/ai/call_detect.py), as short labels in order of appearance."""
    from app.ai import call_detect
    return call_detect.detect(text or "", os.environ.get("AI_ADVICE_TERMS_FILE") or str(DEFAULT_FILE))


def terms() -> Terms:
    return _load(os.environ.get("AI_ADVICE_TERMS_FILE") or str(DEFAULT_FILE))


def blocked_terms(text: str) -> List[str]:
    """The guarantee / advice words in `text` that are not negated, lower-cased, in order of appearance (read on the
    normalised text: full-width letters, zero-width characters and look-alikes undone). Words only: the support bot's
    input guard uses this (a how-to question naming a stop or a sell button is not a call); every AI output check uses
    `findings`, which adds the trade calls."""
    from app.ai.call_detect import normalise
    t = terms()
    body = normalise(text or "")
    found: List[str] = []
    for m in t.blocked.finditer(body):
        before = body[max(0, m.start() - 30):m.start()]
        if t.negated_before.search(before):
            continue
        word = m.group(0).lower()
        if word not in found:
            found.append(word)
    return found


def findings(text: str) -> List[str]:
    """Everything that blocks an AI text: the guarantee / advice words and the trade calls aimed at an instrument."""
    found = blocked_terms(text)
    return found + [c for c in call_terms(text) if c not in found]


def is_specific_call(text: str) -> bool:
    """A specific (framed) call: an action verb next to a price, strike or option leg in one sentence - not in status,
    log, backtest, rule ("when <condition>"), how-to or negated text (review of #230, MED6)."""
    from app.ai import call_detect
    L = call_detect.lists(os.environ.get("AI_ADVICE_TERMS_FILE") or str(DEFAULT_FILE))
    action = terms().action
    for sentence in call_detect.sentences(call_detect.normalise(text or "")):
        if (L.context.search(sentence) or L.condition.search(sentence) or L.negated.search(sentence) or L.past.search(sentence)
                or call_detect.record_line(sentence)):
            continue
        if L.howto.search(sentence):
            continue
        if action.search(sentence):
            return True
    return False


def framing(lang: str = "en") -> str:
    """The educational framing line - English (AiAlgoDesk is English only; `lang` is accepted for older callers)."""
    return terms().framing["en"]


def screen(text: str, lang: str = "en", *, where: str = "ai") -> Screened:
    """Blocked terms (the caller must not show the text) or the text, framed when it makes a specific call."""
    from app.observability.metrics import AI_OUTPUT_FILTERED
    out = Screened(text=text or "")
    out.blocked = findings(out.text)
    if out.blocked:
        AI_OUTPUT_FILTERED.labels(kind="blocked", where=where).inc()
        log.info("AI output filter: %s reply blocked for %s", where, ", ".join(out.blocked[:5]))
        return out
    if is_specific_call(out.text):
        line = framing(lang)
        if line not in out.text:
            out.text = f"{out.text.rstrip()}\n\n{line}"
        out.framed = True
        AI_OUTPUT_FILTERED.labels(kind="framed", where=where).inc()
    return out


DIGITS_REASON = "numbers must stay in the digits 0-9 exactly as the data has them (a Devanagari digit was used)"
NOT_ENGLISH_REASON = "not in plain English: the reply used another script, a combining mark or a hidden character and was withheld"


def retry_hint(blocked: List[str]) -> str:
    from app.ai.call_detect import SCRIPT_LABEL
    if SCRIPT_LABEL in blocked:
        return ("Your previous answer was not in English. Answer again in English only (Latin script), without promises "
                "of profit, guarantees or recommendations - describe conditions and risks neutrally.")
    return (f"Your previous answer used words that are not allowed: {', '.join(blocked[:8])}. Answer again without promises "
            "of profit, guarantees or recommendations - describe conditions and risks neutrally.")


def check(text: str, lang: str = "en", *, where: str = "ai", answer_language: bool = False) -> Tuple[bool, Optional[str], str]:
    """(ok, text to show or None, why) - the shape the narrate loops use. `answer_language` (M72 PR-10): only the Copilot
    planner passes it, with the user's own Marathi / Hindi choice (flag copilot_languages); every other caller and every
    other `lang` stays English only."""
    from app.ai.call_detect import SCRIPT_LABEL
    if answer_language and lang in ("mr", "hi"):
        # M72 PR-10 (CP-10): a Copilot answer in Marathi / Hindi - digits stay as in the data (a Devanagari digit is refused);
        # the English / romanised advice words and calls are read with the Devanagari taken out; any other script, hidden
        # character or mark is still withheld. The Marathi / Hindi advice phrases: grounding.answer_problem (indic_safety).
        from app.ai.languages import has_devanagari_digit, without_devanagari
        if has_devanagari_digit(text):
            return False, None, DIGITS_REASON
        rest = screen(without_devanagari(text), "en", where=where)
        if SCRIPT_LABEL in rest.blocked:
            return False, None, NOT_ENGLISH_REASON
        if not rest.ok:
            return False, None, f"advice/guarantee words: {', '.join(rest.blocked[:5])}"
        shown = text if not rest.framed else f"{text.rstrip()}\n\n{framing(lang)}"
        return True, shown, "framed" if rest.framed else "ok"
    s = screen(text, lang, where=where)
    if SCRIPT_LABEL in s.blocked:
        return False, None, NOT_ENGLISH_REASON                  # English only: a neutral reason, never the words
    if not s.ok:
        return False, None, f"advice/guarantee words: {', '.join(s.blocked[:5])}"
    return True, s.text, "framed" if s.framed else "ok"


__all__ = ["NOT_ENGLISH_REASON", "screen", "check", "blocked_terms", "findings", "call_terms", "is_specific_call", "framing", "retry_hint", "Screened"]
