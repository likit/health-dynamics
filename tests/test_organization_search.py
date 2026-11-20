import unittest
from datetime import date

from app import create_app, db
from app.models import DimDate, DimOrganization, DimPerson, FactPersonCheckupSnapshot


class Config:
    TESTING = True
    SECRET_KEY = "test"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MIN_CELL_SIZE = 5


class OrganizationSearchTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app(Config)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        root = DimOrganization(organization_code="MU", name="มหาวิทยาลัยมหิดล")
        faculty = DimOrganization(organization_code="MU-SCI", name="คณะวิทยาศาสตร์", parent=root)
        child = DimOrganization(organization_code="BIO", name="Biology", parent=faculty)
        other = DimOrganization(organization_code="OTHER", name="Other institution")
        db.session.add_all([root, faculty, child, other])
        day = DimDate(checkup_date=date(2025, 1, 1), checkup_year=2025)
        db.session.add(day)
        for i in range(6):
            person = DimPerson(cms_code=str(i), full_name=f"Private name {i}")
            db.session.add(FactPersonCheckupSnapshot(person=person, date=day, organization=child if i < 5 else other))
        db.session.commit()
        self.root_key, self.faculty_key, self.other_key = root.organization_key, faculty.organization_key, other.organization_key
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.engine.dispose()
        self.ctx.pop()

    def test_search_by_thai_name_or_code(self):
        for query in ("วิทยาศาสตร์", "mu-sci"):
            response = self.client.get("/", query_string={"q": query})
            text = response.get_data(as_text=True)
            self.assertEqual(response.status_code, 200)
            self.assertIn("คณะวิทยาศาสตร์", text)
            self.assertNotIn("Other institution", text)
            self.assertIn(f"organization_id={self.faculty_key}", text)

    def test_no_match_and_literal_wildcards(self):
        for query in ("unknown organization", "%", "_"):
            self.assertIn("No organizations match", self.client.get("/", query_string={"q": query}).get_data(as_text=True))

    def test_parent_rollup_and_small_cell_suppression(self):
        text = self.client.get(f"/organizations/{self.root_key}").get_data(as_text=True)
        self.assertIn("<td>5</td><td>5</td>", text)
        self.assertNotIn("Private name", text)
        other = self.client.get(f"/organizations/{self.other_key}").get_data(as_text=True)
        self.assertIn("Suppressed", other)
        self.assertEqual(self.client.get("/organizations/99999").status_code, 404)

    def test_thai_and_empty_database(self):
        self.assertIn("ค้นหาหน่วยงาน", self.client.get("/?lang=th").get_data(as_text=True))
        initial = self.client.get("/?lang=en").get_data(as_text=True)
        self.assertNotIn(f"organization_id={self.faculty_key}", initial)
        self.assertNotIn("Other institution", initial)
        db.drop_all()
        db.create_all()
        self.assertIn("Start typing", self.client.get("/?lang=en").get_data(as_text=True))

    def test_live_search_returns_results_only_and_clears_on_empty_query(self):
        response = self.client.get("/", query_string={"q": "วิทยาศาสตร์", "lang": "th"}, headers={"HX-Request": "true"})
        text = response.get_data(as_text=True)
        self.assertIn(f"organization_id={self.faculty_key}", text)
        self.assertIn("ผลการค้นหา", text)
        self.assertNotIn("<html", text)
        self.assertIn("HX-Request", response.headers["Vary"])
        for query in ("", "   "):
            cleared = self.client.get("/", query_string={"q": query, "lang": "en"}, headers={"HX-Request": "true"}).get_data(as_text=True)
            self.assertIn("Start typing", cleared)
            self.assertNotIn("/organizations/", cleared)
