# Authentication and sessions

## API contract

All routes use `/api/v1/auth`. Send token credentials only over HTTPS, in the
request body or authorization header as indicated below.

| Route | Input | Success |
| --- | --- | --- |
| `POST /login` | JSON `email` and `password` | `200` with `access_token`, `token_type` (`bearer`), `expires_in` in seconds, `refresh_token`, and `refresh_expires_at` as a UTC timestamp |
| `POST /refresh` | JSON `refresh_token` | `200` with the same fields and a replacement refresh token |
| `POST /logout` | JSON `refresh_token` | `204`. A known credential revokes its family. Repeated logout and unknown credentials also return `204`. |
| `GET /me` | `Authorization: Bearer <access_token>` | `200` with the account profile and effective memberships in active societies |

Login keeps its existing access-token fields. Refresh and logout work after
access-token expiry. Replace the stored refresh token on every successful
refresh. Token responses use `Cache-Control: no-store`.

Invalid login credentials use a common `401` response. A correct password
for an inactive account retains the existing `403` response. Invalid, expired,
revoked and reused refresh credentials use a common `401` response.
Invalid access sessions use `401` with `WWW-Authenticate: Bearer`.
Inadequate tenant or action scope uses `403` or the existing scoped `404`.
Malformed authentication requests return a generic `422` that omits submitted
values. Login throttling returns `429` with `Retry-After`.

## Frontend authorization context

`GET /api/v1/auth/me` uses the caller's bearer session and takes no user or
society selector. A successful response has `Cache-Control: no-store`. Example
for a synthetic tenant account

```json
{
  "user_id": "12000000-0000-4000-8000-000000000001",
  "email": "tenant@example.com",
  "person_id": "12000000-0000-4000-8000-000000000002",
  "is_super_admin": false,
  "is_active": true,
  "memberships": [
    {
      "membership_id": "12000000-0000-4000-8000-000000000003",
      "society_id": "12000000-0000-4000-8000-000000000004",
      "society_name": "Example Society",
      "status": "ACTIVE",
      "roles": ["tenant"],
      "permissions": ["notification:read", "property:read", "resident:read", "society:read"]
    }
  ]
}
```

IDs are UUID strings. Only `person_id` may be null. Memberships are limited
to active societies and current active memberships. The added `society_name`
is a display string. The added `roles` and `permissions` are sorted, distinct
arrays of effective codes for that membership. An active role with no grants
still appears. Empty arrays are valid. Both membership and role validity
include the start and exclude the end. The platform flag is independent of
these arrays and never generates synthetic memberships or permissions.

Refresh context on sign-in, society switch, session renewal and authorization
changes. Clear stale selections on denial. Use only the selected society's
codes for UI guidance. FastAPI checks each protected operation and record.

- Flutter Resident uses the membership's grants for navigation. Household
  and personal record visibility comes from the scoped APIs.
- Flutter Guard uses `visitor:gate:operate` once the gate module and its seed
  land. Fetch the caller's assignments and authorize the enrolled device at
  the selected gate. This profile grants no offline admission.
- Next.js uses `is_super_admin` for platform navigation and the selected
  membership for society controls. Use FastAPI for business data and
  authorization. The caller profile cannot enumerate other administrators.

## Session and membership decisions

- Login starts a separate session family per sign-in. Access JWTs have a
  15-minute default lifetime and carry signed account and session identifiers.
  The API validates the algorithm, issuer, audience and expiry, then checks
  the live account and session before authorization.
- A family lasts seven days by default from login. The absolute deadline caps
  the access-token lifetime. Refresh credentials use the operating system
  random source, and PostgreSQL stores only their SHA-256 digests.
- Refresh locks the session family, consumes the old credential and persists
  its successor in one transaction. Reusing a consumed credential revokes the
  family. Concurrent refreshes can produce one success followed by family
  revocation. Other signed-in devices keep their independent sessions.
- Logout, replay, account deactivation and login-email changes revoke the
  applicable sessions. Account reactivation leaves revoked sessions revoked.
  Committed revocation takes effect on the next authorization query.
  Requests authorized before revocation can finish.
- Tenant actions use current society status, membership status, inclusive
  `joined_at`, exclusive `left_at`, and active roles and assignments.
  Membership and role changes take effect for that society and leave the
  user's other authorized societies available. Explicit Platform Super Admin
  accounts retain their society and role bypass with active sessions.
