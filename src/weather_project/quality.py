"""Cell-level quality validation and quarantine."""

import json
import math
import os
import re
import tempfile

from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from pydantic import (
    BaseModel,
    ConfigDict,
    StrictBool,
    StrictInt,
    StrictStr,
    ValidationError,
    field_validator,
    model_validator,
)

from .settings import EXPECTED_VARIABLES, Settings


APPROVED_CITY_IDS = frozenset({104515, 105343, 108410, 110336})


class ValueCell(BaseModel):
    """Validated weather value cell."""

    model_config = ConfigDict(extra="forbid")

    city_id: StrictInt
    variable_id: StrictInt
    valid_at_utc: datetime
    value: float
    unit: StrictStr
    retrieved_at_utc: datetime
    raw_path: StrictStr
    raw_sha256: StrictStr
    json_pointer: StrictStr
    run_id: StrictStr

    @field_validator("value", mode="before")
    @classmethod
    def normalize_value(cls, value: Any) -> float:
        if type(value) not in (int, float):
            raise ValueError("value must be a real integer or float")

        try:
            return float(value)
        except OverflowError as exc:
            raise ValueError("value must fit a finite float") from exc

    @field_validator("value")
    @classmethod
    def validate_finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("value must be finite")

        return value

    @field_validator("valid_at_utc")
    @classmethod
    def validate_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("valid_at_utc must be timezone-aware")

        value = value.astimezone(timezone.utc)

        if value.minute or value.second or value.microsecond:
            raise ValueError("valid_at_utc must be an exact hour")

        return value

    @field_validator("retrieved_at_utc")
    @classmethod
    def validate_retrieval_time(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("retrieved_at_utc must be timezone-aware")
        return value.astimezone(timezone.utc)

    @model_validator(mode="after")
    def validate_cell(self):
        if self.city_id not in APPROVED_CITY_IDS:
            raise ValueError("invalid_city_id")

        variable = EXPECTED_VARIABLES.get(self.variable_id)
        if variable is None:
            raise ValueError("invalid_variable_id")
        _, expected_unit = variable
        if self.unit != expected_unit:
            raise ValueError("wrong_unit")

        if self.variable_id == 2 and not 0 <= self.value <= 100:
            raise ValueError("humidity_out_of_range")

        return self


class ValueCellInput(BaseModel):
    """Raw cell input with provenance."""

    model_config = ConfigDict(extra="forbid")

    run_id: StrictStr
    is_test: StrictBool
    city_id: StrictInt
    variable_id: StrictInt
    valid_at_utc: datetime
    raw_value: Any
    unit: StrictStr
    retrieved_at_utc: datetime
    raw_path: StrictStr
    raw_sha256: StrictStr
    json_pointer: StrictStr


def flatten_cells(
    envelope: Any,
    *,
    run_id: str,
    is_test: bool,
    retrieved_at_utc: datetime,
) -> list[ValueCellInput]:
    """Flatten a validated envelope using its archived response retrieval time."""

    if not isinstance(run_id, str) or not run_id:
        raise ValueError("run_id must be a non-empty string")

    if type(is_test) is not bool:
        raise ValueError("is_test must be a boolean")

    if not envelope.raw_path or not envelope.raw_sha256:
        raise ValueError("Raw response provenance is missing")

    cells = []

    for variable_id, (field_name, unit) in EXPECTED_VARIABLES.items():
        values = getattr(envelope.hourly, field_name)

        if len(values) != len(envelope.timestamps_utc):
            raise ValueError(
                f"Timestamp and {field_name} lengths do not match"
            )

        for index, raw_value in enumerate(values):
            cells.append(
                ValueCellInput(
                    run_id=run_id,
                    is_test=is_test,
                    city_id=envelope.city_id,
                    variable_id=variable_id,
                    valid_at_utc=envelope.timestamps_utc[index],
                    raw_value=raw_value,
                    unit=unit,
                    retrieved_at_utc=retrieved_at_utc,
                    raw_path=envelope.raw_path,
                    raw_sha256=envelope.raw_sha256,
                    json_pointer=f"/hourly/{field_name}/{index}",
                )
            )

    return cells


class QuarantineRecord(BaseModel):
    """Rejected value and its original provenance."""

    model_config = ConfigDict(extra="forbid")

    run_id: StrictStr
    is_test: StrictBool
    city_id: StrictInt
    variable_id: StrictInt
    valid_at_utc: datetime
    raw_value: Any
    error_code: StrictStr
    error_message: StrictStr
    raw_path: StrictStr
    raw_sha256: StrictStr
    json_pointer: StrictStr


def _error_code(message: str) -> str:
    if "humidity_out_of_range" in message:
        return "humidity_out_of_range"

    if "finite" in message:
        return "non_finite_value"

    if "real integer or float" in message:
        return "invalid_numeric_type"

    if "invalid_city_id" in message:
        return "invalid_city_id"

    if "invalid_variable_id" in message:
        return "invalid_variable_id"

    if "wrong_unit" in message:
        return "wrong_unit"

    if "valid_at_utc" in message or "retrieved_at_utc" in message:
        return "invalid_timestamp"

    return "invalid_value"


def validate_cells(
    cells: Iterable[ValueCellInput],
) -> dict[str, Any]:
    """Separate accepted cells from rejected cells."""

    accepted = []
    quarantine = []
    counts = Counter()

    for item in cells:
        try:
            cell = ValueCell(
                city_id=item.city_id,
                variable_id=item.variable_id,
                valid_at_utc=item.valid_at_utc,
                value=item.raw_value,
                unit=item.unit,
                retrieved_at_utc=item.retrieved_at_utc,
                raw_path=item.raw_path,
                raw_sha256=item.raw_sha256,
                json_pointer=item.json_pointer,
                run_id=item.run_id,
            )

            accepted.append(cell)
            counts["accepted"] += 1

        except ValidationError as exc:
            message = str(exc)

            record = QuarantineRecord(
                run_id=item.run_id,
                is_test=item.is_test,
                city_id=item.city_id,
                variable_id=item.variable_id,
                valid_at_utc=item.valid_at_utc,
                raw_value=item.raw_value,
                error_code=_error_code(exc.errors()[0]["msg"]),
                error_message=message,
                raw_path=item.raw_path,
                raw_sha256=item.raw_sha256,
                json_pointer=item.json_pointer,
            )

            quarantine.append(record)
            counts["quarantined"] += 1

    return {
        "accepted": accepted,
        "quarantine": quarantine,
        "counts": dict(counts),
    }


def _json_safe(value: Any) -> Any:
    """Convert non-standard floating values to explicit JSON markers."""

    if isinstance(value, float) and not math.isfinite(value):
        if math.isnan(value):
            return {"__float__": "NaN"}

        if value > 0:
            return {"__float__": "Infinity"}

        return {"__float__": "-Infinity"}

    if isinstance(value, dict):
        return {
            str(key): _json_safe(item)
            for key, item in value.items()
        }

    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]

    return value


