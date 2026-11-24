"""B04 PostgreSQL integration tests using isolated synthetic data."""

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg
import pytest

from weather_project.db import BatchConflictError, upsert_batch
from weather_project.quality import ValueCell


ROOT = Path(__file__).resolve().parents[1]

CITIES = (104515, 105343, 108410, 110336)
UNITS = {1: "\u00b0C", 2: "%", 3: "\u00b0C"}

BASE = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
def conn():
    if os.environ.get("SWM_B04_INTEGRATION") != "1":
        pytest.skip("Explicit B04 integration opt-in required")

    config = dict(
        line.split("=", 1)
        for line in (ROOT / ".env.db").read_text(
            encoding="utf-8-sig"
        ).splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    )

    connection = psycopg.connect(
        dbname="swm_test",
        host=config["PGHOST"],
        port=config["PGPORT"],
        user=config["PGADMIN_USER"],
        password=config["POSTGRES_PASSWORD"],
        connect_timeout=5,
    )

    try:
        assert connection.execute(
            "SELECT current_database()"
        ).fetchone()[0] == "swm_test"

        assert connection.execute(
            "SELECT COUNT(*) FROM public.weather_values"
        ).fetchone()[0] == 0, "Test database must be empty"

        for city_id in CITIES:
            connection.execute("""
                INSERT INTO public.cities (
                    city_id, name, latitude, longitude,
                    timezone, country_code, feature_code,
                    source_record
                )
                VALUES (
                    %s, %s, 21.0, 39.0,
                    'Asia/Riyadh', 'SA', 'PPL',
                    '{"synthetic": true}'::jsonb
                )
                ON CONFLICT (city_id) DO NOTHING
            """, (city_id, f"Test city {city_id}"))

        yield connection

    finally:
        connection.rollback()
        connection.close()


def create_run(conn, reference=BASE):
    return conn.execute("""
        INSERT INTO public.ingestion_runs (
            kind, is_test, status,
            reference_hour, started_at,
            expected_cells, accepted_cells, rejected_cells
        )
        VALUES (
            'forecast', TRUE, 'running',
            %s, %s, 576, 576, 0
        )
        RETURNING run_id
    """, (reference, reference)).fetchone()[0]


def make_cells(run_id, capture, reference=BASE, change=False):
    cells = []

    for city in CITIES:
        for hour in range(48):
            for variable in (1, 2, 3):
                value = 50.0 if variable == 2 else 30.0

                if change and not cells:
                    value = 31.0

                cells.append(ValueCell(
                    city_id=city,
                    variable_id=variable,
                    valid_at_utc=reference + timedelta(hours=hour),
                    value=value,
                    unit=UNITS[variable],
                    retrieved_at_utc=capture,
                    raw_path=f"test/{run_id}/{city}.json",
                    raw_sha256="a" * 64,
                    json_pointer=f"/hourly/test/{hour}",
                    run_id=str(run_id),
                ))

    return cells


def snapshot(conn):
    return conn.execute("""
        SELECT *
        FROM public.weather_values
        ORDER BY city_id, variable_id, valid_at
    """).fetchall()


def counts(result):
    return (
        result.inserted_cells,
        result.changed_cells,
        result.unchanged_cells,
    )


def first_row(conn):
    return conn.execute("""
        SELECT value, first_seen_run_id,
               last_seen_run_id, last_changed_run_id,
               first_seen_at, last_seen_at, last_changed_at
        FROM public.weather_values
        WHERE city_id = 104515
          AND variable_id = 1
          AND valid_at = %s
    """, (BASE,)).fetchone()


def mark_published(conn, run_id, result):
    conn.execute("""
        UPDATE public.ingestion_runs
        SET status = 'published',
            finished_at = started_at,
            published_at = started_at,
            inserted_cells = %s,
            changed_cells = %s,
            unchanged_cells = %s
        WHERE run_id = %s
    """, (*counts(result), run_id))


def seed(conn):
    run_id = create_run(conn)
    cells = make_cells(run_id, BASE)
    result = upsert_batch(conn, run_id, cells, is_test=True)
    assert counts(result) == (576, 0, 0)
    return run_id, cells, result


def test_initial_insert(conn):
    run_id, _, result = seed(conn)

    assert len(snapshot(conn)) == 576
    assert first_row(conn) == (
        30.0, run_id, run_id, run_id,
        BASE, BASE, BASE,
    )

    print("Initial run:", run_id, counts(result))


def test_same_acquisition_replay(conn):
    run_id, cells, result = seed(conn)
    mark_published(conn, run_id, result)

    before = snapshot(conn)

    replay = upsert_batch(conn, run_id, cells, is_test=True)

    assert replay.replayed
    assert counts(replay) == (0, 0, 0)
    assert snapshot(conn) == before

    print("Replay run:", run_id, counts(replay))


def test_new_acquisition_same_values(conn):
    old_id, _, _ = seed(conn)

    new_id = create_run(conn)
    capture = BASE + timedelta(minutes=10)

    result = upsert_batch(
        conn, new_id, make_cells(new_id, capture),
        is_test=True,
    )

    assert counts(result) == (0, 0, 576)
    assert len(snapshot(conn)) == 576
    assert first_row(conn) == (
        30.0, old_id, new_id, old_id,
        BASE, capture, BASE,
    )

    print("Unchanged runs:", old_id, new_id, counts(result))


