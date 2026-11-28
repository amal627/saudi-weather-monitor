"""D03 test helper: publish the next run in swm_test WITHOUT calling any weather API."""
import os

import psycopg
from psycopg.types.json import Jsonb

SELECT_CURRENT = """
SELECT run_id, reference_hour, expected_cells, accepted_cells, config_snapshot
FROM public.ingestion_runs
WHERE kind = 'forecast' AND is_test = FALSE
  AND status IN ('published', 'published_with_quarantine') AND published_at IS NOT NULL
ORDER BY published_at DESC, run_id DESC LIMIT 1
FOR UPDATE
"""


def main():
    dsn = os.environ.get("D03_ADMIN_DSN")
    if not dsn:
        raise SystemExit("Set D03_ADMIN_DSN (admin account on swm_test).")
    with psycopg.connect(dsn) as conn:
        if conn.execute("SELECT current_database()").fetchone()[0] != "swm_test":
            raise SystemExit("Refusing: this helper only runs on swm_test.")
        cur = conn.execute(SELECT_CURRENT).fetchone()
        if cur is None:
            raise SystemExit("No published run to copy.")
        old_id, ref_hour, expected, accepted, config = cur
        new_id = conn.execute(
            """INSERT INTO public.ingestion_runs
                 (kind, is_test, status, reference_hour, started_at, finished_at, published_at,
                  expected_cells, accepted_cells, rejected_cells, inserted_cells, changed_cells,
                  unchanged_cells, config_snapshot)
               VALUES ('forecast', FALSE, 'published', %s, now(), now(), now(), %s, %s, 0, 0, 0, 0, %s)
               RETURNING run_id""",
            (ref_hour, expected, accepted, Jsonb(config) if config is not None else None),
        ).fetchone()[0]
        conn.execute(
            """UPDATE public.weather_values
               SET value = CASE WHEN variable_id = 1 THEN value + 0.1 ELSE value END,
                   last_seen_run_id = %(new)s, last_seen_at = now(),
                   last_changed_run_id = CASE WHEN variable_id = 1 THEN %(new)s ELSE last_changed_run_id END,
                   last_changed_at = CASE WHEN variable_id = 1 THEN now() ELSE last_changed_at END
               WHERE last_seen_run_id = %(old)s""",
            {"new": new_id, "old": old_id},
        )
        moved = conn.execute(
            "SELECT count(*) FROM public.weather_values WHERE last_seen_run_id = %s", (new_id,)
        ).fetchone()[0]
    print(f"Published test run {new_id} (was {old_id}); {moved} cells moved. No API requests were made.")


if __name__ == "__main__":
    main()
