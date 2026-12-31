from __future__ import annotations

from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.testclient import TestClient

from app.core.security import hash_password
from app.models.history import Ownership
from app.models.person import Person, Resident
from app.models.property import Building, Floor, Unit
from app.models.rbac import Role, UserRole
from app.models.society import Society
from app.models.user import SocietyMembership, User
from scripts.seed_rbac import seed_permissions, seed_role_permissions, seed_roles

PASSWORD = "StrongPassword123!"


def _login(client: TestClient, email: str, password: str = PASSWORD) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _bootstrap_society(db: Session, code: str) -> dict:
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

    admin_email = f"admin-{code.lower()}-{uuid4().hex[:6]}@example.com"
    admin_person = Person(full_name="Society Admin", email=admin_email, mobile="+919999900001", status="ACTIVE")
    db.add(admin_person)
    db.flush()

    admin_user = User(
        person_id=admin_person.person_id,
        email=admin_email,
        password_hash=hash_password(PASSWORD),
        is_active=True,
        is_super_admin=False,
    )
    db.add(admin_user)
    db.flush()

    membership = SocietyMembership(user_id=admin_user.user_id, society_id=society.society_id, status="ACTIVE")
    db.add(membership)
    db.flush()

    admin_role = db.scalar(select(Role).where(Role.code == "society_admin"))
    assert admin_role is not None
    db.add(UserRole(membership_id=membership.membership_id, role_id=admin_role.role_id, status="ACTIVE"))
    db.commit()

    return {
        "society": society,
        "building": building,
        "unit": unit,
        "admin_user": admin_user,
        "admin_email": admin_email,
    }


def _register_and_login_applicant(client: TestClient, email: str) -> dict[str, str]:
    reg = client.post(
        "/api/v1/onboarding/register",
        json={
            "first_name": "Aarav",
            "last_name": "Patil",
            "email": email,
            "mobile": "+919876543210",
            "password": PASSWORD,
        },
    )
    assert reg.status_code == 201, reg.text
    return _login(client, email)


def _create_and_submit_owner_request(
    client: TestClient, applicant_headers: dict[str, str], society_code: str, idempotency_key: str
) -> tuple[str, str]:
    res = client.post(
        "/api/v1/onboarding/resolve-society",
        json={"society_code": society_code},
        headers=applicant_headers,
    )
    assert res.status_code == 200, res.text
    sel = res.json()

    bldgs = client.get(f"/api/v1/onboarding/selections/{sel['selection_id']}/buildings", headers=applicant_headers)
    assert bldgs.status_code == 200 and len(bldgs.json()) == 1
    building_id = bldgs.json()[0]["building_id"]

    units = client.get(
        f"/api/v1/onboarding/selections/{sel['selection_id']}/buildings/{building_id}/units",
        headers=applicant_headers,
    )
    assert units.status_code == 200 and len(units.json()) == 1
    unit_id = units.json()[0]["unit_id"]

    draft_payload = {
        "selection_id": sel["selection_id"],
        "society_id": sel["society_id"],
        "unit_id": unit_id,
        "request_type": "OWNER",
        "profile": {"first_name": "Aarav", "last_name": "Patil", "mobile": "+919876543210"},
        "occupancy_requested": True,
        "move_in_date": "2026-12-15",
        "ownership": {"start_date": "2026-12-01", "share_percentage": "100.00"},
        "family_members": [],
        "emergency_contacts": [],
        "consent": {"identity_verification": True, "document_review": True},
    }
    draft = client.post(
        "/api/v1/approvals/",
        json=draft_payload,
        headers={**applicant_headers, "Idempotency-Key": idempotency_key},
    )
    assert draft.status_code == 201, draft.text
    request_id = draft.json()["request_id"]

    # Idempotent replay returns same request_id
    replay = client.post(
        "/api/v1/approvals/",
        json=draft_payload,
        headers={**applicant_headers, "Idempotency-Key": idempotency_key},
    )
    assert replay.status_code == 201
    assert replay.json()["request_id"] == request_id

    # Duplicate active application without same idempotency key -> 409
    dup = client.post("/api/v1/approvals/", json=draft_payload, headers=applicant_headers)
    assert dup.status_code == 409

    # Upload document
    upload = client.post(
        f"/api/v1/approvals/{request_id}/documents",
        data={"document_type": "OWNERSHIP_PROOF"},
        files={"file": ("deed.pdf", b"%PDF-1.4 sample deed", "application/pdf")},
        headers=applicant_headers,
    )
    assert upload.status_code == 201, upload.text
    doc_id = upload.json()["document_id"]

    # Submit
    sub = client.post(f"/api/v1/approvals/{request_id}/submit", headers=applicant_headers)
    assert sub.status_code == 200, sub.text
    assert sub.json()["status"] == "SUBMITTED"
    return request_id, doc_id


