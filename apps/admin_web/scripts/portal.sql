-- Run as the schema owner once, with the dedicated smp_portal login already provisioned.
CREATE SCHEMA IF NOT EXISTS admin_web;
REVOKE ALL ON SCHEMA admin_web FROM PUBLIC;
CREATE TABLE IF NOT EXISTS admin_web.sessions (
 key_hash text PRIMARY KEY, access_token text NOT NULL, refresh_token text NOT NULL,
 expires timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS portal_expiry ON admin_web.sessions(expires);
CREATE OR REPLACE VIEW admin_web.admins AS
SELECT m.user_id,m.membership_id,m.society_id,s.name,m.status,u.email,u.is_active,
 s.status='ACTIVE' AND u.is_active AND m.status='ACTIVE' AS enabled
FROM public.society_memberships m JOIN public.societies s USING(society_id)
JOIN public.users u ON u.user_id=m.user_id
JOIN public.user_roles ur ON ur.membership_id=m.membership_id
JOIN public.roles r ON r.role_id=ur.role_id
WHERE r.code='society_admin' AND r.is_active AND ur.status='ACTIVE'
 AND ur.valid_from<=now() AND (ur.valid_to IS NULL OR ur.valid_to>now());
GRANT USAGE ON SCHEMA admin_web TO smp_portal;
GRANT SELECT ON admin_web.admins TO smp_portal;
GRANT SELECT,INSERT,UPDATE,DELETE ON admin_web.sessions TO smp_portal;
