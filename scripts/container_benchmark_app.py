"""Offline benchmark factory; not an application/deployment entry point."""
import os
import re


def create_benchmark_app():
    # Import real provider integrations into the measured worker. Never construct
    # an SDK client or load a provider key. The selected model below is local.
    os.environ['LANGSMITH_TRACING'] = 'false'
    os.environ['LANGCHAIN_TRACING_V2'] = 'false'
    import langchain_google_genai  # noqa: F401
    import langchain_openai  # noqa: F401
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
    from contribmatch.config import Settings
    from contribmatch.main import create_app

    class OfflineGitHub:
        async def __aenter__(self):
            raise RuntimeError('Network tools are disabled in the offline benchmark')

        async def __aexit__(self, *args):
            pass

    class BenchmarkModel:
        def bind_tools(self, tools):
            return self

        async def ainvoke(self, messages):
            latest = messages[-1]
            usage = {'input_tokens':100, 'output_tokens':40, 'total_tokens':140}
            if isinstance(latest, ToolMessage):
                urls = (latest.artifact or {}).get('citations', [])
                if not urls:
                    raise ValueError('Benchmark tool did not return source evidence')
                return AIMessage(content='Offline benchmark observed match evidence. ' + urls[0],
                                 usage_metadata=usage)
            if latest.content.splitlines()[0] == 'BENCHMARK_FOLLOWUP':
                if not any(isinstance(message, HumanMessage) and
                           'BENCHMARK_MEMORY_SENTINEL' in message.content for message in messages[:-1]):
                    raise ValueError('Benchmark conversation memory missing')
                return AIMessage(content='Remembered BENCHMARK_MEMORY_SENTINEL.', usage_metadata=usage)
            match = re.search(r'BENCHMARK_EXPLAIN (\d+) (\d+)', latest.content)
            if not match:
                raise ValueError('Only benchmark messages are supported')
            return AIMessage(content='', tool_calls=[{'id':'benchmark-explain', 'name':'explain_match',
                'args':{'issue_id':int(match[1]), 'profile_id':int(match[2])}}], usage_metadata=usage)

    # Dollar fields below are synthetic accounting inputs, never provider prices.
    config = Settings(database_path=os.environ['DATABASE_PATH'], _env_file=None,
        agent_enabled=True, restricted_demo=False, hosted_mode=False, cookie_secure=False,
        llm_provider='offline-benchmark', llm_model='deterministic-local',
        session_secret='offline-benchmark-session-secret-00000000000000',
        agent_input_usd_per_million='1', agent_output_usd_per_million='1',
        agent_daily_usd_limit='10', agent_total_usd_limit='10',
        agent_daily_request_limit=100, agent_total_request_limit=100)
    app = create_app(config, model_factory=BenchmarkModel)

    @app.get('/api/v1/benchmark/status', include_in_schema=False)
    def benchmark_status():
        return {'provider_mode':'deterministic_offline_fake', 'benchmark_version':1,
                'provider_sdks_imported':['gemini','nebius']}
    # create_app constructs AgentTools during lifespan. Install the no-network
    # factory after that initialization, before serving benchmark requests.
    original_lifespan = app.router.lifespan_context

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def lifespan(app):
        async with original_lifespan(app):
            app.state.agent_tools.github_factory = OfflineGitHub
            yield

    app.router.lifespan_context = lifespan
    return app
