from __future__ import annotations

import hashlib
import secrets
from datetime import datetime
from typing import Any
from uuid import UUID

import jwt

from app.core.config import settings

QR_ISSUER = "society-management-visitor-pass"
QR_AUDIENCE = "society-gate-scanner"
QR_TOKEN_TYPE = "visitor_pass_qr"
LEASE_TOKEN_TYPE = "guard_offline_lease"
QR_ALGORITHM = "HS256"
ACTIVE_QR_KID = "vpass-hmac-v1"


def _qr_signing_secret() -> str:
    # Derive a dedicated domain-separated signing key from JWT secret
    base = settings.jwt_secret_key.get_secret_value().encode("utf-8")
    return hashlib.sha256(b"visitor-qr-signing:" + base).hexdigest()


def generate_invitation_credential() -> tuple[str, str]:
    """Return (raw_credential, sha256_hex_hash)."""
    raw = secrets.token_urlsafe(32)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return raw, digest


def hash_secret(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def issue_signed_pass_qr(
    *,
    pass_id: UUID,
    visit_id: UUID,
    pass_version: int,
    society_id: UUID,
    gate_id: UUID,
    valid_from: datetime,
    valid_until: datetime,
) -> tuple[str, str]:
    """Issue a signed QR token containing only opaque identifiers (no PII)."""
    payload = {
        "iss": QR_ISSUER,
        "aud": QR_AUDIENCE,
        "typ": QR_TOKEN_TYPE,
        "pid": str(pass_id),
        "vid": str(visit_id),
        "pver": pass_version,
        "sid": str(society_id),
        "gid": str(gate_id),
        "nbf": int(valid_from.timestamp()),
        "exp": int(valid_until.timestamp()),
    }
    token = jwt.encode(
        payload,
        _qr_signing_secret(),
        algorithm=QR_ALGORITHM,
        headers={"kid": ACTIVE_QR_KID, "typ": "JWT"},
    )
    return token, ACTIVE_QR_KID


def decode_signed_pass_qr(
    token: str, *, verify_exp: bool = True, verify_nbf: bool = True
) -> dict[str, Any]:
    header = jwt.get_unverified_header(token)
    if header.get("alg") != QR_ALGORITHM or header.get("kid") != ACTIVE_QR_KID:
        raise jwt.InvalidTokenError("Unknown QR signing key or algorithm.")

    payload = jwt.decode(
        token,
        _qr_signing_secret(),
        algorithms=[QR_ALGORITHM],
        audience=QR_AUDIENCE,
        issuer=QR_ISSUER,
        options={
            "require": ["iss", "aud", "typ", "pid", "vid", "pver", "sid", "gid", "nbf", "exp"],
            "verify_exp": verify_exp,
            "verify_nbf": verify_nbf,
        },
    )
    if payload.get("typ") != QR_TOKEN_TYPE:
        raise jwt.InvalidTokenError("Invalid QR token type.")
    return payload


def issue_offline_lease_token(
    *,
    snapshot_id: UUID,
    society_id: UUID,
    gate_id: UUID,
    device_id: UUID,
    guard_user_id: UUID,
    issued_at: datetime,
    expires_at: datetime,
) -> str:
    payload = {
        "iss": QR_ISSUER,
        "aud": QR_AUDIENCE,
        "typ": LEASE_TOKEN_TYPE,
        "snap": str(snapshot_id),
        "sid": str(society_id),
        "gid": str(gate_id),
        "did": str(device_id),
        "sub": str(guard_user_id),
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    return jwt.encode(
        payload,
        _qr_signing_secret(),
        algorithm=QR_ALGORITHM,
        headers={"kid": ACTIVE_QR_KID, "typ": "JWT"},
    )