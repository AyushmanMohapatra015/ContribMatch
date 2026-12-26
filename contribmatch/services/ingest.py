"""Fetch, validate, and atomically persist GitHub issues per repository."""
import json
import re
import sqlite3
from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from contribmatch.services.github_client import GitHubClient


REPO_SEGMENT = r'(?!\.{1,2}(?:/|$))[A-Za-z0-9_.-]+'
REPO_PATTERN = re.compile(rf'{REPO_SEGMENT}/{REPO_SEGMENT}', re.ASCII)
ISSUE_URL_PATTERN = re.compile(
    rf'https://github\.com/(?P<repo>{REPO_SEGMENT}/{REPO_SEGMENT})/issues/(?P<number>[1-9]\d*)',
    re.ASCII,
)


class IngestionError(RuntimeError):
    """An invalid payload or unsafe ingestion operation."""


def validate_repo_name(value: object) -> str:
    if not isinstance(value, str) or not value.isascii() or REPO_PATTERN.fullmatch(value) is None:
        raise ValueError('Repository must be a valid ASCII owner/name')
    return value


def _canonical_issue_url(url: object, expected_repo: str, expected_number: int) -> str:
    if not isinstance(url, str) or not url.isascii():
        raise ValueError('Invalid canonical issue URL')
    match = ISSUE_URL_PATTERN.fullmatch(url)
    if match is None:
        raise ValueError('Invalid canonical issue URL')
    if match.group('repo').lower() != expected_repo.lower() or int(match.group('number')) != expected_number:
        raise ValueError('Issue URL does not match repository or number')
    return f'https://github.com/{expected_repo}/issues/{expected_number}'


def timestamp(value: str) -> str:
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('Timestamp must include a timezone')
    return parsed.astimezone(timezone.utc).isoformat(timespec='microseconds').replace('+00:00', 'Z')


class RepositoryPayload(BaseModel):
    model_config = ConfigDict(extra='ignore')
    id: int = Field(gt=0, strict=True)
    full_name: str = Field(min_length=3)
    description: str | None = None
    language: str | None = None
    topics: list[str] = Field(default_factory=list)
    stargazers_count: int = Field(default=0, ge=0)
    updated_at: str

    @field_validator('full_name')
    @classmethod
    def valid_name(cls, value):
        return validate_repo_name(value)

    @field_validator('updated_at')
    @classmethod
    def utc(cls, value):
        return timestamp(value)


class Label(BaseModel):
    name: str


class Assignee(BaseModel):
    login: str


class IssuePayload(BaseModel):
    model_config = ConfigDict(extra='ignore')
    id: int = Field(gt=0, strict=True)
    number: int = Field(gt=0, strict=True)
    title: str = Field(min_length=1)
    body: str | None = None
    state: str
    labels: list[Label] = Field(default_factory=list)
    assignees: list[Assignee] = Field(default_factory=list)
    comments: int = Field(default=0, ge=0)
    created_at: str
    updated_at: str
    closed_at: str | None = None
    html_url: str

    @field_validator('state')
    @classmethod
    def valid_state(cls, value):
        if value not in ('open', 'closed'):
            raise ValueError('Invalid issue state')
        return value

    @field_validator('created_at', 'updated_at', 'closed_at')
    @classmethod
    def utc(cls, value):
        return timestamp(value) if value else None

    @field_validator('html_url')
    @classmethod
    def valid_html_url(cls, value):
        if not value.isascii() or ISSUE_URL_PATTERN.fullmatch(value) is None:
            raise ValueError('Invalid canonical issue URL')
        return value

    @model_validator(mode='after')
    def url_matches_number(self):
        match = ISSUE_URL_PATTERN.fullmatch(self.html_url)
        if match is None or int(match.group('number')) != self.number:
            raise ValueError('Issue URL does not match issue number')
        return self


def validate_repository_identity(repository: object, *, expected_repo: str | None = None) -> RepositoryPayload:
    if expected_repo is not None:
        try:
            expected_repo = validate_repo_name(expected_repo)
        except ValueError:
            raise IngestionError('Invalid requested repository name') from None
    if not isinstance(repository, dict):
        raise IngestionError('Invalid GitHub payload; repository batch was not written')
    try:
        repo = RepositoryPayload.model_validate(repository)
    except (ValidationError, TypeError, ValueError):
        raise IngestionError('Invalid GitHub payload; repository batch was not written') from None
    if expected_repo is not None and repo.full_name.lower() != expected_repo.lower():
        raise IngestionError('Returned repository metadata does not match requested repository')
    return repo


