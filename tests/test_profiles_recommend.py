import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from contribmatch.config import Settings
from contribmatch.database import connect
from contribmatch.main import create_app
from contribmatch.services.embeddings import index_issues
from contribmatch.services.ingest import store_repository
from contribmatch.services.profile import github_signals
from test_ingest import issue, repository
from test_search import Encoder


class ProfileRankingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/'test.db'
        self.encoder = Encoder()
        self.client = self.enterContext(TestClient(create_app(
            Settings(database_path=self.path, _env_file=None), encoder=self.encoder)))
        db = connect(self.path)
        try:
            repo = dict(repository(), language=None, topics=[])
            store_repository(db, repo, [issue(), dict(issue(), id=21, number=2, title='rust compiler',
                                                    html_url='https://github.com/owner/repo/issues/2')])
            index_issues(db, self.encoder)
        finally:
            db.close()

    def test_distinct_profiles_change_rankings_and_persist(self):
        top = []
        for skills in ('Python testing', 'Rust compilers'):
            response = self.client.post('/api/v1/profiles', json={'manual_skills': skills})
            self.assertEqual(response.status_code, 200, response.text)
            profile_id = response.json()['id']
            result = self.client.get(f'/api/v1/recommend/{profile_id}?limit=2')
            self.assertEqual(result.status_code, 200, result.text)
            results = result.json()['recommendations']
            self.assertEqual(len(results), 2)
            self.assertEqual(results[0]['rank'], 1)
            self.assertIsNone(results[0]['estimated_effort'])
            self.assertIn('cosine', results[0]['score_components'])
            top.append(results[0]['title'])
        self.assertEqual(top, ['python testing', 'rust compiler'])
        db = connect(self.path)
        try:
            self.assertEqual(db.execute('SELECT count(*) FROM recommendations').fetchone()[0], 4)
        finally:
            db.close()

    def test_validation_and_missing_profile(self):
        for payload in ({}, {'manual_skills': '   '}, {'github_username': '../bad'},
                        {'manual_skills': 'Python', 'experience_level': 'expert'}):
            self.assertEqual(self.client.post('/api/v1/profiles', json=payload).status_code, 422)
        self.assertEqual(self.client.get('/api/v1/recommend/999').status_code, 404)
        self.assertEqual(self.client.get('/api/v1/recommend/1?limit=51').status_code, 422)

    def test_failed_encoding_does_not_store_profile(self):
        with patch.object(self.encoder, 'encode', side_effect=RuntimeError('private/path')):
            result = self.client.post('/api/v1/profiles', json={'manual_skills': 'Python'})
        self.assertEqual(result.status_code, 503)
        self.assertNotIn('private/path', result.text)
        db = connect(self.path)
        try:
            self.assertEqual(db.execute('SELECT count(*) FROM developer_profiles').fetchone()[0], 0)
        finally:
            db.close()


class GitHubSignalsTests(unittest.IsolatedAsyncioTestCase):
    async def test_language_weights_exclude_forks(self):
        class Client:
            async def get_user(self, username):
                return {'login': username, 'name': None}

            async def get_user_repos(self, username, limit):
                return [{'language': 'Python', 'topics': ['testing']},
                        {'language': 'Rust', 'topics': [], 'fork': False},
                        {'language': 'Java', 'topics': ['ignored'], 'fork': True}]

        signals = await github_signals(Client(), 'octocat')
        self.assertEqual(signals['languages'], {'Python': .5, 'Rust': .5})
        self.assertEqual(signals['topics'], ['testing'])


if __name__ == '__main__':
    unittest.main()
