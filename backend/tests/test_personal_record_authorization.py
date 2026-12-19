from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.models.audit import AuditLog
from app.models.history import Lease, OccupancyHistory, Ownership, Vehicle
from app.models.person import EmergencyContact, FamilyMember, Person, Resident
from app.models.property import Unit
from app.models.user import SocietyMembership, User
from test_auth_tenancy import bearer_headers, seeded_roles, tenant_data
from test_rbac import assign_role


def create_member(db, society_id, name, roles, *role_names):
    user = User(person=Person(full_name=name), email=f"{uuid4().hex}@example.com", is_active=True)
    db.add(user)
    db.flush()
    db.add(SocietyMembership(user_id=user.user_id, society_id=society_id, status="ACTIVE"))
    db.flush()
    for role_name in role_names:
        assign_role(db, user, society_id, roles[role_name])
    return user


@pytest.fixture
def households(db_session, tenant_data, seeded_roles):
    db = db_session
    society_id = tenant_data["society_a"].society_id
    unit_a = tenant_data["unit_a"]
    unit_b = Unit(
        society_id=society_id,
        building_id=unit_a.building_id,
        floor_id=unit_a.floor_id,
        unit_number="A-102",
    )
    owner = tenant_data["regular_user"]
    owner.person.email = f"{uuid4().hex}@example.com"
    owner.person.mobile = "+91 98765 43210"
    owner.person.date_of_birth = date(1989, 6, 1)
    owner.person.profile_photo_path = "private/original"
    assign_role(db, owner, society_id, seeded_roles["Owner/Resident"])
    tenant = create_member(db, society_id, "Tenant", seeded_roles, "Tenant")
    family = create_member(db, society_id, "Family", seeded_roles, "Family Member")
    admin = create_member(db, society_id, "Administrator", seeded_roles, "Society Admin")
    other = Person(full_name="Other household", email=f"{uuid4().hex}@example.com")
    db.add_all([unit_b, other])
    db.flush()

    residents = [
        Resident(society_id=society_id, unit_id=unit_a.unit_id, person_id=owner.person_id),
        Resident(society_id=society_id, unit_id=unit_a.unit_id, person_id=tenant.person_id),
        Resident(society_id=society_id, unit_id=unit_b.unit_id, person_id=other.person_id),
    ]
    db.add_all(residents)
    db.flush()
    family_link = FamilyMember(
        society_id=society_id, resident_id=residents[0].resident_id, person_id=family.person_id,
        relationship="SPOUSE", emergency_contact=True, app_access_enabled=True,
    )
    contact = EmergencyContact(
        society_id=society_id, resident_id=residents[0].resident_id, person_id=family.person_id,
        name="Emergency contact", mobile="9912345678",
    )
    db.add_all([family_link, contact])

    start = date(2026, 1, 1)
    personal_records = {}
    for name, person_id, unit_id in (
        ("owner", owner.person_id, unit_a.unit_id),
        ("tenant", tenant.person_id, unit_a.unit_id),
        ("other", other.person_id, unit_b.unit_id),
    ):
        records = {
            "occupancies": OccupancyHistory(
                society_id=society_id, unit_id=unit_id, person_id=person_id,
                occupancy_type="TENANT", move_in_date=start, status="ACTIVE",
            ),
            "ownerships": Ownership(
                society_id=society_id, unit_id=unit_id, person_id=person_id,
                start_date=start, share_percentage=40, status="ACTIVE",
            ),
            "vehicles": Vehicle(
                society_id=society_id, unit_id=unit_id, person_id=person_id,
                registration_number=f"TEST-{name}", vehicle_type="CAR", status="ACTIVE",
            ),
        }
        db.add_all(records.values())
        personal_records[name] = records

    shared_lease = Lease(
        society_id=society_id, unit_id=unit_a.unit_id, owner_person_id=owner.person_id,
        tenant_person_id=tenant.person_id, lease_start=start, status="ACTIVE",
    )
    foreign_lease = Lease(
        society_id=society_id, unit_id=unit_b.unit_id, tenant_person_id=other.person_id,
        lease_start=start, status="ACTIVE",
    )
    unit_only_vehicle = Vehicle(
        society_id=society_id, unit_id=unit_a.unit_id, registration_number="UNIT-ONLY",
        vehicle_type="CAR", status="ACTIVE",
    )
    db.add_all([shared_lease, foreign_lease, unit_only_vehicle])
    db.flush()
    personal_records["owner"]["leases"] = shared_lease
    personal_records["tenant"]["leases"] = shared_lease
    personal_records["other"]["leases"] = foreign_lease
    return {
        "society_id": society_id, "unit_a": unit_a, "unit_b": unit_b,
        "owner": owner, "tenant": tenant, "family": family, "admin": admin, "other": other,
        "residents": residents, "records": personal_records,
        "unit_only_vehicle": unit_only_vehicle, "contact": contact, "family_link": family_link,
    }


