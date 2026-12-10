"""P0.8-B: grounding checks shared by every LLM narration (thesis, Copilot answers, the knowledge guide, Telegram).

Two rules, applied after the model answers and before a human sees the text:

* **numbers-check** - every number the model wrote must be one of the numbers in the facts it was given. The facts'
  numbers come from *numeric* fields only (`numbers_in_values`) or from our own rule-generated sentences
  (`numbers_in_text`); digits inside untrusted strings such as news headlines are never evidence. Comparison keeps
  the sign (a -1.2% day may not become +1.2%), and the model's shorthand is normalised first: `25k`, `1.2 lakh`,
  `2 cr`, `25,200.00`, `73%`. The checks are English only (AiAlgoDesk answers in English; text in another script is withheld by
  `output_filter`).
* **ticker-check** - a symbol the model names must appear in the facts or the question (`tickers_in`); indicator and
  platform acronyms are not symbols.

`wrap_untrusted` puts third-party text (headlines) into an `<untrusted_data>` block with the closing tag escaped, so a
headline that addresses the model is data, not an instruction.
"""
from __future__ import annotations

import re
from typing import Iterable, List, Optional, Set, Tuple

_NUMBER = re.compile(
    r"(?<!\d)(?<!\d\.)(?<!\d,)[-+]?\d[\d,]*(?:\.\d+)?\s*(%|(?:k|K|lakh|lakhs|lac|L|cr|crore|crores)(?![A-Za-z]))?"
)
# Minus signs the model may write for a negative figure (U+2212 minus, U+2013 en dash, U+2010/U+2011 hyphens).
_MINUS = re.compile("[\u2212\u2013\u2010\u2011]")
_MULTIPLIERS = {"k": 1e3, "K": 1e3, "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "L": 1e5, "cr": 1e7, "crore": 1e7, "crores": 1e7}

# Upper-case tokens that are vocabulary, not tradable symbols.
ACRONYMS = frozenset({
    "RSI", "EMA", "SMA", "ATR", "ADX", "VWAP", "MACD", "OI", "PCR", "IV", "VIX", "OHLC", "ORB", "PDH", "PDL", "PDC", "BB", "DI", "R", "RR",
    "AI", "API", "NSE", "BSE", "MCX", "SEBI", "RBI", "FII", "DII", "GST", "STT", "INR", "USD", "UPI", "LTP", "P&L", "PNL", "SL", "TP", "CE", "PE",
    "LIVE", "PAPER", "LONG", "SHORT", "BUY", "SELL", "HOLD", "FLAT", "OK", "NO", "YES", "AND", "OR", "NOT", "THE", "FOR", "ON", "IN", "AT", "TO",
    "BULLISH", "BEARISH", "NEUTRAL", "UPTREND", "DOWNTREND", "RANGING", "TRENDING", "VOLATILE", "UNKNOWN", "ACTIVE", "PAUSED", "STOPPED",
    "RISK", "ON", "OFF", "EOD", "IST", "UTC", "ET", "FOMC", "MPC", "CPI", "GDP", "PMI", "WPI", "IIP", "US", "UK", "EU", "FX", "ETF", "IPO", "F&O",
    "ADR", "TOTP", "MFA", "JSON", "HTML", "URL", "ID", "QTY", "PF", "WIN", "LOSS", "DD", "ROI", "YTD", "MTD", "WTD", "CAGR", "ROE",
    "FMCG", "PSU", "NBFC", "IMPORTANT", "NOTE", "STOP", "ENTRY", "EXIT", "TARGET", "SIP", "CALL", "PUT", "INDEX", "ALWAYS", "NEVER",
    "INDIA", "ATM", "OTM", "ITM", "ORB", "HTF", "LTF", "MTF", "SMC", "BOS", "CHOCH", "QUESTION", "FACTS", "NOTES", "MEMORY", "TRADER", "CONCEPT",
})
# Index aliases the model may use interchangeably with the platform's spelling.
_ALIASES = {"BANKNIFTY": "NIFTYBANK", "NIFTYBANK": "NIFTYBANK", "FINNIFTY": "NIFTYFINSERVICE", "NIFTYFINSERVICE": "NIFTYFINSERVICE", "NIFTY50": "NIFTY", "NIFTY": "NIFTY"}
_TICKER = re.compile(r"\b[A-Z][A-Z&]{1,11}(?:\s?(?:50|100|200|500|BANK|NEXT ?50|FIN ?SERVICE|MIDCAP ?(?:50|100|SELECT)))?\b")


def _norm(value: float) -> Set[str]:
    out = {f"{value:.2f}".rstrip("0").rstrip("."), f"{value:.1f}".rstrip("0").rstrip("."), f"{value:.4f}".rstrip("0").rstrip(".")}
    out.add(str(int(value)) if float(value).is_integer() else f"{value:.4f}".rstrip("0").rstrip("."))
    if abs(value) >= 100:
        out.add(f"{value:.0f}")          # 25,012.35 may be written as 25,012 - a rounding, not a new level
    return {o if o not in ("-0", "") else "0" for o in out}


def numbers_in_values(obj) -> Set[str]:
    """Normalised strings of every *numeric* leaf (int/float, not bool, not digits inside strings), sign kept."""
    found: Set[str] = set()

    def walk(v):
        if isinstance(v, bool) or v is None:
            return
        if isinstance(v, (int, float)):
            found.update(_norm(float(v)))
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple, set)):
            for x in v:
                walk(x)
    walk(obj)
    return found


