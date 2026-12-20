from __future__ import annotations
from typing import Optional, List
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.personal_records import PersonalReadScope
from app.models.person import EmergencyContact, FamilyMember, Person, Resident
from app.models.user import User


class ResidentRepository:

    # Person methods
    def contact_in_use(
        self, db: Session, email: str | None, phone_digits: str | None
    ) -> bool:
        if email and (
            db.scalar(select(Person.person_id).where(func.lower(func.trim(Person.email)) == email).limit(1))
            or db.scalar(select(User.user_id).where(func.lower(func.trim(User.email)) == email).limit(1))
        ):
            return True
        if phone_digits:
            digits = func.regexp_replace(Person.mobile, r"[^0-9]", "", "g")
            return db.scalar(select(Person.person_id).where(digits == phone_digits).limit(1)) is not None
        return False

    def create_person(self, db: Session, person: Person) -> Person:
        db.add(person)
        db.flush()
        db.refresh(person)
        return person

    # Resident methods
    def create_resident(self, db: Session, resident: Resident) -> Resident:
        db.add(resident)
        db.flush()
        db.refresh(resident)
        return resident

    def get_resident_society_id(self, db: Session, resident_id: UUID) -> UUID | None:
        return db.scalar(select(Resident.society_id).where(Resident.resident_id == resident_id))

    def _resident_query(self, scope: PersonalReadScope):
        query = select(Resident).where(Resident.society_id == scope.society_id)
        if scope.person_id is not None:
            query = query.where(Resident.person_id == scope.person_id, Resident.status == "ACTIVE")
        return query.options(joinedload(Resident.person))

    def get_resident_by_id(
        self, db: Session, scope: PersonalReadScope, resident_id: UUID
    ) -> Optional[Resident]:
        return db.scalar(self._resident_query(scope).where(Resident.resident_id == resident_id))

    def list_residents_by_society(
        self, db: Session, scope: PersonalReadScope, unit_id: Optional[UUID] = None
    ) -> List[Resident]:
        query = self._resident_query(scope)
        if unit_id:
            query = query.where(Resident.unit_id == unit_id)
        return list(db.scalars(query.order_by(Resident.created_at.desc())).all())

    # FamilyMember methods
    def create_family_member(self, db: Session, family_member: FamilyMember) -> FamilyMember:
        db.add(family_member)
        db.flush()
        db.refresh(family_member)
        return family_member

    def list_family_members(self, db: Session, resident: Resident) -> List[FamilyMember]:
        stmt = select(FamilyMember).where(
            FamilyMember.society_id == resident.society_id,
            FamilyMember.resident_id == resident.resident_id,
        )
        return list(db.scalars(stmt).all())

    # EmergencyContact methods
    def create_emergency_contact(self, db: Session, contact: EmergencyContact) -> EmergencyContact:
        db.add(contact)
        db.flush()
        db.refresh(contact)
        return contact

    def list_emergency_contacts(self, db: Session, resident: Resident) -> List[EmergencyContact]:
        stmt = select(EmergencyContact).where(
            EmergencyContact.society_id == resident.society_id,
            EmergencyContact.resident_id == resident.resident_id,
        )
        return list(db.scalars(stmt).all())
