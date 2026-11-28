# ContribMatch

Find open-source issues that match your skills using hybrid search and grounded AI explanations.

**Status: early development.** Database storage, GitHub ingestion, CPU embedding indexing, CLI search, and FastAPI search/health endpoints are implemented. Offline tests use synthetic vectors; real-model verification is pending. Manual/GitHub profiles and heuristic personalized recommendations are implemented; the LLM agent is not yet implemented. No retrieval-quality or deployment results are claimed.

## Planned workflow

GitHub issues â†’ SQLite â†’ keyword and vector retrieval â†’ reciprocal rank fusion â†’ developer-aware ranking â†’ tool-grounded explanations.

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

Ingestion invalidates vectors when embedding inputs change. Run the embedding
indexer afterwards to regenerate them.

## Embeddings and hybrid search

Install CPU PyTorch first, then the optional embedding dependencies:

```powershell
.\.venv\Scripts\python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cpu
.\.venv\Scripts\python.exe -m pip install -e ".[embeddings]"
.\.venv\Scripts\python.exe -m pip check
```

Explicitly download and verify the model once (requires network):

```powershell
.\.venv\Scripts\python.exe -c "from sentence_transformers import SentenceTransformer; m=SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2', device='cpu'); v=m.encode(['Python testing'], normalize_embeddings=True); print('shape:', v.shape); print('norm:', float((v[0] ** 2).sum() ** 0.5))"
```

Then index already-ingested issues and compare retrieval modes:

```powershell
.\.venv\Scripts\python.exe -m contribmatch.embed
.\.venv\Scripts\python.exe -m contribmatch.search "python testing" --mode keyword --limit 5
.\.venv\Scripts\python.exe -m contribmatch.search "python testing" --mode semantic --limit 5
.\.venv\Scripts\python.exe -m contribmatch.search "python testing" --mode hybrid --limit 5
```

The encoder loads the cached model on CPU using `local_files_only=True`.
Indexing skips unchanged text/model pairs, normalizes 384d vectors, and publishes
each batch atomically after rechecking source text under a write lock. Inference
runs outside write transactions. A changed source is skipped until the next run.
The title, repo name, language, topics and labels precede the body; MiniLM's token
limit truncates long inputs. Model revisions are not pinned yet, so results are
not claimed reproducible across future model updates.

Hybrid search fuses top-50 BM25 and cosine candidates using RRF with constant 60.
Scores are ranking values, not match probabilities. Ties use issue ID after
retrieval; KNN boundary ties can still select a different subset. Filters beyond
open/non-PR issues are not implemented. Keyword search does not need the model.
Do not compare vectors from different models; a mismatch requires reindexing.

