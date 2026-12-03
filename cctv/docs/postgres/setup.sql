-- TexaVision PostgreSQL bootstrap. Run ONCE as the postgres superuser (see docs/POSTGRES_SETUP_WINDOWS.md).
-- Creates a dedicated least-privilege role plus two databases. It never drops or alters anything that exists.
-- The password is typed interactively by \password and is never stored in this file.

DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'texavision') THEN
    CREATE ROLE texavision LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
  END IF;
END
$$;

\password texavision

SELECT 'CREATE DATABASE texavision OWNER texavision ENCODING ''UTF8'''
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'texavision') \gexec

SELECT 'CREATE DATABASE texavision_test OWNER texavision ENCODING ''UTF8'''
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'texavision_test') \gexec
