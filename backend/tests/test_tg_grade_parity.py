"""TG-GRADE live parity (owner order 14 section 11; owner 27 Dec: "the AMW A1 status must be marked on the chart"): the
Telegram chart's plan levels for one reading of record equal the list the terminal test (frontend
src/chart/amwReading.test.tsx, "TG-GRADE live parity") checks on the same file. Made-up numbers; nothing is an order."""
import json
from pathlib import Path

from app.amw_vision.engine_chart import grade_levels

FIXTURE = Path(__file__).resolve().parents[2] / "frontend" / "e2e" / "fixtures" / "tg_grade_parity.json"


def test_the_telegram_chart_draws_the_shared_plan_levels():
    d = json.loads(FIXTURE.read_text(encoding="utf-8"))
    got = [{"text": x["text"], "solid": x["solid"]} for x in grade_levels(d["grade"])]
    assert got == d["levels"]


def test_once_ready_the_same_levels_turn_solid():
    d = json.loads(FIXTURE.read_text(encoding="utf-8"))
    ready = dict(d["grade"], state="READY")
    assert sorted(x["text"] for x in grade_levels(ready) if x["solid"]) == sorted(d["ready_solid"])
