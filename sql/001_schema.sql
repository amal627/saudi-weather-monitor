
CREATE TABLE cities (
    city_id INTEGER PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    latitude DOUBLE PRECISION NOT NULL,
    longitude DOUBLE PRECISION NOT NULL,
    timezone VARCHAR(100) NOT NULL,
    country_code CHAR(2) NOT NULL,
    feature_code VARCHAR(20) NOT NULL,
    admin_region VARCHAR(150),
    source_record JSONB NOT NULL
);

CREATE TABLE weather_variables (
    variable_id INTEGER PRIMARY KEY,
    source_key VARCHAR(100) NOT NULL UNIQUE,
    unit VARCHAR(20) NOT NULL
);

CREATE TABLE ingestion_runs (
    run_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind VARCHAR(30) NOT NULL,
    is_test BOOLEAN NOT NULL DEFAULT FALSE,
    status VARCHAR(30) NOT NULL,
    reference_hour TIMESTAMPTZ NOT NULL,
    started_at TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ,
    published_at TIMESTAMPTZ,
    code_revision VARCHAR(100),
    config_hash VARCHAR(64),
    config_snapshot JSONB,
    manifest_path TEXT,
     manifest JSONB,
    expected_cells INTEGER NOT NULL DEFAULT 0,
    accepted_cells INTEGER NOT NULL DEFAULT 0,
    rejected_cells INTEGER NOT NULL DEFAULT 0,
    inserted_cells INTEGER NOT NULL DEFAULT 0,
    changed_cells INTEGER NOT NULL DEFAULT 0,
    unchanged_cells INTEGER NOT NULL DEFAULT 0,
    error_details JSONB
);

CREATE TABLE weather_values (
    city_id INTEGER NOT NULL REFERENCES cities(city_id),
    variable_id INTEGER NOT NULL REFERENCES weather_variables(variable_id),
    valid_at TIMESTAMPTZ NOT NULL,
    value DOUBLE PRECISION NOT NULL,
    unit VARCHAR(20) NOT NULL,
    retrieved_at TIMESTAMPTZ NOT NULL,
    raw_path TEXT NOT NULL,
    raw_sha256 VARCHAR(64) NOT NULL,
    json_pointer TEXT NOT NULL,
    first_seen_run_id BIGINT NOT NULL REFERENCES ingestion_runs(run_id),
    last_seen_run_id BIGINT NOT NULL REFERENCES ingestion_runs(run_id),
    last_changed_run_id BIGINT NOT NULL REFERENCES ingestion_runs(run_id),
    first_seen_at TIMESTAMPTZ NOT NULL,
    last_seen_at TIMESTAMPTZ NOT NULL,
    last_changed_at TIMESTAMPTZ NOT NULL,

PRIMARY KEY (city_id, variable_id, valid_at),

CONSTRAINT chk_valid_at_hour
CHECK (
    EXTRACT(MINUTE FROM valid_at AT TIME ZONE 'UTC') = 0
    AND EXTRACT(SECOND FROM valid_at AT TIME ZONE 'UTC') = 0
),

CONSTRAINT chk_value_finite
CHECK (
    value <> 'NaN'::DOUBLE PRECISION
    AND value <> 'Infinity'::DOUBLE PRECISION
    AND value <> '-Infinity'::DOUBLE PRECISION

),

CONSTRAINT chk_humidity_range
CHECK (
    variable_id <> 2
    OR (value >= 0 AND value <= 100)
)
);