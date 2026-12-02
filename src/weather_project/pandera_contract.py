"""Validate the normalized batch with Pandera before relational publication.

Pydantic retains responsibility for individual-cell rejection and quarantine.
This additional dataframe contract checks the accepted batch as a whole.
"""
from datetime import timedelta

import numpy as np
import pandas as pd
import pandera.pandas as pa

CITY_IDS = {104515, 105343, 108410, 110336}


def normalized_schema(run_id, reference_hour):
    """Return a strict contract for the accepted part of one acquisition."""
    end = reference_hour + timedelta(hours=48)
    return pa.DataFrameSchema(
        {
            "city_id": pa.Column("int64", pa.Check.isin(CITY_IDS)),
            "variable_id": pa.Column("int64", pa.Check.isin([1, 2, 3])),
            "valid_at_utc": pa.Column(
                pd.DatetimeTZDtype(unit="ns", tz="UTC"),
                checks=[
                    pa.Check(lambda s: (s >= reference_hour) & (s < end), name="window"),
                    pa.Check(lambda s: s.eq(s.dt.floor("h")), name="exact_hour"),
                ],
            ),
            "value": pa.Column("float64", pa.Check(np.isfinite, name="finite")),
            "unit": pa.Column(object, pa.Check.isin(["%", "°C"])),
            "run_id": pa.Column(object, pa.Check.eq(str(run_id))),
        },
        checks=[
            pa.Check(
                lambda f: (f.variable_id.ne(2) | f.value.between(0, 100)),
                name="humidity_range",
            ),
            pa.Check(
                lambda f: f.unit.eq(f.variable_id.map({1: "°C", 2: "%", 3: "°C"})),
                name="variable_unit",
            ),
        ],
        unique=["city_id", "variable_id", "valid_at_utc"],
        strict=True,
        coerce=False,
        name="accepted_forecast_cells",
    )


def cells_frame(cells):
    """Build typed columns from values already accepted by Pydantic."""
    cells = list(cells)
    return pd.DataFrame({
        "city_id": pd.Series([c.city_id for c in cells], dtype="int64"),
        "variable_id": pd.Series([c.variable_id for c in cells], dtype="int64"),
        "valid_at_utc": pd.Series(
            [c.valid_at_utc for c in cells], dtype="datetime64[ns, UTC]"
        ),
        "value": pd.Series([c.value for c in cells], dtype="float64"),
        "unit": pd.Series([c.unit for c in cells], dtype=object),
        "run_id": pd.Series([c.run_id for c in cells], dtype=object),
    })


def validate_normalized_cells(cells, *, run_id, reference_hour):
    """Raise SchemaErrors on a batch contract failure before database writes."""
    frame = cells_frame(cells)
    return normalized_schema(run_id, reference_hour).validate(frame, lazy=True)
