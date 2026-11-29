"""D03 fixture: seed run A, publish run B later, clean up. Three separate manual steps.

Run from the repo root in the WRITER terminal (the admin connection never leaves it):

  export D03_ADMIN_DSN='<local writer DSN for swm_test>'   # variable name only; value stays local
  PYTHONPATH=src python scripts/d03_fixture.py seed-a      # 576 cells, is_test=TRUE, run A
  ... take the filter screenshots and the BEFORE screenshot on A ...
  PYTHONPATH=src python scripts/d03_fixture.py publish-b   # same window, different value, run B
  ... after the evidence is saved ...
  PYTHONPATH=src python scripts/d03_fixture.py cleanup     # only what THIS experiment created, see cleanup()

Fixture helpers (cities, values, run rows, test views) come from tests/verify_d02_postgres.py (T10).
"""

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import verify_d02_postgres as t10  # noqa: E402

TZ = ZoneInfo("Asia/Riyadh")
STATE = ROOT / "evidence" / "d03_fixture_state.json"      # no secrets
PUBLISHED = ROOT / "evidence" / "d03_published_b.json"    # read by verify_d03_refresh.py
ADMIN_ENV = "D03_ADMIN_DSN"
A_REQUESTS = 4   # synthetic: one request per city, as a real collect would have made
B_REQUESTS = 0   # B is a local replay: no API request
DEFAULT_INCREMENT = 5.0  # clearly visible in the temperature chart (T10 used 1.0)
CITY_IDS = [row[0] for row in t10.CITY_ROWS]


def set_manifest(conn, run_id, requests):
    conn.execute(
        "UPDATE public.ingestion_runs SET manifest = %s::jsonb WHERE run_id = %s",
        (json.dumps({"request_count": requests, "synthetic": True}), run_id),
    )


def schema_exists(conn):
    return conn.execute(
        "SELECT 1 FROM information_schema.schemata WHERE schema_name = %s", (t10.TEST_SCHEMA,)
    ).fetchone() is not None


def load_state():
    if not STATE.exists():
        raise SystemExit("No fixture state found. Run seed-a first.")
    return json.loads(STATE.read_text(encoding="utf-8"))


def stamp(moment):
    return moment.astimezone(TZ).strftime("%Y-%m-%d %H:%M:%S")


def seed_a():
    if STATE.exists():
        raise SystemExit("Fixture state exists. Run cleanup first.")
    admin_dsn = t10.required(ADMIN_ENV)
    now = datetime.now(timezone.utc)
    reference_hour = now.replace(minute=0, second=0, microsecond=0)

    with psycopg.connect(admin_dsn) as admin:  # one transaction: all of A or nothing
        database = t10.require_test_database(admin, "D03 admin")
        cities = admin.execute(
            "SELECT COUNT(*) FROM public.cities WHERE city_id = ANY(%s)", (CITY_IDS,)
        ).fetchone()[0]
        weather = admin.execute(
            "SELECT COUNT(*) FROM public.weather_values WHERE city_id = ANY(%s)", (CITY_IDS,)
        ).fetchone()[0]
        if cities or weather:
            raise SystemExit(
                f"Refusing: fixture city IDs already used (cities={cities}, weather rows={weather})."
            )
        if schema_exists(admin):
            raise SystemExit(f"Refusing: schema {t10.TEST_SCHEMA} already exists and is not ours.")
        t10.insert_cities(admin)
        a_run_id = t10.create_run(
            admin, reference_hour, now - timedelta(seconds=2), now - timedelta(minutes=2),
            inserted=t10.EXPECTED_CELLS, changed=0,
        )
        t10.insert_weather_rows(admin, a_run_id, reference_hour, now)
        set_manifest(admin, a_run_id, A_REQUESTS)
        t10.create_test_views(admin)
        cells = admin.execute(
            "SELECT COUNT(*) FROM public.weather_values WHERE first_seen_run_id = %s", (a_run_id,)
        ).fetchone()[0]
        is_test = admin.execute(
            "SELECT is_test FROM public.ingestion_runs WHERE run_id = %s", (a_run_id,)
        ).fetchone()[0]
        if cells != t10.EXPECTED_CELLS or is_test is not True:
            raise SystemExit(f"Seed check failed: cells={cells}, is_test={is_test}")

    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({
        "a_run_id": a_run_id, "reference_hour": reference_hour.isoformat(),
        "seeded_at": now.isoformat(), "database": database,
        "created_city_ids": CITY_IDS, "created_views_schema": True,  # cleanup deletes only these
    }), encoding="utf-8")
    print(f"[{stamp(now)}] SEEDED A run_id={a_run_id} cells={cells} is_test=True database={database}")
    print("Open the dashboard with D03_TEST_MODE=1 and confirm Run ID", a_run_id)


