from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.testclient import TestClient

from app.core.database import get_db
from app.main import app
from app.models import AuditLog, OnboardingSelection, Person, ResidentInvitation, Role, SocietyMembership, Unit, User, UserRole
from test_auth_tenancy import bearer_headers
from test_onboarding_api import _bootstrap_society


RESOLVE = "/api/v1/onboarding/resolve-society"


def account(db, name, *, platform=False, active=True):
    user = User(
        email=f"{uuid4().hex}@example.com", person=Person(full_name=name),
        is_super_admin=platform, is_active=active,
    )
    db.add(user)
    db.flush()
    return user


def membership(db, user, society, *role_codes):
    row = SocietyMembership(user_id=user.user_id, society_id=society.society_id)
    db.add(row)
    db.flush()
    for code in role_codes:
        role = db.scalar(select(Role).where(Role.code == code))
        assert role is not None
        db.add(UserRole(membership_id=row.membership_id, role_id=role.role_id))
    db.flush()
    return row


def invitations(society):
    return f"/api/v1/onboarding/societies/{society.society_id}/invitations"


@pytest.fixture
def societies(migrated_db_session):
    return (
        _bootstrap_society(migrated_db_session, f"A-{uuid4().hex[:8]}"),
        _bootstrap_society(migrated_db_session, f"B-{uuid4().hex[:8]}"),
    )


def test_administrator_directory_is_platform_only_and_lists_effective_grants(
    migrated_client, migrated_db_session, societies,
):
    client, db = migrated_client, migrated_db_session
    a, b = societies
    path = f"/api/v1/auth/societies/{a['society'].society_id}/administrators"
    platform = bearer_headers(account(db, "Platform", platform=True))
    assert client.get(path).status_code == 401
    assert client.get(path, headers=bearer_headers(a["admin_user"])).status_code == 403

    extra = account(db, "Morgan Directory")
    row = membership(db, extra, a["society"], "society_admin", "security_guard")
    membership(db, account(db, "Morgan Other Society"), b["society"], "society_admin")
    membership(db, account(db, "Morgan Disabled", active=False), a["society"], "society_admin")
    past = db.scalar(select(func.now())) - timedelta(days=1)
    ended = membership(db, account(db, "Morgan Ended"), a["society"], "society_admin")
    ended.joined_at = past - timedelta(days=1)
    ended.left_at = past
    expired = membership(db, account(db, "Morgan Expired Role"), a["society"], "society_admin")
    role = db.scalar(select(UserRole).where(UserRole.membership_id == expired.membership_id))
    role.valid_from = past - timedelta(days=1)
    role.valid_to = past
    db.flush()

    result = client.get(path, params={"search": "mOrGaN", "limit": 1}, headers=platform)
    assert result.status_code == 200, result.text
    page = result.json()
    assert page["total"] == 1 and page["offset"] == 0 and page["limit"] == 1
    item = page["items"][0]
    assert (item["display_name"], item["user_id"], item["membership_id"]) == (
        "Morgan Directory", str(extra.user_id), str(row.membership_id),
    )
    assert item["is_active"] is True and item["membership_status"] == "ACTIVE"
    assert client.get(path, params={"offset": 1, "search": "Morgan"}, headers=platform).json()["items"] == []
    assert client.get(path, params={"limit": 101}, headers=platform).status_code == 422


def test_guard_directory_requires_assignment_grant_and_matches_effective_eligibility(
    migrated_client, migrated_db_session, societies,
):
    client, db = migrated_client, migrated_db_session
    a, b = societies
    society = a["society"]
    path = f"/api/v1/societies/{society.society_id}/guards/eligible"
    admin = bearer_headers(a["admin_user"])
    outsider = bearer_headers(b["admin_user"])
    guard = account(db, "Taylor Guard")
    member = membership(db, guard, society, "security_guard", "tenant")
    guard_headers = bearer_headers(guard)
    membership(db, account(db, "Taylor Outside"), b["society"], "security_guard")
    membership(db, account(db, "Taylor Inactive", active=False), society, "security_guard")
    membership(db, account(db, "Taylor No Grant"), society, "tenant")
    future_member = membership(db, account(db, "Taylor Future Member"), society, "security_guard")
    future_member.joined_at = db.scalar(select(func.now())) + timedelta(days=1)
    future_grant = membership(db, account(db, "Taylor Future Role"), society, "security_guard")
    role = db.scalar(select(UserRole).where(UserRole.membership_id == future_grant.membership_id))
    role.valid_from = future_member.joined_at
    db.flush()

    assert client.get(path).status_code == 401
    assert client.get(path, headers=outsider).status_code == 403
    assert client.get(path, headers=guard_headers).status_code == 403
    response = client.get(path, params={"search": "taylor", "limit": 1}, headers=admin)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "items": [{"display_name": "Taylor Guard", "user_id": str(guard.user_id),
                   "membership_id": str(member.membership_id)}],
        "total": 1, "limit": 1, "offset": 0,
    }
    gate = client.post(f"/api/v1/societies/{society.society_id}/gates", json={"name": "Main"}, headers=admin)
    assert gate.status_code == 201, gate.text
    target = f"/api/v1/societies/{society.society_id}/gates/{gate.json()['gate_id']}/assignments"
    assignment = client.post(
        target, json={"membership_id": str(member.membership_id),
                      "starts_at": db.scalar(select(func.now())).isoformat()}, headers=admin,
    )
    assert assignment.status_code == 201, assignment.text


