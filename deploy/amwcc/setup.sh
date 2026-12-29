#!/bin/bash
# AMW-CC (owner order 15): one-time (and re-runnable) host setup for AMW A1 reads run by Claude Code on the owner's
# Claude plan. Run AS ROOT on the VPS, after a deploy that brought this folder and the atp-private tag with the backend:
#
#   bash /opt/atp/deploy/amwcc/setup.sh              # set up / refresh (idempotent)
#   bash /opt/atp/deploy/amwcc/setup.sh --with-sudo  # also the optional sudo rule (only for an ATP run on the host)
#   bash /opt/atp/deploy/amwcc/setup.sh --check      # after the owner's login: auth method + one tiny run, nothing changed
#
# What it does (runbook docs/deploy/AMW_CC_RUNBOOK.md): user amwcc (no sudo, no password), group amwjobs (amwcc + atp; the
# worker container joins it by gid), the jobs root, an isolation check, Claude Code (native installer, as amwcc), the
# pinned AMW A1 skill from the server's atp-private checkout + its python requirements (root-owned venv), the Claude Code
# settings for amwcc, the tool lists for the bridge, the wrapper /usr/local/bin/amwcc-run and the service amwcc-bridge.
# It never asks for, reads or prints the owner's password, login code or token.
set -euo pipefail

ATP_DIR="${ATP_DIR:-/opt/atp}"
ATP_USER="${ATP_USER:-atp}"
AMWJOBS_GID="${AMWJOBS_GID:-3790}"           # must match AMWJOBS_GID in docker-compose.hostinger.yml (default 3790)
CC_USER=amwcc
CC_HOME=/home/amwcc
JOBS_PARENT=/var/lib/amwcc
JOBS_ROOT=/var/lib/amwcc/jobs
VENV=/opt/amwcc/venv
ETC=/etc/amwcc
LIBDIR=/usr/local/lib/amwcc
RUNNER=/usr/local/bin/amwcc-run
UNIT=/etc/systemd/system/amwcc-bridge.service
SUDOERS=/etc/sudoers.d/amwcc
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN="$ATP_DIR/private/plugins/amw-a1-chart-analysis"
SKILL_SRC="$PLUGIN/skills/amw-a1-chart-analysis"
SKILL_DST="$CC_HOME/.claude/skills/amw-a1-chart-analysis"
CC_MODULE="$ATP_DIR/private/atp_private/amw_vision/claude_code.py"

FAILS=0
step() { printf '\n==> %s\n' "$*"; }
ok()   { printf '    ok    %s\n' "$*"; }
info() { printf '    %s\n' "$*"; }
bad()  { FAILS=$((FAILS + 1)); printf '    FAIL  %s\n' "$*"; }
die()  { printf '\nFAILED: %s\n' "$*" >&2; exit 1; }
as_cc() { runuser -u "$CC_USER" -- "$@"; }

[ "$(id -u)" = "0" ] || die "run as root (the owner pastes the block from docs/deploy/AMW_CC_RUNBOOK.md)"
MODE=setup; WITH_SUDO=0
for a in "$@"; do
  case "$a" in --check) MODE=check ;; --with-sudo) WITH_SUDO=1 ;; *) die "unknown option $a" ;; esac
done

# --- --check: the owner's login works and a run through the wrapper uses the plan, not an API key ----------------------
if [ "$MODE" = "check" ]; then
  step "check (nothing is changed)"
  id "$CC_USER" >/dev/null 2>&1 || die "user $CC_USER does not exist - run setup.sh first"
  job="$JOBS_ROOT/selfcheck"
  install -d -o "$CC_USER" -g amwjobs -m 2770 "$job"
  status="$(as_cc "$RUNNER" "$job" -- claude auth status 2>/dev/null || true)"
  method="$(printf '%s' "$status" | python3 -c 'import json,sys
