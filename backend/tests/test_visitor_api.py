from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.testclient import TestClient

from app.core.security import hash_password
from app.models.gate import Gate, GuardAssignment, GuardDevice
from app.models.person import Person, Resident
from app.models.property import Building, Floor, Unit
from app.models.rbac import Role, UserRole
from app.models.society import Society
from app.models.user import SocietyMembership, User
from app.modules.visitors.qr import hash_secret
from scripts.seed_rbac import seed_permissions, seed_role_permissions, seed_roles

PASSWORD = "StrongPassword123!"


def _login(client: TestClient, email: str, password: str = PASSWORD) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _create_user_with_role(
    db: Session,
    *,
    society: Society,
    role_code: str,
    email_prefix: str,
    mobile: str,
) -> tuple[User, SocietyMembership]:
    email = f"{email_prefix}-{uuid4().hex[:6]}@example.com"
    person = Person(full_name=f"{email_prefix.title()} User", email=email, mobile=mobile, status="ACTIVE")
    db.add(person)
    db.flush()

    user = User(
        person_id=person.person_id,
        email=email,
        password_hash=hash_password(PASSWORD),
        is_active=True,
        is_super_admin=False,
    )
    db.add(user)
    db.flush()

    membership = SocietyMembership(user_id=user.user_id, society_id=society.society_id, status="ACTIVE")
    db.add(membership)
    db.flush()

    role = db.scalar(select(Role).where(Role.code == role_code))
    assert role is not None, f"Missing seeded role: {role_code}"
    db.add(UserRole(membership_id=membership.membership_id, role_id=role.role_id, status="ACTIVE"))
    db.flush()
    return user, membership


def _bootstrap_visitor_env(db: Session, code: str) -> dict:
    roles = seed_roles(db)
    permissions = seed_permissions(db)
    seed_role_permissions(db, roles, permissions)

    society = Society(name=f"Society {code}", registration_no=code, status="ACTIVE")
    db.add(society)
    db.flush()

    building = Building(society_id=society.society_id, name="Tower A", code="TA", status="ACTIVE")
    db.add(building)
    db.flush()

    floor = Floor(building_id=building.building_id, floor_number=1, name="Floor 1")
    db.add(floor)
    db.flush()

    unit = Unit(
        society_id=society.society_id,
        building_id=building.building_id,
        floor_id=floor.floor_id,
        unit_number="101",
    )
    db.add(unit)
    db.flush()

    gate = Gate(society_id=society.society_id, name="Main Gate", status="ACTIVE")
    db.add(gate)
    db.flush()

    host_user, _ = _create_user_with_role(
        db, society=society, role_code="owner_resident", email_prefix=f"host-{code.lower()}", mobile="+919811111111"
    )
    db.add(
        Resident(
            society_id=society.society_id,
            unit_id=unit.unit_id,
            person_id=host_user.person_id,
            resident_type="OWNER",
            is_primary=True,
            status="ACTIVE",
        )
    )

    guard_user, guard_membership = _create_user_with_role(
        db, society=society, role_code="security_guard", email_prefix=f"guard-{code.lower()}", mobile="+919822222222"
    )
    supervisor_user, _ = _create_user_with_role(
        db,
        society=society,
        role_code="security_supervisor",
        email_prefix=f"sup-{code.lower()}",
        mobile="+919833333333",
    )

    now = datetime.now(UTC)
    assignment = GuardAssignment(
        society_id=society.society_id,
        gate_id=gate.gate_id,
        membership_id=guard_membership.membership_id,
        starts_at=now - timedelta(hours=1),
        ends_at=now + timedelta(hours=8),
    )
    db.add(assignment)
    db.flush()

    raw_device_cred = f"dev-secret-{uuid4().hex}"
    device = GuardDevice(
        society_id=society.society_id,
        assignment_id=assignment.assignment_id,
        credential_hash=hash_secret(raw_device_cred),
        expires_at=now + timedelta(days=7),
        enrolled_at=now - timedelta(minutes=10),
    )
    db.add(device)
    db.commit()

    return {
        "society": society,
        "unit": unit,
        "gate": gate,
        "host_user": host_user,
        "guard_user": guard_user,
        "supervisor_user": supervisor_user,
        "device": device,
        "device_credential": raw_device_cred,
    }


