#!/usr/bin/env bash
set -euo pipefail

# Preserve the one-cycle default and start periodic collection explicitly.
mode="${1:---collect-once}"
case "$mode" in
    --collect-once|--collect-loop|--db-only) ;;
    --help|-h)
        printf '%s\n' 'Usage: scripts/start-local.sh [--collect-once | --collect-loop | --db-only]' \
            'Optional: SWM_INSTANCE (default swm), SWM_DASHBOARD_PORT (default 8501).'
        exit 0
        ;;
    *) printf 'Unknown option: %s\n' "$mode" >&2; exit 2 ;;
esac

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$root"

instance="${SWM_INSTANCE:-swm}"
dashboard_port="${SWM_DASHBOARD_PORT:-8501}"
db="$instance-db"
network="$instance-net"
volume="$instance-pgdata"
app_image="$instance-app:a05"
db_image='postgres:17-bookworm@sha256:837bed18782820fe967067cb5328b02b0d9992c1be9a37ee0c9c492cfc03af3b'
db_file=.env.db
artifacts="$root/artifacts"

fail() {
    printf '%s\n' "$*" >&2
    exit 1
}

setting() {
    if [[ -f "$1" ]]; then
        awk -v key="$2" 'index($0,key "=")==1 {
            sub(/\r$/, ""); value=substr($0,length(key)+2)
        } END {print value}' "$1"
    fi
}

require_password() {
    [[ -n "$1" && "$1" != change_me_* ]] || fail "Set $2 in the local environment file."
}

exists() {
    docker container inspect "$1" >/dev/null 2>&1
}

running() {
    [[ "$(docker container inspect --format '{{.State.Running}}' "$1")" == true ]]
}

