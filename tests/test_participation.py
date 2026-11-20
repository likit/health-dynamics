from __future__ import annotations

import os
import tempfile
import unittest
from datetime import date

from app import create_app, db
from app.models import DimDate, DimMeasure, DimPerson, FactCheckupMeasurement, FactPersonCheckupSnapshot
from analytics.participation import (
    build_participation_analysis,
    build_participation_cohort,
    classify_participation_sets,
    load_latest_measure_values,
    load_participant_ids,
)


class TestConfig:
    TESTING = True
    SQLALCHEMY_DATABASE_URI = ""
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SECRET_KEY = "test"
    MIN_CELL_SIZE = 5


class ParticipationAnalysisTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        TestConfig.SQLALCHEMY_DATABASE_URI = f"sqlite:///{self.db_path}"
        self.app = create_app(TestConfig)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        self.client = self.app.test_client()

        db.session.add_all(
            [
                DimDate(date_key=20250115, checkup_year=2025, checkup_date=date(2025, 1, 15)),
                DimDate(date_key=20260115, checkup_year=2026, checkup_date=date(2026, 1, 15)),
                DimMeasure(measure_key=1, measure_code="Gluc", measure_name="Glucose", category="Laboratory", unit=None),
            ]
        )

        db.session.add_all(
            [
                DimPerson(person_key=1, cms_code="CMS001", employee_id="E001", full_name="One", department="A"),
                DimPerson(person_key=2, cms_code="CMS002", employee_id="E002", full_name="Two", department="A"),
                DimPerson(person_key=3, cms_code="CMS003", employee_id="E003", full_name="Three", department="B"),
                DimPerson(person_key=4, cms_code="CMS004", employee_id="E004", full_name="Four", department="B"),
                DimPerson(person_key=5, cms_code="CMS005", employee_id="E005", full_name="Five", department="B"),
                DimPerson(person_key=6, cms_code="CMS006", employee_id="E006", full_name="Six", department="A"),
            ]
        )

        db.session.add_all(
            [
                FactPersonCheckupSnapshot(snapshot_key=1, person_key=1, date_key=20250115, age=31, bmi=30.0),
                FactPersonCheckupSnapshot(snapshot_key=2, person_key=2, date_key=20250115, age=42, bmi=22.0),
                FactPersonCheckupSnapshot(snapshot_key=3, person_key=2, date_key=20250115, age=42, bmi=22.0),
                FactPersonCheckupSnapshot(snapshot_key=4, person_key=3, date_key=20250115, age=51, bmi=24.0),
                FactPersonCheckupSnapshot(snapshot_key=5, person_key=4, date_key=20250115, age=29, bmi=None),
                FactPersonCheckupSnapshot(snapshot_key=6, person_key=2, date_key=20260115, age=43, bmi=23.0),
                FactPersonCheckupSnapshot(snapshot_key=7, person_key=3, date_key=20260115, age=52, bmi=28.0),
                FactPersonCheckupSnapshot(snapshot_key=8, person_key=5, date_key=20260115, age=38, bmi=None),
                FactPersonCheckupSnapshot(snapshot_key=9, person_key=6, date_key=20260115, age=36, bmi=31.0),
            ]
        )

        db.session.add_all(
            [
                FactCheckupMeasurement(fact_key=1, person_key=2, date_key=20250115, measure_key=1, value_numeric=100.0),
                FactCheckupMeasurement(fact_key=2, person_key=2, date_key=20250115, measure_key=1, value_numeric=110.0),
                FactCheckupMeasurement(fact_key=3, person_key=2, date_key=20260115, measure_key=1, value_numeric=120.0),
            ]
        )
        db.session.commit()

    def tearDown(self) -> None:
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        os.close(self.db_fd)
        os.unlink(self.db_path)

    def test_classify_participation_sets(self) -> None:
        cohort = classify_participation_sets({1, 2, 3}, {2, 3, 4})
        self.assertEqual(cohort["returners"], {2, 3})
        self.assertEqual(cohort["new_participants"], {4})
        self.assertEqual(cohort["non_returners"], {1})

    def test_duplicate_records_are_deduplicated(self) -> None:
        previous_ids = load_participant_ids(2025)
        self.assertEqual(previous_ids, {1, 2, 3, 4})

    def test_duplicate_measure_records_use_latest_value(self) -> None:
        latest_glucose = load_latest_measure_values(2025, "Gluc", participant_ids={2})
        self.assertEqual(latest_glucose, {2: 110.0})

    def test_build_participation_analysis_returns_expected_counts(self) -> None:
        analysis = build_participation_analysis(2025, 2026, locale="en")
        cohort = analysis["cohort"]
        bmi_comparison = analysis["measure_comparisons"][0]

        self.assertEqual(cohort["previous_total_participants"], 4)
        self.assertEqual(cohort["current_total_participants"], 4)
        self.assertEqual(cohort["returner_ids"], {2, 3})
        self.assertEqual(cohort["new_participant_ids"], {5, 6})
        self.assertEqual(cohort["non_returner_ids"], {1, 4})
        self.assertEqual(cohort["return_rate"], 50.0)
        self.assertEqual(bmi_comparison["previous_overall"]["total_cohort_size"], 4)
        self.assertEqual(bmi_comparison["previous_overall"]["available_result_count"], 3)
        self.assertEqual(bmi_comparison["previous_overall"]["missing_result_count"], 1)
        self.assertEqual(bmi_comparison["previous_overall"]["status_counts"]["normal"], 1)
        self.assertEqual(bmi_comparison["previous_overall"]["status_counts"]["borderline"], 1)
        self.assertEqual(bmi_comparison["previous_overall"]["status_counts"]["abnormal"], 1)
        self.assertEqual(bmi_comparison["previous_overall"]["status_percentages"]["abnormal"], 33.33)
        self.assertEqual(bmi_comparison["current_overall"]["available_result_count"], 3)
        self.assertEqual(bmi_comparison["current_overall"]["missing_result_count"], 1)
        self.assertEqual(bmi_comparison["current_overall"]["status_counts"]["abnormal"], 2)
        self.assertEqual(bmi_comparison["current_overall"]["status_percentages"]["abnormal"], 66.67)
        self.assertEqual(bmi_comparison["summary_context"]["returner_count"], 2)
        self.assertIn("Caution flags:", bmi_comparison["summary"])

    def test_filtered_cohort(self) -> None:
        cohort = build_participation_cohort(2025, 2026, department="A")
        self.assertEqual(cohort["previous_ids"], {1, 2})
        self.assertEqual(cohort["current_ids"], {2, 6})
        self.assertEqual(cohort["returner_ids"], {2})
        self.assertEqual(cohort["new_participant_ids"], {6})
        self.assertEqual(cohort["non_returner_ids"], {1})

    def test_small_cell_suppression(self) -> None:
        analysis = build_participation_analysis(2025, 2026, locale="en", minimum_cell_size=5)
        bmi_comparison = analysis["measure_comparisons"][0]

        self.assertEqual(bmi_comparison["group_rows"][0]["display"]["total_cohort_size"], "Suppressed")
        self.assertEqual(bmi_comparison["group_rows"][0]["display"]["available_result_count"], "Suppressed")
        self.assertEqual(bmi_comparison["group_rows"][0]["display"]["normal_percent"], "Suppressed")

    def test_participation_api_small_cell_suppression(self) -> None:
        response = self.client.get("/api/analytics/participation?previous_year=2025&current_year=2026&indicator=BMI&lang=en")
        payload = response.get_json()

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(payload["previous_year_overall_summary"]["total_cohort_size"])
        self.assertIsNone(payload["previous_year_overall_summary"]["available_result_count"])
        self.assertIsNone(payload["previous_year_overall_summary"]["status_counts"]["normal"])
        self.assertTrue(payload["suppression_flags"]["previous_year_overall_summary"])
        self.assertEqual(
            payload["deterministic_interpretation"],
            "Some values are suppressed for privacy, so a full participation interpretation is not shown.",
        )

    def test_dashboard_evidence_route_renders_participation_section(self) -> None:
        response = self.client.get("/dashboard/evidence?lang=en")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Participation Dynamics", html)
        self.assertIn('data-section-state="loading"', html)
        response = self.client.get("/dashboard/sections/participation?lang=en", headers={"HX-Request": "true"})
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Participation-Aware BMI Comparison", html)
        self.assertIn("Percentages are calculated from available results only", html)
        self.assertNotIn("Your Population Health Analyst", html)

    def test_participation_drilldown_route_renders(self) -> None:
        response = self.client.get("/dashboard/participation?measure=BMI&lang=en")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Participation Dynamics", html)
        self.assertIn("Previous-Year Participants", html)
        self.assertIn("Current-Year Participants", html)

    def test_edge_cases_cover_no_overlap_identical_and_empty(self) -> None:
        self.assertEqual(
            classify_participation_sets({1, 2}, {3, 4}),
            {"returners": set(), "new_participants": {3, 4}, "non_returners": {1, 2}},
        )
        self.assertEqual(
            classify_participation_sets({1, 2}, {1, 2}),
            {"returners": {1, 2}, "new_participants": set(), "non_returners": set()},
        )
        self.assertEqual(
            classify_participation_sets({1, 2}, set()),
            {"returners": set(), "new_participants": set(), "non_returners": {1, 2}},
        )

        empty_year = build_participation_cohort(2024, 2026)
        self.assertEqual(empty_year["previous_total_participants"], 0)
        self.assertEqual(empty_year["current_total_participants"], 4)

        zero_previous = build_participation_analysis(2024, 2026, locale="en")
        zero_current = build_participation_analysis(2025, 2027, locale="en")
        self.assertEqual(zero_previous["measure_comparisons"][0]["previous_overall"]["denominator"], 0)
        self.assertEqual(zero_current["measure_comparisons"][0]["current_overall"]["denominator"], 0)


class ParticipationDashboardFixtureTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        TestConfig.MIN_CELL_SIZE = 1
        TestConfig.SQLALCHEMY_DATABASE_URI = f"sqlite:///{self.db_path}"
        self.app = create_app(TestConfig)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        self.client = self.app.test_client()

        db.session.add_all(
            [
                DimDate(date_key=20250115, checkup_year=2025, checkup_date=date(2025, 1, 15)),
                DimDate(date_key=20260115, checkup_year=2026, checkup_date=date(2026, 1, 15)),
            ]
        )
        db.session.add_all(
            [
                DimPerson(person_key=1, cms_code="CMS101", employee_id="E101", full_name="A", department="Ops"),
                DimPerson(person_key=2, cms_code="CMS102", employee_id="E102", full_name="B", department="Ops"),
                DimPerson(person_key=3, cms_code="CMS103", employee_id="E103", full_name="C", department="QA"),
                DimPerson(person_key=4, cms_code="CMS104", employee_id="E104", full_name="D", department="QA"),
                DimPerson(person_key=5, cms_code="CMS105", employee_id="E105", full_name="E", department="Ops"),
            ]
        )
        db.session.add_all(
            [
                FactPersonCheckupSnapshot(snapshot_key=101, person_key=1, date_key=20250115, age=31, bmi=30.0),
                FactPersonCheckupSnapshot(snapshot_key=102, person_key=2, date_key=20250115, age=32, bmi=21.0),
                FactPersonCheckupSnapshot(snapshot_key=103, person_key=3, date_key=20250115, age=33, bmi=22.0),
                FactPersonCheckupSnapshot(snapshot_key=104, person_key=4, date_key=20250115, age=34, bmi=30.0),
                FactPersonCheckupSnapshot(snapshot_key=201, person_key=2, date_key=20260115, age=33, bmi=26.0),
                FactPersonCheckupSnapshot(snapshot_key=202, person_key=3, date_key=20260115, age=34, bmi=21.0),
                FactPersonCheckupSnapshot(snapshot_key=203, person_key=4, date_key=20260115, age=35, bmi=22.0),
                FactPersonCheckupSnapshot(snapshot_key=204, person_key=5, date_key=20260115, age=36, bmi=21.0),
            ]
        )
        db.session.commit()

    def tearDown(self) -> None:
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        os.close(self.db_fd)
        os.unlink(self.db_path)
        TestConfig.MIN_CELL_SIZE = 5

    def test_end_to_end_dashboard_fixture(self) -> None:
        response = self.client.get("/dashboard/participation?measure=BMI&lang=en")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn("Previous-Year Participants", html)
        self.assertIn("Current-Year Participants", html)
        self.assertIn("Returners", html)
        self.assertIn("New Participants", html)
        self.assertIn("Non-Returners", html)
        self.assertIn("50.0%", html)
        self.assertIn("25.0%", html)
        self.assertIn("+0.0 pp", html)
        self.assertIn("-25.0 pp", html)
        self.assertIn("Previous-year overall participants", html)
        self.assertIn("Same returners in the current year", html)
        self.assertIn("New participants in the current year", html)

        analysis = build_participation_analysis(2025, 2026, locale="en", minimum_cell_size=1)
        bmi_comparison = analysis["measure_comparisons"][0]
        self.assertEqual(bmi_comparison["cross_sectional_change"], -25.0)
        self.assertEqual(bmi_comparison["paired_returner_change"], 0.0)
        self.assertEqual(bmi_comparison["participant_composition_difference"], -25.0)
        self.assertEqual(bmi_comparison["previous_overall"]["status_counts"]["abnormal"], 2)
        self.assertEqual(bmi_comparison["current_overall"]["status_counts"]["abnormal"], 1)
        self.assertEqual(bmi_comparison["group_rows"][5]["raw"]["status_counts"]["abnormal"], 0)
        self.assertEqual(bmi_comparison["group_rows"][5]["raw"]["status_percentages"]["abnormal"], 0.0)

    def test_participation_api_normal_response(self) -> None:
        response = self.client.get("/api/analytics/participation?previous_year=2025&current_year=2026&indicator=BMI&department=Ops&lang=en")
        payload = response.get_json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["schema_version"], "1.0")
        self.assertEqual(payload["previous_year"], 2025)
        self.assertEqual(payload["current_year"], 2026)
        self.assertEqual(payload["indicator"], "BMI")
        self.assertEqual(payload["applied_filters"]["department"], "Ops")
        self.assertEqual(payload["cohort_counts"]["previous_year_participants"], 2)
        self.assertEqual(payload["cohort_counts"]["current_year_participants"], 2)
        self.assertEqual(payload["cohort_counts"]["returners"], 1)
        self.assertEqual(payload["cohort_counts"]["return_rate"], 50.0)
        self.assertEqual(payload["previous_year_overall_summary"]["total_cohort_size"], 2)
        self.assertEqual(payload["previous_year_overall_summary"]["available_result_count"], 2)
        self.assertEqual(payload["current_year_returner_summary"]["status_counts"]["abnormal"], 1)
        self.assertIsInstance(payload["caution_flags"], list)
        self.assertNotIn("group_rows", payload)
        self.assertNotIn("previous_ids", payload)

    def test_participation_api_invalid_year_order(self) -> None:
        response = self.client.get("/api/analytics/participation?previous_year=2026&current_year=2025&indicator=BMI")
        self.assertEqual(response.status_code, 400)

    def test_participation_api_missing_indicator(self) -> None:
        response = self.client.get("/api/analytics/participation?previous_year=2025&current_year=2026")
        self.assertEqual(response.status_code, 400)

    def test_participation_api_department_filter(self) -> None:
        response = self.client.get("/api/analytics/participation?previous_year=2025&current_year=2026&indicator=BMI&department=QA")
        payload = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["applied_filters"]["department"], "QA")
        self.assertEqual(payload["cohort_counts"]["previous_year_participants"], 2)
        self.assertEqual(payload["cohort_counts"]["current_year_participants"], 2)
        self.assertEqual(payload["cohort_counts"]["returners"], 2)

    def test_participation_api_consistent_with_service(self) -> None:
        api_payload = self.client.get("/api/analytics/participation?previous_year=2025&current_year=2026&indicator=BMI&department=Ops").get_json()
        service_payload = build_participation_analysis(2025, 2026, department="Ops", locale="en")
        bmi_comparison = service_payload["measure_comparisons"][0]

        self.assertEqual(api_payload["cohort_counts"]["previous_year_participants"], service_payload["cohort"]["previous_total_participants"])
        self.assertEqual(api_payload["cohort_counts"]["current_year_participants"], service_payload["cohort"]["current_total_participants"])
        self.assertEqual(api_payload["cohort_counts"]["returners"], service_payload["cohort"]["returner_count"])
        self.assertEqual(api_payload["previous_year_overall_summary"]["total_cohort_size"], bmi_comparison["previous_overall"]["total_cohort_size"])
        self.assertEqual(api_payload["current_year_overall_summary"]["abnormal_percent"], bmi_comparison["current_overall"]["abnormal_percent"])
        self.assertEqual(api_payload["cross_sectional_change_percentage_points"], bmi_comparison["cross_sectional_change"])
        self.assertEqual(api_payload["paired_returner_change_percentage_points"], bmi_comparison["paired_returner_change"])
        self.assertEqual(api_payload["difference_between_crude_and_paired_estimates_percentage_points"], bmi_comparison["participant_composition_difference"])



class ParticipationMissingResultsTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        TestConfig.MIN_CELL_SIZE = 1
        TestConfig.SQLALCHEMY_DATABASE_URI = f"sqlite:///{self.db_path}"
        self.app = create_app(TestConfig)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()

        db.session.add_all(
            [
                DimDate(date_key=20250115, checkup_year=2025, checkup_date=date(2025, 1, 15)),
                DimDate(date_key=20260115, checkup_year=2026, checkup_date=date(2026, 1, 15)),
            ]
        )
        db.session.add_all(
            [
                DimPerson(person_key=1, cms_code="CMS201", employee_id="E201", full_name="P1", department="Ops"),
                DimPerson(person_key=2, cms_code="CMS202", employee_id="E202", full_name="P2", department="Ops"),
            ]
        )
        db.session.add_all(
            [
                FactPersonCheckupSnapshot(snapshot_key=301, person_key=1, date_key=20250115, age=41, bmi=30.0),
                FactPersonCheckupSnapshot(snapshot_key=302, person_key=2, date_key=20250115, age=42, bmi=22.0),
                FactPersonCheckupSnapshot(snapshot_key=401, person_key=1, date_key=20260115, age=42, bmi=None),
                FactPersonCheckupSnapshot(snapshot_key=402, person_key=2, date_key=20260115, age=43, bmi=None),
            ]
        )
        db.session.commit()

    def tearDown(self) -> None:
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        os.close(self.db_fd)
        os.unlink(self.db_path)
        TestConfig.MIN_CELL_SIZE = 5

    def test_all_indicator_results_missing_in_one_cohort(self) -> None:
        analysis = build_participation_analysis(2025, 2026, locale="en", minimum_cell_size=1)
        current_overall = analysis["measure_comparisons"][0]["current_overall"]

        self.assertEqual(current_overall["total_cohort_size"], 2)
        self.assertEqual(current_overall["available_result_count"], 0)
        self.assertEqual(current_overall["missing_result_count"], 2)
        self.assertEqual(current_overall["status_counts"], {"normal": 0, "borderline": 0, "abnormal": 0})
        self.assertEqual(current_overall["status_percentages"], {"normal": 0.0, "borderline": 0.0, "abnormal": 0.0})
        self.assertIn("Missing results are substantial", analysis["measure_comparisons"][0]["summary"])

    def test_participation_api_all_results_missing(self) -> None:
        response = self.app.test_client().get("/api/analytics/participation?previous_year=2025&current_year=2026&indicator=BMI&lang=en")
        payload = response.get_json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["current_year_overall_summary"]["total_cohort_size"], 2)
        self.assertEqual(payload["current_year_overall_summary"]["available_result_count"], 0)
        self.assertEqual(payload["current_year_overall_summary"]["missing_result_count"], 2)
        self.assertIsNone(payload["current_year_overall_summary"]["status_percentages"]["normal"])
        self.assertIsNone(payload["current_year_overall_summary"]["abnormal_percent"])
        self.assertIn("Missing results are substantial", payload["caution_flags"][0])


class ParticipationNoReturnersApiTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        TestConfig.MIN_CELL_SIZE = 1
        TestConfig.SQLALCHEMY_DATABASE_URI = f"sqlite:///{self.db_path}"
        self.app = create_app(TestConfig)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        self.client = self.app.test_client()

        db.session.add_all(
            [
                DimDate(date_key=20250115, checkup_year=2025, checkup_date=date(2025, 1, 15)),
                DimDate(date_key=20260115, checkup_year=2026, checkup_date=date(2026, 1, 15)),
            ]
        )
        db.session.add_all(
            [
                DimPerson(person_key=1, cms_code="CMS301", employee_id="E301", full_name="P1", department="Ops"),
                DimPerson(person_key=2, cms_code="CMS302", employee_id="E302", full_name="P2", department="Ops"),
                DimPerson(person_key=3, cms_code="CMS303", employee_id="E303", full_name="P3", department="QA"),
                DimPerson(person_key=4, cms_code="CMS304", employee_id="E304", full_name="P4", department="QA"),
            ]
        )
        db.session.add_all(
            [
                FactPersonCheckupSnapshot(snapshot_key=501, person_key=1, date_key=20250115, age=31, bmi=30.0),
                FactPersonCheckupSnapshot(snapshot_key=502, person_key=2, date_key=20250115, age=32, bmi=21.0),
                FactPersonCheckupSnapshot(snapshot_key=601, person_key=3, date_key=20260115, age=33, bmi=26.0),
                FactPersonCheckupSnapshot(snapshot_key=602, person_key=4, date_key=20260115, age=34, bmi=22.0),
            ]
        )
        db.session.commit()

    def tearDown(self) -> None:
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        os.close(self.db_fd)
        os.unlink(self.db_path)
        TestConfig.MIN_CELL_SIZE = 5

    def test_participation_api_no_returners(self) -> None:
        response = self.client.get("/api/analytics/participation?previous_year=2025&current_year=2026&indicator=BMI&lang=en")
        payload = response.get_json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["cohort_counts"]["returners"], 0)
        self.assertEqual(payload["paired_returner_change_percentage_points"], None)
        self.assertEqual(payload["difference_between_crude_and_paired_estimates_percentage_points"], None)
        self.assertIn("No returners were available", payload["deterministic_interpretation"])


if __name__ == "__main__":
    unittest.main()
