"""B07 / T14 lineage verification tests."""

import hashlib
from pathlib import Path
import json

import pytest

from weather_project.lineage import (
    TraceError,
    safe_archive_path,
    resolve_json_pointer,
    verify_archived_source,
)


@pytest.fixture
def archived_source(tmp_path):
    root = tmp_path / "test"
    folder = root / "raw" / "sample"
    folder.mkdir(parents=True)

    payload = {
        "hourly": {
            "temperature_2m": [30.5, 32.5, 34.5]
        }
    }

    body = json.dumps(payload).encode("utf-8")
    digest = hashlib.sha256(body).hexdigest()
    relative = "raw/sample/response.bin"

    (folder / "response.bin").write_bytes(body)

    request = {
        "method": "GET",
        "url": "https://api.open-meteo.com/v1/forecast",
        "params": {"timezone": "GMT"},
        "is_test": True,
    }

    metadata = {
        "raw_path": relative,
        "raw_sha256": digest,
        "response_status": 200,
    }

    (folder / "request.json").write_text(
        json.dumps(request), encoding="utf-8"
    )

    (folder / "response-meta.json").write_text(
        json.dumps(metadata), encoding="utf-8"
    )

    return root, relative, digest


def test_archive_hash_and_pointer(archived_source):
    root, relative, digest = archived_source

    result = verify_archived_source(
        root, relative, digest,
        "/hourly/temperature_2m/1",
    )

    assert result["raw_value"] == 32.5
    assert result["computed_sha256"] == digest
    assert result["hash_verified"] is True
    assert result["request"]["method"] == "GET"


def test_trace_reproducible(archived_source):
    root, relative, digest = archived_source

    args = (
        root, relative, digest,
        "/hourly/temperature_2m/0",
    )

    assert verify_archived_source(*args) == (
        verify_archived_source(*args)
    )


def test_modified_raw_rejected(archived_source):
    root, relative, digest = archived_source

    with (root / relative).open("ab") as f:
        f.write(b" ")

    with pytest.raises(TraceError, match="SHA-256"):
        verify_archived_source(
            root, relative, digest,
            "/hourly/temperature_2m/0",
        )


def test_wrong_hash_rejected(archived_source):
    root, relative, _ = archived_source

    with pytest.raises(TraceError, match="SHA-256"):
        verify_archived_source(
            root, relative, "0" * 64,
            "/hourly/temperature_2m/0",
        )


@pytest.mark.parametrize("pointer", [
    "/hourly/temperature_2m/99",
    "/hourly/temperature_2m/-1",
    "/hourly/temperature_2m/01",
    "/hourly/missing",
    "/hourly/~2",
    "hourly/temperature_2m/0",
])
def test_invalid_pointer_rejected(archived_source, pointer):
    root, relative, digest = archived_source

    with pytest.raises(TraceError):
        verify_archived_source(
            root, relative, digest, pointer
        )


def test_pointer_escaping():
    assert resolve_json_pointer(
        {"a/b": {"~key": 42}},
        "/a~1b/~0key",
    ) == 42


@pytest.mark.parametrize("path", [
    "/etc/passwd",
    "../response.bin",
    "raw/../../response.bin",
    r"C:\Windows\response.bin",
    "C:/Windows/response.bin",
])
def test_unsafe_path_rejected(tmp_path, path):
    with pytest.raises(TraceError):
        safe_archive_path(tmp_path, path)


def test_missing_archive_rejected(tmp_path):
    with pytest.raises(TraceError):
        safe_archive_path(tmp_path, "missing.bin")


def test_symlink_escape_rejected(tmp_path):
    root = tmp_path / "artifacts"
    root.mkdir()

    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"outside")

    (root / "link.bin").symlink_to(outside)

    with pytest.raises(TraceError):
        safe_archive_path(root, "link.bin")


def test_production_cannot_read_test_archive(archived_source):
    root, relative, _ = archived_source

    with pytest.raises(TraceError):
        safe_archive_path(
            root.parent,
            "test/" + relative,
        )


def test_metadata_hash_mismatch(archived_source):
    root, relative, digest = archived_source

    p = (root / relative).parent / "response-meta.json"
    metadata = json.loads(p.read_text())
    metadata["raw_sha256"] = "0" * 64
    p.write_text(json.dumps(metadata))

    with pytest.raises(TraceError):
        verify_archived_source(
            root, relative, digest,
            "/hourly/temperature_2m/0",
        )


def test_archive_mode_mismatch(archived_source):
    root, relative, digest = archived_source

    p = (root / relative).parent / "request.json"
    request = json.loads(p.read_text())
    request["is_test"] = False
    p.write_text(json.dumps(request))

    with pytest.raises(TraceError):
        verify_archived_source(
            root, relative, digest,
            "/hourly/temperature_2m/0",
        )


from datetime import datetime, timedelta, timezone

from weather_project import lineage


ANCHOR = datetime(2026, 1, 1, tzinfo=timezone.utc)
CITY_IDS = (104515, 105343, 108410, 110336)


