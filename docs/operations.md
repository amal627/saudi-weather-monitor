# Local collector operations

## Start and check the hourly collector

Run from the repository root in Ubuntu. Prepare the local database and collector
credentials as documented for A05. Keep the persistent database volume and the
project artifacts directory attached.

```bash
sudo bash scripts/start-local.sh --collect-loop
sudo docker ps -a --filter name=swm-collector-loop
sudo docker logs --tail 20 swm-collector-loop
sudo docker exec swm-collector-loop python -m weather_project.cli status
```

`Up` means the collector container is running. Look for `waiting` and
`next_cycle_at` in its JSON log to see the next scheduled wake-up. The `status`
command reports the latest forecast attempt and the latest successful
publication separately. A failed or deferred attempt leaves the previous
publication available. Local loop events persist in
`artifacts/logs/collector-loop.jsonl`, including failures to connect to PostgreSQL.

The loop checks the current hour on startup, then schedules the next UTC hour
by default (`COLLECTION_INTERVAL_SECONDS=3600`). The configured interval can be
longer. Each forecast request uses the current hour's anchor. An earlier
completed or failed attempt for the same hour is skipped. When the host wakes
after missing multiple hours, the loop checks the current hour only.

## Manual collection and shutdown

A manual run is separate and uses the same PostgreSQL session advisory lock.
If the loop owns the lock during collection, the manual command returns
`collector_busy` and sends zero HTTP requests.

```bash
sudo bash scripts/start-local.sh --collect-once
sudo docker stop swm-collector-loop
```

The stop command above stops the hourly collector alone. To stop all project
containers, use `sudo bash scripts/stop-local.sh`. On SIGTERM or SIGINT the
loop stops scheduling new cycles and lets an in-flight cycle finish. Docker
allows up to 120 seconds before forcing a stop. A forced stop closes the
session and rolls back an uncommitted publication.

On restart, the loop acquires the collector lock before marking interrupted
`running` forecasts `abandoned`. A lock held by a live collector prevents
both recovery and HTTP calls from the contender. The shared HTTP ledger in
`artifacts/logs/http-budget.json` keeps attempt history and rate-limit deadlines
across restarts. A saved deadline delays the next cycle. Requests still pass
through the usual per-attempt budget and retry checks.

## Reproduce A06 and T16

Use the project Python environment with `pytest`, from the repository root.
Unit tests use a simulated clock and do not send network requests.

```bash
PYTHONPATH=src python -m pytest -q tests/test_runtime.py -s
```

For T16, the same suite uses a disposable PostgreSQL 17 container on loopback
port 55436 and a synthetic forecast fixture. The spawned child is interrupted
while fetching and then while the publication transaction has uncommitted
writes. The test verifies zero HTTP calls by contenders, preservation of the
previous publication, rollback of the interrupted write, and a successful
publication after recovery. Capture its output in the A06 evidence.

```bash
(
  set -euo pipefail
  a06_password="$(cat /proc/sys/kernel/random/uuid)"
  a06_image="$(awk -F"'" '/^db_image=/{print $2; exit}' scripts/start-local.sh)"
  a06_id="$(sudo docker run -d --rm --name swm-a06-t16 \
    -p 127.0.0.1:55436:5432 -e POSTGRES_DB=swm_test -e POSTGRES_USER=a06_admin \
    -e "POSTGRES_PASSWORD=$a06_password" "$a06_image")"
  trap 'sudo docker stop "$a06_id" >/dev/null' EXIT
  for a06_attempt in {1..30}; do
    if sudo docker exec "$a06_id" pg_isready -q -h 127.0.0.1 -U a06_admin -d swm_test; then
      break
    fi
    sleep 1
  done
  sudo docker exec "$a06_id" pg_isready -q -h 127.0.0.1 -U a06_admin -d swm_test
  sudo docker exec -i "$a06_id" psql -X -U a06_admin -d swm_test \
    -v ON_ERROR_STOP=1 < sql/001_schema.sql
  sudo docker exec -i "$a06_id" psql -X -U a06_admin -d swm_test \
    -v ON_ERROR_STOP=1 < sql/002_seed_variables.sql
  export SWM_A06_TEST_DSN="host=127.0.0.1 port=55436 dbname=swm_test user=a06_admin password=$a06_password"
  PYTHONPATH=src python -m pytest -q tests/test_runtime.py -s
)
```
