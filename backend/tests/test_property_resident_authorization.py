from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.person import Person, Resident
from app.models.user import SocietyMembership
from test_auth_tenancy import bearer_headers, seeded_roles, tenant_data
from test_rbac import assign_role


@pytest.mark.parametrize(
    ("actor", "role", "target", "property_read", "property_write", "resident_read", "resident_write"),
    [
        ("anonymous", None, "a", 401, 401, 401, 401),
        ("member", None, "a", 403, 403, 403, 403),
        ("member", "Security Guard", "a", 403, 403, 403, 403),
        ("member", "Auditor/Read-only", "a", 200, 403, 200, 403),
        ("member", "Facility Manager", "a", 200, 201, 403, 403),
        ("member", "Society Admin", "a", 200, 201, 200, 201),
        ("member", "Society Admin", "b", 403, 403, 403, 403),
        ("member", "Platform Super Admin", "b", 403, 403, 403, 403),
        ("inactive", "Society Admin", "a", 403, 403, 403, 403),
        ("expired", "Society Admin", "a", 403, 403, 403, 403),
        ("platform_admin", None, "b", 200, 201, 200, 201),
    ],
    ids=[
        "anonymous", "membership-only", "society-read-only", "auditor",
        "facility-manager", "society-admin", "cross-society",
        "platform-role-is-tenant-scoped", "inactive-membership",
        "expired-membership", "explicit-platform-admin",
    ],
)
def test_property_and_resident_routes_require_the_action_permission(
    client: TestClient,
    db_session: Session,
    tenant_data,
    seeded_roles,
    actor,
    role,
    target,
    property_read,
    property_write,
    resident_read,
    resident_write,
) -> None:
    user = tenant_data["regular_user"]
    society_a = tenant_data["society_a"]
    membership = db_session.scalar(
        select(SocietyMembership).filter_by(user_id=user.user_id, society_id=society_a.society_id)
    )
    if role is not None:
        assign_role(db_session, user, society_a.society_id, seeded_roles[role])
    if actor == "inactive":
        membership.status = "INACTIVE"
    if actor == "expired":
        now = datetime.now(timezone.utc)
        membership.joined_at = now - timedelta(days=2)
        membership.left_at = now - timedelta(days=1)

    headers = bearer_headers(user)
    if actor == "anonymous":
        headers = {}
    if actor == "platform_admin":
        headers = bearer_headers(tenant_data["super_admin"])

    society_id = str(tenant_data[f"society_{target}"].society_id)
    building_id = str(tenant_data[f"building_{target}"].building_id)
    unit = tenant_data[f"unit_{target}"]
    unit_id = str(unit.unit_id)
    if target == "a":
        resident = Resident(
            society_id=unit.society_id, unit_id=unit.unit_id, person=Person(full_name="Resident A")
        )
        db_session.add(resident)
    else:
        resident = tenant_data["resident_b"]
    db_session.flush()
    resident_id = str(resident.resident_id)

    properties = "/api/v1/properties"
    residents = "/api/v1/residents"
    society_properties = f"{properties}/societies/{society_id}"
    resident_detail = f"{residents}/{resident_id}"
    # Direct resident IDs conceal records when the caller cannot access the parent.
    resident_detail_read = resident_read if resident_read == 401 or resident_write == 201 else 404
    contact_write = 404 if resident_write == 403 else resident_write
    requests = [
        ("GET", f"{society_properties}/buildings", None, property_read),
        ("GET", f"{properties}/buildings/{building_id}/floors", None, property_read),
        ("GET", f"{society_properties}/unit-types", None, property_read),
        ("GET", f"{society_properties}/units", None, property_read),
        ("POST", f"{properties}/buildings", {"society_id": society_id, "name": "New building"}, property_write),
        ("POST", f"{properties}/unit-types", {"society_id": society_id, "name": "New unit type"}, property_write),
        (
            "POST", f"{properties}/units",
            {
                "society_id": society_id, "building_id": building_id,
                "floor_id": str(unit.floor_id), "unit_number": "OM-02A",
            },
            property_write,
        ),
        (
            "PATCH", f"{properties}/units/{unit_id}", {"occupancy_status": "OCCUPIED"},
            200 if property_write == 201 else property_write,
        ),
        ("GET", f"{residents}/societies/{society_id}", None, resident_read),
        ("GET", resident_detail, None, resident_detail_read),
        ("GET", f"{resident_detail}/family-members", None, resident_detail_read),
        ("GET", f"{resident_detail}/emergency-contacts", None, resident_detail_read),
        (
            "POST", residents,
            {
                "society_id": society_id, "unit_id": unit_id,
                "person": {"first_name": "New", "last_name": "Resident"},
            },
            resident_write,
        ),
        ("POST", f"{residents}/family-members", {"resident_id": resident_id, "relationship": "SPOUSE"}, contact_write),
        (
            "POST", f"{residents}/emergency-contacts",
            {"resident_id": resident_id, "name": "Emergency Contact"}, contact_write,
        ),
    ]

    for method, path, body, expected in requests:
        response = client.request(method, path, headers=headers, json=body)
        assert response.status_code == expected, (method, path, response.text)
        if expected == 401:
            assert response.headers["WWW-Authenticate"] == "Bearer"
        if expected == 403 and actor == "member" and target == "a":
            assert response.json()["detail"] == "Insufficient permissions."

    db_session.refresh(unit)
    assert unit.occupancy_status == ("OCCUPIED" if property_write == 201 else "VACANT")


def test_property_and_resident_references_stay_in_the_authorized_society(
    client: TestClient, db_session: Session, tenant_data, seeded_roles
) -> None:
    user = tenant_data["regular_user"]
    society_id = tenant_data["society_a"].society_id
    foreign_unit = tenant_data["unit_b"]
    assign_role(db_session, user, society_id, seeded_roles["Society Admin"])
    db_session.flush()
    headers = bearer_headers(user)

    units = client.get(
        f"/api/v1/properties/societies/{society_id}/units",
        params={"building_id": str(foreign_unit.building_id)},
        headers=headers,
    )
    assert units.status_code == 200
    assert units.json() == []
    residents = client.get(
        f"/api/v1/residents/societies/{society_id}",
        params={"unit_id": str(foreign_unit.unit_id)},
        headers=headers,
    )
    assert residents.status_code == 200
    assert residents.json() == []

    unit_create = client.post(
        "/api/v1/properties/units",
        headers=headers,
        json={
            "society_id": str(society_id),
            "building_id": str(foreign_unit.building_id),
            "floor_id": str(foreign_unit.floor_id),
            "unit_number": "Foreign parent",
        },
    )
    assert unit_create.status_code == 400
    resident_create = client.post(
        "/api/v1/residents",
        headers=headers,
        json={
            "society_id": str(society_id), "unit_id": str(foreign_unit.unit_id),
            "person": {"first_name": "Foreign", "last_name": "Unit"},
        },
    )
    assert resident_create.status_code == 400


def test_floor_list_requires_an_existing_building(client: TestClient, tenant_data) -> None:
    response = client.get(
        f"/api/v1/properties/buildings/{uuid4()}/floors",
        headers=bearer_headers(tenant_data["super_admin"]),
    )
    assert response.status_code == 404
