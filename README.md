# Saudi Weather Monitor

A local data engineering pipeline for hourly forecasts in **Makkah, Jeddah,
Riyadh and Dammam**. Python collects two Open-Meteo datasets, validates and
normalizes the data, publishes it to PostgreSQL, and serves interactive charts
and heat-threshold analytics through Streamlit.

**[Install and run — copyable commands](docs/QUICKSTART.md)**

The report contains 42 pages with the architecture, evidence and essential
implementation excerpts. Its appendices cover API requests, validation,
transformation, upserts, atomic publication, dashboard reads, window analytics
and source verification. The complete source and tests are available in this
repository. The presentation contains ten slides.
The [report figures and plotted data](docs/submission/figures/README.md) include
print-readable forecast charts, the local architecture, the ER model and a
recorded source-to-dashboard value trace.

![Actual temperature and humidity charts](docs/verification-2026-12-03/screenshots/real-temperature-and-humidity.jpg)

## Start locally

**First time? Follow the [copy-and-paste installation guide](docs/QUICKSTART.md).**
It covers Windows/WSL, Ubuntu, Docker installation, the first run, restarting,
stopping and common errors. Each command box can be copied as one block.

If Docker, Git, curl and OpenSSL already work in your **Ubuntu terminal**, paste:

```bash
(
  set -euo pipefail
  swm_repo_dir="${SWM_PROJECT_DIR:-$HOME/saudi-weather-monitor}"
  if [ ! -d "$swm_repo_dir/.git" ]; then
    git clone https://github.com/amal627/saudi-weather-monitor.git "$swm_repo_dir"
  fi
  cd "$swm_repo_dir"

  if [ ! -f .env.db ]; then
    umask 077
    swm_admin_secret="$(openssl rand -hex 24)"
    swm_writer_secret="$(openssl rand -hex 24)"
    swm_reader_secret="$(openssl rand -hex 24)"
    printf '%s\n' \
      'POSTGRES_DB=swm' 'POSTGRES_USER=swm_admin' \
      "POSTGRES_PASSWORD=$swm_admin_secret" \
      "SWM_WRITER_PASSWORD=$swm_writer_secret" \
      "SWM_READER_PASSWORD=$swm_reader_secret" \
      'PGADMIN_USER=postgres' 'PGHOST=localhost' 'PGPORT=5432' > .env.db
    chmod 600 .env.db
    printf 'Created local database settings.\n'
  else
    printf 'Keeping existing database settings.\n'
  fi

  if ! sudo docker info >/dev/null 2>&1; then
    sudo service docker start
  fi
  sudo env SWM_INSTANCE="${SWM_INSTANCE:-swm}" \
    SWM_DASHBOARD_PORT="${SWM_DASHBOARD_PORT:-8501}" \
    bash scripts/start-local.sh --collect-once
  swm_url="http://127.0.0.1:${SWM_DASHBOARD_PORT:-8501}"
  curl --fail --silent --show-error --retry 30 --retry-all-errors \
    --retry-delay 2 "$swm_url/_stcore/health"
  printf '\nREADY: open %s on this computer.\n' "$swm_url"
)
```

Wait for `READY`, then open **http://127.0.0.1:8501 on the same computer**.
The command generates local database settings automatically and preserves
existing settings. The [guide](docs/QUICKSTART.md) includes hourly collection
and stop commands. GitHub hosts the source and documented results; the dashboard
runs on your computer.

## What the pipeline demonstrates

| Stage | Implemented behavior |
| --- | --- |
| Generation | Upstream weather models generate forecasts. Geocoding supplies location references. These are two datasets from one provider. |
| Ingestion | Four sequential forecast requests per hourly cycle, cached geocoding, bounded retries, persistent request budgets and raw response archive. |
| Transformation | Nested-array flattening, city enrichment, Pydantic and Pandera contracts, quarantine, idempotent upserts and atomic publication. |
| Serving | PostgreSQL analytical views, temperature and humidity charts, city and time filters, coverage-aware heat indicators and source traces. |

A complete batch contains **4 × 48 × 3 = 576 values**. Four core tables share
six foreign keys. A fifth table records migration versions. The configurable
**40 °C** threshold is an educational project indicator. Forecasts are model
estimates. They are not station observations or official warnings.

## Verified results and source evidence

The local Linux verification recorded **299 passing tests and 15 passing
subtests**, with all database integration flags enabled and no skipped cases.
The real production snapshot accepted **576/576** values and had **zero
duplicate business keys**. A second acquisition advanced all 576 last-seen
references without changing their numeric values. A separate generated
humidity-150 test accepted **575/576**, quarantined one value, and preserved
the production publication.

- [Execution records, exact versions, raw responses and screenshots](docs/verification-2026-12-03/README.md)
- [Architecture, schema and data contracts](docs/contracts.md)
- [Operating and recovery guide](docs/operations.md)
- [Original team Git workflow](docs/team-git-workflow.md)
- [Team charter, task tracker, leadership log and contribution matrix](docs/team-records/)
- [Original author history](https://github.com/amal627/saudi-weather-monitor/commits/main/)
- [Report and presentation](docs/submission/)

The source history retains the students' authorship and dates. The
[task and review records](docs/team-records/README.md) document the completed
work, current report approval and two presentation rehearsals. The repository
owner is [Amal](https://github.com/amal627). Team accounts are
[Alaa](https://github.com/alaamarshad), [Wasan](https://github.com/wasan-alharbi)
and [Shaden](https://github.com/SFabdlgader).

## Run all tests

Start the project once to build its image. Then, from a clean committed
checkout with the example credentials replaced locally:

```bash
sudo bash scripts/verify-all-local.sh
```

The runner creates disposable test clusters on loopback ports 55432–55436.
It refuses to replace existing containers, tests a temporary Git archive,
and removes only its labeled disposable containers. Test containers have
no access to the host Docker socket. The production volume is never a test
target. Set `SWM_TEST_APP_IMAGE` when using a non-default instance image.

## Team

| Member | Primary area |
| --- | --- |
| Amal Mustafa | Sources, collection and local containers |
| Shaden Abdlgader | Database, transformations and SQL analytics |
| Wasan Alharbi | Validation, tests and evidence |
| Alaa Marshad | Dashboard, integration and demonstration |

Every member is responsible for understanding the complete pipeline.
The original records document cross-review beyond these primary roles.

## Data attribution and use

Weather data: [Open-Meteo](https://open-meteo.com/), with the attribution and
[CC BY 4.0 data conditions](https://open-meteo.com/en/licence). Location
reference data comes from [GeoNames through Open-Meteo Geocoding](https://open-meteo.com/en/docs/geocoding-api).
The free API is for non-commercial use. Check the current
[upstream terms](https://open-meteo.com/en/terms) before changing the workload.
Normal hourly operation makes 96 forecast requests per day before retries.
Application budgets count every attempt, including failed requests.


[Recorded-to-current revision IDs](docs/history/commit-id-map.csv) connect the
original execution records to the published source history.
