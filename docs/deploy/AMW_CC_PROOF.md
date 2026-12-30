# AMW-CC proof: AMW A1 reads by Claude Code on the VPS (owner order 15, section 7)

The proof that must be accepted before the default `vision_backend` changes from `api` to `claude_code`.
The runner is `backend/scripts/amw_cc_proof.py`; it runs inside the ATP worker container (the container that has the
Claude job folders `/var/lib/amwcc/jobs` mounted). Setup and the one-time Claude login: `docs/deploy/AMW_CC_RUNBOOK.md`.

## The whole proof in ONE command (owner 30 Dec)

As root, in the background (closing the page does not stop it):

```
nohup sh -c 'W=$(docker ps --format "{{.Names}}" | grep -m1 worker); docker exec $W python scripts/amw_cc_proof.py all' > /tmp/amwcc-proof.log 2>&1 &
```

Order: check -> FULL (only if today's FULL is still free) -> CHECK -> REVISE (real Claude reads, before any drill) -> the
three drills (as FULL reads, or as break reads when the FULL cap is used) -> BREAK (a Claude FULL read that also ends the
drills' engine-read state) -> usage. What cannot run on his caps is printed as "not run" with the reason. Result, any time:

```
sed -n '/===== AMW-CC PROOF/,/===== end =====/p' /tmp/amwcc-proof.log | tail -n 70; tail -n 3 /tmp/amwcc-proof.log
```

The steps below remain for running one part on its own.

Safety of the runner:
- PAPER only: it refuses to run while the vision bot's own mode is LIVE. The account LIVE switch is only reported (owner
  30 Dec): the vision bot's orders follow its own mode, never that switch. It never changes any setting (caps included).
- Reads go through the existing queue and worker, so the Telegram cards, Approve, the plan store and the vision auto-trade
  (in its own PAPER mode) behave exactly as for any read. Only the job carries `backend = claude_code` (and a `drill`).
- Caps: a mode whose daily cap is reached is reported as "not run" (the owner's caps setting decides). A failed read (the
  drills) does not use a cap; a read that worked does. The FULL cap (default 1 a day) is used by the day's 08:00 read too.

Run order on the proof day: step 0 (check) right after the owner's Claude login, then step 3 (drills), then step 1 (reads -
its FULL read also ends the drills' engine-read state), then step 4 (usage). Long steps run in the background; each has
ONE block to start it and ONE block to read the result.

The container name below is `atp-worker-1` (compose project `atp`, service `worker`). If `docker ps` shows another name,
use that.

## Step 0 - the bridge is up (right after the owner's login)

```
su - atp -c "docker exec atp-worker-1 python scripts/amw_cc_proof.py check"
```

Expected: `bridge heartbeat N s ago (fresh)` and `run: OK - answer '{"ok": true}' ...` plus the skill version.
Send back: the block between `===== AMW-CC PROOF check` and `===== end =====`.
If it says `no bridge heartbeat (stale)`: the bridge service is not running (runbook, bridge section).
If it says `ClaudeAuthError`: the login did not finish (runbook, login section).

## Step 1 - FULL, CHECK, REVISE and BREAK reads on live NIFTY (section 7 item 1)

Replace the correction text with the owner's own correction (plain words, no quotes inside).

```
su - atp -c "nohup docker exec atp-worker-1 python scripts/amw_cc_proof.py reads --correction 'OWNER CORRECTION TEXT HERE' > /tmp/amwcc-reads.log 2>&1 &"
```

It queues FULL, waits for it, then CHECK (with the watcher's "price entered the plan area" event), REVISE (the correction
above) and BREAK (a FULL read with the plan invalidation as the break line), one at a time. Each read takes up to the
Claude time limit (setting, provisional 15 min) per call; the whole step can take an hour. Result:

```
su - atp -c "sed -n '/===== AMW-CC PROOF/,/===== end =====/p' /tmp/amwcc-reads.log; tail -n 3 /tmp/amwcc-reads.log; docker exec atp-worker-1 sh -c 'cd /var/lib/amwcc/jobs && ls -dt -- */ | head -n 4 | xargs tar czf -' > /tmp/amwcc-proof-jobs.tar.gz; ls -l /tmp/amwcc-proof-jobs.tar.gz"
```

Send back:
- the summary block (per read: status, minutes, turns, skill version, answer status / decision, plan status, job folder);
- Telegram screenshots of the four cards (FULL, CHECK, REVISE, BREAK), phone screenshots as they arrive;
- `/tmp/amwcc-proof-jobs.tar.gz` (the four job folders: inputs, task.md, plan.json, meta.json) - it holds private method
  data, so it goes to the private trade-data repository only, never to the ATP repository.

## Step 2 - side by side with the API read (section 7 item 2)

No new API credit is used by default: send the Telegram screenshot of the last API read card of the same session (the
"stored last API read"), next to the step 1 FULL card. A fresh API read on the same bars only if the owner allows the
credit (then he asks for that one command).

## Step 3 - failure drills (section 7 item 3)

```
su - atp -c "nohup sh -c 'for k in signout timeout corrupt; do docker exec atp-worker-1 python scripts/amw_cc_proof.py drill --kind \$k; done' > /tmp/amwcc-drills.log 2>&1 &"
```

- `signout` runs Claude with an empty home folder: a real "not logged in" error (the owner's login stays as it is).
- `timeout` runs with a 5 s time limit.
- `corrupt` replaces plan.json with invalid JSON after each call: one retry, then the engine read.
Expected for each: the engine read card (tagged "ENGINE READ (AI unavailable)") and the reason on Telegram -
"Claude Code needs a new login on the VPS", the time limit reason, "plan.json invalid after one retry - engine read".
Never an API read. Result:

```
su - atp -c "sed -n '/===== AMW-CC PROOF/,/===== end =====/p' /tmp/amwcc-drills.log; tail -n 3 /tmp/amwcc-drills.log"
```

Send back: the three summary blocks and the Telegram screenshots of the three engine-read messages with their reason.
The engine read stays the read of record until a Claude read works again: step 1's FULL read ends it ("AI read is back").

## Step 4 - usage is on the Claude plan, not API billing (section 7 item 4)

```
su - atp -c "docker exec atp-worker-1 python scripts/amw_cc_proof.py usage"
```

Send back: the summary block, a screenshot of the Claude plan usage (claude.ai, Settings, Usage) showing the reads, and a
screenshot of the Anthropic Console usage / billing for the same time showing no new API use.

## Step 5 - tests (section 7 item 5; run by the code session and CI, nothing for the owner)

- atp-private `tests/test_amw_cc_contract.py`: env scrub (no API key or token reaches the run, HOME forced), command
  builder (`-p`, JSON output, max turns, allowed / denied tools, no WebFetch), job folder files, parser contract (a Claude
  plan.json gives the same result as the API path through the real run.read / output.check / check_check), every failure
  row (limit, auth, timeout, crash, bad JSON after one retry), drills, the host bridge (request without argv or tool
  flags, heartbeat, claim marker), no anthropic import.
- ATP `backend/tests/test_amw_cc_owner_guard.py`: the owner-only guard (setting, job override, settings save), every
  failure -> engine read with its Telegram reason and never the API key / BYOK / anthropic client, backend `engine`.
- ATP `backend/tests/test_amw_cc_proof_script.py`: this runner's PAPER refusal, queue fields and readers.
- The existing amw_vision suites (ATP and atp-private) green.

After steps 0-4 are sent back and accepted, the owner sets `vision_backend` (AMW A1 runner settings).
