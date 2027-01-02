from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, contains_eager

from app.core.security import normalize_email
from app.models.person import Person
from app.models.rbac import Role, UserRole, effective_role_filters
from app.models.society import Society
from app.models.user import SocietyMembership, User


def effective_membership_filters():
    return (
        SocietyMembership.status == "ACTIVE",
        SocietyMembership.joined_at <= func.now(),
        (SocietyMembership.left_at.is_(None) | (SocietyMembership.left_at > func.now())),
    )


class AuthRepository:
    def list_society_admins(self, db: Session, society_id: UUID, search: str | None, limit: int, offset: int):
        stmt = (
            select(
                Person.full_name.label("display_name"),
                User.user_id,
                User.is_active,
                SocietyMembership.membership_id,
                SocietyMembership.status.label("membership_status"),
                SocietyMembership.joined_at,
                SocietyMembership.left_at,
                UserRole.valid_to.label("role_valid_to"),
            )
            .select_from(SocietyMembership)
            .join(User, User.user_id == SocietyMembership.user_id)
            .join(Person, Person.person_id == User.person_id)
            .join(UserRole, UserRole.membership_id == SocietyMembership.membership_id)
            .join(Role, Role.role_id == UserRole.role_id)
            .join(Society, Society.society_id == SocietyMembership.society_id)
            .where(
                SocietyMembership.society_id == society_id,
                Society.status == "ACTIVE",
                User.is_active.is_(True),
                Role.code == "society_admin",
                *effective_membership_filters(),
                *effective_role_filters(),
            )
        )
        if search:
            stmt = stmt.where(Person.full_name.icontains(search, autoescape=True))
        total = db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = db.execute(stmt.order_by(func.lower(Person.full_name), SocietyMembership.membership_id)
                          .limit(limit).offset(offset)).mappings().all()
        return rows, total

    def get_user_by_email(self, db: Session, email: str) -> Optional[User]:
        statement = select(User).where(func.lower(User.email) == normalize_email(email))
        return db.scalar(statement)

    def get_user_by_id(self, db: Session, user_id: UUID) -> Optional[User]:
        return db.get(User, user_id)

    def lock_user(self, db: Session, user_id: UUID) -> User | None:
        return db.get(User, user_id, with_for_update=True, populate_existing=True)

    def get_membership_by_id(
        self, db: Session, membership_id: UUID
    ) -> Optional[SocietyMembership]:
        return db.get(SocietyMembership, membership_id)

    def get_memberships_for_user(
        self, db: Session, user_id: UUID
    ) -> list[SocietyMembership]:
        statement = select(SocietyMembership).where(
            SocietyMembership.user_id == user_id
        )
        return list(db.scalars(statement).all())

    def get_person_by_email(self, db: Session, email: str) -> Optional[Person]:
        statement = select(Person).where(func.lower(Person.email) == normalize_email(email))
        return db.scalar(statement)

    def get_person_by_phone(self, db: Session, phone: str) -> Optional[Person]:
        statement = select(Person).where(Person.mobile == phone)
        return db.scalar(statement)

    def create_person(self, db: Session, person: Person) -> Person:
        db.add(person)
        db.flush()
        return person

    def create_user(self, db: Session, user: User) -> User:
        db.add(user)
        db.flush()
        return user

    def get_membership_for_user_in_society(
        self,
        db: Session,
        user_id: UUID,
        society_id: UUID,
    ) -> Optional[SocietyMembership]:
        statement = select(SocietyMembership).where(
            SocietyMembership.user_id == user_id,
            SocietyMembership.society_id == society_id,
        )
        return db.scalar(statement)

    def create_membership(
        self,
        db: Session,
        membership: SocietyMembership,
    ) -> SocietyMembership:
        db.add(membership)
        db.flush()
        return membership

    def get_active_memberships_for_user(
        self,
        db: Session,
        user_id: UUID,
    ) -> list[SocietyMembership]:
        statement = (
            select(SocietyMembership)
            .join(Society, Society.society_id == SocietyMembership.society_id)
            .options(contains_eager(SocietyMembership.society))
            .where(
                SocietyMembership.user_id == user_id,
                Society.status == "ACTIVE",
                *effective_membership_filters(),
            )
            .order_by(SocietyMembership.created_at)
        )
        return list(db.scalars(statement).all())

    def get_active_membership_for_user_in_society(
        self,
        db: Session,
        user_id: UUID,
        society_id: UUID,
    ) -> Optional[SocietyMembership]:
        statement = select(SocietyMembership).where(
            SocietyMembership.user_id == user_id,
            SocietyMembership.society_id == society_id,
            *effective_membership_filters(),
        )
        return db.scalar(statement)

    def update_last_login_at(self, db: Session, user: User) -> User:
        user.last_login_at = datetime.now(timezone.utc)
        db.flush()
        return user
