# Report figures and recorded data

The architecture and ER diagrams describe the implemented local pipeline and
the schema in `sql/001_schema.sql` plus `sql/migrations/002_city_provenance.sql`.
The report retains the original application screenshots as execution evidence.

The forecast illustration reads the four original Run 34 responses under
[the production archive](../../verification-2026-12-03/production-archive/).
Their SHA-256 values must match `manifests/forecast-34.json` before plotting.
[The plotted values](run34-forecast-values.csv) contain 192 city/hour rows and
576 variable values. Lines join recorded hourly points without smoothing.
The x-axis uses Asia/Riyadh (UTC+3), covering 3-4 December 2026. The shaded
heat-analysis interval includes validity hours 1-24 after the reference hour;
the full forecast has hourly positions 0-47. These are model forecasts recorded
at execution time. They are not ground-station measurements or a new forecast.

The lineage illustration uses the recorded
[production trace](../../verification-2026-12-03/production-trace-run34.json).
Its Makkah temperature is 21.5 degrees Celsius. The first-seen and last-changed
run is 2; the last-seen run is 34. Source hashes establish byte identity rather
than independent forecast accuracy.

SVG and PDF versions provide scalable artwork. PNG files are the high-resolution
report illustrations. Teal and muted gold follow the supplied university visual
identity; blue and red-brown distinguish additional city series, with different
line patterns for grayscale readability.

## Reproduce the illustrations

From the repository root, in a separate Python environment:

```bash
python -m venv .venv-figures
source .venv-figures/bin/activate
python -m pip install matplotlib==3.11.2 numpy==2.3.5
python docs/submission/figures/build_figures.py
```

For Windows PowerShell, activate with
`.\.venv-figures\Scripts\Activate.ps1` instead of the `source` command.
Figure authoring dependencies are separate from the application's pinned
runtime dependencies. Rebuilding the figures does not collect new weather or
write to the database.

- [Architecture](architecture.svg)
- [ER model](er-model.svg)
- [48-hour forecast profile](forecast-profile.svg)
- [One-value lineage](value-lineage.svg)
- [Source hashes and numerical checks](figure-data-verification.json)
