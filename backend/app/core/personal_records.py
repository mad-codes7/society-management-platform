from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import TenantContext, get_current_user, get_tenant_context
from app.core.rbac import tenant_permission_codes
from app.models.user import User


@dataclass(frozen=True)
class PersonalReadScope:
    society_id: UUID
    # Only an authorized administrative read may omit the person constraint.
    person_id: UUID | None


def resolve_personal_read(
    db: Session, tenant: TenantContext, user: User, admin_read_permission: str
) -> PersonalReadScope:
    grants = tenant_permission_codes(
        db, tenant, admin_read_permission, "resident:manage", "resident:read"
    )
    if {admin_read_permission, "resident:manage"} <= grants:
        return PersonalReadScope(tenant.society_id, None)
    if "resident:read" in grants and user.person_id is not None and user.person.status == "ACTIVE":
        return PersonalReadScope(tenant.society_id, user.person_id)
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions."
    )


def require_personal_read(admin_read_permission: str):
    def dependency(
        tenant: TenantContext = Depends(get_tenant_context),
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> PersonalReadScope:
        return resolve_personal_read(db, tenant, user, admin_read_permission)

    return dependency
