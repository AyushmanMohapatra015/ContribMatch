"""Private contribution progress and on-demand GitHub status."""
import asyncio
from contextlib import AsyncExitStack, closing
from datetime import UTC, datetime
import math
import re
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, StringConstraints, field_validator
from starlette.concurrency import run_in_threadpool

from contribmatch.database import connect
from contribmatch.services.github_client import GitHubClient, GitHubError, GitHubNotFoundError, GitHubRateLimitError
from contribmatch.sessions import session_id

router = APIRouter(prefix='/contributions')
MAX_CONTRIBUTIONS = 50
MAX_VERIFIED_EXPORT_ENTRIES = 5
GITHUB_STATUS_TIMEOUT = 8
GITHUB_LINK = re.compile(
    r'https://github\.com/([a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?)/'
    r'([a-z0-9_.-]{1,100})/(issues|pull)/([1-9][0-9]{0,18})/?(?:[?#]\S*)?',
    re.IGNORECASE | re.ASCII,
)
Progress = Literal['saved', 'in_progress', 'submitted']
STATUS_LABELS = {'saved': 'Saved', 'in_progress': 'In progress', 'submitted': 'Submitted'}
EntryId = Annotated[str, StringConstraints(pattern=r'^[0-9a-f]{32}$')]


class ContributionUpdate(BaseModel):
    url: str = Field(max_length=2048)
    status: Progress

    @field_validator('url')
    @classmethod
    def normalize_link(cls, value: str) -> str:
        match = GITHUB_LINK.fullmatch(value.strip())
        if match is None or match[2] in ('.', '..'):
            raise ValueError('Use a GitHub issue or pull request URL')
        owner, repo, kind, number = match.groups()
        return f'https://github.com/{owner}/{repo}/{kind.lower()}/{number}'


class Contribution(ContributionUpdate):
    id: str
    updated_at: datetime
    source: Literal['self_reported'] = 'self_reported'
    next_step: str = ''
    submission_url: str | None = None


class NextStepUpdate(BaseModel):
    next_step: str = Field(max_length=1000)


class SubmissionUpdate(BaseModel):
    submission_url: str | None = Field(max_length=2048)

    @field_validator('submission_url')
    @classmethod
    def normalize_submission(cls, value: str | None) -> str | None:
        if value is None:
            return None
        url = ContributionUpdate.normalize_link(value)
        if GITHUB_LINK.fullmatch(url)[3] != 'pull':
            raise ValueError('Use a GitHub pull request URL')
        return url


class ShortlistExport(BaseModel):
    entry_ids: list[EntryId] = Field(min_length=1, max_length=MAX_CONTRIBUTIONS)
    include_github_status: bool = False
    include_next_steps: bool = False
    include_submission_links: bool = False
    include_submission_status: bool = False


class GitHubStatus(BaseModel):
    kind: Literal['issue', 'pull_request']
    state: Literal['open', 'closed', 'draft', 'merged', 'unavailable']
    url: str
    checked_at: datetime
    source: Literal['github'] = 'github'


class ContributionStatus(BaseModel):
    contribution: Contribution
    github: GitHubStatus


class ShortlistStatusRequest(BaseModel):
    entry_ids: list[EntryId] = Field(min_length=1, max_length=MAX_VERIFIED_EXPORT_ENTRIES)
    target: Literal['saved', 'submission'] = 'saved'


class ShortlistStatus(BaseModel):
    contribution: Contribution
    github: GitHubStatus | None = None
    error: Literal['timeout', 'rate_limited', 'github_unavailable', 'no_submission'] | None = None
    retry_after_seconds: int | None = None


def _owned_contribution(path, owner, entry_id):
    with closing(connect(path)) as db:
        row = db.execute('SELECT id, url, status, updated_at, next_step, submission_url FROM contributions WHERE owner_session_id=? AND id=?',
                         (owner, entry_id)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail='Contribution not found')
    return Contribution.model_validate(dict(row))


def _github_state(data, url, number, kind):
    if kind == 'issue' and 'pull_request' in data:
        return 'unavailable'
    state, result_url = data.get('state'), data.get('html_url')
    if (state not in ('open', 'closed') or type(data.get('number')) is not int or data['number'] != number
            or not isinstance(result_url, str) or result_url.casefold() != url.casefold()):
        raise GitHubError('Unexpected issue or pull request response')
    if kind == 'pull_request':
        merged, draft = data.get('merged'), data.get('draft')
        if type(merged) is not bool or (state == 'open' and (merged or type(draft) is not bool)):
            raise GitHubError('Unexpected pull request status')
        if merged:
            return 'merged'
        if state == 'open' and draft:
            return 'draft'
    return state


async def _read_github_status(client: GitHubClient, entry: Contribution) -> GitHubStatus:
    owner, repo, resource, number_text = GITHUB_LINK.fullmatch(entry.url).groups()
    number = int(number_text)
    kind = 'issue' if resource == 'issues' else 'pull_request'
    read = client.get_issue if kind == 'issue' else client.get_pull_request
    try:
        data = await read(f'{owner}/{repo}', number)
        state = _github_state(data, entry.url, number, kind)
    except GitHubNotFoundError:
        state = 'unavailable'
    return GitHubStatus(kind=kind, state=state, url=entry.url, checked_at=datetime.now(UTC))


