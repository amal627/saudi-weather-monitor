#!/usr/bin/env bash
# D04 disposable test databases (never swm / swm_test).
#
#   scripts/d04_scratch.sh start                 start container swm-d04-scratch
#   scripts/d04_scratch.sh scenario complete     Makkah 24/24, rank 1/2/3/3     (run_id 2)
#   scripts/d04_scratch.sh scenario incomplete   Makkah 23/24, rank hidden      (run_id 3)
#   scripts/d04_scratch.sh scenario t06          RH=150% quarantined, 575/576   (run_id 3)
#   scripts/d04_scratch.sh dashboard <scenario>  print the command that opens the dashboard
#   scripts/d04_scratch.sh stop                  remove container swm-d04-scratch only
#
# Each scenario gets its own fresh database swm_d04_<scenario>, built from the
# repository's sql/ files, and writes evidence/E-D04-sql-<scenario>.txt with the
# commit it ran on. Evidence is refused when the files that produce it have
# uncommitted changes, so a log can never name an older commit than its code.
#
# Passwords: none are stored in the repository. On first use the script
# generates random ones into a local file outside the repository
# (default ~/.config/swm-d04/scratch.env, mode 600; override with D04_SCRATCH_ENV).
set -euo pipefail

CONTAINER=swm-d04-scratch
PORT=55440
IMAGE=postgres:17
ENV_FILE_SETTING=${D04_SCRATCH_ENV:-${XDG_CONFIG_HOME:-$HOME/.config}/swm-d04/scratch.env}
EVIDENCE_SOURCES="sql tests scripts dashboard"

# Resolve the password-file path BEFORE anything is created: relative to the
# caller's folder, with ~, "..", and symbolic links of existing parents resolved.
ENV_FILE=$(python3 -c 'import os, sys; print(os.path.realpath(os.path.expanduser(sys.argv[1])))' \
           "$ENV_FILE_SETTING")
