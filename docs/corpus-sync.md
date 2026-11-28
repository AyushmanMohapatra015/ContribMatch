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

## V2-04 opt-in expanded corpus

`--repo-set baseline` retains the original five repositories. `additional` adds
10 repositories; `expanded` selects all 15. `--repos owner/name,...` remains
available and is mutually exclusive with --repo-set. `--list-repos` previews the
selection without opening a DB or making network calls. `--require-auth` refuses
network ingestion without a nonempty GITHUB_TOKEN (presence does not prove token
validity or remaining quota). Failures report attempted and unattempted repos.

Additional repositories: pytest-dev/pytest, encode/httpx, pallets/click,
psf/requests, vitejs/vite, microsoft/TypeScript, rust-lang/rust-analyzer,
gin-gonic/gin, spring-projects/spring-boot, dotnet/aspnetcore.
This spans testing, HTTP/CLI tools, frontend tooling, systems/Go and Java/.NET web
frameworks. Primary repository language is not an assertion of per-issue skills.

Verified via authenticated official GitHub metadata on 2026-11-28: all selections
are unarchived with issues enabled. Django and golang/tools were excluded because
their GitHub issue trackers are disabled; Typer was not added given the observed
one-open-issue backlog. Observed issue volume varies; 250 per repo is a cap, not a
guaranteed yield or a representative sample. Actual >=2,500 issues / 15 indexed
repos must be measured after collection; no expanded-corpus gate is claimed yet.
Metadata source: https://docs.github.com/en/graphql/reference/objects#repository

### Authentication and long commands (PowerShell)

Your previous run used the unauthenticated 60-request/hour allowance. Authentication
usually allows 5,000 REST requests/hour, but secondary limits still apply:
https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api
Signing into gh does not automatically populate Python's GITHUB_TOKEN. Reuse the
existing local gh credential in this terminal without printing or sharing it:

```powershell
Set-Location D:\Project_RAG_Main
$temporaryGithubToken = -not $env:GITHUB_TOKEN
try {
    if ($temporaryGithubToken) {
        $env:GITHUB_TOKEN = gh auth token
        if ($LASTEXITCODE -ne 0 -or -not $env:GITHUB_TOKEN) { throw 'GitHub authentication unavailable. Run gh auth login first.' }
    }
    # Long: bounded bootstrap for 10 additional repos in the existing COPY.
    .\.venv\Scripts\python.exe -m contribmatch.ingest --path data/corpus-v2.db --repo-set additional --incremental --limit 250 --require-auth
    if ($LASTEXITCODE -ne 0) { throw 'Collection stopped. Send the sanitized output; successful repo writes are preserved.' }
    # Long: retry the original five, including unfinished reconciliation.
    .\.venv\Scripts\python.exe -m contribmatch.ingest --path data/corpus-v2.db --repo-set baseline --incremental --limit 5000 --require-auth
    if ($LASTEXITCODE -ne 0) { throw 'Baseline sync stopped. Send output before continuing.' }
    .\.venv\Scripts\python.exe -m contribmatch.embed --path data/corpus-v2.db
    if ($LASTEXITCODE -ne 0) { throw 'Embedding failed; send output.' }
    .\.venv\Scripts\python.exe -m contribmatch.ingest --path data/corpus-v2.db --status
} finally {
    if ($temporaryGithubToken) { Remove-Item Env:\GITHUB_TOKEN -ErrorAction SilentlyContinue }
}
```

Do not repeat the backup into the existing corpus-v2.db. A capped new-repository
bootstrap is expected; reruns resume deltas, not older uncollected issues. No
paid model calls occur. Frozen evaluation artifacts remain untouched. The local
evaluation preparer still has its historical 1,000-vector bound; expanding its
sampling support is a separate prerequisite before evaluating the larger corpus.
