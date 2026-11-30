"""Command-line entry point for the Saudi Weather Monitor project."""

import argparse
import json
import os
import signal
import subprocess
import sys
from datetime import datetime, timezone
from math import isfinite
from pathlib import Path

import psycopg

from .bootstrap import bootstrap_cities
from .clients import RequestDeferred
from .collector import collect_once, forecast_status
from .db import CollectorBusyError
from .demo_invalid import run_demo_invalid
from .runtime import collect_scheduled, run_loop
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


def _read_local_db_settings(root: Path) -> dict[str, str]:
    path = root / ".env.db"
    if not path.exists():
        return {}
    return dict(
        line.split("=", 1)
        for line in path.read_text(encoding="utf-8-sig").splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    )


def _bootstrap() -> dict:
    root = Path(__file__).resolve().parents[2]
    settings = load_settings(project_root=root)
    if settings.run_mode != "production":
        raise ValueError("Use the simulated bootstrap test in test mode")

    config = _read_local_db_settings(root)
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
        result = bootstrap_cities(conn, settings, root, revision)

    fields = ("status", "run_id", "request_count", "inserted_city_count",
              "cached_city_count", "city_ids", "manifest_path", "artifact_export_warning")
    return {key: result[key] for key in fields if key in result}


def _runtime_connection(root: Path, *, is_test: bool, read_only: bool):
    config = _read_local_db_settings(root)
    database = "swm_test" if is_test else "swm"
    if os.environ.get("DB_NAME", database) != database:
        raise ValueError("DB_NAME does not match RUN_MODE")

    role = "swm_reader" if read_only else "swm_writer"
    password_key = "SWM_READER_PASSWORD" if read_only else "SWM_WRITER_PASSWORD"
    password = os.environ.get("DB_PASSWORD") or config.get(password_key)
    if not password:
        raise ValueError(f"Set DB_PASSWORD or {password_key} in the local database settings")

    return psycopg.connect(
        dbname=database,
        host=os.environ.get("DB_HOST") or config.get("PGHOST", "127.0.0.1"),
        port=os.environ.get("DB_PORT") or config.get("PGPORT", "5432"),
        user=os.environ.get("DB_USER") or role,
        password=password,
        connect_timeout=5,
        autocommit=True,
    )


def _collection_options():
    if os.environ.get("ALERT_VARIABLE_ID", "1") != "1":
        raise ValueError("The project heat threshold applies to variable ID 1")
    try:
        threshold = float(os.environ.get("ALERT_THRESHOLD_C", "40"))
    except ValueError as exc:
        raise ValueError("ALERT_THRESHOLD_C must be numeric") from exc
    if not isfinite(threshold):
        raise ValueError("ALERT_THRESHOLD_C must be finite")
    return threshold


def _run_collection(root: Path) -> dict:
    settings = load_settings(project_root=root)
    if settings.run_mode == "test":
        raise ValueError("Use the test harness with an injected HTTP session in test mode")
    threshold = _collection_options()
    revision = _code_revision(root)
    with _runtime_connection(root, is_test=False, read_only=False) as conn:
        return collect_once(
            conn,
            settings,
            project_root=root,
            code_revision=revision,
            alert_threshold_c=threshold,
        )


def _run_loop(root: Path) -> None:
    settings = load_settings(project_root=root)
    if settings.run_mode == "test":
        raise ValueError("Use the test harness with an injected HTTP session in test mode")
    threshold = _collection_options()
    revision = _code_revision(root)
    try:
        interval = int(os.environ.get("COLLECTION_INTERVAL_SECONDS", "3600"))
    except ValueError as exc:
        raise ValueError("COLLECTION_INTERVAL_SECONDS must be an integer") from exc

    stop = False

    def request_stop(_signum, _frame):
        nonlocal stop
        stop = True

    event_path = settings.artifacts_dir / "logs" / "collector-loop.jsonl"
    event_path.parent.mkdir(parents=True, exist_ok=True)

    def emit(event):
        line = json.dumps(event, default=_json_timestamp)
        with event_path.open("a", encoding="utf-8") as log:
            log.write(line + "\n")
        print(line, flush=True)

    def cycle(started_at):
        with _runtime_connection(root, is_test=False, read_only=False) as conn:
            return collect_scheduled(
                conn, settings, project_root=root, code_revision=revision,
                started_at=started_at, alert_threshold_c=threshold, emit=emit,
            )

    previous = {sig: signal.signal(sig, request_stop) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        run_loop(cycle, lambda: stop, emit, interval_seconds=interval)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def _read_status(root: Path) -> dict:
    settings = load_settings(project_root=root)
    is_test = settings.run_mode == "test"
    with _runtime_connection(root, is_test=is_test, read_only=True) as conn:
        return forecast_status(conn, is_test=is_test)


def _json_timestamp(value: datetime) -> str:
    if not isinstance(value, datetime):
        raise TypeError(f"Cannot encode {type(value).__name__} as JSON")
    return value.astimezone(timezone.utc).isoformat()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Saudi Weather Monitor")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "bootstrap-cities", help="Verify and store the four Saudi city references"
    )
    commands.add_parser(
        "collect-once", help="Collect and publish one forecast cycle"
    )
    commands.add_parser(
        "collect-loop", help="Collect forecasts hourly until stopped"
    )
    commands.add_parser(
        "status", help="Show the latest forecast attempt and publication"
    )
    demo = commands.add_parser(
        "demo-invalid", help="Publish the synthetic T06 humidity case"
    )
    demo.add_argument("--target", choices=("test",), required=True)
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[2]

    try:
        if args.command == "bootstrap-cities":
            result = _bootstrap()
        elif args.command == "collect-once":
            result = _run_collection(root)
        elif args.command == "collect-loop":
            _run_loop(root)
            return 0
        elif args.command == "demo-invalid":
            if os.environ.get("RUN_MODE") != "test" or os.environ.get("DB_NAME") != "swm_test":
                raise ValueError("demo-invalid requires RUN_MODE=test and DB_NAME=swm_test")
            settings = load_settings(project_root=root)
            revision = _code_revision(root)
            with _runtime_connection(root, is_test=True, read_only=False) as conn:
                result = run_demo_invalid(conn, settings, root, revision)
        else:
            result = _read_status(root)
    except CollectorBusyError:
        result = {"status": "skipped", "reason": "collector_busy", "request_count": 0}
    except RequestDeferred as exc:
        if args.command == "bootstrap-cities":
            print(f"Bootstrap stopped: {exc}", file=sys.stderr)
            return 1
        result = {"status": "deferred", "next_allowed_at": exc.next_allowed_at}
    except psycopg.Error as exc:
        print(f"Database operation failed ({exc.sqlstate or type(exc).__name__})",
              file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        operation = "Bootstrap" if args.command == "bootstrap-cities" else args.command
        print(f"{operation} stopped: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(result, default=_json_timestamp, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
