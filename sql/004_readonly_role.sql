
-- B02: Read-only role for the dashboard

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname = 'swm_reader'
    ) THEN
        CREATE ROLE swm_reader LOGIN;
    END IF;
    ALTER ROLE swm_reader LOGIN;
END
$$;

GRANT CONNECT ON DATABASE swm_test TO swm_reader;
GRANT USAGE ON SCHEMA public TO swm_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO swm_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
GRANT SELECT ON TABLES TO swm_reader;
