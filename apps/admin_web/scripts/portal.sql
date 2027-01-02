-- Provision as owner inside a transaction. Stop old portal instances first.
CREATE SCHEMA IF NOT EXISTS admin_web;
REVOKE ALL ON SCHEMA admin_web FROM PUBLIC;
DROP VIEW IF EXISTS admin_web.admins;
-- Invalidate legacy plaintext sessions without touching backend accounts.
DROP TABLE IF EXISTS admin_web.sessions;
CREATE TABLE IF NOT EXISTS admin_web.sessions_v2 (
 key_hash text PRIMARY KEY CHECK (key_hash ~ '^[0-9a-f]{64}$'),
 access_token text NOT NULL,
 refresh_token text NOT NULL,
 expires timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS portal_v2_expiry ON admin_web.sessions_v2(expires);
REVOKE ALL ON admin_web.sessions_v2 FROM PUBLIC;
GRANT USAGE ON SCHEMA admin_web TO smp_portal;
GRANT SELECT,INSERT,UPDATE,DELETE ON admin_web.sessions_v2 TO smp_portal;
