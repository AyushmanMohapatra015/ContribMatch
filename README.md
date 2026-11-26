# ContribMatch

Find open-source issues that match your skills using hybrid search and grounded AI explanations.

**Status: early development.** The database foundation, offline SQLite feasibility gate, GitHub client, and issue ingestion pipeline are implemented. Application search endpoints, embeddings, recommendations, and the LLM agent are planned and are not yet implemented. No retrieval-quality or deployment results are claimed.

## Planned workflow

GitHub issues → SQLite → keyword and vector retrieval → reciprocal rank fusion → developer-aware ranking → tool-grounded explanations.

The core will run locally. Hosted LLM access will use a small replaceable interface; LangSmith tracing will be optional. Subscriptions are not required for database verification.

## Local setup

Use Python 3.11 or 3.12 with SQLite 3.39+ and extension-loading support. Windows with Python 3.11.9 is locally verified; CI checks Windows and Linux on both Python versions.

```powershell
git clone https://github.com/AyushmanMohapatra015/ContribMatch.git
cd ContribMatch
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m contribmatch.database
```

On Linux, use `.venv/bin/python` instead of `.\.venv\Scripts\python.exe`.
The repository is private during initial development; cloning requires authorized GitHub access.

The database command creates `data/contribmatch.db`. Override its location with
`--path PATH` or the `DATABASE_PATH` environment variable. It does not automatically
load `.env`; `.env.example` documents planned application configuration.

## Verify the foundation

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe scripts/verify_sqlite.py
```

Tests cover schema constraints and index invalidation. The offline gate uses synthetic normalized 384-dimensional vectors, compares SQL fusion with a Python reference, checks literal FTS queries, and verifies searchable SQLite backups. It measures database behavior, not semantic relevance.

## Project layout

- `contribmatch/`: application package, connection layer, and SQL schema.
- `scripts/`: feasibility experiments.
- `tests/`: offline database tests.
- `planning/`: original plan, decisions, and current implementation checkpoint.

See [CHECKPOINT](planning/CHECKPOINT.md) for current progress and [MASTER_PLAN](planning/MASTER_PLAN.md) for the original execution plan. The checkpoint records corrections and pending verification that supersede historical planning assumptions.

## GitHub client and live verification

`contribmatch.services.github_client.GitHubClient` is an async context manager
with `get_issues`, `get_repository`, `get_user`, and `get_user_repos` methods.
`get_issues(repo, limit=100)` excludes pull requests before counting the limit.
Passing a timezone-aware `since` timestamp defaults to `state=all` so incremental
ingestion can observe closures. API reads are not a transactionally consistent
snapshot; ingestion should use an overlapping timestamp window and stable UPSERT.

```powershell
.\.venv\Scripts\python.exe -m contribmatch.github_probe
```

This explicit live check visits five seed repos sequentially and collects up to
150 open non-PR issues per repo. It prints capped counts and rate-limit headers,
never tokens or issue bodies. A total of 500 passes the data-volume gate;
`NOT_MET` requires expanding the seed list, not inventing data. It does not store
issues. Override `--repos owner/repo,owner/repo` and `--limit 150` as needed.

The client reads `GITHUB_TOKEN` from the process environment (optional for public
reads); it does not load `.env`. Requests time out after 20 seconds, retry up to
twice, and only automatically wait up to 10 seconds per retry. Longer waits raise
`GitHubRateLimitError` with `retry_after`; callers must wait before retrying.
There is no automatic reauthentication. Use one client serially for ingestion.

API behavior follows GitHub's [issues documentation](https://docs.github.com/en/rest/issues/issues)
and [rate-limit guidance](https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api).

## Ingest issues into SQLite

```powershell
.\.venv\Scripts\python.exe -m contribmatch.ingest --limit 250
```

This fetches metadata and up to 250 actual open issues from each seed repo,
validates each repository batch, and commits it atomically. It prints inserted,
updated, unchanged, and stale-skipped counts plus final database totals.
Run it again to check idempotency; existing issues keep their local IDs.
A failing repository does not undo previously committed repositories.

The live volume probe collected 452 issues with a 150-per-repo cap; a higher cap
can supply more data from the larger repos. FastAPI and Flask each returned
only one open issue at the time of that check. The 500-issue gate remains pending.

Use `--repos owner/repo,owner/repo` to select sources and `--path PATH` to select
a database. Public API reads can run without a token but have lower quotas.
For incremental changes, pass `--since 2026-11-26T00:00:00Z` with an appropriate
UTC timestamp. This includes closed issues and removes them from search indexes.
There is no automatic sync watermark: capped batches are not complete snapshots.
Use an overlapping timestamp window and repeat/split windows as needed; do not
advance a cursor past unprocessed changes. Deletions and issue transfers need
separate reconciliation and are not inferred from missing capped results.

Embedding vectors are not generated by ingestion yet. Updated embedding inputs
invalidate existing vectors; the upcoming embedding service will regenerate them.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Use focused issues and pull requests with reproducible checks. Never commit credentials, local databases, or private profile data.

## License

MIT; see [LICENSE](LICENSE). External issue content, model weights, and dependencies retain their respective terms.
