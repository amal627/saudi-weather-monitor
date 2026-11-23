ALTER TABLE public.cities
    ADD COLUMN geo_run_id bigint
        CONSTRAINT cities_geo_run_id_fkey REFERENCES public.ingestion_runs(run_id),
    ADD COLUMN geo_retrieved_at timestamptz,
    ADD COLUMN geo_raw_path text,
    ADD COLUMN geo_raw_sha256 text,
    ADD CONSTRAINT cities_geo_provenance_complete CHECK (
        (
            geo_run_id IS NULL
            AND geo_retrieved_at IS NULL
            AND geo_raw_path IS NULL
            AND geo_raw_sha256 IS NULL
        )
        OR (
            geo_run_id IS NOT NULL
            AND geo_retrieved_at IS NOT NULL
            AND geo_raw_path IS NOT NULL
            AND geo_raw_path <> ''
            AND geo_raw_sha256 IS NOT NULL
            AND geo_raw_sha256 ~ '^[0-9a-f]{64}$'
        )
    );
