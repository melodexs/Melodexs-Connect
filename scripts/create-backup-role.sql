-- Read-only database role for the nightly backup. NOT applied automatically.
-- Run once, by the owner, against the production database (Neon SQL editor):
--
--   1. Replace CHANGE_ME with a long random password (openssl rand -base64 24).
--   2. Run this file.
--   3. Build BACKUP_DATABASE_URL from that role and password, and store it as the
--      repository secret of the same name.
--
-- The role can read every table (that is all pg_dump needs) and nothing else:
-- it cannot insert, update, delete, drop or create. If its password ever leaks,
-- an attacker can read data but cannot change or destroy it.
-- Verified on a scratch PostgreSQL server: backup succeeds, writes are refused.

CREATE ROLE melodex_backup LOGIN PASSWORD 'CHANGE_ME';
GRANT CONNECT ON DATABASE neondb TO melodex_backup;
GRANT USAGE ON SCHEMA public TO melodex_backup;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO melodex_backup;
GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO melodex_backup;
-- Tables created later (new migrations) are readable too, so a new table can
-- never silently go missing from the backup.
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO melodex_backup;
