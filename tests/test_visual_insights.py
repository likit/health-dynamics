import json
import unittest
from datetime import date
from unittest.mock import Mock, patch

from app import create_app, db
from app.models import DimDate, DimMeasure, DimPerson, FactCheckupMeasurement, FactPersonCheckupSnapshot, ExecutiveBrief
from analytics.visual_insights import build_visual_candidates, build_summary_visual_candidates, select_visual_insight
from analytics.yoy_brief import generate_yoy_brief
from app.health_dynamics.executive_briefs import build_dashboard_verified_insights
from analytics.llm_client import LocalLLMError


class Config:
    TESTING = True
    SECRET_KEY = "test"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MIN_CELL_SIZE = 5


class VisualInsightTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app(Config)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        before = DimDate(checkup_year=2024, checkup_date=date(2024, 2, 1))
        after = DimDate(checkup_year=2025, checkup_date=date(2025, 2, 1))
        ldl = DimMeasure(measure_code="LDL", measure_name="LDL")
        for i in range(12):
            person = DimPerson(cms_code=f"PRIVATE-ID-{i}", full_name=f"Private name {i}")
            db.session.add(FactPersonCheckupSnapshot(person=person, date=before, bmi=22))
            db.session.add(FactPersonCheckupSnapshot(person=person, date=after, bmi=22))
            db.session.add(FactCheckupMeasurement(person=person, date=before, measure=ldl, value_numeric=80))
            db.session.add(FactCheckupMeasurement(person=person, date=after, measure=ldl, value_numeric=180 if i < 6 else 80))
        # An annual participant who must not enter the matched denominator.
        newcomer = DimPerson(cms_code="PRIVATE-NEW", full_name="Private newcomer")
        db.session.add(FactPersonCheckupSnapshot(person=newcomer, date=after, bmi=None))
        db.session.commit()
        self.client = self.app.test_client()
        self.summary = dict(available=True, headline="LDL requires attention", executive_summary="LDL moved toward less favorable results.",
            insight_packets=build_dashboard_verified_insights(generate_yoy_brief(year=2025, previous_year=2024)),
            data_signature="summary-test")
        db.session.add(ExecutiveBrief(year=2025, locale="en", brief_type="executive_dashboard", data_signature="summary-test"))
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.engine.dispose()
        self.ctx.pop()

    def test_comparison_uses_same_valid_returners_and_server_values(self):
        candidates = build_visual_candidates(year=2025, previous_year=2024)
        comparison = next(item for item in candidates if item["candidate_id"] == "year_comparison:LDL")
        self.assertEqual(comparison["evidence"]["paired"], 12)
        self.assertEqual([row["share"] for row in comparison["rows"]], [0, 0.5])
        self.assertEqual(comparison["evidence"]["change_percentage_points"], 50)
        # The single missing result suppresses the annual breakdown, including its JSON.
        self.assertFalse(any(item["candidate_id"].startswith("status_distribution:") for item in candidates))

    def test_ai_receives_only_safe_candidates_and_cannot_supply_chart_values(self):
        candidates = build_visual_candidates(year=2025, previous_year=2024)
        client = Mock(model="typhoon-test", provider="typhoon")
        client.chat.return_value = '{"candidate_id":"year_comparison:LDL"}'
        with patch("analytics.visual_insights.build_client", return_value=client):
            result = select_visual_insight(candidates)
        self.assertEqual(result["selection"], "ai")
        self.assertEqual(result["candidate"]["rows"][1]["share"], 0.5)
        prompt = client.chat.call_args.kwargs["user_prompt"]
        self.assertNotIn("PRIVATE", prompt)
        self.assertNotIn("Private name", prompt)
        self.assertNotIn("status_distribution", prompt)
        self.assertNotIn("spec", json.loads(prompt)["candidates"][0])

    def test_invalid_json_unknown_choices_and_provider_failure_use_fallback(self):
        candidates = build_visual_candidates(year=2025, previous_year=2024)
        for answer in ("bad json", '{"candidate_id":"execute_js"}',
                       '{"candidate_id":"year_comparison:LDL","value":999}', '[]'):
            with self.subTest(answer=answer), patch("analytics.visual_insights.build_client") as build:
                build.return_value.chat.return_value = answer
                self.assertEqual(select_visual_insight(candidates)["selection"], "fallback")
        with patch("analytics.visual_insights.build_client", side_effect=LocalLLMError("offline")):
            self.assertEqual(select_visual_insight(candidates)["selection"], "fallback")
        with patch("analytics.visual_insights.build_client") as build:
            self.assertEqual(select_visual_insight([])["selection"], "empty")
            build.assert_not_called()

    def test_post_fragment_manual_switch_and_no_automatic_ai_calls(self):
        client = Mock(model="typhoon-test", provider="typhoon")
        client.chat.return_value = '{"candidate_id":"year_comparison:LDL"}'
        with patch("analytics.visual_insights.build_client", return_value=client), patch("app.views.load_or_create_executive_brief", return_value=self.summary):
            response = self.client.post("/dashboard/visual-insight?year=2025&previous_year=2024&lang=en", headers={"HX-Request": "true"})
            text = response.get_data(as_text=True)
            self.assertEqual(response.status_code, 200)
            self.assertIn("AI-selected view", text)
            self.assertIn("same 12 returning participants", text)
            self.assertNotIn("<html", text)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.client.post("/dashboard/visual-insight?year=2025&previous_year=2024&lang=en", headers={"HX-Request": "true"})
            self.assertEqual(client.chat.call_count, 1)
            self.assertIn("LDL requires attention", client.chat.call_args.kwargs["user_prompt"])
            manual = self.client.get("/dashboard/visual-insight?year=2025&previous_year=2024&candidate_id=summary_patterns:LDL&lang=th")
            self.assertEqual(manual.status_code, 200)
            self.assertIn("มุมมองที่คุณเลือก", manual.get_data(as_text=True))
            self.assertEqual(client.chat.call_count, 1)
            self.assertEqual(self.client.get("/dashboard/visual-insight?year=2025&previous_year=2024&candidate_id=year_comparison:BMI&lang=th").status_code, 400)
            self.assertEqual(self.client.get("/dashboard/visual-insight?year=2025&candidate_id=bad").status_code, 400)

    def test_summary_candidates_only_explain_the_summary_findings(self):
        self.assertIn("BMI", {packet["metric"] for packet in self.summary["insight_packets"]})
        candidates = build_summary_visual_candidates(summary=self.summary, year=2025, previous_year=2024)
        self.assertTrue(candidates)
        self.assertEqual({item["indicator"] for item in candidates}, {"LDL"})
        patterns = next(item for item in candidates if item["chart_type"] == "summary_patterns")
        self.assertEqual([row["count"] for row in patterns["rows"]], [0, 6, 0])
        self.assertIn("LDL", patterns["summary_finding"])
        self.summary["insight_packets"] = []
        self.assertEqual(build_summary_visual_candidates(summary=self.summary, year=2025, previous_year=2024), [])

    def test_no_comparison_offers_status_charts_only(self):
        candidates = build_visual_candidates(year=2024, previous_year=None)
        self.assertTrue(candidates)
        self.assertTrue(all(item["chart_type"] == "status_distribution" for item in candidates))