@pytest.fixture
def aggregate_snapshot(monkeypatch):
    rows = []

    for city_index, city_id in enumerate(CITY_IDS):
        for hour in range(48):
            rows.append({
                "city_id": city_id,
                "variable_id": 1,
                "valid_at": ANCHOR + timedelta(hours=hour),
                "value": float(30 + hour + city_index),
                "unit": "°C",
                "run_id": 7,
                "last_seen_run_id": 7,
            })

    snapshot = {
        "run_id": 7,
        "reference_hour": ANCHOR,
        "is_test": True,
        "config_snapshot": {
            "alert_threshold_c": 40
        },
        "rows": rows,
    }

    def synthetic_trace(
        city_id, variable_id, forecast_hour,
        selected_snapshot, *, artifacts_dir
    ):
        row = next(
            row for row in selected_snapshot["rows"]
            if row["city_id"] == city_id
            and row["variable_id"] == variable_id
            and row["valid_at"] == forecast_hour
        )

        return {
            "business_key": {
                "city_id": city_id,
                "variable_id": variable_id,
                "valid_at": forecast_hour.isoformat(),
            },
            "displayed_value": row["value"],
            "unit": row["unit"],
            "run_id": row["run_id"],
        }

    monkeypatch.setattr(
        lineage, "trace_cell", synthetic_trace
    )

    return snapshot


@pytest.mark.parametrize(
    "metric, expected, count",
    [
        ("moving_avg_3h", 31.0, 3),
        ("hourly_change", 1.0, 2),
        ("city_rank", 4, 4),
    ],
)
def test_hourly_metric(
    aggregate_snapshot, tmp_path,
    metric, expected, count
):
    result = lineage.trace_hourly_metric(
        metric, CITY_IDS[0], 1,
        ANCHOR + timedelta(hours=2),
        aggregate_snapshot,
        artifacts_dir=tmp_path,
    )

    assert result["value"] == expected
    assert len(result["contributing_cells"]) == count
    assert result["coverage"]["complete"] is True


def test_hourly_missing_previous(
    aggregate_snapshot, tmp_path
):
    aggregate_snapshot["rows"] = [
        row for row in aggregate_snapshot["rows"]
        if not (
            row["city_id"] == CITY_IDS[0]
            and row["valid_at"] == ANCHOR
            + timedelta(hours=1)
        )
    ]

    result = lineage.trace_hourly_metric(
        "hourly_change", CITY_IDS[0], 1,
        ANCHOR + timedelta(hours=2),
        aggregate_snapshot,
        artifacts_dir=tmp_path,
    )

    assert result["value"] is None
    assert len(result["missing_keys"]) == 1


def test_hourly_dense_rank_tie(
    aggregate_snapshot, tmp_path
):
    for row in aggregate_snapshot["rows"]:
        if row["city_id"] == CITY_IDS[2]:
            row["value"] += 1

    result = lineage.trace_hourly_metric(
        "city_rank", CITY_IDS[0], 1,
        ANCHOR + timedelta(hours=2),
        aggregate_snapshot,
        artifacts_dir=tmp_path,
    )

    assert result["value"] == 3
    assert len(result["contributing_cells"]) == 4


@pytest.mark.parametrize(
    "metric, expected, count",
    [
        ("hot_hours", 14, 24),
        ("max_temperature", 54.0, 24),
        ("city_rank", 4, 96),
    ],
)
def test_heat_metric(
    aggregate_snapshot, tmp_path,
    metric, expected, count
):
    result = lineage.trace_heat_metric(
        metric, CITY_IDS[0],
        aggregate_snapshot,
        artifacts_dir=tmp_path,
    )

    assert result["value"] == expected
    assert len(result["contributing_cells"]) == count


def test_heat_first_exceedance(
    aggregate_snapshot, tmp_path
):
    result = lineage.trace_heat_metric(
        "first_exceedance", CITY_IDS[0],
        aggregate_snapshot,
        artifacts_dir=tmp_path,
    )

    assert result["value"] == (
        ANCHOR + timedelta(hours=11)
    ).isoformat()


def test_heat_missing_hour(
    aggregate_snapshot, tmp_path
):
    aggregate_snapshot["rows"] = [
        row for row in aggregate_snapshot["rows"]
        if not (
            row["city_id"] == CITY_IDS[0]
            and row["valid_at"] == ANCHOR
            + timedelta(hours=10)
        )
    ]

    result = lineage.trace_heat_metric(
        "hot_hours", CITY_IDS[0],
        aggregate_snapshot,
        artifacts_dir=tmp_path,
    )

    assert result["value"] is None
    assert len(result["contributing_cells"]) == 23
    assert len(result["missing_keys"]) == 1


def test_heat_missing_threshold(
    aggregate_snapshot, tmp_path
):
    aggregate_snapshot["config_snapshot"] = {}

    result = lineage.trace_heat_metric(
        "hot_hours", CITY_IDS[0],
        aggregate_snapshot,
        artifacts_dir=tmp_path,
    )

    assert result["value"] is None
    assert result["threshold_c"] is None


