"""AMW-CC (owner order 15) seam (workstream A1): the `vision_backend` setting, the owner-only guard (settings and the write
path) and the ONE seam in live.run_job - api calls run.read with the client; claude_code calls the private Claude Code read
without a client and never touches the own-key (BYOK) path; engine takes the engine read; no Claude Code module -> the
read is skipped and the API is never called in its place. Fakes only."""
from __future__ import annotations

from types import SimpleNamespace as NS

import pytest

from app.amw_bot import vision_engine as VE
from app.amw_vision import live as L
from app.amw_vision import live_store as S
from app.workers import engine_runner as R
from tests.test_amw_vision_live import _clean, _run, _runner, fake_private, ist  # noqa: F401 - _clean is autouse
from tests.test_auth_api import _session_factory


# ------------------------------------------------------------------ settings
def test_parse_live_defaults_and_the_new_fields():
    d = S.parse_live({})
    assert (d.backend, d.cc_model, d.cc_max_turns, d.cc_time_limit_min, d.cc_keep_days) == ("api", "opus", 40, 15, 14)
    ls = S.parse_live({"vision": {"vision_backend": "Claude_Code", "cc_model": "sonnet", "cc_max_turns": "60",
                                  "cc_time_limit_min": 20, "cc_keep_days": 7}})
    assert (ls.backend, ls.cc_model, ls.cc_max_turns, ls.cc_time_limit_min, ls.cc_keep_days) == ("claude_code", "sonnet", 60, 20, 7)
    assert S.parse_live({"vision": {"vision_backend": "engine"}}).backend == "engine"
    bad = S.parse_live({"vision": {"vision_backend": "gpt", "cc_model": "Bad Model!", "cc_max_turns": 0,
                                   "cc_time_limit_min": "x", "cc_keep_days": True}})
    assert (bad.backend, bad.cc_model, bad.cc_max_turns, bad.cc_time_limit_min, bad.cc_keep_days) == ("api", "opus", 40, 15, 14)
    assert S.parse_live({"vision": {"cc_max_turns": 2.5}}).cc_max_turns == 40


def test_owner_31_dec_a_claude_code_full_read_has_no_daily_limit_the_rest_keep_theirs():
    used = {"FULL": 5, "REVISE": 3, "CHECK": 4, "BREAK": 3}
    cc = S.parse_live({"vision": {"vision_backend": "claude_code"}})
    api = S.parse_live({})
    assert cc.caps_on and not S.capped(cc, used, "FULL")                   # Claude plan: FULL never stopped
    assert S.capped(cc, used, "REVISE") and S.capped(cc, used, "CHECK") and S.break_capped(cc, used)
    assert S.capped(api, used, "FULL")                                     # API credits: the FULL cap stays
    assert not S.capped(S.parse_live({"vision": {"vision_backend": "engine"}}), {"FULL": 0}, "FULL")


def test_backend_for_refuses_claude_code_and_engine_outside_the_owner_org(caplog):
    for b in S.BACKENDS:
        ls = S.parse_live({"vision": {"vision_backend": b}})
        assert S.backend_for(ls, True) == b
        assert S.backend_for(ls, False) == "api"
    assert any("refused" in r.getMessage() for r in caplog.records)


def test_the_write_guard_refuses_a_non_api_backend_for_another_org():
    assert S.refused_backend({"vision": {"vision_backend": "claude_code"}}, False)
    assert S.refused_backend({"vision": {"vision_backend": "engine"}}, False)
    assert S.refused_backend({"vision": {"vision_backend": "claude_code"}}, True) is None
    assert S.refused_backend({"vision": {"vision_backend": "api"}}, False) is None
    assert S.refused_backend({"vision": {"caps": {}}}, False) is None and S.refused_backend({}, False) is None


def test_save_settings_refuses_claude_code_for_a_non_owner_org(monkeypatch):
    async def owner_tid(session):
        return 777
    monkeypatch.setattr("app.platform.phase0_lock.owner_tenant_id", owner_tid)
    monkeypatch.setattr(R, "parse_settings", lambda tid, raw: NS())       # the runner's own validation is not this test's
    stored = []

    async def go(tid, values):
        async with _session_factory() as s:
            monkeypatch.setattr(R, "_stored_settings", _fake_stored(stored))
            try:
                await R.save_settings(s, tid, values, None, key="amw_cc_seam_test")
                return "saved"
            except R.SettingsProblem as exc:
                await s.rollback()
                return str(exc)
    assert "owner" in _run(go(778, {"vision": {"vision_backend": "claude_code"}}))
    assert _run(go(778, {"vision": {"vision_backend": "api"}})) == "saved"
    assert _run(go(777, {"vision": {"vision_backend": "claude_code"}})) == "saved"


