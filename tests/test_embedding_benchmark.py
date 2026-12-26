import json
import math
from pathlib import Path
import tempfile
import unittest

from contribmatch.database import connect, initialize
from contribmatch.services.ingest import store_repository
from scripts.benchmark_embeddings import compare_vectors, digest, prepare_inputs, verify_model
from test_ingest import issue, repository


class RuntimeBenchmarkTests(unittest.TestCase):
    def test_parity_oracle_and_invalid_vectors(self):
        x=[1.0]+[0.0]*383
        y=[0.0,1.0]+[0.0]*382
        self.assertTrue(compare_vectors([x],[x])['parity_pass'])
        self.assertEqual(compare_vectors([x],[y])['minimum_cosine'],0)
        self.assertFalse(compare_vectors([x],[y])['parity_pass'])
        angled=[.999,math.sqrt(1-.999**2)]+[0.0]*382
        self.assertAlmostEqual(compare_vectors([x],[angled])['minimum_cosine'],.999)
        for left,right in (([],[]),([x],[]),([x],[[0]*384]),([x],[[float('nan')]+[0]*383]),([x],[[1,0]])):
            with self.assertRaises(ValueError):
                compare_vectors(left,right)

    def test_frozen_inputs_are_reproducible_readonly_and_exclude_closed_issues(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            source=root/'source.db'
            db=connect(source)
            initialize(db)
            store_repository(db,repository(),[dict(issue(),id=20+n,number=n+1,
                html_url=f'https://github.com/owner/repo/issues/{n+1}',
                title=f'task {n}',state='closed' if n==4 else 'open') for n in range(5)])
            db.close()
            before=digest(source)
            first=root/'first.json'
            second=root/'second.json'
            prepare_inputs(source,first,count=3,seed=7)
            prepare_inputs(source,second,count=3,seed=7)
            a=json.loads(first.read_text(encoding='utf-8'))
            self.assertEqual(a,json.loads(second.read_text(encoding='utf-8')))
            self.assertEqual(len(set(a['issue_ids'])),3)
            self.assertEqual(len(a['texts']),12)
            self.assertTrue(all('task 4' not in text for text in a['texts']))
            self.assertEqual(digest(source),before)
            original=first.read_bytes()
            with self.assertRaises(ValueError):
                prepare_inputs(source,first)
            self.assertEqual(first.read_bytes(),original)
            with self.assertRaises(ValueError):
                prepare_inputs(root/'missing.db',root/'new.json')
            self.assertFalse((root/'missing.db').exists())

    def test_artifact_manifest_detects_model_changes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            weights=root/'weights.bin'
            weights.write_bytes(b'fixture-weights')
            (root/'benchmark-manifest.json').write_text(json.dumps({
                'model':'sentence-transformers/all-MiniLM-L6-v2','dimensions':384,
                'files':{'weights.bin':digest(weights)}}),encoding='utf-8')
            self.assertEqual(verify_model(root)['dimensions'],384)
            weights.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'artifact changed'):
                verify_model(root)
