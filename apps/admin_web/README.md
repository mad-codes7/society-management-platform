# Admin portal, SK-01 through SK-03

Use the integration backend with PR #23. The server gets active society_admin memberships, society names and permissions from /auth/me on every operation. Platform actions require is_super_admin. FastAPI remains responsible for business authorization. Administrator creation, membership and grant are separate operations. Save each returned ID. The directory awaits a listing API. See SK04.md for the integrated approval queue and gate operations.

## Existing Windows demo

Stop old app processes. Keep the existing marked PostgreSQL demo volume and backend/.venv. Install the integration branch's backend requirements. Follow docs/frontend-integration.md on new machines only. Never seed an already populated database. From apps/admin_web run npm ci. With Docker Desktop running, use:

    .\setup-dev.ps1
    .\start-dev.ps1

Run setup once for this upgrade and again for new migrations. Setup runs Alembic, removes the legacy admin_web.admins view and plaintext admin_web.sessions table, provisions encrypted session storage and writes local settings. Existing portal sessions are invalidated. This does not revoke outstanding backend refresh tokens. Revoke old backend sessions separately before deployment. Protect backups. Setup requires the original local portal password when the role already exists.

Daily startup checks the schema version, login table, restricted role and persisted settings before launching Uvicorn. It does not provision. Keep backend/.env JWT_SECRET_KEY stable or retain the fallback key under ~/.smp-admin-local. Keep that directory and apps/admin_web/.env.local private, outside shared sync folders. A missing secret requires recovery. Never commit secrets. Remove conflicting environment overrides before launching Next.js.

If PowerShell blocks scripts, from apps/admin_web run docker compose up -d db, wait for database readiness and use these equivalents:

    ..\..\backend\.venv\Scripts\python.exe scripts/demo.py --setup
    ..\..\backend\.venv\Scripts\python.exe scripts/demo.py

In a second terminal in apps/admin_web run npm run dev -- --port 3001. Open http://localhost:3001.

## Deployment requirements

The demo scripts are local only. Provision a dedicated smp_portal login without inherited roles, public business table access, schema creation or elevated privileges. Stop legacy instances. As database owner run scripts/portal.sql in a transaction. The runtime role needs usage on admin_web and CRUD on sessions_v2 only. Periodically delete expired rows. Do not give Next.js the backend database credentials.

Set BACKEND_URL to the trusted FastAPI origin, PORTAL_ORIGIN to the exact HTTPS portal origin without a trailing slash, PORTAL_DATABASE_URL to the restricted connection URI and PORTAL_TOKEN_KEY to a secret manager value of 32 random bytes encoded as 64 lowercase hex digits. Share the same key across instances. Use verified TLS for remote connections. Rotate the key with coordinated session invalidation. Keep the cookie host dedicated. Enforce host validation, request size limits and rate limits at ingress. Avoid logging cookies, credentials and request bodies.

Tokens use AES-256-GCM with session and field binding. Refresh runs under a database row lock. The original refresh deadline caps the session. If a refresh succeeds upstream but the database commit fails, sign in again. Local logout deletes the session and reports remote revocation failure. Review VERIFICATION.md before rollout.
