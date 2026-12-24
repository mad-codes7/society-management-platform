# Visitor access and offline gate synchronization

**OM-06 design proposal.** Every visitor route, permission, state, record and limit below is proposed. The implemented [authentication and session API](authentication.md) and [society-scoped RBAC](rbac.md) are the foundation. The SRS §7.2 also covers walk-ins and daily reporting. This design specifies the pre-invited path first.

## Lifecycle and proposed API

```mermaid
flowchart LR
    R["Resident creates and approves invitation"] --> V["Visitor submits request online"]
    V --> P["Server checks policy and issues QR pass"]
    P --> G["Guard verifies QR at assigned gate"]
    G --> Q["Guard records entry and exit in Flutter"]
    Q --> S["Server validates and applies events"]
    S --> A["Audit history and reconciliation"]
```

1. A resident with an effective society membership, a specific visitor grant and a verified active relationship to the host unit creates a draft. An eligible host explicitly approves the invitation for that unit, gate and time window. The service returns a short-lived, single-use invitation credential for private sharing.
2. The visitor exchanges the credential online when submitting the request. The service binds the request to the approved invitation and checks current host eligibility, the invitation scope, the gate and applicable visitor policy. Issue one pass for the approved request. A material change to the visitor or visit scope requires fresh resident approval. The invitation credential proves possession. If policy requires proof of the visitor's identity, the request must satisfy that separate check before a pass is issued.
3. An assigned guard verifies the pass, then explicitly records entry and later exit. An online scan may be checked against live policy and pass status. An offline scan uses the rules below. The app shows offline captures as pending until the server acknowledges them. Once entry is recorded, pass expiry or revocation blocks further admission and preserves the guard's ability to record the existing visit's departure.
4. The service keeps invitation decisions and gate activity in scoped histories. Cancel, revoke and expire a pass before entry without deleting its history. After entry, keep the visit open until an accepted exit or a documented reconciliation.

| Proposed route under `/api/v1` | Request and success | Access |
| --- | --- | --- |
| `POST /societies/{society_id}/visitor-invitations` | Host unit, gate and visit window → `201` with draft and version | `visitor:invite` plus verified active host-unit relationship |
| `POST /societies/{society_id}/visitor-invitations/{id}/approve` | Expected version → `200` with approval and invitation credential | Same host scope with `visitor:approve` |
| `POST /societies/{society_id}/visitor-invitations/{id}/cancel` | Expected version and reason code → `200` with updated status | Authorized host for the invitation or scoped supervisor with `visitor:revoke` |
| `POST /visitor-requests` | Invitation credential and policy-required visitor details → `201` with visit ID and signed pass if approved and eligible | Scoped invitation credential in the body over TLS, with rate and redemption limits |
| `POST /societies/{society_id}/gates/{gate_id}/offline-snapshot` | Enrolled device proof → `200` with signed assignment lease, server time and current pass policy | Valid guard session, device and gate assignment plus `visitor:gate:operate` |
| `POST /societies/{society_id}/gates/{gate_id}/passes/verify` | Signed QR and enrolled device proof → `200` with current decision and minimal visit reference | Same guard scope. Verification does not consume the pass |
| `POST /societies/{society_id}/gates/{gate_id}/events:sync` | Device proof, lease references and event batch → `200` with per-event results | Same guard scope. Use this endpoint for online entry and exit as well |
| `GET /societies/{society_id}/visits/{visit_id}/history` | Cursor → `200` with permitted history projection | Host of the visit, currently assigned guard for permitted gate activity, or scoped `visitor:audit:read` |
| `POST /societies/{society_id}/visits/{visit_id}/reconciliations` | Event or incident reference, expected visit version, resolution and reason → `201` with audited resolution | Scoped supervisor with `visitor:reconcile` |

Validate each stored object's society and gate. A request path, device ID, role name or general resident permission never establishes scope. Unauthorized or missing scoped objects return `404` where existence would be sensitive. Use `409` for stale online transitions. Invitation creation, approval and visitor request redemption need scoped idempotency keys so a lost response can be recovered without creating an extra invitation or pass. Keep any short-lived secret needed for that recovery in protected storage until it expires. Screening, identity rules, walk-in approvals, notifications and report UX need their own contracts. Walk-ins that require resident approval cannot receive that approval offline.

## Guard assignment and offline QR validation

