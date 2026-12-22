# Phase 1 V2 Migration Runbook

## Supported clean install

1. Provision a new PostgreSQL database for the application. The migration chain
   requires the PostgreSQL `btree_gist` extension; ensure it is available to
   the database role that applies migrations.
2. Configure `backend/.env` with the new database's `DATABASE_URL` and the
   required application secrets. Do not point this at a production database
   when preparing a test installation.
3. From `backend`, apply the complete migration chain:

   ```bash
   alembic upgrade head
   ```

4. Verify that Alembic reports the current head as `0ce6915ab2df`, then run
   the PostgreSQL test suite against a dedicated test database as described
   below.

## Existing database upgrade and backup requirement

Before applying any Phase 1 V2 migration to an existing database, take a
consistent, verified backup and confirm that it can be restored. Preserve the
backup outside the database being upgraded. Review migration preconditions
and resolve reported data conflicts before retrying a failed upgrade.

The V2 correction migrations are forward-only. Do not use `alembic downgrade`
as a production rollback strategy. If an upgrade must be rolled back, stop
application writes and restore the verified pre-migration backup to the
appropriate recovery target, then validate the restored database before
redirecting application traffic. Do not try to reconstruct discarded or
corrected data by reversing individual schema operations.

## Downgrade restrictions

The following revisions intentionally block downgrade because an in-place
rollback cannot safely preserve the corrected data or invariants:

| Revision | Reason downgrade is blocked |
| --- | --- |
| `b7c8d9e0f1a2` | Reversing the V2 conversion would discard migrated ownership, lease, occupancy, vehicle, and identity data. Restore a pre-V2 backup. |
| `d4e5f6a7b8c9` | Recreating the legacy unit-only occupancy exclusion would reject valid household occupancy. Restore a verified pre-correction backup. |
| `e7f8a9b0c1d2` | Removing aggregate ownership-share validation cannot be rolled back safely. Restore a verified pre-migration backup. |
| `f1a2b3c4d5e6` | Removing deferred ownership-share validation cannot be rolled back safely. Restore a verified pre-migration backup. |

Revision `c9d0e1f2a3b4` has conditional downgrade guards: downgrade fails if
emergency-contact `name` or `relationship` is null, or if a person's
`gender` exceeds the prior 20-character limit. These checks prevent a
data-invalid reversal; they do not make the forward-only correction revisions
above reversible.

## Test database safety

Set `TEST_DATABASE_URL` to a dedicated PostgreSQL test database and ensure it
is different from `DATABASE_URL`. The test setup validates the backend, URL
configuration, and database separation before opening test connections. It
then directs application test connections to `TEST_DATABASE_URL` and uses
isolated schemas. Never point `TEST_DATABASE_URL` to a developer, staging, or
production application database.

From `backend`, run the focused migration tests and then the full suite:

```bash
python -m pytest -q tests/test_migrations.py
python -m pytest -q
```

## Inclusive date semantics

`move_out_date`, `lease_end`, and ownership `end_date` are inclusive: each is
the last day of the occupancy, lease, or ownership period. A successor period
for the same applicable unit/person begins on the following day. For example,
if a lease ends on June 30, the next non-overlapping lease can start July 1.

## Legacy occupancy reconciliation

Preserve occupancy history, resident relationships, and vehicle associations.
Use a read-only, society-scoped report to identify units whose occupancy status
disagrees with active resident relationships, open periods without a matching
person and unit relationship, multiple open periods for the same person and
unit, and paired vehicles whose resident is inactive. Keep the report restricted
to authorized reviewers. Include society, unit and record IDs, the discrepancy,
and relevant dates. Exclude names and contact details.

### Generate the report

Run the CLI from `backend` with the backend virtual environment active. Set
`OCCUPANCY_REPORT_DATABASE_URL` in the process environment using the approved
reviewer credential. The role needs read access to `societies`, `units`,
`residents`, `occupancy_history`, and `vehicles` in the `public` schema.
Use database grants or row policies to enforce the reviewer's authorized
scope. The CLI's required society filter narrows the report.

```bash
python -m scripts.report_occupancy_discrepancies --society-id <society-uuid>
python -m scripts.report_occupancy_discrepancies --society-id <society-uuid> --csv occupancy-review.csv
```

The console output is tab-separated. CSV export requires a new file and
refuses to overwrite an existing report. Both use one repeatable-read,
read-only transaction. A zero-row report includes the header and a zero count.
Store exported reports where only authorized reviewers can access them.

- Unit mismatch means an active resident on a unit recorded as something other
  than `OCCUPIED`, or an `OCCUPIED` unit with no active residents. Other
  configured statuses are allowed on units without active residents.
- An open period is an occupancy record with status `ACTIVE`, as used by the
  lifecycle service. The report includes any recorded move-in and move-out
  dates. It reports each period separately when a person has multiple open
  periods for one unit.
- A vehicle match requires the same society, unit, and person, an inactive
  resident relationship, and no active relationship for that pair. The
  registration and its association stay intact for review.

### Review and correct cases manually

An authorized society operator and a technical reviewer verify the dates,
relationships and source evidence before correcting a case. First confirm a
restorable backup and rehearse on a sanitized copy. Use the normal scoped API
where it can represent the correction. For cases requiring a maintenance
transaction, approve the exact records and intended changes first, preserve
historical records, and capture actor, reason and before/after state in a
restricted audit trail. Rerun the report to verify the correction. Keep
ambiguous cases open for review.

Automatic cleanup, hard deletes, contact-based identity merging, historical
rewrites and blind status resets are prohibited. This policy requires no new
database migration.

## Deployment verification checklist

- [ ] Confirm the target database and PostgreSQL version; verify `btree_gist`
      is available.
- [ ] Verify the pre-migration backup is complete and restorable.
- [ ] Review migration preconditions and resolve any reported data conflicts.
- [ ] Apply `alembic upgrade head` once during the deployment.
- [ ] Confirm the Alembic revision is `0ce6915ab2df`.
- [ ] Verify the active occupancy exclusion is person-and-unit scoped and that
      the legacy unit-only constraint is absent.
- [ ] Verify aggregate ownership-share validation and its database triggers
      are installed.
- [ ] Coordinate API worker cutover and client sign-in using the
      [authentication contract](authentication.md). Downgrading the session
      revision drops live session state. Rotate the signing key before
      resuming traffic if rolling back to a version that accepts legacy tokens.
- [ ] Run deployment smoke checks and confirm application health before
      restoring normal traffic.
- [ ] If rollback is required, restore the verified pre-migration backup;
      do not run `alembic downgrade`.
