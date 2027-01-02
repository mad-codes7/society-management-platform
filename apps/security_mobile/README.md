# Security Guard App (`apps/security_mobile`)

Independent Flutter mobile client for society security guards (`CK-01` & `CK-02`), aligned with:
- [docs/authentication.md](../../docs/authentication.md)
- [docs/rbac.md](../../docs/rbac.md)
- [docs/frontend-integration.md](../../docs/frontend-integration.md)
- [Offline synchronization design](../../docs/visitor-offline-sync-design.md)
- [Guard, gate and device APIs](../../docs/guard-gate-device-authorization.md)

## Preview Mode (No Backend Required)

Use Flutter 3.38.5 with Dart 3.10.4 or a compatible newer release. From `apps/security_mobile`:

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
1. Sign in (`POST /api/v1/auth/login` + `GET /api/v1/auth/me`) and select a society where the caller has effective `visitor:gate:operate`.
2. Fetch assigned active gates (`GET /api/v1/societies/{society_id}/guard-assignments/me`).
3. Pair the device using the admin pairing key (`POST /api/v1/societies/{society_id}/gates/{gate_id}/devices/enroll` with `X-Guard-Device-Key`). The active device key is kept only in `FlutterSecureStorage` — never in SQLite or logs.
4. Authorize gate duty (`POST /api/v1/societies/{society_id}/gates/{gate_id}/authorize`), which must return `offline_admission_enabled: false`. Refreshing or switching scope clears the previous gate authorization.
5. **Check online snapshot policy** calls `POST /api/v1/societies/{society_id}/gates/{gate_id}/offline-snapshot` with the enrolled device key. It displays the policy version and discards the signed payload. The check requires server signing keys and does not enable offline entry.

Synthetic guard test accounts (seeded locally):
- `demo.amber.guard@example.com` (Amber Lantern Residency)
- `demo.indigo.guard@example.com` (Indigo Kite Towers)
- `demo.dual@example.com` (Society Admin in Amber Lantern, Security Guard in Indigo Kite)

## Offline Queue Contract (PR #19 & PR #21 Review)

- Offline admission is **disabled**. Live mode shows no mock visitors and cannot enqueue or submit operational entry or exit. The SQLite serializer is scaffolding for the proposed sync contract. No live uploader is connected.
- Preview events are isolated in `security_preview_queue.db` with `event_source = 'PREVIEW'`; operational events use `security_offline_queue.db` with `event_source = 'OPERATIONAL'`. `buildSyncBatch` exports **only** `OPERATIONAL` rows and strictly filters by `(guard_user_id, device_id, society_id, gate_id)`.
- Pending QR evidence is encrypted at rest with **AES-256-GCM** (`QrEvidenceCipher` + `cryptography`, key stored solely in `FlutterSecureStorage`, AAD-bound to event and scope metadata). `qr_proof_encrypted` is decrypted only in memory inside `buildSyncBatch` and purged on `SYNCED`.
- Generic `403` responses on `/authorize` **preserve** the enrolled device credential in secure storage (only explicit reset or re-enrollment clears it).
- Main Android manifest declares `android.permission.INTERNET` for release and profile builds.
- `/auth/me` supplies society names, roles and effective permissions. Only current gate operators can select a live society. The backend checks every assignment and device operation.
- Signing out clears access/refresh session tokens while keeping queued offline events under the original `guard_user_id`, `device_id`, `society_id`, and `gate_id`.

## CK-03 to CK-05 dependencies

- Visitor lists, approved passes and server-side entry and exit depend on MB-03.
- QR verification needs authenticated public keys from `GET /api/v1/gate-signing/keys`,
  pass scope and expiry checks, and snapshot signature and server-time anchor validation.
- Operational queue upload, acknowledgements and reconciliation depend on the visitor
  synchronization API. Offline admission policy, replay handling and cutoff rules
  still require stakeholder approval.

## Verification

Run static analysis and the unit/widget/SQLite test suite before pushing:

```sh
flutter analyze
flutter test
```
