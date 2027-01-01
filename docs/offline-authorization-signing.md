# OM-08 gate signing and offline policy

Guard authorization, assignments and device storage from [PR #20](https://github.com/mad-codes7/society-management-platform/pull/20) are available on the integration branch. OM-08 adds no database migration. Apply the current integration migrations and follow the [gate setup and permission seed](guard-gate-device-authorization.md). The [OM-06 design](visitor-offline-sync-design.md) describes the later visitor workflow.

**Offline admission is disabled.** A signed snapshot authenticates the current assignment and disabled policy. This release has no switch that can authorize offline entry. The proposed 30-minute maximum window and 24-hour upload cutoff require stakeholder approval. The cutoff is signed policy metadata for a future uploader.

## Deployment and rotation

Install `backend/requirements.txt`. Mount two independent P-256 signing keys as service-readable private PKCS#8 PEM files outside the checkout, with a separate directory of public SubjectPublicKeyInfo PEMs. Use restricted, read-only secret mounts. Never use the authentication JWT secret or distribute private files. Example environment paths and IDs follow.

```dotenv
GATE_PRIVATE_KEY_DIR=/run/secrets/gate-private
GATE_PUBLIC_KEY_DIR=/etc/smp/gate-public
GATE_QR_KID=qr-2027a
GATE_SNAPSHOT_KID=snapshot-2027a
OFFLINE_POLICY_VERSION=1
OFFLINE_WINDOW_MINUTES=30
OFFLINE_UPLOAD_HOURS=24
```

Each directory uses `<kid>.pem`. IDs start with `qr-` or `snapshot-` and use 1–60 letters, digits, underscores or hyphens after that prefix. Verification-only processes can omit the private directory and active IDs. Missing signing keys fail closed. Key configuration is cached per process. Ordinary login remains independent of gate key provisioning.

1. Publish a new public key under a fresh ID on all verifiers, restart workers and refresh client key sets.
2. Mount the matching private file and switch the active ID for its purpose, then restart signing workers. Retain prior public keys through the validity and evidence verification period.
3. Remove retired public keys and restart workers. For compromise, remove trust immediately, refresh clients online and investigate affected records. Disconnected clients cannot learn revocations until they reconnect. Increment the policy version on policy changes.

## Chinmay — online bootstrap

Use TLS and the authenticated API origin. Fetch `GET /api/v1/gate-signing/keys` with the user bearer session. The response is a public JWKS with `keys[]` containing `kid`, `kty=EC`, `crv=P-256`, `x`, `y`, `use=sig` and `alg=ES256`. Refresh on unknown key IDs and fail closed if trust cannot be established. Never follow key URLs from tokens.

```http
POST /api/v1/societies/{society_id}/gates/{gate_id}/offline-snapshot
Authorization: Bearer <access_token>
X-Guard-Device-Key: <enrolled_device_key>
```

No body. The server checks the live session, effective operator membership and grant, gate, assignment and enrolled device. Example 200 response with illustrative Unix seconds and a placeholder signature

```json
{
  "snapshot_id": "d640e390-52ef-41a7-945b-e868c744ad7e",
  "snapshot": "<compact signed JWS>",
  "server_time": 1800000000,
  "expires_at": 1800001800,
  "policy_version": 1,
  "upload_cutoff_seconds": 86400,
  "offline_admission_enabled": false
}
```

Verify the signed claims before use. Match the actor, device, society, gate and assignment against the current authorized context. Bind the returned snapshot ID to `jti` and server time to `iat`. Use monotonic elapsed time from this anchor and require online renewal after expiry, reboot or clock uncertainty. The earliest effective session, assignment, membership, device or operator-grant end caps the configured window. A 401 requires session renewal, 403 denies gate access and 503 indicates unavailable signing material. Store credentials and tokens outside logs and telemetry.

## Madhur — signing primitives

Use `app.core.gate_signing`. The fixed issuer is `society-management-platform/gates`. Both profiles require ES256, the correct purpose-specific trusted key, exact protected header type, a single audience, UUID `jti`, `society_id`, `gate_id` and integer UTC seconds `iat`, `nbf`, `exp`. Validation follows [JWT best practices](https://www.rfc-editor.org/rfc/rfc8725.html#section-3).

| Header type | Audience | Additional signed fields |
| --- | --- | --- |
| `smp-qr+jwt` | `visitor-qr` | UUID `visit_id`, `pass_id`, positive integer `pass_version` |
| `smp-snapshot+jwt` | `guard-offline` | UUID `user_id`, `device_id`, `assignment_id`, positive integers `policy_version`, `upload_cutoff_seconds`, boolean `offline_admission_enabled=false` |

```python
from app.core.gate_signing import PassClaims, gate_signer

# Supply server-validated opaque identifiers and times after business approval.
claims = PassClaims(**approved_pass_fields)
compact = gate_signer().sign(claims)
verified = gate_signer().verify_pass(compact)
snapshot = gate_signer().verify_snapshot(snapshot_token)
```

The verification methods validate tokens at the current time and raise `jwt.InvalidTokenError` on rejection. Check the verified scope, current pass version, revocation, approval, replay and transition rules in the visitor service. Future delayed submissions require a separate historical evidence policy. Snapshot issuance and scoped device or signing denials use the existing transactional audit service. Only metadata is recorded. Coordinate future pass, revocation and event persistence with Om before adding migrations.
