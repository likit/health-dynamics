import unittest
from datetime import date
from unittest.mock import patch

from app import create_app, db
from app.models import DimDate, DimMeasure, DimPerson, FactCheckupMeasurement, FactPersonCheckupSnapshot
from app.views import build_dashboard_context, generate_yoy_brief
from analytics.trajectory import rebuild_trajectories
from app.health_dynamics.executive_briefs import calculate_data_signature


class Config:
    TESTING = True
    SECRET_KEY = "test"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MIN_CELL_SIZE = 5


class DashboardYearsTest(unittest.TestCase):
    def setUp(self):
        self.year_patch = patch("app.views.current_reporting_year", return_value=2026)
        self.year_patch.start()
        self.addCleanup(self.year_patch.stop)
        self.app = create_app(Config)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        person = DimPerson(cms_code="A", full_name="A", department="Science")
        ldl = DimMeasure(measure_code="LDL", measure_name="LDL")
        db.session.add_all([person, ldl])
        for year in (2023, 2024, 2025, 2026):
            day = DimDate(checkup_year=year, checkup_date=date(year, 6, 1))
            db.session.add(FactPersonCheckupSnapshot(person=person, date=day, bmi=22 if year < 2026 else 35))
            db.session.add(FactCheckupMeasurement(person=person, date=day, measure=ldl, value_numeric=80 if year < 2026 else 300))
            if year == 2026:
                later_person = DimPerson(cms_code="B", full_name="B")
                db.session.add(FactPersonCheckupSnapshot(person=later_person, date=day, bmi=40))
        db.session.commit()
        rebuild_trajectories()
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.engine.dispose()
        self.ctx.pop()

    def test_default_and_historical_metrics_exclude_future_data(self):
        with self.app.test_request_context("/dashboard"):
            self.assertEqual(build_dashboard_context()["selected_year"], 2026)
            self.assertEqual(generate_yoy_brief()["latest_year"], 2026)
        with self.app.test_request_context("/dashboard?year=2025"):
            context = build_dashboard_context()
            brief = generate_yoy_brief()
        self.assertEqual((context["selected_year"], context["comparison_year"]), (2025, 2024))
        self.assertEqual((brief["latest_year"], brief["previous_year"]), (2025, 2024))
        self.assertEqual(context["totals"]["persons"], 1)
        self.assertEqual(context["totals"]["snapshots"], 1)
        self.assertTrue(all(row["percentage"] == 0 for row in context["key_risk_signals"]))
        self.assertEqual(context["archetype_summary"]["distribution"], [{"archetype": "Stable Healthy", "count": 2}])
        with self.app.test_request_context("/dashboard?year=2026&previous_year=2023"):
            context = build_dashboard_context()
            brief = generate_yoy_brief()
        self.assertEqual(context["totals"]["persons"], 2)
        self.assertEqual(brief["previous_year"], 2023)
        self.assertEqual(brief["trajectory_movement"]["worsening_count"], 2)

    def test_current_year_without_data_does_not_select_another_year(self):
        with patch("app.views.current_reporting_year", return_value=2027), self.app.test_request_context("/dashboard"):
            context = build_dashboard_context()
            self.assertEqual(context["selected_year"], 2027)
            self.assertEqual(context["totals"]["persons"], 0)
            self.assertIn(2027, context["available_years"])
            self.assertFalse(generate_yoy_brief()["available"])

    def test_selected_year_routes_and_regeneration_preserve_scope(self):
        with patch("app.views.load_or_create_executive_brief", return_value={"available": False}) as summary:
            response = self.client.get("/dashboard?year=2026&previous_year=2023&lang=en")
            self.assertEqual(response.status_code, 200)
            self.assertIn("Partial extract", response.get_data(as_text=True))
            self.assertIn("previous_year=2023", response.get_data(as_text=True))
            summary.assert_not_called()
            self.client.get("/dashboard/sections/executive?year=2026&previous_year=2023&lang=en", headers={"HX-Request": "true"})
            self.assertEqual(summary.call_args.kwargs["yoy_brief"]["previous_year"], 2023)
            self.client.post("/dashboard/executive-brief/regenerate?year=2025&previous_year=2023")
            self.assertEqual(summary.call_args.kwargs["yoy_brief"]["latest_year"], 2025)
            self.assertEqual(summary.call_args.kwargs["yoy_brief"]["previous_year"], 2023)
        self.assertEqual(self.client.get("/dashboard/evidence?year=2025&previous_year=2023").status_code, 200)
        self.assertEqual(self.client.get("/dashboard/participation?year=2025&previous_year=2023").status_code, 200)

    def test_invalid_and_earliest_year(self):
        for query in ("year=banana", "year=1990", "year=2025&previous_year=2026", "year=2025&previous_year=2025"):
            self.assertEqual(self.client.get("/dashboard?" + query).status_code, 400)
        with self.app.test_request_context("/dashboard?year=2023"):
            self.assertFalse(generate_yoy_brief()["available"])
            self.assertEqual(build_dashboard_context()["totals"]["persons"], 1)
        text = self.client.get("/dashboard/participation?year=2023&lang=en").get_data(as_text=True)
        self.assertIn("No earlier year is available", text)
        self.assertNotIn("Paired returner cohort · 0", text)

    def test_comparison_year_is_part_of_summary_cache_key(self):
        kwargs = dict(year=2025, brief_type="executive_dashboard", insight_packets=[], locale="en")
        self.assertNotEqual(calculate_data_signature(**kwargs, previous_year=2024), calculate_data_signature(**kwargs, previous_year=2023))
