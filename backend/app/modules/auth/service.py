from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.rbac import membership_grants
from app.core.security import hash_password, normalize_email
from app.models.person import Person
from app.models.user import SocietyMembership, User
from app.modules.audit.service import audit_service
from app.modules.auth.repository import AuthRepository
from app.modules.auth.session_repository import SessionRepository
from app.modules.society.repository import SocietyRepository
from app.modules.auth.schemas import (
    CurrentUserResponse,
    MembershipSummary,
    SocietyAdminDirectoryPage,
    SocietyAdminCreateRequest,
    SocietyAdminCreateResponse,
    SocietyAdminResponse,
    SocietyAdminUpdateRequest,
    SocietyAdminPersonResponse,
    SocietyMembershipCreateRequest,
    SocietyMembershipCreateResponse,
    SocietyMembershipUpdateRequest,
)


class AuthService:
    def __init__(
        self,
        repository: Optional[AuthRepository] = None,
        society_repository: Optional[SocietyRepository] = None,
    ) -> None:
        self.repository = repository or AuthRepository()
        self.society_repository = society_repository or SocietyRepository()
        self.sessions = SessionRepository()

    def list_society_admins(
        self, db: Session, society_id: UUID, search: str | None, limit: int, offset: int,
    ) -> SocietyAdminDirectoryPage:
        if self.society_repository.get_by_id(db, society_id) is None:
            raise HTTPException(status_code=404, detail="Society not found.")
        rows, total = self.repository.list_society_admins(db, society_id, search, limit, offset)
        return SocietyAdminDirectoryPage(items=rows, total=total, limit=limit, offset=offset)

    def create_society_membership(
        self,
        db: Session,
        user_id: UUID,
        data: SocietyMembershipCreateRequest,
        actor_user_id: Optional[UUID] = None,
    ) -> SocietyMembershipCreateResponse:
        user = self.repository.get_user_by_id(db, user_id)
        if user is None or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Active user not found.",
            )

        society = self.society_repository.get_by_id(db, data.society_id)
        if society is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Society not found.",
            )
        if society.status != "ACTIVE":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Society is not active.",
            )

        existing = self.repository.get_membership_for_user_in_society(
            db,
            user_id,
            data.society_id,
        )
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A membership already exists for this user and society.",
            )

        membership = SocietyMembership(
            user_id=user_id,
            society_id=data.society_id,
            status="ACTIVE",
        )
        try:
            self.repository.create_membership(db, membership)
            audit_service.record(
                db,
                action="society_admin_assigned",
                entity_type="society_membership",
                entity_id=membership.membership_id,
                actor_user_id=actor_user_id,
                society_id=data.society_id,
                after_data={"user_id": str(user_id), "status": membership.status},
            )
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A membership already exists for this user and society.",
            ) from None
        except Exception:
            db.rollback()
            raise

        return SocietyMembershipCreateResponse.model_validate(membership)

    def create_society_admin(
        self,
        db: Session,
        data: SocietyAdminCreateRequest,
        actor_user_id: Optional[UUID] = None,
    ) -> SocietyAdminCreateResponse:
        email = normalize_email(str(data.email))
        if (
            self.repository.get_user_by_email(db, email)
            or self.repository.get_person_by_email(db, email)
            or (data.phone and self.repository.get_person_by_phone(db, data.phone))
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account already exists with one or more provided contact details.",
            )

        person = Person(
            full_name=f"{data.first_name} {data.last_name}",
            email=email,
            mobile=data.phone,
            gender=data.gender,
            date_of_birth=data.dob,
        )
        user = User(
            email=email,
            password_hash=hash_password(data.initial_password.get_secret_value()),
            person=person,
            is_active=True,
            is_super_admin=False,
        )

        try:
            self.repository.create_person(db, person)
            self.repository.create_user(db, user)
            audit_service.record(
                db,
                action="society_admin_created",
                entity_type="user",
                entity_id=user.user_id,
                actor_user_id=actor_user_id,
                after_data={"is_active": user.is_active},
            )
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account already exists with one or more provided contact details.",
            ) from None
        except Exception:
            db.rollback()
            raise

        return SocietyAdminCreateResponse(
            user_id=user.user_id,
            email=user.email,
            is_active=user.is_active,
            is_super_admin=user.is_super_admin,
            person=SocietyAdminPersonResponse.model_validate(person),
        )

    def update_society_admin(
        self,
        db: Session,
        user_id: UUID,
        data: SocietyAdminUpdateRequest,
        actor_user_id: Optional[UUID] = None,
    ) -> SocietyAdminResponse:
        user = self.repository.lock_user(db, user_id)
        memberships = [] if user is None else self.repository.get_memberships_for_user(db, user_id)
        if user is None or user.is_super_admin or user.person is None or not memberships:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Society admin not found.")

        before = {
            "email": user.email,
            "full_name": user.person.full_name,
            "mobile": user.person.mobile,
            "gender": user.person.gender,
            "date_of_birth": user.person.date_of_birth,
            "is_active": user.is_active,
        }
        values = data.model_dump(exclude_unset=True)
        email = values.pop("email", None)
        if email is not None:
            normalized_email = normalize_email(str(email))
            existing = self.repository.get_user_by_email(db, normalized_email)
            if existing is not None and existing.user_id != user.user_id:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already in use.")
            user.email = normalized_email
            user.person.email = normalized_email
        is_active = values.pop("is_active", None)
        if is_active is not None:
            user.is_active = is_active
        first_name = values.pop("first_name", None)
        last_name = values.pop("last_name", None)
        if first_name is not None or last_name is not None:
            current_first, _, current_last = user.person.full_name.partition(" ")
            user.person.full_name = " ".join(
                item for item in (first_name or current_first, last_name or current_last) if item
            )
        if "phone" in values:
            user.person.mobile = values.pop("phone")
        if "dob" in values:
            user.person.date_of_birth = values.pop("dob")
        for field, value in values.items():
            setattr(user.person, field, value)

        after = {
            "email": user.email,
            "full_name": user.person.full_name,
            "mobile": user.person.mobile,
            "gender": user.person.gender,
            "date_of_birth": user.person.date_of_birth,
            "is_active": user.is_active,
        }
        revoke_sessions = not user.is_active or before["email"] != after["email"]
        try:
            if revoke_sessions:
                self.sessions.revoke_for_user(db, user_id, datetime.now(timezone.utc))
            audit_service.record(
                db,
                action="society_admin_updated",
                entity_type="user",
                entity_id=user.user_id,
                actor_user_id=actor_user_id,
                before_data={"is_active": before["is_active"]},
                after_data={
                    "is_active": after["is_active"],
                    "changed_fields": sorted(field for field in before if before[field] != after[field]),
                    "sessions_revoked": revoke_sessions,
                },
            )
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Admin update conflicts with existing data.") from None
        db.refresh(user)
        return SocietyAdminResponse.model_validate(user)

    def update_membership(
        self,
        db: Session,
        membership_id: UUID,
        data: SocietyMembershipUpdateRequest,
        actor_user_id: Optional[UUID] = None,
    ) -> SocietyMembershipCreateResponse:
        membership = self.repository.get_membership_by_id(db, membership_id)
        if membership is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Membership not found.")
        society = self.society_repository.get_by_id(db, membership.society_id)
        if data.status == "ACTIVE" and (society is None or society.status != "ACTIVE"):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Society is not active.")
        before = {"status": membership.status}
        membership.status = data.status
        audit_service.record(
            db,
            action="society_admin_membership_updated",
            entity_type="society_membership",
            entity_id=membership.membership_id,
            actor_user_id=actor_user_id,
            society_id=membership.society_id,
            before_data=before,
            after_data={"status": membership.status},
        )
        db.commit()
        db.refresh(membership)
        return SocietyMembershipCreateResponse.model_validate(membership)

    def get_current_user(self, db: Session, user: User) -> CurrentUserResponse:
        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid authentication credentials.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        memberships = self.repository.get_active_memberships_for_user(
            db,
            user.user_id,
        )
        grants = membership_grants(db, [item.membership_id for item in memberships])
        summaries = []
        for item in memberships:
            roles, permissions = grants[item.membership_id]
            summaries.append(MembershipSummary(
                membership_id=item.membership_id,
                society_id=item.society_id,
                society_name=item.society.name,
                status=item.status,
                roles=sorted(roles),
                permissions=sorted(permissions),
            ))
        return CurrentUserResponse(
            user_id=user.user_id,
            email=user.email,
            person_id=user.person_id,
            is_super_admin=user.is_super_admin,
            is_active=user.is_active,
            memberships=summaries,
        )
