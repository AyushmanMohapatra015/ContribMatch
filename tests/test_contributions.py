from contextlib import closing
import asyncio
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient

from contribmatch.config import Settings
from contribmatch.api.contributions import GitHubStatus, _shortlist_status
from contribmatch.database import SCHEMA_VERSION, connect
from contribmatch.main import create_app
from contribmatch.services.github_client import GitHubClient, GitHubError, GitHubRateLimitError
from contribmatch.sessions import COOKIE, IDLE_SECONDS

PATH = '/api/v1/contributions'
ISSUE_URL = 'https://github.com/A-Library/An.Example/issues/42'
PULL_URL = 'https://github.com/another-org/another-repo/pull/43'


class ContributionTests(unittest.TestCase):
    def test_export_shares_deadline_and_preserves_completed_evidence(self):
        reads = []

        async def read(client, entry):
            reads.append(entry.url)
            if len(reads) == 1:
                return GitHubStatus(kind='issue', state='open', url=entry.url,
                                    checked_at=datetime.now(timezone.utc))
            await asyncio.sleep(1)
            self.fail('The shared export deadline did not cancel the slow request.')

        with TestClient(create_app(self.settings)) as client:
            first = self.save(client)
            second = self.save(client, 'https://github.com/example/repo/issues/9')
            client.put(f"{PATH}/{first['id']}/submission", json={'submission_url': PULL_URL})
            with patch('contribmatch.api.contributions.GITHUB_STATUS_TIMEOUT', .05), patch(
                'contribmatch.api.contributions.GitHubClient'
            ) as github, patch('contribmatch.api.contributions._read_github_status', side_effect=read), patch(
                'contribmatch.api.contributions._shortlist_status', wraps=_shortlist_status,
            ) as status:
                result = client.post(f'{PATH}/export', json={
                    'entry_ids': [first['id'], second['id']], 'include_github_status': True,
                    'include_submission_status': True,
                })
            self.assertEqual(result.status_code, 200, result.text)
            self.assertIn('GitHub reports open', result.text)
            self.assertIn('Linked PR status | GitHub status was not checked within the export time limit.', result.text)
            self.assertEqual(reads[:2], [ISSUE_URL, second['url']])
            self.assertEqual(status.await_count, 2)
            self.assertEqual(status.await_args_list[0].kwargs['deadline'],
                             status.await_args_list[1].kwargs['deadline'])
            self.assertEqual(github.call_count, 1)

    def test_export_reuses_github_rate_limit_across_issue_and_pr_checks(self):
        requests = []

        def respond(request):
            requests.append(request.url.path)
            return httpx.Response(429, headers={'Retry-After': '15'})

        def github_client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        with TestClient(create_app(self.settings)) as client:
            entry = self.save(client)
            client.put(f"{PATH}/{entry['id']}/submission", json={'submission_url': PULL_URL})
            with patch('contribmatch.api.contributions.GitHubClient', side_effect=github_client):
                result = client.post(f'{PATH}/export', json={
                    'entry_ids': [entry['id']], 'include_github_status': True,
                    'include_submission_status': True,
                })
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(len(requests), 1)
            self.assertEqual(result.text.count('due to rate limiting'), 2)

    def test_export_verifies_linked_pr_and_keeps_issue_evidence_distinct(self):
        requests = []

        def respond(request):
            requests.append(request.url.path)
            if request.url.path.endswith('/issues/42'):
                return httpx.Response(200, json={'number': 42, 'html_url': ISSUE_URL, 'state': 'open'})
            self.assertEqual(request.url.path, '/repos/another-org/another-repo/pulls/43')
            return httpx.Response(200, json={'number': 43, 'html_url': PULL_URL, 'state': 'closed', 'merged': True})

        def github_client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        with TestClient(create_app(self.settings)) as client:
            issue = self.save(client, status='submitted')
            client.put(f"{PATH}/{issue['id']}/submission", json={'submission_url': PULL_URL})
            unlinked = self.save(client, 'https://github.com/example/repo/issues/9')
            payload = {'entry_ids': [issue['id'], unlinked['id'], issue['id']],
                       'include_submission_status': True}
            with patch('contribmatch.api.contributions.GitHubClient', side_effect=github_client):
                result = client.post(f'{PATH}/export', json=payload)
                self.assertEqual(result.status_code, 200, result.text)
                self.assertIn(f'Linked PR (self-reported) | {PULL_URL}', result.text)
                self.assertIn('Linked PR status | GitHub reports merged (checked at ', result.text)
                self.assertIn('Linked PR status | No linked PR was supplied.', result.text)
                self.assertEqual(requests, ['/repos/another-org/another-repo/pulls/43'])
                requests.clear()
                payload.update(entry_ids=[issue['id']], include_github_status=True)
                result = client.post(f'{PATH}/export', json=payload)
                self.assertIn('  GitHub reports open (checked at ', result.text)
                self.assertIn('Linked PR status | GitHub reports merged', result.text)
                self.assertEqual(len(requests), 2)
            with patch('contribmatch.api.contributions.MAX_VERIFIED_EXPORT_ENTRIES', 1), patch(
                'contribmatch.api.contributions.GitHubClient'
            ) as github:
                self.assertEqual(client.post(f'{PATH}/export', json=payload).status_code, 422)
                github.assert_not_called()

    def test_export_preserves_shortlist_when_linked_pr_verification_fails(self):
        with TestClient(create_app(self.settings)) as client:
            issue = self.save(client)
            client.put(f"{PATH}/{issue['id']}/submission", json={'submission_url': PULL_URL})
            payload = {'entry_ids': [issue['id']], 'include_submission_status': True}
            for failure, message in (
                (GitHubRateLimitError(15), 'due to rate limiting'),
                (TimeoutError(), 'within the export time limit'),
                (GitHubError('Failed'), 'could not be verified'),
            ):
                with self.subTest(message=message), patch(
                    'contribmatch.api.contributions._read_github_status',
                    new=AsyncMock(side_effect=failure),
                ):
                    result = client.post(f'{PATH}/export', json=payload)
                    self.assertEqual(result.status_code, 200, result.text)
                    self.assertIn(ISSUE_URL, result.text)
                    self.assertIn(PULL_URL, result.text)
                    self.assertIn(message, result.text)
                    self.assertNotIn('GitHub reports merged', result.text)
            client.cookies.clear()
            with patch('contribmatch.api.contributions.GitHubClient') as github:
                self.assertEqual(client.post(f'{PATH}/export', json=payload).status_code, 404)
                github.assert_not_called()

    def test_linked_submission_persists_and_can_be_verified_without_changing_progress(self):
        def respond(request):
            self.assertEqual(request.url.path, '/repos/another-org/another-repo/pulls/43')
            return httpx.Response(200, json={'number': 43, 'html_url': PULL_URL, 'state': 'closed', 'merged': True})

        def github_client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        with TestClient(create_app(self.settings)) as client:
            entry = self.save(client, status='in_progress')
            endpoint = f"{PATH}/{entry['id']}/submission"
            linked = client.put(endpoint, json={'submission_url': PULL_URL + '?tab=files'}).json()
            self.assertEqual(linked['submission_url'], PULL_URL)
            self.assertEqual(linked['status'], 'in_progress')
            self.assertEqual(self.save(client, status='submitted')['submission_url'], PULL_URL)
            self.assertEqual(client.put(f"{PATH}/{entry['id']}/next-step",
                                       json={'next_step': 'Respond to review'}).json()['submission_url'], PULL_URL)
            payload = {'entry_ids': [entry['id']]}
            self.assertNotIn(PULL_URL, client.post(f'{PATH}/export', json=payload).text)
            payload['include_submission_links'] = True
            self.assertIn(f'Linked PR (self-reported) | {PULL_URL}', client.post(f'{PATH}/export', json=payload).text)
            with patch('contribmatch.api.contributions.GitHubClient', side_effect=github_client):
                checked = client.post(f'{PATH}/status', json={
                    'entry_ids': [entry['id']], 'target': 'submission',
                })
            self.assertEqual(checked.status_code, 200, checked.text)
            row, = checked.json()
            self.assertEqual(row['github']['state'], 'merged')
            self.assertEqual(row['github']['url'], PULL_URL)
            self.assertEqual(row['contribution']['url'], ISSUE_URL)
            self.assertEqual(row['contribution']['status'], 'submitted')
            cookie = dict(client.cookies)
        with TestClient(create_app(self.settings)) as resumed:
            resumed.cookies.update(cookie)
            self.assertEqual(resumed.get(PATH).json()[0]['submission_url'], PULL_URL)
            self.assertEqual(resumed.put(endpoint, json={'submission_url': None}).json()['submission_url'], None)
            with patch('contribmatch.api.contributions._read_github_status') as read:
                checked = resumed.post(f'{PATH}/status', json={
                    'entry_ids': [entry['id']], 'target': 'submission',
                })
                self.assertEqual(checked.json()[0]['error'], 'no_submission')
                read.assert_not_called()

    def test_submission_validation_and_ownership(self):
        with TestClient(create_app(self.settings)) as client:
            entry = self.save(client)
            endpoint = f"{PATH}/{entry['id']}/submission"
            for value in (ISSUE_URL, 'https://example.com/pull/1', '', 'x' * 2049):
                self.assertEqual(client.put(endpoint, json={'submission_url': value}).status_code, 422)
            client.cookies.clear()
            self.assertEqual(client.put(endpoint, json={'submission_url': PULL_URL}).status_code, 404)
            with patch('contribmatch.api.contributions.GitHubClient') as github:
                self.assertEqual(client.post(f'{PATH}/status', json={
                    'entry_ids': [entry['id']], 'target': 'submission',
                }).status_code, 404)
                github.assert_not_called()

    def test_version_seven_migration_preserves_contribution_notes(self):
        with TestClient(create_app(self.settings)) as client:
            entry = self.save(client)
            client.put(f"{PATH}/{entry['id']}/next-step", json={'next_step': 'Reproduce the bug'})
            cookie = dict(client.cookies)
        with closing(connect(self.path)) as db:
            db.executescript('ALTER TABLE contributions DROP COLUMN submission_url; PRAGMA user_version=7;')
        with TestClient(create_app(self.settings)) as client:
            client.cookies.update(cookie)
            row, = client.get(PATH).json()
            self.assertEqual(row['id'], entry['id'])
            self.assertEqual(row['next_step'], 'Reproduce the bug')
            self.assertIsNone(row['submission_url'])

    def test_batch_status_preserves_completed_checks_and_saved_progress(self):
        from contribmatch.api.contributions import GitHubStatus
        from datetime import datetime, timezone

        with TestClient(create_app(self.settings)) as client:
            entries = [self.save(client, f'https://github.com/example/repo/issues/{number}')
                       for number in range(1, 5)]
            verified = GitHubStatus(kind='issue', state='closed', url=entries[0]['url'],
                                    checked_at=datetime.now(timezone.utc))
            payload = {'entry_ids': [entry['id'] for entry in entries]}
            for failure, expected in ((GitHubRateLimitError(15), 'rate_limited'), (TimeoutError(), 'timeout')):
                with self.subTest(expected=expected), patch(
                    'contribmatch.api.contributions._read_github_status',
                    new=AsyncMock(side_effect=[verified, GitHubError('Unavailable'), failure]),
                ) as read:
                    response = client.post(f'{PATH}/status', json=payload)
                    self.assertEqual(response.status_code, 200, response.text)
                    rows = response.json()
                    self.assertEqual([row['contribution']['id'] for row in rows], payload['entry_ids'])
                    self.assertEqual(rows[0]['github']['state'], 'closed')
                    self.assertIsNone(rows[0]['error'])
                    self.assertEqual(rows[1]['error'], 'github_unavailable')
                    self.assertEqual([row['error'] for row in rows[2:]], [expected, expected])
                    self.assertEqual([row['retry_after_seconds'] for row in rows[2:]],
                                     [15, 15] if expected == 'rate_limited' else [None, None])
                    self.assertIsNone(rows[3]['github'])
                    self.assertEqual(read.await_count, 3)
            self.assertEqual(client.get(PATH).json()[::-1], entries)

    def test_batch_status_validates_ownership_and_bounds_before_github_requests(self):
        with TestClient(create_app(self.settings)) as client:
            entry = self.save(client)
            client.cookies.clear()
            with patch('contribmatch.api.contributions.GitHubClient') as github:
                response = client.post(f'{PATH}/status', json={'entry_ids': [entry['id']]})
                self.assertEqual(response.status_code, 404)
                for ids in ([], [entry['id']] * 6, ['invalid']):
                    self.assertEqual(client.post(f'{PATH}/status', json={'entry_ids': ids}).status_code, 422)
                github.assert_not_called()

    def test_version_six_saved_contributions_migrate_with_empty_next_steps(self):
        with TestClient(create_app(self.settings)) as client:
            entry = self.save(client, status='in_progress')
            cookie = dict(client.cookies)
        with closing(connect(self.path)) as db:
            db.executescript('ALTER TABLE contributions DROP COLUMN next_step; '
                             'ALTER TABLE contributions DROP COLUMN submission_url; PRAGMA user_version=6;')
        with TestClient(create_app(self.settings)) as client:
            client.cookies.update(cookie)
            migrated, = client.get(PATH).json()
            self.assertEqual(migrated, entry)
            self.assertEqual(migrated['next_step'], '')
            self.assertEqual(client.put(f"{PATH}/{entry['id']}/next-step",
                                       json={'next_step': 'Read the reproduction'}).status_code, 200)

    def test_next_step_persists_through_status_updates_and_exports_only_when_requested(self):
        with TestClient(create_app(self.settings)) as client:
            entry = self.save(client)
            endpoint = f"{PATH}/{entry['id']}/next-step"
            note = 'Read the existing test.\nReproduce the empty-input failure.'
            response = client.put(endpoint, json={'next_step': note})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['next_step'], note)
            self.assertEqual(self.save(client, status='in_progress')['next_step'], note)
            cookie = dict(client.cookies)
            with TestClient(create_app(self.settings)) as visitor:
                self.assertEqual(visitor.put(endpoint, json={'next_step': 'Overwrite'}).status_code, 404)
            payload = {'entry_ids': [entry['id']]}
            self.assertNotIn(note.splitlines()[0], client.post(f'{PATH}/export', json=payload).text)
            payload['include_next_steps'] = True
            exported = client.post(f'{PATH}/export', json=payload).text
            self.assertIn('Next step (self-reported)', exported)
            self.assertIn('    Reproduce the empty-input failure.', exported)
            self.assertEqual(client.put(endpoint, json={'next_step': 'x' * 1001}).status_code, 422)
        with TestClient(create_app(self.settings)) as resumed:
            resumed.cookies.update(cookie)
            self.assertEqual(resumed.get(PATH).json()[0]['next_step'], note)
            self.assertEqual(resumed.put(endpoint, json={'next_step': ''}).json()['next_step'], '')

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
