from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Header, Query, Response, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import TenantContext, get_current_user
from app.core.rbac import require_permission
from app.models.user import User
from app.modules.auth.router import AuthRoute
from app.modules.onboarding.schemas import (
    ApprovalDraftCreate,
    ApprovalDraftUpdate,
    ApprovalHistoryItem,
    ApprovalResponse,
    ApproveRequest,
    ClarificationRequest,
    DocumentDownloadResponse,
    DocumentResponse,
    DocumentType,
    DocumentVerifyRequest,
    OnboardingRegisterRequest,
    OnboardingRegisterResponse,
    PaginatedApprovalQueue,
    PaginatedMyApprovals,
    RejectRequest,
    ResolveSocietyRequest,
    ResolveSocietyResponse,
    ResidentInvitationCreate,
    ResidentInvitationIssued,
    ResidentInvitationPage,
    ResidentInvitationResponse,
    ReviewStartRequest,
    SelectionBuildingOption,
    SelectionUnitOption,
)
from app.modules.onboarding.service import onboarding_service

onboarding_router = APIRouter(prefix="/api/v1/onboarding", tags=["Onboarding"])
approvals_router = APIRouter(prefix="/api/v1/approvals", tags=["Approvals"])

Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
InvitationManager = Annotated[TenantContext, Depends(require_permission("onboarding:invite"))]
ApprovalReader = Annotated[TenantContext, Depends(require_permission("approval:read"))]
IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key")]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


# --- Onboarding Routes ---


@onboarding_router.post("/register", response_model=OnboardingRegisterResponse, status_code=201)
def register_applicant(data: OnboardingRegisterRequest, db: Db):
    return onboarding_service.register_applicant(db, data)


