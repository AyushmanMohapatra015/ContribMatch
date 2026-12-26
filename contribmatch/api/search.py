import asyncio
import json
import math
import time
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from contribmatch.database import connect
from contribmatch.services.contribution_brief import availability, build_brief, identify_workflow, repository_availability
from contribmatch.services.github_client import GitHubClient, GitHubError, GitHubRateLimitError
from contribmatch.services.issue_activity import blocking_dependencies, issue_activity
from starlette.concurrency import run_in_threadpool
from contribmatch.models.schemas import SearchResponse, SearchResult
from contribmatch.services.search import SearchService
from contribmatch.services.filters import IssueFilters, discovery_filters, freshness

router = APIRouter()
LIVE_CHECK_TIMEOUT = 8
LIVE_ISSUE_TIMEOUT = 4
LIVE_BLOCKERS_TIMEOUT = 2
LIVE_TIMELINE_TIMEOUT = 3
LIVE_GUIDE_TIMEOUT = 1
LIVE_REPOSITORY_TIMEOUT = 1
LIVE_CONTEXT_TIMEOUT = 2


@router.get('/workshops')
def workshops(request: Request):
    db = connect(request.app.state.settings.database_path)
    try:
        rows = db.execute("""SELECT DISTINCT r.full_name, r.language FROM repositories r
            JOIN issues i ON i.repo_id=r.id WHERE i.state='open' AND i.is_pull_request=0
            ORDER BY r.full_name COLLATE NOCASE""").fetchall()
    finally:
        db.close()
    tracks = {
        'Python tools and testing': ['pytest-dev/pytest', 'astral-sh/ruff', 'pallets/click'],
        'Web APIs and HTTP': ['fastapi/fastapi', 'pallets/flask', 'encode/httpx', 'psf/requests',
                              'gin-gonic/gin', 'dotnet/aspnetcore', 'spring-projects/spring-boot'],
        'Editors and developer tools': ['microsoft/vscode', 'vitejs/vite', 'microsoft/TypeScript',
                                        'rust-lang/rust-analyzer'],
    }
    available = {row['full_name'].lower(): row['full_name'] for row in rows}
    collections = {}
    for name, repos in tracks.items():
        members = [available[repo.lower()] for repo in repos if repo.lower() in available]
        if members:
            collections[name] = members
    for row in rows:
        if row['language']:
            collections.setdefault(f"{row['language']} projects", []).append(row['full_name'])
    return {'collections': collections, 'repositories': list(available.values())}


@router.get('/search/global')
async def global_search(request: Request, q: str = Query(min_length=1, max_length=256),
                        page: int = Query(1, ge=1, le=100),
                        language: str = Query('', max_length=60, pattern=r'^[\w .+#-]*$'),
                        max_age_days: int | None = Query(None, ge=1, le=365),
                        unassigned_only: bool = False, good_first_issue_only: bool = False):
    if not q.strip():
        raise HTTPException(422, 'Enter a GitHub search term.')
    return await public_candidates(q, page, language, max_age_days, unassigned_only, good_first_issue_only,
                                   cooldown=request.app.state.github_search_cooldown)


def _search_rate_limited(retry_after: float) -> HTTPException:
    seconds = max(1, math.ceil(retry_after))
    return HTTPException(503, f'GitHub rate limit reached; retry after {seconds} seconds. Try local search meanwhile.',
                         headers={'Retry-After': str(seconds)})


async def public_candidates(q, page, language, max_age_days, unassigned_only, good_first_issue_only,
                            *, per_page=10, cooldown=None):
    terms = ['is:issue', 'is:open', 'archived:false', q.strip()]
    if language.strip():
        terms.append(f'language:"{language.strip()}"')
    since = datetime.now(timezone.utc) - timedelta(days=max_age_days) if max_age_days else None
    if since is not None:
        terms.append(f'updated:>={since.date()}')
    if unassigned_only:
        terms.append('no:assignee')
    if good_first_issue_only:
        terms.append('label:"good first issue"')
    if cooldown is not None and (remaining := cooldown.remaining()) > 0:
        raise _search_rate_limited(remaining)
    try:
        async with GitHubClient(token='', max_retries=0) as client:
            return await client.search_public_issues(' '.join(terms), page, per_page, updated_since=since,
                                                     unassigned_only=unassigned_only,
                                                     good_first_issue_only=good_first_issue_only)
    except GitHubRateLimitError as exc:
        retry_after = exc.retry_after
        if cooldown is not None:
            cooldown.block(retry_after)
            retry_after = cooldown.remaining()
        raise _search_rate_limited(retry_after) from None
    except (GitHubError, ValueError):
        raise HTTPException(502, 'GitHub search failed. Simplify your query or try local search.') from None


