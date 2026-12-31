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
    (False, "LIVE", True, "vision bot's own mode is LIVE"),
    (True, "LIVE", True, "vision bot's own mode is LIVE"),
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


def test_account_live_switch_on_with_vision_paper_runs_and_is_only_reported(monkeypatch):
    """Owner 30 Dec (option A): the account LIVE switch is not touched and does not stop the proof; the vision bot's
    orders follow its own mode (PAPER here), never that switch."""
    _owner(monkeypatch, live=True, mode="PAPER")

    async def go():
        async with _session_factory() as s:
            return await X._context(s)
    ctx = _run(go())
    assert ctx["auto_mode"] == "PAPER" and ctx["account_live"] is True


@pytest.mark.parametrize(("full_left", "first", "drill_as"), [(True, ["FULL", "CHECK", "REVISE"], "BREAK"),   # the FULL read used the day's FULL
                                                                (False, ["CHECK", "REVISE"], "BREAK")])
def test_all_runs_reads_before_drills_and_ends_with_break(monkeypatch, full_left, first, drill_as):
    """Owner 30 Dec: one command. FULL only when today's FULL is free; CHECK / REVISE before any drill; drills as FULL
    or break reads; BREAK last (it ends the drills' engine-read state); a default REVISE text when none is given."""
    calls: list[tuple[str, str | None]] = []

    async def check(f, c, a):
        return 0

    async def one(f, c, name, a, *, drill=None):
        calls.append((name, drill))
        return {"read": name, "status": "done", "note": None}

    state = {"n": 0}

    async def status(f, c):
        state["n"] += 1
        return {"used": {}, "plan": True, "outage": None, "full_left": full_left and state["n"] == 1, "break_left": True}

    async def usage(f, c, a):
        return 0
    monkeypatch.setattr(X, "cmd_check", check)
    monkeypatch.setattr(X, "_one", one)
    monkeypatch.setattr(X, "_status", status)
    monkeypatch.setattr(X, "cmd_usage", usage)
    ctx = {"ls": NS(caps={"FULL": 1}, break_cap=3), "auto_mode": "PAPER", "account_live": True}
    args = NS(correction=None)
    assert _run(X.cmd_all(None, ctx, args)) == 0
    assert [n for n, d in calls if d is None][:-1] == first and calls[-1] == ("BREAK", None)
    assert [(n, d) for n, d in calls if d] == [(drill_as, k) for k in ("signout", "timeout", "corrupt")]
    assert args.correction == X.DEFAULT_CORRECTION


def test_all_stops_when_the_check_fails(monkeypatch):
    async def check(f, c, a):
        return 1

    async def one(*a, **k):
        raise AssertionError("no read after a failed check")
    monkeypatch.setattr(X, "cmd_check", check)
    monkeypatch.setattr(X, "_one", one)
    assert _run(X.cmd_all(None, {}, NS(correction=None))) == 1


def test_check_folder_is_group_writable_even_under_umask_022(monkeypatch, tmp_path):
    """VPS 31 Dec: the check's job folder came out 2750 (mkdir's mode is cut by the container's umask), so the bridge
    (group amwjobs) could not write its claim and the worker reported 'Claude bridge not running'. It must be 2770."""
    seen = {}

    class Client:
        runs: list = []

        def __init__(self, job, s):
            seen["mode"] = os.stat(job).st_mode & 0o7777
            raise _Err("stop here")

    class _Err(Exception):
        reason, reset_at = "stop here", None
    cc = NS(JobClient=Client, ClaudeCodeError=_Err, skill_version=lambda s: None)
    monkeypatch.setattr(X, "_cc_settings", lambda ls: NS(jobs_root=str(tmp_path), model="opus", via="bridge"))
    old = os.umask(0o022)
    try:
        with pytest.raises(_Err):
            _run(X.cmd_check(None, {"P": NS(cc=cc), "ls": None}, NS()))
    finally:
        os.umask(old)
    assert seen["mode"] == 0o2770
