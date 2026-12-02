# Saudi Weather Monitor

Saudi Weather Monitor is a local data engineering project that collects hourly forecasts for Makkah, Jeddah, Riyadh, and Dammam. It uses Open-Meteo's forecast and geocoding datasets to compare the cities and show how many of the next 24 hours exceed the project's heat threshold.

The data design uses a shared 48-hour forecast window for the four cities, with one row per city, hour, and weather variable. PostgreSQL stores forecast times in UTC. The dashboard displays times in Saudi Arabia time and indicates when a result is based on incomplete data.

## Development environment

Ubuntu on WSL 2 and Docker Engine are the verified environment on the primary project computer. Each contributor uses Git in a local working copy. OneDrive is used to exchange bundle files and review evidence.

| Project reference | Purpose |
| --- | --- |
| `docs/environment.md` | Verified environment and Docker test results |
| `docs/contracts.md` | Approved data and interface specifications |
| `config/variables.json` | Weather variable identifiers, source fields, and units |
| `docs/review-log.md` | Reviews, resolved findings, and merge approvals |

## Run the integrated pipeline locally

Use Ubuntu with Docker Engine, Git, and Bash. Run these commands from a clean
checkout of the approved integration source. For a new checkout, copy
`.env.db.example` to `.env.db` and replace the three password placeholders
with distinct local values. The collector and dashboard can use those writer
and reader passwords directly. Keep the actual environment file local.

```bash
sudo -v
sudo -n env SWM_INSTANCE=swm-i01 SWM_DASHBOARD_PORT=18501 \
  bash scripts/start-local.sh --collect-once </dev/null
```

Open <http://127.0.0.1:18501>. The launcher initializes PostgreSQL 17, registers
the four cities, applies the analytics views, runs one forecast cycle, and
starts the dashboard. The instance name gives this checkout its own Docker
containers, network, image, and PostgreSQL volume. Use a separate checkout
for each instance to keep its `artifacts/` directory separate. The default
instance is `swm` and the default dashboard port is `8501`.

The collector log reports the published run and manifest. In the dashboard,
select a city and hour in **Quality & Trace** and verify the archived response
and SQL row match the publication displayed in the chart. The dashboard
connects as `swm_reader` and mounts archived artifacts read-only.

Stop this instance with

```bash
sudo env SWM_INSTANCE=swm-i01 bash scripts/stop-local.sh
```

The PostgreSQL volume and local artifacts are retained for replay and review.

## Run the I01 fixture tests

The app image uses Python 3.12 and the pinned `requirements.lock.txt`.
Archive the committed checkout for testing so the container can read the
reference samples as well as `tests/`.

```bash
(
  set -euo pipefail
  sudo -v
  sudo -n docker build --tag swm-i01-app:a05 \
    --build-arg "SWM_CODE_REVISION=$(git rev-parse HEAD)" .

  i01_fixture_source="$(mktemp -d)"
  git archive HEAD | tar -x -C "$i01_fixture_source"

  sudo -n docker run --rm --user "$(id -u):$(id -g)" \
    --mount "type=bind,src=$i01_fixture_source,dst=/app,readonly" \
    swm-i01-app:a05 bash -c '
      python -m pip install --quiet --disable-pip-version-check \
        --target /tmp/i01-pytest pytest &&
      PYTHONPATH=/tmp/i01-pytest:/app/src \
        python -m pytest -q -p no:cacheprovider tests
    '
)
```

Database tests with explicit opt-in are skipped in this fixture run.
See [I01 integration issues](docs/I01-integration-issues.md) for the
observed results and resolutions.

## Restart, backup, and restore

The I03 exercise verifies persistence after restart and recovery into an
isolated PostgreSQL 17 test database. The I03 handoff includes the synthetic
backup, the checksum manifest, the SQL snapshot, and the peer runner.
The peer runner can be used from macOS with Docker Desktop or Ubuntu/WSL
with Docker. [I03 operations guide](docs/operations.md#i03-restart-backup-and-restore)

## Share the baseline

The baseline is the first shared commit on `main`. After that commit is created, the repository lead runs the following from the project repository:

```sh
git status --short
git rev-parse main
git log -1 --format='%H | %s' main
git bundle create ../saudi-weather-monitor-baseline.bundle main
git bundle verify ../saudi-weather-monitor-baseline.bundle
```

The shared handoff contains the verified bundle and the full baseline commit ID. The bundle contains the committed project files and their Git history. Actual environment credentials, private backups, and runtime data remain local. The committed `.env.*.example` files contain sample values.

## Restore the baseline on another computer

From the directory containing the downloaded bundle, a teammate uses Git to create a local working copy:

```sh
git clone --branch main "./saudi-weather-monitor-baseline.bundle" saudi-weather-monitor
cd saudi-weather-monitor
git rev-parse HEAD
git status --short
```

The restored commit ID must match the baseline commit ID in the handoff. An empty status report indicates that the working copy is clean. The teammate who performs the check records the commit ID and result.

Each contributor sets their own Git name and email inside their working copy. The commands below use example values:

```sh
git config --local user.name "Your Name"
git config --local user.email "your-email@example.com"
```

The chosen name and email become part of the contributor's commit metadata and travel with shared history.

## Exchange and review changes

Each task branch starts from the agreed revision of `main`. The contributor records the full starting commit ID, branch name, summary of changes, and tests run. The review log records the reviewer, findings, verified fixes, and approval.

For example, a contributor can start a database task branch with:

```sh
git rev-parse main
git switch -c member-b-storage main
```

After committing the intended changes, the contributor creates a bundle containing that branch and its history:

```sh
git bundle create ../member-b-storage.bundle member-b-storage
git bundle verify ../member-b-storage.bundle
```

The reviewer or integration lead downloads the bundle beside their local project directory. From inside their repository, they verify it, fetch the branch for review, and inspect the differences:

```sh
git bundle verify ../member-b-storage.bundle
git fetch ../member-b-storage.bundle refs/heads/member-b-storage:refs/heads/review/member-b-storage
git diff main...review/member-b-storage
```

After reviewer approval, the integration lead merges the reviewed branch into a clean working copy of `main`:

```sh
git switch main
git merge --no-ff review/member-b-storage
```

This merge retains the contributors' original commits and author details. The integration lead resolves any conflicts with the contributors, runs the relevant project tests, and records the resulting commit ID. Later handoffs identify the current approved `main` revision so contributors can start from a common version.

## F04 verification evidence

The F04 record consists of the baseline Git log, bundle verification output, and an independent clone check confirming the baseline commit ID. Review and test evidence is recorded when the work takes place.

## References

- [Git documentation — Bundles](https://git-scm.com/docs/git-bundle)
