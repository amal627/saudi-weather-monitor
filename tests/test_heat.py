"""D04 unit tests: no network, no database.

Rows have the exact column names of B06's v_city_summary. Expected values
are written by hand from the guide's manual table (+1..+12 = 35,
+13..+24 = 41, threshold 40 -> 12 hours, first exceedance at anchor+13h),
not recomputed with the application's algorithm.
"""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))

from heat import (  # noqa: E402
    COMPLETE, DELAYED, FRESH, INCOMPLETE, NO_DATA, NO_THRESHOLD, STALE,
    HeatContractError, build_heat_view, build_hourly_ranks, build_publication_coverage,
    dense_rank_desc, to_display_time,
)

ANCHOR = datetime(2026, 1, 1, tzinfo=timezone.utc)  # synthetic test anchor
RUN = {"run_id": 2, "status": "published", "reference_hour": ANCHOR,
       "published_at": ANCHOR + timedelta(minutes=2)}
NAMES = {104515: "Makkah", 105343: "Jeddah", 108410: "Riyadh", 110336: "Dammam"}
WEATHER = [{"retrieved_at": ANCHOR + timedelta(minutes=1)}]
NOW = ANCHOR + timedelta(minutes=20)


def row(city_id, hours=24, hot=0, first=None, max_c=35.0, rank=None, threshold=Decimal("40.0")):
    return {
        "city_id": city_id, "city_name": NAMES[city_id], "run_id": 2, "reference_hour": ANCHOR,
        "threshold_c": threshold, "expected_hours": 24, "available_hours": hours,
        "coverage_ratio": Decimal(hours) / Decimal(24), "coverage_complete": hours == 24,
        "threshold_available": threshold is not None, "hot_hours": hot,
        "first_exceedance": first, "max_temperature": max_c,
        "max_temperature_status": "complete" if hours == 24 else ("missing" if hours == 0 else "partial"),
        "comparable_cities": None, "city_rank": rank,
    }


def complete_rows():
    """Scratch-DB scenario: Riyadh 12 h from +13h, Makkah 3 h from +1h, others 0."""
    return [
        row(104515, hot=3, first=ANCHOR + timedelta(hours=1), max_c=41.0, rank=2),
        row(105343, rank=3),
        row(108410, hot=12, first=ANCHOR + timedelta(hours=13), max_c=41.0, rank=1),
        row(110336, rank=3),
    ]


def incomplete_rows():
    rows = complete_rows()
    rows[0] = row(104515, hours=23, hot=None, first=None, max_c=41.0)
    for r in rows:
        r["city_rank"] = None
    return rows