@router.get('/search/global/start')
async def global_start(repo: str = Query(max_length=200, pattern=r'^[\w.-]+/[\w.-]+$'),
                       number: int = Query(gt=0, le=2**53-1),
                       github_id: int = Query(gt=0, le=2**53-1)):
    return await check_issue(repo, number, github_id)


@router.get('/search/{issue_id}/start')
async def start_issue(request: Request, issue_id: int):
    def lookup():
        db = connect(request.app.state.settings.database_path)
        try:
            return db.execute('''SELECT r.full_name,i.number,i.github_id FROM issues i
                JOIN repositories r ON r.id=i.repo_id
                WHERE i.id=? AND i.is_pull_request=0''', (issue_id,)).fetchone()
        finally:
            db.close()

    if not 0 < issue_id < 2**63:
        raise HTTPException(404, 'Issue not found')
    row = await run_in_threadpool(lookup)
    if row is None:
        raise HTTPException(404, 'Issue not found')
    return await check_issue(row['full_name'], row['number'], row['github_id'])


async def check_issue(repo, number, github_id):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + LIVE_CHECK_TIMEOUT
    clock_resolution = max(0.0, float(getattr(loop, '_clock_resolution', 0.0)))
    exhausted = False

    def stage_budget(cap: float) -> tuple[float, bool]:
        nonlocal exhausted
        if exhausted:
            return 0.0, True
        remaining = deadline - loop.time()
        if not (remaining > 0):
            exhausted = True
            return 0.0, True
        if not (cap > 0):
            return 0.0, False
        if remaining <= cap:
            return remaining, True
        return cap, False

    async with GitHubClient(token='', max_retries=0, max_wait=0) as client:
        budget, _ = stage_budget(LIVE_ISSUE_TIMEOUT)
        if budget <= 0:
            raise HTTPException(504, 'GitHub took too long to refresh the issue. Check it directly.')
        try:
            async with asyncio.timeout(budget):
                issue = await client.get_issue(repo, number)
        except GitHubRateLimitError as exc:
            raise HTTPException(503, 'GitHub request limit reached. Check the issue directly.',
                                headers={'Retry-After': str(max(1, math.ceil(exc.retry_after)))}) from None
        except TimeoutError:
            raise HTTPException(504, 'GitHub took too long to refresh the issue. Check it directly.') from None
        except (GitHubError, ValueError):
            raise HTTPException(502, 'Could not refresh this issue. Check GitHub directly.') from None
        expected_url = f'https://github.com/{repo}/issues/{number}'
        if (type(issue.get('id')) is not int or issue['id'] != github_id
                or type(issue.get('number')) is not int or issue['number'] != number
                or not isinstance(issue.get('html_url'), str)
                or issue['html_url'].casefold() != expected_url.casefold()
                or issue.get('state') not in ('open', 'closed')
                or not isinstance(issue.get('assignees'), list) or 'pull_request' in issue):
            raise HTTPException(502, 'Could not verify the requested issue. It may have moved; check GitHub directly.')
        checked_at = datetime.now(timezone.utc).isoformat()
        events, complete = None, False
        dependencies, dependency_page_complete = None, False
        if issue['state'] == 'open':
            budget, hits_deadline = stage_budget(LIVE_BLOCKERS_TIMEOUT)
            if budget > 0:
                try:
                    async with asyncio.timeout(budget):
                        dependencies, dependency_page_complete = await client.issue_blockers(repo, number)
                except TimeoutError:
                    if hits_deadline:
                        exhausted = True
                except GitHubError:
                    pass
            budget, hits_deadline = stage_budget(LIVE_TIMELINE_TIMEOUT)
            if budget > 0:
                try:
                    events, complete = await client.issue_timeline(repo, number, timeout=budget)
                except TimeoutError:
                    if hits_deadline:
                        exhausted = True
                except GitHubError:
                    pass
                else:
                    if hits_deadline and not complete and deadline - loop.time() <= clock_resolution:
                        exhausted = True
        activity = issue_activity(issue.get('updated_at'), events, complete, repo=repo, number=number)
        dependencies = blocking_dependencies(dependencies, dependency_page_complete, issue_open=issue['state'] == 'open')
        workflow = identify_workflow(issue)
        status = availability(issue, activity, dependencies)
        if status == 'no_conflict_observed':
            metadata = None
            budget, hits_deadline = stage_budget(LIVE_REPOSITORY_TIMEOUT)
            if budget > 0:
                try:
                    async with asyncio.timeout(budget):
                        metadata = await client.get_repository(repo)
                except TimeoutError:
                    if hits_deadline:
                        exhausted = True
                except GitHubError:
                    pass
            status = repository_availability(metadata, repo)
        guide = None
        budget, hits_deadline = stage_budget(LIVE_GUIDE_TIMEOUT)
        if budget > 0:
            try:
                async with asyncio.timeout(budget):
                    guide = await client.contribution_guide_url(repo)
            except TimeoutError:
                if hits_deadline:
                    exhausted = True
            except GitHubError:
                pass
        root = None
        if workflow != 'unknown' and status == 'no_conflict_observed':
            budget, _ = stage_budget(LIVE_CONTEXT_TIMEOUT)
            if budget > 0:
                try:
                    async with asyncio.timeout(budget):
                        root = await client.get_repo_context(repo)
                except (GitHubError, TimeoutError):
                    pass
    return {'state': issue['state'], 'checked_at': checked_at, 'assignees': len(issue['assignees']), 'guide': guide,
            'activity': activity, 'brief': build_brief(repo, number, workflow, status, activity, dependencies, guide, root)}


