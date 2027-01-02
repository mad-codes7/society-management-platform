from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.security import decode_access_token
from app.models import AuditLog, AuthSession, Gate, GuardAssignment, GuardDevice, Person, Society, SocietyMembership, User, UserRole
from app.modules.gates.service import audit_service
from scripts.seed_rbac import seed_permissions, seed_role_permissions, seed_roles
from test_auth_tenancy import bearer_headers


@pytest.fixture
def scenario(migrated_db_session):
    db = migrated_db_session
    roles = seed_roles(db)
    seed_role_permissions(db, roles, seed_permissions(db))
    suffix = uuid4().hex
    a, b = (Society(name=f"{label}-{suffix}") for label in ("Guard A", "Guard B"))
    db.add_all([a, b])
    db.flush()
    accounts = {}
    for label, society, role in (
        ("admin", a, "Society Admin"), ("guard", a, "Security Guard"),
        ("other_guard", a, "Security Guard"), ("resident", a, "Tenant"), ("foreign", b, "Security Guard"),
        ("platform", None, None),
    ):
        user = User(email=f"{label}-{suffix}@example.com", person=Person(full_name=label),
                    is_super_admin=label == "platform")
        db.add(user)
        db.flush()
        membership = None
        if society is not None:
            membership = SocietyMembership(society_id=society.society_id, user_id=user.user_id)
            db.add(membership)
            db.flush()
            db.add(UserRole(membership_id=membership.membership_id, role_id=roles[role].role_id))
        accounts[label] = (user, membership, bearer_headers(user))
    db.commit()
    return a, b, accounts


def gates(society):
    return f"/api/v1/societies/{society.society_id}/gates"


def gate_and_device(client, scenario):
    society, _, accounts = scenario
    admin, guard = accounts["admin"][2], accounts["guard"][2]
    gate = client.post(gates(society), headers=admin, json={"name": "Main"})
    assert gate.status_code == 201, gate.text
    gate_path = f'{gates(society)}/{gate.json()["gate_id"]}'
    assignment = client.post(f"{gate_path}/assignments", headers=admin, json={
        "membership_id": str(accounts["guard"][1].membership_id),
        "starts_at": (datetime.now(UTC) - timedelta(minutes=2)).isoformat(),
    })
    assert assignment.status_code == 201, assignment.text
    assignment_path = f'{gate_path}/assignments/{assignment.json()["assignment_id"]}'
    pairing = client.post(f"{assignment_path}/devices", headers=admin)
    assert pairing.status_code == 201, pairing.text
    assert pairing.headers["cache-control"] == "no-store"
    return gate_path, assignment_path, pairing.json(), admin, guard


def enroll(client, gate_path, guard, pairing):
    response = client.post(f"{gate_path}/devices/enroll", headers={
        **guard, "X-Guard-Device-Key": pairing["device_key"],
    })
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def test_gate_permissions_scoping_and_assignment_overlap(migrated_client, scenario):
    client = migrated_client
    a, b, accounts = scenario
    admin, guard, platform = (accounts[key][2] for key in ("admin", "guard", "platform"))
    assert client.get(gates(a)).status_code == 401
    assert client.post(gates(a), headers=guard, json={"name": "Denied"}).status_code == 403
    assert client.get(gates(b), headers=admin).status_code == 403
    gate_b = client.post(gates(b), headers=platform, json={"name": "Main"}).json()
    assert client.get(f'{gates(a)}/{gate_b["gate_id"]}', headers=admin).status_code == 404
    path, _, _, _, _ = gate_and_device(client, scenario)
    assert client.post(gates(a), headers=admin, json={"name": " Main "}).status_code == 409
    for account, expected in (("foreign", 404), ("resident", 403), ("guard", 409)):
        response = client.post(f"{path}/assignments", headers=admin, json={
            "membership_id": str(accounts[account][1].membership_id),
            "starts_at": datetime.now(UTC).isoformat(),
        })
        assert response.status_code == expected, response.text
    own = client.get(f"{gates(a).removesuffix('/gates')}/guard-assignments/me", headers=guard)
    assert own.status_code == 200
    assert [item["gate_name"] for item in own.json()] == ["Main"]


