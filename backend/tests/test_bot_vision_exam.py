"""BOT-VISION T5: the exam scores each section with the production parser and gates prompts, models and lessons."""
from __future__ import annotations

import json

from evals import bot_vision_exam as E

SW = [{"id": "S1", "kind": "high", "price": 110.0}, {"id": "S2", "kind": "low", "price": 90.0}]


def _item(i, trend="down", compare="agree", prim="high", alt="low"):
    return {"id": f"x{i}", "context": "synthetic", "swings": SW,
            "expected": {"trend": trend, "compare": compare, "primary_kind": prim, "alternate_kind": alt}}


def _text(trend="down", compare="agree", prim="S1", alt="S2"):
    return json.dumps({"reading": {"trend": trend, "pattern": "a pullback"}, "compare": {"verdict": compare, "why": "same area"},
                       "scenarios": [{"name": "primary", "text": "a", "cancel_swing": prim},
                                     {"name": "alternate", "text": "b", "cancel_swing": alt}], "plan": {}})


ITEMS = [_item(1), _item(2, trend="up", prim="low", alt="high"), _item(3, compare="disagree")]


def test_each_section_is_scored_and_an_unreadable_answer_fails_all():
    answers = {"x1": _text(), "x2": _text(trend="down", prim="S2", alt="S1"), "x3": "not json"}
    score = E.run(ITEMS, lambda item, _l: answers[item["id"]])
    d = score.as_dict()
    assert d["items"] == 3 and d["contract"] == round(2 / 3, 4) and d["trend"] == round(1 / 3, 4)
    assert d["scenarios"] == round(2 / 3, 4) and ("x3", "contract") in score.misses


def test_gate_names_every_section_that_fell():
    base = {"contract": 1.0, "trend": .8, "compare": .7, "scenarios": .5}
    assert E.gate({**base, "trend": .79}, base) == ["trend"]
    assert E.gate({**base, "trend": .79}, base, tolerance=.02) == []
    assert E.gate({**base, "compare": .9}, base) == []


def test_a_trial_lesson_goes_live_only_when_the_score_rises_with_no_section_falling():
    def answer(item, lessons):
        fixed = "weigh the alternate" in " ".join(lessons)
        if item["id"] == "x2":
            return _text(trend="up", prim="S2", alt="S1") if fixed else _text(trend="down", prim="S2", alt="S1")
        return _text(compare="disagree") if item["id"] == "x3" else _text()
    good = E.lesson_gate(ITEMS, answer, live=[], trial=["weigh the alternate more"])
    assert good["verdict"] == "live" and good["with"]["total"] > good["without"]["total"] and good["fell"] == []

    def hurts(item, lessons):
        return "not json" if lessons and item["id"] == "x1" else answer(item, [])
    bad = E.lesson_gate(ITEMS, hurts, live=[], trial=["a lesson that breaks the answer"])
    assert bad["verdict"] == "drop" and "contract" in bad["fell"]


def test_cli_scores_recorded_answers_and_fails_on_a_regression(tmp_path):
    items = tmp_path / "items.jsonl"
    items.write_text("\n".join(json.dumps(i) for i in ITEMS), encoding="utf-8")
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps({"x1": _text(), "x2": _text(trend="up", prim="S2", alt="S1"), "x3": _text(compare="disagree")}))
    assert E.main(["--items", str(items), "--answers", str(answers)]) == 0
    base = tmp_path / "base.json"
    base.write_text(json.dumps({"contract": 1.0, "trend": 1.0, "compare": 1.0, "scenarios": 1.0}))
    assert E.main(["--items", str(items), "--answers", str(answers), "--baseline", str(base)]) == 0
    answers.write_text(json.dumps({"x1": _text(), "x2": _text(), "x3": _text(compare="disagree")}))
    assert E.main(["--items", str(items), "--answers", str(answers), "--baseline", str(base)]) == 1
