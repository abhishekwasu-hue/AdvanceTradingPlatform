"""Owner 1 Jan: the chart's 15-minute structure sentence in plain words ("weakening" / "change of character up" unclear)."""
from app.charts import read_chart as R


def _layer(direction, kind=None, way=None):
    last = {"type": kind, "direction": way, "time": None} if kind else None
    return {"structure_state": {"direction": direction, "last_event": last}}


def test_the_owners_case_reads_in_plain_words():
    w = R.structure_part(_layer("down (weak)", "CHOCH", "up"), "15m")["words"]
    assert w == ("Structure on the 15-minute chart: falling, but the fall is losing strength. Latest: price broke above its "
                 "last swing high - the first sign the fall may be ending (not a confirmed turn yet).")
    assert "change of character" not in w and "weakening" not in w


def test_other_cases():
    assert R.structure_part(_layer("up", "BOS", "up"), "1h")["words"].endswith(
        "rising (higher highs and higher lows). Latest: price made a new high, so the rise continues.")
    assert R.structure_part(_layer("none"), "5m")["words"] == "Structure on the 5-minute chart: no clear direction yet."
    assert R.structure_part(_layer("range", "RANGE_START", None), "15m")["words"].endswith("Latest: a range forming.")
