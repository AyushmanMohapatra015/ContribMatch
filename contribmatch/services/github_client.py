"""Read-only GitHub REST client with bounded retries and pagination."""
import asyncio
import base64
import binascii
import math
import os
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Awaitable, Callable
from urllib.parse import quote, unquote, urlsplit

import httpx

ROOT_ENTRY_LIMIT = 50
CONTEXT_MAX_BYTES = 4096
ROOT_ENTRY_TYPES = frozenset({'file', 'dir', 'link'})
_PERCENT_SEGMENT_RE = re.compile(r'(?:[^%]|%[0-9A-Fa-f]{2})+')


class GitHubError(RuntimeError):
    """A safe-to-display error; response bodies and credentials are omitted."""


class GitHubNotFoundError(GitHubError):
    pass


class GitHubRateLimitError(GitHubError):
    def __init__(self, retry_after: float):
        self.retry_after = retry_after
        super().__init__(f'GitHub rate limit reached; retry after {math.ceil(retry_after)} seconds')


class GitHubSearchCooldown:
    """Share the anonymous issue-search retry deadline within one worker."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.blocked_until = 0.0

    def remaining(self) -> float:
        return max(0.0, self.blocked_until - self.clock())

    def block(self, retry_after: float) -> None:
        self.blocked_until = max(self.blocked_until, self.clock() + max(1.0, retry_after))


def _component(value: str) -> str:
    if not re.fullmatch(r'[A-Za-z0-9_.-]+', value) or value in ('.', '..'):
        raise ValueError('Invalid GitHub owner, repository, or username')
    return value


def _repository(value: str) -> str:
    parts = value.split('/')
    if len(parts) != 2:
        raise ValueError('Repository must be owner/name')
    return '/'.join(_component(part) for part in parts)


def _has_disallowed_control(value: str) -> bool:
    return any(ord(char) < 32 or 0x7F <= ord(char) <= 0x9F or char in ('\u2028', '\u2029') for char in value)


def is_valid_root_entry_name(name: object) -> bool:
    return (isinstance(name, str) and bool(name) and '/' not in name and '\\' not in name
            and name not in ('.', '..') and not _has_disallowed_control(name))


def _validate_branch(branch: object) -> str:
    if (not isinstance(branch, str) or not branch or len(branch) > 255
            or '\\' in branch or _has_disallowed_control(branch)
            or branch.startswith('/') or branch.endswith('/')):
        raise GitHubError('GitHub returned an invalid default branch')
    if any(not part or part in ('.', '..') for part in branch.split('/')):
        raise GitHubError('GitHub returned an invalid default branch')
    return branch


def _decode_safe_segment(segment: str, *, allow_encoded_slash: bool) -> bool:
    if not segment or segment in ('.', '..') or _PERCENT_SEGMENT_RE.fullmatch(segment) is None:
        return False
    try:
        decoded = unquote(segment, errors='strict')
    except UnicodeDecodeError:
        return False
    if not decoded or '\\' in decoded or _has_disallowed_control(decoded):
        return False
    if not allow_encoded_slash:
        return '/' not in decoded and decoded not in ('.', '..')
    return all(part and part not in ('.', '..') for part in decoded.split('/'))


def _parse_canonical_github_url(url: object, repo: str, kind: str) -> list[str] | None:
    if (not isinstance(url, str) or not url or '?' in url or '#' in url
            or '\\' in url or _has_disallowed_control(url)
            or any(char.isspace() for char in url)):
        return None
    try:
        expected_repo = _repository(repo)
    except ValueError:
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if (parsed.scheme != 'https' or parsed.netloc != 'github.com'
            or parsed.query or parsed.fragment
            or not parsed.path.startswith('/') or parsed.path.endswith('/')):
        return None
    segments = parsed.path[1:].split('/')
    if any(not segment for segment in segments) or len(segments) < 4 or segments[2] != kind:
        return None
    try:
        url_repo = _repository(f'{segments[0]}/{segments[1]}')
    except ValueError:
        return None
    if url_repo.lower() != expected_repo.lower():
        return None
    return segments[3:]


def canonical_github_tree_url(url: object, repo: str) -> str | None:
    tail = _parse_canonical_github_url(url, repo, 'tree')
    if not tail or not all(_decode_safe_segment(segment, allow_encoded_slash=True) for segment in tail):
        return None
    return f"https://github.com/{_repository(repo)}/tree/{'/'.join(tail)}"


def canonical_github_blob_url(url: object, repo: str) -> str | None:
    tail = _parse_canonical_github_url(url, repo, 'blob')
    if not tail or len(tail) < 2:
        return None
    if not all(_decode_safe_segment(segment, allow_encoded_slash=True) for segment in tail[:-1]):
        return None
    if not _decode_safe_segment(tail[-1], allow_encoded_slash=False):
        return None
    return f"https://github.com/{_repository(repo)}/blob/{'/'.join(tail)}"


def context_target(repo: str, path: str) -> tuple[str, str]:
    """Only the root listing and conventional contribution guides are readable."""
    repo = _repository(repo)
    if len(repo) > 200 or path not in ('', 'CONTRIBUTING.md', '.github/CONTRIBUTING.md',
                                     'docs/CONTRIBUTING.md'):
        raise ValueError('Use owner/repo and a supported contribution-guide path or empty root path')
    return repo, path


class GitHubClient:
    def __init__(
        self, token: str | None = None, *, transport: httpx.AsyncBaseTransport | None = None,
        max_retries: int = 2, max_wait: float = 10,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.time,
    ):
        if max_retries < 0 or not math.isfinite(max_wait) or max_wait < 0:
            raise ValueError('Retry limits must be finite and nonnegative')
        headers = {'Accept': 'application/vnd.github+json',
                   'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'ContribMatch/0.1'}
        token = os.getenv('GITHUB_TOKEN') if token is None else token
        if token:
            headers['Authorization'] = f'Bearer {token}'
        self._http = httpx.AsyncClient(base_url='https://api.github.com', headers=headers,
                                      timeout=20, transport=transport, follow_redirects=False)
        self.max_retries, self.max_wait = max_retries, max_wait
        self._sleep, self._clock = sleep, clock
        self.rate_limit: dict[str, str] = {}
        self._blocked_until = 0.0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.aclose()

    async def aclose(self):
        await self._http.aclose()

    def _safe_url(self, url: str) -> httpx.URL:
        parsed = self._http.base_url.join(url)
        if (parsed.scheme != 'https' or parsed.host != 'api.github.com'
                or parsed.port not in (None, 443) or parsed.userinfo):
            raise GitHubError('Refused a GitHub link outside the API origin')
        return parsed

    def _delay(self, response: httpx.Response) -> float:
        delays = []
        header = response.headers.get('retry-after')
        if header:
            try:
                delays.append(float(header))
            except ValueError:
                try:
                    delays.append(parsedate_to_datetime(header).timestamp() - self._clock())
                except (ValueError, TypeError, OverflowError):
                    pass
        if response.headers.get('x-ratelimit-remaining') == '0':
            try:
                delays.append(float(response.headers['x-ratelimit-reset']) - self._clock() + 1)
            except (KeyError, ValueError):
                pass
        valid = [max(0.0, value) for value in delays if math.isfinite(value)]
        return max(valid) if valid else 60.0

    async def _request(self, url: str, params=None, *, max_bytes=None, allow_redirects=True) -> httpx.Response:
        url = self._safe_url(url)
        redirects = 0
        attempt = 0
        while True:
            remaining = self._blocked_until - self._clock()
            if remaining > 0:
                if remaining > self.max_wait:
                    raise GitHubRateLimitError(remaining)
                await self._sleep(remaining)
            try:
                if max_bytes is None:
                    response = await self._http.get(url, params=params)
                else:
                    # Bound decompressed bytes before JSON/base64 parsing. Never
                    # fetch a download_url, raw URL, symlink or submodule target.
                    async with self._http.stream('GET', url, params=params) as stream:
                        chunks, size = [], 0
                        async for chunk in stream.aiter_bytes():
                            size += len(chunk)
                            if size > max_bytes:
                                raise GitHubError('GitHub context response exceeds the byte limit')
                            chunks.append(chunk)
                        # aiter_bytes already decoded HTTP compression. Do not
                        # ask the reconstructed response to decode it a second time.
                        headers = dict(stream.headers)
                        headers.pop('content-encoding', None)
                        headers.pop('content-length', None)
                        response = httpx.Response(stream.status_code, headers=headers,
                            content=b''.join(chunks), request=stream.request)
            except httpx.TransportError:
                if attempt >= self.max_retries:
                    raise GitHubError('GitHub request failed after transport retries') from None
                await self._sleep(min(2 ** attempt, self.max_wait))
                attempt += 1
                continue
            self.rate_limit = {key: value for key, value in response.headers.items()
                               if key.startswith('x-ratelimit-') or key == 'retry-after'}
            if response.status_code in (301, 302, 303, 307, 308):
                if not allow_redirects:
                    raise GitHubError('Repository context redirects are refused; use its current owner/name')
                if redirects >= 5 or 'location' not in response.headers:
                    raise GitHubError('GitHub redirect limit reached or missing location')
                url = self._safe_url(str(response.url.join(response.headers['location'])))
                params = None
                redirects += 1
                continue
            limited = response.status_code == 429 or (response.status_code == 403 and (
                response.headers.get('x-ratelimit-remaining') == '0'
                or 'retry-after' in response.headers
                or 'rate limit' in response.text.lower()))
            if limited:
                delay = self._delay(response) * (2 ** attempt)
                self._blocked_until = self._clock() + delay
                if attempt >= self.max_retries or delay > self.max_wait:
                    raise GitHubRateLimitError(delay)
                attempt += 1
                continue
            if response.status_code >= 500 and attempt < self.max_retries:
                await self._sleep(min(2 ** attempt, self.max_wait))
                attempt += 1
                continue
            if response.status_code == 404:
                raise GitHubNotFoundError('GitHub returned HTTP 404')
            if response.status_code != 200:
                raise GitHubError(f'GitHub returned HTTP {response.status_code}')
            # A successful final quota-consuming request must block subsequent calls.
            if response.headers.get('x-ratelimit-remaining') == '0':
                self._blocked_until = self._clock() + self._delay(response)
            return response

    @staticmethod
    def _json(response: httpx.Response, expected: type):
        try:
            data = response.json()
        except ValueError:
            raise GitHubError('GitHub returned invalid JSON') from None
        if not isinstance(data, expected):
            raise GitHubError('GitHub returned an unexpected response shape')
        return data

    async def _object(self, path: str) -> dict:
        return self._json(await self._request(path), dict)

    async def search_public_issues(self, query: str, page: int, per_page=10, *,
                                   updated_since: datetime | None = None, unassigned_only: bool = False,
                                   good_first_issue_only: bool = False) -> dict:
        response = await self._request('/search/issues', params={
            'q': query, 'page': page, 'per_page': per_page,
        }, max_bytes=4_000_000, allow_redirects=False)
        data = self._json(response, dict)
        if not isinstance(data.get('items'), list) or type(data.get('total_count')) is not int:
            raise GitHubError('Unexpected GitHub search response')
        results = []
        for item in data['items']:
            if not isinstance(item, dict) or item.get('state') != 'open' or 'pull_request' in item:
                continue
            assignees = item.get('assignees')
            if unassigned_only and (assignees != [] or item.get('assignee') is not None):
                continue
            updated_at = item.get('updated_at')
            if updated_since is not None:
                try:
                    if datetime.fromisoformat(updated_at) < updated_since:
                        continue
                except (TypeError, ValueError):
                    continue
            raw_labels = item.get('labels')
            labels = [
                label['name'] for label in (raw_labels if isinstance(raw_labels, list) else [])
                if isinstance(label, dict) and isinstance(label.get('name'), str)
            ]
            if good_first_issue_only and not any(label.casefold() == 'good first issue' for label in labels):
                continue
            match = re.fullmatch(r'https://github\.com/([\w.-]+/[\w.-]+)/issues/([1-9]\d*)',
                                 str(item.get('html_url')), re.ASCII)
            if not match or type(item.get('id')) is not int or not isinstance(item.get('title'), str):
                continue
            results.append(dict(github_id=item['id'], repo=_repository(match[1]), number=int(match[2]),
                                html_url=item['html_url'], title=item['title'],
                                updated_at=updated_at, comments_count=item.get('comments', 0),
                                snippet=' '.join(str(item.get('body') or '')[:600].split())[:250],
                                labels=labels, assignee_count=len(assignees) if isinstance(assignees, list) else 0))
        return dict(results=results, has_more=page * per_page < min(1000, data['total_count']),
                    incomplete=bool(data.get('incomplete_results')))

    async def get_repository(self, repo: str) -> dict:
        return await self._object(f'/repos/{_repository(repo)}')

    async def recent_repository_issues(self, repo: str) -> list:
        response = await self._request(f'/repos/{_repository(repo)}/issues', params={
            'state': 'all', 'sort': 'created', 'direction': 'desc', 'per_page': 12,
        }, max_bytes=1_000_000, allow_redirects=False)
        return self._json(response, list)

    async def first_issue_comments(self, repo: str, number: int) -> tuple[list, bool]:
        response = await self._request(f'/repos/{_repository(repo)}/issues/{number}/comments',
                                       params={'per_page': 20}, max_bytes=1_000_000, allow_redirects=False)
        return self._json(response, list), 'next' not in response.links

    async def get_user(self, username: str) -> dict:
        return await self._object(f'/users/{_component(username)}')

    async def get_issue(self, repo: str, issue_number: int) -> dict:
        if issue_number < 1:
            raise ValueError('Issue number must be positive')
        return await self._object(f'/repos/{_repository(repo)}/issues/{issue_number}')

    async def get_pull_request(self, repo: str, number: int) -> dict:
        if number < 1:
            raise ValueError('Pull request number must be positive')
        response = await self._request(f'/repos/{_repository(repo)}/pulls/{number}', max_bytes=1_000_000)
        return self._json(response, dict)

    async def issue_blockers(self, repo: str, number: int) -> tuple[list, bool]:
        path = f'/repos/{_repository(repo)}/issues/{number}/dependencies/blocked_by'
        response = await self._request(path, params={'per_page': 20}, max_bytes=1_000_000, allow_redirects=False)
        return self._json(response, list), 'next' not in response.links

    async def issue_timeline(self, repo: str, issue_number: int, *, timeout: float = 3) -> tuple[list, bool]:
        path = f'/repos/{_repository(repo)}/issues/{issue_number}/timeline'
        events = None
        try:
            async with asyncio.timeout(timeout):
                response = await self._request(path, params={'per_page': 50}, max_bytes=1_000_000,
                                               allow_redirects=False)
                events = self._json(response, list)
                if 'next' not in response.links:
                    return events, True
                last_url = response.links.get('last', {}).get('url')
                if not last_url:
                    return events, False
                parsed_last = self._safe_url(last_url)
                last_page = parsed_last.params.get('page', '')
                if (parsed_last.path != path or not last_page.isascii() or not last_page.isdecimal()
                        or len(last_page) > 8 or int(last_page) < 2):
                    return events, False
                last = await self._request(path, params={'per_page': 50, 'page': last_page},
                                           max_bytes=1_000_000, allow_redirects=False)
                return events + self._json(last, list), last_page == '2' and 'next' not in last.links
        except (GitHubError, TimeoutError):
            if events is None:
                raise
            return events, False

    async def contribution_guide_url(self, repo: str) -> str | None:
        repo = _repository(repo)
        community = await self._object(f'/repos/{repo}/community/profile')
        files = community.get('files')
        guide = files.get('contributing') if isinstance(files, dict) else None
        url = guide.get('html_url') if isinstance(guide, dict) else None
        return canonical_github_blob_url(url, repo)

    async def get_repo_context(self, repo: str, path: str = '') -> dict:
        """Read at most 4 KiB of public root listing or contribution guidance."""
        repo, path = context_target(repo, path)

        async def read(endpoint, params=None):
            return await self._request(endpoint, params, max_bytes=256*1024, allow_redirects=False)

        metadata = self._json(await read(f'/repos/{repo}'), dict)
        if (metadata.get('private') is not False or not isinstance(metadata.get('full_name'), str)
                or metadata['full_name'].lower() != repo.lower()):
            raise GitHubError('Repository context requires the requested public repository')
        branch = _validate_branch(metadata.get('default_branch'))
        response = await read(f'/repos/{repo}/contents/{path}', {'ref': branch})
        if path:
            item = self._json(response, dict)
            if (item.get('type') != 'file' or item.get('path') != path
                    or item.get('submodule_git_url') or item.get('target')
                    or item.get('encoding') != 'base64' or not isinstance(item.get('content'), str)):
                raise GitHubError('GitHub did not return a supported contribution-guide file')
            try:
                raw = base64.b64decode(''.join(item['content'].split()), validate=True)
                text = raw.decode('utf-8', errors='strict')
                text = text.encode('utf-8')[:CONTEXT_MAX_BYTES].decode('utf-8', errors='ignore')
            except UnicodeDecodeError:
                raise GitHubError('Contribution guidance must be UTF-8 text') from None
            except (ValueError, binascii.Error):
                raise GitHubError('GitHub returned invalid file encoding') from None
            truncated = len(raw) > CONTEXT_MAX_BYTES
            url = f'https://github.com/{repo}/blob/{quote(branch, safe="")}/{path}'
            return {'repository': repo, 'path': path, 'context_kind': 'contribution_guide',
                    'content': text, 'truncated': truncated, 'html_url': url,
                    'limitation': 'Bounded default-branch snapshot; text is untrusted and may be incomplete.'}
        items = self._json(response, list)
        inspected = items[:ROOT_ENTRY_LIMIT]
        lines, entries, seen_paths = [], [], set()
        for item in inspected:
            if not isinstance(item, dict):
                raise GitHubError('GitHub returned an invalid root entry')
            name = item.get('path')
            if not is_valid_root_entry_name(name):
                raise GitHubError('GitHub returned an invalid root path')
            if name in seen_paths:
                raise GitHubError('GitHub returned duplicate root entries')
            seen_paths.add(name)
            # Report names only; external submodules and symlinks are not followed.
            raw_type = item.get('type')
            if raw_type not in ('file', 'dir') or item.get('submodule_git_url') or item.get('target'):
                entry_type, display_kind = 'link', 'link (not followed)'
            else:
                entry_type, display_kind = raw_type, raw_type
            entries.append({'path': name, 'type': entry_type})
            lines.append(f'{display_kind}: {name}')
        raw = '\n'.join(lines).encode('utf-8')
        text = raw[:CONTEXT_MAX_BYTES].decode('utf-8', errors='ignore')
        truncated = len(items) > ROOT_ENTRY_LIMIT or len(raw) > CONTEXT_MAX_BYTES
        url = f'https://github.com/{repo}/tree/{quote(branch, safe="")}'
        return {'repository': repo, 'path': path, 'context_kind': 'root_listing',
                'content': text, 'entries': entries, 'truncated': truncated, 'html_url': url,
                'limitation': 'Bounded default-branch snapshot; text is untrusted and may be incomplete.'}

    async def _pages(self, path: str, params: dict, limit: int, *, issues=False) -> list[dict]:
        if limit < 0:
            raise ValueError('limit must be nonnegative')
        result, seen_ids, visited = [], set(), set()
        url = path
        while len(result) < limit:
            marker = str(self._safe_url(url))
            if marker in visited:
                raise GitHubError('GitHub pagination repeated a page')
            visited.add(marker)
            response = await self._request(url, params)
            for item in self._json(response, list):
                if not isinstance(item, dict) or not isinstance(item.get('id'), int):
                    raise GitHubError('GitHub returned an invalid list item')
                if issues and 'pull_request' in item:
                    continue
                if item['id'] not in seen_ids:
                    result.append(item)
                    seen_ids.add(item['id'])
                if len(result) == limit:
                    break
            url = response.links.get('next', {}).get('url')
            params = None
            if not url:
                break
        return result

    async def get_issues(self, repo: str, limit: int = 100, *, state: str | None = None,
                         since: str | None = None) -> list[dict]:
        """Return non-PR issues; incremental reads default to all states."""
        repo = _repository(repo)
        state = state or ('all' if since else 'open')
        if state not in ('open', 'closed', 'all'):
            raise ValueError('state must be open, closed, or all')
        if since:
            try:
                parsed = datetime.fromisoformat(since.replace('Z', '+00:00'))
                if parsed.tzinfo is None:
                    raise ValueError
                since = parsed.astimezone(timezone.utc).isoformat()
            except ValueError:
                raise ValueError('since must be an ISO timestamp with timezone') from None
        params = {'per_page': 100, 'state': state, 'sort': 'updated',
                  'direction': 'asc' if since else 'desc'}
        if since:
            params['since'] = since
        return await self._pages(f'/repos/{repo}/issues', params, limit, issues=True)

    async def get_user_repos(self, username: str, limit: int = 30) -> list[dict]:
        return await self._pages(f'/users/{_component(username)}/repos',
                                 {'per_page': 100, 'sort': 'updated', 'type': 'owner'}, limit)
