import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from weather_project.archive import ArchivedResponse
from weather_project.schemas import (
    EnvelopeError,
    ValidEnvelope,
    validate_envelope,
)


class TestForecastEnvelope(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.artifacts_dir = Path(self.temp_dir.name)

        self.reference_hour = datetime(
            2026, 1, 1, 0, 0, tzinfo=timezone.utc
        )

        self.expected_city = SimpleNamespace(
            city_id=104515,
            name="Makkah",
        )

        timestamps = [
            int(
                (self.reference_hour + timedelta(hours=i)).timestamp()
            )
            for i in range(48)
        ]

        self.payload = {
            "hourly_units": {
                "temperature_2m": "°C",
                "relative_humidity_2m": "%",
                "apparent_temperature": "°C",
            },
            "hourly": {
                "time": timestamps,
                "temperature_2m": [30.0] * 48,
                "relative_humidity_2m": [50] * 48,
                "apparent_temperature": [32.0] * 48,
            },
        }

    def tearDown(self):
        self.temp_dir.cleanup()

    def validate_payload(self, payload):
        raw_dir = self.artifacts_dir / "raw"
        raw_dir.mkdir(exist_ok=True)

        raw_path = "raw/response.json"
        raw_file = self.artifacts_dir / raw_path

        raw_file.write_text(
            json.dumps(payload),
            encoding="utf-8",
        )

        response = ArchivedResponse(
            url="https://api.open-meteo.com/v1/forecast",
            params={},
            attempt=1,
            response_status=200,
            retrieved_at_utc=self.reference_hour,
            raw_path=raw_path,
            raw_sha256="test-hash",
            metadata_path="metadata.json",
            content_type="application/json",
            content_encoding=None,
        )

        return validate_envelope(
            response,
            self.expected_city,
            self.reference_hour,
            self.artifacts_dir,
        )

    def test_valid_envelope(self):
        result = self.validate_payload(self.payload)

        self.assertIsInstance(result, ValidEnvelope)
        self.assertEqual(result.city_id, 104515)
        self.assertEqual(len(result.timestamps_utc), 48)

    def test_missing_array(self):
        payload = json.loads(json.dumps(self.payload))
        del payload["hourly"]["relative_humidity_2m"]

        with self.assertRaises(EnvelopeError):
            self.validate_payload(payload)

    def test_wrong_units(self):
        payload = json.loads(json.dumps(self.payload))
        payload["hourly_units"]["temperature_2m"] = "°F"

        with self.assertRaises(EnvelopeError) as context:
            self.validate_payload(payload)

        self.assertEqual(context.exception.code, "wrong_unit")

    def test_timestamp_gap(self):
        payload = json.loads(json.dumps(self.payload))
        payload["hourly"]["time"][10] += 7200

        with self.assertRaises(EnvelopeError):
            self.validate_payload(payload)

    def test_null_value_is_allowed_structurally(self):
        payload = json.loads(json.dumps(self.payload))
        payload["hourly"]["temperature_2m"][5] = None

        result = self.validate_payload(payload)

        self.assertIsInstance(result, ValidEnvelope)

    def test_integer_humidity_is_allowed_structurally(self):
        payload = json.loads(json.dumps(self.payload))
        payload["hourly"]["relative_humidity_2m"][0] = 60

        result = self.validate_payload(payload)

        self.assertIsInstance(result, ValidEnvelope)


if __name__ == "__main__":
    unittest.main()