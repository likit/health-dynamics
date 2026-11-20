import unittest
import csv
import tempfile
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from app import create_app, db
from app.models import DimCampus, OrganizationCampusMapping, DimOrganization, DimPerson, FactCheckupMeasurement, FactPersonCheckupSnapshot
from etl.load_checkup_data import CSV_MEASURES, FIELD_ALIASES, import_csv, import_workbook, normalize_organization_name


class ImportOrganizationTest(unittest.TestCase):
    def test_csv_dates_mapping_exclusion_and_repeat_import(self):
        class Config:
            TESTING = True
            SECRET_KEY = "test"
            SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
            SQLALCHEMY_TRACK_MODIFICATIONS = False

        base = dict.fromkeys(CSV_MEASURES, "")
        base.update(ServiceNo="S1", CShortName="คณะวิทยาศาสตร์ มหาวิทยาลัยมหิดล",
                    ServiceDate="2025-02-03 00:00:00", cmsCode="0001", Age="40", Sex="2",
                    Weight="60", Height="160", Systolic="120/80", CHO="190", ALT="<5.0", GTT2="95", HBA1="5.4")
        rows = [base, {**base, "ServiceNo": "S2", "ServiceDate": "2025-03-04 00:00:00"},
                {**base, "cmsCode": "STUDENT", "CShortName": "บัณฑิตวิทยาลัย ม.มหิดล (นักศึกษา)"}]
        with tempfile.TemporaryDirectory() as directory, create_app(Config).app_context():
            db.create_all()
            path = Path(directory) / "2025.csv"
            with path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(base))
                writer.writeheader()
                writer.writerows(rows)
            stats = import_csv(path)
            self.assertEqual((stats.rows_imported, stats.students_excluded), (2, 1))
            person = DimPerson.query.one()
            self.assertEqual(person.cms_code, "0001")
            self.assertEqual(person.department, "คณะวิทยาศาสตร์")
            snapshots = FactPersonCheckupSnapshot.query.all()
            self.assertEqual(snapshots[0].organization.name, "คณะวิทยาศาสตร์")
            self.assertEqual(snapshots[0].organization.parent.organization_code, "MU")
            self.assertEqual({s.date.checkup_date for s in snapshots}, {date(2025, 2, 3), date(2025, 3, 4)})
            self.assertAlmostEqual(snapshots[0].bmi, 23.4375)
            self.assertEqual((snapshots[0].systolic_bp, snapshots[0].diastolic_bp), (120, 80))
            alt = FactCheckupMeasurement.query.filter_by(raw_value="<5.0").first()
            self.assertIsNone(alt.value_numeric)
            self.assertEqual(alt.measure.measure_code, "ALT")
            glucose = FactCheckupMeasurement.query.filter_by(raw_value="95").first()
            self.assertEqual(glucose.measure.measure_code, "Gluc")
            self.assertEqual(glucose.value_numeric, 95)
            self.assertEqual(FactCheckupMeasurement.query.filter_by(raw_value="5.4").first().measure.measure_code, "HBA1")
            campus = DimCampus(name="Manually maintained campus", latitude=13.8, longitude=100.3)
            mapping = OrganizationCampusMapping(organization=snapshots[0].organization, campus=campus)
            db.session.add(mapping)
            db.session.commit()
            import_csv(path)
            db.session.expire_all()
            self.assertEqual(OrganizationCampusMapping.query.one().campus.name, "Manually maintained campus")
            self.assertTrue(all(snapshot.campus_key is None for snapshot in snapshots))
            self.assertEqual(DimPerson.query.count(), 1)
            self.assertEqual(FactPersonCheckupSnapshot.query.count(), 2)
            self.assertEqual(FactCheckupMeasurement.query.count(), 8)
            self.assertEqual(DimOrganization.query.count(), 2)
            # Additional levels and independent roots use the same model.
            faculty = snapshots[0].organization
            department = DimOrganization(organization_code="MU:DEPT", name="Department", parent=faculty, organization_type="department")
            branch = DimOrganization(organization_code="MU:BRANCH", name="Branch", parent=department)
            other_root = DimOrganization(organization_code="OTHER", name="Another institution")
            db.session.add_all([department, branch, other_root])
            db.session.commit()
            self.assertEqual(branch.parent.parent.parent.organization_code, "MU")
            self.assertEqual(snapshots[0].organization, faculty)
            faculty.parent = branch
            with self.assertRaisesRegex(ValueError, "cycle"):
                db.session.flush()
            db.session.rollback()
            db.session.remove()
            db.engine.dispose()

    def test_removes_university_names_and_collapses_whitespace(self):
        for suffix in ("มหิดล", "ม.มหิดล", "มหาวิทยาลัยมหิดล"):
            with self.subTest(suffix=suffix):
                self.assertEqual(normalize_organization_name(f"  คณะวิทยาศาสตร์ {suffix}  "), "คณะวิทยาศาสตร์")
        self.assertEqual(normalize_organization_name("วิทยาลัยนานาชาติ  (พนักงาน)"), "วิทยาลัยนานาชาติ (พนักงาน)")

    def test_student_rows_are_excluded_before_person_and_facts(self):
        class Config:
            TESTING = True
            SECRET_KEY = "test"
            SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
            SQLALCHEMY_TRACK_MODIFICATIONS = False

        base = {key: "" for key in FIELD_ALIASES if key != "department"}
        base.update(cms_code="EMP1", employee_id="E1", full_name="Employee", Gluc="90")
        frame = pd.DataFrame([
            {**base, "CShortName": "คณะวิทยาศาสตร์ ม.มหิดล"},
            {**base, "cms_code": "STUDENT1", "CShortName": "บัณฑิตวิทยาลัย ม.มหิดล (นักศึกษา)"},
        ])
        app = create_app(Config)
        with app.app_context():
            db.create_all()
            with patch("etl.load_checkup_data.read_checkup_date", return_value=date(2025, 1, 1)), patch(
                "etl.load_checkup_data.load_sheet", return_value=(frame, 0)
            ):
                stats = import_workbook(Path("test.xlsx"))
            self.assertEqual((stats.rows_seen, stats.rows_imported, stats.rows_skipped, stats.students_excluded), (2, 1, 1, 1))
            self.assertEqual(DimPerson.query.one().department, "คณะวิทยาศาสตร์")
            self.assertEqual(FactPersonCheckupSnapshot.query.count(), 1)
            self.assertEqual(FactCheckupMeasurement.query.count(), 1)
            db.session.remove()
            db.engine.dispose()