See [Sentence Transformers](https://www.sbert.net/docs/package_reference/sentence_transformer/model.html)
for encoding and local-cache behavior.

## Run the API

```powershell
.\.venv\Scripts\python.exe -m uvicorn contribmatch.main:app --host 127.0.0.1 --port 8000
```

Keep that terminal running. Open http://127.0.0.1:8000/docs for Swagger.
In a second terminal:

```powershell
Invoke-RestMethod 'http://127.0.0.1:8000/api/v1/health' | ConvertTo-Json
Invoke-RestMethod 'http://127.0.0.1:8000/api/v1/search?q=python%20testing&mode=keyword&limit=5' | ConvertTo-Json -Depth 6
Invoke-RestMethod 'http://127.0.0.1:8000/api/v1/search?q=python%20testing&mode=hybrid&limit=5' | ConvertTo-Json -Depth 6
```

The API loads `DATABASE_PATH` from environment or `.env`; CLI commands still
use process environment/arguments only. Startup initializes the schema but
never ingests data or downloads/loads a model. Each request owns its database
connection. Synchronous search runs in FastAPI's thread pool; a per-process
lock serializes search to prevent duplicate model loads and concurrent inference.
Use one worker initially: each additional worker would load its own model.

Search accepts `q` (1–2000 characters, not whitespace-only), `limit` (1–100),
`mode` (keyword/semantic/hybrid), `state=open`, `offset`, and optional
`language`, `max_age_days`, `unassigned_only`, `good_first_issue_only` filters.
Recommendation endpoints accept the same filters and pagination. See
[discovery UI](docs/discovery-ui.md) for candidate windows and snapshot limits.
`total_results` counts returned results. `match_score` is raw RRF, not a
percentage. `index_updated_at` is the latest repository fetch timestamp,
not proof that all vectors are current. Health is a database liveness check,
not semantic-search readiness; it reports indexed counts and whether a model
has loaded. LLM availability stays conservative without a live-provider probe.
Missing models/model mismatch and database failures return HTTP 503; invalid
parameters return 422. Responses omit internal exception paths.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Use focused issues and pull requests with reproducible checks. Never commit credentials, local databases, or private profile data.

## License

MIT; see [LICENSE](LICENSE). External issue content, model weights, and dependencies retain their respective terms.

## Developer profiles and recommendations

With the model cached and the issue index populated, POST `/api/v1/profiles`
with `manual_skills`, `github_username`, or both, plus an optional
`experience_level` (beginner/intermediate/advanced). GitHub extraction samples
up to 50 recent public owned repositories, excluding forks. Language weights
are proportions of repositories, not proficiency measurements or code-byte
shares. Topics are public repository topics. No commit-history analysis or
LLM skill inference is claimed. Profiles store local normalized embeddings.
Username-based refresh preserves profile IDs; each manual-only POST creates
a separate profile. Model inference completes before profile writes begin.

GET `/api/v1/recommend/{profile_id}?limit=10` retrieves up to 50 hybrid
candidates using the stored profile vector, then applies the planned weights:
cosine 0.45, explicit skill overlap 0.25, difficulty-label match 0.15, recency
0.10 (30-day half-life), engagement/assignment availability 0.05. Cosine is
clipped to [0,1] for scoring. Difficulty is beginner only for `good first issue`,
otherwise unknown with a neutral score. Effort is unknown. Explanations are
factual templates; scores are heuristics, not calibrated success probabilities.
All candidates are scored by exact cosine, including keyword-only candidates.
Recommendations are recorded locally as history. No accounts or authentication
are implemented yet: use the local-only server binding from the startup command.

Real-model search, live GitHub profile extraction, and recommendation quality
remain pending hands-on verification; automated tests use synthetic embeddings
and mocked GitHub data. Model/dependency setup is required before profile POSTs.

## Optional LangGraph agent (T10)

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[agent]"
.\.venv\Scripts\python.exe -m pip check
```

The agent graph binds five read-only tools: local `search_issues`, tentative
`analyze_difficulty`, evidence-based `explain_match`, live GitHub
`check_issue_status` (cached at most five minutes), and `get_repo_context`
(public root listing or contribution guide, 4 KiB text, 15-minute cache).
See [repository context](docs/repository-context.md) for allowed paths, source
citations and untrusted-content handling. Provider creation is isolated
in `agent/provider.py`. Core search/ranking works without these dependencies.

For an explicit live CLI run, set process environment variables `LLM_PROVIDER`
to `gemini`, `LLM_MODEL` to an active tool-capable model available in your account,
and `GEMINI_API_KEY` locally. The CLI does not read `.env`. Never commit keys.

```powershell
.\.venv\Scripts\python.exe -m contribmatch.agent_cli "Find Python testing issues and cite their GitHub URLs"
```

Runs may consume provider quota. No default model ID is assumed. Gemini and
Nebius have provider adapters; other providers require a tested adapter.
Optional LangSmith tracing can remain disabled. Each CLI invocation is a separate
turn; the HTTP API described below supports session-owned conversation memory.

The graph allows five actual tool calls and a 30-second async deadline; individual
provider requests have a 20-second timeout and no provider retries. Tool failures
return safe errors and may be reconsidered within the remaining call budget.
Timeout/failure returns partial evidence rather than fabricated completion.
Cancellation cannot forcibly stop an already-running CPU inference thread.
An output envelope contains answer, observed citations, actual tool-call count,
and complete/partial status. Citation-origin checking flags invented GitHub links;
it is not a guarantee that every claim is entailed by evidence. Text from issues
is untrusted data. The final prose is not yet provider-schema constrained.

Offline tests execute the real compiled graph against scripted models, without
API keys. Live model tool calling and structured-output capability still need
account-level verification. See the [LangGraph quickstart](https://docs.langchain.com/oss/python/langgraph/quickstart).

## Nebius provider adapter

Install `python -m pip install -e ".[nebius]"` using the project interpreter.
Set process variables `LLM_PROVIDER=nebius`, `LLM_MODEL` to the exact tool-capable
serverless model ID from your Nebius playground code, and `NEBIUS_API_KEY`.
Run the same `contribmatch.agent_cli` command. Do not reuse a Gemini model ID.
The CLI does not load `.env`. The adapter uses Chat Completions at
`https://api.tokenfactory.nebius.com/v1/`, with zero automatic retries and a
20-second request timeout. Tokens are capped at 1024 per response.
No automatic cross-provider fallback or dedicated infrastructure is created.
Model-specific tool calling and credit eligibility require live verification.
Google's partial failure is unresolved and remains checkpointed; switching
providers does not establish that Google's free-tier quota caused the failure.

Offline protocol tests inject an HTTP mock into the actual adapter and execute
a tool roundtrip through LangGraph. Install the nebius extra to run them locally;
CI installs both provider extras. No real API keys are used by automated tests.

## Agent HTTP API (T11)

`POST /api/v1/agent/chat` accepts `message`, optional `profile_id`, and optional `thread_id`. It is
**disabled by default**. In the server terminal, set `AGENT_ENABLED=true` plus
process variables `LLM_PROVIDER`, `LLM_MODEL`, and the matching API key, then
restart Uvicorn. These provider variables must be in the server process;
setting them in a different terminal does not affect an already-running server.
No model requests happen during startup or health checks.

The API returns a reusable `thread_id`, `memory_enabled=true`,
`response` (summary, recommendations, tools_used, citations), `agent_status`
(success/partial), and `failure_codes`. Send the same `thread_id`, session cookie,
and selected `profile_id` on follow-up requests. Missing, expired, foreign, or
profile-mismatched threads return 404 before provider construction. Invalid
inputs return 422, concurrent turns 429, and disabled/setup/failed turns 503.
Only successful exchanges enter a rolling six-message SQLite history with a
seven-day idle TTL. Resetting the session deletes it. See
[conversation memory](docs/agent-memory.md) for retention and truncation details.
Partial turns with a valid profile attempt local recommendation fallback;
fully successful turns return tool-grounded prose, not fabricated structured
recommendations. Local fallback writes normal recommendation history.

One turn is allowed at a time per process, with an additional SQLite lease per
thread across workers. Every run retains the four-model-call, five-tool-call,
30-second deadline and provider output limits. The HTTP API requires explicit
[provider spending allowances](docs/agent-spend-controls.md); these application
controls do not guarantee a provider billing hard stop. Health's
`llm_available=false` remains conservative: no live-provider readiness probe is
performed. Hosted deployment and unrestricted public paid access remain pending.

The CLI now reports missing optional dependencies separately from configuration
errors. Missing `langchain_openai` caused the observed Nebius setup failure;
that invocation never reached inference. The dependency was subsequently
installed and its mocked HTTP protocol roundtrip passed. Real Nebius inference
and API verification remain pending user execution.

## Minimal web UI (T12)

Start the existing Uvicorn command and open http://127.0.0.1:8000/.
The responsive page supports GitHub/manual profile creation, personalized
recommendations, keyword/semantic/hybrid search, and a separate agent form.
Agent submission requires credit acknowledgement and explicit server opt-in;
loading the page, searching and creating profiles do not make LLM requests.
Model cold start can delay the first profile/search request. UI results show
GitHub numbers, source links, and ranking scores without percentage claims.
Issue text is rendered as text, never injected HTML; no external JS/fonts/CDNs.

The page uses the same API contracts. Partial agent responses are displayed
alongside any local fallback recommendations. Profiles last in page memory
until reload; persisted profile records remain in SQLite. The UI carries
conversation threads across follow-ups with fresh credit consent for each send.
Profile changes or New conversation clear browser continuity; Reset my session
deletes its active database records. There are no automatic agent retries,
background agent requests, or credential inputs. The Data & Privacy notice
explains storage, retention and external service flows.

Browser verification includes Edge desktop/mobile search, profile clones, filters,
pagination, score factors, loading states and session reset. Chat continuity and
expiry use controlled HTTP responses; real agent API/graph behavior is tested
with fake models, and real HTTP partial/fallback UI uses a failing factory.
No paid calls were made for V2-10. See [browser checks](docs/browser-smoke.md).

## Reliability checks (T13)

See [docs/reliability.md](docs/reliability.md) for tested failure handling,
explicit plan adjustments and remaining limits. Profiles expose warnings when
cached public signals are used. Search falls back to accurately labeled keyword
retrieval if no vectors exist. Per-issue fetch timestamps identify old snapshots.
The browser bounds request waits to 90 seconds and never automatically retries
paid requests. Server work may continue after browser cancellation.

## Docker and memory verification (T14)

See [docs/docker-memory.md](docs/docker-memory.md) for build, WAL-safe snapshot,
2 GB baseline and 512 MB workload commands. The container uses CPU embeddings,
a non-root single worker, separate database copy and disabled agent. Actual
image build and memory measurements are pending; no hosting tier is verified.

Docker update (2026-11-28): the Bookworm-based image built successfully and
both 2 GiB and 512 MiB local search/profile workloads passed with no OOM.
See [measured memory results](docs/memory-results.md). Agent-inclusive memory
and cloud deployment remain unverified; this supersedes earlier build-pending notes.

## Recommendation evaluation (T15)

See [evaluation instructions](docs/evaluation.md) for frozen candidate pools,
blind resumable human labeling, baselines and nDCG/MRR/Hit reports. Human quality
measurements remain pending. Administrative roadmap titles are now excluded
from personalized recommendations; general search still includes them.

## MVP verification and hosting status

See [architecture](docs/architecture.md), [browser smoke checks](docs/browser-smoke.md),
[reviewed audit](docs/release-readiness-audit.md), [acceptance checklist](docs/final-acceptance-checklist.md)
and [restricted deployment preparation](docs/deployment.md). Deployment is deferred
until local acceptance is complete. Optional restricted-demo mode is a shared
reviewer gate, not individual-user privacy or production authentication.


V2-11 container memory verification uses a separate offline fake-agent Compose
project with real local embeddings and provider SDK imports. The harness is
ready; user-run image build and both cap measurements remain pending. Historical
v1 memory results do not select a V2 hosting tier. See
[V2 container commands](docs/v2-container-memory.md). Deployment stays deferred.
