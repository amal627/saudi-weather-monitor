"""B04 PostgreSQL integration tests using isolated synthetic data."""

import hashlib
import json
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
                    value = 32.0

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


def snapshot_sha256(rows):
    payload = json.dumps(rows, default=str, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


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

    after = snapshot(conn)
    before_hash = snapshot_sha256(before)
    after_hash = snapshot_sha256(after)

    assert replay.replayed
    assert counts(replay) == (0, 0, 0)
    assert len(before) == len(after) == 576
    assert after == before
    assert after_hash == before_hash

    print(f"T02 run_id={run_id}, replayed={replay.replayed}, counters={counts(replay)}")
    print(f"T02 SQL before: rows={len(before)}, sha256={before_hash}")
    print(f"T02 SQL after: rows={len(after)}, sha256={after_hash}")


def test_new_acquisition_same_values(conn):
    old_id, _, _ = seed(conn)

    new_id = create_run(conn)
    capture = BASE + timedelta(minutes=10)

    result = upsert_batch(
        conn, new_id, make_cells(new_id, capture),
        is_test=True,
    )

    assert counts(result) == (0, 0, 576)

    verified = conn.execute("""
        SELECT
            COUNT(*),
            COUNT(*) FILTER (
                WHERE last_seen_run_id = %s
                  AND last_seen_at = %s
            ),
            COUNT(*) FILTER (
                WHERE last_changed_run_id = %s
                  AND last_changed_at = %s
            ),
            COUNT(*) FILTER (
                WHERE first_seen_run_id = %s
                  AND first_seen_at = %s
            )
        FROM public.weather_values
    """, (
        new_id, capture,
        old_id, BASE,
        old_id, BASE,
    )).fetchone()

    assert verified == (576, 576, 576, 576)

    print("T04 Unchanged runs:", old_id, new_id, counts(result))
    print("T04 Total cells:", verified[0])
    print("T04 last_seen advanced:", verified[1])
    print("T04 last_changed preserved:", verified[2])
    print("T04 first_seen preserved:", verified[3])


def test_one_changed_value(conn):
    old_id, _, _ = seed(conn)

    before = first_row(conn)

    new_id = create_run(conn)
    capture = BASE + timedelta(minutes=20)

    result = upsert_batch(
        conn, new_id,
        make_cells(new_id, capture, change=True),
        is_test=True,
    )

    after = first_row(conn)

    assert counts(result) == (0, 1, 575)

    assert before[0] == 30.0
    assert after[0] == 32.0
    assert after[0] - before[0] == 2.0

    assert after == (
        32.0, old_id, new_id, new_id,
        BASE, capture, capture,
    )

    verified = conn.execute("""
        SELECT
            COUNT(*),
            COUNT(*) FILTER (
                WHERE last_seen_run_id = %s
                  AND last_seen_at = %s
            ),
            COUNT(*) FILTER (
                WHERE last_changed_run_id = %s
                  AND last_changed_at = %s
            ),
            COUNT(*) FILTER (
                WHERE last_changed_run_id = %s
                  AND last_changed_at = %s
            ),
            COUNT(*) FILTER (
                WHERE first_seen_run_id = %s
                  AND first_seen_at = %s
            )
        FROM public.weather_values
    """, (
        new_id, capture,
        new_id, capture,
        old_id, BASE,
        old_id, BASE,
    )).fetchone()

    assert verified == (576, 576, 1, 575, 576)

    print("T03 Changed runs:", old_id, new_id, counts(result))
    print("T03 SQL BEFORE:", before)
    print("T03 SQL AFTER:", after)
    print("T03 Temperature increase:", after[0] - before[0])
    print("T03 Total cells:", verified[0])
    print("T03 last_seen advanced:", verified[1])
    print("T03 last_changed advanced:", verified[2])
    print("T03 last_changed preserved:", verified[3])
    print("T03 first_seen preserved:", verified[4])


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

    current, first_hour, last_hour = conn.execute("""
        SELECT COUNT(*), MIN(valid_at), MAX(valid_at)
        FROM public.weather_values
        WHERE last_seen_run_id = %s
    """, (new_id,)).fetchone()

    assert current == 576
    assert first_hour == reference
    assert last_hour == reference + timedelta(hours=47)

    print("T05 Shifted run:", new_id, counts(result))
    print("T05 Historical keys:", len(snapshot(conn)))
    print("T05 Current keys:", current)
    print("T05 First hour UTC:",
          first_hour.astimezone(timezone.utc).isoformat())
    print("T05 Last hour UTC:",
          last_hour.astimezone(timezone.utc).isoformat())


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

    cells[0].value = 32.0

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
    assert first_row(conn)[0] == 32.0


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
        32.0, old_id, new_id, new_id,
        BASE, capture, capture,
    )

    assert len(snapshot(conn)) == 576

    print("SQL AFTER:", after)
    print("Changed run:", new_id, counts(result))
    print("Total keys:", len(snapshot(conn)))
    print("WRITER ROLE: PASSED")


