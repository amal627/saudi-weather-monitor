"""D03 evidence: a NEW published run (B) appears in an already-open dashboard tab, API counter unchanged.

Reader terminal, repo root, same DB_* settings as the dashboard (DB_NAME=swm_test, DB_USER=swm_reader):
  PYTHONPATH=src python scripts/verify_d03_refresh.py --test-mode

Order of events (also written to evidence/E-D03-api-counter.txt):
  1. BEFORE         run id + counter on A.            -> screenshot "refresh-before" (same tab, no F5)
  2. you publish B  in the writer terminal: python scripts/d03_fixture.py publish-b
  3. PUBLISHED      run id B + publish completion time (seconds) from the writer, counter.
  4. AFTER_REFRESH  `--refresh-seconds` (default 25) after the publish completed.
                    -> screenshot "refresh-after": B's run id, new value, last-refresh time, all inside 30 s.
PASS = B is what the reader sees AND counter(AFTER_REFRESH) == counter(PUBLISHED).

Both measurements use the same test database, the same reader connection settings, the same counter query.
Counter scope includes the test runs (is_test = TRUE): the default query sums manifest.request_count of
forecast runs in swm_test, so a count of 0 can no longer come from filtering the test runs out.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "dashboard"))

from weather_project.dashboard_data import dashboard_connection  # noqa: E402
from d03_test_source import check_identity, load_test_snapshot  # noqa: E402

TZ = ZoneInfo("Asia/Riyadh")
PUBLISHED_FILE = ROOT / "evidence" / "d03_published_b.json"
COUNTER_SQL = (
    "SELECT COALESCE(SUM((manifest->>'request_count')::int), 0) AS n "
    "FROM public.ingestion_runs WHERE kind = 'forecast' AND is_test = TRUE"
)


def stamp(epoch=None):
    moment = datetime.fromtimestamp(epoch, TZ) if epoch else datetime.now(TZ)
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def git_commit():
    def git(*args):
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()

    sha = git("rev-parse", "HEAD") or "unknown"
    dirty = bool(git("status", "--porcelain", "--untracked-files=no"))
    return sha + (" (WORKING TREE HAS UNCOMMITTED CHANGES)" if dirty else "")


def read_point(counter_sql):
    """Run id the dashboard sees (test path) + counter, on the same DB identity."""
    run = load_test_snapshot()["selected_run"]
    with dashboard_connection() as conn:
        database, user = check_identity(conn)
        conn.read_only = True
        counter = list(conn.execute(counter_sql).fetchone().values())[0]
    return {"run_id": run["run_id"] if run else None, "counter": counter,
            "database": database, "user": user}


def wait_for_writer_record(run_id, wait=15):
    """The writer saves the completion time right after its commit; wait briefly for it."""
    end = time.time() + wait
    while time.time() < end:
        if PUBLISHED_FILE.exists():
            record = json.loads(PUBLISHED_FILE.read_text(encoding="utf-8"))
            if record.get("b_run_id") == run_id:
                return record
        time.sleep(0.5)
    return None


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--test-mode", action="store_true", help="required: read the synthetic test runs")
    p.add_argument("--counter-sql", default=COUNTER_SQL)
    p.add_argument("--refresh-seconds", type=int, default=25)
    p.add_argument("--timeout", type=int, default=300)
    p.add_argument("--out", default=str(ROOT / "evidence" / "E-D03-api-counter.txt"))
    a = p.parse_args()
    if not a.test_mode:
        raise SystemExit("Refusing to run without --test-mode (the normal path excludes test runs).")
    if os.environ.get("DB_NAME") != "swm_test" or os.environ.get("DB_USER") != "swm_reader":
        raise SystemExit("Refusing to run: DB_NAME must be swm_test and DB_USER swm_reader.")

    before = read_point(a.counter_sql)
    log = ["D03 refresh + API counter verification (test mode)",
           f"Commit tested: {git_commit()}",
           f"Database: {before['database']} | user: {before['user']}",
           f"Counter query: {' '.join(a.counter_sql.split())}",
           f"[{stamp()}] BEFORE         run_id={before['run_id']} api_requests={before['counter']}"]
    print(log[-1], "\n>> Screenshot the refresh-before image NOW (same tab, run A). Do NOT press F5.")
    print(">> Then publish B in the writer terminal: python scripts/d03_fixture.py publish-b")

    deadline = time.time() + a.timeout
    while True:
        seen = read_point(a.counter_sql)
        if seen["run_id"] != before["run_id"]:
            break
        if time.time() > deadline:
            raise SystemExit("No newer published run appeared before the timeout.")
        time.sleep(2)

    record = wait_for_writer_record(seen["run_id"])
    published_epoch = record["completed_epoch"] if record else time.time()
    log.append(f"[{stamp(published_epoch)}] PUBLISHED      run_id={seen['run_id']} "
               f"api_requests={seen['counter']} "
               + ("(publish completion time from the writer)" if record
                  else "(WARNING: writer record missing, time = when this script noticed B)"))
    print(log[-1])

    time.sleep(max(0.0, published_epoch + a.refresh_seconds - time.time()))
    after = read_point(a.counter_sql)
    elapsed = time.time() - published_epoch
    log.append(f"[{stamp()}] AFTER_REFRESH  run_id={after['run_id']} api_requests={after['counter']} "
               f"({elapsed:.0f} s after the publish completed)")
    print(log[-1], "\n>> Screenshot the refresh-after image NOW: run id, new value and last-refresh time visible.")

    ok = (after["run_id"] != before["run_id"] and after["run_id"] == seen["run_id"]
          and after["counter"] == seen["counter"] and elapsed <= 30)
    log += [f"requests added by publishing B (expected 0, B is a local replay): "
            f"{seen['counter'] - before['counter']}",
            f"requests added during the dashboard refresh window: {after['counter'] - seen['counter']}",
            f"counter before = {before['counter']} | counter after = {after['counter']}",
            f"RESULT: {'PASS' if ok else 'FAIL'} (also confirm the after-screenshot shows run "
            f"{seen['run_id']} and its new value, with no page reload)"]
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text("\n".join(log) + "\n", encoding="utf-8")
    print("\n".join(log[-4:]))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
