from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier, Event
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import ALGORITHM, decode_access_token, hash_password, hash_refresh_token
from app.models.audit import AuditLog
from app.models.auth_session import AuthSession, LoginRateWindow, RefreshCredential
from app.models.person import Person
from app.models.rbac import UserRole
from app.models.user import SocietyMembership, User
from app.modules.auth.schemas import LoginRequest
from app.modules.auth.session_service import SessionService
from test_auth_tenancy import PASSWORD, bearer_headers, seeded_roles, tenant_data
from test_rbac import assign_role


AUTH = "/api/v1/auth"


def login(client, user):
    response = client.post(f"{AUTH}/login", json={"email": user.email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()


def refresh(client, token):
    return client.post(f"{AUTH}/refresh", json={"refresh_token": token})


def access_headers(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def family_id(tokens):
    return UUID(decode_access_token(tokens["access_token"])["sid"])


def sign_access_claims(claims):
    return jwt.encode(claims, settings.jwt_secret_key.get_secret_value(), algorithm=ALGORITHM)


def test_login_and_refresh_rotate_the_digest_without_extending_the_family(client, db_session, tenant_data):
    user = tenant_data["regular_user"]
    tokens = login(client, user)
    assert tokens["token_type"] == "bearer"
    assert tokens["expires_in"] == settings.jwt_access_token_expire_minutes * 60
    sid = family_id(tokens)
    family = db_session.get(AuthSession, sid)
    assert family.user_id == user.user_id
    assert family.expires_at - family.created_at == timedelta(days=settings.auth_refresh_session_days)
    first_digest = hash_refresh_token(tokens["refresh_token"])
    first = db_session.get(RefreshCredential, first_digest)
    assert first.consumed_at is None
    assert first.token_hash != tokens["refresh_token"]

    rotation = refresh(client, tokens["refresh_token"])
    assert rotation.status_code == 200
    assert rotation.headers["Cache-Control"] == "no-store"
    rotated = rotation.json()
    assert rotated["refresh_token"] != tokens["refresh_token"]
    assert rotated["refresh_expires_at"] == tokens["refresh_expires_at"]
    assert family_id(rotated) == sid
    db_session.refresh(first)
    assert first.consumed_at is not None
    assert db_session.get(RefreshCredential, hash_refresh_token(rotated["refresh_token"])).consumed_at is None
    assert client.get(f"{AUTH}/me", headers=access_headers(rotated)).json()["user_id"] == str(user.user_id)
    events = db_session.scalars(select(AuditLog).where(AuditLog.entity_id == str(user.user_id))).all()
    assert {event.action for event in events} == {"login_succeeded", "refresh_succeeded"}
    assert all(event.before_data is None and event.after_data is None for event in events)


@pytest.mark.parametrize("case", ["expired", "legacy", "issuer", "audience", "other_subject", "missing_family", "tampered"])
def test_access_bearer_rejects_invalid_claims_or_signature(client, tenant_data, case):
    user = tenant_data["regular_user"]
    tokens = login(client, user)
    claims = decode_access_token(tokens["access_token"])
    if case == "expired":
        claims["iat"] -= 1800
        claims["exp"] = claims["iat"] + 1
    elif case == "legacy":
        claims.pop("sid")
        claims.pop("iss")
        claims.pop("aud")
    elif case == "issuer":
        claims["iss"] = "other-issuer"
    elif case == "audience":
        claims["aud"] = "other-audience"
    elif case == "other_subject":
        claims["sub"] = str(tenant_data["super_admin"].user_id)
    elif case == "missing_family":
        claims["sid"] = str(uuid4())

    token = sign_access_claims(claims)
    if case == "tampered":
        start, signature = token.rsplit(".", 1)
        first = "A" if signature[0] != "A" else "B"
        token = f"{start}.{first}{signature[1:]}"
    result = client.get(f"{AUTH}/me", headers={"Authorization": f"Bearer {token}"})
    assert result.status_code == 401
    assert result.headers["WWW-Authenticate"] == "Bearer"


def test_consumed_refresh_token_revokes_winning_family_only(client, db_session, tenant_data):
    user = tenant_data["regular_user"]
    first = login(client, user)
    independent = login(client, user)
    rotated_response = refresh(client, first["refresh_token"])
    assert rotated_response.status_code == 200
    rotated = rotated_response.json()

    unknown = refresh(client, "x" * 43)
    replay = refresh(client, first["refresh_token"])
    assert unknown.status_code == replay.status_code == 401
    assert unknown.json() == replay.json()
    assert refresh(client, rotated["refresh_token"]).status_code == 401
    for tokens in (first, rotated):
        assert client.get(f"{AUTH}/me", headers=access_headers(tokens)).status_code == 401
    assert client.get(f"{AUTH}/me", headers=access_headers(independent)).status_code == 200
    assert refresh(client, independent["refresh_token"]).status_code == 200
    assert db_session.scalar(
        select(func.count()).select_from(AuditLog).where(AuditLog.action == "refresh_reuse_revoked")
    ) == 1


@pytest.fixture
def migrated_login(migrated_engine):
    service = SessionService()
    with Session(migrated_engine) as db:
        email = f"{uuid4().hex}@example.com"
        user = User(
            person=Person(full_name="Concurrent session"), email=email,
            password_hash=hash_password(PASSWORD), is_active=True,
        )
        db.add(user)
        db.flush()
        user_id = user.user_id
        db.commit()
        tokens = service.login(db, LoginRequest(email=email, password=PASSWORD), "concurrency-test")
        return user_id, UUID(decode_access_token(tokens.access_token)["sid"]), tokens.refresh_token


def test_concurrent_refresh_rotates_once_and_revokes_on_reuse(migrated_engine, migrated_login):
    service = SessionService()
    user_id, sid, token = migrated_login
    barrier = Barrier(2)

    def rotate():
        with Session(migrated_engine) as db:
            barrier.wait(timeout=10)
            try:
                result = service.refresh(db, token)
            except HTTPException as error:
                return error.status_code, None
            return 200, result

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(rotate)
        second = pool.submit(rotate)
        outcomes = [first.result(timeout=15), second.result(timeout=15)]
    assert sorted(code for code, _ in outcomes) == [200, 401]
    issued = next(result for _, result in outcomes if result is not None)
    with Session(migrated_engine) as db:
        family = db.get(AuthSession, sid)
        assert family.revoked_at is not None
        assert service.sessions.active_user(db, user_id, sid) is None
        assert db.scalar(select(func.count()).select_from(RefreshCredential).where(
            RefreshCredential.session_id == sid
        )) == 2
        assert db.scalar(select(func.count()).select_from(AuditLog).where(
            AuditLog.entity_id == str(user_id), AuditLog.action == "refresh_reuse_revoked"
        )) == 1
        with pytest.raises(HTTPException) as denied:
            service.refresh(db, issued.refresh_token)
        assert denied.value.status_code == 401


def test_refresh_serializes_with_account_deactivation(migrated_engine, migrated_login):
    service = SessionService()
    user_id, sid, token = migrated_login
    started = Event()

    def refresh_during_deactivation():
        with Session(migrated_engine) as worker:
            started.set()
            with pytest.raises(HTTPException) as denied:
                service.refresh(worker, token)
            return denied.value.status_code

    with ThreadPoolExecutor(max_workers=1) as pool, Session(migrated_engine) as admin:
        user = service.accounts.lock_user(admin, user_id)
        pending = pool.submit(refresh_during_deactivation)
        assert started.wait(timeout=10)
        user.is_active = False
        service.sessions.revoke_for_user(admin, user_id, datetime.now(timezone.utc))
        admin.commit()
        assert pending.result(timeout=15) == 401
        assert service.sessions.active_user(admin, user_id, sid) is None


def test_logout_revokes_the_session_without_a_live_access_token(client, tenant_data):
    user = tenant_data["regular_user"]
    first = login(client, user)
    second = login(client, user)
    body = {"refresh_token": first["refresh_token"]}
    assert client.post(f"{AUTH}/logout", json=body).status_code == 204
    assert client.post(f"{AUTH}/logout", json=body).status_code == 204
    assert client.post(f"{AUTH}/logout", json={"refresh_token": "x" * 43}).status_code == 204
    assert client.get(f"{AUTH}/me", headers=access_headers(first)).status_code == 401
    assert refresh(client, first["refresh_token"]).status_code == 401
    assert client.get(f"{AUTH}/me", headers=access_headers(second)).status_code == 200


def test_expired_family_blocks_access_and_refresh(client, db_session, tenant_data):
    tokens = login(client, tenant_data["regular_user"])
    family = db_session.get(AuthSession, family_id(tokens))
    now = datetime.now(timezone.utc)
    family.created_at = now - timedelta(days=2)
    family.expires_at = now - timedelta(days=1)
    db_session.flush()
    assert refresh(client, tokens["refresh_token"]).status_code == 401
    assert client.get(f"{AUTH}/me", headers=access_headers(tokens)).status_code == 401


@pytest.mark.parametrize("change", ["deactivate", "email"])
def test_account_security_changes_revoke_all_existing_sessions(client, tenant_data, change):
    user = tenant_data["regular_user"]
    first, second = login(client, user), login(client, user)
    admin_headers = bearer_headers(tenant_data["super_admin"])
    body = {"is_active": False} if change == "deactivate" else {"email": f"{uuid4().hex}@example.com"}
    result = client.patch(f"{AUTH}/users/{user.user_id}", headers=admin_headers, json=body)
    assert result.status_code == 200
    if change == "deactivate":
        denied = client.post(f"{AUTH}/login", json={"email": user.email, "password": PASSWORD})
        assert denied.status_code == 403
        assert client.patch(f"{AUTH}/users/{user.user_id}", headers=admin_headers, json={"is_active": True}).status_code == 200
    for tokens in (first, second):
        assert client.get(f"{AUTH}/me", headers=access_headers(tokens)).status_code == 401
        assert refresh(client, tokens["refresh_token"]).status_code == 401
    assert client.get(f"{AUTH}/me", headers=access_headers(login(client, user))).status_code == 200


@pytest.mark.parametrize("state", ["future", "expired", "inactive", "suspended", "society", "role"])
def test_access_and_refreshed_sessions_use_live_membership_and_role_state(
    client, db_session, tenant_data, seeded_roles, state
):
    user = tenant_data["regular_user"]
    society = tenant_data["society_a"]
    other = tenant_data["society_b"]
    assign_role(db_session, user, society.society_id, seeded_roles["Society Admin"])
    db_session.add(SocietyMembership(user_id=user.user_id, society_id=other.society_id, status="ACTIVE"))
    db_session.flush()
    assign_role(db_session, user, other.society_id, seeded_roles["Society Admin"])
    db_session.flush()

    tokens = login(client, user)
    path = f"/api/v1/properties/societies/{society.society_id}/buildings"
    assert client.get(path, headers=access_headers(tokens)).status_code == 200
    membership = db_session.scalar(select(SocietyMembership).filter_by(
        user_id=user.user_id, society_id=society.society_id
    ))
    now = datetime.now(timezone.utc)
    if state == "future":
        membership.joined_at = now + timedelta(days=1)
    elif state == "expired":
        membership.joined_at = now - timedelta(days=2)
        membership.left_at = now - timedelta(days=1)
    elif state in {"inactive", "suspended"}:
        membership.status = state.upper()
    elif state == "society":
        society.status = "SUSPENDED"
    else:
        assignment = db_session.scalar(select(UserRole).filter_by(membership_id=membership.membership_id))
        assignment.valid_from = now - timedelta(days=2)
        assignment.valid_to = now - timedelta(days=1)
    db_session.flush()

    rotation = refresh(client, tokens["refresh_token"])
    assert rotation.status_code == 200
    for current in (tokens, rotation.json()):
        headers = access_headers(current)
        assert client.get(path, headers=headers).status_code == 403
        allowed = client.get(f"/api/v1/properties/societies/{other.society_id}/buildings", headers=headers)
        assert allowed.status_code == 200
        profile = client.get(f"{AUTH}/me", headers=headers).json()
        expected = {str(other.society_id)}
        if state == "role":
            expected.add(str(society.society_id))
        assert {membership["society_id"] for membership in profile["memberships"]} == expected


def test_platform_admin_needs_an_active_session_without_society_membership(client, db_session, tenant_data):
    user = tenant_data["super_admin"]
    assert db_session.scalar(select(func.count()).select_from(SocietyMembership).where(
        SocietyMembership.user_id == user.user_id
    )) == 0
    tokens = login(client, user)
    society = tenant_data["society_b"]
    society.status = "SUSPENDED"
    db_session.flush()
    path = f"/api/v1/properties/societies/{society.society_id}/buildings"
    assert client.get(path, headers=access_headers(tokens)).status_code == 200
    assert client.post(f"{AUTH}/logout", json={"refresh_token": tokens["refresh_token"]}).status_code == 204
    assert client.get(path, headers=access_headers(tokens)).status_code == 401


def test_login_throttles_before_password_checks_and_redacts_bad_input(client, db_session, monkeypatch, tenant_data):
    monkeypatch.setattr(settings, "auth_login_max_attempts", 2)
    monkeypatch.setattr(settings, "auth_login_window_seconds", 3600)
    user = tenant_data["regular_user"]
    first = client.post(f"{AUTH}/login", json={"email": user.email, "password": "wrong"})
    second = client.post(f"{AUTH}/login", json={"email": "absent@example.com", "password": "wrong"})
    assert first.status_code == second.status_code == 401
    assert first.json() == second.json()
    blocked = client.post(
        f"{AUTH}/login", headers={"X-Forwarded-For": "192.0.2.9"},
        json={"email": user.email, "password": PASSWORD},
    )
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0
    window = db_session.scalar(select(LoginRateWindow))
    assert window.attempts == 2
    assert len(window.source_key) == 64
    logs = db_session.scalars(select(AuditLog)).all()
    assert {event.action for event in logs} == {"login_failed", "login_rate_threshold_reached"}
    assert all(event.entity_id is None and event.after_data is None for event in logs)

    secret = "unexpected-sensitive-credential"
    for route, body in (
        ("login", {"email": user.email, "password": secret * 70}),
        ("refresh", {"refresh_token": secret}),
        ("logout", {"refresh_token": secret}),
    ):
        invalid = client.post(f"{AUTH}/{route}", json=body)
        assert invalid.status_code == 422
        assert secret not in invalid.text


def test_account_audit_hides_legacy_snapshots_and_society_access(client, db_session, tenant_data, seeded_roles):
    society_id = tenant_data["society_a"].society_id
    assign_role(db_session, tenant_data["regular_user"], society_id, seeded_roles["Society Admin"])
    db_session.add(AuditLog(
        society_id=society_id,
        entity_type="user",
        action="society_admin_updated",
        before_data={"email": "old@example.com", "is_active": True},
        after_data={"email": "new@example.com", "mobile": "123456789", "is_active": False},
    ))
    db_session.flush()
    query = f"/api/v1/audit-logs?society_id={society_id}&action=society_admin_updated"
    society_audit = client.get(query, headers=bearer_headers(tenant_data["regular_user"]))
    assert society_audit.status_code == 200
    assert society_audit.json()["total"] == 0
    platform_audit = client.get(query, headers=bearer_headers(tenant_data["super_admin"]))
    assert platform_audit.status_code == 200
    event = platform_audit.json()["items"][0]
    assert event["before_data"] == {"is_active": True}
    assert event["after_data"] == {"is_active": False}
