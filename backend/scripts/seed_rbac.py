from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.database import SessionLocal
from app.models.rbac import Permission, Role, RolePermission

ROLES = [
    {
        "name": "Platform Super Admin",
        "code": "platform_super_admin",
        "description": "Platform-level administrator with access across societies.",
    },
    {
        "name": "Society Admin",
        "code": "society_admin",
        "description": "Administrator responsible for managing a society.",
    },
    {
        "name": "Chairman/Secretary",
        "code": "chairman_secretary",
        "description": "Society leadership role for administrative and governance activities.",
    },
    {
        "name": "Treasurer/Accountant",
        "code": "treasurer_accountant",
        "description": "Responsible for society financial and accounting activities.",
    },
    {
        "name": "Facility Manager",
        "code": "facility_manager",
        "description": "Responsible for society facilities and maintenance activities.",
    },
    {
        "name": "Security Supervisor",
        "code": "security_supervisor",
        "description": "Supervises security operations within a society.",
    },
    {
        "name": "Security Guard",
        "code": "security_guard",
        "description": "Performs security and access-control activities.",
    },
    {
        "name": "Owner/Resident",
        "code": "owner_resident",
        "description": "Society resident who owns a property.",
    },
    {
        "name": "Tenant",
        "code": "tenant",
        "description": "Resident occupying a property as a tenant.",
    },
    {
        "name": "Family Member",
        "code": "family_member",
        "description": "Family member associated with a society resident.",
    },
    {
        "name": "Vendor",
        "code": "vendor",
        "description": "External vendor providing services to the society.",
    },
    {
        "name": "Auditor/Read-only",
        "code": "auditor_read_only",
        "description": "Read-only access for auditing and review purposes.",
    },
]


# These are foundation-level permissions only.
# Module-specific permissions can be added as the corresponding
# business modules are implemented.
PERMISSIONS = [
    {
        "code": "notification:read",
        "description": "Read and acknowledge only the caller's own society inbox.",
        "module": "notifications",
    },
    {
        "code": "society:read",
        "description": "View society information.",
        "module": "society",
    },
    {
        "code": "society:manage",
        "description": "Create and update society master data.",
        "module": "society",
    },
    {
        "code": "property:read",
        "description": "View buildings, floors, and units.",
        "module": "property",
    },
    {
        "code": "property:manage",
        "description": "Manage property master data.",
        "module": "property",
    },
    {
        "code": "resident:read",
        "description": "Read personally linked records. Society-wide reads require resident:manage.",
        "module": "residents",
    },
    {
        "code": "resident:manage",
        "description": "Manage resident records and authorize society-wide personal record scope.",
        "module": "residents",
    },
    {
        "code": "audit:read",
        "description": "View audit records for the permitted society.",
        "module": "audit",
    },
    {
        "code": "security:gate:read",
        "description": "List and view gates in the authorized society.",
        "module": "security",
    },
    {
        "code": "security:gate:manage",
        "description": "Create, rename, activate and deactivate society gates.",
        "module": "security",
    },
    {
        "code": "security:guard:assign",
        "description": "List, create and revoke guard gate assignments.",
        "module": "security",
    },
    {
        "code": "security:device:manage",
        "description": "Issue pairing keys, list devices and revoke devices for a guard assignment.",
        "module": "security",
    },
    {
        "code": "visitor:gate:operate",
        "description": "Operate a gate with an effective assignment and enrolled device.",
        "module": "security",
    },
    {
        "code": "visitor:invite",
        "description": "Create visitor invitations for an authorized host unit.",
        "module": "visitor",
    },
    {
        "code": "visitor:approve",
        "description": "Approve visitor invitations for an authorized host unit.",
        "module": "visitor",
    },
    {
        "code": "visitor:revoke",
        "description": "Cancel visitor invitations or revoke active visitor passes.",
        "module": "visitor",
    },
    {
        "code": "visitor:audit:read",
        "description": "Read society-wide visitor and gate event audit history.",
        "module": "visitor",
    },
    {
        "code": "visitor:reconcile",
        "description": "Reconcile conflicted or incomplete visitor gate events.",
        "module": "visitor",
    },
    {
        "code": "onboarding:invite",
        "description": "Issue, list and revoke resident invitations in the selected society.",
        "module": "onboarding",
    },
    {
        "code": "approval:read",
        "description": "View society onboarding approval queue, details and history.",
        "module": "approvals",
    },
    {
        "code": "approval:review",
        "description": "Start review and request corrections on onboarding applications.",
        "module": "approvals",
    },
    {
        "code": "approval:decide",
        "description": "Approve or reject onboarding applications.",
        "module": "approvals",
    },
    {
        "code": "approval:document:read",
        "description": "View and download onboarding supporting documents.",
        "module": "approvals",
    },
    {
        "code": "approval:document:verify",
        "description": "Verify or reject onboarding supporting documents.",
        "module": "approvals",
    },
]


