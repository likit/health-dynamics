# Reproducibility Runbook

This project rebuilds its local SQLite database and derived analytics tables from raw Excel workbooks. Use this runbook whenever you need a clean, reproducible load of the dashboard data.

## Scope

This protocol covers:

- loading raw workbooks into `health_dynamics.db`
- generating derived trajectory, archetype, forecast, and data-quality tables
- starting the Flask dashboard after the database has been rebuilt

It does not cover the separate PostgreSQL warehouse initializer in `create_database_structure.py`.

## Inputs

- Raw workbook folder: `data/raw/MUMT/`
- Expected workbook pattern: `.xlsx`
- Ignore temporary Excel lock files such as `~$เทคนิค_2565.xlsx`

## Environment

- Python virtual environment: `.venv`
- App database: `health_dynamics.db`
- Dependencies: `requirements.txt`

## Execution Order

Run the pipeline from the repository root.

1. Load each workbook into SQLite.

```bash
.venv/bin/python etl/load_checkup_data.py "data/raw/MUMT/เทคนิค_2565.xlsx"
.venv/bin/python etl/load_checkup_data.py "data/raw/MUMT/เทคนิค_2566.xlsx"
.venv/bin/python etl/load_checkup_data.py "data/raw/MUMT/เทคนิค_2567.xlsx"
.venv/bin/python etl/load_checkup_data.py "data/raw/MUMT/เทคนิค_2568.xlsx"
.venv/bin/python etl/load_checkup_data.py "data/raw/MUMT/เทคนิค_2569.xlsx"
```

2. Build longitudinal trajectories.

```bash
.venv/bin/python analytics/trajectory.py
```

3. Build trajectory archetypes.

```bash
.venv/bin/python analytics/trajectory_archetypes.py
```

4. Build population forecasts.

```bash
.venv/bin/python analytics/markov_forecast.py
```

5. Build data-quality checks.

```bash
.venv/bin/python analytics/data_quality.py
```

6. Start the dashboard.

```bash
.venv/bin/python run.py
```

## What Each Step Produces

- `etl/load_checkup_data.py`
  - populates `dim_person`
  - populates `dim_date`
  - populates `dim_measure`
  - populates `fact_person_checkup_snapshot`
  - populates `fact_checkup_measurement`
- `analytics/trajectory.py`
  - populates `fact_health_trajectory`
- `analytics/trajectory_archetypes.py`
  - populates `fact_health_archetype`
- `analytics/markov_forecast.py`
  - populates `fact_population_forecast`
- `analytics/data_quality.py`
  - populates `fact_data_quality`

The executive brief and exploration brief tables are created on demand when the dashboard is visited.

## Validation Checks

After running the pipeline, confirm the annual coverage and derived tables:

```bash
sqlite3 health_dynamics.db "select checkup_year, count(*) from dim_date group by checkup_year order by checkup_year;"
sqlite3 health_dynamics.db "select count(*) from fact_health_trajectory;"
sqlite3 health_dynamics.db "select count(*) from fact_health_archetype;"
sqlite3 health_dynamics.db "select count(*) from fact_population_forecast;"
sqlite3 health_dynamics.db "select count(*) from fact_data_quality;"
```

If the dashboard brief does not appear, check whether `fact_health_trajectory` is populated. The executive brief depends on trajectories and matched cohort evidence, not just raw snapshots.

## Reset Behavior

Deleting `health_dynamics.db` removes:

- imported raw data
- derived analytics tables
- saved executive and exploration briefs

After deleting the file, rerun the full execution order above.
