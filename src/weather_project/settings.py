"""Configuration for the weather data collector."""

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


EXPECTED_VARIABLES = {
    1: ("temperature_2m", "°C"),
    2: ("relative_humidity_2m", "%"),
    3: ("apparent_temperature", "°C"),
}


@dataclass(frozen=True)
class Settings:
    http_connect_timeout_seconds: int
    http_read_timeout_seconds: int
    max_http_attempts: int
    api_internal_hourly_budget: int
    api_internal_daily_budget: int
    forecast_hours: int
    forecast_variables: tuple[str, ...]
    artifacts_dir: Path
    run_mode: str


def _read_int(
    env: Mapping[str, str], name: str, default: int, maximum: int | None = None
) -> int:
    try:
        value = int(env.get(name, str(default)))
    except ValueError as exc:
        raise ValueError(f"{name} must be a positive integer") from exc

    if value < 1:
        raise ValueError(f"{name} must be a positive integer")
    if maximum is not None and value > maximum:
        raise ValueError(f"{name} cannot exceed {maximum}")
    return value


def _load_variables(path: Path) -> tuple[str, ...]:
    entries = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(entries, list):
        raise ValueError("variables.json must contain a list")

    variables = {}
    for entry in entries:
        if not isinstance(entry, dict) or type(entry.get("id")) is not int:
            raise ValueError("Each forecast variable must have an integer ID")

        variable_id = entry["id"]
        if variable_id in variables:
            raise ValueError(f"Duplicate forecast variable ID: {variable_id}")
        variables[variable_id] = (entry.get("code"), entry.get("unit"))

    if variables != EXPECTED_VARIABLES:
        raise ValueError("Forecast variable IDs, codes, or units differ from F03")

    return tuple(variables[variable_id][0] for variable_id in sorted(variables))


def load_settings(
    env: Mapping[str, str] | None = None,
    *,
    project_root: Path | None = None,
) -> Settings:
    """Read and validate collector settings before sending any requests."""
    env = os.environ if env is None else env
    root = (
        Path(__file__).resolve().parents[2]
        if project_root is None
        else project_root.resolve()
    )

    forecast_hours = _read_int(env, "FORECAST_HOURS", 48)
    if forecast_hours != 48:
        raise ValueError("FORECAST_HOURS must be 48")

    run_mode = env.get("RUN_MODE", "production")
    if run_mode not in {"production", "test"}:
        raise ValueError("RUN_MODE must be production or test")

    artifacts_setting = env.get("ARTIFACTS_DIR", "artifacts").strip()
    if not artifacts_setting:
        raise ValueError("ARTIFACTS_DIR cannot be empty")

    artifacts_dir = (root / Path(artifacts_setting)).resolve()
    if run_mode == "test" and artifacts_dir.name != "test":
        artifacts_dir = artifacts_dir / "test"

    return Settings(
        http_connect_timeout_seconds=_read_int(env, "HTTP_CONNECT_TIMEOUT_SECONDS", 5),
        http_read_timeout_seconds=_read_int(env, "HTTP_READ_TIMEOUT_SECONDS", 20),
        max_http_attempts=_read_int(env, "MAX_HTTP_ATTEMPTS", 3, maximum=3),
        api_internal_hourly_budget=_read_int(
            env, "API_INTERNAL_HOURLY_BUDGET", 60, maximum=60
        ),
        api_internal_daily_budget=_read_int(
            env, "API_INTERNAL_DAILY_BUDGET", 500, maximum=500
        ),
        forecast_hours=forecast_hours,
        forecast_variables=_load_variables(root / "config" / "variables.json"),
        artifacts_dir=artifacts_dir,
        run_mode=run_mode,
    )
