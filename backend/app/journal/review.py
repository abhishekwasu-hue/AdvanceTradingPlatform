"""Z6-b / P1-e: the weekly review - every number from the trader's own journal, then plain-language lines that only
describe those numbers.

`build_review()` is pure: it takes the week's trades, their tags (as counted by the score rules), the week's discipline
score and the trader's own previous weeks, and returns:
A "trade" here is one decision: the legs of a multi-leg structure are summed into one trade (P&L, charges, the group's
risk from its max loss), exactly as the discipline score counts them; `legs` says how many order legs that was.
* totals      - trades, legs, closed / open, wins / losses, win rate, net and gross P&L, charges, average R,
                expectancy per closed trade (rupees and R), profit factor, largest win / loss, average holding time;
* by_setup    - the same per setup, with `what_worked` (setups with a positive net) and `what_lost` (negative net);
* behaviours  - per behaviour tag: trades, net P&L and average R of the closed tagged trades;
* costliest   - the behaviour whose tagged trades lost the most this week (a fact from the data, not a suggestion);
* discipline  - the week's score with its components;
* history     - the trader's own previous weeks (score, trades, net P&L, average R) - never anyone else's;
* lines       - the facts above as short English sentences. They describe; they never tell the trader what to do.

The Copilot may narrate `lines` (`copilot.narrate`: numbers checked against the facts, advice words filtered); when it
cannot, the lines are the explanation. On top of the Copilot's own filter, a narration of the review must pass
`advice_in()`: a review describes a week that is over, so any instruction (you should / must / need to, consider,
avoid, try...), a sentence that opens with a command, anything about next week or tomorrow, or a buy / sell / size word
sends the explanation back to the rule lines. So does a reply the Copilot's filter "framed" (a specific call).
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from app.journal.settings import DisciplineSettings

TAG_LABELS: Dict[str, str] = {
    "revenge_trade": "revenge trade", "fomo_entry": "FOMO entry", "averaging_loser": "averaging a loser",
    "moved_stop_against": "stop moved against the position", "no_stop": "no stop", "overtrading": "overtrading",
    "early_exit": "early exit before target", "held_through_event": "held through an event",
}
COMPONENT_LABELS: Dict[str, str] = {
    "stop_discipline": "stop discipline", "plan_adherence": "plan adherence", "emotional_control": "emotional control",
    "frequency_control": "trade frequency", "event_awareness": "event awareness",
}
DISCLAIMER = ("Numbers from your own journal for this week. This review describes what happened; it is education, "
              "not investment advice, and it does not suggest any trade.")


@dataclass(frozen=True)
class ReviewTrade:
    """One decision: a single trade, or every leg of one multi-leg structure summed (`service.review_trades`)."""
    id: int
    setup: str
    unit: str
    pnl: Optional[float]           # net of charges; None while open (a structure: while any leg is open)
    charges: float
    risk: float                    # initial stop distance x quantity, a structure's max loss (0 = no valid stop)
    holding_minutes: Optional[float]
    trade_ids: Tuple[int, ...] = ()   # the trade rows (legs) in this decision; empty = just `id`
    manual: bool = False              # M88: an outside-AiAlgoDesk entry (`id` is its manual entry id): no detector tag sits on it

    @property
    def rows(self) -> Tuple[int, ...]:
        return self.trade_ids or (self.id,)

    @property
    def closed(self) -> bool:
        return self.pnl is not None

    @property
    def r(self) -> Optional[float]:
        return self.pnl / self.risk if self.pnl is not None and self.risk > 0 else None


# --- the strict advice check for a narrated review --------------------------------------------------------------------

_ADVICE_ANYWHERE = [re.compile(p, re.IGNORECASE) for p in (
    r"\byou(?:'d| would| will)? (?:should|must|need to|have to|ought to|could|might want to|may want to|want to)\b",
    r"\b(?:should|must|ought to|needs? to|had better)\b",
    r"\b(?:consider(?:ing)?|avoid(?:ing)?|try(?:ing)? to|recommend\w*|suggest\w*|advis\w*|make sure|be sure to|remember to)\b",
    r"\b(?:it (?:would|might|may) be (?:better|wise|best|good)|better to|best to|let's|let us|please)\b",
    r"\b(?:next week|next session|tomorrow|going forward|from now on|in (?:the )?future|next time|in the coming)\b",
    r"\b(?:buy|sell|go long|go short|short (?:it|more|again|the)|size (?:up|down)|increase (?:your |the )?size|reduce (?:your |the )?size|"
    r"cut (?:your |the )?size|add to (?:your |the )?position|average down)\b",
)]
# A sentence that opens with a command ("Stop revenge trading.", "Keep your stops.", "Next week, ...").
_IMPERATIVE_START = re.compile(
    r"^(?:(?:so|then|now|also|and|but|instead|overall),?\s+)?(?:consider|avoid|try|start|keep|focus|make|remember|don't|do|never|always|"
    r"buy|sell|short|size|cut|reduce|increase|add|enter|take|wait|skip|use|move|hold|go|aim|stick|follow|be|stay|let|think|"
    r"reconsider|practice|practise|treat|honour|honor|respect|lower|raise|tighten|widen|trail|protect|scale|ensure|check|"
    # "Stop revenge trading." is a command; "Stop discipline was ..." / "Stop loss hit ..." describe.
    r"stop(?!\s+(?:discipline|loss|losses|level|levels|distance|moved|was|were|hit|order|orders)\b))\b", re.IGNORECASE)


def advice_in(text: str) -> List[str]:
    """What in a narrated review reads as advice (empty = descriptive). Strict on purpose: when in doubt the rule lines,
    which never advise, are the explanation."""
    found: List[str] = []
    for pattern in _ADVICE_ANYWHERE:
        found.extend(m.group(0) for m in pattern.finditer(text))
    for sentence in re.split(r"(?<=[.!?;:])\s+|\n+", text):
        m = _IMPERATIVE_START.match(sentence.strip().lstrip("-*•0123456789. )"))
        if m:
            found.append(m.group(0))
    seen: List[str] = []
    for item in found:
        if item.lower() not in [s.lower() for s in seen]:
            seen.append(item)
    return seen


def _round(value: Optional[float], places: int = 2) -> Optional[float]:
    return None if value is None else round(float(value), places)


def _mean(values: Sequence[float]) -> Optional[float]:
    return sum(values) / len(values) if values else None


def _stats(trades: Sequence[ReviewTrade]) -> Dict[str, Any]:
    closed = [t for t in trades if t.closed]
    pnls = [float(t.pnl) for t in closed if t.pnl is not None]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    rs = [r for r in (t.r for t in closed) if r is not None]
    holds = [t.holding_minutes for t in closed if t.holding_minutes is not None]
    gross_win, gross_loss = sum(wins), -sum(losses)
    return {
        "trades": len(trades), "decisions": len({t.unit for t in trades}), "legs": sum(len(t.rows) for t in trades),
        "closed": len(closed), "open": len(trades) - len(closed),
        "wins": len(wins), "losses": len(losses), "flat": len(pnls) - len(wins) - len(losses),
        "win_rate": _round(100.0 * len(wins) / len(pnls), 1) if pnls else None,
        "net_pnl": round(sum(pnls), 2), "charges": round(sum(t.charges for t in closed), 2),
        "gross_pnl": round(sum(pnls) + sum(t.charges for t in closed), 2),
        "avg_r": _round(_mean(rs)), "r_trades": len(rs), "expectancy": _round(_mean(pnls)),
        "profit_factor": _round(gross_win / gross_loss) if gross_loss > 0 else None,
        "largest_win": _round(max(wins)) if wins else None, "largest_loss": _round(min(losses)) if losses else None,
        "avg_holding_minutes": _round(_mean(holds), 1),
    }


def _n(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


def _money(value: Optional[float]) -> str:
    if value is None:
        return "n/a"
    return f"{'-' if value < 0 else ''}₹{abs(value):,.2f}"


def accepted_summary(trades: Sequence[ReviewTrade], accepted: Iterable[tuple[int, str]], labels: dict[str, str]) -> list[dict[str, Any]]:
    """M76 MP-5 (W-4): per check-card type he pressed Place with, the decisions it was on and how they ended - numbers
    only (trades, closed, won, lost, net P&L of the closed ones). `accepted`: (trade_id, type) from the journal entries.
    A decision counts once per type even when several of its legs carry it. No judgement, no fix line."""
    atp = [t for t in trades if not t.manual]                # M88: a check card is on an AiAlgoDesk trade only
    by_row = {row: t for t in atp for row in t.rows}
    on: dict[str, set[int]] = defaultdict(set)
    for trade_id, wid in accepted:
        if trade_id in by_row:
            on[wid].add(by_row[trade_id].id)
    by_id = {t.id: t for t in atp}
    out = []
    for wid in sorted(on):
        stats = _stats([by_id[i] for i in sorted(on[wid])])
        out.append({"id": wid, "label": labels.get(wid, wid), "trades": stats["trades"], "closed": stats["closed"],
                    "wins": stats["wins"], "losses": stats["losses"], "net_pnl": stats["net_pnl"]})
    return sorted(out, key=lambda a: (-a["trades"], a["id"]))


def build_review(week: str, trades: Sequence[ReviewTrade], counted_tags: Iterable[tuple], score: Dict[str, Any],
                 history: Sequence[Dict[str, Any]], settings: DisciplineSettings,
                 accepted: Sequence[dict[str, Any]] = ()) -> Dict[str, Any]:
    """`counted_tags`: (trade_id, tag) pairs that count under the trader's settings (dismissed ones left out).
    `accepted`: M76 MP-5 - the week's `accepted_summary` (empty: no section, no line)."""
    atp = [t for t in trades if not t.manual]                # a tag sits on an AiAlgoDesk trade row; manual ids are another series
    by_row = {row: t for t in atp for row in t.rows}         # it counts once for its decision
    by_id = {t.id: t for t in atp}
    totals = _stats(trades)
    totals["outside_atp"] = sum(1 for t in trades if t.manual)

    setups: Dict[str, List[ReviewTrade]] = defaultdict(list)
    for t in trades:
        setups[t.setup or "-"].append(t)
    by_setup = sorted(({"setup": name, **_stats(group)} for name, group in setups.items()), key=lambda g: (-g["net_pnl"], g["setup"]))
    what_worked = [g for g in by_setup if g["closed"] and g["net_pnl"] > 0][:3]
    what_lost = sorted((g for g in by_setup if g["closed"] and g["net_pnl"] < 0), key=lambda g: (g["net_pnl"], g["setup"]))[:3]

    tagged: Dict[str, set] = defaultdict(set)
    for trade_id, tag in counted_tags:
        if trade_id in by_row:
            tagged[tag].add(by_row[trade_id].id)
    behaviours = []
    for tag in sorted(tagged):
        group = [by_id[i] for i in sorted(tagged[tag])]
        stats = _stats(group)
        behaviours.append({"tag": tag, "label": TAG_LABELS.get(tag, tag), "trades": stats["trades"], "closed": stats["closed"],
                           "net_pnl": stats["net_pnl"], "avg_r": stats["avg_r"]})
    behaviours.sort(key=lambda b: (b["net_pnl"], b["tag"]))
    losing = [b for b in behaviours if b["closed"] and b["net_pnl"] < 0]
    costliest = losing[0] if losing else None

    review: Dict[str, Any] = {"week": week, "totals": totals, "by_setup": by_setup, "what_worked": what_worked, "what_lost": what_lost,
              "behaviours": behaviours, "costliest": costliest, "discipline": score, "history": list(history),
              "count_unconfirmed": settings.count_unconfirmed, "accepted_warnings": list(accepted), "disclaimer": DISCLAIMER}
    review["lines"] = lines(review)
    return review


