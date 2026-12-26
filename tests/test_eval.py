import math
import unittest
import tempfile
import json
from pathlib import Path
from datetime import datetime,timezone

from contribmatch.database import connect,initialize
from contribmatch.eval.metrics import metrics
from contribmatch.eval.run import evaluate
from contribmatch.eval.prepare import prepare
from contribmatch.services.embeddings import index_issues
from contribmatch.services.ingest import store_repository
from contribmatch.services.profile import save_profile
from contribmatch.services.recommend import recommend,is_meta_issue
from test_ingest import repository,issue
from test_search import Encoder


class EvaluationTests(unittest.TestCase):
    def test_frozen_pools_do_not_modify_source_or_invent_labels(self):
        with tempfile.TemporaryDirectory() as temporary:
            source=Path(temporary)/'source.db'
            db=connect(source)
            initialize(db)
            store_repository(db,repository(),[
                dict(issue(),id=100+n,number=n+1,title=f'Python testing task {n}',
                     html_url=f'https://github.com/owner/repo/issues/{n+1}')
                for n in range(40)])
            index_issues(db,Encoder())
            prepare(source,Path(temporary)/'eval',Encoder())
            self.assertEqual(db.execute('SELECT count(*) FROM developer_profiles').fetchone()[0],0)
            db.close()
            data=json.loads((Path(temporary)/'eval'/'judgments.json').read_text(encoding='utf-8'))
            self.assertEqual([p['split'] for p in data['profiles']],['dev']*3+['held_out']*2)
            for profile in data['profiles']:
                ids={item['id'] for item in profile['candidates']}
                self.assertEqual(len(ids),30)
                self.assertTrue(all(item['label'] is None for item in profile['candidates']))
                for order in [*profile['rankings'].values(),*profile['random_orders']]:
                    self.assertEqual(len(order),30)
                    self.assertEqual(set(order),ids)

    def test_metrics_known_values(self):
        values=metrics([1,2,3],{1:0,2:3,3:2})
        expected=(7/math.log2(3)+3/math.log2(4))/(7+3/math.log2(3))
        self.assertAlmostEqual(values['ndcg@10'],expected)
        self.assertEqual(values['mrr@10'],.5)
        self.assertEqual(values['hit@5'],1)
        self.assertEqual(metrics([1],{1:0})['ndcg@10'],0)
        with self.assertRaises(ValueError):
            metrics([1,1],{1:2})

    def test_missing_human_labels_are_not_treated_as_zero(self):
        data={'profiles':[{'name':'test','split':'dev','candidates':[{'id':1,'label':None}]}]}
        with self.assertRaisesRegex(ValueError,'Missing human'):
            evaluate(data,'dev')

    def test_roadmap_policy_preserves_actionable_work(self):
        self.assertTrue(is_meta_issue('🚀 Roadmap'))
        self.assertFalse(is_meta_issue('Implement roadmap export API'))
        db=connect(':memory:')
        self.addCleanup(db.close)
        initialize(db)
        store_repository(db,repository(),[dict(issue(),title='Roadmap'),
            dict(issue(),id=21,number=2,title='Python testing fix',
                 html_url='https://github.com/owner/repo/issues/2')])
        index_issues(db,Encoder())
        profile=save_profile(db,Encoder(),manual_skills='Python testing')
        now=datetime(2026,1,4,tzinfo=timezone.utc)
        before=recommend(db,Encoder(),profile['id'],now=now,record_history=False,exclude_meta=False)
        after=recommend(db,Encoder(),profile['id'],now=now,record_history=False)
        self.assertTrue(any(row['title']=='Roadmap' for row in before['recommendations']))
        self.assertEqual([row['title'] for row in after['recommendations']],['Python testing fix'])
        self.assertEqual(db.execute('SELECT count(*) FROM recommendations').fetchone()[0],0)
