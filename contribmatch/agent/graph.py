"""Bounded LangGraph tool loop with an injected chat model."""
import asyncio
import json
import operator
import re
import traceback
from typing import Annotated, TypedDict

from pydantic import BaseModel, Field

from contribmatch.agent.prompts import SYSTEM
from contribmatch.agent.budget import MAX_INPUT_TOKENS, MAX_MODEL_CALLS
from contribmatch.agent.evidence import tool_evidence


class AgentResult(BaseModel):
    answer: str
    citations: list[str]
    tool_calls: int
    agent_status: str
    failure_codes: list[str] = Field(default_factory=list)
    exception_type: str | None = None
    exception_origin: str | None = None
    tools_used: list[str] = Field(default_factory=list)
    model_calls: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None


class State(TypedDict):
    messages: Annotated[list, operator.add]
    calls: int
    partial: bool
    errors: list[str]
    model_calls: int
    input_tokens: int
    output_tokens: int
    usage_complete: bool


def failure_code(exc):
    """Classify locally; never return exception text containing request details."""
    name = type(exc).__name__.lower()
    text = str(exc).lower()
    if isinstance(exc, TimeoutError) or 'timeout' in name or 'deadline' in text:
        return 'timeout'
    if '429' in text or 'resource_exhausted' in text or 'ratelimit' in name:
        return 'provider_rate_limit'
    if any(word in text for word in ('401', '403', 'api_key_invalid', 'permission_denied')):
        return 'provider_auth_or_permission'
    if '404' in text or 'not_found' in text:
        return 'provider_model_not_found'
    if '400' in text or 'invalid_argument' in text:
        return 'provider_invalid_request'
    if re.search(r'\b50[0234]\b', text) or 'servererror' in name:
        return 'provider_unavailable'
    if any(word in name for word in ('connect', 'transport', 'network')):
        return 'provider_connection_failed'
    return 'agent_execution_failed'


def build_graph(model, tools):
    from langchain_core.messages import SystemMessage, ToolMessage
    from langgraph.graph import StateGraph, START, END

    bound = model.bind_tools(tools)
    by_name = {tool.name: tool for tool in tools}

    async def model_node(state):
        messages = [SystemMessage(content=SYSTEM), *state['messages']]
        # UTF-8 size is a conservative local bound for text inputs; provider
        # serialization may add tokens, so reservations still use worst case.
        if sum(len(str(item).encode('utf-8')) for item in messages) > MAX_INPUT_TOKENS:
            raise ValueError('Agent context exceeds input allowance')
        message = await bound.ainvoke(messages)
        if getattr(message, 'invalid_tool_calls', []):
            raise ValueError('Malformed provider tool arguments')
        if len(getattr(message, 'tool_calls', [])) > 5:
            raise ValueError('Provider tool batch exceeds budget')
        usage = getattr(message, 'usage_metadata', None) or {}
        in_tokens, out_tokens = usage.get('input_tokens'), usage.get('output_tokens')
        complete = (isinstance(in_tokens, int) and isinstance(out_tokens, int)
                    and 0 < in_tokens <= MAX_INPUT_TOKENS and 0 <= out_tokens <= 1024)
        if isinstance(in_tokens, int) and in_tokens > MAX_INPUT_TOKENS:
            raise ValueError('Provider input usage exceeds allowance')
        if isinstance(out_tokens, int) and out_tokens > 1024:
            raise ValueError('Provider output usage exceeds allowance')
        return {'messages': [message], 'model_calls': state['model_calls'] + 1,
                'input_tokens': state['input_tokens'] + in_tokens if complete else state['input_tokens'],
                'output_tokens': state['output_tokens'] + out_tokens if complete else state['output_tokens'],
                'usage_complete': state['usage_complete'] and complete}

    async def tool_node(state):
        messages, calls, partial = [], state['calls'], state['partial']
        errors = list(state['errors'])
        for call in state['messages'][-1].tool_calls:
            if calls >= 5:
                value = {'error': 'Tool budget exhausted'}
                partial = True
                errors.append('tool_budget_exhausted')
            else:
                calls += 1
                try:
                    tool = by_name[call['name']]
                    value = await tool.ainvoke(call['args'])
                except Exception:
                    # No raw provider, SQL, credential, or filesystem details in output.
                    value = {'error': 'Tool unavailable, invalid arguments, or record not found'}
                    partial = True
                    errors.append('tool_failed')
            content, citations = tool_evidence(value)
            messages.append(ToolMessage(content=content, tool_call_id=call['id'], name=call['name'],
                                        artifact={'citations': citations}))
        return {'messages': messages, 'calls': calls, 'partial': partial, 'errors': errors}

    def route(state):
        return 'tools' if getattr(state['messages'][-1], 'tool_calls', []) else END

    graph = StateGraph(State)
    graph.add_node('model', model_node)
    graph.add_node('tools', tool_node)
    graph.add_edge(START, 'model')
    graph.add_conditional_edges('model', route)
    graph.add_conditional_edges('tools', lambda s: END if s['calls'] >= 5 or s['model_calls'] >= MAX_MODEL_CALLS else 'model')
    return graph.compile()


