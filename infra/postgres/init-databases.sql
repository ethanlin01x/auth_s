-- Create separate databases for the application and SpiceDB datastore.
-- POSTGRES_DB creates `permission_app` by default; this script ensures `spicedb` also exists.
SELECT 'CREATE DATABASE spicedb'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'spicedb')\gexec
