from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import select

from app.core.config import settings
from app.core.gate_signing import GateSigner, PassClaims, SigningUnavailable, gate_signer
from app.models import AuditLog, GuardAssignment
from test_guard_gate_device_authorization import enroll, gate_and_device, scenario


@pytest.fixture
def keys(tmp_path, monkeypatch):
    private = tmp_path / "private"
    public = tmp_path / "public"
    private.mkdir()
    public.mkdir()
    for kid in ("qr-old", "qr-new", "snapshot-one"):
        key = ec.generate_private_key(ec.SECP256R1())
        (private / f"{kid}.pem").write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
        ))
        (public / f"{kid}.pem").write_bytes(key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo,
        ))
    monkeypatch.setattr(settings, "gate_private_key_dir", private)
    monkeypatch.setattr(settings, "gate_public_key_dir", public)
    monkeypatch.setattr(settings, "gate_qr_kid", "qr-old")
    monkeypatch.setattr(settings, "gate_snapshot_kid", "snapshot-one")
    gate_signer.cache_clear()
    yield gate_signer()
    gate_signer.cache_clear()


def test_pass_profile_and_key_rotation(keys, monkeypatch):
    now = int(datetime.now(UTC).timestamp())
    claims = PassClaims(
        jti=uuid4(), visit_id=uuid4(), pass_id=uuid4(), pass_version=1,
        society_id=uuid4(), gate_id=uuid4(), iat=now, nbf=now, exp=now + 300,
    )
    token = keys.sign(claims)
    assert keys.verify_pass(token) == claims
    with pytest.raises(jwt.InvalidTokenError):
        keys.verify_snapshot(token)
    kid, private = keys.private["qr"]
    for changes in (
        {"iss": "other"}, {"aud": "guard-offline"}, {"exp": now - 1},
        {"nbf": now + 60}, {"iat": now + 60}, {"exp": str(now + 100)},
    ):
        invalid = jwt.encode(
            {**claims.model_dump(mode="json"), **changes}, private,
            algorithm="ES256", headers={"kid": kid, "typ": "smp-qr+jwt"},
        )
        with pytest.raises(jwt.InvalidTokenError):
            keys.verify_pass(invalid)
    bad_type = jwt.encode(claims.model_dump(mode="json"), private, algorithm="ES256",
                          headers={"kid": kid, "typ": "smp-snapshot+jwt"})
    wrong_alg = jwt.encode(claims.model_dump(mode="json"), "x" * 40, algorithm="HS256",
                           headers={"kid": kid, "typ": "smp-qr+jwt"})
    for invalid in (bad_type, wrong_alg, token.rsplit(".", 1)[0] + ".AAAA"):
        with pytest.raises(jwt.InvalidTokenError):
            keys.verify_pass(invalid)
    monkeypatch.setattr(settings, "gate_qr_kid", "qr-new")
    rotated = GateSigner()
    assert rotated.verify_pass(token) == claims
    assert jwt.get_unverified_header(rotated.sign(claims))["kid"] == "qr-new"
    (settings.gate_public_key_dir / "qr-old.pem").unlink()
    with pytest.raises(jwt.InvalidTokenError):
        GateSigner().verify_pass(token)
    monkeypatch.setattr(settings, "gate_qr_kid", "snapshot-one")
    with pytest.raises(SigningUnavailable):
        GateSigner()


def test_authorized_snapshot_and_minimal_audits(keys, migrated_client, migrated_db_session, scenario, monkeypatch):
    client, db = migrated_client, migrated_db_session
    path, _, pairing, admin, guard = gate_and_device(client, scenario)
    device = enroll(client, path, guard, pairing)
    headers = {**guard, "X-Guard-Device-Key": device["device_key"]}
    endpoint = path + "/offline-snapshot"
    assert client.post(endpoint).status_code == 401
    assert client.post(endpoint, headers=admin).status_code == 403
    assert client.post(endpoint, headers=guard).status_code == 403
    jwks = client.get("/api/v1/gate-signing/keys", headers=guard).json()["keys"]
    assert len(jwks) == 3
    assert all("d" not in key and key["alg"] == "ES256" for key in jwks)
    assignment = db.scalar(select(GuardAssignment))
    assignment.ends_at = datetime.now(UTC) + timedelta(minutes=2)
    db.commit()
    monkeypatch.setattr(settings, "offline_upload_hours", 6)
    response = client.post(endpoint, headers=headers)
    assert response.status_code == 200, response.text
    result = response.json()
    claims = keys.verify_snapshot(result["snapshot"])
    assert claims.assignment_id == assignment.assignment_id
    assert claims.gate_id == assignment.gate_id
    assert claims.society_id == assignment.society_id
    assert claims.user_id == scenario[2]["guard"][0].user_id
    assert str(claims.device_id) == device["device_id"]
    assert str(claims.jti) == result["snapshot_id"]
    assert claims.iat == claims.nbf == result["server_time"]
    assert claims.exp == result["expires_at"] == int(assignment.ends_at.timestamp())
    assert claims.offline_admission_enabled is result["offline_admission_enabled"] is False
    assert claims.upload_cutoff_seconds == 21600
    with pytest.raises(jwt.InvalidTokenError):
        keys.verify_pass(result["snapshot"])
    monkeypatch.setattr(settings, "gate_snapshot_kid", None)
    gate_signer.cache_clear()
    assert client.post(endpoint, headers=headers).status_code == 503
    audits = db.scalars(select(AuditLog).where(AuditLog.action.like("offline_snapshot.%"))).all()
    assert sorted(row.action for row in audits) == [
        "offline_snapshot.denied", "offline_snapshot.denied", "offline_snapshot.issued",
    ]
    for row in audits:
        assert row.actor_user_id == claims.user_id and row.society_id == claims.society_id
        assert result["snapshot"] not in str(row.after_data)
        assert device["device_key"] not in str(row.after_data)
