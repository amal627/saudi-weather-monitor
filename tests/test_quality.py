import json
import hashlib
import tempfile
import unittest

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from weather_project.quality import (
    ValueCell,
    ValueCellInput,
    export_json_schemas,
    flatten_cells,
    validate_cells,
    write_jsonl_atomic,
)
from weather_project.settings import Settings


RETRIEVED_AT = datetime(2026, 11, 18, 9, 37, tzinfo=timezone.utc)


class TestValueCellQuality(unittest.TestCase):

    def make_cell(self, value, variable_id=2, *, city_id=104515, unit="%"):
        return ValueCell(
            value=value,
            city_id=city_id,
            variable_id=variable_id,
            unit=unit,
            retrieved_at_utc=RETRIEVED_AT,
            raw_path="raw/response.json",
            raw_sha256="a" * 64,
            json_pointer="/hourly/relative_humidity_2m/0",
            run_id="test-run-001",
            valid_at_utc=datetime(
                2026, 11, 18, 10, 0, tzinfo=timezone.utc
            ),
        )

    def test_valid_humidity(self):
        cell = self.make_cell(75)
        self.assertEqual(cell.value, 75.0)

    def test_reject_unknown_city(self):
        with self.assertRaisesRegex(ValueError, "invalid_city_id"):
            self.make_cell(75, city_id=999999)

    def test_reject_wrong_unit(self):
        with self.assertRaisesRegex(ValueError, "wrong_unit"):
            self.make_cell(75, unit="C")

    def test_reject_boolean(self):
        with self.assertRaises(ValueError):
            self.make_cell(True)

    def test_reject_text(self):
        with self.assertRaises(ValueError):
            self.make_cell("75")

    def test_reject_null(self):
        with self.assertRaises(ValueError):
            self.make_cell(None)

    def test_reject_non_finite(self):
        with self.assertRaises(ValueError):
            self.make_cell(float("nan"))

    def test_reject_humidity_above_100(self):
        with self.assertRaises(ValueError):
            self.make_cell(150)

    def test_reject_negative_humidity(self):
        with self.assertRaises(ValueError):
            self.make_cell(-5)