def _fake_stored(stored):
    async def f(session, key=None):
        stored.append(key)
        return {}
    return f


def test_engine_card_validates_and_is_owner_only():
    assert VE.validate({"vision_backend": "CLAUDE_CODE", "cc_max_turns": "60"}) == {"vision_backend": "claude_code",
                                                                                    "cc_max_turns": 60}
    for bad in ({"vision_backend": "gpt"}, {"cc_model": "haiku"}, {"cc_max_turns": 0}, {"cc_time_limit_min": 61},
                {"cc_keep_days": "x"}, {"cc_keep_days": True}, {"cc_max_turns": 2.5}, {"run_as": "root"}, {"via": "sudo"}):
        with pytest.raises(VE.CardError) as e:
            VE.validate(bad)
        assert e.value.field == next(iter(bad))

    async def go():
        async with _session_factory() as s:
            not_owner = NS(id=5, tenant_id=9, role="USER", is_active=True)
            got = await VE.read(s, not_owner)
            with pytest.raises(VE.CardError) as e:
                await VE.save(s, not_owner, {"vision_backend": "claude_code"})
            return got, e.value.status
    got, status = _run(go())
    assert got == {"available": False, "reason": VE.NOT_OWNER} and status == 403


# ------------------------------------------------------------------ the seam in run_job
def _cc_private(reads, cc_reads, cc=True):
    P = fake_private(reads=reads)

    def cc_read(inst, candles, as_of, **kw):
        cc_reads.append((inst, kw))
        return {"ok": True, "json": {"q": {"plans": []}}, "calls": 1, "cost_usd": 0.0, "seconds": 120.0, "charts": [],
                "cc": {"job_dir": "/x", "runs": [], "seconds": 120.0, "turns": 9, "usage": {}, "skill_version": "1",
                       "failure": None}}
    P.cc = NS(read=cc_read) if cc else None
    return P


def _settings(monkeypatch, backend):
    async def stored(s, tid):
        return {"vision": {"vision_backend": backend, "caps_on": False}}
    monkeypatch.setattr("app.amw_a1.chart.stored_settings", stored)


def _spy(monkeypatch):
    seen = {"ctx": [], "byok": 0, "meter": 0, "record": [], "fallback": []}

    async def ctx(s, now, *, with_client=True):
        seen["ctx"].append(with_client)
        return NS(id=1, tenant_id=424242), object(), (object() if with_client else None), None

    async def allowed(*a, **kw):
        seen["byok"] += 1
        return True, "ok"

    async def meter(*a, **kw):
        seen["meter"] += 1

    async def record(s, key, res):
        seen["record"].append(key)

    async def fallback(s, P, **kw):
        seen["fallback"].append(kw)
        return "failed"
    monkeypatch.setattr("app.amw_vision.proof._context", ctx)
    monkeypatch.setattr("app.ai.byok.byok_allowed", allowed)
    monkeypatch.setattr(L, "_meter", meter)
    monkeypatch.setattr("app.amw_vision.cc_backend.record", record)
    monkeypatch.setattr("app.amw_vision.cc_backend.settings_of", lambda ls: NS(model=ls.cc_model))
    monkeypatch.setattr("app.amw_vision.fallback.fallback", fallback)
    return seen


def _full(job_extra=None):
    async def go():
        async with _session_factory() as s:
            key = await S.enqueue(s, "FULL", trigger="after the close", event=None, plan_id=None, now=ist(15, 40))
            await s.commit()
            job = await S.get(s, key)
        return key, await L.run_job(_session_factory, key, {**job, **(job_extra or {})}, now=ist(15, 41))
    return _run(go())


def test_api_backend_is_unchanged_run_read_with_the_client(monkeypatch):
    reads, cc_reads = [], []
    P = _cc_private(reads, cc_reads)
    _runner(monkeypatch, P)
    _settings(monkeypatch, "api")
    seen = _spy(monkeypatch)
    _, status = _full()
    assert status == "done" and len(reads) == 1 and cc_reads == []
    assert "client" in reads[0][1] and reads[0][1]["client"] is not None
    assert seen["ctx"] == [True] and seen["byok"] == 1 and seen["meter"] == 1 and seen["record"] == []
    _, _, kw = P.tg.calls[0]
    assert kw["cost_line"].startswith("cost $1.25")


