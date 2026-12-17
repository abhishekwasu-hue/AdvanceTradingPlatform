"""AMW-CHECK engine proof (owner: "does the engine really work by the checklist?"), run on the host by `atp.sh
engine-proof`. It makes the engine read of record EXACTLY as the live fallback does (`fallback.engine_frames` with the
owner's user and settings: the same timeframes, the same closed bars, the plan settings) and writes to --out, per
timeframe: the bars it read (bars.csv: time, o, h, l, c, v), the missing-bar stretches (gaps.json), the full reading
(reading.json: checklist, trade map, plan B when present), and the chart as Telegram draws it (chart.png); and once: the
engine plan / Q4 object of the read of record (plan.json) and the exact Telegram note text (note.txt).
It sends nothing to Telegram, stores nothing, places no order and makes no AI call (read only).

python -m app.amw_vision.engine_proof --out /out [--instruments NIFTY]
Exit codes: 0 done, 2 not configured (no owner / engine not installed / an instrument the fallback does not read), 1 failed.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

LABEL = "ENGINE PROOF"


def _dump(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def _bars_csv(path: Path, bars: Sequence[Any]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["time", "o", "h", "l", "c", "v"])
        for b in bars:
            w.writerow([b.start.isoformat(), b.open, b.high, b.low, b.close, "" if b.volume is None else b.volume])


def _gap_json(g: Any) -> dict[str, Any]:
    from app.amw_a1.chart import gap_words
    return {"timeframe": getattr(g, "timeframe", None), "kind": getattr(g, "kind", None), "count": getattr(g, "count", None),
            "first": getattr(g, "first", None), "last": getattr(g, "last", None), "words": gap_words(g)}


def write(out: Path, frames: Sequence[Any], problem: str | None, sig_tf: str, P: Any, now: datetime) -> dict[str, Any]:
    """Writes the proof of one engine read (the frames of `fallback.engine_frames`) to `out`; returns the summary."""
    from app.amw_vision import fallback as FB
    summary: dict[str, Any] = {"as_of_run": now.isoformat(), "problem": problem, "signal_timeframe": sig_tf,
                               "plan_timeframe": FB.PLAN_TF, "timeframes": {}}
    for f in frames:
        d = out / f.tf
        d.mkdir(parents=True, exist_ok=True)
        _bars_csv(d / "bars.csv", f.bars)
        _dump(d / "gaps.json", {"note": f.note, "gaps": [_gap_json(g) for g in f.gaps]})
        _dump(d / "reading.json", {"as_of": f.as_of, "reading": f.reading, "drawables": f.drawables,
                                   "signals": [repr(x) for x in f.signals]})
        png = None
        try:
            png = FB.chart_png(f, FB.bars_shown(P, f.tf), f"{FB.TAG} · NIFTY {FB.TF_WORDS.get(f.tf, f.tf)}")
        except Exception as exc:  # noqa: BLE001 - a chart that cannot be drawn is named in the summary
            summary.setdefault("chart_problems", {})[f.tf] = exc.__class__.__name__
        if png:
            (d / "chart.png").write_bytes(png)
        r = f.reading or {}
        summary["timeframes"][f.tf] = {"bars": len(f.bars), "gaps": len(f.gaps), "chart": bool(png),
                                       "status": r.get("status"), "trend": r.get("trend"), "area": r.get("area"),
                                       "checklist": FB.checklist_line(r.get("checklist")),
                                       "plan_b": FB.plan_b_line(r.get("plan_b")), "note": f.note}
    main = next((f for f in frames if f.tf == FB.PLAN_TF), None)
    if main is None:
        summary["note"] = f"no {FB.PLAN_TF} reading: the live fallback would say the engine read could not run"
    else:
        last = main.bars[-1].close if main.bars else None
        obj = FB.engine_answer(main.reading, tf=FB.PLAN_TF, as_of=main.as_of, last=last)
        levels = None
        if P is not None:
            try:
                levels = P.live.plan_levels(obj)
            except Exception as exc:  # noqa: BLE001 - the plan levels are information here
                levels = f"not computed ({exc.__class__.__name__})"
        _dump(out / "plan.json", {"plan": obj, "plan_levels": levels})
        (out / "note.txt").write_text(FB.note_text(obj, frames, label=LABEL, kind=None), encoding="utf-8")
    _dump(out / "summary.json", summary)
    return summary


async def _owner(session: Any) -> Any:
    from app.db.models import User
    from app.platform import live_owner
    user = await session.get(User, live_owner.owner_user_id())
    return user if live_owner.is_owner(user) else None


async def run(out: Path, now: datetime | None = None) -> int:
    from app.amw_vision import fallback as FB
    from app.amw_vision.live import private
    from app.db.session import _session_factory
    now = now or datetime.now(UTC)
    async with _session_factory() as session:
        user = await _owner(session)
        if user is None:
            print("engine-proof: the owner account is not configured", file=sys.stderr)
            return 2
        frames, problem, sig_tf = await FB.engine_frames(session, user, now)
        await session.rollback()                      # read only: nothing is stored
    if not frames and problem == "the AMW A1 engine is not installed":
        print(f"engine-proof: {problem}", file=sys.stderr)
        return 2
    summary = write(out, frames, problem, sig_tf, private(), now)
    print(json.dumps({k: summary[k] for k in ("problem", "timeframes")}, ensure_ascii=False, default=str))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--instruments", nargs="*", default=None, help="read instruments (the live fallback reads NIFTY only)")
    a = ap.parse_args(argv)
    from app.amw_vision.live import INSTRUMENT
    insts = [s.upper() for s in (a.instruments or [INSTRUMENT])]
    if insts != [INSTRUMENT]:
        print(f"engine-proof: the live engine read of record reads {INSTRUMENT} only", file=sys.stderr)
        return 2
    out = Path(a.out) / INSTRUMENT
    out.mkdir(parents=True, exist_ok=True)
    try:
        return asyncio.run(run(out))
    except Exception as exc:  # noqa: BLE001 - one line for the owner; details in the container log
        print(f"engine-proof failed: {exc.__class__.__name__}: {str(exc)[:200]}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
