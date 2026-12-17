"""Phase AP: the strategy interview - the Copilot asks before it answers.

A beginner who types "give me a trading strategy" (or "ट्रेडिंग स्ट्रॅटेजी सांगा") should not get a
list of everything the platform has. A professional would first ask who they are talking to: how
much capital, how much loss they can carry, how they want to trade, what they want to trade and
how much time they have. Then the professional reads the market - today's trend, the higher-
timeframe trend, market structure, support and resistance, volatility - and only then picks a
method, sizes the risk, allocates capital and fixes the risk:reward.

This module is that professional, deterministically:

* `QUESTIONS` - the interview, every question and option in English and Marathi, with a line on
  *why* it is asked (a beginner learns what matters while answering).
* `start()` - reads a free-text request: does it already describe rules (then the ordinary AI
  generator can take it) or is it vague (then interview)? Answers the text already gives are
  pre-filled (language, symbol, style, vehicle, capital, experience) so they are not asked again.
* `analyse_market()` - the market read on the candles the page sends (sample or broker).
* `build_plan()` - strategy choice (fit to style, regime and goal, plus evidence from walking
  each candidate over the same candles), the risk plan as a `RiskConfig`, capital allocation,
  R:R, what contract to trade, a PAPER deployment ready to create, warnings, and a prompt the
  external AI can use for a custom rule set. Every text is in the language the trader chose.

Nothing here places, changes or deploys anything: the page shows the plan and the trader acts on
it (apply risk settings, deploy in PAPER). LIVE stays behind the Go-Live checklist.
"""
from __future__ import annotations

import copy
import re
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from threading import Lock
from typing import Any, Dict, List, Literal, Optional, Tuple

import pandas as pd
from pydantic import BaseModel, Field, field_validator

from app.ai.regime import Regime, classify_regime
from app.core.models import RiskConfig
from app.core.resampling import resample_ohlc
from app.instruments import master as instrument_master
from app.price_action.market_structure import analyze_market_structure
from app.strategy_engine.chart_routes import evaluate_on_candles, timeframe_minutes
from app.strategy_engine.combo_strategies import session_vwap_or_mean
from app.strategy_engine.registry import registry
from app.support_resistance.engine import SupportResistanceEngine

Lang = Literal["en", "mr"]
DISCLAIMER = {
    "en": "Educational decision support, not investment advice. Past results on these candles do not promise future profit. Paper-trade first.",
    "mr": "हे शिक्षण आणि निर्णयासाठी मदत आहे, गुंतवणूक सल्ला नाही. या candles वरचे जुने निकाल पुढच्या नफ्याची हमी देत नाहीत. आधी PAPER मध्ये चालवा.",
}


def tr(lang: str, en: str, mr: str) -> str:
    return mr if lang == "mr" else en


# --- the interview ---------------------------------------------------------------------------------

@dataclass
class Option:
    value: str
    en: str
    mr: str


@dataclass
class Question:
    id: str
    kind: str                      # choice | number | symbol
    en: str
    mr: str
    why_en: str
    why_mr: str
    options: List[Option] = field(default_factory=list)
    default: Optional[str] = None

    def as_dict(self) -> dict:
        return asdict(self)


NOT_SET = "off"     # DEF-0: the answer "Not set" - no limit (also what an unanswered limit question means)
_NOT_SET_WORDS = {"", NOT_SET, "none", "null", "not_set"}


def _unset(value):
    """DEF-0: a limit answer the trader did not give ("Not set", blank, an unparsable number) is None - no limit."""
    if value is None:
        return None
    if isinstance(value, str) and value.strip().lower() in _NOT_SET_WORDS:
        return None
    if isinstance(value, float) and value != value:
        return None
    return value


QUESTIONS: List[Question] = [
    Question("language", "choice", "Which language should I talk in?", "मी कोणत्या भाषेत बोलू?",
             "Everything after this - questions and your plan - comes in this language.",
             "यापुढचे सगळे प्रश्न आणि तुमचा plan याच भाषेत येईल.",
             [Option("mr", "मराठी", "मराठी"), Option("en", "English", "English")], "mr"),
    Question("experience", "choice", "How long have you been trading?", "तुम्ही किती दिवसांपासून trading करत आहात?",
             "Only for the wording of your plan; it never sets or changes your risk.",
             "फक्त तुमच्या plan च्या शब्दांसाठी; यावरून तुमचा risk ठरत किंवा बदलत नाही.",
             [Option("new", "New - under 6 months", "नवीन - 6 महिन्यांपेक्षा कमी"),
              Option("learning", "Learning - 6 months to 2 years", "शिकत आहे - 6 महिने ते 2 वर्षे"),
              Option("experienced", "Experienced - over 2 years", "अनुभवी - 2 वर्षांपेक्षा जास्त")], "new"),
    Question("capital", "number", "How much capital do you have for trading (₹)?", "Trading साठी तुमच्याकडे किती भांडवल आहे (₹)?",
             "Used only to show the limits you set in rupees. Leave it blank if you prefer.",
             "फक्त तुम्ही ठेवलेल्या मर्यादा रुपयांत दाखवण्यासाठी. नको असल्यास रिकामे ठेवा.",
             [], None),          # DEF-0 D2: no pre-filled capital - the trader types his own (or leaves it blank)
    Question("risk", "choice", "If a trade goes wrong, how much of your capital can you lose on it?", "एखादा trade चुकला तर त्यात भांडवलाच्या किती टक्के तोटा सहन करू शकता?",
             "Your own limit - the platform adds none. Not set = no risk per trade limit.",
             "ही तुमची स्वतःची मर्यादा - platform स्वतःहून काही ठेवत नाही. ठेवली नाही = एका trade च्या risk ला मर्यादा नाही.",
             [Option("conservative", "0.5%", "0.5%"),
              Option("moderate", "1%", "1%"),
              Option("aggressive", "1.5%", "1.5%"),
              Option(NOT_SET, "Not set - no limit", "ठेवली नाही - मर्यादा नाही")], None),     # DEF-0 / SB-UX SU4: no default, no advice
    Question("daily_loss", "choice", "What is the most you can lose in one day before stopping?", "एका दिवसात जास्तीत जास्त किती तोटा झाला की थांबायचे?",
             "Your own limit: when the day's loss reaches it, no new trades that day. Not set = no daily loss limit.",
             "तुमची स्वतःची मर्यादा: दिवसाचा तोटा इथपर्यंत आला की त्या दिवशी नवीन trade नाही. ठेवली नाही = दिवसाच्या तोट्याला मर्यादा नाही.",
             [Option("1", "1% of capital", "भांडवलाच्या 1%"), Option("2", "2% of capital", "भांडवलाच्या 2%"), Option("3", "3% of capital", "भांडवलाच्या 3%"),
              Option(NOT_SET, "Not set - no limit", "ठेवली नाही - मर्यादा नाही")], None),
    Question("style", "choice", "How do you want to trade?", "तुम्हाला कसे trading करायचे आहे?",
             "This decides the candle timeframe; a trades-a-day limit is yours to set in My limits.",
             "यावरून candle चा timeframe ठरतो; दिवसाच्या trades ची मर्यादा तुम्ही My limits मध्ये ठेवू शकता.",
             [Option("scalping", "Scalping - minutes, many small trades", "Scalping - काही मिनिटे, अनेक छोटे trades"),
              Option("intraday", "Intraday - hours, closed the same day", "Intraday - काही तास, त्याच दिवशी बंद"),
              Option("positional", "Calmer intraday - follow the bigger trend, few trades", "शांत intraday - मोठ्या trend सोबत, कमी trades"),
              Option("swing", "Swing - days to weeks, held overnight", "Swing - काही दिवस ते आठवडे (position रात्रभर)")], None),     # M68: no pre-chosen style
    Question("instrument", "choice", "What do you want to trade?", "तुम्हाला काय trade करायचे आहे?",
             "Indices move smoothly and are liquid; a stock can gap on news.",
             "Index सहज हलतो आणि liquidity जास्त असते; stock बातमीवर अचानक gap करू शकतो.",
             [Option("index", "Index - NIFTY / BANK NIFTY", "Index - NIFTY / BANK NIFTY"),
              Option("fno_stock", "An F&O stock", "F&O stock"),
              Option("stock", "A cash-market stock", "Cash market stock")], None),      # M68: no pre-chosen instrument
    Question("symbol", "symbol", "Which symbol?", "कोणता symbol?",
             "The market read and the backtest run on this symbol's candles.",
             "Market चे विश्लेषण आणि backtest याच symbol च्या candles वर होईल.",
             [], None),                                                                 # M68: no pre-chosen symbol
    Question("vehicle", "choice", "How do you want to take the trade?", "Trade कशा प्रकारे घ्यायचा?",
             "Option buying caps the loss at the premium; option selling earns time decay but needs a hedge.",
             "Option buying मध्ये तोटा premium इतकाच मर्यादित; option selling मध्ये time decay मिळतो पण hedge लागतो.",
             [Option("underlying", "The stock itself / futures", "Stock स्वतः / futures"),
              Option("option_buy", "Buy options (CE/PE)", "Option buy (CE/PE)"),
              Option("option_sell", "Sell options (hedged spreads)", "Option sell (hedge सोबत spread)")], None),     # M68
    Question("time", "choice", "How much time can you give during market hours?", "Market चालू असताना तुम्ही किती वेळ देऊ शकता?",
             "The platform trades for you either way; this decides how many alerts and how much manual checking to plan for.",
             "Platform दोन्ही प्रकारे trade करतो; यावरून किती alerts आणि किती वेळा तपासायचे ते ठरते.",
             [Option("active", "I watch the screen all day", "दिवसभर screen समोर असतो"),
              Option("few_checks", "I check a few times a day", "दिवसातून काही वेळा पाहतो"),
              Option("auto", "Fully automatic - alerts only", "पूर्ण automatic - फक्त alerts")], "auto"),
    Question("goal", "choice", "What do you want most right now?", "सध्या तुम्हाला सगळ्यात जास्त काय हवे आहे?",
             "Honest goals pick honest methods: catching trends and steady small gains need different strategies.",
             "प्रामाणिक ध्येय = योग्य पद्धत: मोठे trend पकडणे आणि रोज छोटा नफा यासाठी वेगळ्या strategies लागतात.",
             [Option("learn", "Learn properly first", "आधी नीट शिकायचे आहे"),
              Option("steady", "Steady small gains", "रोज थोडा पण स्थिर नफा"),
              Option("big_trends", "Catch big trend moves", "मोठे trend moves पकडायचे")], "learn"),
    Question("view", "choice", "What do you think the market will do?", "Market कुठे जाईल असे तुम्हाला वाटते?",
             "Your view is compared with what the data shows; it never changes a template's rules.",
             "तुमचे मत data काय दाखवतो त्याच्याशी तुलना केली जाते; त्यामुळे template चे नियम बदलत नाहीत.",
             [Option("bullish", "Up", "वर"), Option("bearish", "Down", "खाली"), Option("neutral", "Sideways", "एका पट्ट्यात"),
              Option("unsure", "Don't know - you read it", "माहीत नाही - तुम्हीच ठरवा")], "unsure"),
]
QUESTION_IDS = [q.id for q in QUESTIONS]


