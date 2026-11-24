"""B05 publication integration tests using isolated PostgreSQL."""

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg
import pytest
from psycopg.types.json import Jsonb

from weather_project import db
from weather_project.settings import load_settings

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "generated"

ANCHOR = datetime(2026, 1, 1, tzinfo=timezone.utc)
CITY_IDS = (104515, 105343, 108410, 110336)


@pytest.fixture
def publication_db():
    if os.getenv("SWM_B05_INTEGRATION") != "1":
        pytest.skip("B05 integration tests require explicit opt-in")

    with psycopg.connect(
        host="127.0.0.1",
        port=55433,
        dbname="swm_test",
        user="b05_admin",
        password=os.environ["SWM_B05_TEST_PASSWORD"],
        autocommit=True,
    ) as conn:
        assert conn.execute(
            "SELECT current_database()"
        ).fetchone()[0] == "swm_test"

        for table in ("cities", "ingestion_runs", "weather_values"):
            assert conn.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0] == 0

        yield conn


@pytest.fixture
def publication_settings(tmp_path):
    return load_settings(
        {
            "RUN_MODE": "test",
            "ARTIFACTS_DIR": str(tmp_path / "test"),
        },
        project_root=ROOT,
    )


def load_fixture(name):
    path = FIXTURES / f"{name}.json"
    data = json.loads(path.read_text(encoding="utf-8-sig"))

    assert data["is_test"] is True
    assert data["classification"] == "generated"
    assert {city["city_id"] for city in data["cities"]} == set(CITY_IDS)

    return data


def weather_snapshot(conn):
    return conn.execute(
        """
        SELECT *
        FROM weather_values
        ORDER BY city_id, variable_id, valid_at
        """
    ).fetchall()


def test_publication_environment(
    publication_db,
    publication_settings,
):
    assert publication_settings.run_mode == "test"
    assert publication_settings.artifacts_dir.name == "test"
    assert weather_snapshot(publication_db) == []

    assert publication_db.execute(
        "SELECT COUNT(*) FROM weather_variables"
    ).fetchone()[0] == 3


@pytest.mark.parametrize(
    "name",
    [
        "baseline",
        "humidity-150",
        "null-value",
        "missing-array",
        "wrong-units",
        "timestamp-gap",
    ],
)
def test_publication_fixture_available(name):
    data = load_fixture(name)
    assert data["fixture_name"] == name


from weather_project.archive import ArchivedResponse
from weather_project.geocoding import CityReference
from weather_project.transforms import transform_batch


