"""Private, self-reported progress on GitHub issues and pull requests."""
from contextlib import closing
from datetime import UTC, datetime
import re
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, StringConstraints, field_validator

from contribmatch.database import connect
from contribmatch.sessions import session_id

router = APIRouter(prefix='/contributions')
MAX_CONTRIBUTIONS = 50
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
def export_shortlist(request: Request, payload: ShortlistExport) -> str:
    entries = {entry.id: entry for entry in _session_contributions(request)}
    lines = ['My contribution shortlist', 'Progress is self-reported.', '']
    for entry_id in dict.fromkeys(payload.entry_ids):
        entry = entries.get(entry_id)
        if entry is None:
            raise HTTPException(status_code=404, detail='Contribution not found')
        lines.append(f'- {STATUS_LABELS[entry.status]} | {entry.url}')
    return '\n'.join(lines) + '\n'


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
