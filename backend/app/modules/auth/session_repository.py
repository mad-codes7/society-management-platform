from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.auth_session import AuthSession, LoginRateWindow, RefreshCredential
from app.models.user import User


class SessionRepository:
    def active_user(self, db: Session, user_id: UUID, session_id: UUID) -> User | None:
        return db.scalar(
            select(User)
            .join(AuthSession, AuthSession.user_id == User.user_id)
            .where(
                User.user_id == user_id,
                User.is_active.is_(True),
                AuthSession.session_id == session_id,
                AuthSession.revoked_at.is_(None),
                AuthSession.expires_at > func.statement_timestamp(),
            )
        )

    def lock_by_credential(
        self, db: Session, token_hash: str
    ) -> tuple[AuthSession, RefreshCredential] | None:
        # Account updates lock the user before revoking families. Match that
        # order so a refresh can record its audit event without a lock cycle.
        session_id = db.scalar(
            select(AuthSession.session_id).select_from(User)
            .join(AuthSession, AuthSession.user_id == User.user_id)
            .join(RefreshCredential, RefreshCredential.session_id == AuthSession.session_id)
            .where(RefreshCredential.token_hash == token_hash)
            .with_for_update(read=True, key_share=True, of=User)
        )
        if session_id is None:
            return None

        auth_session = db.scalar(
            select(AuthSession)
            .where(AuthSession.session_id == session_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if auth_session is None:
            return None
        # Read consumption in a new statement after the family lock is acquired.
        credential = db.get(RefreshCredential, token_hash, populate_existing=True)
        if credential is None:
            return None
        return auth_session, credential

    def revoke_for_user(self, db: Session, user_id: UUID, now: datetime) -> None:
        db.execute(
            update(AuthSession)
            .where(
                AuthSession.user_id == user_id,
                AuthSession.revoked_at.is_(None),
                AuthSession.expires_at > now,
            )
            .values(revoked_at=now)
        )

    def reserve_login_attempt(
        self, db: Session, source_key: str, window_start: datetime, limit: int
    ) -> int | None:
        statement = (
            insert(LoginRateWindow)
            .values(window_start=window_start, source_key=source_key, attempts=1)
            .on_conflict_do_update(
                index_elements=[LoginRateWindow.window_start, LoginRateWindow.source_key],
                set_={"attempts": LoginRateWindow.attempts + 1},
                where=LoginRateWindow.attempts < limit,
            )
            .returning(LoginRateWindow.attempts)
        )
        return db.scalar(statement)