@pytest.fixture
def publication_cities(publication_db):
    evidence = json.loads(
        (ROOT / "docs/evidence/a03-bootstrap.json")
        .read_text(encoding="utf-8")
    )

    cities = {}
    conn = publication_db

    with conn.transaction():
        for row in evidence["city_rows"]:
            city = CityReference(
                city_id=row["city_id"],
                name=row["name"],
                latitude=row["latitude"],
                longitude=row["longitude"],
                timezone=row["timezone"],
                country_code=row["country_code"],
                feature_code=row["feature_code"],
                admin_region=row["admin_region"],
                source_record=row["source_record"],
                json_pointer="/results/0",
            )

            cities[city.city_id] = city

            conn.execute(
                """
                INSERT INTO cities (
                    city_id, name, latitude, longitude,
                    timezone, country_code, feature_code,
                    admin_region, source_record
                )
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    city.city_id,
                    city.name,
                    city.latitude,
                    city.longitude,
                    city.timezone,
                    city.country_code,
                    city.feature_code,
                    city.admin_region,
                    Jsonb(city.source_record),
                ),
            )

        assert set(cities) == set(CITY_IDS)

    try:
        yield cities
    finally:
        with conn.transaction():
            conn.execute(
                """
                DELETE FROM weather_values
                WHERE first_seen_run_id IN (
                    SELECT run_id FROM ingestion_runs
                    WHERE is_test = TRUE
                    AND code_revision = 'b05-integration'
                )
                """
            )
            conn.execute(
                """
                DELETE FROM ingestion_runs
                WHERE is_test = TRUE
                AND code_revision = 'b05-integration'
                """
            )
            conn.execute(
                "DELETE FROM cities WHERE city_id = ANY(%s)",
                (list(cities),),
            )


def build_fixture_batch(
    name, run_id, cities, settings, retrieved_at
):
    fixture = load_fixture(name)
    responses = {}
    attempts = {}

    for item in fixture["cities"]:
        city_id = item["city_id"]
        city = cities[city_id]

        hourly = dict(item["hourly"])

        hourly["time"] = [
            int(datetime.fromisoformat(
                value.replace("Z", "+00:00")
            ).timestamp())
            for value in hourly["time"]
        ]

        payload = {
            "latitude": city.latitude + 0.01,
            "longitude": city.longitude + 0.01,
            "timezone": "GMT",
            "utc_offset_seconds": 0,
            "hourly_units": {
                "time": "unixtime",
                **item.get(
                    "hourly_units",
                    fixture["hourly_units"],
                ),
            },
            "hourly": hourly,
        }

        raw_path = (
            f"raw/run_id={run_id}/{city_id}/response.json"
        )
        metadata_path = (
            f"raw/run_id={run_id}/{city_id}/response-meta.json"
        )

        raw_file = settings.artifacts_dir / raw_path
        raw_file.parent.mkdir(parents=True, exist_ok=True)

        body = json.dumps(
            payload, ensure_ascii=False
        ).encode("utf-8")

        raw_file.write_bytes(body)
        digest = hashlib.sha256(body).hexdigest()

        metadata = {
            "classification": "generated",
            "fixture_name": name,
            "is_test": True,
            "run_id": str(run_id),
            "city_id": city_id,
            "attempt": 1,
            "response_status": 200,
            "raw_path": raw_path,
            "raw_sha256": digest,
            "retrieved_at_utc": retrieved_at.isoformat(),
        }

        (settings.artifacts_dir / metadata_path).write_text(
            json.dumps(metadata, indent=2),
            encoding="utf-8",
        )

        responses[city_id] = ArchivedResponse(
            url="https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": city.latitude,
                "longitude": city.longitude,
            },
            attempt=1,
            response_status=200,
            retrieved_at_utc=retrieved_at,
            raw_path=raw_path,
            raw_sha256=digest,
            metadata_path=metadata_path,
            content_type="application/json",
            content_encoding=None,
            requested_coordinates={
                "latitude": city.latitude,
                "longitude": city.longitude,
            },
            returned_coordinates={
                "latitude": payload["latitude"],
                "longitude": payload["longitude"],
            },
        )

        attempts[city_id] = [metadata_path]

    batch = transform_batch(
        responses=responses,
        city_references=cities,
        reference_hour=ANCHOR,
        run_id=str(run_id),
        is_test=True,
        artifacts_dir=settings.artifacts_dir,
    )

    return batch, attempts


def publish_fixture(
    conn, cities, settings, name="baseline", minute=5
):
    started_at = ANCHOR + timedelta(minutes=minute)

    with db.forecast_cycle_lock(conn, is_test=True):
        run_id = db.start_forecast_run(
            conn,
            reference_hour=ANCHOR,
            started_at=started_at,
            is_test=True,
            code_revision="b05-integration",
            config_snapshot={"fixture": name},
        )

        batch, attempts = build_fixture_batch(
            name, run_id, cities, settings, started_at
        )

        result, exported = db.publish_and_export(
            conn,
            run_id,
            batch,
            settings,
            is_test=True,
            request_attempts=attempts,
        )

    return run_id, result, exported


def test_full_atomic_publication(
    publication_db,
    publication_cities,
    publication_settings,
):
    conn = publication_db

    run_id, result, exported = publish_fixture(
        conn,
        publication_cities,
        publication_settings,
    )

    assert result.status == "published"
    assert result.expected_cells == 576
    assert result.accepted_cells == 576
    assert result.rejected_cells == 0
    assert result.inserted_cells == 576
    assert result.changed_cells == 0
    assert result.unchanged_cells == 0
    assert exported is True

    assert len(weather_snapshot(conn)) == 576

    audit = conn.execute(
        """
        SELECT status, expected_cells, accepted_cells,
               rejected_cells, inserted_cells,
               published_at, manifest_path
        FROM ingestion_runs
        WHERE run_id = %s
        """,
        (run_id,),
    ).fetchone()

    assert audit[:5] == (
        "published", 576, 576, 0, 576
    )
    assert audit[5] is not None

    manifest_file = (
        publication_settings.artifacts_dir / audit[6]
    )

    assert manifest_file.is_file()

    manifest = json.loads(
        manifest_file.read_text(encoding="utf-8")
    )

    assert manifest["run_id"] == run_id
    assert manifest["accepted_cells"] == 576
    assert len(manifest["cities"]) == 4

    print(
        "B05 BASELINE: published, expected=576, "
        "accepted=576, rejected=0, inserted=576"
    )


@pytest.mark.parametrize(
    "name",
    ["humidity-150", "null-value"],
)
def test_t06_scalar_rejection(
    publication_db,
    publication_cities,
    publication_settings,
    name,
):
    conn = publication_db

    previous_id, previous, exported = publish_fixture(
        conn,
        publication_cities,
        publication_settings,
        name="baseline",
        minute=5,
    )

    assert previous.status == "published"
    assert exported is True

    run_id, result, exported = publish_fixture(
        conn,
        publication_cities,
        publication_settings,
        name=name,
        minute=15,
    )

    assert result.status == "published_with_quarantine"
    assert result.expected_cells == 576
    assert result.accepted_cells == 575
    assert result.rejected_cells == 1
    assert result.inserted_cells == 0
    assert result.changed_cells == 0
    assert result.unchanged_cells == 575
    assert exported is True

    assert (
        result.accepted_cells + result.rejected_cells
        == result.expected_cells
    )

    assert (
        result.inserted_cells
        + result.changed_cells
        + result.unchanged_cells
        == result.accepted_cells
    )

    current_count = conn.execute(
        """
        SELECT COUNT(*)
        FROM weather_values
        WHERE last_seen_run_id = %s
        """,
        (run_id,),
    ).fetchone()[0]

    assert current_count == 575

    old_count = conn.execute(
        """
        SELECT COUNT(*)
        FROM weather_values
        WHERE last_seen_run_id = %s
        """,
        (previous_id,),
    ).fetchone()[0]

    assert old_count == 1
    assert len(weather_snapshot(conn)) == 576

    audit = conn.execute(
        """
        SELECT status, expected_cells, accepted_cells,
               rejected_cells, inserted_cells,
               changed_cells, unchanged_cells,
               manifest, published_at
        FROM ingestion_runs
        WHERE run_id = %s
        """,
        (run_id,),
    ).fetchone()

    assert audit[:7] == (
        "published_with_quarantine",
        576, 575, 1, 0, 0, 575,
    )

    assert audit[8] is not None

    manifest = audit[7]
    assert len(manifest["quarantine"]) == 1

    rejected = manifest["quarantine"][0]

    if name == "humidity-150":
        assert rejected["raw_value"] == 150
    else:
        assert rejected["raw_value"] is None

    stale_run = conn.execute(
        """
        SELECT last_seen_run_id
        FROM weather_values
        WHERE city_id = %s
          AND variable_id = %s
          AND valid_at = %s
        """,
        (
            rejected["city_id"],
            rejected["variable_id"],
            rejected["valid_at_utc"],
        ),
    ).fetchone()[0]

    assert stale_run == previous_id

    quarantine_files = list(
        publication_settings.artifacts_dir.glob(
            f"quarantine/date=*/run_id={run_id}/rejected.jsonl"
        )
    )

    assert len(quarantine_files) == 1

    records = [
        json.loads(line)
        for line in quarantine_files[0]
        .read_text(encoding="utf-8").splitlines()
    ]

    assert len(records) == 1
    assert records[0] == rejected

    print(
        f"T06 {name}: "
        "published_with_quarantine, "
        "expected=576, accepted=575, rejected=1, "
        "inserted=0, changed=0, unchanged=575, "
        "current=575, stale_excluded=1"
    )


from weather_project.clients import RequestFailed


@pytest.mark.parametrize(
    "fault",
    [
        "missing-array",
        "wrong-units",
        "timestamp-gap",
        "timeout",
    ],
)
def test_t07_structural_failure(
    publication_db,
    publication_cities,
    publication_settings,
    fault,
):
    conn = publication_db

    previous_id, previous, exported = publish_fixture(
        conn,
        publication_cities,
        publication_settings,
        name="baseline",
        minute=5,
    )

    assert previous.status == "published"
    assert exported is True

    before = weather_snapshot(conn)

    previous_audit = conn.execute(
        "SELECT * FROM ingestion_runs WHERE run_id = %s",
        (previous_id,),
    ).fetchone()

    started_at = ANCHOR + timedelta(minutes=15)
    attempted_runs = []

    def collect_and_transform(run_id, reference_hour):
        attempted_runs.append(run_id)

        assert reference_hour == ANCHOR

        assert conn.execute(
            """
            SELECT status
            FROM ingestion_runs
            WHERE run_id = %s
            """,
            (run_id,),
        ).fetchone()[0] == "running"

        if fault == "timeout":
            raise RequestFailed(
                "Injected city timeout",
                attempts=[],
            )

        return build_fixture_batch(
            fault,
            run_id,
            publication_cities,
            publication_settings,
            started_at,
        )

    with pytest.raises(Exception) as error:
        db.run_forecast_cycle(
            conn,
            publication_settings,
            is_test=True,
            reference_hour=ANCHOR,
            started_at=started_at,
            code_revision="b05-integration",
            config_snapshot={"fixture": fault},
            collect_and_transform=collect_and_transform,
        )

    assert len(attempted_runs) == 1
    run_id = attempted_runs[0]

    if fault == "timeout":
        assert isinstance(error.value, RequestFailed)

    audit = conn.execute(
        """
        SELECT status, published_at, finished_at,
               accepted_cells, rejected_cells,
               inserted_cells, changed_cells,
               unchanged_cells, error_details
        FROM ingestion_runs
        WHERE run_id = %s
        """,
        (run_id,),
    ).fetchone()

    assert audit is not None
    assert audit[0] == "failed"
    assert audit[1] is None
    assert audit[2] is not None
    assert audit[3:8] == (0, 0, 0, 0, 0)
    assert audit[8]["stage"] == "collection_or_validation"

    assert weather_snapshot(conn) == before

    assert conn.execute(
        "SELECT * FROM ingestion_runs WHERE run_id = %s",
        (previous_id,),
    ).fetchone() == previous_audit

    latest_id = conn.execute(
        """
        SELECT run_id
        FROM ingestion_runs
        WHERE kind = 'forecast'
          AND is_test = TRUE
          AND status IN (
              'published',
              'published_with_quarantine'
          )
        ORDER BY published_at DESC, run_id DESC
        LIMIT 1
        """
    ).fetchone()[0]

    assert latest_id == previous_id

    assert conn.execute(
        """
        SELECT COUNT(*)
        FROM weather_values
        WHERE last_seen_run_id = %s
        """,
        (run_id,),
    ).fetchone()[0] == 0

    assert not (
        publication_settings.artifacts_dir
        / f"manifests/forecast-{run_id}.json"
    ).exists()

    if fault != "timeout":
        raw_files = list(
            publication_settings.artifacts_dir.glob(
                f"raw/run_id={run_id}/*/response.json"
            )
        )
        assert len(raw_files) == 4

    print(
        f"T07 {fault}: failed, "
        f"error={type(error.value).__name__}, "
        "published_at=NULL, new_cells=0, "
        "previous_snapshot_preserved=576, "
        "previous_publication_unchanged"
    )


def test_t09_database_rollback(
    publication_db,
    publication_cities,
    publication_settings,
):
    conn = publication_db

    previous_id, previous, exported = publish_fixture(
        conn,
        publication_cities,
        publication_settings,
        name="baseline",
        minute=5,
    )

    assert previous.status == "published"
    assert exported is True

    before = weather_snapshot(conn)

    previous_audit = conn.execute(
        "SELECT * FROM ingestion_runs WHERE run_id = %s",
        (previous_id,),
    ).fetchone()

    started_at = ANCHOR + timedelta(minutes=15)

    with db.forecast_cycle_lock(conn, is_test=True):
        run_id = db.start_forecast_run(
            conn,
            reference_hour=ANCHOR,
            started_at=started_at,
            is_test=True,
            code_revision="b05-integration",
            config_snapshot={
                "fixture": "baseline",
                "fault": "database_write",
            },
        )

        batch, attempts = build_fixture_batch(
            "baseline",
            run_id,
            publication_cities,
            publication_settings,
            started_at,
        )

        conn.execute(
            """
            CREATE FUNCTION pg_temp.b05_injected_failure()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                IF EXISTS (
                    SELECT 1
                    FROM weather_values
                    WHERE last_seen_run_id =
                          NEW.last_seen_run_id
                      AND city_id <> NEW.city_id
                ) THEN
                    RAISE EXCEPTION
                        'B05 injected failure after prior writes';
                END IF;

                RETURN NEW;
            END;
            $$
            """
        )

        conn.execute(
            """
            CREATE TRIGGER b05_injected_failure
            BEFORE INSERT OR UPDATE ON weather_values
            FOR EACH ROW
            EXECUTE FUNCTION
                pg_temp.b05_injected_failure()
            """
        )

        try:
            with pytest.raises(
                psycopg.errors.RaiseException,
                match="B05 injected failure after prior writes",
            ):
                db.publish_and_export(
                    conn,
                    run_id,
                    batch,
                    publication_settings,
                    is_test=True,
                    request_attempts=attempts,
                )
        finally:
            conn.execute(
                """
                DROP TRIGGER IF EXISTS
                    b05_injected_failure
                ON weather_values
                """
            )

            conn.execute(
                """
                DROP FUNCTION IF EXISTS
                    pg_temp.b05_injected_failure()
                """
            )

    assert weather_snapshot(conn) == before

    assert conn.execute(
        "SELECT * FROM ingestion_runs WHERE run_id = %s",
        (previous_id,),
    ).fetchone() == previous_audit

    audit = conn.execute(
        """
        SELECT status, published_at, finished_at,
               accepted_cells, rejected_cells,
               inserted_cells, changed_cells,
               unchanged_cells, error_details
        FROM ingestion_runs
        WHERE run_id = %s
        """,
        (run_id,),
    ).fetchone()

    assert audit[0] == "failed"
    assert audit[1] is None
    assert audit[2] is not None
    assert audit[3:8] == (0, 0, 0, 0, 0)
    assert audit[8] is not None

    assert conn.execute(
        """
        SELECT COUNT(*)
        FROM weather_values
        WHERE last_seen_run_id = %s
        """,
        (run_id,),
    ).fetchone()[0] == 0

    assert not (
        publication_settings.artifacts_dir
        / f"manifests/forecast-{run_id}.json"
    ).exists()

    print(
        "T09 database failure: "
        "injected after prior writes, "
        "full rollback, status=failed, "
        "published_at=NULL, new_cells=0, "
        "previous_snapshot_preserved=576, "
        "previous_publication_unchanged"
    )


def test_t09_export_failure_and_retry(
    publication_db,
    publication_cities,
    publication_settings,
    monkeypatch,
):
    conn = publication_db

    previous_id, previous, exported = publish_fixture(
        conn,
        publication_cities,
        publication_settings,
        name="baseline",
        minute=5,
    )

    assert previous.status == "published"
    assert exported is True

    original_writer = db.write_artifact_atomic

    def failing_writer(target, content):
        raise OSError("B05 injected export failure")

    monkeypatch.setattr(
        db,
        "write_artifact_atomic",
        failing_writer,
    )

    run_id, result, exported = publish_fixture(
        conn,
        publication_cities,
        publication_settings,
        name="baseline",
        minute=15,
    )

    assert result.status == "published"
    assert result.accepted_cells == 576
    assert result.rejected_cells == 0
    assert result.inserted_cells == 0
    assert result.changed_cells == 0
    assert result.unchanged_cells == 576
    assert exported is False

    audit = conn.execute(
        """
        SELECT status, published_at,
               manifest_path, manifest, error_details
        FROM ingestion_runs
        WHERE run_id = %s
        """,
        (run_id,),
    ).fetchone()

    assert audit[0] == "published"
    assert audit[1] is not None

    warning = audit[4]["artifact_export_warning"]

    assert warning["retryable"] is True
    assert warning["error_type"] == "OSError"

    manifest_file = (
        publication_settings.artifacts_dir / audit[2]
    )

    assert not manifest_file.exists()

    committed_snapshot = weather_snapshot(conn)

    assert len(committed_snapshot) == 576

    with psycopg.connect(
        host="127.0.0.1",
        port=55433,
        dbname="swm_test",
        user="b05_admin",
        password=os.environ["SWM_B05_TEST_PASSWORD"],
        autocommit=True,
    ) as observer:
        assert observer.execute(
            """
            SELECT COUNT(*)
            FROM weather_values
            WHERE last_seen_run_id = %s
            """,
            (run_id,),
        ).fetchone()[0] == 576

        assert observer.execute(
            """
            SELECT status
            FROM ingestion_runs
            WHERE run_id = %s
            """,
            (run_id,),
        ).fetchone()[0] == "published"

    run_count = conn.execute(
        "SELECT COUNT(*) FROM ingestion_runs"
    ).fetchone()[0]

    print(
        "T09 export failure: "
        "status=published, committed_cells=576, "
        "warning_recorded, export=False"
    )

    monkeypatch.setattr(
        db,
        "write_artifact_atomic",
        original_writer,
    )

    retried = db.export_forecast_artifacts(
        conn,
        run_id,
        publication_settings,
        is_test=True,
    )

    assert retried is True
    assert manifest_file.is_file()

    exported_manifest = json.loads(
        manifest_file.read_text(encoding="utf-8")
    )

    assert exported_manifest == audit[3]
    assert weather_snapshot(conn) == committed_snapshot

    after = conn.execute(
        """
        SELECT status, published_at,
               manifest_path, manifest, error_details
        FROM ingestion_runs
        WHERE run_id = %s
        """,
        (run_id,),
    ).fetchone()

    assert after[:4] == audit[:4]

    assert "artifact_export_warning" not in (
        after[4] or {}
    )

    assert conn.execute(
        "SELECT COUNT(*) FROM ingestion_runs"
    ).fetchone()[0] == run_count

    assert db.export_forecast_artifacts(
        conn,
        run_id,
        publication_settings,
        is_test=True,
    ) is True

    assert weather_snapshot(conn) == committed_snapshot

    print(
        "T09 export retry: "
        "export=True, warning_cleared, "
        "manifest_restored, no_republication, "
        "snapshot_unchanged=576"
    )
