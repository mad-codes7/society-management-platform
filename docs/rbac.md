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
active, unexpired membership in the target active society. The Platform Super
Admin account flag grants the existing platform-wide bypass. A membership role
named Platform Super Admin grants its permissions within that membership.

The matrix references these seeded grants. Custom roles follow the same
permission checks.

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
| `POST /api/v1/residents` | Authorize body `society_id` | `resident:manage` | Unit must belong to the society. Safe reuse of a shared person record is an OM-02B requirement. |
| `GET /api/v1/residents/societies/{society_id}` | Authorize path `society_id` | `resident:read` | Limit results to the society even when filtered by unit. Household and directory field scope are OM-02B requirements. |
| `POST /api/v1/residents/family-members` | Resolve the society of body `resident_id` | `resident:manage` | Attach the record to that resident. Verify eligibility of an optional linked person in OM-02B. |
| `POST /api/v1/residents/emergency-contacts` | Resolve the society of body `resident_id` | `resident:manage` | Attach the record to that resident. Verify eligibility of an optional linked person in OM-02B. |
| `GET /api/v1/residents/{resident_id}` | Resolve the stored resident's society | `resident:read` | Return that resident. Household and response field scope are OM-02B requirements. |
| `GET /api/v1/residents/{resident_id}/family-members` | Resolve the stored resident's society | `resident:read` | Return family members for that resident. Household authorization is an OM-02B requirement. |
| `GET /api/v1/residents/{resident_id}/emergency-contacts` | Resolve the stored resident's society | `resident:read` | Return contacts for that resident. Household and sensitive field access are OM-02B requirements. |

OM-02A enforces action and society scope. A member with `resident:read` can still
read records across households in that society. Before OM-02B, confirm which
resident, family and emergency-contact fields belong in a society-wide directory
and which roles need any access beyond their household. Confirm the policy for
verified shared person linkage and resident self-service with the onboarding
owner.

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
