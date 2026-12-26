import importlib.util
import tempfile
import unittest
from pathlib import Path

from contribmatch.agent.tools import AgentTools
from contribmatch.database import connect, initialize
from contribmatch.services.embeddings import index_issues
from contribmatch.services.ingest import store_repository
from contribmatch.services.profile import save_profile
from test_ingest import repository, issue
from test_search import Encoder

HAS_GRAPH = importlib.util.find_spec('langgraph') is not None


class AgentToolsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name)/'test.db'
        db = connect(path)
        try:
            initialize(db)
            store_repository(db, repository(), [dict(issue(), number=41761,
                html_url='https://github.com/owner/repo/issues/41761')])
            index_issues(db, Encoder())
            save_profile(db, Encoder(), manual_skills='Python testing')
        finally:
            db.close()
        self.tools = AgentTools(path, Encoder())

    async def test_local_tools_and_unknown_difficulty(self):
        self.assertEqual(len(await self.tools.search_issues('python')), 1)
        self.assertEqual(self.tools.analyze_difficulty(1)['difficulty'], 'unknown')
        self.assertIsNone(self.tools.analyze_difficulty(1)['estimated_hours'])
        evidence = self.tools.explain_match(1,1)
        self.assertEqual(evidence['profile_id'],1)
        self.assertEqual(evidence['local_issue_id'],1)
        self.assertEqual(evidence['github_issue_number'],41761)
        self.assertEqual(evidence['repository'],'owner/repo')
        self.assertEqual(evidence['difficulty'],'unknown')
        with self.assertRaises(LookupError):
            self.tools.explain_match(999,1)
        with self.assertRaises(ValueError):
            await self.tools.search_issues('python',limit=100)

    async def test_live_status_cache(self):
        calls = []

        class Github:
            async def __aenter__(self):
                return self

            async def __aexit__(self,*args):
                pass

            async def get_issue(self,repo,number):
                calls.append(number)
                return dict(issue(), assignees=[])

        self.tools.github_factory = Github
        self.assertFalse((await self.tools.check_issue_status('owner/repo',1))['cached'])
        self.assertTrue((await self.tools.check_issue_status('owner/repo',1))['cached'])
        self.assertEqual(len(calls),1)

    @unittest.skipUnless(HAS_GRAPH, 'Install the agent extra')
    async def test_real_tool_schemas_execute(self):
        from contribmatch.agent.tools import build_tools
        tools = {tool.name: tool for tool in build_tools(self.tools)}
        self.assertEqual(len(tools),5)
        self.assertEqual(len(await tools['search_issues'].ainvoke({'query':'python','limit':1})),1)
        self.assertEqual((await tools['analyze_difficulty'].ainvoke({'issue_id':1}))['difficulty'],'unknown')
        self.assertEqual((await tools['explain_match'].ainvoke({'issue_id':1,'profile_id':1}))['profile_id'],1)


@unittest.skipUnless(HAS_GRAPH, 'Install the agent extra to run LangGraph tests')
class GraphTests(unittest.IsolatedAsyncioTestCase):
    async def test_tool_loop_and_citations(self):
        from langchain_core.messages import AIMessage
        from langchain_core.tools import tool
        from contribmatch.agent.graph import run_agent

        @tool
        def evidence(issue_id: int):
            """Read evidence."""
            return {'html_url':'https://github.com/owner/repo/issues/1'}

        class Model:
            count = 0

            def bind_tools(self, tools):
                return self

            async def ainvoke(self, messages):
                self.count += 1
                if self.count == 1:
                    return AIMessage(content='', tool_calls=[{'name':'evidence','args':{'issue_id':1},'id':'one'}])
                return AIMessage(content='See https://github.com/owner/repo/issues/1')

        result = await run_agent(Model(),[evidence],'Find issues')
        self.assertEqual(result.agent_status,'complete')
        self.assertEqual(result.tool_calls,1)
        self.assertEqual(result.citations,['https://github.com/owner/repo/issues/1'])

    async def test_budget_and_provider_failure(self):
        from langchain_core.messages import AIMessage
        from contribmatch.agent.graph import run_agent

        class Loop:
            def bind_tools(self, tools):
                return self

            async def ainvoke(self, messages):
                return AIMessage(content='',tool_calls=[{'name':'missing','args':{},'id':'one'}])

        result = await run_agent(Loop(),[],'Find issues')
        self.assertEqual(result.tool_calls,4)
        self.assertEqual(result.model_calls,4)
        self.assertEqual(result.agent_status,'partial')

        class Broken(Loop):
            async def ainvoke(self, messages):
                raise RuntimeError('secret credential')

        result = await run_agent(Broken(),[],'Find issues')
        self.assertEqual(result.agent_status,'partial')
        self.assertNotIn('secret credential',result.answer)
        self.assertIn('agent_execution_failed', result.failure_codes)
        self.assertEqual(result.exception_type, 'RuntimeError')
        self.assertEqual(result.exception_origin, 'ainvoke')

    async def test_timeout(self):
        import asyncio
        from contribmatch.agent.graph import run_agent

        class Slow:
            def bind_tools(self, tools):
                return self

            async def ainvoke(self, messages):
                await asyncio.sleep(1)

        result = await run_agent(Slow(),[],'Find issues',timeout=.01)
        self.assertEqual(result.agent_status,'partial')
        self.assertIn('timeout', result.failure_codes)

    async def test_provider_diagnostics_do_not_leak_exception(self):
        from contribmatch.agent.graph import failure_code
        self.assertEqual(failure_code(RuntimeError('429 RESOURCE_EXHAUSTED secret-key')), 'provider_rate_limit')
        self.assertEqual(failure_code(RuntimeError('403 PERMISSION_DENIED secret-key')), 'provider_auth_or_permission')
        self.assertEqual(failure_code(RuntimeError('404 NOT_FOUND secret-key')), 'provider_model_not_found')
        self.assertEqual(failure_code(RuntimeError('503 temporary failure')), 'provider_unavailable')

    async def test_malformed_or_excessive_tool_calls_return_partial(self):
        from langchain_core.messages import AIMessage
        from contribmatch.agent.graph import run_agent
        for message in (
            AIMessage(content='', invalid_tool_calls=[{'name':'bad','args':'{','id':'one','error':'invalid'}]),
            AIMessage(content='', tool_calls=[{'name':'bad','args':{},'id':str(i)} for i in range(6)]),
        ):
            class Model:
                def bind_tools(self, tools):
                    return self

                async def ainvoke(self, messages):
                    return message

            result=await run_agent(Model(),[],'Find issues')
            self.assertEqual(result.agent_status,'partial')
            self.assertEqual(result.tool_calls,0)
