from __future__ import annotations

from uuid import UUID

from fastapi import Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import TenantContext, get_tenant_context
from app.models.rbac import Permission, Role, RolePermission, UserRole


def check_tenant_permission(
    db: Session, tenant_context: TenantContext, permission_code: str
) -> None:
    """Check an action after the authenticated user's tenant has been resolved."""
    # Only the platform-admin path in tenant resolution omits a membership.
    if tenant_context.membership_id is None:
        return

    statement = (
        select(Permission.permission_id)
        .join(
            RolePermission,
            RolePermission.permission_id == Permission.permission_id,
        )
        .join(UserRole, UserRole.role_id == RolePermission.role_id)
        .join(Role, Role.role_id == UserRole.role_id)
        .where(
            UserRole.membership_id == tenant_context.membership_id,
            Role.is_active.is_(True),
            Permission.code == permission_code,
            UserRole.status == "ACTIVE",
            UserRole.valid_from <= func.now(),
            (UserRole.valid_to.is_(None) | (UserRole.valid_to > func.now())),
        )
    )
    if db.scalar(statement) is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions.",
        )


def require_permission(permission_code: str):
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
        check_tenant_permission(db, tenant_context, permission_code)
        return tenant_context

    return permission_dependency
