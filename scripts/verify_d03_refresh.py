"""D03 evidence: a NEW published run (B) appears in an already-open dashboard tab, nothing calls the weather service.

Dashboard terminal (monitored launcher, keeps running):
  PYTHONPATH=src python scripts/d03_run_dashboard.py
Reader terminal, repo root, same DB_* settings (DB_NAME=swm_test, DB_USER=swm_reader):
  PYTHONPATH=src python scripts/verify_d03_refresh.py --test-mode

Order of events (also written to evidence/E-D03-api-counter.txt):
  1. BEFORE         run id A + counters.                      -> screenshot "refresh-before" (same tab, no F5)
  2. you publish B  in the writer terminal: python scripts/d03_fixture.py publish-b
  3. PUBLISHED      run id B + the writer's own publish-completion time + counters.
  4. AFTER_REFRESH  `--refresh-seconds` (default 25) after the publish completed.
                    -> screenshot "refresh-after": B's run id, new value, last-refresh time, all inside 30 s.

Two different counters are logged, on separate lines, and must not be confused:
  fixture counter   SUM(manifest.request_count) of the synthetic test runs. Test data, NOT observed requests.
  observed attempts connection attempts to the weather service made by the Streamlit process itself, recorded by the
                    local monitor in d03_run_dashboard.py (evidence/d03_net_attempts.log). Nothing is sent.

PASS needs ALL of: the writer's publish record for B exists; its A/B ids equal the fixture state; BEFORE shows A,
PUBLISHED and AFTER_REFRESH show B; both counters are identical at BEFORE, PUBLISHED and AFTER_REFRESH; the monitor was
live; zero observed attempts; AFTER_REFRESH is <= 30 s after the writer's completion time. Anything else prints FAIL.
A missing publish record is a FAIL: the time this script noticed B is never used instead.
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
for extra in (ROOT / "dashboard", ROOT / "scripts"):
    sys.path.insert(0, str(extra))

import d03_net_monitor as net  # noqa: E402  (stdlib only)

TZ = ZoneInfo("Asia/Riyadh")
EVIDENCE = ROOT / "evidence"
PUBLISHED_FILE = EVIDENCE / "d03_published_b.json"
STATE_FILE = EVIDENCE / "d03_fixture_state.json"
NET_LOG = EVIDENCE / "d03_net_attempts.log"
COUNTER_SQL = (
    "SELECT COALESCE(SUM((manifest->>'request_count')::int), 0) AS n "
    "FROM public.ingestion_runs WHERE kind = 'forecast' AND is_test = TRUE"
)
MAX_SECONDS = 30


def stamp(epoch=None):
    moment = datetime.fromtimestamp(epoch, TZ) if epoch else datetime.now(TZ)
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def git_commit():
    def git(*args):
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()

    sha = git("rev-parse", "HEAD") or "unknown"
    dirty = bool(git("status", "--porcelain", "--untracked-files=no"))
    return sha + (" (WORKING TREE HAS UNCOMMITTED CHANGES)" if dirty else "")


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def read_point(counter_sql, net_log=NET_LOG):
    """Run id the dashboard sees (test path) + fixture counter + observed attempts, on the same DB identity."""
    from weather_project.dashboard_data import dashboard_connection
    from d03_test_source import check_identity, load_test_snapshot

    run = load_test_snapshot()["selected_run"]
    with dashboard_connection() as conn:
        database, user = check_identity(conn)
        conn.read_only = True
        counter = list(conn.execute(counter_sql).fetchone().values())[0]
    monitor = net.summarize(net_log)
    return {"run_id": run["run_id"] if run else None, "counter": counter,
            "attempts": monitor["weather"], "other_attempts": monitor["other"],
            "monitor_ok": monitor["started"] and monitor["probe_seen"],
            "database": database, "user": user}


def wait_for_writer_record(run_id, wait=15, path=PUBLISHED_FILE):
    """The writer saves its record right after its commit. Returns it only if it is B's own record."""
    end = time.time() + wait
    while True:
        record = read_json(path)
        if record and record.get("b_run_id") == run_id:
            return record
        if time.time() >= end:
            return None
        time.sleep(0.5)