class InterviewAnswers(BaseModel):
    language: Lang = "en"
    experience: Literal["new", "learning", "experienced"] = "new"
    capital: Optional[float] = Field(default=None, ge=5_000, le=10_000_000_000)    # DEF-0 D2: None = not given
    # DEF-0 / SB-UX SU4: the trader's own limits; not answered or "Not set" = None (no limit) - no built-in default.
    risk: Literal["conservative", "moderate", "aggressive"] | None = None
    daily_loss: float | None = Field(default=None, ge=0.5, le=10.0)
    # M68 (owner order): what to trade and how is his own answer - not answered = None ("Not set"), never a pre-chosen
    # symbol, instrument, vehicle or style. A plan previews with "Not set"; a deploy asks for each one (422).
    style: Literal["scalping", "intraday", "positional", "swing"] | None = None
    instrument: Literal["index", "fno_stock", "stock"] | None = None
    symbol: str | None = Field(default=None, min_length=1, max_length=50)
    vehicle: Literal["underlying", "option_buy", "option_sell"] | None = None
    time: Literal["active", "few_checks", "auto"] = "auto"
    goal: Literal["learn", "steady", "big_trends"] = "learn"
    view: Literal["bullish", "bearish", "neutral", "unsure"] = "unsure"

    @field_validator("risk", "daily_loss", mode="before")
    @classmethod
    def _not_set_is_none(cls, value: Any) -> Any:
        return _unset(value)

    @field_validator("style", "instrument", "symbol", "vehicle", mode="before")
    @classmethod
    def _blank_is_not_set(cls, value: Any) -> Any:
        return None if isinstance(value, str) and not value.strip() else value


# M68: the answers a bot cannot be created without - each one is his own; none has a default.
REQUIRED_ANSWERS = ("symbol", "instrument", "vehicle", "style")
NOT_SET_LABEL = "Not set"


def unanswered(a: InterviewAnswers) -> list[str]:
    """The required answers he has not given, in question order (empty = all answered)."""
    return [k for k in REQUIRED_ANSWERS if getattr(a, k) is None]


def needs_setting_text(fields: list[str]) -> str:
    return f"Needs your setting: {', '.join(fields)}"


def needs_setting_detail(fields: list[str]) -> list[dict[str, Any]]:
    """The 422 detail for unanswered settings, one item per field, in the same shape as the other M68 routes (PR-1, PR-4)."""
    return [{"loc": ["body", "answers", f], "type": "needs_setting", "msg": needs_setting_text([f])} for f in fields]


# --- reading the free-text request -------------------------------------------------------------------

_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_RULE_WORDS = re.compile(
    r"\b(ema|sma|rsi|macd|vwap|supertrend|adx|bollinger|atr|stochastic|crosses?|crossover|moving average|di\+|di-)\b"
    r"|ईएमए|आरएसआय|मॅकडी|सुपरट्रेंड|मूव्हिंग",
    re.I,
)
_PREFILL_RULES: List[Tuple[str, str, str]] = [
    # (answer, value, regex)
    ("symbol", "NIFTY BANK", r"bank\s*nifty|banknifty|nifty\s*bank|बँक\s*निफ्टी|बँकनिफ्टी"),
    ("symbol", "NIFTY FIN SERVICE", r"fin\s*nifty|finnifty|nifty\s*fin|फिन\s*निफ्टी"),
    ("symbol", "NIFTY 50", r"\bnifty\b|निफ्टी"),
    ("style", "scalping", r"scalp|स्कॅल्प|स्काल्प"),
    ("style", "intraday", r"intra\s*-?day|इंट्राडे|इंट्रा\s*डे"),
    ("style", "swing", r"swing|positional|पोझिशनल|स्विंग|delivery|डिलिव्हरी"),
    ("vehicle", "option_sell", r"option\s*(sell|writ)|selling|सेलिंग|ऑप्शन\s*सेल|स्प्रेड|spread|iron\s*condor"),
    ("vehicle", "option_buy", r"option\s*buy|buy(ing)?\s*(options?|ce|pe|calls?|puts?)|ऑप्शन\s*(बाय|खरेदी)|कॉल\s*बाय|पुट\s*बाय"),
    ("vehicle", "underlying", r"futures?|फ्युचर|equity|cash\s*market|डिलिव्हरी"),
    ("experience", "new", r"beginner|new\s*trader|\bnew\b|नवशिक|नवीन|नव\s*शिक"),
    ("experience", "experienced", r"experienced|professional|अनुभवी"),
    ("goal", "learn", r"\blearn|शिक"),
    ("view", "bullish", r"bullish|तेजी"),
    ("view", "bearish", r"bearish|मंदी"),
]
_CAPITAL = re.compile(r"(?:₹|rs\.?|inr|capital|भांडवल|कॅपिटल)?\s*([\d,]+(?:\.\d+)?)\s*(lakh|lac|लाख|k|हजार|thousand|cr|crore|कोटी)?", re.I)


def is_vague(prompt: str) -> bool:
    """True when the request names no rule (no indicator, no crossover): the interview should
    run before any strategy is proposed."""
    text = (prompt or "").strip()
    return len(text) < 10 or not _RULE_WORDS.search(text)


def detect_language(prompt: str) -> Lang:
    return "mr" if _DEVANAGARI.search(prompt or "") else "en"


def _capital_from(text: str) -> Optional[float]:
    best: Optional[float] = None
    for m in _CAPITAL.finditer(text):
        raw, unit = m.group(1).replace(",", ""), (m.group(2) or "").lower()
        if not raw or not re.search(r"\d", raw):
            continue
        try:
            value = float(raw)
        except ValueError:
            continue
        value *= {"lakh": 1e5, "lac": 1e5, "लाख": 1e5, "k": 1e3, "हजार": 1e3, "thousand": 1e3, "cr": 1e7, "crore": 1e7, "कोटी": 1e7}.get(unit, 1.0)
        if 5_000 <= value <= 10_000_000_000 and (best is None or value > best):
            best = value
    return best


