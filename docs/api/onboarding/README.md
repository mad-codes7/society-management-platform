# Resident onboarding and approvals

**MB-01 · Proposed API contract for Phase 1**

Owners, tenants and occupants apply for access to a unit. An authorized
reviewer verifies the relationship and supporting documents before the
applicant receives privileges in that society.

Flutter and Next.js can use the examples below as mock responses. The
onboarding and approval routes are planned for MB-02. Check the running
backend's `/openapi.json` before switching to live requests.

| SRS section | Contract |
| --- | --- |
| 6.3 Owner, resident and tenant management | [Application details](#application-details) and [activation](#approval-and-activation) |
| 6.4 Owner approval workflow | [Review decisions](#application-states) and [decision history](#audit-and-decision-history) |
| 6.5 Family members | [Family and dependent access](#family-and-dependent-access) |
| 7.1 Owner and resident onboarding | [Applicant access](#applicant-access), [document verification](#document-verification) and approval |

## Applicant access

Existing users sign in with email and password through the
[authentication API](../../authentication.md#api-contract). A user applying
to a second society keeps their existing memberships and roles.

For a new applicant, the proposed registration flow provisions an account
with access to its own applications only. The account must be able to sign in
without an active society membership. A possible match with an existing
identity goes to verified review before a new person or account is linked.

SRS 7.1 places OTP verification before property selection. OTP integration is
pending. Email/password supports initial client development. It does not
satisfy the OTP requirement or prove ownership of a unit.

### Registration and property selection

These proposed routes use `/api/v1/onboarding`. Registration is the only
unauthenticated route in this group.

| Route | Input | Success |
| --- | --- | --- |
| `POST /register` | `first_name`, `last_name`, `email`, `mobile`, `password` | `201` with `user_id` for a new restricted account |
| `POST /resolve-society` | One of `society_code` or `invitation_reference` | `200` with `selection_id`, `society_id`, `society_name` and `expires_at` |
| `GET /selections/{selection_id}/buildings` | Applicant's selection | `200` with an array of `building_id` and `name` pairs |
| `GET /selections/{selection_id}/buildings/{building_id}/units` | Selection and building IDs | `200` with an array of `unit_id` and `unit_number` pairs |

Bind each selection to the authenticated applicant, target society and expiry.
An invitation may further restrict the building or unit. Validate these
relationships on the server when creating a draft and recheck eligibility
on submission. Selection grants no directory access. Return only the labels
and identifiers needed to choose a unit.

## API contract

All routes below use `/api/v1/approvals`. Send
`Authorization: Bearer <access_token>`. IDs are UUIDs, dates use
`YYYY-MM-DD`, and timestamps use UTC. JSON is the default request format.

### Applicant routes

| Route | Input | Success |
| --- | --- | --- |
| `POST /` | Selection, society, unit, request type and optional draft fields | `201` with the draft |
| `GET /me` | Optional `status`, `limit` and `offset` | `200` with the caller's applications |
| `GET /{request_id}` | Request ID | `200` with the current application and visible remarks |
| `PATCH /{request_id}` | Changed profile, relationship, family, contact or consent fields | `200` with the updated application |
| `POST /{request_id}/submit` | Current draft | `200` with status `SUBMITTED` |
| `POST /{request_id}/resubmit` | Corrected application | `200` with status `RESUBMITTED` and the new version |
| `GET /{request_id}/history` | Request ID | `200` with an array of visible decisions and status changes |

The session identifies the applicant. The client cannot set the requester,
reviewer, verified person, role, status or decision timestamp. The society,
unit and request type stay fixed after draft creation. Use a new application
for a different unit or relationship.

### Reviewer routes

| Route | Input | Success |
| --- | --- | --- |
| `GET /societies/{society_id}` | Optional `status`, `request_type`, `limit` and `offset` | `200` with the society queue |
| `GET /{request_id}` | Request ID | `200` with submitted details and authorized review information |
| `POST /{request_id}/review` | `submission_version` | `200` with status `UNDER_REVIEW` |
| `POST /{request_id}/approve` | `submission_version`, optional `remarks` | `200` with status `APPROVED` |
| `POST /{request_id}/reject` | `submission_version`, `reason` | `200` with status `REJECTED` |
| `POST /{request_id}/clarification` | `submission_version`, `reason`, `requested_corrections` | `200` with status `CLARIFICATION_REQUIRED` |
| `GET /{request_id}/history` | Request ID | `200` with authorized decision history |

Both lists return `items`, `total`, `limit` and `offset`. The default page size
is 20 and the maximum is 100. Order the queue by submission time, then
request ID. Exclude drafts and count only visible requests.

### Document routes

| Route | Input | Success |
| --- | --- | --- |
| `POST /{request_id}/documents` | Multipart `file`, `document_type`, optional `replaces_document_id` | `201` with document metadata |
| `GET /{request_id}/documents` | Request ID | `200` with accessible document metadata |
| `GET /{request_id}/documents/{document_id}/download` | Request and document IDs | `200` with `download_url` and `expires_at` |
| `POST /{request_id}/documents/{document_id}/verify` | `submission_version`, `verification_status`, `remarks` | `200` with updated metadata |

## Application details

A draft requires `selection_id`, `society_id`, `unit_id` and `request_type`.
Validate the remaining required fields and supporting evidence on submission.

| Field | Submission rules |
| --- | --- |
| `profile` | First name, last name and mobile. Email comes from the account. Optional `dob` and `gender`. |
| `occupancy_requested` | Boolean. Supply `move_in_date` when requesting physical occupancy. |
| `ownership` | For `OWNER`, provide `start_date` and decimal-string `share_percentage`. |
| `lease` | For `TENANT`, provide `owner_reference`, `lease_start` and applicable `lease_end`. |
| `occupant` | For `OCCUPANT`, provide `host_reference` and `relationship`. |
| `family_members` | Optional array of `name`, `relationship`, `emergency_contact` and `app_access_requested`. |
| `emergency_contacts` | Optional array of `name`, `relationship`, `mobile` and `priority`. |
| `consent` | Record consent for identity verification and document review with the actor, time and applicable notice version. |

Accept only the relationship object matching the request type. Validate owner
and host references against the selected society and unit. A client-supplied
global `person_id` cannot establish a relationship.

## Application states

| Current state | Action | Next state |
| --- | --- | --- |
| `DRAFT` | Applicant submits | `SUBMITTED` |
| `SUBMITTED` or `RESUBMITTED` | Reviewer starts review | `UNDER_REVIEW` |
| `UNDER_REVIEW` | Reviewer requests corrections | `CLARIFICATION_REQUIRED` |
| `UNDER_REVIEW` | Reviewer rejects | `REJECTED` |
| `CLARIFICATION_REQUIRED` or `REJECTED` | Applicant corrects and resubmits | `RESUBMITTED` |
| `UNDER_REVIEW` | Reviewer approves and activation commits | `APPROVED` |

Only drafts and returned applications are editable. Rejection and clarification
require an applicant-visible reason. Keep the previous submission unchanged
while the applicant edits a correction. The first submission is version 1.
Each resubmission increments the version and returns to the review queue.

Approval is final. Later moves, lease changes and ownership transfers follow
the existing lifecycle APIs.

## Document verification

Proposed document types are `IDENTITY_PROOF`, `OWNERSHIP_PROOF`,
`RENTAL_AGREEMENT`, `OCCUPANCY_AUTHORIZATION`, `RELATIONSHIP_PROOF` and
`SUPPORTING_DOCUMENT`. The approved society policy determines which are required.

Validate file size, media type and contents. Store the file privately under a
server-generated key. Keep the type, filename, size, media type, version,
upload time, verification status, reviewer and verification time in PostgreSQL.

Uploads start as `PENDING`. During review, the reviewer records `VERIFIED` or
`REJECTED`. Rejection requires remarks. Replacements start a new pending
version. Recheck evidence affected by corrected details. All required evidence
for the current submission must be verified before approval.

Authorize downloads against both the parent application and the document.
Keep private storage keys, signed URLs, document contents and identity numbers
out of logs and general audit responses.

## Authorization and record ownership

Applicants can access their own applications before membership activation.
For reviewers, resolve the society from the stored request and apply the
[existing authorization rules](../../rbac.md#property-and-resident-route-authorization).
The following grants are proposed for MB-02.

| Operation | Required reviewer grant |
| --- | --- |
| Read queue, details and history | `approval:read` |
| Start review or request corrections | `approval:read` and `approval:review` |
| Approve or reject | `approval:read` and `approval:decide` |
| Read or download evidence | `approval:read` and `approval:document:read` |
| Verify evidence | Both document read grants and `approval:document:verify` |

The proposed initial reviewer is the Society Admin. Committee members need
explicit grants. A role title, `resident:read` or `audit:read` alone grants no
review authority. A reviewer cannot review, verify or decide their own
application, including when exercising platform privileges.

## Approval and activation

Follow the [onboarding handoff](../../rbac.md#onboarding-handoff-for-madhur).
A matching email or mobile number triggers identity review. Require proof and
consent before linking an existing person. Preserve existing profiles, legacy
links and memberships in other societies. Refer ambiguous records to the
[reconciliation process](../../phase1-migration-runbook.md#legacy-occupancy-reconciliation).

Within one transaction, the approval service must:

1. Lock the request and confirm its state, submission version and reviewer authority.
2. Verify evidence, consent, identity and the society, unit and relationship.
3. Resolve the existing or newly verified person and account without duplicating either.
4. Reuse or establish the approved ownership, lease and applicable resident relationship.
5. Create or activate the eligible membership and assign only the approved roles.
6. Record the decision, resulting references and audit event before committing.

A failed write rolls back the decision and activation together. Reuse an
eligible membership when one user has several units in a society. A prior
suspension requires separate review before reactivation.

Map approved owners to `Owner/Resident`, tenants to `Tenant` and occupants to
the configured resident or family role. Apply existing ownership-share and
inclusive date rules. A non-resident owner can hold title without occupying
the unit. Establish the verified person, unit and society relationship before
check-in. Use the occupancy service for physical moves.

### Family and dependent access

Family details and emergency contacts do not grant access to the host's records.
Independent access requires a verified relationship, consent, permission scope,
expiry and revocation handling. Visitor creation, facility booking and document
access require their own grants. Emergency contacts may remain unlinked.

### Duplicate requests and concurrent decisions

Reject a second unresolved application for the same applicant, society, unit
and request type. For a rejected request, use the correction and resubmission
flow. Recheck existing relationships during approval, including concurrent
requests involving the same verified person.

Send an `Idempotency-Key` on creation, submission, resubmission and decisions.
Reuse the key only for a retry of the same request. Scope it to the actor,
operation and target. Return the original result for an identical retry after
checking access. Reject changed payloads, stale versions and competing decisions
with `409`. Serialize approval writes to prevent duplicate links or grants.

## Audit and decision history

| Proposed record | Contents |
| --- | --- |
| `approval_requests` | Requester, society, unit, type, current state, version, consent and submitted details |
| `approval_documents` | Application, private object reference, file metadata, versions and verification decisions |
| `approval_history` | Append-only events with actor, action, before and after states, reason, UTC time, version and evidence references |

Preserve each submitted version and its decisions. Audit creation, changes,
uploads, access to evidence, verification, submission, review, decisions and
activation. Keep internal notes and unrelated account IDs out of applicant
history. Use the existing audit service for transactional business events.

## Error conventions

| Status | Client handling |
| --- | --- |
| `401` | Follow the existing session refresh and sign-in rules. |
| `403` | Show a permission restriction, including prohibited self-review. |
| `404` | Treat a missing or inaccessible application or document as unavailable. |
| `409` | Reload the current version or open the existing request. Do not repeat a conflicting decision. |
| `413` or `415` | Select a smaller file or a supported file type. |
| `422` | Correct missing or invalid fields before submission. |
| `429` | Respect `Retry-After` when supplied. |

Example conflict response:

```json
{"detail": "An onboarding request already exists for this unit and request type."}
```

## Flutter and Next.js integration

Follow the [frontend integration guide](../../frontend-integration.md#authentication-and-society-selection)
for login and session handling. The examples use synthetic identifiers.
Use the IDs returned by the service for live requests.

### Flutter application and upload

Send `POST /api/v1/approvals/` after property selection.

```json
{
  "selection_id": "943560bb-f197-4b27-97ff-31a24aa12ba4",
  "society_id": "04100000-0000-4000-8000-000000000001",
  "unit_id": "1b24d07a-54e8-4a08-b169-40139e969b63",
  "request_type": "OWNER",
  "profile": {"first_name": "Aarav", "last_name": "Patil", "mobile": "+12025550123"},
  "occupancy_requested": false,
  "ownership": {"start_date": "2026-12-01", "share_percentage": "100.00"},
  "family_members": [],
  "emergency_contacts": [],
  "consent": {"identity_verification": true, "document_review": true}
}
```

Example `201` response excerpt:

```json
{
  "request_id": "678f190f-a8fb-46b0-b8d1-03d53d621f32",
  "request_type": "OWNER",
  "status": "DRAFT",
  "submission_version": 1,
  "created_at": "2026-12-22T10:00:00Z"
}
```

For a tenant or occupant, replace the owner-specific fields with the
corresponding fragment below. Keep the common selection and profile fields.

```json
{
  "request_type": "TENANT",
  "occupancy_requested": true,
  "move_in_date": "2026-12-15",
  "lease": {"owner_reference": "<owner reference>", "lease_start": "2026-12-01", "lease_end": "2027-11-30"}
}
```

```json
{
  "request_type": "OCCUPANT",
  "occupancy_requested": true,
  "move_in_date": "2026-12-15",
  "occupant": {"host_reference": "<host reference>", "relationship": "SIBLING"}
}
```

Upload the selected file as multipart field `file` with
`document_type=OWNERSHIP_PROOF` to `POST /{request_id}/documents`.
Example `201` response:

```json
{
  "document_id": "c242230b-1569-4506-bb69-122b32832c39",
  "document_type": "OWNERSHIP_PROOF",
  "file_name": "ownership-proof.pdf",
  "verification_status": "PENDING",
  "version": 1,
  "uploaded_at": "2026-12-22T10:05:00Z"
}
```

After all required uploads, send `POST /{request_id}/submit` without a body.
Refresh `GET /me` under the approvals prefix to display application status.

### Next.js review and corrections

Use the existing server-side portal session. Request
`GET /societies/{society_id}?status=SUBMITTED&limit=20&offset=0`.

```json
{
  "items": [{
    "request_id": "678f190f-a8fb-46b0-b8d1-03d53d621f32",
    "applicant_name": "Aarav Patil",
    "request_type": "OWNER",
    "unit_number": "201",
    "status": "SUBMITTED",
    "submission_version": 1,
    "submitted_at": "2026-12-22T10:10:00Z"
  }],
  "total": 1,
  "limit": 20,
  "offset": 0
}
```

Start review with `POST /{request_id}/review` and `{"submission_version":1}`.
If a document is incomplete, send `POST /{request_id}/clarification`.

```json
{
  "submission_version": 1,
  "reason": "Please upload the page showing the unit number.",
  "requested_corrections": ["OWNERSHIP_PROOF"]
}
```

Flutter displays the reason, uploads the replacement with
`replaces_document_id` and sends `POST /{request_id}/resubmit` without a body.
The reviewer can now retrieve the request under `RESUBMITTED`.

Example `GET /{request_id}/history` excerpt:

```json
[
  {"action":"CLARIFICATION_REQUESTED","status":"CLARIFICATION_REQUIRED","submission_version":1,"reason":"Please upload the page showing the unit number.","created_at":"2026-12-22T10:30:00Z"},
  {"action":"RESUBMITTED","status":"RESUBMITTED","submission_version":2,"created_at":"2026-12-22T10:45:00Z"}
]
```

Start review again for version 2. Verify the replacement through
`POST /{request_id}/documents/{document_id}/verify` using its new document ID.

```json
{"submission_version": 2, "verification_status": "VERIFIED", "remarks": "Unit number confirmed."}
```

After all checks pass, send `POST /{request_id}/approve` with
`{"submission_version":2}`. Example `200` response:

```json
{
  "request_id": "678f190f-a8fb-46b0-b8d1-03d53d621f32",
  "status": "APPROVED",
  "submission_version": 2,
  "reviewed_at": "2026-12-22T11:00:00Z"
}
```

If the evidence fails review, use `POST /{request_id}/reject` instead of approval.

```json
{"submission_version": 2, "reason": "The document refers to a different unit."}
```

Refresh the queue after a decision. After approval, Flutter calls
`GET /api/v1/auth/me` to reload effective memberships before opening the society.

## Decisions before implementation

- Confirm restricted registration, recovery for existing identities, consent
  evidence, the OTP integration point and who issues society, host and owner references.
- Agree the document checklist by relationship, upload limits, supported formats,
  private storage provider, download lifetime and retention policy.
- Confirm committee grants, reviewer count and the role mapping for occupants.
- Coordinate schema revisions, submission snapshots, retry storage and permission
  seeds with the backend owner. Review the example payloads with both clients.


## Resident invitations issued by administrators

The administration routes require a bearer session with effective
`onboarding:invite` in the path's active society. The seeded Society Admin
role receives this permission. The existing explicit Platform Super Admin
policy applies. After upgrading, run `python -m scripts.seed_rbac` to install
the grant. Invitation issuance never creates an account, membership,
resident record or role assignment.

| Method and path | Request | Response |
| --- | --- | --- |
| `POST /api/v1/onboarding/societies/{society_id}/invitations` | JSON with optional `unit_id` and integer `expires_in_hours` from 1 to 168 (default 24) | `201` invitation metadata plus the one-time `invitation_reference` |
| `GET /api/v1/onboarding/societies/{society_id}/invitations` | `limit` from 1 to 100 (default 50) and nonnegative `offset` (default 0) | `200` object with `items`, `total`, `limit`, and `offset`, newest first |
| `POST /api/v1/onboarding/societies/{society_id}/invitations/{invitation_id}/revoke` | Empty body | `200` invitation metadata with `status: REVOKED`. Repeated revocation returns the original time. |
| `POST /api/v1/onboarding/resolve-society` | Applicant bearer session and JSON with exactly one of `invitation_reference` or `society_code` | `200` applicant-bound selection with expiry |

Example issue request for an invitation restricted to one unit

```json
{"unit_id":"30000000-0000-4000-8000-000000000001","expires_in_hours":24}
```

Omit `unit_id` to allow unit selection within the issuing society. The unit
must belong to that society and be in an active building. Example issuance
response with a placeholder for the credential

```json
{
  "invitation_id": "40000000-0000-4000-8000-000000000001",
  "society_id": "04100000-0000-4000-8000-000000000001",
  "unit_id": "30000000-0000-4000-8000-000000000001",
  "issued_by_user_id": "10000000-0000-4000-8000-000000000001",
  "created_at": "2027-01-02T09:00:00Z",
  "expires_at": "2027-01-03T09:00:00Z",
  "revoked_at": null,
  "redeemed_at": null,
  "status": "ACTIVE",
  "invitation_reference": "<one-time credential>"
}
```

List items and revocation responses have the same metadata fields except
`invitation_reference`. The server stores only a digest of the credential.
The portal should show the credential once for secure sharing. Keep it out of
URLs, browser persistence, telemetry and logs. Delivery is manual. The
credential is a bearer secret and is consumed by the first signed-in applicant
who redeems it successfully.

Example applicant redemption with `{"invitation_reference":"<one-time credential>"}`

```json
{
  "selection_id": "50000000-0000-4000-8000-000000000001",
  "society_id": "04100000-0000-4000-8000-000000000001",
  "society_name": "Amber Lantern Demo Society",
  "expires_at": "2027-01-02T11:00:00Z"
}
```

Redemption and creation of the 60-minute selection commit together. A
unit-bound invitation restricts both building and unit lookups. The
registration-code flow remains available via `society_code`. After redemption
the applicant follows the usual selection, draft, KYC, submission and approval
steps. Revocation applies to unused invitations. A redeemed invitation and
its selection remain recorded for workflow integrity.

Missing or expired sessions return `401`. Missing authorization for
administration returns `403`. A foreign unit, foreign invitation ID or
unavailable credential returns `404`. Redemption uses the same `404` for
unknown, expired, revoked and previously redeemed credentials. Revoking a
redeemed or expired invitation returns `409`. Invalid inputs and mutually
exclusive selection fields return `422`. Refresh the invitation list after
issuance or revocation and discard loaded rows when changing society.
