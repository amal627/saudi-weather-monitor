"""A06 scheduling and T16 recovery tests. All HTTP responses are synthetic."""

import json
import os
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import monotonic, sleep
from types import SimpleNamespace

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict
from psycopg.types.json import Jsonb

from weather_project import collector, db, runtime
from weather_project.clients import _RequestBudget
from weather_project.geocoding import CityReference
from weather_project.settings import load_settings


ROOT = Path(__file__).resolve().parents[1]
ANCHOR = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
def settings(tmp_path):
    return load_settings(
        {"RUN_MODE": "test", "ARTIFACTS_DIR": str(tmp_path / "test")},
        project_root=ROOT,
    )


def test_loop_does_not_replay_missed_hours():
    now = ANCHOR
    calls, events = [], []

    def cycle(start):
        calls.append(start)
        return {"status": "published", "run_id": len(calls)}

    def wake_after_suspend(_seconds):
        nonlocal now
        now += timedelta(hours=4, minutes=5)

    runtime.run_loop(
        cycle, lambda: len(calls) == 2, events.append,
        clock=lambda: now, wait=wake_after_suspend,
    )

    assert calls == [ANCHOR, ANCHOR + timedelta(hours=4, minutes=5)]
    assert [event["event"] for event in events] == [
        "loop_started", "cycle_finished", "waiting", "cycle_finished", "loop_stopped",
    ]
    assert events[2]["next_cycle_at"] == ANCHOR + timedelta(hours=1)


def test_loop_respects_saved_retry_deadline():
    now = ANCHOR
    deadline = ANCHOR + timedelta(hours=3, minutes=15)
    calls, events = [], []

    def cycle(start):
        calls.append(start)
        if len(calls) == 1:
            return {"status": "deferred", "next_allowed_at": deadline}
        return {"status": "published", "run_id": 2}

    def advance(_seconds):
        nonlocal now
        now = deadline

    runtime.run_loop(
        cycle, lambda: len(calls) == 2, events.append,
        clock=lambda: now, wait=advance,
    )
    assert calls == [ANCHOR, deadline]
    assert events[2]["next_cycle_at"] == deadline


def test_stop_during_wait_does_not_start_another_cycle():
    events, calls = [], []
    stopped = False

    def cycle(now):
        calls.append(now)
        raise db.CollectorBusyError("collector is active")

    def request_stop(seconds):
        nonlocal stopped
        assert 0 < seconds <= 2
        stopped = True

    runtime.run_loop(
        cycle, lambda: stopped, events.append,
        clock=lambda: ANCHOR, wait=request_stop,
    )
    assert calls == [ANCHOR]
    assert events[1]["status"] == "skipped"
    assert events[1]["request_count"] == 0
    assert events[-1]["event"] == "loop_stopped"


def test_budget_pause_and_attempt_count_survive_new_instance(settings):
    before = _RequestBudget(settings)
    assert before.reserve(ANCHOR) is None
    deadline = ANCHOR + timedelta(hours=2)
    assert before.defer_until(deadline) == deadline
    after = _RequestBudget(settings)
    assert runtime.request_resume_at(settings) == deadline
    assert after.reserve(ANCHOR + timedelta(hours=1)) == deadline
    state = json.loads(after.path.read_text(encoding="utf-8"))
    assert state["attempts_utc"] == [ANCHOR.timestamp()]


def connect_test_db(dsn):
    config = conninfo_to_dict(dsn)
    expected = {"host": "127.0.0.1", "port": "55436",
                "dbname": "swm_test", "user": "a06_admin"}
    if any(config.get(key) != value for key, value in expected.items()):
        raise ValueError("T16 requires the isolated A06 test database")
    if config.get("hostaddr", "127.0.0.1") != "127.0.0.1":
        raise ValueError("T16 requires a loopback connection")
    return psycopg.connect(dsn, autocommit=True, connect_timeout=5)


def fixture_data():
    example = json.loads((ROOT / "tests/fixtures/generated/baseline.json")
                         .read_text(encoding="utf-8-sig"))
    rows = example["cities"]
    cities = {
        row["city_id"]: CityReference(
            row["city_id"], row["city_name"], 21.0, 39.0, "Asia/Riyadh",
            "SA", "PPL", None, {"id": row["city_id"], "synthetic": True}, "/results/0",
        )
        for row in rows
    }
    return example, cities


class FixtureSession:
    def __init__(self, example, anchor, pause=None):
        self.example = example
        self.anchor = anchor
        self.pause = pause
        self.calls = 0

    @contextmanager
    def get(self, _url, **_kwargs):
        city = self.example["cities"][self.calls]
        self.calls += 1
        if self.pause is not None:
            self.pause()
        hourly = dict(city["hourly"])
        hourly["time"] = [
            int(self.anchor.timestamp()) + hour * 3600 for hour in range(48)
        ]
        payload = {"hourly": hourly,
                   "hourly_units": {**self.example["hourly_units"], "time": "unixtime"}}
        yield SimpleNamespace(status_code=200, headers={}, content=json.dumps(payload).encode())


