from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from contribmatch.config import Settings
from contribmatch.main import create_app
from contribmatch.services.github_client import GitHubClient
from scripts.rehearse_workshop import rehearse


class WorkshopRehearsalTests(unittest.TestCase):
    def test_full_rehearsal_uses_real_progress_routes_and_clears_its_session(self):
        issue_url = 'https://github.com/example/repo/issues/1'
        pull_url = 'https://github.com/example/repo/pull/2'
        discovery = {'incomplete': False, 'results': [
            {'repo': 'example/repo', 'number': 1, 'github_id': 10, 'title': 'Fix example', 'html_url': issue_url},
        ]}
        live = {'state': 'open', 'activity': {'timeline_coverage': 'complete'}, 'brief': {
            'availability': 'no_conflict_observed',
            'first_step': {'instruction': 'Read the example.', 'sources': [issue_url]},
        }}
        requests = []

        def respond(request):
            requests.append(request.url.path)
            if request.url.path.endswith('/issues/1'):
                return httpx.Response(200, json={'number': 1, 'html_url': issue_url, 'state': 'open'})
            self.assertTrue(request.url.path.endswith('/pulls/2'))
            return httpx.Response(200, json={'number': 2, 'html_url': pull_url, 'state': 'closed', 'merged': True})

        def github_client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        with tempfile.TemporaryDirectory() as directory, TestClient(create_app(
            Settings(database_path=Path(directory) / 'test.db', _env_file=None)
        )) as client, patch('contribmatch.api.search.public_candidates', return_value=discovery), patch(
            'contribmatch.api.search.check_issue', return_value=live
        ), patch('contribmatch.api.contributions.GitHubClient', side_effect=github_client):
            for submission in (None, pull_url):
                with self.subTest(submission=submission), redirect_stdout(StringIO()) as output:
                    rehearse(client, 'documentation', 'Python', submission_url=submission)
                self.assertIn('Rehearsal passed.', output.getvalue())
                self.assertIn('Read the example.', output.getvalue())
                self.assertEqual(client.get('/api/v1/contributions').json(), [])
            self.assertEqual(requests.count('/repos/example/repo/pulls/2'), 2)
            with patch('contribmatch.api.contributions._read_github_status', side_effect=TimeoutError), redirect_stdout(StringIO()):
                with self.assertRaisesRegex(RuntimeError, 'batch status check'):
                    rehearse(client, 'documentation', 'Python', submission_url=pull_url)
            self.assertEqual(client.get('/api/v1/contributions').json(), [])

    def test_empty_discovery_cleans_up_session_on_early_failure(self):
        with tempfile.TemporaryDirectory() as directory, TestClient(create_app(
            Settings(database_path=Path(directory) / 'test.db', _env_file=None)
        )) as client, patch('contribmatch.api.search.public_candidates',
                           return_value={'results': [], 'incomplete': False}):
            saved = client.post('/api/v1/contributions', json={
                'url': 'https://github.com/example/repo/issues/1', 'status': 'saved',
            })
            self.assertEqual(saved.status_code, 200)
            with self.assertRaisesRegex(RuntimeError, 'no issues'):
                rehearse(client, 'documentation', 'Python')
            self.assertEqual(client.get('/api/v1/contributions').json(), [])
