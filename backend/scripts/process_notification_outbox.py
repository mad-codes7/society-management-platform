"""Publish one bounded batch of in-app notifications. Run periodically."""

from app.core.database import SessionLocal
from app.modules.notifications.service import notification_service


def main():
    with SessionLocal.begin() as db:
        attempted = notification_service.process_batch(db)
    print(f"Processed {attempted} in-app outbox records.")


if __name__ == "__main__":
    main()
