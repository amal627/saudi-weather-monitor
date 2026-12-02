#!/usr/bin/env bash
# scripts/demo.sh — live demo driver for Saudi Weather Monitor (task D07)
#
# Built against the I03 release (f04bdc3): scripts/start-local.sh container
# names, sql/001_schema.sql + migrations, sql/003_views.sql and the CLI
# commands bootstrap-cities | collect-once | collect-loop | status | demo-invalid.
# Run it the same way as start-local.sh, from the repository root:
#
#     sudo bash scripts/demo.sh <command>     (Ubuntu / WSL)
#     bash scripts/demo.sh <command>          (macOS with Docker Desktop)
#
#   preflight     T-15 checks (no API calls, no writes)
#   isolation     rehearsal: shared-artifacts check BEFORE containers start
#   1 | stack     containers, volume, CLI status                          (A)
#   2 | collect   pause the hourly loop, run ONE real collect-once          (A)
#   3 | run       run row, API request, raw partitions, manifest, hashes    (A)
#   4 | trace     one live value: DB row -> raw file -> sha256 -> pointer   (B)
#   5 | history   upsert counters and latest-state history, no duplicates   (B)
#   6 | invalid   declared RH=150 fixture via demo-invalid in swm_test      (C)
#   7 | dashboard dashboard health + v_city_summary to cross-check the UI   (D)
#   9 | resume    restart the hourly collector loop and check it stays up  (A)
#   all           rehearsal only: 1 2 3 4 5 6 7 9, pauses, timing summary
#   invalid-twice rehearsal only: step 6 twice on the same swm_test
#
# Exit codes: 0 = step shown as planned; 1 = error; 3 = step 2 produced no
# new publication (deferred, skipped, failed or still running after
# SWM_WAIT_SECONDS) — runbook F1/F2: say so, continue on the last publication.
#
# Safety rules (guide 13, 19, 29):
#   * production is only READ (swm_reader), except the one collect-once in step 2,
#     which re-uses the swm-collector container that start-local.sh created;
#   * demo-invalid runs only with RUN_MODE=test and DB_NAME=swm_test;
#   * no volume/network deletion, no prune, no docker rm, no image rebuild;
#   * passwords are read from .env.db / .env.dashboard and never printed;
#   * output is English on purpose: Arabic RTL renders badly in terminals.
#
# Optional settings:
#   SWM_INSTANCE (default swm) — use another instance for rehearsals
#   SWM_DASHBOARD_PORT (8501), RELEASE_COMMIT, PAUSE (1|0)
#   TRACE_CITY_ID (104515 Makkah), TRACE_VAR (temperature_2m)
#   SWM_TEST_DB_USER (default: PGADMIN_USER from .env.db, see runbook 3.6)
#   SWM_WAIT_SECONDS (30) — longest wait for a running cycle, as in runbook F2
#
# Rehearsals must run from a SEPARATE working copy (git worktree) with
# SWM_INSTANCE=swm-rehearsal: artifacts/ belongs to the checkout, so two
# instances started from one checkout would share raw files and the HTTP
# budget. preflight fails when another instance mounts this artifacts/.

set -Eeuo pipefail

SELF="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)/$(basename "${BASH_SOURCE[0]}")"
ROOT="$(dirname "$(dirname "$SELF")")"
cd "$ROOT"

INSTANCE="${SWM_INSTANCE:-swm}"
[[ "$INSTANCE" =~ ^[a-z][a-z0-9-]{0,30}$ ]] || { echo "bad SWM_INSTANCE" >&2; exit 2; }
DB_CTR="$INSTANCE-db"
NET="$INSTANCE-net"
VOLUME="$INSTANCE-pgdata"
IMAGE="$INSTANCE-app:a05"
ONCE_CTR="$INSTANCE-collector"
LOOP_CTR="$INSTANCE-collector-loop"
DASH_CTR="$INSTANCE-dashboard"
PORT="${SWM_DASHBOARD_PORT:-8501}"
DASH_URL="http://127.0.0.1:$PORT"
PROD_DB=swm
TEST_DB=swm_test
ART="$ROOT/artifacts"
LOG_DIR="$ROOT/evidence/demo"
TRACE_CITY_ID="${TRACE_CITY_ID:-104515}"
TRACE_VAR="${TRACE_VAR:-temperature_2m}"
PAUSE="${PAUSE:-1}"
PAUSED_MARK="$LOG_DIR/.collector-loop-paused-by-demo"
WAIT_SECONDS="${SWM_WAIT_SECONDS:-30}"
[[ "$WAIT_SECONDS" =~ ^[0-9]{1,3}$ ]] || { echo "bad SWM_WAIT_SECONDS" >&2; exit 2; }
NAME_RE="^${INSTANCE}-(db|collector|collector-loop|dashboard)\$"
# start-local keeps replaced containers as <name>-previous-<id>: same instance.
OWN_RE="^${INSTANCE}-(db|collector|collector-loop|dashboard)(-previous-[0-9a-f]+)?\$"
HOST_UID="${SUDO_UID:-$(id -u)}"
HOST_GID="${SUDO_GID:-$(id -g)}"

