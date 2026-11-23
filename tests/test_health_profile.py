import json
import unittest
from datetime import date
from unittest.mock import patch

from app import create_app, db
from app.models import DimDate, DimPerson, DimMeasure, FactPersonCheckupSnapshot, FactCheckupMeasurement
from analytics.health_profile import build_health_profile
from analytics.risk_rules import classify_bmi_category, classify_status


class Config:
    TESTING = True
    SECRET_KEY = "test"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MIN_CELL_SIZE = 2


class HealthProfileTest(unittest.TestCase):
    def test_bmi_cutoffs_cover_boundaries_and_classify_underweight(self):
        values = [18, 18.499, 18.5, 22.99, 23, 24.99, 25, 29.99, 30]
        self.assertEqual([classify_bmi_category(value) for value in values],
                         ["underweight", "underweight", "healthy_weight", "healthy_weight",
                          "overweight", "overweight", "obesity_i", "obesity_i", "obesity_ii"])
        self.assertEqual([classify_status("BMI", value) for value in values],
                         ["abnormal", "abnormal", "normal", "normal",
                          "borderline", "borderline", "abnormal", "abnormal", "abnormal"])

    def setUp(self):
        self.app = create_app(Config)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        day = DimDate(checkup_year=2025, checkup_date=date(2025, 1, 1))
        later = DimDate(checkup_year=2026, checkup_date=date(2026, 1, 1))
        ldl = DimMeasure(measure_code="LDL", measure_name="LDL")
        for i, bmi in enumerate([22, 22, 24, 24, 30, 30, None, None]):
            person = DimPerson(cms_code=f"private-{i}", full_name=f"Private name {i}")
            db.session.add(FactPersonCheckupSnapshot(person=person, date=day, bmi=bmi))
            db.session.add(FactPersonCheckupSnapshot(person=person, date=later, bmi=40))
            db.session.add(FactCheckupMeasurement(person=person, date=day, measure=ldl, value_numeric=80))
        db.session.commit()
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.engine.dispose()
        self.ctx.pop()

    def test_distribution_and_denominators_use_selected_year(self):
        card = build_health_profile(year=2025, minimum_cell_size=2)
        self.assertEqual((card["total"], card["known"], card["missing"], card["abnormal"]), (8, 6, 2, 2))
        self.assertAlmostEqual(card["abnormal_percent"], 100 / 3)
        self.assertEqual([row["share"] for row in card["rows"]], [0, 0.25, 0.25, 0, 0.25, 0.25])
        spec = json.dumps(card["spec"])
        self.assertNotIn("private-", spec)
        self.assertNotIn("Private name", spec)
        self.assertEqual(build_health_profile(year=2026, minimum_cell_size=2)["abnormal_percent"], 100)

    def test_suppression_has_no_embedded_counts_or_chart_data(self):
        card = build_health_profile(year=2025, minimum_cell_size=5)
        self.assertTrue(card["suppressed"])
        self.assertIsNone(card["spec"])
        self.assertEqual(card["rows"], [])
        self.assertNotIn("abnormal_percent", card)

    def test_live_indicator_updates_and_no_data(self):
        response = self.client.get("/dashboard/health-profile?year=2025&indicator=LDL&lang=en", headers={"HX-Request": "true"})
        text = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("0.0%", text)
        self.assertIn('value="LDL" selected', text)
        self.assertNotIn("<html", text)
        self.assertIn("data-health-profile-spec", text)
        self.assertIn("Reference criteria used in this chart", text)
        self.assertIn("99 &lt; x ≤ 159", text)
        hdl = self.client.get("/dashboard/health-profile?year=2025&indicator=HDL&lang=en").get_data(as_text=True)
        self.assertIn("40 ≤ x &lt; 60", hdl)
        self.assertEqual(self.client.get("/dashboard/health-profile?year=2025&indicator=bad").status_code, 400)
        with patch("app.views.current_reporting_year", return_value=2027):
            empty = self.client.get("/dashboard/health-profile?year=2027&lang=en").get_data(as_text=True)
            self.assertIn("No screening data", empty)
            self.assertNotIn("data-health-profile-spec", empty)

    def test_latest_missing_result_does_not_reuse_older_result(self):
        later = DimDate(checkup_year=2025, checkup_date=date(2025, 12, 1))
        person = DimPerson.query.first()
        db.session.add(FactPersonCheckupSnapshot(person=person, date=later, bmi=None))
        db.session.commit()
        card = build_health_profile(year=2025, minimum_cell_size=1)
        self.assertEqual(card["missing"], 3)

    def test_tg_hdl_ratio_pairs_results_by_person_and_checkup_date(self):
        day = DimDate.query.filter_by(checkup_year=2025).one()
        later = DimDate(checkup_year=2025, checkup_date=date(2025, 12, 1))
        tg = DimMeasure(measure_code="TG", measure_name="TG", unit="mg/dL")
        hdl = DimMeasure(measure_code="HDL", measure_name="HDL", unit="mg/dL")
        first, second, unmatched = DimPerson.query.order_by(DimPerson.person_key).limit(3).all()
        for person, visit, measure, value in [
            (first, day, tg, 100), (first, day, hdl, 50), (first, later, tg, 300),
            (second, day, tg, 200), (second, day, hdl, 50),
            (unmatched, day, tg, 150), (unmatched, later, hdl, 50),
        ]:
            db.session.add(FactCheckupMeasurement(person=person, date=visit, measure=measure, value_numeric=value))
        db.session.commit()

        card = build_health_profile(year=2025, indicator="TG_HDL_RATIO", minimum_cell_size=2)
        self.assertEqual((card["total"], card["known"]), (8, 2))
        self.assertEqual((card["lower_quartile"], card["median"], card["upper_quartile"]), (2.5, 3, 3.5))
        hidden = build_health_profile(year=2025, indicator="TG_HDL_RATIO", minimum_cell_size=3)
        self.assertTrue(hidden["suppressed"])
        self.assertNotIn("median", hidden)
        response = self.client.get("/dashboard/health-profile?year=2025&indicator=TG_HDL_RATIO&lang=en")
        self.assertEqual(response.status_code, 200)
        self.assertIn("2.50–3.50", response.text)
        self.assertIn("All records are treated as fasting", response.text)
        self.assertNotIn("Abnormal results", response.text)
