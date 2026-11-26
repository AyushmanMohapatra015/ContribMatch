# ContribMatch

Find open-source issues that match your skills using hybrid search and grounded AI explanations.

**Status: early development.** The database foundation and offline SQLite feasibility gate work. GitHub ingestion, application search endpoints, embeddings, recommendations, and the LLM agent are planned and are not yet implemented. No retrieval-quality or deployment results are claimed.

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

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Use focused issues and pull requests with reproducible checks. Never commit credentials, local databases, or private profile data.

## License

MIT; see [LICENSE](LICENSE). External issue content, model weights, and dependencies retain their respective terms.
