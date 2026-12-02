# Local technical verification, 3 December 2026

The production screenshots show real Open-Meteo forecasts in run **34**. The
reference hour is **2026-12-02 21:00 UTC**, or **3 December 00:00 Saudi time**.
Run IDs are sequence identifiers, not a count of successful acquisitions.
The database contains bootstrap run 1 and forecast runs 2 and 34 in this instance.

The `synthetic-*` screenshots and `synthetic-quarantine.log` show a deliberately
generated humidity value of **150%** in **swm_test**, with **575 accepted and one
rejected** cell in run 5. The production publication remains run 34. Fixture
validity times are in January and collection times are in December. This is
test data, not an observed weather incident. The quality screen verifies the
quarantine record, its source pointer and hash, and the absence of stale fill.

`all-tests.log` and `all-tests.xml` record **299 passed, 15 subtests passed**, with
all PostgreSQL integration opt-ins enabled and no skipped cases. The test
runner uses disposable, explicitly identified databases. It does not mount
the host Docker socket inside its test container.

`production-schema-and-state.txt` records four core tables, six foreign keys
and an additional migration bookkeeping table, `swm_schema_version`.
`production-trace-run34.json` is the dashboard's actual trace download. Raw
response bytes, source request metadata and hashes are in `production-archive/`.

These are technical execution records. Student reviewer sign-offs, final
timed group rehearsals and the Blackboard submission receipt require the
team's own actions and are not inferred from this verification.

## Later periodic startup

The collector loop subsequently published real **Run 35**, reference hour
2026-12-02 22:00 UTC. It accepted 576 values, inserted 12 new hourly keys and
retained 564 unchanged values, then scheduled its next cycle for 23:00 UTC.
See `hourly-collector-startup.log` and the archived Run 35 responses. The
report screenshots deliberately remain the captured Run 34 window.
