from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from contribmatch.database import connect
from contribmatch.models.schemas import ProfileInput, ProfileResponse
from contribmatch.services.github_client import GitHubClient, GitHubError, GitHubRateLimitError
from contribmatch.services.profile import github_signals, save_profile, get_profile

router = APIRouter()


@router.post('/profiles', response_model=ProfileResponse)
async def create_profile(payload: ProfileInput, request: Request):
    signals = None
    warnings = []
    if payload.github_username:
        try:
            async with GitHubClient() as client:
                signals = await github_signals(client, payload.github_username)
        except GitHubRateLimitError as exc:
            def cached_profile():
                db = connect(request.app.state.settings.database_path)
                try:
                    row = db.execute('SELECT id FROM developer_profiles WHERE github_username=? COLLATE NOCASE',
                                     (payload.github_username,)).fetchone()
                    return get_profile(db,row[0]) if row else None
                finally:
                    db.close()
            cached = await run_in_threadpool(cached_profile)
            if cached is None:
                raise HTTPException(503, 'GitHub rate limited; try later or enter skills manually',
                                    headers={'Retry-After': str(int(exc.retry_after)+1)}) from None
            signals = {key:cached[key] for key in ('github_username','display_name','languages','topics')}
            if payload.manual_skills is None:
                payload.manual_skills = cached.get('manual_skills')
            warnings.append('GitHub rate limited; using cached public profile signals.')
        except GitHubError as exc:
            raise HTTPException(404 if str(exc) == 'GitHub returned HTTP 404' else 502,
                                'GitHub username not found; check spelling or enter skills manually'
                                if str(exc) == 'GitHub returned HTTP 404' else 'GitHub profile unavailable') from None
    if signals is not None and not signals['languages'] and not signals['topics'] and not (payload.manual_skills or '').strip():
        raise HTTPException(422, 'No usable public repository signals; enter skills manually')

    def store():
        db = connect(request.app.state.settings.database_path)
        try:
            with request.app.state.search_lock:
                try:
                    result = save_profile(db, request.app.state.encoder, signals=signals,
                                        manual_skills=payload.manual_skills,
                                        experience_level=payload.experience_level)
                    result['warnings'] = warnings
                    return result
                except (OSError, RuntimeError, ValueError):
                    raise HTTPException(503, 'Profile model unavailable; install and cache embeddings first') from None
        finally:
            db.close()

    return await run_in_threadpool(store)
