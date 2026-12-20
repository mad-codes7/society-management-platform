# RBAC Foundation

## Purpose

This document defines the authorization conventions for the Society Management Platform Phase 0 foundation.

The RBAC foundation provides reusable server-side authorization for protected APIs.

## Authorization Model

The authorization flow is:

User -> Society Membership -> Role -> Permission

### User

A User represents an authenticated account.

### Society Membership

A SocietyMembership connects a user to a specific society.

Roles are assigned to the society membership rather than directly to the user. This allows the same user to have different roles in different societies.

### Role

A role represents a collection of permissions.

Initial platform roles are defined in the RBAC seed:

- Platform Super Admin
- Society Admin
- Chairman/Secretary
- Treasurer/Accountant
- Facility Manager
- Security Supervisor
- Security Guard
- Owner/Resident
- Tenant
- Family Member
- Vendor
- Auditor/Read-only

### Permission

A permission represents one authorized action and is identified by a unique permission code.

Example: society:read

## Permission Assignment

The relationships are:

Role -> RolePermission -> Permission

SocietyMembership -> UserRole -> Role

A role can have multiple permissions.

A society membership can have multiple distinct roles.

Duplicate role-permission and membership-role assignments are prevented by database constraints.

## API Authorization Pattern

Protected endpoints should enforce permissions on the server.

Use the reusable dependency:

Depends(require_permission("permission:code"))

Example:

@router.get(
    "/societies/{society_id}/buildings",
    dependencies=[Depends(require_permission("property:read"))],
)

The permission dependency:

1. Resolves the authenticated user's tenant context.
2. Identifies the user's society membership.
3. Checks the roles assigned to that membership.
4. Checks whether one of those roles has the requested permission.
5. Rejects the request with HTTP 403 when the permission is missing.

When a request body or a stored record supplies the society, resolve the tenant
with `resolve_tenant_context` and pass the resulting context to
`check_tenant_permission` before reading child records or writing data.

## Property and resident route authorization

Every route below requires a bearer token for an active account. For a society
member, the role assignment must be active, currently valid and attached to an
active membership whose start and end dates cover the current time in the
target active society. The Platform Super
Admin account flag grants the existing platform-wide bypass. A membership role
named Platform Super Admin grants its permissions within that membership.

The matrix references these seeded grants. Custom roles follow the same
permission checks. The seed matches built-in roles by stable code. Runtime
authorization uses effective grants from the selected membership.

| Permission | Seeded membership roles |
| --- | --- |
| `property:read` | Platform Super Admin, Society Admin, Chairman/Secretary, Facility Manager, Security Supervisor, Owner/Resident, Tenant, Auditor/Read-only |
| `property:manage` | Platform Super Admin, Society Admin, Facility Manager |
| `resident:read` | Platform Super Admin, Society Admin, Chairman/Secretary, Owner/Resident, Tenant, Family Member, Auditor/Read-only |
| `resident:manage` | Platform Super Admin, Society Admin |