class HeatViewTests(unittest.TestCase):
    def test_fixture_gives_12_hours_first_at_anchor_plus_13h(self):
        view = build_heat_view(RUN, complete_rows(), WEATHER, NOW)
        riyadh = next(c for c in view.cities if c.city_name == "Riyadh")
        self.assertEqual(riyadh.coverage_status, COMPLETE)
        self.assertEqual(riyadh.hot_hours, 12)
        self.assertEqual(riyadh.first_exceedance_utc, ANCHOR + timedelta(hours=13))
        self.assertEqual([c.city_name for c in view.cities], ["Riyadh", "Makkah", "Jeddah", "Dammam"])
        self.assertEqual([c.rank for c in view.cities], [1, 2, 3, 3])
        self.assertEqual({c.city_name for c in view.alert_cities}, {"Riyadh", "Makkah"})
        self.assertEqual(view.threshold_c, 40.0)
        self.assertEqual(view.warnings, ())

    def test_display_time_is_riyadh(self):
        # 13:00Z must display as 4 PM local (DQ-03), not 1 PM.
        self.assertEqual(to_display_time(ANCHOR + timedelta(hours=13)), "2026-01-01 04:00 PM")

    def test_missing_reading_is_incomplete_not_zero(self):
        view = build_heat_view(RUN, incomplete_rows(), WEATHER, NOW)
        makkah = next(c for c in view.cities if c.city_name == "Makkah")
        self.assertEqual(makkah.coverage_status, INCOMPLETE)
        self.assertIsNone(makkah.hot_hours)
        self.assertIsNone(makkah.first_exceedance_utc)
        self.assertTrue(makkah.max_is_partial)
        self.assertTrue(makkah.partial_exceeds)
        self.assertFalse(makkah.is_alert)
        self.assertFalse(view.rank_available)
        self.assertEqual([c.city_name for c in view.alert_cities], ["Riyadh"])

    def test_view_leaking_hours_for_incomplete_city_is_ignored(self):
        rows = incomplete_rows()
        rows[0]["hot_hours"] = 3
        view = build_heat_view(RUN, rows, WEATHER, NOW)
        self.assertIsNone(view.cities[0].hot_hours)
        self.assertEqual(len(view.warnings), 1)

    def test_city_missing_from_view_is_no_data(self):
        rows = [r for r in incomplete_rows() if r["city_id"] != 110336]
        view = build_heat_view(RUN, rows, WEATHER, NOW)
        dammam = next(c for c in view.cities if c.city_id == 110336)
        self.assertEqual(dammam.coverage_status, NO_DATA)
        self.assertEqual(len(view.cities), 4)

    def test_missing_threshold(self):
        rows = [row(c, hot=None, threshold=None) for c in NAMES]
        view = build_heat_view(RUN, rows, WEATHER, NOW)
        self.assertIsNone(view.threshold_c)
        self.assertTrue(all(c.coverage_status == NO_THRESHOLD for c in view.cities))
        self.assertEqual(view.alert_cities, ())
        self.assertFalse(view.rank_available)

    def test_dense_rank_ties(self):
        self.assertEqual(dense_rank_desc({1: 12, 2: 12, 3: 5, 4: 0}), {1: 1, 2: 1, 3: 2, 4: 3})

    def test_rank_must_match_hot_hours(self):
        rows = complete_rows()
        rows[1]["city_rank"] = 2  # Jeddah 0 h cannot share rank 2 with Makkah 3 h
        with self.assertRaises(HeatContractError):
            build_heat_view(RUN, rows, WEATHER, NOW)

    def test_rank_hidden_when_incomplete(self):
        rows = incomplete_rows()
        rows[2]["city_rank"] = 1
        with self.assertRaises(HeatContractError):
            build_heat_view(RUN, rows, WEATHER, NOW)

    def test_humidity_quarantine_does_not_change_heat(self):
        view = build_heat_view(dict(RUN, status="published_with_quarantine"),
                               complete_rows(), WEATHER, NOW)
        self.assertTrue(view.all_complete)
        self.assertTrue(view.rank_available)

    def test_rows_from_another_run_rejected(self):
        rows = complete_rows()
        rows[0]["run_id"] = 3
        with self.assertRaises(HeatContractError):
            build_heat_view(RUN, rows, WEATHER, NOW)

    def test_unpublished_run_rejected(self):
        with self.assertRaises(HeatContractError):
            build_heat_view(dict(RUN, status="running"), complete_rows(), WEATHER, NOW)

    def test_inconsistent_complete_rows_rejected(self):
        bad = [
            row(108410, hot=0, first=ANCHOR + timedelta(hours=1), rank=3),
            row(108410, hot=12, first=None, max_c=41.0, rank=1),
            row(108410, hot=12, first=ANCHOR, max_c=41.0, rank=1),  # anchor hour is excluded
            row(108410, hot=0, max_c=41.0, rank=3),
            row(108410, hot=25, first=ANCHOR + timedelta(hours=1), max_c=41.0, rank=1),
        ]
        for case in bad:
            rows = complete_rows()
            rows[2] = case
            with self.subTest(case=case), self.assertRaises(HeatContractError):
                build_heat_view(RUN, rows, WEATHER, NOW)

    def test_freshness_bands(self):
        retrieved = ANCHOR + timedelta(minutes=1)
        for age, expected in [(timedelta(minutes=30), FRESH), (timedelta(minutes=90), FRESH),
                              (timedelta(hours=2), DELAYED), (timedelta(hours=5), STALE)]:
            with self.subTest(age=age):
                view = build_heat_view(RUN, complete_rows(), WEATHER, retrieved + age)
                self.assertEqual(view.freshness_status, expected)
                self.assertEqual(view.freshness_age, age)

    def test_freshness_falls_back_to_published_at(self):
        view = build_heat_view(RUN, complete_rows(), [], NOW)
        self.assertEqual(view.last_retrieved_utc, RUN["published_at"])


CITY_IDS = (104515, 105343, 108410, 110336)
RUN_COUNTED = dict(RUN, expected_cells=576, accepted_cells=576, rejected_cells=0)


