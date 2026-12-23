from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from contribmatch.config import Settings
from contribmatch.database import SCHEMA_VERSION, connect
from contribmatch.main import create_app
from contribmatch.services.github_client import GitHubClient
from contribmatch.sessions import COOKIE, IDLE_SECONDS

PATH = '/api/v1/contributions'
ISSUE_URL = 'https://github.com/A-Library/An.Example/issues/42'
PULL_URL = 'https://github.com/another-org/another-repo/pull/43'


class ContributionTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory) / 'contributions.db'
        self.settings = Settings(database_path=self.path, _env_file=None,
                                 session_secret='contribution-test-secret-for-restart')

    def save(self, client, url=ISSUE_URL, status='saved'):
        response = client.post(PATH, json={'url': url, 'status': status})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        return response.json()

    def test_can_resume_after_restart_and_retry_without_duplicates(self):
        with TestClient(create_app(self.settings)) as first:
            issue = self.save(first, ISSUE_URL + '/?tab=overview#issuecomment-123')
            self.assertEqual(issue['url'], ISSUE_URL)
            self.assertEqual(issue['source'], 'self_reported')
            self.assertEqual(self.save(first, ISSUE_URL.lower()), issue)
            pull = self.save(first, PULL_URL, 'submitted')
            cookie = first.cookies.get(COOKIE)

        with TestClient(create_app(self.settings), cookies={COOKIE: cookie}) as resumed:
            response = resumed.get(PATH)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers['cache-control'], 'no-store')
            self.assertEqual(response.json(), [pull, issue])
            updated = self.save(resumed, ISSUE_URL.lower(), 'in_progress')
            self.assertEqual(updated['id'], issue['id'])
            self.assertEqual(updated['status'], 'in_progress')
            self.assertEqual(resumed.get(PATH).json(), [updated, pull])
            self.assertEqual(resumed.delete(f"{PATH}/{issue['id']}").status_code, 204)
            self.assertEqual(resumed.get(PATH).json(), [pull])

    def test_owner_isolation_and_session_cleanup(self):
        app = create_app(self.settings)
        with TestClient(app) as owner:
            entry = self.save(owner)
            with TestClient(app) as visitor:
                self.assertEqual(visitor.get(PATH).json(), [])
                self.assertEqual(visitor.delete(f"{PATH}/{entry['id']}").status_code, 404)
                self.assertNotEqual(self.save(visitor)['id'], entry['id'])
                cross_site = owner.post(PATH, json={'url': PULL_URL, 'status': 'saved'},
                                        headers={'Origin': 'https://other.example'})
                self.assertEqual(cross_site.status_code, 403)
                self.assertEqual(owner.get(PATH).json(), [entry])
                self.assertEqual(owner.post('/api/v1/session/reset').status_code, 204)
                self.assertEqual(owner.get(PATH).json(), [])
                self.assertEqual(len(visitor.get(PATH).json()), 1)
                now = app.state.sessions.clock()
                app.state.sessions.clock = lambda: now + IDLE_SECONDS + 5
                self.assertEqual(visitor.get(PATH).status_code, 401)
                self.assertEqual(visitor.get(PATH).json(), [])

        with closing(connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM contributions').fetchone()[0], 0)

    def test_export_includes_only_selected_links_in_requested_order(self):
        with TestClient(create_app(self.settings)) as client:
            issue = self.save(client, ISSUE_URL + '?tab=overview#issuecomment-123', 'in_progress')
            pull = self.save(client, PULL_URL, 'submitted')
            omitted = self.save(client, 'https://github.com/example/other/issues/99')
            response = client.post(f'{PATH}/export', json={'entry_ids': [issue['id'], pull['id'], issue['id']]})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers['content-type'], 'text/plain; charset=utf-8')
            self.assertEqual(response.headers['cache-control'], 'no-store')
            self.assertEqual(response.text, 'My contribution shortlist\nProgress is self-reported.\n\n'
                                           f'- In progress | {ISSUE_URL}\n- Submitted | {PULL_URL}\n')
            self.assertEqual(len(client.get(PATH).json()), 3)
            self.assertEqual(client.post(f'{PATH}/export', json={'entry_ids': []}).status_code, 422)
            self.assertEqual(client.delete(f"{PATH}/{omitted['id']}").status_code, 204)
            missing = client.post(f'{PATH}/export', json={'entry_ids': [issue['id'], omitted['id']]})
            self.assertEqual(missing.status_code, 404)
            self.assertNotIn(ISSUE_URL, missing.text)

    def test_export_refuses_another_sessions_entry(self):
        with TestClient(create_app(self.settings)) as client, patch(
            'contribmatch.api.contributions.GitHubClient'
        ) as github:
            other = self.save(client)
            client.cookies.clear()
            own = self.save(client, PULL_URL)
            response = client.post(f'{PATH}/export', json={
                'entry_ids': [own['id'], other['id']], 'include_github_status': True,
            })
            self.assertEqual(response.status_code, 404)
            self.assertNotIn(ISSUE_URL, response.text)
            self.assertNotIn(PULL_URL, response.text)
            github.assert_not_called()

    def test_export_can_add_github_evidence_and_keeps_the_shortlist_when_rate_limited(self):
        requests = []
        third_url = 'https://github.com/example/other/issues/99'

        def respond(request):
            self.assertNotIn('authorization', request.headers)
            requests.append(request.url.path)
            if request.url.path.endswith('/pulls/43'):
                return httpx.Response(200, json=dict(number=43, html_url=PULL_URL, state='closed', merged=True))
            self.assertTrue(request.url.path.endswith('/issues/42'))
            return httpx.Response(429, headers={'Retry-After': '15'})

        def github_client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        with TestClient(create_app(self.settings)) as client, patch(
            'contribmatch.api.contributions.GitHubClient', side_effect=github_client
        ) as github:
            issue = self.save(client, ISSUE_URL, 'in_progress')
            pull = self.save(client, PULL_URL, 'submitted')
            third = self.save(client, third_url)
            payload = {'entry_ids': [pull['id'], issue['id'], third['id'], pull['id']]}
            plain = client.post(f'{PATH}/export', json=payload)
            self.assertEqual(plain.status_code, 200)
            self.assertNotIn('GitHub reports', plain.text)
            github.assert_not_called()

            payload['include_github_status'] = True
            with patch('contribmatch.api.contributions.MAX_VERIFIED_EXPORT_ENTRIES', 2):
                self.assertEqual(client.post(f'{PATH}/export', json=payload).status_code, 422)
            github.assert_not_called()

            verified = client.post(f'{PATH}/export', json=payload)
            self.assertEqual(verified.status_code, 200, verified.text)
            self.assertEqual(verified.headers['cache-control'], 'no-store')
            self.assertIn('Progress is self-reported.', verified.text)
            self.assertIn(f'- Submitted | {PULL_URL}\n  GitHub reports merged (checked at ', verified.text)
            for line in (f'- In progress | {ISSUE_URL}', f'- Saved | {third_url}'):
                self.assertIn(line + '\n  GitHub status was not verified due to rate limiting.', verified.text)
            self.assertEqual(verified.text.count(PULL_URL), 1)
            self.assertEqual(requests, ['/repos/another-org/another-repo/pulls/43', '/repos/A-Library/An.Example/issues/42'])
            self.assertEqual(client.get(PATH).json(), [third, pull, issue])


    def test_live_status_distinguishes_github_evidence_from_saved_progress(self):
        issue_payload = dict(number=42, html_url=ISSUE_URL.lower(), state='closed')
        pull_payload = dict(number=43, html_url=PULL_URL, state='open', merged=False, draft=True)

        def respond(request):
            self.assertNotIn('authorization', request.headers)
            if request.url.path == '/repos/A-Library/An.Example/issues/42':
                return httpx.Response(200, json=issue_payload)
            self.assertEqual(request.url.path, '/repos/another-org/another-repo/pulls/43')
            return httpx.Response(200, json=pull_payload)

        def github_client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        with TestClient(create_app(self.settings)) as client, patch(
            'contribmatch.api.contributions.GitHubClient', side_effect=github_client
        ) as github:
            issue = self.save(client, ISSUE_URL, 'in_progress')
            pull = self.save(client, PULL_URL, 'submitted')
            github.assert_not_called()

            response = client.get(f"{PATH}/{issue['id']}/status")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.headers['cache-control'], 'no-store')
            result = response.json()
            self.assertEqual(result['contribution'], issue)
            self.assertEqual((result['github']['kind'], result['github']['state']), ('issue', 'closed'))
            self.assertEqual(result['github']['source'], 'github')
            self.assertEqual(result['github']['url'], ISSUE_URL)
            self.assertTrue(result['github']['checked_at'].endswith('Z'))

            for state, merged, draft, expected in (
                ('open', False, True, 'draft'), ('open', False, False, 'open'),
                ('closed', False, False, 'closed'), ('closed', True, False, 'merged'),
            ):
                with self.subTest(expected=expected):
                    pull_payload.update(state=state, merged=merged, draft=draft)
                    result = client.get(f"{PATH}/{pull['id']}/status").json()
                    self.assertEqual(result['contribution'], pull)
                    self.assertEqual((result['github']['kind'], result['github']['state']), ('pull_request', expected))
            self.assertEqual(client.get(PATH).json(), [pull, issue])
            calls = github.call_count
            client.cookies.clear()
            self.assertEqual(client.get(f"{PATH}/{issue['id']}/status").status_code, 404)
            self.assertEqual(github.call_count, calls)

    def test_status_distinguishes_an_unavailable_link_from_github_failure(self):
        responses = iter([
            httpx.Response(404),
            httpx.Response(429, headers={'Retry-After': '15'}),
            httpx.Response(200, json=dict(number=42, state='open', html_url=ISSUE_URL, pull_request={})),
            httpx.Response(200, json=dict(number=42, state='open', html_url='https://example.com/wrong')),
        ])

        def github_client(**options):
            return GitHubClient(transport=httpx.MockTransport(lambda _: next(responses)), **options)

        with TestClient(create_app(self.settings)) as client, patch(
            'contribmatch.api.contributions.GitHubClient', side_effect=github_client
        ):
            entry = self.save(client)
            path = f"{PATH}/{entry['id']}/status"
            self.assertEqual(client.get(path).json()['github']['state'], 'unavailable')
            limited = client.get(path)
            self.assertEqual(limited.status_code, 503)
            self.assertEqual(limited.headers['Retry-After'], '15')
            self.assertEqual(client.get(path).json()['github']['state'], 'unavailable')
            self.assertEqual(client.get(path).status_code, 502)
            self.assertEqual(client.get(PATH).json(), [entry])

    def test_validates_links_and_bounds_creations_without_blocking_updates(self):
        with TestClient(create_app(self.settings)) as client, patch(
            'contribmatch.api.contributions.MAX_CONTRIBUTIONS', 1
        ):
            for url in ('https://github.com.evil.example/owner/repo/issues/1',
                        'https://github.com/owner/../issues/1',
                        'https://github.com/owner/repo/pull/2/files',
                        'https://github.com/owner/repo',
                        'https://github.com@other.example/owner/repo/issues/1'):
                with self.subTest(url=url):
                    self.assertEqual(client.post(PATH, json={'url': url, 'status': 'saved'}).status_code, 422)
            self.assertEqual(client.post(PATH, json={'url': ISSUE_URL, 'status': 'merged'}).status_code, 422)
            issue = self.save(client)
            self.assertEqual(client.post(PATH, json={'url': PULL_URL, 'status': 'saved'}).status_code, 409)
            self.assertEqual(self.save(client, ISSUE_URL, 'in_progress')['id'], issue['id'])
            self.assertEqual(client.delete(f"{PATH}/{issue['id']}").status_code, 204)
            self.save(client, PULL_URL)

    def test_v5_database_can_add_progress_without_invalidating_sessions(self):
        with TestClient(create_app(self.settings)) as client:
            self.assertEqual(client.get(PATH).status_code, 200)
            cookie = client.cookies.get(COOKIE)
            owner_id = cookie.partition('.')[0]
        with closing(connect(self.path)) as db:
            db.executescript('DROP TABLE contributions; PRAGMA user_version=5;')

        with TestClient(create_app(self.settings), cookies={COOKIE: cookie}) as upgraded:
            entry = self.save(upgraded)

        with closing(connect(self.path)) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
            row = db.execute('SELECT owner_session_id FROM contributions WHERE id=?', (entry['id'],)).fetchone()
            self.assertEqual(row[0], owner_id)
