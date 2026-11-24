"""B03 acceptance tests for normalization and geographic joins."""

import hashlib
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from weather_project.archive import ArchivedResponse
from weather_project.geocoding import CityReference
from weather_project.settings import EXPECTED_VARIABLES
from weather_project.transforms import (
    EXPECTED_CELLS,
    transform_batch,
    join_city_references,
)


ROOT = Path(__file__).resolve().parents[1]

ANCHOR = datetime(
    2026, 11, 24, 0, 0, tzinfo=timezone.utc
)

RETRIEVED = ANCHOR + timedelta(minutes=5)


@pytest.fixture
def batch(tmp_path):
    archive = tmp_path / "test"
    archive.mkdir()

    evidence = json.loads(
        (ROOT / "docs/evidence/a03-bootstrap.json")
        .read_text(encoding="utf-8")
    )

    cities = {}
    responses = {}

    for row in evidence["city_rows"]:
        city_id = row["city_id"]

        city = CityReference(
            city_id=city_id,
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

        cities[city_id] = city

        payload = {
            "latitude": city.latitude + 0.01,
            "longitude": city.longitude + 0.01,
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
                    int(
                        (ANCHOR + timedelta(hours=i))
                        .timestamp()
                    )
                    for i in range(48)
                ],
                "temperature_2m": [
                    25.123456789 + i / 10
                    for i in range(48)
                ],
                "relative_humidity_2m": [60] * 48,
                "apparent_temperature": [27.5] * 48,
            },
        }

        raw_path = f"raw/{city_id}/response.json"
        raw_file = archive / raw_path
        raw_file.parent.mkdir(parents=True)

        body = json.dumps(
            payload, ensure_ascii=False
        ).encode("utf-8")

        raw_file.write_bytes(body)

        responses[city_id] = ArchivedResponse(
            url="https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": city.latitude,
                "longitude": city.longitude,
            },
            attempt=1,
            response_status=200,
            retrieved_at_utc=RETRIEVED,
            raw_path=raw_path,
            raw_sha256=hashlib.sha256(body).hexdigest(),
            metadata_path=f"raw/{city_id}/response-meta.json",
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

    return archive, cities, responses


def run_transform(batch, **overrides):
    archive, cities, responses = batch

    arguments = {
        "responses": responses,
        "city_references": cities,
        "reference_hour": ANCHOR,
        "run_id": "b03-test-001",
        "is_test": True,
        "artifacts_dir": archive,
    }

    arguments.update(overrides)

    return transform_batch(**arguments)


def change_payload(batch, city_id, change):
    archive, cities, responses = batch

    response = responses[city_id]
    raw_file = archive / response.raw_path

    payload = json.loads(raw_file.read_bytes())
    change(payload)

    body = json.dumps(
        payload, ensure_ascii=False
    ).encode("utf-8")

    raw_file.write_bytes(body)

    responses[city_id] = replace(
        response,
        raw_sha256=hashlib.sha256(body).hexdigest(),
    )


def test_complete_batch_has_576_cells(batch):
    result = run_transform(batch)

    assert EXPECTED_CELLS == 576
    assert result.expected_cells == 576
    assert result.accepted_cells == 576
    assert result.rejected_cells == 0

    keys = {
        (c.city_id, c.variable_id, c.valid_at_utc)
        for c in result.accepted
    }

    assert len(keys) == 576

    city_hours = {
        (c.city_id, c.valid_at_utc)
        for c in result.accepted
    }

    assert len(city_hours) == 192

    for city in result.manifest["cities"]:
        assert city["accepted_cells"] == 144
        assert city["rejected_cells"] == 0


def test_every_cell_matches_raw_source(batch):
    archive, cities, responses = batch
    result = run_transform(batch)

    for cell in result.accepted:
        assert cell.city_id in cities
        assert cell.variable_id in EXPECTED_VARIABLES

        field, unit = EXPECTED_VARIABLES[cell.variable_id]

        assert cell.unit == unit
        assert cell.valid_at_utc.utcoffset() == timedelta(0)
        assert cell.retrieved_at_utc == RETRIEVED
        assert cell.run_id == "b03-test-001"

        index = int(
            (cell.valid_at_utc - ANCHOR)
            .total_seconds() / 3600
        )

        assert 0 <= index < 48

        assert cell.json_pointer == (
            f"/hourly/{field}/{index}"
        )

        raw_file = archive / cell.raw_path
        body = raw_file.read_bytes()

        assert hashlib.sha256(body).hexdigest() == (
            cell.raw_sha256
        )

        payload = json.loads(body)

        assert cell.value == payload["hourly"][field][index]

        assert int(cell.valid_at_utc.timestamp()) == (
            payload["hourly"]["time"][index]
        )


