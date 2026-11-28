import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from fastapi.testclient import TestClient
from pydantic import ValidationError

from contribmatch.config import Settings
from contribmatch.main import create_app
from test_search import Encoder


class DemoAccessTests(unittest.TestCase):
    def test_restricted_demo_validates_password_and_disables_paid_agent(self):
        for options in ({}, {'demo_access_password': 'short'},
                        {'demo_access_password': 'x'*32, 'agent_enabled': True}):
            with self.assertRaises(ValidationError):
                Settings(restricted_demo=True, _env_file=None, **options)

    def test_password_protects_ui_data_and_docs_but_not_health(self):
        with tempfile.TemporaryDirectory() as folder:
            factory = Mock(side_effect=AssertionError('Provider must never be constructed'))
            password = 'synthetic-demo-password-for-tests-only'
            settings = Settings(database_path=Path(folder)/'demo.db', restricted_demo=True,
                                demo_access_password=password, _env_file=None)
            with TestClient(create_app(settings, encoder=Encoder(), model_factory=factory)) as client:
                self.assertEqual(client.get('/api/v1/health').status_code, 200)
                for path in ('/', '/docs', '/openapi.json', '/static/app.js',
                             '/api/v1/search?q=python', '/api/v1/recommend/1'):
                    response = client.get(path)
                    self.assertEqual(response.status_code, 401, path)
                    self.assertIn('Basic', response.headers['www-authenticate'])
                    self.assertNotIn(password, response.text)
                for header in ('Basic !!!', 'Basic /w==', 'Bearer not-a-password'):
                    self.assertEqual(client.get('/', headers={'Authorization':header}).status_code, 401)
                self.assertEqual(client.get('/', auth=('wrong', password)).status_code, 401)
                self.assertEqual(client.get('/', auth=('demo', 'wrong')).status_code, 401)
                self.assertEqual(client.post('/api/v1/profiles', json={'manual_skills':'Python'}).status_code, 401)
                profile = client.post('/api/v1/profiles', json={'manual_skills':'Python'}, auth=('demo',password))
                self.assertEqual(profile.status_code, 200, profile.text)
                result = client.get(f"/api/v1/recommend/{profile.json()['id']}", auth=('demo',password))
                self.assertEqual(result.status_code, 200)
                self.assertEqual(result.headers['cache-control'], 'no-store')
                self.assertEqual(client.get('/', auth=('demo',password)).status_code, 200)
                self.assertEqual(client.post('/api/v1/agent/chat', json={'message':'Help'},
                                             auth=('demo',password)).status_code, 503)
                factory.assert_not_called()
