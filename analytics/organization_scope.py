"""Organization filters use affiliation at the checkup, including child units."""
from sqlalchemy import and_, select, true

from app import db
from app.models import DimDate, DimOrganization, FactPersonCheckupSnapshot, FactCheckupMeasurement, FactHealthTrajectory


def descendant_keys(organization_key):
    tree = select(DimOrganization.organization_key).where(
        DimOrganization.organization_key == organization_key).cte(recursive=True)
    tree = tree.union(select(DimOrganization.organization_key).where(DimOrganization.parent_key == tree.c.organization_key))
    return select(tree.c.organization_key)


def snapshot_scope(organization_key, snapshot=FactPersonCheckupSnapshot):
    return snapshot.organization_key.in_(descendant_keys(organization_key)) if organization_key is not None else true()


def checkup_exists(organization_key, person_key, date_key):
    return select(1).select_from(FactPersonCheckupSnapshot).where(
        FactPersonCheckupSnapshot.person_key == person_key,
        FactPersonCheckupSnapshot.date_key == date_key,
        snapshot_scope(organization_key),
    ).exists()


def measurement_scope(organization_key):
    if organization_key is None:
        return true()
    return checkup_exists(organization_key, FactCheckupMeasurement.person_key, FactCheckupMeasurement.date_key)


def trajectory_scope(organization_key):
    if organization_key is None:
        return true()
    return and_(checkup_exists(organization_key, FactHealthTrajectory.person_key, FactHealthTrajectory.from_date_key),
                checkup_exists(organization_key, FactHealthTrajectory.person_key, FactHealthTrajectory.to_date_key))


def visit_organization_labels(year, organization_key):
    rows = (db.session.query(FactPersonCheckupSnapshot.person_key, DimOrganization.name)
        .join(DimDate, FactPersonCheckupSnapshot.date_key == DimDate.date_key)
        .join(DimOrganization, FactPersonCheckupSnapshot.organization_key == DimOrganization.organization_key)
        .filter(DimDate.checkup_year == year, snapshot_scope(organization_key))
        .order_by(DimDate.checkup_date.desc(), FactPersonCheckupSnapshot.snapshot_key.desc()).all())
    labels = {}
    for person_key, name in rows:
        labels.setdefault(person_key, name)
    return labels
