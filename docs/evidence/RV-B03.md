# RV-B03 — Transformation Review

## Task information

- Task: B03 — JSON normalization and geographic join
- Owner: Member B (Shaden)
- Reviewer: Member C (Wasan)
- Review status: Pending independent review

## Implementation files

- src/weather_project/transforms.py
- tests/test_transform.py

## Evidence

- docs/evidence/E-B03-transform.json
- docs/evidence/E-B03-tests.txt

## Verified execution results

- Expected cells: 576
- Accepted cells: 576
- Rejected cells: 0
- Geographic join rows: 576
- Injected humidity fault: 575 accepted, 1 rejected
- B03 tests: 16 passed
- Full regression suite: 73 passed
- Subtests: 6 passed
- Test exit code: 0

## Implementation decisions

- Reused C03 envelope and value validation functions.
- Preserved city IDs from verified A03 references.
- Preserved returned grid coordinates separately.
- Verified raw response SHA-256 hashes.
- Preserved numeric precision without rounding.
- Used the existing C03 string run_id interface.
- Database BIGINT run_id integration is deferred to B04.
- B03 performs transformation. B04 handles reading inserts and updates. B05 handles atomic batch publication.

## Interface clarification

The implemented C03 flatten_cells signature differs
slightly from the descriptive interface in contracts.md.
B03 uses the actual C03 interface without modifying
the dependency.


## Reproducing tests from a fresh checkout

Run from the project root using Ubuntu or WSL2.

    python3 -m venv "$HOME/.venvs/swm-b03-review"
    source "$HOME/.venvs/swm-b03-review/bin/activate"
    python -m pip install -r requirements.in -r requirements.txt pytest
    python -m pip check
    PYTHONPATH=src python -m pytest -v tests/test_transform.py

Expected result: 16 passed.

## Reviewer checklist

- [ ] Verify complete 576-cell normalization.
- [ ] Verify UTC timestamps and array lengths.
- [ ] Verify city and variable identifiers.
- [ ] Verify units and numeric precision.
- [ ] Verify raw paths, hashes and JSON pointers.
- [ ] Verify geographic join and grid separation.
- [ ] Verify scalar quarantine and structural failures.
- [ ] Verify compatibility with A03 and C03.
- [ ] Verify B04 handoff.

## Limitations

Forecast fixtures are synthetic test data.
Geographic references are taken from A03 evidence.
Raw test files are temporary.
No live API requests or database writes were performed.
Database publication is outside B03 scope.

## Reviewer findings

Pending.

## Owner corrections

Pending reviewer feedback.

## Final review decision

Pending.
