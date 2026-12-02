"""Acceptance tests for the additional normalized-batch Pandera gate."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pandas as pd
import pandera.errors
import pytest

from weather_project.pandera_contract import cells_frame, normalized_schema

ANCHOR = datetime(2026, 1, 1, tzinfo=timezone.utc)


def frame():
    return cells_frame([
        SimpleNamespace(city_id=city, variable_id=variable,
            valid_at_utc=ANCHOR + timedelta(hours=h), value=50.0 if variable == 2 else 30.0,
            unit="%" if variable == 2 else "°C", run_id="review-1")
        for city in [104515, 105343, 108410, 110336]
        for variable in [1, 2, 3] for h in range(48)
    ])


def validate(data):
    return normalized_schema("review-1", ANCHOR).validate(data, lazy=True)


def test_accepts_complete_576_cells():
    assert len(validate(frame())) == 576


def test_accepts_575_cells_after_individual_quarantine():
    assert len(validate(frame().drop(index=48))) == 575


def test_rejects_duplicate_business_key():
    f = frame()
    with pytest.raises(pandera.errors.SchemaErrors):
        validate(pd.concat([f, f.iloc[[0]]], ignore_index=True))


@pytest.mark.parametrize("column,index,value", [
    ("value", 48, 150.0), ("value", 0, float("inf")),
    ("unit", 48, "°C"), ("run_id", 0, "other-run"),
    ("city_id", 0, 999), ("variable_id", 0, 99),
    ("valid_at_utc", 0, ANCHOR + timedelta(minutes=1)),
    ("valid_at_utc", 0, ANCHOR + timedelta(hours=48)),
])
def test_rejects_bad_batch_cells(column, index, value):
    f = frame()
    f.loc[index, column] = value
    with pytest.raises(pandera.errors.SchemaErrors):
        validate(f)


def test_rejects_unexpected_column():
    f = frame().assign(unexpected=1)
    with pytest.raises(pandera.errors.SchemaErrors):
        validate(f)
