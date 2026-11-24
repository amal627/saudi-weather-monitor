"""B06 / T12 analytical correctness on isolated PostgreSQL."""

import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import psycopg
import pytest
from psycopg.types.json import Jsonb


ROOT = Path(__file__).resolve().parents[1]
ANCHOR = datetime(2026, 1, 1, tzinfo=timezone.utc)
CITY_IDS = (104515, 105343, 108410, 110336)


@pytest.fixture
def analytics_db():
    if os.getenv("SWM_B06_INTEGRATION") != "1":
        pytest.skip("B06 requires explicit integration opt-in")

    with psycopg.connect(
        host="127.0.0.1",
        port=55435,
        dbname="swm_test",
        user="b06_admin",
        password=os.environ["SWM_B06_TEST_PASSWORD"],
        autocommit=False,
    ) as conn:
        assert conn.execute(
            "SELECT current_database(), current_user"
        ).fetchone() == ("swm_test", "b06_admin")

        for table in ("cities", "ingestion_runs", "weather_values"):
            assert conn.execute(
                f"SELECT COUNT(*) FROM public.{table}"
            ).fetchone()[0] == 0

        conn.execute("SET LOCAL TIME ZONE 'UTC'")

        server_version = int(
            conn.execute("SHOW server_version_num").fetchone()[0]
        )

        assert 170000 <= server_version < 180000, (
            f"B06 requires PostgreSQL 17, got {server_version}"
        )

        sql = (ROOT / "sql/003_views.sql").read_text(
            encoding="utf-8"
        )

        # Test-only adaptation; never write this to production SQL.
        assert sql.count("is_test = FALSE") == 3
        conn.execute(
            sql.replace("is_test = FALSE", "is_test = TRUE")
        )

        for city_id, name in zip(
            CITY_IDS, ("Makkah", "Jeddah", "Riyadh", "Dammam")
        ):
            conn.execute("""
                INSERT INTO public.cities (
                    city_id, name, latitude, longitude,
                    timezone, country_code, feature_code,
                    admin_region, source_record
                )
                VALUES (
                    %s, %s, 21.0, 39.0,
                    'Asia/Riyadh', 'SA', 'PPL',
                    'Synthetic', %s
                )
            """, (city_id, name, Jsonb({"synthetic": True})))

        try:
            yield conn
        finally:
            conn.rollback()


def create_run(conn, threshold=40, minute=5,
               status="published", kind="forecast"):
    started = ANCHOR + timedelta(minutes=minute)

    snapshot = (
        {} if threshold is None
        else {"alert_threshold_c": threshold}
    )

    return conn.execute("""
        INSERT INTO public.ingestion_runs (
            kind, is_test, status, reference_hour,
            started_at, finished_at, published_at,
            code_revision, config_snapshot, expected_cells
        )
        VALUES (
            %s, TRUE, %s, %s, %s, %s, %s,
            'b06-synthetic', %s, 576
        )
        RETURNING run_id
    """, (
        kind, status, ANCHOR, started, started,
        started if status in (
            "published", "published_with_quarantine"
        ) else None,
        Jsonb(snapshot),
    )).fetchone()[0]


def add_value(conn, run_id, city_id, hour, value,
              variable_id=1):
    valid_at = ANCHOR + timedelta(hours=hour)
    unit = "%" if variable_id == 2 else "°C"

    conn.execute("""
        INSERT INTO public.weather_values (
            city_id, variable_id, valid_at, value, unit,
            retrieved_at, raw_path, raw_sha256, json_pointer,
            first_seen_run_id, last_seen_run_id,
            last_changed_run_id,
            first_seen_at, last_seen_at, last_changed_at
        )
        VALUES (
            %s, %s, %s, %s, %s,
            %s, %s, %s, %s,
            %s, %s, %s,
            %s, %s, %s
        )
    """, (
        city_id, variable_id, valid_at, value, unit,
        ANCHOR, "synthetic/b06.json", "a" * 64,
        f"/hourly/synthetic/{hour}",
        run_id, run_id, run_id,
        ANCHOR, ANCHOR, ANCHOR,
    ))


def test_t12_rolling_and_hourly_change(analytics_db):
    conn = analytics_db
    run_id = create_run(conn)

    for hour, value in enumerate((30, 32, 34, 36)):
        add_value(conn, run_id, CITY_IDS[0], hour, value)

    rows = conn.execute("""
        SELECT moving_avg_3h, hourly_change
        FROM public.v_hourly_analytics
        ORDER BY valid_at
    """).fetchall()

    assert rows == [
        (None, None),
        (None, 2),
        (32, 2),
        (34, 2),
    ]