# Initial role-permission mapping.
# This is intentionally minimal because the SRS does not define
# a complete role-permission matrix.
ROLE_PERMISSIONS = {
    "Platform Super Admin": [
        "society:read", "society:manage", "property:read", "property:manage",
        "resident:read", "resident:manage",
        "audit:read",
    ],
    "Society Admin": [
        "society:read", "society:manage", "property:read", "property:manage",
        "resident:read", "resident:manage",
        "audit:read",
        "security:gate:read", "security:gate:manage", "security:guard:assign", "security:device:manage",
        "visitor:invite", "visitor:approve", "visitor:revoke", "visitor:audit:read", "visitor:reconcile",
        "approval:read", "approval:review", "approval:decide", "onboarding:invite",
        "approval:document:read", "approval:document:verify",
    ],
    "Chairman/Secretary": ["society:read", "property:read", "resident:read", "audit:read"],
    "Treasurer/Accountant": ["society:read"],
    "Facility Manager": ["society:read", "property:read", "property:manage"],
    "Security Supervisor": [
        "society:read", "property:read",
        "security:gate:read", "security:gate:manage", "security:guard:assign", "security:device:manage",
        "visitor:revoke", "visitor:audit:read", "visitor:reconcile",
    ],
    "Security Guard": ["society:read", "visitor:gate:operate"],
    "Owner/Resident": [
        "society:read", "property:read", "resident:read",
        "visitor:invite", "visitor:approve", "visitor:revoke",
    ],
    "Tenant": [
        "society:read", "property:read", "resident:read",
        "visitor:invite", "visitor:approve", "visitor:revoke",
    ],
    "Family Member": ["society:read", "resident:read"],
    "Vendor": ["society:read"],
    "Auditor/Read-only": [
        "society:read", "property:read", "resident:read", "audit:read", "visitor:audit:read",
    ],
}


def seed_roles(db) -> dict[str, Role]:
    roles: dict[str, Role] = {}

    for role_data in ROLES:
        role = db.scalar(
            select(Role).where(Role.code == role_data["code"])
        )

        if role is None:
            role = Role(**role_data)
            db.add(role)
            db.flush()
            print(f"Created role: {role.name}")
        else:
            print(f"Role already exists: {role.name}")

        roles[role_data["name"]] = role

    return roles


def seed_permissions(db) -> dict[str, Permission]:
    permissions: dict[str, Permission] = {}

    for permission_data in PERMISSIONS:
        permission = db.scalar(
            select(Permission).where(
                Permission.code == permission_data["code"]
            )
        )

        if permission is None:
            permission = Permission(**permission_data)
            db.add(permission)
            db.flush()
            print(f"Created permission: {permission.code}")
        else:
            print(f"Permission already exists: {permission.code}")

        permissions[permission.code] = permission

    return permissions


def seed_role_permissions(
    db,
    roles: dict[str, Role],
    permissions: dict[str, Permission],
) -> None:
    for role_name, permission_codes in ROLE_PERMISSIONS.items():
        role = roles[role_name]

        # Every seeded member role can access its own inbox.
        for permission_code in [*permission_codes, "notification:read"]:
            permission = permissions[permission_code]

            existing = db.scalar(
                select(RolePermission).where(
                    RolePermission.role_id == role.role_id,
                    RolePermission.permission_id == permission.permission_id,
                )
            )

            if existing is None:
                db.add(
                    RolePermission(
                        role_id=role.role_id,
                        permission_id=permission.permission_id,
                    )
                )
                print(
                    f"Mapped permission '{permission.code}' "
                    f"to role '{role.name}'"
                )
            else:
                print(
                    f"Mapping already exists: "
                    f"{role.name} -> {permission.code}"
                )


def main() -> int:
    db = SessionLocal()

    try:
        roles = seed_roles(db)
        permissions = seed_permissions(db)
        seed_role_permissions(db, roles, permissions)

        db.commit()

        print("\nRBAC seed completed successfully.")
        print(f"Roles: {len(roles)}")
        print(f"Permissions: {len(permissions)}")

        return 0

    except IntegrityError:
        db.rollback()
        print(
            "Error: database rejected the RBAC seed data.",
            file=sys.stderr,
        )
        return 1

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())