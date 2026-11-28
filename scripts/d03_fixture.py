"""D03 fixture: seed run A, publish run B later, clean up. Three separate manual steps.

Run from the repo root in the WRITER terminal (the admin connection never leaves it):

  export D03_ADMIN_DSN='<local writer DSN for swm_test>'   # variable name only; value stays local
  PYTHONPATH=src python scripts/d03_fixture.py seed-a      # 576 cells, is_test=TRUE, run A
  ... take the filter screenshots and the BEFORE screenshot on A ...
  PYTHONPATH=src python scripts/d03_fixture.py publish-b   # same window, different value, run B
  ... after the evidence is saved ...
  PYTHONPATH=src python scripts/d03_fixture.py cleanup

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
        "seeded_at": now.isoformat(),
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


def cleanup():
    state = load_state() if STATE.exists() else {}
    admin_dsn = t10.required(ADMIN_ENV)
    with psycopg.connect(admin_dsn) as admin:
        t10.require_test_database(admin, "D03 admin")
        admin.execute(f"DROP SCHEMA IF EXISTS {t10.TEST_SCHEMA} CASCADE")
        admin.execute("DELETE FROM public.weather_values WHERE city_id = ANY(%s)", (CITY_IDS,))
        run_ids = [state[k] for k in ("a_run_id", "b_run_id") if k in state]
        if run_ids:
            admin.execute("DELETE FROM public.ingestion_runs WHERE run_id = ANY(%s)", (run_ids,))
        admin.execute("DELETE FROM public.cities WHERE city_id = ANY(%s)", (CITY_IDS,))
    STATE.unlink(missing_ok=True)
    PUBLISHED.unlink(missing_ok=True)
    print("Cleaned: test views, fixture rows, runs", run_ids if state else "(none recorded)")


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
