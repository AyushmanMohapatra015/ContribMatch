"""Read-only tool implementations, testable without LangGraph or a provider."""
import asyncio
import copy
import json
import time
from threading import Lock

from contribmatch.database import connect
from contribmatch.services.github_client import GitHubClient
from contribmatch.services.profile import get_profile
from contribmatch.services.search import SearchService


class AgentTools:
    def __init__(self, database_path, encoder, *, github_factory=GitHubClient, lock=None):
        self.path, self.encoder = database_path, encoder
        self.github_factory = github_factory
        self._cache = {}
        self._lock = lock if lock is not None else Lock()
        self._authorized_owner = None

    def scoped(self, owner_session_id):
        if not owner_session_id:
            raise ValueError('Web tools require a session owner')
        scoped = copy.copy(self)
        scoped._authorized_owner = owner_session_id
        return scoped

    async def search_issues(self, query: str, limit: int = 5):
        if not 1 <= limit <= 10 or not query.strip() or len(query) > 2000:
            raise ValueError('Invalid search arguments')

        def search():
            db = connect(self.path)
            try:
                with self._lock:
                    rows = SearchService(db, self.encoder).search(query, limit=limit)
                return [dict(row, body=(row['body'] or '')[:600]) for row in rows]
            finally:
                db.close()

        return await asyncio.to_thread(search)

    def analyze_difficulty(self, issue_id: int):
        if issue_id < 1:
            raise ValueError('Issue ID must be positive')
        db = connect(self.path)
        try:
            row = db.execute('SELECT labels,html_url FROM issues WHERE id=?', (issue_id,)).fetchone()
            if row is None:
                raise LookupError('Issue not found')
            easy = 'good first issue' in [label.lower() for label in json.loads(row['labels'] or '[]')]
            return {'issue_id': issue_id, 'difficulty': 'beginner' if easy else 'unknown',
                    'reasoning': 'good first issue label present' if easy else 'No reliable difficulty label',
                    'estimated_hours': None, 'html_url': row['html_url']}
        finally:
            db.close()

    def explain_match(self, issue_id: int, profile_id: int):
        if min(issue_id, profile_id) < 1:
            raise ValueError('IDs must be positive')
        db = connect(self.path)
        try:
            profile = get_profile(db, profile_id,owner_session_id=self._authorized_owner)
            row = db.execute('''SELECT i.title,i.labels,i.html_url,i.number,r.full_name,r.language FROM issues i
              JOIN repositories r ON r.id=i.repo_id WHERE i.id=?''', (issue_id,)).fetchone()
            if row is None:
                raise LookupError('Issue not found')
            return {'issue_id': issue_id, 'profile_id': profile_id,
                    'local_issue_id': issue_id, 'github_issue_number': row['number'],
                    'repository': row['full_name'],
                    'difficulty': 'beginner' if 'good first issue' in
                        [label.lower() for label in json.loads(row['labels'] or '[]')] else 'unknown',
                    'profile_summary': profile['profile_summary'][:2000],
                    'title': row['title'], 'repository_language': row['language'],
                    'labels': json.loads(row['labels'] or '[]'), 'html_url': row['html_url'],
                    'limitation': 'These are observed signals, not proof of required skills or qualification.'}
        finally:
            db.close()

    async def check_issue_status(self, repo: str, issue_number: int):
        key = (repo.lower(), issue_number)
        cached = self._cache.get(key)
        if cached and time.monotonic()-cached[0] < 300:
            return dict(cached[1], cached=True)
        async with self.github_factory() as github:
            row = await github.get_issue(repo, issue_number)
        if 'pull_request' in row:
            raise ValueError('Requested item is a pull request')
        result = {'state': row['state'], 'assignees': [a['login'] for a in row.get('assignees', [])],
                  'last_updated': row['updated_at'], 'comments_count': row.get('comments', 0),
                  'html_url': row['html_url'], 'cached': False}
        if len(self._cache) >= 100:
            self._cache.pop(next(iter(self._cache)))
        self._cache[key] = (time.monotonic(), result)
        return result


def build_tools(service):
    from langchain_core.tools import StructuredTool
    return [StructuredTool.from_function(name='search_issues', coroutine=service.search_issues,
                description='Search local issue snapshots; query and limit (1 to 10).'),
            StructuredTool.from_function(name='analyze_difficulty', func=service.analyze_difficulty,
                description='Read tentative difficulty labels for a local issue ID; effort may be unknown.'),
            StructuredTool.from_function(name='explain_match', func=service.explain_match,
                description='Read evidence comparing a local issue ID and profile ID.'),
            StructuredTool.from_function(name='check_issue_status', coroutine=service.check_issue_status,
                description='Read GitHub state for owner/repo and issue_number; cached up to 5 minutes.')]
