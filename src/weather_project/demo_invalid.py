"""Run the synthetic T06 publication through the regular collector."""

import json
from datetime import datetime, timedelta
from io import BytesIO
from urllib.parse import parse_qs, urlsplit

from requests import Response, Session
from urllib3.response import HTTPResponse

from .bootstrap import bootstrap_cities
from .collector import collect_once
from .geocoding import load_city_specs


class FixtureSession(Session):
    """Answer prepared HTTP requests from local fixtures."""

    def __init__(self, root, name):
        super().__init__()
        path = root / "tests" / "fixtures" / "generated" / f"{name}.json"
        fixture = json.loads(path.read_text(encoding="utf-8-sig"))
        if fixture.get("is_test") is not True or fixture.get("classification") != "generated":
            raise ValueError("T06 requires a generated test fixture")

        evidence = json.loads(
            (root / "docs" / "evidence" / "a03-bootstrap.json").read_text(encoding="utf-8-sig")
        )
        city_records = {row["city_id"]: row["source_record"] for row in evidence["city_rows"]}
        specs = load_city_specs(root / "config" / "cities.json")
        self.geocoding = {spec.query: city_records[spec.city_id] for spec in specs}
        self.forecasts = {}

        for item in fixture["cities"]:
            city = city_records[item["city_id"]]
            latitude, longitude = float(city["latitude"]), float(city["longitude"])
            hourly = dict(item["hourly"])
            hourly["time"] = [
                int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
                for value in hourly["time"]
            ]
            self.forecasts[(round(latitude, 4), round(longitude, 4))] = {
                "latitude": latitude + 0.01,
                "longitude": longitude + 0.01,
                "timezone": "GMT",
                "utc_offset_seconds": 0,
                "hourly_units": {
                    "time": "unixtime",
                    **item.get("hourly_units", fixture["hourly_units"]),
                },
                "hourly": hourly,
            }

    def send(self, request, **kwargs):
        url = urlsplit(request.url)
        query = parse_qs(url.query)
        if request.method == "GET" and url.path.endswith("/search"):
            payload = {"results": [self.geocoding[query["name"][0]]]}
        elif request.method == "GET" and url.path.endswith("/forecast"):
            coordinates = tuple(round(float(query[key][0]), 4) for key in ("latitude", "longitude"))
            payload = self.forecasts[coordinates]
        else:
            raise ValueError("Unexpected request in the T06 fixture session")

        headers = {"Content-Type": "application/json"}
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        response = Response()
        response.status_code = 200
        response.headers.update(headers)
        response.url = request.url
        response.request = request
        response.encoding = "utf-8"
        response.raw = HTTPResponse(body=BytesIO(raw), headers=headers, preload_content=False)
        return response


def run_demo_invalid(conn, settings, root, revision):
    """Publish the baseline first, then quarantine the invalid humidity cell."""
    if settings.run_mode != "test" or conn.execute("SELECT current_database()").fetchone()[0] != "swm_test":
        raise ValueError("T06 requires the swm_test database in test mode")

    started = datetime.fromisoformat("2026-01-01T00:05:00+00:00")
    with FixtureSession(root, "baseline") as session:
        bootstrap_cities(conn, settings, root, revision, session=session)
        baseline = collect_once(
            conn, settings, project_root=root, code_revision=revision,
            session=session, started_at=started,
        )
    if (baseline["status"], baseline["accepted_cells"], baseline["rejected_cells"]) != ("published", 576, 0):
        raise RuntimeError("T06 baseline did not publish all 576 cells")

    with FixtureSession(root, "humidity-150") as session:
        invalid = collect_once(
            conn, settings, project_root=root, code_revision=revision,
            session=session, started_at=started + timedelta(minutes=10),
        )
    if (invalid["status"], invalid["accepted_cells"], invalid["rejected_cells"]) != ("published_with_quarantine", 575, 1):
        raise RuntimeError("T06 did not publish 575 cells and quarantine one")
    if not baseline["manifest_exported"] or not invalid["manifest_exported"]:
        raise RuntimeError("T06 could not export both manifests")

    return {"fixture": "humidity-150", "baseline": baseline, "invalid": invalid}
