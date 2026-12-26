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

    def test_duplicate_snapshots_keep_newest_and_last_wins_ties(self):
        older = dict(issue(), title='older title', updated_at='2026-01-02T00:00:00Z')
        newer_a = dict(issue(), title='first newer', updated_at='2026-01-03T00:00:00Z')
        newer_b = dict(issue(), title='last newer', updated_at='2026-01-03T00:00:00Z',
                       html_url='https://github.com/OWNER/REPO/issues/1')
        result = store_repository(self.db, repository(), [newer_a, older, newer_b])
        self.assertEqual(result['fetched_non_pr'], 3)
        self.assertEqual(result['unique'], 1)
        self.assertEqual(result['inserted'], 1)
        row = self.db.execute('SELECT title, html_url FROM issues').fetchone()
        self.assertEqual(row['title'], 'last newer')
        self.assertEqual(row['html_url'], 'https://github.com/owner/repo/issues/1')

    def test_close_invalidates_search_and_vectors_and_keeps_id(self):
        item = issue()
        store_repository(self.db, repository(), [item])
        self.db.execute('INSERT INTO issue_vectors(rowid,embedding) VALUES(1,?)',
                        (json.dumps([1.0] + [0.0] * 383),))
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
        bad = dict(issue(), id=21, number=2, html_url='https://github.com/owner/repo/issues/2', state='unknown')
        with self.assertRaises(IngestionError):
            store_repository(self.db, repository(), [issue(), bad])
        self.assertEqual(self.db.execute('SELECT count(*) FROM repositories').fetchone()[0], 0)

    def test_rejects_foreign_hostile_urls_bool_ids_invalid_names_and_malformed_containers(self):
        valid = issue()
        bad_issues = [
            dict(valid, id=21, number=2, html_url='https://github.com/other/repo/issues/2'),
            dict(valid, id=21, number=2, html_url='https://github.com/owner/repo/issues/1'),
            dict(valid, id=21, number=2, html_url='https://github.com/owner/repo/pull/2'),
            dict(valid, id=21, number=2, html_url='https://github.com/owner/repo/issues/2?tab=1'),
            dict(valid, id=21, number=2, html_url='https://github.com/owner/repo/issues/2#issuecomment-1'),
            dict(valid, id=21, number=2, html_url='https://github.com:443/owner/repo/issues/2'),
            dict(valid, id=21, number=2, html_url='https://user@github.com/owner/repo/issues/2'),
            dict(valid, id=21, number=2, html_url='https://github.com/owner/repo%2fx/issues/2'),
            dict(valid, id=21, number=2, html_url='https://github.com/../repo/issues/2'),
            dict(valid, id=21, number=2, html_url='https://github.com.evil.test/owner/repo/issues/2'),
            dict(valid, id=21, number=2, html_url='http://github.com/owner/repo/issues/2'),
            dict(valid, id=21, number=2, html_url='https://github.com/owner/repo/issues/02'),
            dict(valid, id=21, number=2, html_url='https://github.com/owner/repo/issues/2\n'),
            dict(valid, id=True, number=2, html_url='https://github.com/owner/repo/issues/2'),
            dict(valid, id=21, number=True, html_url='https://github.com/owner/repo/issues/1'),
            # Stale foreign URL for same github_id must not hide behind a newer valid row.
            dict(valid, updated_at='2026-01-01T00:00:00Z', html_url='https://github.com/other/repo/issues/1',
                 body='SECRET_BODY_DO_NOT_LEAK'),
            'pull_request',
            ['pull_request'],
            None,
        ]
        for bad in bad_issues:
            with self.subTest(bad=bad):
                with self.assertRaises(IngestionError) as ctx:
                    store_repository(self.db, repository(), [valid, bad])
                self.assertNotIn('SECRET_BODY_DO_NOT_LEAK', str(ctx.exception))
                self.assertEqual(self.db.execute('SELECT count(*) FROM repositories').fetchone()[0], 0)
                self.assertEqual(self.db.execute('SELECT count(*) FROM issues').fetchone()[0], 0)

        for bad_repo in (
            None,
            ['owner/repo'],
            dict(repository(), full_name='../repo'),
            dict(repository(), full_name='owner/..'),
            dict(repository(), full_name='owner/repo/extra'),
            dict(repository(), full_name='owner/repo%2fx'),
            dict(repository(), full_name='owner/repo\n'),
        ):
            with self.subTest(bad_repo=bad_repo):
                with self.assertRaises(IngestionError):
                    store_repository(self.db, bad_repo, [valid])
                self.assertEqual(self.db.execute('SELECT count(*) FROM repositories').fetchone()[0], 0)

        for bad_container in ({'pull_request': 1}, 'pull_request', None, 123):
            with self.subTest(bad_container=bad_container):
                with self.assertRaises(IngestionError):
                    store_repository(self.db, repository(), bad_container)
                self.assertEqual(self.db.execute('SELECT count(*) FROM repositories').fetchone()[0], 0)

    def test_conflicting_issue_identities_and_rebinding_rejected_without_partial_writes(self):
        # Same number, different github_id within batch.
        same_number_conflict = dict(issue(), id=21)
        with self.assertRaises(IngestionError):
            store_repository(self.db, repository(), [issue(), same_number_conflict])
        self.assertEqual(self.db.execute('SELECT count(*) FROM repositories').fetchone()[0], 0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM issues').fetchone()[0], 0)
        self.assertFalse(self.db.execute("SELECT rowid FROM issues_fts WHERE issues_fts MATCH 'python'").fetchall())

        # Same github_id, different number within batch.
        same_id_conflict = dict(issue(), number=2, html_url='https://github.com/owner/repo/issues/2',
                                updated_at='2026-01-03T00:00:00Z')
        with self.assertRaises(IngestionError):
            store_repository(self.db, repository(), [issue(), same_id_conflict])
        self.assertEqual(self.db.execute('SELECT count(*) FROM repositories').fetchone()[0], 0)

        # Seed stored repo & issue, then reject ID->number and number->ID rebinding without altering metadata.
        store_repository(self.db, repository(), [issue()])
        updated_repo = dict(repository(), description='should not persist', updated_at='2026-01-05T00:00:00Z')
        with self.assertRaises(IngestionError):
            store_repository(self.db, updated_repo, [same_id_conflict])
        # Even a stale snapshot attempting to rebind stored github_id to a new number must fail.
        stale_rebind = dict(issue(), number=2, html_url='https://github.com/owner/repo/issues/2',
                            updated_at='2026-01-01T00:00:00Z')
        with self.assertRaises(IngestionError):
            store_repository(self.db, updated_repo, [stale_rebind])
        with self.assertRaises(IngestionError):
            store_repository(self.db, updated_repo, [same_number_conflict])
        # Cross-repo transfer and repo rename / github_id hijack must fail cleanly.
        other_repo = dict(repository(), id=11, full_name='other/repo')
        with self.assertRaises(IngestionError):
            store_repository(self.db, other_repo, [dict(issue(), html_url='https://github.com/other/repo/issues/1')])
        with self.assertRaises(IngestionError):
            store_repository(self.db, dict(repository(), id=99, full_name='Owner/Repo'), [])
        with self.assertRaises(IngestionError):
            store_repository(self.db, dict(repository(), full_name='owner/renamed'), [])
        self.assertIsNone(self.db.execute('SELECT description FROM repositories WHERE github_id=10').fetchone()[0])
        self.assertEqual(self.db.execute('SELECT count(*) FROM repositories').fetchone()[0], 1)

    def test_early_valid_close_rolls_back_on_later_conflict_and_write_failure(self):
        first = issue()
        second = dict(issue(), id=21, number=2, title='second open',
                      html_url='https://github.com/owner/repo/issues/2')
        store_repository(self.db, repository(), [first, second])
        vec = json.dumps([1.0] + [0.0] * 383)
        self.db.execute('INSERT INTO issue_vectors(rowid,embedding) VALUES(1,?)', (vec,))
        self.db.commit()

        close_first = dict(first, state='closed', updated_at='2026-01-03T00:00:00Z',
                           closed_at='2026-01-03T00:00:00Z')
        # Later stored-number conflict after an early valid close rolls back everything.
        conflict_second = dict(second, id=99, updated_at='2026-01-03T00:00:00Z')
        updated_repo = dict(repository(), description='rolled back', updated_at='2026-01-04T00:00:00Z')
        with self.assertRaises(IngestionError):
            store_repository(self.db, updated_repo, [close_first, conflict_second])
        self.assertEqual(self.db.execute('SELECT state FROM issues WHERE github_id=20').fetchone()[0], 'open')
        self.assertEqual(self.db.execute('SELECT count(*) FROM issue_vectors WHERE rowid=1').fetchone()[0], 1)
        self.assertTrue(self.db.execute("SELECT rowid FROM issues_fts WHERE issues_fts MATCH 'python'").fetchall())
        self.assertIsNone(self.db.execute('SELECT description FROM repositories WHERE github_id=10').fetchone()[0])

        # Simulated mid-batch write-time DB failure rolls back early valid close, FTS, and vectors.
        self.db.execute('''CREATE TEMP TRIGGER fail_second_issue BEFORE UPDATE ON issues
            WHEN NEW.github_id = 21 BEGIN SELECT RAISE(ABORT, 'simulated write failure'); END''')
        self.db.commit()
        update_second = dict(second, title='updated second', updated_at='2026-01-03T00:00:00Z')
        with self.assertRaises(sqlite3.IntegrityError):
            store_repository(self.db, updated_repo, [close_first, update_second])
        self.assertEqual(self.db.execute('SELECT state FROM issues WHERE github_id=20').fetchone()[0], 'open')
        self.assertEqual(self.db.execute('SELECT count(*) FROM issue_vectors WHERE rowid=1').fetchone()[0], 1)
        self.assertTrue(self.db.execute("SELECT rowid FROM issues_fts WHERE issues_fts MATCH 'python'").fetchall())
        self.assertIsNone(self.db.execute('SELECT description FROM repositories WHERE github_id=10').fetchone()[0])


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

    async def test_ingest_rejects_metadata_mismatch_before_fetching_issues_and_accepts_case_variation(self):
        db = connect(':memory:')
        initialize(db)
        self.addCleanup(db.close)
        paths = []
        returned_repo = dict(repository(), full_name='other/renamed')

        def handler(request):
            paths.append(request.url.path)
            if request.url.path == '/repos/Owner/Repo':
                return httpx.Response(200, json=returned_repo)
            if request.url.path == '/repos/Owner/Repo/issues':
                return httpx.Response(200, json=[dict(issue(), html_url='https://github.com/OWNER/REPO/issues/1')])
            return httpx.Response(404)

        async with GitHubClient(token='', transport=httpx.MockTransport(handler)) as client:
            with self.assertRaises(ValueError):
                await ingest_repository(client, db, '../evil')
            self.assertEqual(paths, [])

            with self.assertRaises(IngestionError):
                await ingest_repository(client, db, 'Owner/Repo')
            self.assertEqual(paths, ['/repos/Owner/Repo'])
            self.assertEqual(db.execute('SELECT count(*) FROM repositories').fetchone()[0], 0)

            paths.clear()
            returned_repo = dict(repository(), full_name='Owner/Repo')
            result = await ingest_repository(client, db, 'Owner/Repo')
            self.assertEqual(result['repo'], 'Owner/Repo')
            self.assertEqual(result['inserted'], 1)
            self.assertEqual(
                db.execute('SELECT html_url FROM issues').fetchone()[0],
                'https://github.com/Owner/Repo/issues/1',
            )


if __name__ == '__main__':
    unittest.main()
