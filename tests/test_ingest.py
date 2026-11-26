import copy
import json
import sqlite3
import unittest

import httpx

from contribmatch.database import connect, initialize
from contribmatch.services.github_client import GitHubClient
from contribmatch.services.ingest import IngestionError, ingest_repository, store_repository


def repository():
    return {'id': 10, 'full_name': 'owner/repo', 'language': 'Python',
            'topics': ['testing'], 'updated_at': '2026-01-01T00:00:00Z'}


def issue():
    return {'id': 20, 'number': 1, 'title': 'python testing', 'body': None,
            'state': 'open', 'labels': [{'name': 'bug'}], 'assignees': [],
            'created_at': '2026-01-01T00:00:00Z', 'updated_at': '2026-01-02T00:00:00Z',
            'html_url': 'https://github.com/owner/repo/issues/1'}


class IngestionTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(':memory:')
        initialize(self.db)
        self.addCleanup(self.db.close)

    def test_idempotent_deduplicated_ingestion(self):
        item = issue()
        result = store_repository(self.db, repository(), [item, copy.deepcopy(item),
                                                       {'id': 30, 'pull_request': {}}])
        self.assertEqual(result['inserted'], 1)
        self.assertEqual(result['unique'], 1)
        row = self.db.execute('SELECT * FROM issues').fetchone()
        self.assertIsNone(row['body'])
        self.assertEqual(json.loads(row['labels']), ['bug'])
        local_id = row['id']
        result = store_repository(self.db, repository(), [item])
        self.assertEqual(result['unchanged'], 1)
        self.assertEqual(self.db.execute('SELECT id FROM issues').fetchone()[0], local_id)

    def test_close_invalidates_search_and_vectors_and_keeps_id(self):
        item = issue()
        store_repository(self.db, repository(), [item])
        self.db.execute('INSERT INTO issue_vectors(rowid,embedding) VALUES(1,?)',
                        (json.dumps([1.0]+[0.0]*383),))
        self.db.commit()
        item.update(state='closed', updated_at='2026-01-03T00:00:00Z', closed_at='2026-01-03T00:00:00Z')
        self.assertEqual(store_repository(self.db, repository(), [item])['updated'], 1)
        self.assertEqual(self.db.execute('SELECT id FROM issues').fetchone()[0], 1)
        self.assertEqual(self.db.execute('SELECT count(*) FROM issue_vectors').fetchone()[0], 0)
        self.assertFalse(self.db.execute("SELECT rowid FROM issues_fts WHERE issues_fts MATCH 'python'").fetchall())

    def test_stale_snapshot_cannot_reopen_closed_issue(self):
        old = issue()
        new = dict(old, state='closed', updated_at='2026-01-03T00:00:00Z')
        store_repository(self.db, repository(), [new, old])
        result = store_repository(self.db, repository(), [old])
        self.assertEqual(result['stale_skipped'], 1)
        self.assertEqual(self.db.execute('SELECT state FROM issues').fetchone()[0], 'closed')

    def test_validation_rejects_entire_batch(self):
        bad = dict(issue(), id=21, state='unknown')
        with self.assertRaises(IngestionError):
            store_repository(self.db, repository(), [issue(), bad])
        self.assertEqual(self.db.execute('SELECT count(*) FROM repositories').fetchone()[0], 0)

    def test_conflicting_issue_number_rolls_back_entire_repository(self):
        second = dict(issue(), id=21)
        with self.assertRaises(sqlite3.IntegrityError):
            store_repository(self.db, repository(), [issue(), second])
        self.assertEqual(self.db.execute('SELECT count(*) FROM repositories').fetchone()[0], 0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM issues').fetchone()[0], 0)
        self.assertFalse(self.db.execute("SELECT rowid FROM issues_fts WHERE issues_fts MATCH 'python'").fetchall())


class IngestionIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_http_to_database_incremental_pipeline(self):
        db = connect(':memory:')
        initialize(db)
        self.addCleanup(db.close)

        def handler(request):
            self.assertFalse(db.in_transaction)
            if request.url.path == '/repos/owner/repo':
                return httpx.Response(200, json=repository())
            self.assertEqual(request.url.params['state'], 'all')
            return httpx.Response(200, json=[dict(issue(), state='closed')])

        async with GitHubClient(token='', transport=httpx.MockTransport(handler)) as client:
            result = await ingest_repository(client, db, 'owner/repo', since='2026-01-01T00:00:00Z')
        self.assertEqual(result['inserted'], 1)
        self.assertEqual(db.execute('SELECT state FROM issues').fetchone()[0], 'closed')


if __name__ == '__main__':
    unittest.main()