@pytest.mark.parametrize(
    "metric, expected",
    [
        ("daily_average", 62.5),
        ("available_hours_average", 62.5),
        ("daily_max_available", 74.0),
        ("daily_coverage_ratio", 1.0),
        ("window_coverage_ratio", 1.0),
    ],
)
def test_daily_metric(
    aggregate_snapshot, tmp_path,
    metric, expected
):
    result = lineage.trace_daily_metric(
        metric, CITY_IDS[0], 1,
        "2026-01-02",
        aggregate_snapshot,
        artifacts_dir=tmp_path,
    )

    assert result["value"] == expected
    assert len(result["contributing_cells"]) == 24
    assert result["coverage"]["full_day_complete"] is True


def test_partial_local_day(
    aggregate_snapshot, tmp_path
):
    result = lineage.trace_daily_metric(
        "daily_average", CITY_IDS[0], 1,
        "2026-01-01",
        aggregate_snapshot,
        artifacts_dir=tmp_path,
    )

    assert result["value"] is None
    assert result["coverage"]["available_hours"] == 21
    assert result["coverage"]["expected_window_hours"] == 21
    assert result["coverage"]["window_coverage_complete"] is True
    assert result["coverage"]["full_day_complete"] is False
    assert result["daily_status"] == "partial"


def test_daily_missing_cell(
    aggregate_snapshot, tmp_path
):
    aggregate_snapshot["rows"] = [
        row for row in aggregate_snapshot["rows"]
        if not (
            row["city_id"] == CITY_IDS[0]
            and row["valid_at"] == ANCHOR
            + timedelta(hours=24)
        )
    ]

    result = lineage.trace_daily_metric(
        "daily_average", CITY_IDS[0], 1,
        "2026-01-02",
        aggregate_snapshot,
        artifacts_dir=tmp_path,
    )

    assert result["value"] is None
    assert result["coverage"]["available_hours"] == 23
    assert len(result["missing_keys"]) == 1


def write_source(root, source, city_id, run_id,
                 retrieved, payload, params, **metadata):
    relative = (
        f"raw/source={source}/city={city_id}/"
        f"date={retrieved.date().isoformat()}/"
        f"run_id={run_id}/attempt=1/response.bin"
    )

    raw = root / relative
    raw.parent.mkdir(parents=True, exist_ok=True)

    body = json.dumps(
        payload, ensure_ascii=False
    ).encode("utf-8")

    raw.write_bytes(body)
    digest = hashlib.sha256(body).hexdigest()

    request = {
        "method": "GET",
        "source": source,
        "city": str(city_id),
        "run_id": str(run_id),
        "attempt": 1,
        "is_test": True,
        "finished_at_utc": retrieved.isoformat(),
        "url": (
            lineage.FORECAST_URL
            if source == "forecast"
            else lineage.GEOCODING_URL
        ),
        "params": params,
    }

    response_meta = {
        "raw_path": relative,
        "raw_sha256": digest,
        "response_status": 200,
        "retrieved_at_utc": retrieved.isoformat(),
        **metadata,
    }

    (raw.parent / "request.json").write_text(
        json.dumps(request), encoding="utf-8"
    )

    (raw.parent / "response-meta.json").write_text(
        json.dumps(response_meta), encoding="utf-8"
    )

    return relative, digest