try: print(json.load(sys.stdin).get("authMethod",""))
except Exception: print("")')"
  case "$method" in
    claude.ai) ok "Claude Code is signed in with the Claude plan (authMethod claude.ai)" ;;
    "") bad "not signed in - the owner logs in once (runbook section 3)" ;;
    *) bad "Claude Code uses '$method', not the Claude plan - sign out and log in with the plan (runbook section 3)" ;;
  esac
  out="$(as_cc "$RUNNER" "$job" -- claude -p "Reply with the single word ok." --output-format json --max-turns 1 2>&1 || true)"
  printf '%s' "$out" | python3 -c 'import json,sys
try: r=json.loads(sys.stdin.read())
except Exception: print("    FAIL  the test run gave no JSON result"); sys.exit(1)
print("    %s  test run: is_error=%s subtype=%s turns=%s seconds=%.1f" % ("ok  " if not r.get("is_error") else "FAIL",
      r.get("is_error"), r.get("subtype"), r.get("num_turns"), (r.get("duration_ms") or 0) / 1000))' || FAILS=$((FAILS + 1))
  rm -rf -- "$job"
  if systemctl is-active --quiet amwcc-bridge; then ok "service amwcc-bridge running"; else bad "service amwcc-bridge is not running (journalctl -u amwcc-bridge -n 50)"; fi
  info "usage check: claude.ai -> Settings -> Usage must show this run; the API Console billing must not (runbook section 5)"
  [ "$FAILS" = "0" ] && printf '\nAMW-CC CHECK OK\n' || { printf '\nAMW-CC CHECK: %s problem(s) above\n' "$FAILS"; exit 1; }
  exit 0
fi

step "preflight"
[ -d "$ATP_DIR" ] || die "$ATP_DIR not found"
id "$ATP_USER" >/dev/null 2>&1 || die "the ATP user $ATP_USER does not exist"
for f in amwcc-run amwcc-bridge.py amwcc-bridge.service claude-settings.json tools_from_module.py; do
  [ -f "$SRC/$f" ] || die "$SRC/$f missing - deploy the ATP release with deploy/amwcc first"
done
need=()
command -v curl >/dev/null 2>&1 || need+=(curl)
python3 -c 'import ensurepip, venv' >/dev/null 2>&1 || need+=(python3-venv)
command -v visudo >/dev/null 2>&1 || need+=(sudo)
if [ "${#need[@]}" -gt 0 ]; then
  info "installing: ${need[*]}"
  DEBIAN_FRONTEND=noninteractive apt-get update -q >/dev/null
  DEBIAN_FRONTEND=noninteractive apt-get install -y -q "${need[@]}" >/dev/null
fi
ok "tools: curl, python3 venv, visudo"

step "group amwjobs (gid $AMWJOBS_GID) and user $CC_USER"
if getent group amwjobs >/dev/null; then
  have="$(getent group amwjobs | cut -d: -f3)"
  [ "$have" = "$AMWJOBS_GID" ] || die "group amwjobs has gid $have, not $AMWJOBS_GID - set AMWJOBS_GID=$have in $ATP_DIR/.env and rerun with AMWJOBS_GID=$have"
elif getent group "$AMWJOBS_GID" >/dev/null; then
  die "gid $AMWJOBS_GID is taken by group $(getent group "$AMWJOBS_GID" | cut -d: -f1) - pick a free gid: AMWJOBS_GID=<n> in $ATP_DIR/.env and rerun with AMWJOBS_GID=<n>"
else
  groupadd --gid "$AMWJOBS_GID" amwjobs
fi
if ! id "$CC_USER" >/dev/null 2>&1; then
  useradd --create-home --home-dir "$CC_HOME" --shell /bin/bash --user-group "$CC_USER"
