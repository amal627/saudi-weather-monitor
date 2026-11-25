"""Fetch and archive weather responses with bounded retries."""

import fcntl
import json
from collections.abc import Callable, Mapping
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic, sleep
from typing import Protocol

import requests

from .archive import ArchivedResponse, archive_attempt
from .settings import Settings


FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
TRANSIENT_STATUSES = {502, 503, 504}


class ForecastCity(Protocol):
    city_id: int
    latitude: float
    longitude: float


class RequestFailed(RuntimeError):
    def __init__(self, message: str, attempts: list[ArchivedResponse]):
        super().__init__(message)
        self.attempts = tuple(attempts)


class RequestDeferred(RequestFailed):
    def __init__(
        self, next_allowed_at: datetime, attempts: list[ArchivedResponse]
    ):
        super().__init__(f"Request deferred until {next_allowed_at.isoformat()}", attempts)
        self.next_allowed_at = next_allowed_at


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _from_epoch(timestamp: float) -> datetime:
    return datetime.fromtimestamp(timestamp, timezone.utc)


class _RequestBudget:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.path = settings.artifacts_dir / "logs" / "http-budget.json"

    @contextmanager
    def _locked_state(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.path.with_suffix(".lock")
        with lock_path.open("a", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if self.path.exists():
                state = json.loads(self.path.read_text(encoding="utf-8"))
            else:
                state = {"attempts_utc": [], "next_allowed_at": None}

            yield state

            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.path.parent, delete=False
            ) as temporary:
                temporary_path = Path(temporary.name)
                try:
                    json.dump(state, temporary)
                except Exception:
                    temporary_path.unlink(missing_ok=True)
                    raise
            try:
                temporary_path.replace(self.path)
            finally:
                temporary_path.unlink(missing_ok=True)

    def reserve(self, now: datetime) -> datetime | None:
        current = now.timestamp()
        with self._locked_state() as state:
            recent = sorted(
                time for time in state["attempts_utc"] if time > current - 86400
            )
            state["attempts_utc"] = recent
            available = []

            blocked_until = state["next_allowed_at"]
            if blocked_until is not None and blocked_until > current:
                available.append(blocked_until)

            hourly = [time for time in recent if time > current - 3600]
            hour_limit = self.settings.api_internal_hourly_budget
            day_limit = self.settings.api_internal_daily_budget
            if len(hourly) >= hour_limit:
                available.append(hourly[-hour_limit] + 3600)
            if len(recent) >= day_limit:
                available.append(recent[-day_limit] + 86400)

            if available:
                state["next_allowed_at"] = max(available)
                return _from_epoch(state["next_allowed_at"])

            recent.append(current)
            state["next_allowed_at"] = None
            return None

    def defer_until(self, when: datetime) -> datetime:
        with self._locked_state() as state:
            existing = state["next_allowed_at"]
            timestamp = when.timestamp()
            state["next_allowed_at"] = (
                timestamp if existing is None else max(timestamp, existing)
            )
            return _from_epoch(state["next_allowed_at"])


def request_resume_at(settings: Settings) -> datetime | None:
    """Read a previously saved HTTP pause without reserving an attempt."""
    budget = _RequestBudget(settings)
    try:
        state = json.loads(budget.path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    blocked_until = state["next_allowed_at"]
    return None if blocked_until is None else _from_epoch(blocked_until)


def _retry_at(header: str | None, now: datetime, fallback: int) -> datetime:
    if header:
        value = header.strip()
        if value.isascii() and value.isdigit():
            try:
                return now + timedelta(seconds=int(value))
            except (ValueError, OverflowError):
                return datetime.max.replace(tzinfo=timezone.utc)
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            pass
        else:
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            return max(now, when.astimezone(timezone.utc))
    return now + timedelta(seconds=fallback)


def get_and_archive(
    settings: Settings,
    *,
    source: str,
    city: str,
    run_id: str | int,
    url: str,
    params: Mapping[str, object],
    session: requests.Session | None = None,
    clock: Callable[[], datetime] = _utc_now,
    wait: Callable[[float], None] = sleep,
    wait_budget_seconds: float = 30,
) -> ArchivedResponse:
    """Send an HTTP GET and return its successful archived response."""
    if settings.run_mode == "test" and session is None:
        raise ValueError("Test mode requires an injected HTTP session")
    if wait_budget_seconds < 0:
        raise ValueError("The retry wait budget must be nonnegative")

    ledger = _RequestBudget(settings)
    attempts: list[ArchivedResponse] = []
    last_attempt = settings.max_http_attempts
    remaining_wait = wait_budget_seconds
    session_context = requests.Session() if session is None else nullcontext(session)

    with session_context as active_session:
        for attempt in range(1, last_attempt + 1):
            blocked_until = ledger.reserve(clock())
            if blocked_until is not None:
                raise RequestDeferred(blocked_until, attempts)

            started = monotonic()
            body = None
            status = None
            headers = None
            error_type = None
            transient_error = False

            try:
                with active_session.get(
                    url,
                    params=dict(params),
                    timeout=(
                        settings.http_connect_timeout_seconds,
                        settings.http_read_timeout_seconds,
                    ),
                    allow_redirects=False,
                ) as response:
                    body = response.content
                    status = response.status_code
                    headers = response.headers
            except requests.exceptions.SSLError:
                error_type = "tls_error"
            except requests.exceptions.Timeout:
                error_type = "timeout"
                transient_error = True
            except (
                requests.exceptions.ConnectionError,
                requests.exceptions.ChunkedEncodingError,
            ):
                error_type = "connection_error"
                transient_error = True
            except requests.exceptions.RequestException:
                error_type = "request_error"

            finished_at = clock()
            record = archive_attempt(
                settings,
                source=source,
                city=city,
                run_id=run_id,
                attempt=attempt,
                method="GET",
                url=url,
                params=params,
                finished_at=finished_at,
                duration_ms=int((monotonic() - started) * 1000),
                body=body,
                response_status=status,
                response_headers=headers,
                error_type=error_type,
            )
            attempts.append(record)

            if status is not None and 200 <= status < 300:
                return record

            backoff = 2 ** (attempt - 1)
            failure = error_type or f"HTTP {status}"
            if status == 429:
                retry_after = headers.get("Retry-After") if headers is not None else None
                resume_at = ledger.defer_until(
                    _retry_at(retry_after, finished_at, backoff)
                )
                delay = max(0, (resume_at - clock()).total_seconds())
                if attempt == last_attempt or delay > remaining_wait:
                    raise RequestDeferred(resume_at, attempts)
            elif transient_error or status in TRANSIENT_STATUSES:
                delay = backoff
                if attempt == last_attempt or delay > remaining_wait:
                    raise RequestFailed(failure, attempts)
            else:
                raise RequestFailed(failure, attempts)

            wait(delay)
            remaining_wait -= delay

    raise RequestFailed("No successful response", attempts)


def fetch_city_forecast(
    city: ForecastCity,
    anchor_utc: datetime,
    run_id: str | int,
    settings: Settings,
    *,
    session: requests.Session | None = None,
    clock: Callable[[], datetime] = _utc_now,
    wait: Callable[[float], None] = sleep,
    wait_budget_seconds: float = 30,
) -> ArchivedResponse:
    """Fetch a city forecast for the shared 48-hour collection window."""
    if anchor_utc.utcoffset() is None:
        raise ValueError("The forecast reference hour must include a timezone")
    anchor = anchor_utc.astimezone(timezone.utc)
    if anchor.minute or anchor.second or anchor.microsecond:
        raise ValueError("The forecast reference time must be a whole UTC hour")

    last_hour = anchor + timedelta(hours=settings.forecast_hours - 1)
    return get_and_archive(
        settings,
        source="forecast",
        city=str(city.city_id),
        run_id=run_id,
        url=FORECAST_URL,
        params={
            "latitude": city.latitude,
            "longitude": city.longitude,
            "hourly": ",".join(settings.forecast_variables),
            "start_hour": anchor.strftime("%Y-%m-%dT%H:%M"),
            "end_hour": last_hour.strftime("%Y-%m-%dT%H:%M"),
            "timezone": "GMT",
            "timeformat": "unixtime",
            "temperature_unit": "celsius",
        },
        session=session,
        clock=clock,
        wait=wait,
        wait_budget_seconds=wait_budget_seconds,
    )
