from __future__ import annotations
import re
from typing import Optional, List
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.personal_records import PersonalReadScope
from app.core.security import normalize_email
from app.models.history import OccupancyHistory
from app.models.person import EmergencyContact, FamilyMember, Person, Resident
from app.modules.audit.service import audit_service
from app.modules.property.repository import PropertyRepository
from app.modules.residents.repository import ResidentRepository
from app.modules.residents.schemas import (
    EmergencyContactCreate,
    FamilyMemberCreate,
    ResidentCreate,
)


class ResidentService:

    def __init__(self):
        self.repository = ResidentRepository()
        self.property_repository = PropertyRepository()

    def create_resident(self, db: Session, data: ResidentCreate, actor_user_id: UUID) -> Resident:
        unit = self.property_repository.lock_unit(db, data.society_id, data.unit_id)
        if unit is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unit does not exist or does not belong to the specified society.",
            )

        email = normalize_email(data.person.email) if data.person.email else None
        phone = data.person.phone.strip() if data.person.phone else None
        phone_digits = re.sub(r"[^0-9]", "", phone) if phone else None
        if self.repository.contact_in_use(db, email, phone_digits):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Person details could not be registered. Verified identity review is required.",
            )

        person = self.repository.create_person(db, Person(
            full_name=f"{data.person.first_name} {data.person.last_name}",
            email=email,
            mobile=phone or None,
            gender=data.person.gender,
            date_of_birth=data.person.dob,
            profile_photo_path=data.person.avatar_url,
        ))

        resident = Resident(
            society_id=data.society_id,
            unit_id=data.unit_id,
            person_id=person.person_id,
            resident_type=data.resident_type,
            status=data.occupancy_status,
            is_primary=data.is_primary_contact,
        )

        resident = self.repository.create_resident(db, resident)
        if resident.status == "ACTIVE":
            unit.occupancy_status = "OCCUPIED"
        if data.move_in_date is not None:
            db.add(
                OccupancyHistory(
                    society_id=data.society_id,
                    unit_id=data.unit_id,
                    person_id=person.person_id,
                    occupancy_type=data.resident_type,
                    move_in_date=data.move_in_date,
                    status=data.occupancy_status,
                )
            )
        audit_service.record(
            db, action="resident_created", entity_type="resident",
            entity_id=resident.resident_id, actor_user_id=actor_user_id, society_id=resident.society_id,
        )
        db.commit()
        db.refresh(resident)
        return resident

    def get_resident(self, db: Session, scope: PersonalReadScope, resident_id: UUID) -> Resident:
        resident = self.repository.get_resident_by_id(db, scope, resident_id)
        if not resident:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Resident not found.",
            )
        return resident

    def list_residents(
        self, db: Session, scope: PersonalReadScope, unit_id: Optional[UUID] = None
    ) -> List[Resident]:
        return self.repository.list_residents_by_society(db, scope, unit_id)

    def add_family_member(
        self, db: Session, resident: Resident, data: FamilyMemberCreate, actor_user_id: UUID
    ) -> FamilyMember:
        self._require_unlinked_contact(data.person_id)

        if any((data.name, data.phone, data.gender)) or data.is_dependent is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="name, phone, gender and is_dependent are legacy fields without V2 destinations.",
            )

        family_member = FamilyMember(
            society_id=resident.society_id,
            resident_id=resident.resident_id,
            relationship=data.relationship,
            emergency_contact=data.emergency_contact,
            app_access_enabled=data.app_access_enabled,
        )
        family_member = self.repository.create_family_member(db, family_member)
        audit_service.record(
            db, action="family_member_created", entity_type="family_member",
            entity_id=family_member.family_member_id, actor_user_id=actor_user_id, society_id=resident.society_id,
        )
        db.commit()
        db.refresh(family_member)
        return family_member

    def list_family_members(self, db: Session, resident: Resident) -> List[FamilyMember]:
        return self.repository.list_family_members(db, resident)

    def add_emergency_contact(
        self, db: Session, resident: Resident, data: EmergencyContactCreate, actor_user_id: UUID
    ) -> EmergencyContact:
        self._require_unlinked_contact(data.person_id)
        contact = EmergencyContact(
            society_id=resident.society_id,
            resident_id=resident.resident_id,
            name=data.name,
            relationship=data.relationship,
            mobile=data.mobile or data.phone,
            priority=data.priority,
        )
        contact = self.repository.create_emergency_contact(db, contact)
        audit_service.record(
            db, action="emergency_contact_created", entity_type="emergency_contact",
            entity_id=contact.emergency_contact_id, actor_user_id=actor_user_id, society_id=resident.society_id,
        )
        db.commit()
        db.refresh(contact)
        return contact

    def list_emergency_contacts(self, db: Session, resident: Resident) -> List[EmergencyContact]:
        return self.repository.list_emergency_contacts(db, resident)

    @staticmethod
    def _require_unlinked_contact(person_id: UUID | None) -> None:
        if person_id is not None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="An eligible person link was not found.",
            )
