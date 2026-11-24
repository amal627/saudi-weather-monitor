-- B06: Temporal weather analytics.
-- All production analytics use the latest published,
-- non-test forecast and exclude stale readings.

CREATE OR REPLACE VIEW public.v_weather_enriched AS
WITH latest_run AS (
    SELECT run_id, reference_hour
    FROM public.ingestion_runs
    WHERE kind = 'forecast'
      AND is_test = FALSE
      AND status IN (
          'published',
          'published_with_quarantine'
      )
      AND published_at IS NOT NULL
    ORDER BY published_at DESC, run_id DESC
    LIMIT 1
)
SELECT
    w.city_id,
    c.name AS city_name,
    c.admin_region,
    w.variable_id,
    v.source_key AS variable_name,
    w.valid_at,
    w.value,
    w.unit,
    w.retrieved_at,
    w.raw_path,
    w.raw_sha256,
    w.json_pointer,
    w.first_seen_run_id,
    w.last_seen_run_id,
    w.last_changed_run_id,
    w.first_seen_at,
    w.last_seen_at,
    w.last_changed_at,
    c.timezone AS city_timezone,
    r.run_id,
    r.reference_hour,
    c.geo_run_id,
    c.geo_retrieved_at,
    c.geo_raw_path,
    c.geo_raw_sha256
FROM public.weather_values AS w
JOIN latest_run AS r
    ON w.last_seen_run_id = r.run_id
JOIN public.cities AS c
    ON c.city_id = w.city_id
JOIN public.weather_variables AS v
    ON v.variable_id = w.variable_id
WHERE w.valid_at >= r.reference_hour
  AND w.valid_at < r.reference_hour + INTERVAL '48 hours'
  AND w.city_id IN (104515, 105343, 108410, 110336)
  AND w.variable_id IN (1, 2, 3);


-- A rolling average requires three consecutive hourly values.
-- RANGE uses elapsed time rather than the previous three rows.
-- Hourly changes require an immediately preceding observation.
-- City ranks are suppressed when any required city is missing.

CREATE OR REPLACE VIEW public.v_hourly_analytics AS
WITH hourly AS (
    SELECT
        e.*,
        AVG(e.value) OVER rolling_window AS rolling_average,
        COUNT(*) OVER rolling_window AS rolling_count,
        LAG(e.value) OVER hourly_window AS previous_value,
        LAG(e.valid_at) OVER hourly_window AS previous_hour
    FROM public.v_weather_enriched AS e
    WINDOW
        hourly_window AS (
            PARTITION BY e.city_id, e.variable_id
            ORDER BY e.valid_at
        ),
        rolling_window AS (
            PARTITION BY e.city_id, e.variable_id
            ORDER BY e.valid_at
            RANGE BETWEEN INTERVAL '2 hours' PRECEDING
                      AND CURRENT ROW
        )
),
ranked AS (
    SELECT
        h.*,
        COUNT(*) OVER (
            PARTITION BY h.variable_id, h.valid_at
        ) AS cities_with_value,
        DENSE_RANK() OVER (
            PARTITION BY h.variable_id, h.valid_at
            ORDER BY h.value DESC
        ) AS calculated_rank
    FROM hourly AS h
)
SELECT
    city_id,
    city_name,
    variable_id,
    variable_name,
    valid_at,
    value,
    unit,
    CASE
        WHEN rolling_count = 3
        THEN rolling_average
        ELSE NULL
    END AS moving_avg_3h,
    CASE
        WHEN previous_hour = valid_at - INTERVAL '1 hour'
        THEN value - previous_value
        ELSE NULL
    END AS hourly_change,
    CASE
        WHEN cities_with_value = 4
        THEN calculated_rank
        ELSE NULL
    END AS city_rank,
    rolling_count AS moving_avg_coverage,
    cities_with_value AS ranking_coverage,
    (cities_with_value = 4) AS ranking_complete,
    run_id,
    reference_hour
FROM ranked;


-- B06: Next-24-hour heat summary.
-- The reference hour is excluded; hour +24 is included.
-- The threshold comes only from the selected run's snapshot.

