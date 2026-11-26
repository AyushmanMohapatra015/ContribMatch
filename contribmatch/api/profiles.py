from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from contribmatch.database import connect
from contribmatch.models.schemas import ProfileInput, ProfileResponse
from contribmatch.services.github_client import GitHubClient, GitHubError, GitHubRateLimitError
from contribmatch.services.profile import github_signals, save_profile

router = APIRouter()


@router.post('/profiles', response_model=ProfileResponse)
async def create_profile(payload: ProfileInput, request: Request):
    signals = None
    if payload.github_username:
        try:
            async with GitHubClient() as client:
                signals = await github_signals(client, payload.github_username)
        except GitHubRateLimitError as exc:
            raise HTTPException(503, 'GitHub rate limited', headers={'Retry-After': str(int(exc.retry_after)+1)}) from None
        except GitHubError as exc:
            raise HTTPException(404 if str(exc) == 'GitHub returned HTTP 404' else 502,
                                'GitHub profile unavailable') from None

    def store():
        db = connect(request.app.state.settings.database_path)
        try:
            with request.app.state.search_lock:
                try:
                    return save_profile(db, request.app.state.encoder, signals=signals,
                                        manual_skills=payload.manual_skills,
                                        experience_level=payload.experience_level)
                except (OSError, RuntimeError, ValueError):
                    raise HTTPException(503, 'Profile model unavailable; install and cache embeddings first') from None
        finally:
            db.close()

    return await run_in_threadpool(store)
