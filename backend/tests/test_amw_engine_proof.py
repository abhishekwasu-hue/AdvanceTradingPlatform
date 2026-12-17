"""AMW-CHECK engine proof (app/amw_vision/engine_proof.py): the dump of one engine read of record, with fakes - the bars,
the gaps, the reading with its checklist and plan B, the plan, the exact Telegram note text and the charts. Read only:
nothing is sent or stored. Made-up values only."""
from __future__ import annotations

import csv
import json
from datetime import UTC, datetime, timedelta

from app.amw_vision import engine_proof as EP
from app.amw_vision import fallback as FB
from app.engine_provider import contract as c
from app.engine_provider.frames import DataGap

T0 = datetime(2030, 1, 8, 4, 0, tzinfo=UTC)


def _bars(n=30, minutes=15):
    out = []
    for i in range(n):
        start = T0 - timedelta(minutes=minutes * (n - i))
        p = 100.0 + (i % 10)
        out.append(c.Bar(start, start + timedelta(minutes=minutes), p - 0.5, p + 1.0, p - 1.0, p, None))
    return tuple(out)


READING = {"status": "PRIMARY", "trend": "up", "labels": [], "next": [], "key_highs": [], "key_lows": [], "reasons": [],
           "area": {"side": "demand", "low": 98.0, "high": 99.0}, "invalidation": 96.0, "pending": "WAIT: weakening",
           "checklist": [{"id": "C12", "state": "pass", "text": "Area from two measurements"},
                         {"id": "C14", "state": "fail", "text": "No divergence yet"}],
           "plan_b": {"setup": "S6", "side": "down", "state": "WAIT", "trigger": None, "invalidation": 110.0,
                      "projections": [], "missing": ["commitment candle"]}}


def test_the_proof_writes_bars_gaps_reading_plan_note_and_charts(tmp_path, monkeypatch):
    gap = DataGap("NSE_INDEX:NIFTY50", "15m", "missing_bars", 2, T0 - timedelta(hours=2), T0 - timedelta(hours=1))
    frames = [FB.EngineFrame(tf="15m", bars=_bars(), as_of=T0, reading=READING, plan=True, gaps=(gap,), note="Some bars"),
              FB.EngineFrame(tf="1h", bars=_bars(minutes=60), as_of=T0, reading={**READING, "plan_b": None}, plan=True)]
    monkeypatch.setattr(FB, "chart_png", lambda fr, n, title: b"PNG" + fr.tf.encode())
    sent = []
    monkeypatch.setattr(FB, "engine_full", lambda *a, **k: sent.append(a))      # never called: nothing is sent
    s = EP.write(tmp_path, frames, None, "15m", None, T0)
    rows = list(csv.reader((tmp_path / "15m" / "bars.csv").open()))
    assert rows[0] == ["time", "o", "h", "l", "c", "v"] and len(rows) == 31 and rows[1][-1] == ""
    gaps = json.loads((tmp_path / "15m" / "gaps.json").read_text())
    assert gaps["note"] == "Some bars" and gaps["gaps"][0]["count"] == 2 and gaps["gaps"][0]["kind"] == "missing_bars"
    reading = json.loads((tmp_path / "15m" / "reading.json").read_text())["reading"]
    assert reading["checklist"][1]["id"] == "C14" and reading["plan_b"]["setup"] == "S6"
    assert (tmp_path / "15m" / "chart.png").read_bytes() == b"PNG15m" and (tmp_path / "1h" / "chart.png").exists()
    plan = json.loads((tmp_path / "plan.json").read_text())["plan"]
    assert plan["q"]["plans"][0]["area"] == {"low": 98.0, "high": 99.0} and plan["engine"]["plan_b"]["setup"] == "S6"
    note = (tmp_path / "note.txt").read_text()
    assert note == FB.note_text(FB.engine_answer(READING, tf="15m", as_of=T0, last=frames[0].bars[-1].close), frames,
                                label=EP.LABEL, kind=None)
    assert "Checklist: 1 of 2 pass · open: C14 weakening" in note and "Counter-trend (book setup S6): WAIT" in note
    assert s["timeframes"]["15m"]["gaps"] == 1 and s["timeframes"]["1h"]["plan_b"] is None and not sent
    assert json.loads((tmp_path / "summary.json").read_text())["plan_timeframe"] == "15m"


def test_without_the_plan_timeframe_no_note_is_written_and_only_nifty_is_read(tmp_path):
    s = EP.write(tmp_path, [], "the engine could not read the NIFTY bars now", "15m", None, T0)
    assert not (tmp_path / "note.txt").exists() and "no 15m reading" in s["note"]
    assert EP.main(["--out", str(tmp_path), "--instruments", "BANKNIFTY"]) == 2
