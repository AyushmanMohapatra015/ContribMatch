import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock

from contribmatch.database import connect, initialize
from contribmatch.services.embeddings import index_issues
from contribmatch.services.ingest import IngestionError, store_repository
from contribmatch.services.sync import sync_repository, corpus_status
from test_ingest import repository, issue
from test_search import Encoder


class SyncTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = connect(':memory:')
        initialize(self.db)
        self.addCleanup(self.db.close)
        self.client = AsyncMock()
        self.client.get_repository.return_value = repository()
        self.now = datetime(2026, 1, 4, tzinfo=timezone.utc)

    async def test_existing_snapshot_reconciles_closure_and_resumes_with_overlap(self):
        store_repository(self.db, repository(), [issue()])
        index_issues(self.db, Encoder())
        self.client.get_issues.return_value = [dict(issue(), state='closed', updated_at='2026-01-03T00:00:00Z')]
        await sync_repository(self.client, self.db, 'owner/repo', now=self.now)
        self.assertEqual(self.client.get_issues.call_args.kwargs['since'], '2026-01-01T23:55:00.000000Z')
        self.assertEqual(self.db.execute('SELECT state FROM issues').fetchone()[0], 'closed')
        self.assertEqual(self.db.execute('SELECT count(*) FROM issue_vectors').fetchone()[0], 0)
        await sync_repository(self.client, self.db, 'owner/repo', now=self.now)
        self.assertEqual(self.client.get_issues.call_args.kwargs['since'], '2026-01-03T23:55:00.000000Z')
        self.assertEqual(corpus_status(self.db)[0]['open_issues'], 0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM issues').fetchone()[0], 1)

    async def test_truncated_delta_does_not_write_or_advance(self):
        store_repository(self.db, repository(), [issue()])
        second = dict(issue(), id=21, number=2, html_url='https://github.com/owner/repo/issues/2')
        self.client.get_issues.return_value = [dict(issue(), state='closed'), second]
        with self.assertRaisesRegex(IngestionError, 'Watermark unchanged'):
            await sync_repository(self.client, self.db, 'owner/repo', limit=1, now=self.now)
        self.assertEqual(self.db.execute('SELECT count(*) FROM ingestion_sync_state').fetchone()[0], 0)
        self.assertEqual(self.db.execute('SELECT state FROM issues').fetchone()[0], 'open')

    async def test_capped_bootstrap_is_explicit_and_failure_preserves_checkpoint(self):
        second = dict(issue(), id=21, number=2, html_url='https://github.com/owner/repo/issues/2')
        self.client.get_issues.return_value = [issue(), second]
        result = await sync_repository(self.client, self.db, 'owner/repo', limit=1, now=self.now)
        self.assertTrue(result['bootstrap_capped'])
        self.assertIsNone(result['sync_since'])
        old = corpus_status(self.db)[0]['sync_watermark']
        self.client.get_issues.side_effect = RuntimeError('network unavailable')
        with self.assertRaises(RuntimeError):
            await sync_repository(self.client, self.db, 'owner/repo', now=self.now)
        self.assertEqual(corpus_status(self.db)[0]['sync_watermark'], old)

    async def test_sync_rejects_metadata_mismatch_and_invalid_repo_before_issue_reads(self):
        with self.assertRaises(ValueError):
            await sync_repository(self.client, self.db, '../bad', now=self.now)
        self.client.get_repository.assert_not_called()

        self.client.get_repository.return_value = dict(repository(), full_name='other/renamed')
        with self.assertRaises(IngestionError):
            await sync_repository(self.client, self.db, 'owner/repo', now=self.now)
        self.client.get_issues.assert_not_called()
        self.assertEqual(self.db.execute('SELECT count(*) FROM repositories').fetchone()[0], 0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM ingestion_sync_state').fetchone()[0], 0)

    async def test_sync_case_variation_succeeds_and_invalid_batch_preserves_vectors_fts_and_checkpoint(self):
        self.client.get_repository.return_value = dict(repository(), full_name='Owner/Repo')
        self.client.get_issues.return_value = [dict(issue(), html_url='https://github.com/owner/repo/issues/1')]
        first_run = await sync_repository(self.client, self.db, 'owner/repo', now=self.now)
        self.assertEqual(first_run['inserted'], 1)
        index_issues(self.db, Encoder())
        self.assertEqual(self.db.execute('SELECT count(*) FROM issue_vectors').fetchone()[0], 1)
        saved_watermark = corpus_status(self.db)[0]['sync_watermark']

        # Early valid close followed by a foreign-repo issue URL must roll back and keep watermark.
        later = datetime(2026, 1, 5, tzinfo=timezone.utc)
        close_first = dict(issue(), state='closed', updated_at='2026-01-04T12:00:00Z',
                           closed_at='2026-01-04T12:00:00Z')
        foreign = dict(issue(), id=21, number=2, html_url='https://github.com/other/repo/issues/2')
        self.client.get_issues.return_value = [close_first, foreign]
        with self.assertRaises(IngestionError):
            await sync_repository(self.client, self.db, 'owner/repo', now=later)

        self.assertEqual(self.db.execute('SELECT state FROM issues WHERE github_id=20').fetchone()[0], 'open')
        self.assertEqual(self.db.execute('SELECT count(*) FROM issue_vectors').fetchone()[0], 1)
        self.assertTrue(self.db.execute("SELECT rowid FROM issues_fts WHERE issues_fts MATCH 'python'").fetchall())
        self.assertEqual(corpus_status(self.db)[0]['sync_watermark'], saved_watermark)
