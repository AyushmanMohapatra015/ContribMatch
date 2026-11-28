"""Actionability contract: snapshot facts, exact recency boundaries, no scoring change."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient

from contribmatch.config import Settings
from contribmatch.database import connect, initialize
from contribmatch.main import create_app
from contribmatch.services.embeddings import index_issues
from contribmatch.services.ingest import store_repository
from contribmatch.services.profile import save_profile
from contribmatch.services.recommend import recommend
from test_ingest import repository, issue
from test_search import Encoder


class ActionabilityTests(unittest.TestCase):
    def test_exact_elapsed_day_boundaries_and_snapshot_counts(self):
        now=datetime(2026,6,1,tzinfo=timezone.utc)
        cases=[(timedelta(days=-1),'active'),(timedelta(0),'active'),
               (timedelta(days=30),'active'),(timedelta(days=30,microseconds=1),'quiet'),
               (timedelta(days=90),'quiet'),(timedelta(days=90,microseconds=1),'stale')]
        for age,expected in cases:
            with self.subTest(age=age):
                db=connect(':memory:')
                try:
                    initialize(db)
                    updated=(now-age).isoformat()
                    store_repository(db,repository(),[dict(issue(),updated_at=updated,
                        assignees=[{'login':'one'},{'login':'two'}],comments=7)])
                    index_issues(db,Encoder())
                    profile=save_profile(db,Encoder(),manual_skills='Python testing')
                    result=recommend(db,Encoder(),profile['id'],now=now,record_history=False)['recommendations'][0]
                    self.assertEqual(result['freshness_bucket'],expected)
                    self.assertEqual(datetime.fromisoformat(result['updated_at'].replace('Z','+00:00')),now-age)
                    self.assertEqual(result['assignee_count'],2)
                    self.assertEqual(result['comments_count'],7)
                    self.assertEqual(result['difficulty'],'unknown')
                    self.assertIsNone(result['estimated_effort'])
                    # Existing engagement formula for 7 comments and 2 assignees is 1/3.
                    self.assertAlmostEqual(result['score_components']['engagement'],1/3)
                    weights={'cosine':.45,'skill_overlap':.25,'difficulty_match':.15,'recency':.10,'engagement':.05}
                    self.assertAlmostEqual(result['match_score'],sum(weights[k]*v for k,v in result['score_components'].items()))
                finally:
                    db.close()

    def test_api_exposes_counts_and_update_changes_without_relabeling_difficulty(self):
        with tempfile.TemporaryDirectory() as temporary:
            path=Path(temporary)/'test.db'
            with TestClient(create_app(Settings(database_path=path,_env_file=None),encoder=Encoder())) as client:
                db=connect(path)
                try:
                    store_repository(db,repository(),[issue()])
                    index_issues(db,Encoder())
                    profile=client.post('/api/v1/profiles',json={'manual_skills':'Python testing'}).json()
                    response=client.get(f"/api/v1/recommend/{profile['id']}")
                    self.assertEqual(response.status_code,200,response.text)
                    first=response.json()['recommendations'][0]
                    self.assertEqual(first['assignee_count'],0)
                    self.assertEqual(first['comments_count'],0)
                    recent=datetime.now(timezone.utc).isoformat()
                    store_repository(db,repository(),[dict(issue(),updated_at=recent,
                        comments=42,assignees=[{'login':'helper'}])])
                    index_issues(db,Encoder())
                    response=client.get(f"/api/v1/recommend/{profile['id']}")
                    self.assertEqual(response.status_code,200,response.text)
                    current=response.json()['recommendations'][0]
                    self.assertEqual(current['freshness_bucket'],'active')
                    self.assertEqual(current['assignee_count'],1)
                    self.assertEqual(current['comments_count'],42)
                    self.assertNotEqual(current['updated_at'],first['updated_at'])
                    self.assertEqual(current['difficulty'],'unknown')
                    schema=client.get('/openapi.json').json()['components']['schemas']['RecommendationResult']
                    for field in ('updated_at','freshness_bucket','assignee_count','comments_count','score_components'):
                        self.assertIn(field,schema['properties'])
                finally:
                    db.close()