async def run_agent(model, tools, prompt: str, *, timeout=30, history=()):
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

    if not prompt.strip() or len(prompt) > 4000:
        raise ValueError('Prompt must contain 1 to 4000 characters')
    previous = [HumanMessage(content=item['content']) if item['role'] == 'user'
                else AIMessage(content=item['content']) for item in history]
    # Drop oldest complete exchanges when the current prompt needs more room.
    # The same guard is checked again before every provider call, including tools.
    while previous and sum(len(str(item).encode('utf-8')) for item in
                           [SystemMessage(content=SYSTEM), *previous, HumanMessage(content=prompt)]) > MAX_INPUT_TOKENS:
        previous = previous[2:]
    kept = history[len(history)-len(previous):] if previous else ()
    historical_citations = {url for item in kept for url in json.loads(item.get('citations', '[]'))}
    state = {'messages': [*previous, HumanMessage(content=prompt)], 'calls': 0, 'partial': False,
             'errors': [], 'model_calls': 0, 'input_tokens': 0, 'output_tokens': 0,
             'usage_complete': True}
    latest = state
    exception_type = exception_origin = None
    try:
        async with asyncio.timeout(timeout):
            async for snapshot in build_graph(model, tools).astream(state, stream_mode='values',
                                                                 config={'recursion_limit': 15}):
                latest = snapshot
    except Exception as exc:
        exception_type = type(exc).__name__
        frames = traceback.extract_tb(exc.__traceback__)
        exception_origin = frames[-1].name if frames else None
        latest = dict(latest, partial=True, errors=[*latest['errors'], failure_code(exc)])
    evidence = '\n'.join(str(m.content) for m in latest['messages'] if isinstance(m, ToolMessage))
    observed = sorted(historical_citations | {url for message in latest['messages']
        if isinstance(message, ToolMessage) for url in (message.artifact or {}).get('citations', [])})
    last = latest['messages'][-1]
    content = last.content if getattr(last, 'type', '') == 'ai' and not getattr(last, 'tool_calls', []) else ''
    if isinstance(content, list):
        content = '\n'.join(block.get('text', '') for block in content if isinstance(block, dict))
    if not content:
        content = 'Agent could not finish. Available tool evidence: ' + (evidence or 'none')
        latest['partial'] = True
        latest['errors'].append('no_final_answer')
    # Flag invented links; this is a citation-origin check, not entailment proof.
    claimed = set(re.findall(r'https://github\.com/[^\s"<>\)]+', content))
    if claimed - set(observed):
        latest['partial'] = True
        latest['errors'].append('unobserved_citation')
    return AgentResult(answer=content, citations=observed, tool_calls=latest['calls'],
                       agent_status='partial' if latest['partial'] else 'complete',
                       failure_codes=sorted(set(latest['errors'])),
                       exception_type=exception_type, exception_origin=exception_origin,
                       tools_used=list(dict.fromkeys(m.name for m in latest['messages']
                           if isinstance(m, ToolMessage) and m.name)),
                       model_calls=latest['model_calls'],
                       input_tokens=latest['input_tokens'] if latest['usage_complete'] and not latest['partial'] else None,
                       output_tokens=latest['output_tokens'] if latest['usage_complete'] and not latest['partial'] else None)