def store_repository(db: sqlite3.Connection, repository: dict, issues: list[dict], *,
                     indexed_at: str | None = None, expected_repo: str | None = None) -> dict:
    """Validate the entire batch before writing; preserve stable local IDs.

    A malformed batch rolls back as a unit. PRs are defensively excluded here
    as well as in the client. Older issue snapshots never overwrite newer ones.
    """
    if db.in_transaction:
        raise IngestionError('Ingestion requires a connection without an active transaction')
    repo = validate_repository_identity(repository, expected_repo=expected_repo)
    if not isinstance(issues, list):
        raise IngestionError('Invalid GitHub payload; repository batch was not written')
    parsed = []
    for item in issues:
        if not isinstance(item, dict):
            raise IngestionError('Invalid GitHub payload; repository batch was not written')
        if 'pull_request' in item:
            continue
        try:
            issue = IssuePayload.model_validate(item)
            normalized_url = _canonical_issue_url(issue.html_url, repo.full_name, issue.number)
        except (ValidationError, TypeError, ValueError):
            raise IngestionError('Invalid GitHub payload; repository batch was not written') from None
        parsed.append(issue.model_copy(update={'html_url': normalized_url}))
    now = timestamp(indexed_at) if indexed_at else timestamp(datetime.now(timezone.utc).isoformat())
    # Reject conflicting identity mappings before duplicate selection and stale skipping.
    id_to_number = {}
    number_to_id = {}
    unique = {}
    for issue in parsed:
        if issue.id in id_to_number and id_to_number[issue.id] != issue.number:
            raise IngestionError('Conflicting issue identity mapping in repository batch')
        if issue.number in number_to_id and number_to_id[issue.number] != issue.id:
            raise IngestionError('Conflicting issue identity mapping in repository batch')
        id_to_number[issue.id] = issue.number
        number_to_id[issue.number] = issue.id
        # If duplicate snapshots occur, prefer the newest; ties prefer the last payload.
        previous = unique.get(issue.id)
        if previous is None or issue.updated_at >= previous.updated_at:
            unique[issue.id] = issue
    inserted = updated = unchanged = stale = 0
    owner, name = repo.full_name.split('/')
    with db:
        existing_by_name = db.execute(
            'SELECT github_id FROM repositories WHERE lower(full_name)=?',
            (repo.full_name.lower(),),
        ).fetchone()
        if existing_by_name is not None and existing_by_name['github_id'] != repo.id:
            raise IngestionError('Repository identity conflict; stored repository has a different GitHub ID')
        existing_by_id = db.execute(
            'SELECT full_name FROM repositories WHERE github_id=?',
            (repo.id,),
        ).fetchone()
        if existing_by_id is not None and existing_by_id['full_name'].lower() != repo.full_name.lower():
            raise IngestionError('Repository full_name changed; rename reconciliation is required')
        db.execute('''INSERT INTO repositories
          (github_id,owner,name,full_name,description,language,topics,stars,updated_at,indexed_at)
          VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(github_id) DO UPDATE SET
          owner=excluded.owner,name=excluded.name,full_name=excluded.full_name,
          description=excluded.description,language=excluded.language,topics=excluded.topics,
          stars=excluded.stars,updated_at=excluded.updated_at,indexed_at=excluded.indexed_at
          WHERE excluded.updated_at >= repositories.updated_at OR repositories.updated_at IS NULL''',
          (repo.id, owner, name, repo.full_name, repo.description, repo.language,
           json.dumps(sorted(set(repo.topics))), repo.stargazers_count, repo.updated_at, now))
        repo_id = db.execute('SELECT id FROM repositories WHERE github_id=?', (repo.id,)).fetchone()[0]
        for issue in unique.values():
            old = db.execute('SELECT * FROM issues WHERE github_id=?', (issue.id,)).fetchone()
            if old is not None and old['repo_id'] != repo_id:
                raise IngestionError('Issue repository changed; transfer reconciliation is required')
            if old is not None and old['number'] != issue.number:
                raise IngestionError('Conflicting issue identity for stored github_id')
            by_number = db.execute(
                'SELECT github_id FROM issues WHERE repo_id=? AND number=?',
                (repo_id, issue.number),
            ).fetchone()
            if by_number is not None and by_number['github_id'] != issue.id:
                raise IngestionError('Conflicting issue identity for stored issue number')
            if old is not None and old['updated_at'] > issue.updated_at:
                stale += 1
                continue
            values = {
                'github_id': issue.id, 'repo_id': repo_id, 'number': issue.number,
                'title': issue.title, 'body': issue.body, 'state': issue.state,
                'labels': json.dumps(sorted({label.name for label in issue.labels})),
                'assignees': json.dumps(sorted({assignee.login for assignee in issue.assignees})),
                'comments_count': issue.comments, 'created_at': issue.created_at,
                'updated_at': issue.updated_at, 'closed_at': issue.closed_at,
                'html_url': issue.html_url, 'is_pull_request': 0,
            }
            if old is not None and all(old[key] == value for key, value in values.items()):
                unchanged += 1
                continue
            columns = list(values) + ['indexed_at']
            assignments = ','.join(f'{key}=excluded.{key}' for key in columns if key != 'github_id')
            db.execute(f'''INSERT INTO issues({','.join(columns)})
              VALUES({','.join('?' for _ in columns)})
              ON CONFLICT(github_id) DO UPDATE SET {assignments}''', (*values.values(), now))
            if old is None:
                inserted += 1
            else:
                updated += 1
    return {'repo': repo.full_name, 'fetched_non_pr': len(parsed), 'unique': len(unique),
            'inserted': inserted, 'updated': updated, 'unchanged': unchanged, 'stale_skipped': stale}


async def ingest_repository(client: GitHubClient, db: sqlite3.Connection, repo: str, *,
                            limit: int = 500, since: str | None = None) -> dict:
    # No write lock or transaction is held across network requests.
    repo = validate_repo_name(repo)
    repository = await client.get_repository(repo)
    validate_repository_identity(repository, expected_repo=repo)
    issues = await client.get_issues(repo, limit=limit, since=since)
    return store_repository(db, repository, issues, expected_repo=repo)
