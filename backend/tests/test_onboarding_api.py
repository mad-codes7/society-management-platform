from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.testclient import TestClient

from app.core.security import hash_password
from app.models.history import OccupancyHistory, Ownership
from app.models.onboarding import ApprovalRequest
from app.models.person import Person, Resident
from app.models.property import Building, Floor, Unit
from app.models.rbac import Role, UserRole
from app.models.society import Society
from app.models.user import SocietyMembership, User
from app.modules.occupancy.service import occupancy_service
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


def _register_and_login_applicant(
    client: TestClient, email: str, mobile: str = "+919876543210"
) -> dict[str, str]:
    reg = client.post(
        "/api/v1/onboarding/register",
        json={
            "first_name": "Aarav",
            "last_name": "Patil",
            "email": email,
            "mobile": mobile,
            "password": PASSWORD,
        },
    )
    assert reg.status_code == 201, reg.text
    return _login(client, email)


def _create_and_submit_owner_request(
    client: TestClient,
    applicant_headers: dict[str, str],
    society_code: str,
    idempotency_key: str,
    *,
    occupancy_requested: bool = True,
    mobile: str = "+919876543210",
    doc_type: str = "OWNERSHIP_PROOF",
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
        "profile": {"first_name": "Aarav", "last_name": "Patil", "mobile": mobile},
        "occupancy_requested": occupancy_requested,
        "move_in_date": "2026-12-15" if occupancy_requested else None,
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
        data={"document_type": doc_type},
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

    # Download signed URL & verify authentication is enforced
    dl = migrated_client.get(
        f"/api/v1/approvals/{request_id}/documents/{doc_id}/download",
        headers=admin_headers,
    )
    assert dl.status_code == 200
    unauth_resp = migrated_client.get(dl.json()["download_url"])
    assert unauth_resp.status_code == 401

    content_resp = migrated_client.get(dl.json()["download_url"], headers=admin_headers)
    assert content_resp.status_code == 200
    assert content_resp.content == b"%PDF-1.4 sample deed"

    # Verify document
    ver = migrated_client.post(
        f"/api/v1/approvals/{request_id}/documents/{doc_id}/verify",
        json={"submission_version": 1, "verification_status": "VERIFIED", "remarks": "Valid deed"},
        headers=admin_headers,
    )
    assert ver.status_code == 200 and ver.json()["verification_status"] == "VERIFIED"

    # Approve & activate (with idempotency replay check)
    approve_idem = f"approve-{uuid4().hex}"
    app_resp = migrated_client.post(
        f"/api/v1/approvals/{request_id}/approve",
        json={"submission_version": 1, "remarks": "Welcome"},
        headers={**admin_headers, "Idempotency-Key": approve_idem},
    )
    assert app_resp.status_code == 200, app_resp.text
    assert app_resp.json()["status"] == "APPROVED"

    replay_approve = migrated_client.post(
        f"/api/v1/approvals/{request_id}/approve",
        json={"submission_version": 1, "remarks": "Welcome"},
        headers={**admin_headers, "Idempotency-Key": approve_idem},
    )
    assert replay_approve.status_code == 200
    assert replay_approve.json()["status"] == "APPROVED"

    # Verify transactional activation & unit occupancy sync in DB
    migrated_db_session.expire_all()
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

    unit = migrated_db_session.scalar(select(Unit).where(Unit.unit_id == env["unit"].unit_id))
    assert unit is not None and unit.occupancy_status == "OCCUPIED"


def test_clarification_resubmit_and_security_controls(
    migrated_client: TestClient, migrated_db_session: Session
) -> None:
    env1 = _bootstrap_society(migrated_db_session, "SOCA")
    env2 = _bootstrap_society(migrated_db_session, "SOCB")

    admin1_headers = _login(migrated_client, env1["admin_email"])
    admin2_headers = _login(migrated_client, env2["admin_email"])

    applicant_email = f"meera-{uuid4().hex[:6]}@example.com"
    applicant_headers = _register_and_login_applicant(migrated_client, applicant_email, mobile="+919876500001")

    request_id, doc1_id = _create_and_submit_owner_request(
        migrated_client,
        applicant_headers,
        "SOCA",
        f"idem-{uuid4().hex}",
        mobile="+919876500001",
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
        migrated_client, admin1_headers, "SOCA", f"idem-{uuid4().hex}", mobile="+919999900001"
    )
    self_rev = migrated_client.post(
        f"/api/v1/approvals/{own_req_id}/review",
        json={"submission_version": 1},
        headers=admin1_headers,
    )
    assert self_rev.status_code == 403


@pytest.mark.parametrize("returning_owner", [False, True], ids=["former-admin", "returning-owner"])
def test_privilege_restoration_prevented_on_membership_reactivation(
    migrated_client: TestClient, migrated_db_session: Session, returning_owner: bool
) -> None:
    env = _bootstrap_society(migrated_db_session, "SOCP")
    admin_headers = _login(migrated_client, env["admin_email"])

    # Register applicant and give them an INACTIVE membership with an old society_admin role
    former_admin_email = f"former-{uuid4().hex[:6]}@example.com"
    applicant_headers = _register_and_login_applicant(
        migrated_client, former_admin_email, mobile="+919800000001"
    )

    applicant = migrated_db_session.scalar(select(User).where(User.email == former_admin_email))
    assert applicant is not None
    admin_role = migrated_db_session.scalar(select(Role).where(Role.code == "society_admin"))
    assert admin_role is not None

    old_membership = SocietyMembership(
        user_id=applicant.user_id,
        society_id=env["society"].society_id,
        status="INACTIVE",
    )
    migrated_db_session.add(old_membership)
    migrated_db_session.flush()
    migrated_db_session.add(
        UserRole(
            membership_id=old_membership.membership_id,
            role_id=admin_role.role_id,
            status="ACTIVE",
        )
    )
    original_role_id = None
    if returning_owner:
        owner_role = migrated_db_session.scalar(select(Role).where(Role.code == "owner_resident"))
        assert owner_role is not None
        old_owner_grant = UserRole(
            membership_id=old_membership.membership_id,
            role_id=owner_role.role_id,
            status="ACTIVE",
            valid_from=datetime.now(UTC) - timedelta(days=30),
            valid_to=datetime.now(UTC) - timedelta(days=1),
        )
        migrated_db_session.add(old_owner_grant)
        migrated_db_session.flush()
        original_role_id = old_owner_grant.user_role_id
    migrated_db_session.commit()

    request_id, doc_id = _create_and_submit_owner_request(
        migrated_client,
        applicant_headers,
        "SOCP",
        f"idem-{uuid4().hex}",
        mobile="+919800000001",
    )

    assert (
        migrated_client.post(
            f"/api/v1/approvals/{request_id}/review",
            json={"submission_version": 1},
            headers=admin_headers,
        ).status_code
        == 200
    )
    assert (
        migrated_client.post(
            f"/api/v1/approvals/{request_id}/documents/{doc_id}/verify",
            json={"submission_version": 1, "verification_status": "VERIFIED"},
            headers=admin_headers,
        ).status_code
        == 200
    )
    approve = migrated_client.post(
        f"/api/v1/approvals/{request_id}/approve",
        json={"submission_version": 1},
        headers=admin_headers,
    )
    assert approve.status_code == 200, approve.text

    # Verify old society_admin role was revoked and only owner_resident is active
    migrated_db_session.expire_all()
    active_roles = migrated_db_session.scalars(
        select(Role.code)
        .join(UserRole, UserRole.role_id == Role.role_id)
        .where(
            UserRole.membership_id == old_membership.membership_id,
            UserRole.status == "ACTIVE",
        )
    ).all()
    assert active_roles == ["owner_resident"]
    if original_role_id is not None:
        reactivated = migrated_db_session.get(UserRole, original_role_id)
        assert reactivated is not None and reactivated.status == "ACTIVE"
        assert reactivated.valid_to is None

    me = migrated_client.get("/api/v1/auth/me", headers=applicant_headers)
    assert me.status_code == 200
    assert [membership["roles"] for membership in me.json()["memberships"]] == [["owner_resident"]]


@pytest.mark.parametrize("document_type", ["IDENTITY_PROOF", "OWNERSHIP_PROOF"])
def test_document_reverification_invalidated_after_profile_change(
    migrated_client: TestClient, migrated_db_session: Session, document_type: str
) -> None:
    env = _bootstrap_society(migrated_db_session, "SOCD")
    admin_headers = _login(migrated_client, env["admin_email"])
    applicant_email = f"reverify-{uuid4().hex[:6]}@example.com"
    applicant_headers = _register_and_login_applicant(
        migrated_client, applicant_email, mobile="+919800000002"
    )

    request_id, doc_id = _create_and_submit_owner_request(
        migrated_client,
        applicant_headers,
        "SOCD",
        f"idem-{uuid4().hex}",
        mobile="+919800000002",
        doc_type=document_type,
    )

    # Start review and verify the sole supporting document.
    assert (
        migrated_client.post(
            f"/api/v1/approvals/{request_id}/review",
            json={"submission_version": 1},
            headers=admin_headers,
        ).status_code
        == 200
    )
    assert (
        migrated_client.post(
            f"/api/v1/approvals/{request_id}/documents/{doc_id}/verify",
            json={"submission_version": 1, "verification_status": "VERIFIED"},
            headers=admin_headers,
        ).status_code
        == 200
    )

    # Request clarification
    assert (
        migrated_client.post(
            f"/api/v1/approvals/{request_id}/clarification",
            json={
                "submission_version": 1,
                "reason": "Fix spelling in name",
                "requested_corrections": ["profile"],
            },
            headers=admin_headers,
        ).status_code
        == 200
    )

    # Applicant modifies profile and resubmits
    patch = migrated_client.patch(
        f"/api/v1/approvals/{request_id}",
        json={"profile": {"first_name": "AaravUpdated", "last_name": "Patil", "mobile": "+919800000002"}},
        headers=applicant_headers,
    )
    assert patch.status_code == 200

    resub = migrated_client.post(f"/api/v1/approvals/{request_id}/resubmit", headers=applicant_headers)
    assert resub.status_code == 200 and resub.json()["submission_version"] == 2

    # The sole document must be reverified before approval can proceed.
    assert (
        migrated_client.post(
            f"/api/v1/approvals/{request_id}/review",
            json={"submission_version": 2},
            headers=admin_headers,
        ).status_code
        == 200
    )
    docs = migrated_client.get(f"/api/v1/approvals/{request_id}/documents", headers=admin_headers)
    assert docs.status_code == 200
    assert [(doc["document_type"], doc["verification_status"]) for doc in docs.json()] == [
        (document_type, "PENDING")
    ]

    blocked = migrated_client.post(
        f"/api/v1/approvals/{request_id}/approve",
        json={"submission_version": 2},
        headers=admin_headers,
    )
    assert blocked.status_code == 409


def test_owner_without_occupancy_does_not_create_resident_or_occupy_unit(
    migrated_client: TestClient, migrated_db_session: Session
) -> None:
    env = _bootstrap_society(migrated_db_session, "SOCO")
    admin_headers = _login(migrated_client, env["admin_email"])
    applicant_email = f"investor-{uuid4().hex[:6]}@example.com"
    applicant_headers = _register_and_login_applicant(
        migrated_client, applicant_email, mobile="+919800000003"
    )

    request_id, doc_id = _create_and_submit_owner_request(
        migrated_client,
        applicant_headers,
        "SOCO",
        f"idem-{uuid4().hex}",
        occupancy_requested=False,
        mobile="+919800000003",
    )

    assert (
        migrated_client.post(
            f"/api/v1/approvals/{request_id}/review",
            json={"submission_version": 1},
            headers=admin_headers,
        ).status_code
        == 200
    )
    assert (
        migrated_client.post(
            f"/api/v1/approvals/{request_id}/documents/{doc_id}/verify",
            json={"submission_version": 1, "verification_status": "VERIFIED"},
            headers=admin_headers,
        ).status_code
        == 200
    )
    assert (
        migrated_client.post(
            f"/api/v1/approvals/{request_id}/approve",
            json={"submission_version": 1},
            headers=admin_headers,
        ).status_code
        == 200
    )

    migrated_db_session.expire_all()
    applicant = migrated_db_session.scalar(select(User).where(User.email == applicant_email))
    assert applicant is not None

    # Ownership exists, but Resident and OccupancyHistory do NOT, and Unit remains VACANT
    assert (
        migrated_db_session.scalar(
            select(Ownership).where(
                Ownership.unit_id == env["unit"].unit_id,
                Ownership.person_id == applicant.person_id,
                Ownership.status == "ACTIVE",
            )
        )
        is not None
    )
    assert (
        migrated_db_session.scalar(
            select(Resident).where(
                Resident.unit_id == env["unit"].unit_id,
                Resident.person_id == applicant.person_id,
            )
        )
        is None
    )
    assert (
        migrated_db_session.scalar(
            select(OccupancyHistory).where(
                OccupancyHistory.unit_id == env["unit"].unit_id,
                OccupancyHistory.person_id == applicant.person_id,
            )
        )
        is None
    )
    unit = migrated_db_session.scalar(select(Unit).where(Unit.unit_id == env["unit"].unit_id))
    assert unit is not None and unit.occupancy_status == "VACANT"


def test_draft_isolation_magic_bytes_and_flagged_identity_reconciliation(
    migrated_client: TestClient, migrated_db_session: Session
) -> None:
    env = _bootstrap_society(migrated_db_session, "SOCS")
    admin_headers = _login(migrated_client, env["admin_email"])

    # Reuse admin's mobile (+919999900001) to trigger identity_match_flagged
    applicant_email = f"flagged-{uuid4().hex[:6]}@example.com"
    applicant_headers = _register_and_login_applicant(
        migrated_client, applicant_email, mobile="+919999900001"
    )

    sel = migrated_client.post(
        "/api/v1/onboarding/resolve-society",
        json={"society_code": "SOCS"},
        headers=applicant_headers,
    ).json()

    draft = migrated_client.post(
        "/api/v1/approvals/",
        json={
            "selection_id": sel["selection_id"],
            "society_id": sel["society_id"],
            "unit_id": str(env["unit"].unit_id),
            "request_type": "OWNER",
            "profile": {"first_name": "Dup", "last_name": "User", "mobile": "+919999900001"},
            "occupancy_requested": False,
            "ownership": {"start_date": "2026-12-01", "share_percentage": "100.00"},
            "consent": {"identity_verification": True, "document_review": True},
        },
        headers=applicant_headers,
    )
    assert draft.status_code == 201
    request_id = draft.json()["request_id"]

    # Reviewer cannot view unsubmitted DRAFT
    assert migrated_client.get(f"/api/v1/approvals/{request_id}", headers=admin_headers).status_code == 404

    # Invalid magic bytes rejected with 422
    bad_file = migrated_client.post(
        f"/api/v1/approvals/{request_id}/documents",
        data={"document_type": "OWNERSHIP_PROOF"},
        files={"file": ("fake.pdf", b"not-a-real-pdf", "application/pdf")},
        headers=applicant_headers,
    )
    assert bad_file.status_code == 422

    # Upload valid PDF, submit, review, verify
    good_file = migrated_client.post(
        f"/api/v1/approvals/{request_id}/documents",
        data={"document_type": "OWNERSHIP_PROOF"},
        files={"file": ("real.pdf", b"%PDF-1.4 valid", "application/pdf")},
        headers=applicant_headers,
    )
    assert good_file.status_code == 201
    doc_id = good_file.json()["document_id"]

    assert migrated_client.post(f"/api/v1/approvals/{request_id}/submit", headers=applicant_headers).status_code == 200
    assert (
        migrated_client.post(
            f"/api/v1/approvals/{request_id}/review",
            json={"submission_version": 1},
            headers=admin_headers,
        ).status_code
        == 200
    )
    assert (
        migrated_client.post(
            f"/api/v1/approvals/{request_id}/documents/{doc_id}/verify",
            json={"submission_version": 1, "verification_status": "VERIFIED"},
            headers=admin_headers,
        ).status_code
        == 200
    )

    # Flagged identity match blocks approval unless reconcile_identity=True
    blocked = migrated_client.post(
        f"/api/v1/approvals/{request_id}/approve",
        json={"submission_version": 1},
        headers=admin_headers,
    )
    assert blocked.status_code == 409

    approved = migrated_client.post(
        f"/api/v1/approvals/{request_id}/approve",
        json={"submission_version": 1, "reconcile_identity": True},
        headers=admin_headers,
    )
    assert approved.status_code == 200 and approved.json()["status"] == "APPROVED"


def test_atomic_rollback_on_approval_failure(
    migrated_client: TestClient, migrated_db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _bootstrap_society(migrated_db_session, "SOCR")
    admin_headers = _login(migrated_client, env["admin_email"])
    applicant_email = f"rollback-{uuid4().hex[:6]}@example.com"
    applicant_headers = _register_and_login_applicant(
        migrated_client, applicant_email, mobile="+919800000004"
    )

    request_id, doc_id = _create_and_submit_owner_request(
        migrated_client,
        applicant_headers,
        "SOCR",
        f"idem-{uuid4().hex}",
        occupancy_requested=True,
        mobile="+919800000004",
    )

    assert (
        migrated_client.post(
            f"/api/v1/approvals/{request_id}/review",
            json={"submission_version": 1},
            headers=admin_headers,
        ).status_code
        == 200
    )
    assert (
        migrated_client.post(
            f"/api/v1/approvals/{request_id}/documents/{doc_id}/verify",
            json={"submission_version": 1, "verification_status": "VERIFIED"},
            headers=admin_headers,
        ).status_code
        == 200
    )

    def _boom(*args, **kwargs):
        raise RuntimeError("Simulated failure during occupancy check-in")

    monkeypatch.setattr(occupancy_service, "check_in", _boom)

    with pytest.raises(RuntimeError, match="Simulated failure"):
        migrated_client.post(
            f"/api/v1/approvals/{request_id}/approve",
            json={"submission_version": 1},
            headers=admin_headers,
        )

    # Verify complete rollback: request still UNDER_REVIEW, no Ownership or Membership committed
    migrated_db_session.expire_all()
    req = migrated_db_session.scalar(select(ApprovalRequest).where(ApprovalRequest.request_id == request_id))
    assert req is not None and req.status == "UNDER_REVIEW"

    applicant = migrated_db_session.scalar(select(User).where(User.email == applicant_email))
    assert applicant is not None
    assert (
        migrated_db_session.scalar(
            select(Ownership).where(
                Ownership.unit_id == env["unit"].unit_id,
                Ownership.person_id == applicant.person_id,
            )
        )
        is None
    )
    assert (
        migrated_db_session.scalar(
            select(SocietyMembership).where(
                SocietyMembership.user_id == applicant.user_id,
                SocietyMembership.society_id == env["society"].society_id,
            )
        )
        is None
    )