| Method and route | Tenant source | Permission | Record scope |
| --- | --- | --- | --- |
| `POST /api/v1/properties/buildings` | Authorize body `society_id` | `property:manage` | Create the building and generated floors in the authorized society. |
| `GET /api/v1/properties/societies/{society_id}/buildings` | Authorize path `society_id` | `property:read` | Return buildings in that society. |
| `GET /api/v1/properties/buildings/{building_id}/floors` | Resolve the stored building's society | `property:read` | Return floors for that building. A missing building returns HTTP 404. |
| `POST /api/v1/properties/unit-types` | Authorize body `society_id` | `property:manage` | Create the type in the authorized society. |
| `GET /api/v1/properties/societies/{society_id}/unit-types` | Authorize path `society_id` | `property:read` | Return unit types in that society. |
| `POST /api/v1/properties/units` | Authorize body `society_id` | `property:manage` | Building and optional unit type must belong to the society. Floor must belong to the building. |
| `GET /api/v1/properties/societies/{society_id}/units` | Authorize path `society_id` | `property:read` | Limit results to the society even when filtered by building. |
| `PATCH /api/v1/properties/units/{unit_id}` | Resolve the stored unit's society | `property:manage` | Update that unit. A replacement unit type must belong to the same society. |
| `POST /api/v1/residents` | Authorize body `society_id` | `resident:manage` | Unit must belong to the society. Creates a person without reusing or editing a matching identity. |
| `GET /api/v1/residents/societies/{society_id}` | Authorize path `society_id` | `resident:read` | Self-service sees its own active resident rows. Add `resident:manage` for society-wide results. |
| `POST /api/v1/residents/family-members` | Resolve the society of body `resident_id` | `resident:manage` | Attach an unlinked family row to the authorized resident. |
| `POST /api/v1/residents/emergency-contacts` | Resolve the society of body `resident_id` | `resident:manage` | Attach an unlinked emergency contact to the authorized resident. |
| `GET /api/v1/residents/{resident_id}` | Resolve the stored resident's society | `resident:read` | Self-service sees its own active resident profile. Add `resident:manage` for society-wide access. |
| `GET /api/v1/residents/{resident_id}/family-members` | Resolve the stored resident's society | `resident:read` | Scope to the authorized parent. In self-service, linked global person IDs are null. |
| `GET /api/v1/residents/{resident_id}/emergency-contacts` | Resolve the stored resident's society | `resident:read` | Scope to the authorized parent. Self-service may read its own contact snapshots with linked global person IDs set to null. |

## Personal record authorization

Every request applies three checks in order. Authenticate the account and
authorize the selected society, evaluate the action grants within that
membership, then restrict the database query to eligible records. The explicit
platform account flag bypasses society membership and role grants. Global person
linking restrictions also apply to platform operators.

The routes below use `/api/v1/{resource}/societies/{society_id}`. Each detail,
update or transition adds its record UUID to that path. Self-service uses
`resident:read` and the active person attached to the authenticated account.
All writes are administrative.

| Resource and operation | Society-wide grants | Self-service record predicate and projection |
| --- | --- | --- |
| `occupancies` GET list/detail | `resident:read` + `resident:manage` | Occupancy names the caller as its person. |
| `occupancies` POST check-in, POST `/{id}/check-out` | `resident:manage` | Unavailable. |
| `ownerships` GET list/detail | `property:read` + `resident:manage` | Ownership names the caller as its owner. Another person's share in the same unit stays private. |
| `ownerships` POST create, PATCH detail, POST `/{id}/transfer` | `property:manage` + `resident:manage` | Unavailable. |
| `leases` GET list/detail | `property:read` + `resident:manage` | Lease names the caller as tenant or lessor. The other party's person ID is null. A tenant filter for another person returns an empty list. |
| `leases` POST create, PATCH detail, POST `/{id}/end` | `property:manage` + `resident:manage` | Unavailable. |
| `vehicles` GET list/detail | `property:read` + `resident:manage` | Vehicle names the caller as its person. Unit-only vehicles and other people's vehicles stay private. |
| `vehicles` POST register, PATCH detail, POST `/{id}/deactivate` | `property:manage` + `resident:manage` | Unavailable. |
| `GET /api/v1/audit-logs` | `audit:read` + `resident:manage` for personal society events. Account-wide events require the explicit platform flag. | `audit:read` alone sees society and RBAC configuration events only. Excluded events are also excluded from totals. |

An active resident relationship links a person to their own address and profile.
Sharing a unit, an existing family link, or the family app-access flag gives no
right to the host's profile, contacts, or records. Family members with a direct
personal record may read that record under the same self-service rules. Guards,
security supervisors, facility managers and finance staff have no seeded
personal access. Auditors and committee readers can use their existing
`resident:read` grant only for directly linked personal records. The admin scope
requires the grants in the matrix regardless of role title.

HTTP 401 means the account could not be authenticated. HTTP 403 means the
explicit society or action is unauthorized. Direct resident UUID routes return
the same HTTP 404 for a missing resident or an inaccessible one, including
contact writes. History detail routes return HTTP 404 when an ID is absent from
the authorized society and person query. List filters intersect with record
scope and return an empty list when no rows are visible.

### Person registration and linking