def write_jsonl_atomic(
    records: Iterable[QuarantineRecord],
    settings: Settings,
    *,
    run_id: str,
    is_test: bool,
) -> Path:
    """Write quarantine records atomically without overwriting."""

    if settings.run_mode not in {"test", "production"}:
        raise ValueError("Invalid run mode")

    if is_test != (settings.run_mode == "test"):
        raise ValueError("Test/production mode mismatch")

    if not re.fullmatch(r"[A-Za-z0-9_-]+", run_id):
        raise ValueError("Invalid run_id")

    root = settings.artifacts_dir.resolve()

    if is_test and root.name != "test":
        raise ValueError(
            "Test artifacts must be stored under artifacts/test"
        )

    if not is_test and root.name == "test":
        raise ValueError(
            "Production cannot write into test artifacts"
        )

    records = list(records)

    for record in records:
        if record.run_id != run_id:
            raise ValueError("Record run_id mismatch")

        if record.is_test is not is_test:
            raise ValueError("Record test flag mismatch")

    if records:
        date_partition = records[0].valid_at_utc.date().isoformat()
    else:
        date_partition = datetime.now(timezone.utc).date().isoformat()

    target_dir = (
        root
        / "quarantine"
        / f"date={date_partition}"
        / f"run_id={run_id}"
    ).resolve()

    if not target_dir.is_relative_to(root):
        raise ValueError("Quarantine path escapes artifacts directory")

    target_dir.mkdir(parents=True, exist_ok=True)

    target = target_dir / "rejected.jsonl"

    lines = []

    for record in records:
        data = record.model_dump(mode="json")
        data["raw_value"] = _json_safe(record.raw_value)

        lines.append(
            json.dumps(
                data,
                ensure_ascii=False,
                allow_nan=False,
            )
        )

    content = (
        "\n".join(lines) + ("\n" if lines else "")
    ).encode("utf-8")

    fd, temporary_name = tempfile.mkstemp(
        prefix=".quarantine-",
        suffix=".tmp",
        dir=target_dir,
    )

    try:
        with os.fdopen(fd, "wb") as temporary_file:
            temporary_file.write(content)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())

        os.link(temporary_name, target)

    except FileExistsError:
        raise FileExistsError(
            f"Quarantine file already exists: {target}"
        )

    finally:
        if os.path.exists(temporary_name):
            os.unlink(temporary_name)

    return target


def export_json_schemas(directory: Path) -> list[Path]:
    """Export quality-related JSON schemas."""

    directory.mkdir(parents=True, exist_ok=True)

    models = {
        "value-cell.schema.json": ValueCell,
        "value-cell-input.schema.json": ValueCellInput,
        "quarantine-record.schema.json": QuarantineRecord,
    }

    exported = []

    for filename, model in models.items():
        path = directory / filename

        path.write_text(
            json.dumps(
                model.model_json_schema(),
                ensure_ascii=False,
                indent=2,
            ) + "\n",
            encoding="utf-8",
        )

        exported.append(path)

    return exported