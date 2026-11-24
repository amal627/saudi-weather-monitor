"""B05: Strict JSON serialization and atomic artifact export."""

import json
import os
import tempfile
from pathlib import Path

from .quality import _json_safe


def serialize_manifest(manifest: dict) -> bytes:
    """Serialize a manifest as deterministic, valid UTF-8 JSON."""

    if not isinstance(manifest, dict):
        raise ValueError("Manifest must be a dictionary")

    return (
        json.dumps(
            _json_safe(manifest),
            ensure_ascii=False,
            sort_keys=True,
            indent=2,
            allow_nan=False,
        ) + "\n"
    ).encode("utf-8")


def quarantine_payload(records):
    """Preserve rejected raw values using C03 JSON markers."""

    result = []

    for record in records:
        data = record.model_dump(mode="json")
        data["raw_value"] = _json_safe(record.raw_value)
        result.append(data)

    return sorted(
        result,
        key=lambda item: (
            item["city_id"],
            item["variable_id"],
            item["valid_at_utc"],
        ),
    )


def write_artifact_atomic(target: Path, content: bytes) -> Path:
    """Create an immutable artifact or accept an identical retry."""

    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)

    fd, temporary_name = tempfile.mkstemp(
        prefix=".b05-",
        suffix=".tmp",
        dir=target.parent,
    )

    try:
        with os.fdopen(fd, "wb") as temporary:
            temporary.write(content)
            temporary.flush()
            os.fsync(temporary.fileno())

        try:
            os.link(temporary_name, target)
        except FileExistsError:
            if target.read_bytes() != content:
                raise FileExistsError(
                    "Existing artifact has different content"
                )

    finally:
        if os.path.exists(temporary_name):
            os.unlink(temporary_name)

    return target