@pytest.fixture
def test_database(monkeypatch):
    dsn = os.environ.get("SWM_A06_TEST_DSN")
    if not dsn:
        pytest.skip("Set SWM_A06_TEST_DSN for the isolated PostgreSQL T16 tests")
    example, cities = fixture_data()
    with connect_test_db(dsn) as conn:
        assert conn.execute("SELECT current_database(), current_user").fetchone() == (
            "swm_test", "a06_admin",
        )
        for table in ("cities", "ingestion_runs", "weather_values"):
            assert conn.execute(f"SELECT count(*) FROM public.{table}").fetchone()[0] == 0
        for city in cities.values():
            conn.execute("""
                INSERT INTO public.cities
                    (city_id, name, latitude, longitude, timezone,
                     country_code, feature_code, source_record)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """, (city.city_id, city.name, city.latitude, city.longitude,
                  city.timezone, city.country_code, city.feature_code,
                  Jsonb(city.source_record)))
        monkeypatch.setattr(collector, "_load_city_references", lambda *a, **kw: cities)
        try:
            yield dsn, conn, example
        finally:
            with conn.transaction():
                conn.execute("DELETE FROM public.weather_values")
                conn.execute("DELETE FROM public.cities")
                conn.execute("DELETE FROM public.ingestion_runs WHERE is_test")


def collect(conn, settings, anchor, session):
    return collector.collect_once(
        conn, settings, project_root=ROOT, code_revision="test-a06",
        started_at=anchor, session=session,
    )


def scheduled(conn, settings, anchor, session, events):
    return runtime.collect_scheduled(
        conn, settings, project_root=ROOT, code_revision="test-a06",
        started_at=anchor, alert_threshold_c=40.0, session=session, emit=events.append,
    )


def weather_rows(conn):
    return conn.execute("""
        SELECT * FROM public.weather_values
        ORDER BY city_id, variable_id, valid_at
    """).fetchall()


def test_interruption_during_cycle(test_database, settings, tmp_path):
    dsn, conn, example = test_database
    first = collect(conn, settings, ANCHOR, FixtureSession(example, ANCHOR))

    for stage, offset in (("fetch", 1), ("write", 2)):
        anchor = ANCHOR + timedelta(hours=offset)
        marker = tmp_path / f"{stage}.ready"
        previous_rows = weather_rows(conn)

        with subprocess.Popen(
            [sys.executable, "-B", __file__, stage, str(settings.artifacts_dir),
             str(marker), anchor.isoformat()], cwd=ROOT,
        ) as child:
            try:
                deadline = monotonic() + 25
                while not marker.exists():
                    assert child.poll() is None, f"{stage} process exited before interruption"
                    assert monotonic() < deadline, f"{stage} process did not reach its checkpoint"
                    sleep(0.05)

                active = collector.forecast_status(conn, is_test=True)
                interrupted = active["latest_attempt"]["run_id"]
                assert active["latest_attempt"]["status"] == "running"
                assert active["latest_publication"]["run_id"] == first["run_id"]

                session = FixtureSession(example, anchor)
                with connect_test_db(dsn) as other:
                    with pytest.raises(db.CollectorBusyError):
                        collect(other, settings, anchor, session)
                    with pytest.raises(db.CollectorBusyError):
                        scheduled(other, settings, anchor, session, [])
                assert session.calls == 0
                assert collector.forecast_status(conn, is_test=True)["latest_attempt"]["status"] == "running"
                print(f"{stage}: run {interrupted} active; manual and scheduled contenders sent 0 requests")
            finally:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=10)

        # The server can need a moment to observe the killed client's disconnect.
        deadline = monotonic() + 10
        while True:
            try:
                with db.forecast_cycle_lock(conn, is_test=True):
                    break
            except db.CollectorBusyError:
                assert monotonic() < deadline, "interrupted collector did not release its lock"
                sleep(0.05)

        assert weather_rows(conn) == previous_rows
        assert conn.execute(
            "SELECT count(*) FROM public.weather_values WHERE last_seen_run_id = %s",
            (interrupted,),
        ).fetchone()[0] == 0
        assert collector.forecast_status(conn, is_test=True)["latest_publication"]["run_id"] == first["run_id"]

        events = []
        first = scheduled(conn, settings, anchor, session, events)
        assert first["status"] == "published"
        assert first["accepted_cells"] == 576 and session.calls == 4
        assert [event["run_id"] for event in events] == [interrupted]
        assert conn.execute(
            "SELECT status FROM public.ingestion_runs WHERE run_id = %s", (interrupted,),
        ).fetchone()[0] == "abandoned"

        skipped = scheduled(conn, settings, anchor, session, [])
        assert skipped["reason"] == "hour_already_attempted"
        assert skipped["request_count"] == 0 and session.calls == 4
        print(
            f"{stage}: run {interrupted} abandoned; run {first['run_id']} "
            "published 576; previous publication and rows intact after interruption"
        )
        print(f"{stage}: duplicate scheduled slot sent 0 requests")


def run_interrupted_child(stage, artifacts, marker, anchor):
    settings = load_settings({"RUN_MODE": "test", "ARTIFACTS_DIR": artifacts},
                             project_root=ROOT)
    example, cities = fixture_data()
    collector._load_city_references = lambda *a, **kw: cities

    def pause():
        Path(marker).touch()
        sleep(60)
        raise TimeoutError("test child was not stopped")

    if stage == "write":
        original = db.upsert_batch

        def pause_after_upsert(*args, **kwargs):
            original(*args, **kwargs)
            pause()

        db.upsert_batch = pause_after_upsert

    with connect_test_db(os.environ["SWM_A06_TEST_DSN"]) as conn:
        collect(conn, settings, datetime.fromisoformat(anchor),
                FixtureSession(example, datetime.fromisoformat(anchor),
                               pause=pause if stage == "fetch" else None))


if __name__ == "__main__":
    run_interrupted_child(*sys.argv[1:])
