#!/usr/bin/env bash
# scripts/rehearsal.sh — one-command technical check of the live demo (D07)
#
# Ubuntu / WSL (presentation laptop), from the production checkout:
#     sudo bash scripts/rehearsal.sh            # makes ../swm-rehearsal (git worktree) and checks it
#     sudo bash scripts/rehearsal.sh stop
#
# macOS or any other machine, from a SEPARATE clone of the release
# (e.g. git clone --branch i03-recovery I03-release.bundle ~/swm-rehearsal):
#     bash scripts/rehearsal.sh --here          # this clone is the rehearsal copy
#     bash scripts/rehearsal.sh stop --here
#
# What it does (runbook section 5):
#   1. prepares the rehearsal copy (worktree + .env copies, or with --here:
#      creates .env files with new random passwords if they are missing);
#   2. checks isolation BEFORE any container starts: no other instance may
#      mount this copy's artifacts/ (stops with nothing started otherwise);
#   3. starts the instance swm-rehearsal: its own containers, volume,
#      databases and artifacts/, dashboard on 127.0.0.1:8502;
#   4. runs demo.sh preflight, invalid-twice and all (steps 1-7 and 9);
#   5. confirms the hourly loop is running at the end;
#   6. copies the logs to evidence/E-D07/ and prints PASS/FAIL.
# The production instance (swm-*) is never touched.

set -Eeuo pipefail

SELF="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)/$(basename "${BASH_SOURCE[0]}")"
HERE="$(dirname "$(dirname "$SELF")")"
INSTANCE=swm-rehearsal
PORT=8502

say() { printf '\n\033[1;36m== %s\033[0m\n' "$*"; }
die() { printf '\033[1;31mxx %s\033[0m\n' "$*" >&2; exit 1; }

action=check mode=worktree
for a in "$@"; do
  case "$a" in
    stop) action=stop ;;
    --here) mode=here ;;
    *) die "usage: [sudo] bash scripts/rehearsal.sh [stop] [--here]" ;;
  esac
done

# Run as the real user when started with sudo; file ownership follows.
if [[ "$EUID" == 0 ]]; then
  [[ -n "${SUDO_USER:-}" ]] || die "use sudo from your own account, not a root shell"
  as_user() { sudo -u "$SUDO_USER" -- "$@"; }
  own() { install -o "$SUDO_UID" -g "$SUDO_GID" "$@"; }
else
  as_user() { "$@"; }
  own() { install "$@"; }
  docker info >/dev/null 2>&1 || die "Docker is not reachable: start Docker Desktop, or use sudo on Ubuntu/WSL"
fi

if [[ "$mode" == here ]]; then
  REH="$HERE"; OUT="$HERE/evidence/E-D07"
else
  REH="${SWM_REHEARSAL_DIR:-$(dirname "$HERE")/swm-rehearsal}"; OUT="$HERE/evidence/E-D07"
fi

if [[ "$action" == stop ]]; then
  [[ -d "$REH" ]] || die "no rehearsal copy at $REH"
  cd "$REH"
  SWM_INSTANCE=$INSTANCE bash scripts/stop-local.sh </dev/null
  echo "Rehearsal instance stopped (volume and files kept)."
  exit 0
fi

say "1/6 Rehearsal copy: $REH"
if [[ "$mode" == worktree ]]; then
  [[ "$EUID" == 0 ]] || die "on Ubuntu/WSL run: sudo bash scripts/rehearsal.sh   (on macOS: --here in a separate clone)"
  for f in .env.db .env.collector .env.dashboard scripts/demo.sh; do
    [[ -f "$HERE/$f" ]] || die "$HERE/$f is missing"
  done
  COMMIT="${RELEASE_COMMIT:-$(as_user git -C "$HERE" rev-parse HEAD)}"
  if [[ -d "$REH" ]]; then echo "already exists — reusing it"
  else as_user git -C "$HERE" worktree add --detach "$REH" "$COMMIT"; fi
  for f in .env.db .env.collector .env.dashboard; do own -m 600 "$HERE/$f" "$REH/$f"; done
  own -m 755 "$HERE/scripts/demo.sh" "$REH/scripts/demo.sh"