def lines(review: Dict[str, Any]) -> List[str]:
    """The review's facts as sentences. Descriptive only: no instruction, no recommendation, no forecast."""
    t = review["totals"]
    out: List[str] = []
    if not t["trades"]:
        out.append(f"No trades were journaled in {review['week']}.")
        return out
    legs = f" ({t['legs']} order legs)" if t.get("legs", t["trades"]) > t["trades"] else ""
    outside = f", {t['outside_atp']} of them done outside AiAlgoDesk" if t.get("outside_atp") else ""
    out.append(f"{review['week']}: {_n(t['trades'], 'trade')}{legs}{outside}, {t['closed']} closed and {t['open']} still open.")
    if t["closed"]:
        win_rate = f"{t['win_rate']:g}%" if t["win_rate"] is not None else "n/a"
        out.append(f"Closed trades: {t['wins']} won, {t['losses']} lost, win rate {win_rate}; net P&L {_money(t['net_pnl'])} "
                   f"after {_money(t['charges'])} in charges.")
        if t["avg_r"] is not None:
            out.append(f"Average result {t['avg_r']:g}R over {_n(t['r_trades'], 'trade')} with a stop; expectancy {_money(t['expectancy'])} per closed trade.")
    for g in review["what_worked"]:
        out.append(f"Setup {g['setup']} made {_money(g['net_pnl'])} over {_n(g['closed'], 'closed trade')}.")
    for g in review["what_lost"]:
        out.append(f"Setup {g['setup']} lost {_money(abs(g['net_pnl']))} over {_n(g['closed'], 'closed trade')}.")
    for b in review["behaviours"]:
        out.append(f"Tagged {b['label']}: {_n(b['trades'], 'trade')}, net {_money(b['net_pnl'])} on the closed ones.")
    for a in review.get("accepted_warnings") or []:
        ended = f", {a['wins']} won and {a['losses']} lost of {a['closed']} closed, net {_money(a['net_pnl'])}" if a["closed"] else ", none closed yet"
        out.append(f"Placed with the line \"{a['label']}\" shown: {_n(a['trades'], 'trade')}{ended}.")
    if review["costliest"]:
        c = review["costliest"]
        out.append(f"The behaviour with the largest loss this week was {c['label']} ({_money(abs(c['net_pnl']))} lost over {_n(c['closed'], 'closed trade')}).")
    score = review["discipline"].get("score")
    if score is not None:
        weakest = sorted((c for c in review["discipline"]["components"] if c["clean_pct"] is not None and c["max_points"] > 0),
                         key=lambda c: (c["clean_pct"], c["name"]))
        detail = ""
        if weakest and weakest[0]["clean_pct"] < 100:
            w = weakest[0]
            detail = f"; the lowest component was {COMPONENT_LABELS.get(w['name'], w['name'])} at {w['clean_pct']:g}% of decisions untagged"
        note = review["discipline"].get("note")
        out.append(f"Discipline score {score} out of 100{' ' + note if note else ''}{detail}.")
    elif review["discipline"].get("note"):
        out.append(f"Discipline score: {review['discipline']['note']}.")
    previous = [h for h in review["history"] if h.get("score") is not None]
    if previous and score is not None:
        last = previous[0]
        change = score - last["score"]
        direction = "up" if change > 0 else ("down" if change < 0 else "unchanged")
        out.append(f"Compared with {last['week']} (score {last['score']}), the score is {direction}" + (f" by {abs(change)}." if change else "."))
    return out
