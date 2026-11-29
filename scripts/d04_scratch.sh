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
# repository's sql/ files, and writes evidence/E-D04-sql-<scenario>.txt.
# The passwords below exist only inside this throwaway local container.
set -euo pipefail

CONTAINER=swm-d04-scratch
PORT=55440
ADMIN_PASSWORD=REDACTED_LOCAL_TEST_PASSWORD
READER_PASSWORD=REDACTED_LOCAL_TEST_PASSWORD
IMAGE=postgres:17

cd "$(dirname "$0")/.."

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

case "${1:-}" in
start)
    if docker ps -a --format '{{.Names}}' | grep -qx "$CONTAINER"; then
        docker start "$CONTAINER" >/dev/null
    else
        docker run -d --name "$CONTAINER" -e POSTGRES_PASSWORD="$ADMIN_PASSWORD" \
            -p "127.0.0.1:$PORT:5432" "$IMAGE" >/dev/null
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
    docker exec "$CONTAINER" psql -U postgres -q -v ON_ERROR_STOP=1 -c \
        "DO \$\$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'swm_reader') THEN
           CREATE ROLE swm_reader LOGIN PASSWORD '$READER_PASSWORD'; END IF; END \$\$;"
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
        echo "Recorded UTC: $(date -u +%Y-%m-%dT%H:%M:%SZ) | commit: $(git rev-parse HEAD)"
        echo
        echo "### B06 v_city_summary"
        echo "SELECT city_id, city_name, run_id, threshold_c, available_hours, hot_hours,
                     first_exceedance, max_temperature, comparable_cities, city_rank
              FROM v_city_summary ORDER BY city_id;" | psql_admin "$db" -c "SET TIME ZONE 'UTC'" -f -
        echo "### Independent checks: sql/checks_d04_heat.sql"
        psql_admin "$db" -v run_id="$run_id" < sql/checks_d04_heat.sql
    } > "$out" 2>&1
    echo "== evidence written: $out"
    echo "== summary:"
    grep -A6 "rank_mismatches" "$out" | head -4
    grep -A3 "published_cells" "$out" | head -3
    ;;
dashboard)
    name=${2:-}
    run_id_for "$name" >/dev/null
    echo "DB_HOST=127.0.0.1 DB_PORT=$PORT DB_NAME=swm_d04_$name DB_USER=swm_reader" \
         "DB_PASSWORD=$READER_PASSWORD streamlit run dashboard/app.py"
    ;;
stop)
    docker rm -f "$CONTAINER"
    ;;
*)
    sed -n '2,13p' "$0"
    exit 2
    ;;
esac