def test_invitation_is_hashed_scoped_and_does_not_bypass_approval(
    migrated_client, migrated_db_session, societies,
):
    client, db = migrated_client, migrated_db_session
    a, b = societies
    path = invitations(a["society"])
    admin, outsider = bearer_headers(a["admin_user"]), bearer_headers(b["admin_user"])
    applicant = account(db, "Applicant")
    headers = bearer_headers(applicant)
    assert client.post(path, json={}).status_code == 401
    assert client.post(path, json={}, headers=headers).status_code == 403
    assert client.get(path, headers=outsider).status_code == 403
    assert client.post(path, json={"unit_id": str(b["unit"].unit_id)}, headers=admin).status_code == 404

    issued = client.post(path, json={"unit_id": str(a["unit"].unit_id)}, headers=admin)
    assert issued.status_code == 201, issued.text
    assert "no-store" in issued.headers["cache-control"]
    invite = issued.json()
    secret = invite["invitation_reference"]
    internal = db.get(ResidentInvitation, UUID(invite["invitation_id"]))
    assert internal.credential_hash == sha256(secret.encode()).hexdigest()
    page = client.get(path, headers=admin, params={"limit": 1}).json()
    assert page["total"] == 1 and page["items"][0]["status"] == "ACTIVE"
    assert "invitation_reference" not in page["items"][0] and "credential_hash" not in page["items"][0]

    invalid = client.post(RESOLVE, json={"invitation_reference": secret, "society_code": "extra"}, headers=headers)
    assert invalid.status_code == 422 and secret not in invalid.text
    redemption = client.post(RESOLVE, json={"invitation_reference": secret}, headers=headers)
    assert redemption.status_code == 200, redemption.text
    selection = redemption.json()
    assert selection["society_id"] == str(a["society"].society_id)
    stored = db.get(OnboardingSelection, UUID(selection["selection_id"]))
    assert stored.user_id == applicant.user_id and stored.invitation_reference is None
    assert stored.restricted_unit_id == a["unit"].unit_id
    assert stored.restricted_building_id == a["building"].building_id
    assert client.post(RESOLVE, json={"invitation_reference": secret}, headers=headers).status_code == 404
    assert client.get(f"/api/v1/onboarding/selections/{selection['selection_id']}/buildings",
                      headers=outsider).status_code == 404
    labels = client.get(
        f"/api/v1/onboarding/selections/{selection['selection_id']}/buildings/{a['building'].building_id}/units",
        headers=headers,
    )
    assert labels.json() == [{"unit_id": str(a["unit"].unit_id), "unit_number": "101"}]

    other_unit = Unit(society_id=a["society"].society_id, building_id=a["building"].building_id,
                      floor_id=a["unit"].floor_id, unit_number="102")
    db.add(other_unit)
    db.flush()
    draft = {
        "selection_id": selection["selection_id"], "society_id": selection["society_id"],
        "unit_id": str(a["unit"].unit_id), "request_type": "OWNER",
        "profile": {"first_name": "Synthetic", "last_name": "Applicant", "mobile": "+12025550101"},
        "ownership": {"start_date": "2026-01-01", "share_percentage": "100"},
        "consent": {"identity_verification": True, "document_review": True},
    }
    assert client.post("/api/v1/approvals/", json={**draft, "society_id": str(b["society"].society_id),
                                                  "unit_id": str(b["unit"].unit_id)}, headers=headers).status_code == 422
    assert client.post("/api/v1/approvals/", json={**draft, "unit_id": str(other_unit.unit_id)},
                       headers=headers).status_code == 403
    created = client.post("/api/v1/approvals/", json=draft, headers=headers)
    assert created.status_code == 201, created.text
    request_path = f"/api/v1/approvals/{created.json()['request_id']}"
    assert client.post(request_path + "/submit", headers=headers).status_code == 422
    # An unsubmitted draft is hidden from reviewers.
    assert client.post(request_path + "/approve", json={"submission_version": 1}, headers=admin).status_code == 404
    upload = client.post(
        request_path + "/documents", data={"document_type": "OWNERSHIP_PROOF"},
        files={"file": ("proof.pdf", b"%PDF-1.4 synthetic proof", "application/pdf")}, headers=headers,
    )
    assert upload.status_code == 201, upload.text
    assert client.post(request_path + "/submit", headers=headers).status_code == 200
    assert client.post(request_path + "/review", json={"submission_version": 1}, headers=admin).status_code == 200
    assert client.post(request_path + "/approve", json={"submission_version": 1}, headers=admin).status_code == 409
    assert client.get("/api/v1/auth/me", headers=headers).json()["memberships"] == []
    events = db.scalars(select(AuditLog).where(
        AuditLog.entity_type == "resident_invitation", AuditLog.entity_id == invite["invitation_id"],
    )).all()
    assert {row.action for row in events} == {"RESIDENT_INVITATION_ISSUED", "RESIDENT_INVITATION_REDEEMED"}
    assert all(row.before_data is None and row.after_data is None for row in events)


