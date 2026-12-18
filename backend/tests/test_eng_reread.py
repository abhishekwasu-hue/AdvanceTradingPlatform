"""ENG-REREAD (owner 18 Dec): the engine read waits `read_timeout_seconds`, waits again for a read still running (the same
read, never a second copy) and reads again after a failure, up to `read_retries` more tries; only then the caller's own
"no reading now" path. The runner's defaults: 90 seconds and 2 re-reads."""
import asyncio
import threading
import time

import pytest

from app.workers import engine_runner as R


def _cfg(timeout=0.05, retries=2):
    return R.RunnerSettings(tenant_id=1, user_id=1, symbols=(), read_timeout_seconds=timeout, read_retries=retries)


class _Engine:
    def __init__(self, plan):
        self.plan, self.calls, self.lock = list(plan), 0, threading.Lock()

    def read(self, request):
        with self.lock:
            self.calls += 1
            step = self.plan.pop(0) if self.plan else ("ok", 0)
        kind, wait = step
        time.sleep(wait)
        if kind == "fail":
            raise RuntimeError("engine broke")
        return f"result:{request}"


def test_defaults_are_90_seconds_and_two_re_reads():
    assert R.DEFAULTS["read_timeout_seconds"] == 90 and R.DEFAULTS["read_retries"] == 2
    cfg = R.parse_settings(1, {"user_id": 5})
    assert cfg.read_timeout_seconds == 90 and cfg.read_retries == 2
    with pytest.raises(R.SettingsProblem):
        R.parse_settings(1, {"user_id": 5, "read_retries": 9})


def test_a_slow_read_is_waited_for_again_never_started_twice():
    engine = _Engine([("ok", 0.12)])                      # longer than one wait (0.05), shorter than three
    out = asyncio.run(R.read_engine(engine, "r", _cfg()))
    assert out == "result:r" and engine.calls == 1


def test_a_failed_read_is_read_again():
    engine = _Engine([("fail", 0), ("ok", 0)])
    assert asyncio.run(R.read_engine(engine, "r", _cfg())) == "result:r" and engine.calls == 2


def test_after_the_last_try_the_caller_gets_the_error_and_nothing_stops():
    engine = _Engine([("fail", 0), ("fail", 0), ("fail", 0)])
    with pytest.raises(RuntimeError):
        asyncio.run(R.read_engine(engine, "r", _cfg()))
    assert engine.calls == 3
    slow = _Engine([("ok", 0.5)])
    with pytest.raises(TimeoutError):
        asyncio.run(R.read_engine(slow, "r", _cfg(timeout=0.05, retries=1)))
    assert slow.calls == 1
