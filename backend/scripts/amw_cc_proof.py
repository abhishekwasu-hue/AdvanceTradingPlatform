#!/usr/bin/env python
"""AMW-CC (owner order 15, section 7): the proof runner for AMW A1 reads made by Claude Code on the VPS (the owner's
Claude plan) instead of the API key. The owner runs it in the ATP worker container (it has the Claude job folders):

    docker exec -i atp-worker-1 python scripts/amw_cc_proof.py check
    docker exec -i atp-worker-1 python scripts/amw_cc_proof.py reads --correction "<his correction text>"
    docker exec -i atp-worker-1 python scripts/amw_cc_proof.py drill --kind signout|timeout|corrupt [--mode FULL|CHECK]
    docker exec -i atp-worker-1 python scripts/amw_cc_proof.py usage

* check  - the host bridge is up: its heartbeat age, then one tiny "Reply with OK" run through the same JobClient path.
* reads  - FULL, then CHECK (a watcher-like event), REVISE (his correction text), BREAK (a FULL with a break event), each
           queued on the existing read queue with job["backend"] = "claude_code", one at a time (each waits for the
           worker to finish it). The worker sends every card to his Telegram as always.
* drill  - one read with job["drill"] (signout / timeout / corrupt): expected = the engine read + the Telegram reason.
* usage  - today's claude_code reads and minutes (from the job folders' meta.json).
Every subcommand ends with one summary block to paste back.

PAPER only: it refuses to run while the vision bot's own mode is LIVE (owner 30 Dec: the account LIVE switch is not
touched and does not stop the proof - the vision bot's orders follow its own mode, never that switch, auto.py); it never changes either, nor any other setting (caps included: a capped mode is reported, not run).
Nothing here places, blocks or changes an order. Exit codes: 0 done, 1 a step failed, 2 not configured / refused.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

BACKEND = "claude_code"
HEARTBEAT = ".bridge.json"              # contract change 2: <jobs_root>/.bridge.json {"pid", "ts"}, stale after 60 s
HEARTBEAT_STALE_S = 60
DEFAULT_JOBS_ROOT = "/var/lib/amwcc/jobs"
POLL_S = 5.0
CHECK_EVENT = "a"                       # the watcher's "price entered the plan area" event (watcher.py)
PENDING = ("queued", "running")
MODES = ("FULL", "CHECK", "REVISE", "BREAK")


class Refused(Exception):
    pass


def _p(text: str = "") -> None:
    print(text, flush=True)


# ------------------------------------------------------------------ context
async def _context(s: Any) -> dict:
    """The owner, his settings and the private package; refuses when the vision bot's own mode is LIVE or the private Claude
    backend is missing. The account LIVE switch is only reported (owner 30 Dec, option A)."""
    from app.amw_a1.chart import stored_settings
    from app.amw_vision import auto as A
    from app.amw_vision import live as L
    from app.amw_vision import live_store as S
    from app.platform import live_switch
    who = await L.owner(s)
    if who is None:
        raise Refused("the owner account / the amw_vision flag is not on for the owner's organisation")
    tid, user = who
    account_live = bool(await live_switch.live_allowed(s, tid))      # reported only; never changed
    raw = await stored_settings(s, tid) or {}
    auto_mode = A.parse_auto(raw).mode
    if auto_mode == A.LIVE:
        raise Refused("the vision bot's own mode is LIVE - this proof runs in PAPER only (no change made)")
    P = L.private()
    if P is None or getattr(P, "cc", None) is None:
        raise Refused("the private package with the Claude Code backend is not installed in this container")
    return {"tid": tid, "user": user, "raw": raw, "ls": S.parse_live(raw), "P": P, "auto_mode": auto_mode,
            "account_live": account_live}


def _cc_settings(ls: Any) -> Any:
    from app.amw_vision import cc_backend
    return cc_backend.settings_of(ls)


def _jobs_root(ls: Any) -> Path:
    try:
        return Path(_cc_settings(ls).jobs_root)
    except Exception:  # noqa: BLE001 - an older build: the contract's default
        return Path(DEFAULT_JOBS_ROOT)


def heartbeat_age(root: Path) -> float | None:
    """Seconds since the bridge's last heartbeat, or None when there is none / it cannot be read."""
    try:
        ts = float(json.loads((root / HEARTBEAT).read_text(encoding="utf-8"))["ts"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return max(0.0, time.time() - ts)


def job_folder(root: Path, key: str) -> Path | None:
    """The job folder of queue row `key` (read_id = the key; the folder name carries its stamp)."""
    stamp = key.split(":", 1)[-1]
    try:
        got = sorted((p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".") and stamp in p.name),
                     key=lambda p: p.stat().st_mtime)
    except OSError:
        return None
    return got[-1] if got else None


def _json(path: Path | None) -> Any:
    if path is None:
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def read_info(root: Path, key: str, job: dict) -> dict:
    """What the read recorded: the job row's own `cc` record (cc_backend.record) or the job folder's meta.json; the
    answer's status / decision from its plan.json."""
    folder = job_folder(root, key)
    meta = job.get("cc") if isinstance(job.get("cc"), dict) else _json(folder / "meta.json" if folder else None)
    meta = meta if isinstance(meta, dict) else {}
    ans = _json(folder / "plan.json" if folder else None)
    ans = ans if isinstance(ans, dict) else {}
    fail = meta.get("failure") if isinstance(meta.get("failure"), dict) else None
    return {"folder": str(meta.get("job_dir") or folder or "-"), "seconds": float(meta.get("seconds") or 0.0),
            "turns": meta.get("turns"), "runs": len(meta.get("runs") or []), "skill": meta.get("skill_version") or "-",
            "failure": f"{fail.get('kind')}: {fail.get('reason')}" if fail else None,
            "answer_status": ans.get("status"), "decision": (ans.get("decision") or {}).get("action")
            if isinstance(ans.get("decision"), dict) else None}


# ------------------------------------------------------------------ queue
def _today(now: datetime) -> Any:
    from app.amw_vision import watcher as W
    return W.ist(now).date()


async def _capped(s: Any, ls: Any, mode: str, brk: bool, now: datetime) -> str | None:
    from app.amw_vision import live_store as S
    day = await S.day(s, _today(now))
    if brk and S.break_capped(ls, day["used"]):
        return f"the day's break-read cap is reached ({ls.break_cap}) - his caps setting decides; not run"
    if not brk and S.capped(ls, day["used"], mode):
        return f"the day's {mode} cap is reached ({ls.caps.get(mode, 0)}) - his caps setting decides; not run"
    return None


async def queue(factory: Any, mode: str, *, trigger: str, event: str | None = None, correction_key: str | None = None,
                brk: dict | None = None, drill: str | None = None) -> str | None:
    """One read on the existing queue (S.enqueue) with job["backend"] = claude_code (and job["drill"]); the extra fields
    are written in the same transaction, so the worker never claims the row without them."""
    from app.amw_vision import live_store as S
    now = datetime.now(UTC)
    async with factory() as s:
        plan = await S.current_plan(s)
        key = await S.enqueue(s, mode, trigger=trigger, event=event, plan_id=(plan or {}).get("id"), now=now,
                              correction_key=correction_key, brk=brk)
        if key is None:
            await s.rollback()
            return None
        extra = {"backend": BACKEND, "proof": True, **({"drill": drill} if drill else {})}
        await S.cas(s, key, lambda o: {**o, **extra} if isinstance(o, dict) else None)
        await s.commit()
    return key


async def wait(factory: Any, key: str, limit_s: float) -> dict:
    from app.amw_vision import live_store as S
    t0 = time.monotonic()
    while True:
        async with factory() as s:
            job = await S.get(s, key) or {}
        if job.get("status") not in PENDING:
            return {**job, "waited_s": time.monotonic() - t0}
        if time.monotonic() - t0 > limit_s:
            return {**job, "status": f"still {job.get('status')} after {limit_s / 60:.0f} min", "waited_s": limit_s}
        await asyncio.sleep(POLL_S)


def break_event(plan: dict) -> dict:
    """A break event of the shape live._break_read queues (the plan invalidation), marked as the owner's proof."""
    lv = (plan.get("levels") or {}).get("invalidation")
    level = lv.get("price") if isinstance(lv, dict) else lv
    close = plan.get("ref_close")
    return {"event": "b", "kind": "invalidation", "level": level, "close": close, "what": "plan invalidation", "item": "b",
            "text": f"Owner proof BREAK read: the plan invalidation {level} as the break line (last close {close})."}


async def _one(factory: Any, ctx: dict, name: str, args: Any, *, drill: str | None = None) -> dict:
    from app.amw_vision import fallback as FB
    from app.amw_vision import live_store as S
    mode = "FULL" if name == "BREAK" else name
    async with factory() as s:
        plan = await S.current_plan(s)
        why = await _capped(s, ctx["ls"], mode, name == "BREAK", datetime.now(UTC))
        if why is None and mode in ("CHECK", "REVISE") and plan is None:
            why = "no plan yet - run the FULL read first"
        corr = None
        if why is None and name == "REVISE":
            corr = await S.save_correction(s, plan_id=(plan or {}).get("id"), text=args.correction, image=None, media_type=None,
                                           now=datetime.now(UTC))
            await s.commit()
    if why:
        return {"read": name, "status": "not run", "note": why}
    tag = f"owner proof {name}" + (f" drill {drill}" if drill else "")
    brk = break_event(plan) if name == "BREAK" and plan else None
    key = await queue(factory, mode, trigger=tag, event=CHECK_EVENT if mode == "CHECK" else ("b" if brk else None),
                      correction_key=corr, brk=brk, drill=drill)
    if key is None:
        return {"read": name, "status": "not queued", "note": f"a {mode} read is already queued - wait for it, then run again"}
    _p(f"... {name}{' drill ' + drill if drill else ''} queued ({key}); waiting for the worker")
    job = await wait(factory, key, args.wait_min * 60)
    info = read_info(_jobs_root(ctx["ls"]), key, job)
    async with factory() as s:
        cur = await S.current_plan(s)
        outage = await FB.state(s)
    return {"read": name, "key": key, "status": job.get("status"), "note": job.get("note"), "waited_s": job.get("waited_s"),
            **info, "plan": f"{(cur or {}).get('status')} source {(cur or {}).get('source') or 'vision'}" if cur else "-",
            "outage": f"{outage.get('kind')}: {outage.get('reason')}" if isinstance(outage, dict) else None}


def _line(r: dict) -> str:
    if "key" not in r:
        return f"{r['read']:<7} {r['status']}: {r['note']}"
    return (f"{r['read']:<7} {r['status']} | {r['seconds'] / 60:.1f} min, turns {r['turns']}, runs {r['runs']} | "
            f"skill {r['skill']} | answer {r['answer_status'] or '-'}{' ' + r['decision'] if r['decision'] else ''} | "
            f"plan {r['plan']} | folder {r['folder']}"
            + (f" | failure {r['failure']}" if r["failure"] else "") + (f" | outage {r['outage']}" if r["outage"] else "")
            + (f" | note {r['note']}" if r.get("note") else ""))


def _summary(title: str, lines: list[str]) -> None:
    _p()
    _p(f"===== AMW-CC PROOF {title} - paste this back =====")
    for ln in lines:
        _p(ln)
    _p("===== end =====")


# ------------------------------------------------------------------ subcommands
async def cmd_reads(factory: Any, ctx: dict, args: Any) -> int:
    from app.amw_vision import fallback as FB
    order = [m.strip().upper() for m in (args.only or ",".join(MODES)).split(",") if m.strip()]
    bad = [m for m in order if m not in MODES]
    if bad:
        raise Refused(f"unknown read {bad[0]} (FULL, CHECK, REVISE, BREAK)")
    if "REVISE" in order and not (args.correction or "").strip():
        raise Refused('REVISE needs his correction text: --correction "..."')
    async with factory() as s:
        outage = await FB.state(s)
    if outage is not None:
        _p(f"note: the engine read stands in now ({outage.get('kind')}); a CHECK runs as the engine check until a FULL "
           "read works again - the FULL read comes first")
    got = []
    for name in order:
        r = await _one(factory, ctx, name, args)
        _p(_line(r))
        got.append(r)
    _summary("reads", [f"backend {BACKEND} · vision mode {ctx['auto_mode']} (orders) · account LIVE {'on' if ctx['account_live'] else 'off'} (not used by the vision bot)"] + [_line(r) for r in got])
    return 0 if all(r.get("status") == "done" for r in got) else 1


EXPECTED = {"signout": "engine read + 'Claude Code needs a new login on the VPS'",
            "timeout": "engine read + the time limit reason",
            "corrupt": "one retry, then engine read + 'plan.json invalid after one retry - engine read'"}


async def cmd_drill(factory: Any, ctx: dict, args: Any) -> int:
    r = await _one(factory, ctx, args.mode, args, drill=args.kind)
    _p(_line(r))
    ok = "key" in r and bool(r.get("failure")) and "engine" in str(r.get("plan"))
    _summary(f"drill {args.kind}", [f"expected: {EXPECTED[args.kind]}", _line(r),
                                    "result: " + ("engine read stood in" if ok else "check the Telegram message")])
    return 0 if ok else 1


async def cmd_usage(factory: Any, ctx: dict, args: Any) -> int:
    from app.amw_vision import live_store as S
    from app.amw_vision import watcher as W
    root = _jobs_root(ctx["ls"])
    today = _today(datetime.now(UTC))
    n, secs, turns, fails = 0, 0.0, 0, 0
    try:
        folders = [p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")]
    except OSError as exc:
        raise Refused(f"the job folders cannot be read ({exc.__class__.__name__}: {root})") from exc
    for p in folders:
        meta = _json(p / "meta.json")
        if not isinstance(meta, dict) or W.ist(datetime.fromtimestamp((p / "meta.json").stat().st_mtime, UTC)).date() != today:
            continue
        n += 1
        secs += float(meta.get("seconds") or 0.0)
        turns += int(meta.get("turns") or 0)
        fails += 1 if meta.get("failure") else 0
    async with factory() as s:
        day = await S.day(s, today)
    lines = [f"Claude plan today: {n} reads, {secs / 60:.1f} min, {turns} turns, {fails} failed (job folders {root})",
             f"read counter today: {day.get('reads')} reads · {S.caps_line(day['used'], S.shown_caps(ctx['ls']))}",
             "check: the same reads show in the Claude plan usage (claude.ai Settings > Usage), not in API billing"]
    _summary("usage", lines)
    return 0


async def cmd_check(factory: Any, ctx: dict, args: Any) -> int:
    cc = ctx["P"].cc
    s = _cc_settings(ctx["ls"])
    root = Path(s.jobs_root)
    age = heartbeat_age(root)
    hb = f"bridge heartbeat {age:.0f} s ago" if age is not None else "no bridge heartbeat"
    hb += " (stale)" if age is None or age > HEARTBEAT_STALE_S else " (fresh)"
    _p(hb)
    job = root / f"check-{datetime.now(UTC).strftime('%Y%m%dT%H%M%S')}"
    job.mkdir(mode=0o2770)
    os.chmod(job, 0o2770)     # mkdir's mode is cut by the umask: the bridge (group amwjobs) must be able to write its claim
    req = {"model": s.model, "max_tokens": 1024,
           "system": [{"type": "text", "text": "Connection check of the AMW A1 reader on the VPS."}],
           "messages": [{"role": "user", "content": [{"type": "text", "text":
                         'Reply with OK: write {"ok": true} to plan.json and nothing else.'}]}]}
    client = cc.JobClient(job, s)
    t0 = time.monotonic()
    try:
        with client.beta.messages.stream(**req) as st:
            msg = st.get_final_message()
        text = "".join(getattr(b, "text", "") for b in msg.content)
        run = (client.runs or [{}])[-1]
        res = f"OK - answer {text.strip()[:80]!r}, {time.monotonic() - t0:.0f} s, turns {run.get('turns')}, " \
              f"subtype {run.get('subtype')}"
        rc = 0
    except cc.ClaudeCodeError as exc:
        res = f"FAILED - {type(exc).__name__}: {exc.reason}" + (f" (reset {exc.reset_at})" if exc.reset_at else "")
        rc = 1
    skill = cc.skill_version(s)
    _summary("check", [hb, f"run: {res}", f"skill {skill or 'not found'} · model {s.model} · via {s.via} · folder {job}"])
    return rc


DEFAULT_CORRECTION = "Recheck the wave count on the lower timeframe and confirm the area before keeping the plan"


async def _status(factory: Any, ctx: dict) -> dict:
    """Today's read counts against his caps, whether a plan exists and the engine-read state (read only)."""
    from app.amw_vision import fallback as FB
    from app.amw_vision import live_store as S
    now = datetime.now(UTC)
    async with factory() as s:
        day = await S.day(s, _today(now))
        plan = await S.current_plan(s)
        outage = await FB.state(s)
        full_left = await _capped(s, ctx["ls"], "FULL", False, now) is None
        break_left = await _capped(s, ctx["ls"], "FULL", True, now) is None
    return {"used": dict(day.get("used") or {}), "plan": plan is not None, "outage": outage,
            "full_left": full_left, "break_left": break_left}


async def cmd_all(factory: Any, ctx: dict, args: Any) -> int:
    """Owner 30 Dec: the whole proof in ONE command. Order chosen so every part runs on his live caps:
    check -> FULL (only if today's FULL is still free) -> CHECK -> REVISE (real Claude reads, before any drill) ->
    the three drills (as FULL reads, or as break reads when the FULL cap is used) -> BREAK (a Claude FULL read that also
    ends the drills' engine-read state) -> usage. What cannot run is reported with its reason; no setting is changed."""
    if await cmd_check(factory, ctx, args) != 0:
        _p("amw-cc proof: the check failed - nothing else was run")
        return 1
    st = await _status(factory, ctx)
    _p(f"today: used {st['used']} · caps {ctx['ls'].caps} · break cap {ctx['ls'].break_cap} · plan "
       f"{'yes' if st['plan'] else 'none'} · engine stands in: {'yes' if st['outage'] else 'no'} · vision mode "
       f"{ctx['auto_mode']} · account LIVE {'on' if ctx['account_live'] else 'off'} (not used by the vision bot)")
    args.correction = (getattr(args, "correction", None) or DEFAULT_CORRECTION).strip()
    lines: list[str] = []
    order = (["FULL"] if st["full_left"] else []) + ["CHECK", "REVISE"]
    if not st["full_left"]:
        lines.append(f"FULL    not run: the day's FULL cap is reached ({ctx['ls'].caps.get('FULL', 0)}); the BREAK read below is the FULL read")
    for name in order:
        r = await _one(factory, ctx, name, args)
        _p(_line(r))
        lines.append(_line(r))
    st = await _status(factory, ctx)
    drill_as = "FULL" if st["full_left"] else "BREAK"
    for kind in ("signout", "timeout", "corrupt"):
        r = await _one(factory, ctx, drill_as, args, drill=kind)
        ok = "key" in r and bool(r.get("failure")) and "engine" in str(r.get("plan"))
        ln = f"drill {kind} ({drill_as}): " + ("engine read stood in" if ok else "check Telegram") + " | " + _line(r)
        _p(ln)
        lines.append(ln)
    r = await _one(factory, ctx, "BREAK", args)
    _p(_line(r))
    lines.append(_line(r))
    _summary("all", [f"backend {BACKEND} · vision mode {ctx['auto_mode']} (orders) · account LIVE "
                     f"{'on' if ctx['account_live'] else 'off'} (not used by the vision bot) · REVISE text: {args.correction}"]
             + lines)
    return await cmd_usage(factory, ctx, args)


# ------------------------------------------------------------------ main
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="AMW-CC proof (order 15 section 7): Claude Code reads in PAPER.")
    ap.add_argument("--wait-min", type=float, default=60.0, help="how long to wait for one read (minutes)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="the host bridge is up: heartbeat + one tiny run")
    r = sub.add_parser("reads", help="FULL, CHECK, REVISE, BREAK through the queue with backend claude_code")
    r.add_argument("--correction", help="his correction text for the REVISE read")
    r.add_argument("--only", help="a subset, e.g. FULL or CHECK,REVISE")
    d = sub.add_parser("drill", help="one failure drill")
    d.add_argument("--kind", required=True, choices=("signout", "timeout", "corrupt"))
    d.add_argument("--mode", default="FULL", choices=("FULL", "CHECK"))
    sub.add_parser("usage", help="today's claude_code reads and minutes")
    a = sub.add_parser("all", help="the whole proof in one command (check, reads, drills, BREAK, usage)")
    a.add_argument("--correction", help="his correction text for the REVISE read (a plain default if not given)")
    return ap


async def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    from app.db.session import _session_factory
    try:
        async with _session_factory() as s:
            ctx = await _context(s)
        fn = {"check": cmd_check, "reads": cmd_reads, "drill": cmd_drill, "usage": cmd_usage, "all": cmd_all}[args.cmd]
        return await fn(_session_factory, ctx, args)
    except Refused as exc:
        _p(f"amw-cc proof: refused - {exc}")
        return 2


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except KeyboardInterrupt:
        sys.exit(1)
    except Exception as exc:  # noqa: BLE001 - one line for the owner; details in the container log
        print(f"amw-cc proof failed: {exc.__class__.__name__}: {str(exc)[:200]}", file=sys.stderr)
        sys.exit(1)
