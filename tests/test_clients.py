"""Test collector retries, request budgets, and attempt archives."""

import hashlib
import json
import unittest
from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock

import requests
from requests.structures import CaseInsensitiveDict

from weather_project.clients import RequestDeferred, RequestFailed, fetch_city_forecast
from weather_project.settings import load_settings


class FakeClock:
    def __init__(self):
        self.current = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.waits = []

    def now(self):
        return self.current

    def wait(self, seconds):
        self.waits.append(seconds)
        self.current += timedelta(seconds=seconds)


def mock_response(status, body, headers=None):
    return nullcontext(SimpleNamespace(
        status_code=status,
        content=body,
        headers=CaseInsensitiveDict(headers or {}),
    ))


class CollectorClientTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(prefix="a02-client-test-")
        self.addCleanup(folder.cleanup)
        self.settings = load_settings({
            "RUN_MODE": "test",
            "ARTIFACTS_DIR": folder.name,
        })
        self.clock = FakeClock()
        self.anchor = self.clock.now()
        self.city = SimpleNamespace(
            city_id=104515,
            latitude=21.42,
            longitude=39.83,
        )

    def fetch(self, session, run_id, settings=None):
        return fetch_city_forecast(
            self.city,
            self.anchor,
            run_id,
            self.settings if settings is None else settings,
            session=session,
            clock=self.clock.now,
            wait=self.clock.wait,
        )

    def archive_records(self):
        paths = sorted(self.settings.artifacts_dir.rglob("response-meta.json"))
        return [json.loads(path.read_text(encoding="utf-8")) for path in paths]

    def test_503_then_success_archives_both_attempts(self):
        session = Mock(spec=requests.Session)
        first_body = b"Service unavailable\n"
        final_body = b'{ "latitude": 21.39, "longitude": 39.81, "hourly": {} }\n'
        requested = {"latitude": 21.42, "longitude": 39.83}
        returned = {"latitude": 21.39, "longitude": 39.81}
        session.get.side_effect = [
            mock_response(503, first_body),
            mock_response(200, final_body, {"Content-Type": "application/json"}),
        ]

        result = self.fetch(session, "retry-503")

        self.assertEqual(session.get.call_count, 2)
        self.assertEqual(self.clock.waits, [1])
        self.assertEqual(result.attempt, 2)
        self.assertEqual(result.content_type, "application/json")
        self.assertEqual(result.requested_coordinates, requested)
        self.assertEqual(result.returned_coordinates, returned)
        request = session.get.call_args_list[0].kwargs
        self.assertEqual(request["timeout"], (5, 20))
        self.assertFalse(request["allow_redirects"])
        self.assertEqual(request["params"]["start_hour"], "2026-01-01T00:00")
        self.assertEqual(request["params"]["end_hour"], "2026-01-02T23:00")
        self.assertEqual(request["params"]["timeformat"], "unixtime")

        records = self.archive_records()
        self.assertEqual([r["response_status"] for r in records], [503, 200])
        self.assertEqual(records[0]["requested_coordinates"], requested)
        self.assertIsNone(records[0]["returned_coordinates"])
        self.assertEqual(records[1]["returned_coordinates"], returned)
        for record, original in zip(records, [first_body, final_body]):
            saved = (self.settings.artifacts_dir / record["raw_path"]).read_bytes()
            self.assertEqual(saved, original)
            self.assertEqual(record["raw_sha256"], hashlib.sha256(saved).hexdigest())

    def test_timeout_stops_after_three_attempts(self):
        session = Mock(spec=requests.Session)
        session.get.side_effect = requests.exceptions.Timeout()

        with self.assertRaises(RequestFailed) as caught:
            self.fetch(session, "timeout")

        self.assertNotIsInstance(caught.exception, RequestDeferred)
        self.assertEqual(session.get.call_count, 3)
        self.assertEqual(self.clock.waits, [1, 2])
        records = self.archive_records()
        self.assertEqual(len(records), 3)
        for record in records:
            self.assertEqual(record["error_type"], "timeout")
            self.assertEqual(record["requested_coordinates"], {"latitude": 21.42, "longitude": 39.83})
            self.assertIsNone(record["returned_coordinates"])
            for key in ("response_status", "raw_path", "raw_sha256"):
                self.assertIsNone(record[key])
        self.assertEqual(list(self.settings.artifacts_dir.rglob("response.bin")), [])

    def test_400_is_archived_without_retry(self):
        session = Mock(spec=requests.Session)
        session.get.return_value = mock_response(400, b"Bad request")

        with self.assertRaisesRegex(RequestFailed, "HTTP 400"):
            self.fetch(session, "bad-request")

        self.assertEqual(session.get.call_count, 1)
        self.assertEqual(self.clock.waits, [])
        self.assertEqual(self.archive_records()[0]["response_status"], 400)

    def test_short_retry_after_waits_and_retries(self):
        session = Mock(spec=requests.Session)
        session.get.side_effect = [
            mock_response(429, b"Wait", {"Retry-After": "2"}),
            mock_response(200, b"{}"),
        ]

        result = self.fetch(session, "short-retry-after")

        self.assertEqual(self.clock.waits, [2.0])
        self.assertEqual(session.get.call_count, 2)
        self.assertEqual(result.response_status, 200)
        self.assertEqual(self.archive_records()[0]["retry_after"], "2")

    def test_long_retry_after_persists_for_a_new_client(self):
        session = Mock(spec=requests.Session)
        resume = self.anchor + timedelta(minutes=2)
        session.get.return_value = mock_response(
            429, b"Wait", {"Retry-After": format_datetime(resume, usegmt=True)}
        )

        with self.assertRaises(RequestDeferred) as first:
            self.fetch(session, "long-retry-after")
        self.assertEqual(first.exception.next_allowed_at, resume)
        self.assertEqual(session.get.call_count, 1)
        self.assertEqual(self.clock.waits, [])

        new_session = Mock(spec=requests.Session)
        with self.assertRaises(RequestDeferred) as second:
            self.fetch(new_session, "after-restart")
        self.assertEqual(second.exception.next_allowed_at, resume)
        new_session.get.assert_not_called()

    def test_failed_request_counts_toward_hourly_budget(self):
        settings = replace(self.settings, api_internal_hourly_budget=1)
        session = Mock(spec=requests.Session)
        session.get.return_value = mock_response(400, b"Bad request")

        with self.assertRaisesRegex(RequestFailed, "HTTP 400"):
            self.fetch(session, "hour-budget-first", settings)
        with self.assertRaises(RequestDeferred) as second:
            self.fetch(session, "hour-budget-second", settings)

        self.assertEqual(second.exception.next_allowed_at, self.anchor + timedelta(hours=1))
        self.assertEqual(session.get.call_count, 1)

    def test_daily_budget_survives_an_hourly_window_change(self):
        settings = replace(self.settings, api_internal_daily_budget=1)
        session = Mock(spec=requests.Session)
        session.get.return_value = mock_response(200, b"{}")
        self.fetch(session, "day-budget-first", settings)

        self.clock.current += timedelta(hours=1)
        with self.assertRaises(RequestDeferred) as second:
            self.fetch(session, "day-budget-second", settings)

        self.assertEqual(second.exception.next_allowed_at, self.anchor + timedelta(days=1))
        self.assertEqual(session.get.call_count, 1)