def _issue_visit_and_pass(
    client: TestClient, env: dict, host_headers: dict[str, str]
) -> dict:
    now = datetime.now(UTC)
    valid_from = (now - timedelta(minutes=5)).isoformat()
    valid_until = (now + timedelta(hours=4)).isoformat()

    inv_key = f"inv-{uuid4().hex}"
    inv_payload = {
        "unit_id": str(env["unit"].unit_id),
        "gate_id": str(env["gate"].gate_id),
        "visitor_name_hint": "Rohan",
        "purpose": "Family visit",
        "valid_from": valid_from,
        "valid_until": valid_until,
    }
    inv = client.post(
        f"/api/v1/societies/{env['society'].society_id}/visitor-invitations",
        json=inv_payload,
        headers={**host_headers, "Idempotency-Key": inv_key},
    )
    assert inv.status_code == 201, inv.text
    inv_id = inv.json()["invitation_id"]

    # Idempotent replay returns same invitation_id
    inv_replay = client.post(
        f"/api/v1/societies/{env['society'].society_id}/visitor-invitations",
        json=inv_payload,
        headers={**host_headers, "Idempotency-Key": inv_key},
    )
    assert inv_replay.status_code == 201 and inv_replay.json()["invitation_id"] == inv_id

    app_resp = client.post(
        f"/api/v1/societies/{env['society'].society_id}/visitor-invitations/{inv_id}/approve",
        json={"expected_version": 1},
        headers={**host_headers, "Idempotency-Key": f"app-{uuid4().hex}"},
    )
    assert app_resp.status_code == 200, app_resp.text
    cred = app_resp.json()["invitation_credential"]

    redeem = client.post(
        "/api/v1/visitor-requests",
        json={
            "invitation_credential": cred,
            "visitor_name": "Rohan Kulkarni",
            "visitor_mobile": "+919876543219",
            "purpose": "Family visit",
        },
        headers={"Idempotency-Key": f"red-{uuid4().hex}"},
    )
    assert redeem.status_code == 201, redeem.text
    return redeem.json()


def test_visitor_invitation_redeem_verify_and_gate_sync_happy_path(
    migrated_client: TestClient, migrated_db_session: Session
) -> None:
    env = _bootstrap_visitor_env(migrated_db_session, "VIS1")
    host_headers = _login(migrated_client, env["host_user"].email)
    guard_headers = _login(migrated_client, env["guard_user"].email)
    sup_headers = _login(migrated_client, env["supervisor_user"].email)

    visit_data = _issue_visit_and_pass(migrated_client, env, host_headers)
    sid = str(env["society"].society_id)
    gid = str(env["gate"].gate_id)
    did = str(env["device"].device_id)
    dcred = env["device_credential"]

    # Guard fetches offline snapshot
    snap = migrated_client.post(
        f"/api/v1/societies/{sid}/gates/{gid}/visitor-offline-snapshot",
        json={"device_id": did, "device_credential": dcred},
        headers=guard_headers,
    )
    assert snap.status_code == 200, snap.text
    snapshot_id = snap.json()["snapshot_id"]
    assert snap.json()["max_offline_minutes"] == 30

    # Online QR verification returns ALLOW without consuming pass
    ver = migrated_client.post(
        f"/api/v1/societies/{sid}/gates/{gid}/passes/verify",
        json={"device_id": did, "device_credential": dcred, "signed_qr": visit_data["signed_qr"]},
        headers=guard_headers,
    )
    assert ver.status_code == 200, ver.text
    assert ver.json()["valid"] is True and ver.json()["decision"] == "ALLOW"

    # Sync ENTRY + EXIT batch
    now = datetime.now(UTC)
    entry_id = str(uuid4())
    exit_id = str(uuid4())
    entry_event = {
        "event_id": entry_id,
        "device_seq": 1,
        "type": "ENTRY",
        "visit_id": visit_data["visit_id"],
        "pass_id": visit_data["pass_id"],
        "pass_version": visit_data["pass_version"],
        "snapshot_id": snapshot_id,
        "captured_at": now.isoformat(),
        "elapsed_ms": 1000,
        "qr_proof": visit_data["signed_qr"],
    }
    exit_event = {
        "event_id": exit_id,
        "device_seq": 2,
        "type": "EXIT",
        "entry_event_id": entry_id,
        "visit_id": visit_data["visit_id"],
        "pass_id": visit_data["pass_id"],
        "pass_version": visit_data["pass_version"],
        "snapshot_id": snapshot_id,
        "captured_at": (now + timedelta(minutes=10)).isoformat(),
        "elapsed_ms": 601000,
    }

    sync = migrated_client.post(
        f"/api/v1/societies/{sid}/gates/{gid}/events:sync",
        json={"device_id": did, "device_credential": dcred, "events": [entry_event, exit_event]},
        headers=guard_headers,
    )
    assert sync.status_code == 200, sync.text
    results = sync.json()["results"]
    assert results[0]["status"] == "accepted"
    assert results[1]["status"] == "accepted"

    # Exact duplicate retry returns duplicate
    dup_sync = migrated_client.post(
        f"/api/v1/societies/{sid}/gates/{gid}/events:sync",
        json={"device_id": did, "device_credential": dcred, "events": [entry_event]},
        headers=guard_headers,
    )
    assert dup_sync.status_code == 200
    assert dup_sync.json()["results"][0]["status"] == "duplicate"

    # Same event_id with altered payload returns rejected (payload_digest_mismatch)
    tampered = {**entry_event, "elapsed_ms": 9999}
    tampered_sync = migrated_client.post(
        f"/api/v1/societies/{sid}/gates/{gid}/events:sync",
        json={"device_id": did, "device_credential": dcred, "events": [tampered]},
        headers=guard_headers,
    )
    assert tampered_sync.status_code == 200
    assert tampered_sync.json()["results"][0]["status"] == "rejected"
    assert tampered_sync.json()["results"][0]["reason_code"] == "payload_digest_mismatch"

    # Host, Guard, and Supervisor can read visit history
    for headers in (host_headers, guard_headers, sup_headers):
        hist = migrated_client.get(
            f"/api/v1/societies/{sid}/visits/{visit_data['visit_id']}/history",
            headers=headers,
        )
        assert hist.status_code == 200, hist.text
        assert hist.json()["status"] == "CHECKED_OUT"
        assert len(hist.json()["events"]) == 2