@pytest.fixture
def verified_snapshot(tmp_path):
    root = tmp_path / "test"
    root.mkdir()

    geo_time = ANCHOR - timedelta(minutes=10)
    forecast_time = ANCHOR + timedelta(minutes=5)

    specs = [
        {"city_id": city_id, "name": name, "query": query}
        for city_id, name, query in zip(
            CITY_IDS,
            ("Makkah", "Jeddah", "Riyadh", "Dammam"),
            ("Mecca", "Jeddah", "Riyadh", "Dammam"),
        )
    ]

    geo_config = {"cities": specs, "is_test": True}

    geo_manifest = {
        "run_id": 1,
        "kind": "bootstrap",
        "status": "published",
        "is_test": True,
        "cities": [],
    }

    snapshot = {
        "run_id": 2,
        "reference_hour": ANCHOR,
        "is_test": True,
        "config_snapshot": {"alert_threshold_c": 40},
        "city_references": {},
        "rows": [],
    }

    for index, spec in enumerate(specs):
        city_id = spec["city_id"]

        coordinates = {
            "latitude": 21.0 + index,
            "longitude": 39.0 + index,
        }

        candidate = {
            "id": city_id,
            "name": spec["name"],
            "country_code": "SA",
            "feature_code": "PPLA",
            "timezone": "Asia/Riyadh",
            "admin1": "Synthetic",
            **coordinates,
        }

        geo_path, geo_hash = write_source(
            root, "geocoding", city_id, 1, geo_time,
            {"results": [
                {**candidate, "feature_code": "AIRP"},
                candidate,
            ]},
            {
                "name": spec["query"],
                "countryCode": "SA",
                "count": 20,
                "language": "en",
                "format": "json",
            },
        )

        geo_manifest["cities"].append({
            "city_id": city_id,
            "query": spec["query"],
            "raw_path": geo_path,
            "raw_sha256": geo_hash,
            "retrieved_at_utc": geo_time.isoformat(),
            "selected_json_pointer": "/results/1",
        })

        snapshot["city_references"][city_id] = {
            "city_id": city_id,
            "name": spec["name"],
            "timezone": "Asia/Riyadh",
            "country_code": "SA",
            "feature_code": "PPLA",
            "admin_region": "Synthetic",
            "source_record": candidate,
            "geo_run_id": 1,
            "geo_run_kind": "bootstrap",
            "geo_run_status": "published",
            "geo_run_is_test": True,
            "geo_published_at": geo_time,
            "geo_config_snapshot": geo_config,
            "geo_manifest": geo_manifest,
            "geo_retrieved_at": geo_time,
            "geo_raw_path": geo_path,
            "geo_raw_sha256": geo_hash,
            **coordinates,
        }

        returned = {
            "latitude": coordinates["latitude"] + 0.01,
            "longitude": coordinates["longitude"] + 0.01,
        }

        payload = {
            **returned,
            "timezone": "GMT",
            "utc_offset_seconds": 0,
            "hourly_units": {
                "time": "unixtime",
                "temperature_2m": "°C",
                "relative_humidity_2m": "%",
                "apparent_temperature": "°C",
            },
            "hourly": {
                "time": [
                    int(ANCHOR.timestamp()) + h * 3600
                    for h in range(48)
                ],
                "temperature_2m": [
                    30 + h + index for h in range(48)
                ],
                "relative_humidity_2m": [60] * 48,
                "apparent_temperature": [
                    32 + h + index for h in range(48)
                ],
            },
        }

        raw_path, digest = write_source(
            root, "forecast", city_id, 2,
            forecast_time, payload,
            {
                **coordinates,
                "hourly": (
                    "temperature_2m,"
                    "relative_humidity_2m,"
                    "apparent_temperature"
                ),
                "start_hour": ANCHOR.strftime(
                    "%Y-%m-%dT%H:%M"
                ),
                "end_hour": (
                    ANCHOR + timedelta(hours=47)
                ).strftime("%Y-%m-%dT%H:%M"),
                "timezone": "GMT",
                "timeformat": "unixtime",
                "temperature_unit": "celsius",
            },
            requested_coordinates=coordinates,
            returned_coordinates=returned,
        )

        for variable_id, (field, unit) in (
            lineage.EXPECTED_VARIABLES.items()
        ):
            for hour in range(48):
                snapshot["rows"].append({
                    "city_id": city_id,
                    "variable_id": variable_id,
                    "valid_at": ANCHOR + timedelta(hours=hour),
                    "value": float(payload["hourly"][field][hour]),
                    "unit": unit,
                    "run_id": 2,
                    "last_seen_run_id": 2,
                    "retrieved_at": forecast_time,
                    "raw_path": raw_path,
                    "raw_sha256": digest,
                    "json_pointer": f"/hourly/{field}/{hour}",
                })

    snapshot["status"] = "published"

    manifest_cities = []

    for city_id in CITY_IDS:
        row = next(
            row for row in snapshot["rows"]
            if row["city_id"] == city_id
        )

        metadata_path = (
            Path(row["raw_path"]).parent
            / "response-meta.json"
        ).as_posix()

        manifest_cities.append({
            "city_id": city_id,
            "raw_path": row["raw_path"],
            "raw_sha256": row["raw_sha256"],
            "metadata_path": metadata_path,
            "retrieved_at_utc": row["retrieved_at"].isoformat(),
            "attempt_metadata_paths": [metadata_path],
        })

    snapshot["manifest"] = {
        "run_id": snapshot["run_id"],
        "kind": "forecast",
        "status": "published",
        "is_test": True,
        "reference_hour": ANCHOR.isoformat(),
        "expected_cells": 576,
        "accepted_cells": 576,
        "rejected_cells": 0,
        "cities": manifest_cities,
    }

    return root, snapshot


@pytest.mark.parametrize(
    "variable_id, expected, unit",
    [(1, 32.0, "°C"), (2, 60.0, "%"), (3, 34.0, "°C")],
)
def test_t14_verified_cell(
    verified_snapshot, variable_id, expected, unit
):
    root, snapshot = verified_snapshot
    hour = ANCHOR + timedelta(hours=2)

    result = lineage.trace_cell(
        CITY_IDS[0], variable_id, hour,
        snapshot, artifacts_dir=root,
    )

    assert result["displayed_value"] == expected
    assert result["unit"] == unit
    assert result["run_id"] == 2

    source = result["forecast_source"]

    assert source["hash_verified"] is True
    assert hashlib.sha256(
        (root / source["raw_path"]).read_bytes()
    ).hexdigest() == source["raw_sha256"]

    geo = result["geographic_lineage"]

    assert geo["geo_run_id"] == 1
    assert geo["geocoding_source"]["json_pointer"] == "/results/1"
    assert geo["geocoding_source"]["hash_verified"] is True
    assert result["transformation"]["view"] == "v_weather_enriched"

    assert result == lineage.trace_cell(
        CITY_IDS[0], variable_id, hour,
        snapshot, artifacts_dir=root,
    )


