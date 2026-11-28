import asyncio
import re
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import httpx
from fastapi.testclient import TestClient

from contribmatch.config import Settings
from contribmatch.database import connect, initialize
from contribmatch.main import create_app
from contribmatch.services.embeddings import DIMENSIONS, index_issues, normalize
from contribmatch.services.github_client import GitHubClient
from contribmatch.services.ingest import ingest_repository, store_repository


class FakeWorkflowEncoder:
    """Deterministic local encoder projecting domain keywords onto fixed orthogonal axes."""

    AXES = (
        ('python', 'pytest', 'fixture', 'fastapi', 'testing', 'async'),
        ('rust', 'cargo', 'borrow', 'crate', 'compiler'),
        ('go', 'golang', 'goroutine', 'channel', 'concurrency'),
        ('typescript', 'react', 'frontend', 'dom'),
    )

    def __init__(self, model_name: str = 'synthetic-workflow-v1'):
        self.model_name = model_name

    def encode(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            words = set(re.findall(r'\w+', text.lower()))
            vec = [0.0] * DIMENSIONS
            for idx, keywords in enumerate(self.AXES):
                if words.intersection(keywords):
                    vec[idx] = 1.0
            if not any(vec):
                vec[len(self.AXES)] = 1.0
            vectors.append(normalize(vec))
        return vectors


def make_repo(
    github_id: int,
    full_name: str,
    *,
    language: str | None,
    topics: list[str],
    updated_at: str = '2026-11-20T00:00:00Z',
) -> dict:
    return {
        'id': github_id,
        'full_name': full_name,
        'description': f'{full_name} repository',
        'language': language,
        'topics': topics,
        'stargazers_count': 100,
        'updated_at': updated_at,
    }


def make_issue(
    github_id: int,
    repo_full_name: str,
    number: int,
    title: str,
    *,
    body: str | None = None,
    state: str = 'open',
    labels: list[str] | None = None,
    assignees: list[str] | None = None,
    comments: int = 0,
    created_at: str = '2026-11-10T00:00:00Z',
    updated_at: str = '2026-11-20T10:00:00Z',
    closed_at: str | None = None,
) -> dict:
    return {
        'id': github_id,
        'number': number,
        'title': title,
        'body': body,
        'state': state,
        'labels': [{'name': name} for name in (labels or [])],
        'assignees': [{'login': login} for login in (assignees or [])],
        'comments': comments,
        'created_at': created_at,
        'updated_at': updated_at,
        'closed_at': closed_at,
        'html_url': f'https://github.com/{repo_full_name}/issues/{number}',
    }


class AcceptanceWorkflowTests(unittest.TestCase):
    def setUp(self):
        # Isolate recency ranking from the wall clock without mocking the ranker.
        class FixedDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                instant = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)
                return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)

        clock = patch('contribmatch.services.recommend.datetime', FixedDateTime)
        clock.start()
        self.addCleanup(clock.stop)

    def _temp_db_path(self) -> Path:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return Path(folder.name) / 'acceptance.db'

    def test_usable_local_recommendation_workflow_end_to_end(self):
        """Scenario A: ingest -> index -> health/search -> manual profile -> recommend -> disabled agent."""
        db_path = self._temp_db_path()
        encoder = FakeWorkflowEncoder()
        disabled_factory = Mock(side_effect=AssertionError('Provider must not be constructed when agent is disabled'))

        repos = {
            'pallets/pytest-demo': make_repo(
                1001, 'pallets/pytest-demo', language='Python', topics=['testing', 'python']
            ),
            'rust-lang/cargo-demo': make_repo(
                1002, 'rust-lang/cargo-demo', language='Rust', topics=['rust', 'cli']
            ),
        }
        issues_by_repo = {
            'pallets/pytest-demo': [
                make_issue(
                    2001,
                    'pallets/pytest-demo',
                    101,
                    'Add async pytest fixture scoping',
                    body='Support async fixture teardown in test suites.',
                    labels=['good first issue', 'testing'],
                    comments=2,
                ),
                make_issue(
                    2002,
                    'pallets/pytest-demo',
                    102,
                    'Refactor plugin hook discovery',
                    body='Improve plugin loading speed in Python.',
                    labels=['enhancement'],
                    assignees=['maintainer'],
                    comments=0,
                ),
                make_issue(
                    2003,
                    'pallets/pytest-demo',
                    103,
                    'Roadmap',
                    body='2026 python testing roadmap and priorities.',
                    labels=['planning'],
                ),
                {
                    'id': 2004,
                    'number': 104,
                    'pull_request': {'url': 'https://api.github.com/repos/pallets/pytest-demo/pulls/104'},
                    'title': 'PR: async pytest fixture draft',
                    'state': 'open',
                    'created_at': '2026-11-10T00:00:00Z',
                    'updated_at': '2026-11-20T10:00:00Z',
                    'html_url': 'https://github.com/pallets/pytest-demo/pull/104',
                },
                make_issue(
                    2005,
                    'pallets/pytest-demo',
                    105,
                    'Closed python fixture bug',
                    body='Already fixed in previous release.',
                    state='closed',
                    updated_at='2026-11-19T00:00:00Z',
                    closed_at='2026-11-19T00:00:00Z',
                ),
            ],
            'rust-lang/cargo-demo': [
                make_issue(
                    2006,
                    'rust-lang/cargo-demo',
                    201,
                    'Improve cargo lockfile error message',
                    body='Clarify borrow checker and crate dependency conflict output.',
                    labels=['good first issue', 'compiler'],
                    comments=1,
                ),
            ],
        }

        def github_handler(request: httpx.Request) -> httpx.Response:
            for full_name, repo_payload in repos.items():
                if request.url.path == f'/repos/{full_name}':
                    return httpx.Response(200, json=repo_payload)
                if request.url.path == f'/repos/{full_name}/issues':
                    return httpx.Response(200, json=issues_by_repo[full_name])
            return httpx.Response(404, json={'message': 'Not Found'})

        async def ingest_all() -> dict[str, dict]:
            db = connect(db_path)
            try:
                initialize(db)
                transport = httpx.MockTransport(github_handler)
                async with GitHubClient(token='', transport=transport) as gh:
                    res_py = await ingest_repository(gh, db, 'pallets/pytest-demo')
                    res_rs = await ingest_repository(gh, db, 'rust-lang/cargo-demo')
                index_stats = index_issues(db, encoder)
                return {'py': res_py, 'rs': res_rs, 'index': index_stats}
            finally:
                db.close()

        summary = asyncio.run(ingest_all())
        self.assertEqual(summary['py']['inserted'], 4)  # PR excluded; closed issue stored
        self.assertEqual(summary['rs']['inserted'], 1)
        self.assertEqual(summary['index']['indexed'], 4)  # 4 open non-PR issues indexed

        app = create_app(
            Settings(database_path=db_path, agent_enabled=False, _env_file=None),
            encoder=encoder,
            model_factory=disabled_factory,
        )
        with TestClient(app) as client:
            health = client.get('/api/v1/health')
            self.assertEqual(health.status_code, 200)
            health_data = health.json()
            self.assertEqual(health_data['issues_count'], 4)
            self.assertEqual(health_data['indexed_issues_count'], 4)
            self.assertFalse(health_data['llm_available'])
            self.assertEqual(health_data['embedding_model'], 'synthetic-workflow-v1')

            search_resp = client.get('/api/v1/search', params={'q': 'pytest fixture', 'mode': 'hybrid'})
            self.assertEqual(search_resp.status_code, 200)
            search_results = search_resp.json()['results']
            self.assertEqual(search_results[0]['repo'], 'pallets/pytest-demo')
            self.assertEqual(search_results[0]['number'], 101)
            self.assertEqual(
                search_results[0]['html_url'],
                'https://github.com/pallets/pytest-demo/issues/101',
            )
            self.assertEqual(search_results[0]['match_method'], 'hybrid_rrf')

            prof_resp = client.post(
                '/api/v1/profiles',
                json={'manual_skills': 'Python, pytest, testing', 'experience_level': 'beginner'},
            )
            self.assertEqual(prof_resp.status_code, 200, prof_resp.text)
            profile = prof_resp.json()
            profile_id = profile['id']
            self.assertIsNone(profile['github_username'])
            self.assertEqual(profile['experience_level'], 'beginner')
            self.assertIn('Python, pytest, testing', profile['profile_summary'])

            rec_resp = client.get(f'/api/v1/recommend/{profile_id}', params={'limit': 10})
            self.assertEqual(rec_resp.status_code, 200, rec_resp.text)
            rec_data = rec_resp.json()
            self.assertEqual(rec_data['profile']['id'], profile_id)
            self.assertEqual(rec_data['profile']['experience_level'], 'beginner')

            recs = rec_data['recommendations']
            returned_numbers = [item['number'] for item in recs]
            # Meta issue #103 (Roadmap), PR #104, and closed issue #105 must not appear.
            self.assertEqual(set(returned_numbers), {101, 102, 201})
            self.assertEqual([item['rank'] for item in recs], [1, 2, 3])
            self.assertEqual(recs[0]['repo'], 'pallets/pytest-demo')
            self.assertEqual(recs[0]['number'], 101)
            self.assertEqual(
                recs[0]['html_url'],
                'https://github.com/pallets/pytest-demo/issues/101',
            )
            self.assertEqual(recs[0]['difficulty'], 'beginner')
            self.assertEqual(recs[0]['labels'], ['good first issue', 'testing'])
            self.assertIn('python', recs[0]['explanation'].lower())
            self.assertGreater(recs[0]['match_score'], recs[1]['match_score'])
            self.assertEqual(recs[-1]['repo'], 'rust-lang/cargo-demo')

            agent_resp = client.post(
                '/api/v1/agent/chat',
                json={'message': 'Which issue should I pick first?', 'profile_id': profile_id},
            )
            self.assertEqual(agent_resp.status_code, 503)
            disabled_factory.assert_not_called()

    def test_source_updates_and_close_reopen_invalidate_and_recover(self):
        """Scenario B: updates/close via store_repository invalidate stale vectors/FTS until reindexed/reopened."""
        db_path = self._temp_db_path()
        encoder = FakeWorkflowEncoder()
        repo = make_repo(3001, 'acme/polyglot', language=None, topics=[])
        py_issue = make_issue(
            4001,
            'acme/polyglot',
            1,
            'python async fixture runner',
            body='Fix async fixture teardown.',
            labels=['python', 'testing'],
            updated_at='2026-11-20T00:00:00Z',
        )
        rust_issue = make_issue(
            4002,
            'acme/polyglot',
            2,
            'rust cargo crate resolver',
            body='Improve borrow checker diagnostics.',
            labels=['rust'],
            updated_at='2026-11-20T00:00:00Z',
        )
        py_stable = make_issue(
            4003,
            'acme/polyglot',
            3,
            'python linting rule',
            body='Check unused imports in python modules.',
            labels=['python'],
            updated_at='2026-11-20T00:00:00Z',
        )

        db = connect(db_path)
        try:
            initialize(db)
            store_repository(db, repo, [py_issue, rust_issue, py_stable], indexed_at='2026-11-20T00:00:00Z')
            self.assertEqual(index_issues(db, encoder)['indexed'], 3)
        finally:
            db.close()

        app = create_app(
            Settings(database_path=db_path, agent_enabled=False, _env_file=None),
            encoder=encoder,
        )
        with TestClient(app) as client:
            go_profile_id = client.post(
                '/api/v1/profiles',
                json={'manual_skills': 'Go, concurrency, goroutine'},
            ).json()['id']

            # Baseline: issue #1 ranks first for "fixture"; no literal "goroutine" hit exists.
            for mode in ('hybrid', 'semantic', 'keyword'):
                rows = client.get('/api/v1/search', params={'q': 'fixture', 'mode': mode}).json()['results']
                self.assertEqual(rows[0]['number'], 1, f'baseline failed for {mode}')
            self.assertEqual(
                client.get('/api/v1/search', params={'q': 'goroutine', 'mode': 'keyword'}).json()['results'],
                [],
            )

            # 1) Update issue #1 content from Python fixture to Go goroutine via store_repository (before reindex).
            repurposed = make_issue(
                4001,
                'acme/polyglot',
                1,
                'go goroutine worker pool',
                body='Fix channel concurrency leak.',
                labels=['go', 'concurrency'],
                updated_at='2026-11-21T00:00:00Z',
            )
            db = connect(db_path)
            try:
                upd = store_repository(db, repo, [repurposed], indexed_at='2026-11-21T00:00:00Z')
                self.assertEqual(upd['updated'], 1)
            finally:
                db.close()

            health_after_update = client.get('/api/v1/health').json()
            self.assertEqual(health_after_update['issues_count'], 3)
            self.assertEqual(health_after_update['indexed_issues_count'], 2)

            # Before reindex, issue #1 has no vector and updated FTS text, so "fixture" cannot return #1 in any mode.
            for mode in ('hybrid', 'semantic', 'keyword'):
                fix_rows = client.get('/api/v1/search', params={'q': 'fixture', 'mode': mode}).json()['results']
                self.assertTrue(all(r['number'] != 1 for r in fix_rows), f'stale fixture hit in {mode}')

            # Keyword/hybrid immediately reflect updated FTS text; semantic and recommend wait for reindex.
            kw_go = client.get('/api/v1/search', params={'q': 'goroutine', 'mode': 'keyword'}).json()['results']
            self.assertEqual([r['number'] for r in kw_go], [1])
            self.assertEqual(kw_go[0]['title'], 'go goroutine worker pool')
            sem_go_before = client.get('/api/v1/search', params={'q': 'goroutine', 'mode': 'semantic'}).json()['results']
            self.assertTrue(all(r['number'] != 1 for r in sem_go_before))
            recs_before = client.get(f'/api/v1/recommend/{go_profile_id}').json()['recommendations']
            self.assertTrue(all(r['number'] != 1 for r in recs_before))

            # Reindex restores semantic search and Go recommendations.
            db = connect(db_path)
            try:
                self.assertEqual(index_issues(db, encoder), {'indexed': 1, 'unchanged': 2, 'changed_during_encoding': 0})
            finally:
                db.close()

            self.assertEqual(client.get('/api/v1/health').json()['indexed_issues_count'], 3)
            for mode in ('hybrid', 'semantic', 'keyword'):
                go_rows = client.get('/api/v1/search', params={'q': 'goroutine', 'mode': mode}).json()['results']
                self.assertEqual(go_rows[0]['number'], 1, f'missing updated hit in {mode}')
            # After reindex, "fixture" matches #3 semantically (and #1 is absent in keyword, ranked behind #3 in semantic/hybrid).
            self.assertEqual(
                client.get('/api/v1/search', params={'q': 'fixture', 'mode': 'keyword'}).json()['results'],
                [],
            )
            self.assertEqual(
                client.get('/api/v1/search', params={'q': 'fixture', 'mode': 'hybrid'}).json()['results'][0]['number'],
                3,
            )

            go_recs = client.get(f'/api/v1/recommend/{go_profile_id}').json()['recommendations']
            self.assertEqual(go_recs[0]['number'], 1)
            self.assertEqual(go_recs[0]['title'], 'go goroutine worker pool')

            # 2) Close issue #1 via store_repository and confirm it disappears even if index_issues runs.
            closed = dict(repurposed, state='closed', updated_at='2026-11-22T00:00:00Z', closed_at='2026-11-22T00:00:00Z')
            db = connect(db_path)
            try:
                self.assertEqual(store_repository(db, repo, [closed], indexed_at='2026-11-22T00:00:00Z')['updated'], 1)
                self.assertEqual(index_issues(db, encoder)['indexed'], 0)
            finally:
                db.close()

            health_closed = client.get('/api/v1/health').json()
            self.assertEqual(health_closed['issues_count'], 2)
            self.assertEqual(health_closed['indexed_issues_count'], 2)
            for mode in ('hybrid', 'semantic', 'keyword'):
                rows = client.get('/api/v1/search', params={'q': 'goroutine', 'mode': mode}).json()['results']
                self.assertTrue(all(r['number'] != 1 for r in rows), f'closed issue returned in {mode}')
            closed_recs = client.get(f'/api/v1/recommend/{go_profile_id}').json()['recommendations']
            self.assertTrue(all(r['number'] != 1 for r in closed_recs))

            # 3) Reopen issue #1 via store_repository, reindex, and verify full recovery.
            reopened = dict(repurposed, state='open', updated_at='2026-11-23T00:00:00Z', closed_at=None)
            db = connect(db_path)
            try:
                self.assertEqual(store_repository(db, repo, [reopened], indexed_at='2026-11-23T00:00:00Z')['updated'], 1)
                self.assertEqual(index_issues(db, encoder)['indexed'], 1)
            finally:
                db.close()

            health_reopened = client.get('/api/v1/health').json()
            self.assertEqual(health_reopened['issues_count'], 3)
            self.assertEqual(health_reopened['indexed_issues_count'], 3)
            for mode in ('hybrid', 'semantic', 'keyword'):
                rows = client.get('/api/v1/search', params={'q': 'goroutine', 'mode': mode}).json()['results']
                self.assertEqual(rows[0]['number'], 1)
            recovered_recs = client.get(f'/api/v1/recommend/{go_profile_id}').json()['recommendations']
            self.assertEqual(recovered_recs[0]['number'], 1)

    def test_persisted_state_survives_database_reopen(self):
        """Scenario C: ingested issues, vectors, and profiles survive full app/DB shutdown and reopen."""
        db_path = self._temp_db_path()
        repo = make_repo(5001, 'pallets/flask-demo', language='Python', topics=['web', 'testing'])
        issues = [
            make_issue(
                6001,
                'pallets/flask-demo',
                50,
                'Add async pytest client fixture',
                body='Expose an async test client fixture for FastAPI/Flask.',
                labels=['good first issue', 'testing'],
            ),
            make_issue(
                6002,
                'pallets/flask-demo',
                51,
                'Document cargo build flags',
                body='Explain rust crate compilation options.',
                labels=['docs'],
            ),
        ]

        with TestClient(
            create_app(Settings(database_path=db_path, session_secret='acceptance-test-secret-32-characters', _env_file=None), encoder=FakeWorkflowEncoder())
        ) as client1:
            db = connect(db_path)
            try:
                store_repository(db, repo, issues, indexed_at='2026-11-20T12:00:00Z')
                self.assertEqual(index_issues(db, FakeWorkflowEncoder())['indexed'], 2)
            finally:
                db.close()

            prof_resp = client1.post(
                '/api/v1/profiles',
                json={'manual_skills': 'Python, pytest, async', 'experience_level': 'beginner'},
            )
            self.assertEqual(prof_resp.status_code, 200, prof_resp.text)
            profile = prof_resp.json()
            profile_id = profile['id']

            rec1 = client1.get(f'/api/v1/recommend/{profile_id}').json()
            top_issue_id = rec1['recommendations'][0]['issue_id']
            top_url = rec1['recommendations'][0]['html_url']
            persisted_cookie = client1.cookies.get('cm_session')
            self.assertEqual(rec1['recommendations'][0]['number'], 50)

        # Fresh application and encoder instances against the same file-backed database.
        with TestClient(
            create_app(Settings(database_path=db_path, session_secret='acceptance-test-secret-32-characters', _env_file=None), encoder=FakeWorkflowEncoder())
        ) as client2:
            client2.cookies.set('cm_session', persisted_cookie)
            health = client2.get('/api/v1/health').json()
            self.assertEqual(health['issues_count'], 2)
            self.assertEqual(health['indexed_issues_count'], 2)
            self.assertEqual(health['index_updated_at'], '2026-11-20T12:00:00.000000Z')

            for mode in ('hybrid', 'semantic', 'keyword'):
                rows = client2.get('/api/v1/search', params={'q': 'pytest fixture', 'mode': mode}).json()['results']
                self.assertEqual(rows[0]['issue_id'], top_issue_id)
                self.assertEqual(rows[0]['html_url'], top_url)

            rec2_resp = client2.get(f'/api/v1/recommend/{profile_id}')
            self.assertEqual(rec2_resp.status_code, 200, rec2_resp.text)
            rec2 = rec2_resp.json()
            self.assertEqual(rec2['profile']['id'], profile_id)
            self.assertEqual(rec2['profile']['profile_summary'], profile['profile_summary'])
            self.assertEqual(rec2['recommendations'][0]['issue_id'], top_issue_id)
            self.assertEqual(rec2['recommendations'][0]['html_url'], top_url)

        db = connect(db_path)
        try:
            history_count = db.execute(
                'SELECT count(*) FROM recommendations WHERE profile_id=?', (profile_id,)
            ).fetchone()[0]
            self.assertEqual(history_count, 4)
        finally:
            db.close()

    def test_model_upgrade_incompatibility_transition_and_recovery(self):
        """Scenario D: index/profile model-version mismatch returns safe 503s and recovers cleanly."""
        db_path = self._temp_db_path()
        v1_encoder = FakeWorkflowEncoder(model_name='workflow-model-v1')
        v2_encoder = FakeWorkflowEncoder(model_name='workflow-model-v2')

        repo = make_repo(7001, 'org/tools', language='Python', topics=['testing'])
        issues = [
            make_issue(
                8001,
                'org/tools',
                10,
                'Python pytest plugin hook',
                body='Add async fixture cleanup.',
                labels=['good first issue'],
            ),
            make_issue(
                8002,
                'org/tools',
                11,
                'Rust cargo wrapper',
                body='Fix borrow check warning.',
                labels=['rust'],
            ),
        ]

        db = connect(db_path)
        try:
            initialize(db)
            store_repository(db, repo, issues, indexed_at='2026-11-20T00:00:00Z')
            self.assertEqual(index_issues(db, v1_encoder)['indexed'], 2)
        finally:
            db.close()

        gh_signals = {
            'github_username': 'pydev',
            'display_name': 'Py Dev',
            'languages': {'Python': 1.0},
            'topics': ['testing'],
        }

        with TestClient(
            create_app(Settings(database_path=db_path, session_secret='acceptance-test-secret-32-characters', _env_file=None), encoder=v1_encoder)
        ) as client_v1:
            manual_v1_id = client_v1.post(
                '/api/v1/profiles', json={'manual_skills': 'Python, pytest'}
            ).json()['id']
            with patch('contribmatch.api.profiles.github_signals', new=AsyncMock(return_value=gh_signals)):
                gh_v1_id = client_v1.post('/api/v1/profiles', json={'github_username': 'pydev'}).json()['id']

            self.assertEqual(client_v1.get(f'/api/v1/recommend/{manual_v1_id}').status_code, 200)
            self.assertEqual(client_v1.get(f'/api/v1/recommend/{gh_v1_id}').status_code, 200)
            persisted_cookie = client_v1.cookies.get('cm_session')

        # Restart with v2 encoder before reindexing issues or refreshing v1 profiles.
        with TestClient(
            create_app(
                Settings(database_path=db_path, agent_enabled=True, session_secret='acceptance-test-secret-32-characters',
                         llm_provider='test',llm_model='fake',agent_input_usd_per_million='1',
                         agent_output_usd_per_million='1',agent_daily_usd_limit='1',agent_total_usd_limit='2',
                         agent_daily_request_limit=10,agent_total_request_limit=20,_env_file=None),
                encoder=v2_encoder,
                model_factory=lambda: (_ for _ in ()).throw(RuntimeError('internal-secret-token')),
            )
        ) as client_v2:
            client_v2.cookies.set('cm_session', persisted_cookie)
            self.assertEqual(client_v2.get('/api/v1/health').json()['embedding_model'], 'workflow-model-v2')

            # Hybrid/semantic search fail safely with 503; keyword search keeps working.
            for mode in ('hybrid', 'semantic'):
                bad_search = client_v2.get('/api/v1/search', params={'q': 'python', 'mode': mode})
                self.assertEqual(bad_search.status_code, 503)
                self.assertIn('incompatible', bad_search.json()['detail'].lower())
            kw_search = client_v2.get('/api/v1/search', params={'q': 'python', 'mode': 'keyword'})
            self.assertEqual(kw_search.status_code, 200)
            self.assertEqual(kw_search.json()['results'][0]['number'], 10)

            # Old v1 profiles return 503 on recommend.
            self.assertEqual(client_v2.get(f'/api/v1/recommend/{manual_v1_id}').status_code, 503)
            self.assertEqual(client_v2.get(f'/api/v1/recommend/{gh_v1_id}').status_code, 503)

            # A newly created v2 profile also safely returns 503 while issue index is still v1,
            # and agent fallback handles that ValueError without leaking or crashing.
            manual_v2_resp = client_v2.post('/api/v1/profiles', json={'manual_skills': 'Python, pytest'})
            self.assertEqual(manual_v2_resp.status_code, 200)
            manual_v2_id = manual_v2_resp.json()['id']
            rec_before_reindex = client_v2.get(f'/api/v1/recommend/{manual_v2_id}')
            self.assertEqual(rec_before_reindex.status_code, 503)

            agent_fallback = client_v2.post(
                '/api/v1/agent/chat',
                json={'message': 'Find Python issues', 'profile_id': manual_v2_id},
            )
            self.assertEqual(agent_fallback.status_code, 503)
            self.assertEqual(agent_fallback.json()['agent_status'], 'partial')
            self.assertEqual(agent_fallback.json()['response']['recommendations'], [])
            self.assertNotIn('internal-secret-token', agent_fallback.text)

            # Reindex issues with v2: search and the v2 profile recover; old v1 profiles still require refresh.
            db = connect(db_path)
            try:
                self.assertEqual(index_issues(db, v2_encoder)['indexed'], 2)
            finally:
                db.close()

            for mode in ('hybrid', 'semantic'):
                ok_search = client_v2.get('/api/v1/search', params={'q': 'python', 'mode': mode})
                self.assertEqual(ok_search.status_code, 200)
                self.assertEqual(ok_search.json()['results'][0]['number'], 10)

            rec_v2_after = client_v2.get(f'/api/v1/recommend/{manual_v2_id}')
            self.assertEqual(rec_v2_after.status_code, 200, rec_v2_after.text)
            self.assertEqual(rec_v2_after.json()['recommendations'][0]['number'], 10)

            self.assertEqual(client_v2.get(f'/api/v1/recommend/{manual_v1_id}').status_code, 503)
            self.assertEqual(client_v2.get(f'/api/v1/recommend/{gh_v1_id}').status_code, 503)

            # Refreshing the GitHub-backed profile keeps its ID and restores recommendations under v2.
            with patch('contribmatch.api.profiles.github_signals', new=AsyncMock(return_value=gh_signals)):
                refreshed = client_v2.post('/api/v1/profiles', json={'github_username': 'pydev'})
            self.assertEqual(refreshed.status_code, 200, refreshed.text)
            self.assertEqual(refreshed.json()['id'], gh_v1_id)

            rec_gh_after = client_v2.get(f'/api/v1/recommend/{gh_v1_id}')
            self.assertEqual(rec_gh_after.status_code, 200, rec_gh_after.text)
            self.assertEqual(rec_gh_after.json()['recommendations'][0]['number'], 10)


if __name__ == '__main__':
    unittest.main()