cd "$(dirname "$0")/.."
REPO_ROOT=$(pwd -P)
case "$ENV_FILE" in
    "$REPO_ROOT"|"$REPO_ROOT"/*)
        echo "Password file must be outside the repository: $ENV_FILE_SETTING -> $ENV_FILE" >&2
        echo "Nothing was created. Unset D04_SCRATCH_ENV or point it outside $REPO_ROOT." >&2
        exit 2 ;;
esac

load_passwords() {
    if [ ! -f "$ENV_FILE" ]; then
        (
            umask 077
            mkdir -p "$(dirname "$ENV_FILE")"
            gen() { python3 -c 'import secrets; print(secrets.token_hex(16))'; }
            {
                echo "# Local passwords for the D04 scratch container. Never commit this file."
                echo "D04_ADMIN_PASSWORD=$(gen)"
                echo "D04_READER_PASSWORD=$(gen)"
            } > "$ENV_FILE"
        )
        echo "== generated local passwords in $ENV_FILE"
    fi
    # shellcheck disable=SC1090
    . "$ENV_FILE"
    : "${D04_ADMIN_PASSWORD:?missing in $ENV_FILE}" "${D04_READER_PASSWORD:?missing in $ENV_FILE}"
}

psql_admin() {  # psql_admin <db> [psql args...]  (SQL from stdin)
    local db=$1; shift
    docker exec -i "$CONTAINER" psql -U postgres -d "$db" -v ON_ERROR_STOP=1 -q "$@"
}

run_id_for() {
    case "$1" in
        complete) echo 2 ;;
        incomplete|t06) echo 3 ;;
        *) echo "Unknown scenario: $1 (use complete, incomplete or t06)" >&2; exit 2 ;;
    esac
}

source_state() {  # prints "clean" or the uncommitted evidence sources
    local changed
    changed=$(git status --porcelain --untracked-files=all -- $EVIDENCE_SOURCES)
    if [ -z "$changed" ]; then echo clean; else echo "$changed"; fi
}

case "${1:-}" in
start)
    load_passwords
    if docker ps -a --format '{{.Names}}' | grep -qx "$CONTAINER"; then
        docker start "$CONTAINER" >/dev/null
    else
        # "-e POSTGRES_PASSWORD" without a value copies it from this process's
        # environment, so the password never appears on the command line.
        POSTGRES_PASSWORD=$D04_ADMIN_PASSWORD docker run -d --name "$CONTAINER" \
            -e POSTGRES_PASSWORD -p "127.0.0.1:$PORT:5432" "$IMAGE" >/dev/null
    fi
    for _ in $(seq 1 30); do
        docker exec "$CONTAINER" pg_isready -U postgres >/dev/null 2>&1 && break
        sleep 1
    done
    docker exec "$CONTAINER" pg_isready -U postgres
    ;;
scenario)
    name=${2:-}
    run_id=$(run_id_for "$name")
    db="swm_d04_$name"
    load_passwords
    state=$(source_state)
    if [ "$state" != clean ] && [ "${D04_ALLOW_DIRTY:-0}" != 1 ]; then
        echo "Uncommitted changes in the files that produce this evidence:" >&2
        echo "$state" >&2
        echo "Commit them first (or set D04_ALLOW_DIRTY=1 for a trial run that is not evidence)." >&2
        exit 1
    fi
    commit=$(git rev-parse HEAD)

    # Reader password is sent on stdin, never as a command-line argument.
    pw_sql=${D04_READER_PASSWORD//\'/\'\'}
    printf '%s\n' \
        "DO \$\$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'swm_reader')" \
        "THEN CREATE ROLE swm_reader LOGIN; END IF; END \$\$;" \
        "ALTER ROLE swm_reader PASSWORD '$pw_sql';" | psql_admin postgres
    docker exec "$CONTAINER" dropdb -U postgres --if-exists "$db"
    docker exec "$CONTAINER" createdb -U postgres "$db"
    files="sql/001_schema.sql sql/002_seed_variables.sql sql/migrations/002_city_provenance.sql
           sql/003_views.sql tests/d04_seed_scratch.sql"
    case "$name" in
        incomplete) files="$files tests/d04_scenario_incomplete.sql" ;;
        t06) files="$files tests/d04_scenario_t06_humidity.sql" ;;
    esac
    for f in $files; do
        echo "== loading $f"
        psql_admin "$db" < "$f"
    done
    echo "GRANT SELECT ON ALL TABLES IN SCHEMA public TO swm_reader;" | psql_admin "$db"

    out="evidence/E-D04-sql-$name.txt"
    {
        echo "D04 scenario: $name | database: $db (disposable, non-test runs) | run_id: $run_id"
        echo "Recorded UTC: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
        echo "Code commit: $commit | evidence sources (${EVIDENCE_SOURCES// /, }): $(
            [ "$state" = clean ] && echo "committed, no local changes" || echo "UNCOMMITTED CHANGES - NOT EVIDENCE")"
        echo
        echo "### B06 v_city_summary"
        echo "SELECT city_id, city_name, run_id, threshold_c, available_hours, hot_hours,
                     first_exceedance, max_temperature, comparable_cities, city_rank
              FROM v_city_summary ORDER BY city_id;" | psql_admin "$db" -c "SET TIME ZONE 'UTC'" -f -
        echo "### Independent checks: sql/checks_d04_heat.sql"
        psql_admin "$db" -v run_id="$run_id" < sql/checks_d04_heat.sql
    } > "$out" 2>&1
    echo "== evidence written: $out (commit ${commit:0:7})"
    echo "== summary:"
    grep -A6 "rank_mismatches" "$out" | head -4
    grep -A3 "published_cells" "$out" | head -3
    ;;
dashboard)
    name=${2:-}
    run_id_for "$name" >/dev/null
    load_passwords >/dev/null
    # Prints a command that reads the password from the local file when it runs;
    # the password itself is never printed.
    echo "set -a; . '$ENV_FILE'; set +a; DB_HOST=127.0.0.1 DB_PORT=$PORT DB_NAME=swm_d04_$name" \
         "DB_USER=swm_reader DB_PASSWORD=\"\$D04_READER_PASSWORD\" streamlit run dashboard/app.py"
    ;;
stop)
    docker rm -f "$CONTAINER"
    ;;
*)
    sed -n '2,18p' "$0"
    exit 2
    ;;
esac