fi
passwd -l "$CC_USER" >/dev/null 2>&1 || true            # no password: reached only from root (su - amwcc)
usermod -aG amwjobs "$CC_USER"
usermod -aG amwjobs "$ATP_USER"
for g in sudo admin wheel docker "$(id -gn "$ATP_USER")"; do   # never in a privileged group, never in atp's group
  if id -nG "$CC_USER" | tr ' ' '\n' | grep -qx "$g" && [ "$g" != "$CC_USER" ]; then gpasswd -d "$CC_USER" "$g" >/dev/null; info "removed $CC_USER from group $g"; fi
done
chmod 0700 "$CC_HOME"
ok "user $CC_USER ($(id "$CC_USER"))"

step "jobs root $JOBS_ROOT"
install -d -o root -g root -m 0755 "$JOBS_PARENT"
install -d -o "$CC_USER" -g amwjobs -m 2770 "$JOBS_ROOT"
chown "$CC_USER:amwjobs" "$JOBS_ROOT"; chmod 2770 "$JOBS_ROOT"   # also when docker created it first as root
ok "$(stat -c '%U:%G %A' "$JOBS_ROOT")"

step "isolation: $CC_USER cannot read ATP's secrets"
for p in "$ATP_DIR/.env" "$ATP_DIR/.state" "/home/$ATP_USER/.ssh" /root; do
  [ -e "$p" ] || { info "$p - not present"; continue; }
  if as_cc test -r "$p"; then bad "$CC_USER CAN read $p - fix: chmod o-rwx $p (then rerun)"; else ok "$CC_USER cannot read $p"; fi
done
for p in /var/run/docker.sock /run/docker.sock; do
  [ -e "$p" ] || continue
  if as_cc test -w "$p"; then bad "$CC_USER can use the Docker socket $p (database and every container)"; else ok "$CC_USER cannot use $p"; fi
done
if as_cc sudo -n true >/dev/null 2>&1; then bad "$CC_USER can use sudo"; else ok "$CC_USER has no sudo"; fi

step "Claude Code for $CC_USER (native installer, stable channel)"
if [ -x "$CC_HOME/.local/bin/claude" ]; then
  ok "installed: $(as_cc env -i HOME="$CC_HOME" PATH=/usr/bin:/bin "$CC_HOME/.local/bin/claude" --version 2>/dev/null || echo 'version not readable') (updates itself)"
else
  runuser -l "$CC_USER" -c 'curl -fsSL https://claude.ai/install.sh | bash -s stable' >/dev/null
  [ -x "$CC_HOME/.local/bin/claude" ] || die "the Claude Code installer did not create $CC_HOME/.local/bin/claude"
  ok "installed: $(as_cc env -i HOME="$CC_HOME" PATH=/usr/bin:/bin "$CC_HOME/.local/bin/claude" --version 2>/dev/null)"
fi

step "pinned AMW A1 skill (from the server's atp-private checkout)"
[ -f "$SKILL_SRC/SKILL.md" ] || die "the skill is not in $SKILL_SRC - deploy an ATP_PRIVATE_REF tag that has plugins/amw-a1-chart-analysis"
pj="$PLUGIN/.claude-plugin/plugin.json"; [ -f "$pj" ] || pj="$PLUGIN/plugin.json"
version="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$pj")"
commit="$(git -c safe.directory="$ATP_DIR/private" -C "$ATP_DIR/private" rev-parse -q --verify HEAD 2>/dev/null | cut -c1-12 || true)"
install -d -o "$CC_USER" -g "$CC_USER" -m 0700 "$CC_HOME/.claude"
install -d -o root -g root -m 0755 "$CC_HOME/.claude/skills"      # root-owned: Claude cannot change its own skill
tmp="$CC_HOME/.claude/skills/.amw-a1-chart-analysis.new"
rm -rf -- "$tmp"
cp -R -- "$SKILL_SRC" "$tmp"
find "$tmp" -name __pycache__ -prune -exec rm -rf {} +
cp -- "$pj" "$tmp/plugin.json"                                     # skill_version() reads <skill_dir>/plugin.json
chown -R root:root "$tmp"; chmod -R u=rwX,go=rX "$tmp"
rm -rf -- "$SKILL_DST.old"; [ ! -d "$SKILL_DST" ] || mv -- "$SKILL_DST" "$SKILL_DST.old"
mv -- "$tmp" "$SKILL_DST"; rm -rf -- "$SKILL_DST.old"
printf '%s %s\n' "$version" "${commit:-unknown}" > "$JOBS_PARENT/skill_version"
chmod 0644 "$JOBS_PARENT/skill_version"
ok "skill amw-a1-chart-analysis $version (atp-private ${commit:-unknown}) at $SKILL_DST"