else
  [[ -f "$REH/scripts/demo.sh" && -f "$REH/scripts/start-local.sh" ]] \
    || die "copy demo.sh and rehearsal.sh into scripts/ of a clone of the release first"
  if [[ ! -f "$REH/.env.db" ]]; then
    # A separate test instance: new random passwords, never production ones.
    as_user python3 -I - "$REH" <<'PY'
import os, secrets, sys
root = sys.argv[1]
pw = {k: secrets.token_urlsafe(24) for k in ("admin", "writer", "reader")}
def make(name, repl):
    text = open(os.path.join(root, name + ".example"), encoding="utf-8").read()
    for old, new in repl.items():
        text = text.replace(old, new)
    path = os.path.join(root, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(path, 0o600)
make(".env.db", {"change_me_admin": pw["admin"], "change_me_writer": pw["writer"], "change_me_reader": pw["reader"]})
make(".env.collector", {"change_me_writer": pw["writer"]})
make(".env.dashboard", {"change_me_reader": pw["reader"]})
print("created .env.db, .env.collector and .env.dashboard with new random passwords")
PY
  else echo ".env files already present — reusing them"; fi
fi
echo "commit $(as_user git -C "$REH" rev-parse --short=12 HEAD)"

cd "$REH"
export SWM_INSTANCE=$INSTANCE SWM_DASHBOARD_PORT=$PORT PAUSE=0
results=""
check() { # check <label> <command...>
  local rc=0 label="$1"; shift
  "$@" </dev/null || rc=$?
  if (( rc == 0 )); then results+="PASS  $label"$'\n'; else results+="FAIL  $label (exit $rc)"$'\n'; fi
}

say "2/6 Isolation check, before any container starts"
bash scripts/demo.sh isolation </dev/null \
  || die "isolation check failed: nothing was started. Use a separate copy (runbook section 5)"

say "3/6 Start the rehearsal instance (the first run builds the image and can take several minutes)"
# start-local refuses to swap images under a running container, and any change
# in the checkout (e.g. a new demo.sh) rebuilds the image: stop this instance first.
if docker ps --format '{{.Names}}' | grep -Eq "^$INSTANCE-(db|collector-loop|dashboard)\$"; then
  echo "stopping the running $INSTANCE containers first (volume and files are kept)"
  bash scripts/stop-local.sh </dev/null || die "stop-local failed"
fi
bash scripts/start-local.sh --collect-once </dev/null || die "start-local --collect-once failed (see the output above)"
bash scripts/start-local.sh --collect-loop </dev/null || die "start-local --collect-loop failed (see the output above)"

say "4/6 Preflight and step 6 twice"
check "preflight (0 failures, artifacts not shared)" bash scripts/demo.sh preflight
check "step 6 twice on the same swm_test" bash scripts/demo.sh invalid-twice

say "5/6 Full demo run, steps 1-7 and 9"
check "demo.sh all (every step ok)" bash scripts/demo.sh all

say "6/6 Hourly loop after the demo"
sleep 5
if [[ "$(docker container inspect --format '{{.State.Running}}' "$INSTANCE-collector-loop" 2>/dev/null)" == true ]]; then
  results+="PASS  collector loop running after the demo"$'\n'
else
  results+="FAIL  collector loop not running after the demo"$'\n'
fi

own -d -m 755 "$OUT"
copied=0
for f in evidence/demo/*.log evidence/demo/*_summary.tsv; do
  [[ -f "$f" ]] || continue
  [[ "$REH/$f" == "$OUT/"* ]] && continue
  own -m 644 "$f" "$OUT/rehearsal-$(basename "$f")"
  copied=$((copied + 1))
done

say "Result"
printf '%s' "$results" | sed 's/^/   /'
echo
echo "   $copied log file(s) copied to $OUT/"
echo "   Rehearsal dashboard: http://127.0.0.1:$PORT"
if printf '%s' "$results" | grep -q '^FAIL'; then
  echo "   Send the files in $OUT/ to get the failing check fixed."
  exit 1
fi
echo "   All checks passed on the real application. The instance keeps running for the team rehearsal;"
echo "   stop it afterwards with: bash scripts/rehearsal.sh stop$([[ $mode == here ]] && echo ' --here')"
