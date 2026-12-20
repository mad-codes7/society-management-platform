from __future__ import annotations

from datetime import datetime, timedelta, timezone
from functools import lru_cache
from hashlib import sha256
import secrets
from typing import Any
from uuid import UUID

import jwt
from jwt.exceptions import InvalidTokenError
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError

from app.core.config import settings


ALGORITHM = "HS256"
MIN_PASSWORD_LENGTH = 12
password_hash = PasswordHash.recommended()


def normalize_email(email: str) -> str:
    return email.strip().lower()


def hash_password(password: str) -> str:
    return password_hash.hash(password)


@lru_cache(maxsize=1)
def _dummy_password_hash() -> str:
    return hash_password(secrets.token_urlsafe(32))


def verify_password(plain_password: str, hashed_password: str | None) -> bool:
    try:
        matches = password_hash.verify(plain_password, hashed_password or _dummy_password_hash())
    except UnknownHashError:
        password_hash.verify(plain_password, _dummy_password_hash())
        return False
    return matches and bool(hashed_password)


def create_access_token(subject: UUID, session_id: UUID, expires_in: int) -> str:
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=expires_in)
    payload = {
        "sub": str(subject),
        "sid": str(session_id),
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "token_type": "access",
        "iat": now,
        "exp": expires_at,
    }
    return jwt.encode(
        payload,
        settings.jwt_secret_key.get_secret_value(),
        algorithm=ALGORITHM,
    )


def decode_access_token(token: str) -> dict[str, Any]:
    payload = jwt.decode(
        token,
        settings.jwt_secret_key.get_secret_value(),
        algorithms=[ALGORITHM],
        issuer=settings.jwt_issuer,
        audience=settings.jwt_audience,
        options={"require": ["sub", "sid", "token_type", "iat", "exp", "iss", "aud"], "strict_aud": True},
    )

    if payload.get("token_type") != "access":
        raise InvalidTokenError("Invalid access-token type")

    for claim in ("sub", "sid"):
        value = payload[claim]
        if not isinstance(value, str):
            raise InvalidTokenError("Invalid access-token identifier")
        try:
            UUID(value)
        except ValueError as error:
            raise InvalidTokenError("Invalid access-token identifier") from error

    return payload


def create_refresh_token() -> str:
    return secrets.token_urlsafe(32)


def hash_refresh_token(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()
