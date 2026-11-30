"""B07: Verified source and analytical lineage."""

import hashlib
import json
import re
from pathlib import Path


class TraceError(ValueError):
    """Source lineage could not be verified."""


def safe_archive_path(artifacts_dir, relative_path):
    """Resolve a relative archive path without escaping its root."""

    root = Path(artifacts_dir).resolve()

    if not isinstance(relative_path, (str, Path)):
        raise TraceError("Invalid archive path")

    relative = Path(relative_path)

    if (
        relative.is_absolute()
        or ".." in relative.parts
        or not relative.parts
        or chr(92) in str(relative)
        or re.match(r"^[A-Za-z]:", str(relative))
    ):
        raise TraceError("Unsafe archive path")

    target = (root / relative).resolve()

    if not target.is_relative_to(root):
        raise TraceError("Archive path escapes artifacts root")

    if root.name != "test":
        if target.relative_to(root).parts[:1] == ("test",):
            raise TraceError("Production cannot read test artifacts")

    if not target.is_file():
        raise TraceError("Archive file is missing")

    return target


def read_archive_bytes(artifacts_dir, relative_path):
    """Read a file only after checking its archive path."""

    path = safe_archive_path(artifacts_dir, relative_path)

    try:
        return path.read_bytes()
    except OSError as exc:
        raise TraceError("Cannot read archive file") from exc


def decode_json(body):
    """Decode archived JSON."""

    try:
        return json.loads(body)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise TraceError("Invalid archived JSON") from exc


def resolve_json_pointer(payload, pointer):
    """Resolve an RFC 6901 JSON pointer."""

    if not isinstance(pointer, str):
        raise TraceError("Invalid JSON pointer")

    if pointer == "":
        return payload

    if not pointer.startswith("/"):
        raise TraceError("Invalid JSON pointer")

    current = payload

    for token in pointer.split("/")[1:]:
        if re.search(r"~(?![01])", token):
            raise TraceError("Invalid JSON pointer escape")

        token = token.replace("~1", "/").replace("~0", "~")

        try:
            if isinstance(current, list):
                if not re.fullmatch(r"0|[1-9][0-9]*", token):
                    raise TraceError("Invalid array index")

                current = current[int(token)]

            elif isinstance(current, dict):
                current = current[token]

            else:
                raise TraceError("Pointer cannot traverse scalar")

        except (KeyError, IndexError) as exc:
            raise TraceError("JSON pointer not found") from exc

    return current


def verify_archived_source(
    artifacts_dir,
    raw_path,
    raw_sha256,
    json_pointer,
    *,
    include_payload=False,
):
    """Verify original bytes, metadata, request and pointer."""

    if not isinstance(raw_sha256, str) or not re.fullmatch(
        r"[0-9a-f]{64}", raw_sha256
    ):
        raise TraceError("Invalid expected SHA-256")

    relative = Path(raw_path)

    if relative.name != "response.bin":
        raise TraceError("Unexpected raw response filename")

    body = read_archive_bytes(artifacts_dir, relative)
    actual_hash = hashlib.sha256(body).hexdigest()

    if actual_hash != raw_sha256:
        raise TraceError("Raw SHA-256 mismatch")

    payload = decode_json(body)

    request_path = relative.parent / "request.json"
    metadata_path = relative.parent / "response-meta.json"

    request = decode_json(
        read_archive_bytes(artifacts_dir, request_path)
    )

    metadata = decode_json(
        read_archive_bytes(artifacts_dir, metadata_path)
    )

    if not isinstance(request, dict):
        raise TraceError("Invalid request record")

    if not isinstance(metadata, dict):
        raise TraceError("Invalid response metadata")

    if metadata.get("raw_path") != relative.as_posix():
        raise TraceError("Metadata raw path mismatch")

    if metadata.get("raw_sha256") != actual_hash:
        raise TraceError("Metadata SHA-256 mismatch")

    if metadata.get("response_status") != 200:
        raise TraceError("Source response was not successful")

    expected_test = Path(artifacts_dir).resolve().name == "test"

    if request.get("is_test") is not expected_test:
        raise TraceError("Archive mode mismatch")

    if not isinstance(request.get("url"), str):
        raise TraceError("Missing original request URL")

    if not isinstance(request.get("params"), dict):
        raise TraceError("Missing original request parameters")

    return {
        "raw_path": relative.as_posix(),
        "raw_sha256": raw_sha256,
        "computed_sha256": actual_hash,
        "hash_verified": True,
        "json_pointer": json_pointer,
        "raw_value": resolve_json_pointer(payload, json_pointer),
        **({"verified_payload": payload} if include_payload else {}),
        "request_path": request_path.as_posix(),
        "metadata_path": metadata_path.as_posix(),
        "request": request,
        "response_metadata": metadata,
    }


from datetime import datetime, timedelta, timezone
from typing import Mapping

from .quality import APPROVED_CITY_IDS
from .settings import EXPECTED_VARIABLES


FORECAST_URL = "https://api.open-meteo.com/v1/forecast"


