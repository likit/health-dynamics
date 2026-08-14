"""Initialize the PostgreSQL warehouse structure for Health Dynamics.

This script creates the database schemas, ETL metadata table, staging table,
and supporting indexes required by the warehouse pipeline. It is safe to run
multiple times because every DDL operation checks for existing objects before
creating them.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import (
    BigInteger,
    Column,
    Date,
    Index,
    Integer,
    MetaData,
    Numeric,
    Table,
    Text,
    create_engine,
    inspect,
)
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.engine.url import URL
from sqlalchemy.schema import CreateSchema
from sqlalchemy.sql import func, text


BASE_DIR = Path(__file__).resolve().parent
DOTENV_PATH = BASE_DIR / ".env"
LOGGER = logging.getLogger("health_dynamics.create_database_structure")

SCHEMAS: tuple[str, ...] = ("staging", "warehouse", "mart", "etl")

metadata = MetaData()

etl_load_log = Table(
    "load_log",
    metadata,
    Column("load_id", BigInteger, primary_key=True, autoincrement=True),
    Column("pipeline_name", Text, nullable=False),
    Column("source_system", Text, nullable=False),
    Column("target_table", Text, nullable=False),
    Column(
        "load_started_at",
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
    ),
    Column("load_finished_at", TIMESTAMP(timezone=True)),
    Column(
        "status",
        Text,
        nullable=False,
        server_default=text("'running'"),
    ),
    Column("row_count", Integer),
    Column("error_message", Text),
    schema="etl",
)

staging_raw_health_checkup_result = Table(
    "raw_health_checkup_result",
    metadata,
    Column("staging_id", BigInteger, primary_key=True, autoincrement=True),
    Column(
        "source_system",
        Text,
        nullable=False,
        server_default=text("'mssql'"),
    ),
    Column("source_table", Text),
    Column("source_row_id", Text),
    Column("organization_code", Text),
    Column("person_code", Text),
    Column("checkup_date", Date),
    Column("test_code", Text),
    Column("test_name", Text),
    Column("result_value", Numeric),
    Column("result_unit", Text),
    Column("reference_range", Text),
    Column("raw_payload", JSONB),
    Column(
        "loaded_at",
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
    ),
    schema="staging",
)

IDX_RAW_CHECKUP_PERSON_DATE = Index(
    "idx_raw_checkup_person_date",
    staging_raw_health_checkup_result.c.person_code,
    staging_raw_health_checkup_result.c.checkup_date,
)
IDX_RAW_CHECKUP_TEST_DATE = Index(
    "idx_raw_checkup_test_date",
    staging_raw_health_checkup_result.c.test_code,
    staging_raw_health_checkup_result.c.checkup_date,
)
IDX_RAW_CHECKUP_ORG_DATE = Index(
    "idx_raw_checkup_org_date",
    staging_raw_health_checkup_result.c.organization_code,
    staging_raw_health_checkup_result.c.checkup_date,
)

TABLES: tuple[Table, ...] = (
    etl_load_log,
    staging_raw_health_checkup_result,
)
INDEXES: tuple[Index, ...] = (
    IDX_RAW_CHECKUP_PERSON_DATE,
    IDX_RAW_CHECKUP_TEST_DATE,
    IDX_RAW_CHECKUP_ORG_DATE,
)


@dataclass(slots=True)
class CreationSummary:
    """Track what the script actually created during the current run."""

    schemas_created: list[str]
    tables_created: list[str]
    indexes_created: list[str]


def configure_logging() -> None:
    """Configure structured logging for console output."""

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )


def create_engine_from_env() -> Engine:
    """Create a PostgreSQL SQLAlchemy engine from `.env` settings."""

    load_dotenv(DOTENV_PATH)

    host = os.getenv("POSTGRES_HOST")
    port_value = os.getenv("POSTGRES_PORT")
    database = os.getenv("POSTGRES_DB")
    username = os.getenv("POSTGRES_USER")
    password = os.getenv("POSTGRES_PASSWORD")

    missing = [
        name
        for name, value in (
            ("POSTGRES_HOST", host),
            ("POSTGRES_PORT", port_value),
            ("POSTGRES_DB", database),
            ("POSTGRES_USER", username),
        )
        if not value
    ]
    if missing:
        raise ValueError(
            "Missing required environment variables: " + ", ".join(missing)
        )

    try:
        port = int(port_value)
    except ValueError as exc:
        raise ValueError("POSTGRES_PORT must be an integer.") from exc

    url = URL.create(
        drivername="postgresql+psycopg",
        username=username,
        host=host,
        port=port,
        database=database,
        password=password or None,
    )
    return create_engine(url, pool_pre_ping=True)


def create_schemas(connection: Connection) -> list[str]:
    """Create the required schemas if they do not already exist."""

    inspector = inspect(connection)
    existing_schemas = set(inspector.get_schema_names())
    created: list[str] = []

    for schema_name in SCHEMAS:
        if schema_name in existing_schemas:
            LOGGER.debug("Schema already exists: %s", schema_name)
            continue

        connection.execute(CreateSchema(schema_name, if_not_exists=True))
        created.append(schema_name)
        LOGGER.info("Created schema: %s", schema_name)

    return created


def create_tables(connection: Connection) -> list[str]:
    """Create the ETL metadata and staging tables if needed."""

    inspector = inspect(connection)
    created: list[str] = []

    for table in TABLES:
        if inspector.has_table(table.name, schema=table.schema):
            LOGGER.debug("Table already exists: %s.%s", table.schema, table.name)
            continue

        table.create(bind=connection, checkfirst=True)
        created.append(f"{table.schema}.{table.name}")
        LOGGER.info("Created table: %s.%s", table.schema, table.name)

    return created


def _index_exists(connection: Connection, index: Index) -> bool:
    """Return True when an index already exists on the target table."""

    inspector = inspect(connection)
    index_names = {
        existing_index["name"]
        for existing_index in inspector.get_indexes(
            index.table.name,
            schema=index.table.schema,
        )
    }
    return index.name in index_names


def create_indexes(connection: Connection) -> list[str]:
    """Create the staging indexes if they do not already exist."""

    created: list[str] = []

    for index in INDEXES:
        if _index_exists(connection, index):
            LOGGER.debug("Index already exists: %s", index.name)
            continue

        index.create(bind=connection, checkfirst=True)
        created.append(index.name)
        LOGGER.info("Created index: %s", index.name)

    return created


def print_summary(summary: CreationSummary) -> None:
    """Print a concise completion summary to stdout."""

    print("Database structure initialization complete.")
    print(
        "Schemas created: "
        + (", ".join(summary.schemas_created) if summary.schemas_created else "none")
    )
    print(
        "Tables created: "
        + (", ".join(summary.tables_created) if summary.tables_created else "none")
    )
    print(
        "Indexes created: "
        + (", ".join(summary.indexes_created) if summary.indexes_created else "none")
    )


def main() -> int:
    """Run the database initialization workflow."""

    configure_logging()
    engine = create_engine_from_env()

    summary = CreationSummary(
        schemas_created=[],
        tables_created=[],
        indexes_created=[],
    )

    try:
        with engine.begin() as connection:
            summary.schemas_created = create_schemas(connection)
            summary.tables_created = create_tables(connection)
            summary.indexes_created = create_indexes(connection)
    except Exception:
        LOGGER.exception("Database structure initialization failed.")
        return 1
    finally:
        engine.dispose()

    LOGGER.info(
        "Initialization finished: %d schema(s), %d table(s), %d index(es) created.",
        len(summary.schemas_created),
        len(summary.tables_created),
        len(summary.indexes_created),
    )
    print_summary(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