def hourly_rows(values_by_hour, variable_id=1, ranks=None):
    """values_by_hour: {offset: {city_id: value}}; ranks computed by hand per test."""
    rows = []
    for offset, values in values_by_hour.items():
        complete = len(values) == 4
        for cid, value in values.items():
            rank = (ranks or {}).get((offset, cid)) if complete else None
            rows.append({"run_id": 2, "city_id": cid, "city_name": NAMES[cid],
                         "variable_id": variable_id, "valid_at": ANCHOR + timedelta(hours=offset),
                         "value": value, "city_rank": rank, "ranking_coverage": len(values),
                         "ranking_complete": complete})
    return rows


def weather_rows(skip=()):
    """Full 4 x 48 x 3 grid minus the (city_id, variable_id, offset) cells in skip."""
    return [{"city_id": cid, "city_name": NAMES[cid], "variable_id": vid,
             "valid_at": ANCHOR + timedelta(hours=h), "retrieved_at": ANCHOR}
            for cid in CITY_IDS for vid in (1, 2, 3) for h in range(48)
            if (cid, vid, h) not in skip]


class HourlyRankTests(unittest.TestCase):
    # Hand-written ranks: Riyadh 41 > Makkah 36 > Jeddah 34 = Dammam 34.
    VALUES = {13: {108410: 41.0, 104515: 36.0, 105343: 34.0, 110336: 34.0}}
    RANKS = {(13, 108410): 1, (13, 104515): 2, (13, 105343): 3, (13, 110336): 3}

    def test_rank_shown_for_complete_hour_with_tie(self):
        hours = build_hourly_ranks(RUN, hourly_rows(self.VALUES, ranks=self.RANKS), 1)
        self.assertEqual(len(hours), 48)
        self.assertEqual(hours[13].ranks, {108410: 1, 104515: 2, 105343: 3, 110336: 3})
        self.assertTrue(hours[13].complete)

    def test_rank_hidden_when_a_city_is_missing(self):
        values = {5: {108410: 35.0, 105343: 35.0, 110336: 35.0}}  # Makkah missing
        hours = build_hourly_ranks(RUN, hourly_rows(values), 1)
        self.assertEqual(hours[5].cities_present, 3)
        self.assertEqual(hours[5].ranks, {})
        self.assertEqual(hours[0].cities_present, 0)  # hour with no rows still listed

    def test_wrong_rank_rejected(self):
        ranks = dict(self.RANKS)
        ranks[(13, 110336)] = 4  # tie must share rank 3
        with self.assertRaises(HeatContractError):
            build_hourly_ranks(RUN, hourly_rows(self.VALUES, ranks=ranks), 1)

    def test_rank_with_three_cities_rejected(self):
        rows = hourly_rows({5: {108410: 35.0, 105343: 35.0, 110336: 35.0}})
        rows[0]["city_rank"] = 1
        with self.assertRaises(HeatContractError):
            build_hourly_ranks(RUN, rows, 1)

    def test_other_variable_ignored_and_other_run_rejected(self):
        rows = hourly_rows(self.VALUES, variable_id=2, ranks=self.RANKS)
        self.assertTrue(all(h.cities_present == 0 for h in build_hourly_ranks(RUN, rows, 1)))
        rows[0]["run_id"] = 3
        with self.assertRaises(HeatContractError):
            build_hourly_ranks(RUN, rows, 2)


class PublicationCoverageTests(unittest.TestCase):
    def test_complete_publication(self):
        cov = build_publication_coverage(RUN_COUNTED, weather_rows())
        self.assertEqual(cov.snapshot_cells, 576)
        self.assertEqual([v.cells for v in cov.variables], [192, 192, 192])
        self.assertEqual(cov.warnings, ())

    def test_t06_humidity_quarantine(self):
        run = dict(RUN, status="published_with_quarantine",
                   expected_cells=576, accepted_cells=575, rejected_cells=1)
        cov = build_publication_coverage(run, weather_rows(skip={(104515, 2, 7)}))
        self.assertEqual(cov.snapshot_cells, 575)
        self.assertEqual([v.cells for v in cov.variables], [192, 191, 192])
        self.assertEqual(cov.variables[1].missing, (("Makkah", ANCHOR + timedelta(hours=7)),))
        self.assertEqual(to_display_time(cov.variables[1].missing[0][1]), "2026-01-01 10:00 AM")
        self.assertEqual(cov.warnings, ())

    def test_counter_mismatch_is_reported(self):
        cov = build_publication_coverage(RUN_COUNTED, weather_rows(skip={(104515, 1, 5)}))
        self.assertEqual(len(cov.warnings), 2)  # accepted != snapshot, missing != rejected


if __name__ == "__main__":
    unittest.main()
