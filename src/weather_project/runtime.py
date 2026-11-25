"""Hourly collection, lock recovery, and structured operational events."""

from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from time import sleep

import psycopg

from .clients import RequestDeferred, RequestFailed, request_resume_at
from .collector import collect_once
from .db import CollectorBusyError, abandon_interrupted_forecasts, forecast_cycle_lock
from .schemas import EnvelopeError
from .settings import Settings


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def collect_scheduled(
    conn: psycopg.Connection,
    settings: Settings,
    *,
    project_root: Path,
    code_revision: str,
    started_at: datetime,
    alert_threshold_c: float,
    emit: Callable[[dict], None],
    session=None,
) -> dict:
    """Recover interrupted work and run at most one scheduled attempt per hour."""
    is_test = settings.run_mode == "test"
    if is_test and session is None:
        raise ValueError("Test collection requires an injected HTTP session")
    if started_at.utcoffset() is None:
        raise ValueError("Collection start time must include a timezone")

    # The existing publisher also takes this lock. PostgreSQL permits the
    # same session to acquire it twice, and each context releases its own hold.
    with forecast_cycle_lock(conn, is_test=is_test):
        abandoned = abandon_interrupted_forecasts(conn, is_test=is_test)
        for run_id in abandoned:
            emit({"event": "run_abandoned", "run_id": run_id,
                  "at": started_at, "reason": "previous_lock_owner_gone"})

        resume_at = request_resume_at(settings)
        if resume_at is not None and resume_at > started_at:
            return {"status": "deferred", "next_allowed_at": resume_at,
                    "reason": "saved_http_budget", "request_count": 0}

        reference_hour = started_at.astimezone(timezone.utc).replace(
            minute=0, second=0, microsecond=0
        )
        prior = conn.execute("""
            SELECT run_id
            FROM public.ingestion_runs
            WHERE kind = 'forecast' AND is_test = %s AND reference_hour = %s
              AND status IN ('published', 'published_with_quarantine', 'failed')
            ORDER BY run_id DESC
            LIMIT 1
        """, (is_test, reference_hour)).fetchone()
        if prior is not None:
            return {"status": "skipped", "reason": "hour_already_attempted",
                    "run_id": prior[0], "request_count": 0}

        return collect_once(
            conn, settings, project_root=project_root, code_revision=code_revision,
            alert_threshold_c=alert_threshold_c, session=session, started_at=started_at,
        )


def run_loop(
    cycle: Callable[[datetime], dict],
    stop_requested: Callable[[], bool],
    emit: Callable[[dict], None],
    *,
    interval_seconds: int = 3600,
    clock: Callable[[], datetime] = utc_now,
    wait: Callable[[float], None] = sleep,
) -> None:
    """Check the newest slot after a delay instead of replaying missed slots."""
    if interval_seconds < 3600:
        raise ValueError("COLLECTION_INTERVAL_SECONDS must be at least 3600")

    emit({"event": "loop_started", "at": clock()})
    while not stop_requested():
        started = clock()
        try:
            result = cycle(started)
        except CollectorBusyError:
            result = {"status": "skipped", "reason": "collector_busy",
                      "request_count": 0}
        except RequestDeferred as exc:
            result = {"status": "deferred", "next_allowed_at": exc.next_allowed_at,
                      "request_count": len(exc.attempts)}
        except (RequestFailed, EnvelopeError, psycopg.Error) as exc:
            # These failures can be transient. Log no connection strings or
            # exception messages, and retry only at the next scheduled slot.
            result = {"status": "failed", "error_type": type(exc).__name__}

        finished = clock()
        emit({"event": "cycle_finished", "at": finished, **result})
        if stop_requested():
            break

        # Schedule from completion. A suspended machine wakes into just one
        # current cycle, even when several intervals have elapsed.
        next_slot = (int(finished.timestamp()) // interval_seconds + 1) * interval_seconds
        next_due = datetime.fromtimestamp(next_slot, timezone.utc)
        resume_at = result.get("next_allowed_at")
        if resume_at is not None:
            next_due = max(next_due, resume_at)
        emit({"event": "waiting", "at": finished, "next_cycle_at": next_due})
        while not stop_requested():
            remaining = (next_due - clock()).total_seconds()
            if remaining <= 0:
                break
            wait(min(remaining, 2.0))

    emit({"event": "loop_stopped", "at": clock()})
