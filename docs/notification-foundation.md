# Society notification inbox

## Setup and migration ordering

From `backend/`, run `python -m alembic upgrade head` and `python -m scripts.seed_rbac`. Run `python -m scripts.process_notification_outbox` periodically as a separate job with the backend environment. Each invocation processes up to 50 due in-app items. Schedule frequent runs for timely updates.

OM-10 starts at integration commit `f0af1ae`. Revision `92c4e785b106` follows `0ce6915ab2df`. PR #20 also starts from that revision. Before merging both, Om and Madhur must reconcile the Alembic heads and update the four pinned head assertions in migration, lease and ownership tests. Use a merge revision if both revisions have been applied. Base subsequent onboarding revisions on the resulting single head. PR #23's exact seeded permission expectations must include `notification:read` when combining these branches.

## API for Flutter Resident, Flutter Guard and Next.js

Use the signed-in user's bearer session. The path selects the society. The server derives the recipient from the session and checks the active society, current membership and effective `notification:read` permission. All seeded roles receive this self-service permission. Platform privileges alone grant no inbox access. The server returns only published items, newest creation first. Unread counts and totals use the same recipient and society filters.

| Method and path under `/api/v1/societies/{society_id}/notifications` | Response |
| --- | --- |
| `GET` on the base path | `200` page. Optional `unread_only=true`, `limit` 1–100 (default 20), `offset` ≥ 0 (default 0) |
| `GET /unread-count` | `200` with `{"unread_count":1}` |
| `POST /{notification_id}/read` | No body. `200` with one item. Repeating keeps the first read timestamp |

Example response for an unread inbox page

```json
{
  "items": [{
    "notification_id": "20000000-0000-4000-8000-000000000001",
    "society_id": "20000000-0000-4000-8000-000000000002",
    "notification_type": "example.updated",
    "title": "Update available",
    "message": "Open the app for details.",
    "resource_type": null,
    "resource_id": null,
    "created_at": "2027-01-02T09:00:00Z",
    "read_at": null,
    "is_read": false
  }],
  "total": 1,
  "limit": 20,
  "offset": 0
}
```

A 401 requires session renewal. A 403 indicates missing society or permission scope. A 404 on acknowledgement covers inaccessible, unpublished and missing IDs. Invalid parameters return 422. Render content as plain text. Treat resource references as navigation hints and authorize the destination independently.

- **Flutter Resident** can request `GET /api/v1/societies/{society_id}/notifications?unread_only=true` on resume. Acknowledge an item when opened and refresh the badge.
- **Flutter Guard** can fetch `GET /api/v1/societies/{society_id}/notifications/unread-count` for the selected society. Clear cached results on user or society changes. A notification never authorizes gate admission.
- **Next.js** can proxy `POST /api/v1/societies/{society_id}/notifications/{notification_id}/read` using the caller's server-side token and the portal's CSRF protections. Disable shared caching. The portal has no need for direct database access.

## Producer and worker contract

Madhur can enqueue a message in the same SQLAlchemy session as a domain change. Choose a stable event key for the committed transition, including its version. Derive the recipient and resource from authorized domain records. Keep credentials, QR evidence, KYC details and sensitive personal data out of the payload.

```python
from app.modules.notifications.schemas import NotificationCreate
from app.modules.notifications.service import notification_service

notification_id = notification_service.enqueue(db, NotificationCreate(
    society_id=society_id,
    recipient_id=user_id,
    event_key=f"example.updated:{record_id}:{version}",
    notification_type="example.updated",
    title="Update available",
    message="Open the app for details.",
    resource_type="example",
    resource_id=record_id,
))
```

The producer owns commit and rollback. A membership row must exist for the user and society. For onboarding, enqueue after establishing membership in the same transaction. Pre-membership applicant messaging needs a separate scoped contract. Both resource fields are optional together. Identical retries return the original ID. Reusing the same society, recipient and event key with different content raises `ValueError`.

PostgreSQL locks due outbox rows with `FOR UPDATE SKIP LOCKED`. Each publication uses a savepoint. The worker commits inbox visibility and `DELIVERED` together. A crash before commit leaves the batch available for retry. Recoverable row failures use `RETRY` with 30, 60, 120 and 240 second delays, then `FAILED` on attempt five. Inspect failed rows and their error codes before an operator-approved retry. Connection loss, deadlock or serialization failure requires a fresh job transaction.

Delivery means the item is available in the in-app inbox. Reading is a separate recipient action. FCM, email, SMS and WhatsApp remain pending provider configuration and approval.
