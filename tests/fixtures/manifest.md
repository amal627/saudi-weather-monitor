Fixture Manifest — C01

1\. Purpose



This manifest documents the test fixtures created for the Saudi Weather Monitor project under task C01.



All current fixtures are generated synthetic test data. They are not captured from the live Open-Meteo API.



2\. Common baseline

Property	Expected value

Classification	generated

Source	synthetic\_test\_data

is\_test	true

Anchor UTC	2026-01-01T00:00:00Z

Cities	4

Hours per city	48

City-hour pairs	192

Variables per city-hour	3

Expected readings	576

Cities

City	City ID

Makkah	104515

Jeddah	105343

Riyadh	108410

Dammam	110336

Variables and units

Variable	Unit

temperature\_2m	°C

relative\_humidity\_2m	%

apparent\_temperature	°C

3\. Fixture inventory

Fixture file	Classification	Scenario	Expected result

baseline.json	generated	Complete valid baseline	576 accepted readings, 0 rejected

humidity-150.json	generated	Relative humidity is 150%	575 accepted, 1 quarantined, error code: humidity\_out\_of\_range

null-value.json	generated	One individual reading is null	Reading is rejected and quarantined; exact error code remains to be confirmed

wrong-units.json	generated	Incorrect forecast unit	Envelope validation fails; no publication

missing-array.json	generated	Required hourly array is missing	Envelope validation fails; no publication

timestamp-gap.json	generated	Forecast timestamps contain a gap	Envelope validation fails; no publication

4\. Expected behavior

Baseline

Four cities.

Forty-eight hourly timestamps per city.

Three variables per timestamp.

Expected total: 576 readings.

No rejected readings.

Invalid individual values

An invalid individual reading must be quarantined.

Other valid readings may still be published when the envelope is structurally valid.

The humidity-150 fixture must produce the error code humidity\_out\_of\_range.

Invalid forecast envelopes

Wrong units, missing required arrays, or an incorrect timestamp window must cause envelope validation to fail.

The cycle must not publish partial data from an invalid envelope.

5\. Source classification



All six files currently listed in this manifest are generated synthetic fixtures.



No captured Open-Meteo response is included in this fixture set.



6\. Pending item



The revision scenario has not yet been added as a separate fixture file. Its expected behavior must be confirmed before creating that fixture.



7\. Review



Reviewer: Amal Mustafa



Review status: Pending



The reviewer should verify the fixture classifications and expected results against the approved contracts and decisions before implementation.

