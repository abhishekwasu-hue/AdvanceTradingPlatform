"""BOT-VISION T5: the exam - a no-regression gate for the Vision prompt, the model and the AI's own lessons.

An exam item is a chart with its known correct reading (his private answer key lives in trade-data, never in this public
repo). Each item is JSON:

    {"id": "...", "context": "<the call's text, as ai.context_text builds it>",
     "swings": [{"id": "S1", "kind": "high", "price": 1.0}, ...],
     "expected": {"trend": "up|down|a range", "compare": "agree|partly|disagree",
                  "primary_kind": "high|low", "alternate_kind": "high|low"}}

`run(items, answer)` asks `answer(item, lessons)` for the provider's raw text (a real call on his key, or recorded
answers), reads it with the production parser (`app.bot_vision.ai.parse`) and scores each section:
  * contract   - the answer could be read at all;
  * trend      - the trend word;
  * compare    - agree / partly / disagree with the bot;
  * scenarios  - the primary's and the alternate's cancel swings are of the expected kind.
`gate(new, base)` lists every section that fell (a change goes live only when none did); `lesson_gate` runs the exam
with and without trial lessons: they go live only if the total rises and no section falls (plan T7.5).
Scores are measured, never tuned to one run. No order is placed, blocked or changed anywhere here (ADR-0006).
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

SECTIONS = ("contract", "trend", "compare", "scenarios")
Answer = Callable[[dict[str, Any], Sequence[str]], "str | None"]


@dataclass
class ExamScore:
    items: int = 0
    passed: dict[str, int] = field(default_factory=lambda: {s: 0 for s in SECTIONS})
    misses: list[tuple[str, str]] = field(default_factory=list)          # (item id, section)

    def rate(self, section: str) -> float:
        return self.passed[section] / self.items if self.items else 0.0

    @property
    def total(self) -> float:
        return sum(self.rate(s) for s in SECTIONS) / len(SECTIONS)

    def as_dict(self) -> dict[str, Any]:
        return {"items": self.items, "total": round(self.total, 4), **{s: round(self.rate(s), 4) for s in SECTIONS}}


def load_items(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _kind(parsed: dict[str, Any], name: str) -> str | None:
    return next((sc.get("cancel_kind") for sc in parsed.get("scenarios") or [] if sc.get("name") == name), None)


def run(items: Iterable[dict[str, Any]], answer: Answer, lessons: Sequence[str] = ()) -> ExamScore:
    from app.bot_vision import ai as AI
    score = ExamScore()
    for item in items:
        score.items += 1
        parsed = AI.parse(answer(item, lessons), item.get("swings") or [])
        exp = item.get("expected") or {}
        checks = {"contract": parsed is not None}
        if parsed is not None:
            checks["trend"] = parsed["reading"]["trend"] == exp.get("trend")
            checks["compare"] = parsed["compare"]["verdict"] == exp.get("compare")
            checks["scenarios"] = (_kind(parsed, "primary") == exp.get("primary_kind")
                                   and _kind(parsed, "alternate") == exp.get("alternate_kind"))
        for section in SECTIONS:
            if checks.get(section):
                score.passed[section] += 1
            else:
                score.misses.append((str(item.get("id")), section))
    return score


def gate(new: dict[str, Any], base: dict[str, Any], tolerance: float = 0.0) -> list[str]:
    """The sections where `new` scored below `base` (minus the tolerance); empty = the change may go live."""
    return [s for s in SECTIONS if float(new.get(s, 0.0)) < float(base.get(s, 0.0)) - tolerance]


def lesson_gate(items: Sequence[dict[str, Any]], answer: Answer, live: Sequence[str], trial: Sequence[str]) -> dict[str, Any]:
    """T7.5: the exam with the live lessons only, then with the trial lessons added."""
    without = run(items, answer, live).as_dict()
    with_trial = run(items, answer, [*live, *trial]).as_dict()
    fell = gate(with_trial, without)
    verdict = "live" if not fell and with_trial["total"] > without["total"] else "drop"
    return {"verdict": verdict, "without": without, "with": with_trial, "fell": fell}


def _recorded(path: Path) -> Answer:
    """Recorded answers (JSON {item id: raw text}): re-score a past run without any provider call."""
    answers = json.loads(path.read_text(encoding="utf-8"))
    return lambda item, _lessons: answers.get(str(item.get("id")))


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="BOT-VISION exam on recorded answers (no provider spend).")
    ap.add_argument("--items", type=Path, required=True, help="the private answer key (JSONL)")
    ap.add_argument("--answers", type=Path, required=True, help="recorded answers: JSON {item id: raw text}")
    ap.add_argument("--baseline", type=Path, help="a stored score (JSON) the new one must not fall below")
    args = ap.parse_args(argv)
    score = run(load_items(args.items), _recorded(args.answers))
    out = score.as_dict()
    print(json.dumps({"score": out, "misses": score.misses[:50]}, indent=1))
    if args.baseline:
        fell = gate(out, json.loads(args.baseline.read_text(encoding="utf-8")))
        if fell:
            print("FELL: " + ", ".join(fell), file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
