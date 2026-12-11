# Saudi Weather Monitor

A local data engineering pipeline for hourly forecasts in **Makkah, Jeddah,
Riyadh and Dammam**. Python collects two Open-Meteo datasets, validates and
normalizes the data, publishes it to PostgreSQL, and serves interactive charts
and heat-threshold analytics through Streamlit.

Documentation revised 11 December 2026: a 32-page report and a ten-slide presentation.

![Actual temperature and humidity charts](docs/verification-2026-12-03/screenshots/real-temperature-and-humidity.jpg)

## Start locally

Use Ubuntu or WSL with Docker Engine and Git. Keep an Ubuntu terminal open
while the local stack runs on WSL. The operating host and internet must remain
available for new acquisitions. No hosted database or workflow orchestration
platform is required. GitHub hosts source and documentation only.

```bash
git clone https://github.com/amal627/saudi-weather-monitor.git
cd saudi-weather-monitor
cp .env.db.example .env.db
# Set three distinct local passwords in .env.db. Keep this file private.
sudo bash scripts/start-local.sh --collect-loop
```

Open `http://127.0.0.1:8501` **on the same computer after starting the project**.
`127.0.0.1` always means the device opening the address, so it cannot open this
laptop’s dashboard from a phone or another computer. GitHub publishes the code,
report and captured evidence; it does not host the running dashboard. Remote
reviewers can open the [verified dashboard screenshots](docs/verification-2026-12-03/screenshots/)
and the [report and slides](docs/submission/README.md).

To collect just one batch, use `--collect-once`.
The launcher applies the schema, initializes verified city references, builds
the application and starts the read-only dashboard. Stop local services with
`sudo bash scripts/stop-local.sh`. The local volume and raw files remain.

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

The source history retains the students' original authors and dates.
Release-preparation fixes use a distinct author and do not stand in for
student peer approval or rehearsal evidence. The repository owner is [Amal](https://github.com/amal627). The team supplied
[Alaa](https://github.com/alaamarshad), [Wasan](https://github.com/wasan-alharbi)
and [Shaden](https://github.com/SFabdlgader) as collaborator accounts. Invitations
were sent on 4 December 2026; acceptance is controlled by each invitee.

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


Commit metadata was corrected on 3 December 2026 to remove automatic bot
co-author trailers. On 4 December, academic email addresses containing student
IDs were replaced with the supplied members’ verified GitHub account noreply
addresses. Student names, dates, contributions and application source remain
preserved. Contact fields in public collaboration logs were redacted.
[Original-to-current commit IDs](docs/history/commit-id-map.csv) preserve the
trace from the recorded execution revisions.
