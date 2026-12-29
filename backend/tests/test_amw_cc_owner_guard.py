"""AMW-CC (owner order 15, sections 5-7): the Claude Code backend is the owner organisation's only, and with it the API key
(BYOK / the anthropic client) is never used - not even when the Claude run fails (the engine read stands in).

Written against the shared interface (atp-private docs/AMW_CC_CONTRACT.md, "ATP side names"): LiveSettings.backend /
cc_* settings, S.backend_for(ls, owner_org), job["backend"] / job["drill"], P.cc (the private claude_code module), the
fallback kinds cc_limit / cc_auth / cc_timeout / cc_crash / cc_bad_output. Made-up numbers; the private package, the engine
and Telegram are fakes (the same fakes as tests/test_amw_vision_fallback.py)."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace as NS

import pytest

from app.amw_vision import fallback as FB
from app.amw_vision import live as L
from app.amw_vision import live_store as S
from tests.test_amw_vision_fallback import _albums, _engine, _live_plan_levels, _notes
from tests.test_amw_vision_live import TID, _clean, _owner, fake_private  # noqa: F401 - the vision store is wiped around each test
from tests.test_auth_api import _session_factory

CC_RAW = {"vision": {"vision_backend": "claude_code"}}


def _run(coro):
    return asyncio.run(coro)


# ------------------------------------------------------------------ the setting (order 1, 6)
def test_the_backend_setting_and_its_defaults():
    ls = S.parse_live({})
    assert ls.backend == "api"                                    # today's value until the owner accepts the proof
    assert (ls.cc_model, ls.cc_max_turns, ls.cc_time_limit_min, ls.cc_keep_days) == ("opus", 40, 15, 14)
    for b in ("claude_code", "api", "engine"):
        assert S.parse_live({"vision": {"vision_backend": b}}).backend == b
    assert S.parse_live({"vision": {"vision_backend": "something"}}).backend == "api"
    got = S.parse_live({"vision": {"vision_backend": "claude_code", "cc_model": "opus", "cc_max_turns": 25,
                                   "cc_time_limit_min": 10, "cc_keep_days": 7}})
    assert (got.cc_max_turns, got.cc_time_limit_min, got.cc_keep_days) == (25, 10, 7)


@pytest.mark.parametrize("backend", ["claude_code", "api", "engine"])
def test_a_non_owner_org_always_gets_the_api_path(backend):
    ls = S.parse_live({"vision": {"vision_backend": backend}})
    assert S.backend_for(ls, owner_org=False) == "api"
    assert S.backend_for(ls, owner_org=True) == backend


def test_the_settings_save_refuses_claude_code_for_another_org(monkeypatch):
    from app.platform import phase0_lock
    from app.workers import amw_a1_bot as B
    from app.workers import engine_runner as R

    async def owner_tid(session):
        return TID
    monkeypatch.setattr(phase0_lock, "owner_tenant_id", owner_tid)

    async def go():
        async with _session_factory() as s:
            with pytest.raises(R.SettingsProblem):
                await R.save_settings(s, TID + 1, {"user_id": 7, **CC_RAW}, None, key=B.SETTINGS_KEY)
            await s.rollback()
            await R.save_settings(s, TID + 1, {"user_id": 7, "vision": {"vision_backend": "api"}}, None, key=B.SETTINGS_KEY)
            await R.save_settings(s, TID, {"user_id": 1, **CC_RAW}, None, key=B.SETTINGS_KEY)   # the owner's org: allowed
    _run(go())


# ------------------------------------------------------------------ run_job fakes
def _cc_failure(name: str, reason: str, kind: str, reset_at: str | None = None) -> dict:
    return {"ok": False, "note": f"AMW vision NIFTY: model call failed ({name}).", "calls": 0, "cost_usd": 0.0,
            "seconds": 0.0, "log": [f"attempt 1: model call failed: {name}: {reason}"],
            "cc": {"job_dir": "/var/lib/amwcc/jobs/q-1", "runs": [], "seconds": 3.0, "turns": 0, "usage": {},
                   "skill_version": "0.4.7", "failure": {"kind": kind, "reason": reason, "reset_at": reset_at}}}


def _no_api(monkeypatch, *, raw=CC_RAW):
    """The owner's runner context without the API: any BYOK key lookup / spend check or anthropic client construction is
    recorded (and the client raises)."""
    used: list[str] = []

    async def get_key(*a, **kw):
        used.append("byok.get_key")
        return None

    async def allowed(*a, **kw):
        used.append("byok.byok_allowed")
        return True, "ok"

    class NoClient:
        def __init__(self, *a, **kw):
            used.append("anthropic.Anthropic")
            raise AssertionError("the anthropic client was constructed with backend claude_code")

    async def owner_tenant(s):
        return TID

    async def owner_session(s, tid, now):
        return NS(id=1, tenant_id=TID), object()

    async def candles(s, user, adapter, inst, now):
        return {"5m": [{"close": 125.0}]}, "as_of", []

    async def data(s, user, adapter, vs, c, mode, plan, now):
        return {"read_last": 125.0, "settings": {"lots": 1}}, {"NIFTY": None}

    async def nothing(*a, **kw):
        return None

    async def stored(s, tid):
        return raw

    import anthropic
    monkeypatch.setattr("app.ai.byok.get_key", get_key)
    monkeypatch.setattr("app.ai.byok.byok_allowed", allowed)
    monkeypatch.setattr(anthropic, "Anthropic", NoClient)
    monkeypatch.setattr("app.workers.amw_a1_bot.owner_tenant", owner_tenant)
    monkeypatch.setattr("app.market_lake.intraday_history.owner_session", owner_session)
    monkeypatch.setattr("app.brokers.token_lifecycle.build_adapter", lambda rec: object())
    monkeypatch.setattr("app.amw_vision.supply.candles", candles)
    monkeypatch.setattr(L, "build_data", data)
    monkeypatch.setattr(L, "_meter", nothing)
    monkeypatch.setattr(L, "margins_for", nothing)
    monkeypatch.setattr("app.amw_a1.chart.stored_settings", stored)
    return used


def _private(cc_result: dict, api_reads: list, cc_reads: list):
    P = _live_plan_levels(fake_private(reads=api_reads))

    def cc_read(inst, candles, as_of, **kw):
        cc_reads.append(kw)
        return cc_result
    P.cc = NS(read=cc_read)
    return P


async def _job(mode: str, **fields) -> str:
    async with _session_factory() as s:
        key = await S.enqueue(s, mode, trigger="proof", event=None, plan_id=None, now=datetime.now(UTC))
        assert key is not None
        if fields:
            await S.cas(s, key, lambda o: {**o, **fields})
        await s.commit()
    await L.drain(_session_factory)
    return key


# ------------------------------------------------------------------ failures -> engine read, never the API key (order 5)
@pytest.mark.parametrize(("name", "reason", "kind", "reset", "words"), [
    ("ClaudeAuthError", "Not logged in · Please run /login", "auth", None, "Claude Code needs a new login on the VPS"),
    ("ClaudeLimitError", "Claude AI usage limit reached", "limit", "15:00", "Claude limit reached - engine read"),
    ("ClaudeTimeoutError", "time limit 900 s", "timeout", None, None),
    ("ClaudeCrashError", "Claude bridge not running on the VPS", "crash", None, None),
    ("ClaudeBadOutputError", "plan.json invalid after one retry", "bad_output", None,
     "Claude's plan could not be read after one retry - engine read"),   # A3's plain line (no file names on Telegram)
])
def test_a_failed_claude_run_is_the_engine_read_and_never_the_api(monkeypatch, name, reason, kind, reset, words):
    api_reads: list = []
    cc_reads: list = []
    res = _cc_failure(name, reason, kind, reset)
    if kind == "bad_output":                                       # run.read's own note + the log line claude_code adds
        res = {**res, "note": "AMW vision NIFTY: the model output could not be read twice.",
               "log": ["attempt 1: not valid JSON", "attempt 2: not valid JSON", f"model call failed: {name}: {reason}"]}
    P = _private(res, api_reads, cc_reads)
    _owner(monkeypatch, P)
    used = _no_api(monkeypatch)
    _engine(monkeypatch)
    _albums(monkeypatch)

    assert FB.error_kind(res) == f"cc_{kind}" and f"cc_{kind}" not in FB.TRANSIENT

    async def go():
        key = await _job("FULL", backend="claude_code")
        async with _session_factory() as s:
            return await S.current_plan(s), await S.get(s, key)
    plan, job = _run(go())
    assert api_reads == [] and used == []                       # no BYOK lookup, no spend check, no anthropic client
    assert len(cc_reads) == 1 and "client" not in cc_reads[0]   # never retried on the API path, no client handed over
    assert plan["source"] == "engine" and job["status"] in ("failed", "done")
    notes = "\n".join(FB.unmarked(x) for n in _notes(P) for x in n.splitlines())
    assert FB.TAG in notes
    if words:
        assert words in notes
    if reset:
        assert reset in notes


def test_the_owner_setting_claude_code_takes_the_claude_path_without_a_job_override(monkeypatch):
    api_reads: list = []
    cc_reads: list = []
    ok = {"ok": True, "json": {"q": {"plans": []}}, "calls": 1, "cost_usd": 0.0, "seconds": 60.0, "charts": [],
          "cc": {"job_dir": "/var/lib/amwcc/jobs/q-1", "runs": [{"call": 1}], "seconds": 60.0, "turns": 7, "usage": {},
                 "skill_version": "0.4.7", "failure": None}}
    P = _private(ok, api_reads, cc_reads)
    _owner(monkeypatch, P)
    used = _no_api(monkeypatch)
    _run(_job("FULL"))
    assert api_reads == [] and used == [] and len(cc_reads) == 1
    assert "read_id" in cc_reads[0] and "cc" in cc_reads[0] and "client" not in cc_reads[0]
    sent = [c for c in P.tg.calls if c[0] == "send_read"]
    assert sent and "$" not in sent[0][2]["cost_line"]           # plan billing: "Claude plan: n reads, m min", no $ cost


def test_backend_engine_makes_no_model_call(monkeypatch):
    api_reads: list = []
    cc_reads: list = []
    P = _private({}, api_reads, cc_reads)
    _owner(monkeypatch, P)
    used = _no_api(monkeypatch, raw={"vision": {"vision_backend": "engine"}})
    _engine(monkeypatch)
    _albums(monkeypatch)

    async def go():
        await _job("FULL")
        async with _session_factory() as s:
            return await S.current_plan(s)
    plan = _run(go())
    assert api_reads == [] and cc_reads == [] and used == [] and plan["source"] == "engine"


def test_a_job_override_is_not_honoured_without_the_owner(monkeypatch):
    """job["backend"] = "claude_code" (the proof override) on a run without the owner's organisation: the read does not run
    and the Claude backend is never called."""
    api_reads: list = []
    cc_reads: list = []
    P = _private(_cc_failure("ClaudeAuthError", "x", "auth"), api_reads, cc_reads)
    _owner(monkeypatch, P)

    async def nobody(s):
        return None
    monkeypatch.setattr(L, "owner", nobody)

    async def go():
        key = await _job("FULL", backend="claude_code")
        async with _session_factory() as s:
            return await S.get(s, key)
    job = _run(go())
    assert job["status"] == "skipped" and cc_reads == [] and api_reads == []


def test_the_drill_is_passed_to_the_claude_backend(monkeypatch):
    api_reads: list = []
    cc_reads: list = []
    P = _private(_cc_failure("ClaudeAuthError", "Not logged in", "auth"), api_reads, cc_reads)
    _owner(monkeypatch, P)
    _no_api(monkeypatch)
    _engine(monkeypatch)
    _albums(monkeypatch)
    _run(_job("FULL", backend="claude_code", drill="signout"))
    assert cc_reads and cc_reads[0].get("drill") == "signout" and api_reads == []