# ---------------------------------------------------------------- output ---
c_head=$'\033[1;36m'; c_ok=$'\033[1;32m'; c_warn=$'\033[1;33m'
c_err=$'\033[1;31m'; c_dim=$'\033[2m'; c_off=$'\033[0m'
if [[ ! -t 1 ]]; then c_head=; c_ok=; c_warn=; c_err=; c_dim=; c_off=; fi

utc()  { date -u +%Y-%m-%dT%H:%M:%SZ; }
say()  { printf '\n%s== %s%s\n' "$c_head" "$*" "$c_off"; }
info() { printf '   %s\n' "$*"; }
ok()   { printf '%s   OK  %s%s\n' "$c_ok" "$*" "$c_off"; }
warn() { printf '%s   !!  %s%s\n' "$c_warn" "$*" "$c_off" >&2; }
die()  { printf '%s   xx  %s%s\n' "$c_err" "$*" "$c_off" >&2; exit 1; }
show() { printf '%s$ %s%s\n' "$c_dim" "$*" "$c_off"; "$@"; }

# Portable helpers: the same script runs on Ubuntu/WSL (GNU tools) and macOS
# (BSD tools, bash 3.2), so no realpath -m, find -printf or getent.
sha256() { if command -v sha256sum >/dev/null 2>&1; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }
abspath() { python3 -I -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$1"; }

pause() {
  if [[ "$PAUSE" == "1" && -t 0 ]]; then
    read -r -p "   [Enter] to continue ... " _ || true
  fi
}

# Same parser as scripts/start-local.sh: last KEY=value line wins, CR removed.
setting() {
  if [[ -f "$1" ]]; then
    awk -v key="$2" 'index($0,key "=")==1 {
        sub(/\r$/, ""); value=substr($0,length(key)+2)
    } END {print value}' "$1"
  fi
}

reader_password() {
  local p
  p="$(setting .env.dashboard DB_PASSWORD)"
  [[ -n "$p" ]] || p="$(setting .env.db SWM_READER_PASSWORD)"
  printf '%s' "$p"
}

container_exists()  { docker container inspect "$1" >/dev/null 2>&1; }
container_running() {
  [[ "$(docker container inspect --format '{{.State.Running}}' "$1" 2>/dev/null || true)" == true ]]
}

# ------------------------------------------------------------------- SQL ---
# Every query runs as swm_reader inside a READ ONLY REPEATABLE READ snapshot,
# through the DB container, exactly like start-local.sh connects (127.0.0.1).
_psql() { # _psql <db> <extra psql flags...> ; statements on stdin
  local db="$1"; shift
  PGPASSWORD="$(reader_password)" docker exec -i --env PGPASSWORD "$DB_CTR" \
    psql -X -q -v ON_ERROR_STOP=1 -h 127.0.0.1 -U swm_reader -d "$db" "$@"
}

sql() { # sql <db> <statements>   aligned table
  _psql "$1" -P pager=off <<SQL
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
$2
COMMIT;
SQL
}

sqlv() { # sqlv <db> <one statement>   bare values, '|' separated
  _psql "$1" -At -F '|' <<SQL
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
$2
COMMIT;
SQL
}

q_latest_pub() { # q_latest_pub <is_test true|false>
  printf "SELECT run_id FROM public.ingestion_runs
   WHERE kind = 'forecast' AND is_test = %s
     AND status IN ('published','published_with_quarantine') AND published_at IS NOT NULL
   ORDER BY published_at DESC, run_id DESC LIMIT 1;" "$1"
}
Q_LATEST_ATTEMPT="SELECT run_id FROM public.ingestion_runs
 WHERE kind = 'forecast' AND NOT is_test ORDER BY run_id DESC LIMIT 1;"
Q_RUNNING="SELECT count(*) FROM public.ingestion_runs
 WHERE kind = 'forecast' AND NOT is_test AND status = 'running';"

run_row() { # run_row <db> <run_id>
  sql "$1" "SELECT run_id AS run, status,
       reference_hour AT TIME ZONE 'UTC' AS reference_hour_utc,
       date_trunc('second', finished_at - started_at) AS took,
       expected_cells AS exp, accepted_cells AS acc, rejected_cells AS rej,
       inserted_cells AS ins, changed_cells AS chg, unchanged_cells AS same,
       (manifest ->> 'request_count') AS http_requests,
       to_char(published_at AT TIME ZONE 'Asia/Riyadh', 'MM-DD HH24:MI') AS published_riyadh,
       date_trunc('second', now() - published_at) AS age
  FROM public.ingestion_runs WHERE run_id = $2;"
}

