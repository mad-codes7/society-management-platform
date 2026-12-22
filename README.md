# Society Management Platform

Backend foundation for the Society Management Platform, developed as an
API-first modular monolith using FastAPI, SQLAlchemy, PostgreSQL and
Alembic.

## Phase 1 backend status

- Society and property management, resident and contact records, occupancy,
  ownership, leases and vehicles have authenticated APIs.
- Tenant and action-level permissions protect property and resident workflows.
  Personal record access is scoped to verified relationships. Login supports
  revocable sessions with rotating refresh tokens.
- Property and resident writes record audits in the same transaction. Check-in
  and checkout synchronize resident and unit status while preserving history.

The last complete local backend run passed **136 tests** at the OM-02C
baseline. The subsequent OM-03A/B targeted run passed **37 tests**. See
[PROGRESS.md](PROGRESS.md) for verification scope and hosted regression status.

Phase 1 still requires verified onboarding and approval, controlled review of
legacy occupancy discrepancies, and two-society integration and stakeholder UAT.
See the [onboarding handoff for Madhur](docs/rbac.md#onboarding-handoff-for-madhur)
and the [legacy occupancy reconciliation policy](docs/phase1-migration-runbook.md#legacy-occupancy-reconciliation).

## Setup

For frontend development, use the
[two-society demo quick start](docs/frontend-integration.md#local-quick-start)
and the [demo account list](docs/frontend-integration.md#demo-accounts).
The local stack targets Python 3.12 and PostgreSQL 16, matching CI.

For an existing marked and migrated local demo database, start from `backend`
with its virtual environment and database settings loaded:

```powershell
python -m alembic upgrade head
python -m scripts.seed_demo --development-only
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

### 1. Start PostgreSQL

From the project root:

``` bash
docker compose up -d db
```

### 2. Configure the backend

Create or configure `backend/.env` with the required database URL and
`JWT_SECRET_KEY`.

See the [authentication and session contract](docs/authentication.md) for
refresh, logout, configuration and Flutter and Next.js integration.

From the `backend` directory:

``` bash
alembic upgrade head
```

### 3. Create the first Platform Super Admin

Run:

``` bash
python scripts/create_super_admin.py
```

Enter the email and password when prompted. The password prompt is
hidden and the script asks for confirmation before creating the account.

### 4. Start the backend

From `backend`:

``` bash
python -m uvicorn app.main:app --reload
```

Swagger UI:

``` text
http://127.0.0.1:8000/docs
```

Swagger can be used to authenticate, authorize requests, manage
societies, test permissions and view audit logs.

## Run the Backend Tests

Use a separate PostgreSQL database for testing.

Start PostgreSQL:

``` bash
docker compose up -d db
```

Use [`backend/.env.example`](backend/.env.example) as the configuration template.
Set `DATABASE_URL` and the signing key for local development, and export
`TEST_DATABASE_URL` in the test process.

From `backend`:

``` bash
python -m pytest -q
```

The test configuration must set `TEST_DATABASE_URL` to a dedicated PostgreSQL
test database, different from `DATABASE_URL`. The test harness checks that
they are separate before connecting, then directs test connections to
`TEST_DATABASE_URL` and uses isolated schemas. Do not run `alembic upgrade
head` as a test setup step against a normal or production database.

## Phase 1 Migration Compatibility

The V2 society-core migration ordering no longer installs the obsolete
unit-only active-occupancy exclusion before resident history is backfilled.
The following correction removes that legacy constraint when present, checks
for conflicting same-person records, and installs the intended society,
unit, and person exclusion. The migration regression starts from revision
`a1b2c3d4e5f6` (immediately before the V2 society-core migration), backfills
two active residents of the same unit, and upgrades to Alembic head.

`move_out_date`, `lease_end`, and ownership `end_date` are inclusive: an
occupancy, lease, or ownership successor starts the following day. Active
ownership shares are validated in aggregate for overlapping periods and may
not exceed 100%; database-side serialization and deferred validation protect
this rule from concurrent writes.

The Phase 1 correction migrations are forward-only. Their downgrade operations
intentionally fail with actionable errors rather than restoring unsafe
constraints or silently undoing corrections. To recover, restore a verified
backup from before the applicable correction migrations; no safe in-place
downgrade is provided. See the
[Phase 1 V2 migration runbook](./docs/phase1-migration-runbook.md) for clean
installation, backup, rollback, test database safety, and deployment checks.

The PostgreSQL test suite includes migration upgrade regressions and database
integrity checks. See [PROGRESS.md](PROGRESS.md) for results and remaining
acceptance work.

## Architecture

The backend follows an API-first modular monolith architecture:

``` text
Router
  -> Schema / Validation
  -> Service / Use Case
  -> Repository
  -> SQLAlchemy
  -> PostgreSQL
```

Authentication, tenant resolution and authorization are handled through
reusable backend dependencies.

Society-level tenant isolation is enforced through `SocietyMembership`
and related authorization checks.

## Prototype 1 Release

Release tag:

``` text
prototype-1-backend
```
