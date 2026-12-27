"""FastAPI entry point: uvicorn contribmatch.main:app."""
import sqlite3
import asyncio
import base64
import binascii
import secrets
from contextlib import asynccontextmanager
from threading import Lock
from importlib.resources import files
from itertools import islice

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from contribmatch.api import admin, search, profiles, recommend, agent, contributions, ui
from contribmatch.agent.provider import get_chat_model
from contribmatch.agent.budget import BudgetLedger
from contribmatch.agent.tools import AgentTools
from contribmatch.config import Settings
from contribmatch.database import connect, initialize
from contribmatch.services.embeddings import EmbeddingService, normalize
from contribmatch.services.github_cache import GitHubReadCache
from contribmatch.services.github_client import GitHubSearchCooldown
from contribmatch.sessions import SessionStore, RateLimiter, session_boundary

_EMBEDDING_PREPARE_TEXT = 'contribmatch startup readiness check'
_EMBEDDING_PREPARE_FAILURE = 'Embedding model startup preparation failed'


class EmbeddingStartupPreparationError(RuntimeError):
    """Raised with a fixed safe message when opt-in startup model preparation fails."""


def _prepare_embedding_model(encoder) -> None:
    try:
        vectors = encoder.encode([_EMBEDDING_PREPARE_TEXT])
        if isinstance(vectors, (str, bytes, bytearray)):
            raise ValueError('Encoder returned invalid vector collection')
        rows = list(islice(iter(vectors), 2))
        if len(rows) != 1:
            raise ValueError('Encoder returned unexpected vector count')
        normalize(rows[0])
    except Exception:
        raise EmbeddingStartupPreparationError(_EMBEDDING_PREPARE_FAILURE) from None


def create_app(settings: Settings | None = None, *, encoder=None, model_factory=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        config = settings or Settings()
        config.database_path.parent.mkdir(parents=True, exist_ok=True)
        db = connect(config.database_path)
        try:
            initialize(db)
        finally:
            db.close()
        app.state.settings = config
        app.state.sessions = SessionStore(config.database_path,
            config.session_secret.get_secret_value() if config.session_secret else secrets.token_urlsafe(48))
        app.state.sessions.prune()
        app.state.rate_limiter = RateLimiter()
        app.state.encoder = encoder if encoder is not None else EmbeddingService()
        app.state.search_lock = Lock()
        app.state.agent_gate = asyncio.Lock()
        app.state.agent_budget = BudgetLedger(config.database_path)
        app.state.agent_model_factory = model_factory or (
            lambda: get_chat_model(config.llm_provider, config.llm_model))
        app.state.agent_tools = AgentTools(config.database_path, app.state.encoder, lock=app.state.search_lock)
        app.state.candidate_cache = GitHubReadCache(ttl=90)
        app.state.github_search_cooldown = GitHubSearchCooldown()
        app.state.repository_health_cache = GitHubReadCache(ttl=900)
        try:
            if config.embedding_prepare_on_startup:
                try:
                    await asyncio.to_thread(_prepare_embedding_model, app.state.encoder)
                except EmbeddingStartupPreparationError:
                    raise
                except Exception:
                    raise EmbeddingStartupPreparationError(_EMBEDDING_PREPARE_FAILURE) from None
            yield
        finally:
            await asyncio.gather(app.state.candidate_cache.close(), app.state.repository_health_cache.close())

    app = FastAPI(title='ContribMatch', version='0.1.0', lifespan=lifespan,
                  description='Open-source issue search. RRF scores are not match probabilities.')
    # Register before demo access so shared demo authentication remains the outer gate.
    app.middleware('http')(session_boundary)

    @app.middleware('http')
    async def demo_access(request: Request, call_next):
        config = request.app.state.settings
        health_probe = request.method in ('GET', 'HEAD') and request.url.path == '/api/v1/health'
        if config.restricted_demo and not health_probe:
            valid = False
            scheme, _, value = request.headers.get('authorization', '').partition(' ')
            if scheme.lower() == 'basic':
                try:
                    username, _, password = base64.b64decode(value, validate=True).decode('utf-8').partition(':')
                    valid = secrets.compare_digest(username.encode(), b'demo') and secrets.compare_digest(
                        password.encode(), config.demo_access_password.get_secret_value().encode())
                except (ValueError, UnicodeError, binascii.Error):
                    pass
            if not valid:
                return JSONResponse(status_code=401, content={'detail': 'Demo authentication required'},
                                    headers={'WWW-Authenticate': 'Basic realm="ContribMatch", charset="UTF-8"',
                                             'Cache-Control': 'no-store'})
        response = await call_next(request)
        if config.restricted_demo:
            response.headers['Cache-Control'] = 'no-store'
        return response
    app.include_router(admin.router, prefix='/api/v1', tags=['health'])
    app.include_router(search.router, prefix='/api/v1', tags=['search'])
    app.include_router(profiles.router, prefix='/api/v1', tags=['profiles'])
    app.include_router(recommend.router, prefix='/api/v1', tags=['recommendations'])
    app.include_router(agent.router, prefix='/api/v1', tags=['agent'])
    app.include_router(contributions.router, prefix='/api/v1', tags=['contributions'])
    app.include_router(ui.router)
    app.mount('/static', StaticFiles(directory=str(files('contribmatch').joinpath('static'))), name='static')

    @app.exception_handler(sqlite3.Error)
    async def database_error(request: Request, exc: sqlite3.Error):
        return JSONResponse(status_code=503, content={'detail': 'Database unavailable'})

    return app


app = create_app()
