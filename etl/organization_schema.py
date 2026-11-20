"""Additive SQLite schema upgrade for existing demo databases."""
from sqlalchemy import inspect, text

from app import db


def upgrade_organization_schema():
    inspector = inspect(db.engine)
    columns = {c["name"] for c in inspector.get_columns("fact_person_checkup_snapshot")} if inspector.has_table("fact_person_checkup_snapshot") else set()
    missing = [key for key in ("organization_key", "campus_key") if columns and key not in columns]
    if missing and db.engine.dialect.name != "sqlite":
        raise RuntimeError("Existing non-SQLite databases require a migration adding snapshot columns: " + ", ".join(missing))
    db.create_all()
    if missing:
        with db.engine.begin() as connection:
            for key in missing:
                dimension = "dim_campus" if key == "campus_key" else "dim_organization"
                connection.execute(text(f"ALTER TABLE fact_person_checkup_snapshot ADD COLUMN {key} INTEGER REFERENCES {dimension}({key})"))
                connection.execute(text(f"CREATE INDEX ix_fact_person_checkup_snapshot_{key} ON fact_person_checkup_snapshot ({key})"))
