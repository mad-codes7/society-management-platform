from __future__ import annotations
from typing import Optional, List
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.property import Building, Floor, Unit, UnitType
from app.modules.audit.service import audit_service
from app.modules.property.repository import PropertyRepository
from app.modules.property.schemas import (
    BuildingCreate,
    BuildingUpdate,
    FloorCreate,
    UnitCreate,
    UnitTypeCreate,
    UnitUpdate,
)
from app.modules.society.repository import SocietyRepository


class PropertyService:

    def __init__(self):
        self.repository = PropertyRepository()
        self.society_repository = SocietyRepository()

    # Building methods
    def create_building(self, db: Session, data: BuildingCreate, actor_user_id: UUID) -> Building:
        society = self.society_repository.get_by_id(db, data.society_id)
        if not society:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Specified society does not exist.",
            )

        building = Building(
            society_id=data.society_id,
            name=data.name,
            code=data.code,
            building_type=data.building_type,
            total_floors=data.total_floors,
            status=data.status,
        )
        building = self.repository.create_building(db, building)

        if data.total_floors is not None:
            for floor_num in range(1, data.total_floors + 1):
                floor = Floor(
                    building_id=building.building_id,
                    floor_number=floor_num,
                    name=f"Floor {floor_num}",
                )
                self.repository.create_floor(db, floor)

        audit_service.record(
            db, action="building_created", entity_type="building",
            entity_id=building.building_id, actor_user_id=actor_user_id, society_id=building.society_id,
        )
        db.commit()
        db.refresh(building)
        return building

    def list_buildings(self, db: Session, society_id: UUID) -> List[Building]:
        return self.repository.list_buildings_by_society(db, society_id)

    def get_building_by_id(self, db: Session, building_id: UUID) -> Optional[Building]:
        return self.repository.get_building_by_id(db, building_id)

    # Floor methods
    def list_floors(self, db: Session, building_id: UUID) -> List[Floor]:
        return self.repository.list_floors_by_building(db, building_id)

    # UnitType methods
    def create_unit_type(self, db: Session, data: UnitTypeCreate, actor_user_id: UUID) -> UnitType:
        society = self.society_repository.get_by_id(db, data.society_id)
        if not society:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Specified society does not exist.",
            )

        unit_type = UnitType(
            society_id=data.society_id,
            name=data.name,
            description=data.description,
            default_area=data.default_area,
            area_unit=data.area_unit,
            is_active=data.is_active,
        )
        unit_type = self.repository.create_unit_type(db, unit_type)
        audit_service.record(
            db, action="unit_type_created", entity_type="unit_type",
            entity_id=unit_type.unit_type_id, actor_user_id=actor_user_id, society_id=unit_type.society_id,
        )
        db.commit()
        db.refresh(unit_type)
        return unit_type

    def list_unit_types(self, db: Session, society_id: UUID) -> List[UnitType]:
        return self.repository.list_unit_types_by_society(db, society_id)

    # Unit methods
    def create_unit(self, db: Session, data: UnitCreate, actor_user_id: UUID) -> Unit:
        if data.occupancy_status == "OCCUPIED":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="An occupied unit requires an active resident."
            )
        building = self.repository.get_building_by_id(db, data.building_id)
        if not building or building.society_id != data.society_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Building does not exist or does not belong to the specified society.",
            )

        floor = self.repository.get_floor_by_id(db, data.floor_id)
        if not floor or floor.building_id != data.building_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Floor does not exist or does not belong to the specified building.",
            )

        if data.unit_type_id:
            unit_type = self.repository.get_unit_type_by_id(db, data.unit_type_id)
            if not unit_type or unit_type.society_id != data.society_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Unit type does not exist or does not belong to the specified society.",
                )

        unit = Unit(
            society_id=data.society_id,
            building_id=data.building_id,
            floor_id=data.floor_id,
            unit_type_id=data.unit_type_id,
            unit_number=data.unit_number,
            occupancy_status=data.occupancy_status,
            area=data.area,
        )
        unit = self.repository.create_unit(db, unit)
        audit_service.record(
            db, action="unit_created", entity_type="unit",
            entity_id=unit.unit_id, actor_user_id=actor_user_id, society_id=unit.society_id,
        )
        db.commit()
        db.refresh(unit)
        return unit

    def list_units(self, db: Session, society_id: UUID, building_id: Optional[UUID] = None) -> List[Unit]:
        return self.repository.list_units_by_society(db, society_id, building_id)

    def get_unit_by_id(self, db: Session, unit_id: UUID) -> Optional[Unit]:
        return self.repository.get_unit_by_id(db, unit_id)

    def update_unit(
        self, db: Session, society_id: UUID, unit_id: UUID, data: UnitUpdate, actor_user_id: UUID
    ) -> Unit:
        unit = self.repository.lock_unit(db, society_id, unit_id)
        if not unit:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Unit not found.",
            )

        if data.unit_type_id:
            unit_type = self.repository.get_unit_type_by_id(db, data.unit_type_id)
            if not unit_type or unit_type.society_id != unit.society_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Unit type does not exist or does not belong to the unit's society.",
                )

        values = data.model_dump(exclude_unset=True)
        if "occupancy_status" in values:
            requested_status = values["occupancy_status"]
            if requested_status is None:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="occupancy_status cannot be null.")
            if (requested_status == "OCCUPIED") != self.repository.has_active_residents(db, unit):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT, detail="Unit status must agree with its active residents."
                )
        changed_fields = sorted(field for field, value in values.items() if getattr(unit, field) != value)
        if not changed_fields:
            return unit
        for field, value in values.items():
            setattr(unit, field, value)

        audit_service.record(
            db, action="unit_updated", entity_type="unit",
            entity_id=unit.unit_id, actor_user_id=actor_user_id, society_id=unit.society_id,
            after_data={"changed_fields": changed_fields},
        )
        db.commit()
        db.refresh(unit)
        return unit