def numbers_in_text(text: str) -> List[Tuple[str, float]]:
    """(raw, value) for every number in `text`, shorthand expanded (`25k` -> 25000, `1.2 lakh` -> 120000); the sign kept."""
    out: List[Tuple[str, float]] = []
    for m in _NUMBER.finditer(_MINUS.sub("-", text or "")):
        raw = m.group(0).strip()
        suffix = (m.group(1) or "").strip()
        body = raw[: len(raw) - len(suffix)].strip() if suffix else raw
        body = body.replace(",", "")
        try:
            value = float(body)
        except ValueError:
            continue
        if suffix and suffix != "%":
            value *= _MULTIPLIERS.get(suffix, 1.0)
        out.append((raw, value))
    return out


def allowed_from_text(text: str) -> Set[str]:
    """The normalised numbers in our own (trusted) sentences - rule lines, the question."""
    allowed: Set[str] = set()
    for _raw, value in numbers_in_text(text):
        allowed.update(_norm(value))
    return allowed


def check_numbers(text: str, allowed: Set[str]) -> Tuple[bool, List[str]]:
    """True when every number in `text` is in `allowed` (sign included); otherwise the offending raw strings."""
    bad: List[str] = []
    for raw, value in numbers_in_text(text):
        if not (_norm(value) & allowed):
            bad.append(raw)
    return (not bad), bad


def tickers_in(text: str) -> Set[str]:
    found: Set[str] = set()
    for m in _TICKER.finditer(text or ""):
        token = re.sub(r"\s+", " ", m.group(0).strip())
        head = token.split(" ")[0]
        if head in ACRONYMS or len(head) < 3 and token == head:
            continue
        found.add(token)
    return found


def _canon(token: str) -> Set[str]:
    """The spellings a symbol token stands for: the joined form, each of its words, and the index aliases."""
    joined = token.replace(" ", "")
    forms = {joined, *token.split(" ")}
    forms.add(_ALIASES.get(joined, joined))
    return forms


def check_tickers(text: str, allowed_text: str) -> Tuple[bool, List[str]]:
    """Every symbol-looking token in `text` must appear in `allowed_text` (the facts and the question). `NIFTY` stands
    for `NIFTY 50`, `BANK NIFTY` / `BANKNIFTY` for `NIFTY BANK`, and every word of an allowed name is allowed."""
    allowed: Set[str] = set()
    for t in tickers_in(allowed_text):
        allowed |= _canon(t)
    bad = sorted(t for t in tickers_in(text) if not (_canon(t) & allowed))
    return (not bad), bad


# H-C1 d: direction claims. A word that asserts a direction counts; the same word naming a scenario or a pattern
# ("bull case", "bearish divergence") is vocabulary, and a negated one ("not bullish") is no claim.
_DIRECTION_WORDS = {
    "BULL": ("bullish", "uptrend", "up-trend", "upside bias", "positive bias", "trending up", "trending_up"),
    "BEAR": ("bearish", "downtrend", "down-trend", "downside bias", "negative bias", "trending down", "trending_down"),
}
_DIR_WORD = "\\w"
_DIRECTION_RE = {d: re.compile(rf"(?<![{_DIR_WORD}])(?:{'|'.join(re.escape(w) for w in sorted(ws, key=len, reverse=True))})(?![{_DIR_WORD}])", re.IGNORECASE)
                 for d, ws in _DIRECTION_WORDS.items()}