@pytest.mark.parametrize("field, invalid", [
    ("value", 999.0),
    ("unit", "F"),
    ("last_seen_run_id", 99),
    ("json_pointer", "/hourly/temperature_2m/3"),
    ("raw_sha256", "0" * 64),
])
def test_t14_invalid_cell_rejected(
    verified_snapshot, field, invalid
):
    root, snapshot = verified_snapshot

    row = next(
        r for r in snapshot["rows"]
        if r["city_id"] == CITY_IDS[0]
        and r["variable_id"] == 1
        and r["valid_at"] == ANCHOR
    )

    row[field] = invalid

    with pytest.raises(TraceError):
        lineage.trace_cell(
            CITY_IDS[0], 1, ANCHOR,
            snapshot, artifacts_dir=root,
        )


def test_t14_geographic_manifest_mismatch(verified_snapshot):
    root, snapshot = verified_snapshot

    city = snapshot["city_references"][CITY_IDS[0]]
    city["geo_manifest"]["cities"][0][
        "selected_json_pointer"
    ] = "/results/0"

    with pytest.raises(TraceError):
        lineage.trace_geography(
            CITY_IDS[0], snapshot, artifacts_dir=root
        )


def test_t14_verified_aggregate(verified_snapshot):
    root, snapshot = verified_snapshot

    result = lineage.trace_hourly_metric(
        "moving_avg_3h", CITY_IDS[0], 1,
        ANCHOR + timedelta(hours=2),
        snapshot, artifacts_dir=root,
    )

    assert result["value"] == 31.0
    assert len(result["contributing_cells"]) == 3

    for cell in result["contributing_cells"]:
        assert cell["forecast_source"]["hash_verified"]
        assert cell["geographic_lineage"][
            "geocoding_source"
        ]["hash_verified"]


def test_t14_verified_heat_rank(verified_snapshot):
    root, snapshot = verified_snapshot

    result = lineage.trace_heat_metric(
        "city_rank", CITY_IDS[0],
        snapshot, artifacts_dir=root,
    )

    assert result["value"] == 4
    assert len(result["contributing_cells"]) == 96

    assert all(
        cell["forecast_source"]["hash_verified"]
        for cell in result["contributing_cells"]
    )


def test_t14_verified_daily_average(verified_snapshot):
    root, snapshot = verified_snapshot

    result = lineage.trace_daily_metric(
        "daily_average", CITY_IDS[0], 1,
        "2026-01-02", snapshot,
        artifacts_dir=root,
    )

    assert result["value"] == 62.5
    assert len(result["contributing_cells"]) == 24

    assert all(
        cell["forecast_source"]["hash_verified"]
        for cell in result["contributing_cells"]
    )


from test_analytics import analytics_db, create_run
from psycopg.rows import dict_row


