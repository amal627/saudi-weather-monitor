# I01 Integration Issues

| Issue | Resolution | Verification |
| --- | --- | --- |
| The source histories differed at the B05 review record. | Integrated from the redacted base while retaining original commit authors and references. | The merge history records `81fc65e` and `715287a`. |
| Dashboard analytics views were missing after startup. | Apply `sql/003_views.sql` after city initialization and before launching the dashboard. | The dashboard displayed live run 2 with coverage for all four cities. |
| The first fixture run could not read the archived reference samples. | Mount an archive of the committed checkout during testing. | 240 tests and 15 subtests passed, with 47 tests skipped. |
| Startup stalled at the PostgreSQL version check in the logged terminal run. | Authenticate with `sudo -v` and start with standard input redirected from `/dev/null`. | Live run 2 published 576 accepted cells with zero rejected cells. |
