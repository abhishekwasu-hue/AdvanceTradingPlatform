"""AMW-CC (owner order 15, section 7): the proof runner scripts/amw_cc_proof.py - PAPER-only refusal, the queued job
carries backend claude_code (and the drill) from its first commit, and the job folder / heartbeat readers. Fakes only."""
from __future__ import annotations

import asyncio
import json
import os
import time
from datetime import UTC, datetime
from types import SimpleNamespace as NS

import pytest

from app.amw_vision import live as L
from app.amw_vision import live_store as S
from scripts import amw_cc_proof as X
from tests.test_amw_vision_live import TID, _clean  # noqa: F401 - the vision store is wiped around each test
from tests.test_auth_api import _session_factory


def _run(coro):
    return asyncio.run(coro)


def _owner(monkeypatch, *, live=False, mode="PAPER", cc=True):
    async def owner(s):
        return TID, NS(id=1, tenant_id=TID)

    async def allowed(s, tid=None):
        return live

    async def stored(s, tid):
        return {"vision": {"auto": {"mode": mode}}}
    monkeypatch.setattr(L, "owner", owner)
    monkeypatch.setattr("app.platform.live_switch.live_allowed", allowed)
    monkeypatch.setattr("app.amw_a1.chart.stored_settings", stored)
    monkeypatch.setattr(L, "private", lambda: NS(cc=object() if cc else None))


@pytest.mark.parametrize(("live", "mode", "cc", "why"), [
    (True, "PAPER", True, "LIVE is open"),
    (False, "LIVE", True, "vision bot's own mode is LIVE"),
    (False, "PAPER", False, "not installed"),
])
def test_refuses_outside_paper_or_without_the_backend(monkeypatch, live, mode, cc, why):
    _owner(monkeypatch, live=live, mode=mode, cc=cc)

    async def go():
        async with _session_factory() as s:
            await X._context(s)
    with pytest.raises(X.Refused, match=why):
        _run(go())


def test_paper_context_is_accepted(monkeypatch):
    _owner(monkeypatch)

    async def go():
        async with _session_factory() as s:
            return await X._context(s)
    ctx = _run(go())
    assert ctx["tid"] == TID and ctx["auto_mode"] == "PAPER"


def test_the_queued_job_carries_the_backend_and_the_drill():
    async def go():
        key = await X.queue(_session_factory, "FULL", trigger="owner proof FULL drill signout", drill="signout")
        again = await X.queue(_session_factory, "FULL", trigger="second")           # one FULL waits at a time
        async with _session_factory() as s:
            return await S.get(s, key), again
    job, again = _run(go())
    assert (job["status"], job["mode"], job["backend"], job["drill"], job["proof"]) == \
        ("queued", "FULL", "claude_code", "signout", True)
    assert again is None


def test_break_event_has_the_break_read_shape():
    ev = X.break_event({"levels": {"invalidation": 90.0}, "ref_close": 95.0})
    assert {k for k in ev} >= {"event", "kind", "level", "close", "what", "text", "item"}
    assert (ev["event"], ev["kind"], ev["level"]) == ("b", "invalidation", 90.0)


def test_job_folder_meta_and_heartbeat(tmp_path):
    (tmp_path / X.HEARTBEAT).write_text(json.dumps({"pid": 1, "ts": time.time() - 5}))
    assert 4 <= X.heartbeat_age(tmp_path) < 60
    assert X.heartbeat_age(tmp_path / "none") is None
    d = tmp_path / "q-20300101T000000000001"
    d.mkdir()
    (d / "meta.json").write_text(json.dumps({"job_dir": str(d), "runs": [{}, {}], "seconds": 120.0, "turns": 9,
                                             "skill_version": "0.4.7", "failure": None}))
    (d / "plan.json").write_text(json.dumps({"status": "OK", "decision": {"action": "WAIT"}}))
    assert X.job_folder(tmp_path, "q:20300101T000000000001") == d
    info = X.read_info(tmp_path, "q:20300101T000000000001", {"status": "done"})
    assert (info["seconds"], info["turns"], info["runs"], info["skill"], info["answer_status"], info["decision"]) == \
        (120.0, 9, 2, "0.4.7", "OK", "WAIT")
    assert info["failure"] is None
    line = X._line({"read": "FULL", "key": "q:x", "status": "done", "note": None, "plan": "NOT_REVIEWED source vision",
                    "outage": None, **info})
    assert "2.0 min" in line and "skill 0.4.7" in line and str(d) in line


def test_usage_counts_todays_job_folders(monkeypatch, tmp_path, capsys):
    now = datetime.now(UTC).timestamp()
    for name, secs, fail in (("q-a", 60.0, None), ("q-b", 180.0, {"kind": "auth"})):
        d = tmp_path / name
        d.mkdir()
        (d / "meta.json").write_text(json.dumps({"seconds": secs, "turns": 3, "failure": fail}))
        os.utime(d / "meta.json", (now, now))
    monkeypatch.setattr(X, "_jobs_root", lambda ls: tmp_path)
    rc = _run(X.cmd_usage(_session_factory, {"ls": S.parse_live({})}, NS()))
    out = capsys.readouterr().out
    assert rc == 0 and "Claude plan today: 2 reads, 4.0 min, 6 turns, 1 failed" in out
