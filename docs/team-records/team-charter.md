# Saudi Weather Monitor — Team Charter

This charter records the project scope, the work assigned to each team member, and the way the team coordinates and reviews that work. All four members contributed to defining the project tasks. Alaa Marshad coordinates the charter task (F01), and Amal Mustafa reviews its deliverables. The team's internal target for completing F01 and its review was Friday, 20 November 2026 at 10:30 a.m. Saudi Arabia time.

## Project objective and scope

Which of Makkah, Jeddah, Riyadh, and Dammam has the most forecast hours above the project's temperature threshold in the 24 hours after the stored reference time? When is the first exceedance, and is the comparison based on complete, up-to-date data?

The team plans to use free, secure, open-source tools and free access to the data APIs.

- **Data generation and collection** — The project uses free access to Open-Meteo's Forecast and Geocoding services. Forecast supplies weather predictions, and Geocoding verifies the city locations during initial setup. The project documents how the data is generated, how often it is updated, request limits, and issues that affect traceability. A Python collector will run locally in Docker through WSL2 on Amal's Windows computer. Each hourly collection covers 48 forecast hours for temperature, relative humidity, and apparent temperature.
- **Storage and transformation** — Raw JSON responses will be stored locally. Four linked PostgreSQL tables, foreign keys, and an entity-relationship diagram support structured storage. The pipeline will unpack nested JSON, validate readings, quarantine rejected values, link records to city and variable identifiers, and update forecasts without creating duplicates when the same batch is processed again.
- **Serving** — A Streamlit dashboard will read from PostgreSQL and display temperature and humidity charts, city and time filters, threshold exceedances, data freshness and completeness, and source traces for displayed values.
- **Report and demonstration** — The engineering report will cover the architecture, all four data engineering stages, database relationships, data quality, data provenance, tools, and collaboration records. The appendix will include Python code, SQL, validation rules, and API requests. All four members will participate in a 15-minute presentation and live demonstration covering collection, transformation, database updates, and dashboard interaction.

The scope covers the four named cities and the three specified variables. Additional data sources, weather model training, official alerts or external notifications, cloud hosting, and workflow orchestration platforms such as Airflow are outside the project scope. The heat threshold is an educational indicator. Its value and rationale will be documented in the project configuration.

## Team responsibilities and code review

| Team member | Primary responsibilities | Code reviewer |
| --- | --- | --- |
| Amal Mustafa | Document weather sources, build the collector and raw archive, and set up local Docker operation | Wasan Majed |
| Shaden Abdlgader | Design database tables and relationships, implement transformations and updates, write analytical queries, and trace field sources | Amal Mustafa |
| Wasan Majed | Define validation rules, quarantine invalid values, prepare tests, and document the results | Alaa Marshad |
| Alaa Marshad | Design and implement the weather dashboard, connect it to the database, coordinate integration, and prepare the presentation | Shaden Abdlgader |

## Team collaboration

The team communicates in a WhatsApp group, meets periodically on Google Meet, and shares files through OneDrive. Each member helps define at least one practical task, including its deliverable and how it will be verified. All four members participate across design, implementation, testing, integration, and documentation. Collaboration records capture contributions and the evidence supporting them.

The team records shared decisions, their rationale, and affected tasks. When a problem arises, the task owner informs the affected teammates and records its impact, who is following up, and the action taken. Each member reviews a teammate's code. The review record captures the change reviewed, findings, fixes, and the result. Each member prepares to explain the complete system and answer questions across project areas during the discussion.

## Project phases and rotating coordination

Coordination includes monitoring progress, addressing blockers with the relevant teammates, and recording decisions. For example, during Phase 2, Alaa coordinates data collection, Amal writes the collection code, and Wasan reviews it.

| Phase | Internal dates in November 2026 | Sources and collection | Storage | Quality and transformation | Dashboard and integration |
| --- | --- | --- | --- | --- | --- |
| 1. Prepare the charter, local environment, database design, and dashboard design | 20 November | Amal | Shaden | Wasan | Alaa |
| 2. Build data collection, validation, and storage | 21–23 November | Alaa | Amal | Shaden | Wasan |
| 3. Analyze and display the data and trace it to its sources | 23–25 November | Wasan | Alaa | Amal | Shaden |
| 4. Prepare the submission and rehearse the presentation and discussion | 25–27 November | Shaden | Wasan | Alaa | Amal |

The team scheduled two rehearsals and a practice Q&A among its four members on 26 November between 4:30 and 8:30 p.m. It plans to have the package ready by noon on 27 November and to upload it by 6:00 p.m., with time for checks and corrections between those targets. All times are internal team targets in Saudi Arabia time.

## Collaboration records for the report

| Record | Information captured |
| --- | --- |
| Task tracker | Task, deliverable, initiator, owner, reviewer, phase, target date, status, and evidence reference |
| Leadership log | Phase, project area, coordinator, work or decision led, date, and supporting evidence |
| Contribution matrix | Each member's work in design, code, testing, integration, or documentation, including tasks initiated, code reviewed, and links to changes, results, or reviews |
| Decision log and risk register | Decisions and blockers, their impact, the person responsible for follow-up, the action taken, and the outcome |

Phase completion is verified against deliverables and evidence. The report and presentation will show the number of verified phases out of four, the response to project risks, and the number of achieved goals with supporting evidence.

## Success criteria and planned evidence

The team approved the assignments below. The evidence listed is planned.

| Project goal | Lead | Success criterion | Planned evidence |
| --- | --- | --- | --- |
| Verify city identities (G1) | Amal | The city table contains Makkah, Jeddah, Riyadh, and Dammam, with no airport results | City initialization test and record of selected identifiers |
| Verify forecast collection completeness (G2) | Amal | A valid run produces 192 city-hour records and 576 values without quarantine | Valid-batch test and run record |
| Prevent duplicate forecast records (G3) | Shaden | Reprocessing the same batch leaves row counts and forecast values unchanged | Replay test and before-and-after database comparison |
| Update forecasts correctly (G4) | Shaden | A changed forecast value is updated. An unchanged value from a new batch updates its last-seen record | Tests for a changed value and for a new batch with the same values |
| Preserve publication integrity (G5) | Shaden | Source, response, or database failure leaves the previous batch consistent and prevents partial publication of the new batch | Tests for invalid responses, rollback, and consistent reads during publication |
| Quarantine invalid readings (G6) | Wasan | An invalid humidity reading is quarantined and appears as missing in the new batch | Invalid-reading test, quarantine record, and database query |
| Verify the weather dashboard (G7) | Alaa | The database-backed dashboard displays two charts, two filters, threshold exceedances, and indicators for freshness and coverage | Dashboard demonstration, SQL comparison, and a trace to the raw source |
| Cover course assessment criteria (G8) | Alaa, with the team | Each report and presentation criterion has a deliverable and reviewable evidence | Rubric coverage matrix and evidence index |
| Document team contributions (G9) | Alaa, with the team | Each member has documented contributions, has helped define a task and reviewed a teammate's code, and can explain the project | Contribution matrix, task and review logs, leadership log, and rehearsal record |

## Charter approval

All four team members approved the charter during a Google Meet meeting on Thursday, 19 November 2026 at 6:44 p.m. Saudi Arabia time. The approval is recorded in the [decision log](decisions.md).