def test_t12_missing_hour(analytics_db):
    conn = analytics_db
    run_id = create_run(conn)

    for hour, value in ((0, 30), (1, 32), (3, 36)):
        add_value(conn, run_id, CITY_IDS[0], hour, value)

    row = conn.execute("""
        SELECT moving_avg_3h, hourly_change,
               moving_avg_coverage
        FROM public.v_hourly_analytics
        ORDER BY valid_at DESC
        LIMIT 1
    """).fetchone()

    assert row == (None, None, 2)


def test_t12_dense_rank_ties(analytics_db):
    conn = analytics_db
    run_id = create_run(conn)

    for city_id, value in zip(CITY_IDS, (35, 35, 33, 31)):
        add_value(conn, run_id, city_id, 0, value)

    rows = conn.execute("""
        SELECT city_rank, ranking_coverage, ranking_complete
        FROM public.v_hourly_analytics
        ORDER BY city_id
    """).fetchall()

    assert rows == [
        (1, 4, True),
        (1, 4, True),
        (2, 4, True),
        (3, 4, True),
    ]


def test_t12_incomplete_ranking(analytics_db):
    conn = analytics_db
    run_id = create_run(conn)

    for city_id in CITY_IDS[:3]:
        add_value(conn, run_id, city_id, 0, 35)

    rows = conn.execute("""
        SELECT city_rank, ranking_coverage, ranking_complete
        FROM public.v_hourly_analytics
    """).fetchall()

    assert rows == [(None, 3, False)] * 3


def test_t12_heat_exceedance(analytics_db):
    conn = analytics_db
    run_id = create_run(conn)

    for city_id in CITY_IDS:
        add_value(conn, run_id, city_id, 0, 99)

        for hour in range(1, 25):
            value = 35 if hour <= 12 else 41
            add_value(conn, run_id, city_id, hour, value)

        add_value(conn, run_id, city_id, 25, 99)

    rows = conn.execute("""
        SELECT hot_hours, first_exceedance,
               max_temperature, available_hours,
               coverage_complete, city_rank
        FROM public.v_city_summary
        ORDER BY city_id
    """).fetchall()

    assert rows == [
        (12, ANCHOR + timedelta(hours=13), 41, 24, True, 1)
    ] * 4


def test_heat_missing_and_partial_cities(analytics_db):
    conn = analytics_db
    run_id = create_run(conn)

    for hour in range(1, 24):
        add_value(conn, run_id, CITY_IDS[0], hour, 41)

    rows = conn.execute("""
        SELECT available_hours, hot_hours,
               first_exceedance, max_temperature,
               max_temperature_status, city_rank
        FROM public.v_city_summary
        ORDER BY city_id
    """).fetchall()

    assert rows[0] == (
        23, None, None, 41, "partial", None
    )

    assert rows[1:] == [
        (0, None, None, None, "missing", None)
    ] * 3


@pytest.mark.parametrize(
    "threshold, expected",
    [(40, 12), (42, 0), (None, None)]
)
def test_stored_threshold(analytics_db, monkeypatch,
                          threshold, expected):
    conn = analytics_db
    run_id = create_run(conn, threshold=threshold)

    for hour in range(1, 25):
        value = 40 if hour <= 12 else 41
        add_value(conn, run_id, CITY_IDS[0], hour, value)

    monkeypatch.setenv("ALERT_THRESHOLD_C", "100")

    row = conn.execute("""
        SELECT hot_hours, threshold_available
        FROM public.v_city_summary
        WHERE city_id = %s
    """, (CITY_IDS[0],)).fetchone()

    assert row == (expected, threshold is not None)


def test_daily_local_time_and_coverage(analytics_db):
    conn = analytics_db
    run_id = create_run(conn)

    for hour in range(48):
        add_value(conn, run_id, CITY_IDS[0], hour, hour)

    rows = conn.execute("""
        SELECT local_date, expected_window_hours,
               available_hours, full_day_complete,
               daily_average, available_hours_average,
               daily_status, daily_max_available,
               daily_max_status
        FROM public.v_daily_analytics
        WHERE city_id = %s AND variable_id = 1
        ORDER BY local_date
    """, (CITY_IDS[0],)).fetchall()

    assert rows == [
        (date(2026, 1, 1), 21, 21, False, None, 10, "partial", 20, "partial"),
        (date(2026, 1, 2), 24, 24, True, 32.5, 32.5, "complete", 44, "complete"),
        (date(2026, 1, 3), 3, 3, False, None, 46, "partial", 47, "partial"),
    ]


