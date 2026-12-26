"""Resumable change-window ingestion; never advance past a truncated delta."""
from datetime import datetime, timedelta, timezone

from contribmatch.services.ingest import (
    IngestionError,
    store_repository,
    timestamp,
    validate_repo_name,
    validate_repository_identity,
)


def ensure_sync_state(db):
    with db:
        db.execute('''CREATE TABLE IF NOT EXISTS ingestion_sync_state (
          repo TEXT PRIMARY KEY, watermark TEXT NOT NULL)''')


async def sync_repository(client, db, repo, *, limit=500, now=None):
    if type(limit) is not int or limit < 1 or db.in_transaction:
        raise ValueError('Positive limit and idle connection required')
    repo = validate_repo_name(repo)
    ensure_sync_state(db)
    started = timestamp((now or datetime.now(timezone.utc)).isoformat())
    key = repo.lower()
    checkpoint = db.execute('SELECT watermark FROM ingestion_sync_state WHERE repo=?', (key,)).fetchone()
    oldest = db.execute('''SELECT min(i.updated_at) FROM issues i JOIN repositories r
      ON r.id=i.repo_id WHERE lower(r.full_name)=?''', (key,)).fetchone()[0]
    baseline = checkpoint['watermark'] if checkpoint else oldest
    since = timestamp((datetime.fromisoformat(baseline.replace('Z', '+00:00'))
                       - timedelta(minutes=5)).isoformat()) if baseline else None
    repository = await client.get_repository(repo)
    validate_repository_identity(repository, expected_repo=repo)
    # One lookahead detects truncation, even when the page contains PRs.
    issues = await client.get_issues(repo, limit=limit + 1, since=since)
    if not isinstance(issues, list):
        raise IngestionError('Invalid GitHub payload; repository batch was not written')
    capped = len(issues) > limit
    if since and capped:
        raise IngestionError('Incremental window exceeds --limit; increase it and retry. Watermark unchanged')
    result = store_repository(db, repository, issues[:limit], expected_repo=repo)
    # Store first, checkpoint second: a crash between them safely replays updates.
    with db:
        db.execute('''INSERT INTO ingestion_sync_state(repo,watermark) VALUES(?,?)
          ON CONFLICT(repo) DO UPDATE SET watermark=max(watermark,excluded.watermark)''', (key, started))
    return dict(result, sync_since=since, watermark=started, bootstrap_capped=capped)


def corpus_status(db):
    """Local observations, not an assertion of GitHub completeness or freshness."""
    exists = db.execute("SELECT 1 FROM sqlite_master WHERE name='ingestion_sync_state'").fetchone()
    states = dict(db.execute('SELECT repo,watermark FROM ingestion_sync_state')) if exists else {}
    return [dict(row, sync_watermark=states.get(row['repo'].lower())) for row in db.execute('''
      WITH vectors AS MATERIALIZED (SELECT rowid FROM issue_vectors)
      SELECT r.full_name AS repo,r.indexed_at AS repository_fetched_at,
      count(i.id) AS stored_issues,
      coalesce(sum(i.state='open' AND i.is_pull_request=0),0) AS open_issues,
      count(v.rowid) AS indexed_open_issues
      FROM repositories r LEFT JOIN issues i ON i.repo_id=r.id
      LEFT JOIN vectors v ON v.rowid=i.id AND i.state='open' AND i.is_pull_request=0
      GROUP BY r.id ORDER BY r.full_name''')]
