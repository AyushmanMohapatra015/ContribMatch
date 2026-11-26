"""FastAPI entry point: uvicorn contribmatch.main:app."""
import sqlite3
from contextlib import asynccontextmanager
from threading import Lock

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from contribmatch.api import admin, search, profiles, recommend
from contribmatch.config import Settings
from contribmatch.database import connect, initialize
from contribmatch.services.embeddings import EmbeddingService


def create_app(settings: Settings | None = None, *, encoder=None) -> FastAPI:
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
        app.state.encoder = encoder if encoder is not None else EmbeddingService()
        app.state.search_lock = Lock()
        yield

    app = FastAPI(title='ContribMatch', version='0.1.0', lifespan=lifespan,
                  description='Open-source issue search. RRF scores are not match probabilities.')
    app.include_router(admin.router, prefix='/api/v1', tags=['health'])
    app.include_router(search.router, prefix='/api/v1', tags=['search'])
    app.include_router(profiles.router, prefix='/api/v1', tags=['profiles'])
    app.include_router(recommend.router, prefix='/api/v1', tags=['recommendations'])

    @app.exception_handler(sqlite3.Error)
    async def database_error(request: Request, exc: sqlite3.Error):
        return JSONResponse(status_code=503, content={'detail': 'Database unavailable'})

    return app


app = create_app()
