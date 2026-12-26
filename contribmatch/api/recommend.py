import asyncio
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from starlette.concurrency import run_in_threadpool

from contribmatch.api.search import public_candidates
from contribmatch.services.github_cache import GitHubCacheUnavailable
from contribmatch.services.global_matches import (
    LANGUAGES, discovery_terms, diversify_top_repositories, learning_terms, rank_public, secondary_language,
)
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
                                 unassigned_only: bool = False, good_first_issue_only: bool = False,
                                 learning_target: str | None = Query(None, min_length=1, max_length=60),
                                 order: Literal['diverse', 'score'] = 'diverse'):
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
    explicit_language = language.strip()
    if learning_target is not None:
        try:
            learning_target, language, topic = learning_terms(learning_target, explicit_language)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        alternative = ''
    else:
        language, topic = discovery_terms(profile, explicit_language, good_first_issue_only)
        alternative = secondary_language(profile, language, explicit_language)

    def rank(items):
        with state.search_lock:
            try:
                return rank_public(profile, items, state.encoder, language, learning_target=learning_target or '',
                                   allow_heuristic_fallback=True)
            except (OSError, ValueError, RuntimeError):
                raise HTTPException(503, 'Local ranking unavailable. Try Global GitHub search.') from None

    async def fetch(search_topic, search_language, page_size, *, beginner_only=good_first_issue_only):
        async def load():
            return await public_candidates(search_topic, 1, search_language, max_age_days,
                                           unassigned_only, beginner_only, per_page=page_size,
                                           cooldown=state.github_search_cooldown)

        if not search_language or search_language in LANGUAGES.values():
            key = (search_topic, search_language, max_age_days, unassigned_only, beginner_only, page_size)
            try:
                return await state.candidate_cache.get(key, load, cache_if=lambda result: not result['incomplete'])
            except GitHubCacheUnavailable:
                raise HTTPException(
                    503,
                    'GitHub discovery is busy; retry shortly or try local search meanwhile.',
                    headers={'Retry-After': '1'},
                ) from None
        return await load()

    async def fetch_optional(search_topic, search_language, page_size, *, beginner_only=good_first_issue_only):
        try:
            return await asyncio.wait_for(
                fetch(search_topic, search_language, page_size, beginner_only=beginner_only), timeout=5,
            )
        except TimeoutError:
            return None
        except HTTPException as exc:
            if exc.status_code not in (502, 503):
                raise
            return None

    primary = await fetch(topic, language, 30, beginner_only=bool(learning_target) or good_first_issue_only)
    items, incomplete = primary['results'], primary['incomplete']
    searches = [{'language': language, 'topic': topic}]
    if learning_target:
        searches[0]['good_first_issue_only'] = True
    if alternative and not incomplete:
        extra = await fetch_optional('', alternative, 10)
        if extra is None:
            incomplete = True
        else:
            # Reserve room for the alternate language before taking more primary hits.
            alternate_items = [dict(item, language=alternative) for item in extra['results']]
            items = items[:20] + alternate_items + items[20:]
            incomplete = extra['incomplete']
            searches.append({'language': alternative, 'topic': ''})
    ranked = await run_in_threadpool(rank, items)
    # Retry the primary language once if every completed query had no usable matches.
    can_broaden = not good_first_issue_only if learning_target else bool(topic and (language or good_first_issue_only))
    if not ranked and not incomplete and can_broaden:
        fallback_topic = topic if learning_target else ''
        fallback = await fetch_optional(fallback_topic, language, 30,
                                        beginner_only=False if learning_target else good_first_issue_only)
        if fallback is None:
            incomplete = True
        else:
            topic = fallback_topic
            ranked = await run_in_threadpool(rank, fallback['results'])
            incomplete = fallback['incomplete']
            query = {'language': language, 'topic': topic}
            if learning_target:
                query['good_first_issue_only'] = False
            searches.append(query)
    ranked = await apply_repository_health(ranked, cache=state.repository_health_cache)
    if order == 'diverse':
        ranked = diversify_top_repositories(ranked)
    result = {'recommendations': ranked, 'order': order, 'language': language, 'topic': topic,
              'incomplete': incomplete, 'discovery_queries': searches}
    if ranked:
        result['ranking_mode'] = 'semantic' if 'cosine' in ranked[0]['score_components'] else 'heuristic'
    if learning_target:
        result['learning_target'] = learning_target
    return result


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
