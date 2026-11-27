from importlib.resources import files

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

router = APIRouter()


@router.get('/', response_class=HTMLResponse, include_in_schema=False)
def home(request: Request):
    page = files('contribmatch').joinpath('templates/index.html').read_text(encoding='utf-8')
    page = page.replace('__AGENT_ENABLED__', str(request.app.state.settings.agent_enabled).lower())
    return HTMLResponse(page, headers={
        'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
        'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-store'})
