import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from contribmatch.config import Settings
from contribmatch.database import connect
from contribmatch.main import create_app
from contribmatch.services.embeddings import index_issues
from contribmatch.services.github_client import GitHubRateLimitError
from contribmatch.services.ingest import store_repository
from contribmatch.services.profile import save_profile
from test_ingest import issue, repository
from test_search import Encoder


class ReliabilityTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path=Path(folder.name)/'test.db'
        self.encoder=Encoder()
        self.client=self.enterContext(TestClient(create_app(Settings(
            database_path=self.path,agent_enabled=True,llm_provider='test',llm_model='fake',
            agent_input_usd_per_million='1',agent_output_usd_per_million='1',
            agent_daily_usd_limit='1',agent_total_usd_limit='2',
            agent_daily_request_limit=10,agent_total_request_limit=20,
            _env_file=None),encoder=self.encoder)))

    def test_empty_vector_index_does_not_load_model(self):
        db=connect(self.path)
        try:
            store_repository(db,repository(),[issue()])
        finally:
            db.close()
        with patch.object(self.encoder,'encode',side_effect=AssertionError('must not load')):
            result=self.client.get('/api/v1/search',params={'q':'python'})
            self.assertEqual(result.status_code,200)
            self.assertEqual(result.json()['results'][0]['match_method'],'keyword_rrf')
            self.assertEqual(self.client.get('/api/v1/search',params={'q':'python','mode':'semantic'}).json()['results'],[])

    def test_no_public_signals_requires_manual_skills(self):
        signals={'github_username':'octocat','display_name':'Octocat','languages':{},'topics':[]}
        with patch('contribmatch.api.profiles.github_signals',new=AsyncMock(return_value=signals)):
            result=self.client.post('/api/v1/profiles',json={'github_username':'octocat'})
            self.assertEqual(result.status_code,422)
            self.assertIn('manually',result.json()['detail'])
            self.assertEqual(self.client.post('/api/v1/profiles',json={
                'github_username':'octocat','manual_skills':'Python'}).status_code,200)

    def test_rate_limit_uses_cached_signals_with_warning(self):
        with patch('contribmatch.api.profiles.github_signals',new=AsyncMock(return_value={
            'github_username':'octocat','display_name':'Octocat','languages':{'Python':1},'topics':[]})):
            self.assertEqual(self.client.post('/api/v1/profiles',json={'github_username':'octocat'}).status_code,200)
        with patch('contribmatch.api.profiles.github_signals',new=AsyncMock(side_effect=GitHubRateLimitError(60))):
            result=self.client.post('/api/v1/profiles',json={'github_username':'OCTOCAT'})
            self.assertEqual(result.status_code,200,result.text)
            self.assertEqual(result.json()['id'],1)
            self.assertTrue(result.json()['warnings'])

    def test_uncached_rate_limit_reports_retry_after(self):
        with patch('contribmatch.api.profiles.github_signals',new=AsyncMock(side_effect=GitHubRateLimitError(60))):
            result=self.client.post('/api/v1/profiles',json={'github_username':'octocat'})
            self.assertEqual(result.status_code,503)
            self.assertEqual(result.headers['retry-after'],'61')

    def test_setup_runtime_error_falls_back_without_leaking(self):
        def broken():
            raise RuntimeError('private credential')
        self.client.app.state.agent_model_factory=broken
        result=self.client.post('/api/v1/agent/chat',json={'message':'Find issues'})
        self.assertEqual(result.status_code,503)
        self.assertEqual(result.json()['agent_status'],'partial')
        self.assertNotIn('private credential',result.text)

    def test_busy_encoder_does_not_block_agent_fallback(self):
        self.assertEqual(self.client.post('/api/v1/profiles',json={'manual_skills':'Python'}).status_code,200)
        self.client.app.state.agent_model_factory=lambda: (_ for _ in ()).throw(ValueError('setup'))
        lock=self.client.app.state.search_lock
        lock.acquire()
        try:
            result=self.client.post('/api/v1/agent/chat',json={'message':'Find issues','profile_id':1})
            self.assertEqual(result.status_code,503)
            self.assertEqual(result.json()['response']['recommendations'],[])
        finally:
            lock.release()