def evaluate(before, published, after, record, state, elapsed, max_seconds=MAX_SECONDS):
    """Pure PASS/FAIL decision. Returns (ok, reasons); reasons is empty only on PASS."""
    reasons = []
    if record is None:
        reasons.append("writer publish record for B is missing or is not B's record "
                       "(no completion time; the time this script noticed B is NOT used)")
    if state is None:
        reasons.append("fixture state is missing")
    if record is not None and state is not None:
        for key in ("a_run_id", "b_run_id"):
            if record.get(key) != state.get(key):
                reasons.append(f"{key} differs: publish record={record.get(key)} fixture state={state.get(key)}")
    a_id = (state or {}).get("a_run_id")
    b_id = (state or {}).get("b_run_id")
    if a_id is None or before["run_id"] != a_id:
        reasons.append(f"BEFORE shows run {before['run_id']}, fixture state says A={a_id}")
    for name, point in (("PUBLISHED", published), ("AFTER_REFRESH", after)):
        if b_id is None or point["run_id"] != b_id:
            reasons.append(f"{name} shows run {point['run_id']}, fixture state says B={b_id}")
    for key, label in (("counter", "fixture counter"), ("attempts", "observed weather-service attempts")):
        values = (before[key], published[key], after[key])
        if len(set(values)) != 1:
            reasons.append(f"{label} not stable: BEFORE={values[0]} PUBLISHED={values[1]} AFTER_REFRESH={values[2]}")
    if not all(p["monitor_ok"] for p in (before, published, after)):
        reasons.append("connection monitor is not live (start the dashboard with scripts/d03_run_dashboard.py)")
    if after["attempts"] > 0:
        reasons.append(f"the dashboard process attempted {after['attempts']} weather-service connection(s)")
    if elapsed is None:
        reasons.append("no publish completion time, so the 30 s limit cannot be checked")
    elif elapsed > max_seconds:
        reasons.append(f"AFTER_REFRESH is {elapsed:.0f} s after the publish, limit {max_seconds} s")
    return not reasons, reasons


def phase_line(name, point, when=None):
    return (f"[{stamp(when)}] {name:<14} run_id={point['run_id']} "
            f"fixture_counter={point['counter']} observed_weather_attempts={point['attempts']}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--test-mode", action="store_true", help="required: read the synthetic test runs")
    p.add_argument("--counter-sql", default=COUNTER_SQL)
    p.add_argument("--refresh-seconds", type=int, default=25)
    p.add_argument("--timeout", type=int, default=300)
    p.add_argument("--out", default=str(EVIDENCE / "E-D03-api-counter.txt"))
    a = p.parse_args()
    if not a.test_mode:
        raise SystemExit("Refusing to run without --test-mode (the normal path excludes test runs).")
    if os.environ.get("DB_NAME") != "swm_test" or os.environ.get("DB_USER") != "swm_reader":
        raise SystemExit("Refusing to run: DB_NAME must be swm_test and DB_USER swm_reader.")

    before = read_point(a.counter_sql)
    log = ["D03 refresh + counter verification (test mode)",
           f"Commit tested: {git_commit()}",
           f"Database: {before['database']} | user: {before['user']}",
           f"Fixture counter query (synthetic test data, NOT observed requests): {' '.join(a.counter_sql.split())}",
           "Observed attempts: connection attempts to the weather service by the Streamlit process, "
           "from the local monitor (evidence/d03_net_attempts.log); nothing is sent.",
           phase_line("BEFORE", before)]
    print(log[-1], "\n>> Screenshot the refresh-before image NOW (same tab, run A). Do NOT press F5.")
    print(">> Then publish B in the writer terminal: python scripts/d03_fixture.py publish-b")

    deadline = time.time() + a.timeout
    while True:
        seen = read_point(a.counter_sql)
        if seen["run_id"] != before["run_id"]:
            break
        if time.time() > deadline:
            log.append("RESULT: FAIL (no newer published run appeared before the timeout)")
            return finish(a.out, log, False)
        time.sleep(2)
    seen_epoch = time.time()

    record = wait_for_writer_record(seen["run_id"])
    published_epoch = record["completed_epoch"] if record else None
    published = read_point(a.counter_sql)
    log.append(phase_line("PUBLISHED", published, published_epoch)
               + (" (time = publish completion recorded by the writer)" if record
                  else " (writer publish record MISSING)"))
    log.append(f"[{stamp(seen_epoch)}] B first visible to the reader (database), "
               + (f"{seen_epoch - published_epoch:.1f} s after the writer finished" if record else "no writer time"))
    print(*log[-2:], sep="\n")

    if record:
        time.sleep(max(0.0, published_epoch + a.refresh_seconds - time.time()))
    after = read_point(a.counter_sql)
    elapsed = time.time() - published_epoch if record else None
    log.append(phase_line("AFTER_REFRESH", after)
               + (f" ({elapsed:.0f} s after the publish completed)" if record else ""))
    print(log[-1], "\n>> Screenshot the refresh-after image NOW: run id, new value and last-refresh time visible.")

    ok, reasons = evaluate(before, published, after, record, read_json(STATE_FILE), elapsed)
    log += [f"fixture counter (test data): BEFORE={before['counter']} PUBLISHED={published['counter']} "
            f"AFTER_REFRESH={after['counter']}",
            f"observed weather-service connection attempts (Streamlit process): BEFORE={before['attempts']} "
            f"PUBLISHED={published['attempts']} AFTER_REFRESH={after['attempts']}",
            f"other non-local connection attempts (monitor, informational): {after['other_attempts']}"]
    log.append(f"RESULT: {'PASS' if ok else 'FAIL'}" + ("" if ok else " - " + "; ".join(reasons))
               + (f" (also confirm the after-screenshot shows run {after['run_id']} and its new value, "
                  "with no page reload)" if ok else ""))
    return finish(a.out, log, ok)


def finish(out, log, ok):
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text("\n".join(log) + "\n", encoding="utf-8")
    print("\n".join(log[-4:]))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
