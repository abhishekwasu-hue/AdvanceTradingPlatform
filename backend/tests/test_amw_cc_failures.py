"""AMW-CC (owner order 15, sections 4 and 5): the Claude Code backend's failures map to engine reads with a plain Telegram
reason (never the API key, never an API retry); the setting vision_backend = engine is an engine read without an outage;
the plan-billing cost lines carry no money figure; each read's run record is stored and the job folders are pruned once
a day. Made-up numbers; the private package, the engine and Telegram are fakes."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS

import pytest

from app.amw_vision import cc_backend as CB
from app.amw_vision import fallback as FB
from app.amw_vision import live_store as S
from app.signals.language import is_clean
from tests.test_amw_vision_fallback import _albums, _engine, _job, _live_plan_levels, _notes, _outage
from tests.test_amw_vision_live import _clean, _runner, fake_private  # noqa: F401 - the vision store is wiped around each test
from tests.test_auth_api import _session_factory

NOW = datetime(2030, 1, 8, 6, 0, tzinfo=UTC)


def _run(coro):
    return asyncio.run(coro)


def _cc_fail(name, reason, **cc):
    return {"ok": False, "note": f"AMW vision NIFTY: model call failed ({name}).", "calls": 0, "cost_usd": 0.0,
            "log": [f"attempt 1: model call failed: {name}: {reason}"], **({"cc": cc} if cc else {})}


LIMIT = _cc_fail("ClaudeLimitError", "Claude usage limit reached|1893477600")
AUTH = _cc_fail("ClaudeAuthError", "Invalid API key - please run /login")
TIMEOUT = _cc_fail("ClaudeTimeoutError", "time limit 900 s")
CRASH = _cc_fail("ClaudeCrashError", "exit 1: rate limit while starting")
BAD = {"ok": False, "note": "AMW vision NIFTY: the model output could not be read twice.", "calls": 2, "cost_usd": 0.0,
       "log": ["attempt 1: unreadable", "attempt 2: unreadable",
               "model call failed: ClaudeBadOutputError: plan.json invalid after one retry"]}


# ------------------------------------------------------------------ detect
@pytest.mark.parametrize(("res", "kind"), [
    (LIMIT, "cc_limit"), (AUTH, "cc_auth"), (TIMEOUT, "cc_timeout"), (CRASH, "cc_crash"), (BAD, "cc_bad_output"),
    ({"ok": False, "note": "AMW vision NIFTY: model call failed (ClaudeAuthError)."}, "cc_auth"),
    # a real anthropic rate limit still maps to rate (and keeps its one retry)
    ({"ok": False, "note": "x", "log": ["attempt 1: model call failed: RateLimitError 429: rate limit exceeded"]}, "rate"),
])
def test_the_kind_of_each_claude_code_failure(res, kind):
    assert FB.error_kind(res) == kind


def test_no_claude_code_kind_is_retried_on_the_api():
    assert not set(FB.CC_KINDS.values()) & set(FB.TRANSIENT)
    assert {"cc_auth", "cc_limit"} <= set(FB.LASTING) and not set(FB.ONE_READ) & set(FB.LASTING)
    assert FB.SETTING not in FB.TRANSIENT and FB.SETTING not in FB.LASTING


@pytest.mark.parametrize(("kind", "reason", "text"), [
    ("cc_limit", "Claude usage limit reached|1893477600", "Claude limit reached - engine read; next Claude read after "
                                                          "01 Jan 11:30 IST."),
    ("cc_limit", "You've hit your limit · resets 7pm (Asia/Kolkata)", "Claude limit reached - engine read; next Claude "
                                                                      "read after 08 Jan 19:00 IST."),
    ("cc_limit", "limit reached, resets 7pm", "Claude limit reached - engine read; next Claude read after 7pm."),
    ("cc_limit", "usage limit reached", "Claude limit reached - engine read; Claude is tried again at the next FULL read "
                                        "(or tap Re-read now)."),
    ("cc_auth", "", "Claude Code needs a new login on the VPS - engine read until then."),
    ("cc_timeout", "", "Claude read stopped at the time limit - engine read."),
    ("cc_crash", "", "Claude read failed - engine read."),
    ("cc_bad_output", "", "Claude's plan could not be read after one retry - engine read."),
])
def test_the_telegram_reason_of_each_failure(kind, reason, text):
    got = FB.cc_line(kind, reason, NOW)
    assert got == text and is_clean(got)
    assert "$" not in got and "API" not in got and "Error" not in got        # plain words, no developer text
    if kind in FB.LASTING:
        assert FB.alert_text(kind, reason, NOW).startswith(text) and is_clean(FB.alert_text(kind, reason, NOW))
    assert FB.cc_line("no_credit") is None


def test_the_limit_reset_from_the_private_failure_record():
    res = _cc_fail("ClaudeLimitError", "usage limit reached",
                   failure={"kind": "limit", "reason": "usage limit reached", "reset_at": "2030-01-08T10:00:00+00:00"})
    reason = FB.reason_of(res)
    assert "resets 2030-01-08T10:00:00+00:00" in reason
    assert FB.reset_at(reason, NOW) == datetime(2030, 1, 8, 10, 0, tzinfo=UTC)
    assert FB.reset_at("resets 7pm", NOW) is None                               # no zone: not certain, no automatic retry


# ------------------------------------------------------------------ through the live read (the existing seam's results)
def _go(monkeypatch, result, mode="FULL", *, plan=False, check=None):
    reads = []
    P = _live_plan_levels(fake_private(read_result=result, reads=reads))
    _runner(monkeypatch, P)
    _engine(monkeypatch)
    _albums(monkeypatch)
    if check is not None:
        async def fake_check(s, P_, **kw):
            check.append(kw)
            await S.finish(s, kw["key"], "done")
            await s.commit()
            return "done"
        monkeypatch.setattr(FB, "engine_check", fake_check)

    async def go():
        if plan:
            async with _session_factory() as s:
                await S.save_plan(s, obj={}, mode="FULL", levels={}, ref_close=None, now=datetime.now(UTC))
                await s.commit()
        key = await _job(mode, event="e" if mode == "CHECK" else None)
        async with _session_factory() as s:
            return await S.current_plan(s), await FB.state(s), await S.get(s, key)
    return P, reads, _run(go())


@pytest.mark.parametrize(("res", "line"), [
    (TIMEOUT, "Claude read stopped at the time limit - engine read."),
    (CRASH, "Claude read failed - engine read."),
    (BAD, "Claude's plan could not be read after one retry - engine read."),
])
def test_a_one_read_failure_is_the_engine_read_for_that_read_only(monkeypatch, res, line):
    P, reads, (plan, st, job) = _go(monkeypatch, res)
    assert len(reads) == 1                                     # no retry (and never the API key)
    assert plan["source"] == "engine" and st is None and job["status"] == "failed"   # no outage state
    notes = _notes(P)
    assert not any(n.startswith("AI read not available") for n in notes)
    engine = [n for n in notes if n.startswith(FB.TAG)]
    assert len(engine) == 1 and line in engine[0] and is_clean(engine[0])


def test_a_one_read_failure_of_a_check_is_the_engine_check_on_the_current_plan(monkeypatch):
    checks = []
    P, reads, (plan, st, job) = _go(monkeypatch, TIMEOUT, "CHECK", plan=True, check=checks)
    assert len(reads) == 1 and st is None and "source" not in plan          # the plan of record stays
    assert len(checks) == 1 and checks[0]["plan"]["id"] == plan["id"] and checks[0]["tag"] == FB.TAG
    assert any("Claude read stopped at the time limit" in n for n in _notes(P))


def test_signed_out_is_an_outage_with_one_login_alert(monkeypatch):
    P, reads, (plan, st, job) = _go(monkeypatch, AUTH)
    assert len(reads) == 1 and plan["source"] == "engine" and st["kind"] == "cc_auth" and "until" not in st
    alerts = [n for n in _notes(P) if n.startswith("Claude Code needs a new login on the VPS")]
    assert len(alerts) == 1 and is_clean(alerts[0])


def test_the_limit_is_an_outage_until_its_reset_then_one_full_claude_read(monkeypatch):
    P, reads, (plan, st, job) = _go(monkeypatch, LIMIT)
    assert st["kind"] == "cc_limit" and st["until"] == datetime.fromtimestamp(1893477600, tz=UTC).isoformat()
    assert sum(n.startswith("Claude limit reached - engine read; next Claude read after") for n in _notes(P)) == 1
    until = datetime.fromisoformat(st["until"])

    async def tick():
        async with _session_factory() as s:
            before = await FB.engine_tick(s, 1, plan, [], until - timedelta(minutes=1))
            after = await FB.engine_tick(s, 1, plan, [], until + timedelta(minutes=1))
            again = await FB.engine_tick(s, 1, plan, [], until + timedelta(minutes=2))
            q = [v for _, v in await S.rows(s, "q:") if v.get("status") == "queued"]
            return before, after, again, q
    before, after, again, q = _run(tick())
    assert before is None and after == "claude" and again is None
    assert [x["mode"] for x in q] == ["FULL"] and "Claude limit reset" in q[0]["trigger"]


def test_a_new_limit_after_the_retry_sets_a_new_reset(monkeypatch):
    async def go():
        await _outage("cc_limit", until=NOW.isoformat(), retry=NOW.isoformat())
        async with _session_factory() as s:
            started = await FB.begin(s, "cc_limit", "limit|1893481200", NOW)
            return started, await FB.state(s)
    started, st = _run(go())
    assert not started and "retry" not in st and st["until"] == datetime.fromtimestamp(1893481200, tz=UTC).isoformat()


# ------------------------------------------------------------------ the setting vision_backend = engine
def _fallback(P, mode, plan=None):
    async def go():
        key = await _job_key(mode)
        async with _session_factory() as s:
            got = await FB.fallback(s, P, tid=1, user=NS(id=1, tenant_id=1), token="tok", chat="111", mode=mode,
                                    job={"mode": mode}, key=key, plan=plan, kind=FB.SETTING,
                                    reason="vision_backend = engine", now=datetime.now(UTC), label="", raw={})
        async with _session_factory() as s:
            return got, await FB.state(s), await S.current_plan(s), await S.get(s, key)
    return _run(go())


async def _job_key(mode):
    async with _session_factory() as s:
        key = await S.enqueue(s, mode, trigger="test", event=None, plan_id=None, now=datetime.now(UTC))
        await s.commit()
    return key


def test_the_engine_setting_is_an_engine_read_without_an_outage(monkeypatch):
    P = _live_plan_levels(fake_private())
    _runner(monkeypatch, P)
    _engine(monkeypatch)
    posts = _albums(monkeypatch)
    got, st, plan, job = _fallback(P, "FULL")
    assert got == "done" and st is None and plan["source"] == "engine" and job["status"] == "done"
    notes = _notes(P)
    assert len(notes) == 1 and notes[0].splitlines()[0].startswith(FB.SETTING_TAG)
    assert not notes[0].startswith(FB.TAG) and "AI read not available" not in notes[0] and is_clean(notes[0])
    assert not any("AI read is back" in n or n.startswith("AI read not available") for n in notes)
    assert len(posts) == 1 and posts[0][0] == "sendMediaGroup"


def test_the_engine_setting_check_is_the_engine_check_on_the_current_plan(monkeypatch):
    P = _live_plan_levels(fake_private())
    _runner(monkeypatch, P)
    _engine(monkeypatch)
    checks = []

    async def fake_check(s, P_, **kw):
        checks.append(kw)
        return "done"
    monkeypatch.setattr(FB, "engine_check", fake_check)
    plan = {"id": "p1", "levels": {}}
    got, st, _plan, _job_row = _fallback(P, "CHECK", plan=plan)
    assert got == "done" and st is None and len(checks) == 1 and checks[0]["plan"] is plan
    assert checks[0]["tag"] == FB.SETTING_TAG and _notes(P) == []


# ------------------------------------------------------------------ cost lines, run record, prune
LS = NS(backend="claude_code", caps={"FULL": 1, "REVISE": 3, "CHECK": 4, "LOCAL": 4}, caps_on=True)
DAY = {"reads": 3, "used": {"FULL": 1, "CHECK": 2}, "secs_by": {"FULL": 420.0, "CHECK": 300.0}, "cost": 0.0}


def test_the_cost_lines_have_no_money_figure():
    line = CB.cost_line({"ok": True, "seconds": 1.0, "cc": {"seconds": 372.0}}, DAY, LS)
    assert line.startswith("Claude plan: read 6.2 min · today 3 reads, 12 min · FULL 1/1")
    total = CB.total_text(DAY, LS)
    assert total is not None and total.startswith("Claude plan: 3 reads, total 12 min · ")
    assert "$" not in line + total and "₹" not in line + total
    assert CB.total_text(DAY, NS(backend="api")) is None and CB.total_text(DAY, NS()) is None


class FakeCC:
    calls: list = []

    class CCSettings:
        def __init__(self, **kw):
            self.jobs_root, self.keep_days = "/var/lib/amwcc/jobs", 14
            self.__dict__.update(kw)

    @staticmethod
    def prune(root, keep_days, now):
        FakeCC.calls.append((str(root), keep_days, now))
        return 2


def test_settings_of_takes_the_owner_settings(monkeypatch):
    monkeypatch.setattr(CB, "_module", lambda: FakeCC)
    cc = CB.settings_of(NS(cc_model="sonnet", cc_max_turns=30, cc_time_limit_min=10, cc_keep_days=7))
    assert (cc.model, cc.max_turns, cc.time_limit_s, cc.keep_days) == ("sonnet", 30, 600, 7)
    cc = CB.settings_of(NS(cc_max_turns=0))                                     # the contract defaults
    assert (cc.model, cc.max_turns, cc.time_limit_s, cc.keep_days) == ("opus", 40, 900, 14)
    monkeypatch.setattr(CB, "_module", lambda: None)
    assert CB.settings_of(LS) is None                                           # an older private package


def test_record_and_prune_once_a_day(monkeypatch):
    monkeypatch.setattr(CB, "_module", lambda: FakeCC)
    FakeCC.calls = []
    res = {"ok": True, "cc": {"job_dir": "/var/lib/amwcc/jobs/q1", "runs": [{"call": 1}], "seconds": 300.0, "turns": 12,
                              "usage": {"input_tokens": 10}, "skill_version": "1.2.0", "failure": None}}

    async def go():
        async with _session_factory() as s:
            await CB.record(s, "q:1", res)
            await CB.record(s, "q:2", {"ok": True})                             # an API read: nothing stored
            n1 = await CB.maybe_prune(s, NOW, NS(cc_keep_days=7))
            n2 = await CB.maybe_prune(s, NOW + timedelta(hours=2), NS(cc_keep_days=7))
            n3 = await CB.maybe_prune(s, NOW + timedelta(days=1), NS(cc_keep_days=7))
            await s.commit()
            return await S.get(s, "cc_read:q:1"), await S.get(s, "cc_read:q:2"), (n1, n2, n3)
    row, none, counts = _run(go())
    assert row == {"duration": 300.0, "turns": 12, "usage": {"input_tokens": 10}, "skill_version": "1.2.0",
                   "job_dir": "/var/lib/amwcc/jobs/q1", "failure": None, "runs": 1, "ok": True}
    assert none is None and counts == (2, 0, 2)
    assert [(r, k) for r, k, _ in FakeCC.calls] == [("/var/lib/amwcc/jobs", 7)] * 2
