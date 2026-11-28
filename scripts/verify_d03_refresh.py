"""D03 evidence: a NEW published run appears in an already-open dashboard tab, and the API counter stays constant.

Run from the repo root with the same DB_* settings the dashboard uses (swm_reader, DB swm_test):
  PYTHONPATH=src python scripts/verify_d03_refresh.py --publish-cmd "<command that publishes the next run in swm_test>"

API counter (default) = total HTTP requests recorded by the collector:
  SUM(ingestion_runs.manifest->>'request_count').  Override with --counter-sql if B/A track it elsewhere.

Order of events (written with timestamps to evidence/E-D03-api-counter.txt):
  1. BEFORE         : run id the dashboard sees + counter.        -> screenshot E-D03-refresh-before.png (same tab, no F5)
  2. publish        : --publish-cmd runs, or you publish by hand.
  3. PUBLISHED      : first moment D02 returns a newer run; counter here includes the collector's own requests (baseline).
  4. AFTER_REFRESH  : one full refresh interval later (default 30s > the 20s fragment). -> screenshot E-D03-refresh-after.png
  PASS = newer run id AND counter(AFTER_REFRESH) == counter(PUBLISHED): the dashboard added no API requests.
  Prefer a replay/test publish; a real collect-once raises the counter between BEFORE and PUBLISHED, which is expected
  and is reported separately.
"""
import argparse
import os
import subprocess
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from weather_project.dashboard_data import dashboard_connection, load_dashboard_snapshot

TZ = ZoneInfo("Asia/Riyadh")
COUNTER_SQL = ("SELECT COALESCE(SUM((manifest->>'request_count')::int), 0) AS n "
               "FROM public.ingestion_runs WHERE kind = 'forecast' AND is_test = FALSE")


def now():
    return datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")


def snapshot_run_id():
    run = load_dashboard_snapshot()["selected_run"]  # exactly what the dashboard reads
    return run["run_id"] if run else None


def counter(sql):
    with dashboard_connection() as conn:
        conn.read_only = True
        return list(conn.execute(sql).fetchone().values())[0]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--counter-sql", default=COUNTER_SQL)
    p.add_argument("--publish-cmd")
    p.add_argument("--refresh-seconds", type=int, default=30)
    p.add_argument("--timeout", type=int, default=300)
    p.add_argument("--out", default="evidence/E-D03-api-counter.txt")
    a = p.parse_args()
    if os.environ.get("DB_NAME") != "swm_test":
        raise SystemExit("Refusing to run: DB_NAME must be swm_test.")

    log = ["D03 refresh + API counter verification", f"Database: {os.environ['DB_NAME']}"]
    run_before, c_before = snapshot_run_id(), counter(a.counter_sql)
    log.append(f"[{now()}] BEFORE         run_id={run_before} api_requests={c_before}")
    print(log[-1], "\n>> Screenshot E-D03-refresh-before.png now. Keep this tab open; do NOT press F5.")

    if a.publish_cmd:
        log.append(f"[{now()}] publish command: {a.publish_cmd}")
        subprocess.run(a.publish_cmd, shell=True, check=True)
    else:
        input("Publish the next run in swm_test now, then press Enter... ")

    deadline = time.time() + a.timeout
    while (run_new := snapshot_run_id()) == run_before:
        if time.time() > deadline:
            raise SystemExit("No newer published run appeared before the timeout.")
        time.sleep(2)
    c_published = counter(a.counter_sql)
    log.append(f"[{now()}] PUBLISHED      run_id={run_new} api_requests={c_published}")
    print(log[-1])

    time.sleep(a.refresh_seconds)
    run_after, c_after = snapshot_run_id(), counter(a.counter_sql)
    log.append(f"[{now()}] AFTER_REFRESH  run_id={run_after} api_requests={c_after}")
    print(log[-1], "\n>> Screenshot E-D03-refresh-after.png now (same tab, new run id must already be shown).")

    ok = run_after != run_before and c_after == c_published
    log += [f"requests added by publishing (collector, expected): {c_published - c_before}",
            f"requests added during the {a.refresh_seconds}s dashboard refresh window: {c_after - c_published}",
            f"RESULT: {'PASS' if ok else 'FAIL'} (also confirm the after-screenshot shows run {run_new} without a page reload)"]
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write("\n".join(log) + "\n")
    print("\n".join(log[-3:]))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
