-- B02: Admin and Writer roles
-- Run as postgres on swm_test.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'swm_admin') THEN
        CREATE ROLE swm_admin NOLOGIN;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'swm_writer') THEN
        CREATE ROLE swm_writer NOLOGIN;
    END IF;
END
$$;

GRANT CONNECT ON DATABASE swm_test TO swm_admin;
GRANT USAGE, CREATE ON SCHEMA public TO swm_admin;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO swm_admin;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO swm_admin;

GRANT CONNECT ON DATABASE swm_test TO swm_writer;
GRANT USAGE ON SCHEMA public TO swm_writer;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO swm_writer;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO swm_writer;
