# Frontend integration guide

Use this guide for the Flutter Resident App, Flutter Guard App and Next.js Admin
and Super Admin portal. The backend's `/openapi.json` is the source for paths,
request schemas and response fields.

## Local quick start

Use Python **3.12** and PostgreSQL **16**, matching the backend CI workflow.
The following commands use PowerShell 7 and Docker Compose. Run from the
repository root.

```powershell
docker compose up -d db
docker compose exec -T db pg_isready -U society_admin -d society_management
```

Wait for PostgreSQL to accept connections. Run these two commands once per new
local demo database. The database comment explicitly opts the database into
synthetic seeding. Reserve this marker for disposable local databases.

```powershell
docker compose exec -T db psql -U society_admin -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE society_management_demo"
docker compose exec -T db psql -U society_admin -d postgres -v ON_ERROR_STOP=1 -c "COMMENT ON DATABASE society_management_demo IS 'SMP local synthetic demo only'"
```

```powershell
Set-Location backend
py -3.12 -m venv .venv
. .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:DATABASE_URL = 'postgresql://society_admin:society_dev_password@127.0.0.1:5433/society_management_demo'
$env:JWT_SECRET_KEY = python -c "import secrets; print(secrets.token_urlsafe(48))"
python -m alembic upgrade head
python -m scripts.seed_demo --development-only
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

On macOS or Linux, create the environment with `python3.12 -m venv .venv`,
activate it with `source .venv/bin/activate`, and export the same variables
with `export NAME=value`. For a native PostgreSQL installation, provision the
same dedicated database and comment on the local cluster and set its port and
credentials in `DATABASE_URL`.

The displayed database credential belongs to local Compose. Set a high-entropy
JWT key for each developer environment. Keep both values in process environment
variables or in the ignored `backend/.env` based on `.env.example`. Keeping
the same local signing key across restarts preserves existing access tokens.
The PostgreSQL 16 Compose service uses a new volume, so existing PostgreSQL
18 volume data stays separate.

## Demo accounts

The seed prompts for one new local demo password on its first successful run.
Choose at least 12 characters. For automation, provide `DEMO_SEED_PASSWORD`
in the process environment. Keep the chosen password outside Git and share it
only with the developers using that demo database. Repeat runs preserve both
data and passwords. The script requires `--development-only`, an explicit
loopback address and port, the named and marked demo database, and the current
Alembic head. Initial seeding requires empty society, person, and user tables.

| Role | Amber Lantern | Indigo Kite |
| --- | --- | --- |
| Society Admin | `demo.amber.admin@example.com` | `demo.indigo.admin@example.com` |
| Resident owner | `demo.amber.owner@example.com` | `demo.indigo.owner@example.com` |
| Resident tenant | `demo.amber.tenant@example.com` | `demo.indigo.tenant@example.com` |
| Security Guard | `demo.amber.guard@example.com` | `demo.indigo.guard@example.com` |

- `demo.superadmin@example.com` is the Platform Super Admin. Its membership
  array is empty. Use the platform societies endpoint for selection.
- `demo.dual@example.com` is a Society Admin in Amber Lantern and a Security
  Guard in Indigo Kite. It demonstrates that permissions follow the selected
  membership.

Both societies contain an owner household, a tenant household, a vacant unit,
family and emergency contacts, vehicles, and current and closed periods. The
seeded family links have app access disabled. The
data represents pre-established synthetic relationships. Onboarding,
approval, consent, and existing-person linkage remain separate workflows.

## Base URLs

The API prefix for business calls is `/api/v1`. On the development machine,
Swagger is [localhost:8000/docs](http://127.0.0.1:8000/docs), OpenAPI is
[localhost:8000/openapi.json](http://127.0.0.1:8000/openapi.json), and health is
[localhost:8000/health](http://127.0.0.1:8000/health).

| Client | Backend base URL |
| --- | --- |
| Desktop or a local Next.js server | `http://127.0.0.1:8000` |
| Android Studio emulator | `http://10.0.2.2:8000` |
| Physical device on the same trusted development network | `http://<developer-machine-LAN-IP>:8000` |

Use the Next.js server as a backend-for-frontend for browser requests. The API
currently has no cross-origin browser configuration. For a LAN device, start
Uvicorn with `--host 0.0.0.0` and limit firewall access to the trusted development
network. Mobile clients may need a debug-only cleartext allowance for local HTTP.
Use HTTPS outside local development and keep PostgreSQL bound to loopback.

