"""Structural validation for archived Open-Meteo forecast responses."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from .archive import ArchivedResponse
from .settings import EXPECTED_VARIABLES


FORECAST_HOURS = 48
HOUR_SECONDS = 3600


class EnvelopeError(ValueError):
    """A stable, traceable forecast envelope validation error."""

    def __init__(self, code: str, field_path: str, message: str):
        self.code = code
        self.field_path = field_path
        super().__init__(f"{code} at {field_path}: {message}")


class HourlyEnvelope(BaseModel):
    model_config = ConfigDict(extra="allow")

    time: list[int]
    temperature_2m: list[Any]
    relative_humidity_2m: list[Any]
    apparent_temperature: list[Any]

    @field_validator("time", mode="before")
    @classmethod
    def validate_time_type(cls, value):
        if not isinstance(value, list):
            raise ValueError("time must be an array")

        if any(type(item) is not int for item in value):
            raise ValueError("timestamps must be integers, not booleans")

        return value

    @field_validator(
        "temperature_2m",
        "relative_humidity_2m",
        "apparent_temperature",
        mode="before",
    )
    @classmethod
    def validate_array_type(cls, value):
        if not isinstance(value, list):
            raise ValueError("hourly variable must be an array")

        return value


class ForecastEnvelope(BaseModel):
    model_config = ConfigDict(extra="allow")

    hourly: HourlyEnvelope
    hourly_units: dict[str, str]


class ValidEnvelope(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    city_id: int
    city_name: str
    anchor_utc: datetime
    timestamps_utc: tuple[datetime, ...]
    hourly: HourlyEnvelope
    returned_coordinates: dict[str, float] | None = None
    raw_path: str
    raw_sha256: str


def _fail(code: str, path: str, message: str):
    raise EnvelopeError(code, path, message)


def validate_envelope(
    response: ArchivedResponse,
    expected_city: object,
    reference_hour: datetime,
    artifacts_dir: Path,
) -> ValidEnvelope:
    """Validate the complete structure and shared UTC forecast window."""

    # Check archived response
    if response.raw_path is None:
        _fail(
            "missing_raw_response",
            "$",
            "Archived response has no raw body",
        )

    # Check reference time
    if reference_hour.tzinfo is None or reference_hour.utcoffset() is None:
        _fail(
            "invalid_reference_time",
            "reference_hour",
            "Timezone is required",
        )

    anchor = reference_hour.astimezone(timezone.utc)

    if anchor.minute or anchor.second or anchor.microsecond:
        _fail(
            "invalid_reference_time",
            "reference_hour",
            "Must be a whole UTC hour",
        )

    # Check archive path
    raw_file = (artifacts_dir / response.raw_path).resolve()

    try:
        raw_file.relative_to(artifacts_dir.resolve())
    except ValueError:
        _fail(
            "invalid_raw_path",
            "raw_path",
            "Path is outside archive directory",
        )

    # Read archived JSON
    try:
        payload = json.loads(raw_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError, RecursionError):
        _fail(
            "unreadable_json",
            "$",
            "Archived response is not readable JSON",
        )

    # Validate envelope structure
    try:
        envelope = ForecastEnvelope.model_validate(payload)
    except ValidationError as exc:
        first = exc.errors()[0]
        location = ".".join(str(part) for part in first["loc"])
        field_path = f"$.{location}" if location else "$"

        _fail(
            "invalid_envelope_structure",
            field_path,
            first["msg"],
        )

    # Identify expected city
    city_id = getattr(expected_city, "city_id", None)
    city_name = getattr(expected_city, "name", None)

    if city_id is None:
        city_id = getattr(expected_city, "id", None)

    if city_name is None:
        city_name = getattr(expected_city, "city_name", None)

    if type(city_id) is not int:
        _fail(
            "invalid_city",
            "city_id",
            "Expected city must have an integer ID",
        )

    expected_latitude = getattr(expected_city, "latitude", None)
    expected_longitude = getattr(expected_city, "longitude", None)

    if (
        type(expected_latitude) not in (int, float)
        or type(expected_longitude) not in (int, float)
        or not (-90 <= expected_latitude <= 90)
        or not (-180 <= expected_longitude <= 180)
    ):
        _fail(
            "invalid_city_coordinates",
            "expected_city",
            "Expected city must have valid coordinates",
        )

    # Validate archived request coordinates.
    # City identity is based on the coordinates that were requested,
    # not on the coordinates of the returned forecast grid cell.
    requested_latitude = response.params.get("latitude")
    requested_longitude = response.params.get("longitude")

    if (
        type(requested_latitude) not in (int, float)
        or type(requested_longitude) not in (int, float)
    ):
        _fail(
            "missing_request_coordinates",
            "$.request",
            "Archived request coordinates are missing or invalid",
        )

    if (
        requested_latitude != expected_latitude
        or requested_longitude != expected_longitude
    ):
        _fail(
            "wrong_city",
            "$.request",
            "Archived request coordinates do not match the expected city",
        )

    if not isinstance(city_name, str):
        city_name = str(city_id)

    # Preserve returned forecast grid-cell coordinates separately.
    # Do not require exact equality with the requested city coordinates.
    returned_coordinates = response.returned_coordinates

    if returned_coordinates is not None:
        if not isinstance(returned_coordinates, dict):
            _fail(
                "missing_response_coordinates",
                "$.response",
                "Archived response coordinates are missing or invalid",
            )

        returned_latitude = returned_coordinates.get("latitude")
        returned_longitude = returned_coordinates.get("longitude")

        if (
            type(returned_latitude) not in (int, float)
            or type(returned_longitude) not in (int, float)
            or not (-90 <= returned_latitude <= 90)
            or not (-180 <= returned_longitude <= 180)
        ):
            _fail(
                "missing_response_coordinates",
                "$.response",
                "Archived response coordinates are missing or invalid",
            )

        returned_coordinates = {
            "latitude": float(returned_latitude),
            "longitude": float(returned_longitude),
        }

    # Validate expected units
    expected_units = {
        field: unit for field, unit in EXPECTED_VARIABLES.values()
    }
    expected_units["time"] = "unixtime"

    for field, expected_unit in expected_units.items():
        actual_unit = envelope.hourly_units.get(field)

        if actual_unit != expected_unit:
            _fail(
                "wrong_unit",
                f"$.hourly_units.{field}",
                f"Expected {expected_unit}, received {actual_unit}",
            )

    # Validate array lengths
    arrays = {
        "time": envelope.hourly.time,
        "temperature_2m": envelope.hourly.temperature_2m,
        "relative_humidity_2m": envelope.hourly.relative_humidity_2m,
        "apparent_temperature": envelope.hourly.apparent_temperature,
    }

    for field, values in arrays.items():
        if len(values) != FORECAST_HOURS:
            _fail(
                "wrong_array_length",
                f"$.hourly.{field}",
                f"Expected 48 entries, received {len(values)}",
            )

    # Build expected UTC timestamps
    expected_timestamps = tuple(
        anchor + timedelta(hours=index)
        for index in range(FORECAST_HOURS)
    )

    # Validate Unix timestamps before datetime conversion
    expected_epoch = int(anchor.timestamp())

    for index, timestamp in enumerate(envelope.hourly.time):
        expected_timestamp = expected_epoch + (index * HOUR_SECONDS)

        if timestamp != expected_timestamp:
            _fail(
                "incorrect_forecast_window",
                f"$.hourly.time[{index}]",
                "Timestamp does not match the shared UTC forecast window",
            )

    # Return validated envelope with returned coordinates preserved
    return ValidEnvelope(
        city_id=city_id,
        city_name=city_name,
        anchor_utc=anchor,
        timestamps_utc=expected_timestamps,
        hourly=envelope.hourly,
        returned_coordinates=returned_coordinates,
        raw_path=response.raw_path,
        raw_sha256=response.raw_sha256 or "",
    )