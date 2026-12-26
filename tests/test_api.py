import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch
import sqlite3

import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient

from contribmatch.config import Settings
from contribmatch.database import connect
from contribmatch.main import create_app
from contribmatch.services.embeddings import index_issues
from contribmatch.services.github_client import GitHubClient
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

    def test_start_issue_checks_identity_and_keeps_status_when_guide_is_missing(self):
        guide = 'https://github.com/owner/repo/blob/main/CONTRIBUTING.md'
        payload = {'id': 20, 'number': 1, 'html_url': 'https://github.com/owner/repo/issues/1',
                   'state': 'closed', 'assignees': [{'login': 'someone'}]}

        def respond(request):
            self.assertNotIn('authorization', request.headers)
            if request.url.path == '/repos/owner/repo/issues/1':
                return httpx.Response(200, json=payload)
            self.assertEqual(request.url.path, '/repos/owner/repo/community/profile')
            if guide is None:
                return httpx.Response(404)
            return httpx.Response(200, json={'files': {'contributing': {'html_url': guide}}})

        def client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        with patch('contribmatch.api.search.GitHubClient', side_effect=client):
            url = '/api/v1/search/1/start'
            self.assertEqual(self.client.get(url).json()['guide'], guide)
            guide = None
            checked = self.client.get(url).json()
            self.assertEqual((checked['state'], checked['assignees'], checked['guide']), ('closed', 1, None))
            self.assertEqual(checked['brief']['availability'], 'closed')
            payload['id'] = 99
            self.assertEqual(self.client.get(url).status_code, 502)
            self.assertEqual(self.client.get('/api/v1/search/999/start').status_code, 404)

    def test_start_rejects_mismatched_identity_before_fetching_other_evidence(self):
        valid = {'id': 20, 'number': 1, 'html_url': 'https://github.com/owner/repo/issues/1',
                 'state': 'open', 'locked': False, 'assignees': []}
        payload = valid
        requests = []

        def respond(request):
            requests.append(request.url.path)
            self.assertEqual(request.url.path, '/repos/owner/repo/issues/1')
            return httpx.Response(200, json=payload)

        def client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        changes = [{'html_url': 'https://github.com/new-owner/moved/issues/1'}, {'number': 2},
                   {'number': True}, {'number': '1'}, {'id': '20'}, {'id': 99},
                   {'html_url': None}, {'html_url': 'https://github.com/owner/repo/pull/1'},
                   {'html_url': 'https://github.com.evil.test/owner/repo/issues/1'},
                   {'pull_request': {}}, {'assignees': None}, {'state': 'unknown'}]
        endpoints = ('/api/v1/search/1/start',
                     '/api/v1/search/global/start?repo=owner/repo&number=1&github_id=20')
        with patch('contribmatch.api.search.GitHubClient', side_effect=client):
            for change in changes + [{field: None} for field in ('id', 'number', 'html_url')]:
                payload = dict(valid, **change)
                for endpoint in endpoints:
                    with self.subTest(change=change, endpoint=endpoint):
                        requests.clear()
                        result = self.client.get(endpoint)
                        self.assertEqual(result.status_code, 502, result.text)
                        self.assertNotIn('brief', result.json())
                        self.assertEqual(requests, ['/repos/owner/repo/issues/1'])

    def test_moved_issue_redirect_cannot_mix_new_issue_with_old_repository(self):
        requests = []

        def respond(request):
            requests.append(request.url.path)
            if request.url.path == '/repos/owner/repo/issues/1':
                return httpx.Response(301, headers={'Location': '/repos/new-owner/moved/issues/2'})
            self.assertEqual(request.url.path, '/repos/new-owner/moved/issues/2')
            return httpx.Response(200, json={'id': 20, 'number': 2, 'state': 'open', 'locked': False,
                                             'html_url': 'https://github.com/new-owner/moved/issues/2', 'assignees': []})

        def client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        with patch('contribmatch.api.search.GitHubClient', side_effect=client):
            for endpoint in ('/api/v1/search/1/start',
                             '/api/v1/search/global/start?repo=owner/repo&number=1&github_id=20'):
                requests.clear()
                response = self.client.get(endpoint)
                self.assertEqual(response.status_code, 502)
                self.assertIn('may have moved', response.json()['detail'])
                self.assertEqual(len(requests), 2)

    def test_live_check_timestamp_is_timezone_aware_and_accepts_url_case(self):
        def respond(request):
            if request.url.path.endswith('/issues/1'):
                return httpx.Response(200, json={'id': 20, 'number': 1, 'state': 'closed', 'assignees': [],
                                                 'html_url': 'https://github.com/OWNER/REPO/issues/1'})
            return httpx.Response(404)

        def client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        before = datetime.now(timezone.utc)
        with patch('contribmatch.api.search.GitHubClient', side_effect=client):
            response = self.client.get('/api/v1/search/1/start')
        self.assertEqual(response.status_code, 200, response.text)
        checked = datetime.fromisoformat(response.json()['checked_at'])
        self.assertIsNotNone(checked.tzinfo)
        self.assertLessEqual(before, checked)
        self.assertLessEqual(checked, datetime.now(timezone.utc))

    def test_live_check_uses_bounded_timeline_and_reports_partial_coverage(self):
        pull = 'https://github.com/owner/repo/pull/12'
        base = '/repos/owner/repo/issues/1'
        pages = []

        def respond(request):
            if request.url.path == base:
                return httpx.Response(200, json={'id': 20, 'number': 1, 'html_url': 'https://github.com/owner/repo/issues/1',
                                                 'state': 'open', 'assignees': [],
                                                 'updated_at': '2020-01-01T00:00:00Z'})
            if request.url.path != base + '/timeline':
                return httpx.Response(404)
            pages.append(request.url.params.get('page', '1'))
            if pages[-1] == '1':
                path = f'https://api.github.com{base}/timeline?per_page=50'
                return httpx.Response(200, json=[], headers={'Link':
                    f'<{path}&page=2>; rel="next", <{path}&page=4>; rel="last"'})
            return httpx.Response(200, json=[{'event': 'cross-referenced', 'source': {'issue': {
                'number': 12, 'state': 'open', 'pull_request': {}, 'html_url': pull}}}])

        def client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        with patch('contribmatch.api.search.GitHubClient', side_effect=client):
            response = self.client.get('/api/v1/search/1/start')
        self.assertEqual(response.status_code, 200, response.text)
        activity = response.json()['activity']
        self.assertTrue(activity['inactive_90_days'])
        self.assertEqual(activity['timeline_coverage'], 'partial')
        self.assertEqual(activity['referencing_open_pull_requests'], [pull])
        self.assertEqual(response.json()['brief']['availability'], 'check_existing_work')
        self.assertIn(pull, response.json()['brief']['first_step']['sources'])
        self.assertEqual(pages, ['1', '4'])

    def test_live_brief_preserves_blockers_when_guide_times_out(self):
        base = '/repos/owner/repo/issues/1'
        blocker = 'https://github.com/other/repo/issues/8'
        issue_mode = 'open'

        async def respond(request):
            if request.url.path == base:
                if issue_mode == 'slow':
                    await asyncio.Event().wait()
                if issue_mode == 'limited':
                    return httpx.Response(429, headers={'Retry-After': '18'})
                return httpx.Response(200, json={'id': 20, 'number': 1, 'html_url': 'https://github.com/owner/repo/issues/1',
                                                 'state': 'open', 'assignees': []})
            if request.url.path == base + '/dependencies/blocked_by':
                return httpx.Response(200, json=[{'state': 'open', 'number': 8, 'html_url': blocker}])
            if request.url.path == base + '/timeline':
                return httpx.Response(200, json=[])
            self.assertEqual(request.url.path, '/repos/owner/repo/community/profile')
            await asyncio.Event().wait()

        def client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        url = '/api/v1/search/1/start'
        with (patch('contribmatch.api.search.GitHubClient', side_effect=client),
              patch('contribmatch.api.search.LIVE_GUIDE_TIMEOUT', 0.05),
              patch('contribmatch.api.search.LIVE_ISSUE_TIMEOUT', 0.05)):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, response.text)
            result = response.json()
            self.assertIsNone(result['guide'])
            self.assertEqual(result['brief']['availability'], 'blocked_by_open_issue')
            self.assertIn(blocker, result['brief']['first_step']['sources'])

            issue_mode = 'slow'
            self.assertEqual(self.client.get(url).status_code, 504)
            issue_mode = 'limited'
            limited = self.client.get(url)
            self.assertEqual(limited.status_code, 503)
            self.assertEqual(limited.headers['Retry-After'], '18')

    def test_start_brief_uses_verified_repo_paths_and_defers_when_evidence_is_missing(self):
        base = '/repos/owner/repo'
        issue = {'id': 20, 'number': 1, 'html_url': 'https://github.com/owner/repo/issues/1',
                 'state': 'open', 'locked': False, 'assignees': [], 'title': 'Add tests for empty input'}
        paths = []
        timeline_ok = True
        context_ok = True
        metadata = {'private': False, 'full_name': 'owner/repo', 'default_branch': 'develop',
                    'archived': False, 'disabled': False}

        def respond(request):
            paths.append(request.url.path)
            if request.url.path == base + '/issues/1':
                return httpx.Response(200, json=issue)
            if request.url.path == base + '/issues/1/timeline' and timeline_ok:
                return httpx.Response(200, json=[])
            if request.url.path == base + '/issues/1/dependencies/blocked_by':
                return httpx.Response(200, json=[])
            if request.url.path == base and context_ok:
                return httpx.Response(200, json=metadata)
            if request.url.path == base + '/contents/' and context_ok:
                self.assertEqual(request.url.params['ref'], 'develop')
                return httpx.Response(200, json=[
                    {'path': 'tests', 'type': 'dir'}, {'path': 'README.md', 'type': 'file'}])
            return httpx.Response(404)

        def client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        with patch('contribmatch.api.search.GitHubClient', side_effect=client):
            indexed = self.client.get('/api/v1/search/1/start').json()['brief']
            self.assertEqual(indexed['workflow'], 'testing')
            self.assertEqual(indexed['availability'], 'no_conflict_observed')
            path = 'https://github.com/owner/repo/tree/develop/tests'
            self.assertEqual(indexed['starting_point'], {'path': 'tests', 'url': path})
            self.assertEqual(indexed['setup_reference']['kind'], 'readme')
            self.assertIn(path, indexed['first_step']['sources'])

            issue.pop('locked')
            paths.clear()
            uncertain = self.client.get('/api/v1/search/1/start').json()['brief']
            self.assertEqual(uncertain['availability'], 'confirm_first')
            self.assertIsNone(uncertain['starting_point'])
            self.assertIn('confirm', uncertain['first_step']['instruction'])
            self.assertNotIn(base, paths)
            issue['locked'] = False

            global_url = '/api/v1/search/global/start?repo=owner/repo&number=1&github_id=20'
            for flag, expected in (('archived', 'repository_archived'), ('disabled', 'repository_disabled')):
                metadata[flag] = True
                for url in ('/api/v1/search/1/start', global_url):
                    paths.clear()
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 200, response.text)
                    brief = response.json()['brief']
                    self.assertEqual(brief['availability'], expected)
                    self.assertIsNone(brief['starting_point'])
                    self.assertIn('https://github.com/owner/repo', brief['first_step']['sources'])
                    self.assertNotIn(base + '/contents/', paths)
                metadata[flag] = False
            with patch.object(GitHubClient, 'get_repository', side_effect=TimeoutError):
                paths.clear()
                response = self.client.get(global_url)
                self.assertEqual(response.status_code, 200, response.text)
                brief = response.json()['brief']
                self.assertEqual(brief['availability'], 'repository_unverified')
                self.assertIsNone(brief['starting_point'])
                self.assertNotIn(base + '/contents/', paths)
            issue['locked'] = True
            for url in ('/api/v1/search/1/start', global_url):
                paths.clear()
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['state'], 'open')
                locked = response.json()['brief']
                self.assertEqual(locked['availability'], 'discussion_locked')
                self.assertIn('locked on GitHub', locked['first_step']['instruction'])
                self.assertEqual(locked['first_step']['sources'], ['https://github.com/owner/repo/issues/1'])
                self.assertIsNone(locked['starting_point'])
                self.assertNotIn(base, paths)

            issue['locked'] = False
            context_ok = False
            issue['title'] = 'Fix incorrect example'
            issue['labels'] = [{'name': 'type: documentation'}]
            missing = self.client.get(global_url).json()['brief']
            self.assertEqual(missing['workflow'], 'documentation')
            self.assertIsNone(missing['starting_point'])
            self.assertIsNone(missing['setup_reference'])
            self.assertEqual(missing['availability'], 'repository_unverified')
            self.assertIn('before editing', missing['first_step']['instruction'])

            timeline_ok = False
            paths.clear()
            deferred = self.client.get(global_url).json()['brief']
            self.assertEqual(deferred['availability'], 'confirm_first')
            self.assertNotIn(base, paths)
            self.assertIn('confirm', deferred['first_step']['instruction'])

    def test_start_brief_cites_live_blockers_and_handles_missing_dependency_coverage(self):
        base = '/repos/owner/repo/issues/1'
        blocker = 'https://github.com/other/repo/issues/8'
        closed = 'https://github.com/other/repo/issues/7'
        requests = []
        dependencies = [{'state': 'open', 'number': 8, 'html_url': blocker}, {'state': 'closed', 'number': 7, 'html_url': closed}]
        dependency_status = 200
        next_page = f'<https://api.github.com{base}/dependencies/blocked_by?page=2>; rel="next"'

        def respond(request):
            requests.append(request.url.path)
            self.assertNotIn('authorization', request.headers)
            if request.url.path == base:
                return httpx.Response(200, json={'id': 20, 'number': 1, 'html_url': 'https://github.com/owner/repo/issues/1',
                                                 'state': 'open', 'assignees': [], 'title': 'Add tests'})
            if request.url.path == base + '/timeline':
                return httpx.Response(200, json=[])
            if request.url.path == base + '/dependencies/blocked_by':
                self.assertEqual(request.url.params['per_page'], '20')
                self.assertNotIn('page', request.url.params)
                return httpx.Response(dependency_status, json=dependencies, headers={'Link': next_page})
            return httpx.Response(404)

        def client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        url = '/api/v1/search/global/start?repo=owner/repo&number=1&github_id=20'
        with patch('contribmatch.api.search.GitHubClient', side_effect=client):
            result = self.client.get(url)
            self.assertEqual(result.status_code, 200, result.text)
            brief = result.json()['brief']
            self.assertEqual(brief['availability'], 'blocked_by_open_issue')
            self.assertEqual(brief['blocking_dependencies'], {'coverage': 'partial', 'open_issue_urls': [blocker]})
            self.assertEqual(brief['first_step']['sources'], ['https://github.com/owner/repo/issues/1', blocker])
            self.assertNotIn('/repos/owner/repo', requests)

            dependencies.clear()
            brief = self.client.get(url).json()['brief']
            self.assertEqual(brief['availability'], 'confirm_first')
            self.assertEqual(brief['blocking_dependencies']['coverage'], 'partial')

            dependency_status = 404
            brief = self.client.get(url).json()['brief']
            self.assertEqual(brief['availability'], 'confirm_first')
            self.assertEqual(brief['blocking_dependencies'], {'coverage': 'unavailable', 'open_issue_urls': []})

    def test_global_search_uses_public_github_without_importing_results(self):
        hit = dict(id=123, html_url='https://github.com/outside/project/issues/42',
                   title='Improve docs', state='open', labels=[{'name': 'Good First Issue'}],
                   updated_at='2026-12-16T14:00:00+02:00', assignees=[])

        def respond(request):
            self.assertNotIn('authorization', request.headers)
            if request.url.path == '/search/issues':
                params = request.url.params
                self.assertEqual(params['page'], '2')
                for term in ('is:open', 'is:issue', 'archived:false', 'docs', 'language:"Python"',
                             'updated:>=2026-12-16', 'no:assignee', 'label:"good first issue"'):
                    self.assertIn(term, params['q'])
                self.assertNotIn('repo:', params['q'])
                return httpx.Response(200, json={'items': [
                    hit, dict(hit, pull_request={}), dict(hit, state='closed'),
                    dict(hit, html_url='https://example.com/'), dict(hit, assignees=[{'login': 'dev'}]),
                    dict(hit, assignees=None), dict(hit, assignee={'login': 'dev'}),
                    dict(hit, labels=[{'name': 'good first issue candidate'}]),
                    dict(hit, updated_at='2026-12-16T11:59:59Z'), dict(hit, updated_at='2026-12-16'),
                    dict(hit, updated_at=None)],
                    'total_count': 22, 'incomplete_results': True})
            if request.url.path == '/repos/outside/project/issues/42':
                return httpx.Response(200, json=dict(hit, number=42, assignees=[]))
            return httpx.Response(404)

        def client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        url = '/api/v1/search/global'
        with patch('contribmatch.api.search.GitHubClient', side_effect=client):
            with patch('contribmatch.api.search.datetime') as clock:
                clock.now.return_value = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
                result = self.client.get(url, params=dict(q='docs', page=2, language='Python',
                    max_age_days=7, unassigned_only=True, good_first_issue_only=True)).json()
            self.assertEqual([i['repo'] for i in result['results']], ['outside/project'])
            self.assertTrue(result['has_more'] and result['incomplete'])
            check = self.client.get(url + '/start', params=dict(repo='outside/project', number=42, github_id=123))
            result = check.json()
            self.assertEqual((result['state'], result['assignees'], result['guide']), ('open', 0, None))
            self.assertEqual(result['activity']['timeline_coverage'], 'unavailable')
            self.assertEqual(self.client.get('/api/v1/health').json()['issues_count'], 1)
            self.assertEqual(self.client.get(url, params=dict(q='docs', page=101)).status_code, 422)

    def test_global_rate_limit_pauses_search_and_recommendation_until_retry_window_ends(self):
        now = 100.0
        self.client.app.state.github_search_cooldown.clock = lambda: now
        upstream = Mock(side_effect=[
            httpx.Response(429, headers={'Retry-After': '12'}),
            httpx.Response(200, json={'items': [], 'total_count': 0}),
        ])

        def client(**options):
            return GitHubClient(transport=httpx.MockTransport(upstream), **options)

        profile = self.client.post('/api/v1/profiles', json={'manual_skills': 'Python'}).json()
        with patch('contribmatch.api.search.GitHubClient', side_effect=client):
            response = self.client.get('/api/v1/search/global?q=docs')
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.headers['Retry-After'], '12')
            self.assertIn('local search', response.json()['detail'])
            self.assertNotIn('results', response.json())

            now += 5
            for path in ('/api/v1/search/global?q=testing', f"/api/v1/recommend/{profile['id']}/global"):
                skipped = self.client.get(path)
                self.assertEqual(skipped.status_code, 503)
                self.assertEqual(skipped.headers['Retry-After'], '7')
            self.assertEqual(self.client.get('/api/v1/search?q=testing&mode=keyword').status_code, 200)
            upstream.assert_called_once()

            now += 7
            resumed = self.client.get('/api/v1/search/global?q=testing')
            self.assertEqual(resumed.status_code, 200)
            self.assertEqual(resumed.json()['results'], [])
            self.assertEqual(upstream.call_count, 2)

    def test_global_matches_private_profile_and_ranked_public_candidates(self):
        observe = self.enterContext(patch('contribmatch.services.repository_health.observe', return_value={
            'recent_push': True, 'sampled_issues': 2, 'replied_within_week': 1}))
        profile = self.client.post('/api/v1/profiles', json={
            'manual_skills': 'Python, pytest, private-note', 'experience_level': 'beginner'}).json()
        path = f"/api/v1/recommend/{profile['id']}/global"
        hit = dict(id=5, title='Update docs', html_url='https://github.com/other/docs/issues/1',
                   state='open', assignees=[], labels=[])

        def respond(request):
            self.assertNotIn('authorization', request.headers)
            self.assertEqual(request.url.params['per_page'], '30')
            self.assertEqual(request.url.params['q'],
                             'is:issue is:open archived:false pytest language:"Python" no:assignee')
            return httpx.Response(200, json={'total_count': 6, 'items': [
                dict(hit, id=9, title='Python pytest mirror', html_url='https://github.com/copy/docs/issues/1',
                     body='Mirrored from https://github.com/other/docs/issues/1'),
                hit,
                hit, dict(hit, id=6, title='Python pytest', html_url='https://github.com/other/docs/issues/2'),
                dict(hit, id=7, title='Python pytest', labels=[{'name': 'good first issue'}],
                     html_url='https://github.com/other/docs/issues/3'),
                dict(hit, id=10, title='Python pytest', assignees=[{'login': 'dev'}],
                     html_url='https://github.com/other/docs/issues/4'),
                dict(hit, id=8, title='Release checklist')]})

        def client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        with patch('contribmatch.api.search.GitHubClient', side_effect=client) as github:
            cookies = self.client.cookies
            self.client.cookies = {}
            self.assertEqual(self.client.get(path).status_code, 404)
            github.assert_not_called()
            self.client.cookies = cookies
            response = self.client.get(path, params={'unassigned_only': True})
            self.assertEqual(response.status_code, 200, response.text)
            items = response.json()['recommendations']
            self.assertEqual([i['github_id'] for i in items], [7, 6, 5])
            self.assertIn('pytest', items[0]['explanation'])
            self.assertEqual(items[0]['repository_health']['replied_within_week'], 1)
            self.assertAlmostEqual(items[0]['match_score'], sum(
                value * items[0]['score_weights'][key] for key, value in items[0]['score_components'].items()))
            self.assertNotIn('private-note', response.text)
            self.assertEqual(self.client.get('/api/v1/health').json()['issues_count'], 1)
            self.client.cookies = {}
            self.assertEqual(self.client.get(path, params={'unassigned_only': True}).status_code, 404)
            other = self.client.post('/api/v1/profiles', json={'manual_skills': 'Python, pytest',
                'experience_level': 'advanced'}).json()
            other_response = self.client.get(f"/api/v1/recommend/{other['id']}/global",
                                             params={'unassigned_only': True})
            self.assertEqual(other_response.status_code, 200, other_response.text)
            self.assertLess(other_response.json()['recommendations'][0]['score_components']['difficulty_match'],
                            items[0]['score_components']['difficulty_match'])
            github.assert_called_once()
            observe.assert_awaited_once()

    def test_global_retry_preserves_explicit_filters_and_skips_partial_responses(self):
        self.enterContext(patch('contribmatch.services.repository_health.observe', return_value=None))
        profile = self.client.post('/api/v1/profiles', json={
            'manual_skills': 'JS, React.js, confidential project'}).json()
        path = f"/api/v1/recommend/{profile['id']}/global"
        params = dict(language='TypeScript', max_age_days=7, unassigned_only=True, good_first_issue_only=True)
        hit = dict(github_id=9, repo='team/app', html_url='https://github.com/team/app/issues/9',
                   title='Fix ReactJS test', labels=['good first issue'], snippet='',
                   comments_count=0, assignee_count=0)
        empty = dict(results=[], incomplete=False)
        partial = dict(results=[], incomplete=True)
        with patch('contribmatch.api.recommend.public_candidates', side_effect=[
                empty, dict(results=[hit], incomplete=False), partial, partial]) as fetch:
            result = self.client.get(path, params=params).json()
            self.assertEqual(result['topic'], '')
            self.assertIn('Issue mentions react.', result['recommendations'][0]['explanation'])
            self.assertEqual([call.args for call in fetch.call_args_list], [
                ('react', 1, 'TypeScript', 7, True, True), ('', 1, 'TypeScript', 7, True, True)])
            params['max_age_days'] = 30
            for _ in range(2):
                self.assertTrue(self.client.get(path, params=params).json()['incomplete'])
            self.assertEqual(fetch.call_count, 4)

    def test_global_matches_include_second_profile_language_with_bounded_fallback(self):
        self.enterContext(patch('contribmatch.services.repository_health.observe', return_value=None))
        profile = self.client.post('/api/v1/profiles', json={
            'manual_skills': 'Python, pytest, Rust, confidential project'}).json()
        path = f"/api/v1/recommend/{profile['id']}/global"

        def hit(number, repo):
            return dict(github_id=number, repo=repo, html_url=f'https://github.com/{repo}/issues/{number}',
                        title='Add tests', labels=[], snippet='', comments_count=0, assignee_count=0)

        primary = dict(results=[hit(i, 'team/python') for i in range(1, 31)], incomplete=False)
        alternate = dict(results=[primary['results'][0]] + [hit(i, 'team/rust') for i in range(31, 40)],
                         incomplete=False)
        with patch('contribmatch.api.recommend.public_candidates',
                   side_effect=[primary, alternate, primary, primary, HTTPException(503)]) as fetch:
            params = dict(max_age_days=7, unassigned_only=True, good_first_issue_only=True)
            response = self.client.get(path, params=params).json()
            self.assertEqual(len(response['recommendations']), 30)
            self.assertEqual(sum(issue['language'] == 'Rust' for issue in response['recommendations']), 9)
            self.assertEqual([call.args for call in fetch.call_args_list], [
                ('pytest', 1, 'Python', 7, True, True), ('', 1, 'Rust', 7, True, True)])
            self.assertEqual([call.kwargs['per_page'] for call in fetch.call_args_list], [30, 10])
            explicit = self.client.get(path, params=dict(params, language='TypeScript')).json()
            self.assertEqual(explicit['discovery_queries'], [{'language': 'TypeScript', 'topic': 'pytest'}])
            self.assertEqual(fetch.call_count, 3)
            partial = self.client.get(path, params=dict(params, max_age_days=30)).json()
            self.assertTrue(partial['incomplete'])
            self.assertEqual(len(partial['recommendations']), 30)
            self.assertEqual(fetch.call_count, 5)

    def test_empty_multilingual_discovery_broadens_the_primary_language_once(self):
        self.enterContext(patch('contribmatch.services.repository_health.observe', return_value=None))
        profile = self.client.post('/api/v1/profiles', json={'manual_skills': 'Python, pytest, Rust'}).json()
        path = f"/api/v1/recommend/{profile['id']}/global"
        hit = dict(github_id=46, repo='team/python', html_url='https://github.com/team/python/issues/46',
                   title='Add tests', labels=['good first issue'], snippet='', comments_count=0, assignee_count=0)
        empty = dict(results=[], incomplete=False)
        with patch('contribmatch.api.recommend.public_candidates', side_effect=[
            empty, empty, dict(results=[hit], incomplete=False), empty, empty, HTTPException(503),
        ]) as fetch:
            filters = dict(max_age_days=10, unassigned_only=True, good_first_issue_only=True)
            result = self.client.get(path, params=filters).json()
            self.assertEqual([item['github_id'] for item in result['recommendations']], [46])
            self.assertEqual(result['topic'], '')
            self.assertEqual(result['discovery_queries'], [
                {'language': 'Python', 'topic': 'pytest'}, {'language': 'Rust', 'topic': ''},
                {'language': 'Python', 'topic': ''},
            ])
            self.assertEqual([call.args for call in fetch.call_args_list], [
                ('pytest', 1, 'Python', 10, True, True), ('', 1, 'Rust', 10, True, True),
                ('', 1, 'Python', 10, True, True),
            ])

            deferred = self.client.get(path, params=dict(filters, max_age_days=20))
            self.assertEqual(deferred.status_code, 200, deferred.text)
            self.assertTrue(deferred.json()['incomplete'])
            self.assertEqual(deferred.json()['recommendations'], [])
            self.assertEqual(deferred.json()['topic'], 'pytest')
            self.assertEqual(fetch.call_count, 6)

    def test_global_learning_target_preserves_topic_when_broadening_and_ranks_for_practice(self):
        self.enterContext(patch('contribmatch.services.repository_health.observe', return_value=None))
        profile = self.client.post('/api/v1/profiles', json={
            'manual_skills': 'Python, pytest, Rust, private client project', 'experience_level': 'advanced'}).json()
        path = f"/api/v1/recommend/{profile['id']}/global"
        hit = dict(github_id=61, repo='team/web', html_url='https://github.com/team/web/issues/1',
                   title='Write React fixture', labels=['difficulty: beginner'], snippet='',
                   comments_count=0, assignee_count=0)
        with patch('contribmatch.api.recommend.public_candidates', side_effect=[
            dict(results=[], incomplete=False), dict(results=[hit], incomplete=False),
        ]) as fetch:
            params = dict(learning_target='React.js', language='TypeScript', max_age_days=14, unassigned_only=True)
            response = self.client.get(path, params=params)
            self.assertEqual(response.status_code, 200, response.text)
            result = response.json()
            self.assertEqual(result['learning_target'], 'react')
            self.assertEqual(result['topic'], 'react')
            self.assertEqual([call.args for call in fetch.call_args_list], [
                ('react', 1, 'TypeScript', 14, True, True), ('react', 1, 'TypeScript', 14, True, False),
            ])
            self.assertEqual([query['good_first_issue_only'] for query in result['discovery_queries']], [True, False])
            first = result['recommendations'][0]
            self.assertEqual(first['score_components']['difficulty_match'], 1.0)
            self.assertEqual(first['score_components']['skill_overlap'], 1.0)
            self.assertIn('Issue mentions react.', first['explanation'])

    def test_global_learning_language_overrides_profile_and_preserves_strict_or_partial_search(self):
        profile = self.client.post('/api/v1/profiles', json={'manual_skills': 'Python, pytest, Go'}).json()
        path = f"/api/v1/recommend/{profile['id']}/global"
        with patch('contribmatch.api.recommend.public_candidates', side_effect=[
            dict(results=[], incomplete=False), dict(results=[], incomplete=True),
        ]) as fetch:
            self.assertEqual(self.client.get(path, params={'learning_target': 'repo:private/demo'}).status_code, 422)
            self.assertEqual(self.client.get(path, params={'learning_target': 'Rust', 'language': 'Python'}).status_code, 422)
            fetch.assert_not_called()

            stricter = self.client.get(path, params={'learning_target': 'Rust', 'good_first_issue_only': True}).json()
            self.assertEqual(stricter['language'], 'Rust')
            self.assertEqual(stricter['recommendations'], [])
            fetch.assert_awaited_once()
            partial = self.client.get(path, params={'learning_target': 'React', 'max_age_days': 14}).json()
            self.assertTrue(partial['incomplete'])
            self.assertEqual([call.args for call in fetch.call_args_list], [
                ('', 1, 'Rust', None, False, True), ('react', 1, '', 14, False, True),
            ])

    def test_global_only_profile_can_get_matches_during_embedding_outage(self):
        self.enterContext(patch('contribmatch.services.repository_health.observe', return_value=None))
        results = [dict(github_id=number, repo='team/web', html_url=f'https://github.com/team/web/issues/{number}',
                        title=title, labels=['good first issue'], snippet='', comments_count=0, assignee_count=0)
                   for number, title in [(1, 'Fix fixtures'), (2, 'Add pytest fixtures')]]
        with patch('contribmatch.api.recommend.public_candidates', return_value={'results': results, 'incomplete': False}):
            with patch.object(self.client.app.state.encoder, 'encode', side_effect=OSError('private/model/path')) as encode:
                created = self.client.post('/api/v1/profiles?global_only=true', json={'manual_skills': 'Python, pytest'})
                self.assertEqual(created.status_code, 200, created.text)
                encode.assert_not_called()
                profile = created.json()
                self.assertIn('Use global matches.', profile['warnings'][0])
                global_url = f"/api/v1/recommend/{profile['id']}/global"
                response = self.client.get(global_url)
                self.assertEqual(response.status_code, 200, response.text)
                result = response.json()
                self.assertEqual(result['ranking_mode'], 'heuristic')
                first, second = result['recommendations']
                self.assertEqual((first['github_id'], second['github_id']), (2, 1))
                self.assertNotIn('cosine', first['score_components'])
                self.assertNotIn('cosine', first['score_weights'])
                self.assertAlmostEqual(sum(first['score_weights'].values()), 1)
                self.assertIn('Semantic matching is unavailable.', first['explanation'])
                self.assertNotIn('private/model/path', response.text)
                self.assertEqual(self.client.get(f"/api/v1/recommend/{profile['id']}").status_code, 503)

            recovered = self.client.get(global_url).json()
            self.assertEqual(recovered['ranking_mode'], 'semantic')
            self.assertIn('cosine', recovered['recommendations'][0]['score_components'])
            self.client.cookies.clear()
            self.assertEqual(self.client.get(global_url).status_code, 404)

    def test_global_browser_order_offers_different_repositories_and_keeps_strict_score_opt_in(self):
        self.enterContext(patch('contribmatch.services.repository_health.observe', return_value=None))
        profile = self.client.post('/api/v1/profiles', json={'manual_skills': 'Python, pytest'}).json()
        path = f"/api/v1/recommend/{profile['id']}/global"
        candidates = [dict(github_id=number, repo=repo, html_url=f'https://github.com/{repo}/issues/{number}',
                           title='Add pytest fixtures', labels=['good first issue'], snippet='',
                           comments_count=0, assignee_count=0)
                      for number, repo in enumerate(['org/main'] * 4 + ['org/other', 'org/third'], start=1)]
        with patch('contribmatch.api.recommend.public_candidates',
                   return_value={'results': candidates, 'incomplete': False}) as fetch:
            diverse = self.client.get(path).json()
            strict = self.client.get(path, params={'order': 'score'}).json()
            self.assertEqual(diverse['order'], 'diverse')
            self.assertEqual(strict['order'], 'score')
            self.assertEqual([item['github_id'] for item in diverse['recommendations']], [1, 2, 5, 6, 3, 4])
            self.assertEqual([item['github_id'] for item in strict['recommendations']], list(range(1, 7)))
            self.assertEqual(sorted(diverse['recommendations'], key=lambda item: item['github_id']), strict['recommendations'])
            fetch.assert_awaited_once()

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

    def test_live_check_shared_budget_clamps_slow_stages_and_stops_after_exhaustion(self):
        base = '/repos/owner/repo/issues/1'
        endpoints = ('/api/v1/search/1/start',
                     '/api/v1/search/global/start?repo=owner/repo&number=1&github_id=20')
        requests = []
        mode = 'hang_issue'

        async def respond(request):
            requests.append(request.url.path)
            if request.url.path == base:
                if mode == 'hang_issue':
                    await asyncio.Event().wait()
                await asyncio.sleep(0.08)
                return httpx.Response(200, json={'id': 20, 'number': 1, 'state': 'open', 'locked': False,
                                                 'html_url': 'https://github.com/owner/repo/issues/1',
                                                 'assignees': [], 'title': 'Add tests'})
            if request.url.path == base + '/dependencies/blocked_by':
                await asyncio.sleep(0.25)
                return httpx.Response(200, json=[])
            raise AssertionError(f'Unexpected request after budget exhaustion: {request.url.path}')

        def client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        with patch('contribmatch.api.search.GitHubClient', side_effect=client):
            with patch('contribmatch.api.search.LIVE_CHECK_TIMEOUT', 0.05):
                for endpoint in endpoints:
                    requests.clear()
                    response = self.client.get(endpoint)
                    self.assertEqual(response.status_code, 504, response.text)
                    self.assertEqual(requests, [base])

            with patch('contribmatch.api.search.LIVE_CHECK_TIMEOUT', 0):
                for endpoint in endpoints:
                    requests.clear()
                    response = self.client.get(endpoint)
                    self.assertEqual(response.status_code, 504, response.text)
                    self.assertEqual(requests, [])

            mode = 'slow_stages'
            with (patch('contribmatch.api.search.LIVE_CHECK_TIMEOUT', 0.20),
                  patch('contribmatch.api.search.LIVE_ISSUE_TIMEOUT', 0.50),
                  patch('contribmatch.api.search.LIVE_BLOCKERS_TIMEOUT', 0.50),
                  patch('contribmatch.api.search.LIVE_TIMELINE_TIMEOUT', 0.50),
                  patch('contribmatch.api.search.LIVE_REPOSITORY_TIMEOUT', 0.50),
                  patch('contribmatch.api.search.LIVE_GUIDE_TIMEOUT', 0.50),
                  patch('contribmatch.api.search.LIVE_CONTEXT_TIMEOUT', 0.50)):
                for endpoint in endpoints:
                    requests.clear()
                    response = self.client.get(endpoint)
                    self.assertEqual(response.status_code, 200, response.text)
                    data = response.json()
                    self.assertEqual(data['brief']['blocking_dependencies'],
                                     {'coverage': 'unavailable', 'open_issue_urls': []})
                    self.assertEqual(data['activity']['timeline_coverage'], 'unavailable')
                    self.assertEqual(data['brief']['availability'], 'confirm_first')
                    self.assertIsNone(data['brief']['starting_point'])
                    self.assertEqual(requests, [base, base + '/dependencies/blocked_by'])

    def test_live_check_preserves_blocker_when_later_stage_exhausts_budget(self):
        base = '/repos/owner/repo/issues/1'
        blocker = 'https://github.com/other/repo/issues/8'
        requests = []

        async def respond(request):
            requests.append(request.url.path)
            if request.url.path == base:
                return httpx.Response(200, json={'id': 20, 'number': 1, 'state': 'open', 'locked': False,
                                                 'html_url': 'https://github.com/owner/repo/issues/1', 'assignees': []})
            if request.url.path == base + '/dependencies/blocked_by':
                return httpx.Response(200, json=[{'state': 'open', 'number': 8, 'html_url': blocker}])
            if request.url.path == base + '/timeline':
                await asyncio.Event().wait()
            raise AssertionError(f'Unexpected request after budget exhaustion: {request.url.path}')

        def client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        with (patch('contribmatch.api.search.GitHubClient', side_effect=client),
              patch('contribmatch.api.search.LIVE_CHECK_TIMEOUT', 0.08),
              patch('contribmatch.api.search.LIVE_TIMELINE_TIMEOUT', 0.50),
              patch('contribmatch.api.search.LIVE_GUIDE_TIMEOUT', 0.50)):
            response = self.client.get('/api/v1/search/1/start')
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertIsNone(data['guide'])
        self.assertEqual(data['activity']['timeline_coverage'], 'unavailable')
        self.assertEqual(data['brief']['availability'], 'blocked_by_open_issue')
        self.assertEqual(data['brief']['blocking_dependencies'], {'coverage': 'complete', 'open_issue_urls': [blocker]})
        self.assertIn(blocker, data['brief']['first_step']['sources'])
        self.assertEqual(requests, [base, base + '/dependencies/blocked_by', base + '/timeline'])

    def test_live_check_preserves_partial_timeline_pr_when_final_page_exhausts_budget(self):
        base = '/repos/owner/repo/issues/1'
        pull = 'https://github.com/owner/repo/pull/12'
        endpoints = ('/api/v1/search/1/start',
                     '/api/v1/search/global/start?repo=owner/repo&number=1&github_id=20')
        requests = []
        pages = []

        async def respond(request):
            requests.append(request.url.path)
            if request.url.path == base:
                return httpx.Response(200, json={'id': 20, 'number': 1, 'state': 'open', 'locked': False,
                                                 'html_url': 'https://github.com/owner/repo/issues/1', 'assignees': []})
            if request.url.path == base + '/dependencies/blocked_by':
                return httpx.Response(200, json=[])
            if request.url.path == base + '/timeline':
                page = request.url.params.get('page', '1')
                pages.append(page)
                if page == '1':
                    path = f'https://api.github.com{base}/timeline?per_page=50'
                    return httpx.Response(
                        200,
                        json=[{'event': 'cross-referenced', 'source': {'issue': {
                            'number': 12, 'state': 'open', 'pull_request': {}, 'html_url': pull}}}],
                        headers={'Link': f'<{path}&page=2>; rel="next", <{path}&page=4>; rel="last"'},
                    )
                await asyncio.Event().wait()
            raise AssertionError(f'Unexpected request after budget exhaustion: {request.url.path}')

        def client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        with (patch('contribmatch.api.search.GitHubClient', side_effect=client),
              patch('contribmatch.api.search.LIVE_CHECK_TIMEOUT', 0.08),
              patch('contribmatch.api.search.LIVE_TIMELINE_TIMEOUT', 0.50)):
            for endpoint in endpoints:
                requests.clear()
                pages.clear()
                response = self.client.get(endpoint)
                self.assertEqual(response.status_code, 200, response.text)
                data = response.json()
                self.assertEqual(pages, ['1', '4'])
                self.assertEqual(data['activity']['timeline_coverage'], 'partial')
                self.assertEqual(data['activity']['referencing_open_pull_requests'], [pull])
                self.assertEqual(data['brief']['availability'], 'check_existing_work')
                self.assertIn(pull, data['brief']['first_step']['sources'])
                self.assertEqual(requests, [base, base + '/dependencies/blocked_by',
                                            base + '/timeline', base + '/timeline'])

    def test_live_check_defers_edits_when_budget_expires_during_required_checks(self):
        base = '/repos/owner/repo/issues/1'
        endpoints = ('/api/v1/search/1/start',
                     '/api/v1/search/global/start?repo=owner/repo&number=1&github_id=20')
        requests = []
        hang_at = 'timeline'

        async def respond(request):
            requests.append(request.url.path)
            if request.url.path == base:
                return httpx.Response(200, json={'id': 20, 'number': 1, 'state': 'open', 'locked': False,
                                                 'html_url': 'https://github.com/owner/repo/issues/1',
                                                 'assignees': [], 'title': 'Add tests'})
            if request.url.path == base + '/dependencies/blocked_by':
                return httpx.Response(200, json=[])
            if request.url.path == base + '/timeline':
                if hang_at == 'timeline':
                    await asyncio.Event().wait()
                return httpx.Response(200, json=[])
            if request.url.path == '/repos/owner/repo':
                await asyncio.Event().wait()
            raise AssertionError(f'Unexpected request after budget exhaustion: {request.url.path}')

        def client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        with (patch('contribmatch.api.search.GitHubClient', side_effect=client),
              patch('contribmatch.api.search.LIVE_CHECK_TIMEOUT', 0.08),
              patch('contribmatch.api.search.LIVE_TIMELINE_TIMEOUT', 0.50),
              patch('contribmatch.api.search.LIVE_REPOSITORY_TIMEOUT', 0.50)):
            for endpoint in endpoints:
                hang_at = 'timeline'
                requests.clear()
                response = self.client.get(endpoint)
                self.assertEqual(response.status_code, 200, response.text)
                brief = response.json()['brief']
                self.assertEqual(brief['availability'], 'confirm_first')
                self.assertIsNone(brief['starting_point'])
                self.assertEqual(requests, [base, base + '/dependencies/blocked_by', base + '/timeline'])

                hang_at = 'repository'
                requests.clear()
                response = self.client.get(endpoint)
                self.assertEqual(response.status_code, 200, response.text)
                brief = response.json()['brief']
                self.assertEqual(brief['availability'], 'repository_unverified')
                self.assertIsNone(brief['starting_point'])
                self.assertIn('before editing', brief['first_step']['instruction'])
                self.assertEqual(requests, [base, base + '/dependencies/blocked_by',
                                            base + '/timeline', '/repos/owner/repo'])

    def test_live_check_preserves_verified_readiness_when_optional_stage_exhausts_budget(self):
        base = '/repos/owner/repo/issues/1'
        guide_url = 'https://github.com/owner/repo/blob/main/CONTRIBUTING.md'
        metadata = {'private': False, 'full_name': 'owner/repo', 'default_branch': 'main',
                    'archived': False, 'disabled': False}
        endpoints = ('/api/v1/search/1/start',
                     '/api/v1/search/global/start?repo=owner/repo&number=1&github_id=20')
        requests = []
        hang_at = 'guide'

        async def respond(request):
            requests.append(request.url.path)
            if request.url.path == base:
                return httpx.Response(200, json={'id': 20, 'number': 1, 'state': 'open', 'locked': False,
                                                 'html_url': 'https://github.com/owner/repo/issues/1',
                                                 'assignees': [], 'title': 'Add tests'})
            if request.url.path == base + '/dependencies/blocked_by':
                return httpx.Response(200, json=[])
            if request.url.path == base + '/timeline':
                return httpx.Response(200, json=[])
            if request.url.path == '/repos/owner/repo':
                if hang_at == 'context' and requests.count('/repos/owner/repo') > 1:
                    await asyncio.Event().wait()
                return httpx.Response(200, json=metadata)
            if request.url.path == '/repos/owner/repo/community/profile':
                if hang_at == 'guide':
                    await asyncio.Event().wait()
                return httpx.Response(200, json={'files': {'contributing': {'html_url': guide_url}}})
            raise AssertionError(f'Unexpected request after budget exhaustion: {request.url.path}')

        def client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        with (patch('contribmatch.api.search.GitHubClient', side_effect=client),
              patch('contribmatch.api.search.LIVE_CHECK_TIMEOUT', 0.08),
              patch('contribmatch.api.search.LIVE_GUIDE_TIMEOUT', 0.50),
              patch('contribmatch.api.search.LIVE_CONTEXT_TIMEOUT', 0.50)):
            for endpoint in endpoints:
                hang_at = 'guide'
                requests.clear()
                response = self.client.get(endpoint)
                self.assertEqual(response.status_code, 200, response.text)
                data = response.json()
                self.assertIsNone(data['guide'])
                self.assertEqual(data['brief']['availability'], 'no_conflict_observed')
                self.assertEqual(data['brief']['workflow'], 'testing')
                self.assertIsNone(data['brief']['setup_reference'])
                self.assertIsNone(data['brief']['starting_point'])
                self.assertEqual(data['brief']['first_step']['sources'], ['https://github.com/owner/repo/issues/1'])
                self.assertNotIn('/repos/owner/repo/contents/', requests)

                hang_at = 'context'
                requests.clear()
                response = self.client.get(endpoint)
                self.assertEqual(response.status_code, 200, response.text)
                data = response.json()
                self.assertEqual(data['guide'], guide_url)
                self.assertEqual(data['brief']['availability'], 'no_conflict_observed')
                self.assertEqual(data['brief']['setup_reference'], {'kind': 'contributing_guide', 'url': guide_url})
                self.assertIsNone(data['brief']['starting_point'])
                self.assertEqual(data['brief']['first_step']['sources'],
                                 ['https://github.com/owner/repo/issues/1', guide_url])
                self.assertNotIn('/repos/owner/repo/contents/', requests)

    def test_live_check_propagates_caller_cancellation_and_closes_client(self):
        from contribmatch.api.search import check_issue

        base = '/repos/owner/repo/issues/1'

        async def run(hang_stage):
            entered = asyncio.Event()
            requests = []
            closed = False

            async def respond(request):
                requests.append(request.url.path)
                if request.url.path == base:
                    if hang_stage == 'issue':
                        entered.set()
                        await asyncio.Event().wait()
                    return httpx.Response(200, json={'id': 20, 'number': 1, 'state': 'open', 'locked': False,
                                                     'html_url': 'https://github.com/owner/repo/issues/1',
                                                     'assignees': []})
                if request.url.path == base + '/dependencies/blocked_by':
                    return httpx.Response(200, json=[])
                if request.url.path == base + '/timeline':
                    entered.set()
                    await asyncio.Event().wait()
                raise AssertionError(f'Unexpected request after cancellation: {request.url.path}')

            class TrackingClient(GitHubClient):
                async def aclose(self):
                    nonlocal closed
                    closed = True
                    await super().aclose()

            def client(**options):
                return TrackingClient(transport=httpx.MockTransport(respond), **options)

            with patch('contribmatch.api.search.GitHubClient', side_effect=client):
                task = asyncio.create_task(check_issue('owner/repo', 1, 20))
                await asyncio.wait_for(entered.wait(), timeout=2)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                self.assertTrue(closed)
                self.assertEqual(len(asyncio.all_tasks()), 1)
                return requests

        self.assertEqual(asyncio.run(run('issue')), [base])
        self.assertEqual(asyncio.run(run('timeline')), [base, base + '/dependencies/blocked_by', base + '/timeline'])

    def test_global_recommendations_candidate_cache_saturation_and_optional_fallback(self):
        from contribmatch.services.github_cache import GitHubReadCache

        self.enterContext(patch('contribmatch.services.repository_health.observe', return_value=None))
        profile = self.client.post('/api/v1/profiles', json={'manual_skills': 'Python, pytest, Rust'}).json()
        path = f"/api/v1/recommend/{profile['id']}/global"
        hit = dict(id=5, title='Add pytest coverage', html_url='https://github.com/team/py/issues/5',
                   state='open', assignees=[], labels=[{'name': 'good first issue'}])
        ts_hit = dict(id=6, title='Add pytest TypeScript helper', html_url='https://github.com/team/ts/issues/6',
                      state='open', assignees=[], labels=[{'name': 'good first issue'}])
        queries = []
        started = Event()
        loop_holder = []
        release_holder = []

        async def respond(request):
            query = request.url.params['q']
            queries.append(query)
            if 'language:"TypeScript"' in query:
                if not release_holder:
                    loop_holder.append(asyncio.get_running_loop())
                    release = asyncio.Event()
                    release_holder.append(release)
                    started.set()
                    await release.wait()
                return httpx.Response(200, json={'total_count': 1, 'items': [ts_hit]})
            if 'language:"Python"' in query:
                return httpx.Response(200, json={'total_count': 1, 'items': [hit]})
            raise AssertionError(f'Unexpected GitHub search query: {query}')

        def client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        cache = GitHubReadCache(ttl=90, capacity=1, max_concurrent_loads=1)
        with (patch.object(self.client.app.state, 'candidate_cache', cache),
              patch('contribmatch.api.search.GitHubClient', side_effect=client)):
            warm = self.client.get(path, params={'language': 'Python'})
            self.assertEqual(warm.status_code, 200, warm.text)
            self.assertEqual([item['github_id'] for item in warm.json()['recommendations']], [5])

            with ThreadPoolExecutor(max_workers=2) as pool:
                blocking = pool.submit(self.client.get, path, params={'language': 'TypeScript'})
                try:
                    self.assertTrue(started.wait(timeout=5))
                    # Required primary fetch for an uncached key returns safe 503 + Retry-After: 1 without calling GitHub.
                    saturated = self.client.get(path, params={'language': 'Rust'})
                    self.assertEqual(saturated.status_code, 503, saturated.text)
                    self.assertEqual(saturated.headers['Retry-After'], '1')
                    self.assertIn('local search', saturated.json()['detail'])
                    self.assertEqual(self.client.app.state.github_search_cooldown.remaining(), 0.0)
                    self.assertFalse(any('language:"Rust"' in q for q in queries))

                    # Cached primary hits at saturation while optional secondary Rust query degrades to incomplete=True.
                    partial = self.client.get(path)
                    self.assertEqual(partial.status_code, 200, partial.text)
                    data = partial.json()
                    self.assertTrue(data['incomplete'])
                    self.assertEqual([item['github_id'] for item in data['recommendations']], [5])
                    self.assertFalse(any('language:"Rust"' in q for q in queries))
                finally:
                    if loop_holder and release_holder:
                        loop_holder[0].call_soon_threadsafe(release_holder[0].set)
                self.assertEqual(blocking.result(timeout=5).status_code, 200)

    def test_global_recommendations_closed_health_cache_keeps_recommendations_without_500(self):
        from contribmatch.services.github_cache import GitHubReadCache

        profile = self.client.post('/api/v1/profiles', json={'manual_skills': 'Python, pytest'}).json()
        path = f"/api/v1/recommend/{profile['id']}/global"
        hit = dict(github_id=7, repo='team/py', html_url='https://github.com/team/py/issues/7',
                   title='Add pytest tests', labels=['good first issue'], snippet='',
                   comments_count=0, assignee_count=0)
        closed_cache = GitHubReadCache(ttl=900, capacity=1, max_concurrent_loads=1)
        asyncio.run(closed_cache.close())
        with (patch.object(self.client.app.state, 'repository_health_cache', closed_cache),
              patch('contribmatch.api.recommend.public_candidates',
                    return_value={'results': [hit], 'incomplete': False}),
              patch('contribmatch.services.repository_health.observe') as observe_mock):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, response.text)
            items = response.json()['recommendations']
            self.assertEqual([item['github_id'] for item in items], [7])
            self.assertIsNone(items[0].get('repository_health'))
            observe_mock.assert_not_called()

    def test_global_recommendations_repository_health_provenance_caches_cutoff_and_refreshes_after_expiry(self):
        from contribmatch.services.github_cache import GitHubReadCache

        profile = self.client.post('/api/v1/profiles', json={'manual_skills': 'Python, pytest'}).json()
        path = f"/api/v1/recommend/{profile['id']}/global"
        hit = dict(github_id=7, repo='team/py', html_url='https://github.com/team/py/issues/7',
                   title='Add pytest tests', labels=['good first issue'], snippet='',
                   comments_count=0, assignee_count=0)
        mono = [0.0]
        current_now = [datetime(2026, 12, 21, 0, 0, 0, tzinfo=timezone.utc)]
        requests = []

        class FixedDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return current_now[0]

        async def respond(request):
            requests.append(request.url.path)
            if request.url.path == '/repos/team/py':
                return httpx.Response(200, json={
                    'full_name': 'Team/Py',
                    'private': False,
                    'archived': False,
                    'disabled': False,
                    'pushed_at': '2026-12-03T00:00:00Z',
                })
            if request.url.path == '/repos/team/py/issues':
                return httpx.Response(200, json=[{
                    'number': 2,
                    'html_url': 'https://github.com/Team/Py/issues/2',
                    'created_at': '2026-12-01T00:00:00Z',
                    'author_association': 'NONE',
                    'user': {'type': 'User', 'login': 'contributor'},
                }])
            if request.url.path == '/repos/team/py/issues/2/comments':
                return httpx.Response(200, json=[{
                    'html_url': 'https://github.com/Team/Py/issues/2#issuecomment-10',
                    'created_at': '2026-12-03T00:00:00Z',
                    'author_association': 'MEMBER',
                    'user': {'type': 'User', 'login': 'maintainer'},
                    'body': 'private-feeling raw body must not leak',
                }])
            raise AssertionError(f'Unexpected GitHub health request: {request.url}')

        def make_client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        cache = GitHubReadCache(ttl=900, capacity=4, clock=lambda: mono[0], max_concurrent_loads=2)
        with (patch.object(self.client.app.state, 'repository_health_cache', cache),
              patch('contribmatch.api.recommend.public_candidates',
                    return_value={'results': [hit], 'incomplete': False}),
              patch('contribmatch.services.repository_health.GitHubClient', side_effect=make_client),
              patch('contribmatch.services.repository_health.datetime', FixedDatetime)):
            first = self.client.get(path)
            self.assertEqual(first.status_code, 200, first.text)
            first_item = first.json()['recommendations'][0]
            expected_health = {
                'recent_push': True,
                'sampled_issues': 1,
                'replied_within_week': 1,
                'observed_at': '2026-12-21T00:00:00Z',
                'sources': {
                    'repository_url': 'https://github.com/team/py',
                    'pushed_at': '2026-12-03T00:00:00Z',
                    'issues': [{
                        'issue_url': 'https://github.com/team/py/issues/2',
                        'outcome': 'timely_member_reply',
                        'comments_coverage': 'complete',
                        'reply_url': 'https://github.com/team/py/issues/2#issuecomment-10',
                    }],
                },
            }
            self.assertEqual(first_item['repository_health'], expected_health)
            self.assertNotIn('maintainer', str(first_item['repository_health']))
            self.assertNotIn('raw body', str(first_item['repository_health']))
            self.assertEqual(len(requests), 3)

            # Repeated request before 900s TTL retains original cutoff/citations without extra GitHub calls.
            mono[0] = 300.0
            current_now[0] = datetime(2026, 12, 21, 0, 5, 0, tzinfo=timezone.utc)
            cached = self.client.get(path)
            self.assertEqual(cached.status_code, 200, cached.text)
            cached_item = cached.json()['recommendations'][0]
            self.assertEqual(cached_item['repository_health'], expected_health)
            self.assertEqual(cached_item['match_score'], first_item['match_score'])
            self.assertEqual(cached_item['explanation'], first_item['explanation'])
            self.assertEqual(len(requests), 3)

            # Request after 900s TTL expiry performs a fresh observation with the new cutoff.
            mono[0] = 901.0
            current_now[0] = datetime(2026, 12, 21, 0, 20, 0, tzinfo=timezone.utc)
            refreshed = self.client.get(path)
            self.assertEqual(refreshed.status_code, 200, refreshed.text)
            refreshed_health = refreshed.json()['recommendations'][0]['repository_health']
            self.assertEqual(refreshed_health['observed_at'], '2026-12-21T00:20:00Z')
            self.assertEqual(refreshed_health['sources'], expected_health['sources'])
            self.assertEqual(len(requests), 6)


    def test_start_rejects_foreign_claim_url_and_defers_edits_without_fetching_repo(self):
        base = '/repos/owner/repo/issues/1'
        endpoints = ('/api/v1/search/1/start',
                     '/api/v1/search/global/start?repo=owner/repo&number=1&github_id=20')
        requests = []
        foreign_urls = (
            'https://github.com/other/repo/issues/1#issuecomment-55',
            'https://github.com/owner/repo/issues/2#issuecomment-55',
        )
        current_url = foreign_urls[0]

        def respond(request):
            requests.append(request.url.path)
            if request.url.path == base:
                return httpx.Response(200, json={
                    'id': 20, 'number': 1, 'html_url': 'https://github.com/owner/repo/issues/1',
                    'state': 'open', 'locked': False, 'assignees': [], 'title': 'Add tests',
                    'updated_at': datetime.now(timezone.utc).isoformat(),
                })
            if request.url.path == base + '/dependencies/blocked_by':
                return httpx.Response(200, json=[])
            if request.url.path == base + '/timeline':
                return httpx.Response(200, json=[{
                    'event': 'commented',
                    'user': {'type': 'User', 'login': 'claimer'},
                    'created_at': datetime.now(timezone.utc).isoformat(),
                    'body': "I'm working on this right now",
                    'html_url': current_url,
                }])
            return httpx.Response(404)

        def client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        with patch('contribmatch.api.search.GitHubClient', side_effect=client):
            for foreign_url in foreign_urls:
                current_url = foreign_url
                for endpoint in endpoints:
                    with self.subTest(foreign_url=foreign_url, endpoint=endpoint):
                        requests.clear()
                        response = self.client.get(endpoint)
                        self.assertEqual(response.status_code, 200, response.text)
                        data = response.json()
                        self.assertEqual(data['activity']['recent_claim_comments'], [])
                        self.assertEqual(data['activity']['timeline_coverage'], 'partial')
                        self.assertEqual(data['brief']['availability'], 'confirm_first')
                        self.assertIsNone(data['brief']['starting_point'])
                        self.assertNotIn('/repos/owner/repo', requests)
                        self.assertNotIn('claimer', response.text)
                        self.assertNotIn('working on this', response.text)

    def test_start_preserves_verified_warnings_alongside_malformed_companion_rows(self):
        base = '/repos/owner/repo/issues/1'
        endpoints = ('/api/v1/search/1/start',
                     '/api/v1/search/global/start?repo=owner/repo&number=1&github_id=20')
        blocker_raw = 'https://github.com/Other/Repo/issues/8'
        blocker_norm = 'https://github.com/other/repo/issues/8'
        pr_raw = 'https://github.com/External/Fork/pull/14'
        pr_norm = 'https://github.com/external/fork/pull/14'
        mode = 'pr_and_malformed'

        def respond(request):
            if request.url.path == base:
                return httpx.Response(200, json={
                    'id': 20, 'number': 1, 'html_url': 'https://github.com/owner/repo/issues/1',
                    'state': 'open', 'locked': False, 'assignees': [], 'title': 'Add tests',
                    'updated_at': datetime.now(timezone.utc).isoformat(),
                })
            if request.url.path == base + '/dependencies/blocked_by':
                if mode == 'blocker_and_malformed_closed':
                    return httpx.Response(200, json=[
                        {'state': 'open', 'number': 8, 'html_url': blocker_raw},
                        {'state': 'closed', 'number': 9, 'html_url': 'https://example.com/bad'},
                    ])
                if mode == 'malformed_closed_only':
                    return httpx.Response(200, json=[
                        {'state': 'closed', 'number': True, 'html_url': 'https://github.com/other/repo/issues/1'},
                    ])
                return httpx.Response(200, json=[])
            if request.url.path == base + '/timeline':
                if mode == 'pr_and_malformed':
                    return httpx.Response(200, json=[
                        {'event': 'cross-referenced', 'source': {'issue': {
                            'number': 14, 'state': 'open', 'pull_request': {}, 'html_url': pr_raw}}},
                        {'event': 'commented', 'user': {'type': 'User', 'login': ''},
                         'created_at': 'not-a-date', 'body': 'bad', 'html_url': 'https://example.com/x'},
                    ])
                return httpx.Response(200, json=[])
            return httpx.Response(404)

        def client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        with patch('contribmatch.api.search.GitHubClient', side_effect=client):
            for endpoint in endpoints:
                mode = 'pr_and_malformed'
                res = self.client.get(endpoint)
                self.assertEqual(res.status_code, 200, res.text)
                data = res.json()
                self.assertEqual(data['activity']['timeline_coverage'], 'partial')
                self.assertEqual(data['activity']['referencing_open_pull_requests'], [pr_norm])
                self.assertEqual(data['brief']['availability'], 'check_existing_work')
                self.assertIn(pr_norm, data['brief']['first_step']['sources'])

                mode = 'blocker_and_malformed_closed'
                res = self.client.get(endpoint)
                self.assertEqual(res.status_code, 200, res.text)
                data = res.json()
                self.assertEqual(data['brief']['blocking_dependencies'],
                                 {'coverage': 'partial', 'open_issue_urls': [blocker_norm]})
                self.assertEqual(data['brief']['availability'], 'blocked_by_open_issue')
                self.assertIn(blocker_norm, data['brief']['first_step']['sources'])

                mode = 'malformed_closed_only'
                res = self.client.get(endpoint)
                self.assertEqual(res.status_code, 200, res.text)
                data = res.json()
                self.assertEqual(data['brief']['blocking_dependencies'],
                                 {'coverage': 'partial', 'open_issue_urls': []})
                self.assertEqual(data['brief']['availability'], 'confirm_first')

    def test_start_keeps_edit_guidance_for_well_formed_non_qualifying_events(self):
        base = '/repos/owner/repo/issues/1'
        endpoints = ('/api/v1/search/1/start',
                     '/api/v1/search/global/start?repo=owner/repo&number=1&github_id=20')
        metadata = {'private': False, 'full_name': 'owner/repo', 'default_branch': 'main',
                    'archived': False, 'disabled': False}
        now_iso = datetime.now(timezone.utc).isoformat()

        def respond(request):
            if request.url.path == base:
                return httpx.Response(200, json={
                    'id': 20, 'number': 1, 'html_url': 'https://github.com/owner/repo/issues/1',
                    'state': 'open', 'locked': False, 'assignees': [], 'title': 'Add tests',
                    'updated_at': now_iso,
                })
            if request.url.path == base + '/dependencies/blocked_by':
                return httpx.Response(200, json=[
                    {'state': 'closed', 'number': 7, 'html_url': 'https://github.com/other/repo/issues/7'},
                ])
            if request.url.path == base + '/timeline':
                return httpx.Response(200, json=[
                    {'event': 'labeled', 'label': {'name': 'good first issue'}},
                    {'event': 'commented', 'user': {'type': 'Bot', 'login': 'triage-bot'},
                     'created_at': now_iso, 'body': "I'm working on this",
                     'html_url': 'https://github.com/Owner/Repo/issues/1#issuecomment-10'},
                    {'event': 'commented', 'user': {'type': 'User', 'login': 'alice'},
                     'created_at': now_iso, 'body': 'Could someone clarify the expected behavior?',
                     'html_url': 'https://github.com/owner/repo/issues/1#issuecomment-11'},
                    {'event': 'cross-referenced', 'source': {'issue': {
                        'number': 15, 'state': 'closed', 'pull_request': {},
                        'html_url': 'https://github.com/other/repo/pull/15'}}},
                    {'event': 'cross-referenced', 'source': {'issue': {
                        'number': 16, 'state': 'open',
                        'html_url': 'https://github.com/other/repo/issues/16'}}},
                ])
            if request.url.path == '/repos/owner/repo':
                return httpx.Response(200, json=metadata)
            return httpx.Response(404)

        def client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        with patch('contribmatch.api.search.GitHubClient', side_effect=client):
            for endpoint in endpoints:
                with self.subTest(endpoint=endpoint):
                    response = self.client.get(endpoint)
                    self.assertEqual(response.status_code, 200, response.text)
                    data = response.json()
                    self.assertEqual(data['activity']['timeline_coverage'], 'complete')
                    self.assertEqual(data['activity']['recent_claim_comments'], [])
                    self.assertEqual(data['activity']['referencing_open_pull_requests'], [])
                    self.assertEqual(data['brief']['blocking_dependencies'],
                                     {'coverage': 'complete', 'open_issue_urls': []})
                    self.assertEqual(data['brief']['availability'], 'no_conflict_observed')
                    self.assertNotIn('triage-bot', response.text)
                    self.assertNotIn('alice', response.text)


    def test_start_brief_rejects_poisoned_root_and_guide_while_preserving_structured_brief_and_request_count(self):
        base = '/repos/owner/repo'
        issue = {'id': 20, 'number': 1, 'html_url': 'https://github.com/owner/repo/issues/1',
                 'state': 'open', 'locked': False, 'assignees': [], 'title': 'Add tests for parser'}
        metadata = {'private': False, 'full_name': 'owner/repo', 'default_branch': 'release/v1#beta',
                    'archived': False, 'disabled': False}
        guide_url = 'https://github.com/owner/repo/blob/main/../secret'
        root_items = [
            {'path': 'innocent\u2028dir: tests', 'type': 'file'},
            {'path': 'innocent\u2029file: README.md', 'type': 'file'},
        ]
        paths = []

        def respond(request):
            paths.append(request.url.path)
            if request.url.path == base + '/issues/1':
                return httpx.Response(200, json=issue)
            if request.url.path == base + '/issues/1/dependencies/blocked_by':
                return httpx.Response(200, json=[])
            if request.url.path == base + '/issues/1/timeline':
                return httpx.Response(200, json=[])
            if request.url.path == base:
                return httpx.Response(200, json=metadata)
            if request.url.path == base + '/community/profile':
                return httpx.Response(200, json={'files': {'contributing': {'html_url': guide_url}}})
            if request.url.path == base + '/contents/':
                return httpx.Response(200, json=root_items)
            return httpx.Response(404)

        def client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        endpoints = (
            '/api/v1/search/1/start',
            '/api/v1/search/global/start?repo=owner/repo&number=1&github_id=20',
        )
        with patch('contribmatch.api.search.GitHubClient', side_effect=client):
            for endpoint in endpoints:
                paths.clear()
                response = self.client.get(endpoint)
                self.assertEqual(response.status_code, 200, response.text)
                brief = response.json()['brief']
                self.assertEqual(brief['availability'], 'no_conflict_observed')
                self.assertIsNone(brief['starting_point'])
                self.assertIsNone(brief['setup_reference'])
                self.assertEqual(brief['first_step']['sources'], ['https://github.com/owner/repo/issues/1'])
                self.assertEqual(len(paths), 7)

            guide_url = 'https://github.com/owner/repo/blob/release/v1%23beta/.github/CONTRIBUTING.md'
            root_items = [
                {'path': 'tests', 'type': 'dir'},
                {'path': 'docs', 'type': 'symlink', 'target': '../../secret'},
                {'path': 'README.md', 'type': 'file'},
            ]
            for endpoint in endpoints:
                paths.clear()
                response = self.client.get(endpoint)
                self.assertEqual(response.status_code, 200, response.text)
                brief = response.json()['brief']
                expected_dir = 'https://github.com/owner/repo/tree/release%2Fv1%23beta/tests'
                self.assertEqual(brief['availability'], 'no_conflict_observed')
                self.assertEqual(brief['starting_point'], {'path': 'tests', 'url': expected_dir})
                self.assertEqual(brief['setup_reference'], {'kind': 'contributing_guide', 'url': guide_url})
                self.assertEqual(brief['first_step']['sources'], [
                    'https://github.com/owner/repo/issues/1',
                    expected_dir,
                    guide_url,
                ])
                self.assertEqual(len(paths), 7)



if __name__ == '__main__':
    unittest.main()
