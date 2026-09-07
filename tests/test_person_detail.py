import os
import tempfile
import unittest
from datetime import date
from unittest.mock import patch

from app import create_app, db
from app.models import (
    DimDate,
    DimMeasure,
    DimPerson,
    FactCheckupMeasurement,
    FactHealthTrajectory,
    FactPersonCheckupSnapshot,
)
from app.views import transition_tag_class
from app.health_dynamics.localization import translate


class TestConfig:
    TESTING = True
    SQLALCHEMY_DATABASE_URI = ""
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SECRET_KEY = "test"


class PersonDetailPrivacyTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        TestConfig.SQLALCHEMY_DATABASE_URI = f"sqlite:///{self.db_path}"
        self.app = create_app(TestConfig)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        db.session.add(
            DimPerson(
                person_key=9,
                cms_code="CMS009",
                employee_id="E009",
                full_name="Sensitive Employee Name",
            )
        )
        db.session.commit()
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        os.close(self.db_fd)
        os.unlink(self.db_path)

    def test_person_detail_masks_employee_name(self) -> None:
        response = self.client.get("/person/9")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Sensitive Employee Name", html)
        self.assertIn("Masked Employee | Health Dynamics", html)
        self.assertIn("••••••••", html)

    def test_person_detail_supports_thai(self) -> None:
        response = self.client.get("/person/9?lang=th")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn('lang="th"', html)
        self.assertIn("ข้อมูลสุขภาพรายบุคคล", html)
        self.assertIn("ข้อกังวลด้านสุขภาพ 3 อันดับแรก", html)
        self.assertIn("ข้อกังวลด้านสุขภาพจากข้อมูลระยะยาว", html)
        self.assertIn("ข้อมูลประชากร", html)
        self.assertIn("ผลตรวจทางห้องปฏิบัติการ", html)
        self.assertNotIn("Longitudinal Health Concerns", html)

    @patch(
        "app.health_dynamics.person_summaries.generate_person_health_summary",
        return_value=("Stored AI summary for the latest checkup.", "test-model"),
    )
    def test_person_detail_shows_top_three_latest_health_concerns(self, mock_generate) -> None:
        latest_date = DimDate(date_key=20260101, checkup_year=2026, checkup_date=date(2026, 1, 1))
        older_date = DimDate(date_key=20250101, checkup_year=2025, checkup_date=date(2025, 1, 1))
        measures = [
            DimMeasure(measure_key=1, measure_code="Gluc", measure_name="Glucose", unit="mg/dL"),
            DimMeasure(measure_key=2, measure_code="TG", measure_name="Triglycerides", unit="mg/dL"),
            DimMeasure(measure_key=3, measure_code="HDL", measure_name="HDL", unit="mg/dL"),
            DimMeasure(measure_key=4, measure_code="LDL", measure_name="LDL", unit="mg/dL"),
        ]
        db.session.add_all([latest_date, older_date, *measures])
        db.session.add(
            FactPersonCheckupSnapshot(
                snapshot_key=1,
                person_key=9,
                date_key=latest_date.date_key,
                bmi=37.9,
            )
        )
        db.session.add_all(
            [
                FactCheckupMeasurement(fact_key=1, person_key=9, date_key=latest_date.date_key, measure_key=1, value_numeric=198.5),
                FactCheckupMeasurement(fact_key=2, person_key=9, date_key=latest_date.date_key, measure_key=2, value_numeric=316.5),
                FactCheckupMeasurement(fact_key=3, person_key=9, date_key=latest_date.date_key, measure_key=3, value_numeric=35.7),
                FactCheckupMeasurement(fact_key=4, person_key=9, date_key=latest_date.date_key, measure_key=4, value_numeric=70.0),
                FactCheckupMeasurement(fact_key=5, person_key=9, date_key=older_date.date_key, measure_key=4, value_numeric=200.0),
            ]
        )
        db.session.commit()

        response = self.client.get("/person/9")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn("Top 3 Health Concerns", html)
        self.assertIn("2026-01-01", html)
        self.assertIn("Body Mass Index", html)
        self.assertIn("Triglycerides", html)
        self.assertIn("Glucose", html)
        self.assertNotIn(">LDL</h3>", html)
        self.assertIn("Stored AI summary for the latest checkup.", html)

        second_response = self.client.get("/person/9")
        self.assertEqual(second_response.status_code, 200)
        self.assertIn("Stored AI summary for the latest checkup.", second_response.get_data(as_text=True))
        mock_generate.assert_called_once()

    def test_person_detail_shows_longitudinal_health_concerns(self) -> None:
        dates = [
            DimDate(date_key=20240101, checkup_year=2024, checkup_date=date(2024, 1, 1)),
            DimDate(date_key=20250101, checkup_year=2025, checkup_date=date(2025, 1, 1)),
            DimDate(date_key=20260101, checkup_year=2026, checkup_date=date(2026, 1, 1)),
        ]
        glucose = DimMeasure(measure_key=1, measure_code="Gluc", measure_name="Glucose", unit="mg/dL")
        triglycerides = DimMeasure(measure_key=2, measure_code="TG", measure_name="Triglycerides", unit="mg/dL")
        db.session.add_all([*dates, glucose, triglycerides])
        db.session.add_all(
            [
                FactHealthTrajectory(
                    trajectory_key=1, person_key=9, measure_key=1,
                    from_date_key=20250101, to_date_key=20260101,
                    previous_value=120, current_value=180, previous_status="borderline", current_status="abnormal",
                    status_transition="borderline_to_abnormal", trajectory_class="worsening", risk_direction="higher_risk",
                ),
                FactHealthTrajectory(
                    trajectory_key=2, person_key=9, measure_key=2,
                    from_date_key=20240101, to_date_key=20250101,
                    previous_value=250, current_value=275, previous_status="abnormal", current_status="abnormal",
                    status_transition="abnormal_to_abnormal", trajectory_class="stable", risk_direction="unchanged_risk",
                ),
                FactHealthTrajectory(
                    trajectory_key=3, person_key=9, measure_key=2,
                    from_date_key=20250101, to_date_key=20260101,
                    previous_value=275, current_value=260, previous_status="abnormal", current_status="abnormal",
                    status_transition="abnormal_to_abnormal", trajectory_class="improving", risk_direction="unchanged_risk",
                ),
            ]
        )
        db.session.commit()

        response = self.client.get("/person/9")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn("Longitudinal Health Concerns", html)
        self.assertIn("Moved from Borderline to Abnormal in the latest interval.", html)
        self.assertIn("Remained abnormal across 2 year-to-year intervals.", html)
        self.assertIn("2025-01-01 to 2026-01-01", html)
        self.assertIn('class="tag is-warning mb-2">Borderline → Abnormal</span>', html)
        self.assertIn('class="tag is-danger mb-2">Abnormal → Abnormal</span>', html)
        self.assertIn('id="transition-parallel-chart"', html)
        self.assertIn("Health Status Transitions Over Time", html)
        self.assertIn('src="https://cdn.jsdelivr.net/npm/echarts@6.0.0/dist/echarts.min.js"', html)
        self.assertIn("const laneOffset", html)
        self.assertIn('type: "parallel"', html)
        self.assertNotIn('id="transition-bump-chart"', html)

    def test_person_detail_uses_requested_thai_transition_label(self) -> None:
        response = self.client.get("/person/9?lang=th")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(translate("person.longitudinal.pattern", locale="th"), "การเปลี่ยนสถานะ")

    def test_transition_tag_colors(self) -> None:
        self.assertEqual(transition_tag_class("borderline_to_abnormal"), "is-warning")
        self.assertEqual(transition_tag_class("normal_to_borderline"), "is-warning")
        self.assertEqual(transition_tag_class("abnormal_to_abnormal"), "is-danger")
        self.assertEqual(transition_tag_class("normal_to_abnormal"), "is-danger")
        self.assertEqual(transition_tag_class("normal_to_normal"), "is-success")


if __name__ == "__main__":
    unittest.main()