# ---------------------------------------------------------------- files ---
# raw_path / manifest_path are relative to the artifacts root of the run mode
# (artifacts/ for production, artifacts/test/ for test). Refuse escapes (T18).
resolve_rel() { # resolve_rel <root> <relative path>
  local root host
  root="$(abspath "$1")"
  host="$(abspath "$root/$2")"
  case "$host" in
    "$root"/*) printf '%s\n' "$host" ;;
    *) warn "path outside the artifacts root refused: $2"; return 1 ;;
  esac
}

json_at() { # json_at <file> <json-pointer>
  python3 -I - "$1" "$2" <<'PY'
import json, sys
path, pointer = sys.argv[1], sys.argv[2]
with open(path, "rb") as fh:
    node = json.loads(fh.read())
for part in pointer.split("/")[1:]:
    part = part.replace("~1", "/").replace("~0", "~")
    node = node[int(part)] if isinstance(node, list) else node[part]
print(json.dumps(node))
PY
}

# Containers of OTHER instances that bind-mount this checkout's artifacts/.
shared_artifacts_users() {
  local c src
  while read -r c; do
    [[ -n "$c" ]] || continue
    [[ "$c" =~ $OWN_RE ]] && continue
    while read -r src; do
      [[ -n "$src" ]] || continue
      src="$(abspath "$src")"
      if [[ "$src" == "$ART" || "$src" == "$ART"/* ]]; then printf '%s ' "$c"; break; fi
    done < <(docker container inspect --format '{{range .Mounts}}{{.Source}}{{"\n"}}{{end}}' "$c" 2>/dev/null)
  done < <(docker ps -a --format '{{.Names}}')
}

publication_row() { # last successful production publication, for the failure path
  local pub
  pub="$(sqlv "$PROD_DB" "$(q_latest_pub false)")"
  if [[ -n "$pub" ]]; then
    info "last successful publication (still served by the dashboard):"
    run_row "$PROD_DB" "$pub"
  else warn "there is no successful publication at all"; fi
}

no_new_publication() { # no_new_publication <reason>
  warn "NO NEW PUBLICATION — $1"
  warn "say: nothing partial was published; the dashboard keeps the last successful publication"
  publication_row
  info "continue with step 3: it uses the last successful publication (runbook F1/F2)"
}

# Isolation check that needs no container of this instance: run it BEFORE
# start-local, so a shared artifacts/ is caught before anything starts.
cmd_isolation() {
  say "Isolation check (before any container of $INSTANCE starts)"
  [[ "$INSTANCE" != swm ]] || die "a rehearsal must not use the production instance name 'swm'"
  docker info >/dev/null 2>&1 || die "docker not reachable"
  local shared; shared="$(shared_artifacts_users)"
  if [[ -n "$shared" ]]; then
    die "artifacts/ of this copy ($ART) is mounted by another instance: $shared — use a separate working copy"
  fi
  ok "no other instance mounts $ART"
  ok "instance $INSTANCE uses its own containers, volume $VOLUME and port $PORT"
}

# ------------------------------------------------------------- preflight ---
cmd_preflight() {
  say "Preflight (T-15) — no API calls, no writes"
  local fails=0 warns=0 c
  fail_() { warn "$*"; fails=$((fails+1)); }
  warn_() { warn "$*"; warns=$((warns+1)); }

  docker info >/dev/null 2>&1 && ok "docker reachable" \
    || fail_ "docker not reachable — run with: sudo bash scripts/demo.sh preflight"

  for c in "$DB_CTR" "$DASH_CTR"; do
    container_running "$c" && ok "$c running" || fail_ "$c not running — sudo bash scripts/start-local.sh --collect-loop"
  done
  container_running "$LOOP_CTR" && ok "$LOOP_CTR running (hourly loop)" \
    || warn_ "$LOOP_CTR not running (step 2 still works; step 9 will not restart it)"

  if container_exists "$ONCE_CTR"; then
    local img cimg
    img="$(docker image inspect --format '{{.Id}}' "$IMAGE" 2>/dev/null || true)"
    cimg="$(docker container inspect --format '{{.Image}}' "$ONCE_CTR")"
    [[ -n "$img" && "$img" == "$cimg" ]] && ok "$ONCE_CTR uses the current $IMAGE" \
      || warn_ "$ONCE_CTR uses an older image — run start-local.sh --collect-once once before the talk"
  else
    fail_ "$ONCE_CTR missing — run: sudo bash scripts/start-local.sh --collect-once (creates it)"
  fi

  local shared
  shared="$(shared_artifacts_users)"
  if [[ -n "$shared" ]]; then
    fail_ "artifacts/ of this checkout is also mounted by: $shared — use a separate working copy (runbook section 5)"
  else ok "artifacts/ used only by $INSTANCE ($ART)"; fi

  [[ -f .env.db ]] && ok ".env.db present (not printed)" || fail_ ".env.db missing"
  [[ -f tests/fixtures/generated/humidity-150.json && -f docs/evidence/a03-bootstrap.json ]] \
    && ok "step 6 fixtures present (mounted read-only into the app container)" \
    || fail_ "step 6 fixtures missing (tests/fixtures/generated, docs/evidence/a03-bootstrap.json)"
  [[ -n "$(reader_password)" ]] && ok "reader password found" || fail_ "no reader password in .env.dashboard/.env.db"
  [[ -n "$(setting .env.db POSTGRES_PASSWORD)" ]] && ok "test-step password found" \
    || fail_ "POSTGRES_PASSWORD missing in .env.db (needed for step 6 in swm_test)"

  if docker exec "$DB_CTR" pg_isready -q -h 127.0.0.1 -d "$PROD_DB" 2>/dev/null; then ok "PostgreSQL ready"
  else fail_ "PostgreSQL not ready"; fi

  local pub
  pub="$(sqlv "$PROD_DB" "$(q_latest_pub false)" 2>/dev/null || true)"
  if [[ -n "$pub" ]]; then
    ok "latest production publication: run $pub"
    sql "$PROD_DB" "SELECT run_id, status, published_at AT TIME ZONE 'Asia/Riyadh' AS published_riyadh,
           date_trunc('second', now() - published_at) AS age
      FROM public.ingestion_runs WHERE run_id = $pub;" || true
  else fail_ "no production publication (or swm_reader cannot log in)"; fi

  local running
  running="$(sqlv "$PROD_DB" "$Q_RUNNING" 2>/dev/null || echo '?')"
  [[ "$running" == 0 ]] && ok "no forecast run in progress" \
    || warn_ "forecast runs with status=running: $running (wait for the loop to finish)"

  local tpub
  tpub="$(sqlv "$TEST_DB" "$(q_latest_pub true)" 2>/dev/null || echo ERR)"
  if [[ "$tpub" == ERR ]]; then fail_ "cannot read $TEST_DB as swm_reader"
  else ok "$TEST_DB reachable (latest test publication: ${tpub:-none})"; fi

  curl -fsS -m 3 "$DASH_URL/_stcore/health" >/dev/null 2>&1 && ok "dashboard healthy at $DASH_URL" \
    || warn_ "dashboard health check failed at $DASH_URL"

  python3 -I -c 'import socket; socket.gethostbyname("api.open-meteo.com")' >/dev/null 2>&1 && ok "DNS resolves api.open-meteo.com (no request sent)" \
    || warn_ "cannot resolve api.open-meteo.com — failure plan F1"

  [[ -d "$ART" ]] && ok "artifacts root ($(df -h "$ART" | awk 'NR==2{print $4" free"}'))" || fail_ "artifacts/ missing"

  if git rev-parse --verify -q HEAD >/dev/null 2>&1; then
    local head dirty=""
    head="$(git rev-parse --short=12 HEAD)"
    [[ -n "$(git status --porcelain --untracked-files=no 2>/dev/null)" ]] && dirty=" (tracked changes)"
    if [[ -n "${RELEASE_COMMIT:-}" && "$head" != "${RELEASE_COMMIT:0:12}" ]]; then
      warn_ "HEAD $head is not RELEASE_COMMIT ${RELEASE_COMMIT:0:12}"
    else ok "git HEAD $head$dirty"; fi
    [[ -z "$dirty" ]] || warns=$((warns+1))
  else warn_ "not a git checkout with commits — cannot show the release commit"; fi

  [[ -f "$PAUSED_MARK" ]] && warn_ "the loop was paused by an earlier demo run — run: scripts/demo.sh 9"

  say "Preflight result: $fails failure(s), $warns warning(s)"
  (( fails == 0 ))
}

# ----------------------------------------------------------------- steps ---
step_stack() {
  say "Step 1 (A) — containerized stack"
  show docker ps -a --filter "name=$NAME_RE" \
    --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}'
  show docker volume ls --filter "name=$VOLUME"
  show docker exec "$DASH_CTR" python -m weather_project.cli status
}

wait_no_running() { # waits at most WAIT_SECONDS (runbook F2: 30 s)
  local n waited=0
  while :; do
    n="$(sqlv "$PROD_DB" "$Q_RUNNING")"
    [[ "$n" == 0 ]] && return 0
    (( waited >= WAIT_SECONDS )) && break
    info "a collection cycle is running; waiting 5 s (never race the advisory lock)"
    sleep 5; waited=$((waited + 5))
  done
  return 1
}

step_collect() {
  say "Step 2 (A) — one real collection (production)"
  container_exists "$ONCE_CTR" || die "$ONCE_CTR missing — run start-local.sh --collect-once before the talk"
  local before_pub before_try out rc status after_pub after_try
  before_pub="$(sqlv "$PROD_DB" "$(q_latest_pub false)")"
  before_try="$(sqlv "$PROD_DB" "$Q_LATEST_ATTEMPT")"
  info "before: last publication run ${before_pub:-none}, last attempt run ${before_try:-none}"
  if ! wait_no_running; then
    no_new_publication "a cycle was still running after ${WAIT_SECONDS} s (F2)"
    return 3
  fi
  if container_running "$LOOP_CTR"; then
    show docker stop "$LOOP_CTR"
    mkdir -p "$LOG_DIR"; utc > "$PAUSED_MARK"
    info "hourly loop paused; DB and dashboard keep running (step 9 restarts it)"
  fi
  # Re-run the exact collect-once container start-local.sh created
  # (writer account, RUN_MODE=production, same image and mounts).
  printf '%s$ docker start --attach %s%s\n' "$c_dim" "$ONCE_CTR" "$c_off"
  out="$(docker start --attach "$ONCE_CTR" 2>&1 | tee /dev/stderr)" || true
  rc="$(docker container inspect --format '{{.State.ExitCode}}' "$ONCE_CTR")"
  # The CLI exits 0 for deferred and collector_busy too, so read its JSON
  # and the database instead of trusting the exit code.
  status="$(printf '%s\n' "$out" | python3 -I -c 'import json,sys
t=sys.stdin.read(); i=t.find("{")
while i >= 0:
    try:
        print(json.loads(t[i:]).get("status","unknown")); break
    except ValueError:
        i=t.find("\n{", i+1); i = i+1 if i >= 0 else -1
else:
    print("unknown")' 2>/dev/null || echo unknown)"
  after_pub="$(sqlv "$PROD_DB" "$(q_latest_pub false)")"
  after_try="$(sqlv "$PROD_DB" "$Q_LATEST_ATTEMPT")"
  if [[ "$status" == unknown && -n "$after_try" && "$after_try" != "$before_try" ]]; then
    status="$(sqlv "$PROD_DB" "SELECT status FROM public.ingestion_runs WHERE run_id = $after_try;")"
  fi
  info "collect-once: exit $rc, status $status"
  if [[ -n "$after_try" && "$after_try" != "$before_try" ]]; then
    info "new attempt:"; run_row "$PROD_DB" "$after_try"
  fi
  if [[ "$rc" == 0 && -n "$after_pub" && "$after_pub" != "$before_pub" && "$after_pub" == "$after_try" ]]; then
    ok "new publication: run $after_pub"
    info "unchanged forecast values are normal: compare chg with same"
    return 0
  fi
  no_new_publication "collect-once status '$status', exit $rc"
  return 3
}

step_run() {
  say "Step 3 (A) — last successful publication: request, raw partitions, manifest, hashes"
  local run try tstatus mpath city_dir req
  run="$(sqlv "$PROD_DB" "$(q_latest_pub false)")"
  [[ -n "$run" ]] || die "no successful production publication"
  try="$(sqlv "$PROD_DB" "$Q_LATEST_ATTEMPT")"
  if [[ "$try" != "$run" ]]; then
    tstatus="$(sqlv "$PROD_DB" "SELECT status FROM public.ingestion_runs WHERE run_id = $try;")"
    warn "latest attempt run $try is '$tstatus' — showing the last successful publication, run $run"
  fi
  run_row "$PROD_DB" "$run"

  info "raw partitions source=/city=/date=/run_id=/attempt=:"
  python3 -I - "$ART" "$run" <<'PY'
import os, sys
base, run = sys.argv[1], sys.argv[2]
top = os.path.join(base, "raw", "source=forecast")
for d, _, files in sorted(os.walk(top)):
    if "/run_id=%s/" % run in d + "/" and "response.bin" in files:
        f = os.path.join(d, "response.bin")
        print("   %s  %d bytes" % (os.path.relpath(f, base), os.path.getsize(f)))
PY

  req="$(find "$ART/raw/source=forecast" -path "*/run_id=$run/*" -name request.json -print -quit)"
  if [[ -n "$req" ]]; then
    info "one archived API request (${req#"$ART"/}):"
    python3 -I -c 'import json,sys; print(json.dumps(json.load(open(sys.argv[1])), indent=1)[:1500])' "$req"
  fi

  mpath="$(sqlv "$PROD_DB" "SELECT manifest_path FROM public.ingestion_runs WHERE run_id = $run;")"
  if [[ -n "$mpath" ]] && city_dir="$(resolve_rel "$ART" "$mpath")" && [[ -f "$city_dir" ]]; then
    show sha256 "$city_dir"
  else warn "manifest file '$mpath' not on disk (the DB is the publication authority)"; fi

  info "hash check: raw_sha256 in DB vs bytes on disk"
  local path sha host disk bad=0 n=0
  while IFS='|' read -r path sha; do
    [[ -n "$path" ]] || continue
    n=$((n+1))
    host="$(resolve_rel "$ART" "$path")" || { bad=$((bad+1)); continue; }
    if [[ ! -f "$host" ]]; then warn "missing $path"; bad=$((bad+1)); continue; fi
    disk="$(sha256 "$host" | cut -d' ' -f1)"
    if [[ "$disk" == "$sha" ]]; then ok "${sha:0:12}  $path"
    else warn "MISMATCH $path"; bad=$((bad+1)); fi
  done < <(sqlv "$PROD_DB" "SELECT DISTINCT raw_path, raw_sha256 FROM public.weather_values
                            WHERE last_seen_run_id = $run ORDER BY 1;")
  (( n > 0 )) || warn "run $run has no live cells (not published?)"
  (( bad == 0 ))
}

step_trace() {
  say "Step 4 (B) — trace one live value to its source bytes"
  local pub row city valid riyadh value rpath rsha ptr host disk raw
  pub="$(sqlv "$PROD_DB" "$(q_latest_pub false)")"
  [[ -n "$pub" ]] || die "no production publication"
  sql "$PROD_DB" "SELECT $pub AS run, count(*) AS live_cells,
         count(DISTINCT (city_id, valid_at)) AS city_hours
    FROM public.weather_values WHERE last_seen_run_id = $pub;"

  row="$(sqlv "$PROD_DB" "SELECT c.name,
       to_char(w.valid_at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI\"Z\"'),
       to_char(w.valid_at AT TIME ZONE 'Asia/Riyadh', 'YYYY-MM-DD HH24:MI'),
       w.value, w.raw_path, w.raw_sha256, w.json_pointer
     FROM public.weather_values w
     JOIN public.cities c USING (city_id)
     JOIN public.weather_variables v USING (variable_id)
     JOIN public.ingestion_runs r ON r.run_id = w.last_seen_run_id
    WHERE w.last_seen_run_id = $pub AND w.city_id = $TRACE_CITY_ID
      AND v.source_key = '$TRACE_VAR' AND w.valid_at > r.reference_hour
    ORDER BY w.valid_at LIMIT 1;")"
  [[ -n "$row" ]] || die "no live cell for city $TRACE_CITY_ID / $TRACE_VAR"
  IFS='|' read -r city valid riyadh value rpath rsha ptr <<<"$row"
  info "cell: $city / $TRACE_VAR / valid_at $valid (Riyadh $riyadh) = $value   run $pub"
  info "raw_path: $rpath"
  info "pointer : $ptr"

  host="$(resolve_rel "$ART" "$rpath")"
  disk="$(sha256 "$host" | cut -d' ' -f1)"
  if [[ "$disk" == "$rsha" ]]; then ok "sha256 of the file matches the DB (${rsha:0:16}...)"
  else warn "sha256 mismatch: db ${rsha:0:16} / disk ${disk:0:16}"; return 1; fi

  raw="$(json_at "$host" "$ptr")"
  info "value at the pointer in the raw file: $raw   value in DB: $value"
  if python3 -I -c 'import sys; a,b=map(float,sys.argv[1:]); sys.exit(a != b)' "$raw" "$value"; then
    ok "raw value == DB value"
  else warn "raw value differs from the DB value"; return 1; fi
  info "same chain in the UI: Quality & Trace tab -> 'Trace a Displayed Value'"
}

step_history() {
  say "Step 5 (B) — latest-state upsert: no duplicates, history kept"
  local pub
  pub="$(sqlv "$PROD_DB" "$(q_latest_pub false)")"
  run_row "$PROD_DB" "$pub"
  sql "$PROD_DB" "SELECT count(*) AS stored_keys,
         count(*) - count(DISTINCT (city_id, variable_id, valid_at)) AS duplicate_keys,
         count(*) FILTER (WHERE last_seen_run_id = $pub)     AS live_in_run,
         count(*) FILTER (WHERE first_seen_run_id = $pub)    AS new_keys_in_run,
         count(*) FILTER (WHERE last_changed_run_id = $pub
                            AND first_seen_run_id <> $pub)  AS changed_in_run,
         count(*) FILTER (WHERE last_seen_run_id <> $pub)    AS older_hours_kept
    FROM public.weather_values;"
  info "live_in_run = 576 · new keys come from the window moving forward"
  info "same value => last_seen moves, last_changed stays (T03/T04)"
}

step_invalid() {
  say "Step 6 (C) — declared synthetic RH=150 fixture (swm_test only)"
  local user pw prod_before out trun qf checks
  user="${SWM_TEST_DB_USER:-$(setting .env.db PGADMIN_USER)}"; user="${user:-postgres}"
  if [[ "$user" == swm_writer ]]; then pw="$(setting .env.db SWM_WRITER_PASSWORD)"
  else pw="$(setting .env.db POSTGRES_PASSWORD)"; fi
  [[ -n "$pw" ]] || die "no password for $user in .env.db"
  prod_before="$(sqlv "$PROD_DB" "$(q_latest_pub false)")"
  # The image leaves out tests/ and docs/evidence/ (.dockerignore), but
  # demo-invalid reads its fixtures there: mount them read-only from this checkout.
  [[ -f tests/fixtures/generated/humidity-150.json && -f docs/evidence/a03-bootstrap.json ]] \
    || die "fixtures missing: tests/fixtures/generated/ or docs/evidence/a03-bootstrap.json"

  printf '%s$ docker run --rm --network %s --env RUN_MODE=test --env DB_NAME=%s ... %s python -m weather_project.cli demo-invalid --target test%s\n' \
    "$c_dim" "$NET" "$TEST_DB" "$IMAGE" "$c_off"
  out="$(DB_PASSWORD="$pw" docker run --rm --network "$NET" --user "$HOST_UID:$HOST_GID" \
    --env DB_PASSWORD --env "DB_HOST=$DB_CTR" --env "DB_NAME=$TEST_DB" --env "DB_USER=$user" \
    --env RUN_MODE=test --mount "type=bind,src=$ART,dst=/data" \
    --mount "type=bind,src=$ROOT/tests/fixtures,dst=/app/tests/fixtures,readonly" \
    --mount "type=bind,src=$ROOT/docs/evidence,dst=/app/docs/evidence,readonly" \
    "$IMAGE" python -m weather_project.cli demo-invalid --target test)" \
    || { warn "demo-invalid failed — failure plan F6"; return 1; }
  # Expected result, the same contract demo_invalid.py enforces:
  # baseline published 576/0, invalid published_with_quarantine 575/1.
  trun="$(printf '%s' "$out" | python3 -I -c 'import json,sys
d=json.load(sys.stdin); b=d["baseline"]; v=d["invalid"]
for k,r in (("baseline",b),("invalid",v)):
    print("   %-8s run %s: %s  accepted=%s rejected=%s" % (k, r["run_id"], r["status"], r["accepted_cells"], r["rejected_cells"]), file=sys.stderr)
ok = (b["status"],b["accepted_cells"],b["rejected_cells"]) == ("published",576,0) \
 and (v["status"],v["accepted_cells"],v["rejected_cells"]) == ("published_with_quarantine",575,1)
print(v["run_id"] if ok else "")')"
  [[ -n "$trun" ]] || { warn "result is not baseline 576/0 then invalid 575/1"; return 1; }
  run_row "$TEST_DB" "$trun"

  qf="$(find "$ART/test/quarantine" -path "*/run_id=$trun/*" -name rejected.jsonl -print -quit 2>/dev/null || true)"
  if [[ -n "$qf" ]]; then
    info "quarantine record: ${qf#"$ART"/}"
    python3 -I -c 'import json,sys
for line in list(open(sys.argv[1], encoding="utf-8"))[:2]:
    print(json.dumps(json.loads(line), ensure_ascii=False, indent=1))' "$qf"
  else warn "no rejected.jsonl found for test run $trun"; return 1; fi

  sql "$TEST_DB" "SELECT v.source_key, count(*) AS cells_in_run
    FROM public.weather_values w JOIN public.weather_variables v USING (variable_id)
   WHERE w.last_seen_run_id = $trun GROUP BY 1 ORDER BY 1;"
  checks="$(sqlv "$TEST_DB" "SELECT count(*) FILTER (WHERE last_seen_run_id = $trun),
         count(*) FILTER (WHERE variable_id = 2 AND value > 100)
    FROM public.weather_values;")"
  info "current cells | humidity > 100 stored: $checks   (expected 575|0)"
  [[ "$checks" == "575|0" ]] || { warn "swm_test check failed"; return 1; }

  if [[ "$(sqlv "$PROD_DB" "$(q_latest_pub false)")" == "$prod_before" ]]; then
    ok "production publication unchanged (run $prod_before)"
  else warn "production publication changed during the test step"; return 1; fi
  printf '%s\n' "$trun" > "$LOG_DIR/.last-invalid-run"
}

step_dashboard() {
  say "Step 7 (D) — dashboard and the SQL behind it"
  # The step counts as passed only if the dashboard itself answers; the SQL
  # table below is the F5 fallback, not a substitute.
  local opened=0
  if curl -fsS -m 5 "$DASH_URL/_stcore/health" >/dev/null 2>&1 \
     && curl -fsS -m 5 -o /dev/null "$DASH_URL/" 2>/dev/null; then
    opened=1; ok "dashboard opens at $DASH_URL"
    info "open $DASH_URL : change 'Cities', then the time period; then the Heat Alert panel"
  else
    warn "dashboard did NOT open at $DASH_URL — failure plan F5 (the SQL below is the fallback)"
  fi
  sql "$PROD_DB" "SELECT city_name AS city, run_id AS run, threshold_c,
         available_hours || '/' || expected_hours AS coverage,
         hot_hours,
         to_char(first_exceedance AT TIME ZONE 'Asia/Riyadh', 'MM-DD HH24:MI') AS first_exceed_riyadh,
         round(max_temperature::numeric, 1) AS max_c, city_rank
    FROM public.v_city_summary ORDER BY city_rank NULLS LAST, city_name;"
  if (( opened == 0 )); then
    warn "step 7 FAILED: the SQL answered, but the dashboard did not open"
    return 1
  fi
  info "pick ONE number on screen and match it in this table (same run id)"
}

step_resume() {
  say "Step 9 (A) — restart the hourly collector loop"
  container_exists "$LOOP_CTR" || { warn "$LOOP_CTR does not exist — sudo bash scripts/start-local.sh --collect-loop"; return 1; }
  container_running "$LOOP_CTR" && ok "$LOOP_CTR already running" || show docker start "$LOOP_CTR"
  # The loop must still be up a few seconds later (not crash-looping).
  sleep 8
  if ! container_running "$LOOP_CTR"; then
    warn "$LOOP_CTR stopped again:"; docker logs --tail 15 "$LOOP_CTR" 2>&1 || true
    return 1
  fi
  rm -f "$PAUSED_MARK"
  show docker ps -a --filter "name=$NAME_RE" --format 'table {{.Names}}\t{{.Status}}'
  info "last loop output:"; docker logs --tail 4 "$LOOP_CTR" 2>&1 | sed 's/^/   /' || true
  ok "$LOOP_CTR is running; it checks the current hour and then waits for the next one"
}

step_invalid_twice() {
  say "Rehearsal check — step 6 twice on the same $TEST_DB"
  local first second
  "$BASH" "$SELF" __step step_invalid || return 1
  first="$(cat "$LOG_DIR/.last-invalid-run")"
  "$BASH" "$SELF" __step step_invalid || return 1
  second="$(cat "$LOG_DIR/.last-invalid-run")"
  [[ "$second" != "$first" ]] || { warn "second run did not create a new test run"; return 1; }
  ok "demo-invalid passed twice on the same $TEST_DB (test runs $first, then $second)"
}

# ---------------------------------------------------------------- runner ---
# Each step runs in a child bash so `set -e` stays active inside it while
# Ctrl-C still reaches it.
SUMMARY=""
run_step() {
  local t0=$SECONDS rc=0 result
  "$BASH" "$SELF" __step "$2" || rc=$?
  case "$rc" in
    0) result=ok; info "[$1 done in $((SECONDS - t0)) s]" ;;
    3) result=no-new-publication; warn "[$1: no new publication after $((SECONDS - t0)) s] — runbook F1/F2" ;;
    *) result=failed; warn "[$1 failed, exit $rc, after $((SECONDS - t0)) s] — runbook fallback" ;;
  esac
  SUMMARY+="$1"$'\t'"$result"$'\t'"$((SECONDS - t0))"$'\n'
  return "$rc"
}

rehearsal_only() {
  [[ "$INSTANCE" != swm || "${SWM_ALLOW_DEFAULT_INSTANCE:-0}" == 1 ]] \
    || die "'$1' is for rehearsals: run it from a separate working copy with SWM_INSTANCE=swm-rehearsal (runbook section 5)"
  local shared; shared="$(shared_artifacts_users)"
  [[ -z "$shared" ]] || die "artifacts/ is shared with: $shared — use a separate working copy"
}

usage() { awk 'NR > 1 && /^set -/ {exit} NR > 1 {sub(/^# ?/, ""); print}' "$SELF"; }

main() {
  local cmd="${1:-}"
  if [[ "$cmd" == "__step" ]]; then
    trap 'rc=$? cmd=$BASH_COMMAND; if [ "$rc" -ne 3 ]; then warn "stopped (exit $rc) at: $cmd"; fi' ERR
    "$2"; exit 0
  fi
  [[ -n "$cmd" && "$cmd" != -h && "$cmd" != --help ]] || { usage; exit 0; }
  case "$cmd" in
    preflight|isolation|1|stack|2|collect|3|run|4|trace|5|history|6|invalid|7|dashboard|9|resume|all|invalid-twice) ;;
    *) usage; exit 2 ;;
  esac

  mkdir -p "$LOG_DIR"
  local log="$LOG_DIR/$(date -u +%Y%m%dT%H%M%SZ)_${cmd}.log"
  [[ -n "${SUDO_UID:-}" ]] && chown "$HOST_UID:$HOST_GID" "$ROOT/evidence" "$LOG_DIR" 2>/dev/null || true
  exec > >(tee -a "$log") 2>&1
  trap '[[ -n "${SUDO_UID:-}" ]] && chown "$HOST_UID:$HOST_GID" "$LOG_DIR"/* 2>/dev/null; true' EXIT
  info "demo.sh $cmd | utc=$(utc) | instance=$INSTANCE | commit=$(git rev-parse --short=12 HEAD 2>/dev/null || echo n/a)"

  case "$cmd" in
    preflight)   cmd_preflight ;;
    isolation)   cmd_isolation ;;
    1|stack)     run_step "1 stack" step_stack ;;
    2|collect)   run_step "2 collect" step_collect ;;
    3|run)       run_step "3 run" step_run ;;
    4|trace)     run_step "4 trace" step_trace ;;
    5|history)   run_step "5 history" step_history ;;
    6|invalid)   run_step "6 invalid" step_invalid ;;
    7|dashboard) run_step "7 dashboard" step_dashboard ;;
    9|resume)    run_step "9 resume" step_resume ;;
    invalid-twice)
      rehearsal_only invalid-twice
      run_step "6 invalid x2" step_invalid_twice ;;
    all)
      rehearsal_only all
      local t_all=$SECONDS s failed=0
      trap 'warn "interrupted — restarting the loop"; "$BASH" "$SELF" __step step_resume; exit 130' INT
      for s in "1 stack:step_stack" "2 collect:step_collect" "3 run:step_run" \
               "4 trace:step_trace" "5 history:step_history" "6 invalid:step_invalid" \
               "7 dashboard:step_dashboard"; do
        run_step "${s%%:*}" "${s##*:}" || failed=1
        pause
      done
      run_step "9 resume" step_resume || failed=1
      trap - INT
      say "rehearsal finished in $((SECONDS - t_all)) s (target: 5-minute live demonstration = 300 s)"
      printf 'step\tresult\tseconds\n%s' "$SUMMARY" | tee "${log%.log}_summary.tsv" | { column -t -s $'\t' 2>/dev/null || cat; } | sed 's/^/   /'
      return "$failed"
      ;;
  esac
}

main "$@"
