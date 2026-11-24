import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from weather_project.archive import ArchivedResponse
from weather_project.schemas import EnvelopeError, validate_envelope


class TestC03PathSecurity(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.anchor = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.city = SimpleNamespace(
            city_id=104515, name="Makkah",
            latitude=21.4225, longitude=39.8262,
        )
        self.payload = {
            "latitude": 21.4225,
            "longitude": 39.8262,
            "hourly_units": {
                "time": "unixtime",
                "temperature_2m": "°C",
                "relative_humidity_2m": "%",
                "apparent_temperature": "°C",
            },
            "hourly": {
                "time": [
                    int((self.anchor + timedelta(hours=i)).timestamp())
                    for i in range(48)
                ],
                "temperature_2m": [30.0] * 48,
                "relative_humidity_2m": [50] * 48,
                "apparent_temperature": [32.0] * 48,
            },
        }

    def tearDown(self):
        self.temp.cleanup()

    def check_path(self, raw_path):
        response = ArchivedResponse(
            url="https://api.open-meteo.com/v1/forecast",
            params={"latitude": 21.4225, "longitude": 39.8262},
            attempt=1,
            response_status=200,
            retrieved_at_utc=self.anchor,
            raw_path=str(raw_path),
            raw_sha256="test-hash",
            metadata_path="metadata.json",
            content_type="application/json",
            content_encoding=None,
            requested_coordinates={
                "latitude": 21.4225, "longitude": 39.8262
            },
            returned_coordinates={
                "latitude": 21.4225, "longitude": 39.8262
            },
        )
        with self.assertRaises(EnvelopeError) as context:
            validate_envelope(response, self.city, self.anchor, self.root)
        self.assertEqual(context.exception.code, "invalid_raw_path")

    def test_rejects_file_outside_artifacts(self):
        outside = self.root.parent / (self.root.name + "-outside.json")
        outside.write_text(json.dumps(self.payload), encoding="utf-8")
        try:
            self.check_path(outside)
        finally:
            outside.unlink(missing_ok=True)

    def test_rejects_symlink_to_file_outside_artifacts(self):
        outside = self.root.parent / (self.root.name + "-linked.json")
        outside.write_text(json.dumps(self.payload), encoding="utf-8")
        try:
            raw_dir = self.root / "raw"
            raw_dir.mkdir()
            link = raw_dir / "linked.json"
            link.symlink_to(outside)
            self.check_path("raw/linked.json")
        finally:
            outside.unlink(missing_ok=True)


    def test_rejects_parent_directory_traversal(self):
        outside = self.root.parent / (self.root.name + "-traversal.json")
        outside.write_text(json.dumps(self.payload), encoding="utf-8")
        try:
            self.check_path("../" + outside.name)
        finally:
            outside.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
