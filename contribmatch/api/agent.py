"""Opt-in, single-turn agent API. Keep bound to localhost until authentication exists."""
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from starlette.concurrency import run_in_threadpool

from contribmatch.agent.graph import run_agent
from contribmatch.agent.tools import build_tools
from contribmatch.database import connect
from contribmatch.services.profile import get_profile
from contribmatch.services.recommend import recommend
from contribmatch.sessions import session_id

router = APIRouter()


class ChatInput(BaseModel):
    message: str = Field(min_length=1, max_length=3500)
    profile_id: int | None = Field(default=None, gt=0)

    # Reject continuity requests rather than silently pretending memory exists.
    model_config = {'extra': 'forbid'}

    @field_validator('message')
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError('Message must not be blank')
        return value


class ChatResponse(BaseModel):
    thread_id: str
    memory_enabled: bool = False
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
        thread_id = str(uuid4())
        prompt = payload.message
        if profile:
            prompt += f"\nSelected profile_id: {profile['id']}. Use tools for its evidence."
        try:
            model = app.state.agent_model_factory()
            result = await run_agent(model, build_tools(app.state.agent_tools.scoped(session_id(request))), prompt)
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
