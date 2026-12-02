"""Opt-in agent API with session-owned bounded conversation memory."""
from uuid import UUID, uuid4
import json
import logging
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from starlette.concurrency import run_in_threadpool

from contribmatch.agent.graph import run_agent
from contribmatch.agent.memory import MemoryStore, ThreadBusy
from contribmatch.agent.budget import BudgetExhausted, BudgetUnavailable
from contribmatch.agent.tools import build_tools
from contribmatch.database import connect
from contribmatch.services.profile import get_profile
from contribmatch.services.recommend import recommend
from contribmatch.sessions import session_id

router = APIRouter()
logger = logging.getLogger('contribmatch.agent')


class ChatInput(BaseModel):
    message: str = Field(min_length=1, max_length=3500)
    profile_id: int | None = Field(default=None, gt=0)

    thread_id: UUID | None = None

    # Unknown inputs remain errors.
    model_config = {'extra': 'forbid'}

    @field_validator('message')
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError('Message must not be blank')
        return value


class ChatResponse(BaseModel):
    thread_id: str
    memory_enabled: bool = True
    response: dict
    agent_status: str
    failure_codes: list[str]


@router.post('/agent/chat', response_model=ChatResponse)
async def chat(payload: ChatInput, request: Request):
    app = request.app
    if not app.state.settings.agent_enabled:
        raise HTTPException(503, 'Agent disabled. Explicitly set AGENT_ENABLED=true for local paid-provider testing.')
    if app.state.agent_gate.locked():
        raise HTTPException(429, 'An agent turn is already running; retry after it finishes')
    async with app.state.agent_gate:
        def profile_context():
            if payload.profile_id is None:
                return None
            db = connect(app.state.settings.database_path)
            try:
                return get_profile(db, payload.profile_id,owner_session_id=session_id(request))
            finally:
                db.close()

        try:
            profile = await run_in_threadpool(profile_context)
        except LookupError:
            raise HTTPException(404, 'Profile not found') from None
        memory = MemoryStore(app.state.settings.database_path)
        try:
            thread_id, lease, history = await run_in_threadpool(memory.acquire,
                str(payload.thread_id) if payload.thread_id else None,
                session_id(request), payload.profile_id)
        except LookupError:
            raise HTTPException(404, 'Thread not found for selected profile') from None
        except ThreadBusy:
            raise HTTPException(429, 'A turn is already running in this thread') from None
        prompt = payload.message
        if profile:
            prompt += f"\nSelected profile_id: {profile['id']}. Use tools for its evidence."
        config = app.state.settings
        try:
            reservation = await run_in_threadpool(app.state.agent_budget.reserve,
                provider=config.llm_provider, model=config.llm_model,
                input_rate=config.agent_input_usd_per_million,
                output_rate=config.agent_output_usd_per_million,
                daily_usd=config.agent_daily_usd_limit,total_usd=config.agent_total_usd_limit,
                daily_requests=config.agent_daily_request_limit,
                total_requests=config.agent_total_request_limit)
        except BudgetUnavailable:
            await run_in_threadpool(memory.finish, thread_id, lease)
            raise HTTPException(503, 'Agent spending controls are not configured') from None
        except BudgetExhausted:
            await run_in_threadpool(memory.finish, thread_id, lease)
            raise HTTPException(429, 'Agent daily or total allowance exhausted') from None
        except BaseException:
            await run_in_threadpool(memory.finish, thread_id, lease)
            raise
        result = None
        started = time.monotonic()
        request_id = str(uuid4())
        try:
            model = app.state.agent_model_factory()
            result = await run_agent(model, build_tools(app.state.agent_tools.scoped(session_id(request))), prompt, history=history)
            body = ChatResponse(thread_id=thread_id,
                response={'summary':result.answer, 'recommendations':[], 'tools_used':result.tools_used,
                          'citations':[{'source':'github','url':url} for url in result.citations]},
                agent_status='success' if result.agent_status == 'complete' else 'partial',
                failure_codes=result.failure_codes)
            if result.agent_status == 'complete':
                return body
        except Exception:
            body = ChatResponse(thread_id=thread_id, response={'summary':'Agent provider is not configured or installed.',
                'recommendations':[], 'tools_used':[], 'citations':[]}, agent_status='partial',
                failure_codes=['provider_setup_error'])
        finally:
            try:
                await run_in_threadpool(app.state.agent_budget.settle, reservation,
                    complete=result is not None and result.agent_status == 'complete',
                    input_tokens=result.input_tokens if result else None,
                    output_tokens=result.output_tokens if result else None)
            finally:
                await run_in_threadpool(memory.finish, thread_id, lease,
                    payload.message if result and result.agent_status == 'complete' else None,
                    result.answer if result and result.agent_status == 'complete' else None,
                    result.citations if result else ())
            logger.info(json.dumps({'request_id':request_id,'route':'/api/v1/agent/chat',
                'status':'complete' if result and result.agent_status == 'complete' else 'partial',
                'latency_ms':round((time.monotonic()-started)*1000,1),
                'model_calls':result.model_calls if result else 0,
                'tool_calls':result.tool_calls if result else 0,
                'input_tokens':result.input_tokens if result else None,
                'output_tokens':result.output_tokens if result else None,
                'exception_type':result.exception_type if result else None,
                'exception_origin':result.exception_origin if result else None}))

        def fallback():
            if profile is None:
                return []
            db = connect(app.state.settings.database_path)
            try:
                # A timed-out inference thread may still hold the encoder lock.
                # Never queue fallback indefinitely behind that abandoned work.
                if not app.state.search_lock.acquire(blocking=False):
                    return []
                try:
                    return recommend(db, app.state.encoder, profile['id'], limit=5,
                                     owner_session_id=session_id(request))['recommendations']
                finally:
                    app.state.search_lock.release()
            except (ValueError, LookupError):
                return []
            finally:
                db.close()

        body.response['recommendations'] = await run_in_threadpool(fallback)
        return JSONResponse(status_code=503, content=body.model_dump())
