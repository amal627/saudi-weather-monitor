"""Select verified city references from Open-Meteo search results."""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from requests import Session

from .archive import ArchivedResponse
from .clients import get_and_archive
from .settings import Settings

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"


@dataclass(frozen=True)
class CitySpec:
    city_id: int
    name: str
    query: str


@dataclass(frozen=True)
class CityReference:
    city_id: int
    name: str
    latitude: float
    longitude: float
    timezone: str
    country_code: str
    feature_code: str
    admin_region: str | None
    source_record: dict[str, object]
    json_pointer: str


class CityLookupError(ValueError):
    def __init__(self, message: str, decisions=()):
        super().__init__(message)
        self.decisions = tuple(decisions)


def _rejection(candidate: object, expected: CitySpec) -> str | None:
    if not isinstance(candidate, dict):
        return "invalid_result"

    feature = candidate.get("feature_code")
    if not isinstance(feature, str) or not feature.startswith("PPL"):
        return "not_a_populated_place"

    if candidate.get("country_code") != "SA":
        return "wrong_country"

    city_id = candidate.get("id")
    if type(city_id) is not int or city_id != expected.city_id:
        return "wrong_city_id"

    latitude = candidate.get("latitude")
    longitude = candidate.get("longitude")
    if (
        type(latitude) not in (int, float)
        or type(longitude) not in (int, float)
        or not (-90 <= latitude <= 90)
        or not (-180 <= longitude <= 180)
    ):
        return "invalid_coordinates"

    timezone = candidate.get("timezone")
    if not isinstance(timezone, str):
        return "invalid_timezone"
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return "invalid_timezone"

    admin_region = candidate.get("admin1")
    if admin_region is not None and not isinstance(admin_region, str):
        return "invalid_admin_region"

    return None


def select_city(
    expected: CitySpec, payload: object
) -> tuple[CityReference, list[dict[str, object]]]:
    """Return the unique verified location and the candidate decisions."""
    if not isinstance(payload, dict) or payload.get("error") is True:
        raise CityLookupError("Invalid geocoding response")
    candidates = payload.get("results", [])
    if not isinstance(candidates, list):
        raise CityLookupError("Geocoding results must be an array")

    decisions = []
    matches = []
    for index, candidate in enumerate(candidates):
        reason = _rejection(candidate, expected)
        fields = candidate if isinstance(candidate, dict) else {}
        decisions.append({
            "json_pointer": f"/results/{index}",
            "id": fields.get("id"),
            "name": fields.get("name"),
            "feature_code": fields.get("feature_code"),
            "reason": reason or "matches_reference",
            "selected": False,
        })
        if reason is None:
            matches.append(index)

    if len(matches) != 1:
        raise CityLookupError(
            f"Expected one verified result for {expected.name}, got {len(matches)}",
            decisions,
        )

    index = matches[0]
    candidate = candidates[index]
    decisions[index]["selected"] = True
    return CityReference(
        city_id=expected.city_id,
        name=expected.name,
        latitude=candidate["latitude"],
        longitude=candidate["longitude"],
        timezone=candidate["timezone"],
        country_code=candidate["country_code"],
        feature_code=candidate["feature_code"],
        admin_region=candidate.get("admin1"),
        source_record=dict(candidate),
        json_pointer=f"/results/{index}",
    ), decisions


def load_city_specs(path: Path) -> tuple[CitySpec, ...]:
    """Read the four agreed city references before sending any requests."""
    entries = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(entries, list) or len(entries) != 4:
        raise ValueError("cities.json must contain four city entries")

    cities = []
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Each city entry must be an object")
        city_id = entry.get("id")
        name = entry.get("name")
        query = entry.get("query")
        if type(city_id) is not int or city_id <= 0 or city_id in seen:
            raise ValueError("Each city must have a distinct positive integer ID")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Each city must have a name")
        if not isinstance(query, str) or not query.strip():
            raise ValueError("Each city must have a search query")
        cities.append(CitySpec(city_id, name.strip(), query.strip()))
        seen.add(city_id)
    return tuple(cities)


def archive_city_search(
    expected: CitySpec,
    run_id: str | int,
    settings: Settings,
    *,
    session: Session | None = None,
) -> ArchivedResponse:
    """Search for one city and archive the response with the A02 client."""
    return get_and_archive(
        settings,
        source="geocoding",
        city=str(expected.city_id),
        run_id=run_id,
        url=GEOCODING_URL,
        params={
            "name": expected.query,
            "countryCode": "SA",
            "count": 20,
            "language": "en",
            "format": "json",
        },
        session=session,
    )


def select_archived_city(
    expected: CitySpec, response: ArchivedResponse, settings: Settings
) -> tuple[CityReference, list[dict[str, object]]]:
    """Verify the archived body and select a location from it."""
    if response.raw_path is None or response.raw_sha256 is None:
        raise CityLookupError("Geocoding response has no archived body or hash")

    root = settings.artifacts_dir.resolve()
    raw_file = (root / response.raw_path).resolve()
    if not raw_file.is_relative_to(root):
        raise CityLookupError("Geocoding response path is outside the archive")
    try:
        body = raw_file.read_bytes()
    except OSError as exc:
        raise CityLookupError("Could not read the archived geocoding response") from exc

    if hashlib.sha256(body).hexdigest() != response.raw_sha256:
        raise CityLookupError("Geocoding response does not match its SHA-256")
    try:
        payload = json.loads(body)
    except (ValueError, RecursionError) as exc:
        raise CityLookupError("Archived geocoding response is not valid JSON") from exc
    return select_city(expected, payload)
