-- Docker PostgreSQL initialization script: creates separate migration and runtime roles.
-- Migration role owns the database and schema; runtime role holds strictly non-DDL DML + EXECUTE rights.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ledgerline_migrator') THEN
        CREATE ROLE ledgerline_migrator LOGIN PASSWORD 'ledgerline_migrator_dev_pw';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ledgerline_app') THEN
        CREATE ROLE ledgerline_app LOGIN PASSWORD 'ledgerline_app_dev_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE;
    END IF;
END;
$$;

ALTER DATABASE ledgerline OWNER TO ledgerline_migrator;
GRANT ALL ON SCHEMA public TO ledgerline_migrator;
