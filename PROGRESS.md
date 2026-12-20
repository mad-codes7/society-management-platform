# Society Management Platform — Phase 1 Progress

## Implementation

- The FastAPI backend has authenticated society, property, resident, occupancy,
  ownership, lease and vehicle APIs, plus RBAC and audit endpoints.
- OM-02A/B enforce action permissions and scope personal records to the
  authenticated person's verified relationships. Existing-person linkage
  remains part of verified onboarding.
- OM-02C adds revocable sessions, rotating refresh credentials, login
  throttling, and live membership and role checks. Alembic head is
  `0ce6915ab2df`.
- OM-03A/B add transactional audits for property, resident and contact writes.
  Check-in and checkout update resident and unit status, preserve history,
  and use unit locks to serialize household changes and vehicle eligibility
  checks. Ownership transfers preserve the source period's end date on the
  successor.

## Verification

Both local runs used an independently verified, isolated PostgreSQL 17.10
test database.

| Scope | Verified result |
| --- | --- |
| OM-02C baseline, commit `5bfa86c` | **136 passed in 80.48s** for the full backend suite. Clean and representative Alembic upgrades passed to `0ce6915ab2df`. |
| OM-03A/B, commit `4417cf8` | **37 passed in 62.95s**, 2 dedicated migration checks deselected. Covers transactional rollback, household checkout, vehicle eligibility, and ownership and lease workflows. Schema unchanged. |
| Integration baseline, commit `dde8da9` | [Hosted Backend tests run #64](https://github.com/mad-codes7/society-management-platform/actions/runs/41095884607/job/124201395642) succeeded on that baseline. |

The OM-03C full regression is tracked on the draft PR through the
[Backend tests workflow](https://github.com/mad-codes7/society-management-platform/actions/workflows/backend-tests.yml?query=branch%3Afix%2Fphase1-authorization-hardening).

## Remaining Phase 1 blockers

- Implement verified resident onboarding and approval, including identity
  linkage, activation, document review, consent and transactional retries.
  See the [handoff for Madhur](docs/rbac.md#onboarding-handoff-for-madhur).
- Inventory legacy occupancy discrepancies and approve corrections under the
  [controlled reconciliation policy](docs/phase1-migration-runbook.md#legacy-occupancy-reconciliation).
- Integrate the clients with the
  [authentication contract and sign-in cutover](docs/authentication.md),
  then complete the two-society workflow, demo and stakeholder UAT.
- Complete hosted regression and agree the PostgreSQL version used for
  local development, CI, and deployment.
