from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select

from app.core.security import decode_access_token
from app.models import AuthSession, SocietyMembership, UserRole
from test_auth_tenancy import bearer_headers, seeded_roles, tenant_data


def test_current_membership_grants_are_scoped_and_revocable(client, db_session, tenant_data, seeded_roles):
    user = tenant_data["regular_user"]
    a, b = tenant_data["society_a"], tenant_data["society_b"]
    first = db_session.scalar(select(SocietyMembership).where(SocietyMembership.user_id == user.user_id))
    second = SocietyMembership(user_id=user.user_id, society_id=b.society_id)
    db_session.add(second)
    db_session.flush()
    now = datetime.now(UTC)
    past, future = now - timedelta(days=1), now + timedelta(days=1)

    def assign(member, role, **values):
        grant = UserRole(membership_id=member.membership_id, role_id=seeded_roles[role].role_id, **values)
        db_session.add(grant)
        return grant

    tenant = assign(first, "Tenant")
    assign(first, "Family Member")
    assign(first, "Society Admin", valid_from=future)
    assign(first, "Facility Manager", valid_from=past, valid_to=past + timedelta(hours=1))
    assign(first, "Auditor/Read-only")
    seeded_roles["Auditor/Read-only"].is_active = False
    assign(second, "Society Admin")
    headers = bearer_headers(user)

    def memberships():
        db_session.flush()
        response = client.get("/api/v1/auth/me", headers=headers)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        profile = response.json()
        assert profile["is_super_admin"] is False
        return {item["society_id"]: item for item in profile["memberships"]}

    result = memberships()
    assert set(result) == {str(a.society_id), str(b.society_id)}
    assert result[str(a.society_id)] == {
        "society_id": str(a.society_id), "membership_id": str(first.membership_id),
        "society_name": a.name, "status": "ACTIVE",
        "roles": ["family_member", "tenant"],
        "permissions": [
            "notification:read",
            "property:read",
            "resident:read",
            "society:read",
            "visitor:approve",
            "visitor:invite",
            "visitor:revoke",
        ],
    }
    assert "resident:manage" in result[str(b.society_id)]["permissions"]
    tenant.status = "INACTIVE"
    second.joined_at = future
    result = memberships()
    assert list(result) == [str(a.society_id)]
    assert result[str(a.society_id)]["roles"] == ["family_member"]
    assert "property:read" not in result[str(a.society_id)]["permissions"]
    second.joined_at, second.left_at = past, past + timedelta(hours=1)
    a.status = "INACTIVE"
    assert memberships() == {}
    session_id = UUID(decode_access_token(headers["Authorization"].split()[1])["sid"])
    db_session.get(AuthSession, session_id).revoked_at = now
    db_session.flush()
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_platform_flag_and_empty_grants_are_independent(client, tenant_data):
    platform = client.get("/api/v1/auth/me", headers=bearer_headers(tenant_data["super_admin"])).json()
    assert platform["is_super_admin"] is True
    assert platform["memberships"] == []
    member = client.get("/api/v1/auth/me", headers=bearer_headers(tenant_data["regular_user"])).json()
    assert member["is_super_admin"] is False
    assert member["memberships"][0]["roles"] == []
    assert member["memberships"][0]["permissions"] == []