def prefill_from_prompt(prompt: str) -> Dict[str, str]:
    text = (prompt or "").lower()
    out: Dict[str, str] = {}
    if prompt and prompt.strip():
        out["language"] = detect_language(prompt)
    for key, value, pattern in _PREFILL_RULES:
        if key not in out and re.search(pattern, text, re.I):
            out[key] = value
    if out.get("symbol"):
        out["instrument"] = "index"
    capital = _capital_from(text)
    if capital:
        out["capital"] = str(int(capital))
    return out


def start(prompt: str) -> dict:
    prefill = prefill_from_prompt(prompt)
    language = prefill.get("language", "en")
    return {
        "needs_interview": is_vague(prompt),
        "language": language,
        "prefill": prefill,
        "remaining": [q for q in QUESTION_IDS if q not in prefill],
        "questions": [q.as_dict() for q in QUESTIONS],
        # P0.9: the dashboard is English, so the intro is too (the questions carry their Marathi line themselves); it
        # says what happens next - three templates the trader chooses from - not that a strategy will be suggested.
        "intro": "A few quick questions first (anything your message already said is skipped). Then the market data is read "
                 "and three templates are shown with their rules and backtest - you choose; nothing is recommended.",
        # P0.10: the interview is the one bilingual screen - its intro carries the Marathi line too.
        "intro_mr": "आधी काही छोटे प्रश्न (तुमच्या message मध्ये आधीच सांगितलेले विचारले जाणार नाही). मग market चा data वाचला जातो आणि "
                    "तीन templates त्यांच्या नियम आणि backtest सह दाखवले जातात - निवड तुमची; कशाचीही शिफारस नाही.",
    }


# --- the market read ---------------------------------------------------------------------------------

MIN_BARS = 60
MAX_BARS = 3000
_IST = "Asia/Kolkata"


def _frame_at(df: pd.DataFrame, base_tf: str, tf: str) -> pd.DataFrame:
    if tf == base_tf:
        return df
    return resample_ohlc(df, tf).dropna(subset=["close"])


def _regime_text(lang: str, r: Regime) -> str:
    names = {
        "TRENDING_UP": ("uptrend", "तेजीचा trend (वर)"), "TRENDING_DOWN": ("downtrend", "मंदीचा trend (खाली)"),
        "RANGING": ("sideways range", "एका पट्ट्यात (sideways)"), "VOLATILE": ("volatile - wild swings", "अस्थिर - मोठे चढ-उतार"),
        "QUIET": ("quiet - compressed", "शांत - दबलेला range"), "UNKNOWN": ("not enough data", "पुरेसा data नाही"),
    }
    en, mr = names.get(r.kind, (r.kind, r.kind))
    return tr(lang, en, mr)


def analyse_market(df: pd.DataFrame, base_tf: str, lang: str = "en") -> dict:
    """The professional's pre-market read, from the candles given. Returns plain numbers plus
    sentences in `lang`."""
    df = df.sort_index()
    last = float(df["close"].iloc[-1])
    idx = df.index.tz_convert(_IST) if df.index.tz is not None else df.index.tz_localize("UTC").tz_convert(_IST)
    today = idx[-1].date()
    session = df[[d == today for d in idx.date]]
    first_open = float(session["open"].iloc[0]) if len(session) else float(df["open"].iloc[0])
    change_pct = (last / first_open - 1.0) * 100.0 if first_open else 0.0
    vwap = float(session_vwap_or_mean(df).iloc[-1])
    today_trend = "UP" if change_pct >= 0.3 else "DOWN" if change_pct <= -0.3 else "SIDEWAYS"

    work_tf = "5min" if (timeframe_minutes(base_tf) or 5) < 5 else base_tf
    work = _frame_at(df, base_tf, work_tf)
    base_regime = classify_regime(work)
    htf, htf_regime = work_tf, base_regime
    for tf in ("60min", "30min", "15min"):
        if (timeframe_minutes(tf) or 0) <= (timeframe_minutes(work_tf) or 5):
            continue
        frame = _frame_at(df, base_tf, tf)
        if len(frame) >= MIN_BARS:
            htf, htf_regime = tf, classify_regime(frame)
            break

    structure = analyze_market_structure(work.iloc[-600:])
    last_event = structure.events[-1] if structure.events else None
    try:
        zones = SupportResistanceEngine().build_zones(work.iloc[-600:], work_tf)
    except Exception:  # an S/R source needing more history than given must not sink the read
        zones = []
    below = [z for z in zones if z.upper < last]
    above = [z for z in zones if z.lower > last]
    support = max(below, key=lambda z: (z.mid, z.strength_score)) if below else None
    resistance = min(above, key=lambda z: (z.mid, -z.strength_score)) if above else None
    atr_pct = base_regime.atr_pct

    score, reasons = 0, []

    def vote(points: int, en: str, mr: str) -> None:
        nonlocal score
        score += points
        reasons.append(tr(lang, en, mr))

    if htf_regime.kind == "TRENDING_UP":
        vote(1, f"{htf} trend is up", f"{htf} चा trend वर आहे")
    elif htf_regime.kind == "TRENDING_DOWN":
        vote(-1, f"{htf} trend is down", f"{htf} चा trend खाली आहे")
    if base_regime.kind == "TRENDING_UP":
        vote(1, f"{work_tf} trend is up", f"{work_tf} चा trend वर आहे")
    elif base_regime.kind == "TRENDING_DOWN":
        vote(-1, f"{work_tf} trend is down", f"{work_tf} चा trend खाली आहे")
    if structure.trend.value == "UPTREND":
        vote(1, "structure makes higher highs and higher lows", "structure मध्ये higher high / higher low बनत आहेत")
    elif structure.trend.value == "DOWNTREND":
        vote(-1, "structure makes lower highs and lower lows", "structure मध्ये lower high / lower low बनत आहेत")
    if today_trend == "UP" and last > vwap:
        vote(1, "today is up and price holds above VWAP", "आज market वर आहे आणि भाव VWAP च्या वर टिकून आहे")
    elif today_trend == "DOWN" and last < vwap:
        vote(-1, "today is down and price is below VWAP", "आज market खाली आहे आणि भाव VWAP च्या खाली आहे")
    bias = "BULLISH" if score >= 2 else "BEARISH" if score <= -2 else "NEUTRAL"

    return {
        "last_price": round(last, 2), "base_timeframe": base_tf, "work_timeframe": work_tf,
        "today": {"date": today.isoformat(), "change_pct": round(change_pct, 2), "trend": today_trend, "vwap": round(vwap, 2),
                  "above_vwap": last > vwap, "bars": int(len(session))},
        "regime": base_regime.to_dict(), "higher_timeframe": htf, "higher_regime": htf_regime.to_dict(),
        "structure": {"trend": structure.trend.value,
                      "last_event": None if last_event is None else {"event": last_event.event, "direction": last_event.direction,
                                                                     "level": round(last_event.level, 2)}},
        "support": None if support is None else {"low": round(support.lower, 2), "high": round(support.upper, 2), "source": support.source},
        "resistance": None if resistance is None else {"low": round(resistance.lower, 2), "high": round(resistance.upper, 2), "source": resistance.source},
        "atr_pct": atr_pct, "volatile": base_regime.kind == "VOLATILE",
        "bias": bias, "bias_score": score, "bias_reasons": reasons,
        "regime_text": _regime_text(lang, base_regime), "higher_regime_text": _regime_text(lang, htf_regime),
    }


# --- the strategy catalogue -----------------------------------------------------------------------------

@dataclass(frozen=True)
class Profile:
    family: str                 # trend | momentum | breakout | reversion
    styles: Tuple[str, ...]
    en: str
    mr: str


