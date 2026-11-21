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
