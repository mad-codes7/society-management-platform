from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session
from uuid import UUID

from app.core.database import get_db
from app.core.dependencies import get_current_user, require_super_admin
from app.models.user import User
from app.modules.auth.schemas import (
    CurrentUserResponse,
    LoginRequest,
    RefreshTokenRequest,
    SocietyAdminDirectoryPage,
    SocietyAdminCreateRequest,
    SocietyAdminCreateResponse,
    SocietyAdminResponse,
    SocietyAdminUpdateRequest,
    SocietyMembershipCreateRequest,
    SocietyMembershipCreateResponse,
    SocietyMembershipUpdateRequest,
    TokenResponse,
)
from app.modules.auth.service import AuthService
from app.modules.auth.session_service import SessionService


class AuthRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError:
                # The default 422 error can contain the original submitted value.
                return JSONResponse(
                    status_code=422,
                    content={"detail": [{
                        "loc": ["body"],
                        "msg": "Invalid authentication request.",
                        "type": "value_error",
                    }]},
                    headers={"Cache-Control": "no-store"},
                )

        return handle

router = APIRouter(
    prefix="/api/v1/auth",
    tags=["Authentication"],
    route_class=AuthRoute,
)

service = AuthService()
sessions = SessionService()


@router.get(
    "/societies/{society_id}/administrators",
    response_model=SocietyAdminDirectoryPage,
    dependencies=[Depends(require_super_admin)],
)
def list_society_admins(
    society_id: UUID,
    response: Response,
    db: Session = Depends(get_db),
    search: str | None = Query(default=None, min_length=1, max_length=100),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    response.headers["Cache-Control"] = "private, no-store"
    return service.list_society_admins(db, society_id, search, limit, offset)


@router.post(
    "/society-admins",
    response_model=SocietyAdminCreateResponse,
    status_code=201,
)
def create_society_admin(
    data: SocietyAdminCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_super_admin),
) -> SocietyAdminCreateResponse:
    return service.create_society_admin(db, data, current_user.user_id)


@router.post(
    "/users/{user_id}/memberships",
    response_model=SocietyMembershipCreateResponse,
    status_code=201,
    dependencies=[Depends(require_super_admin)],
)
def create_user_membership(
    user_id: UUID,
    data: SocietyMembershipCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_super_admin),
) -> SocietyMembershipCreateResponse:
    return service.create_society_membership(db, user_id, data, current_user.user_id)


@router.patch("/users/{user_id}", response_model=SocietyAdminResponse)
def update_society_admin(
    user_id: UUID,
    data: SocietyAdminUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_super_admin),
) -> SocietyAdminResponse:
    return service.update_society_admin(db, user_id, data, current_user.user_id)


@router.patch("/memberships/{membership_id}", response_model=SocietyMembershipCreateResponse)
def update_society_membership(
    membership_id: UUID,
    data: SocietyMembershipUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_super_admin),
) -> SocietyMembershipCreateResponse:
    return service.update_membership(db, membership_id, data, current_user.user_id)


@router.post(
    "/login",
    response_model=TokenResponse,
    responses={
        401: {"description": "Invalid email or password"},
        403: {"description": "Inactive account"},
        429: {"description": "Login attempt limit exceeded"},
    },
)
def login(
    data: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> TokenResponse:
    response.headers["Cache-Control"] = "no-store"
    return sessions.login(db, data, request.client.host if request.client else "unknown")


@router.post(
    "/refresh", response_model=TokenResponse,
    responses={401: {"description": "Invalid refresh credential"}},
)
def refresh(
    data: RefreshTokenRequest, response: Response, db: Session = Depends(get_db)
) -> TokenResponse:
    response.headers["Cache-Control"] = "no-store"
    return sessions.refresh(db, data.refresh_token.get_secret_value())


@router.post("/logout", status_code=204, response_class=Response)
def logout(data: RefreshTokenRequest, db: Session = Depends(get_db)) -> Response:
    sessions.logout(db, data.refresh_token.get_secret_value())
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.get("/me", response_model=CurrentUserResponse)
def get_me(
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CurrentUserResponse:
    response.headers["Cache-Control"] = "no-store"
    return service.get_current_user(db, current_user)