PROFILES: Dict[str, Profile] = {
    "mtf_1m_5m_trend_pullback": Profile("trend", ("scalping",), "Finds the 5-minute trend, enters on a 1-minute pullback in its direction.",
                                        "5 मिनिटांचा trend ओळखतो आणि 1 मिनिटाच्या pullback वर त्याच दिशेने entry घेतो."),
    "mtf_1m_15m_trend_pullback": Profile("trend", ("scalping",), "Follows the 15-minute trend, enters on a 1-minute pullback.",
                                         "15 मिनिटांच्या trend सोबत, 1 मिनिटाच्या pullback वर entry."),
    "ema_rsi_scalper_1m": Profile("trend", ("scalping",), "Fast EMA trend with an RSI pullback trigger on 1-minute candles.",
                                  "1 मिनिटाच्या candles वर EMA trend आणि RSI pullback वर entry."),
    "supertrend_adx_scalper_1m": Profile("trend", ("scalping",), "Supertrend direction, only when ADX says the trend is strong.",
                                         "Supertrend ची दिशा, आणि ADX trend मजबूत सांगतो तेव्हाच entry."),
    "rsi_adx_momentum_5m": Profile("momentum", ("intraday", "scalping"), "Momentum bursts: RSI strength confirmed by a rising ADX on 5-minute candles.",
                                   "Momentum: 5 मिनिटांच्या candles वर RSI ची ताकद आणि वाढता ADX."),
    "macd_ema_trend_5m": Profile("trend", ("intraday", "positional"), "Trades only with the EMA200 trend; MACD crossover times the entry.",
                                 "फक्त EMA200 च्या trend सोबत trade; entry ची वेळ MACD crossover ठरवतो."),
    "vwap_supertrend_5m": Profile("trend", ("intraday",), "Above VWAP with Supertrend up = long; below with Supertrend down = short.",
                                  "VWAP च्या वर आणि Supertrend वर = long; खाली आणि Supertrend खाली = short."),
    "orb_15m_5m": Profile("breakout", ("intraday",), "Marks the first 15 minutes' range and trades the first close outside it.",
                          "पहिल्या 15 मिनिटांची range ठरवतो आणि त्याबाहेरच्या पहिल्या close वर trade घेतो."),
    "bb_rsi_reversion_5m": Profile("reversion", ("intraday", "scalping"), "Fades stretched moves: outside the Bollinger band with RSI extreme, back to the mean.",
                                   "जास्त ताणलेली move उलटवतो: Bollinger band बाहेर आणि RSI टोकाला असेल तर सरासरीकडे परत."),
    "mtf_5m_30m_trend_pullback": Profile("trend", ("intraday", "positional"), "Follows the 30-minute trend, enters on a 5-minute pullback.",
                                         "30 मिनिटांच्या trend सोबत, 5 मिनिटाच्या pullback वर entry."),
    "mtf_5m_60m_trend_pullback": Profile("trend", ("positional",), "Follows the hourly trend, enters on a 5-minute pullback - few, calmer trades.",
                                         "तासाच्या trend सोबत, 5 मिनिटाच्या pullback वर entry - कमी आणि शांत trades."),
    # Phase AS: daily strategies, held overnight.
    "swing_ema_pullback_d": Profile("trend", ("swing",), "Daily uptrend: buys the pullback to the 20-day average when it turns back up; holds for days.",
                                    "Daily uptrend मध्ये 20-दिवसांच्या सरासरीपर्यंत आलेला pullback पुन्हा वर वळला की खरेदी; काही दिवस धरून ठेवतो."),
    "swing_breakout_d": Profile("breakout", ("swing",), "Buys a close above the 20-day high with a trending ADX and volume; holds for days.",
                                "20 दिवसांच्या high वरचा close, ADX trend आणि volume सोबत - खरेदी करून काही दिवस धरतो."),
}
FAMILY_TEXT = {
    "trend": ("trend following", "trend च्या सोबत"), "momentum": ("momentum", "momentum"),
    "breakout": ("breakout", "breakout"), "reversion": ("mean reversion", "सरासरीकडे परत (reversion)"),
}
REGIME_FILTERS = {
    "trend": ["TRENDING_UP", "TRENDING_DOWN"], "momentum": ["TRENDING_UP", "TRENDING_DOWN"],
    "reversion": ["RANGING", "QUIET"], "breakout": ["TRENDING_UP", "TRENDING_DOWN", "RANGING", "QUIET"],
}


def regime_fit(family: str, regime: str, confidence: float = 1.0) -> float:
    """0-3: how well a strategy family suits the regime."""
    table = {
        "trend": {"TRENDING_UP": 3, "TRENDING_DOWN": 3, "VOLATILE": 1, "RANGING": 0, "QUIET": 0},
        "momentum": {"TRENDING_UP": 3, "TRENDING_DOWN": 3, "VOLATILE": 1.5, "RANGING": 0.5, "QUIET": 0},
        "breakout": {"TRENDING_UP": 2, "TRENDING_DOWN": 2, "VOLATILE": 1, "RANGING": 1, "QUIET": 3},
        "reversion": {"TRENDING_UP": 0, "TRENDING_DOWN": 0, "VOLATILE": 0, "RANGING": 3, "QUIET": 2},
    }
    fit = float(table.get(family, {}).get(regime, 1.0))
    if family in ("trend", "momentum") and regime.startswith("TRENDING") and confidence < 0.4:
        fit -= 1.0   # weak/transitional trend
    return max(fit, 0.0)


# --- risk, capital, contract ---------------------------------------------------------------------------

RISK_PCT = {"conservative": 0.5, "moderate": 1.0, "aggressive": 1.5}    # the percentages the risk answers stand for
# DEF-0 (owner, 28 Oct) / SB-UX SU4 (owner, 30 Oct): the plan holds only what the trader answered (capital, risk, daily
# loss), within the operator's ceilings; nothing is added or tightened (no swing buffer, no "three losses a day" cap, no
# "two losses must fit" rule) and every other limit stays not set (off) until the trader sets it himself.


def risk_plan(a: InterviewAnswers, ceilings: Optional[Dict[str, float]] = None) -> Tuple[RiskConfig, List[str]]:
    """The tenant risk settings the plan proposes - the trader's own answers - plus a note when the operator's ceiling
    capped one."""
    ceilings = ceilings or {}
    lang = a.language
    notes: List[str] = []
    risk_pct = RISK_PCT[a.risk] if a.risk is not None else None
    cap = ceilings.get("risk_per_trade_pct")
    if risk_pct is not None and cap is not None and float(cap) < risk_pct:
        wanted, risk_pct = risk_pct, float(cap)
        notes.append(tr(lang, f"Risk per trade capped at {risk_pct:g}% (you chose {wanted:g}%) - the platform operator's maximum.",
                        f"एका trade चा risk {risk_pct:g}% वर मर्यादित केला (तुम्ही {wanted:g}% निवडले होते) - platform operator ची कमाल मर्यादा."))
    daily = a.daily_loss
    day_cap = ceilings.get("max_daily_loss_pct")
    if daily is not None and day_cap is not None and float(day_cap) < daily:
        wanted, daily = daily, float(day_cap)
        notes.append(tr(lang, f"Daily loss limit capped at {daily:g}% (you chose {wanted:g}%) - the platform operator's maximum.",
                        f"दिवसाची तोटा मर्यादा {daily:g}% वर मर्यादित केली (तुम्ही {wanted:g}% निवडले होते) - platform operator ची कमाल मर्यादा."))
    # P0.8-D: the figure the trader entered; the platform does not allocate for them. DEF-0: none entered = not set.
    trading_capital = round(a.capital, 0) if a.capital is not None else None
    cfg = RiskConfig(capital=trading_capital, risk_per_trade_pct=risk_pct, max_daily_loss_pct=daily)
    return cfg, notes