def test_variable_coverage_independent(analytics_db):
    conn = analytics_db
    run_id = create_run(conn)

    for hour in range(48):
        add_value(conn, run_id, CITY_IDS[0], hour, 41)

        if hour != 24:
            add_value(
                conn, run_id, CITY_IDS[0], hour, 60,
                variable_id=2
            )

    rows = conn.execute("""
        SELECT variable_id, available_hours,
               daily_average, daily_status,
               daily_max_available, daily_max_status
        FROM public.v_daily_analytics
        WHERE city_id = %s
          AND local_date = DATE '2026-01-02'
        ORDER BY variable_id
    """, (CITY_IDS[0],)).fetchall()

    assert rows == [
        (1, 24, 41, "complete", 41, "complete"),
        (2, 23, None, "partial", 60, "partial"),
        (3, 0, None, "missing", None, "missing"),
    ]

    assert conn.execute("""
        SELECT hot_hours
        FROM public.v_city_summary
        WHERE city_id = %s
    """, (CITY_IDS[0],)).fetchone()[0] == 24


def test_latest_publication_excludes_stale_values(analytics_db):
    conn = analytics_db

    old_run = create_run(conn, minute=5)
    add_value(conn, old_run, CITY_IDS[0], 0, 30)

    new_run = create_run(
        conn, minute=10,
        status="published_with_quarantine"
    )
    add_value(conn, new_run, CITY_IDS[0], 1, 32)

    create_run(conn, minute=15, status="failed")
    create_run(conn, minute=20, kind="geocoding")

    rows = conn.execute("""
        SELECT run_id, valid_at, value
        FROM public.v_weather_enriched
    """).fetchall()

    assert rows == [
        (new_run, ANCHOR + timedelta(hours=1), 32)
    ]


def test_production_views_exclude_test_runs(analytics_db):
    conn = analytics_db

    run_id = create_run(conn)

    for city_id in CITY_IDS:
        for hour in range(48):
            add_value(conn, run_id, city_id, hour, 41)

    # Positive control: the test-only views see synthetic data.
    assert conn.execute("""
        SELECT COUNT(*) FROM public.v_weather_enriched
    """).fetchone()[0] == 192

    assert conn.execute("""
        SELECT COUNT(*) FROM public.v_city_summary
    """).fetchone()[0] == 4

    # Install the exact, unchanged production definitions.
    production_sql = (
        ROOT / "sql/003_views.sql"
    ).read_text(encoding="utf-8")

    conn.execute(production_sql)

    # Production views must not expose test publications.
    for view in (
        "v_weather_enriched",
        "v_hourly_analytics",
        "v_city_summary",
        "v_daily_analytics",
    ):
        count = conn.execute(
            f"SELECT COUNT(*) FROM public.{view}"
        ).fetchone()[0]

        assert count == 0, (
            f"{view} exposed synthetic test data"
        )


def test_geographic_provenance_separate_from_weather(analytics_db):
    conn = analytics_db

    geo_run = create_run(
        conn, kind="geocoding", minute=1
    )

    forecast_run = create_run(conn, minute=5)

    conn.execute("""
        UPDATE public.cities
        SET geo_run_id = %s,
            geo_retrieved_at = TIMESTAMPTZ '2026-01-01 00:01:00+00',
            geo_raw_path = 'synthetic/geocoding.json',
            geo_raw_sha256 = %s
        WHERE city_id = %s
    """, (geo_run, "b" * 64, CITY_IDS[0]))

    add_value(conn, forecast_run, CITY_IDS[0], 0, 35)
    add_value(conn, forecast_run, CITY_IDS[1], 0, 33)

    row = conn.execute("""
        SELECT
            geo_run_id,
            geo_retrieved_at =
                TIMESTAMPTZ '2026-01-01 00:01:00+00',
            geo_raw_path,
            geo_raw_sha256,
            run_id,
            raw_path,
            raw_sha256
        FROM public.v_weather_enriched
        WHERE city_id = %s
    """, (CITY_IDS[0],)).fetchone()

    assert row == (
        geo_run,
        True,
        "synthetic/geocoding.json",
        "b" * 64,
        forecast_run,
        "synthetic/b06.json",
        "a" * 64,
    )

    assert geo_run != forecast_run

    missing = conn.execute("""
        SELECT geo_run_id,
               geo_retrieved_at,
               geo_raw_path,
               geo_raw_sha256
        FROM public.v_weather_enriched
        WHERE city_id = %s
    """, (CITY_IDS[1],)).fetchone()

    assert missing == (None, None, None, None)