async def _shortlist_status(
    entries: list[Contribution], *, target: Literal['saved', 'submission'] = 'saved',
    client: GitHubClient | None = None, deadline: float | None = None,
) -> list[ShortlistStatus]:
    results = {entry.id: ShortlistStatus(contribution=entry, error='no_submission')
               for entry in entries if target == 'submission' and entry.submission_url is None}
    pending_error = 'timeout'
    retry_after = None
    deadline = deadline if deadline is not None else asyncio.get_running_loop().time() + GITHUB_STATUS_TIMEOUT
    try:
        async with asyncio.timeout_at(deadline), AsyncExitStack() as stack:
            if client is None:
                client = await stack.enter_async_context(GitHubClient(token='', max_retries=0, max_wait=0))
            for entry in entries:
                if entry.id in results:
                    continue
                if asyncio.get_running_loop().time() >= deadline:
                    break
                linked = entry.model_copy(update={'url': entry.submission_url}) if target == 'submission' else entry
                try:
                    github = await _read_github_status(client, linked)
                except GitHubRateLimitError as exc:
                    pending_error = 'rate_limited'
                    retry_after = max(1, math.ceil(exc.retry_after))
                    break
                except GitHubError:
                    results[entry.id] = ShortlistStatus(contribution=entry, error='github_unavailable')
                else:
                    results[entry.id] = ShortlistStatus(contribution=entry, github=github)
    except TimeoutError:
        pass
    return [results.get(entry.id) or ShortlistStatus(
        contribution=entry, error=pending_error, retry_after_seconds=retry_after,
    ) for entry in entries]


async def _shortlist_evidence(
    entries: list[Contribution], *, target: Literal['saved', 'submission'] = 'saved',
    client: GitHubClient | None = None, deadline: float | None = None,
) -> dict[str, str]:
    messages = {
        'timeout': 'GitHub status was not checked within the export time limit.',
        'rate_limited': 'GitHub status was not verified due to rate limiting.',
        'github_unavailable': 'GitHub status could not be verified.',
        'no_submission': 'No linked PR was supplied.',
    }
    evidence = {}
    for result in await _shortlist_status(entries, target=target, client=client, deadline=deadline):
        if result.github is None:
            evidence[result.contribution.id] = messages[result.error]
            continue
        github = result.github
        checked = github.checked_at.strftime('%Y-%m-%d %H:%M UTC')
        evidence[result.contribution.id] = (
            f'GitHub status was unavailable when checked at {checked}.' if github.state == 'unavailable'
            else f'GitHub reports {github.state} (checked at {checked}).'
        )
    return evidence


def _session_contributions(request: Request) -> list[Contribution]:
    with closing(connect(request.app.state.settings.database_path)) as db:
        rows = db.execute(
            'SELECT id, url, status, updated_at, next_step, submission_url FROM contributions '
            'WHERE owner_session_id=? ORDER BY updated_at DESC, id',
            (session_id(request),),
        ).fetchall()
    return [Contribution.model_validate(dict(row)) for row in rows]


@router.get('')
def list_contributions(request: Request) -> list[Contribution]:
    return _session_contributions(request)


def _selected_contributions(request: Request, entry_ids: list[str]) -> list[Contribution]:
    entries = {entry.id: entry for entry in _session_contributions(request)}
    try:
        return [entries[entry_id] for entry_id in dict.fromkeys(entry_ids)]
    except KeyError:
        raise HTTPException(status_code=404, detail='Contribution not found') from None


@router.post('/status')
async def check_shortlist_status(request: Request, payload: ShortlistStatusRequest) -> list[ShortlistStatus]:
    selected = await run_in_threadpool(_selected_contributions, request, payload.entry_ids)
    return await _shortlist_status(selected, target=payload.target)


@router.post('/export', response_class=PlainTextResponse)
async def export_shortlist(request: Request, payload: ShortlistExport) -> str:
    selected = await run_in_threadpool(_selected_contributions, request, payload.entry_ids)

    evidence = {}
    submission_evidence = {}
    lines = ['My contribution shortlist', 'Progress is self-reported.']
    lookup_count = (len(selected) if payload.include_github_status else 0)
    if payload.include_submission_status:
        lookup_count += sum(entry.submission_url is not None for entry in selected)
    if lookup_count > MAX_VERIFIED_EXPORT_ENTRIES:
        raise HTTPException(422, f'Select at most {MAX_VERIFIED_EXPORT_ENTRIES} GitHub links to verify across saved items and linked PRs.')
    if payload.include_github_status or payload.include_submission_status:
        deadline = asyncio.get_running_loop().time() + GITHUB_STATUS_TIMEOUT
        async with GitHubClient(token='', max_retries=0, max_wait=0) as client:
            if payload.include_github_status:
                evidence = await _shortlist_evidence(selected, client=client, deadline=deadline)
            if payload.include_submission_status:
                submission_evidence = await _shortlist_evidence(
                    selected, target='submission', client=client, deadline=deadline,
                )
    if payload.include_github_status:
        lines.append('GitHub status describes the linked item.')
    if payload.include_submission_status:
        lines.append('Linked PR associations are self-reported. PR status comes from GitHub when verified.')
    lines.append('')
    for entry in selected:
        lines.append(f'- {STATUS_LABELS[entry.status]} | {entry.url}')
        if (payload.include_submission_links or payload.include_submission_status) and entry.submission_url:
            lines.append(f'  Linked PR (self-reported) | {entry.submission_url}')
        if payload.include_submission_status:
            lines.append(f'  Linked PR status | {submission_evidence[entry.id]}')
        if payload.include_next_steps and entry.next_step:
            lines.append('  Next step (self-reported)')
            lines.extend('    ' + line for line in entry.next_step.splitlines())
        if entry.id in evidence:
            lines.append(f'  {evidence[entry.id]}')
    return '\n'.join(lines) + '\n'


