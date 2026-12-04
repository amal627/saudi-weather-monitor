# Saudi Weather Monitor — F03 Decision and Review Record

**Record date:** 21 November 2026  
**Approved specification:** Data and Interface Specifications, version 1.0 (original package: `contracts.md`)  
**Approved variable mapping:** Weather variables (original package: `../config/variables.json`)

## Team decisions

| Topic | Decision |
| --- | --- |
| Reading format | Each row holds one reading for one city, one forecast hour, and one variable. A complete 48-hour collection for the four cities contains 192 city-hour pairs and 576 readings. |
| Time | The four cities share the same UTC reference hour. Forecast times use UTC in storage and Saudi Arabia time in the dashboard. |
| Weather variables | The team uses air temperature, relative humidity, and apparent temperature, with the source field names, units, and IDs defined in the variable mapping. |
| Validation and publication | Invalid individual readings are quarantined when the response structure is valid. A structural or database failure leaves the last successful publication available. |
| Dashboard | Charts and metrics read the latest published forecast from one consistent snapshot. A heat result is marked incomplete when the 24-hour temperature window lacks a required reading. |
| Source scope | The project joins the Open-Meteo forecast and geocoding datasets. They are identified as two datasets from one provider. |

## Review and approval

The project team approved version 1.0 after reviewing the collection, storage, validation, and dashboard interfaces and the handoffs between them.

| Team member | Review responsibility |
| --- | --- |
| Shaden Abdlgader | Task lead, database structure, and publication |
| Amal Mustafa | Task reviewer and collection interface |
| Wasan Majed | Validation and handling of invalid readings |
| Alaa Marshad | Dashboard fields, coverage, and display behavior |

Version 1.0 is the team’s baseline for the implementation tasks. Any later change to a shared field or interface is recorded as a new project decision.