def contract_plan(a: InterviewAnswers, bias: str, last_price: Optional[float] = None) -> Tuple[dict, List[str], str]:
    """(contract fields for the deployment, notes, one-line description).

    P0.10: the trader's choice of what to trade is kept. Experience never swaps it; the differences between the ways to
    trade are given as information, and only a fact changes the choice (a cash-market stock has no options; options
    are not written overnight here)."""
    lang = a.language
    notes: List[str] = []
    # M68: an unanswered symbol / vehicle is shown as "Not set", never filled in.
    shown = a.symbol.upper() if a.symbol else tr(lang, "the symbol (Not set - choose a symbol)", "symbol (Not set - symbol निवडा)")
    underlying = instrument_master.underlying_of(a.symbol) if a.symbol else shown
    is_index = underlying in instrument_master.INDEX_SYMBOLS or a.instrument == "index"
    vehicle = a.vehicle
    if vehicle is None:
        return ({}, notes, tr(lang, f"{shown}: how to take the trade is Not set - choose shares / futures, buy options or sell options",
                              f"{shown}: trade कसा घ्यायचा ते Not set - shares / futures, option buy किंवा option sell निवडा"))
    if a.instrument == "stock" and vehicle != "underlying":
        vehicle = "underlying"
        notes.append(tr(lang, "A cash-market stock has no options - the plan trades the stock itself.",
                        "Cash market stock ला options नसतात - plan मध्ये stock स्वतःच trade होईल."))
    if is_index and vehicle == "underlying":
        # An index itself cannot be bought, so "the underlying" of an index is its futures contract.
        price = f" At about {last_price:,.0f}, one lot's value is that price times the lot size." if last_price else ""
        price_mr = f" सुमारे {last_price:,.0f} भावाला एका lot चे मूल्य = हा भाव × lot size." if last_price else ""
        notes.append(tr(lang, "For your information: a futures lot carries the full lot value (price × lot size) as exposure, and the broker blocks margin of "
                              f"roughly 10-15% of it; gains and losses run on the whole lot value.{price} Buying an option is another way to trade the index - "
                              "the loss is capped at the premium. The plan keeps futures, as you chose.",
                        "माहितीसाठी: futures च्या एका lot मध्ये संपूर्ण lot चे मूल्य (भाव × lot size) गुंतलेले असते आणि broker त्याच्या साधारण 10-15% margin "
                        f"ठेवतो; नफा-तोटा संपूर्ण मूल्यावर होतो.{price_mr} Option buy हा index trade करण्याचा दुसरा मार्ग आहे - तोटा premium इतकाच. "
                        "तुमच्या निवडीप्रमाणे plan मध्ये futures ठेवले आहेत."))
        return ({"instrument_kind": "FUTURE", "expiry_rule": "NEAREST"}, notes,
                tr(lang, f"{underlying} futures, nearest expiry", f"{underlying} futures, जवळची expiry"))
    swing = a.style == "swing"
    if swing and vehicle == "option_sell":
        vehicle = "option_buy"
        notes.append(tr(lang, "Options are never written overnight here - a swing in options is a bought option.",
                        "इथे options रात्रभर विकले (write) जात नाहीत - options मधला swing म्हणजे option buy."))
    if vehicle == "underlying":
        if swing:
            return ({"instrument_kind": "UNDERLYING"}, notes + [tr(lang, "Bought for delivery (CNC) and held until the stop or target; long only - cash shares cannot be held short overnight.",
                                                                    "Delivery (CNC) ने खरेदी, stop किंवा target पर्यंत धरून; फक्त long - cash shares रात्रभर short ठेवता येत नाहीत.")],
                    tr(lang, f"{shown} shares, delivery (swing)", f"{shown} shares, delivery (swing)"))
        return ({"instrument_kind": "UNDERLYING"}, notes, tr(lang, f"{shown} shares (intraday)", f"{shown} shares (intraday)"))
    if vehicle == "option_buy" and swing:
        notes.append(tr(lang, "Monthly expiry for a swing: weekly options lose too much value (theta) while you wait days for the move.",
                        "Swing साठी monthly expiry: काही दिवस वाट पाहताना weekly option चे मूल्य (theta) खूप घटते."))
        return ({"instrument_kind": "OPTION", "option_position": "BUY", "expiry_rule": "MONTHLY", "strike_rule": "ITM", "strike_offset": 1}, notes,
                tr(lang, f"Buy one-step in-the-money {underlying} options, monthly expiry, held for days",
                   f"{underlying} चा एक step ITM option buy, monthly expiry, काही दिवस धरून"))
    if vehicle == "option_buy":
        expiry = "NEXT" if is_index else "NEAREST"
        if expiry == "NEXT":
            notes.append(tr(lang, "The next weekly expiry is used, not the nearest: expiry-day options lose value very fast (theta) and swing wildly.",
                            "जवळची नव्हे तर पुढची weekly expiry वापरली आहे: expiry च्या दिवशी option चे मूल्य वेगाने घटते (theta) आणि भाव खूप उड्या मारतो."))
        return ({"instrument_kind": "OPTION", "option_position": "BUY", "expiry_rule": expiry, "strike_rule": "ITM", "strike_offset": 1}, notes,
                tr(lang, f"Buy one-step in-the-money {underlying} options (CE on a long signal, PE on a short), {expiry.lower()} expiry",
                   f"{underlying} चा एक step ITM option buy (long signal ला CE, short ला PE), {'पुढची' if expiry == 'NEXT' else 'जवळची'} expiry"))
    structure = {"BULLISH": "BULL_PUT_SPREAD", "BEARISH": "BEAR_CALL_SPREAD"}.get(bias, "IRON_CONDOR")
    # P0.10: the trader chose option selling - it stays selling (always hedged); the alternative is information only.
    notes.append(tr(lang, f"You chose option selling. Here it is always a hedged {structure.replace('_', ' ').lower()} (the bought wing caps the worst case); "
                          "one bad day can still cost several weeks of premium. Option buying caps the loss at the premium paid - change the answer to "
                          "\"Buy options\" if you prefer that.",
                    f"तुम्ही option selling निवडले. इथे ते नेहमी hedge असलेला {structure.replace('_', ' ').lower()} असतो (विकत घेतलेला wing जास्तीत जास्त "
                    "तोटा मर्यादित ठेवतो); तरीही एका वाईट दिवसात काही आठवड्यांचा premium जाऊ शकतो. Option buying मध्ये तोटा भरलेल्या premium इतकाच असतो - "
                    "तसे हवे असल्यास उत्तर \"Option buy\" करा."))
    # Owner order EXIT-ONLY: no prefilled target / stop on the credit - his own combined stop / target only (set on the
    # deployment form), never a number the interview chose for him.
    return ({"instrument_kind": "OPTION", "option_strategy": structure, "expiry_rule": "NEAREST", "spread_width": 2}, notes,
            tr(lang, f"{structure.replace('_', ' ').title()} on {underlying}",
               f"{underlying} वर {structure.replace('_', ' ').title()}"))


# M68 PR-8 (TS1-077): the contract values the plan picked for the trader (not his answers): shown as suggestions, and a
# deploy carries them only once he ticks that he accepts them (`accept_suggested`). What to trade (the instrument from his
# own vehicle answer, buying or writing) is his own choice; an index's "underlying" being its futures is a market fact.
_EXPIRY_WORDS = {"NEAREST": "Nearest", "NEXT": "Next", "MONTHLY": "Monthly"}
_STRIKE_WORDS = {"ATM": "At the money", "ITM": "In the money", "OTM": "Out of the money"}


def suggested_contract(contract: dict) -> list[dict]:
    """The plan's own contract picks as {key, label, value}: expiry, strike, structure, width, credit levels. Empty when
    the plan picked none (the stock itself)."""
    out: list[dict] = []
    if contract.get("option_strategy"):
        out.append({"key": "option_strategy", "label": "Structure", "value": str(contract["option_strategy"]).replace("_", " ").capitalize()})
    if contract.get("expiry_rule"):
        out.append({"key": "expiry_rule", "label": "Expiry", "value": _EXPIRY_WORDS.get(contract["expiry_rule"], contract["expiry_rule"])})
    if contract.get("strike_rule"):
        steps = int(contract.get("strike_offset") or 0)
        words = _STRIKE_WORDS.get(contract["strike_rule"], contract["strike_rule"])
        out.append({"key": "strike_rule", "label": "Strike", "value": f"{words}, {steps} step{'s' if steps != 1 else ''}" if steps else words})
    if contract.get("spread_width") is not None and contract.get("option_strategy"):
        out.append({"key": "spread_width", "label": "Spread width", "value": f"{int(contract['spread_width'])} strikes"})
    if contract.get("target_credit_pct") is not None:
        out.append({"key": "target_credit_pct", "label": "Take profit", "value": f"{float(contract['target_credit_pct']):g} % of the credit"})
    if contract.get("stop_credit_pct") is not None:
        out.append({"key": "stop_credit_pct", "label": "Stop", "value": f"{float(contract['stop_credit_pct']):g} % of the credit"})
    return out


def suggested_text(items: list[dict]) -> str:
    return "; ".join(f"{i['label']} {i['value']}" for i in items)


# --- the plan ---------------------------------------------------------------------------------------------

STRUCTURE_MR = {"UPTREND": "वरचा कल (higher high / higher low)", "DOWNTREND": "खालचा कल (lower high / lower low)", "RANGE": "range - स्पष्ट कल नाही"}
STYLE_EN = {"scalping": "scalping", "intraday": "intraday", "positional": "calmer trend-following intraday", "swing": "swing (overnight)"}
STYLE_MR = {"scalping": "scalping", "intraday": "intraday", "positional": "शांत, trend सोबतच्या intraday", "swing": "swing (रात्रभर)"}


def _money(v: float) -> str:
    return f"₹{v:,.0f}"


EVIDENCE_CANDIDATES = 3
EVIDENCE_BARS = {1: 1500, 3: 800}      # base minutes -> candles walked for evidence (default 500)


def _compatible(strategy, base_tf: str) -> bool:
    base = timeframe_minutes(base_tf) or 0
    needed = [timeframe_minutes(tf) for tf in strategy.timeframes]
    return bool(base) and all(n is not None and n >= base and n % base == 0 for n in needed)


# Evidence is measured on one fixed book so it does not depend on the option being shown, and cached: a refinement round
# re-uses the walks it already did on the same candles. DEF-0 D2: no built-in capital or risk - one lot per trade on the
# PAPER starting balance (`run_backtest`), no limits.
EVIDENCE_RISK = RiskConfig()
_EVIDENCE_CACHE: "OrderedDict[tuple, Tuple[float, dict, Optional[dict]]]" = OrderedDict()
_EVIDENCE_CACHE_SIZE = 256
_EVIDENCE_LOCK = Lock()


