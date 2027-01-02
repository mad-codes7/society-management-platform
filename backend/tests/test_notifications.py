from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Notification, NotificationOutbox, Person, Society, SocietyMembership, User, UserRole,
)
from app.modules.notifications.schemas import NotificationCreate
from app.modules.notifications.service import notification_service as service
from scripts.seed_rbac import seed_permissions, seed_role_permissions, seed_roles
from test_auth_tenancy import bearer_headers


def setup_members(db):
    roles = seed_roles(db)
    seed_role_permissions(db, roles, seed_permissions(db))
    societies = [Society(name=str(uuid4())) for _ in range(2)]
    users = [
        User(email=f"{uuid4()}@example.com", person=Person(full_name="Synthetic member"),
             is_super_admin=index == 2)
        for index in range(3)
    ]
    db.add_all(societies + users)
    db.flush()
    for user, society in [(users[0], societies[0]), (users[0], societies[1]), (users[1], societies[0])]:
        membership = SocietyMembership(user_id=user.user_id, society_id=society.society_id)
        db.add(membership)
        db.flush()
        db.add(UserRole(membership_id=membership.membership_id, role_id=roles["Tenant"].role_id))
    db.flush()
    return societies, users


def notice(society, user, key="test:1"):
    return NotificationCreate(
        society_id=society.society_id, recipient_id=user.user_id, event_key=key,
        notification_type="test.update", title="Update", message="Open the app for details.",
    )


def test_recipient_and_society_scope(migrated_client, migrated_db_session):
    db, client = migrated_db_session, migrated_client
    (a, b), (member, other, platform) = setup_members(db)
    headers = bearer_headers(member)
    other_headers = bearer_headers(other)
    platform_headers = bearer_headers(platform)
    own = service.enqueue(db, notice(a, member))
    foreign = service.enqueue(db, notice(b, member))
    another = service.enqueue(db, notice(a, other))
    db.commit()
    path = f"/api/v1/societies/{a.society_id}/notifications"
    assert client.get(path).status_code == 401
    assert client.get(path, headers=platform_headers).status_code == 403
    assert client.get(path, headers=headers).json()["total"] == 0
    assert client.get(f"/api/v1/societies/{b.society_id}/notifications", headers=other_headers).status_code == 403
    assert service.process_batch(db) == 3
    db.commit()
    response = client.get(path, headers=headers)
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["total"] == 1
    assert [row["notification_id"] for row in response.json()["items"]] == [str(own)]
    assert client.get(path + "/unread-count", headers=headers).json() == {"unread_count": 1}
    for inaccessible in (foreign, another, uuid4()):
        assert client.post(f"{path}/{inaccessible}/read", headers=headers).status_code == 404
    read = client.post(f"{path}/{own}/read", headers=headers).json()
    assert read["is_read"] and read["read_at"]
    assert client.post(f"{path}/{own}/read", headers=headers).json() == read
    assert client.get(path + "?unread_only=true", headers=headers).json()["total"] == 0
    assert client.get(path + "/unread-count", headers=other_headers).json()["unread_count"] == 1
    db.execute(text("UPDATE user_roles SET status = 'INACTIVE'"))
    assert client.get(path, headers=headers).status_code == 403


def test_idempotency_and_producer_rollback(migrated_db_session):
    db = migrated_db_session
    (a, b), (member, other, _) = setup_members(db)
    db.commit()
    original = a.name
    a.name = "Uncommitted change"
    data = notice(a, member)
    first = service.enqueue(db, data)
    assert service.enqueue(db, data) == first
    with pytest.raises(ValueError, match="different content"):
        service.enqueue(db, data.model_copy(update={"message": "Changed"}))
    assert db.scalar(select(func.count()).select_from(NotificationOutbox)) == 1
    db.rollback()
    assert a.name == original
    assert db.get(Notification, first) is None
    assert db.get(NotificationOutbox, first) is None
    with pytest.raises(IntegrityError, match="fk_notifications_recipient"), db.begin_nested():
        service.enqueue(db, notice(b, other))


def test_retry_and_publication_rollback(migrated_db_session, monkeypatch):
    db = migrated_db_session
    societies, users = setup_members(db)
    notification_id = service.enqueue(db, notice(societies[0], users[0]))
    db.commit()
    original_publish = service.repository.publish

    def fail_after_write(session, item_id):
        original_publish(session, item_id)
        session.execute(text("SELECT 1/0"))

    with monkeypatch.context() as patch:
        patch.setattr(service.repository, "publish", fail_after_write)
        assert service.process_batch(db) == 1
        db.commit()
    job = db.get(NotificationOutbox, notification_id)
    assert job.status == "RETRY" and job.attempts == 1
    assert db.get(Notification, notification_id).published_at is None
    assert service.process_batch(db) == 0
    job.available_at = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()
    assert service.process_batch(db) == 1
    db.rollback()
    assert job.status == "RETRY"
    assert db.get(Notification, notification_id).published_at is None
    assert service.process_batch(db) == 1
    db.commit()
    assert job.status == "DELIVERED" and job.attempts == 2
    assert job.delivered_at == db.get(Notification, notification_id).published_at
    assert service.process_batch(db) == 0


def test_workers_skip_locked_rows(migrated_engine):
    # Independent connections must see committed jobs. Use only the disposable migrated schema.
    with Session(migrated_engine) as producer, producer.begin():
        a = Society(name=str(uuid4()))
        user = User(email=f"{uuid4()}@example.com", person=Person(full_name="Synthetic worker"))
        producer.add_all([a, user])
        producer.flush()
        producer.add(SocietyMembership(user_id=user.user_id, society_id=a.society_id))
        ids = [service.enqueue(producer, notice(a, user, str(i))) for i in range(2)]
    try:
        with Session(migrated_engine) as first, Session(migrated_engine) as second:
            assert service.process_batch(first, 1) == 1
            assert service.process_batch(second, 2) == 1
            second.commit()
            first.commit()
            assert all(first.get(NotificationOutbox, key).attempts == 1 for key in ids)
    finally:
        with migrated_engine.begin() as connection:
            for model in (NotificationOutbox, Notification):
                connection.execute(model.__table__.delete().where(model.notification_id.in_(ids)))
