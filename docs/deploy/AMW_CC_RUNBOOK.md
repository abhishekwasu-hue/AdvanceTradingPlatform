# AMW-CC runbook: AMW A1 reads by Claude Code on the owner's Claude plan

Owner order 15 (AMW-CC). Files: `deploy/amwcc/` (setup script, wrapper, bridge service, Claude Code settings, tool-list
reader). ATP side: the owner setting `vision_backend` (AMW A1 runner settings). This page has no secrets, and none are
ever needed: the owner signs in to Claude himself, on his own screen. Nobody else sees his password or login code.

## 1. What it is

- Today an AMW A1 read (FULL / CHECK / REVISE / BREAK) calls the Anthropic API with the owner's API key (BYOK, billed per call).
- With `vision_backend = claude_code` the same read is done by **Claude Code** (`claude -p`, headless). It runs on the VPS
  as a separate Unix user `amwcc`, which is signed in **with the owner's Claude plan** (Pro / Max). The reads count
  against his plan's limits (shared with his own claude.ai and Claude Code use: a 5-hour window and a weekly cap). They
  do not appear in API billing.
- Why a separate user: `amwcc` cannot read ATP's `.env`, broker tokens, the database or the Docker socket. If an
  `ANTHROPIC_API_KEY` reaches Claude Code, it bills the API instead of the plan, and in `-p` mode it uses the key with
  no question (code.claude.com/docs/en/authentication, "Authentication precedence"; support.claude.com article
  11145838). So every run starts from an empty environment that has only PATH, HOME, LANG and TZ (`amwcc-run`, `env -i`).
- Only the owner's organisation can use it (the plan login is for his own use, research R-19). Other organisations never
  see the setting, and the backend refuses it for them.
- When it fails (plan limit, signed out, time limit, crash, bad `plan.json` after one retry), the read becomes the engine
  read and Telegram says why. It **never** falls back to the API key. Only the owner's setting switches to `api`.

How a read flows: the ATP worker (Docker) writes a job folder `/var/lib/amwcc/jobs/<read_id>/` with the bars, chain,
plan, settings, `task.md` and a small `run.request.json` (prompt, model, turns, time limit only). The host service
`amwcc-bridge` (user amwcc, no root) builds the `claude` command itself from a fixed tool list, runs it through
`/usr/local/bin/amwcc-run` inside that folder, and writes `run.result.json`. The worker reads `plan.json` with the
existing parser. From there the path is unchanged: snap, draw, Telegram card, Approve.

## 2. Setup: ONE block (as root, after the deploy that brings `deploy/amwcc` and the atp-private tag with the backend)

First, in `/opt/atp/.env`, set `ATP_PRIVATE_REF` to the atp-private tag named in the release note (it carries the
`claude_code` backend and the skill). Then paste, as root:

```
nohup sh -c 'su - atp -c "/opt/atp/deploy/atp.sh deploy" && bash /opt/atp/deploy/amwcc/setup.sh && su - atp -c "/opt/atp/deploy/atp.sh deploy && /opt/atp/deploy/atp.sh health"' > /tmp/amwcc-setup.log 2>&1 &
```

Then ONE check (when it has finished):

```
grep -nE "AMW-CC|AMW A1 skill|deployed |engine source at|FAILED|FAIL |refus" /tmp/amwcc-setup.log | tail -n 20; tail -n 8 /tmp/amwcc-setup.log
```

The first deploy brings the files. `setup.sh` makes the user, the group and the folders. The second deploy restarts the
worker, which now belongs to the group `amwjobs` (that lets it write the job folders). The second deploy is harmless
when nothing changed. Look for `AMW-CC SETUP OK`. A `FAIL` line names the exact fix. Rerun the block after fixing it:
every step can run again safely.

What `setup.sh` does, in order:
1. Installs `curl`, `python3-venv` and `sudo` if missing (apt).
2. Creates the group `amwjobs` with a fixed gid 3790, plus the user `amwcc` (bash shell, password locked, no sudo, not in
   the `docker` or `atp` group). Puts `amwcc` and `atp` in `amwjobs`.
   If gid 3790 is taken: `AMWJOBS_GID=<free gid>` in `/opt/atp/.env` and run `AMWJOBS_GID=<free gid> bash .../setup.sh`.
3. Makes `/var/lib/amwcc/jobs` owned by `amwcc:amwjobs`, mode 2770 (setgid). It fixes the folder if Docker created it first.
4. **Isolation check** (printed): `amwcc` cannot read `/opt/atp/.env`, `/opt/atp/.state`, `/home/atp/.ssh` or `/root`,
   cannot use the Docker socket and has no sudo. A `FAIL` here stops the setup: fix it before the owner signs in.
