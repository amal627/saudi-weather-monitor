# Install and run Saudi Weather Monitor

Follow this page from top to bottom. Copy one complete command box at a time.
The **Copy** button appears at the top-right of each box on GitHub.

Supported route: **Windows with Ubuntu on WSL 2**, or **Ubuntu Linux**.
The project uses local Docker containers. Python, PostgreSQL and the dashboard
dependencies are installed inside those containers. An internet connection is
needed to download images and collect weather forecasts. No API key is required
for the documented Open-Meteo educational workload.

| Your starting point | Start here |
| --- | --- |
| Windows, without Ubuntu/WSL | [A. Prepare Windows](#a-prepare-windows-once) |
| An Ubuntu terminal is already available | [B. Install the tools](#b-install-the-tools-once) |
| Docker, Git, curl and OpenSSL already work in Ubuntu | [C. Download and start](#c-download-and-start-the-project) |
| You already completed setup | [Start again](#start-again-later) |

## A. Prepare Windows once

Open **PowerShell as Administrator** and paste:

```powershell
wsl --install -d Ubuntu-24.04
```

Restart Windows if requested. Open **Ubuntu 24.04** from the Start menu and
create the Linux username and password requested on first launch. When a
password is requested, typing is hidden; type it and press Enter.

You can also open that Ubuntu terminal from PowerShell:

```powershell
wsl -d Ubuntu-24.04
```

Every command box below runs in the **Ubuntu terminal**. On an Ubuntu computer,
open Terminal and continue at B.

## B. Install the tools once

Paste this entire box into Ubuntu. It installs Git, curl and OpenSSL, installs
Docker Engine from Docker's official repository when Docker is absent, starts
the Docker service when needed, and runs the small installation check.

```bash
(
  set -euo pipefail
  sudo apt-get update
  sudo apt-get install -y ca-certificates curl git openssl

  if ! command -v docker >/dev/null 2>&1; then
    sudo install -m 0755 -d /etc/apt/keyrings
    sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
      -o /etc/apt/keyrings/docker.asc
    sudo chmod a+r /etc/apt/keyrings/docker.asc
    swm_codename="$(. /etc/os-release; printf '%s' "${UBUNTU_CODENAME:-$VERSION_CODENAME}")"
    printf 'Types: deb\nURIs: https://download.docker.com/linux/ubuntu\nSuites: %s\nComponents: stable\nArchitectures: %s\nSigned-By: /etc/apt/keyrings/docker.asc\n' \
      "$swm_codename" "$(dpkg --print-architecture)" \
      | sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null
    sudo apt-get update
    sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin
  fi

  if ! sudo docker info >/dev/null 2>&1; then
    sudo service docker start
  fi
  sudo docker run --rm hello-world
)
```

Success: the output includes **Hello from Docker!**. Then continue to C.
If Docker Desktop already provides a working Docker connection in Ubuntu,
this block keeps that connection. For a fresh Windows setup, the Docker Engine
route above is sufficient.

## C. Download and start the project

Paste this entire box into Ubuntu. It downloads the project into
`~/saudi-weather-monitor`, creates three random local database passwords on the
first run, builds the containers, collects one real forecast batch and starts
the dashboard. Existing local database settings are preserved.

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

The first image download and build can take several minutes. Wait for:

```text
ok
READY: open http://127.0.0.1:8501 on this computer.
```

Keep `.env.db`: these credentials belong to the database volume created during
setup. The file is ignored by Git. The command prints no generated passwords.

## D. Open the dashboard

On the **same computer**, open **http://127.0.0.1:8501** in a browser. On Windows,
the browser can be Edge or Chrome while the project runs inside Ubuntu/WSL.
Keep an Ubuntu terminal open while using the WSL installation, and keep the
computer awake for further collections.

The page should show a publication, temperature and humidity charts, and city
and time-period filters. A successful batch normally contains **576 values**
for four cities, 48 hours and three variables. The first-run command collects
one batch; enable hourly collection below when you want continuing updates.

`127.0.0.1` points to the device opening the address. Open it on the project
computer. GitHub provides the source, report and recorded screenshots; it does
not host the live dashboard.

## Start again later

Open Ubuntu and paste this box. It reuses the saved settings and database,
collects a fresh batch and brings the dashboard back.

```bash
(
  set -euo pipefail
  cd "${SWM_PROJECT_DIR:-$HOME/saudi-weather-monitor}"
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

## Keep collecting every hour

After the first successful start, paste:

```bash
(
  set -euo pipefail
  cd "${SWM_PROJECT_DIR:-$HOME/saudi-weather-monitor}"
  sudo env SWM_INSTANCE="${SWM_INSTANCE:-swm}" \
    SWM_DASHBOARD_PORT="${SWM_DASHBOARD_PORT:-8501}" \
    bash scripts/start-local.sh --collect-loop
)
```

The collector checks each hourly slot while the computer and Docker remain
available. Keep Ubuntu open on WSL. To see its recent events:

```bash
sudo docker logs --tail 30 "${SWM_INSTANCE:-swm}-collector-loop"
```

## Stop the project

```bash
(
  set -euo pipefail
  cd "${SWM_PROJECT_DIR:-$HOME/saudi-weather-monitor}"
  sudo env SWM_INSTANCE="${SWM_INSTANCE:-swm}" bash scripts/stop-local.sh
)
```

This stops the project containers and keeps the database volume, raw files
and local settings. Use **Start again later** to resume.

## Quick checks

```bash
sudo docker ps --filter "name=^/${SWM_INSTANCE:-swm}-" \
  --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
curl --fail "http://127.0.0.1:${SWM_DASHBOARD_PORT:-8501}/_stcore/health"
```

Expect `swm-db` and `swm-dashboard` to be running, and the health check to return
`ok`. After a one-batch collection, `swm-collector` has finished; **Exited (0)**
is normal for that container. With hourly collection enabled,
`swm-collector-loop` should also be running.

## If a step fails

Stop at the failed step, read its message, and use the matching row below.

| Message or symptom | What to do |
| --- | --- |
| `sudo` asks for a password | Enter the Ubuntu account password created in A. Typing is hidden. |
| `docker: command not found` | Complete B in Ubuntu. |
| Cannot connect to the Docker daemon | Run `sudo service docker start` in Ubuntu and repeat the failed step. With Docker Desktop, start Desktop and enable its Ubuntu WSL integration. |
| A Docker package conflict is reported | Follow the [official Docker conflict-package instructions](https://docs.docker.com/engine/install/ubuntu/#uninstall-old-versions), then repeat B. |
| `destination path ... already exists` | The chosen folder exists but is not a Git checkout. Use the separate demo folder below. |
| `Set POSTGRES_PASSWORD` or another settings error | An existing `.env.db` still has example or incomplete settings. Keep any credentials that belong to an existing database. Use the separate demo setup below for a fresh configuration. |
| Password authentication failed | Restore the `.env.db` that created that database. A separate demo setup below gives you a fresh independent database. |
| Port 8501 is already allocated | Use the separate demo setup below; it opens on port 18501. |
| The API request fails or times out | Check the internet connection, read the collector log below and retry later. A failed collection does not establish a new publication. |
| `curl` cannot reach the dashboard | Wait for C to finish, check the dashboard log below and open the address on the same computer. |
| `fatal: not a git repository` | Download using the Git clone box in C so the launcher can read the source revision. |
| The browser reports a database error | Check the database and dashboard containers and preserve the `.env.db` paired with that database. |

Read recent logs in Ubuntu:

```bash
sudo docker logs --tail 60 "${SWM_INSTANCE:-swm}-collector"
sudo docker logs --tail 60 "${SWM_INSTANCE:-swm}-dashboard"
```

### Use a separate demo folder and port

Paste these three settings into the **same Ubuntu terminal**, then run C again.
This creates a separate project folder, Docker instance and database volume.
The demo opens at **http://127.0.0.1:18501**. Use the same settings before
restart, hourly collection or stop commands when operating this demo instance.

```bash
export SWM_PROJECT_DIR="$HOME/saudi-weather-monitor-demo"
export SWM_INSTANCE=swm-demo
export SWM_DASHBOARD_PORT=18501
```

Use a new folder name if that demo folder already holds settings you need to
preserve. Changing the project copy does not automatically migrate an existing
database to different passwords.

## Installation references

- [Microsoft: install WSL](https://learn.microsoft.com/en-us/windows/wsl/install)
- [Ubuntu: install a specific WSL distribution](https://ubuntu.com/wsl/docs/latest/howto/install-ubuntu-wsl2/)
- [Docker: install Docker Engine on Ubuntu](https://docs.docker.com/engine/install/ubuntu/)
- [Streamlit: Docker deployment and health check](https://docs.streamlit.io/deploy/tutorials/docker)
- [Detailed operations, verification and recovery](operations.md)