- Enroll each device with a unique server-issued device ID and protected device credential using the platform keystore. Authenticate the guard with an existing revocable session. The server resolves the guard ID and checks the membership, visitor grant, enrollment and effective gate assignment. Each sync request proves device possession. Its authenticated context supplies society, gate, guard and device IDs for all events.
- Provision trusted QR verification keys over an authenticated online connection. Sign passes on the backend with an established library and a dedicated asymmetric signing key. Use a distinct issuer, audience and token type from login tokens. Validate the signature with an allowlisted algorithm and locally trusted key selected by `kid`. Reject unknown keys. The signed claims contain opaque pass and visit IDs, pass version, society, allowed gate, not-before and expiry. Keep visitor identity and contact details out of the QR. [JWT validation guidance](https://www.rfc-editor.org/rfc/rfc8725.html#section-3)
- Issue a signed assignment lease for the guard, device, society, gate and policy snapshot. Cache policy and known revocations with that lease. Propose a maximum of **30 minutes offline after the last successful snapshot** as a starting limit for stakeholder approval. A QR must also be within its own validity window at scan time. Estimate UTC from the server time anchor and monotonic elapsed time. Require a new online snapshot if the anchor cannot be recovered reliably after an app or device restart or the clock is suspect. Preserve any queued events.
- Reject wrong society or gate, invalid or expired passes, known revocations and local replays before admission. SQLite reserves each pass for one local entry when it durably queues that entry. A disconnected device cannot see revocations or scans performed elsewhere after its snapshot. Use online verification at gates where that risk is unacceptable. A supervisor may document an operational incident when offline verification is unavailable. The app cannot turn an unverifiable scan into an authorized entry.
- An exit references the known entry event and visit. The entry can be locally pending or retrieved from the server. An expired QR cannot admit a visitor, but does not prevent recording an exit for a known entered visit. An unknown entry goes to the supervisor workflow. Missing evidence never creates an entry automatically.

## Durable Flutter queue

Store the queue in app-private SQLite, with encryption for pending QR evidence and device secrets protected by the platform keystore. Partition by enrolled guard, device, society and gate. Keep submissions under the original guard's identity after logout or reassignment. In one SQLite write transaction allocate the next device sequence, insert an immutable UUIDv4 event and reserve the local replay marker for entry. Show the queued confirmation only after commit. Keep replay markers through pass expiry and the reconciliation window. [SQLite transactions](https://www.sqlite.org/lang_transaction.html)

| Event data | Purpose |
| --- | --- |
| `event_id`, `device_seq` | UUID generated once and increasing sequence per enrolled device, both persisted across app restarts |
| `visit_id`, `pass_id`, `pass_version` | Opaque targets resolved within the authorized tenant and gate |
| `type`, `entry_event_id` | `ENTRY` or `EXIT`. Exit requires the corresponding entry event UUID |
| `captured_at`, `snapshot_id`, `elapsed_ms` | UTC estimate, server-issued snapshot and elapsed time from its anchor |
| `qr_proof` | Original signed QR on entry for server verification. Encrypt locally and purge raw evidence after terminal acknowledgement, subject to incident retention policy |
| Server-stamped context and outcome | Society, gate, guard and device IDs, received and applied times, disposition, reason and minimal verified evidence references |

Use one uploader per device. Send oldest eligible events first, up to **50 per batch** as a proposed starting limit. Preserve exact event content across retries. Apply acknowledgements atomically in SQLite and return interrupted sends to pending on restart. Retry timeouts, connectivity failures, `429` and transient `5xx` with capped exponential backoff and jitter, respecting `Retry-After`. A `401` triggers the existing session refresh flow. A `403` pauses the affected queue for review. A malformed envelope returns `422` and requires a client fix. Never silently discard or reassign queued events. Stop automatic retries of a missing dependency after the configured late-arrival window and escalate it.

## Synchronization example

Proposed `POST /api/v1/societies/04100000-0000-4000-8000-000000000001/gates/04100000-0000-4000-8000-000000000002/events:sync`. Use the existing guard bearer session and enrolled device proof. The sample QR below is a placeholder.

```json
{
  "device_id": "04100000-0000-4000-8000-000000000003",
  "events": [
    {
      "event_id": "7a3a157b-b828-48fd-a29b-e7b65fcd01e1",
      "device_seq": 17,
      "type": "ENTRY",
      "visit_id": "04100000-0000-4000-8000-000000000004",
      "pass_id": "04100000-0000-4000-8000-000000000005",
      "pass_version": 1,
      "snapshot_id": "04100000-0000-4000-8000-000000000006",
      "captured_at": "2027-01-06T10:03:20Z",
      "elapsed_ms": 200000,
      "qr_proof": "<signed-qr>"
    },
    {
      "event_id": "37038d8e-fd1e-4560-8ad3-97e9b113ed9d",
      "device_seq": 18,
      "type": "EXIT",
      "entry_event_id": "7a3a157b-b828-48fd-a29b-e7b65fcd01e1",
      "visit_id": "04100000-0000-4000-8000-000000000004",
      "pass_id": "04100000-0000-4000-8000-000000000005",
      "pass_version": 1,
      "snapshot_id": "04100000-0000-4000-8000-000000000006",
      "captured_at": "2027-01-06T10:18:50Z",
      "elapsed_ms": 1130000
    }
  ]
}
```

```json
{
  "results": [
    {
      "event_id": "7a3a157b-b828-48fd-a29b-e7b65fcd01e1",
      "status": "accepted",
      "applied_at": "2027-01-06T10:20:02Z"
    },
    {
      "event_id": "37038d8e-fd1e-4560-8ad3-97e9b113ed9d",
      "status": "accepted",
      "applied_at": "2027-01-06T10:20:03Z"
    }
  ]
}
```

| Per-event status | Client behavior |
| --- | --- |
| `accepted` | Mark synced. The event affected server visit state |
| `duplicate` | Apply the original terminal acknowledgement, including original status, reason and applied time if present |
| `retry` | Keep pending with a machine-readable reason such as `entry_pending`. Retry the unchanged event after the dependency arrives |
| `rejected` | Stop retrying. Show the reason, such as `invalid_pass`, without exposing other tenants' records |
| `conflict` | Keep the record visible for supervised reconciliation. Examples include a competing entry or policy revocation at capture |

## PostgreSQL integrity and reconciliation

- Propose a receipts ledger with primary key `event_id` and unique `(device_id, device_seq)`. Bind a receipt to its original tenant, device, guard and gate. Keep unverified target IDs as submitted evidence until they resolve. Use tenant-qualified foreign keys for accepted visits, passes and gates, and bind an accepted exit to an accepted entry in the same visit. Keep an event payload digest to distinguish an identical retry from ID or sequence reuse with different data. Authorize receipt lookup first. Return the original acknowledgement only to the authenticated original scope. Treat changed payload or out-of-scope collisions as security events without revealing the original receipt.
- Process each event in its own transaction so one terminal failure does not discard valid siblings. Persist a retryable dependency receipt with its original digest and allow it to become terminal once. For a transition, lock the visit and check pass state, applicable revocations and entry/exit order. Make revocation and other visit writers use the same lock protocol. Use a partial unique index on `(society_id, visit_id, type)` for accepted `ENTRY` and `EXIT` events, and enforce one issued pass version per visit version. Commit the receipt, visit transition and audit together before acknowledgement. Recover a lost acknowledgement by retrying the same event. [PostgreSQL transaction isolation](https://www.postgresql.org/docs/16/transaction-iso.html)
- Recheck current guard, session, device, society and assignment at upload. Validate that the observation falls inside the authenticated snapshot and offline lease window, and check the QR validity and policy for the estimated capture time. Propose a configurable maximum delivery delay of **24 hours** after capture. The client clock is evidence. It cannot decide whose event wins. Route reports with unclear timing, revoked authority or unverifiable evidence to an authorized supervisor through the incident workflow.
- The first valid transaction to commit entry wins. A second device's otherwise valid scan becomes an audited conflict, even if its device clock reports an earlier time. An exit arriving before its referenced entry is retryable while that entry is pending or unknown. If the referenced entry is rejected, conflicts, or fails to arrive by the cutoff, route the exit to review. Never auto-pair it with an unrelated entry or rewrite a previously accepted observation.
- A supervisor with explicit scope reviews original observations, timestamps, policy and gate evidence. Resolve by appending a version-checked correction or dismissal with a reason and actor. A report from a deauthorized guard can be referenced through a supervised incident with original attribution and reviewer attribution recorded separately. Corrections preserve the original receipts and observations and follow the same visit locking and transition rules.

## Audit, privacy and acceptance

Audit invitations, approvals, request redemption, issuance, revocation, enrollment, gate observations, results and reconciliations. Retain actor, society, gate, device, visit, event and policy identifiers as applicable, with timestamps and stable reason codes. Scope projections to the host's visits, the guard's assigned gate duties and explicit society supervisor grants. Give platform operators access only through an explicit platform operation and audit it. Exclude raw QR, invitation credentials, contact details, document data and free-text PII from general logs and history. Redact request bodies from telemetry. Stakeholders must approve screening rules, the offline window, evidence retention and which gates may admit offline before rollout.

| Acceptance scenario | Expected result |
| --- | --- |
| Invitation, host approval, visitor request, valid scan, entry and exit | One effective entry and exit, with scoped audit history from invitation through departure |
| Wrong tenant, gate, key, signature or expired QR | Denied at the guard and server checks, without exposing records from another scope |
| Revocation or stale snapshot while offline | Known revocations are blocked. A newly revoked pass may appear valid until reconnect. The server checks revocation history and routes disputed captures to review |
| Process restart or lost acknowledgement | Pending event and local replay marker survive. A retry returns the same terminal result |
| Same UUID with changed content or two devices scan one pass | Changed content is rejected as a key conflict. Only one entry affects the visit, with competing evidence retained for review |
| Exit batch arrives before entry | Exit retries until its referenced entry is accepted or goes to review |
| Guard disabled, device revoked or gate reassigned before sync | Sync is denied. Pending observations retain their original attribution for supervised recovery |
| Clock correction or device reboot invalidates time anchor | New offline admission waits for a fresh snapshot. Existing pending events remain in the queue |
| Host, guard or auditor requests another scope or sensitive evidence | Scope checks restrict access and exposed fields |

## Implementation responsibilities

| Owner | Responsibility |
| --- | --- |
| Om | Own the authorization and threat model, token and device trust policy, schema and migration review, and backend integration acceptance |
| Madhur | Implement visitor workflow contracts, pass issuance, event ingestion, transactional state transitions, audit and supervisor reconciliation in the assigned backend workstream |
| Chinmay | Implement Flutter Guard enrollment, QR validation, SQLite persistence, upload and acknowledgement handling, and airplane-mode and multi-device scenarios with Madhur |
