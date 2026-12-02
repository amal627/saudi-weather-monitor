"""B03: Normalize archived forecasts and join verified city references."""

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Mapping

from .archive import ArchivedResponse
from .geocoding import CityReference
from .quality import (
    APPROVED_CITY_IDS,
    ValueCell,
    QuarantineRecord,
    flatten_cells,
    validate_cells,
)
from .schemas import EnvelopeError, FORECAST_HOURS, validate_envelope
from .settings import EXPECTED_VARIABLES
from .pandera_contract import validate_normalized_cells


EXPECTED_CELLS = (
    len(APPROVED_CITY_IDS)
    * FORECAST_HOURS
    * len(EXPECTED_VARIABLES)
)


@dataclass
class TransformResult:
    """Normalized cycle ready for the publication layer."""

    run_id: str
    is_test: bool
    reference_hour: datetime
    accepted: list[ValueCell]
    quarantine: list[QuarantineRecord]
    city_references: dict[int, CityReference]
    manifest: dict

    @property
    def expected_cells(self) -> int:
        return EXPECTED_CELLS

    @property
    def accepted_cells(self) -> int:
        return len(self.accepted)

    @property
    def rejected_cells(self) -> int:
        return len(self.quarantine)


def verify_raw_response(
    response: ArchivedResponse,
    artifacts_dir: Path,
) -> None:
    """Verify the archived body before transformation."""

    if response.response_status != 200:
        raise ValueError("Forecast response was not successful")

    if not response.raw_path or not response.raw_sha256:
        raise ValueError("Missing raw response provenance")

    retrieved = response.retrieved_at_utc

    if retrieved is None or retrieved.utcoffset() is None:
        raise ValueError("Missing timezone-aware retrieval time")

    root = artifacts_dir.resolve()
    relative_path = Path(response.raw_path)

    if relative_path.is_absolute():
        raise ValueError("Raw response path must be relative")

    raw_file = (root / relative_path).resolve()

    if not raw_file.is_relative_to(root):
        raise ValueError("Raw response path escapes archive")

    actual_hash = hashlib.sha256(
        raw_file.read_bytes()
    ).hexdigest()

    if actual_hash != response.raw_sha256:
        raise ValueError("Raw response SHA-256 mismatch")


def transform_batch(
    responses: Mapping[int, ArchivedResponse],
    city_references: Mapping[int, CityReference],
    *,
    reference_hour: datetime,
    run_id: str,
    is_test: bool,
    artifacts_dir: Path,
) -> TransformResult:
    """Transform one complete four-city forecast cycle."""

    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError("Invalid run ID")

    if type(is_test) is not bool:
        raise ValueError("Invalid test flag")

    if is_test != (artifacts_dir.resolve().name == "test"):
        raise ValueError("Test/production archive mismatch")

    if set(responses) != APPROVED_CITY_IDS:
        raise ValueError("Expected exactly four approved city responses")

    if set(city_references) != APPROVED_CITY_IDS:
        raise ValueError("Expected exactly four verified city references")

    if reference_hour.utcoffset() is None:
        raise ValueError("Reference hour must be timezone-aware")

    anchor = reference_hour.astimezone(timezone.utc)

    if anchor.minute or anchor.second or anchor.microsecond:
        raise ValueError("Reference time must be an exact UTC hour")

    inputs = []
    manifest_cities = []

    for city_id in sorted(APPROVED_CITY_IDS):
        city = city_references[city_id]
        response = responses[city_id]

        if city.city_id != city_id:
            raise ValueError("City reference ID mismatch")

        if (
            city.country_code != "SA"
            or not city.feature_code.startswith("PPL")
            or city.source_record.get("id") != city_id
        ):
            raise ValueError("Invalid geographic reference")

        verify_raw_response(response, artifacts_dir)

        try:
            envelope = validate_envelope(
                response,
                city,
                anchor,
                artifacts_dir,
            )
        except EnvelopeError as exc:
            exc.city_id = city_id
            exc.raw_path = response.raw_path
            exc.raw_sha256 = response.raw_sha256
            exc.metadata_path = response.metadata_path
            raise

        city_cells = flatten_cells(
            envelope,
            run_id=run_id,
            is_test=is_test,
            retrieved_at_utc=response.retrieved_at_utc,
        )

        inputs.extend(city_cells)

        manifest_cities.append({
            "city_id": city_id,
            "city_name": city.name,
            "requested_coordinates": {
                "latitude": city.latitude,
                "longitude": city.longitude,
            },
            "returned_coordinates": envelope.returned_coordinates,
            "raw_path": response.raw_path,
            "raw_sha256": response.raw_sha256,
            "metadata_path": response.metadata_path,
            "retrieved_at_utc": (
                response.retrieved_at_utc
                .astimezone(timezone.utc)
                .isoformat()
            ),
            "expected_cells": len(city_cells),
        })

    expected_keys = {
        (city_id, variable_id, anchor + timedelta(hours=hour))
        for city_id in APPROVED_CITY_IDS
        for variable_id in EXPECTED_VARIABLES
        for hour in range(FORECAST_HOURS)
    }

    actual_keys = {
        (cell.city_id, cell.variable_id, cell.valid_at_utc)
        for cell in inputs
    }

    if len(inputs) != EXPECTED_CELLS or actual_keys != expected_keys:
        raise ValueError("Incomplete or duplicate forecast cell keys")

    result = validate_cells(inputs)

    accepted = result["accepted"]
    quarantine = result["quarantine"]

    validate_normalized_cells(
        accepted, run_id=run_id, reference_hour=anchor,
    )

    if len(accepted) + len(quarantine) != EXPECTED_CELLS:
        raise ValueError("Cell accounting mismatch")

    for entry in manifest_cities:
        city_id = entry["city_id"]

        entry["accepted_cells"] = sum(
            cell.city_id == city_id for cell in accepted
        )

        entry["rejected_cells"] = sum(
            cell.city_id == city_id for cell in quarantine
        )

    manifest = {
        "run_id": run_id,
        "kind": "forecast",
        "is_test": is_test,
        "reference_hour": anchor.isoformat(),
        "expected_cells": EXPECTED_CELLS,
        "accepted_cells": len(accepted),
        "rejected_cells": len(quarantine),
        "cities": manifest_cities,
    }

    return TransformResult(
        run_id=run_id,
        is_test=is_test,
        reference_hour=anchor,
        accepted=accepted,
        quarantine=quarantine,
        city_references=dict(city_references),
        manifest=manifest,
    )


def join_city_references(
    result: TransformResult,
) -> list[dict]:
    """Enrich accepted cells using the verified city ID."""

    rows = []

    for cell in result.accepted:
        city = result.city_references[cell.city_id]

        rows.append({
            **cell.model_dump(),
            "city_name": city.name,
            "latitude": city.latitude,
            "longitude": city.longitude,
            "timezone": city.timezone,
            "country_code": city.country_code,
            "admin_region": city.admin_region,
        })

    return rows