def _evidence_key(strategy_id: str, df: pd.DataFrame, base_tf: str, symbol: str, lang: str) -> tuple:
    return (strategy_id, base_tf, symbol.upper(), lang, len(df), str(df.index[0]), str(df.index[-1]), round(float(df["close"].iloc[-1]), 4))


def _evidence(lang: str, strategy, df: pd.DataFrame, base_tf: str, symbol: str, cfg: Optional[RiskConfig] = None) -> Tuple[float, dict, Optional[dict]]:
    key = _evidence_key(strategy.id, df, base_tf, symbol, lang)
    with _EVIDENCE_LOCK:
        if key in _EVIDENCE_CACHE:
            _EVIDENCE_CACHE.move_to_end(key)
            return _EVIDENCE_CACHE[key]
    bars = EVIDENCE_BARS.get(timeframe_minutes(base_tf) or 5, 500)
    run = evaluate_on_candles(strategy, df.iloc[-bars:], base_tf, symbol, EVIDENCE_RISK)
    score = 0.0
    if run.total_trades >= 5:
        pf = run.profit_factor if run.profit_factor is not None else (3.0 if run.net_pnl > 0 else 0.0)
        score = min(float(pf), 3.0) + (1.0 if run.net_pnl > 0 else -1.0)
        text = tr(lang, f"{run.total_trades} trades on recent candles, win rate {run.win_rate:.0f}%, net {_money(run.net_pnl)} (one lot per trade)",
                  f"अलीकडच्या candles वर {run.total_trades} trades, win rate {run.win_rate:.0f}%, निव्वळ {_money(run.net_pnl)} (प्रत्येक trade एक lot)")
    elif run.reason and not run.total_trades:
        text = tr(lang, "not enough candles to test it here", "इथे तपासायला पुरेसे candles नाहीत")
    else:
        score = 0.25 if run.net_pnl > 0 else -0.25 if run.total_trades else 0.0
        text = tr(lang, f"only {run.total_trades} trade(s) on recent candles - too few to judge", f"अलीकडच्या candles वर फक्त {run.total_trades} trade - ठरवायला खूप कमी")
    evidence = {"tested": True, "total_trades": run.total_trades, "win_rate": run.win_rate, "net_pnl": run.net_pnl,
                "profit_factor": run.profit_factor, "text": text}
    out = (score, evidence, None if run.last_signal is None else run.last_signal.model_dump(mode="json"))
    with _EVIDENCE_LOCK:
        _EVIDENCE_CACHE[key] = out
        while len(_EVIDENCE_CACHE) > _EVIDENCE_CACHE_SIZE:
            _EVIDENCE_CACHE.popitem(last=False)
    return out


def _rank(a: InterviewAnswers, market: dict, df: pd.DataFrame, base_tf: str, cfg: RiskConfig, *,
          exclude: tuple[str, ...] = (), family_bonus: dict[str, float] | None = None, read_symbol: str | None = None) -> list[dict]:
    """Fit first (style, regime, goal) for every candidate; the best few are then walked over
    the recent candles for evidence - a backtest per strategy is the slow part."""
    regime = market["regime"]["kind"]
    conf = float(market["regime"]["confidence"] or 0)
    lang = a.language
    symbol = read_symbol or a.symbol
    if not symbol:
        raise ValueError(needs_setting_text(["symbol"]))            # M68: the candles read are this symbol's own
    ranked: List[dict] = []
    for sid, p in PROFILES.items():
        if (a.style is not None and a.style not in p.styles) or sid in exclude:     # M68: style Not set = no style filter
            continue
        try:
            strategy = copy.copy(registry.get(sid))
        except KeyError:
            continue
        if not _compatible(strategy, base_tf):
            continue
        fit = regime_fit(p.family, regime, conf)
        goal = 1.0 if (a.goal == "big_trends" and p.family in ("trend", "breakout")) or (a.goal == "steady" and p.family in ("reversion", "momentum")) else 0.0
        goal += (family_bonus or {}).get(p.family, 0.0)
        ranked.append({
            "strategy_id": sid, "name": strategy.name, "family": p.family, "timeframes": list(strategy.timeframes),
            "description": tr(lang, p.en, p.mr), "regime_fit": fit, "score": round(fit * 2 + goal, 2),
            "evidence": {"tested": False, "total_trades": 0, "win_rate": 0.0, "net_pnl": 0.0, "profit_factor": None,
                         "text": tr(lang, "not tested - it fits this market less well", "तपासली नाही - या market ला कमी जुळते")},
            "last_signal": None, "_strategy": strategy,
        })
    ranked.sort(key=lambda r: r["score"], reverse=True)
    top = ranked[:EVIDENCE_CANDIDATES]
    with ThreadPoolExecutor(max_workers=EVIDENCE_CANDIDATES) as pool:
        results = list(pool.map(lambda r: _evidence(lang, r["_strategy"], df, base_tf, symbol), top))
    for r, (score, evidence, last_signal) in zip(top, results):
        r["score"] = round(r["score"] + score, 2)
        r["evidence"], r["last_signal"] = evidence, last_signal
    for r in ranked:
        r.pop("_strategy", None)
    ranked.sort(key=lambda r: (r["score"], r["evidence"]["tested"], r["evidence"]["net_pnl"], r["evidence"]["total_trades"]), reverse=True)
    return ranked


def build_plan(a: InterviewAnswers, df: pd.DataFrame, base_tf: str, *, ceilings: Optional[Dict[str, float]] = None,
               data_source: str = "sample", read_symbol: Optional[str] = None) -> dict:
    market = analyse_market(df, base_tf, a.language)
    cfg, risk_notes = risk_plan(a, ceilings)
    ranked = _rank(a, market, df, base_tf, cfg, read_symbol=read_symbol)
    return compose_plan(a, market, ranked, ranked[0] if ranked else None, cfg, risk_notes, data_source)


def default_exit_rules(a: InterviewAnswers) -> dict:
    """DEF-0 D3 (owner, 28 Oct): no built-in exit - no break-even move and no time exit unless the trader sets one."""
    return {"break_even_at_r": None, "time_exit_at": None}