networked() {
    [[ "$(docker container inspect \
        --format "{{if index .NetworkSettings.Networks \"$network\"}}yes{{end}}" "$1")" == yes ]]
}

ensure_db_container() {
    if ! docker network inspect "$network" >/dev/null 2>&1; then
        docker network create --driver bridge "$network" >/dev/null
    fi
    if ! docker volume inspect "$volume" >/dev/null 2>&1; then
        docker volume create "$volume" >/dev/null
    fi

    if exists "$db"; then
        local mount address
        mount="$(docker container inspect --format \
            '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Type}}:{{.Name}}{{end}}{{end}}' "$db")"
        [[ "$mount" == "volume:$volume" ]] || fail "$db does not use the approved PostgreSQL data volume."
        while IFS= read -r address; do
            [[ -z "$address" || "$address" == host:127.0.0.1 || "$address" == host:::1 ]] \
                || fail "$db has a host port published beyond loopback."
        done < <(docker container inspect --format \
            '{{range .HostConfig.PortBindings}}{{range .}}{{printf "host:%s\n" .HostIp}}{{end}}{{end}}' "$db")
        if ! networked "$db"; then
            docker network connect "$network" "$db"
        fi
        if ! running "$db"; then
            docker start "$db" >/dev/null
        fi
    else
        [[ -z "$(docker ps -q --filter "volume=$volume")" ]] \
            || fail "The PostgreSQL volume is already mounted by a running container."
        POSTGRES_PASSWORD="$admin_password" docker run -d --name "$db" --network "$network" \
            --env "POSTGRES_USER=$admin_user" --env POSTGRES_PASSWORD --env POSTGRES_DB=swm \
            --mount "source=$volume,target=/var/lib/postgresql/data" "$db_image" >/dev/null
    fi
}

wait_for_db() {
    local attempt
    for ((attempt = 1; attempt <= 30; attempt++)); do
        if docker exec "$db" pg_isready -q -h 127.0.0.1 -U "$admin_user" -d postgres; then
            return
        fi
        sleep 1
    done
    fail "$db did not become ready within 30 attempts."
}

db_sql() {
    PGPASSWORD="$admin_password" SWM_WRITER_PASSWORD="$writer_password" \
        SWM_READER_PASSWORD="$reader_password" docker exec -i \
        --env PGPASSWORD --env SWM_WRITER_PASSWORD --env SWM_READER_PASSWORD "$db" \
        psql -X -qAt -h 127.0.0.1 -U "$admin_user" -v ON_ERROR_STOP=1 "$@"
}

table_count() {
    db_sql -d "$1" -c "SELECT count(*) FROM pg_tables WHERE schemaname='public'
        AND tablename IN ('cities','weather_variables','weather_values','ingestion_runs')"
}

configure_runtime_roles() {
    db_sql -d postgres --single-transaction -f - <<'SQL'
\getenv writer_password SWM_WRITER_PASSWORD
\getenv reader_password SWM_READER_PASSWORD

SELECT 'CREATE ROLE swm_writer LOGIN' WHERE NOT EXISTS (
    SELECT 1 FROM pg_roles WHERE rolname = 'swm_writer'
)
\gexec
SELECT 'CREATE ROLE swm_reader LOGIN' WHERE NOT EXISTS (
    SELECT 1 FROM pg_roles WHERE rolname = 'swm_reader'
)
\gexec

ALTER ROLE swm_writer LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT PASSWORD :'writer_password';
ALTER ROLE swm_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT PASSWORD :'reader_password';
SQL
}

load_base_schema() {
    local database="$1" schema_hash
    schema_hash="$(sha256sum sql/001_schema.sql | cut -d ' ' -f 1)"
    {
        cat sql/001_schema.sql sql/002_seed_variables.sql
        printf '%s\n' \
            'CREATE TABLE public.swm_schema_version (' \
            '    version integer PRIMARY KEY, schema_sha256 char(64) NOT NULL,' \
            '    installed_at timestamptz NOT NULL DEFAULT now());' \
            "INSERT INTO public.swm_schema_version(version, schema_sha256) VALUES (1, '$schema_hash');"
        cat <<'SQL'
GRANT CONNECT ON DATABASE :"DBNAME" TO swm_writer, swm_reader;
GRANT USAGE ON SCHEMA public TO swm_writer, swm_reader;
GRANT SELECT ON public.cities, public.weather_variables TO swm_writer;
GRANT SELECT, INSERT, UPDATE ON public.ingestion_runs, public.weather_values TO swm_writer;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO swm_writer;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO swm_reader;
SQL
    } | db_sql -d "$database" --single-transaction -f -
}

initialize_if_empty() {
    local tables
    tables="$(table_count swm)"
    if [[ "$tables" == 4 ]]; then
        return
    fi
    [[ "$tables" == 0 ]] || fail "swm has a partial B02 schema. Check the database before initialization."
    require_password "$writer_password" SWM_WRITER_PASSWORD
    require_password "$reader_password" SWM_READER_PASSWORD

    db_sql -d postgres <<'SQL'
SELECT 'CREATE DATABASE swm_test' WHERE NOT EXISTS (
    SELECT 1 FROM pg_database WHERE datname = 'swm_test'
)
\gexec
SQL
    tables="$(table_count swm_test)"
    [[ "$tables" == 0 || "$tables" == 4 ]] \
        || fail "swm_test has a partial B02 schema. Check the database before initialization."

    configure_runtime_roles
    if [[ "$tables" == 0 ]]; then
        load_base_schema swm_test
    fi
    load_base_schema swm
    printf '%s\n' 'Initialized the B02 schemas and service roles.'
}

start_app_container() {
    local name="$1"
    shift
    if exists "$name"; then
        local container_id current_image current_manifest archived_name
        container_id="$(docker container inspect --format '{{.Id}}' "$name")"
        [[ "$(docker container inspect --format '{{index .Config.Labels "org.saudi-weather-monitor.service"}}' "$container_id")" == "$name" ]] \
            || fail "$name already exists with a different configuration."
        current_image="$(docker container inspect --format '{{.Image}}' "$container_id")"
        # The index may change when BuildKit adds a new provenance attestation.
        current_manifest="$(docker container inspect \
            --format '{{with .ImageManifestDescriptor}}{{.Digest}}{{end}}' "$container_id" 2>/dev/null || true)"
        if [[ "$current_image" == "$app_image_id" || \
            ( -n "$app_manifest_id" && "$current_manifest" == "$app_manifest_id" ) ]]; then
            if running "$container_id"; then
                printf '%s is already running.\n' "$name"
            else
                docker start "$container_id" >/dev/null
                printf 'Started %s.\n' "$name"
            fi
            return
        fi
        if running "$container_id"; then
            fail "$name is running with a different image. Stop it before changing images."
        fi
        archived_name="$name-previous-${container_id:0:12}"
        docker rename "$container_id" "$archived_name"
        printf 'Kept previous container and logs as %s.\n' "$archived_name"
    fi

    docker run -d --name "$name" --network "$network" --user "$app_user" \
        --label "org.saudi-weather-monitor.service=$name" "$@" >/dev/null
    printf 'Started %s.\n' "$name"
}

[[ "$instance" =~ ^[a-z][a-z0-9-]{0,30}$ ]] || fail 'SWM_INSTANCE must be a lowercase Docker name starting with a letter.'
[[ "$dashboard_port" =~ ^[1-9][0-9]{0,4}$ ]] && (( dashboard_port <= 65535 )) \
    || fail 'SWM_DASHBOARD_PORT must be a port from 1 to 65535.'
command -v docker >/dev/null 2>&1 || fail 'Docker is required.'
docker info --format '{{.ServerVersion}}' >/dev/null || fail 'Docker is unavailable to this user.'
[[ -f "$db_file" ]] || fail 'Set local database credentials using .env.db.example.'
admin_user="$(setting "$db_file" PGADMIN_USER)"
admin_user="${admin_user:-postgres}"
admin_password="$(setting "$db_file" POSTGRES_PASSWORD)"
writer_password="$(setting "$db_file" SWM_WRITER_PASSWORD)"
reader_password="$(setting "$db_file" SWM_READER_PASSWORD)"
require_password "$admin_password" POSTGRES_PASSWORD

ensure_db_container
wait_for_db
server_version="$(db_sql -d postgres -c 'SHOW server_version_num')"
[[ "$server_version" =~ ^17[0-9]{4}$ ]] || fail "Expected PostgreSQL 17 on $db."
initialize_if_empty
printf '%s is ready on %s using %s.\n' "$db" "$network" "$volume"

if [[ "$mode" == --db-only ]]; then
    exit 0
fi

host_uid="${SUDO_UID:-$(id -u)}"
host_gid="${SUDO_GID:-$(id -g)}"
app_user="$host_uid:$host_gid"
if [[ ! -d "$artifacts" ]]; then
    install -d -m 0750 -o "$host_uid" -g "$host_gid" "$artifacts"
fi

revision="$(git rev-parse HEAD)"
if [[ -n "$(git status --porcelain)" ]]; then
    revision="$revision-dirty"
fi
docker build --tag "$app_image" --build-arg "SWM_CODE_REVISION=$revision" "$root"
app_image_id="$(docker image inspect --format '{{.Id}}' "$app_image")"
app_platform="$(docker image inspect \
    --format '{{.Os}}/{{.Architecture}}{{with .Variant}}/{{.}}{{end}}' "$app_image")"
app_manifest_id="$(docker image inspect --platform "$app_platform" \
    --format '{{.Id}}' "$app_image" 2>/dev/null || true)"

if [[ "$(db_sql -d swm -c 'SELECT count(*) FROM public.cities')" == 0 ]]; then
    # Initialize A03 city references through the existing bootstrap function.
    DB_PASSWORD="$admin_password" docker run --rm --name "$instance-bootstrap" --network "$network" \
        --user "$app_user" --env DB_PASSWORD --env "DB_HOST=$db" --env "SWM_ADMIN_USER=$admin_user" \
        --mount "type=bind,src=$artifacts,dst=/data" "$app_image" python -c '
import json
import os
from pathlib import Path

import psycopg
from weather_project.bootstrap import bootstrap_cities
from weather_project.settings import load_settings

with psycopg.connect(host=os.environ["DB_HOST"], dbname="swm", user=os.environ["SWM_ADMIN_USER"],
                     password=os.environ["DB_PASSWORD"], autocommit=True) as connection:
    result = bootstrap_cities(connection, load_settings(), Path.cwd(), os.environ["CODE_REVISION"])
print(json.dumps(result))
'
fi

# The analytics views use A03 provenance columns and the B02 reader role.
db_sql -d swm --single-transaction -f - < sql/003_views.sql

collector_password="$(setting .env.collector DB_PASSWORD)"
collector_password="${collector_password:-$writer_password}"
require_password "$collector_password" 'DB_PASSWORD (.env.collector) or SWM_WRITER_PASSWORD (.env.db)'
collector_options=()
for key in FORECAST_HOURS HTTP_CONNECT_TIMEOUT_SECONDS HTTP_READ_TIMEOUT_SECONDS \
    MAX_HTTP_ATTEMPTS API_INTERNAL_DAILY_BUDGET API_INTERNAL_HOURLY_BUDGET \
    ALERT_VARIABLE_ID ALERT_THRESHOLD_C COLLECTION_INTERVAL_SECONDS; do
    value="$(setting .env.collector "$key")"
    if [[ -n "$value" ]]; then
        collector_options+=(--env "$key=$value")
    fi
done

collector_name="$instance-collector"
if [[ "$mode" == --collect-loop ]]; then
    collector_name="$instance-collector-loop"
    collector_options+=(--stop-timeout 120)
fi

DB_PASSWORD="$collector_password" start_app_container "$collector_name" \
    --env DB_PASSWORD --env "DB_HOST=$db" --env DB_NAME=swm --env DB_USER=swm_writer \
    --env RUN_MODE=production "${collector_options[@]}" \
    --mount "type=bind,src=$artifacts,dst=/data" "$app_image" \
    python -m weather_project.cli "${mode#--}"
if [[ "$mode" == --collect-once ]]; then
    collector_exit="$(docker wait "$collector_name")"
    docker logs --tail 40 "$collector_name"
    [[ "$collector_exit" == 0 ]] || fail "Collection exited with status $collector_exit."
else
    running "$collector_name" || fail "Collector stopped. Check docker logs $collector_name."
    printf 'Follow the collector with docker logs -f %s.\n' "$collector_name"
fi

if [[ ! -f dashboard/app.py ]]; then
    printf '%s\n' 'Dashboard entry point not found: dashboard/app.py.'
    exit 0
fi

dashboard_password="$(setting .env.dashboard DB_PASSWORD)"
dashboard_password="${dashboard_password:-$reader_password}"
require_password "$dashboard_password" 'DB_PASSWORD (.env.dashboard) or SWM_READER_PASSWORD (.env.db)'
DB_PASSWORD="$dashboard_password" start_app_container "$instance-dashboard" \
    --env DB_PASSWORD --env "DB_HOST=$db" --env DB_NAME=swm --env DB_USER=swm_reader \
    --publish "127.0.0.1:$dashboard_port:8501" \
    --mount "type=bind,src=$artifacts,dst=/data,readonly" "$app_image" \
    python -m streamlit run dashboard/app.py --server.address=0.0.0.0 --server.port=8501 \
    --server.headless=true --browser.gatherUsageStats=false
