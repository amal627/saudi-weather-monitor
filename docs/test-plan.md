\# C01 – Quality Plan and Test Fixtures



\## 1. Purpose

Prepare independent test fixtures with expected results before implementation.

The fixtures will verify data structure, validation rules, and failure handling.



\## 2. Baseline Fixture



The baseline fixture represents one complete test collection cycle.



\- Cities: 4

&#x20; - Makkah (104515)

&#x20; - Jeddah (105343)

&#x20; - Riyadh (108410)

&#x20; - Dammam (110336)

\- Forecast window: 48 hourly timestamps per city.

\- Variables: 3

&#x20; - temperature\_2m (°C)

&#x20; - relative\_humidity\_2m (%)

&#x20; - apparent\_temperature (°C)

\- Expected city-hour pairs: 192

\- Expected readings: 576

\- Relative humidity values: integers.

\- Test data: is\_test = true.

\- All cities use the same fixed UTC reference hour.

\- All timestamps must be one hour apart.



Expected result:

\- 576 accepted readings.

\- 0 rejected readings.

\- The fixture represents 192 city-hour pairs.



\## 3. Test Scenarios



\### T01 – Null Value

Input:

One individual reading has a null value.



Expected result:

\- Reject and quarantine the invalid reading.

\- Other valid readings remain eligible for publication.

\- The exact error code must follow the implementation error catalog.



\### T02 – Humidity Above Allowed Range

Input:

One relative humidity reading has the value 150%.



Expected result:

\- Reject and quarantine the reading.

\- Error code: humidity\_out\_of\_range.

\- 575 accepted readings.

\- 1 rejected reading.

\- Run status: published\_with\_quarantine.



\### T03 – Wrong Units

Input:

A forecast response contains an incorrect unit.



Expected result:

\- Treat the response as an envelope error.

\- Publish nothing from the failed cycle.

\- Preserve the previous successful publication.



\### T04 – Missing Array

Input:

A required hourly variable array is missing.



Expected result:

\- Treat the response as an envelope error.

\- Publish nothing from the failed cycle.

\- Preserve the previous successful publication.



\### T05 – Revision

Input:

A fixture with a different code revision is used.



Expected result:

\- Record the code revision in the run manifest.

\- Verify that the fixture and its expected result remain identifiable.

\- Any additional revision behavior must follow an approved team decision.



\### T06 – Timestamp Gap

Input:

The forecast timestamps contain a missing hour or an interval different from one hour.



Expected result:

\- Treat the response as an invalid forecast envelope.

\- Publish nothing from the failed cycle.

\- Preserve the previous successful publication.



\## 4. Fixture Classification



Fixtures must be classified as:



\- Generated: created specifically for controlled testing.

\- Captured source: preserved from an actual source response.



Generated fixtures and captured source responses must be stored separately.

Each fixture must identify its source, classification, test purpose, and expected result.



\## 5. Fixture Manifest



The fixture manifest must record:



\- Fixture name.

\- Source.

\- Classification.

\- Test scenario.

\- Test flag (is\_test = true).

\- Expected result.

\- Expected accepted and rejected counts, where applicable.



\## 6. Acceptance Criteria



\- The baseline fixture represents 4 cities and 48 hours.

\- The baseline contains 192 city-hour pairs.

\- The baseline contains 576 readings.

\- Every fixture has a known source and classification.

\- Expected results are documented before running implementation tests.

\- Test fixtures do not modify production data.

