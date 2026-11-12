"""Additive SQLite schema upgrade for existing demo databases."""
from sqlalchemy import inspect, text

from app import db


def upgrade_organization_schema():
    inspector = inspect(db.engine)
    columns = {c["name"] for c in inspector.get_columns("fact_person_checkup_snapshot")} if inspector.has_table("fact_person_checkup_snapshot") else set()
    if columns and "organization_key" not in columns and db.engine.dialect.name != "sqlite":
        raise RuntimeError("Existing non-SQLite databases require a migration adding snapshot.organization_key.")
    db.create_all()
    if columns and "organization_key" not in columns:
        with db.engine.begin() as connection:
            connection.execute(text("ALTER TABLE fact_person_checkup_snapshot ADD COLUMN organization_key INTEGER REFERENCES dim_organization(organization_key)"))
            connection.execute(text("CREATE INDEX ix_fact_person_checkup_snapshot_organization_key ON fact_person_checkup_snapshot (organization_key)"))
