"""Start the D03 dashboard in TEST MODE with the connection monitor inside the Streamlit process.

Dashboard terminal, repo root (same DB_* settings as before: DB_NAME=swm_test, DB_USER=swm_reader):
  PYTHONPATH=src python scripts/d03_run_dashboard.py            # extra streamlit options may follow

Streamlit is started in THIS process (streamlit.web.cli), so the monitor sees every connection attempt the dashboard
makes. Attempts to the weather service are logged to evidence/d03_net_attempts.log and refused; nothing is sent.
Do not use this launcher for the normal dashboard: it forces D03_TEST_MODE=1.
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import d03_net_monitor as net  # noqa: E402

LOG = ROOT / "evidence" / "d03_net_attempts.log"


def main():
    if os.environ.get("DB_NAME") != "swm_test" or os.environ.get("DB_USER") != "swm_reader":
        raise SystemExit("Refusing to start: DB_NAME must be swm_test and DB_USER swm_reader.")
    os.environ["D03_TEST_MODE"] = "1"

    monitor = net.Monitor(LOG, allowed_hosts=[os.environ.get("DB_HOST", "")])
    monitor.reset()
    monitor.install()
    monitor.probe()
    state = net.summarize(LOG)
    print(f"[d03] connection monitor active (probe recorded: {state['probe_seen']}), log: {LOG}")
    print("[d03] weather-service attempts are logged and refused; no real request is sent.")

    from streamlit.web import cli

    sys.argv = ["streamlit", "run", str(ROOT / "dashboard" / "app.py"),
                "--browser.gatherUsageStats", "false", *sys.argv[1:]]
    cli.main()


if __name__ == "__main__":
    main()
