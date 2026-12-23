import concurrent.futures
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock

from fastapi.testclient import TestClient

from contribmatch.agent.budget import BudgetExhausted, BudgetLedger, BudgetUnavailable
from contribmatch.config import Settings
from contribmatch.database import SCHEMA_VERSION, connect, initialize
from contribmatch.main import create_app


class BudgetTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'budget.db'
        db = connect(self.path)
        initialize(db)
        db.close()
        self.ledger = BudgetLedger(self.path)
        self.options = dict(provider='test',model='fake',input_rate=Decimal('1'),
            output_rate=Decimal('1'),daily_usd=Decimal('0.052096'),
            total_usd=Decimal('0.104192'),daily_requests=2,total_requests=2)

    def test_atomic_reservations_and_restart(self):
        # Four turns * (12,000 input + 1,024 output) at $1/M = $0.052096.
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: self._try_reserve(), range(2)))
        self.assertEqual(sorted(outcomes), ['exhausted','reserved'])
        with self.assertRaises(BudgetExhausted):
            BudgetLedger(self.path).reserve(**self.options)
        db = connect(self.path)
        try:
            self.assertEqual(db.execute('SELECT SUM(charged_micro_usd),COUNT(*) FROM provider_budget_ledger').fetchone()[:],
                             (52096,1))
        finally:
            db.close()

    def _try_reserve(self):
        try:
            self.ledger.reserve(**self.options)
            return 'reserved'
        except BudgetExhausted:
            return 'exhausted'

    def test_reconcile_only_complete_valid_usage(self):
        options = self.options | {'daily_usd': Decimal('0.104192')}
        first = self.ledger.reserve(**options)
        self.ledger.settle(first,complete=True,input_tokens=50,output_tokens=25)
        second = BudgetLedger(self.path).reserve(**options)
        self.ledger.settle(second,complete=False,input_tokens=1,output_tokens=1)
        db = connect(self.path)
        try:
            rows = db.execute('SELECT charged_micro_usd,status FROM provider_budget_ledger ORDER BY created_at,id').fetchall()
            self.assertEqual({(row[0],row[1]) for row in rows}, {(75,'reconciled'),(52096,'conservative')})
        finally:
            db.close()

    def test_missing_usage_and_unconfigured_rates_fail_closed(self):
        with self.assertRaises(BudgetUnavailable):
            self.ledger.reserve(**(self.options | {'input_rate':Decimal(0)}))
        reservation = self.ledger.reserve(**self.options)
        self.ledger.settle(reservation,complete=True,input_tokens=None,output_tokens=None)
        with self.assertRaises(BudgetExhausted):
            self.ledger.reserve(**self.options)

    def test_api_reserves_before_provider_factory(self):
        factory = Mock(side_effect=AssertionError('provider must not be constructed'))
        settings = Settings(database_path=self.path,agent_enabled=True,llm_provider='test',llm_model='fake',_env_file=None)
        with TestClient(create_app(settings,model_factory=factory)) as client:
            self.assertEqual(client.post('/api/v1/agent/chat',json={'message':'hello'}).status_code,503)
        factory.assert_not_called()

        settings = Settings(database_path=self.path,agent_enabled=True,llm_provider='test',llm_model='fake',
            agent_input_usd_per_million='1',agent_output_usd_per_million='1',
            agent_daily_usd_limit='0.052095',agent_total_usd_limit='1',
            agent_daily_request_limit=1,agent_total_request_limit=1,_env_file=None)
        with TestClient(create_app(settings,model_factory=factory)) as client:
            self.assertEqual(client.post('/api/v1/agent/chat',json={'message':'hello'}).status_code,429)
        factory.assert_not_called()

    def test_api_success_refunds_verified_usage_and_survives_restart(self):
        from langchain_core.messages import AIMessage

        class Model:
            def bind_tools(self, tools):
                return self

            async def ainvoke(self, messages):
                return AIMessage(content='Ready', usage_metadata={
                    'input_tokens': 100,'output_tokens': 10,'total_tokens': 110})

        settings = Settings(database_path=self.path,agent_enabled=True,llm_provider='test',llm_model='fake',
            agent_input_usd_per_million='1',agent_output_usd_per_million='1',
            agent_daily_usd_limit='0.052206',agent_total_usd_limit='0.052206',
            agent_daily_request_limit=2,agent_total_request_limit=2,_env_file=None)
        with TestClient(create_app(settings,model_factory=Model)) as client:
            self.assertEqual(client.post('/api/v1/agent/chat',json={'message':'hello'}).status_code,200)
        with TestClient(create_app(settings,model_factory=Model)) as client:
            self.assertEqual(client.post('/api/v1/agent/chat',json={'message':'hello'}).status_code,200)
            self.assertEqual(client.post('/api/v1/agent/chat',json={'message':'hello'}).status_code,429)
        db = connect(self.path)
        try:
            self.assertEqual(db.execute('SELECT SUM(charged_micro_usd),COUNT(*) FROM provider_budget_ledger').fetchone()[:],
                             (220,2))
        finally:
            db.close()

    def test_v3_to_v4_migration_preserves_session_and_profile(self):
        db = connect(self.path)
        try:
            with db:
                db.execute("INSERT INTO sessions VALUES('owner',1,1,99999999999,99999999999)")
                db.execute("INSERT INTO developer_profiles(owner_session_id,manual_skills,created_at,updated_at) VALUES('owner','Python','now','now')")
            db.execute('DROP TABLE contributions')
            db.execute('DROP TABLE agent_turns')
            db.execute('DROP TABLE agent_threads')
            db.execute('DROP TABLE provider_budget_ledger')
            db.execute('PRAGMA user_version=3')
            initialize(db)
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)
            self.assertEqual(db.execute('SELECT manual_skills FROM developer_profiles').fetchone()[0],'Python')
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(),[])
            self.assertEqual(db.execute('SELECT count(*) FROM provider_budget_ledger').fetchone()[0],0)
        finally:
            db.close()

if __name__ == '__main__':
    unittest.main()