_VOCAB_AFTER = re.compile(r"^\s*(?:case|scenario|scenarios|divergence|engulfing|pattern|candle|harami|flag|pennant|trap|setup|side|leg|view)\b", re.IGNORECASE)
_NEGATED_BEFORE = re.compile(r"(?:\bnot|\bno|\bnever|n't|\bnor)\s+(?:\w+\s+){0,2}$", re.IGNORECASE)


def directions_in(text: str) -> Set[str]:
    """{"BULL", "BEAR"} that `text` asserts (scenario/pattern vocabulary and negations excluded)."""
    found: Set[str] = set()
    text = text or ""
    for direction, pattern in _DIRECTION_RE.items():
        for m in pattern.finditer(text):
            after, before = text[m.end():m.end() + 20], text[max(0, m.start() - 25):m.start()]
            if _VOCAB_AFTER.match(after) or _NEGATED_BEFORE.search(before):
                continue
            found.add(direction)
            break
    return found


def check_direction(text: str, facts_text: str) -> Tuple[bool, List[str]]:
    """H-C1 d: a direction the answer asserts must be one the facts carry (regime, trend, bias lines). With no direction
    in the facts, any directional claim is unsupported."""
    claimed, allowed = directions_in(text), directions_in(facts_text)
    bad = sorted(claimed - allowed)
    return (not bad), [f"{d.lower()}ish claim" for d in bad]


def provenance(text: str, verified: Set[str], user_provided: Set[str]) -> dict:
    """H-C1 d: where each number in an answer came from. Numbers from the trader's own question are `user_provided`,
    never `verified`; a number in both counts as verified (the facts carry it)."""
    out: dict = {"verified": [], "user_provided": [], "unsupported": []}
    for raw, value in numbers_in_text(text):
        raw, norm = raw.rstrip(","), _norm(value)
        key = "verified" if norm & verified else "user_provided" if norm & user_provided else "unsupported"
        if raw not in out[key]:
            out[key].append(raw)
    return out


def answer_problem(text: str, *, numbers: Set[str], trusted_text: str, direction_text: str, where: str = "the facts") -> Optional[str]:
    """M72 F5: the ONE answer check every AI answer passes - the Copilot chat's wording (`copilot.grounded`) and the
    agent's answer, its claims and disclaimers (`agent._verify`). None when the text may be shown, else why not:
    * numbers - each one must be in `numbers` (the facts' / tool results' numbers and the question's);
    * symbols - each ticker must appear in `trusted_text` (the facts or tool results, and the question);
    * direction - a bullish / bearish claim must be one `direction_text` carries (never the question alone);
    * banned words - the UI's no-advice list (`wording.check_wording`: recommend, best, guaranteed, sure-shot ...) and the
      Marathi / Hindi buy / sell / order / promise phrases (`indic_safety.answer_terms`).
    `where` names the source in the reason ("the facts", "the tool results")."""
    from app.ai import indic_safety, wording
    ok, bad = check_numbers(text, numbers)
    if not ok:
        return f"numbers not in {where}: {', '.join(bad[:5])}"
    ok, bad = check_tickers(text, trusted_text)
    if not ok:
        return f"symbols not in {where}: {', '.join(bad[:5])}"
    ok, bad = check_direction(text, direction_text)          # H-C1 d: the question cannot supply a direction
    if not ok:
        return f"a direction {where} do not support ({', '.join(bad)})"
    ok, bad = wording.check_wording(text)                    # AiAlgoDesk review 11: the UI's banned words, on the model's text too
    if not ok:
        return f"words that read as advice or a promise ({', '.join(bad[:5])})"
    bad = indic_safety.answer_terms(text)                    # M72 PR-1a: the same in Marathi / Hindi (Devanagari, romanised)
    if bad:
        # the reason the output filter gives for its own (romanised Hinglish) list - one contract for callers and logs
        return f"advice/guarantee words: {', '.join(bad[:5])}"
    return None


def wrap_untrusted(name: str, lines: Iterable[str]) -> str:
    body = "\n".join(re.sub(r"(?i)<\s*/*\s*untrusted_data", "[untrusted_data", str(line))[:400] for line in lines)
    return f'<untrusted_data name="{name}">\n{body}\n</untrusted_data>'


__all__ = ["numbers_in_values", "numbers_in_text", "allowed_from_text", "check_numbers", "tickers_in", "check_tickers", "wrap_untrusted", "ACRONYMS",
           "directions_in", "check_direction", "provenance", "answer_problem"]
