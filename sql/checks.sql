-- B06: Analytical verification queries.
-- Execute against an initialized database with B06 views.
-- All queries are read-only and use one consistent snapshot.

BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;

SET LOCAL TIME ZONE 'UTC';

-- 1. Selected publication and stored threshold.
SELECT
    run_id,
    reference_hour,
    status,
    config_snapshot -> 'alert_threshold_c' AS stored_threshold,
    expected_cells,
    accepted_cells,
    rejected_cells
FROM public.ingestion_runs
WHERE kind = 'forecast'
  AND is_test = FALSE
  AND status IN ('published', 'published_with_quarantine')
  AND published_at IS NOT NULL
ORDER BY published_at DESC, run_id DESC
LIMIT 1;

-- 2. Enriched reading counts by city and variable.
WITH latest_run AS (
    SELECT run_id
    FROM public.ingestion_runs
    WHERE kind = 'forecast'
      AND is_test = FALSE
      AND status IN ('published', 'published_with_quarantine')
      AND published_at IS NOT NULL
    ORDER BY published_at DESC, run_id DESC
    LIMIT 1
),
expected_cities(city_id, city_name) AS (
    VALUES
        (104515, 'Makkah'),
        (105343, 'Jeddah'),
        (108410, 'Riyadh'),
        (110336, 'Dammam')
),
expected_variables(variable_id, variable_name) AS (
    VALUES
        (1, 'temperature_2m'),
        (2, 'relative_humidity_2m'),
        (3, 'apparent_temperature')
)
SELECT
    c.city_id,
    c.city_name,
    v.variable_id,
    v.variable_name,
    48 AS expected_hours,
    COUNT(e.value) AS available_hours,
    48 - COUNT(e.value) AS missing_hours
FROM latest_run r
CROSS JOIN expected_cities c
CROSS JOIN expected_variables v
LEFT JOIN public.v_weather_enriched e
    ON e.run_id = r.run_id
   AND e.city_id = c.city_id
   AND e.variable_id = v.variable_id
GROUP BY
    c.city_id,
    c.city_name,
    v.variable_id,
    v.variable_name
ORDER BY c.city_id, v.variable_id;

-- 3. T12: Rolling averages and consecutive-hour changes.
SELECT
    city_id,
    variable_id,
    valid_at,
    value,
    moving_avg_3h,
    moving_avg_coverage,
    hourly_change
FROM public.v_hourly_analytics
WHERE variable_id = 1
ORDER BY city_id, valid_at;

-- 4. T12: Dense ranking and comparison coverage.
SELECT
    valid_at,
    city_id,
    variable_id,
    value,
    city_rank,
    ranking_coverage,
    ranking_complete
FROM public.v_hourly_analytics
ORDER BY variable_id, valid_at, city_id;

-- 5. T12: Next-24-hour heat summary.
SELECT
    city_id,
    city_name,
    reference_hour,
    threshold_c,
    threshold_available,
    expected_hours,
    available_hours,
    coverage_complete,
    hot_hours,
    first_exceedance,
    max_temperature,
    max_temperature_status,
    city_rank
FROM public.v_city_summary
ORDER BY city_id;

-- 6. Local daily averages, maximums and coverage.
SELECT
    city_id,
    variable_id,
    local_date,
    expected_day_hours,
    expected_window_hours,
    available_hours,
    daily_coverage_ratio,
    window_coverage_ratio,
    full_day_complete,
    daily_average,
    available_hours_average,
    daily_status,
    daily_max_available,
    daily_max_status
FROM public.v_daily_analytics
ORDER BY city_id, variable_id, local_date;

-- 7. Invariant checks.
-- Every violation count must be zero.
SELECT
    'stale_or_wrong_run' AS check_name,
    COUNT(*) AS violations
FROM public.v_weather_enriched
WHERE last_seen_run_id IS DISTINCT FROM run_id

UNION ALL

SELECT
    'rolling_average_without_coverage',
    COUNT(*)
FROM public.v_hourly_analytics
WHERE moving_avg_coverage <> 3
  AND moving_avg_3h IS NOT NULL

UNION ALL

SELECT
    'rank_without_complete_comparison',
    COUNT(*)
FROM public.v_hourly_analytics
WHERE NOT ranking_complete
  AND city_rank IS NOT NULL

UNION ALL

SELECT
    'heat_result_without_complete_coverage',
    COUNT(*)
FROM public.v_city_summary
WHERE (
    NOT coverage_complete
    OR NOT threshold_available
)
AND (
    hot_hours IS NOT NULL
    OR first_exceedance IS NOT NULL
)

UNION ALL

SELECT
    'heat_rank_without_complete_comparison',
    COUNT(*)
FROM public.v_city_summary
WHERE comparable_cities <> 4
  AND city_rank IS NOT NULL

UNION ALL

SELECT
    'full_daily_average_without_coverage',
    COUNT(*)
FROM public.v_daily_analytics
WHERE NOT full_day_complete
  AND daily_average IS NOT NULL

UNION ALL

SELECT
    'daily_maximum_value_mismatch',
    COUNT(*)
FROM public.v_daily_analytics AS d
WHERE d.daily_max_available IS DISTINCT FROM (
    SELECT MAX(e.value)
    FROM public.v_weather_enriched AS e
    WHERE e.run_id = d.run_id
      AND e.city_id = d.city_id
      AND e.variable_id = d.variable_id
      AND (e.valid_at AT TIME ZONE 'Asia/Riyadh')::date
          = d.local_date
)

UNION ALL

SELECT
    'daily_maximum_coverage_mismatch',
    COUNT(*)
FROM public.v_daily_analytics
WHERE daily_max_status IS DISTINCT FROM (
    CASE
        WHEN available_hours = 0 THEN 'missing'
        WHEN available_hours = 24 THEN 'complete'
        ELSE 'partial'
    END
)
OR (
    available_hours = 0
    AND daily_max_available IS NOT NULL
)
OR (
    available_hours > 0
    AND daily_max_available IS NULL
);

COMMIT;
