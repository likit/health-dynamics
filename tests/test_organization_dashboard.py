import unittest
from datetime import date
from unittest.mock import patch

from app import create_app, db
from app.models import DimOrganization, DimPerson, DimDate, DimMeasure, ExecutiveBrief, FactPersonCheckupSnapshot, FactCheckupMeasurement
from app.views import build_dashboard_context, generate_yoy_brief, load_latest_measurements
from analytics.yoy_brief import load_year_measure_maps
from analytics.trajectory import rebuild_trajectories
from app.health_dynamics.executive_briefs import build_dashboard_verified_insights
from app.health_dynamics.explorations import build_exploration_context
from analytics.visual_insights import build_summary_visual_candidates


class Config:
    TESTING = True
    SECRET_KEY = "test"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MIN_CELL_SIZE = 1


class OrganizationDashboardTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app(Config)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        self.year_patch = patch("app.views.current_reporting_year", return_value=2026)
        self.year_patch.start()
        self.addCleanup(self.year_patch.stop)
        self.root = DimOrganization(organization_code="MU", name="Mahidol University")
        self.faculty = DimOrganization(organization_code="SCI", name="Science", parent=self.root)
        self.child = DimOrganization(organization_code="BIO", name="Biology", parent=self.faculty)
        self.other = DimOrganization(organization_code="ART", name="Arts", parent=self.root)
        self.empty = DimOrganization(organization_code="EMPTY", name="Empty faculty", parent=self.root)
        db.session.add_all([self.root, self.faculty, self.child, self.other, self.empty])
        self.ldl = DimMeasure(measure_code="LDL", measure_name="LDL")
        old = DimDate(checkup_year=2025, checkup_date=date(2025, 1, 1))
        current = DimDate(checkup_year=2026, checkup_date=date(2026, 1, 1))
        later = DimDate(checkup_year=2026, checkup_date=date(2026, 10, 1))
        for group in ("science", "arts"):
            for i in range(12):
                person = DimPerson(cms_code=f"{group}-{i}", full_name=f"{group}-{i}", department="Unreliable current label")
                organization = (self.faculty if i < 6 else self.child) if group == "science" else self.other
                self.checkup(person, old, organization, 22 if group == "science" else 40, 80 if group == "science" else 300)
                self.checkup(person, current, organization, 30 if group == "science" else 40, 180 if group == "science" else 300)
        self.mover = DimPerson(cms_code="mover", full_name="Mover", department="Arts")
        self.checkup(self.mover, old, self.child, 22, 80)
        self.checkup(self.mover, current, self.child, 22, 80)
        self.checkup(self.mover, later, self.other, 50, 500)
        self.left = DimPerson(cms_code="left", full_name="Left Science", department="Arts")
        self.checkup(self.left, old, self.faculty, 22, 80)
        self.checkup(self.left, current, self.other, 40, 400)
        db.session.commit()
        rebuild_trajectories()
        self.client = self.app.test_client()

    def checkup(self, person, day, organization, bmi, ldl):
        db.session.add(FactPersonCheckupSnapshot(person=person, date=day, organization=organization, bmi=bmi))
        db.session.add(FactCheckupMeasurement(person=person, date=day, measure=self.ldl, value_numeric=ldl))

    def tearDown(self):
        db.session.remove()
        db.engine.dispose()
        self.ctx.pop()

    def test_hierarchy_and_visit_affiliation_scope_all_metrics(self):
        key = self.faculty.organization_key
        with self.app.test_request_context(f"/dashboard?organization_id={key}"):
            context = build_dashboard_context()
            brief = generate_yoy_brief()
            measurements = load_latest_measurements(["LDL"], 2026, key)
        self.assertEqual(context["totals"]["persons"], 13)
        self.assertEqual(context["totals"]["snapshots"], 13)
        self.assertEqual(context["totals"]["measurements"], 13)
        self.assertEqual(measurements[(self.mover.person_key, "LDL")], 80)
        self.assertNotIn((self.left.person_key, "LDL"), measurements)
        self.assertEqual(brief["population_summary"], dict(latest_person_count=13, previous_person_count=14, matched_person_count=13))
        self.assertEqual(brief["participation"]["cohort"]["returner_count"], 13)
        self.assertEqual({item["department"] for item in brief["department_attention"]}, {"Science", "Biology"})
        self.assertFalse(context["forecast_summary"]["available"])
        self.assertFalse(context["data_quality_summary"]["available"])
        child_values = load_year_measure_maps(2026, organization_key=self.child.organization_key)["LDL"]
        self.assertEqual(len(child_values), 7)

    def test_search_links_to_scoped_dashboard_and_controls_keep_scope(self):
        key = self.faculty.organization_key
        html = self.client.get("/?q=Science&lang=en").get_data(as_text=True)
        self.assertIn(f"/dashboard?organization_id={key}", html)
        with patch("app.views.load_or_create_executive_brief", return_value={"available": False}) as summary:
            response = self.client.get(f"/dashboard?organization_id={key}&year=2026&previous_year=2025&lang=en")
            self.assertEqual(response.status_code, 200)
            html = response.get_data(as_text=True)
            self.assertIn("Viewing data for: Science", html)
            self.assertIn(f'name="organization_id" value="{key}"', html)
            self.assertNotIn("arts-0", html)
            summary.assert_not_called()
            self.client.get(f"/dashboard/sections/executive?organization_id={key}&year=2026&previous_year=2025&lang=en", headers={"HX-Request": "true"})
            self.assertEqual(summary.call_args.kwargs["organization_id"], str(key))
        response = self.client.get(f"/dashboard/health-profile?organization_id={key}&year=2026&indicator=LDL&lang=en")
        self.assertIn("12 / 13", response.get_data(as_text=True))
        api = self.client.get(f"/api/analytics/participation?previous_year=2025&current_year=2026&indicator=LDL&organization_id={key}").get_json()
        self.assertEqual(api["applied_filters"]["organization_id"], key)

    def test_summary_cache_is_separate_for_each_organization(self):
        text = "Headline:\nA finding\nExecutive Summary:\nA summary\nWhy It Matters:\nA reason\nSuggested Next Exploration:\n- Investigate"
        with patch("app.health_dynamics.executive_briefs.generate_dashboard_summary", return_value=(text, "test (fallback)")):
            for organization in (self.faculty, self.other):
                self.assertEqual(self.client.get(f"/dashboard/sections/executive?organization_id={organization.organization_key}&year=2026").status_code, 200)
        records = ExecutiveBrief.query.all()
        self.assertEqual({record.organization_id for record in records}, {str(self.faculty.organization_key), str(self.other.organization_key)})
        self.assertEqual(len({record.data_signature for record in records}), 2)

    def test_invalid_and_empty_organizations_do_not_fall_back_to_global(self):
        for value, status in (("bad", 400), ("999999", 404)):
            self.assertEqual(self.client.get(f"/dashboard?organization_id={value}").status_code, status)
        with self.app.test_request_context(f"/dashboard?organization_id={self.empty.organization_key}"):
            self.assertEqual(build_dashboard_context()["totals"]["persons"], 0)
            self.assertFalse(generate_yoy_brief()["available"])

    def test_summary_graphics_and_exploration_use_the_same_organization(self):
        key = self.faculty.organization_key
        with self.app.test_request_context(f"/dashboard?organization_id={key}"):
            brief = generate_yoy_brief()
        summary = dict(available=True, headline="Science findings", executive_summary="LDL results for Science",
            insight_packets=build_dashboard_verified_insights(brief))
        candidates = build_summary_visual_candidates(summary=summary, year=2026, previous_year=2025,
            organization_key=key, minimum_cell_size=1)
        self.assertTrue(candidates)
        self.assertTrue(all(item["evidence"]["paired"] == 13 for item in candidates))
        exploration = build_exploration_context(year=2026, previous_year=2025, metric="LDL", dimension="department",
            pattern=None, organization_key=key)
        self.assertTrue(exploration["available"])
        self.assertEqual(exploration["summary"]["total_matched_employees"], 13)
        self.assertEqual({row["group"] for row in exploration["results"]}, {"Science", "Biology"})
        with patch("app.views.load_or_create_executive_brief", return_value=summary), patch(
            "app.views.select_visual_insight", return_value=dict(candidate=candidates[0], selection="fallback", model=None)) as select:
            response = self.client.post(f"/dashboard/visual-insight?year=2026&previous_year=2025&organization_id={key}&lang=en",
                headers={"HX-Request": "true"})
            self.assertEqual(response.status_code, 200)
            self.assertTrue(all(item["evidence"]["paired"] == 13 for item in select.call_args.args[0]))
