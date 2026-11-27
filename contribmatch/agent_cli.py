"""Explicit live agent check; model calls may consume provider quota."""
import argparse
import asyncio
import os

from contribmatch.agent.graph import run_agent
from contribmatch.agent.provider import get_chat_model
from contribmatch.agent.tools import AgentTools, build_tools
from contribmatch.services.embeddings import EmbeddingService


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prompt')
    parser.add_argument('--path', default=os.getenv('DATABASE_PATH', 'data/contribmatch.db'))
    args = parser.parse_args()
    try:
        tools = build_tools(AgentTools(args.path, EmbeddingService()))
        result = asyncio.run(run_agent(get_chat_model(), tools, args.prompt))
        print(result.model_dump_json(indent=2))
    except ModuleNotFoundError as exc:
        package = {'langchain_openai': 'nebius', 'langchain_google_genai': 'agent',
                   'langchain_core': 'nebius', 'langgraph': 'nebius'}.get(exc.name)
        hint = f'Run: python -m pip install -e ".[{package}]"' if package else 'Reinstall the selected provider extra.'
        parser.exit(1, f'Missing optional dependency. {hint}\n')
    except (ImportError, ValueError):
        parser.exit(1, 'Provider configuration or dependency compatibility error. Verify LLM_PROVIDER, LLM_MODEL and its matching API key.\n')


if __name__ == '__main__':
    main()
