import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from contribmatch.config import Settings
from contribmatch.main import create_app


class UITests(unittest.TestCase):
    def test_page_assets_and_credit_opt_in(self):
        with tempfile.TemporaryDirectory() as folder:
            app = create_app(Settings(database_path=Path(folder)/'db.sqlite', _env_file=None))
            with TestClient(app) as client:
                page = client.get('/')
                self.assertEqual(page.status_code,200)
                self.assertIn('data-agent-enabled="false"',page.text)
                for form in ('profile-form','search-form','agent-form'):
                    self.assertIn(f'id="{form}"',page.text)
                self.assertIn('provider credits',page.text)
                self.assertIn("script-src 'self'",page.headers['content-security-policy'])
                self.assertNotIn('__AGENT_ENABLED__',page.text)
                for asset in ('app.js','app.css'):
                    self.assertEqual(client.get('/static/'+asset).status_code,200)
                self.assertEqual(client.get('/api/v1/health').json()['issues_count'],0)

    def test_enabled_state_is_explicit(self):
        with tempfile.TemporaryDirectory() as folder:
            app=create_app(Settings(database_path=Path(folder)/'db.sqlite',agent_enabled=True,_env_file=None))
            with TestClient(app) as client:
                self.assertIn('data-agent-enabled="true"',client.get('/').text)
