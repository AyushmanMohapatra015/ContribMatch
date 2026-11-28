# Incremental corpus synchronization

Run explicit GitHub reads with `python -m contribmatch.ingest --incremental`.
Each repository has a persisted watermark in `ingestion_sync_state`. Requests
fetch open and closed changes since five minutes before that watermark. Existing
snapshots without a watermark start from the oldest stored issue update, so
closures since the original collection are not silently missed. This first
reconciliation can be large: increase --limit if the bounded window overflows.
A new repository bootstraps a bounded open-issue snapshot; bootstrap_capped=true
means older open issues were omitted. No total-backlog completeness is claimed.

One extra non-PR result detects truncated change windows. Truncated incremental
windows are rejected before issue writes or watermark advancement. Failures
retain the old checkpoint. Successful issue writes precede checkpoint updates;
a crash between them safely replays updates on retry. Repository metadata changes
can invalidate vectors: always run embed after ingestion. Deletions/transfers,
renames, and changes invisible to the API are not fully reconciled by this flow.
Use one ingestion process per database; the overlap mitigates boundary timing,
not arbitrary upstream delays. --since remains available for manual windows,
but cannot be combined with --incremental and does not advance sync checkpoints.

Use a copy for the first live run (backup refuses to overwrite an existing file):

```powershell
.\.venv\Scripts\python.exe scripts/backup_database.py --source data/contribmatch.db --destination data/corpus-v2.db
.\.venv\Scripts\python.exe -m contribmatch.ingest --path data/corpus-v2.db --incremental --limit 5000
.\.venv\Scripts\python.exe -m contribmatch.embed --path data/corpus-v2.db
.\.venv\Scripts\python.exe -m contribmatch.ingest --path data/corpus-v2.db --status
```

The potentially long network/indexing commands are run by the user. No LLM is
used. --status makes no network calls and reports stored/open/vector counts plus
local watermarks; counts do not establish current upstream freshness. The current
default five repositories remain unchanged; broader curation/collection and
additional actionability fields are subsequent V2-04 work. Evaluation snapshots
and human judgments remain independent and are never refreshed by these commands.
