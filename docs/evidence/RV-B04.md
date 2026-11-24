# RV-B04 — Upsert and Recollection Review

## Task information

- Task: B04 — Upsert and recollection
- Owner: Member B (Shaden)
- Reviewer: Member A
- Dependency: B03
- Next task: B05
- Implementation status: Completed and tested
- Review status: Pending independent review

## Implementation files

- sql/007_upsert.sql
- src/weather_project/db.py
- tests/test_database.py

## Evidence

- docs/evidence/E-B04-upsert.md
- docs/evidence/E-B04-tests.txt
- docs/evidence/E-B04-regression.txt

## Verified execution results

- B04 PostgreSQL integration: 14 passed
- Existing regression suite: 73 passed
- Additional subtests: 6 passed
- Successful test exit codes: 0
- Effective database role: swm_writer
- Initial insertion: 576 cells
- Same acquisition replay: no changes
- New acquisition: 576 unchanged cells
- Single value change: 1 changed, 575 unchanged
- Shifted window: 12 inserted, 564 unchanged
- Historical keys after shift: 588
- Current window keys: 576
- Older and conflicting acquisitions: rejected
- Rejected batches preserve existing weather values

## Implementation decisions

- Uses PostgreSQL ON CONFLICT upsert.
- Uses IS DISTINCT FROM for numeric value changes.
- Preserves first_seen lineage.
- Advances last_seen for newer acquisitions.
- Advances last_changed only when the value changes.
- Validates the entire accepted batch before writing.
- Uses a transaction and advisory transaction lock.
- Uses deterministic SHA-256 replay protection.
- Integrates B03 string run IDs with database BIGINT IDs.
- Rejects mismatched database modes.

## Reviewer checklist

- [ ] Verify unique weather cell keys.
- [ ] Verify same-acquisition replay.
- [ ] Verify last_seen and last_changed separation.
- [ ] Verify inserted, changed and unchanged counts.
- [ ] Verify shifted-window behavior.
- [ ] Verify rejection of older acquisitions.
- [ ] Verify rejection of conflicting acquisitions.
- [ ] Verify batch rollback and unchanged snapshots.
- [ ] Verify writer permissions.
- [ ] Verify test and production isolation.
- [ ] Review acceptance tests T02-T05 and T13.
- [ ] Verify B05 handoff requirements.

## B05 handoff

B05 must:

- Pass the database BIGINT run ID and B03 accepted cells
  to upsert_batch.
- Preserve manifest.b04_batch_sha256 when finalizing
  the run manifest.
- Keep the upsert, final manifest and publication status
  within the same outer database transaction.
- Enforce complete batch accounting and publication rules.
- Maintain the collector-level locking contract.
- Publish only after all required checks succeed.

## Limitations

- All database tests used synthetic data in swm_test.
- Test transactions were rolled back.
- Writer permissions were tested using SET LOCAL ROLE.
- Windows integration and WSL regression tests were
  executed separately because of platform limitations.
- Full atomic publication orchestration remains B05 scope.
- Independent reviewer approval has not yet been recorded.

## Reviewer findings

Pending.

## Owner corrections

Pending reviewer feedback.

## Final review decision

Pending.
