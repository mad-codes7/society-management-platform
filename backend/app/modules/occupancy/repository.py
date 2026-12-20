from __future__ import annotations

from datetime import date
from typing import Optional
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.models.history import OccupancyHistory
from app.models.person import Resident


class OccupancyRepository:
    def resident_relationships(
        self, db: Session, society_id: UUID, unit_id: UUID, person_id: UUID
    ) -> list[Resident]:
        statement = (
            select(Resident)
            .where(
                Resident.society_id == society_id,
                Resident.unit_id == unit_id,
                Resident.person_id == person_id,
                Resident.status.in_(("ACTIVE", "INACTIVE")),
            )
            .order_by(Resident.created_at.desc(), Resident.resident_id)
        )
        return list(db.scalars(statement))

    def unit_for_record(self, db: Session, society_id: UUID, occupancy_id: UUID) -> UUID | None:
        return db.scalar(select(OccupancyHistory.unit_id).where(
            OccupancyHistory.society_id == society_id,
            OccupancyHistory.occupancy_id == occupancy_id,
        ))

    def has_open_period(
        self, db: Session, society_id: UUID, unit_id: UUID, person_id: UUID
    ) -> bool:
        return bool(db.scalar(select(exists().where(
            OccupancyHistory.society_id == society_id,
            OccupancyHistory.unit_id == unit_id,
            OccupancyHistory.person_id == person_id,
            OccupancyHistory.status == "ACTIVE",
        ))))

    def has_overlapping_record(
        self,
        db: Session,
        society_id: UUID,
        unit_id: UUID,
        person_id: UUID,
        move_in_date: date,
    ) -> bool:
        return (
            db.scalar(
                select(OccupancyHistory.occupancy_id)
                .where(
                    OccupancyHistory.society_id == society_id,
                    OccupancyHistory.unit_id == unit_id,
                    OccupancyHistory.person_id == person_id,
                    (
                        OccupancyHistory.move_out_date.is_(None)
                        | (OccupancyHistory.move_out_date >= move_in_date)
                    ),
                )
                .limit(1)
            )
            is not None
        )


    def create(self, db: Session, occupancy: OccupancyHistory) -> OccupancyHistory:
        db.add(occupancy)
        db.flush()
        return occupancy

    def get(
        self,
        db: Session,
        society_id: UUID,
        occupancy_id: UUID,
        *,
        viewer_person_id: UUID | None = None,
        for_update: bool = False,
    ) -> Optional[OccupancyHistory]:
        statement = select(OccupancyHistory).where(
            OccupancyHistory.society_id == society_id,
            OccupancyHistory.occupancy_id == occupancy_id,
        )
        if viewer_person_id is not None:
            statement = statement.where(OccupancyHistory.person_id == viewer_person_id)
        if for_update:
            statement = statement.with_for_update(key_share=True).execution_options(populate_existing=True)
        return db.scalar(statement)

    def list(
        self,
        db: Session,
        society_id: UUID,
        unit_id: Optional[UUID],
        person_id: Optional[UUID],
        *,
        viewer_person_id: UUID | None = None,
    ) -> list[OccupancyHistory]:
        statement = select(OccupancyHistory).where(
            OccupancyHistory.society_id == society_id
        )
        if unit_id is not None:
            statement = statement.where(OccupancyHistory.unit_id == unit_id)
        if person_id is not None:
            statement = statement.where(OccupancyHistory.person_id == person_id)
        if viewer_person_id is not None:
            statement = statement.where(OccupancyHistory.person_id == viewer_person_id)
        return list(
            db.scalars(
                statement.order_by(
                    OccupancyHistory.move_in_date.desc(),
                    OccupancyHistory.occupancy_id,
                )
            )
        )