- Passwords continue to use Argon2id. Missing or unsupported password hashes
  use a dummy verification path. PostgreSQL reserves login attempts by a
  keyed digest of the trusted ASGI peer before password verification. The
  shared default is 20 attempts per fixed 60-second window.

The rotation policy follows the refresh-token guidance in
[RFC 9700](https://www.rfc-editor.org/rfc/rfc9700.html#section-4.14.2).
The login controls follow the error-handling and abuse-protection guidance in
[OWASP Authentication Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html).

## Deployment and operations

Apply Alembic revision `0ce6915ab2df` before switching API workers to the new
contract. Coordinate cutover across workers. Previously issued JWTs lack
session binding and are rejected after cutover. Clients should discard them
and sign in again. Existing accounts, memberships and roles are preserved.

Configure `JWT_SECRET_KEY` with at least 32 characters from a high-entropy
deployment secret. Use distinct keys per environment. Set `JWT_ISSUER`,
`JWT_AUDIENCE`, `JWT_ACCESS_TOKEN_EXPIRE_MINUTES`,
`AUTH_REFRESH_SESSION_DAYS`, `AUTH_LOGIN_MAX_ATTEMPTS`, and
`AUTH_LOGIN_WINDOW_SECONDS` consistently across the workers in an environment.

Trust client addresses only from the configured proxy chain. Shared NATs can
share a login budget. Distributed attempts and fixed-window bursts need edge
controls and request size limits. Keep credentials, authorization headers, and auth request and response
bodies out of application, database, proxy and telemetry logs.

Security audit entries capture the action and account ID where applicable.
Account-wide events require an explicit platform administrator. New events
exclude credentials, digests, network addresses and personal profile values.
The API projects historical account snapshots to safe fields. The original
historical rows remain subject to database audit retention.

Retain consumed refresh digests until their family expires. Schedule database
maintenance to remove expired families and old login windows. Removing a family
also removes its refresh digests. This release uses no background cleanup job.
MFA, password recovery and verified onboarding remain separate work.

## Flutter and Next.js integration

**Flutter.** Use platform-backed secure storage for the refresh credential and
keep the access token in memory where practical. Serialize refresh per sign-in.
Persist the replacement before releasing queued calls. A refresh `401` or a lost
refresh response requires sign-in. Retrying a consumed token can revoke the
family. Send logout using the latest refresh token and clear local credentials.
Offline local sign-out leaves remote revocation pending until the API receives logout.

**Next.js.** Use a server-side backend-for-frontend with server-side storage
for backend credentials. Use a Secure, HttpOnly, same-site session cookie and
CSRF protection for mutating browser requests. Serialize rotation across workers
sharing the portal session and save the replacement before continuing. Clear
portal state on logout or terminal `401`. Keep backend credentials out of
browser storage, URLs, client-side code and logs.


## Society administrator directory

**GET** `/api/v1/auth/societies/{society_id}/administrators` requires a bearer
session for an explicit Platform Super Admin. A society administrator receives
`403`, including in their own society. The selected society comes from the
path. A nonexistent society returns `404`. An inactive society has no effective
administrators and returns an empty page.

The list contains active accounts with effective memberships and effective
`society_admin` role assignments in the selected society. It returns one row
per membership. Send optional `search` for a case-insensitive literal name
substring between 1 and 100 characters, `limit` between 1 and 100 (default 50),
and nonnegative `offset` (default 0). The order is name, then membership ID.
Invalid path or query parameters return `422`. A missing or expired session
returns `401`.

Example `GET /api/v1/auth/societies/04100000-0000-4000-8000-000000000001/administrators?search=Rao&limit=20`
response with HTTP 200

```json
{
  "items": [{
    "display_name": "Sonal Rao",
    "user_id": "10000000-0000-4000-8000-000000000001",
    "membership_id": "20000000-0000-4000-8000-000000000001",
    "is_active": true,
    "membership_status": "ACTIVE",
    "joined_at": "2026-12-01T00:00:00Z",
    "left_at": null,
    "role_valid_to": null
  }],
  "total": 1,
  "limit": 20,
  "offset": 0
}
```

The Admin Web Portal should call this through its authenticated server proxy.
Use the user ID for account updates and the membership ID for membership or
role changes. Clear the page and selection on a society switch. Keep the
existing account and membership IDs from create responses for workflows
involving accounts that do not yet have an effective administrator grant.