def compose_plan(a: InterviewAnswers, market: dict, ranked: List[dict], pick: Optional[dict], cfg: RiskConfig, risk_notes: List[str],
                 data_source: str, *, exit_rules: Optional[dict] = None, alternatives: Optional[List[dict]] = None,
                 extra_contract_notes: Optional[List[str]] = None) -> dict:
    """Every sentence of a plan for one strategy pick and one risk configuration (Phase AQ builds
    three of these, one per option)."""
    lang = a.language
    warnings: List[str] = []
    if not ranked:
        warnings.append(tr(lang, "No strategy could be tested on these candles - load more history (a longer lookback) and try again.",
                           "या candles वर एकही strategy तपासता आली नाही - जास्त history (मोठा lookback) घेऊन पुन्हा प्रयत्न करा."))
    alternatives = [r for r in ranked if pick is None or r["strategy_id"] != pick["strategy_id"]][:2] if alternatives is None else alternatives
    contract, contract_notes, contract_text = contract_plan(a, market["bias"], market.get("last_price"))
    contract_notes = contract_notes + (extra_contract_notes or [])

    # Market sentences.
    t = market["today"]
    s = market["structure"]
    m_lines = [
        tr(lang, f"Today: {t['change_pct']:+.2f}% from the open ({ {'UP': 'up', 'DOWN': 'down', 'SIDEWAYS': 'flat'}[t['trend']] }), price {'above' if t['above_vwap'] else 'below'} VWAP {t['vwap']:,}.",
           f"आज: open पासून {t['change_pct']:+.2f}% ({ {'UP': 'वर', 'DOWN': 'खाली', 'SIDEWAYS': 'सपाट'}[t['trend']] }), भाव VWAP {t['vwap']:,} च्या {'वर' if t['above_vwap'] else 'खाली'}."),
        tr(lang, f"Latest trend ({market['higher_timeframe']}): {market['higher_regime_text']}.", f"मोठा trend ({market['higher_timeframe']}): {market['higher_regime_text']}."),
        tr(lang, f"Current regime ({market['work_timeframe']}): {market['regime_text']} - {'; '.join(market['regime']['reasons'][:2])}.",
           f"सध्याची स्थिती ({market['work_timeframe']}): {market['regime_text']} - {'; '.join(market['regime']['reasons'][:2])}."),
        tr(lang, f"Market structure: {s['trend'].lower()}" + (f", last {s['last_event']['event']} {s['last_event']['direction'].lower()} at {s['last_event']['level']:,}" if s["last_event"] else "") + ".",
           f"Market structure: {STRUCTURE_MR.get(s['trend'], s['trend'])}" + (f", शेवटचा {s['last_event']['event']} ({s['last_event']['direction'].lower()}) {s['last_event']['level']:,} वर" if s["last_event"] else "") + "."),
    ]
    if market["support"] or market["resistance"]:
        sup = f"{market['support']['low']:,}-{market['support']['high']:,}" if market["support"] else "-"
        res = f"{market['resistance']['low']:,}-{market['resistance']['high']:,}" if market["resistance"] else "-"
        m_lines.append(tr(lang, f"Nearest support {sup}, resistance {res} (last price {market['last_price']:,}).",
                          f"जवळचा support {sup}, resistance {res} (सध्याचा भाव {market['last_price']:,})."))
    # P0.9: no "overall bias" - the plan states the data (trend per timeframe, structure, levels), not a market direction.
    view_map = {"bullish": "BULLISH", "bearish": "BEARISH", "neutral": "NEUTRAL"}
    if a.view in ("bullish", "bearish") and market["bias"] not in ("NEUTRAL", view_map[a.view]):
        warnings.append(tr(lang, f"Your view ({a.view}) and the data's trend read differ. Each template's rules take only the signals its own filters confirm, whatever the view.",
                           f"तुमचे मत ({'तेजीचे' if a.view == 'bullish' else 'मंदीचे'}) आणि data चे trend वाचन वेगळे आहे. प्रत्येक template फक्त त्याच्या filters ने पक्के केलेले signals घेतो."))
    if market["volatile"] and cfg.risk_per_trade_pct is not None:     # sizing by the stop distance needs his risk per trade
        warnings.append(tr(lang, "The market is volatile right now: stops are wider in rupees, so the engine sizes fewer lots.",
                           "सध्या market अस्थिर आहे: stop रुपयांत मोठा असतो त्यामुळे engine कमी lots घेईल."))
    if data_source == "sample":
        warnings.append(tr(lang, "This read used SAMPLE candles. Switch Data to broker candles for the real market today.",
                           "हे विश्लेषण SAMPLE candles वर आहे. आजच्या खऱ्या market साठी Data मध्ये broker candles निवडा."))

    # Strategy sentences.
    s_lines: List[str] = []
    regime_filter: List[str] = []
    if pick:
        fam_en, fam_mr = FAMILY_TEXT[pick["family"]]
        regime_filter = REGIME_FILTERS[pick["family"]]
        # P0.8-D: templates are described, ranked by data and chosen by the trader - never recommended.
        s_lines += [
            tr(lang, f"This template: {pick['name']} ({fam_en}, {'/'.join(pick['timeframes'])}). A description of its rules, not a recommendation - you choose.",
               f"हे template: {pick['name']} ({fam_mr}, {'/'.join(pick['timeframes'])}). त्याच्या नियमांचे वर्णन, शिफारस नाही - निवड तुमची."),
            pick["description"],
            tr(lang, f"Backtest on these candles ({market['regime_text']} regime): {pick['evidence']['text']}.",
               f"या candles वरचा backtest ({market['regime_text']} स्थिती): {pick['evidence']['text']}."),
            # Handover 5 C: the indicator regime is a diagnostic only - it is recorded, it never blocks an entry.
            tr(lang, f"It is built for these regimes: {', '.join(regime_filter)}. The regime is only recorded for review; it never blocks an entry.",
               f"हा या स्थितींसाठी बनवला आहे: {', '.join(regime_filter)}. स्थिती फक्त नोंदवली जाते; ती entry कधीच थांबवत नाही."),
        ]
        if pick["regime_fit"] < 2:
            warnings.append(tr(lang, "This template does not fit today's regime well - its rules would produce few or no trades today.",
                               "हे template आजच्या market स्थितीला नीट जुळत नाही - आज त्याचे नियम कमी किंवा शून्य trades देतील."))
        if pick["evidence"]["total_trades"] >= 5 and pick["evidence"]["net_pnl"] <= 0:
            warnings.append(tr(lang, "On these candles this template lost money. Any template is judged on 30+ paper trades, not on one backtest.",
                               "या candles वर या template ने तोटा दाखवला. कोणतेही template एका backtest वर नाही, 30+ PAPER trades वर तपासले जाते."))
        for alt in alternatives:
            s_lines.append(tr(lang, f"Other template: {alt['name']} - {alt['evidence']['text']}.", f"दुसरे template: {alt['name']} - {alt['evidence']['text']}."))

    # Risk and capital sentences - DEF-0: only the limits the trader set; the rest are said to be off.
    per_trade, per_day = cfg.risk_amount(), cfg.daily_loss_amount()
    r_lines = []
    if per_trade is not None:
        r_lines.append(tr(lang, f"Risk per trade: {cfg.risk_per_trade_pct:g}% of trading capital = {_money(per_trade)}. The quantity is calculated from this and the stop distance - never chosen by feel.",
                          f"एका trade चा risk: trading भांडवलाच्या {cfg.risk_per_trade_pct:g}% = {_money(per_trade)}. Quantity यावरून आणि stop च्या अंतरावरून मोजली जाते - मनाने नाही."))
    elif cfg.risk_per_trade_pct is not None:
        r_lines.append(tr(lang, f"Risk per trade: {cfg.risk_per_trade_pct:g}% of your capital (enter your capital to see it in rupees).",
                          f"एका trade चा risk: तुमच्या भांडवलाच्या {cfg.risk_per_trade_pct:g}% (रुपयांत पाहण्यासाठी भांडवल लिहा)."))
    if per_day is not None:
        r_lines.append(tr(lang, f"Daily loss limit: {cfg.max_daily_loss_pct:g}% = {_money(per_day)} - then no new trades that day.",
                          f"दिवसाची तोटा मर्यादा: {cfg.max_daily_loss_pct:g}% = {_money(per_day)} - त्यानंतर त्या दिवशी नवीन trade नाही."))
    elif cfg.max_daily_loss_pct is not None:
        r_lines.append(tr(lang, f"Daily loss limit: {cfg.max_daily_loss_pct:g}% of your capital - then no new trades that day.",
                          f"दिवसाची तोटा मर्यादा: भांडवलाच्या {cfg.max_daily_loss_pct:g}% - त्यानंतर त्या दिवशी नवीन trade नाही."))
    r_lines.append(tr(lang, "Every other limit (trades a day, open positions, losses in a row, cool-down, drawdown) is off until you set it in My limits.",
                      "बाकी सर्व मर्यादा (दिवसाचे trades, open positions, सलग तोटे, cool-down, drawdown) तुम्ही My limits मध्ये ठेवेपर्यंत बंद आहेत."))
    r_lines += risk_notes
    c_lines = []
    if cfg.capital is not None:
        c_lines.append(tr(lang, f"The risk settings are computed on a trading capital of {_money(cfg.capital)} - the figure you entered. How much of your money to put to work is your decision; the platform does not advise on allocation.",
                          f"Risk settings {_money(cfg.capital)} या trading भांडवलावर मोजल्या आहेत - तुम्ही दिलेला आकडा. किती पैसे वापरायचे हा निर्णय तुमचा; platform allocation चा सल्ला देत नाही."))
    rr = cfg.min_risk_reward
    breakeven_win = 100.0 / (1.0 + rr)
    exit_rules = exit_rules or default_exit_rules(a)
    rr_lines = ([] if rr <= 0 else [         # DEF-0: no minimum reward:risk unless the trader set one
        tr(lang, f"Minimum reward:risk 1:{rr:g} - a trade that cannot make {rr:g}x its risk is skipped. Arithmetic: at 1:{rr:g} the break-even win rate before costs is {breakeven_win:.0f}%; brokerage, taxes and slippage raise it - judge the backtest's net figures, not this ratio.",
           f"किमान reward:risk 1:{rr:g} - risk च्या {rr:g} पट नफा शक्य नसेल तर trade घेत नाही. गणित: 1:{rr:g} वर खर्चाआधीचा break-even win rate {breakeven_win:.0f}% आहे; brokerage, कर आणि slippage तो वाढवतात - या गुणोत्तरावर नाही, backtest च्या निव्वळ आकड्यांवर ठरवा.")]) + ([
        tr(lang, f"Stop moves to cost once the trade is {exit_rules['break_even_at_r']:g}R in profit; it never moves against you.",
           f"Trade {exit_rules['break_even_at_r']:g}R नफ्यात आला की stop खरेदी भावावर येतो; stop कधीच विरुद्ध दिशेने सरकत नाही."),
    ] if exit_rules.get("break_even_at_r") else [])
    if exit_rules["time_exit_at"]:
        at = exit_rules["time_exit_at"]                 # M68 PR-8: the trader's own time, never a fixed one in the text
        rr_lines.append(tr(lang, f"Everything still open is closed at {at} - no overnight risk.", f"{at} ला उघडे असलेले सगळे trades बंद - रात्रीचा risk नाही."))
    elif a.style == "swing":
        rr_lines.append(tr(lang, "Held overnight: the stop sits with the broker (re-armed every morning) and the trade runs for days until the stop or a target.",
                           "रात्रभर धरले जाते: stop broker कडे असतो (रोज सकाळी पुन्हा लावला जातो) आणि trade stop किंवा target पर्यंत काही दिवस चालतो."))
    k_lines = [contract_text] + contract_notes
    missing = unanswered(a)
    if missing:
        k_lines.append(tr(lang, f"Not set - answer before a deploy: {', '.join(missing)}.",
                          f"Not set - deploy आधी उत्तर द्या: {', '.join(missing)}."))
    suggested = suggested_contract(contract)
    if suggested:
        k_lines.append(tr(lang, f"Values the plan picked, applied only if you accept them: {suggested_text(suggested)}.",
                          f"Plan ने निवडलेली मूल्ये, तुम्ही स्वीकारली तरच लागू: {suggested_text(suggested)}."))
    # SB-UX SU4: only what the template and the trader's own settings check - no rule the trader did not state.
    checklist = [
        tr(lang, "The template's own entry rules hold on a closed candle", "Template चे स्वतःचे entry नियम बंद candle वर पूर्ण होतात"),
        *([tr(lang, f"Reward at least {rr:g}x the risk (your minimum)", f"नफा risk च्या किमान {rr:g} पट (तुमची मर्यादा)")] if rr > 0 else []),
        *([tr(lang, f"Size from your risk per trade ({cfg.risk_per_trade_pct:g}%)", f"Size तुमच्या एका trade च्या risk वरून ({cfg.risk_per_trade_pct:g}%)")]
          if cfg.risk_per_trade_pct is not None else []),
        *([tr(lang, f"Your daily loss limit ({cfg.max_daily_loss_pct:g}%)", f"तुमची दिवसाची तोटा मर्यादा ({cfg.max_daily_loss_pct:g}%)")]
          if cfg.max_daily_loss_pct is not None else []),
    ]
    # P0.8-D: what the platform's process is if the trader chooses a template - not an instruction to trade.
    steps = [
        tr(lang, "If you choose a template: read its rules and backtest above; the risk settings apply only when you press the button.",
           "तुम्ही template निवडलेत तर: वरचे नियम आणि backtest वाचा; risk settings फक्त button दाबल्यावर लागू होतात."),
        tr(lang, "On this platform anything new runs in PAPER first - the worker trades it with no real money.",
           "या platform वर नवीन काहीही आधी PAPER मध्ये चालते - worker खऱ्या पैशाशिवाय trade करतो."),
        tr(lang, "The PAPER record after 2 weeks or 30 trades shows win rate, average win vs loss and rule breaks.",
           "2 आठवडे किंवा 30 trades नंतर PAPER चा record win rate, सरासरी नफा विरुद्ध तोटा आणि नियम मोडले का ते दाखवतो."),
        tr(lang, "LIVE is possible only through the Go-Live checklist; whether to go LIVE is your decision.",
           "LIVE फक्त Go-Live checklist मधूनच शक्य; LIVE जायचे की नाही हा निर्णय तुमचा."),
    ]
    sections = [
        {"id": "market", "title": tr(lang, "Market view", "Market चे विश्लेषण"), "title_mr": "Market चे विश्लेषण", "lines": m_lines},
        {"id": "strategy", "title": tr(lang, "Template (you choose)", "Template (तुम्ही निवडा)"), "title_mr": "Template (तुम्ही निवडा)", "lines": s_lines},
        {"id": "risk", "title": tr(lang, "Risk management", "Risk management"), "title_mr": "Risk management", "lines": r_lines},
        {"id": "capital", "title": tr(lang, "Capital in these settings", "या settings मधले भांडवल"), "title_mr": "या settings मधले भांडवल", "lines": c_lines},
        {"id": "rr", "title": tr(lang, "Risk : reward and exits", "Risk : reward आणि exit"), "title_mr": "Risk : reward आणि exit", "lines": rr_lines},
        {"id": "contract", "title": tr(lang, "What will be traded", "काय trade होईल"), "title_mr": "काय trade होईल", "lines": k_lines},
        {"id": "checklist", "title": tr(lang, "Checked before every trade", "प्रत्येक trade आधी तपासले जाते"), "title_mr": "प्रत्येक trade आधी तपासले जाते", "lines": checklist},
        {"id": "steps", "title": tr(lang, "How it works if you choose", "निवडल्यास पुढे काय होते"), "title_mr": "निवडल्यास पुढे काय होते", "lines": steps},
    ]
    deployment = None
    if pick:
        swing = a.style == "swing"
        # M68: the symbol is his answer (None = Not set, asked for at the deploy); a non-swing bot sends no base candles -
        # the deploy takes the strategy's own smallest candle (_own_base); no holding is chosen for an unanswered style.
        deployment = {"strategy_id": pick["strategy_id"], "symbol": a.symbol.upper() if a.symbol else None,
                      **({"timeframe": "day"} if swing else {}),
                      "mode": "PAPER", **contract, "exit_rules": exit_rules, "regime_filter": regime_filter,
                      "holding": "SWING" if swing else ("INTRADAY" if a.style else None)}
    return {
        "language": lang, "answers": a.model_dump(), "market": market, "recommended": pick, "alternatives": alternatives,
        "ranking": [{"strategy_id": r["strategy_id"], "name": r["name"], "score": r["score"]} for r in ranked],
        "risk_config": cfg.model_dump(), "deployment": deployment, "suggested": suggested if deployment else [], "sections": sections, "warnings": warnings,
        "unanswered": missing,
        "ai_prompt": ai_prompt(a, market, cfg, pick), "disclaimer": DISCLAIMER[lang],
    }