@router.get('/search', response_model=SearchResponse)
def search(request: Request, q: str = Query(min_length=1, max_length=2000),
           limit: int = Query(default=10, ge=1, le=100),
           mode: Literal['hybrid', 'semantic', 'keyword'] = 'hybrid',
           state: Literal['open'] = 'open', offset: int = Query(default=0, ge=0, le=999),
           filters: IssueFilters = Depends(discovery_filters)):
    if not q.strip():
        raise HTTPException(422, 'Query must contain non-whitespace characters')
    start = time.perf_counter()
    db = connect(request.app.state.settings.database_path)
    try:
        service = SearchService(db, request.app.state.encoder, encoder_lock=request.app.state.search_lock)
        try:
            rows = service.search(q, limit=min(limit+1,1000-offset), candidate_k=1000,
                                  mode=mode, filters=filters, offset=offset)
        except (OSError, RuntimeError, ValueError):
            raise HTTPException(503, 'Search model unavailable or index incompatible; verify model cache and reindex') from None
        latest = db.execute('SELECT max(indexed_at) FROM repositories').fetchone()[0]
        has_more = len(rows) > limit
        results = [SearchResult(issue_id=row['id'], repo=row['repository'], number=row['number'],
                               title=row['title'], snippet=(row['body'] or '')[:300],
                               labels=json.loads(row['labels'] or '[]'), match_score=row['rrf_score'],
                               match_method={'hybrid': 'hybrid_rrf', 'semantic': 'semantic_rrf',
                                             'keyword': 'keyword_rrf'}[row['retrieval_mode']],
                               html_url=row['html_url'], updated_at=row['updated_at'],
                               indexed_at=row['indexed_at'], language=row['language'],
                               assignee_count=len(json.loads(row['assignees'] or '[]')),
                               freshness_bucket=freshness(row['updated_at'])) for row in rows[:limit]]
        return SearchResponse(query=q, results=results, total_results=len(results),
                              search_time_ms=round((time.perf_counter()-start)*1000, 3),
                              index_updated_at=latest, offset=offset, has_more=has_more)
    finally:
        db.close()