def test_claude_code_backend_calls_the_private_read_without_client_and_never_byok(monkeypatch):
    reads, cc_reads = [], []
    P = _cc_private(reads, cc_reads)
    _runner(monkeypatch, P)
    _settings(monkeypatch, "claude_code")
    seen = _spy(monkeypatch)
    key, status = _full({"drill": "corrupt"})
    assert status == "done" and reads == [] and len(cc_reads) == 1
    inst, kw = cc_reads[0]
    assert inst == "NIFTY" and "client" not in kw and kw["read_id"] == key.replace(":", "-") and kw["drill"] == "corrupt"
    assert kw["cc"].model == "opus" and kw["mode"] == "FULL" and "data" in kw and "settings" in kw
    assert seen["ctx"] == [False] and seen["byok"] == 0 and seen["meter"] == 0 and seen["record"] == [key]
    _, _, tkw = P.tg.calls[0]
    assert tkw["cost_line"].startswith("Claude plan:") and "$" not in tkw["cost_line"]


def test_vps_31_dec_the_job_folder_name_is_one_the_private_runner_accepts():
    import re

    from app.amw_vision import cc_backend as CC

    plain = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")    # the private runner's read_id rule
    for key in ("q:20261231T160700123456ab12", "q:x", ":::", "q:" + "9" * 300):
        name = CC.job_folder(key)
        assert plain.match(name) and ".." not in name, (key, name)
    assert CC.job_folder("q:20261231T160700123456ab12") == "q-20261231T160700123456ab12"


def test_job_backend_override_is_honoured_for_the_owner(monkeypatch):
    reads, cc_reads = [], []
    P = _cc_private(reads, cc_reads)
    _runner(monkeypatch, P)
    _settings(monkeypatch, "api")
    _spy(monkeypatch)
    _, status = _full({"backend": "claude_code"})
    assert status == "done" and reads == [] and len(cc_reads) == 1
    _, status = _full({"backend": "nonsense"})                          # an unknown override = the setting (api)
    assert status == "done"
    assert len(reads) == 1


def test_engine_backend_takes_the_engine_read(monkeypatch):
    reads, cc_reads = [], []
    P = _cc_private(reads, cc_reads)
    _runner(monkeypatch, P)
    _settings(monkeypatch, "engine")
    seen = _spy(monkeypatch)
    _, status = _full()
    assert status == "failed" and reads == [] and cc_reads == []
    assert len(seen["fallback"]) == 1 and seen["fallback"][0]["kind"] == "engine"
    assert seen["fallback"][0]["reason"] == "vision_backend = engine" and seen["byok"] == 0 and seen["ctx"] == [False]


def test_no_claude_code_module_skips_the_read_and_never_calls_the_api(monkeypatch):
    reads, cc_reads = [], []
    P = _cc_private(reads, cc_reads, cc=False)
    _runner(monkeypatch, P)
    _settings(monkeypatch, "claude_code")
    seen = _spy(monkeypatch)
    key, status = _full()
    assert status == "skipped" and reads == [] and cc_reads == [] and seen["byok"] == 0 and seen["ctx"] == []

    async def job():
        async with _session_factory() as s:
            return await S.get(s, key)
    assert "Claude Code backend not installed" in (_run(job()).get("note") or "")
    assert any("Claude Code backend not installed" in str(c[1]) for c in P.tg.calls)


def test_private_exposes_the_cc_module_slot():
    P = L.private()
    if P is not None:
        assert hasattr(P, "cc")



def test_supply_bars_carry_the_near_month_futures_volume_for_an_index():
    """AMW-CC section 3: the job folder's CSVs need volume; an index bar carries its near-month future's volume."""
    from datetime import datetime, timezone
    from types import SimpleNamespace as NS

    from app.amw_vision.supply import bars_of
    t = datetime(2026, 1, 2, 4, 0, tzinfo=timezone.utc)
    bar = NS(start=t, open=1, high=2, low=0.5, close=1.5, volume=0)
    index = NS(bars=(bar, bar), futures_volume=(1200.0, None))
    assert [b["volume"] for b in bars_of(index)] == [1200.0, None]       # a missing future's bar stays empty, never the spot 0
    stock = NS(bars=(NS(start=t, open=1, high=2, low=0.5, close=1.5, volume=345),), futures_volume=None)
    assert bars_of(stock)[0]["volume"] == 345.0
    assert set(bars_of(stock)[0]) == {"t", "open", "high", "low", "close", "volume"}
