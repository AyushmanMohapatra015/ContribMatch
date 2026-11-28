import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from contribmatch.database import connect, initialize
from scripts.backup_database import backup
from scripts.memory_workload import workload, percentile


class DockerHelperTests(unittest.TestCase):
    def test_backup_rejects_overwrite_and_checks_integrity(self):
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'source.db'
            target=Path(folder)/'copy.db'
            db=connect(source)
            initialize(db)
            try:
                backup(source,target)
                with self.assertRaises(ValueError):
                    backup(source,target)
                with self.assertRaises(ValueError):
                    backup(source,source)
                copied=connect(target)
                try:
                    self.assertEqual(copied.execute('PRAGMA integrity_check').fetchone()[0],'ok')
                finally:
                    copied.close()
            finally:
                db.close()

    def test_workload_uses_only_local_model_paths(self):
        requests=[]

        def handler(request):
            requests.append(request)
            if request.url.path.endswith('/health'):
                return httpx.Response(200,json={'indexed_issues_count':5,'embedding_model_loaded':True})
            if request.url.path.endswith('/profiles'):
                return httpx.Response(200,json={'id':1})
            return httpx.Response(200,json={'results':[{'issue_id':1}]})

        client=httpx.Client(base_url='http://127.0.0.1:8002',transport=httpx.MockTransport(handler))
        with patch('scripts.memory_workload.httpx.Client',return_value=client):
            report=workload('http://127.0.0.1:8002')
        self.assertEqual(report['search_requests'],25)
        self.assertEqual(report['profiles_created'],5)
        self.assertEqual(len(requests),33)
        self.assertFalse(any('/agent/' in str(r.url) for r in requests))
        self.assertEqual(percentile([1,2,3,4],.95),4)

    def test_workload_rejects_empty_index(self):
        client=httpx.Client(base_url='http://127.0.0.1:8002',transport=httpx.MockTransport(
                lambda r:httpx.Response(200,json={'indexed_issues_count':0})))
        with patch('scripts.memory_workload.httpx.Client',return_value=client):
            with self.assertRaisesRegex(RuntimeError,'Index is empty'):
                workload('http://127.0.0.1:8002')
