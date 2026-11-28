import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from fastapi.testclient import TestClient

from contribmatch.config import Settings
from contribmatch.main import create_app


class AgentAPITests(unittest.TestCase):
    def app(self, enabled=False, factory=None):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return create_app(Settings(database_path=Path(folder.name)/'test.db',
                                   agent_enabled=enabled, llm_provider='test',llm_model='fake',
                                   agent_input_usd_per_million='1',agent_output_usd_per_million='1',
                                   agent_daily_usd_limit='1',agent_total_usd_limit='2',
                                   agent_daily_request_limit=10,agent_total_request_limit=20,
                                   _env_file=None), model_factory=factory)

    def test_disabled_does_not_construct_provider(self):
        factory = Mock(side_effect=AssertionError('must not spend'))
        with TestClient(self.app(factory=factory)) as client:
            self.assertEqual(client.post('/api/v1/agent/chat',json={'message':'hello'}).status_code,503)
            factory.assert_not_called()

    def test_setup_failure_returns_structured_partial(self):
        factory = Mock(side_effect=ModuleNotFoundError('private/path'))
        with TestClient(self.app(True,factory)) as client:
            response = client.post('/api/v1/agent/chat',json={'message':'hello'})
            self.assertEqual(response.status_code,503)
            self.assertEqual(response.json()['failure_codes'],['provider_setup_error'])
            self.assertFalse(response.json()['memory_enabled'])
            self.assertNotIn('private/path',response.text)

    def test_input_and_profile_validation_before_provider(self):
        factory = Mock(side_effect=AssertionError('must not spend'))
        with TestClient(self.app(True,factory)) as client:
            for body in ({'message':' '},{'message':'x'*3501},{'message':'x','profile_id':0},
                         {'message':'x','thread_id':'unsupported'}):
                self.assertEqual(client.post('/api/v1/agent/chat',json=body).status_code,422)
            self.assertEqual(client.post('/api/v1/agent/chat',json={'message':'x','profile_id':999}).status_code,404)
            factory.assert_not_called()

    def test_busy_rejects_new_paid_turn(self):
        app = self.app(True,Mock())
        with TestClient(app) as client:
            app.state.agent_gate = Mock()
            app.state.agent_gate.locked.return_value = True
            self.assertEqual(client.post('/api/v1/agent/chat',json={'message':'hello'}).status_code,429)

    @unittest.skipUnless(importlib.util.find_spec('langgraph'), 'Install agent extra')
    def test_real_graph_success_and_provider_failure(self):
        from langchain_core.messages import AIMessage

        class Model:
            def bind_tools(self,tools):
                return self

            async def ainvoke(self,messages):
                return AIMessage(content='Which skills would you like to use?')

        with TestClient(self.app(True,Model)) as client:
            result = client.post('/api/v1/agent/chat',json={'message':'hello'})
            self.assertEqual(result.status_code,200,result.text)
            self.assertEqual(result.json()['agent_status'],'success')
            self.assertEqual(result.json()['response']['tools_used'],[])

        class Broken(Model):
            async def ainvoke(self,messages):
                raise RuntimeError('secret key')

        with TestClient(self.app(True,Broken)) as client:
            result = client.post('/api/v1/agent/chat',json={'message':'hello'})
            self.assertEqual(result.status_code,503)
            self.assertEqual(result.json()['agent_status'],'partial')
            self.assertNotIn('secret key',result.text)