def test_invitation_expiry_revocation_and_registration_code_flow(migrated_client, migrated_db_session, societies):
    client, db = migrated_client, migrated_db_session
    a, b = societies
    path = invitations(a["society"])
    admin, outsider = bearer_headers(a["admin_user"]), bearer_headers(b["admin_user"])
    headers = bearer_headers(account(db, "Applicant"))
    first = client.post(path, json={}, headers=admin).json()
    tail = f"/{first['invitation_id']}/revoke"
    assert client.post(invitations(b["society"]) + tail, headers=outsider).status_code == 404
    revoked = client.post(path + tail, headers=admin)
    assert revoked.status_code == 200 and revoked.json()["status"] == "REVOKED"
    assert "invitation_reference" not in revoked.json()
    assert client.post(path + tail, headers=admin).json()["revoked_at"] == revoked.json()["revoked_at"]
    assert client.post(RESOLVE, json={"invitation_reference": first["invitation_reference"]}, headers=headers).status_code == 404

    expired = client.post(path, json={}, headers=admin).json()
    row = db.get(ResidentInvitation, UUID(expired["invitation_id"]))
    now = db.scalar(select(func.now()))
    row.created_at, row.expires_at = now - timedelta(days=2), now - timedelta(days=1)
    db.flush()
    assert client.post(RESOLVE, json={"invitation_reference": expired["invitation_reference"]}, headers=headers).status_code == 404
    assert client.post(path + f"/{row.invitation_id}/revoke", headers=admin).status_code == 409
    assert client.post(RESOLVE, json={"invitation_reference": a["society"].registration_no}, headers=headers).status_code == 404
    registration = client.post(RESOLVE, json={"society_code": a["society"].registration_no}, headers=headers)
    assert registration.status_code == 200
    assert registration.json()["society_id"] == str(a["society"].society_id)


def test_only_one_concurrent_redemption_creates_a_selection(migrated_engine, monkeypatch):
    with Session(migrated_engine) as db:
        env = _bootstrap_society(db, f"R-{uuid4().hex[:8]}")
        path = invitations(env["society"])
        admin = bearer_headers(env["admin_user"])
        applicants = [account(db, "Concurrent Applicant") for _ in range(2)]
        headers = [bearer_headers(user) for user in applicants]
        user_ids = [user.user_id for user in applicants]
        db.commit()

    def independent_session():
        with Session(migrated_engine) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, independent_session)
    with TestClient(app) as client:
        result = client.post(path, json={}, headers=admin)
        assert result.status_code == 201, result.text
        invite = result.json()

    together = Barrier(2)

    def redeem(header):
        with TestClient(app) as client:
            together.wait(timeout=10)
            return client.post(RESOLVE, json={"invitation_reference": invite["invitation_reference"]}, headers=header)

    with ThreadPoolExecutor(max_workers=2) as executor:
        replies = list(executor.map(redeem, headers))
    assert sorted(reply.status_code for reply in replies) == [200, 404]
    with Session(migrated_engine) as db:
        stored = db.get(ResidentInvitation, UUID(invite["invitation_id"]))
        selections = db.scalars(select(OnboardingSelection).where(
            OnboardingSelection.user_id.in_(user_ids),
        )).all()
        assert len(selections) == 1 and stored.selection_id == selections[0].selection_id
        assert stored.redeemed_at is not None
