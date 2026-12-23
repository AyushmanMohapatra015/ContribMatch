"""Private contribution progress and on-demand GitHub status."""
import asyncio
from contextlib import closing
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


class ShortlistExport(BaseModel):
    entry_ids: list[EntryId] = Field(min_length=1, max_length=MAX_CONTRIBUTIONS)
    include_github_status: bool = False


class GitHubStatus(BaseModel):
    kind: Literal['issue', 'pull_request']
    state: Literal['open', 'closed', 'draft', 'merged', 'unavailable']
    url: str
    checked_at: datetime
    source: Literal['github'] = 'github'


class ContributionStatus(BaseModel):
    contribution: Contribution
    github: GitHubStatus


def _owned_contribution(path, owner, entry_id):
    with closing(connect(path)) as db:
        row = db.execute('SELECT id, url, status, updated_at FROM contributions WHERE owner_session_id=? AND id=?',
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


async def _shortlist_evidence(entries: list[Contribution]) -> dict[str, str]:
    evidence = {}
    pending_note = 'GitHub status was not checked within the export time limit.'
    try:
        async with asyncio.timeout(GITHUB_STATUS_TIMEOUT), GitHubClient(token='', max_retries=0, max_wait=0) as client:
            for entry in entries:
                try:
                    github = await _read_github_status(client, entry)
                except GitHubRateLimitError:
                    pending_note = 'GitHub status was not verified due to rate limiting.'
                    break
                except GitHubError:
                    evidence[entry.id] = 'GitHub status could not be verified.'
                else:
                    checked = github.checked_at.strftime('%Y-%m-%d %H:%M UTC')
                    if github.state == 'unavailable':
                        evidence[entry.id] = f'GitHub status was unavailable when checked at {checked}.'
                    else:
                        evidence[entry.id] = f'GitHub reports {github.state} (checked at {checked}).'
    except TimeoutError:
        pass
    return {entry.id: evidence.get(entry.id, pending_note) for entry in entries}


def _session_contributions(request: Request) -> list[Contribution]:
    with closing(connect(request.app.state.settings.database_path)) as db:
        rows = db.execute(
            'SELECT id, url, status, updated_at FROM contributions '
            'WHERE owner_session_id=? ORDER BY updated_at DESC, id',
            (session_id(request),),
        ).fetchall()
    return [Contribution.model_validate(dict(row)) for row in rows]


@router.get('')
def list_contributions(request: Request) -> list[Contribution]:
    return _session_contributions(request)


@router.post('/export', response_class=PlainTextResponse)
async def export_shortlist(request: Request, payload: ShortlistExport) -> str:
    entries = {entry.id: entry for entry in await run_in_threadpool(_session_contributions, request)}
    selected = []
    for entry_id in dict.fromkeys(payload.entry_ids):
        entry = entries.get(entry_id)
        if entry is None:
            raise HTTPException(status_code=404, detail='Contribution not found')
        selected.append(entry)

    evidence = {}
    lines = ['My contribution shortlist', 'Progress is self-reported.']
    if payload.include_github_status:
        if len(selected) > MAX_VERIFIED_EXPORT_ENTRIES:
            raise HTTPException(422, f'Select at most {MAX_VERIFIED_EXPORT_ENTRIES} entries to include GitHub status.')
        evidence = await _shortlist_evidence(selected)
        lines.append('GitHub status describes the linked item.')
    lines.append('')
    for entry in selected:
        lines.append(f'- {STATUS_LABELS[entry.status]} | {entry.url}')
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
            'SELECT id, url, status, updated_at FROM contributions WHERE owner_session_id=? AND url=?',
            (owner, payload.url),
        ).fetchone()
        updated_at = datetime.now(UTC).isoformat()
        if existing:
            if existing['status'] == payload.status:
                return Contribution.model_validate(dict(existing))
            row = db.execute(
                'UPDATE contributions SET status=?, updated_at=? WHERE owner_session_id=? AND id=? '
                'RETURNING id, url, status, updated_at',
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
                'SELECT ?, id, ?, ?, ? FROM sessions WHERE id=? RETURNING id, url, status, updated_at',
                (uuid4().hex, payload.url, payload.status, updated_at, owner),
            ).fetchone()
            if row is None:
                raise HTTPException(status_code=409, detail='Session ended while saving this contribution')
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