5. Installs Claude Code **as amwcc** with the documented native installer, on the stable channel:
   `curl -fsSL https://claude.ai/install.sh | bash -s stable` (code.claude.com/docs/en/setup). It installs to
   `/home/amwcc/.local/bin/claude` and updates itself in the background.
6. Copies the **pinned AMW A1 skill** from the server's atp-private checkout
   (`/opt/atp/private/plugins/amw-a1-chart-analysis/skills/amw-a1-chart-analysis`) to
   `/home/amwcc/.claude/skills/amw-a1-chart-analysis`. The copy is root-owned, so Claude cannot change its own skill.
   `plugin.json` goes next to it (every read's footer shows the version), and the version is recorded in
   `/var/lib/amwcc/skill_version`.
7. Creates a root-owned Python venv `/opt/amwcc/venv` with the skill's `requirements.txt`. The wrapper puts it first on
   PATH, so `python3` in a read is this venv.
8. Writes `/home/amwcc/.claude/settings.json` (root-owned, from `deploy/amwcc/claude-settings.json`):
   - mode `dontAsk` with `denyInsteadOfPrompting`; bypass mode is disabled;
   - reads and writes are allowed only inside the working directory (the job folder) and the skill folder
     (`blockReadsOutsideWorkingDirectories`, `blockWritesOutsideWorkingDirectories`, `additionalDirectories`);
   - allowed: `Read`, `Write`, `Bash(python3 *)`;
   - denied: `WebFetch`, `WebSearch`, `curl` / `wget` / `git` / `ssh` / `scp` / `nc` / `pip` / `npm` / `sudo`, the
     credentials file, `/opt/atp`, editing `~/.claude`.

   Syntax per code.claude.com/docs/en/permissions and /settings. Each run also passes `--allowedTools` /
   `--disallowedTools` with the backend's lists.
9. Writes `/etc/amwcc/tools.json` (root-owned). It holds the backend's `ALLOWED_TOOLS` / `DISALLOWED_TOOLS`, read (parsed,
   never run) from `atp_private/amw_vision/claude_code.py` of the deployed tag. The bridge builds every command from this
   file. A request from the worker cannot add tools.
10. Installs `/usr/local/bin/amwcc-run` (root, 0755) and the service `amwcc-bridge`. The service runs as amwcc, with
    `/opt/atp`, `/home/atp`, `/root` and the Docker socket made inaccessible, and a 2 GB memory limit. It is enabled
    and started.
11. Only with `--with-sudo` (not needed on this server, where ATP runs in Docker): `/etc/sudoers.d/amwcc` with exactly
    `atp ALL=(amwcc) NOPASSWD: /usr/local/bin/amwcc-run`, checked with `visudo -cf` before it is installed.

On every later deploy, `atp.sh` only reports (it cannot change anything of amwcc): whether the bridge runs, whether the
jobs folder is set up, and whether the skill copy matches the private checkout. After a new skill version it prints
`as root: bash /opt/atp/deploy/amwcc/setup.sh`. When amwcc does not exist, the step stays silent.

## 3. The owner's one-time login (only the owner; about 2 minutes)

Do this on the VPS terminal, as root, after `AMW-CC SETUP OK`. Keep your phone or PC browser at hand.

```
su - amwcc
claude
```

1. Claude Code starts. Type `/login` and press Enter, then choose your **Claude account** (the Pro / Max subscription).
   Do NOT choose the Anthropic Console (API billing) option.
2. The server has no browser, so Claude Code prints a **login link**. Open it in the browser on your phone or PC and sign
   in with your Claude plan account.
3. The browser shows a **code**. Paste it into the terminal at `Paste code here if prompted` and press Enter.
   The terminal shows `Login successful`.
4. Type `/status`. The login method must be your Claude account (not an API key). Type `/exit`, then `exit` to get back
   to root.

Alternative with the same result: run `claude auth login` instead of `claude` + `/login`.

Never share the password, the link or the code with anyone, including a Claude session. Never paste them into chat.
The login is stored only in `/home/amwcc/.claude/.credentials.json` (mode 0600, readable only by amwcc).

We do not use `claude setup-token` here. It prints a one-year token that must be passed as the variable
`CLAUDE_CODE_OAUTH_TOKEN`. That token would have to sit in a file or a variable, and the wrapper deliberately drops every
variable except PATH / HOME / LANG / TZ. The interactive login keeps the credential inside amwcc's home, managed by
Claude Code (code.claude.com/docs/en/authentication, "Generate a long-lived token" and "Credential management").

Then check, as root:

```
bash /opt/atp/deploy/amwcc/setup.sh --check
```

