from __future__ import annotations

from datetime import date
from typing import Optional
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.history import OccupancyHistory
from app.modules.audit.service import audit_service
from app.modules.occupancy.repository import OccupancyRepository
from app.modules.occupancy.schemas import OccupancyCheckIn
from app.modules.property.repository import PropertyRepository


class OccupancyService:
    def __init__(self, repository: Optional[OccupancyRepository] = None) -> None:
        self.repository = repository or OccupancyRepository()
        self.properties = PropertyRepository()

    @staticmethod
    def _is_occupancy_exclusion_violation(error: IntegrityError) -> bool:
        diagnostic = getattr(error.orig, "diag", None)
        return (
            getattr(diagnostic, "constraint_name", None)
            == "ex_occupancy_history_active_person_unit_dates"
        )

    def check_in(
        self,
        db: Session,
        society_id: UUID,
        data: OccupancyCheckIn,
        actor_user_id: UUID,
        *,
        commit: bool = True,
    ) -> OccupancyHistory:
        move_in_date = data.move_in_date
        unit = self.properties.lock_unit(db, society_id, data.unit_id)
        if unit is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Unit not found in this society.",
            )
        residents = self.repository.resident_relationships(db, society_id, data.unit_id, data.person_id)
        if not residents:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Resident relationship not found for this unit.",
            )
        if self.repository.has_overlapping_record(
            db, society_id, data.unit_id, data.person_id, move_in_date
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Occupancy dates overlap an existing record for this person and unit.",
            )

        occupancy = OccupancyHistory(
            society_id=society_id,
            unit_id=data.unit_id,
            person_id=data.person_id,
            occupancy_type=data.occupancy_type,
            move_in_date=move_in_date,
            status="ACTIVE",
        )
        try:
            occupancy = self.repository.create(db, occupancy)
            if not any(resident.status == "ACTIVE" for resident in residents):
                residents[0].status = "ACTIVE"
            unit.occupancy_status = "OCCUPIED"
            audit_service.record(
                db,
                action="occupancy_checked_in",
                entity_type="occupancy_history",
                entity_id=occupancy.occupancy_id,
                actor_user_id=actor_user_id,
                society_id=society_id,
                after_data={
                    "occupancy_type": occupancy.occupancy_type,
                    "move_in_date": occupancy.move_in_date.isoformat(),
                },
            )
            if commit:
                db.commit()
                db.refresh(occupancy)
            else:
                db.flush()
            return occupancy
        except IntegrityError as error:
            if commit:
                db.rollback()
            if self._is_occupancy_exclusion_violation(error):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Occupancy dates overlap an existing record for this person and unit.",
                ) from None
            raise

    def check_out(
        self,
        db: Session,
        society_id: UUID,
        occupancy_id: UUID,
        move_out_date_value: date | None,
        actor_user_id: UUID,
    ) -> OccupancyHistory:
        move_out_date = move_out_date_value or date.today()
        unit_id = self.repository.unit_for_record(db, society_id, occupancy_id)
        unit = self.properties.lock_unit(db, society_id, unit_id) if unit_id is not None else None
        if unit is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Occupancy record not found in this society."
            )
        occupancy = self.repository.get(db, society_id, occupancy_id, for_update=True)
        if occupancy is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Occupancy record not found in this society.",
            )
        if occupancy.status != "ACTIVE":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Occupancy record is already inactive.",
            )
        if move_out_date < occupancy.move_in_date:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="move_out_date cannot be before move_in_date.",
            )

        before = {
            "status": occupancy.status,
            "move_out_date": (
                occupancy.move_out_date.isoformat()
                if occupancy.move_out_date is not None
                else None
            ),
        }
        occupancy.move_out_date = move_out_date
        occupancy.status = "INACTIVE"
        try:
            db.flush()
            if not self.repository.has_open_period(db, society_id, unit.unit_id, occupancy.person_id):
                for resident in self.repository.resident_relationships(
                    db, society_id, unit.unit_id, occupancy.person_id
                ):
                    if resident.status == "ACTIVE":
                        resident.status = "INACTIVE"
                db.flush()
            unit.occupancy_status = "OCCUPIED" if self.properties.has_active_residents(db, unit) else "VACANT"
            audit_service.record(
                db,
                action="occupancy_checked_out",
                entity_type="occupancy_history",
                entity_id=occupancy.occupancy_id,
                actor_user_id=actor_user_id,
                society_id=society_id,
                before_data=before,
                after_data={
                    "status": occupancy.status,
                    "move_out_date": occupancy.move_out_date.isoformat(),
                },
            )
            db.commit()
            db.refresh(occupancy)
            return occupancy
        except IntegrityError:
            db.rollback()
            raise

    def get(
        self,
        db: Session,
        society_id: UUID,
        occupancy_id: UUID,
        *,
        viewer_person_id: UUID | None = None,
    ) -> OccupancyHistory:
        occupancy = self.repository.get(db, society_id, occupancy_id, viewer_person_id=viewer_person_id)
        if occupancy is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Occupancy record not found in this society.",
            )
        return occupancy

    def list(
        self,
        db: Session,
        society_id: UUID,
        unit_id: Optional[UUID],
        person_id: Optional[UUID],
        *,
        viewer_person_id: UUID | None = None,
    ) -> list[OccupancyHistory]:
        return self.repository.list(db, society_id, unit_id, person_id, viewer_person_id=viewer_person_id)


occupancy_service = OccupancyService()