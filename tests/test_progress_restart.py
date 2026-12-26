"""Saved contribution ownership survives app recreation with a stable key."""
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient

from contribmatch.config import Settings
from contribmatch.main import create_app
from contribmatch.sessions import COOKIE


PATH = '/api/v1/contributions'
SECRET = 'restart-test-key-at-least-32-characters'


class ProgressRestartTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'progress.db'

    def client(self, secret=SECRET):
        return TestClient(create_app(Settings(
            database_path=self.path, session_secret=secret, agent_enabled=False, _env_file=None,
        )))

    def save_plan(self, client):
        response = client.post(PATH, json={
            'url': 'https://github.com/example/project/issues/1', 'status': 'in_progress',
        })
        self.assertEqual(response.status_code, 200)
        entry_id = response.json()['id']
        note = client.put(f'{PATH}/{entry_id}/next-step', json={'next_step': 'Read the test guide.'})
        self.assertEqual(note.status_code, 200)
        linked = client.put(f'{PATH}/{entry_id}/submission', json={
            'submission_url': 'https://github.com/example/project/pull/2',
        })
        self.assertEqual(linked.status_code, 200)
        return linked.json()

    def test_restart_restores_plan_only_for_its_owner_and_reset_survives_restart(self):
        with self.client() as first:
            entry = self.save_plan(first)
            cookie = first.cookies.get(COOKIE)

        with self.client() as stranger:
            self.assertEqual(stranger.get(PATH).json(), [])
            denied = stranger.put(f"{PATH}/{entry['id']}/next-step", json={'next_step': 'Overwrite'})
            self.assertEqual(denied.status_code, 404)

        with self.client() as resumed:
            resumed.cookies.set(COOKIE, cookie)
            self.assertEqual(resumed.get(PATH).json(), [entry])
            export = resumed.post(f'{PATH}/export', json={
                'entry_ids': [entry['id']], 'include_next_steps': True, 'include_submission_links': True,
            })
            self.assertEqual(export.status_code, 200)
            self.assertIn('In progress | ' + entry['url'], export.text)
            self.assertIn(entry['next_step'], export.text)
            self.assertIn(entry['submission_url'], export.text)
            self.assertEqual(resumed.post('/api/v1/session/reset').status_code, 204)

        with self.client() as after_reset:
            after_reset.cookies.set(COOKIE, cookie)
            self.assertEqual(after_reset.get(PATH).status_code, 401)
            after_reset.cookies.clear()
            self.assertEqual(after_reset.get(PATH).json(), [])

    def test_changed_key_rejects_cookie_without_destroying_saved_progress(self):
        with self.client() as first:
            entry = self.save_plan(first)
            cookie = first.cookies.get(COOKIE)

        with self.client('replacement-key-at-least-32-characters') as changed:
            changed.cookies.set(COOKIE, cookie)
            self.assertEqual(changed.get(PATH).status_code, 401)
            changed.cookies.clear()
            self.assertEqual(changed.get(PATH).json(), [])

        with self.client() as restored:
            restored.cookies.set(COOKIE, cookie)
            self.assertEqual(restored.get(PATH).json(), [entry])
