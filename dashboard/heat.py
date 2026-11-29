"""D04 - heat threshold, coverage and freshness view model.

Pure logic: no Streamlit, no database, no HTTP. Input is what D02's
load_dashboard_snapshot() already read inside one READ ONLY REPEATABLE
READ transaction: the selected run, the v_city_summary rows (B06) and the
weather rows (for retrieval freshness).

B06's v_city_summary already computes the numbers. This module does not
recompute them; it checks that they obey the D04 rules before display,
so a wrong or mixed row becomes a visible error instead of a misleading
number:
- window (reference_hour, reference_hour + 24h]; threshold from the run;
- hot_hours / first_exceedance only when 24/24 readings and a threshold;
- incomplete is never shown as 0; max of available readings is "partial";
- city rank only when all four cities are comparable;
- project indicator only, not an official or health warning.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Iterable, Mapping, Optional
from zoneinfo import ZoneInfo

EXPECTED_HOURS = 24
WINDOW = timedelta(hours=EXPECTED_HOURS)
DISPLAY_TZ = ZoneInfo("Asia/Riyadh")
EXPECTED_CITY_IDS = (104515, 105343, 108410, 110336)  # same list as B06's view
DEFAULT_INTERVAL_SECONDS = 3600  # COLLECTION_INTERVAL_SECONDS in .env.collector.example
FRESH_FACTOR = 1.5    # fresh   <= 1.5 x interval (project choice)
DELAYED_FACTOR = 3.0  # delayed <= 3 x interval, stale after that

COMPLETE = "complete"
INCOMPLETE = "incomplete"
NO_DATA = "no_data"
NO_THRESHOLD = "no_threshold"

FRESH = "fresh"
DELAYED = "delayed"
STALE = "stale"

PUBLISHED_STATUSES = ("published", "published_with_quarantine")


class HeatContractError(ValueError):
    """Input violates the D04 contract; the panel shows an error state."""


def _aware(name: str, value: Any) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise HeatContractError(f"{name} must be a timezone-aware datetime, got {value!r}")
    return value


def _number(name: str, value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise HeatContractError(f"{name} is not numeric: {value!r}")
    value = float(value)
    if not math.isfinite(value):
        raise HeatContractError(f"{name} is not finite: {value!r}")
    return value


@dataclass(frozen=True)
class CityHeat:
    city_id: int
    city_name: str
    readings: int
    coverage_status: str
    hot_hours: Optional[int]
    first_exceedance_utc: Optional[datetime]
    max_available_c: Optional[float]
    max_is_partial: bool
    partial_exceeds: bool
    rank: Optional[int]

    @property
    def coverage_label(self) -> str:
        return f"{self.readings}/{EXPECTED_HOURS}"

    @property
    def is_alert(self) -> bool:
        return self.coverage_status == COMPLETE and bool(self.hot_hours)


@dataclass(frozen=True)
class HeatView:
    run_id: str
    run_status: str
    reference_hour: datetime
    threshold_c: Optional[float]
    cities: tuple[CityHeat, ...]
    rank_available: bool
    freshness_status: str
    freshness_age: timedelta
    last_retrieved_utc: datetime
    warnings: tuple[str, ...] = field(default_factory=tuple)

    @property
    def window_start_exclusive(self) -> datetime:
        return self.reference_hour

    @property
    def window_end_inclusive(self) -> datetime:
        return self.reference_hour + WINDOW

    @property
    def alert_cities(self) -> tuple[CityHeat, ...]:
        return tuple(c for c in self.cities if c.is_alert)

    @property
    def all_complete(self) -> bool:
        return all(c.coverage_status == COMPLETE for c in self.cities)


def classify_freshness(age: timedelta, interval_seconds: int = DEFAULT_INTERVAL_SECONDS) -> str:
    seconds = age.total_seconds()
    if seconds <= FRESH_FACTOR * interval_seconds:
        return FRESH
    if seconds <= DELAYED_FACTOR * interval_seconds:
        return DELAYED
    return STALE


def dense_rank_desc(values: Mapping[int, int]) -> dict[int, int]:
    """DENSE_RANK() OVER (ORDER BY value DESC): ties share a rank."""
    order = {v: i + 1 for i, v in enumerate(sorted(set(values.values()), reverse=True))}
    return {key: order[v] for key, v in values.items()}


def _city(row: Mapping[str, Any], reference_hour: datetime, threshold: Optional[float],
          warnings: list[str]) -> CityHeat:
    name = str(row.get("city_name") or row["city_id"])
    readings = int(row.get("available_hours") or 0)
    if not 0 <= readings <= EXPECTED_HOURS:
        raise HeatContractError(f"{name}: available_hours={readings} outside 0..24")
    if row.get("coverage_complete") is not None and bool(row["coverage_complete"]) != (readings == 24):
        raise HeatContractError(f"{name}: coverage_complete disagrees with available_hours={readings}")

    hot = row.get("hot_hours")
    first = row.get("first_exceedance")
    max_value = _number(f"{name}.max_temperature", row.get("max_temperature"))
    end = reference_hour + WINDOW

    if readings == EXPECTED_HOURS and threshold is not None:
        if hot is None:
            raise HeatContractError(f"{name}: complete coverage but hot_hours is NULL")
        hot = int(hot)
        if not 0 <= hot <= EXPECTED_HOURS:
            raise HeatContractError(f"{name}: hot_hours={hot} outside 0..24")
        if (hot == 0) != (first is None):
            raise HeatContractError(f"{name}: hot_hours={hot} but first_exceedance={first!r}")
        if first is not None and not (reference_hour < _aware(f"{name}.first_exceedance", first) <= end):
            raise HeatContractError(f"{name}: first_exceedance {first} outside the 24-hour window")
        if max_value is not None and (max_value > threshold) != (hot > 0):
            raise HeatContractError(
                f"{name}: max={max_value} vs threshold={threshold} disagrees with hot_hours={hot}")
        status, partial_exceeds = COMPLETE, False
    else:
        if hot is not None or first is not None:
            warnings.append(f"{name}: hot_hours/first_exceedance returned without full coverage "
                            "and threshold; ignored (NULL policy).")
        hot, first = None, None
        if threshold is None:
            status = NO_THRESHOLD
        else:
            status = NO_DATA if readings == 0 else INCOMPLETE
        partial_exceeds = (threshold is not None and readings < EXPECTED_HOURS
                           and max_value is not None and max_value > threshold)

    rank = row.get("city_rank")
    return CityHeat(
        city_id=int(row["city_id"]), city_name=name, readings=readings,
        coverage_status=status, hot_hours=hot, first_exceedance_utc=first,
        max_available_c=max_value, max_is_partial=readings < EXPECTED_HOURS,
        partial_exceeds=partial_exceeds, rank=None if rank is None else int(rank),
    )


def build_heat_view(
    selected_run: Mapping[str, Any],
    summary_rows: Iterable[Mapping[str, Any]],
    weather_rows: Iterable[Mapping[str, Any]],
    now_utc: datetime,
    interval_seconds: int = DEFAULT_INTERVAL_SECONDS,
) -> HeatView:
    _aware("now_utc", now_utc)
    status = selected_run.get("status")
    if status not in PUBLISHED_STATUSES:
        raise HeatContractError(f"run status {status!r} is not a published forecast")
    run_id = str(selected_run["run_id"])
    reference_hour = _aware("reference_hour", selected_run.get("reference_hour"))
    published_at = _aware("published_at", selected_run.get("published_at"))
    if (reference_hour.minute, reference_hour.second, reference_hour.microsecond) != (0, 0, 0):
        raise HeatContractError(f"reference_hour is not an exact hour: {reference_hour}")

    rows = list(summary_rows)
    warnings: list[str] = []
    thresholds = set()
    for row in rows:
        if str(row.get("run_id")) != run_id:
            raise HeatContractError(
                f"v_city_summary row is for run {row.get('run_id')}, selected run is {run_id}")
        if row.get("reference_hour") is not None and row["reference_hour"] != reference_hour:
            raise HeatContractError("v_city_summary reference_hour differs from the selected run")
        thresholds.add(_number("threshold_c", row.get("threshold_c")))
    if len(thresholds) > 1:
        raise HeatContractError(f"more than one threshold in one run: {sorted(map(str, thresholds))}")
    threshold = thresholds.pop() if thresholds else None
    if rows and threshold is None:
        warnings.append("The run has no numeric alert_threshold_c in its config_snapshot; "
                        "heat hours cannot be computed for this run.")

    by_id: dict[int, CityHeat] = {}
    for row in rows:
        city = _city(row, reference_hour, threshold, warnings)
        if city.city_id not in EXPECTED_CITY_IDS:
            warnings.append(f"{city.city_name}: unexpected city_id {city.city_id}; ignored.")
            continue
        if city.city_id in by_id:
            raise HeatContractError(f"{city.city_name}: duplicate summary row")
        by_id[city.city_id] = city
    for city_id in EXPECTED_CITY_IDS:
        if city_id not in by_id:
            warnings.append(f"city {city_id}: no summary row; shown as no data, not 0.")
            by_id[city_id] = CityHeat(city_id, str(city_id), 0,
                                      NO_THRESHOLD if threshold is None else NO_DATA,
                                      None, None, None, True, False, None)

    cities = [by_id[c] for c in EXPECTED_CITY_IDS]
    rank_available = threshold is not None and all(c.coverage_status == COMPLETE for c in cities)
    if rank_available:
        expected = dense_rank_desc({c.city_id: c.hot_hours for c in cities})
        got = {c.city_id: c.rank for c in cities}
        if got != expected:
            raise HeatContractError(f"city_rank {got} differs from DENSE_RANK of hot_hours {expected}")
        cities.sort(key=lambda c: (c.rank, c.first_exceedance_utc or reference_hour + WINDOW, c.city_id))
    elif any(c.rank is not None for c in cities):
        raise HeatContractError("city_rank returned although not all four cities are comparable")

    retrieved = [_aware("retrieved_at", r["retrieved_at"]) for r in weather_rows
                 if r.get("retrieved_at") is not None]
    last_retrieved = max(retrieved) if retrieved else published_at
    age = now_utc - last_retrieved
    if age < timedelta(0):
        warnings.append("Last retrieval time is after the current clock; age shown as 0.")
        age = timedelta(0)

    return HeatView(
        run_id=run_id, run_status=status, reference_hour=reference_hour, threshold_c=threshold,
        cities=tuple(cities), rank_available=rank_available,
        freshness_status=classify_freshness(age, interval_seconds), freshness_age=age,
        last_retrieved_utc=last_retrieved, warnings=tuple(warnings),
    )


# --------------------------------------------------------------------------
# Hourly city rank (B06 v_hourly_analytics) for one hour and one variable.
# --------------------------------------------------------------------------

FORECAST_HOURS = 48
CITY_COUNT = len(EXPECTED_CITY_IDS)


@dataclass(frozen=True)
class HourRank:
    valid_at: datetime
    cities_present: int
    values: dict  # city_id -> value (missing city absent)
    ranks: dict   # city_id -> rank, empty when the hour is not complete

    @property
    def complete(self) -> bool:
        return self.cities_present == CITY_COUNT


def build_hourly_ranks(
    selected_run: Mapping[str, Any],
    hourly_rows: Iterable[Mapping[str, Any]],
    variable_id: int,
) -> tuple[HourRank, ...]:
    """Check v_hourly_analytics ranks for one variable, hour by hour.

    Rank is shown only when all four cities have a reading for that hour and
    variable; it must equal DENSE_RANK() by value DESC. Hours with no row at
    all appear with 0 cities instead of disappearing.
    """
    run_id = str(selected_run["run_id"])
    reference_hour = _aware("reference_hour", selected_run.get("reference_hour"))
    by_hour: dict[datetime, dict[int, Mapping[str, Any]]] = {}
    for row in hourly_rows:
        if str(row.get("run_id")) != run_id:
            raise HeatContractError(
                f"v_hourly_analytics row is for run {row.get('run_id')}, selected run is {run_id}")
        if int(row["variable_id"]) != variable_id:
            continue
        valid_at = _aware("valid_at", row["valid_at"])
        city_id = int(row["city_id"])
        if city_id not in EXPECTED_CITY_IDS:
            raise HeatContractError(f"unexpected city_id {city_id} in v_hourly_analytics")
        hour = by_hour.setdefault(valid_at, {})
        if city_id in hour:
            raise HeatContractError(f"duplicate hourly row for city {city_id} at {valid_at}")
        hour[city_id] = row

    hours = []
    for offset in range(FORECAST_HOURS):
        valid_at = reference_hour + timedelta(hours=offset)
        rows = by_hour.pop(valid_at, {})
        present = len(rows)
        values = {cid: _number("value", r["value"]) for cid, r in rows.items()}
        for cid, r in rows.items():
            coverage = r.get("ranking_coverage")
            if coverage is not None and int(coverage) != present:
                raise HeatContractError(
                    f"ranking_coverage={coverage} but {present} cities at {valid_at.isoformat()}")
            flag = r.get("ranking_complete")
            if flag is not None and bool(flag) != (present == CITY_COUNT):
                raise HeatContractError(f"ranking_complete disagrees with coverage at {valid_at.isoformat()}")
        got = {cid: r.get("city_rank") for cid, r in rows.items()}
        if present == CITY_COUNT:
            expected = dense_rank_desc(values)
            if {cid: (None if v is None else int(v)) for cid, v in got.items()} != expected:
                raise HeatContractError(
                    f"city_rank {got} differs from DENSE_RANK {expected} at {valid_at.isoformat()}")
            ranks = expected
        else:
            if any(v is not None for v in got.values()):
                raise HeatContractError(
                    f"city_rank shown with only {present} cities at {valid_at.isoformat()}")
            ranks = {}
        hours.append(HourRank(valid_at, present, values, ranks))
    if by_hour:
        first = min(by_hour)
        raise HeatContractError(f"hourly row outside the 48-hour window: {first.isoformat()}")
    return tuple(hours)


# --------------------------------------------------------------------------
# Publication coverage: counters of the run vs. cells in the snapshot.
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class VariableCoverage:
    variable_id: int
    variable_name: str
    cells: int
    expected: int
    missing: tuple  # ((city_name, valid_at), ...)


@dataclass(frozen=True)
class PublicationCoverage:
    status: str
    expected_cells: Optional[int]
    accepted_cells: Optional[int]
    rejected_cells: Optional[int]
    snapshot_cells: int
    variables: tuple[VariableCoverage, ...]
    warnings: tuple[str, ...]


VARIABLE_NAMES = {1: "temperature_2m", 2: "relative_humidity_2m", 3: "apparent_temperature"}
CITY_NAMES = {104515: "Makkah", 105343: "Jeddah", 108410: "Riyadh", 110336: "Dammam"}


def build_publication_coverage(
    selected_run: Mapping[str, Any],
    weather_rows: Iterable[Mapping[str, Any]],
) -> PublicationCoverage:
    """Compare the run counters with the cells the snapshot actually holds."""
    reference_hour = _aware("reference_hour", selected_run.get("reference_hour"))
    rows = list(weather_rows)
    present: dict[int, set] = {vid: set() for vid in VARIABLE_NAMES}
    names = dict(CITY_NAMES)
    for row in rows:
        vid = int(row["variable_id"])
        if vid not in present:
            raise HeatContractError(f"unexpected variable_id {vid}")
        cid = int(row["city_id"])
        names[cid] = str(row.get("city_name") or names.get(cid, cid))
        present[vid].add((cid, _aware("valid_at", row["valid_at"])))

    grid = [(cid, reference_hour + timedelta(hours=h))
            for cid in EXPECTED_CITY_IDS for h in range(FORECAST_HOURS)]
    variables = []
    for vid, name in VARIABLE_NAMES.items():
        missing = tuple((names[cid], at) for cid, at in grid if (cid, at) not in present[vid])
        variables.append(VariableCoverage(vid, name, len(present[vid]), len(grid), missing))

    def counter(key):
        value = selected_run.get(key)
        return None if value is None else int(value)

    expected, accepted, rejected = (counter("expected_cells"), counter("accepted_cells"),
                                    counter("rejected_cells"))
    warnings = []
    if accepted is not None and accepted != len(rows):
        warnings.append(f"Run counter accepted_cells={accepted} but the snapshot holds {len(rows)} cells.")
    if None not in (expected, accepted, rejected) and expected != accepted + rejected:
        warnings.append(f"expected_cells={expected} is not accepted + rejected ({accepted} + {rejected}).")
    total_missing = sum(len(v.missing) for v in variables)
    if rejected is not None and total_missing != rejected:
        warnings.append(f"{total_missing} cells are missing from the snapshot but rejected_cells={rejected}.")
    return PublicationCoverage(str(selected_run.get("status")), expected, accepted, rejected,
                               len(rows), tuple(variables), tuple(warnings))


def to_display_time(value: Optional[datetime]) -> str:
    if value is None:
        return "—"
    return value.astimezone(DISPLAY_TZ).strftime("%Y-%m-%d %I:%M %p")


def format_age(age: timedelta) -> str:
    minutes = int(age.total_seconds() // 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"
