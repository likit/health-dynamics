import unittest
from contextlib import ExitStack
from datetime import date
from unittest.mock import patch

from app import create_app, db
from app.models import DimDate, DimOrganization, DimPerson, DimMeasure, FactCheckupMeasurement, FactPersonCheckupSnapshot


class Config:
    TESTING = True
    SECRET_KEY = "test"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MIN_CELL_SIZE = 1


class DashboardModulesTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app(Config)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        organization = DimOrganization(organization_code="SCI", name="Science")
        measure = DimMeasure(measure_code="LDL", measure_name="LDL")
        days = [DimDate(checkup_year=year, checkup_date=date(year, 1, 1)) for year in (2025, 2026)]
        for i in range(8):
            person = DimPerson(cms_code=str(i), full_name=f"Example {i}")
            for day in days:
                db.session.add(FactPersonCheckupSnapshot(person=person, date=day, organization=organization, bmi=22 if i < 4 else 30))
                db.session.add(FactCheckupMeasurement(person=person, date=day, measure=measure, value_numeric=80 if day.checkup_year == 2025 else 180))
        db.session.commit()
        self.scope = f"year=2026&previous_year=2025&organization_id={organization.organization_key}&lang=en"
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.engine.dispose()
        self.ctx.pop()

    def test_initial_pages_do_not_run_analytics_or_ai(self):
        heavy = ("build_dashboard_context", "generate_yoy_brief", "load_or_create_executive_brief", "health_profile_context", "build_archetype_qa_summary")
        with ExitStack() as stack:
            for name in heavy:
                stack.enter_context(patch(f"app.views.{name}", side_effect=AssertionError(f"Initial page called {name}")))
            for path in ("/dashboard", "/dashboard/evidence"):
                response = self.client.get(path + "?" + self.scope)
                html = response.get_data(as_text=True)
                self.assertEqual(response.status_code, 200)
                self.assertIn('data-section-state="loading"', html)
                self.assertIn('aria-busy="true"', html)
                self.assertIn("data-section-loading", html)
                self.assertIn("Viewing data for: Science", html)
                self.assertIn('name="organization_id"', html)

    def test_all_sections_render_independently_and_keep_scope(self):
        with patch("app.views.load_or_create_executive_brief", return_value={"available": False}):
            for name in ("executive", "profile", "ncd-screening", "archetypes", "participation", "indicators", "trends", "movement", "forecast", "quality"):
                with self.subTest(section=name):
                    response = self.client.get(f"/dashboard/sections/{name}?{self.scope}", headers={"HX-Request": "true"})
                    html = response.get_data(as_text=True)
                    self.assertEqual(response.status_code, 200)
                    self.assertIn(f'id="dashboard-{name}"', html)
                    self.assertIn('data-section-state="loaded"', html)
                    self.assertIn('aria-busy="false"', html)
                    self.assertNotIn("<html", html)
                    self.assertIn('name="organization_id"', html)
                    self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_year_selection_survives_navigation_and_fragment_requests(self):
        scope = self.scope.split("&", 2)[-1]
        with patch("app.views.load_available_years", return_value=[2024, 2025, 2026]):
            selected = self.client.get(f"/dashboard?year=2026&previous_year=2024&{scope}")
            self.assertEqual(selected.status_code, 200)
            self.client.get("/")
            fragment = self.client.get(
                f"/dashboard/sections/profile?year=2026&previous_year=2025&{scope}",
                headers={"HX-Request": "true"},
            )
            self.assertEqual(fragment.status_code, 200)
            for path in ("/dashboard", "/dashboard/evidence"):
                page = self.client.get(f"{path}?{scope}")
                self.assertIn('value="2024" selected', page.text)
                self.assertIn("previous_year=2024", page.text)
            self.assertEqual(self.client.get(f"/dashboard?year=2026&previous_year=2026&{scope}").status_code, 400)

        page = self.client.get(f"/dashboard?{scope}")
        self.assertEqual(page.status_code, 200)
        self.assertIn('value="2025" selected', page.text)

    def test_sections_do_not_compute_unrelated_analytics(self):
        with patch("analytics.yoy_brief.build_participation_analysis", side_effect=AssertionError("Unrelated participation scan")):
            self.assertEqual(self.client.get("/dashboard/sections/trends?" + self.scope).status_code, 200)
        with patch("app.views.build_archetype_qa_summary", side_effect=AssertionError("Unrelated archetype scan")), patch(
            "app.views.generate_yoy_brief", side_effect=AssertionError("Unrelated year comparison")):
            self.assertEqual(self.client.get("/dashboard/sections/indicators?" + self.scope).status_code, 200)
        with patch("app.views.load_latest_snapshots", side_effect=AssertionError("Unrelated snapshot scan")), patch(
            "app.views.load_latest_measurements", side_effect=AssertionError("Unrelated measurement scan")):
            self.assertEqual(self.client.get("/dashboard/sections/movement?" + self.scope).status_code, 200)

    def test_summary_failure_does_not_block_other_sections_and_retry_is_scoped(self):
        self.app.config["PROPAGATE_EXCEPTIONS"] = False
        with patch("app.views.load_or_create_executive_brief", side_effect=RuntimeError("Synthetic provider failure")):
            self.assertEqual(self.client.get("/dashboard/sections/executive?" + self.scope).status_code, 500)
            self.assertEqual(self.client.get("/dashboard/sections/profile?" + self.scope).status_code, 200)
        with patch("app.views.load_or_create_executive_brief", return_value={"available": False}) as summary:
            response = self.client.post("/dashboard/sections/executive?" + self.scope, headers={"HX-Request": "true"})
            self.assertEqual(response.status_code, 200)
            self.assertTrue(summary.call_args.kwargs["force_regenerate"])
            self.assertIsNotNone(summary.call_args.kwargs["organization_id"])
        self.assertEqual(self.client.get("/dashboard/sections/unknown").status_code, 404)
        self.assertEqual(self.client.post("/dashboard/sections/profile?" + self.scope).status_code, 405)

    def test_briefing_order_and_theme_are_scoped_to_main_dashboard(self):
        html = self.client.get('/dashboard?' + self.scope).text
        self.assertIn('class="briefing-dashboard"', html)
        order = ['id="reporting-year"', 'id="dashboard-demographics"', 'id="dashboard-cohort"', 'id="dashboard-profile"', 'id="dashboard-ncd-screening"', 'id="dashboard-executive"', 'id="dashboard-brief-visual"', 'id="dashboard-archetypes"']
        positions = [html.index(marker) for marker in order]
        self.assertEqual(positions, sorted(positions))
        self.assertIn('Patterns of Change', html)
        self.assertNotIn('Archetype', html)
        evidence = self.client.get('/dashboard/evidence?' + self.scope).text
        self.assertNotIn('class="briefing-dashboard"', evidence)

    def test_brief_failure_clears_dependent_panels_with_oob(self):
        with patch('app.views.load_or_create_executive_brief', return_value={'available':False}):
            html = self.client.post('/dashboard/sections/executive?' + self.scope,
                headers={'HX-Request':'true', 'HX-Current-URL':'http://localhost/dashboard?' + self.scope}).text
        self.assertIn('id="dashboard-cohort" hx-swap-oob="innerHTML"', html)
        self.assertIn('id="dashboard-brief-visual" hx-swap-oob="innerHTML"', html)
        with patch('app.views.load_or_create_executive_brief', return_value={'available':False}):
            fallback = self.client.post('/dashboard/sections/executive?' + self.scope,
                headers={'HX-Request':'true', 'HX-Current-URL':'http://localhost/dashboard/sections/executive?' + self.scope}).text
        self.assertNotIn('hx-swap-oob', fallback)