def test_device_pairing_authorization_revocation_and_audit(migrated_client, migrated_db_session, scenario):
    client, db = migrated_client, migrated_db_session
    a, b, accounts = scenario
    path, assignment_path, pairing, admin, guard = gate_and_device(client, scenario)
    pairing_headers = {**guard, "X-Guard-Device-Key": pairing["device_key"]}
    assert client.post(f"{path}/authorize", headers=pairing_headers).status_code == 403
    missing_gate = client.post(f"{gates(a)}/{uuid4()}/devices/enroll", headers=pairing_headers)
    assert missing_gate.status_code == 403
    assert missing_gate.json()["detail"] == "Device is not authorized for this gate."
    assert client.post(f"{path}/devices/enroll", headers={
        **accounts["other_guard"][2], "X-Guard-Device-Key": pairing["device_key"],
    }).status_code == 403
    device = enroll(client, path, guard, pairing)
    assert client.post(f"{path}/devices/enroll", headers=pairing_headers).status_code == 403
    auth = {**guard, "X-Guard-Device-Key": device["device_key"]}
    result = client.post(f"{path}/authorize", headers=auth)
    assert result.status_code == 200, result.text
    assert result.json()["offline_admission_enabled"] is False
    assert result.json()["society_id"] == str(a.society_id)
    assert result.json()["device_id"] == device["device_id"]
    assert client.post(f"{path}/authorize", headers={
        **accounts["platform"][2], "X-Guard-Device-Key": device["device_key"],
    }).status_code == 403
    other_gate = client.post(gates(a), headers=admin, json={"name": "Service"}).json()
    assert client.post(f'{gates(a)}/{other_gate["gate_id"]}/authorize', headers=auth).status_code == 403
    assert client.post(f'{gates(b)}/{other_gate["gate_id"]}/authorize', headers=auth).status_code == 403

    row = db.get(GuardDevice, UUID(device["device_id"]))
    assert row.credential_hash == sha256(device["device_key"].split(".")[1].encode()).hexdigest()
    listing = client.get(f"{assignment_path}/devices", headers=admin)
    assert listing.status_code == 200
    assert listing.json()[0]["status"] == "ACTIVE"
    assert "device_key" not in listing.text and "credential_hash" not in listing.text
    assert client.patch(path, headers=admin, json={"status": "INACTIVE"}).status_code == 200
    assert client.post(f"{path}/authorize", headers=auth).status_code == 403
    assert client.patch(path, headers=admin, json={"status": "ACTIVE"}).status_code == 200
    assert client.post(f"{path}/authorize", headers=auth).status_code == 200
    assert client.post(f"{assignment_path}/revoke", headers=admin).status_code == 200
    assert client.post(f"{path}/authorize", headers=auth).status_code == 403
    revocation = f'{assignment_path}/devices/{device["device_id"]}/revoke'
    assert client.post(revocation, headers=admin).json()["status"] == "REVOKED"
    assert client.post(revocation, headers=admin).status_code == 200

    audits = db.scalars(select(AuditLog).where(AuditLog.society_id == a.society_id)).all()
    assert [log.action for log in audits].count("guard_device.revoke") == 1
    assert {log.action for log in audits} >= {
        "gate.create", "gate.update", "guard_assignment.create", "guard_assignment.revoke",
        "guard_device.pairing_issued", "guard_device.enroll", "guard_device.revoke",
    }
    assert {str(log.actor_user_id) for log in audits} == {
        str(accounts[key][0].user_id) for key in ("admin", "guard")
    }
    recorded = str([(item.before_data, item.after_data) for item in audits])
    assert "credential" not in recorded
    assert pairing["device_key"] not in recorded and device["device_key"] not in recorded


@pytest.mark.parametrize("condition,expected", [
    ("account", 401), ("session", 401), ("society", 403), ("membership", 403),
    ("role", 403), ("assignment_future", 403), ("assignment_expired", 403), ("device", 403),
])
def test_operation_rechecks_current_authority(migrated_client, migrated_db_session, scenario, condition, expected):
    client, db = migrated_client, migrated_db_session
    society, _, accounts = scenario
    path, assignment_path, pairing, admin, guard = gate_and_device(client, scenario)
    device = enroll(client, path, guard, pairing)
    # Authorization uses PostgreSQL time inside the fixture's outer transaction.
    now = db.scalar(select(func.now()))
    user, membership, _ = accounts["guard"]
    if condition == "account":
        user.is_active = False
    elif condition == "session":
        session_id = UUID(decode_access_token(guard["Authorization"].split()[1])["sid"])
        db.get(AuthSession, session_id).revoked_at = now
    elif condition == "society":
        society.status = "INACTIVE"
    elif condition == "membership":
        membership.left_at = now - timedelta(seconds=1)
        membership.joined_at = now - timedelta(days=1)
    elif condition == "role":
        user_role = db.scalar(select(UserRole).where(UserRole.membership_id == membership.membership_id))
        user_role.valid_from, user_role.valid_to = now - timedelta(days=1), now - timedelta(seconds=1)
    elif condition.startswith("assignment"):
        assignment = db.get(GuardAssignment, UUID(assignment_path.split("/")[-1]))
        if condition == "assignment_future":
            assignment.starts_at = now + timedelta(hours=1)
        else:
            assignment.ends_at = now - timedelta(seconds=1)
    else:
        response = client.post(f'{assignment_path}/devices/{device["device_id"]}/revoke', headers=admin)
        assert response.status_code == 200, response.text
    db.commit()
    response = client.post(f"{path}/authorize", headers={**guard, "X-Guard-Device-Key": device["device_key"]})
    assert response.status_code == expected, response.text


def test_postgresql_scope_constraints_and_audit_rollback(migrated_client, migrated_db_session, scenario, monkeypatch):
    client, db = migrated_client, migrated_db_session
    a, _, accounts = scenario
    path, assignment_path, _, admin, _ = gate_and_device(client, scenario)
    gate_id = UUID(path.split("/")[-1])
    with pytest.raises(IntegrityError, match="fk_guard_assignments_membership"), db.begin_nested():
        db.add(GuardAssignment(
            society_id=a.society_id, gate_id=gate_id, membership_id=accounts["foreign"][1].membership_id,
            starts_at=datetime.now(UTC),
        ))
        db.flush()
    assignment_id = UUID(assignment_path.split("/")[-1])
    with pytest.raises(IntegrityError, match="fk_guard_devices_assignment"), db.begin_nested():
        db.add(GuardDevice(
            society_id=scenario[1].society_id, assignment_id=assignment_id,
            credential_hash="f" * 64, expires_at=datetime.now(UTC) + timedelta(days=1),
        ))
        db.flush()

    def fail_audit(*args, **kwargs):
        raise RuntimeError("simulated audit failure")

    db.commit()
    monkeypatch.setattr(audit_service, "record", fail_audit)
    with pytest.raises(RuntimeError, match="simulated audit failure"):
        client.post(gates(a), headers=admin, json={"name": "Rollback gate"})
    assert db.scalar(select(Gate).where(Gate.name == "Rollback gate")) is None