def resolve_society(data: ResolveSocietyRequest, db: Db, user: CurrentUser, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    return onboarding_service.resolve_society(db, user, data)


# Keep validation errors from echoing submitted invitation credentials.
onboarding_router.add_api_route(
    "/resolve-society", resolve_society, methods=["POST"],
    response_model=ResolveSocietyResponse, route_class_override=AuthRoute,
)


@onboarding_router.post(
    "/societies/{society_id}/invitations", response_model=ResidentInvitationIssued, status_code=201,
)
def issue_resident_invitation(data: ResidentInvitationCreate, db: Db, tenant: InvitationManager, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    return onboarding_service.issue_invitation(db, tenant, data)


@onboarding_router.get("/societies/{society_id}/invitations", response_model=ResidentInvitationPage)
def list_resident_invitations(
    db: Db, tenant: InvitationManager, response: Response, limit: Limit = 50, offset: Offset = 0,
):
    response.headers["Cache-Control"] = "private, no-store"
    return onboarding_service.list_invitations(db, tenant, limit, offset)


@onboarding_router.post(
    "/societies/{society_id}/invitations/{invitation_id}/revoke", response_model=ResidentInvitationResponse,
)
def revoke_resident_invitation(invitation_id: UUID, db: Db, tenant: InvitationManager, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    return onboarding_service.revoke_invitation(db, tenant, invitation_id)


@onboarding_router.get("/selections/{selection_id}/buildings", response_model=list[SelectionBuildingOption])
def list_selection_buildings(selection_id: UUID, db: Db, user: CurrentUser):
    return onboarding_service.list_selection_buildings(db, user, selection_id)


@onboarding_router.get(
    "/selections/{selection_id}/buildings/{building_id}/units",
    response_model=list[SelectionUnitOption],
)
def list_selection_units(selection_id: UUID, building_id: UUID, db: Db, user: CurrentUser):
    return onboarding_service.list_selection_units(db, user, selection_id, building_id)


# --- Approval Applicant & Reviewer Routes ---


@approvals_router.post("/", response_model=ApprovalResponse, status_code=201)
def create_draft(
    data: ApprovalDraftCreate,
    db: Db,
    user: CurrentUser,
    idempotency_key: IdempotencyKey = None,
):
    return onboarding_service.create_draft(db, user, data, idempotency_key)


@approvals_router.get("/me", response_model=PaginatedMyApprovals)
def list_my_approvals(
    db: Db,
    user: CurrentUser,
    status: str | None = None,
    limit: Limit = 20,
    offset: Offset = 0,
):
    return onboarding_service.list_my_requests(db, user, status, limit, offset)


@approvals_router.get("/societies/{society_id}", response_model=PaginatedApprovalQueue)
def list_society_queue(
    society_id: UUID,
    db: Db,
    tenant: ApprovalReader,
    status: str | None = None,
    request_type: str | None = None,
    limit: Limit = 20,
    offset: Offset = 0,
):
    return onboarding_service.list_society_queue(db, tenant, status, request_type, limit, offset)


@approvals_router.get("/{request_id}", response_model=ApprovalResponse)
def get_approval(request_id: UUID, db: Db, user: CurrentUser):
    return onboarding_service.get_request_detail(db, user, request_id)


@approvals_router.patch("/{request_id}", response_model=ApprovalResponse)
def update_draft(request_id: UUID, data: ApprovalDraftUpdate, db: Db, user: CurrentUser):
    return onboarding_service.update_draft(db, user, request_id, data)


@approvals_router.post("/{request_id}/submit", response_model=ApprovalResponse)
def submit_approval(
    request_id: UUID,
    db: Db,
    user: CurrentUser,
    idempotency_key: IdempotencyKey = None,
):
    return onboarding_service.submit_request(db, user, request_id, idempotency_key)


@approvals_router.post("/{request_id}/resubmit", response_model=ApprovalResponse)
def resubmit_approval(
    request_id: UUID,
    db: Db,
    user: CurrentUser,
    idempotency_key: IdempotencyKey = None,
):
    return onboarding_service.resubmit_request(db, user, request_id, idempotency_key)


@approvals_router.get("/{request_id}/history", response_model=list[ApprovalHistoryItem])
def get_approval_history(request_id: UUID, db: Db, user: CurrentUser):
    return onboarding_service.get_history(db, user, request_id)


@approvals_router.post("/{request_id}/review", response_model=ApprovalResponse)
def start_review(
    request_id: UUID,
    data: ReviewStartRequest,
    db: Db,
    user: CurrentUser,
    idempotency_key: IdempotencyKey = None,
):
    return onboarding_service.start_review(db, user, request_id, data, idempotency_key)


@approvals_router.post("/{request_id}/clarification", response_model=ApprovalResponse)
def request_clarification(
    request_id: UUID,
    data: ClarificationRequest,
    db: Db,
    user: CurrentUser,
    idempotency_key: IdempotencyKey = None,
):
    return onboarding_service.request_clarification(db, user, request_id, data, idempotency_key)


@approvals_router.post("/{request_id}/reject", response_model=ApprovalResponse)
def reject_approval(
    request_id: UUID,
    data: RejectRequest,
    db: Db,
    user: CurrentUser,
    idempotency_key: IdempotencyKey = None,
):
    return onboarding_service.reject_request(db, user, request_id, data, idempotency_key)


@approvals_router.post("/{request_id}/approve", response_model=ApprovalResponse)
def approve_approval(
    request_id: UUID,
    data: ApproveRequest,
    db: Db,
    user: CurrentUser,
    idempotency_key: IdempotencyKey = None,
):
    return onboarding_service.approve_request(db, user, request_id, data, idempotency_key)


# --- Document Routes ---


@approvals_router.post("/{request_id}/documents", response_model=DocumentResponse, status_code=201)
async def upload_document(
    request_id: UUID,
    db: Db,
    user: CurrentUser,
    document_type: Annotated[DocumentType, Form()],
    file: Annotated[UploadFile, File()],
    replaces_document_id: Annotated[UUID | None, Form()] = None,
):
    return await onboarding_service.upload_document(
        db, user, request_id, document_type, file, replaces_document_id
    )


@approvals_router.get("/{request_id}/documents", response_model=list[DocumentResponse])
def list_documents(request_id: UUID, db: Db, user: CurrentUser):
    return onboarding_service.list_documents(db, user, request_id)


@approvals_router.get("/{request_id}/documents/{document_id}/download", response_model=DocumentDownloadResponse)
def get_document_download(request_id: UUID, document_id: UUID, db: Db, user: CurrentUser):
    return onboarding_service.get_document_download(db, user, request_id, document_id)


@approvals_router.post("/{request_id}/documents/{document_id}/verify", response_model=DocumentResponse)
def verify_document(
    request_id: UUID,
    document_id: UUID,
    data: DocumentVerifyRequest,
    db: Db,
    user: CurrentUser,
):
    return onboarding_service.verify_document(db, user, request_id, document_id, data)


@approvals_router.get("/{request_id}/documents/{document_id}/content")
def download_document_content(
    request_id: UUID,
    document_id: UUID,
    db: Db,
    user: CurrentUser,
    token: str = Query(..., min_length=1),
):
    file_path, media_type, file_name = onboarding_service.resolve_document_content(
        db, user, request_id, document_id, token
    )
    return FileResponse(path=file_path, media_type=media_type, filename=file_name)