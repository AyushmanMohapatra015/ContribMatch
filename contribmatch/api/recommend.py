from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from starlette.concurrency import run_in_threadpool

from contribmatch.api.search import public_candidates
from contribmatch.services.global_matches import LANGUAGES, discovery_terms, rank_public
from contribmatch.services.profile import get_profile
from contribmatch.services.repository_health import apply_repository_health

from contribmatch.database import connect
from contribmatch.models.schemas import RecommendationResponse
from contribmatch.services.recommend import recommend
from contribmatch.sessions import session_id
from contribmatch.services.filters import IssueFilters, discovery_filters

router = APIRouter()


@router.get('/recommend/{profile_id}/global')
async def global_recommendations(request: Request, profile_id: int = Path(gt=0, lt=2**63),
                                 language: str = Query('', max_length=60, pattern=r'^[\w .+#-]*$'),
                                 max_age_days: int | None = Query(None, ge=1, le=365),
                                 unassigned_only: bool = False, good_first_issue_only: bool = False):
    state = request.app.state

    def read_profile():
        db = connect(state.settings.database_path)
        try:
            return get_profile(db, profile_id, owner_session_id=session_id(request))
        except LookupError:
            raise HTTPException(404, 'Profile not found') from None
        finally:
            db.close()

    profile = await run_in_threadpool(read_profile)
    language, topic = discovery_terms(profile, language.strip(), good_first_issue_only)
    def rank(items):
        with state.search_lock:
            try:
                return rank_public(profile, items, state.encoder, language)
            except (OSError, ValueError, RuntimeError):
                raise HTTPException(503, 'Local ranking unavailable. Try Global GitHub search.') from None

    async def fetch(search_topic):
        async def load():
            return await public_candidates(search_topic, 1, language, max_age_days, unassigned_only,
                                           good_first_issue_only, per_page=30)

        if not language or language in LANGUAGES.values():
            key = (search_topic, language, max_age_days, unassigned_only, good_first_issue_only)
            data = await state.candidate_cache.get(key, load, cache_if=lambda result: not result['incomplete'])
        else:
            data = await load()
        return await run_in_threadpool(rank, data['results']), data['incomplete']

    ranked, incomplete = await fetch(topic)
    # Only relax the inferred topic. Never retry failed or partial GitHub searches.
    if not ranked and not incomplete and topic and (language or good_first_issue_only):
        topic = ''
        ranked, incomplete = await fetch(topic)
    return {'recommendations': await apply_repository_health(ranked, cache=state.repository_health_cache),
            'language': language,
            'topic': topic, 'incomplete': incomplete}


@router.get('/recommend/{profile_id}', response_model=RecommendationResponse)
def recommendations(request: Request, profile_id: int = Path(gt=0),
                    limit: int = Query(default=10, ge=1, le=50),
                    offset: int = Query(default=0, ge=0, le=49),
                    filters: IssueFilters = Depends(discovery_filters)):
    db = connect(request.app.state.settings.database_path)
    try:
        with request.app.state.search_lock:
            try:
                return recommend(db, request.app.state.encoder, profile_id, limit,
                                 owner_session_id=session_id(request), filters=filters, offset=offset)
            except LookupError:
                raise HTTPException(404, 'Profile not found') from None
            except ValueError:
                raise HTTPException(503, 'Profile/index embeddings incompatible; reindex and recreate profile') from None
    finally:
        db.close()
