import contextlib
import io
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from contribmatch.database import connect, initialize
from contribmatch.eval.label import label
from contribmatch.eval.prepare import PROFILES, prepare
from contribmatch.eval.run import evaluate
from contribmatch.services.embeddings import index_issues
from contribmatch.services.ingest import store_repository
from test_ingest import repository, issue
from test_search import Encoder


class CompactEvaluationTests(unittest.TestCase):
    def test_fresh_reproducible_dev_pools_preserve_source_and_prior_labels(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root/'source.db'
            db = connect(source)
            initialize(db)
            store_repository(db, repository(), [dict(issue(), id=100+n, number=n+1,
                html_url=f'https://github.com/owner/repo/issues/{n+1}',
                title=f'Python testing task {n}') for n in range(40)])
            index_issues(db, Encoder())
            # Exclude the first five URLs for every profile, regardless of old label value.
            prior = {'profiles': [{'skills': skills, 'candidates': [
                {'url':f'https://github.com/owner/repo/issues/{n}', 'label':2}
                for n in range(1,6)]} for _, skills, _ in PROFILES]}
            previous = root/'previous.json'
            previous.write_text(json.dumps(prior), encoding='utf-8')
            old_bytes = previous.read_bytes()
            options = dict(pool_size=12, dev_only=True, seed=20261128,
                           exclude_paths=[previous], now=datetime(2026,1,5,tzinfo=timezone.utc))
            for name in ('a','b'):
                prepare(source, root/name, Encoder(), **options)
            a = json.loads((root/'a/judgments.json').read_text(encoding='utf-8'))
            b = json.loads((root/'b/judgments.json').read_text(encoding='utf-8'))
            self.assertEqual(a, b)
            self.assertEqual(len(a['profiles']), 3)
            self.assertEqual(previous.read_bytes(), old_bytes)
            self.assertEqual(db.execute('SELECT count(*) FROM developer_profiles').fetchone()[0], 0)
            db.close()
            for profile in a['profiles']:
                self.assertEqual(profile['split'], 'dev')
                self.assertEqual(len(profile['candidates']), 12)
                ids = {item['id'] for item in profile['candidates']}
                self.assertEqual(len(ids), 12)
                for item in profile['candidates']:
                    self.assertNotIn(item['url'], {f'https://github.com/owner/repo/issues/{n}' for n in range(1,6)})
                    self.assertIsNone(item['label'])
                    self.assertIn(item['selected_by']['method'], item['source_ranks'])
                for order in [*profile['rankings'].values(), *profile['random_orders']]:
                    self.assertEqual(len(order), 12)
                    self.assertEqual(set(order), ids)
            with self.assertRaisesRegex(ValueError, 'Missing human'):
                evaluate(a, 'dev')
            with self.assertRaises(ValueError):
                prepare(source, root/'a', Encoder(), **options)

    def fixture(self, root):
        path = root/'judgments.json'
        path.write_text(json.dumps({'profiles':[{'name':'p', 'skills':'Python testing',
            'split':'dev', 'candidates':[{'id':n, 'title':f'Task {n}',
            'url':f'https://github.com/owner/repo/issues/{n}',
            'body':'SUBMISSION CHECKLIST\n### Description\nUseful bug details ' + 'z'*1000 + ' FULL-END',
            'source_ranks':{'secret-method':99}, 'label':None} for n in (1,2,3)]}]}), encoding='utf-8')
        return path

    def test_full_preview_skip_undo_resume_and_provenance(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = self.fixture(Path(temporary))
            output = io.StringIO()
            # First rating is saved, then undone and corrected. Second item is skipped.
            with patch('builtins.input', side_effect=['f','bad','2','u','3','s','q']), contextlib.redirect_stdout(output):
                label(path, 'dev', preview_chars=100, rater_id='reviewer-a')
            data = json.loads(path.read_text(encoding='utf-8'))
            items = data['profiles'][0]['candidates']
            self.assertEqual([item['label'] for item in items], [3,None,None])
            self.assertEqual(items[0]['judgment']['rater_id'], 'reviewer-a')
            self.assertIn('FULL-END', output.getvalue())
            self.assertNotIn('secret-method', output.getvalue())
            self.assertIn('No rating changed', output.getvalue())
            with patch('builtins.input', side_effect=['1','0']), contextlib.redirect_stdout(io.StringIO()):
                label(path, 'dev')
            items = json.loads(path.read_text(encoding='utf-8'))['profiles'][0]['candidates']
            self.assertEqual([item['label'] for item in items], [3,1,0])

    def test_interruption_preserves_each_accepted_rating(self):
        for interruption in (EOFError, KeyboardInterrupt):
            with self.subTest(interruption=interruption), tempfile.TemporaryDirectory() as temporary:
                path = self.fixture(Path(temporary))
                with patch('builtins.input', side_effect=['2',interruption]), contextlib.redirect_stdout(io.StringIO()):
                    label(path, 'dev')
                items = json.loads(path.read_text(encoding='utf-8'))['profiles'][0]['candidates']
                self.assertEqual([item['label'] for item in items], [2,None,None])

    def test_skips_do_not_complete_or_invent_labels(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = self.fixture(Path(temporary))
            with patch('builtins.input', side_effect=['s']*3), contextlib.redirect_stdout(io.StringIO()) as output:
                label(path, 'dev')
            self.assertIn('3 remaining', output.getvalue())
            self.assertTrue(all(item['label'] is None for item in json.loads(path.read_text(encoding='utf-8'))['profiles'][0]['candidates']))

    def test_report_cli_writes_utf8_and_refuses_incomplete_labels(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = self.fixture(root)
            report = root/'report.json'
            command = [sys.executable, '-m', 'contribmatch.eval.run', '--data', str(path),
                       '--split', 'dev', '--output', str(report)]
            missing = subprocess.run(command, capture_output=True, text=True)
            self.assertNotEqual(missing.returncode, 0)
            self.assertFalse(report.exists())
            data = json.loads(path.read_text(encoding='utf-8'))
            profile = data['profiles'][0]
            for item, value in zip(profile['candidates'], [3,1,0]):
                item['label'] = value
            profile['candidates'][0]['judgment'] = {'source':'human', 'rater_id':'a'}
            profile['rankings'] = {'example':[3,2,1]}
            profile['random_orders'] = [[1,2,3]]
            profile['full_index_top10_pool_coverage'] = {'keyword':1.0}
            path.write_text(json.dumps(data), encoding='utf-8')
            complete = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(complete.returncode, 0, complete.stderr)
            result = json.loads(report.read_text(encoding='utf-8'))
            self.assertEqual(result['profiles'][0]['judgment_sources'], {'human':1,'unattributed':2})
            self.assertAlmostEqual(result['mean']['example']['mrr@10'], 1/3)