step "python for the skill's scripts (root-owned venv $VENV)"
[ -x "$VENV/bin/python3" ] || { install -d -m 0755 "$(dirname "$VENV")"; python3 -m venv "$VENV"; }
if [ -f "$SKILL_DST/requirements.txt" ]; then
  "$VENV/bin/python3" -m pip install -q --disable-pip-version-check -r "$SKILL_DST/requirements.txt"
fi
chmod -R go-w "$VENV"
ok "$("$VENV/bin/python3" --version) with $(tr '\n' ' ' < "$SKILL_DST/requirements.txt" 2>/dev/null)"

step "Claude Code settings for $CC_USER"
install -o root -g root -m 0644 "$SRC/claude-settings.json" "$CC_HOME/.claude/settings.json"
ok "$CC_HOME/.claude/settings.json (root-owned): allow Read / Write / Bash(python3 *); deny web, network commands, git"

step "tool lists for the bridge (from atp_private.amw_vision.claude_code)"
install -d -o root -g root -m 0755 "$ETC"
if [ -f "$CC_MODULE" ]; then
  python3 -I "$SRC/tools_from_module.py" "$CC_MODULE" > "$ETC/tools.json.new"
  install -o root -g root -m 0644 "$ETC/tools.json.new" "$ETC/tools.json"; rm -f "$ETC/tools.json.new"
  ok "$ETC/tools.json: $(tr -d '\n' < "$ETC/tools.json" | cut -c1-200)"
else
  bad "$CC_MODULE not found - deploy the atp-private tag with the claude_code backend, then rerun (the bridge refuses every read until then)"
fi

step "wrapper, bridge service"
install -o root -g root -m 0755 "$SRC/amwcc-run" "$RUNNER"
install -d -o root -g root -m 0755 "$LIBDIR"
install -o root -g root -m 0644 "$SRC/amwcc-bridge.py" "$LIBDIR/amwcc-bridge.py"
install -o root -g root -m 0644 "$SRC/amwcc-bridge.service" "$UNIT"
systemctl daemon-reload
systemctl enable amwcc-bridge >/dev/null 2>&1
systemctl restart amwcc-bridge
sleep 2
if systemctl is-active --quiet amwcc-bridge; then ok "amwcc-bridge running (journalctl -u amwcc-bridge)"; else bad "amwcc-bridge did not start (journalctl -u amwcc-bridge -n 50)"; fi

if [ "$WITH_SUDO" = "1" ]; then
  step "optional sudo rule (host-run ATP only)"
  printf '%s\n' "$ATP_USER ALL=($CC_USER) NOPASSWD: $RUNNER" > "$SUDOERS.new"
  chmod 0440 "$SUDOERS.new"
  if visudo -cf "$SUDOERS.new" >/dev/null; then mv -- "$SUDOERS.new" "$SUDOERS"; ok "$SUDOERS: $(cat "$SUDOERS")"
  else rm -f -- "$SUDOERS.new"; bad "the sudo rule did not validate - not installed"; fi
fi

step "summary"
if [ "$FAILS" = "0" ]; then
  printf '\nAMW-CC SETUP OK - next: the owner signs in once (runbook section 3), then: bash %s/setup.sh --check\n' "$SRC"
else
  printf '\nAMW-CC SETUP: %s problem(s) above - fix them and rerun\n' "$FAILS"; exit 1
fi