RECORD_IDS = {
    "occupancies": "occupancy_id",
    "ownerships": "ownership_id",
    "leases": "lease_id",
    "vehicles": "vehicle_id",
}


@pytest.mark.parametrize(("actor", "resident_index"), [("owner", 0), ("tenant", 1)])
def test_resident_can_read_own_profile_without_access_to_housemates(client, households, actor, resident_index):
    headers = bearer_headers(households[actor])
    resident = households["residents"][resident_index]
    society_id = households["society_id"]
    path = "/api/v1/residents"
    listing = client.get(
        f"{path}/societies/{society_id}", headers=headers, params={"unit_id": str(resident.unit_id)}
    )
    assert listing.status_code == 200
    assert [row["resident_id"] for row in listing.json()] == [str(resident.resident_id)]
    own = client.get(f"{path}/{resident.resident_id}", headers=headers)
    assert own.status_code == 200
    assert own.json()["person"]["person_id"] == str(households[actor].person_id)

    for other in households["residents"]:
        if other.resident_id == resident.resident_id:
            continue
        for suffix in ("", "/family-members", "/emergency-contacts"):
            hidden = client.get(f"{path}/{other.resident_id}{suffix}", headers=headers)
            missing = client.get(f"{path}/{uuid4()}{suffix}", headers=headers)
            assert hidden.status_code == missing.status_code == 404
            assert hidden.json() == missing.json() == {"detail": "Resident not found."}

    for route, record_type in (("family-members", "family_link"), ("emergency-contacts", "contact")):
        result = client.get(f"{path}/{resident.resident_id}/{route}", headers=headers)
        assert result.status_code == 200
        if actor == "owner":
            assert len(result.json()) == 1
            assert result.json()[0]["person_id"] is None
            if record_type == "contact":
                assert result.json()[0]["mobile"] == households["contact"].mobile
        else:
            assert result.json() == []


@pytest.mark.parametrize("module", list(RECORD_IDS))
def test_personal_history_is_scoped_in_lists_and_details(client, households, module):
    path = f"/api/v1/{module}/societies/{households['society_id']}"
    id_field = RECORD_IDS[module]
    records = households["records"]
    for actor, housemate in (("owner", "tenant"), ("tenant", "owner")):
        headers = bearer_headers(households[actor])
        own_id = str(getattr(records[actor][module], id_field))
        listing = client.get(path, headers=headers)
        assert listing.status_code == 200
        assert [row[id_field] for row in listing.json()] == [own_id]
        detail = client.get(f"{path}/{own_id}", headers=headers)
        assert detail.status_code == 200
        assert detail.json()[id_field] == own_id

        foreign = getattr(records["other"][module], id_field)
        blocked = [foreign]
        if module != "leases":
            blocked.append(getattr(records[housemate][module], id_field))
        if module == "vehicles":
            blocked.append(households["unit_only_vehicle"].vehicle_id)
        for record_id in blocked:
            response = client.get(f"{path}/{record_id}", headers=headers)
            missing = client.get(f"{path}/{uuid4()}", headers=headers)
            assert response.status_code == missing.status_code == 404
            assert response.json() == missing.json()

        outside = client.get(path, params={"unit_id": str(households["unit_b"].unit_id)}, headers=headers)
        assert outside.status_code == 200
        assert outside.json() == []
        if module != "leases":
            filtered = client.get(
                path, params={"person_id": str(households[housemate].person_id)}, headers=headers
            )
            assert filtered.status_code == 200
            assert filtered.json() == []


def test_lease_hides_counterparty_ids_and_filters_in_self_service(client, households):
    path = f"/api/v1/leases/societies/{households['society_id']}"
    lease_id = households["records"]["owner"]["leases"].lease_id
    for actor, other in (("owner", "tenant"), ("tenant", "owner")):
        headers = bearer_headers(households[actor])
        own = client.get(f"{path}/{lease_id}", headers=headers)
        assert own.status_code == 200
        assert own.json()[f"{actor}_person_id"] == str(households[actor].person_id)
        assert own.json()[f"{other}_person_id"] is None
        listing = client.get(path, headers=headers)
        assert listing.status_code == 200
        assert listing.json() == [own.json()]
        filtered = client.get(
            path, params={"tenant_person_id": str(households["tenant"].person_id)}, headers=headers
        )
        assert filtered.status_code == 200
        assert filtered.json() == ([own.json()] if actor == "tenant" else [])


