from concurrent.futures import ThreadPoolExecutor
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch
import sqlite3

from fastapi.testclient import TestClient

from contribmatch.config import Settings
from contribmatch.database import connect
from contribmatch.main import create_app
from contribmatch.services.embeddings import index_issues
from contribmatch.services.ingest import store_repository
from test_ingest import repository, issue
from test_search import Encoder


class APITests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'test.db'
        self.client = self.enterContext(TestClient(create_app(
            Settings(database_path=self.path, _env_file=None), encoder=Encoder())))
        db = connect(self.path)
        try:
            store_repository(db, repository(), [issue()])
            index_issues(db, Encoder())
        finally:
            db.close()

    def test_health_and_docs(self):
        result = self.client.get('/api/v1/health')
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()['issues_count'], 1)
        self.assertEqual(result.json()['indexed_issues_count'], 1)
        self.assertFalse(result.json()['llm_available'])
        self.assertEqual(self.client.get('/docs').status_code, 200)
        self.assertIn('/api/v1/search', self.client.get('/openapi.json').json()['paths'])

    def test_search_contract_all_modes(self):
        for mode in ('keyword', 'semantic', 'hybrid'):
            response = self.client.get('/api/v1/search', params={'q': 'python testing', 'mode': mode})
            self.assertEqual(response.status_code, 200, response.text)
            data = response.json()
            self.assertEqual(data['total_results'], 1)
            self.assertEqual(data['results'][0]['labels'], ['bug'])
            self.assertEqual(data['results'][0]['snippet'], '')
            self.assertEqual(data['results'][0]['number'], 1)
            self.assertGreater(data['results'][0]['match_score'], 0)

    def test_invalid_parameters(self):
        for params in ({}, {'q': ''}, {'q': '  '}, {'q': 'x', 'limit': 0},
                       {'q': 'x', 'limit': 101}, {'q': 'x', 'mode': 'bad'},
                       {'q': 'x', 'state': 'closed'}, {'q': 'x'*2001}):
            self.assertEqual(self.client.get('/api/v1/search', params=params).status_code, 422)

    def test_missing_model_is_503_and_keyword_still_works(self):
        with patch.object(self.client.app.state.encoder, 'encode', side_effect=OSError('private/path')):
            response = self.client.get('/api/v1/search', params={'q': 'python'})
            self.assertEqual(response.status_code, 503)
            self.assertNotIn('private/path', response.text)
            self.assertEqual(self.client.get('/api/v1/search', params={'q': 'python', 'mode': 'keyword'}).status_code, 200)

    def test_keyword_search_completes_while_model_is_encoding(self):
        encoding = Event()
        release = Event()
        encode = self.client.app.state.encoder.encode

        def slow_encode(texts):
            encoding.set()
            if not release.wait(timeout=15):
                raise AssertionError('Test did not release the encoder')
            return encode(texts)

        def search(mode):
            return self.client.get('/api/v1/search', params={'q': 'python', 'mode': mode})

        with patch.object(self.client.app.state.encoder, 'encode', side_effect=slow_encode):
            with ThreadPoolExecutor(max_workers=2) as requests:
                hybrid = requests.submit(search, 'hybrid')
                try:
                    self.assertTrue(encoding.wait(timeout=5))
                    keyword = requests.submit(search, 'keyword').result(timeout=5)
                    self.assertEqual(keyword.status_code, 200, keyword.text)
                    self.assertEqual(keyword.json()['results'][0]['match_method'], 'keyword_rrf')
                finally:
                    release.set()
                self.assertEqual(hybrid.result(timeout=5).status_code, 200)

    def test_database_error_is_safe_503(self):
        with patch('contribmatch.api.admin.connect', side_effect=sqlite3.OperationalError('private/path')):
            response = self.client.get('/api/v1/health')
            self.assertEqual(response.status_code, 503)
            self.assertNotIn('private/path', response.text)

    def test_empty_keyword_results(self):
        result = self.client.get('/api/v1/search', params={'q': 'nonexistentterm', 'mode': 'keyword'})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()['results'], [])


if __name__ == '__main__':
    unittest.main()
