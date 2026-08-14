#!/usr/bin/env python3
"""
Test connectivity from macOS to Microsoft SQL Server.

This script is intended as the first step in a future ETL pipeline for the
longitudinal NCD health data warehouse project.
"""

from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

try:
    import pyodbc  # noqa: F401
except ImportError as exc:  # pragma: no cover - runtime dependency guard
    print(
        "Missing dependency: pyodbc. Install requirements with:\n"
        "  python3 -m pip install -r requirements.txt"
    )
    raise SystemExit(1) from exc

try:
    from dotenv import load_dotenv
except ImportError as exc:  # pragma: no cover - runtime dependency guard
    print(
        "Missing dependency: python-dotenv. Install requirements with:\n"
        "  python3 -m pip install -r requirements.txt"
    )
    raise SystemExit(1) from exc

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, URL
from sqlalchemy.exc import SQLAlchemyError


REQUIRED_ENV_VARS = (
    "MSSQL_SERVER",
    "MSSQL_DATABASE",
    "MSSQL_USERNAME",
    "MSSQL_PASSWORD",
)

ENV_FILE_NAME = ".env"
DEFAULT_MSSQL_PORT = 1433


@dataclass(frozen=True)
class MSSQLSettings:
    """Container for MSSQL connection settings."""

    server: str
    port: int
    database: str
    username: str
    password: str


def setup_logging() -> None:
    """Configure application logging."""

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )


def load_settings(env_path: Path) -> MSSQLSettings:
    """Load MSSQL settings from environment variables."""

    if env_path.exists():
        load_dotenv(dotenv_path=env_path, override=False)

    missing = [name for name in REQUIRED_ENV_VARS if not os.getenv(name)]
    if missing:
        raise ValueError(
            "Missing required environment variables: " + ", ".join(missing)
        )

    try:
        port = int(os.getenv("MSSQL_PORT", str(DEFAULT_MSSQL_PORT)))
    except ValueError as exc:
        raise ValueError("MSSQL_PORT must be a valid integer.") from exc

    return MSSQLSettings(
        server=os.environ["MSSQL_SERVER"].strip(),
        port=port,
        database=os.environ["MSSQL_DATABASE"].strip(),
        username=os.environ["MSSQL_USERNAME"].strip(),
        password=os.environ["MSSQL_PASSWORD"],
    )


def build_engine(settings: MSSQLSettings) -> Engine:
    """Build a SQLAlchemy engine using ODBC Driver 18 for SQL Server."""

    trust_certificate = os.getenv("MSSQL_TRUST_CERTIFICATE", "true").strip().lower()
    trust_server_certificate = trust_certificate in {"1", "true", "yes", "y", "on"}

    connection_url = URL.create(
        "mssql+pyodbc",
        username=settings.username,
        password=settings.password,
        host=settings.server,
        port=settings.port,
        database=settings.database,
        query={
            "driver": "ODBC Driver 18 for SQL Server",
            "Encrypt": "yes",
            "TrustServerCertificate": "yes" if trust_server_certificate else "no",
            "Connection Timeout": "10",
        },
    )

    return create_engine(
        connection_url,
        pool_pre_ping=True,
        future=True,
    )


def fetch_one_value(engine: Engine, sql: str) -> Any:
    """Execute a scalar query and return one value."""

    with engine.connect() as connection:
        result = connection.execute(text(sql))
        return result.scalar_one()


def fetch_visible_tables(engine: Engine, limit: int = 20) -> list[dict[str, Any]]:
    """Fetch the first visible tables from INFORMATION_SCHEMA.TABLES."""

    safe_limit = max(1, int(limit))
    query = text(
        f"""
        SELECT TOP ({safe_limit})
            TABLE_SCHEMA,
            TABLE_NAME,
            TABLE_TYPE
        FROM INFORMATION_SCHEMA.TABLES
        ORDER BY TABLE_SCHEMA, TABLE_NAME
        """
    )

    with engine.connect() as connection:
        result = connection.execute(query)
        return [dict(row) for row in result.mappings().all()]


def format_table(rows: Sequence[dict[str, Any]], columns: Sequence[str]) -> str:
    """Render rows in a simple aligned table format."""

    if not rows:
        return "(no rows returned)"

    widths = {column: len(column) for column in columns}
    for row in rows:
        for column in columns:
            widths[column] = max(widths[column], len(str(row.get(column, ""))))

    def render_row(values: Iterable[str]) -> str:
        return " | ".join(
            value.ljust(widths[column])
            for column, value in zip(columns, values, strict=True)
        )

    header = render_row(columns)
    separator = "-+-".join("-" * widths[column] for column in columns)
    body = [
        render_row(str(row.get(column, "")) for column in columns)
        for row in rows
    ]
    return "\n".join([header, separator, *body])


def print_success_report(engine: Engine) -> None:
    """Print version, database name, and visible tables."""

    version = fetch_one_value(engine, "SELECT @@VERSION AS version")
    database_name = fetch_one_value(engine, "SELECT DB_NAME() AS database_name")
    tables = fetch_visible_tables(engine, limit=20)

    print("Connection successful.")
    print()
    print("SQL Server version:")
    print(version)
    print()
    print(f"Current database: {database_name}")
    print()
    print("First 20 visible tables:")
    print(format_table(tables, ("TABLE_SCHEMA", "TABLE_NAME", "TABLE_TYPE")))


def print_failure_message(exc: Exception) -> None:
    """Print a user-friendly connection failure message."""

    print("Connection failed.")
    print(f"Exception: {exc}")
    print()
    print("Common causes:")
    print("- VPN not connected")
    print("- Firewall restrictions")
    print("- Incorrect credentials")
    print("- ODBC Driver 18 for SQL Server not installed")
    print("- SQL Server not reachable")


def main() -> int:
    """Main entry point."""

    setup_logging()
    logger = logging.getLogger("mssql_connection_test")
    env_path = Path(__file__).resolve().parent / ENV_FILE_NAME

    logger.info("Starting MSSQL connectivity test.")

    try:
        settings = load_settings(env_path)
        logger.info(
            "Loaded MSSQL settings for server=%s, port=%s, database=%s",
            settings.server,
            settings.port,
            settings.database,
        )

        engine = build_engine(settings)
        logger.info("Attempting database connection.")

        try:
            with engine.connect():
                logger.info("Database connection established.")

            print_success_report(engine)
            logger.info("Connectivity test completed successfully.")
            return 0

        finally:
            engine.dispose()
            logger.info("Database engine disposed.")

    except (ValueError, SQLAlchemyError, OSError) as exc:
        logger.exception("Connectivity test failed.")
        print_failure_message(exc)
        return 1
    except Exception as exc:  # pragma: no cover - safety net
        logger.exception("Unexpected failure during connectivity test.")
        print_failure_message(exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