def publish_b(increment):
    state = load_state()
    if "b_run_id" in state:
        raise SystemExit(f"B already published (run_id={state['b_run_id']}). Run cleanup to start over.")
    admin_dsn = t10.required(ADMIN_ENV)
    reference_hour = datetime.fromisoformat(state["reference_hour"])
    published_at = datetime.now(timezone.utc)

    with psycopg.connect(admin_dsn) as admin:  # commits when the block exits
        t10.require_test_database(admin, "D03 admin")
        b_run_id = t10.create_run(
            admin, reference_hour, published_at, published_at - timedelta(seconds=1),
            inserted=0, changed=t10.EXPECTED_CELLS,
        )
        cur = admin.execute(
            """
            UPDATE public.weather_values
            SET value = value + %s, last_seen_run_id = %s, last_changed_run_id = %s,
                last_seen_at = %s, last_changed_at = %s
            WHERE first_seen_run_id = %s
            """,
            (increment, b_run_id, b_run_id, published_at, published_at, state["a_run_id"]),
        )
        if cur.rowcount != t10.EXPECTED_CELLS:
            raise SystemExit(f"B updated {cur.rowcount} cells, expected {t10.EXPECTED_CELLS}")
        set_manifest(admin, b_run_id, B_REQUESTS)
    completed = datetime.now(timezone.utc)  # the commit above is done

    state.update(b_run_id=b_run_id, increment=increment)
    STATE.write_text(json.dumps(state), encoding="utf-8")
    PUBLISHED.write_text(json.dumps({
        "a_run_id": state["a_run_id"], "b_run_id": b_run_id, "increment": increment,
        "completed_at": completed.isoformat(), "completed_epoch": completed.timestamp(),
    }), encoding="utf-8")
    print(f"[{stamp(completed)}] PUBLISHED B run_id={b_run_id} value_change=+{increment} "
          f"cells={t10.EXPECTED_CELLS} (publish completed at {stamp(completed)}, Asia/Riyadh)")
    print("Watch the SAME open tab (no F5): run", b_run_id, "must appear within 30 s.")


def state_problems(state):
    """Is the saved state complete enough to delete anything on its strength?"""
    problems = []
    if not isinstance(state, dict):
        return ["fixture state is not a JSON object"]
    if not isinstance(state.get("a_run_id"), int):
        problems.append("state has no a_run_id")
    if "b_run_id" in state and not isinstance(state["b_run_id"], int):
        problems.append("state has an invalid b_run_id")
    if sorted(state.get("created_city_ids") or []) != sorted(CITY_IDS):
        problems.append("state city ids differ from the D03 fixture cities")
    if not isinstance(state.get("created_views_schema"), bool):
        problems.append("state does not say whether the experiment created the test views schema")
    if not isinstance(state.get("database"), str) or not state.get("database"):
        problems.append("state has no database name")
    try:
        datetime.fromisoformat(state["reference_hour"])
    except (KeyError, TypeError, ValueError):
        problems.append("state has no valid reference hour")
    return problems


def run_ids_of(state):
    return [state[k] for k in ("a_run_id", "b_run_id") if k in state]


