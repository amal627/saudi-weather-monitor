
-- B02: Read-only role for the dashboard

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname = 'swm_dashboard_readonly'
    ) THEN
        CREATE ROLE swm_dashboard_readonly NOLOGIN;
    END IF;
END
$$;

GRANT CONNECT ON DATABASE swm_test TO swm_dashboard_readonly;
GRANT USAGE ON SCHEMA public TO swm_dashboard_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO swm_dashboard_readonly;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
GRANT SELECT ON TABLES TO swm_dashboard_readonly;