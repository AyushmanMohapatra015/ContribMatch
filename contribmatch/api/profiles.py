from contextlib import nullcontext

from fastapi import APIRouter, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from contribmatch.database import connect
from contribmatch.models.schemas import ProfileInput, ProfileResponse
from contribmatch.services.github_client import GitHubClient, GitHubError, GitHubRateLimitError
from contribmatch.services.profile import github_signals, save_profile, get_profile
from contribmatch.sessions import session_id

router = APIRouter()


@router.post('/profiles', response_model=ProfileResponse)
async def create_profile(payload: ProfileInput, request: Request, global_only: bool = False):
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
                    row = db.execute('SELECT id FROM developer_profiles WHERE github_username=? COLLATE NOCASE AND owner_session_id=?',
                                     (payload.github_username,session_id(request))).fetchone()
                    if row is None:
                        return None
                    try:
                        return get_profile(db,row[0],owner_session_id=session_id(request))
                    except LookupError:
                        return None  # Session may have been reset during the fetch.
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
    if global_only:
        warnings.append('Profile saved without a new local search embedding. Use global matches.')

    def store():
        db = connect(request.app.state.settings.database_path)
        try:
            encoder = None if global_only else request.app.state.encoder
            lock = nullcontext() if global_only else request.app.state.search_lock
            with lock:
                try:
                    result = save_profile(db, encoder, signals=signals,
                                        manual_skills=payload.manual_skills,
                                        experience_level=payload.experience_level,
                                        owner_session_id=session_id(request))
                    result['warnings'] = warnings
                    return result
                except (OSError, RuntimeError, ValueError):
                    raise HTTPException(503, 'Profile model unavailable; install and cache embeddings first') from None
        finally:
            db.close()

    return await run_in_threadpool(store)


@router.post('/session/reset',status_code=204)
async def reset_session(request: Request):
    await run_in_threadpool(request.app.state.sessions.reset,session_id(request))
    return Response(status_code=204)