def test_one_changed_value(conn):
    old_id, _, _ = seed(conn)

    new_id = create_run(conn)
    capture = BASE + timedelta(minutes=20)

    result = upsert_batch(
        conn, new_id,
        make_cells(new_id, capture, change=True),
        is_test=True,
    )

    assert counts(result) == (0, 1, 575)
    assert first_row(conn) == (
        31.0, old_id, new_id, new_id,
        BASE, capture, capture,
    )

    print("Changed runs:", old_id, new_id, counts(result))


def test_shifted_window(conn):
    seed(conn)

    reference = BASE + timedelta(hours=1)
    new_id = create_run(conn, reference)

    result = upsert_batch(
        conn, new_id,
        make_cells(new_id, reference, reference),
        is_test=True,
    )

    assert counts(result) == (12, 0, 564)
    assert len(snapshot(conn)) == 588

    current = conn.execute("""
        SELECT COUNT(*) FROM public.weather_values
        WHERE last_seen_run_id = %s
    """, (new_id,)).fetchone()[0]

    assert current == 576

    print("Shifted run:", new_id, counts(result))
    print("Total keys: 588; current keys: 576")


def test_older_capture_rejects_batch(conn):
    seed(conn)
    before = snapshot(conn)

    new_id = create_run(conn)
    cells = make_cells(
        new_id, BASE + timedelta(minutes=10),
        change=True,
    )

    cells[-1].retrieved_at_utc = BASE - timedelta(minutes=1)

    with pytest.raises(BatchConflictError, match="Older"):
        upsert_batch(conn, new_id, cells, is_test=True)

    assert snapshot(conn) == before

    print("Older capture rejected:", new_id)


def test_conflicting_capture_rejects_batch(conn):
    seed(conn)
    before = snapshot(conn)

    new_id = create_run(conn)
    cells = make_cells(
        new_id, BASE + timedelta(minutes=10),
    )

    cells[-1].retrieved_at_utc = BASE
    cells[-1].value = 35.0

    with pytest.raises(BatchConflictError, match="Conflicting"):
        upsert_batch(conn, new_id, cells, is_test=True)

    assert snapshot(conn) == before

    print("Conflicting capture rejected:", new_id)


def test_wrong_database_mode_rejected(conn):
    run_id = create_run(conn)

    with pytest.raises(ValueError, match="Database"):
        upsert_batch(
            conn, run_id, make_cells(run_id, BASE),
            is_test=False,
        )

    assert snapshot(conn) == []


def test_reordered_replay(conn):
    run_id, cells, result = seed(conn)
    mark_published(conn, run_id, result)

    before = snapshot(conn)

    replay = upsert_batch(
        conn, run_id, list(reversed(cells)),
        is_test=True,
    )

    assert replay.replayed
    assert counts(replay) == (0, 0, 0)
    assert snapshot(conn) == before


def test_modified_published_replay(conn):
    run_id, cells, result = seed(conn)
    mark_published(conn, run_id, result)

    before = snapshot(conn)

    cells[0].value = 31.0

    with pytest.raises(
        BatchConflictError, match="Conflicting published replay"
    ):
        upsert_batch(conn, run_id, cells, is_test=True)

    assert snapshot(conn) == before


def test_incomplete_published_replay(conn):
    run_id, cells, result = seed(conn)
    mark_published(conn, run_id, result)

    before = snapshot(conn)

    with pytest.raises(
        BatchConflictError, match="Conflicting published replay"
    ):
        upsert_batch(conn, run_id, cells[:-1], is_test=True)

    assert snapshot(conn) == before


def test_raw_path_conflict(conn):
    run_id, cells, _ = seed(conn)
    before = snapshot(conn)

    cells[0].raw_path = "test/altered.json"

    with pytest.raises(BatchConflictError, match="Conflicting"):
        upsert_batch(conn, run_id, cells, is_test=True)

    assert snapshot(conn) == before


def test_replay_after_new_acquisition(conn):
    old_id, old_cells, old_result = seed(conn)
    mark_published(conn, old_id, old_result)

    new_id = create_run(conn)
    capture = BASE + timedelta(minutes=10)

    new_result = upsert_batch(
        conn, new_id,
        make_cells(new_id, capture, change=True),
        is_test=True,
    )

    mark_published(conn, new_id, new_result)

    before = snapshot(conn)

    replay = upsert_batch(
        conn, old_id, old_cells,
        is_test=True,
    )

    assert replay.replayed
    assert counts(replay) == (0, 0, 0)
    assert snapshot(conn) == before
    assert first_row(conn)[0] == 31.0


def test_writer_role_upsert(conn):
    conn.execute("SET LOCAL ROLE swm_writer")

    role = conn.execute(
        "SELECT current_user"
    ).fetchone()[0]

    assert role == "swm_writer"
    print("Effective role:", role)

    assert snapshot(conn) == []

    old_id, _, old_result = seed(conn)
    mark_published(conn, old_id, old_result)

    before = first_row(conn)

    print("SQL BEFORE:", before)
    print("Initial run:", old_id, counts(old_result))

    new_id = create_run(conn)
    capture = BASE + timedelta(minutes=20)

    result = upsert_batch(
        conn, new_id,
        make_cells(new_id, capture, change=True),
        is_test=True,
    )

    after = first_row(conn)

    assert counts(result) == (0, 1, 575)
    assert after == (
        31.0, old_id, new_id, new_id,
        BASE, capture, capture,
    )

    assert len(snapshot(conn)) == 576

    print("SQL AFTER:", after)
    print("Changed run:", new_id, counts(result))
    print("Total keys:", len(snapshot(conn)))
    print("WRITER ROLE: PASSED")
