import importlib.util
import json
import os
import sys
import types
import unittest
from unittest.mock import Mock, patch

from contribmatch.agent.provider import get_chat_model


class ProviderTests(unittest.TestCase):
    def test_nebius_factory_is_isolated(self):
        constructor = Mock(return_value=object())
        module = types.ModuleType('langchain_openai')
        module.ChatOpenAI = constructor
        with patch.dict(os.environ, {'LLM_PROVIDER':'nebius','LLM_MODEL':'catalog/model',
                                     'NEBIUS_API_KEY':'offline-secret'}, clear=True), \
             patch.dict(sys.modules, {'langchain_openai':module}):
            self.assertIs(get_chat_model(),constructor.return_value)
        config = constructor.call_args.kwargs
        self.assertEqual(config['base_url'],'https://api.tokenfactory.nebius.com/v1/')
        self.assertEqual(config['api_key'],'offline-secret')
        self.assertFalse(config['use_responses_api'])
        self.assertEqual(config['max_retries'],0)

    def test_missing_nebius_key_does_not_use_google_key(self):
        with patch.dict(os.environ, {'LLM_PROVIDER':'nebius','LLM_MODEL':'model',
                                     'GEMINI_API_KEY':'not-nebius'}, clear=True):
            with self.assertRaisesRegex(ValueError,'NEBIUS_API_KEY'):
                get_chat_model()

    def test_invalid_provider_or_missing_model(self):
        for config in ({'LLM_PROVIDER':'unknown','LLM_MODEL':'model'},
                       {'LLM_PROVIDER':'nebius','NEBIUS_API_KEY':'secret'}):
            with patch.dict(os.environ,config,clear=True):
                with self.assertRaises(ValueError):
                    get_chat_model()


@unittest.skipUnless(importlib.util.find_spec('langchain_openai'), 'Install nebius extra')
class NebiusProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_chat_completions_tool_roundtrip(self):
        import httpx
        from langchain_openai import ChatOpenAI
        from langchain_core.tools import tool
        from contribmatch.agent.graph import run_agent

        calls = []

        @tool
        def evidence(issue_id: int):
            """Read issue evidence."""
            return {'html_url':'https://github.com/owner/repo/issues/1'}

        def handler(request):
            self.assertEqual(str(request.url),'https://api.tokenfactory.nebius.com/v1/chat/completions')
            self.assertEqual(request.headers['authorization'],'Bearer offline-secret')
            body = json.loads(request.content)
            calls.append(body)
            self.assertEqual(body['model'],'catalog/model')
            if len(calls) == 1:
                self.assertEqual(body['tools'][0]['function']['name'],'evidence')
                message = {'role':'assistant','content':None,'tool_calls':[
                    {'id':'one','type':'function','function':{'name':'evidence','arguments':'{"issue_id":1}'}}]}
                finish = 'tool_calls'
            else:
                self.assertTrue(any(item['role']=='tool' for item in body['messages']))
                message = {'role':'assistant','content':'See https://github.com/owner/repo/issues/1'}
                finish = 'stop'
            return httpx.Response(200,json={'id':'offline','object':'chat.completion',
                'created':1,'model':'catalog/model','choices':[{'index':0,'message':message,'finish_reason':finish}]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            with patch.dict(os.environ,{'LLM_PROVIDER':'nebius','LLM_MODEL':'catalog/model',
                                        'NEBIUS_API_KEY':'offline-secret'},clear=True), \
                 patch('langchain_openai.ChatOpenAI',side_effect=lambda **kw: ChatOpenAI(**kw,http_async_client=http)):
                result = await run_agent(get_chat_model(),[evidence],'Find an issue')
        self.assertEqual(result.agent_status,'complete',result.model_dump())
        self.assertEqual(result.tool_calls,1)
        self.assertEqual(len(calls),2)
