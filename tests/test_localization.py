import os
import tempfile
import unittest

from app import create_app, db
from app.health_dynamics.localization import translate


class TestConfig:
    TESTING = True
    SQLALCHEMY_DATABASE_URI = ""
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SECRET_KEY = "test"
    LOCAL_LLM_BASE_URL = "http://localhost:11434/v1"
    LOCAL_LLM_MODEL = "ministral-3:3b"
    LOCAL_LLM_API_KEY = "ollama"


class LocalizationTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        TestConfig.SQLALCHEMY_DATABASE_URI = f"sqlite:///{self.db_path}"
        self.app = create_app(TestConfig)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        db.session.remove()
        db.drop_all()
        self.ctx.pop()
        os.close(self.db_fd)
        os.unlink(self.db_path)

    def test_translate_helper_supports_thai_and_english(self) -> None:
        self.assertEqual(translate("base.nav.dashboard", locale="en"), "Dashboard")
        self.assertEqual(translate("base.nav.dashboard", locale="th"), "แดชบอร์ด")
        self.assertEqual(translate("dashboard.brief.executive_summary", locale="th"), "สรุปสำหรับผู้บริหาร")

    def test_dashboard_query_param_selects_thai_locale(self) -> None:
        response = self.client.get("/dashboard?lang=th")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn('lang="th"', html)
        self.assertIn("แดชบอร์ด", html)
        self.assertIn('href="/dashboard?lang=en"', html)
        self.assertIn('fetch("/dashboard/ask-ai?lang=th"', html)

    def test_thai_dashboard_prioritizes_archetypes_and_links_to_evidence(self) -> None:
        response = self.client.get("/dashboard?lang=th")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn("การวิเคราะห์อาร์คีไทป์", html)
        self.assertNotIn("เหตุผลสำคัญ", html)
        self.assertIn("ดูหลักฐานสนับสนุน", html)
        self.assertIn('href="/dashboard/evidence?lang=th"', html)
        self.assertLess(html.index("การวิเคราะห์อาร์คีไทป์"), html.index("นักวิเคราะห์สุขภาพประชากรของคุณ"))
        self.assertNotIn("การสำรวจที่แนะนำ", html)
        self.assertNotIn("Health Movement Analysis", html)

    def test_thai_supporting_evidence_page_keeps_detailed_sections(self) -> None:
        response = self.client.get("/dashboard/evidence?lang=th")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn('lang="th"', html)
        self.assertIn("หลักฐานสนับสนุน", html)
        self.assertIn("กลับไปแดชบอร์ดผู้บริหาร", html)
        self.assertIn("Health Movement Analysis", html)
        self.assertNotIn("การวิเคราะห์อาร์คีไทป์", html)

    def test_dashboard_cookie_persists_selected_locale(self) -> None:
        first_response = self.client.get("/dashboard?lang=th")
        self.assertEqual(first_response.status_code, 200)

        second_response = self.client.get("/dashboard")
        html = second_response.get_data(as_text=True)
        self.assertIn('lang="th"', html)


if __name__ == "__main__":
    unittest.main()
