#!/usr/bin/env python3
"""AMW-CC (owner order 15) host bridge: the ATP worker runs in Docker, Claude Code runs on the host as the user amwcc.

The worker (JobClient, CCSettings.via = "bridge") writes `<jobs_root>/<read_id>/run.request.json`:
    {"prompt": str, "model": "opus" | "sonnet" | "haiku", "max_turns": int, "time_limit_s": int, "drill": null | "signout" | "timeout" | "corrupt"}
This service (systemd unit amwcc-bridge, running AS amwcc - no root) picks it up, builds the claude argv ITSELF (the
request never carries argv or tool flags; the tool lists come from the root-owned /etc/amwcc/tools.json that setup.sh
extracts from atp_private.amw_vision.claude_code ALLOWED_TOOLS / DISALLOWED_TOOLS), runs
    /usr/local/bin/amwcc-run [--empty-home] <job_dir> -- claude -p <prompt> --output-format json --model <m>
        --max-turns <n> --allowedTools <...> --disallowedTools <...>
with the time limit, and writes `<job>/run.result.json` = {"exit", "stdout", "stderr", "seconds", "timed_out"}.
Stdlib only. One run at a time (the ATP read queue is serial). The prompt text is never logged.
"""
from __future__ import annotations

import json
import os
import re
import signal
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

JOBS_ROOT = Path(os.environ.get("AMWCC_JOBS_ROOT", "/var/lib/amwcc/jobs"))
TOOLS_FILE = Path(os.environ.get("AMWCC_TOOLS_FILE", "/etc/amwcc/tools.json"))
RUNNER = os.environ.get("AMWCC_RUNNER", "/usr/local/bin/amwcc-run")

REQUEST, RESULT, CLAIM = "run.request.json", "run.result.json", "run.claimed"
HEARTBEAT = ".bridge.json"              # in the jobs root: {"pid", "ts"} - lets ATP tell "bridge down" from "slow run"
MODELS = ("opus", "sonnet", "haiku")
DRILLS = (None, "signout", "timeout", "corrupt")   # "corrupt" runs normally: the worker spoils the answer afterwards
MAX_TURNS = 80                          # the bridge's own ceilings: a request above them is clamped, never trusted
MAX_TIME_S = 3600
MIN_TIME_S = 5
DRILL_TIMEOUT_S = 5
MAX_PROMPT = 20_000                     # characters (the prompt only points at task.md)
MAX_REQUEST_BYTES = 64 * 1024
MAX_OUT = 1024 * 1024                   # stdout / stderr kept per run
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
POLL_S = 1.0


def log(msg: str) -> None:
    print(msg, flush=True)


_UNWRITABLE: set[str] = set()


class BadRequest(ValueError):
    pass


