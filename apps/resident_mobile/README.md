# Society Resident • Anushree Kendale

Handbook §5, §8–11. Initial branch `feat/resident-app-foundation` from
`108a866`. Only this client belongs in this change. No database or backend
setup is required for preview or fixture tests.

## Run locally

Use Flutter 3.38.5 / Dart 3.10.4 or a compatible SDK. From apps/resident_mobile run

```sh
flutter pub get
flutter analyze
flutter test -r expanded
flutter build apk --debug
flutter run
```

Default preview disables credentials and shows no live records. For a controlled
test with synthetic accounts only, run
`flutter run --dart-define=API_ORIGIN=https://your-approved-host` with the
reviewed API origin (no path). Missing or malformed origins stay in preview.
Do not embed credentials in build flags. iOS requires macOS, Xcode, Keychain
entitlements and provisioning. Verify secure storage on each device.
Confirm package identifiers and replace template signing before distribution.

## Current scope

AK-01 includes provisional Material tokens, sign-in UI and a typed adapter for
[auth](../../docs/authentication.md) and [the FastAPI schemas](../../backend/app/modules/auth/schemas.py).
Sign-in posts email/password, reads effective memberships via /me and stores
only the refresh credential in platform secure storage per origin. Sign-out
clears local state and requests revocation. No automatic credential replay.
The list displays society IDs because names and effective resident permissions
are absent from /me. It grants no access. Session restoration, single-flight
refresh, expiry and tenant switching remain AK-02 work. Until then sign out
before closing the app. No production rollout.

Request Om's reviewed OpenAPI version, permission discovery and society labels,
the team's Figma tokens and two synthetic societies before integration sign-off.
Confirm onboarding states with Madhur. No guessed endpoints or role grants.
Tests use simulated responses and in-memory secure storage.

## Delivery and review plan

| Target | Resident work | Evidence before acceptance |
| --- | --- | --- |
| 18–21 Dec 2026 • AK-01 | Foundation, config, navigation, states, tests | Design review, Android launch, API contract review, iOS evidence or gap |
| 22–24 Dec • AK-02 | Real auth validation, expiry, sign-out, society picker, authorized dashboard | Wrong password, revoked or disabled membership, concurrent expiry, offline logout, two societies. Cancel pending requests and discard outdated results on switch. |
| 25–27 Dec • AK-03 | Own profile/unit, family, emergency contacts, vehicles, onboarding and private KYC | MB-02 submit, clarification, resubmit, rejection, approval and activation. Deny self-approval, other households and other societies. Verify actual files stay private. |
| 28 Dec–3 Jan • AK-04 | Invitation, walk-in decision, details, expiring pass and history | Phase 1 sign-off and MB-03 first. Demo the complete visitor journey below. |
| 4–10 Jan • AK-05 | Inbox, retry handling, responsive layout, Android device and E2E | OM-04 and MB-04. Reconnect demo, stale decisions, duplicate prevention, low connectivity, iOS status. Billing only after security acceptance. |
| 11–24 Jan 2027 | Invoices, payment status, receipts | Versioned invoice, sandbox payment and duplicate callback yield one allocation and receipt |
| 25 Jan–7 Feb | Booking, complaints, notices, polls, meetings, private records | Booking conflict, timeline, vote rules, document permissions and acknowledgements |
| 8–14 Feb | Resident reports, financial views, entitlements, remaining UI | Review resident-visible gaps against SRS including parking, helpers, incidents, certificates and exports. Record owner and approval for deferrals. |
| 15–20 Feb | Freeze, regression, performance, staging and UAT | Sanitized evidence, release notes, signed gaps, coordinated restore check and stakeholder acceptance |

Use a separate reviewed PR per increment. Record daily SHA, tests, blockers and
next step. Integrate twice weekly and demo real data weekly using synthetic
accounts. Never count preview, fixture responses or unverified provider delivery
as integrated. No Phase 2 implementation before the Phase 1 gate.

## Visitor demo and offline proposal for team review

1. Demonstrate resident invitation and administrator approval with verified
   identity in society A. Confirm that pending or rejected accounts cannot act.
2. An approved resident invites a visitor. Also test a walk-in request with
   explicit resident approval or rejection. Disable repeated taps. On timeout,
   reload authoritative state before retrying a decision. Require an agreed
   idempotency key before automatic write retries.
3. Display only the backend-issued pass while valid. Chinmay's Guard client
   identifies the signed-in guard, assigned gate and device. Madhur's API
   validates scope, approval, expiry, revocation and replay on the server.
   Reject forged, expired, reused or other-society passes. No local QR secrets.
4. Verify entry then exit, with one history item per accepted transition.
   Compare resident-visible history with restricted audit records for actor,
   society, gate, action and UTC times. Never expose raw QR or private guard
   identifiers in the resident inbox.
5. Repeat in airplane mode using the following proposed CK-04/MB-04 contract.
   The Resident app never writes guard events.

### Guard capture and server reconciliation

- Persist a minimal event in an encrypted local SQLite/Drift transaction before
  acknowledging capture. Use a stable random client_event_id, visit reference,
  gate, society, guard, device, action, capture UTC, sequence, pending status
  and retry metadata. Protect the database key in platform storage. Keep queues
  isolated per guard and society. No raw passes, passwords or bearer tokens.
- Offline capture records an observation only. Do not turn unverified QR scans
  into entry authorization. Route exceptional physical access to an agreed
  supervisor procedure. Display pending counts and reasons clearly.
- On reconnect, resume or explicit sync, authenticate and send ordered batches
  per visit. Reuse IDs after timeout or restart. Retry transient failures with
  bounded exponential backoff and jitter. Respect Retry-After. Pause for
  reauthentication or manual review when exhausted. Never silently drop rows.
- Server verifies actor, current assignment, membership, approval, pass and
  transition under transaction lock. Enforce unique event IDs and compare
  scope and payload on retry. Return the prior outcome for identical replay.
  Reject changed payload for an existing ID. Distinct IDs cannot double-enter.
  Hold exit-before-entry for reconciliation. Record conflicts and rejected
  attempts without rewriting accepted history.
- Save each outcome atomically as synced or rejected with reason, server ID
  if assigned and server UTC. Keep unresolved records pending. Restrict access
  after logout. Agree retention and deletion rules with Om. Resident refresh
  reads only authorized confirmed history. Show stale/offline state when
  refresh fails. Never infer entry from a submitted request.
- Test restart before upload, response lost after commit, mixed batch,
  concurrent replay, clock skew, revoked guard, cross-society attempt and
  reversed order. Confirm exactly one accepted effect after reconnect and
  trace every outcome using sanitized correlation IDs. This proposal depends
  on CK-04, MB-04 and OM-04 review and implementation.

## Local evidence • 21 December 2026

- Flutter 3.38.5 and Dart 3.10.4 on Windows. `flutter analyze --no-pub` found no issues.
- `flutter test --no-pub -r expanded` passed 11 tests with simulated HTTP and storage.
- `flutter build bundle --debug --no-pub` succeeded. Android installation and launch require separate evidence.
- Shared Gradle 8.14 cache metadata was unreadable. For an isolated retry in PowerShell use
  `$env:GRADLE_USER_HOME = Join-Path $env:TEMP 'ght-resident-gradle'` in the build shell.
- Pending evidence includes real-device secure storage, iOS build, reviewed contracts,
  two-society integration, hosted CI, team review and stakeholder acceptance.
