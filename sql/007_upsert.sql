-- B04: Forecast value upsert.
-- Execute only after batch validation and stale-capture checks.
-- The caller owns the publication transaction.

INSERT INTO public.weather_values AS existing (
    city_id,
    variable_id,
    valid_at,
    value,
    unit,
    retrieved_at,
    raw_path,
    raw_sha256,
    json_pointer,
    first_seen_run_id,
    last_seen_run_id,
    last_changed_run_id,
    first_seen_at,
    last_seen_at,
    last_changed_at
)
VALUES (
    %(city_id)s,
    %(variable_id)s,
    %(valid_at)s,
    %(value)s,
    %(unit)s,
    %(retrieved_at)s,
    %(raw_path)s,
    %(raw_sha256)s,
    %(json_pointer)s,
    %(run_id)s,
    %(run_id)s,
    %(run_id)s,
    %(retrieved_at)s,
    %(retrieved_at)s,
    %(retrieved_at)s
)
ON CONFLICT (city_id, variable_id, valid_at)
DO UPDATE SET
    value = EXCLUDED.value,
    unit = EXCLUDED.unit,
    retrieved_at = EXCLUDED.retrieved_at,
    raw_path = EXCLUDED.raw_path,
    raw_sha256 = EXCLUDED.raw_sha256,
    json_pointer = EXCLUDED.json_pointer,
    last_seen_run_id = EXCLUDED.last_seen_run_id,
    last_seen_at = EXCLUDED.last_seen_at,
    last_changed_run_id = CASE
        WHEN existing.value IS DISTINCT FROM EXCLUDED.value
        THEN EXCLUDED.last_changed_run_id
        ELSE existing.last_changed_run_id
    END,
    last_changed_at = CASE
        WHEN existing.value IS DISTINCT FROM EXCLUDED.value
        THEN EXCLUDED.last_changed_at
        ELSE existing.last_changed_at
    END
WHERE EXCLUDED.retrieved_at > existing.last_seen_at;