def load_tools(path: Path = TOOLS_FILE) -> tuple[list[str], list[str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    allowed, disallowed = data.get("allowed"), data.get("disallowed")
    for v in (allowed, disallowed):
        if not isinstance(v, list) or not v or not all(isinstance(x, str) and x for x in v):
            raise ValueError(f"{path}: 'allowed' and 'disallowed' must be non-empty lists of strings")
    return allowed, disallowed


def parse_request(raw: bytes) -> dict:
    """The request as the bridge will use it (validated, clamped). Raises BadRequest."""
    try:
        req = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise BadRequest(f"not JSON: {e}") from None
    if not isinstance(req, dict):
        raise BadRequest("not a JSON object")
    extra = set(req) - {"prompt", "model", "max_turns", "time_limit_s", "drill"}
    if extra:
        raise BadRequest(f"unknown keys: {sorted(extra)}")
    prompt, model, drill = req.get("prompt"), req.get("model"), req.get("drill")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT or "\x00" in prompt:
        raise BadRequest(f"prompt must be a non-empty string under {MAX_PROMPT} characters")
    if model not in MODELS:
        raise BadRequest(f"model must be one of {MODELS}")
    if drill not in DRILLS:
        raise BadRequest(f"drill must be one of {DRILLS}")
    turns, limit = req.get("max_turns"), req.get("time_limit_s")
    if isinstance(turns, bool) or not isinstance(turns, int) or turns < 1:
        raise BadRequest("max_turns must be a positive integer")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise BadRequest("time_limit_s must be a positive integer")
    limit = max(MIN_TIME_S, min(limit, MAX_TIME_S))
    if drill == "timeout":
        limit = DRILL_TIMEOUT_S
    return {"prompt": prompt, "model": model, "max_turns": min(turns, MAX_TURNS), "time_limit_s": limit, "drill": drill}


def build_argv(job_dir: Path, req: dict, allowed: list[str], disallowed: list[str], runner: str = RUNNER) -> list[str]:
    """The full command line: the wrapper, then the claude argv (mirrors claude_code.command() without the sudo part)."""
    pre = [runner] + (["--empty-home"] if req["drill"] == "signout" else []) + [str(job_dir), "--"]
    return pre + ["claude", "-p", req["prompt"], "--output-format", "json", "--model", req["model"],
                  "--max-turns", str(req["max_turns"]), "--allowedTools", *allowed, "--disallowedTools", *disallowed]


def _read_small(dir_fd: int, name: str, limit: int) -> bytes:
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise BadRequest(f"{name} is not a regular file")
        if st.st_size > limit:
            raise BadRequest(f"{name} is larger than {limit} bytes")
        return os.read(fd, limit + 1)
    finally:
        os.close(fd)


def _write_json(dir_fd: int, name: str, obj: dict) -> None:
    """Write `name` in the job folder without following any symlink planted there (temp file + rename)."""
    tmp = f".{name}.{os.getpid()}.tmp"
    try:
        os.unlink(tmp, dir_fd=dir_fd)
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o660, dir_fd=dir_fd)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(obj, fh)
    os.replace(tmp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)


def _exists(dir_fd: int, name: str) -> bool:
    try:
        os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
        return True
    except FileNotFoundError:
        return False


def _claim(dir_fd: int) -> bool:
    try:
        os.close(os.open(CLAIM, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o660, dir_fd=dir_fd))
        return True
    except FileExistsError:
        return False


def _cut(b: bytes) -> str:
    return b[:MAX_OUT].decode("utf-8", "replace")


def run_job(job_dir: Path, *, tools: tuple[list[str], list[str]] | None, runner: str = RUNNER,
            tools_error: str = "") -> dict | None:
    """Handle one job folder. Returns the result written, or None when there is nothing to do."""
    try:
        dir_fd = os.open(job_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return None                                        # vanished, or a symlink / not a folder: never touched
    try:
        if not _exists(dir_fd, REQUEST) or _exists(dir_fd, RESULT):
            return None
        try:
            if not _claim(dir_fd):
                return None
        except PermissionError:                            # the worker made the folder without group write
            if job_dir.name not in _UNWRITABLE:
                _UNWRITABLE.add(job_dir.name)
                log(f"job {job_dir.name}: skipped - the job folder is not writable by group amwjobs (ATP must create it 2770)")
            return None
        t0 = time.monotonic()
        res = {"exit": None, "stdout": "", "stderr": "", "seconds": 0.0, "timed_out": False}
        try:
            req = parse_request(_read_small(dir_fd, REQUEST, MAX_REQUEST_BYTES))
            if tools is None:
                raise BadRequest(f"the bridge has no tool lists ({tools_error}) - the owner reruns deploy/amwcc/setup.sh")
        except (BadRequest, OSError) as e:
            res.update(exit=2, stderr=f"amwcc-bridge: bad request: {e}")
            _write_json(dir_fd, RESULT, res)
            log(f"job {job_dir.name}: refused ({e})")
            return res
        argv = build_argv(job_dir, req, *tools, runner=runner)
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                start_new_session=True, env={"PATH": "/usr/bin:/bin"})
        try:
            out, err = proc.communicate(timeout=req["time_limit_s"])
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
                out, err = proc.communicate(timeout=10)
            except (subprocess.TimeoutExpired, ProcessLookupError):
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                out, err = proc.communicate()
            res["timed_out"] = True
        res.update(exit=proc.returncode, stdout=_cut(out or b""), stderr=_cut(err or b""),
                   seconds=round(time.monotonic() - t0, 1))
        _write_json(dir_fd, RESULT, res)
        log(f"job {job_dir.name}: exit {res['exit']}, {res['seconds']} s, timed_out={res['timed_out']}, "
            f"model={req['model']}, max_turns={req['max_turns']}, drill={req['drill']}")
        return res
    finally:
        os.close(dir_fd)


def recover(root: Path) -> None:
    """A run claimed before a restart of this service has no result: answer it, so the worker does not wait it out."""
    for job in _jobs(root):
        try:
            dir_fd = os.open(job, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError:
            continue
        try:
            if _exists(dir_fd, CLAIM) and not _exists(dir_fd, RESULT):
                _write_json(dir_fd, RESULT, {"exit": -1, "stdout": "", "stderr": "amwcc-bridge restarted during the run",
                                             "seconds": 0.0, "timed_out": False})
                log(f"job {job.name}: answered as interrupted (bridge restart)")
        finally:
            os.close(dir_fd)


def _jobs(root: Path) -> list[Path]:
    try:
        entries = list(os.scandir(root))
    except OSError:
        return []
    return sorted(Path(e.path) for e in entries if NAME.match(e.name) and e.is_dir(follow_symlinks=False))


def heartbeat(root: Path) -> None:
    try:
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return
    try:
        _write_json(fd, HEARTBEAT, {"pid": os.getpid(), "ts": int(time.time())})
    except OSError:
        pass
    finally:
        os.close(fd)


def beat_forever(root: Path, stop: threading.Event, every_s: float = 10.0) -> None:
    """Owner 1 Jan (the 08:00 read's review stopped with "bridge not running"): the heartbeat runs in its own thread, so it
    stays fresh WHILE a job runs. Before, it was written only between jobs: after a read longer than ATP's 60 s heartbeat age,
    the read's next call (the review) found it stale and stopped at once."""
    while not stop.is_set():
        heartbeat(root)
        stop.wait(every_s)


def main() -> int:
    os.umask(0o007)
    try:
        tools, tools_error = load_tools(), ""
        log(f"amwcc-bridge: started; jobs root {JOBS_ROOT}; tools allowed={tools[0]} disallowed={tools[1]}")
    except (OSError, ValueError) as e:
        tools, tools_error = None, str(e)
        log(f"amwcc-bridge: started WITHOUT tool lists ({e}) - every request is refused until setup.sh is rerun")
    recover(JOBS_ROOT)
    stop = {"now": False}
    signal.signal(signal.SIGTERM, lambda *_: stop.update(now=True))
    beating = threading.Event()
    threading.Thread(target=beat_forever, args=(JOBS_ROOT, beating), name="heartbeat", daemon=True).start()
    while not stop["now"]:
        for job in _jobs(JOBS_ROOT):
            if stop["now"]:
                break
            run_job(job, tools=tools, tools_error=tools_error)
        time.sleep(POLL_S)
    beating.set()
    log("amwcc-bridge: stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
