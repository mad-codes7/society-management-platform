# Guard, gate and device authorization

OM-07 implements the online authorization foundation for SRS §7.2 and the visitor work that follows the approved Phase 1 V2 schema. See the [OM-06 offline design proposal](https://github.com/mad-codes7/society-management-platform/pull/19). Offline admission is disabled. An online authorization response grants no visitor access on its own.

## Setup and permissions

From `backend/`, run `alembic upgrade head` and `python scripts/seed_rbac.py`. Migration `3d7ab42e91c6` follows `0ce6915ab2df` and uses the existing PostgreSQL `btree_gist` extension. Apply the RBAC seed before testing or deploying the routes.

| Seeded role | Grants |
| --- | --- |
| Society Admin and Security Supervisor | `security:gate:read`, `security:gate:manage`, `security:guard:assign`, `security:device:manage` |
| Security Guard | `visitor:gate:operate` |
| Platform Super Admin | Existing explicit platform flag covers administration. Gate operation still requires an actual effective membership, its own operator grant, assignment and device. |

Names of roles and gates convey no permissions. Guard operations use the current account and revocable bearer session, an active society and effective membership, an effective operator grant, an active gate, an effective assignment and a device tied to that assignment. Administrative object queries always include the tenant and parent IDs.

## Implemented routes

All paths below start with `/api/v1/societies/{society_id}`. All require `Authorization: Bearer <access_token>`. Management lists return JSON arrays and accept `limit` (1–100, default 50) and `offset` (default 0).

| Method and path | Request and result |
| --- | --- |
| `GET /gates`, `GET /gates/{gate_id}` | List or retrieve gate ID, society ID, name and status. Requires gate read. |
| `POST /gates` | `{"name":"Main Gate"}` → `201` active gate. Requires gate manage. |
| `PATCH /gates/{gate_id}` | Supply `name`, `status` (`ACTIVE` or `INACTIVE`), or both → `200` updated gate. Requires gate manage. |
| `GET /gates/{gate_id}/assignments` | List the gate's assignments, membership IDs, dates and status. Requires guard assignment management. |
| `POST /gates/{gate_id}/assignments` | `membership_id`, timezone-aware `starts_at` and optional `ends_at` → `201` assignment. Requires guard assignment management. |
| `POST /gates/{gate_id}/assignments/{assignment_id}/revoke` | No body → `200` revoked assignment. Requires guard assignment management. |
| `GET /guard-assignments/me` | The caller's effective assignments at active gates, including `gate_name`. Requires the operator grant on the caller's membership. |
| `GET /gates/{gate_id}/assignments/{assignment_id}/devices` | List device IDs, status and lifecycle timestamps without credentials. Requires device management. |
| `POST /gates/{gate_id}/assignments/{assignment_id}/devices` | No body → `201` with `device_id`, pairing `device_key` and `expires_at`. Requires device management. |
| `POST /gates/{gate_id}/devices/enroll` | No body. Send the pairing key in `X-Guard-Device-Key` → `200` with `device_id`, active `device_key` and `expires_at`. Requires the assigned guard session. |
| `POST /gates/{gate_id}/authorize` | No body. Send the enrolled key in `X-Guard-Device-Key` → `200` with `user_id`, `society_id`, `gate_id`, `assignment_id`, `device_id`, and `offline_admission_enabled: false`. |
| `POST /gates/{gate_id}/assignments/{assignment_id}/devices/{device_id}/revoke` | No body → `200` revoked device metadata. Requires device management. |

Assignments use the half-open interval `[starts_at, ends_at)`. A missing end means open-ended. The target must currently have an active membership and the operator grant. Effective dates and revocation derive `SCHEDULED`, `ACTIVE`, `EXPIRED` or `REVOKED` status. PostgreSQL rejects overlapping non-revoked periods for the same membership at the same gate. Revocation preserves history and is idempotent. Deactivating the gate immediately blocks operations on subsequent requests. Reactivating it can restore access for an assignment and device that remain eligible. Explicitly revoke assignments or devices when removing access permanently.

`401` indicates that the user session must be refreshed or replaced. `403` denies permissions, eligibility or device authentication without distinguishing keys, devices or assignments. `404` indicates that a scoped administrative record was unavailable. `409` covers duplicate names, assignment overlap and invalid lifecycle operations. `422` identifies an invalid request or time interval.

## Chinmay: device enrollment and the demo

1. An administrator issues a short-lived pairing key for an effective assignment and transfers it directly to the assigned guard over an approved secure channel. It expires after 10 minutes and is consumed by the first successful enrollment.
2. The Flutter app pairs while signed in as the assigned guard. Store the returned active key in the platform keystore or OS-backed secure storage. Keep the device key out of URLs, logs, crash reports, analytics and SQLite event data. All credential exchange and guard requests must use TLS. Credential responses use `Cache-Control: no-store`.
3. Use the active key with the guard's bearer session at the assigned gate. The active key expires after 90 days and can be revoked earlier. It is an opaque possession credential tied to one assignment. A copied key still requires an eligible guard session. The server stores only a digest. If the key is lost or the app does not receive the enrollment response, revoke that record and issue a new pairing key. Re-enroll for a new assignment or device.

On the marked local synthetic database, run `python -m scripts.seed_demo --development-only` after migration. Amber and Indigo each get a main and service gate. Each society's existing guard is assigned to its main gate. The dual account gets Indigo's service gate only. Re-running the seed preserves existing records and does not create device keys. Use the [frontend integration guide](frontend-integration.md) for the demo login accounts.

## Madhur: backend integration handoff

Use `app.modules.gates.router.require_gate_operator` on future routes with society and gate path parameters. Take the actor, gate, society, assignment and device from the returned context. OM-07 owns `gates`, `guard_assignments` and `guard_devices`. Use tenant-qualified references to `gates(society_id, gate_id)` and `guard_assignments(society_id, assignment_id)`. Device identity is `device_id` and its society and assignment are stored on the device row. Review composite device references and the authorization check at transaction time before implementing visitor transitions. An authorization result is valid for its request and must never be cached as an offline lease.

Use `3d7ab42e91c6` as the parent of a subsequent dependent security migration when this revision lands. Reconcile ordering with any independently landed onboarding revision before merging. Gate, assignment and device writes record actor, society, action and entity in the same transaction. Credentials are excluded from audit and device list responses.

Pending work includes visitor invitations, pass and snapshot signing, event synchronization and the approved offline policy. The current credential is bearer proof of possession. Device attestation or signed request proof, if required for offline operation, needs a separate contract.


## Eligible guard directory

**GET** `/api/v1/societies/{society_id}/guards/eligible` requires a bearer
session and effective `security:guard:assign` in the requested active society.
Explicit Platform Super Admin authority follows the existing gate management
policy. Eligible candidates have an active account, an effective society
membership and an effective `visitor:gate:operate` grant. The response
contains one row per membership even when multiple grants qualify.

Send optional `search` for a case-insensitive literal name substring between
1 and 100 characters, `limit` between 1 and 100 (default 50), and nonnegative
`offset` (default 0). Results are ordered by name, then membership ID.
Missing or expired bearer sessions return `401`. Missing society access or
assignment permission returns `403`. Invalid path or query values return
`422`.

Example `GET /api/v1/societies/04100000-0000-4000-8000-000000000001/guards/eligible?search=Patil`
response with HTTP 200

```json
{
  "items": [{
    "display_name": "Dev Patil",
    "user_id": "10000000-0000-4000-8000-000000000002",
    "membership_id": "20000000-0000-4000-8000-000000000002"
  }],
  "total": 1,
  "limit": 50,
  "offset": 0
}
```

Use `membership_id` in the existing create-assignment call. Clear search
results and the selection when the society changes. Eligibility here is
person and society scoped. Assignment creation rechecks eligibility, gate
status and conflicts for the requested time range.