class TestQuarantineIsolation(unittest.TestCase):

    def make_settings(self, directory, mode):
        return Settings(
            http_connect_timeout_seconds=5,
            http_read_timeout_seconds=20,
            max_http_attempts=3,
            api_internal_hourly_budget=60,
            api_internal_daily_budget=500,
            forecast_hours=48,
            forecast_variables=(
                "temperature_2m",
                "relative_humidity_2m",
                "apparent_temperature",
            ),
            artifacts_dir=Path(directory),
            run_mode=mode,
        )

    def make_record(self, is_test=True):
        item = ValueCellInput(
            run_id="test-run-001",
            is_test=is_test,
            city_id=104515,
            variable_id=2,
            valid_at_utc=datetime(
                2026, 11, 18, 10, 0, tzinfo=timezone.utc
            ),
            raw_value=150,
            unit="%",
            retrieved_at_utc=RETRIEVED_AT,
            raw_path="raw/response.json",
            raw_sha256="a" * 64,
            json_pointer="/hourly/relative_humidity_2m/0",
        )

        return validate_cells([item])["quarantine"]

    def test_validate_cells_quarantines_invalid_humidity(self):
        valid_item = ValueCellInput(
            run_id="test-run-001",
            is_test=True,
            city_id=104515,
            variable_id=2,
            valid_at_utc=datetime(
                2026, 11, 18, 10, 0, tzinfo=timezone.utc
            ),
            raw_value=75,
            unit="%",
            retrieved_at_utc=RETRIEVED_AT,
            raw_path="raw/response.json",
            raw_sha256="a" * 64,
            json_pointer="/hourly/relative_humidity_2m/0",
        )

        invalid_item = ValueCellInput(
            run_id="test-run-001",
            is_test=True,
            city_id=104515,
            variable_id=2,
            valid_at_utc=datetime(
                2026, 11, 18, 11, 0, tzinfo=timezone.utc
            ),
            raw_value=150,
            unit="%",
            retrieved_at_utc=RETRIEVED_AT,
            raw_path="raw/response.json",
            raw_sha256="a" * 64,
            json_pointer="/hourly/relative_humidity_2m/1",
        )

        result = validate_cells([valid_item, invalid_item])

        self.assertEqual(len(result["accepted"]), 1)
        self.assertEqual(len(result["quarantine"]), 1)
        accepted = result["accepted"][0]
        self.assertEqual(accepted.value, 75.0)
        for field in (
            "run_id", "unit", "retrieved_at_utc", "raw_path", "raw_sha256",
            "json_pointer",
        ):
            with self.subTest(field=field):
                self.assertEqual(getattr(accepted, field), getattr(valid_item, field))

        rejected = result["quarantine"][0]
        self.assertEqual(rejected.raw_value, 150)
        self.assertEqual(
            rejected.error_code,
            "humidity_out_of_range",
        )

        self.assertEqual(
            result["counts"],
            {"accepted": 1, "quarantined": 1},
        )

    def test_test_data_cannot_be_written_to_production(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = self.make_settings(directory, "production")
            records = self.make_record(is_test=True)

            with self.assertRaises(ValueError):
                write_jsonl_atomic(
                    records,
                    settings,
                    run_id="test-run-001",
                    is_test=True,
                )

    def test_production_rejection_happens_before_any_write(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifacts_dir = root / "artifacts" / "production"
            settings = self.make_settings(artifacts_dir, "production")
            records = self.make_record(is_test=True)

            with self.assertRaisesRegex(ValueError, "Test/production mode mismatch"):
                write_jsonl_atomic(
                    records,
                    settings,
                    run_id="test-run-001",
                    is_test=True,
                )

            self.assertFalse(artifacts_dir.exists())
            self.assertEqual(list(root.iterdir()), [])

    def test_production_data_cannot_be_written_to_test(self):
        with tempfile.TemporaryDirectory() as directory:
            test_directory = Path(directory) / "test"
            test_directory.mkdir()

            settings = self.make_settings(test_directory, "test")
            records = self.make_record(is_test=False)

            with self.assertRaises(ValueError):
                write_jsonl_atomic(
                    records,
                    settings,
                    run_id="test-run-001",
                    is_test=False,
                )

    def test_quarantine_records_are_saved_to_jsonl(self):
        with tempfile.TemporaryDirectory() as directory:
            test_directory = Path(directory) / "test"
            test_directory.mkdir()

            settings = self.make_settings(test_directory, "test")
            records = self.make_record(is_test=True)

            output_path = write_jsonl_atomic(
                records,
                settings,
                run_id="test-run-001",
                is_test=True,
            )

            self.assertTrue(output_path.exists())

            with output_path.open("r", encoding="utf-8") as file:
                saved_record = json.loads(file.readline())

            self.assertEqual(saved_record["raw_value"], 150)
            self.assertEqual(
                saved_record["error_code"],
                "humidity_out_of_range",
            )
            self.assertEqual(
                saved_record["json_pointer"],
                "/hourly/relative_humidity_2m/0",
            )
            self.assertEqual(saved_record["run_id"], "test-run-001")
            self.assertTrue(saved_record["is_test"])

    def test_quarantine_does_not_modify_raw_file(self):
        with tempfile.TemporaryDirectory() as directory:
            raw_dir = Path(directory) / "raw"
            raw_dir.mkdir()

            raw_file = raw_dir / "response.json"
            original_bytes = b'{"hourly":{"relative_humidity_2m":[150]}}'
            raw_file.write_bytes(original_bytes)

            original_hash = hashlib.sha256(
                raw_file.read_bytes()
            ).hexdigest()

            item = ValueCellInput(
                run_id="test-run-001",
                is_test=True,
                city_id=104515,
                variable_id=2,
                valid_at_utc=datetime(
                    2026, 11, 18, 10, 0, tzinfo=timezone.utc
                ),
                raw_value=150,
                unit="%",
                retrieved_at_utc=RETRIEVED_AT,
                raw_path=str(raw_file),
                raw_sha256=original_hash,
                json_pointer="/hourly/relative_humidity_2m/0",
            )

            result = validate_cells([item])

            artifacts_dir = (
                Path(directory) / "artifacts" / "test"
            )
            artifacts_dir.mkdir(parents=True)

            settings = self.make_settings(
                artifacts_dir,
                "test",
            )

            write_jsonl_atomic(
                result["quarantine"],
                settings,
                run_id="test-run-001",
                is_test=True,
            )

            self.assertEqual(raw_file.read_bytes(), original_bytes)

            final_hash = hashlib.sha256(
                raw_file.read_bytes()
            ).hexdigest()

            self.assertEqual(final_hash, original_hash)

    def test_existing_quarantine_file_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            test_directory = Path(directory) / "test"
            test_directory.mkdir()

            settings = self.make_settings(test_directory, "test")
            records = self.make_record(is_test=True)

            output_path = write_jsonl_atomic(
                records,
                settings,
                run_id="test-run-001",
                is_test=True,
            )

            original_content = output_path.read_text(
                encoding="utf-8"
            )

            with self.assertRaises(FileExistsError):
                write_jsonl_atomic(
                    records,
                    settings,
                    run_id="test-run-001",
                    is_test=True,
                )

            self.assertEqual(
                output_path.read_text(encoding="utf-8"),
                original_content,
            )


class TestFlattenCells(unittest.TestCase):

    def make_envelope(self):
        timestamps = [
            datetime(2026, 11, 18, 0, 0, tzinfo=timezone.utc)
            + timedelta(hours=i)
            for i in range(48)
        ]

        hourly = SimpleNamespace(
            temperature_2m=[25.0] * 48,
            relative_humidity_2m=[60] * 48,
            apparent_temperature=[27.0] * 48,
        )

        return SimpleNamespace(
            city_id=104515,
            timestamps_utc=timestamps,
            hourly=hourly,
            raw_path="raw/response.json",
            raw_sha256="a" * 64,
        )

    def test_produces_144_cells(self):
        cells = flatten_cells(
            self.make_envelope(),
            run_id="test-run-001",
            is_test=True,
            retrieved_at_utc=RETRIEVED_AT,
        )

        self.assertEqual(len(cells), 144)

    def test_preserves_provenance(self):
        cells = flatten_cells(
            self.make_envelope(),
            run_id="test-run-001",
            is_test=True,
            retrieved_at_utc=RETRIEVED_AT,
        )

        cell = cells[0]

        self.assertEqual(cell.run_id, "test-run-001")
        self.assertTrue(cell.is_test)
        self.assertEqual(cell.raw_path, "raw/response.json")
        self.assertEqual(cell.raw_sha256, "a" * 64)
        self.assertEqual(cell.retrieved_at_utc, RETRIEVED_AT)
        self.assertEqual(cell.unit, "°C")
        self.assertEqual(cells[48].unit, "%")

    def test_json_pointers_are_correct(self):
        cells = flatten_cells(
            self.make_envelope(),
            run_id="test-run-001",
            is_test=True,
            retrieved_at_utc=RETRIEVED_AT,
        )

        self.assertEqual(
            cells[0].json_pointer,
            "/hourly/temperature_2m/0",
        )
        self.assertEqual(
            cells[48].json_pointer,
            "/hourly/relative_humidity_2m/0",
        )
        self.assertEqual(
            cells[96].json_pointer,
            "/hourly/apparent_temperature/0",
        )

    def test_variable_ids_are_correct(self):
        cells = flatten_cells(
            self.make_envelope(),
            run_id="test-run-001",
            is_test=True,
            retrieved_at_utc=RETRIEVED_AT,
        )

        self.assertEqual(
            [cell.variable_id for cell in cells],
            [1] * 48 + [2] * 48 + [3] * 48,
        )

    def test_rejects_missing_raw_provenance(self):
        envelope = self.make_envelope()
        envelope.raw_path = None

        with self.assertRaises(ValueError):
            flatten_cells(
                envelope,
                run_id="test-run-001",
                is_test=True,
                retrieved_at_utc=RETRIEVED_AT,
            )

    def test_rejects_mismatched_array_length(self):
        envelope = self.make_envelope()
        envelope.hourly.relative_humidity_2m = [60] * 47

        with self.assertRaises(ValueError):
            flatten_cells(
                envelope,
                run_id="test-run-001",
                is_test=True,
                retrieved_at_utc=RETRIEVED_AT,
            )


class TestSchemaExport(unittest.TestCase):

    def test_exports_all_quality_schemas(self):
        with tempfile.TemporaryDirectory() as directory:
            exported = export_json_schemas(Path(directory))

            expected_files = {
                "value-cell.schema.json",
                "value-cell-input.schema.json",
                "quarantine-record.schema.json",
            }

            actual_files = {path.name for path in exported}

            self.assertEqual(actual_files, expected_files)

            for path in exported:
                self.assertTrue(path.exists())

                with path.open("r", encoding="utf-8") as file:
                    schema = json.load(file)

                self.assertIsInstance(schema, dict)
                self.assertIn("properties", schema)


if __name__ == "__main__":
    unittest.main()