## Authentication and society selection

Send JSON to `POST /api/v1/auth/login`:

```json
{"email": "demo.amber.owner@example.com", "password": "<chosen local demo password>"}
```

Example response shape with the default access lifetime:

```json
{
  "access_token": "<access JWT>",
  "token_type": "bearer",
  "expires_in": 900,
  "refresh_token": "<opaque refresh token>",
  "refresh_expires_at": "2026-12-27T10:00:00Z"
}
```

Send `Authorization: Bearer <access_token>` on protected requests. Access tokens
default to 15 minutes. A refresh session has a seven-day absolute lifetime.
Send `{"refresh_token":"<current token>"}` to `POST /api/v1/auth/refresh` and
replace the stored token on every successful refresh. Serialize refreshes
within a session. Reuse of a consumed refresh token revokes its session.
`POST /api/v1/auth/logout` takes the same request body and returns `204`.
Follow the [authentication contract](authentication.md) for client storage,
retry, and sign-in cutover behavior.

After login, call `GET /api/v1/auth/me`. This response excerpt shows the shape
of a membership and the stable Amber demo society ID:

```json
{
  "is_super_admin": false,
  "memberships": [
    {
      "membership_id": "<membership UUID>",
      "society_id": "04100000-0000-4000-8000-000000000001",
      "status": "ACTIVE"
    }
  ]
}
```

Use the returned society ID in scoped requests. Society selection is client
state. The API has no switch-society endpoint. Clear tenant-specific UI data
when the selection changes. Indigo's fixture ID is
`04100000-0000-4000-8000-000000000002`. The membership response has no role,
permission or society-name fields. The demo client can use the two documented
labels. Platform admins may fetch society names using `GET /api/v1/societies`.

## Implemented API examples

The following request lines use the base URL above and a bearer token.

| Client | Implemented calls and scope |
| --- | --- |
| Resident owner or tenant | `GET /api/v1/residents/societies/{society_id}` lists the caller's resident records. `GET /api/v1/residents/{resident_id}` and its `/family-members` and `/emergency-contacts` subpaths are scoped to the caller's authorized resident record. |
| Resident history | `GET /api/v1/{resource}/societies/{society_id}` for `occupancies`, `ownerships`, `leases`, and `vehicles` returns personally linked records. The other lease party's person ID is redacted in self-service. |
| Society Admin | `GET /api/v1/properties/societies/{society_id}/units`, resident and history lists, and permitted property and resident writes within the selected society. Audit list uses `GET /api/v1/audit-logs?society_id={society_id}`. |
| Platform Super Admin | `GET /api/v1/societies`, platform society administration, and the existing `/api/v1/auth/society-admins` and `/api/v1/rbac` administration routes. |
| Security Guard | Email/password login, `GET /api/v1/auth/me`, refresh and logout, own gate assignments, device enrollment and online gate authorization. See [guard, gate and device integration](guard-gate-device-authorization.md). |

For the Amber owner, request
`GET /api/v1/residents/societies/04100000-0000-4000-8000-000000000001`.
The response is an array with one record. Example excerpt:

```json
[
  {
    "resident_id": "<resident UUID>",
    "unit_id": "<unit UUID>",
    "resident_type": "OWNER",
    "status": "ACTIVE",
    "person": {"full_name": "Demo Amber Owner", "email": "demo.amber.owner@example.com"}
  }
]
```

The same account receives `403` for Indigo's resident list, and `404` for
another resident's direct record. A Society Admin can list the three local
residents. Empty results for an authorized list use `200` with an empty array.
For the complete permissions and route matrix, see [RBAC](rbac.md).

| Status | Client handling |
| --- | --- |
| `401` | For an expired access token, try one serialized refresh. If refresh fails, clear the session and sign in again. |
| `403` | Show an access restriction. Check the selected society and role. |
| `404` | Treat the record as unavailable, including records concealed by access policy. |
| `409` | Show the conflict and let the user review current data before retrying. |
| `422` | Show validation feedback. Auth validation returns generic details that omit submitted values. |
| `429` | Respect `Retry-After` after too many login attempts. |

## Pending APIs

Email/password is the current integration method. OTP authentication, verified
resident onboarding and approvals, identity linkage, visitor invites and
approvals, gate entry and exit, and guard offline sync are pending. Gate and
visitor screens can use explicitly labeled mocks while backend work is pending.
