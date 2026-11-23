-- B02: Production database role permissions
-- Run as postgres against the swm database.

GRANT CONNECT ON DATABASE swm TO swm_admin, swm_writer, swm_dashboard_readonly;
GRANT USAGE ON SCHEMA public TO swm_admin, swm_writer, swm_dashboard_readonly;
GRANT CREATE ON SCHEMA public TO swm_admin;

GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO swm_admin;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO swm_admin;

GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO swm_writer;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO swm_writer;

GRANT SELECT ON ALL TABLES IN SCHEMA public TO swm_dashboard_readonly;