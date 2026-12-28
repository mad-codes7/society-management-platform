# Society administration · SK-01 to SK-03

Next.js 15 / React 19 / TypeScript, paired with the FastAPI routes in the supplied Phase 1 backend. Source files are limited to apps/admin_web. The application uses a separate PostgreSQL schema for sessions and an administrator view. No public business tables are modified by the portal setup SQL. Business changes go through FastAPI.

## Run in Shreya's existing Windows checkout

Use the current feat/admin-web-foundation branch. Save any uncommitted work first. Stop old Uvicorn and Next.js processes. Merge the apps directory into the repository root, replacing the matching portal files. Keep backend/.venv, Docker data and unrelated apps. Use Node 22.19 or newer supported LTS, Python 3.12 and Docker Desktop. In PowerShell at repository root:

```powershell
Set-Location apps/admin_web
npm ci
.\start-dev.ps1
```

Leave this terminal running. Wait for “Application startup complete”. In a second terminal at the repository root:

```powershell
Set-Location apps/admin_web
npm run dev
```

Open the exact localhost URL printed by Next.js. Use your original demo password. Future starts need only the script and npm run dev. For first-time machines follow docs/frontend-integration.md to create the marked demo database, install backend dependencies, migrate and seed once. Do not seed a populated database. If Windows policy prevents scripts, start Docker Desktop, run docker compose up -d db from root, wait for readiness and run .\backend\.venv\Scripts\python.exe apps/admin_web/scripts/demo.py instead. The launcher requires existing backend dependencies including Alembic with --check-heads.

The launcher pins the database to the named, marked loopback demo database on 5433 and supplies the URL to the Uvicorn process. It runs existing Alembic migrations on that demo database, checks the head and login table and provisions the local portal role/view/session table. It never seeds, deletes volumes, resets passwords or writes backend/.env. It prefers a valid JWT_SECRET_KEY in backend/.env and otherwise persists a new key under ~/.smp-admin-local. A change of signing key may require signing in again. The server credentials for the local restricted database role are also stored under that directory and written to the ignored apps/admin_web/.env.local. Keep these files private, out of sync folders where possible. Existing unrelated .env.local lines are retained. If the role already exists with a different password the launcher fails rather than resetting it. Use the original local profile or coordinate recovery with the DB owner. The previous 500 combined a stopped database and a later missing table. The logs cannot prove which database the old Uvicorn process selected.

## Review workflow

- Sign in as demo.superadmin@example.com. Use Societies to create, edit, suspend and reactivate a synthetic society. Administrators offers three explicit, separately committed steps. Create the account, confirm its membership and verify the membership ID before granting the Society Admin role. Cancelling a later step leaves previous steps saved. IDs are shown for resuming. The directory shows granted admins, not all pending memberships. Editing an account affects all its memberships.
- Switch to the desired society. Add a building with total floors, inspect the generated floors, create a unit type and add flats. The backend has no separate floor creation or building edit endpoint. Resident registration creates an occupancy. Use Move in for an existing person and Move out to close a period. Ownership and lease dates are inclusive. The vehicle status describes registration only.
- Open Audit history after the write and try building_created. This lists visible events, not historical seed fixtures. Internal identifiers live in details. Missing links show a short reference. Societies and audit use backend pagination. Other Phase 1 lists are filtered and paginated locally because their endpoints return arrays.
- Try demo.amber.admin@example.com and demo.dual@example.com. Both should see only Amber in the admin portal. A resident or guard without any admin membership should be denied. Sign out between accounts.
- The approval queue is gated by ENABLE_MB02=true plus live OpenAPI discovery. Default is off. The proposed MB-01 adapter supports list, request details, history, document metadata and versioned review/approve/reject/clarification. No fake decisions. Before enabling, reconcile with Madhur's final MB-02 schema, verify permissions, document checks and audit persistence. Document upload, download and verification are outside this adapter. Gate, visitor and reporting work remains SK-04/05.

## Verification

Run npm run lint, npm run typecheck, npm test, npm run build and npm audit. tests/journey.py is a destructive-to-fixtures integration test for an isolated synthetic database only. It creates new test records, grants and revokes a synthetic admin, and changes test ownership/lease/occupancy data. Never point it at a shared environment. Install Python Playwright in a separate test environment and run python -m playwright install chromium. Start the local portal on localhost:3001 (npm run dev -- --port 3001) and backend as above. Supply DEMO_SEED_PASSWORD to the test process without committing it. Run python tests/journey.py. CHROME_PATH may point to a local Chromium binary. Restore an isolated test snapshot between runs if needed. Login limits apply.

## Deployment review

The development launcher is for local use only. Coordinate the extra schema with Om. Provision a dedicated LOGIN named smp_portal with a secret managed externally, no elevated roles and no public table writes. Run scripts/portal.sql as schema owner in the backend database and grant only the indicated access. The view compensates for missing role and society names on /auth/me. It requires existing Phase 1 tables and role code society_admin. Replace it with an authoritative capabilities endpoint when available. Configure server-only PORTAL_DATABASE_URL with verified TLS, BACKEND_URL pointing to the API host without /api/v1, and PORTAL_ORIGIN matching the external HTTPS origin exactly. Restrict direct backend exposure. Use a trusted reverse proxy with body limits and per-client login throttling. FastAPI currently sees the proxy address so coordinate rate limits. No NEXT_PUBLIC secrets.

Sessions use a random HttpOnly same-site cookie, Secure in production. PostgreSQL stores a digest of the cookie plus sensitive backend tokens, so protect database storage, connections and backups. Row locks serialize refresh across workers. Expired rows are purged at sign-in. Schedule periodic expired-row cleanup for deployed environments. Restrict access to DB logs. On remote logout failures the local session is removed but remote expiry/revocation still matters. Approval integration, infrastructure review, load, browser coverage, backup/restore and team sign-off remain release gates. Do not deploy the local seed credentials or development launcher.

Additional test for isolated localhost:3001 only. With the demo password environment variable set, run node --env-file=.env.local tests/expiry.mjs. It invalidates only its own test access token, checks three concurrent requests, and ends the test session. Production cookies require HTTPS. Run on localhost for local development.
