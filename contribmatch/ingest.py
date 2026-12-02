"""CLI for explicit GitHub-to-SQLite ingestion."""
import argparse
import asyncio
import json
import os
import sqlite3
from pathlib import Path

from contribmatch.database import connect, initialize
from contribmatch.corpus import CORPUS_VERSION, select_repositories
from contribmatch.services.github_client import GitHubClient, GitHubError
from contribmatch.services.ingest import IngestionError, ingest_repository
from contribmatch.services.sync import corpus_status, sync_repository


async def run(args):
    path = Path(args.path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = connect(path)
    failures = 0
    attempted = 0
    try:
        initialize(db)
        if args.status:
            print(json.dumps({'repositories':corpus_status(db)}))
            return 0
        async with GitHubClient() as client:
            for repo in dict.fromkeys(part.strip() for part in args.repos.split(',')):
                attempted += 1
                try:
                    if args.incremental:
                        result = await sync_repository(client, db, repo, limit=args.limit)
                    else:
                        result = await ingest_repository(client, db, repo, limit=args.limit, since=args.since)
                    result['rate_limit'] = client.rate_limit
                    print(json.dumps(result), flush=True)
                except (GitHubError, IngestionError, ValueError) as exc:
                    failures += 1
                    print(json.dumps({'repo': repo, 'error': str(exc)}), flush=True)
                    # Stop at API errors rather than repeatedly consuming a depleted quota.
                    if isinstance(exc, GitHubError):
                        break
        total, opened = db.execute("SELECT count(*),coalesce(sum(state='open' AND is_pull_request=0),0) FROM issues").fetchone()
        print(json.dumps({'database': str(path.resolve()), 'stored_issues': total,
                          'open_issues': opened, 'failed_repositories': failures,
                          'attempted_repositories':attempted,
                          'not_attempted_repositories':len(args.repos.split(','))-attempted}))
    finally:
        db.close()
    return 1 if failures else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    selection=parser.add_mutually_exclusive_group()
    selection.add_argument('--repos',help='Comma-separated owner/name repositories')
    selection.add_argument('--repo-set',choices=['baseline','additional','expanded'])
    parser.add_argument('--list-repos',action='store_true',help='Print selected repositories without opening a database or network')
    parser.add_argument('--require-auth',action='store_true',help='Refuse ingestion without GITHUB_TOKEN in this process')
    parser.add_argument('--limit', type=int, default=500, help='Maximum non-PR issues per repo')
    parser.add_argument('--path', default=os.getenv('DATABASE_PATH', 'data/contribmatch.db'))
    parser.add_argument('--since', help='Explicit timezone-aware timestamp; fetches open and closed changes')
    parser.add_argument('--incremental',action='store_true',help='Resume persisted per-repo windows with closure updates')
    parser.add_argument('--status',action='store_true',help='Show local corpus counts/watermarks without network calls')
    args = parser.parse_args()
    if args.incremental and args.since:
        parser.error('--incremental and --since are mutually exclusive')
    try:
        repos=select_repositories(args.repos,args.repo_set)
    except ValueError as exc:
        parser.error(str(exc))
    args.repos=','.join(repos)
    if args.limit < 1:
        parser.error('Provide a positive --limit')
    if args.list_repos:
        print(json.dumps({'corpus_version':CORPUS_VERSION,'repositories':repos}))
        return
    if args.require_auth and not args.status and not os.getenv('GITHUB_TOKEN','').strip():
        parser.error('GITHUB_TOKEN is required; configure it locally without sharing it')
    try:
        code = asyncio.run(run(args))
    except sqlite3.Error:
        parser.exit(1, 'Database operation failed; any active repository transaction was rolled back.\n')
    raise SystemExit(code)


if __name__ == '__main__':
    main()