def utc_hour(value):
    """Normalize an exact timezone-aware forecast hour."""

    if not isinstance(value, datetime):
        raise TraceError("Forecast hour must be a datetime")

    if value.utcoffset() is None:
        raise TraceError("Forecast hour must be timezone-aware")

    value = value.astimezone(timezone.utc)

    if value.minute or value.second or value.microsecond:
        raise TraceError("Forecast time must be an exact hour")

    return value


def trace_cell(
    city_id,
    variable_id,
    forecast_hour,
    selected_snapshot,
    *,
    artifacts_dir,
):
    """Trace a displayed cell from the already selected snapshot.

    The snapshot adapter must supply run_id, reference_hour,
    and rows captured in the same database read transaction.
    Never query the latest run again during tracing.
    """

    if city_id not in APPROVED_CITY_IDS:
        raise TraceError("Unapproved city ID")

    if variable_id not in EXPECTED_VARIABLES:
        raise TraceError("Unapproved variable ID")

    hour = utc_hour(forecast_hour)

    if not isinstance(selected_snapshot, Mapping):
        raise TraceError("Invalid snapshot")

    run_id = selected_snapshot["run_id"]
    reference = utc_hour(selected_snapshot["reference_hour"])

    elapsed = (hour - reference).total_seconds()

    if not 0 <= elapsed < 48 * 3600:
        raise TraceError("Forecast hour outside snapshot window")

    matches = [
        row for row in selected_snapshot["rows"]
        if row["city_id"] == city_id
        and row["variable_id"] == variable_id
        and utc_hour(row["valid_at"]) == hour
    ]

    if len(matches) != 1:
        raise TraceError("Expected exactly one displayed cell")

    row = matches[0]

    if (
        row["run_id"] != run_id
        or row["last_seen_run_id"] != run_id
    ):
        raise TraceError("Cell does not belong to selected run")

    source_key, expected_unit = EXPECTED_VARIABLES[variable_id]

    if row["unit"] != expected_unit:
        raise TraceError("Displayed unit mismatch")

    pointer = row["json_pointer"]

    match = re.fullmatch(
        r"/hourly/" + re.escape(source_key) + r"/(0|[1-9][0-9]*)",
        pointer,
    )

    if match is None:
        raise TraceError("Forecast field pointer mismatch")

    index = int(match.group(1))

    source = verify_archived_source(
        artifacts_dir,
        row["raw_path"],
        row["raw_sha256"],
        pointer,
        include_payload=True,
    )

    request = source["request"]

    if (
        request.get("method") != "GET"
        or request.get("source") != "forecast"
        or request.get("url") != FORECAST_URL
        or str(request.get("city")) != str(city_id)
        or str(request.get("run_id")) != str(run_id)
    ):
        raise TraceError("Original forecast request mismatch")

    params = request["params"]

    if params.get("timezone") != "GMT":
        raise TraceError("Forecast request timezone mismatch")

    if params.get("timeformat") != "unixtime":
        raise TraceError("Forecast request time format mismatch")

    if params.get("temperature_unit") != "celsius":
        raise TraceError("Forecast request temperature unit mismatch")

    requested_fields = params.get("hourly", [])

    if isinstance(requested_fields, str):
        requested_fields = requested_fields.split(",")

    if source_key not in requested_fields:
        raise TraceError("Variable missing from original request")

    payload = source.pop("verified_payload")

    verify_forecast_context(
        source, payload, row, selected_snapshot,
        reference, city_id, index, elapsed
    )

    raw_time = resolve_json_pointer(
        payload, f"/hourly/time/{index}"
    )

    if type(raw_time) is not int:
        raise TraceError("Invalid raw Unix timestamp")

    if raw_time != int(hour.timestamp()):
        raise TraceError("Raw forecast timestamp mismatch")

    raw_unit = resolve_json_pointer(
        payload, f"/hourly_units/{source_key}"
    )

    if raw_unit != expected_unit:
        raise TraceError("Raw forecast unit mismatch")

    raw_value = source["raw_value"]

    if type(raw_value) not in (int, float):
        raise TraceError("Invalid raw numeric value")

    from math import isfinite

    if not isfinite(float(raw_value)):
        raise TraceError("Non-finite raw value")

    if float(raw_value) != float(row["value"]):
        raise TraceError("Raw and displayed values differ")

    if variable_id == 2 and not 0 <= float(raw_value) <= 100:
        raise TraceError("Humidity outside valid range")

    return {
        "trace_type": "forecast_cell",
        "business_key": {
            "city_id": city_id,
            "variable_id": variable_id,
            "valid_at": hour.isoformat(),
        },
        "run_id": run_id,
        "reference_hour": reference.isoformat(),
        "displayed_value": float(row["value"]),
        "unit": expected_unit,
        "source_field": source_key,
        "timestamp_pointer": f"/hourly/time/{index}",
        "unit_pointer": f"/hourly_units/{source_key}",
        "transformation": {
            "python": "quality.flatten_cells and ValueCell",
            "numeric_conversion": "float",
            "time_conversion": "Unix timestamp to UTC",
            "sql_file": "sql/003_views.sql",
            "view": "v_weather_enriched",
            "sql_filter": "last_seen_run_id = selected run_id",
        },
        "forecast_source": source,
        "geographic_lineage": trace_geography(
            city_id,
            selected_snapshot,
            artifacts_dir=artifacts_dir,
        ),
    }


