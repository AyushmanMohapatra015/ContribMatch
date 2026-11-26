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
    except (ImportError, ValueError):
        parser.exit(1, 'Install the selected provider extra (agent or nebius), then configure LLM_PROVIDER, LLM_MODEL and its API key locally.\n')


if __name__ == '__main__':
    main()
