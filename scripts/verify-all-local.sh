#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
evidence="${SWM_TEST_EVIDENCE_DIR:-$root/evidence/local-verification}"
app_image="${SWM_TEST_APP_IMAGE:-swm-app:a05}"
mkdir -p "$evidence"
exec > >(tee "$evidence/all-tests.log") 2>&1
test_root="$(mktemp -d /tmp/swm-final-tests.XXXXXX)"
git -C "$root" archive HEAD | tar -x -C "$test_root"
image='postgres:17-bookworm@sha256:837bed18782820fe967067cb5328b02b0d9992c1be9a37ee0c9c492cfc03af3b'
created=()
cleanup() {
  local name
  for name in "${created[@]}"; do
    # Only disposable containers created by this invocation are removed.
    if [[ "$(docker inspect -f '{{index .Config.Labels "swm.verification"}}' "$name" 2>/dev/null || true)" == 'disposable-final-tests' ]]; then
      docker rm -f "$name" >/dev/null || true
    fi
  done
}
trap cleanup EXIT
test_password="$(python3 -c 'import secrets;print(secrets.token_hex(24))')"
start_database() {
  local name="$1" admin="$2" database="$3" port="$4" server_port="$5" purpose="$6"
  if docker inspect "$name" >/dev/null 2>&1; then
    printf 'Refusing to replace an existing container: %s\n' "$name" >&2
    exit 1
  fi
  POSTGRES_PASSWORD="$test_password" docker run -d --name "$name" \
    --label swm.verification=disposable-final-tests --label "swm.purpose=$purpose" \
    --publish "127.0.0.1:$port:$server_port" \
    --tmpfs /var/lib/postgresql/data:rw,size=768m \
    --env POSTGRES_PASSWORD --env POSTGRES_USER=postgres --env "POSTGRES_DB=$database" \
    "$image" -p "$server_port" >/dev/null
  created+=("$name")
  local ready=0
  for attempt in {1..40}; do
    if docker exec "$name" pg_isready -q -U postgres -d "$database" -p "$server_port"; then ready=1;break;fi
    sleep 1
  done
  [[ "$ready" == 1 ]] || { printf 'Test database did not become ready: %s\n' "$name" >&2;exit 1; }
  SWM_TEST_ADMIN_PASSWORD="$test_password" docker exec -i --env SWM_TEST_ADMIN_PASSWORD "$name" \
    psql -Xq -v ON_ERROR_STOP=1 -v "test_admin=$admin" -p "$server_port" -U postgres -d postgres <<'SQL'
\getenv test_password SWM_TEST_ADMIN_PASSWORD
CREATE ROLE :"test_admin" LOGIN SUPERUSER PASSWORD :'test_password';
SQL
  if [[ "$database" == swm ]]; then
    docker exec "$name" psql -Xq -v ON_ERROR_STOP=1 -p "$server_port" -U postgres -d postgres -c 'CREATE DATABASE swm_test;'
  else
    docker exec "$name" psql -Xq -v ON_ERROR_STOP=1 -p "$server_port" -U postgres -d postgres -c 'CREATE DATABASE swm;'
  fi
  cat "$root/sql/001_schema.sql" "$root/sql/002_seed_variables.sql" \
      "$root/sql/migrations/002_city_provenance.sql" \
      "$root/sql/004_readonly_role.sql" "$root/sql/005_database_roles.sql" "$root/sql/003_views.sql" \
    | docker exec -i "$name" psql -Xq -v ON_ERROR_STOP=1 -p "$server_port" -U postgres -d "$database"
  if [[ "$purpose" == b07-synthetic-test ]]; then
    [[ "$(docker inspect -f '{{index .Config.Labels "swm.purpose"}}' "$name")" == b07-synthetic-test ]]
    docker exec "$name" psql -Xq -v ON_ERROR_STOP=1 -p "$server_port" -U postgres -d "$database" \
      -c "COMMENT ON DATABASE swm IS 'swm-b07-synthetic-test';"
  fi
  printf 'Prepared isolated test database: %s on loopback %s\n' "$name" "$port"
}

start_database swm-final-b04-tests b04_admin swm_test 55434 5432 b04-synthetic-test
start_database swm-final-b05-tests b05_admin swm_test 55433 5432 b05-synthetic-test
start_database swm-final-b06-tests b06_admin swm_test 55435 5432 b06-synthetic-test
start_database swm-final-t13-tests b04_t13_admin swm 55432 55432 t13-synthetic-test
start_database swm-b07-snapshot-test b07_admin swm 55436 5432 b07-synthetic-test
# A06 uses a distinct test database and role in the disposable B07 cluster.
# Its existing safety gate pins loopback port 55436; B07 only uses database swm.
SWM_TEST_ADMIN_PASSWORD="$test_password" docker exec -i --env SWM_TEST_ADMIN_PASSWORD swm-b07-snapshot-test \
  psql -Xq -v ON_ERROR_STOP=1 -U postgres -d postgres <<'SQL'
\getenv test_password SWM_TEST_ADMIN_PASSWORD
CREATE ROLE a06_admin LOGIN SUPERUSER PASSWORD :'test_password';
SQL
cat "$root/sql/001_schema.sql" "$root/sql/002_seed_variables.sql" \
    "$root/sql/migrations/002_city_provenance.sql" "$root/sql/004_readonly_role.sql" \
    "$root/sql/005_database_roles.sql" "$root/sql/003_views.sql" \
  | docker exec -i swm-b07-snapshot-test psql -Xq -v ON_ERROR_STOP=1 -U postgres -d swm_test
printf 'Prepared isolated A06 test database: swm_test / a06_admin on loopback 55436\n' 

cat > "$test_root/.env.db" <<EOF
PGHOST=127.0.0.1
PGPORT=55434
PGADMIN_USER=b04_admin
POSTGRES_PASSWORD=$test_password
EOF
chmod 600 "$test_root/.env.db"
export PGPASSWORD="$test_password"
export SWM_B05_TEST_PASSWORD="$test_password"
export SWM_B06_TEST_PASSWORD="$test_password"
export SWM_B07_TEST_PASSWORD="$test_password"
export SWM_A06_TEST_DSN="host=127.0.0.1 port=55436 dbname=swm_test user=a06_admin password=$test_password"

docker run --rm --name swm-final-all-tests --network host --user 0:0 \
  --env PGPASSWORD --env SWM_B05_TEST_PASSWORD --env SWM_B06_TEST_PASSWORD \
  --env SWM_B07_TEST_PASSWORD --env SWM_A06_TEST_DSN \
  --env SWM_B04_INTEGRATION=1 --env SWM_B04_T13_ISOLATED=1 \
  --env SWM_B05_INTEGRATION=1 --env SWM_B06_INTEGRATION=1 --env SWM_B07_INTEGRATION=1 \
  --mount "type=bind,src=$test_root,dst=/app" \
  --mount "type=bind,src=$evidence,dst=/evidence" \
  "$app_image" bash -lc '
set -euo pipefail
python -m pip install --quiet --disable-pip-version-check --target /tmp/swm-test-deps pytest==9.2.0
PYTHONPATH=/tmp/swm-test-deps:/app/src python -m pytest tests -q --tb=short -p no:cacheprovider --junitxml=/evidence/all-tests.xml
'
cp "$test_root/docs/evidence/E-B07-trace.json" "$evidence/verified-test-lineage.json"
cp "$test_root/docs/evidence/E-B07-sql.txt" "$evidence/verified-test-lineage-sql.txt"
printf 'All explicit integration flags were enabled; test credentials were not logged.\n'
