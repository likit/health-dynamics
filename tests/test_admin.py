import re
import unittest
from werkzeug.security import generate_password_hash
from app import create_app, db
from app.models import AdminUser, DimCampus, DimOrganization, OrganizationCampusMapping, ReferenceDataAudit
from etl.organization_schema import upgrade_organization_schema


class Config:
    TESTING = True
    SECRET_KEY = 'test-secret'
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SQLALCHEMY_TRACK_MODIFICATIONS = False


class AdminTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app(Config)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        db.session.add(AdminUser(username='admin', password_hash=generate_password_hash('test-password-long')))
        db.session.add(DimOrganization(organization_code='SCI', name='Science'))
        db.session.commit()
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.ctx.pop()

    def token(self, path='/admin/login'):
        response = self.client.get(path)
        return re.search(r'name="csrf_token" value="([^"]+)"', response.text)[1]

    def login(self):
        token = self.token()
        response = self.client.post('/admin/login', data=dict(username='admin', password='test-password-long', csrf_token=token))
        self.assertEqual(response.status_code, 302)

    def test_access_and_csrf(self):
        self.assertEqual(self.client.get('/admin/').status_code, 302)
        self.assertEqual(self.client.post('/admin/campuses/new', data={'name':'Hidden'}).status_code, 400)
        token = self.token()
        self.assertIn('Invalid username', self.client.post('/admin/login', data=dict(username='admin', password='wrong', csrf_token=token)).text)
        self.assertEqual(self.client.post('/admin/campuses/new', data={'name':'Hidden', 'csrf_token':token}).status_code, 302)
        self.assertEqual(DimCampus.query.count(), 0)
        self.login()
        token = self.token('/admin/')
        self.client.post('/admin/logout', data={'csrf_token':token})
        self.assertEqual(self.client.get('/admin/').status_code, 302)

    def test_reference_changes_audited_and_upgrade_preserves_mapping(self):
        self.login()
        token = self.token('/admin/')
        response = self.client.post('/admin/campuses/new', data=dict(name='Campus A', latitude='13.8', longitude='100.3', csrf_token=token))
        self.assertEqual(response.status_code, 302)
        campus = DimCampus.query.one()
        self.client.post(f'/admin/campuses/{campus.campus_key}/edit', data=dict(name='Renamed', latitude='', longitude='', csrf_token=token))
        data=dict(organization='Science (SCI)', campus_key=campus.campus_key, csrf_token=token)
        self.client.post('/admin/mappings', data=data)
        self.client.post('/admin/mappings', data=data)
        self.assertEqual(OrganizationCampusMapping.query.count(), 1)
        upgrade_organization_schema()
        self.assertEqual(OrganizationCampusMapping.query.count(), 1)
        audit = ReferenceDataAudit.query.filter_by(entity='campus').order_by(ReferenceDataAudit.audit_key.desc()).first()
        self.assertIn('Campus A', audit.before_json)
        self.assertIn('Renamed', audit.after_json)
        self.assertEqual(audit.username, 'admin')
        mapping = OrganizationCampusMapping.query.one()
        self.client.post(f'/admin/mappings/{mapping.mapping_key}/remove', data={'csrf_token':token})
        self.assertEqual(OrganizationCampusMapping.query.count(), 0)
        self.assertEqual(ReferenceDataAudit.query.count(), 4)

    def test_invalid_coordinates_and_unresolved_organization(self):
        self.login()
        token = self.token('/admin/')
        for lat, lon in [('nan','100'), ('13',''), ('91','100')]:
            self.assertEqual(self.client.post('/admin/campuses/new', data=dict(name='Invalid',latitude=lat,longitude=lon,csrf_token=token)).status_code, 200)
        self.assertEqual(DimCampus.query.count(), 0)
        self.assertEqual(self.client.post('/admin/mappings', data=dict(organization='invented',campus_key='1',csrf_token=token)).status_code, 400)

    def test_create_admin_command(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(args=['create-admin','new-admin'], input='a-long-new-password\na-long-new-password\n')
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertNotEqual(AdminUser.query.filter_by(username='new-admin').one().password_hash, 'a-long-new-password')

    def test_default_secret_disables_admin(self):
        self.app.config['SECRET_KEY'] = 'dev-secret-key'
        self.assertEqual(self.client.get('/admin/login').status_code, 503)