def test_t13_modified_test_batch_rejected_on_production_name():
    if os.environ.get("SWM_B04_INTEGRATION") != "1":
        pytest.skip("Explicit B04 integration opt-in required")

    if os.environ.get("SWM_B04_T13_ISOLATED") != "1":
        pytest.skip("Explicit isolated T13 opt-in required")

    with psycopg.connect(
        host="127.0.0.1",
        port=55432,
        dbname="swm",
        user="b04_t13_admin",
        connect_timeout=5,
    ) as connection:
        try:
            identity = connection.execute("""
                SELECT current_database(),
                       current_user,
                       inet_server_port()
            """).fetchone()

            assert identity == ("swm", "b04_t13_admin", 55432)
            assert snapshot(connection) == []

            print("T13 Isolated target:", identity)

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
                """, (city_id, f"Test city {city_id}"))

            # Seed a simulated production baseline.
            old_id = create_run(connection)

            connection.execute("""
                UPDATE public.ingestion_runs
                SET is_test = FALSE
                WHERE run_id = %s
            """, (old_id,))

            initial = upsert_batch(
                connection,
                old_id,
                make_cells(old_id, BASE),
                is_test=False,
            )

            assert counts(initial) == (576, 0, 0)
            mark_published(connection, old_id, initial)

            # Attempt to send a modified test batch to swm.
            test_id = create_run(connection)

            cells = make_cells(
                test_id,
                BASE + timedelta(minutes=20),
                change=True,
            )

            assert cells[0].value == 32.0

            before = snapshot(connection)
            before_row = first_row(connection)

            runs_before = connection.execute("""
                SELECT * FROM public.ingestion_runs
                ORDER BY run_id
            """).fetchall()

            assert len(before) == 576
            assert before_row[0] == 30.0

            print("T13 Baseline run:", old_id)
            print("T13 Modified test run:", test_id)
            print("T13 Incoming modified value:", cells[0].value)
            print("T13 Rows BEFORE:", len(before))
            print("T13 SQL BEFORE:", before_row)

            with pytest.raises(
                ValueError,
                match="Database does not match run mode",
            ) as rejected:
                upsert_batch(
                    connection,
                    test_id,
                    cells,
                    is_test=True,
                )

            after = snapshot(connection)
            after_row = first_row(connection)

            runs_after = connection.execute("""
                SELECT * FROM public.ingestion_runs
                ORDER BY run_id
            """).fetchall()

            assert after == before
            assert after_row == before_row
            assert runs_after == runs_before
            assert len(after) == 576

            print("T13 Rejection:", str(rejected.value))
            print("T13 Rows AFTER:", len(after))
            print("T13 SQL AFTER:", after_row)
            print("T13 All weather rows unchanged:", after == before)
            print("T13 All ingestion runs unchanged:",
                  runs_after == runs_before)
            print("T13 PRODUCTION PROTECTION: PASSED")

        finally:
            connection.rollback()
            print("T13 Synthetic transaction rolled back")
