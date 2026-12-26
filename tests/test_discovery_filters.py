from datetime import datetime, timedelta, timezone
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from contribmatch.config import Settings
from contribmatch.database import connect
from contribmatch.main import create_app
from contribmatch.services.embeddings import index_issues
from contribmatch.services.filters import IssueFilters
from contribmatch.services.ingest import store_repository
from contribmatch.services.search import SearchService
from test_ingest import repository, issue
from test_search import Encoder


class DiscoveryFiltersTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/'filters.db'
        self.client = self.enterContext(TestClient(create_app(
            Settings(database_path=self.path, rate_limit_search_rpm=1000,
                     rate_limit_profile_rpm=1000, _env_file=None), encoder=Encoder())))
        self.now = datetime.now(timezone.utc)
        self.db = connect(self.path)
        self.addCleanup(self.db.close)
        # 60 equally relevant Python results would consume an unfiltered top-50.
        py = [dict(issue(), id=100+n, number=n+1, updated_at=self.now.isoformat(),
                   html_url=f'https://github.com/owner/repo/issues/{n+1}',
                   title='python testing', assignees=[{'login': 'assigned'}]) for n in range(60)]
        store_repository(self.db, repository(), py)
        rust = dict(repository(), id=11, full_name='owner/rust', language='Rust')
        store_repository(self.db, rust, [
            dict(issue(), id=200, number=1, title='python testing rust',
                 html_url='https://github.com/owner/rust/issues/1',
                 updated_at=(self.now-timedelta(days=7)).isoformat(),
                 labels=[{'name':'Good First Issue'}]),
            dict(issue(), id=201, number=2, title='python testing rust stale',
                 html_url='https://github.com/owner/rust/issues/2',
                 updated_at=(self.now-timedelta(days=100)).isoformat()),
        ])
        index_issues(self.db, Encoder())
        result = self.client.post('/api/v1/profiles', json={'manual_skills':'Python testing'})
        self.assertEqual(result.status_code, 200, result.text)
        self.profile_id = result.json()['id']

    def test_filters_apply_before_candidate_limits_in_all_modes(self):
        filters = IssueFilters(language='rUsT', max_age_days=7, unassigned_only=True, good_first_issue_only=True)
        for mode in ('keyword', 'semantic', 'hybrid'):
            rows = SearchService(self.db, Encoder()).search('python testing', mode=mode,
                limit=1, candidate_k=1, filters=filters, now=self.now)
            self.assertEqual([row['number'] for row in rows], [1])
            self.assertEqual(rows[0]['repository'], 'owner/rust')
        # An issue exactly on the boundary is included; one second later excludes it.
        self.assertEqual(SearchService(self.db, Encoder()).search('python testing',
            filters=filters, now=self.now+timedelta(seconds=1)), [])
        filters.max_age_days = 6
        self.assertEqual(SearchService(self.db, Encoder()).search('python testing',
            filters=filters, now=self.now), [])

    def test_workshop_collections_filter_before_ranking(self):
        collections = self.client.get('/api/v1/workshops').json()['collections']
        self.assertEqual(collections['Rust projects'], ['owner/rust'])
        for mode in ('keyword', 'hybrid', 'semantic'):
            response = self.client.get('/api/v1/search', params={
                'q': 'python testing', 'mode': mode, 'repositories': 'owner/rust,owner/missing'})
            self.assertEqual([item['repo'] for item in response.json()['results']], ['owner/rust'] * 2)
        response = self.client.get(f'/api/v1/recommend/{self.profile_id}', params={
            'repositories': 'owner/rust', 'good_first_issue_only': True})
        self.assertEqual([item['repo'] for item in response.json()['recommendations']], ['owner/rust'])

    def test_search_api_filters_and_stable_pagination(self):
        query = {'q':'python testing','mode':'keyword','limit':10}
        first = self.client.get('/api/v1/search', params=query).json()
        second = self.client.get('/api/v1/search', params=dict(query, offset=10)).json()
        self.assertTrue(first['has_more'])
        self.assertEqual(second['offset'], 10)
        ids = {row['issue_id'] for row in first['results']}
        self.assertFalse(ids & {row['issue_id'] for row in second['results']})
        combined = self.client.get('/api/v1/search', params=dict(query, limit=20)).json()
        self.assertEqual(first['results']+second['results'], combined['results'])
        filtered = self.client.get('/api/v1/search', params=dict(query, language='rust',
            max_age_days=30, unassigned_only=True, good_first_issue_only=True)).json()
        self.assertEqual(len(filtered['results']), 1)
        self.assertFalse(filtered['has_more'])
        self.assertEqual(filtered['results'][0]['assignee_count'], 0)
        self.assertEqual(filtered['results'][0]['freshness_bucket'], 'active')
        self.assertEqual(filtered['results'][0]['language'], 'Rust')

    def test_recommendation_filters_paging_and_weighted_scores(self):
        path = f'/api/v1/recommend/{self.profile_id}'
        filtered = self.client.get(path, params={'language':'Rust','unassigned_only':True,
            'good_first_issue_only':True,'max_age_days':30}).json()
        self.assertEqual(len(filtered['recommendations']), 1)
        self.assertEqual(filtered['recommendations'][0]['repo'], 'owner/rust')
        first = self.client.get(path, params={'limit':10}).json()
        second = self.client.get(path, params={'limit':10,'offset':10}).json()
        self.assertTrue(first['has_more'])
        self.assertEqual(second['recommendations'][0]['rank'], 11)
        self.assertFalse({row['issue_id'] for row in first['recommendations']} &
                         {row['issue_id'] for row in second['recommendations']})
        for row in first['recommendations']:
            # Published heuristic contract: weights .45/.25/.15/.10/.05, sum one.
            self.assertEqual(row['score_weights'], {'cosine':.45, 'skill_overlap':.25,
                'difficulty_match':.15, 'recency':.10, 'engagement':.05})
            self.assertAlmostEqual(row['match_score'], sum(row['score_components'][key]*weight
                for key,weight in row['score_weights'].items()))

    def test_invalid_inputs_and_sql_literals(self):
        for path in ('/api/v1/search', f'/api/v1/recommend/{self.profile_id}'):
            for params in ({'max_age_days':0}, {'max_age_days':3651}, {'offset':-1},
                           {'language':'x'*61}, {'unassigned_only':'bad'}):
                query = dict(params, q='python') if path.endswith('/search') else params
                self.assertEqual(self.client.get(path, params=query).status_code, 422)
        for language in ("Rust' OR 1=1 --", 'UnknownLanguage'):
            result = self.client.get('/api/v1/search', params={'q':'python','language':language}).json()
            self.assertEqual(result['results'], [])

    def test_filtered_keyword_search_never_loads_encoder(self):
        class OfflineEncoder:
            model_name = 'missing-model'

            def encode(self, texts):
                raise AssertionError('Keyword filtering must work offline')

        rows = SearchService(self.db, OfflineEncoder()).search('rust', mode='keyword',
            filters=IssueFilters(language='Rust', good_first_issue_only=True))
        self.assertEqual([row['number'] for row in rows], [1])
