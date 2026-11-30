"""D05 / T18 live check on the REAL local roots and databases used for the E-D05 evidence.

Read-only. Every case must be refused BEFORE any data is read. Prints one PASS/FAIL line per case.
Usage (repository root, same terminal that holds the passwords):
  PYTHONPATH=src python scripts/d05_t18_live_check.py <production_artifacts_root> <test_artifacts_root>
Environment: D05_PROD_PORT, D05_PROD_READER_PASSWORD, D05_TEST_PORT, D05_TEST_READER_PASSWORD
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import psycopg

from weather_project.artifacts_access import ArtifactAccessError, ArtifactsRoot, sanitize_text
from weather_project.dashboard_quality import ModeGuardError, read_quality_snapshot

results = []


def case(name, fn, expect):
    try:
        fn()
        results.append((False, name, "not refused"))
    except expect as exc:
        results.append((True, name, f"refused: {sanitize_text(getattr(exc, 'code', '') or exc)}"[:120]))
    except Exception as exc:  # wrong kind of failure is a FAIL
        results.append((False, name, f"unexpected {type(exc).__name__}"))


def reader(port, password, dbname):
    return psycopg.connect(host="127.0.0.1", port=port, dbname=dbname, user="swm_reader",
                           password=password, connect_timeout=5)


def main():
    prod_root, test_root = (Path(p).expanduser().resolve() for p in sys.argv[1:3])
    prod_port, test_port = os.environ["D05_PROD_PORT"], os.environ["D05_TEST_PORT"]
    prod_pw, test_pw = os.environ["D05_PROD_READER_PASSWORD"], os.environ["D05_TEST_READER_PASSWORD"]

    # 1. test/production separation of artifacts roots
    case("production mode on the test artifacts root", lambda: ArtifactsRoot.create(test_root, "production"), ArtifactAccessError)
    case("test mode on the production artifacts root", lambda: ArtifactsRoot.create(prod_root, "test"), ArtifactAccessError)
    prod = ArtifactsRoot.create(prod_root, "production")
    test = ArtifactsRoot.create(test_root, "test")

    # 2. reads outside the artifacts root (real roots)
    for label, art in (("production", prod), ("test", test)):
        case(f"{label}: '..' traversal to home", lambda a=art: a.read_bytes("raw/../../../.zshrc"), ArtifactAccessError)
        case(f"{label}: absolute path /etc/passwd", lambda a=art: a.read_bytes("/etc/passwd"), ArtifactAccessError)
        case(f"{label}: backslash path", lambda a=art: a.read_bytes("raw\\..\\x"), ArtifactAccessError)
        case(f"{label}: prefix outside raw/quarantine/manifests", lambda a=art: a.read_bytes("logs/x"), ArtifactAccessError)
    case("production root cannot reach a test/ subtree", lambda: prod.read_bytes("test/raw/x"), ArtifactAccessError)

    # 3. database / mode separation, refused before any query
    os.environ["DB_NAME"] = "swm_test"
    case("RUN_MODE=production with DB_NAME=swm_test", lambda: read_quality_snapshot(None, "production"), ModeGuardError)
    os.environ["DB_NAME"] = "swm"
    case("RUN_MODE=test with DB_NAME=swm", lambda: read_quality_snapshot(None, "test"), ModeGuardError)

    # 4. live: env says the right name but the server is the other database -> refused after SET TRANSACTION only
    os.environ["DB_NAME"] = "swm"
    with reader(test_port, test_pw, "swm_test") as conn:
        case("live: production mode connected to swm_test", lambda: read_quality_snapshot(conn, "production"), ModeGuardError)
    os.environ["DB_NAME"] = "swm_test"
    with reader(prod_port, prod_pw, "swm") as conn:
        case("live: test mode connected to swm", lambda: read_quality_snapshot(conn, "test"), ModeGuardError)

    # 5. reader account cannot write (T17 context for the screen)
    for label, port, pw, db in (("swm", prod_port, prod_pw, "swm"), ("swm_test", test_port, test_pw, "swm_test")):
        with reader(port, pw, db) as conn:
            can = conn.execute("SELECT has_table_privilege('weather_values','INSERT')").fetchone()[0]
        results.append((can is False, f"live: swm_reader has no INSERT on {label}", f"has_table_privilege={can}"))

    # 6. sanitizing before display
    raw = f"connection failed: password={prod_pw} dsn postgresql://swm_reader:{test_pw}@127.0.0.1/swm at {Path.home()}/x"
    shown = sanitize_text(raw)
    results.append((prod_pw not in shown and test_pw not in shown and str(Path.home()) not in shown,
                    "error text sanitized (passwords, DSN credentials, home path)", shown[:90]))

    for ok, name, note in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name}  -> {note}")
    print(f"T18 live: {sum(ok for ok, _, _ in results)}/{len(results)} passed")
    return 0 if all(ok for ok, _, _ in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
