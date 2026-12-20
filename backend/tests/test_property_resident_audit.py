from datetime import date

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.main import app
from app.models.audit import AuditLog
from app.models.history import OccupancyHistory
from app.models.person import Person, Resident
from app.models.property import Building, Floor, Unit
from app.modules.audit.service import audit_service
from app.modules.auth.schemas import SocietyAdminCreateRequest, SocietyAdminUpdateRequest
from test_auth_tenancy import bearer_headers, seeded_roles, tenant_data
from test_rbac import assign_role


PROPERTIES = "/api/v1/properties"
RESIDENTS = "/api/v1/residents"


@pytest.fixture
def society_admin(db_session, tenant_data, seeded_roles):
    user = tenant_data["regular_user"]
    assign_role(db_session, user, tenant_data["society_a"].society_id, seeded_roles["Society Admin"])
    db_session.flush()
    return user, bearer_headers(user)


def test_property_and_resident_writes_record_minimal_audits(client, db_session, tenant_data, society_admin):
    user, headers = society_admin
    society_id = str(tenant_data["society_a"].society_id)
    building_result = client.post(f"{PROPERTIES}/buildings", headers=headers, json={
        "society_id": society_id, "name": "Audit building", "total_floors": 1,
    })
    assert building_result.status_code == 201
    building_id = building_result.json()["building_id"]
    floors = client.get(f"{PROPERTIES}/buildings/{building_id}/floors", headers=headers)
    assert floors.status_code == 200
    unit_type = client.post(f"{PROPERTIES}/unit-types", headers=headers, json={
        "society_id": society_id, "name": "Audit type",
    })
    assert unit_type.status_code == 201
    type_id = unit_type.json()["unit_type_id"]
    unit = client.post(f"{PROPERTIES}/units", headers=headers, json={
        "society_id": society_id, "building_id": building_id,
        "floor_id": floors.json()[0]["floor_id"], "unit_number": "Audit unit",
    })
    assert unit.status_code == 201
    unit_id = unit.json()["unit_id"]
    updated = client.patch(f"{PROPERTIES}/units/{unit_id}", headers=headers, json={"unit_type_id": type_id})
    assert updated.status_code == 200
    assert updated.json()["unit_type_id"] == type_id

    gender = "g" * 30
    resident = client.post(RESIDENTS, headers=headers, json={
        "society_id": society_id, "unit_id": unit_id, "move_in_date": date.today().isoformat(),
        "person": {"first_name": "Private", "last_name": "Resident", "gender": gender, "email": "private@example.com"},
    })
    assert resident.status_code == 201
    assert resident.json()["person"]["gender"] == gender
    resident_id = resident.json()["resident_id"]
    family = client.post(f"{RESIDENTS}/family-members", headers=headers, json={
        "resident_id": resident_id, "relationship": "SPOUSE",
    })
    assert family.status_code == 201
    contact = client.post(f"{RESIDENTS}/emergency-contacts", headers=headers, json={
        "resident_id": resident_id, "name": "Private Contact", "mobile": "123456789",
    })
    assert contact.status_code == 201

    events = db_session.scalars(select(AuditLog).where(AuditLog.actor_user_id == user.user_id)).all()
    assert len(events) == 7
    assert all(str(event.society_id) == society_id and event.before_data is None for event in events)
    assert {event.action: (event.entity_type, event.entity_id, event.after_data) for event in events} == {
        "building_created": ("building", building_id, None),
        "unit_type_created": ("unit_type", type_id, None),
        "unit_created": ("unit", unit_id, None),
        "unit_updated": ("unit", unit_id, {"changed_fields": ["unit_type_id"]}),
        "resident_created": ("resident", resident_id, None),
        "family_member_created": ("family_member", family.json()["family_member_id"], None),
        "emergency_contact_created": ("emergency_contact", contact.json()["emergency_contact_id"], None),
    }
    units = client.get(f"{PROPERTIES}/societies/{society_id}/units", headers=headers)
    assert {row["unit_id"]: row["occupancy_status"] for row in units.json()}[unit_id] == "OCCUPIED"


def test_admin_person_inputs_use_the_v2_gender_length():
    data = {
        "first_name": "Society", "last_name": "Admin", "email": "ops@example.com",
        "initial_password": "test-only-password",
    }
    gender = "g" * 30
    assert SocietyAdminCreateRequest(**data, gender=gender).gender == gender
    assert SocietyAdminUpdateRequest(gender=gender).gender == gender
    with pytest.raises(ValidationError, match="at most 30 characters"):
        SocietyAdminCreateRequest(**data, gender=gender + "g")
    with pytest.raises(ValidationError, match="at most 30 characters"):
        SocietyAdminUpdateRequest(gender=gender + "g")


@pytest.mark.parametrize("operation", ["building", "resident"])
def test_audit_failure_rolls_back_the_complete_request(
    db_session, tenant_data, society_admin, monkeypatch, operation
):
    _, headers = society_admin
    society_id = str(tenant_data["society_a"].society_id)
    unit_id = tenant_data["unit_a"].unit_id
    checked_models = (AuditLog, Building, Floor, Person, Resident, OccupancyHistory)
    before = {model: db_session.scalar(select(func.count()).select_from(model)) for model in checked_models}
    original_status = db_session.get(Unit, unit_id).occupancy_status
    db_session.commit()

    record = audit_service.record
    attempted = []

    def fail_after_insert(db, **event):
        log = record(db, **event)
        attempted.append(log.audit_id)
        raise RuntimeError("Audit insert failed before the request could commit")

    monkeypatch.setattr(audit_service, "record", fail_after_insert)

    def request_session():
        with Session(bind=db_session.get_bind(), join_transaction_mode="create_savepoint", autoflush=False) as db:
            yield db

    app.dependency_overrides[get_db] = request_session
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            if operation == "building":
                response = client.post(f"{PROPERTIES}/buildings", headers=headers, json={
                    "society_id": society_id, "name": "Uncommitted building", "total_floors": 2,
                })
            else:
                response = client.post(RESIDENTS, headers=headers, json={
                    "society_id": society_id, "unit_id": str(unit_id), "move_in_date": date.today().isoformat(),
                    "person": {"first_name": "Uncommitted", "last_name": "Resident"},
                })
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 500
    assert len(attempted) == 1
    assert {model: db_session.scalar(select(func.count()).select_from(model)) for model in checked_models} == before
    assert db_session.get(Unit, unit_id).occupancy_status == original_status