def test_owner_onboarding_happy_path_and_activation(
    migrated_client: TestClient, migrated_db_session: Session
) -> None:
    env = _bootstrap_society(migrated_db_session, "SOC1")
    applicant_email = f"aarav-{uuid4().hex[:6]}@example.com"
    applicant_headers = _register_and_login_applicant(migrated_client, applicant_email)
    admin_headers = _login(migrated_client, env["admin_email"])

    request_id, doc_id = _create_and_submit_owner_request(
        migrated_client, applicant_headers, "SOC1", f"idem-{uuid4().hex}"
    )

    # Reviewer sees it in society queue
    queue = migrated_client.get(
        f"/api/v1/approvals/societies/{env['society'].society_id}?status=SUBMITTED",
        headers=admin_headers,
    )
    assert queue.status_code == 200, queue.text
    assert queue.json()["total"] == 1
    assert queue.json()["items"][0]["request_id"] == request_id

    # Start review
    rev = migrated_client.post(
        f"/api/v1/approvals/{request_id}/review",
        json={"submission_version": 1},
        headers=admin_headers,
    )
    assert rev.status_code == 200 and rev.json()["status"] == "UNDER_REVIEW"

    # Cannot approve before document is verified
    premature = migrated_client.post(
        f"/api/v1/approvals/{request_id}/approve",
        json={"submission_version": 1},
        headers=admin_headers,
    )
    assert premature.status_code == 409

    # Download signed URL & fetch content
    dl = migrated_client.get(
        f"/api/v1/approvals/{request_id}/documents/{doc_id}/download",
        headers=admin_headers,
    )
    assert dl.status_code == 200
    content_resp = migrated_client.get(dl.json()["download_url"])
    assert content_resp.status_code == 200
    assert content_resp.content == b"%PDF-1.4 sample deed"

    # Verify document
    ver = migrated_client.post(
        f"/api/v1/approvals/{request_id}/documents/{doc_id}/verify",
        json={"submission_version": 1, "verification_status": "VERIFIED", "remarks": "Valid deed"},
        headers=admin_headers,
    )
    assert ver.status_code == 200 and ver.json()["verification_status"] == "VERIFIED"

    # Approve & activate
    app_resp = migrated_client.post(
        f"/api/v1/approvals/{request_id}/approve",
        json={"submission_version": 1, "remarks": "Welcome"},
        headers=admin_headers,
    )
    assert app_resp.status_code == 200, app_resp.text
    assert app_resp.json()["status"] == "APPROVED"

    # Verify transactional activation in DB
    applicant = migrated_db_session.scalar(select(User).where(User.email == applicant_email))
    assert applicant is not None
    membership = migrated_db_session.scalar(
        select(SocietyMembership).where(
            SocietyMembership.user_id == applicant.user_id,
            SocietyMembership.society_id == env["society"].society_id,
        )
    )
    assert membership is not None and membership.status == "ACTIVE"

    ownership = migrated_db_session.scalar(
        select(Ownership).where(
            Ownership.society_id == env["society"].society_id,
            Ownership.unit_id == env["unit"].unit_id,
            Ownership.person_id == applicant.person_id,
            Ownership.status == "ACTIVE",
        )
    )
    assert ownership is not None

    resident = migrated_db_session.scalar(
        select(Resident).where(
            Resident.society_id == env["society"].society_id,
            Resident.unit_id == env["unit"].unit_id,
            Resident.person_id == applicant.person_id,
            Resident.status == "ACTIVE",
        )
    )
    assert resident is not None


def test_clarification_resubmit_and_security_controls(
    migrated_client: TestClient, migrated_db_session: Session
) -> None:
    env1 = _bootstrap_society(migrated_db_session, "SOCA")
    env2 = _bootstrap_society(migrated_db_session, "SOCB")

    admin1_headers = _login(migrated_client, env1["admin_email"])
    admin2_headers = _login(migrated_client, env2["admin_email"])

    applicant_email = f"meera-{uuid4().hex[:6]}@example.com"
    applicant_headers = _register_and_login_applicant(migrated_client, applicant_email)

    request_id, doc1_id = _create_and_submit_owner_request(
        migrated_client, applicant_headers, "SOCA", f"idem-{uuid4().hex}"
    )

    # Cross-society admin cannot access request or documents (IDOR protection)
    assert migrated_client.get(f"/api/v1/approvals/{request_id}", headers=admin2_headers).status_code == 404
    assert migrated_client.get(f"/api/v1/approvals/{request_id}/documents", headers=admin2_headers).status_code == 404

    # Reviewer starts review & requests clarification
    assert (
        migrated_client.post(
            f"/api/v1/approvals/{request_id}/review",
            json={"submission_version": 1},
            headers=admin1_headers,
        ).status_code
        == 200
    )
    clar = migrated_client.post(
        f"/api/v1/approvals/{request_id}/clarification",
        json={
            "submission_version": 1,
            "reason": "Upload clear page with unit number",
            "requested_corrections": ["OWNERSHIP_PROOF"],
        },
        headers=admin1_headers,
    )
    assert clar.status_code == 200 and clar.json()["status"] == "CLARIFICATION_REQUIRED"

    # Applicant uploads replacement doc and resubmits (version -> 2)
    doc2 = migrated_client.post(
        f"/api/v1/approvals/{request_id}/documents",
        data={"document_type": "OWNERSHIP_PROOF", "replaces_document_id": doc1_id},
        files={"file": ("deed-v2.pdf", b"%PDF-1.4 clear deed", "application/pdf")},
        headers=applicant_headers,
    )
    assert doc2.status_code == 201 and doc2.json()["version"] == 2

    resub = migrated_client.post(f"/api/v1/approvals/{request_id}/resubmit", headers=applicant_headers)
    assert resub.status_code == 200
    assert resub.json()["status"] == "RESUBMITTED"
    assert resub.json()["submission_version"] == 2

    # Stale version 1 rejected with 409
    stale = migrated_client.post(
        f"/api/v1/approvals/{request_id}/review",
        json={"submission_version": 1},
        headers=admin1_headers,
    )
    assert stale.status_code == 409

    # Self-approval prohibited: admin1 applies to SOCA and tries to review own request -> 403
    own_req_id, _ = _create_and_submit_owner_request(
        migrated_client, admin1_headers, "SOCA", f"idem-{uuid4().hex}"
    )
    self_rev = migrated_client.post(
        f"/api/v1/approvals/{own_req_id}/review",
        json={"submission_version": 1},
        headers=admin1_headers,
    )
    assert self_rev.status_code == 403