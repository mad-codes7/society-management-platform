from datetime import datetime, timedelta, timezone
import hmac
from math import ceil
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import create_access_token, create_refresh_token, hash_refresh_token, verify_password
from app.models.auth_session import AuthSession, RefreshCredential
from app.models.user import User
from app.modules.audit.service import audit_service
from app.modules.auth.repository import AuthRepository
from app.modules.auth.schemas import LoginRequest, TokenResponse
from app.modules.auth.session_repository import SessionRepository


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"},
    )


class SessionService:
    def __init__(self) -> None:
        self.sessions = SessionRepository()
        self.accounts = AuthRepository()

    def _reserve_attempt(self, db: Session, source: str) -> None:
        now = datetime.now(timezone.utc)
        window = settings.auth_login_window_seconds
        start = int(now.timestamp()) // window * window
        # A separate context prevents reuse of the JWT signing key as a raw identifier.
        source_key = hmac.digest(
            settings.jwt_secret_key.get_secret_value().encode(),
            f"auth-login-source:{source}".encode(),
            "sha256",
        ).hex()
        attempts = self.sessions.reserve_login_attempt(
            db, source_key, datetime.fromtimestamp(start, timezone.utc),
            settings.auth_login_max_attempts,
        )
        if attempts == settings.auth_login_max_attempts:
            self._audit(db, "login_rate_threshold_reached")
        # Commit the reservation before the expensive password check and release the row lock.
        db.commit()
        if attempts is None:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many login attempts.",
                headers={"Retry-After": str(max(1, ceil(start + window - now.timestamp())))},
            )

    def login(self, db: Session, data: LoginRequest, source: str) -> TokenResponse:
        self._reserve_attempt(db, source)
        email = str(data.email)
        user = self.accounts.get_user_by_email(db, email)
        expected_hash = user.password_hash if user is not None else None
        if not verify_password(data.password.get_secret_value(), expected_hash) or user is None:
            self._audit(db, "login_failed")
            db.commit()
            raise _unauthorized("Invalid email or password.")

        # Lock the user after password verification to serialize creation against deactivation.
        user = self.accounts.lock_user(db, user.user_id)
        if user is None or user.password_hash != expected_hash or user.email.lower() != email.lower():
            self._audit(db, "login_failed")
            db.commit()
            raise _unauthorized("Invalid email or password.")
        if not user.is_active:
            self._audit(db, "login_account_inactive", user.user_id)
            db.commit()
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account is inactive.")

        now = datetime.now(timezone.utc)
        family = AuthSession(
            user_id=user.user_id, created_at=now,
            expires_at=now + timedelta(days=settings.auth_refresh_session_days),
        )
        db.add(family)
        self.accounts.update_last_login_at(db, user)
        response = self._issue(db, family, now)
        self._audit(db, "login_succeeded", user.user_id)
        db.commit()
        return response

    def refresh(self, db: Session, token: str) -> TokenResponse:
        locked = self.sessions.lock_by_credential(db, hash_refresh_token(token))
        if locked is None:
            raise _unauthorized("Invalid refresh credential.")
        family, credential = locked
        now = datetime.now(timezone.utc)
        if family.revoked_at is not None or (family.expires_at - now).total_seconds() < 1:
            raise _unauthorized("Invalid refresh credential.")

        if credential.consumed_at is not None:
            family.revoked_at = now
            self._audit(db, "refresh_reuse_revoked", family.user_id)
            db.commit()
            raise _unauthorized("Invalid refresh credential.")

        user = db.get(User, family.user_id)
        if user is None or not user.is_active:
            family.revoked_at = now
            self._audit(db, "refresh_inactive_account_revoked", family.user_id)
            db.commit()
            raise _unauthorized("Invalid refresh credential.")

        credential.consumed_at = now
        db.flush()
        response = self._issue(db, family, now)
        self._audit(db, "refresh_succeeded", family.user_id)
        db.commit()
        return response

    def logout(self, db: Session, token: str) -> None:
        locked = self.sessions.lock_by_credential(db, hash_refresh_token(token))
        if locked is None:
            return
        family, _ = locked
        now = datetime.now(timezone.utc)
        if family.revoked_at is None and family.expires_at > now:
            family.revoked_at = now
            self._audit(db, "logout_revoked", family.user_id)
            db.commit()

    @staticmethod
    def _issue(db: Session, family: AuthSession, now: datetime) -> TokenResponse:
        token = create_refresh_token()
        db.add(RefreshCredential(session_id=family.session_id, token_hash=hash_refresh_token(token)))
        expires_in = min(
            settings.jwt_access_token_expire_minutes * 60,
            int((family.expires_at - now).total_seconds()),
        )
        return TokenResponse(
            access_token=create_access_token(family.user_id, family.session_id, expires_in),
            expires_in=expires_in,
            refresh_token=token,
            refresh_expires_at=family.expires_at.astimezone(timezone.utc),
        )

    @staticmethod
    def _audit(db: Session, action: str, user_id: UUID | None = None) -> None:
        audit_service.record(db, action=action, entity_type="user", entity_id=user_id, actor_user_id=user_id)
