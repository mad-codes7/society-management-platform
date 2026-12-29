# Security Guard App (`apps/security_mobile`)

Independent Flutter mobile client for society security guards (`CK-01` & `CK-02`), aligned with:
- [docs/authentication.md](../../docs/authentication.md)
- [docs/rbac.md](../../docs/rbac.md)
- [docs/frontend-integration.md](../../docs/frontend-integration.md)
- PR #19 (`docs/visitor-offline-sync-design.md`)
- PR #20 (`docs/guard-gate-device-authorization.md`)

## Preview Mode (No Backend Required)

From `apps/security_mobile`:

```sh
flutter pub get
flutter run
```

Tap **Explore guard preview** to test society switching, gate selection, expected-visitors preview, offline policy checks, and local SQLite queueing using synthetic events. Provisional visitor panels are explicitly labeled as preview mocks pending Phase 2 visitor APIs.

## Live Guard Sign-In & Gate Device Enrollment

Start the backend and seed the synthetic two-society database (`backend/scripts/seed_demo.py`).

For an Android emulator:

```sh
flutter run --dart-define=API_ORIGIN=http://10.0.2.2:8000/api/v1
```

For a USB Android device (`adb reverse tcp:8000 tcp:8000`) or iOS simulator:

```sh
flutter run --dart-define=API_ORIGIN=http://127.0.0.1:8000/api/v1
```

Use HTTPS for any non-local deployment:

```sh
flutter run --dart-define=API_ORIGIN=https://api.example.org
```

Implemented guard & device integration (PR #20):
1. Sign in (`POST /api/v1/auth/login` + `GET /api/v1/auth/me`) and pick an active society.
2. Fetch assigned active gates (`GET /api/v1/societies/{society_id}/guard-assignments/me`).
3. Pair the device using the admin pairing key (`POST /api/v1/societies/{society_id}/gates/{gate_id}/devices/enroll` with `X-Guard-Device-Key`). The active device key is kept only in `FlutterSecureStorage` — never in SQLite or logs.
4. Authorize gate duty (`POST /api/v1/societies/{society_id}/gates/{gate_id}/authorize`), respecting the server's `offline_admission_enabled` flag (`false` until offline visitor snapshots ship).

Synthetic guard test accounts (seeded locally):
- `demo.amber.guard@example.com` (Amber Lantern Residency)
- `demo.indigo.guard@example.com` (Indigo Kite Towers)
- `demo.dual@example.com` (Society Admin in Amber Lantern, Security Guard in Indigo Kite)

## Offline Queue Contract (PR #19 & PR #21 Review)

- Offline admission is **disabled by default** (`OfflineQueuePolicy` and `OfflineQueueDb.enqueueGateEvent` default to `offlineAdmissionEnabled: false`).
- Preview events are isolated in `security_preview_queue.db` with `event_source = 'PREVIEW'`; operational events use `security_offline_queue.db` with `event_source = 'OPERATIONAL'`. `buildSyncBatch` exports **only** `OPERATIONAL` rows and strictly filters by `(guard_user_id, device_id, society_id, gate_id)`.
- Pending QR evidence is encrypted at rest with **AES-256-GCM** (`QrEvidenceCipher` + `cryptography`, key stored solely in `FlutterSecureStorage`, AAD-bound to event and scope metadata). `qr_proof_encrypted` is decrypted only in memory inside `buildSyncBatch` and purged on `SYNCED`.
- Generic `403` responses on `/authorize` **preserve** the enrolled device credential in secure storage (only explicit reset or re-enrollment clears it).
- Main Android manifest declares `android.permission.INTERNET` for release and profile builds.
- `/auth/me` parses `society_name`, `roles`, and `permissions` (including `visitor:gate:operate`) when provided by the backend.
- Signing out clears access/refresh session tokens while keeping queued offline events under the original `guard_user_id`, `device_id`, `society_id`, and `gate_id`.

## Verification

Run static analysis and the unit/widget/SQLite test suite before pushing:

```sh
flutter analyze
flutter test
```