def data_problems(conn, state, database):
    """Read-only comparison of the database with the recorded experiment. Any problem = nothing is deleted."""
    ids, problems = run_ids_of(state), []
    if database != state["database"]:
        problems.append(f"connected to database {database}, the state file was written for {state['database']}")
    expected_hour = datetime.fromisoformat(state["reference_hour"])
    runs = conn.execute(
        "SELECT run_id, kind, is_test, reference_hour FROM public.ingestion_runs WHERE run_id = ANY(%s)", (ids,)
    ).fetchall()
    found = {r[0]: r for r in runs}
    for run_id in ids:
        if run_id not in found:
            problems.append(f"run {run_id} from the state file is not in the database")
            continue
        if found[run_id][1] != "forecast" or found[run_id][2] is not True:
            problems.append(f"run {run_id} is not a forecast test run (kind={found[run_id][1]}, is_test={found[run_id][2]})")
        if found[run_id][3] != expected_hour:
            problems.append(f"run {run_id} has reference hour {found[run_id][3]}, the state file recorded {expected_hour}")
    ours = conn.execute(
        "SELECT COUNT(*) FROM public.weather_values WHERE city_id = ANY(%s) AND first_seen_run_id = ANY(%s)",
        (CITY_IDS, ids),
    ).fetchone()[0]
    if ours != t10.EXPECTED_CELLS:
        problems.append(f"expected {t10.EXPECTED_CELLS} fixture cells from the recorded runs, found {ours}")
    foreign = conn.execute(
        "SELECT COUNT(*) FROM public.weather_values WHERE city_id = ANY(%s) AND NOT (first_seen_run_id = ANY(%s))",
        (CITY_IDS, ids),
    ).fetchone()[0]
    if foreign:
        problems.append(f"{foreign} rows in the fixture cities belong to other runs")
    shared = conn.execute(
        "SELECT COUNT(*) FROM public.weather_values WHERE NOT (city_id = ANY(%s)) AND "
        "(first_seen_run_id = ANY(%s) OR last_seen_run_id = ANY(%s) OR last_changed_run_id = ANY(%s))",
        (CITY_IDS, ids, ids, ids),
    ).fetchone()[0]
    if shared:
        problems.append(f"{shared} rows of other cities reference the recorded runs")
    cities = conn.execute(
        "SELECT COUNT(*) FROM public.cities WHERE city_id = ANY(%s)", (CITY_IDS,)
    ).fetchone()[0]
    if cities != len(CITY_IDS):
        problems.append(f"expected {len(CITY_IDS)} fixture cities, found {cities}")
    if state["created_views_schema"] and not schema_exists(conn):
        problems.append(f"state says the experiment created {t10.TEST_SCHEMA}, but it does not exist")
    return problems


def cleanup():
    """Remove only what seed-a / publish-b created, and only if the database still matches the state file.

    The database name and the reference hour recorded by seed-a must equal what the database says now.
    Missing, malformed or mismatching state -> abort BEFORE any delete (and, when the state is missing, before
    even connecting). Deletes are tied to the recorded run ids; the fixture cities are removed because seed-a
    refuses to start unless it creates them itself; the test views schema is dropped only if seed-a created it.
    """
    if not STATE.exists():
        raise SystemExit("Abort: no fixture state file, nothing was deleted. "
                         "cleanup only removes what a recorded D03 experiment created.")
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
    except ValueError:
        raise SystemExit("Abort: fixture state file is unreadable, nothing was deleted.")
    problems = state_problems(state)
    if problems:
        raise SystemExit("Abort, nothing was deleted: " + "; ".join(problems))

    admin_dsn = t10.required(ADMIN_ENV)
    ids = run_ids_of(state)
    with psycopg.connect(admin_dsn) as admin:  # one transaction: everything or nothing
        database = t10.require_test_database(admin, "D03 admin")
        problems = data_problems(admin, state, database)
        if problems:
            raise SystemExit("Abort, nothing was deleted: the database does not match the fixture state: "
                             + "; ".join(problems))
        admin.execute(
            "DELETE FROM public.weather_values WHERE city_id = ANY(%s) AND first_seen_run_id = ANY(%s)",
            (CITY_IDS, ids),
        )
        admin.execute("DELETE FROM public.ingestion_runs WHERE run_id = ANY(%s) AND is_test = TRUE", (ids,))
        admin.execute("DELETE FROM public.cities WHERE city_id = ANY(%s)", (state["created_city_ids"],))
        if state["created_views_schema"]:
            admin.execute(f"DROP SCHEMA IF EXISTS {t10.TEST_SCHEMA} CASCADE")
    STATE.unlink(missing_ok=True)
    PUBLISHED.unlink(missing_ok=True)
    print(f"Cleaned in {database}: runs {ids}, {t10.EXPECTED_CELLS} fixture cells, {len(CITY_IDS)} cities"
          + (f", schema {t10.TEST_SCHEMA}" if state["created_views_schema"] else ""))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed-a")
    b = sub.add_parser("publish-b")
    b.add_argument("--increment", type=float, default=DEFAULT_INCREMENT)
    sub.add_parser("cleanup")
    a = p.parse_args()
    {"seed-a": seed_a, "cleanup": cleanup}.get(a.cmd, lambda: publish_b(a.increment))()


if __name__ == "__main__":
    main()