def test_t14_postgresql_lineage(
    analytics_db, verified_snapshot
):
    conn = analytics_db
    root, snapshot = verified_snapshot

    run_id = create_run(conn, threshold=40)

    for row in snapshot["rows"]:
        conn.execute("""
            INSERT INTO public.weather_values (
                city_id, variable_id, valid_at,
                value, unit, retrieved_at,
                raw_path, raw_sha256, json_pointer,
                first_seen_run_id,
                last_seen_run_id,
                last_changed_run_id,
                first_seen_at,
                last_seen_at,
                last_changed_at
            )
            VALUES (
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s
            )
        """, (
            row["city_id"],
            row["variable_id"],
            row["valid_at"],
            row["value"],
            row["unit"],
            row["retrieved_at"],
            row["raw_path"],
            row["raw_sha256"],
            row["json_pointer"],
            run_id, run_id, run_id,
            row["retrieved_at"],
            row["retrieved_at"],
            row["retrieved_at"],
        ))

    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""
            SELECT * FROM public.v_weather_enriched
        """)
        sql_rows = cur.fetchall()

        assert len(sql_rows) == 576

        original = {
            (
                r["city_id"],
                r["variable_id"],
                r["valid_at"],
            ): r
            for r in snapshot["rows"]
        }

        for row in sql_rows:
            key = (
                row["city_id"],
                row["variable_id"],
                row["valid_at"],
            )

            expected = original[key]

            for field in (
                "value", "unit", "retrieved_at",
                "raw_path", "raw_sha256",
                "json_pointer",
            ):
                assert row[field] == expected[field]

            assert row["run_id"] == run_id
            assert row["last_seen_run_id"] == run_id

        print("SQL enriched rows matched: 576/576")

        # Compare SQL results with verified synthetic traces.
        # The fixture archive uses run 2; PostgreSQL assigns
        # its own identity, so compare the business values
        # without claiming that the run IDs are identical.

        hour = ANCHOR + timedelta(hours=2)

        cur.execute("""
            SELECT *
            FROM public.v_hourly_analytics
            WHERE city_id = %s
              AND variable_id = 1
              AND valid_at = %s
        """, (CITY_IDS[0], hour))

        hourly = cur.fetchone()

        for metric in (
            "moving_avg_3h",
            "hourly_change",
            "city_rank",
        ):
            trace = lineage.trace_hourly_metric(
                metric, CITY_IDS[0], 1, hour,
                snapshot, artifacts_dir=root,
            )

            assert trace["value"] == pytest.approx(
                float(hourly[metric])
            )

        print("SQL hourly metrics matched: 3/3")

        cur.execute("""
            SELECT *
            FROM public.v_city_summary
            WHERE city_id = %s
        """, (CITY_IDS[0],))

        heat = cur.fetchone()

        for metric in (
            "hot_hours",
            "max_temperature",
            "city_rank",
        ):
            trace = lineage.trace_heat_metric(
                metric, CITY_IDS[0],
                snapshot, artifacts_dir=root,
            )

            assert trace["value"] == pytest.approx(
                float(heat[metric])
            )

        first = lineage.trace_heat_metric(
            "first_exceedance", CITY_IDS[0],
            snapshot, artifacts_dir=root,
        )

        assert first["value"] == (
            heat["first_exceedance"].isoformat()
        )

        print("SQL heat metrics matched: 4/4")

        cur.execute("""
            SELECT *
            FROM public.v_daily_analytics
            WHERE city_id = %s
              AND variable_id = 1
              AND local_date = DATE '2026-01-02'
        """, (CITY_IDS[0],))

        daily = cur.fetchone()

        for metric in (
            "daily_average",
            "available_hours_average",
            "daily_max_available",
            "daily_coverage_ratio",
            "window_coverage_ratio",
        ):
            trace = lineage.trace_daily_metric(
                metric, CITY_IDS[0], 1,
                "2026-01-02",
                snapshot, artifacts_dir=root,
            )

            assert trace["value"] == pytest.approx(
                float(daily[metric])
            )

        print("SQL daily metrics matched: 5/5")
        print("B07 SQL comparison: PASS")


def test_t14_forecast_manifest_verified(verified_snapshot):
    root, snapshot = verified_snapshot

    result = lineage.trace_cell(
        CITY_IDS[0], 1, ANCHOR,
        snapshot, artifacts_dir=root,
    )

    assert result["forecast_source"]["manifest_verified"]
    assert result["forecast_source"]["manifest_run_id"] == 2


@pytest.mark.parametrize("field, invalid", [
    ("raw_sha256", "0" * 64),
    ("raw_path", "incorrect/response.bin"),
    ("metadata_path", "incorrect/response-meta.json"),
    ("attempt_metadata_paths", []),
])
def test_t14_forecast_manifest_source_mismatch(
    verified_snapshot, field, invalid
):
    root, snapshot = verified_snapshot

    snapshot["manifest"]["cities"][0][field] = invalid

    with pytest.raises(
        TraceError, match="Forecast manifest source mismatch"
    ):
        lineage.trace_cell(
            CITY_IDS[0], 1, ANCHOR,
            snapshot, artifacts_dir=root,
        )


def test_t14_forecast_manifest_run_mismatch(verified_snapshot):
    root, snapshot = verified_snapshot

    snapshot["manifest"]["run_id"] = 99

    with pytest.raises(
        TraceError, match="Forecast manifest identity mismatch"
    ):
        lineage.trace_cell(
            CITY_IDS[0], 1, ANCHOR,
            snapshot, artifacts_dir=root,
        )


def test_t14_missing_forecast_manifest(verified_snapshot):
    root, snapshot = verified_snapshot

    del snapshot["manifest"]

    with pytest.raises(
        TraceError, match="Missing forecast manifest"
    ):
        lineage.trace_cell(
            CITY_IDS[0], 1, ANCHOR,
            snapshot, artifacts_dir=root,
        )


import os
import psycopg


@pytest.fixture
def snapshot_test_connection():
    if os.getenv("SWM_B06_INTEGRATION") != "1":
        pytest.skip("Explicit integration opt-in required")

    with psycopg.connect(
        host="127.0.0.1",
        port=55435,
        dbname="swm_test",
        user="b06_admin",
        password=os.environ["SWM_B06_TEST_PASSWORD"],
    ) as conn:
        yield conn


def test_snapshot_rejects_test_database(
    snapshot_test_connection
):
    conn = snapshot_test_connection

    with pytest.raises(
        TraceError,
        match="Production snapshot requires swm database",
    ):
        lineage.capture_trace_snapshot(conn)

    from psycopg.pq import TransactionStatus

    assert conn.info.transaction_status == (
        TransactionStatus.IDLE
    )


def test_snapshot_rejects_active_transaction(
    snapshot_test_connection
):
    conn = snapshot_test_connection

    conn.execute("SELECT 1")

    with pytest.raises(
        TraceError,
        match="Snapshot connection must be idle",
    ):
        lineage.capture_trace_snapshot(conn)

    conn.rollback()


def test_t14_capture_snapshot(verified_snapshot):
    from psycopg.types.json import Jsonb
    from psycopg.pq import TransactionStatus

    if os.getenv("SWM_B07_INTEGRATION") != "1":
        pytest.skip("Explicit B07 integration opt-in required")

    # Verify the disposable target through the database connection itself.
    # A containerized test runner must not need the host Docker socket merely
    # to inspect a label. The host-side harness creates and labels the test
    # container and installs this marker before enabling the integration test.
    with psycopg.connect(
        host="127.0.0.1", port=55436, dbname="swm", user="b07_admin",
        password=os.environ["SWM_B07_TEST_PASSWORD"],
    ) as isolation_check:
        identity = isolation_check.execute("""
            SELECT current_database(), current_user,
                   shobj_description(oid, 'pg_database')
            FROM pg_database WHERE datname = current_database()
        """).fetchone()
        assert identity == (
            "swm", "b07_admin", "swm-b07-synthetic-test",
        ), "B07 requires its explicitly marked disposable database"

    root, snapshot = verified_snapshot

    # Convert only the synthetic fixture to the production
    # contract inside the isolated B07 environment.
    production_root = root.parent / "artifacts"
    root.rename(production_root)
    root = production_root

    for path in root.rglob("request.json"):
        request = json.loads(path.read_text(encoding="utf-8"))
        request["is_test"] = False
        path.write_text(
            json.dumps(request), encoding="utf-8"
        )

    snapshot["is_test"] = False
    snapshot["manifest"]["is_test"] = False

    for city in snapshot["city_references"].values():
        city["geo_run_is_test"] = False
        city["geo_config_snapshot"]["is_test"] = False
        city["geo_manifest"]["is_test"] = False

    with psycopg.connect(
        host="127.0.0.1",
        port=55436,
        dbname="swm",
        user="b07_admin",
        password=os.environ["SWM_B07_TEST_PASSWORD"],
        autocommit=True,
    ) as conn:

        assert conn.execute(
            "SELECT current_database()"
        ).fetchone()[0] == "swm"

        for table in (
            "cities", "ingestion_runs", "weather_values"
        ):
            assert conn.execute(
                f"SELECT COUNT(*) FROM public.{table}"
            ).fetchone()[0] == 0

        try:
            geo = snapshot["city_references"][CITY_IDS[0]]

            with conn.transaction():
                conn.execute("""
                    INSERT INTO public.ingestion_runs (
                        run_id, kind, is_test, status,
                        reference_hour, started_at,
                        finished_at, published_at,
                        config_snapshot, manifest
                    )
                    OVERRIDING SYSTEM VALUE
                    VALUES (
                        1, 'bootstrap', FALSE, 'published',
                        %s, %s, %s, %s, %s, %s
                    )
                """, (
                    ANCHOR,
                    geo["geo_retrieved_at"],
                    geo["geo_retrieved_at"],
                    geo["geo_published_at"],
                    Jsonb(geo["geo_config_snapshot"]),
                    Jsonb(geo["geo_manifest"]),
                ))

                conn.execute("""
                    INSERT INTO public.ingestion_runs (
                        run_id, kind, is_test, status,
                        reference_hour, started_at,
                        finished_at, published_at,
                        config_snapshot, manifest,
                        expected_cells, accepted_cells,
                        rejected_cells
                    )
                    OVERRIDING SYSTEM VALUE
                    VALUES (
                        2, 'forecast', FALSE, 'published',
                        %s, %s, %s, %s, %s, %s,
                        576, 576, 0
                    )
                """, (
                    ANCHOR, ANCHOR,
                    ANCHOR + timedelta(minutes=5),
                    ANCHOR + timedelta(minutes=5),
                    Jsonb(snapshot["config_snapshot"]),
                    Jsonb(snapshot["manifest"]),
                ))

                for city in snapshot["city_references"].values():
                    conn.execute("""
                        INSERT INTO public.cities (
                            city_id, name, latitude,
                            longitude, timezone,
                            country_code, feature_code,
                            admin_region, source_record,
                            geo_run_id, geo_retrieved_at,
                            geo_raw_path, geo_raw_sha256
                        )
                        VALUES (
                            %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s,
                            %s, %s, %s
                        )
                    """, (
                        city["city_id"],
                        city["name"],
                        city["latitude"],
                        city["longitude"],
                        city["timezone"],
                        city["country_code"],
                        city["feature_code"],
                        city["admin_region"],
                        Jsonb(city["source_record"]),
                        city["geo_run_id"],
                        city["geo_retrieved_at"],
                        city["geo_raw_path"],
                        city["geo_raw_sha256"],
                    ))

                for row in snapshot["rows"]:
                    conn.execute("""
                        INSERT INTO public.weather_values (
                            city_id, variable_id, valid_at,
                            value, unit, retrieved_at,
                            raw_path, raw_sha256, json_pointer,
                            first_seen_run_id,
                            last_seen_run_id,
                            last_changed_run_id,
                            first_seen_at,
                            last_seen_at,
                            last_changed_at
                        )
                        VALUES (
                            %s, %s, %s, %s, %s,
                            %s, %s, %s, %s,
                            2, 2, 2, %s, %s, %s
                        )
                    """, (
                        row["city_id"],
                        row["variable_id"],
                        row["valid_at"],
                        row["value"],
                        row["unit"],
                        row["retrieved_at"],
                        row["raw_path"],
                        row["raw_sha256"],
                        row["json_pointer"],
                        row["retrieved_at"],
                        row["retrieved_at"],
                        row["retrieved_at"],
                    ))

            assert conn.info.transaction_status == (
                TransactionStatus.IDLE
            )

            captured = lineage.capture_trace_snapshot(conn)

            assert captured["run_id"] == 2
            assert captured["is_test"] is False
            assert captured["snapshot_read_only"] is True
            assert captured["snapshot_isolation"] == (
                "REPEATABLE READ"
            )

            assert len(captured["rows"]) == 576
            assert len(captured["city_references"]) == 4

            print("Snapshot capture: PASS")
            print("Snapshot cells: 576/576")
            print("Geographic references: 4/4")

            for key in (
                "rows", "hourly_analytics",
                "city_summary", "daily_analytics"
            ):
                assert captured[key]
                assert all(
                    row["run_id"] == 2
                    for row in captured[key]
                )

            print("All four views share run ID: PASS")

            hour = ANCHOR + timedelta(hours=2)

            trace = lineage.trace_cell(
                CITY_IDS[0], 1, hour,
                captured, artifacts_dir=root,
            )

            assert trace["displayed_value"] == 32.0
            assert trace["run_id"] == 2

            source = trace["forecast_source"]

            assert source["hash_verified"]
            assert source["manifest_verified"]
            assert source["manifest_run_id"] == 2
            assert str(source["request"]["run_id"]) == "2"

            assert trace["geographic_lineage"][
                "geo_run_id"
            ] == 1

            print("SQL-to-manifest-to-raw run ID: PASS")
            print("Independent geographic run ID: PASS")
            print("SHA-256 and JSON pointer: PASS")

            aggregate = lineage.trace_hourly_metric(
                "moving_avg_3h",
                CITY_IDS[0], 1, hour,
                captured, artifacts_dir=root,
            )

            sql_row = next(
                row for row in captured["hourly_analytics"]
                if row["city_id"] == CITY_IDS[0]
                and row["variable_id"] == 1
                and row["valid_at"] == hour
            )

            assert aggregate["value"] == pytest.approx(
                float(sql_row["moving_avg_3h"])
            )

            assert len(aggregate["contributing_cells"]) == 3

            print("Captured aggregate lineage: PASS")

            assert conn.info.transaction_status == (
                TransactionStatus.IDLE
            )

            print("Snapshot transaction closed: PASS")

            if os.getenv("SWM_B07_EXPORT_EVIDENCE") == "1":
                import shutil
                from pathlib import Path

                evidence_dir = Path("docs/evidence")
                evidence_dir.mkdir(parents=True, exist_ok=True)

                evidence = {
                    "task": "B07",
                    "test": "T14",
                    "data_type": "synthetic",
                    "environment": "isolated PostgreSQL",
                    "production_database_used": False,
                    "snapshot": {
                        "run_id": captured["run_id"],
                        "reference_hour": captured["reference_hour"],
                        "isolation": captured["snapshot_isolation"],
                        "read_only": captured["snapshot_read_only"],
                        "cell_count": len(captured["rows"]),
                        "city_count": len(captured["city_references"]),
                    },
                    "forecast_cell_trace": trace,
                    "aggregate_trace": aggregate,
                    "sql_hourly_row": sql_row,
                    "forecast_manifest": captured["manifest"],
                    "review_status": "Review decisions: docs/evidence/RV-B07.md",
                }

                output = evidence_dir / "E-B07-trace.json"

                output.write_text(
                    json.dumps(
                        evidence,
                        indent=2,
                        ensure_ascii=False,
                        default=str,
                    ) + "\n",
                    encoding="utf-8",
                )

                sql_output = evidence_dir / "E-B07-sql.txt"

                sql_output.write_text(
                    "B07 T14 - isolated synthetic SQL evidence\n"
                    "Production database used: NO\n\n"
                    "SELECT * FROM public.v_weather_enriched\n"
                    f"WHERE city_id = {CITY_IDS[0]}\n"
                    "AND variable_id = 1\n"
                    f"AND valid_at = '{hour.isoformat()}';\n\n"
                    + json.dumps(
                        next(
                            row for row in captured["rows"]
                            if row["city_id"] == CITY_IDS[0]
                            and row["variable_id"] == 1
                            and row["valid_at"] == hour
                        ),
                        indent=2,
                        default=str,
                        ensure_ascii=False,
                    )
                    + "\n\n"
                    "SELECT * FROM public.v_hourly_analytics\n"
                    f"WHERE city_id = {CITY_IDS[0]}\n"
                    "AND variable_id = 1\n"
                    f"AND valid_at = '{hour.isoformat()}';\n\n"
                    + json.dumps(
                        sql_row,
                        indent=2,
                        default=str,
                        ensure_ascii=False,
                    )
                    + "\n",
                    encoding="utf-8",
                )

                archive_output = (
                    evidence_dir / "E-B07-synthetic-archive"
                )

                shutil.copytree(
                    root,
                    archive_output,
                    dirs_exist_ok=True,
                )

                print("E-B07 trace JSON exported")
                print("E-B07 SQL evidence exported")
                print("E-B07 synthetic archive exported")

            print("B07 end-to-end snapshot: PASS")

        finally:
            with conn.transaction():
                conn.execute(
                    "DELETE FROM public.weather_values"
                )
                conn.execute(
                    "DELETE FROM public.cities"
                )
                conn.execute(
                    "DELETE FROM public.ingestion_runs"
                )

            print("Isolated synthetic data cleaned up")