def test_out_of_order_exit_retry_and_competing_entry_conflict(
    migrated_client: TestClient, migrated_db_session: Session
) -> None:
    env = _bootstrap_visitor_env(migrated_db_session, "VIS2")
    host_headers = _login(migrated_client, env["host_user"].email)
    guard_headers = _login(migrated_client, env["guard_user"].email)
    visit_data = _issue_visit_and_pass(migrated_client, env, host_headers)

    sid = str(env["society"].society_id)
    gid = str(env["gate"].gate_id)
    did = str(env["device"].device_id)
    dcred = env["device_credential"]
    now = datetime.now(UTC)

    entry_id = str(uuid4())
    exit_id = str(uuid4())
    exit_event = {
        "event_id": exit_id,
        "device_seq": 1,
        "type": "EXIT",
        "entry_event_id": entry_id,
        "visit_id": visit_data["visit_id"],
        "pass_id": visit_data["pass_id"],
        "pass_version": visit_data["pass_version"],
        "captured_at": (now + timedelta(minutes=5)).isoformat(),
        "elapsed_ms": 300000,
    }

    # 1. EXIT arrives before ENTRY -> retry (entry_pending)
    r1 = migrated_client.post(
        f"/api/v1/societies/{sid}/gates/{gid}/events:sync",
        json={"device_id": did, "device_credential": dcred, "events": [exit_event]},
        headers=guard_headers,
    )
    assert r1.status_code == 200
    assert r1.json()["results"][0]["status"] == "retry"
    assert r1.json()["results"][0]["reason_code"] == "entry_pending"

    # 2. ENTRY arrives -> accepted; second competing ENTRY -> conflict
    entry_event = {
        "event_id": entry_id,
        "device_seq": 2,
        "type": "ENTRY",
        "visit_id": visit_data["visit_id"],
        "pass_id": visit_data["pass_id"],
        "pass_version": visit_data["pass_version"],
        "captured_at": now.isoformat(),
        "elapsed_ms": 1000,
        "qr_proof": visit_data["signed_qr"],
    }
    competing_entry = {
        **entry_event,
        "event_id": str(uuid4()),
        "device_seq": 3,
    }
    r2 = migrated_client.post(
        f"/api/v1/societies/{sid}/gates/{gid}/events:sync",
        json={"device_id": did, "device_credential": dcred, "events": [entry_event, competing_entry]},
        headers=guard_headers,
    )
    assert r2.status_code == 200
    assert r2.json()["results"][0]["status"] == "accepted"
    assert r2.json()["results"][1]["status"] == "conflict"
    assert r2.json()["results"][1]["reason_code"] == "competing_entry"

    # 3. Retry the exact same EXIT event -> accepted
    r3 = migrated_client.post(
        f"/api/v1/societies/{sid}/gates/{gid}/events:sync",
        json={"device_id": did, "device_credential": dcred, "events": [exit_event]},
        headers=guard_headers,
    )
    assert r3.status_code == 200
    assert r3.json()["results"][0]["status"] == "accepted"


