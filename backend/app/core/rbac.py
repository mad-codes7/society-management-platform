from __future__ import annotations

from uuid import UUID

from fastapi import Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import TenantContext, get_tenant_context
from app.models.rbac import Permission, Role, RolePermission, UserRole


def tenant_permission_codes(
    db: Session, tenant_context: TenantContext, *permission_codes: str
) -> set[str]:
    """Return the requested action grants for an already authorized tenant."""
    # Only the platform-admin path in tenant resolution omits a membership.
    if tenant_context.membership_id is None:
        return set(permission_codes)

    return set(db.scalars(effective_grants(tenant_context, *permission_codes)))


def effective_grants(tenant_context: TenantContext, *permission_codes: str):
    return (
        select(Permission.code, UserRole.valid_to)
        .join(
            RolePermission,
            RolePermission.permission_id == Permission.permission_id,
        )
        .join(UserRole, UserRole.role_id == RolePermission.role_id)
        .join(Role, Role.role_id == UserRole.role_id)
        .where(
            UserRole.membership_id == tenant_context.membership_id,
            Role.is_active.is_(True),
            Permission.code.in_(permission_codes),
            UserRole.status == "ACTIVE",
            UserRole.valid_from <= func.now(),
            (UserRole.valid_to.is_(None) | (UserRole.valid_to > func.now())),
        )
    )


def check_tenant_permission(
    db: Session, tenant_context: TenantContext, *permission_codes: str
) -> None:
    if not set(permission_codes).issubset(
        tenant_permission_codes(db, tenant_context, *permission_codes)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions.",
        )


def require_permission(*permission_codes: str):
    """
    Require a permission within the requested society.

    The society_id is taken from the API request and resolved through
    the existing tenant-context dependency.
    """

    def permission_dependency(
        society_id: UUID,
        tenant_context: TenantContext = Depends(get_tenant_context),
        db: Session = Depends(get_db),
    ):
        check_tenant_permission(db, tenant_context, *permission_codes)
        return tenant_context

    return permission_dependency