@router.get('/{entry_id}/status')
async def check_contribution_status(request: Request, entry_id: EntryId) -> ContributionStatus:
    entry = await run_in_threadpool(_owned_contribution, request.app.state.settings.database_path,
                                   session_id(request), entry_id)
    try:
        async with asyncio.timeout(GITHUB_STATUS_TIMEOUT), GitHubClient(token='', max_retries=0) as client:
            github = await _read_github_status(client, entry)
    except GitHubRateLimitError as exc:
        raise HTTPException(503, str(exc), headers={'Retry-After': str(max(1, math.ceil(exc.retry_after)))}) from None
    except (GitHubError, TimeoutError):
        raise HTTPException(502, 'Could not verify the current status. Check the saved link on GitHub.') from None

    return ContributionStatus(contribution=entry, github=github)


@router.post('')
def record_contribution(request: Request, payload: ContributionUpdate) -> Contribution:
    owner = session_id(request)
    with closing(connect(request.app.state.settings.database_path)) as db, db:
        # Serialize creation so parallel requests cannot exceed the session limit.
        db.execute('BEGIN IMMEDIATE')
        existing = db.execute(
            'SELECT id, url, status, updated_at, next_step, submission_url FROM contributions WHERE owner_session_id=? AND url=?',
            (owner, payload.url),
        ).fetchone()
        updated_at = datetime.now(UTC).isoformat()
        if existing:
            if existing['status'] == payload.status:
                return Contribution.model_validate(dict(existing))
            row = db.execute(
                'UPDATE contributions SET status=?, updated_at=? WHERE owner_session_id=? AND id=? '
                'RETURNING id, url, status, updated_at, next_step, submission_url',
                (payload.status, updated_at, owner, existing['id']),
            ).fetchone()
        else:
            count = db.execute(
                'SELECT count(*) FROM contributions WHERE owner_session_id=?', (owner,),
            ).fetchone()[0]
            if count >= MAX_CONTRIBUTIONS:
                raise HTTPException(status_code=409, detail='Remove an entry before saving another contribution')
            row = db.execute(
                'INSERT INTO contributions (id, owner_session_id, url, status, updated_at) '
                'SELECT ?, id, ?, ?, ? FROM sessions WHERE id=? RETURNING id, url, status, updated_at, next_step, submission_url',
                (uuid4().hex, payload.url, payload.status, updated_at, owner),
            ).fetchone()
            if row is None:
                raise HTTPException(status_code=409, detail='Session ended while saving this contribution')
        return Contribution.model_validate(dict(row))


@router.put('/{entry_id}/next-step')
def update_next_step(request: Request, entry_id: EntryId, payload: NextStepUpdate) -> Contribution:
    with closing(connect(request.app.state.settings.database_path)) as db, db:
        row = db.execute(
            'UPDATE contributions SET next_step=?, updated_at=? WHERE owner_session_id=? AND id=? '
            'RETURNING id, url, status, updated_at, next_step, submission_url',
            (payload.next_step.strip(), datetime.now(UTC).isoformat(), session_id(request), entry_id),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail='Contribution not found')
    return Contribution.model_validate(dict(row))


@router.put('/{entry_id}/submission')
def update_submission(request: Request, entry_id: EntryId, payload: SubmissionUpdate) -> Contribution:
    with closing(connect(request.app.state.settings.database_path)) as db, db:
        row = db.execute(
            'UPDATE contributions SET submission_url=?, updated_at=? WHERE owner_session_id=? AND id=? '
            'RETURNING id, url, status, updated_at, next_step, submission_url',
            (payload.submission_url, datetime.now(UTC).isoformat(), session_id(request), entry_id),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail='Contribution not found')
    return Contribution.model_validate(dict(row))


@router.delete('/{entry_id}', status_code=204)
def delete_contribution(request: Request, entry_id: str) -> Response:
    with closing(connect(request.app.state.settings.database_path)) as db, db:
        deleted = db.execute(
            'DELETE FROM contributions WHERE owner_session_id=? AND id=?',
            (session_id(request), entry_id),
        )
        if deleted.rowcount == 0:
            raise HTTPException(status_code=404, detail='Contribution not found')
    return Response(status_code=204)
