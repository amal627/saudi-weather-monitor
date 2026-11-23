"""Test city selection and reuse of the completed city bootstrap."""

import json
import unittest
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from weather_project.bootstrap import bootstrap_cities
from weather_project.geocoding import CityLookupError, CitySpec, select_city
from weather_project.settings import load_settings


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def candidate(city_id=104515, **changes):
    return {
        "id": city_id,
        "name": "Makkah",
        "country_code": "SA",
        "feature_code": "PPLA",
        "latitude": 21.43,
        "longitude": 39.83,
        "timezone": "Asia/Riyadh",
        **changes,
    }


class CitySelectionTests(unittest.TestCase):
    city = CitySpec(104515, "Makkah", "Mecca")

    def test_accepts_matching_sa_populated_place(self):
        city, decisions = select_city(self.city, {"results": [candidate()]})

        self.assertEqual(city.city_id, self.city.city_id)
        self.assertEqual(city.country_code, "SA")
        self.assertEqual(city.feature_code, "PPLA")
        self.assertTrue(decisions[0]["selected"])

    def assert_rejected(self, invalid, reason):
        city, decisions = select_city(
            self.city, {"results": [invalid, candidate()]}
        )

        self.assertEqual(city.json_pointer, "/results/1")
        self.assertEqual(decisions[0]["reason"], reason)
        self.assertFalse(decisions[0]["selected"])

    def test_rejects_airport(self):
        self.assert_rejected(candidate(feature_code="AIRP"), "not_a_populated_place")

    def test_rejects_wrong_country(self):
        self.assert_rejected(candidate(country_code="AE"), "wrong_country")

    def test_rejects_wrong_id(self):
        self.assert_rejected(candidate(city_id=999999), "wrong_city_id")

    def test_rejects_no_matching_results(self):
        with self.assertRaisesRegex(CityLookupError, "got 0"):
            select_city(self.city, {"results": []})

    def test_rejects_multiple_matching_results(self):
        with self.assertRaisesRegex(CityLookupError, "got 2"):
            select_city(self.city, {"results": [candidate(), candidate()]})


class CityCacheTests(unittest.TestCase):
    def test_second_bootstrap_makes_no_http_requests(self):
        city_ids = (104515, 105343, 108410, 110336)
        stored_rows = []
        conn = Mock(autocommit=True, closed=False)
        conn.transaction.return_value = nullcontext()
        conn.execute.return_value.fetchone.side_effect = [
            ("swm_test",), (True,), ("swm_test",), (True,),
        ]
        conn.execute.return_value.fetchall.side_effect = lambda: list(stored_rows)

        def save_city(connection, city, response, run_id):
            stored_rows.append((
                city.city_id, city.name, city.country_code, city.feature_code,
                run_id, "bootstrap", "published", True,
            ))

        session = Mock()
        session.get.side_effect = [
            nullcontext(SimpleNamespace(
                status_code=200,
                content=json.dumps({"results": [candidate(city_id)]}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            ))
            for city_id in city_ids
        ]

        with TemporaryDirectory() as folder:
            settings = load_settings({"RUN_MODE": "test", "ARTIFACTS_DIR": folder})
            with (
                patch("weather_project.bootstrap.ensure_city_schema"),
                patch("weather_project.bootstrap.start_city_bootstrap", return_value=1),
                patch("weather_project.bootstrap.insert_city_reference", side_effect=save_city),
            ):
                first = bootstrap_cities(conn, settings, PROJECT_ROOT, "test", session=session)
                self.assertEqual(first["status"], "published")
                self.assertEqual(first["inserted_city_count"], 4)
                self.assertEqual(session.get.call_count, 4)

                second = bootstrap_cities(conn, settings, PROJECT_ROOT, "test", session=session)
                self.assertEqual(second["status"], "cached")
                self.assertEqual(second["request_count"], 0)
                self.assertEqual(second["city_ids"], list(city_ids))
                self.assertEqual(session.get.call_count, 4)
