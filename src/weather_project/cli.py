"""Command-line entry point for the Saudi Weather Monitor project."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import psycopg

from .bootstrap import bootstrap_cities
from .settings import load_settings


def _code_revision(root: Path) -> str:
    configured = os.environ.get("CODE_REVISION")
    if configured:
        return configured

    head = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=root, text=True
    ).strip()
    changes = subprocess.check_output(
        ["git", "status", "--porcelain"], cwd=root, text=True
    )
    return f"{head}-dirty" if changes.strip() else head


def _bootstrap() -> dict:
    root = Path(__file__).resolve().parents[2]
    settings = load_settings(project_root=root)
    if settings.run_mode != "production":
        raise ValueError("Use the simulated bootstrap test in test mode")

    config = dict(
        line.split("=", 1)
        for line in (root / ".env.db").read_text(encoding="utf-8").splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    )
    required = ("PGHOST", "PGPORT", "PGADMIN_USER", "POSTGRES_PASSWORD")
    missing = [key for key in required if not config.get(key)]
    if missing:
        raise ValueError("Missing local database settings: " + ", ".join(missing))

    revision = _code_revision(root)
    with psycopg.connect(
        dbname="swm",
        host=config["PGHOST"],
        port=config["PGPORT"],
        user=config["PGADMIN_USER"],
        password=config["POSTGRES_PASSWORD"],
        connect_timeout=5,
        autocommit=True,
    ) as conn:
        return bootstrap_cities(conn, settings, root, revision)


def main() -> int:
    parser = argparse.ArgumentParser(description="Saudi Weather Monitor")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "bootstrap-cities", help="Verify and store the four Saudi city references"
    )
    parser.parse_args()

    try:
        result = _bootstrap()
    except psycopg.Error as exc:
        print(f"Database operation failed ({exc.sqlstate or type(exc).__name__})",
              file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Bootstrap stopped: {exc}", file=sys.stderr)
        return 1

    fields = ("status", "run_id", "request_count", "inserted_city_count",
              "cached_city_count", "city_ids", "manifest_path", "artifact_export_warning")
    print(json.dumps({key: result[key] for key in fields if key in result}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