It must print `authMethod claude.ai`, a test run with `is_error=False`, the bridge running, and `AMW-CC CHECK OK`.
`claude auth status` exits 1 when not signed in (code.claude.com/docs/en/cli-reference).

A plan login does not last forever, and using Claude Code does not extend it. `su - amwcc -c "claude auth status --text"`
shows a `Sign-in ends:` line. Sign in again (steps 1-4) before the earlier date. If it expires, reads fall back to the
engine read with the Telegram line "Claude Code needs a new login on the VPS".

## 4. Switch the backend (owner, in ATP)

Settings -> AMW A1 runner -> **Analysis engine**: `Claude Code (my Claude plan)` / `API key` / `Engine only`.
Until the proof (order section 7) is accepted, the stored value stays as it is today. The owner sets the default after
the report.

## 5. Usage check (owner, after the first reads)

- claude.ai -> Settings -> **Usage**: the plan usage moves after the reads.
- platform.claude.com (Console) -> **Usage / Billing**: **no** new API cost for those reads. A Claude Code issue reports
  `claude -p` billed as API on an account that also has a Console org (research R-19). That is why this check is
  required, and why a screenshot of both goes in the report.
- The `total_cost_usd` field in Claude Code's JSON is Claude Code's own estimate. It is not your bill, and ATP does not
  show it as a cost. Telegram's day line for this backend is "Claude plan: n reads, m min".

## 6. Drills (proof, PAPER; queued by the proof script, `backend/scripts/amw_cc_proof.py`)

| drill | what happens | expected |
|---|---|---|
| `signout` | the run gets an empty HOME, so no login is found | engine read + "Claude Code needs a new login on the VPS" |
| `timeout` | the bridge caps the time limit at 5 s | engine read + the time-limit reason |
| `corrupt` | `plan.json` is overwritten with invalid JSON after each call | one retry, then engine read + "plan.json invalid after one retry" |

A real sign-out drill (optional): `su - amwcc -c "claude auth logout"`, queue one read, then sign in again (section 3).

## 7. Logs and files

| what | where |
|---|---|
| bridge (one line per run: job, exit, seconds, timed out, model, turns; never the prompt) | `journalctl -u amwcc-bridge -n 100` |
| one read: inputs, `task.md`, `plan.json`, charts, `run.result.json`, `meta.json` | `/var/lib/amwcc/jobs/<read_id>/` (kept `cc_keep_days`, default 14, then deleted by ATP) |
| Claude Code's own transcripts | `/home/amwcc/.claude/` (cleaned after 14 days, `cleanupPeriodDays`) |
| skill version in use | `/var/lib/amwcc/skill_version` |
| tool lists the bridge uses | `/etc/amwcc/tools.json` |
| bridge heartbeat (every 10 s) | `/var/lib/amwcc/jobs/.bridge.json` |

## 8. Sign out / remove

- Sign out only: `su - amwcc -c "claude auth logout"` (the same as `/logout` inside `claude`). Reads then become engine reads.
- Stop the bridge: `systemctl disable --now amwcc-bridge`.
- Remove everything (as root):
  `systemctl disable --now amwcc-bridge; rm -f /etc/systemd/system/amwcc-bridge.service /usr/local/bin/amwcc-run /etc/sudoers.d/amwcc; rm -rf /usr/local/lib/amwcc /etc/amwcc /opt/amwcc /var/lib/amwcc; userdel -r amwcc; groupdel amwjobs; systemctl daemon-reload`
  Then set the backend to `API key` or `Engine only` in ATP.

## 9. What this setup does NOT do (honest limits)

- **No firewall or network change.** Claude Code needs the internet (Anthropic's servers), so `amwcc` keeps outbound
  network access. WebFetch / WebSearch and `curl` / `wget` / `nc` etc. are denied by Claude Code's permission rules, but
  the docs say Bash rules are not a security boundary (`/usr/bin/curl` or `python3 -c "import urllib..."` are not
  stopped). `python3` scripts can reach the network; nothing at OS level blocks that. Claude Code's Bash sandbox
  (bubblewrap) could limit it, but it is off here: the docs say it is not a security boundary either, and it needs extra
  packages and an AppArmor profile on Ubuntu.
- **Same-user reach.** Commands run as `amwcc`, so a `python3` command can read anything amwcc can read, including its
  own login file. The Read-tool deny and the folder limits stop Claude's file tools, not a script. What protects ATP is
  the user boundary: amwcc cannot read ATP's secrets, the database or Docker (checked in step 4).
- The job inputs are ATP's own data (bars, chain, plan, settings). Nothing from the internet goes into a read.
- It does not change ATP's API-key path: `api` stays as it is today, used only when the owner selects it.
- It does not run anything automatically on the owner's account beyond the reads ATP queues (same queue and caps as today).