def test_family_membership_never_grants_host_private_records(client, db_session, households):
    headers = bearer_headers(households["family"])
    society_id = households["society_id"]
    host = households["residents"][0]
    for suffix in ("", "/family-members", "/emergency-contacts"):
        assert client.get(f"/api/v1/residents/{host.resident_id}{suffix}", headers=headers).status_code == 404
    for module in ("residents", *RECORD_IDS):
        listing = client.get(f"/api/v1/{module}/societies/{society_id}", headers=headers)
        assert listing.status_code == 200
        assert listing.json() == []
    family_vehicle = Vehicle(
        society_id=society_id, person_id=households["family"].person_id,
        registration_number="TEST-FAMILY", vehicle_type="CAR", status="ACTIVE",
    )
    db_session.add(family_vehicle)
    db_session.flush()
    path = f"/api/v1/vehicles/societies/{society_id}"
    listing = client.get(path, headers=headers)
    assert listing.status_code == 200
    assert [row["vehicle_id"] for row in listing.json()] == [str(family_vehicle.vehicle_id)]
    host_vehicle = households["records"]["owner"]["vehicles"].vehicle_id
    assert client.get(f"{path}/{host_vehicle}", headers=headers).status_code == 404


@pytest.mark.parametrize("actor", ["admin", "super_admin"])
def test_authorized_administrators_retain_full_records(client, households, tenant_data, actor):
    user = households["admin"] if actor == "admin" else tenant_data["super_admin"]
    headers = bearer_headers(user)
    society_id = households["society_id"]
    listing = client.get(f"/api/v1/residents/societies/{society_id}", headers=headers)
    assert listing.status_code == 200
    assert {row["resident_id"] for row in listing.json()} == {
        str(resident.resident_id) for resident in households["residents"]
    }
    owner = households["owner"]
    resident_id = households["residents"][0].resident_id
    detail = client.get(f"/api/v1/residents/{resident_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["person"]["email"] == owner.person.email
    response = client.get(f"/api/v1/residents/{resident_id}/emergency-contacts", headers=headers)
    assert response.status_code == 200
    assert response.json()[0]["person_id"] == str(households["family"].person_id)

    for module, id_field in RECORD_IDS.items():
        path = f"/api/v1/{module}/societies/{society_id}"
        other_id = str(getattr(households["records"]["other"][module], id_field))
        result = client.get(path, headers=headers)
        assert result.status_code == 200
        assert other_id in {row[id_field] for row in result.json()}
        assert client.get(f"{path}/{other_id}", headers=headers).status_code == 200
    lease_id = households["records"]["owner"]["leases"].lease_id
    lease = client.get(f"/api/v1/leases/societies/{society_id}/{lease_id}", headers=headers)
    assert lease.json()["owner_person_id"] == str(owner.person_id)
    assert lease.json()["tenant_person_id"] == str(households["tenant"].person_id)


@pytest.mark.parametrize("source", ["profile_email", "normalized_phone", "account_email", "foreign_email"])
def test_resident_creation_rejects_unverified_identity_matches(
    client, db_session, households, tenant_data, source
):
    owner = households["owner"]
    original = (owner.person.email, owner.person.mobile, owner.person.date_of_birth, owner.person.profile_photo_path)
    target = households["other"]
    foreign_person = tenant_data["resident_b"].person
    foreign_person.email = f"{uuid4().hex}@example.com"
    db_session.flush()
    contact_details = {
        "profile_email": {"email": target.email.upper()},
        "normalized_phone": {"phone": "+91-9876543210"},
        "account_email": {"email": owner.email.upper()},
        "foreign_email": {"email": foreign_person.email.upper()},
    }[source]
    existing_people = db_session.scalar(select(func.count()).select_from(Person))
    response = client.post(
        "/api/v1/residents",
        headers=bearer_headers(households["admin"]),
        json={
            "society_id": str(households["society_id"]),
            "unit_id": str(households["unit_b"].unit_id),
            "person": {
                "first_name": "Replacement", "last_name": "Profile",
                "avatar_url": "attack", "dob": "2001-06-01", **contact_details,
            },
        },
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "Person details could not be registered. Verified identity review is required."
    db_session.refresh(owner.person)
    db_session.refresh(target)
    db_session.refresh(foreign_person)
    assert (owner.person.email, owner.person.mobile, owner.person.date_of_birth, owner.person.profile_photo_path) == original
    assert target.full_name == "Other household"
    assert target.profile_photo_path is None
    assert foreign_person.profile_photo_path is None
    assert db_session.scalar(select(func.count()).select_from(Person)) == existing_people


@pytest.mark.parametrize("route", ["family-members", "emergency-contacts"])
def test_global_person_ids_are_not_linkable_without_verification(client, db_session, households, tenant_data, route):
    path = f"/api/v1/residents/{route}"
    resident_id = households["residents"][0].resident_id
    model = FamilyMember if route == "family-members" else EmergencyContact
    before = db_session.scalar(select(func.count()).select_from(model))
    for user in (households["admin"], tenant_data["super_admin"]):
        for person_id in (
            households["tenant"].person_id,
            households["other"].person_id,
            tenant_data["resident_b"].person_id,
            uuid4(),
        ):
            response = client.post(
                path, headers=bearer_headers(user),
                json={"resident_id": str(resident_id), "person_id": str(person_id), "relationship": "PARENT"},
            )
            assert response.status_code == 404
            assert response.json() == {"detail": "An eligible person link was not found."}
    assert db_session.scalar(select(func.count()).select_from(model)) == before


def test_multiple_roles_and_memberships_do_not_widen_other_tenants(client, db_session, tenant_data, households, seeded_roles):
    society_id = households["society_id"]
    foreign = tenant_data["society_b"]
    admin = households["admin"]
    db_session.add(SocietyMembership(user_id=admin.user_id, society_id=foreign.society_id, status="ACTIVE"))
    db_session.flush()
    assign_role(db_session, admin, foreign.society_id, seeded_roles["Owner/Resident"])
    limited = create_member(db_session, society_id, "Staff", seeded_roles, "Auditor/Read-only", "Facility Manager")
    db_session.flush()

    admin_headers = bearer_headers(admin)
    local = client.get(f"/api/v1/residents/societies/{society_id}", headers=admin_headers)
    assert local.status_code == 200
    assert len(local.json()) == 3
    outside = client.get(f"/api/v1/residents/societies/{foreign.society_id}", headers=admin_headers)
    assert outside.status_code == 200
    assert outside.json() == []
    outside_id = tenant_data["resident_b"].resident_id
    assert client.get(f"/api/v1/residents/{outside_id}", headers=admin_headers).status_code == 404

    headers = bearer_headers(limited)
    vehicles = f"/api/v1/vehicles/societies/{society_id}"
    read = client.get(vehicles, headers=headers)
    assert read.status_code == 200
    assert read.json() == []
    vehicle_id = households["records"]["owner"]["vehicles"].vehicle_id
    denied = client.patch(f"{vehicles}/{vehicle_id}", json={"colour": "Red"}, headers=headers)
    assert denied.status_code == 403


def test_audit_only_grant_cannot_expose_personal_records(client, db_session, households, seeded_roles):
    society_id = households["society_id"]
    auditor = create_member(db_session, society_id, "Auditor", seeded_roles, "Auditor/Read-only")
    db_session.add_all([
        AuditLog(society_id=society_id, action="society_updated", entity_type="society"),
        AuditLog(
            society_id=society_id, action="vehicle_registered", entity_type="vehicle",
            after_data={"registration_number": "TEST-PERSONAL"},
        ),
    ])
    db_session.flush()
    path = f"/api/v1/audit-logs?society_id={society_id}"
    audit = client.get(path, headers=bearer_headers(auditor))
    assert audit.status_code == 200
    assert audit.json()["total"] == 1
    assert [item["action"] for item in audit.json()["items"]] == ["society_updated"]
    filtered = client.get(f"{path}&action=vehicle_registered", headers=bearer_headers(auditor))
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 0
    assert filtered.json()["items"] == []
    admin = client.get(path, headers=bearer_headers(households["admin"]))
    assert admin.status_code == 200
    assert admin.json()["total"] == 2


@pytest.mark.parametrize("role", ["Security Guard", "Security Supervisor", "Facility Manager", "Treasurer/Accountant"])
def test_staff_grants_do_not_include_personal_records(client, db_session, households, seeded_roles, role):
    society_id = households["society_id"]
    staff = create_member(db_session, society_id, "Staff", seeded_roles, role)
    db_session.flush()
    headers = bearer_headers(staff)
    for module in ("residents", *RECORD_IDS):
        result = client.get(f"/api/v1/{module}/societies/{society_id}", headers=headers)
        assert result.status_code == 403
    resident_id = households["residents"][0].resident_id
    assert client.get(f"/api/v1/residents/{resident_id}", headers=headers).status_code == 404


def test_future_membership_does_not_authorize_personal_access(client, db_session, households):
    user = households["admin"]
    society_id = households["society_id"]
    membership = db_session.scalar(
        select(SocietyMembership).filter_by(user_id=user.user_id, society_id=society_id)
    )
    membership.joined_at = datetime.now(timezone.utc) + timedelta(days=1)
    db_session.flush()
    headers = bearer_headers(user)
    assert client.get(f"/api/v1/residents/societies/{society_id}", headers=headers).status_code == 403
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["memberships"] == []
