from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import create_engine, distinct, func, inspect, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.models import DimDate, DimMeasure, FactCheckupMeasurement, FactPersonCheckupSnapshot

REQUIRED_TABLES = {
    DimDate.__tablename__,
    DimMeasure.__tablename__,
    FactCheckupMeasurement.__tablename__,
    FactPersonCheckupSnapshot.__tablename__,
}


@dataclass(frozen=True)
class DatasetInspectionResult:
    dataset_name: str
    dataset_type: str
    database_filename: str
    database_path: Path
    status: str
    error_message: str | None = None
    available_checkup_years: tuple[int, ...] = ()
    unique_participants: int | None = None
    health_check_records: int | None = None
    available_indicators: tuple[str, ...] = ()

    @property
    def is_available(self) -> bool:
        return self.status == "available"

    @property
    def is_unavailable(self) -> bool:
        return self.status == "unavailable"

    @property
    def is_error(self) -> bool:
        return self.status == "error"


def inspect_dataset(
    database_path: Path | str,
    *,
    dataset_name: str,
    dataset_type: str,
) -> DatasetInspectionResult:
    path = Path(database_path).expanduser().resolve()
    if not path.exists():
        return DatasetInspectionResult(
            dataset_name=dataset_name,
            dataset_type=dataset_type,
            database_filename=path.name,
            database_path=path,
            status="unavailable",
            error_message="Database file is unavailable.",
        )

    engine = _create_read_only_sqlite_engine(path)
    try:
        with engine.connect() as connection:
            inspector = inspect(connection)
            present_tables = set(inspector.get_table_names())
            missing_tables = sorted(REQUIRED_TABLES - present_tables)
            if missing_tables:
                return DatasetInspectionResult(
                    dataset_name=dataset_name,
                    dataset_type=dataset_type,
                    database_filename=path.name,
                    database_path=path,
                    status="error",
                    error_message=f"Database schema is incompatible. Missing tables: {', '.join(missing_tables)}.",
                )

        with Session(engine) as session:
            available_checkup_years = _load_available_checkup_years(session)
            unique_participants = _count_unique_participants(session)
            health_check_records = _count_health_check_records(session)
            available_indicators = _load_available_indicators(session)
    except (OSError, SQLAlchemyError, sqlite3.Error, ValueError) as exc:
        return DatasetInspectionResult(
            dataset_name=dataset_name,
            dataset_type=dataset_type,
            database_filename=path.name,
            database_path=path,
            status="error",
            error_message=f"Dataset inspection failed: {exc}",
        )
    finally:
        engine.dispose()

    return DatasetInspectionResult(
        dataset_name=dataset_name,
        dataset_type=dataset_type,
        database_filename=path.name,
        database_path=path,
        status="available",
        available_checkup_years=available_checkup_years,
        unique_participants=unique_participants,
        health_check_records=health_check_records,
        available_indicators=available_indicators,
    )


def _create_read_only_sqlite_engine(path: Path):
    sqlite_uri = f"file:{path.as_posix()}?mode=ro"

    def _connect():
        return sqlite3.connect(sqlite_uri, uri=True, check_same_thread=False)

    return create_engine("sqlite://", creator=_connect, poolclass=NullPool)


def _load_available_checkup_years(session: Session) -> tuple[int, ...]:
    snapshot_years = session.execute(
        select(DimDate.checkup_year)
        .select_from(FactPersonCheckupSnapshot)
        .join(DimDate, FactPersonCheckupSnapshot.date_key == DimDate.date_key)
        .distinct()
    ).scalars()
    measurement_years = session.execute(
        select(DimDate.checkup_year)
        .select_from(FactCheckupMeasurement)
        .join(DimDate, FactCheckupMeasurement.date_key == DimDate.date_key)
        .distinct()
    ).scalars()
    years = sorted({int(year) for year in snapshot_years if year is not None} | {int(year) for year in measurement_years if year is not None})
    return tuple(years)


def _count_unique_participants(session: Session) -> int:
    participant_ids = session.execute(
        select(FactPersonCheckupSnapshot.person_key).distinct()
    ).scalars().all()
    return len({int(person_key) for person_key in participant_ids if person_key is not None})


def _count_health_check_records(session: Session) -> int:
    distinct_records = session.execute(
        select(
            FactPersonCheckupSnapshot.person_key,
            FactPersonCheckupSnapshot.date_key,
        ).distinct()
    ).all()
    return len(distinct_records)


def _load_available_indicators(session: Session) -> tuple[str, ...]:
    indicators = session.execute(
        select(DimMeasure.measure_code)
        .select_from(FactCheckupMeasurement)
        .join(DimMeasure, FactCheckupMeasurement.measure_key == DimMeasure.measure_key)
        .distinct()
        .order_by(DimMeasure.measure_code.asc())
    ).scalars().all()
    return tuple(str(indicator) for indicator in indicators if indicator is not None)
