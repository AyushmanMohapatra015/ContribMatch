import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from contribmatch.database import connect, initialize
from contribmatch.eval.prepare_expanded import prepare_expanded, select_pool
from contribmatch.eval.run import evaluate, retrieval_diagnostics
from contribmatch.services.embeddings import index_issues
from contribmatch.services.ingest import store_repository
from contribmatch.services.recommend import SCORE_WEIGHTS
from test_ingest import issue, repository
from test_search import Encoder


class ExpandedEvaluationTests(unittest.TestCase):
    def test_required_unseen_top_three_are_preserved_before_filling(self):
        sources={f'm{n}':list(range(n*3,n*3+3))+list(range(30,60)) for n in range(7)}
        urls={n:f'url-{n}' for n in range(60)}
        pool,unseen=select_pool(sources,{'url-0'},urls)
        self.assertNotIn(0,pool)
        for ranking in unseen.values():
            self.assertTrue(set(ranking[:3]).issubset(pool))
        self.assertTrue(20<=len(pool)<=21)
        with self.assertRaisesRegex(ValueError,'20-21'):
            select_pool({'empty':[]},set(),urls)

    def fixture(self, root):
        source=root/'source.db';db=connect(source)
        try:
            initialize(db)
            store_repository(db,repository(),[dict(issue(),id=100+n,number=n+1,
                title=f'Python testing issue {n}',html_url=f'https://github.com/owner/repo/issues/{n+1}',
                labels=[{'name':'good first issue'}] if n==1004 else [])
                for n in range(1005)])
            index_issues(db,Encoder())
        finally:
            db.close()
        prior=root/'prior.json'
        prior.write_text(json.dumps({'profiles':[{'skills':'Python JavaScript web APIs',
            'candidates':[{'url':issue()['html_url']}]}]}),encoding='utf-8')
        decision=root/'decision.json'
        decision.write_text(json.dumps({'judgments_sha256':hashlib.sha256(prior.read_bytes()).hexdigest(),
            'parameters':{'weights':SCORE_WEIGHTS}}),encoding='utf-8')
        return source,prior,decision

    def test_more_than_1000_vectors_freshness_freeze_and_reporting(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);source,prior,decision=self.fixture(root)
            original=source.read_bytes();prior_bytes=prior.read_bytes()
            options={'exclude_paths':[prior],'decision_report':decision,
                     'now':datetime(2026,11,29,tzinfo=timezone.utc)}
            with contextlib.redirect_stdout(io.StringIO()):
                prepare_expanded(source,root/'final',Encoder(),**options)
            bundle=json.loads((root/'final/judgments.json').read_text(encoding='utf-8'))
            self.assertEqual(bundle['corpus']['open_indexed_issues'],1005)
            self.assertEqual(bundle['protocol_version'],3)
            self.assertEqual(len(bundle['profiles']),2)
            self.assertEqual(bundle['ranking_freeze']['weights'],SCORE_WEIGHTS)
            self.assertIn('services/recommend.py',bundle['ranking_freeze']['implementation_sha256'])
            for profile in bundle['profiles']:
                self.assertEqual(profile['split'],'held_out')
                ids={item['id'] for item in profile['candidates']}
                self.assertTrue(20<=len(ids)<=21)
                self.assertIn(1005,ids)  # Full-index label source sees an item beyond the KNN window.
                for entry in profile['retrieval_sources'].values():
                    self.assertTrue(set(entry['unseen_top3']).issubset(ids))
                if profile['skills']=='Python JavaScript web APIs':
                    self.assertNotIn(issue()['html_url'],{x['url'] for x in profile['candidates']})
                for order in profile['rankings'].values():
                    self.assertEqual(set(order),ids)
                    self.assertEqual(len(order),len(ids))
            with self.assertRaisesRegex(ValueError,'Missing human'):
                evaluate(bundle,'held_out')
            for profile in bundle['profiles']:
                for item in profile['candidates']:
                    item.update(label=2,judgment={'source':'human_ai_assisted'})
            report=evaluate(bundle,'held_out')
            self.assertEqual(report['ranking_freeze'],bundle['ranking_freeze'])
            self.assertEqual(report['profiles'][0]['fixed_pool_precision_at_5']['semantic'],1)
            self.assertEqual(source.read_bytes(),original)
            self.assertEqual(prior.read_bytes(),prior_bytes)
            with self.assertRaisesRegex(ValueError,'directory must be new'):
                prepare_expanded(source,root/'final',Encoder(),**options)
            self.assertEqual(json.loads((root/'final/preparation-status.json').read_text())['status'],'ready_unlabeled')
            self.assertTrue((root/'final/questions-held-out.txt').is_file())
            with contextlib.redirect_stdout(io.StringIO()):
                prepare_expanded(source,root/'repeat',Encoder(),**options)
            repeat=json.loads((root/'repeat/judgments.json').read_text(encoding='utf-8'))
            self.assertEqual(repeat['source_snapshot_sha256'],bundle['source_snapshot_sha256'])
            for first,second in zip(bundle['profiles'],repeat['profiles']):
                self.assertEqual([x['id'] for x in first['candidates']],[x['id'] for x in second['candidates']])
                self.assertEqual(first['rankings'],second['rankings'])

    def test_unjudged_results_are_unknown_not_irrelevant(self):
        profile={'retrieval_sources':{'hybrid':{'original_top10':list(range(10)),
            'unseen_top3':[1,2,3],'candidate_count':1000,'excluded_candidates':5}}}
        result=retrieval_diagnostics(profile,{1:3,2:2,3:0})['hybrid']
        self.assertIsNone(result['original_precision_at_10'])
        self.assertEqual(result['top10_pool_coverage'],0.3)
        self.assertAlmostEqual(result['conditional_unseen_precision_at_3'],2/3)
        result=retrieval_diagnostics(profile,{i:2 for i in range(10)})['hybrid']
        self.assertEqual(result['original_precision_at_10'],1)

    def test_mismatched_decision_refuses_before_creating_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); source=root/'source.db';source.touch()
            decision=root/'bad.json';decision.write_text('{}')
            with self.assertRaisesRegex(ValueError,'Decision report'):
                prepare_expanded(source,root/'final',Encoder(),exclude_paths=[],decision_report=decision)
            self.assertFalse((root/'final').exists())

    def test_failure_keeps_checkpoint_and_never_changes_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);source=root/'empty.db';db=connect(source);initialize(db);db.close()
            prior=root/'prior.json';prior.write_text('{"profiles":[]}')
            decision=root/'decision.json'
            decision.write_text(json.dumps({'judgments_sha256':hashlib.sha256(prior.read_bytes()).hexdigest(),
                'parameters':{'weights':SCORE_WEIGHTS}}))
            before=source.read_bytes()
            with self.assertRaisesRegex(ValueError,'Every open issue'):
                prepare_expanded(source,root/'failed',Encoder(),exclude_paths=[prior],decision_report=decision)
            status=json.loads((root/'failed/preparation-status.json').read_text())
            self.assertEqual(status['status'],'failed')
            self.assertEqual(source.read_bytes(),before)
            self.assertFalse((root/'failed/judgments.json').exists())