def test_precision_and_integer_humidity(batch):
    result = run_transform(batch)

    temperature = next(
        c for c in result.accepted
        if c.variable_id == 1
        and c.valid_at_utc == ANCHOR
    )

    humidity = next(
        c for c in result.accepted
        if c.variable_id == 2
    )

    assert temperature.value == 25.123456789
    assert humidity.value == 60.0


def test_geographic_join_and_grid_separation(batch):
    archive, cities, responses = batch

    result = run_transform(batch)
    rows = join_city_references(result)

    assert len(rows) == 576

    for row in rows:
        city = cities[row["city_id"]]

        assert row["city_name"] == city.name
        assert row["latitude"] == city.latitude
        assert row["longitude"] == city.longitude
        assert row["timezone"] == city.timezone
        assert row["country_code"] == "SA"
        assert row["admin_region"] == city.admin_region

    for entry in result.manifest["cities"]:
        city = cities[entry["city_id"]]

        assert entry["requested_coordinates"] == {
            "latitude": city.latitude,
            "longitude": city.longitude,
        }

        assert entry["returned_coordinates"] != (
            entry["requested_coordinates"]
        )


def test_invalid_humidity_is_quarantined(batch):
    change_payload(
        batch,
        104515,
        lambda p: p["hourly"]["relative_humidity_2m"]
        .__setitem__(7, 150),
    )

    result = run_transform(batch)

    assert result.accepted_cells == 575
    assert result.rejected_cells == 1

    rejected = result.quarantine[0]

    assert rejected.city_id == 104515
    assert rejected.variable_id == 2
    assert rejected.raw_value == 150
    assert rejected.error_code == "humidity_out_of_range"

    assert rejected.json_pointer == (
        "/hourly/relative_humidity_2m/7"
    )

    assert not any(
        c.city_id == rejected.city_id
        and c.variable_id == rejected.variable_id
        and c.valid_at_utc == rejected.valid_at_utc
        for c in result.accepted
    )


def test_missing_city_fails_batch(batch):
    batch[2].pop(104515)

    with pytest.raises(ValueError):
        run_transform(batch)


def test_missing_city_reference_fails_batch(batch):
    batch[1].pop(104515)

    with pytest.raises(ValueError):
        run_transform(batch)


def test_mismatched_city_reference_fails_batch(batch):
    batch[1][104515] = batch[1][105343]

    with pytest.raises(ValueError):
        run_transform(batch)


@pytest.mark.parametrize(
    "fault",
    ["short_array", "missing_array", "wrong_unit", "time_gap"],
)
def test_structural_fault_fails_batch(batch, fault):
    def inject(payload):
        if fault == "short_array":
            payload["hourly"]["temperature_2m"].pop()

        elif fault == "missing_array":
            del payload["hourly"]["temperature_2m"]

        elif fault == "wrong_unit":
            payload["hourly_units"]["temperature_2m"] = "F"

        elif fault == "time_gap":
            payload["hourly"]["time"][10] += 3600

    change_payload(batch, 104515, inject)

    with pytest.raises(ValueError):
        run_transform(batch)


def test_raw_hash_mismatch_fails_batch(batch):
    archive, cities, responses = batch

    response = responses[104515]

    with (archive / response.raw_path).open("ab") as file:
        file.write(b" ")

    with pytest.raises(ValueError, match="SHA-256"):
        run_transform(batch)


def test_test_archive_cannot_be_used_as_production(batch):
    with pytest.raises(ValueError, match="archive mismatch"):
        run_transform(batch, is_test=False)


def test_naive_reference_hour_is_rejected(batch):
    with pytest.raises(ValueError, match="timezone-aware"):
        run_transform(
            batch,
            reference_hour=ANCHOR.replace(tzinfo=None),
        )


def test_non_hour_reference_is_rejected(batch):
    with pytest.raises(ValueError, match="exact UTC hour"):
        run_transform(
            batch,
            reference_hour=ANCHOR + timedelta(minutes=1),
        )
