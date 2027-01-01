"""Purpose-specific signatures for opaque visitor passes and gate policy snapshots."""

import re
from datetime import UTC, datetime
from functools import lru_cache
from typing import Literal
from uuid import UUID

import jwt
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from jwt.algorithms import ECAlgorithm
from pydantic import BaseModel, ConfigDict, PositiveInt, ValidationError, model_validator

from app.core.config import settings


ISSUER = "society-management-platform/gates"
ALGORITHM = "ES256"
KEY_ID = re.compile(r"(qr|snapshot)-[A-Za-z0-9_-]{1,60}")


class SigningUnavailable(Exception):
    """Keys are missing or the deployed signing configuration is invalid."""


class GateClaims(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    iss: Literal["society-management-platform/gates"] = ISSUER
    jti: UUID
    society_id: UUID
    gate_id: UUID
    iat: PositiveInt
    nbf: PositiveInt
    exp: PositiveInt

    @model_validator(mode="after")
    def validate_interval(self):
        if not self.iat <= self.nbf < self.exp:
            raise ValueError("Invalid token interval.")
        return self


class PassClaims(GateClaims):
    aud: Literal["visitor-qr"] = "visitor-qr"
    visit_id: UUID
    pass_id: UUID
    pass_version: PositiveInt


class SnapshotClaims(GateClaims):
    aud: Literal["guard-offline"] = "guard-offline"
    user_id: UUID
    device_id: UUID
    assignment_id: UUID
    policy_version: PositiveInt
    upload_cutoff_seconds: PositiveInt
    offline_admission_enabled: Literal[False] = False


class GateSigner:
    def __init__(self):
        self.public = {}
        self.private = {}
        directory = settings.gate_public_key_dir
        if not directory or not directory.is_absolute():
            raise SigningUnavailable()
        try:
            for path in directory.glob("*.pem"):
                if not KEY_ID.fullmatch(path.stem):
                    raise SigningUnavailable()
                key = serialization.load_pem_public_key(path.read_bytes())
                if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
                    raise SigningUnavailable()
                if key in self.public.values():
                    raise SigningUnavailable()
                self.public[path.stem] = key
            if not self.public:
                raise SigningUnavailable()
            for purpose, kid in (("qr", settings.gate_qr_kid), ("snapshot", settings.gate_snapshot_kid)):
                if kid is None:
                    continue
                private_dir = settings.gate_private_key_dir
                if (kid not in self.public or not kid.startswith(purpose + "-")
                        or not private_dir or not private_dir.is_absolute()):
                    raise SigningUnavailable()
                private = serialization.load_pem_private_key(
                    (private_dir / f"{kid}.pem").read_bytes(), password=None,
                )
                if not isinstance(private, ec.EllipticCurvePrivateKey) or private.public_key() != self.public[kid]:
                    raise SigningUnavailable()
                self.private[purpose] = (kid, private)
        except (OSError, ValueError, TypeError, UnsupportedAlgorithm):
            raise SigningUnavailable() from None

    def jwks(self) -> dict:
        keys = []
        for kid, key in sorted(self.public.items()):
            public = ECAlgorithm.to_jwk(key, as_dict=True)
            keys.append({**public, "kid": kid, "alg": ALGORITHM, "use": "sig"})
        return {"keys": keys}

    def sign(self, claims: PassClaims | SnapshotClaims) -> str:
        purpose = "qr" if isinstance(claims, PassClaims) else "snapshot"
        if purpose not in self.private:
            raise SigningUnavailable()
        kid, key = self.private[purpose]
        now = int(datetime.now(UTC).timestamp())
        if claims.exp <= now or claims.iat > now:
            raise ValueError("Invalid signing time.")
        return jwt.encode(
            claims.model_dump(mode="json"), key, algorithm=ALGORITHM,
            headers={"kid": kid, "typ": f"smp-{purpose}+jwt"},
        )

    def verify_pass(self, token: str) -> PassClaims:
        return self._verify(token, "qr", "visitor-qr", PassClaims)

    def verify_snapshot(self, token: str) -> SnapshotClaims:
        return self._verify(token, "snapshot", "guard-offline", SnapshotClaims)

    def _verify(self, token, purpose, audience, schema):
        try:
            header = jwt.get_unverified_header(token)
            kid = header.get("kid")
            if (
                not isinstance(kid, str) or not kid.startswith(purpose + "-") or kid not in self.public
                or header != {"alg": ALGORITHM, "kid": kid, "typ": f"smp-{purpose}+jwt"}
            ):
                raise jwt.InvalidTokenError()
            payload = jwt.decode(
                token, self.public[kid], algorithms=[ALGORITHM], issuer=ISSUER, audience=audience,
                options={"strict_aud": True, "require": list(schema.model_fields)},
            )
            for field in ("iat", "nbf", "exp", "pass_version", "policy_version", "upload_cutoff_seconds"):
                if field in payload and type(payload[field]) is not int:
                    raise jwt.InvalidTokenError()
            if purpose == "snapshot" and payload["offline_admission_enabled"] is not False:
                raise jwt.InvalidTokenError()
            return schema.model_validate(payload)
        except (jwt.InvalidTokenError, ValidationError, TypeError, ValueError, OverflowError):
            raise jwt.InvalidTokenError("Invalid or expired gate token.") from None


@lru_cache(maxsize=1)
def gate_signer() -> GateSigner:
    return GateSigner()
