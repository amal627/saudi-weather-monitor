# RV-D05 — Peer review record

| Field | Value |
| --- | --- |
| Task | D05 — Quality, isolation and trace screen |
| Executor | Alaa Marshad (D) |
| Reviewer | Wasan Alharbi (C) |
| Decision | **Accepted** |
| Review date | 2026-11-30 |
| Reviewed commit | `9c5e649` (branch `d05-release-v2`) |
| Reviewed bundle | `D05-release.bundle`, SHA-256 `040e7d074a86ff63115eda5fc73c92a2d10d3f4d9dcd93b8317bac40d1bcef22` |
| Base | Approved D04 `0deda7f`, plus approved B07 files from `e421016` (commit `0c16faf`) |

## Scope of the review

The review covered the version described in `evidence/E-D05/E-D05.md`:

1. Bundle cleanliness: requires only `0deda7f`; no old B05 password value in any bundle object; B07 files added with their source recorded.
2. C05 correction: the approved C05 `rejected.jsonl` records run 3 and matches the D05 run 3 record (`t06/E-D05-T06-vs-C05.txt`).
3. Quarantine and T18 evidence: run 3 raw file with SHA-256 and pointer check; `demo-invalid` refused outside test mode, with row counts unchanged; unified log at `1ed3f02` (41 passed, T18 live 18/18).
4. Delivered interface: the Quality & Trace interface is in English, and trace verification passed for Value and `moving_avg_3h`. The screenshots show this interface.

## Reviews

| Date | Reviewed commit | Decision |
| --- | --- | --- |
| 2026-11-30 | `2f4fa06` | Accepted |
| 2026-11-30 | `9c5e649` | Accepted |

## Note on this record

This file was updated in a commit after `9c5e649`. That commit changes only three things: this file, the D04 bundle file name in the opening instructions of `E-D05.md` (`member-d-d04.bundle`), and the crop of `evidence/screenshots/E-D05-T18-mode-mismatch.png`, which now shows only the dashboard and the refusal message. Code, tests and the other evidence are unchanged.