def ai_prompt(a: InterviewAnswers, market: dict, cfg: RiskConfig, pick: Optional[dict]) -> str:
    """A complete request for the external AI generator, so a custom rule set starts from the
    same interview and market read instead of a one-line wish."""
    sup, res = market.get("support"), market.get("resistance")
    parts = [
        f"I am a {a.experience} trader. "
        + (f"Capital for trading {cfg.capital:,.0f} INR; " if cfg.capital is not None else "Capital not given; ")
        + (f"risk {cfg.risk_per_trade_pct:g}% per trade" if cfg.risk_per_trade_pct is not None else "no risk per trade set")
        + (f", daily loss limit {cfg.max_daily_loss_pct:g}%." if cfg.max_daily_loss_pct is not None else ", no daily loss limit."),
        f"Style: {a.style or NOT_SET_LABEL}. Instrument: {a.symbol.upper() if a.symbol else NOT_SET_LABEL} via "
        f"{a.vehicle.replace('_', ' ') if a.vehicle else NOT_SET_LABEL}. Goal: {a.goal.replace('_', ' ')}. Time: {a.time.replace('_', ' ')}.",
        f"Market now: today {market['today']['change_pct']:+.2f}% ({market['today']['trend'].lower()}), price {'above' if market['today']['above_vwap'] else 'below'} VWAP; "
        f"{market['work_timeframe']} regime {market['regime']['kind']}, {market['higher_timeframe']} regime {market['higher_regime']['kind']}; "
        f"structure {market['structure']['trend']}; overall bias {market['bias']}"
        + (f"; support {sup['low']}-{sup['high']}" if sup else "") + (f"; resistance {res['low']}-{res['high']}" if res else "") + ".",
        # SB-UX SU4: the request carries no stop, target or reward:risk the trader did not state.
        "Build one rule-based strategy that fits this regime. Use only the limits stated here; add no stop, target or minimum reward:risk of your own."
        + (f" My minimum reward:risk is 1:{cfg.min_risk_reward:g}." if cfg.min_risk_reward > 0 else ""),
    ]
    if pick:
        parts.append(f"For reference, the template ranked first on these candles was {pick['name']} (ranking by regime fit and backtest evidence, not a recommendation).")
    return " ".join(parts)


def frame_from_candles(candles) -> pd.DataFrame:
    from app.core.models import bars_to_dataframe
    df = bars_to_dataframe(candles)
    if df.index.tz is None:
        df.index = df.index.tz_localize("UTC")
    return df


__all__ = ["QUESTIONS", "InterviewAnswers", "REQUIRED_ANSWERS", "unanswered", "needs_setting_text", "needs_setting_detail", "is_vague", "prefill_from_prompt", "start", "analyse_market", "risk_plan",
           "contract_plan", "build_plan", "regime_fit", "frame_from_candles"]
