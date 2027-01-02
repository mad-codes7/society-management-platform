from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials
from jwt import InvalidTokenError
from pydantic import BaseModel
from sqlalchemy import func, select

from app.core.config import settings
from app.core.dependencies import TenantContext, bearer_scheme
from app.core.gate_signing import SigningUnavailable, SnapshotClaims, gate_signer
from app.core.rbac import effective_grants
from app.core.security import decode_access_token
from app.models import AuthSession, GuardAssignment, GuardDevice, SocietyMembership
from app.modules.audit.service import audit_service
from app.modules.gates.router import CurrentUser, Db, DeviceKey, Guard, require_gate_operator
from app.modules.gates.schemas import GuardAuthorizationResponse
from app.modules.gates.service import GATE_OPERATE


router = APIRouter(prefix="/api/v1", tags=["Gate signing"])


class SnapshotResponse(BaseModel):
    snapshot_id: UUID
    snapshot: str
    server_time: int
    expires_at: int
    policy_version: int
    upload_cutoff_seconds: int
    offline_admission_enabled: Literal[False] = False


@router.get("/gate-signing/keys")
def public_keys(user: CurrentUser, response: Response):
    response.headers["Cache-Control"] = "no-store"
    try:
        return gate_signer().jwks()
    except SigningUnavailable:
        raise HTTPException(503, "Gate verification keys unavailable.") from None


def snapshot_deadline(db: Db, operator: GuardAuthorizationResponse, session_id: UUID, now: int) -> int:
    # The operator dependency already validated the session, membership and device.
    # Cap the lease at every known end time, including the last effective grant.
    assignment = db.get(GuardAssignment, operator.assignment_id)
    membership = db.get(SocietyMembership, assignment.membership_id)
    device = db.get(GuardDevice, operator.device_id)
    session = db.get(AuthSession, session_id)
    tenant = TenantContext(operator.user_id, operator.society_id, membership.membership_id)
    grant_ends = [end for _, end in db.execute(effective_grants(tenant, GATE_OPERATE))]
    if not grant_ends or session.revoked_at or device.revoked_at or assignment.revoked_at:
        raise HTTPException(403, "Gate authorization unavailable.")
    deadlines = [assignment.ends_at, membership.left_at, device.expires_at, session.expires_at]
    if None not in grant_ends:
        deadlines.append(max(grant_ends))
    limit = now + settings.offline_window_minutes * 60
    expiry = min(limit, *(int(end.timestamp()) for end in deadlines if end is not None))
    if expiry <= now:
        raise HTTPException(403, "Gate authorization expired.")
    return expiry


def snapshot_operator(gate_id: UUID, db: Db, guard: Guard, key: DeviceKey = None):
    try:
        return require_gate_operator(gate_id, db, guard, key)
    except HTTPException as error:
        if error.status_code == 403:
            audit_service.record(
                db, action="offline_snapshot.denied", entity_type="gate", entity_id=gate_id,
                actor_user_id=guard.user_id, society_id=guard.society_id,
                after_data={"reason": "gate_or_device_denied"},
            )
            db.commit()
        raise


@router.post("/societies/{society_id}/gates/{gate_id}/offline-snapshot", response_model=SnapshotResponse)
def issue_snapshot(
    db: Db, response: Response,
    operator: Annotated[GuardAuthorizationResponse, Depends(snapshot_operator)],
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer_scheme)],
):
    response.headers["Cache-Control"] = "no-store"
    try:
        session_id = UUID(decode_access_token(credentials.credentials)["sid"])
    except InvalidTokenError:
        raise HTTPException(401, "Invalid session.") from None
    now = int(db.execute(select(func.clock_timestamp())).scalar_one().timestamp())
    snapshot_id = uuid4()
    try:
        expiry = snapshot_deadline(db, operator, session_id, now)
        claims = SnapshotClaims(
            **operator.model_dump(), jti=snapshot_id, iat=now, nbf=now, exp=expiry,
            policy_version=settings.offline_policy_version,
            upload_cutoff_seconds=settings.offline_upload_hours * 3600,
        )
        token = gate_signer().sign(claims)
    except (SigningUnavailable, ValueError, HTTPException) as error:
        audit_service.record(
            db, action="offline_snapshot.denied", entity_type="guard_device",
            entity_id=operator.device_id, society_id=operator.society_id, actor_user_id=operator.user_id,
            after_data={"reason": "authorization" if isinstance(error, HTTPException) else "signing_unavailable"},
        )
        db.commit()
        if isinstance(error, HTTPException):
            raise
        raise HTTPException(503, "Snapshot signing unavailable.") from None

    result = SnapshotResponse(
        snapshot_id=snapshot_id, snapshot=token, server_time=now, expires_at=expiry,
        policy_version=claims.policy_version, upload_cutoff_seconds=claims.upload_cutoff_seconds,
    )
    audit_service.record(
        db, action="offline_snapshot.issued", entity_type="offline_snapshot", entity_id=snapshot_id,
        society_id=operator.society_id, actor_user_id=operator.user_id,
        after_data={
            "gate_id": str(operator.gate_id), "device_id": str(operator.device_id),
            "assignment_id": str(operator.assignment_id), "issued_at": now, "expires_at": expiry,
            "policy_version": claims.policy_version, "offline_admission_enabled": False,
            "kid": settings.gate_snapshot_kid,
        },
    )
    db.commit()
    return result