CREATE OR REPLACE VIEW public.v_city_summary AS
WITH latest_run AS (
    SELECT
        run_id,
        reference_hour,
        CASE
            WHEN jsonb_typeof(
                config_snapshot -> 'alert_threshold_c'
            ) = 'number'
            THEN (
                config_snapshot ->> 'alert_threshold_c'
            )::numeric
            ELSE NULL
        END AS threshold_c
    FROM public.ingestion_runs
    WHERE kind = 'forecast'
      AND is_test = FALSE
      AND status IN (
          'published',
          'published_with_quarantine'
      )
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
aggregated AS (
    SELECT
        c.city_id,
        c.city_name,
        r.run_id,
        r.reference_hour,
        r.threshold_c,
        COUNT(e.value) AS available_hours,
        COUNT(e.value) FILTER (
            WHERE e.value > r.threshold_c
        ) AS calculated_hot_hours,
        MIN(e.valid_at) FILTER (
            WHERE e.value > r.threshold_c
        ) AS calculated_first_exceedance,
        MAX(e.value) AS max_temperature
    FROM expected_cities AS c
    CROSS JOIN latest_run AS r
    LEFT JOIN public.v_weather_enriched AS e
        ON e.city_id = c.city_id
       AND e.run_id = r.run_id
       AND e.variable_id = 1
       AND e.valid_at > r.reference_hour
       AND e.valid_at <=
           r.reference_hour + INTERVAL '24 hours'
    GROUP BY
        c.city_id,
        c.city_name,
        r.run_id,
        r.reference_hour,
        r.threshold_c
),
summary AS (
    SELECT
        city_id,
        city_name,
        run_id,
        reference_hour,
        threshold_c,
        24 AS expected_hours,
        available_hours,
        available_hours / 24.0 AS coverage_ratio,
        (available_hours = 24) AS coverage_complete,
        (threshold_c IS NOT NULL) AS threshold_available,
        CASE
            WHEN available_hours = 24
             AND threshold_c IS NOT NULL
            THEN calculated_hot_hours
            ELSE NULL
        END AS hot_hours,
        CASE
            WHEN available_hours = 24
             AND threshold_c IS NOT NULL
            THEN calculated_first_exceedance
            ELSE NULL
        END AS first_exceedance,
        max_temperature,
        CASE
            WHEN available_hours = 0 THEN 'missing'
            WHEN available_hours = 24 THEN 'complete'
            ELSE 'partial'
        END AS max_temperature_status
    FROM aggregated
),
ranked AS (
    SELECT
        s.*,
        COUNT(hot_hours) OVER () AS comparable_cities,
        DENSE_RANK() OVER (
            ORDER BY hot_hours DESC NULLS LAST
        ) AS calculated_rank
    FROM summary AS s
)
SELECT
    city_id,
    city_name,
    run_id,
    reference_hour,
    threshold_c,
    expected_hours,
    available_hours,
    coverage_ratio,
    coverage_complete,
    threshold_available,
    hot_hours,
    first_exceedance,
    max_temperature,
    max_temperature_status,
    comparable_cities,
    CASE
        WHEN comparable_cities = 4
        THEN calculated_rank
        ELSE NULL
    END AS city_rank
FROM ranked;


-- B06: Local daily analytics.
-- Generate expected hours before joining accepted readings.
-- Partial forecast days are not labeled as complete days.

CREATE OR REPLACE VIEW public.v_daily_analytics AS
WITH latest_run AS (
    SELECT run_id, reference_hour
    FROM public.ingestion_runs
    WHERE kind = 'forecast'
      AND is_test = FALSE
      AND status IN (
          'published',
          'published_with_quarantine'
      )
      AND published_at IS NOT NULL
    ORDER BY published_at DESC, run_id DESC
    LIMIT 1
),
expected_grid AS (
    SELECT
        r.run_id,
        r.reference_hour,
        c.city_id,
        c.name AS city_name,
        v.variable_id,
        v.source_key AS variable_name,
        v.unit,
        h.valid_at,
        (
            h.valid_at AT TIME ZONE 'Asia/Riyadh'
        )::date AS local_date
    FROM latest_run AS r
    CROSS JOIN public.cities AS c
    CROSS JOIN public.weather_variables AS v
    CROSS JOIN LATERAL generate_series(
        r.reference_hour,
        r.reference_hour + INTERVAL '47 hours',
        INTERVAL '1 hour'
    ) AS h(valid_at)
    WHERE c.city_id IN (
        104515, 105343, 108410, 110336
    )
      AND v.variable_id IN (1, 2, 3)
),
daily AS (
    SELECT
        g.run_id,
        g.reference_hour,
        g.city_id,
        g.city_name,
        g.variable_id,
        g.variable_name,
        g.unit,
        g.local_date,
        COUNT(*) AS expected_window_hours,
        COUNT(e.value) AS available_hours,
        AVG(e.value) AS available_average,
        MAX(e.value) AS available_maximum
    FROM expected_grid AS g
    LEFT JOIN public.v_weather_enriched AS e
        ON e.run_id = g.run_id
       AND e.city_id = g.city_id
       AND e.variable_id = g.variable_id
       AND e.valid_at = g.valid_at
    GROUP BY
        g.run_id,
        g.reference_hour,
        g.city_id,
        g.city_name,
        g.variable_id,
        g.variable_name,
        g.unit,
        g.local_date
)
SELECT
    run_id,
    reference_hour,
    city_id,
    city_name,
    variable_id,
    variable_name,
    unit,
    local_date,
    24 AS expected_day_hours,
    expected_window_hours,
    available_hours,
    available_hours / 24.0 AS daily_coverage_ratio,
    available_hours / expected_window_hours::numeric
        AS window_coverage_ratio,
    (available_hours = expected_window_hours)
        AS window_coverage_complete,
    (available_hours = 24) AS full_day_complete,
    CASE
        WHEN available_hours = 24
        THEN available_average
        ELSE NULL
    END AS daily_average,
    available_average AS available_hours_average,
    CASE
        WHEN available_hours = 0 THEN 'missing'
        WHEN available_hours = 24 THEN 'complete'
        ELSE 'partial'
    END AS daily_status,
    available_maximum AS daily_max_available,
    CASE
        WHEN available_hours = 0 THEN 'missing'
        WHEN available_hours = 24 THEN 'complete'
        ELSE 'partial'
    END AS daily_max_status
FROM daily;


-- B06 review: Explicit dashboard read permissions.
-- The swm_reader role must exist before deploying these views.

GRANT SELECT ON
    public.v_weather_enriched,
    public.v_hourly_analytics,
    public.v_city_summary,
    public.v_daily_analytics
TO swm_reader;
