
# Fixture Manifest — C01

## 1. Purpose
Fixture directory: tests/fixtures/generated/
This manifest documents the test fixtures created for the Saudi Weather Monitor project under task C01.

All current fixtures are generated synthetic test data. They are not captured from the live Open-Meteo API.

## 2. Common baseline

| Property | Expected value |
|---|---|
| Classification | generated |
| Source | synthetic_test_data |
| is_test | true |
| Anchor UTC | 2026-01-01T00:00:00Z |
| Cities | 4 |
| Hours per city | 48 |
| City-hour pairs | 192 |
| Variables per city-hour | 3 |
| Expected readings | 576 |

### Cities

| City | City ID |
|---|---|
| Makkah | 104515 |
| Jeddah | 105343 |
| Riyadh | 108410 |
| Dammam | 110336 |

### Variables and units

| Variable | Unit |
|---|---|
| temperature_2m | °C |
| relative_humidity_2m | % |
| apparent_temperature | °C |

## 3. Fixture inventory

| Fixture file | Test case ID | Classification | Scenario | Expected result |
|---|---|---|---|---|
| baseline.json | T01 | generated | Complete valid baseline | 576 accepted readings, 0 rejected |
| revision.json | T03 | generated | One temperature value changed by +2°C | 0 inserted, 1 changed, 575 unchanged |
| humidity-150.json | T06 | generated | Relative humidity is 150% | 575 accepted, 1 quarantined, error code: humidity_out_of_range |
| null-value.json | T06 | generated | One individual reading is null | 575 accepted, 1 quarantined, status published_with_quarantine |
| wrong-units.json | T07 | generated | Incorrect forecast unit | Status failed; no new publication; previous successful publication remains available |
| missing-array.json | T07 | generated | Required hourly array is missing | Status failed; no new publication; previous successful publication remains available |
| timestamp-gap.json | T07 | generated | Forecast timestamps contain a gap | Status failed; no new publication; previous successful publication remains available |

## 4. Expected behavior

### Baseline

- Four cities.
- Forty-eight hourly timestamps per city.
- Three variables per timestamp.
- Expected total: 576 readings.
- No rejected readings.

### Revision

- One temperature value changes by +2°C.
- No new readings are inserted.
- One reading is changed.
- 575 readings remain unchanged.

### Invalid individual values

An invalid individual reading must be quarantined.

Other valid readings may still be published when the envelope is structurally valid.

The humidity-150 fixture must produce the error code humidity_out_of_range.
- Both humidity-150.json and null-value.json must produce 575 accepted readings, 1 quarantined reading, and status published_with_quarantine.
### Invalid forecast envelopes

- Wrong units, missing required arrays, or an incorrect timestamp sequence must result in status failed.
- No new publication is created, and the previous successful publication remains available.
- The missing-array.json fixture contains 528 actual values.
- The timestamp-gap.json fixture contains 573 actual values.
- The cycle must not publish partial data from an invalid envelope.
## 5. Source classification

All seven files currently listed in this manifest are generated synthetic fixtures.

No captured Open-Meteo response is included in this fixture set.

## 6. Review

Reviewer: Alaa Marshad

Review status: Reviewed

The reviewer has reviewed the fixture classifications and expected results.