def parse_archive_time(value):
    """Parse a timezone-aware archive timestamp."""

    try:
        if isinstance(value, str):
            value = datetime.fromisoformat(value)

        if not isinstance(value, datetime):
            raise ValueError("Invalid timestamp")

        if value.utcoffset() is None:
            raise ValueError("Timezone required")

        return value.astimezone(timezone.utc)

    except (ValueError, TypeError) as exc:
        raise TraceError("Invalid archive timestamp") from exc


def verified_coordinates(data):
    """Validate a geographic coordinate pair."""

    if not isinstance(data, Mapping):
        raise TraceError("Missing coordinates")

    lat = data.get("latitude")
    lon = data.get("longitude")

    if (
        type(lat) not in (int, float)
        or type(lon) not in (int, float)
        or not -90 <= lat <= 90
        or not -180 <= lon <= 180
    ):
        raise TraceError("Invalid coordinates")

    return {
        "latitude": float(lat),
        "longitude": float(lon),
    }


def verify_forecast_context(
    source, payload, row, snapshot,
    reference, city_id, index, elapsed,
):
    """Verify the request window, acquisition and city identity."""

    request = source["request"]
    metadata = source["response_metadata"]
    params = request["params"]

    expected_start = reference.strftime("%Y-%m-%dT%H:%M")

    expected_end = (
        reference + timedelta(hours=47)
    ).strftime("%Y-%m-%dT%H:%M")

    if params.get("start_hour") != expected_start:
        raise TraceError("Request start hour mismatch")

    if params.get("end_hour") != expected_end:
        raise TraceError("Request end hour mismatch")

    if index != int(elapsed // 3600):
        raise TraceError("Forecast array index mismatch")

    retrieved = parse_archive_time(
        metadata.get("retrieved_at_utc")
    )

    if retrieved != parse_archive_time(row["retrieved_at"]):
        raise TraceError("Retrieval timestamp mismatch")

    if retrieved != parse_archive_time(
        request.get("finished_at_utc")
    ):
        raise TraceError("Request completion timestamp mismatch")

    expected_test = snapshot.get("is_test")

    if type(expected_test) is not bool:
        raise TraceError("Snapshot must declare its run mode")

    if request.get("is_test") is not expected_test:
        raise TraceError("Snapshot archive mode mismatch")

    city_refs = snapshot.get("city_references")

    if not isinstance(city_refs, Mapping):
        raise TraceError("Snapshot city references are missing")

    city = city_refs.get(city_id)

    if not isinstance(city, Mapping):
        raise TraceError("Missing selected city reference")

    if city.get("city_id") != city_id:
        raise TraceError("City reference ID mismatch")

    expected_coordinates = verified_coordinates(city)
    requested_coordinates = verified_coordinates(params)

    if requested_coordinates != expected_coordinates:
        raise TraceError("Requested city coordinates mismatch")

    if verified_coordinates(
        metadata.get("requested_coordinates")
    ) != requested_coordinates:
        raise TraceError("Request coordinate metadata mismatch")

    returned = metadata.get("returned_coordinates")

    if returned is not None:
        if verified_coordinates(returned) != verified_coordinates(payload):
            raise TraceError("Returned coordinate metadata mismatch")
    elif (
        type(payload.get("latitude")) in (int, float)
        and type(payload.get("longitude")) in (int, float)
        and -90 <= payload["latitude"] <= 90
        and -180 <= payload["longitude"] <= 180
    ):
        raise TraceError("Returned coordinate metadata missing")

    attempt = request.get("attempt")

    if type(attempt) is not int or attempt < 1:
        raise TraceError("Invalid archive attempt")

    expected_path = (
        Path("raw")
        / "source=forecast"
        / f"city={city_id}"
        / f"date={retrieved.date().isoformat()}"
        / f"run_id={snapshot['run_id']}"
        / f"attempt={attempt}"
        / "response.bin"
    )

    if source["raw_path"] != expected_path.as_posix():
        raise TraceError("Archive partition mismatch")

    if resolve_json_pointer(
        payload, "/hourly_units/time"
    ) != "unixtime":
        raise TraceError("Raw timestamp unit mismatch")

    for field in (
        "time",
        "temperature_2m",
        "relative_humidity_2m",
        "apparent_temperature",
    ):
        values = resolve_json_pointer(
            payload, f"/hourly/{field}"
        )

        if not isinstance(values, list) or len(values) != 48:
            raise TraceError("Invalid forecast array length")

    for i, timestamp in enumerate(payload["hourly"]["time"]):
        if (
            type(timestamp) is not int
            or timestamp != int(reference.timestamp()) + i * 3600
        ):
            raise TraceError("Raw forecast window mismatch")

    verify_forecast_manifest(
        source, snapshot, city_id, reference, retrieved
    )

    source["requested_coordinates"] = requested_coordinates
    source["returned_coordinates"] = returned
    source["retrieved_at_utc"] = retrieved.isoformat()
    source["request_window"] = {
        "start_hour": expected_start,
        "end_hour": expected_end,
        "timezone": "GMT",
        "hours": 48,
    }


GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"


def trace_geography(
    city_id,
    selected_snapshot,
    *,
    artifacts_dir,
):
    """Trace geographic metadata independently of forecast data."""

    if city_id not in APPROVED_CITY_IDS:
        raise TraceError("Unapproved geographic city ID")

    city = selected_snapshot["city_references"].get(city_id)

    if not isinstance(city, Mapping):
        raise TraceError("Missing geographic city reference")

    if city.get("city_id") != city_id:
        raise TraceError("Geographic city ID mismatch")

    required = (
        "geo_run_id",
        "geo_retrieved_at",
        "geo_raw_path",
        "geo_raw_sha256",
        "source_record",
    )

    if any(city.get(field) is None for field in required):
        raise TraceError("Incomplete geographic provenance")

    if (
        city.get("geo_run_kind") != "bootstrap"
        or city.get("geo_run_status") != "published"
        or city.get("geo_published_at") is None
        or city.get("geo_run_is_test") is not selected_snapshot.get("is_test")
    ):
        raise TraceError("Invalid geographic bootstrap run")

    geo_config = city.get("geo_config_snapshot")

    if not isinstance(geo_config, Mapping):
        raise TraceError("Missing bootstrap configuration")

    specs = [
        item for item in geo_config.get("cities", [])
        if isinstance(item, Mapping)
        and item.get("city_id") == city_id
    ]

    if len(specs) != 1:
        raise TraceError("Missing unique bootstrap city specification")

    spec = specs[0]

    if (
        spec.get("name") != city.get("name")
        or not isinstance(spec.get("query"), str)
        or not spec["query"].strip()
    ):
        raise TraceError("Bootstrap city specification mismatch")

    source = verify_archived_source(
        artifacts_dir,
        city["geo_raw_path"],
        city["geo_raw_sha256"],
        "/results",
        include_payload=True,
    )

    request = source["request"]
    metadata = source["response_metadata"]

    if (
        request.get("method") != "GET"
        or request.get("source") != "geocoding"
        or request.get("url") != GEOCODING_URL
        or str(request.get("city")) != str(city_id)
        or str(request.get("run_id")) != str(city["geo_run_id"])
    ):
        raise TraceError("Geocoding request mismatch")

    if type(selected_snapshot.get("is_test")) is not bool:
        raise TraceError("Snapshot mode is missing")

    if request.get("is_test") is not selected_snapshot["is_test"]:
        raise TraceError("Geocoding archive mode mismatch")

    params = request["params"]

    if (
        params.get("countryCode") != "SA"
        or params.get("count") != 20
        or params.get("language") != "en"
        or params.get("format") != "json"
        or params.get("name") != spec["query"]
    ):
        raise TraceError("Geocoding request parameters mismatch")

    retrieved = parse_archive_time(
        metadata.get("retrieved_at_utc")
    )

    if retrieved != parse_archive_time(city["geo_retrieved_at"]):
        raise TraceError("Geocoding retrieval timestamp mismatch")

    if retrieved != parse_archive_time(
        request.get("finished_at_utc")
    ):
        raise TraceError("Geocoding completion timestamp mismatch")

    attempt = request.get("attempt")

    if type(attempt) is not int or attempt < 1:
        raise TraceError("Invalid geocoding attempt")

    expected_path = (
        Path("raw")
        / "source=geocoding"
        / f"city={city_id}"
        / f"date={retrieved.date().isoformat()}"
        / f"run_id={city['geo_run_id']}"
        / f"attempt={attempt}"
        / "response.bin"
    )

    if source["raw_path"] != expected_path.as_posix():
        raise TraceError("Geocoding archive partition mismatch")

    from .geocoding import CitySpec, CityLookupError, select_city

    payload = source.pop("verified_payload")

    try:
        verified_city, _ = select_city(
            CitySpec(
                city_id=city_id,
                name=spec["name"],
                query=spec["query"],
            ),
            payload,
        )
    except CityLookupError as exc:
        raise TraceError("Geocoding selection verification failed") from exc

    candidate = verified_city.source_record
    index = int(verified_city.json_pointer.rsplit("/", 1)[1])

    geo_manifest = city.get("geo_manifest")

    if not isinstance(geo_manifest, Mapping):
        raise TraceError("Missing bootstrap manifest")

    if (
        geo_manifest.get("run_id") != city["geo_run_id"]
        or geo_manifest.get("kind") != "bootstrap"
        or geo_manifest.get("status") != "published"
        or geo_manifest.get("is_test") is not selected_snapshot["is_test"]
    ):
        raise TraceError("Bootstrap manifest identity mismatch")

    entries = [
        entry for entry in geo_manifest.get("cities", [])
        if isinstance(entry, Mapping)
        and entry.get("city_id") == city_id
    ]

    if len(entries) != 1:
        raise TraceError("Missing unique bootstrap manifest entry")

    entry = entries[0]

    if (
        entry.get("raw_path") != source["raw_path"]
        or entry.get("raw_sha256") != source["raw_sha256"]
        or entry.get("selected_json_pointer") != verified_city.json_pointer
        or entry.get("query") != spec["query"]
        or parse_archive_time(entry.get("retrieved_at_utc")) != retrieved
    ):
        raise TraceError("Bootstrap manifest source mismatch")

    if candidate != city["source_record"]:
        raise TraceError("Stored geographic source record mismatch")

    if verified_coordinates(candidate) != verified_coordinates(city):
        raise TraceError("Geographic coordinates mismatch")

    field_mapping = {
        "timezone": "timezone",
        "country_code": "country_code",
        "feature_code": "feature_code",
        "admin_region": "admin1",
    }

    for stored_field, raw_field in field_mapping.items():
        if city.get(stored_field) != candidate.get(raw_field):
            raise TraceError(
                f"Geographic field mismatch: {stored_field}"
            )

    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        ZoneInfo(candidate["timezone"])
    except (KeyError, TypeError, ValueError, ZoneInfoNotFoundError) as exc:
        raise TraceError("Invalid geographic timezone") from exc

    if not isinstance(city.get("name"), str) or not city["name"].strip():
        raise TraceError("Missing canonical city name")

    pointer = f"/results/{index}"

    source["json_pointer"] = pointer
    source["raw_value"] = candidate
    source["retrieved_at_utc"] = retrieved.isoformat()

    return {
        "trace_type": "geographic_metadata",
        "city_id": city_id,
        "geo_run_id": city["geo_run_id"],
        "canonical_city_name": city["name"],
        "canonical_name_source": "Bootstrap config_snapshot.cities[].name",
        "original_config_file": "config/cities.json",
        "geocoding_query": spec["query"],
        "bootstrap_manifest_verified": True,
        "field_pointers": {
            "city_id": f"{pointer}/id",
            "latitude": f"{pointer}/latitude",
            "longitude": f"{pointer}/longitude",
            "timezone": f"{pointer}/timezone",
            "country_code": f"{pointer}/country_code",
            "feature_code": f"{pointer}/feature_code",
            "admin_region": (
                f"{pointer}/admin1"
                if "admin1" in candidate else None
            ),
            "source_record": pointer,
        },
        "transformation": {
            "python": "geocoding.select_city",
            "storage": "city_store.insert_city_reference",
            "sql_table": "public.cities",
            "join_key": "city_id",
        },
        "geocoding_source": source,
    }


def trace_expected_cells(keys, snapshot, *, artifacts_dir):
    """Trace every available expected cell and identify missing keys."""

    reference = utc_hour(snapshot["reference_hour"])
    run_id = snapshot["run_id"]
    indexed = {}

    for row in snapshot["rows"]:
        key = (
            row["city_id"],
            row["variable_id"],
            utc_hour(row["valid_at"]),
        )

        if key in indexed:
            raise TraceError("Duplicate snapshot business key")

        if (
            row["run_id"] != run_id
            or row["last_seen_run_id"] != run_id
        ):
            raise TraceError("Mixed snapshot runs")

        if not reference <= key[2] < reference + timedelta(hours=48):
            raise TraceError("Snapshot row outside forecast window")

        indexed[key] = row

    contributions = []
    missing = []

    for city_id, variable_id, hour in keys:
        key = (city_id, variable_id, hour)

        if key not in indexed:
            missing.append({
                "city_id": city_id,
                "variable_id": variable_id,
                "valid_at": hour.isoformat(),
                "reason": (
                    "outside_forecast_window"
                    if not reference <= hour < reference + timedelta(hours=48)
                    else "not_available_in_selected_snapshot"
                ),
            })
            continue

        contributions.append(
            trace_cell(
                city_id,
                variable_id,
                hour,
                snapshot,
                artifacts_dir=artifacts_dir,
            )
        )

    return contributions, missing


def trace_hourly_metric(
    metric,
    city_id,
    variable_id,
    forecast_hour,
    selected_snapshot,
    *,
    artifacts_dir,
):
    """Trace an hourly analytical value to all contributing cells."""

    supported = {
        "moving_avg_3h",
        "hourly_change",
        "city_rank",
    }

    if metric not in supported:
        raise TraceError("Unsupported hourly metric")

    if city_id not in APPROVED_CITY_IDS:
        raise TraceError("Unapproved city")

    if variable_id not in EXPECTED_VARIABLES:
        raise TraceError("Unapproved variable")

    hour = utc_hour(forecast_hour)
    reference = utc_hour(selected_snapshot["reference_hour"])

    if not reference <= hour < reference + timedelta(hours=48):
        raise TraceError("Metric hour outside forecast window")

    target_key = (city_id, variable_id, hour)

    if not any(
        (
            row["city_id"],
            row["variable_id"],
            utc_hour(row["valid_at"]),
        ) == target_key
        for row in selected_snapshot["rows"]
    ):
        raise TraceError("Hourly view has no target row")

    if metric == "moving_avg_3h":
        keys = [
            (city_id, variable_id, hour - timedelta(hours=i))
            for i in (2, 1, 0)
        ]
        formula = "AVG(value) over elapsed hours [t-2h,t]; requires 3 cells"

    elif metric == "hourly_change":
        keys = [
            (city_id, variable_id, hour - timedelta(hours=1)),
            target_key,
        ]
        formula = "value(t) - value(t-1h); requires both cells"

    else:
        keys = [
            (candidate, variable_id, hour)
            for candidate in sorted(APPROVED_CITY_IDS)
        ]
        formula = "DENSE_RANK(value DESC); requires all 4 cities"

    contributions, missing = trace_expected_cells(
        keys,
        selected_snapshot,
        artifacts_dir=artifacts_dir,
    )

    expected = len(keys)
    available = len(contributions)
    complete = available == expected

    values = [
        item["displayed_value"]
        for item in contributions
    ]

    result = None

    if complete:
        if metric == "moving_avg_3h":
            result = sum(values) / 3

        elif metric == "hourly_change":
            result = values[1] - values[0]

        else:
            target = next(
                item["displayed_value"]
                for item in contributions
                if item["business_key"]["city_id"] == city_id
            )

            result = 1 + len({
                value for value in values
                if value > target
            })

    return {
        "trace_type": "hourly_aggregate",
        "metric": metric,
        "run_id": selected_snapshot["run_id"],
        "reference_hour": reference.isoformat(),
        "city_id": city_id,
        "variable_id": variable_id,
        "valid_at": hour.isoformat(),
        "value": result,
        "unit": (
            "rank" if metric == "city_rank"
            else EXPECTED_VARIABLES[variable_id][1]
        ),
        "formula": formula,
        "sql_file": "sql/003_views.sql",
        "sql_view": "v_hourly_analytics",
        "window": {
            "start_utc": min(key[2] for key in keys).isoformat(),
            "end_utc": max(key[2] for key in keys).isoformat(),
            "inclusive": True,
        },
        "coverage": {
            "expected_cells": expected,
            "available_cells": available,
            "missing_cells": len(missing),
            "ratio": available / expected,
            "complete": complete,
        },
        "contributing_cells": contributions,
        "missing_keys": missing,
    }


def trace_heat_metric(
    metric,
    city_id,
    selected_snapshot,
    *,
    artifacts_dir,
):
    """Trace next-24-hour heat indicators to their source cells."""

    from math import isfinite
    from decimal import Decimal

    supported = {
        "hot_hours",
        "first_exceedance",
        "max_temperature",
        "city_rank",
    }

    if metric not in supported:
        raise TraceError("Unsupported heat metric")

    if city_id not in APPROVED_CITY_IDS:
        raise TraceError("Unapproved city")

    reference = utc_hour(
        selected_snapshot["reference_hour"]
    )

    config = selected_snapshot.get("config_snapshot")

    if not isinstance(config, Mapping):
        raise TraceError("Missing selected run configuration")

    threshold = config.get("alert_threshold_c")

    if (
        type(threshold) not in (int, float, Decimal)
        or not isfinite(float(threshold))
    ):
        threshold = None
    else:
        threshold = float(threshold)

    cities = (
        sorted(APPROVED_CITY_IDS)
        if metric == "city_rank"
        else [city_id]
    )

    keys = [
        (candidate, 1, reference + timedelta(hours=i))
        for candidate in cities
        for i in range(1, 25)
    ]

    contributions, missing = trace_expected_cells(
        keys,
        selected_snapshot,
        artifacts_dir=artifacts_dir,
    )

    summaries = {}

    for candidate in cities:
        cells = [
            item for item in contributions
            if item["business_key"]["city_id"] == candidate
        ]

        values = [
            item["displayed_value"]
            for item in cells
        ]

        available = len(cells)
        complete = available == 24

        hot_cells = [
            item for item in cells
            if threshold is not None
            and item["displayed_value"] > threshold
        ]

        comparable = complete and threshold is not None

        summaries[candidate] = {
            "expected_hours": 24,
            "available_hours": available,
            "coverage_ratio": available / 24,
            "coverage_complete": complete,
            "threshold_available": threshold is not None,
            "hot_hours": (
                len(hot_cells) if comparable else None
            ),
            "first_exceedance": (
                min(
                    item["business_key"]["valid_at"]
                    for item in hot_cells
                )
                if comparable and hot_cells
                else None
            ),
            "max_temperature": (
                max(values) if values else None
            ),
            "max_temperature_status": (
                "missing" if not available
                else "complete" if complete
                else "partial"
            ),
        }

    target = summaries[city_id]

    formulas = {
        "hot_hours": (
            "COUNT(value > threshold); requires 24 hours "
            "and a numeric threshold"
        ),
        "first_exceedance": (
            "MIN(valid_at WHERE value > threshold); "
            "requires 24 hours and a numeric threshold"
        ),
        "max_temperature": (
            "MAX(available temperature values); "
            "partial coverage permitted"
        ),
        "city_rank": (
            "DENSE_RANK(hot_hours DESC); "
            "requires 4 comparable cities"
        ),
    }

    units = {
        "hot_hours": "hours",
        "first_exceedance": "UTC timestamp",
        "max_temperature": EXPECTED_VARIABLES[1][1],
        "city_rank": "rank",
    }

    comparable_cities = None

    if metric == "city_rank":
        comparable_values = [
            summary["hot_hours"]
            for summary in summaries.values()
            if summary["hot_hours"] is not None
        ]

        comparable_cities = len(comparable_values)

        result = None

        if comparable_cities == 4:
            result = 1 + len({
                value for value in comparable_values
                if value > target["hot_hours"]
            })

    else:
        result = target[metric]

    return {
        "trace_type": "heat_aggregate",
        "metric": metric,
        "run_id": selected_snapshot["run_id"],
        "reference_hour": reference.isoformat(),
        "city_id": city_id,
        "variable_id": 1,
        "value": result,
        "unit": units[metric],
        "formula": formulas[metric],
        "sql_file": "sql/003_views.sql",
        "sql_view": "v_city_summary",
        "threshold_c": threshold,
        "threshold_source": {
            "table": "public.ingestion_runs",
            "column": "config_snapshot",
            "json_pointer": "/alert_threshold_c",
            "run_id": selected_snapshot["run_id"],
        },
        "window": {
            "start_utc": reference.isoformat(),
            "end_utc": (
                reference + timedelta(hours=24)
            ).isoformat(),
            "start_inclusive": False,
            "end_inclusive": True,
            "expected_hours_per_city": 24,
        },
        "coverage": {
            "expected_cells": len(keys),
            "available_cells": len(contributions),
            "missing_cells": len(missing),
            "ratio": len(contributions) / len(keys),
            "complete": len(contributions) == len(keys),
        },
        "comparable_cities": comparable_cities,
        "city_summaries": summaries,
        "contributing_cells": contributions,
        "missing_keys": missing,
    }


def trace_daily_metric(
    metric,
    city_id,
    variable_id,
    local_date,
    selected_snapshot,
    *,
    artifacts_dir,
):
    """Trace daily analytics using the selected UTC forecast window."""

    from datetime import date
    from zoneinfo import ZoneInfo

    supported = {
        "daily_average",
        "available_hours_average",
        "daily_max_available",
        "daily_coverage_ratio",
        "window_coverage_ratio",
    }

    if metric not in supported:
        raise TraceError("Unsupported daily metric")

    if city_id not in APPROVED_CITY_IDS:
        raise TraceError("Unapproved city")

    if variable_id not in EXPECTED_VARIABLES:
        raise TraceError("Unapproved variable")

    if isinstance(local_date, str):
        try:
            local_date = date.fromisoformat(local_date)
        except ValueError as exc:
            raise TraceError("Invalid local date") from exc

    if type(local_date) is not date:
        raise TraceError("Invalid local date")

    reference = utc_hour(
        selected_snapshot["reference_hour"]
    )

    local_timezone = ZoneInfo("Asia/Riyadh")

    expected_hours = [
        reference + timedelta(hours=i)
        for i in range(48)
    ]

    day_hours = [
        hour for hour in expected_hours
        if hour.astimezone(local_timezone).date() == local_date
    ]

    if not day_hours:
        raise TraceError("Local date outside forecast window")

    keys = [
        (city_id, variable_id, hour)
        for hour in day_hours
    ]

    contributions, missing = trace_expected_cells(
        keys,
        selected_snapshot,
        artifacts_dir=artifacts_dir,
    )

    values = [
        item["displayed_value"]
        for item in contributions
    ]

    available = len(values)
    expected_window = len(keys)

    full_day_complete = available == 24
    window_complete = available == expected_window

    average = (
        sum(values) / available
        if available else None
    )

    maximum = max(values) if values else None

    status = (
        "missing" if available == 0
        else "complete" if full_day_complete
        else "partial"
    )

    results = {
        "daily_average": (
            average if full_day_complete else None
        ),
        "available_hours_average": average,
        "daily_max_available": maximum,
        "daily_coverage_ratio": available / 24,
        "window_coverage_ratio": (
            available / expected_window
        ),
    }

    formulas = {
        "daily_average": (
            "AVG(value); requires 24 local-day hours"
        ),
        "available_hours_average": (
            "AVG(available values)"
        ),
        "daily_max_available": (
            "MAX(available values)"
        ),
        "daily_coverage_ratio": (
            "available_hours / 24"
        ),
        "window_coverage_ratio": (
            "available_hours / expected_window_hours"
        ),
    }

    return {
        "trace_type": "daily_aggregate",
        "metric": metric,
        "run_id": selected_snapshot["run_id"],
        "reference_hour": reference.isoformat(),
        "city_id": city_id,
        "variable_id": variable_id,
        "local_date": local_date.isoformat(),
        "local_timezone": "Asia/Riyadh",
        "value": results[metric],
        "unit": (
            "ratio"
            if metric.endswith("_ratio")
            else EXPECTED_VARIABLES[variable_id][1]
        ),
        "formula": formulas[metric],
        "sql_file": "sql/003_views.sql",
        "sql_view": "v_daily_analytics",
        "window": {
            "start_utc": day_hours[0].isoformat(),
            "end_utc": day_hours[-1].isoformat(),
            "inclusive": True,
            "forecast_start_utc": reference.isoformat(),
            "forecast_end_utc": (
                reference + timedelta(hours=47)
            ).isoformat(),
        },
        "coverage": {
            "expected_day_hours": 24,
            "expected_window_hours": expected_window,
            "available_hours": available,
            "missing_window_hours": len(missing),
            "outside_forecast_window_hours": (
                24 - expected_window
            ),
            "daily_coverage_ratio": available / 24,
            "window_coverage_ratio": (
                available / expected_window
            ),
            "window_coverage_complete": window_complete,
            "full_day_complete": full_day_complete,
        },
        "daily_status": status,
        "daily_max_status": status,
        "contributing_cells": contributions,
        "missing_keys": missing,
    }


def capture_trace_snapshot(conn):
    """Capture one consistent production snapshot for lineage.

    The caller must provide an idle PostgreSQL connection.
    No writes or network requests are performed.
    """

    from psycopg.rows import dict_row
    from psycopg.pq import TransactionStatus

    if conn.info.transaction_status != TransactionStatus.IDLE:
        raise TraceError("Snapshot connection must be idle")

    with conn.transaction():
        with conn.cursor(row_factory=dict_row) as cur:

            cur.execute("""
                SET TRANSACTION
                ISOLATION LEVEL REPEATABLE READ
                READ ONLY
            """)

            cur.execute("""
                SELECT current_database() AS database_name
            """)

            if cur.fetchone()["database_name"] != "swm":
                raise TraceError(
                    "Production snapshot requires swm database"
                )

            cur.execute("""
                SELECT
                    run_id,
                    reference_hour,
                    is_test,
                    status,
                    published_at,
                    config_snapshot,
                    config_hash,
                    manifest,
                    manifest_path,
                    code_revision
                FROM public.ingestion_runs
                WHERE kind = 'forecast'
                  AND is_test = FALSE
                  AND status IN (
                      'published',
                      'published_with_quarantine'
                  )
                  AND published_at IS NOT NULL
                ORDER BY published_at DESC, run_id DESC
                LIMIT 1
            """)

            run = cur.fetchone()

            if run is None:
                raise TraceError(
                    "No published production forecast"
                )

            cur.execute("""
                SELECT
                    c.*,
                    g.kind AS geo_run_kind,
                    g.status AS geo_run_status,
                    g.is_test AS geo_run_is_test,
                    g.published_at AS geo_published_at,
                    g.config_snapshot AS geo_config_snapshot,
                    g.manifest AS geo_manifest
                FROM public.cities AS c
                LEFT JOIN public.ingestion_runs AS g
                    ON g.run_id = c.geo_run_id
                WHERE c.city_id IN (
                    104515, 105343, 108410, 110336
                )
                ORDER BY c.city_id
            """)

            city_references = {
                row["city_id"]: row
                for row in cur.fetchall()
            }

            if set(city_references) != set(APPROVED_CITY_IDS):
                raise TraceError(
                    "Incomplete geographic references"
                )

            view_names = {
                "rows": "v_weather_enriched",
                "hourly_analytics": "v_hourly_analytics",
                "city_summary": "v_city_summary",
                "daily_analytics": "v_daily_analytics",
            }

            from psycopg import sql

            snapshot = {
                **run,
                "city_references": city_references,
                "snapshot_isolation": "REPEATABLE READ",
                "snapshot_read_only": True,
            }

            for key, view in view_names.items():
                cur.execute(
                    sql.SQL("SELECT * FROM public.{}").format(
                        sql.Identifier(view)
                    )
                )

                rows = cur.fetchall()

                for row in rows:
                    if row["run_id"] != run["run_id"]:
                        raise TraceError(
                            f"Mixed run IDs in {view}"
                        )

                    if row["reference_hour"] != run["reference_hour"]:
                        raise TraceError(
                            f"Mixed reference hours in {view}"
                        )

                    if (
                        key == "rows"
                        and row["last_seen_run_id"] != run["run_id"]
                    ):
                        raise TraceError(
                            "Stale forecast cell in snapshot"
                        )

                snapshot[key] = rows

            return snapshot


def verify_forecast_manifest(
    source, snapshot, city_id, reference, retrieved
):
    """Link the verified archive to its committed run manifest."""

    manifest = snapshot.get("manifest")

    if not isinstance(manifest, Mapping):
        raise TraceError("Missing forecast manifest")

    if (
        manifest.get("run_id") != snapshot["run_id"]
        or manifest.get("kind") != "forecast"
        or manifest.get("is_test") is not snapshot["is_test"]
        or manifest.get("status") not in (
            "published", "published_with_quarantine"
        )
        or manifest.get("status") != snapshot.get("status")
        or parse_archive_time(
            manifest.get("reference_hour")
        ) != reference
    ):
        raise TraceError("Forecast manifest identity mismatch")

    entries = [
        entry for entry in manifest.get("cities", [])
        if isinstance(entry, Mapping)
        and entry.get("city_id") == city_id
    ]

    if len(entries) != 1:
        raise TraceError("Missing unique forecast manifest entry")

    entry = entries[0]

    if (
        entry.get("raw_path") != source["raw_path"]
        or entry.get("raw_sha256") != source["raw_sha256"]
        or entry.get("metadata_path") != source["metadata_path"]
        or parse_archive_time(
            entry.get("retrieved_at_utc")
        ) != retrieved
        or source["metadata_path"] not in entry.get(
            "attempt_metadata_paths", []
        )
    ):
        raise TraceError("Forecast manifest source mismatch")

    source["manifest_verified"] = True
    source["manifest_run_id"] = manifest["run_id"]
