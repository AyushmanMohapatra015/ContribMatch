"""Experimental diagnostics must preserve production state and frozen judgments."""
import contextlib
import io
import json
import tempfile
import unittest
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from contribmatch.database import connect, initialize
from contribmatch.eval.ablate import diagnose, order_rows, skill_overlap
from contribmatch.eval.prepare import prepare
from contribmatch.services.embeddings import index_issues
from contribmatch.services.ingest import store_repository
from test_ingest import repository, issue
from test_search import Encoder


class AblationTests(unittest.TestCase):
    def test_cli_preserves_existing_report_before_reading_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory)/'report.json'
            output.write_text('original evidence',encoding='utf-8')
            result=subprocess.run([sys.executable,'-m','contribmatch.eval.ablate',
                '--data',str(Path(directory)/'missing-bundle'),'--output',str(output)],
                capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('Output already exists',result.stderr)
            self.assertEqual(output.read_text(encoding='utf-8'),'original evidence')

    def test_skill_coverage_ignores_triage_and_allows_cross_language_evidence(self):
        profile={'manual_skills':'Python testing','languages':{},'topics':[]}
        self.assertEqual(skill_overlap(profile,'Rust',['testing'],[]),0.5)
        self.assertEqual(skill_overlap(profile,'Rust',['testing','bug','triage','external'],[]),0.5)
        self.assertEqual(skill_overlap(profile,'Rust',[],[]),0)
        self.assertEqual(skill_overlap({'manual_skills':'documentation','languages':{},'topics':[]},
                                       'Rust',['docs'],[]),1)

    def test_diversity_penalty_is_soft_and_never_drops_candidates(self):
        rows=[{'issue_id':1,'repo':'a','score':0.9},
              {'issue_id':2,'repo':'a','score':0.88},
              {'issue_id':3,'repo':'b','score':0.87}]
        self.assertEqual(order_rows(rows),[1,2,3])
        self.assertEqual(order_rows(rows,diversity=True),[1,3,2])
        self.assertEqual([x['issue_id'] for x in rows],[1,2,3])
        self.assertEqual(order_rows([rows[1],rows[0]],diversity=True),[1,2])

    def fixture(self, root):
        source=root/'source.db';db=connect(source)
        try:
            initialize(db)
            store_repository(db,repository(),[dict(issue(),id=100+n,number=n+1,title=f'Python testing task {n}',
                html_url=f'https://github.com/owner/repo/issues/{n+1}') for n in range(35)])
            index_issues(db,Encoder())
        finally:
            db.close()
        folder=root/'bundle'
        with contextlib.redirect_stdout(io.StringIO()):
            prepare(source,folder,Encoder(),dev_only=True,pool_size=12)
        path=folder/'judgments.json'; data=json.loads(path.read_text(encoding='utf-8'))
        for profile in data['profiles']:
            for n,item in enumerate(profile['candidates']):
                item['label']=n%4
                item['judgment']={'source':'human_ai_assisted','rater_id':'synthetic-test'}
        path.write_text(json.dumps(data),encoding='utf-8')
        return folder,data

    def test_real_snapshot_replay_provenance_and_readonly_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            folder,bundle=self.fixture(Path(directory))
            before={name:(folder/name).read_bytes() for name in ['judgments.json','snapshot.db']}
            with patch('contribmatch.services.embeddings.EmbeddingService.encode',side_effect=AssertionError('No model inference')):
                report=diagnose(folder)
            self.assertEqual(report['judgment_sources'],{'human_ai_assisted':36})
            self.assertIn('not independent',report['provenance_note'])
            for original,row in zip(bundle['profiles'],report['profiles']):
                self.assertEqual(row['rankings']['baseline'],original['rankings']['personalized'])
                for ranking in row['rankings'].values():
                    self.assertEqual(set(ranking),{x['id'] for x in original['candidates']})
                    self.assertEqual(len(ranking),12)
                self.assertEqual(set(row['h1_candidate_diagnostic']),{'baseline','h1_clean_query'})
                self.assertNotIn('recall',row['h1_candidate_diagnostic']['h1_clean_query'])
            for name,content in before.items():
                self.assertEqual((folder/name).read_bytes(),content)

    def test_missing_labels_or_changed_baseline_refuse_comparison(self):
        with tempfile.TemporaryDirectory() as directory:
            folder,bundle=self.fixture(Path(directory));path=folder/'judgments.json'
            bundle['profiles'][0]['candidates'][0]['label']=None
            path.write_text(json.dumps(bundle),encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'Missing human'):
                diagnose(folder)
            bundle['profiles'][0]['candidates'][0]['label']=0
            bundle['profiles'][0]['rankings']['personalized'].reverse()
            path.write_text(json.dumps(bundle),encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'Baseline replay'):
                diagnose(folder)
            with self.assertRaisesRegex(ValueError,'development-only'):
                diagnose(folder,split='held_out')
