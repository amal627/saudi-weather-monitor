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

    if response.raw_path is None:
        _fail("missing_raw_response", "$", "Archived response has no raw body")

    if reference_hour.tzinfo is None or reference_hour.utcoffset() is None:
        _fail("invalid_reference_time", "reference_hour", "Timezone is required")

    anchor = reference_hour.astimezone(timezone.utc)

    if anchor.minute or anchor.second or anchor.microsecond:
        _fail("invalid_reference_time", "reference_hour", "Must be a whole UTC hour")

    raw_file = (artifacts_dir / response.raw_path).resolve()

    try:
        raw_file.relative_to(artifacts_dir.resolve())
    except ValueError:
        _fail("invalid_raw_path", "raw_path", "Path is outside archive directory")

    try:
        payload = json.loads(raw_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError, RecursionError):
        _fail("unreadable_json", "$", "Archived response is not readable JSON")

    try:
        envelope = ForecastEnvelope.model_validate(payload)
    except ValidationError as exc:
        first = exc.errors()[0]
        location = ".".join(str(part) for part in first["loc"])
        field_path = f"$.{location}" if location else "$"
        _fail("invalid_envelope_structure", field_path, first["msg"])

    expected_units = {
        field: unit for field, unit in EXPECTED_VARIABLES.values()
    }

    for field, expected_unit in expected_units.items():
        actual_unit = envelope.hourly_units.get(field)
        if actual_unit != expected_unit:
            _fail(
                "wrong_unit",
                f"$.hourly_units.{field}",
                f"Expected {expected_unit}, received {actual_unit}",
            )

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

    expected_timestamps = tuple(
        anchor + timedelta(hours=index)
        for index in range(FORECAST_HOURS)
    )

    actual_timestamps = tuple(
        datetime.fromtimestamp(timestamp, timezone.utc)
        for timestamp in envelope.hourly.time
    )

    for index, (actual, expected) in enumerate(
        zip(actual_timestamps, expected_timestamps)
    ):
        if actual != expected:
            _fail(
                "incorrect_forecast_window",
                f"$.hourly.time[{index}]",
                "Timestamp does not match the shared UTC forecast window",
            )

    city_id = getattr(expected_city, "city_id", None)
    city_name = getattr(expected_city, "name", None)

    if city_id is None:
        city_id = getattr(expected_city, "id", None)

    if city_name is None:
        city_name = getattr(expected_city, "city_name", None)

    if type(city_id) is not int:
        _fail("invalid_city", "city_id", "Expected city must have an integer ID")

    if not isinstance(city_name, str):
        city_name = str(city_id)

    return ValidEnvelope(
        city_id=city_id,
        city_name=city_name,
        anchor_utc=anchor,
        timestamps_utc=actual_timestamps,
        hourly=envelope.hourly,
        raw_path=response.raw_path,
        raw_sha256=response.raw_sha256 or "",
    )