import base64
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


_DEFAULT_RETURNED_COORDINATES = object()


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
            latitude=21.4225,
            longitude=39.8262,
        )

        timestamps = [
            int(
                (self.reference_hour + timedelta(hours=i)).timestamp()
            )
            for i in range(48)
        ]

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
                "time": timestamps,
                "temperature_2m": [30.0] * 48,
                "relative_humidity_2m": [50] * 48,
                "apparent_temperature": [32.0] * 48,
            },
        }

    def tearDown(self):
        self.temp_dir.cleanup()

    def validate_payload(
        self,
        payload,
        city=None,
        coordinates=None,
        returned_coordinates=_DEFAULT_RETURNED_COORDINATES,
    ):
        selected_city = city or self.expected_city

        request_coordinates = coordinates or {
            "latitude": 21.4225,
            "longitude": 39.8262,
        }

        response_coordinates = (
            request_coordinates
            if returned_coordinates is _DEFAULT_RETURNED_COORDINATES
            else returned_coordinates
        )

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
            params=request_coordinates,
            attempt=1,
            response_status=200,
            retrieved_at_utc=self.reference_hour,
            raw_path=raw_path,
            raw_sha256="test-hash",
            metadata_path="metadata.json",
            content_type="application/json",
            content_encoding=None,
            requested_coordinates=request_coordinates,
            returned_coordinates=response_coordinates,
        )

        return validate_envelope(
            response,
            selected_city,
            self.reference_hour,
            self.artifacts_dir,
        )

    def assert_envelope_error(self, payload, code, field_path):
        with self.assertRaises(EnvelopeError) as context:
            self.validate_payload(payload)

        self.assertEqual(context.exception.code, code)
        self.assertEqual(context.exception.field_path, field_path)

    def validate_c01_fixture(self, fixture_name):
        fixture_path = (
            Path(__file__).parent
            / "fixtures"
            / "generated"
            / f"{fixture_name}.json"
        )

        with fixture_path.open(encoding="utf-8-sig") as file:
            fixture = json.load(file)

        city = fixture["cities"][0]
        hourly = dict(city["hourly"])

        hourly["time"] = [
            int(
                datetime.fromisoformat(
                    value.replace("Z", "+00:00")
                ).timestamp()
            )
            for value in hourly["time"]
        ]

        units = dict(
            city.get("hourly_units") or fixture["hourly_units"]
        )
        units["time"] = "unixtime"

        payload = {
            "latitude": 0.0,
            "longitude": 0.0,
            "hourly_units": units,
            "hourly": hourly,
        }

        expected_city = SimpleNamespace(
            city_id=city["city_id"],
            name=city["city_name"],
            latitude=0.0,
            longitude=0.0,
        )

        return self.validate_payload(
            payload,
            city=expected_city,
            coordinates={
                "latitude": 0.0,
                "longitude": 0.0,
            },
        )

    def test_valid_envelope(self):
        result = self.validate_payload(self.payload)

        self.assertIsInstance(result, ValidEnvelope)
        self.assertEqual(result.city_id, 104515)
        self.assertEqual(len(result.timestamps_utc), 48)
        self.assertEqual(result.raw_path, "raw/response.json")
        self.assertEqual(result.raw_sha256, "test-hash")

    def test_missing_array(self):
        payload = json.loads(json.dumps(self.payload))
        del payload["hourly"]["relative_humidity_2m"]

        self.assert_envelope_error(
            payload,
            "invalid_envelope_structure",
            "$.hourly.relative_humidity_2m",
        )

    def test_wrong_units(self):
        payload = json.loads(json.dumps(self.payload))
        payload["hourly_units"]["temperature_2m"] = "°F"

        self.assert_envelope_error(
            payload,
            "wrong_unit",
            "$.hourly_units.temperature_2m",
        )

    def test_wrong_time_unit(self):
        payload = json.loads(json.dumps(self.payload))
        payload["hourly_units"]["time"] = "iso8601"

        self.assert_envelope_error(
            payload,
            "wrong_unit",
            "$.hourly_units.time",
        )

    def test_timestamp_gap(self):
        payload = json.loads(json.dumps(self.payload))
        payload["hourly"]["time"][10] += 7200

        self.assert_envelope_error(
            payload,
            "incorrect_forecast_window",
            "$.hourly.time[10]",
        )

    def test_boolean_timestamp(self):
        payload = json.loads(json.dumps(self.payload))
        payload["hourly"]["time"][5] = True

        self.assert_envelope_error(
            payload,
            "invalid_envelope_structure",
            "$.hourly.time",
        )

    def test_out_of_range_timestamp(self):
        payload = json.loads(json.dumps(self.payload))
        payload["hourly"]["time"][10] = 999999999999999999

        self.assert_envelope_error(
            payload,
            "incorrect_forecast_window",
            "$.hourly.time[10]",
        )

    def test_wrong_city_coordinates(self):
        wrong_city = SimpleNamespace(
            city_id=104516,
            name="Jeddah",
            latitude=21.5433,
            longitude=39.1728,
        )

        with self.assertRaises(EnvelopeError) as context:
            self.validate_payload(
                self.payload,
                city=wrong_city,
            )

        self.assertEqual(context.exception.code, "wrong_city")
        self.assertEqual(context.exception.field_path, "$.request")

    def test_returned_coordinates_are_preserved_separately(self):
        returned_coordinates = {
            "latitude": 21.405973,
            "longitude": 39.857143,
        }

        result = self.validate_payload(
            self.payload,
            returned_coordinates=returned_coordinates,
        )

        self.assertIsInstance(result, ValidEnvelope)
        self.assertEqual(
            result.returned_coordinates,
            returned_coordinates,
        )

    def test_missing_returned_coordinates_is_allowed(self):
        payload = dict(self.payload)
        payload.pop("latitude")
        payload.pop("longitude")

        result = self.validate_payload(
            payload,
            returned_coordinates=None,
        )

        self.assertIsNone(result.returned_coordinates)
        self.assertEqual(len(result.timestamps_utc), 48)

    def test_real_makkah_a02_sample(self):
        sample_path = (
            Path(__file__).parent.parent
            / "docs"
            / "evidence"
            / "a02-live-sample.json"
        )

        with sample_path.open(encoding="utf-8-sig") as file:
            sample = json.load(file)

        request = sample["request"]
        response_metadata = sample["response"]

        request_coordinates = request["params"]

        raw_body = base64.b64decode(
            sample["response_body_base64"],
            validate=True,
        )

        raw_dir = self.artifacts_dir / "raw"
        raw_dir.mkdir(exist_ok=True)

        raw_path = "raw/a02-makkah-response.json"
        raw_file = self.artifacts_dir / raw_path
        raw_file.write_bytes(raw_body)

        anchor = datetime.fromisoformat(
            sample["anchor_utc"]
        ).astimezone(timezone.utc)

        makkah = SimpleNamespace(
            city_id=sample["city_id"],
            name=sample["city"],
            latitude=request_coordinates["latitude"],
            longitude=request_coordinates["longitude"],
        )

        archived_response = ArchivedResponse(
            url=request["url"],
            params=request_coordinates,
            attempt=request["attempt"],
            response_status=response_metadata["response_status"],
            retrieved_at_utc=datetime.fromisoformat(
                response_metadata["retrieved_at_utc"]
            ),
            raw_path=raw_path,
            raw_sha256=response_metadata["raw_sha256"],
            metadata_path="a02-live-sample.json",
            content_type=response_metadata["content_type"],
            content_encoding=response_metadata["content_encoding"],
            requested_coordinates=request_coordinates,
            returned_coordinates={
                "latitude": 21.405973,
                "longitude": 39.857143,
            },
        )

        result = validate_envelope(
            archived_response,
            makkah,
            anchor,
            self.artifacts_dir,
        )

        self.assertIsInstance(result, ValidEnvelope)
        self.assertEqual(result.city_id, 104515)
        self.assertEqual(result.city_name, "Makkah")

        self.assertEqual(
            result.returned_coordinates,
            {
                "latitude": 21.405973,
                "longitude": 39.857143,
            },
        )

        self.assertNotEqual(
            result.returned_coordinates["latitude"],
            request_coordinates["latitude"],
        )

        self.assertNotEqual(
            result.returned_coordinates["longitude"],
            request_coordinates["longitude"],
        )

        self.assertEqual(len(result.timestamps_utc), 48)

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

    def test_c01_baseline_fixture(self):
        result = self.validate_c01_fixture("baseline")

        self.assertIsInstance(result, ValidEnvelope)
        self.assertEqual(len(result.timestamps_utc), 48)

    def test_c01_missing_array_fixture(self):
        with self.assertRaises(EnvelopeError) as context:
            self.validate_c01_fixture("missing-array")

        self.assertEqual(
            context.exception.code,
            "invalid_envelope_structure",
        )
        self.assertEqual(
            context.exception.field_path,
            "$.hourly.relative_humidity_2m",
        )

    def test_c01_wrong_units_fixture(self):
        with self.assertRaises(EnvelopeError) as context:
            self.validate_c01_fixture("wrong-units")

        self.assertEqual(
            context.exception.code,
            "wrong_unit",
        )
        self.assertEqual(
            context.exception.field_path,
            "$.hourly_units.temperature_2m",
        )

    def test_c01_timestamp_gap_fixture(self):
        with self.assertRaises(EnvelopeError) as context:
            self.validate_c01_fixture("timestamp-gap")

        self.assertEqual(
            context.exception.code,
            "wrong_array_length",
        )
        self.assertEqual(
            context.exception.field_path,
            "$.hourly.time",
        )


if __name__ == "__main__":
    unittest.main()