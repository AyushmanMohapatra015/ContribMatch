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
        self.now = datetime(2026,1,4,tzinfo=timezone.utc)

    async def test_existing_snapshot_reconciles_closure_and_resumes_with_overlap(self):
        store_repository(self.db, repository(), [issue()])
        index_issues(self.db, Encoder())
        self.client.get_issues.return_value = [dict(issue(),state='closed',updated_at='2026-01-03T00:00:00Z')]
        await sync_repository(self.client,self.db,'owner/repo',now=self.now)
        self.assertEqual(self.client.get_issues.call_args.kwargs['since'],'2026-01-01T23:55:00.000000Z')
        self.assertEqual(self.db.execute('SELECT state FROM issues').fetchone()[0],'closed')
        self.assertEqual(self.db.execute('SELECT count(*) FROM issue_vectors').fetchone()[0],0)
        await sync_repository(self.client,self.db,'owner/repo',now=self.now)
        self.assertEqual(self.client.get_issues.call_args.kwargs['since'],'2026-01-03T23:55:00.000000Z')
        self.assertEqual(corpus_status(self.db)[0]['open_issues'],0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM issues').fetchone()[0],1)

    async def test_truncated_delta_does_not_write_or_advance(self):
        store_repository(self.db,repository(),[issue()])
        self.client.get_issues.return_value = [dict(issue(),state='closed'),dict(issue(),id=21,number=2)]
        with self.assertRaisesRegex(IngestionError,'Watermark unchanged'):
            await sync_repository(self.client,self.db,'owner/repo',limit=1,now=self.now)
        self.assertEqual(self.db.execute('SELECT count(*) FROM ingestion_sync_state').fetchone()[0],0)
        self.assertEqual(self.db.execute('SELECT state FROM issues').fetchone()[0],'open')

    async def test_capped_bootstrap_is_explicit_and_failure_preserves_checkpoint(self):
        self.client.get_issues.return_value = [issue(),dict(issue(),id=21,number=2)]
        result=await sync_repository(self.client,self.db,'owner/repo',limit=1,now=self.now)
        self.assertTrue(result['bootstrap_capped'])
        self.assertIsNone(result['sync_since'])
        old=corpus_status(self.db)[0]['sync_watermark']
        self.client.get_issues.side_effect=RuntimeError('network unavailable')
        with self.assertRaises(RuntimeError):
            await sync_repository(self.client,self.db,'owner/repo',now=self.now)
        self.assertEqual(corpus_status(self.db)[0]['sync_watermark'],old)
