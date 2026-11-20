import unittest
from datetime import date

from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app import create_app, db
from app.models import DimCampus, DimDate, DimPerson, FactPersonCheckupSnapshot


class Config:
    TESTING = True
    SECRET_KEY = "test"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_TRACK_MODIFICATIONS = False


class CampusTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app(Config)
        self.ctx = self.app.app_context()
        self.ctx.push()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.ctx.pop()

    def test_checkups_can_have_different_campuses(self):
        db.create_all()
        person = DimPerson(cms_code="employee", full_name="Employee")
        first = DimCampus(name="Campus A", latitude=13.8, longitude=100.3)
        second = DimCampus(name="Campus B")
        snapshots = [
            FactPersonCheckupSnapshot(person=person, campus=campus,
                date=DimDate(checkup_year=year, checkup_date=date(year, 1, 1)))
            for year, campus in ((2025, first), (2026, second))
        ]
        db.session.add_all(snapshots)
        db.session.commit()
        db.session.expire_all()
        self.assertEqual([s.campus.name for s in snapshots], ["Campus A", "Campus B"])
        self.assertIsNone(second.latitude)

    def test_invalid_coordinates_are_rejected(self):
        db.create_all()
        for latitude, longitude in ((91, 100), (13, -181), (13, None), (None, 100)):
            with self.subTest(latitude=latitude, longitude=longitude):
                db.session.add(DimCampus(name="Invalid", latitude=latitude, longitude=longitude))
                with self.assertRaises(IntegrityError):
                    db.session.commit()
                db.session.rollback()

    def test_upgrade_preserves_existing_rows_and_is_repeatable(self):
        with db.engine.begin() as connection:
            connection.execute(text("CREATE TABLE fact_person_checkup_snapshot (snapshot_key INTEGER PRIMARY KEY, organization_key INTEGER, source_file TEXT)"))
            connection.execute(text("INSERT INTO fact_person_checkup_snapshot VALUES (1, NULL, 'existing.csv')"))
        for _ in range(2):
            result = self.app.test_cli_runner().invoke(args=["init-db"])
            self.assertEqual(result.exit_code, 0, result.output)
        inspector = inspect(db.engine)
        self.assertTrue(inspector.has_table("dim_campus"))
        self.assertIn("ix_fact_person_checkup_snapshot_campus_key", {i['name'] for i in inspector.get_indexes("fact_person_checkup_snapshot")})
        self.assertTrue(any(f['referred_table'] == 'dim_campus' for f in inspector.get_foreign_keys("fact_person_checkup_snapshot")))
        with db.engine.connect() as connection:
            self.assertEqual(connection.execute(text("SELECT source_file, campus_key FROM fact_person_checkup_snapshot")).one(), ('existing.csv', None))


if __name__ == "__main__":
    unittest.main()
