"""Store each HTTP attempt and its original response body."""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit, urlunsplit

from .settings import Settings


PUBLIC_QUERY_FIELDS = {
    "latitude", "longitude", "hourly", "start_hour", "end_hour",
    "timezone", "timeformat", "temperature_unit",
    "name", "countryCode", "count", "language", "format",
}


@dataclass(frozen=True)
class ArchivedResponse:
    url: str
    params: dict[str, object]
    attempt: int
    response_status: int | None
    retrieved_at_utc: datetime | None
    raw_path: str | None
    raw_sha256: str | None
    metadata_path: str
    content_type: str | None
    content_encoding: str | None
    requested_coordinates: dict[str, float] | None = None
    returned_coordinates: dict[str, float] | None = None


def _coordinates(data: object) -> dict[str, float] | None:
    if not isinstance(data, Mapping):
        return None
    latitude = data.get("latitude")
    longitude = data.get("longitude")
    if type(latitude) not in (int, float) or type(longitude) not in (int, float):
        return None
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return None
    return {"latitude": latitude, "longitude": longitude}


def _returned_coordinates(body: bytes) -> dict[str, float] | None:
    try:
        payload = json.loads(body)
    except (ValueError, RecursionError):
        return None
    return _coordinates(payload)


def _path_component(value: str, label: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", value):
        raise ValueError(f"Invalid archive {label}")
    return value


def archive_attempt(
    settings: Settings,
    *,
    source: str,
    city: str,
    run_id: str | int,
    attempt: int,
    method: str,
    url: str,
    params: Mapping[str, object],
    finished_at: datetime,
    duration_ms: int,
    body: bytes | None = None,
    response_status: int | None = None,
    response_headers: Mapping[str, str] | None = None,
    error_type: str | None = None,
) -> ArchivedResponse:
    """Publish a complete attempt record without replacing a previous one."""
    if finished_at.utcoffset() is None:
        raise ValueError("The attempt time must include a timezone")
    if not 1 <= attempt <= settings.max_http_attempts:
        raise ValueError("Attempt number is outside the configured limit")
    if (body is None) != (response_status is None):
        raise ValueError("A complete response requires both a body and a status")
    if body is None and not error_type:
        raise ValueError("An attempt without a complete response requires an error type")

    finished_utc = finished_at.astimezone(timezone.utc)
    root = settings.artifacts_dir.resolve()
    relative_dir = (
        Path("raw")
        / f"source={_path_component(source, 'source')}"
        / f"city={_path_component(city, 'city')}"
        / f"date={finished_utc.date().isoformat()}"
        / f"run_id={_path_component(str(run_id), 'run ID')}"
        / f"attempt={attempt}"
    )
    target = root / relative_dir
    if not target.resolve().is_relative_to(root):
        raise ValueError("The attempt path is outside the archive directory")

    parts = urlsplit(url)
    safe_url = urlunsplit(
        (parts.scheme, parts.netloc.rsplit("@", 1)[-1], parts.path, "", "")
    )
    safe_params = {key: value for key, value in params.items() if key in PUBLIC_QUERY_FIELDS}
    requested_coordinates = _coordinates(safe_params)
    headers = {
        key.lower(): value
        for key, value in (response_headers or {}).items()
        if body is not None
    }

    raw_path = (relative_dir / "response.bin").as_posix() if body is not None else None
    raw_hash = hashlib.sha256(body).hexdigest() if body is not None else None
    retrieved_at = finished_utc if body is not None else None
    metadata_path = (relative_dir / "response-meta.json").as_posix()

    request = {
        "method": method,
        "url": safe_url,
        "params": safe_params,
        "source": source,
        "city": city,
        "run_id": run_id,
        "attempt": attempt,
        "duration_ms": duration_ms,
        "finished_at_utc": finished_utc.isoformat(),
        "is_test": settings.run_mode == "test",
    }
    metadata = {
        "response_status": response_status,
        "retrieved_at_utc": retrieved_at.isoformat() if retrieved_at else None,
        "raw_path": raw_path,
        "raw_sha256": raw_hash,
        "content_type": headers.get("content-type"),
        "content_encoding": headers.get("content-encoding"),
        "retry_after": headers.get("retry-after"),
        "body_representation": "requests_response_content" if body is not None else None,
        "error_type": error_type,
    }

    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError(f"Archive attempt already exists: {relative_dir}")

    returned_coordinates = None
    with TemporaryDirectory(prefix=".attempt-", dir=target.parent) as temporary:
        staging = Path(temporary)
        if body is not None:
            (staging / "response.bin").write_bytes(body)
            returned_coordinates = _returned_coordinates(body)
        metadata["requested_coordinates"] = requested_coordinates
        metadata["returned_coordinates"] = returned_coordinates
        for name, data in (("request.json", request), ("response-meta.json", metadata)):
            (staging / name).write_text(
                json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        staging.rename(target)

    return ArchivedResponse(
        url=safe_url,
        params=safe_params,
        attempt=attempt,
        response_status=response_status,
        retrieved_at_utc=retrieved_at,
        raw_path=raw_path,
        raw_sha256=raw_hash,
        metadata_path=metadata_path,
        content_type=headers.get("content-type"),
        content_encoding=headers.get("content-encoding"),
        requested_coordinates=requested_coordinates,
        returned_coordinates=returned_coordinates,
    )