Resident creation checks normalized email and phone against known contact
records. A collision returns a generic HTTP 409 for verified identity review.
The endpoint never changes an existing person or attaches a new resident to one
on the strength of overlapping contact details. Family and emergency-contact
creation reject any supplied global `person_id` with the same HTTP 404.
Existing contact links are preserved, and unlinked entries remain supported.

Staff directory access is purpose-specific. Phase 1 grants no general staff
directory or extra fields. Any approved staff workflow needs its own permission,
record filters and minimum-field response. Dependent delegation is denied until
the relationship, consent, scope, expiry and revocation have been verified.

Existing-person linkage belongs to verified onboarding. Contact matches never
merge identities, authorize a link or update an existing person. Shared contact
details can be legitimate, so there is no global contact uniqueness constraint.
The existing collision check can signal that a contact requires review to an
authorized writer. It is not an identity proof or a cross-workflow concurrency
guarantee. Onboarding must define proof, approval, transactional duplicate and
retry handling, and reconciliation of legacy links and move-in/move-out status
before it grants household delegation or creates an existing-person link.

### Phase 1 occupancy and lifecycle

Check-in requires an existing active or inactive resident relationship for the
same person, society and unit. Onboarding supplies that relationship before
check-in. Registering an active resident or checking a resident in marks the
unit occupied. Checkout closes the history row and inactivates the matching
resident relationship after its last open period. Other active household members
keep the unit occupied. The person's centralized profile stays active.

Check-in and checkout apply when the request executes. History dates remain
inclusive, and an omitted checkout date uses the server's current date. The API
has no scheduled transitions or bulk reconciliation of legacy records. An
explicit unit status edit must agree with its active residents. Configured
statuses are available for units without active residents.

Vehicle registration and update check current resident eligibility for a
person-and-unit pairing. Checkout preserves the existing vehicle registration
and association. An active vehicle registration alone confers no unit access.
The occupancy and vehicle checks coordinate on the unit row.

Ownership and lease contracts do not change occupancy by themselves. Their
existing rows are retained when closed or transferred. Transfer preserves an
existing end date on the successor and rejects a date outside the source period.

### Onboarding handoff for Madhur

- Approval must establish the resident-to-unit relationship for the same
  verified person, unit and society before check-in. Create or activate the
  appropriate membership and roles only after the approval decision.
- Existing-person linkage requires proof and consent and must handle retries
  and concurrent approvals transactionally. A matching email or phone is a
  review signal. Preserve existing person records and legacy links during review.
- Dependent access stays denied until the relationship, scope, expiry and
  revocation are verified. Capture who approved the request and keep the
  decision history.
- Use the [authentication API contract](authentication.md#api-contract) for
  session behavior and the [legacy reconciliation policy](phase1-migration-runbook.md#legacy-occupancy-reconciliation)
  for discrepancies found during onboarding. The approval workflow remains pending.

## Tenant-Aware Authorization

Authorization must use the authenticated tenant context.

The API must not trust an arbitrary society_id supplied by the client.

The existing tenant-context dependency resolves the requested society through the authenticated user's active membership.

Therefore, permissions from another society must not grant access.

Cross-tenant access attempts must be rejected.

## Super Admin

A Platform Super Admin has platform-level access.

The existing tenant-context implementation represents this using a platform-level context without a society membership.

The permission dependency therefore allows the Super Admin to proceed without requiring a society-specific role assignment.

## Error Convention

Authentication failures use HTTP 401.

Authorization failures use HTTP 403.

For insufficient permissions, the current authorization dependency returns:

{ "detail": "Insufficient permissions." }

## Security Rules

1. Authorization is enforced server-side.
2. Hiding a UI menu is not considered authorization.
3. Protected APIs must declare their authorization requirement.
4. Tenant scope must be enforced where applicable.
5. Client-supplied society_id must not bypass tenant context.
6. Cross-society access must be rejected.
7. Permission-denied behavior must have automated tests.
8. Database schema changes must use Alembic migrations.

## Phase 0 Scope

Phase 0 provides the reusable RBAC foundation:

- Role model
- Permission model
- Role-permission mapping
- Membership-role mapping
- Permission dependency
- Tenant-aware authorization
- Permission error handling
- Authorization tests

Full role/permission management APIs and the complete business permission catalogue belong to later Prototype 1 work and should be implemented as separate increments.
