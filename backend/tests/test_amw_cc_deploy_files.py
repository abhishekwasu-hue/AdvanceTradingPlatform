"""AMW-CC (owner order 15): the VPS files in deploy/amwcc - the wrapper's refusals and its environment allow-list, the
bridge's request checks and command, the sudo rule, the compose wiring, the Claude Code settings, and no secrets."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
CC = ROOT / "deploy" / "amwcc"
RUN = CC / "amwcc-run"


def _bridge():
    spec = importlib.util.spec_from_file_location("amwcc_bridge", CC / "amwcc-bridge.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["amwcc_bridge"] = mod
    spec.loader.exec_module(mod)
    return mod


B = _bridge()


# --- the wrapper ----------------------------------------------------------------------------------------------------
@pytest.fixture()
def wrapper(tmp_path: Path):
    """A copy of amwcc-run whose constants point into tmp_path; `claude` is a fake that prints its env, cwd and args."""
    root, home, bindir = tmp_path / "jobs", tmp_path / "home", tmp_path / "bin"
    for d in (root, home, bindir):
        d.mkdir()
    fake = bindir / "claude"
    fake.write_text('#!/bin/sh\nprintf "CWD=%s\\n" "$(pwd)"\nenv\nprintf "ARG=%s\\n" "$@"\n')
    fake.chmod(0o755)
    text = RUN.read_text()
    for line, value in (("JOBS_ROOT=/var/lib/amwcc/jobs", f"JOBS_ROOT={root}"),
                        ("AMWCC_HOME=/home/amwcc", f"AMWCC_HOME={home}"),
                        ("CLAUDE_BIN=/home/amwcc/.local/bin/claude", f"CLAUDE_BIN={fake}"),
                        ("VENV_BIN=/opt/amwcc/venv/bin", f"VENV_BIN={tmp_path / 'venv'}")):
        assert text.count(f"\n{line}\n") == 1, line
        text = text.replace(f"\n{line}\n", f"\n{value}\n")
    script = tmp_path / "amwcc-run"
    script.write_text(text)
    script.chmod(0o755)

    def run(*args: str, env: dict | None = None):
        return subprocess.run(["bash", str(script), *args], capture_output=True, text=True,
                              env={"PATH": "/usr/bin:/bin", **(env or {})}, timeout=30)
    return run, root, home


def test_wrapper_runs_claude_in_the_job_folder_with_only_the_allow_listed_environment(wrapper):
    run, root, home = wrapper
    job = root / "read-1"
    job.mkdir()
    secrets = {"ANTHROPIC_API_KEY": "x", "ANTHROPIC_AUTH_TOKEN": "x", "CLAUDE_CODE_OAUTH_TOKEN": "x", "OPENAI_API_KEY": "x",
               "UPSTOX_API_KEY": "x", "HTTPS_PROXY": "x", "SECRETS_ENCRYPTION_KEY": "x"}
    res = run(str(job), "--", "claude", "-p", "read task.md", "--output-format", "json", env=secrets)
    assert res.returncode == 0, res.stderr
    lines = res.stdout.splitlines()
    env = dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith(("CWD=", "ARG=")))
    env.pop("PWD", None), env.pop("SHLVL", None), env.pop("_", None)      # set by the fake's own shell
    assert set(env) == {"PATH", "HOME", "LANG", "TZ"}
    assert env["HOME"] == str(home) and env["LANG"] == "C.UTF-8" and env["TZ"] == "Asia/Kolkata"
    assert not any("KEY" in k or "TOKEN" in k or k.startswith("ANTHROPIC") for k in env)
    assert f"CWD={job}" in lines
    assert [line[4:] for line in lines if line.startswith("ARG=")] == ["-p", "read task.md", "--output-format", "json"]


def test_wrapper_signout_drill_uses_an_empty_home_inside_the_job(wrapper):
    run, root, _ = wrapper
    job = root / "read-2"
    job.mkdir()
    res = run("--empty-home", str(job), "--", "claude", "-p", "x")
    assert res.returncode == 0, res.stderr
    assert f"HOME={job}/.drill_home" in res.stdout.splitlines()


@pytest.mark.parametrize("case", ["outside", "nested", "symlink", "dotdot", "relative", "root_itself", "missing", "dotname"])
def test_wrapper_refuses_a_job_folder_that_is_not_a_direct_child_of_the_jobs_root(wrapper, tmp_path, case):
    run, root, _ = wrapper
    (root / "ok").mkdir()
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    job = {"outside": str(outside),
           "nested": str(root / "ok" / "deeper"),
           "symlink": str(root / "link"),
           "dotdot": f"{root}/ok/../ok",
           "relative": "ok",
           "root_itself": str(root),
           "missing": str(root / "nope"),
           "dotname": str(root / ".hidden")}[case]
    if case == "nested":
        Path(job).mkdir()
    if case == "symlink":
        os.symlink(outside, job)
    if case == "dotname":
        Path(job).mkdir()
    res = run(job, "--", "claude", "-p", "x")
    assert res.returncode == 64, (case, res.stdout, res.stderr)
    assert "refused" in res.stderr and "HOME=" not in res.stdout


@pytest.mark.parametrize("argv", [["--", "bash", "-c", "id"], ["--", "/home/amwcc/.local/bin/claude", "-p", "x"],
                                  ["--", "python3", "-c", "1"], ["claude", "-p", "x"], ["--"]])
def test_wrapper_refuses_anything_but_claude(wrapper, argv):
    run, root, _ = wrapper
    (root / "job").mkdir()
    res = run(str(root / "job"), *argv)
    assert res.returncode == 64 and "refused" in res.stderr and "HOME=" not in res.stdout


def test_wrapper_reads_no_setting_from_the_environment():
    text = RUN.read_text()
    assert "exec env -i" in text
    for name in ("JOBS_ROOT", "AMWCC_HOME", "CLAUDE_BIN", "VENV_BIN"):
        assert re.search(rf"^{name}=/", text, re.M), name          # plain constants, never ${VAR:-default}
    assert "${JOBS_ROOT:-" not in text and "AMWCC_TEST" not in text


# --- the bridge -----------------------------------------------------------------------------------------------------
def _req(**kw):
    base = {"prompt": "Read task.md and follow it.", "model": "opus", "max_turns": 40, "time_limit_s": 900, "drill": None}
    base.update(kw)
    return json.dumps(base).encode()


def test_bridge_accepts_a_good_request_and_clamps_turns_and_time():
    r = B.parse_request(_req(max_turns=999, time_limit_s=99999))
    assert r["max_turns"] == B.MAX_TURNS and r["time_limit_s"] == B.MAX_TIME_S
    assert B.parse_request(_req(drill="timeout"))["time_limit_s"] == B.DRILL_TIMEOUT_S
    # VPS 1 Jan: the proof's "corrupt" drill was refused; it is an ordinary run (the worker spoils the answer afterwards)
    corrupt = B.parse_request(_req(drill="corrupt"))
    assert corrupt["drill"] == "corrupt" and corrupt["time_limit_s"] == 900
    assert B.parse_request(_req(time_limit_s=1))["time_limit_s"] == B.MIN_TIME_S


@pytest.mark.parametrize("bad", [
    b"not json", b"[]", _req(model="claude-opus-x"), _req(model=None), _req(drill="rm"),
    _req(prompt=""), _req(prompt=5), _req(prompt="x" * (B.MAX_PROMPT + 1)), _req(max_turns=0), _req(max_turns="40"),
    _req(max_turns=True), _req(time_limit_s=-1), _req(time_limit_s=1.5),
    json.dumps({"prompt": "x", "model": "opus", "max_turns": 1, "time_limit_s": 9, "drill": None,
                "argv": ["bash"]}).encode(),
    json.dumps({"prompt": "x", "model": "opus", "max_turns": 1, "time_limit_s": 9, "drill": None,
                "allowedTools": ["Bash"]}).encode(),
])
def test_bridge_refuses_a_bad_request(bad):
    with pytest.raises(B.BadRequest):
        B.parse_request(bad)


def test_bridge_builds_the_claude_command_itself_from_the_fixed_tool_lists():
    allowed, disallowed = ["Read", "Write", "Bash(python3 *)"], ["WebFetch", "WebSearch"]
    req = B.parse_request(_req())
    argv = B.build_argv(Path("/var/lib/amwcc/jobs/r1"), req, allowed, disallowed)
    assert argv[:3] == ["/usr/local/bin/amwcc-run", "/var/lib/amwcc/jobs/r1", "--"]
    assert argv[3:] == ["claude", "-p", "Read task.md and follow it.", "--output-format", "json", "--model", "opus",
                        "--max-turns", "40", "--allowedTools", *allowed, "--disallowedTools", *disallowed]
    signout = B.build_argv(Path("/var/lib/amwcc/jobs/r1"), B.parse_request(_req(drill="signout")), allowed, disallowed)
    assert signout[:4] == ["/usr/local/bin/amwcc-run", "--empty-home", "/var/lib/amwcc/jobs/r1", "--"]


@pytest.fixture()
def fake_runner(tmp_path: Path):
    """Stands in for amwcc-run: prints its argv as JSON (or sleeps when the prompt says so)."""
    p = tmp_path / "fake-run"
    p.write_text("#!/usr/bin/env python3\nimport json, sys, time\n"
                 "if 'SLEEP' in sys.argv: time.sleep(30)\n"
                 "print(json.dumps({'type': 'result', 'is_error': False, 'argv': sys.argv[1:]}))\n")
    p.chmod(0o755)
    return str(p)


def _job(root: Path, name: str, req: bytes | None = None) -> Path:
    job = root / name
    job.mkdir(parents=True)
    if req is not None:
        (job / B.REQUEST).write_bytes(req)
    return job


TOOLS = (["Read", "Write", "Bash(python3 *)"], ["WebFetch"])


def test_bridge_runs_a_request_once_and_writes_the_result(tmp_path, fake_runner):
    job = _job(tmp_path / "jobs", "r1", _req())
    res = B.run_job(job, tools=TOOLS, runner=fake_runner)
    assert res and res["exit"] == 0 and res["timed_out"] is False
    written = json.loads((job / B.RESULT).read_text())
    assert set(written) == {"exit", "stdout", "stderr", "seconds", "timed_out"}
    out = json.loads(written["stdout"])
    assert out["argv"][:2] == [str(job), "--"] and out["argv"][2] == "claude"
    assert stat.S_IMODE((job / B.RESULT).stat().st_mode) & 0o007 == 0
    assert B.run_job(job, tools=TOOLS, runner=fake_runner) is None           # answered: never run twice


def test_bridge_refuses_without_tool_lists_and_on_a_bad_request(tmp_path, fake_runner):
    job = _job(tmp_path / "jobs", "r2", _req())
    res = B.run_job(job, tools=None, runner=fake_runner, tools_error="missing")
    assert res and res["exit"] == 2 and "setup.sh" in res["stderr"]
    job = _job(tmp_path / "jobs", "r3", b'{"argv": ["bash"]}')
    res = B.run_job(job, tools=TOOLS, runner=fake_runner)
    assert res and res["exit"] == 2 and "bad request" in res["stderr"]


def test_bridge_kills_a_run_at_the_time_limit(tmp_path, fake_runner, monkeypatch):
    monkeypatch.setattr(B, "MIN_TIME_S", 1)
    job = _job(tmp_path / "jobs", "r4", _req(prompt="SLEEP", time_limit_s=1))
    t0 = time.monotonic()
    res = B.run_job(job, tools=TOOLS, runner=fake_runner)
    assert res and res["timed_out"] is True and time.monotonic() - t0 < 20


def test_bridge_never_follows_a_symlinked_job_or_request(tmp_path, fake_runner):
    root = tmp_path / "jobs"
    real = _job(tmp_path, "real", _req())
    root.mkdir()
    os.symlink(real, root / "link")
    assert [p.name for p in B._jobs(root)] == []                            # a symlinked folder is not a job
    assert B.run_job(root / "link", tools=TOOLS, runner=fake_runner) is None
    job = _job(root, "r5")
    os.symlink(real / B.REQUEST, job / B.REQUEST)
    res = B.run_job(job, tools=TOOLS, runner=fake_runner)
    assert res and res["exit"] == 2                                          # O_NOFOLLOW: refused, not read
    target = tmp_path / "victim"
    target.write_text("keep")
    job = _job(root, "r6", _req())
    os.symlink(target, job / B.RESULT.replace("run.", ".run.", 1))           # a planted name cannot redirect the write
    B.run_job(job, tools=TOOLS, runner=fake_runner)
    assert target.read_text() == "keep"


def test_bridge_answers_a_run_interrupted_by_its_restart(tmp_path):
    job = _job(tmp_path / "jobs", "r7", _req())
    (job / B.CLAIM).write_text("")
    B.recover(tmp_path / "jobs")
    assert json.loads((job / B.RESULT).read_text())["exit"] == -1


def test_tool_lists_come_from_the_backend_module_by_parsing(tmp_path):
    spec = importlib.util.spec_from_file_location("tools_from_module", CC / "tools_from_module.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    src = 'import os\nALLOWED_TOOLS = ("Read", "Bash(python3 *)")\nDISALLOWED_TOOLS = ("WebFetch",)\nos.system("x")\n'
    assert mod.tool_lists(src) == {"allowed": ["Read", "Bash(python3 *)"], "disallowed": ["WebFetch"]}
    with pytest.raises(SystemExit):
        mod.tool_lists("ALLOWED_TOOLS = make()\nDISALLOWED_TOOLS = ()\n")
    (tmp_path / "tools.json").write_text(json.dumps(mod.tool_lists(src)))
    assert B.load_tools(tmp_path / "tools.json") == (["Read", "Bash(python3 *)"], ["WebFetch"])


# --- setup, sudo rule, compose, settings, deploy hook -----------------------------------------------------------------
def test_the_optional_sudo_rule_is_exactly_one_command_for_atp_as_amwcc():
    text = (CC / "setup.sh").read_text()
    assert re.search(r'^ATP_USER="\$\{ATP_USER:-atp\}"$', text, re.M)
    assert "\nCC_USER=amwcc\n" in text and "\nRUNNER=/usr/local/bin/amwcc-run\n" in text
    line = re.search(r"printf '%s\\n' \"(.+?)\" > \"\$SUDOERS.new\"", text)
    assert line and line.group(1) == "$ATP_USER ALL=($CC_USER) NOPASSWD: $RUNNER"
    rendered = line.group(1).replace("$ATP_USER", "atp").replace("$CC_USER", "amwcc").replace("$RUNNER", "/usr/local/bin/amwcc-run")
    assert rendered == "atp ALL=(amwcc) NOPASSWD: /usr/local/bin/amwcc-run"
    assert 'visudo -cf "$SUDOERS.new"' in text and 'WITH_SUDO" = "1"' in text      # validated, and only on request


def test_setup_is_root_only_and_checks_isolation():
    text = (CC / "setup.sh").read_text()
    assert '[ "$(id -u)" = "0" ] || die' in text
    for p in ('"$ATP_DIR/.env"', "/home/$ATP_USER/.ssh", "docker.sock", "sudo -n true"):
        assert p in text, p
    assert "curl -fsSL https://claude.ai/install.sh | bash -s stable" in text
    assert "passwd -l" in text


def test_compose_mounts_the_jobs_root_at_the_same_path_and_joins_the_group():
    services = yaml.safe_load((ROOT / "docker-compose.hostinger.yml").read_text().replace("!override", "").replace("!reset", ""))["services"]
    assert "/var/lib/amwcc/jobs:/var/lib/amwcc/jobs" in services["worker"]["volumes"]
    assert services["worker"]["group_add"] == ["${AMWJOBS_GID:-3790}"]
    assert 'AMWJOBS_GID="${AMWJOBS_GID:-3790}"' in (CC / "setup.sh").read_text()


def test_claude_code_settings_allow_only_the_job_tools_and_deny_the_web():
    s = json.loads((CC / "claude-settings.json").read_text())["permissions"]
    assert s["allow"] == ["Read", "Write", "Bash(python3 *)"]
    for d in ("WebFetch", "WebSearch", "Bash(curl *)", "Bash(wget *)", "Bash(git *)"):
        assert d in s["deny"], d
    assert s["defaultMode"] == "dontAsk" and s["denyInsteadOfPrompting"] is True
    assert s["blockReadsOutsideWorkingDirectories"] is True and s["blockWritesOutsideWorkingDirectories"] is True
    assert s["disableBypassPermissionsMode"] == "disable"


def test_the_service_runs_as_amwcc_without_root_and_cannot_see_atp():
    unit = (CC / "amwcc-bridge.service").read_text()
    assert "\nUser=amwcc\n" in unit and "NoNewPrivileges=yes" in unit and "-/opt/atp" in unit


def test_deploy_only_reports_and_is_silent_without_amwcc():
    text = (ROOT / "deploy" / "atp.sh").read_text()
    body = text.split("amwcc_report() {", 1)[1].split("\n}\n", 1)[0]
    assert "id amwcc >/dev/null 2>&1 || return 0" in body
    assert not re.search(r"\b(sudo|useradd|chown|chmod|install|cp|rm)\b", body)
    deploy = text.split("cmd_deploy() {", 1)[1].split("\n}\n", 1)[0]
    assert "  vision_live_install\n  amwcc_report\n" in deploy


SECRETISH = re.compile(r"sk-ant-|sk-[A-Za-z0-9]{20,}|BEGIN [A-Z ]*PRIVATE KEY|ghp_[A-Za-z0-9]{20,}|xox[bp]-|"
                       r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b|(API_KEY|TOKEN|PASSWORD|SECRET)\s*=\s*['\"]?[A-Za-z0-9/+]{8,}")


@pytest.mark.parametrize("path", sorted(p for p in CC.iterdir() if p.is_file()) + [ROOT / "docs/deploy/AMW_CC_RUNBOOK.md"],
                         ids=lambda p: p.name)
def test_no_secret_looking_strings(path):
    hits = [m.group(0) for m in SECRETISH.finditer(path.read_text())]
    assert not hits, hits


def test_owner_1_jan_the_heartbeat_stays_fresh_while_a_long_job_runs(tmp_path):
    """The 08:00 read ran 343 s; its review call then found the heartbeat 343 s old ("bridge not running"). The heartbeat
    now beats in its own thread, independent of the job loop."""
    import threading
    import time as _t
    stop = threading.Event()
    th = threading.Thread(target=B.beat_forever, args=(tmp_path, stop, 0.05), daemon=True)
    th.start()
    _t.sleep(0.02)
    first = (tmp_path / B.HEARTBEAT).stat().st_mtime_ns
    _t.sleep(0.2)                                   # the main loop would be busy in a job here
    assert (tmp_path / B.HEARTBEAT).stat().st_mtime_ns > first
    stop.set()
    th.join(1)
    assert not th.is_alive()
    src = (CC / "amwcc-bridge.py").read_text()
    assert "target=beat_forever" in src and "last_beat" not in src