def test_revoked_pass_conflict_reconciliation_and_cross_society_isolation(
    migrated_client: TestClient, migrated_db_session: Session
) -> None:
    env1 = _bootstrap_visitor_env(migrated_db_session, "VIS3A")
    env2 = _bootstrap_visitor_env(migrated_db_session, "VIS3B")

    host1_headers = _login(migrated_client, env1["host_user"].email)
    guard1_headers = _login(migrated_client, env1["guard_user"].email)
    sup1_headers = _login(migrated_client, env1["supervisor_user"].email)
    sup2_headers = _login(migrated_client, env2["supervisor_user"].email)

    visit_data = _issue_visit_and_pass(migrated_client, env1, host1_headers)
    sid1 = str(env1["society"].society_id)
    gid1 = str(env1["gate"].gate_id)
    did1 = str(env1["device"].device_id)
    dcred1 = env1["device_credential"]

    # Supervisor revokes pass
    rev = migrated_client.post(
        f"/api/v1/societies/{sid1}/passes/{visit_data['pass_id']}/revoke",
        json={"reason": "Host cancelled visit"},
        headers=sup1_headers,
    )
    assert rev.status_code == 200 and rev.json()["status"] == "REVOKED"

    # Snapshot includes revoked pass
    snap = migrated_client.post(
        f"/api/v1/societies/{sid1}/gates/{gid1}/visitor-offline-snapshot",
        json={"device_id": did1, "device_credential": dcred1},
        headers=guard1_headers,
    )
    assert snap.status_code == 200
    assert any(p["pass_id"] == visit_data["pass_id"] for p in snap.json()["revoked_passes"])

    # Online verify denies revoked pass
    ver = migrated_client.post(
        f"/api/v1/societies/{sid1}/gates/{gid1}/passes/verify",
        json={"device_id": did1, "device_credential": dcred1, "signed_qr": visit_data["signed_qr"]},
        headers=guard1_headers,
    )
    assert ver.status_code == 200
    assert ver.json()["valid"] is False and ver.json()["reason_code"] == "pass_revoked"

    # Offline ENTRY for revoked pass records conflict
    ev_id = str(uuid4())
    sync = migrated_client.post(
        f"/api/v1/societies/{sid1}/gates/{gid1}/events:sync",
        json={
            "device_id": did1,
            "device_credential": dcred1,
            "events": [
                {
                    "event_id": ev_id,
                    "device_seq": 1,
                    "type": "ENTRY",
                    "visit_id": visit_data["visit_id"],
                    "pass_id": visit_data["pass_id"],
                    "pass_version": visit_data["pass_version"],
                    "captured_at": datetime.now(UTC).isoformat(),
                    "elapsed_ms": 500,
                    "qr_proof": visit_data["signed_qr"],
                }
            ],
        },
        headers=guard1_headers,
    )
    assert sync.status_code == 200
    assert sync.json()["results"][0]["status"] == "conflict"
    assert sync.json()["results"][0]["reason_code"] == "pass_revoked"

    # Supervisor reconciles the conflict (stale version -> 409, current version 2 -> 201)
    stale_rec = migrated_client.post(
        f"/api/v1/societies/{sid1}/visits/{visit_data['visit_id']}/reconciliations",
        json={
            "event_id": ev_id,
            "expected_visit_version": 1,
            "resolution": "DISMISS_CONFLICT",
            "reason": "Visitor turned away after revocation check",
        },
        headers=sup1_headers,
    )
    assert stale_rec.status_code == 409

    rec = migrated_client.post(
        f"/api/v1/societies/{sid1}/visits/{visit_data['visit_id']}/reconciliations",
        json={
            "event_id": ev_id,
            "expected_visit_version": 2,
            "resolution": "DISMISS_CONFLICT",
            "reason": "Visitor turned away after revocation check",
        },
        headers=sup1_headers,
    )
    assert rec.status_code == 201, rec.text
    assert rec.json()["visit_version"] == 3

    # Cross-society supervisor cannot read society 1 visit history
    cross = migrated_client.get(
        f"/api/v1/societies/{sid1}/visits/{visit_data['visit_id']}/history",
        headers=sup2_headers,
    )
    assert cross.status_code == 403