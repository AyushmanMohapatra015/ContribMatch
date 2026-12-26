# ContribMatch

Find open-source issues that match your skills using hybrid search and grounded AI explanations.

**Status: local V2 implementation, release validation in progress.** Hybrid
retrieval, session-owned developer profiles, personalized recommendations,
browser filters and optional tool-grounded LangGraph conversations are implemented.
The expanded local snapshot has 3,007 open indexed issues. Real CPU embeddings
have been exercised; the offline container gate passes at 2 GiB and fails the
headroom requirement at 512 MiB. Human recommendation-quality validation and
hosting remain pending. See the [release checklist](docs/final-acceptance-checklist.md).

## How it works

**Global GitHub** is the default browser search. It sends the query and filters
to GitHub anonymously and displays open public issues in GitHub search order.
Global search and matches verify the requested update age, unassigned status,
and exact good first issue label against the returned issue fields.
Try `documentation` with Python, Unassigned only and Good first issue label only.
Results can be saved in the tab and checked again without importing a repository.
GitHub rate limits apply. The browser shows up to 100 pages of 10 issues per query.
When GitHub rate-limits issue discovery, global search and uncached global matches
share the retry window within one server process. The API returns `Retry-After`,
and local search remains available.

**Find global matches** uses a recognized language and topic from your skills,
or a public repository language, plus selected filters. A language filter
overrides the inferred language. Without a recognized term, discovery uses
the good first issue or help wanted label. The server sends these search terms
to GitHub anonymously and ranks up to 30 candidates locally using semantic
similarity, skill mentions, experience, recency and engagement. Your free-form
skills text is not sent to GitHub. Paging reuses the ranked batch.

If embeddings are unavailable, global recommendations still rank issues using
skill terms, difficulty labels, recency, and engagement. The API marks these
results as `ranking_mode: heuristic`. API callers can create a profile with
`POST /api/v1/profiles?global_only=true` when the model is unavailable. Local
personalized recommendations require an embedded profile.

When the profile states two supported languages and the language filter is
blank, discovery searches the second language too. Both searches use the
selected freshness, assignment, and beginner-label filters. The combined
batch still ranks up to 30 issues. If both searches complete without usable
matches, one final search removes the inferred topic while keeping the primary
language and explicit filters. A failed optional search marks results as
incomplete. See the [product roadmap](planning/NEXT_ROADMAP.md) for upcoming work.

The first five global matches favor a choice of repositories when scores are
close. After two entries from one repository, a result from another repository
can move up if it is within 0.05 score points. All issues and their scores are
preserved. API clients can request `order=score` for strict score order.

To search for a skill you want to practice, call
`GET /api/v1/recommend/{profile_id}/global?learning_target=Rust` or use a topic
such as `React` or `testing`. Discovery and ranking focus on that target.
The first search looks for the `good first issue` label. If GitHub returns a
complete response with no usable matches, one broader search keeps the learning
target and all explicit filters.
For a topic, the optional `language` filter narrows the search. For a language
target, any `language` filter must match. This option is available through the API.

The live start endpoints (`GET /api/v1/search/{issue_id}/start` and
`GET /api/v1/search/global/start`) include a sourced `brief`. If an open issue's
conversation is locked, the brief suggests choosing another issue. Before
fetching supporting evidence, the check requires GitHub's issue ID, number and
canonical issue URL to match the requested issue. A mismatch, including an
issue transfer or repository rename, returns `502` and asks the contributor to
check GitHub directly. This avoids combining a moved issue with the original
repository's guides or activity. Successful responses include a timezone-aware
`checked_at` timestamp for the initial issue check; this is an observation time,
not a guarantee that GitHub state remains unchanged. Missing or malformed lock
status prompts confirmation before editing.

Before suggesting edits, the check also verifies that the repository is public, active,
and enabled. Archived or disabled repositories prompt the
contributor to choose another repository. An unavailable repository check
prompts confirmation before editing. Repository checks run once assignment,
activity, and dependency checks pass. Testing and
documentation issues can receive a suggested first step, a setup reference,
and a verified root directory when available. The check also looks for open
[GitHub issue dependencies](https://docs.github.com/en/rest/issues/issue-dependencies?apiVersion=2022-11-28#list-dependencies-an-issue-is-blocked-by)
and links to them before suggesting any edits. Partial or unavailable dependency
results prompt the contributor to confirm readiness. The brief is exposed through
the API. Each live lookup has a time limit. A slow contribution guide or second
timeline page can leave the brief incomplete while preserving evidence already
collected.

Saved contributions support a private next-step note through
`PUT /api/v1/contributions/{entry_id}/next-step` with
`{"next_step": "Reproduce the failing test before editing"}`.
Notes support up to 1,000 characters, persist with the anonymous session, and
can be cleared with an empty string. Updating contribution status preserves
the note. To share it with a mentor, set `include_next_steps: true` in
`POST /api/v1/contributions/export`. Exported notes are labelled self-reported.
The database migrates existing saved contributions with an empty note.

Use `POST /api/v1/contributions/status` with
`{"entry_ids": ["saved-entry-id"]}` to refresh up to five saved links together.
Results retain selection order and include the saved contribution plus either
a timestamped GitHub status or a `timeout`, `rate_limited`, or
`github_unavailable` error. Duplicate selections are checked once. Ownership
is validated for the entire selection before contacting GitHub. The batch
shares an eight-second limit and preserves completed checks when later checks
fail. GitHub status checks preserve self-reported progress and next-step notes.

Link a submitted PR to a saved contribution with
`PUT /api/v1/contributions/{entry_id}/submission` and
`{"submission_url": "https://github.com/owner/repo/pull/123"}`.
Use `null` to clear the association. The link persists with the contribution
and supports PRs in another repository. Linking a PR preserves the recorded
progress status. Set `include_submission_links: true` on a mentor export
to include these associations, labelled self-reported.

To check linked PRs, send `target: "submission"` with the existing batch-status
request. Results include the original saved contribution and the checked PR URL,
state, and timestamp. A contribution without a linked PR returns
`no_submission`. The default target remains the saved link.
The association is supplied by the student. GitHub verification establishes the
PR's current state. Review the issue and PR to establish whether the work
addresses the issue. Schema version 8 preserves existing notes and progress.

Set `include_submission_status: true` on the mentor export to include each
linked PR URL and its freshly checked GitHub state. Entries without a linked PR
say so. Failed checks retain the shortlist and explain the missing verification.
This option includes linked PR URLs automatically. Saved-item verification
remains controlled by `include_github_status`; its evidence describes the
original saved URL. An export allows at most five GitHub lookups across both
options. Both groups share one client and one eight-second verification
deadline. A rate limit observed while checking saved links also applies to
linked PR checks. Batch status results include `retry_after_seconds` when
GitHub supplies a rate-limit delay. Linking and exporting a PR preserve
self-reported progress.

**Local search** works against the downloaded snapshot. “Find my matches”,
workshop collections and assistant analysis use this index. Choose a local mode
to keep search terms on the server or to search while GitHub is unavailable.

GitHub issues -> SQLite FTS5 + local MiniLM vectors -> reciprocal rank fusion
-> heuristic developer-aware ranking -> optional tool-grounded explanations.
This is a retrieval-augmented application: the agent can retrieve issue evidence
and explain it with source links. Search and recommendations work with the paid
agent disabled. Gemini/Nebius integrations are replaceable; LangSmith is optional.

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
load `.env`; `.env.example` documents application configuration.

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

The expanded local snapshot in `data/corpus-v2.db` contains 3,685 stored issues,
with 3,007 open indexed issues recorded by the V2 Docker workloads. Local data is
not bundled with a clone. See [corpus synchronization](docs/corpus-sync.md) for
the 15-repository configuration, authenticated reads and incremental refresh.

Use `--repos owner/repo,owner/repo` to select sources and `--path PATH` to select
a database. Public API reads can run without a token but have lower quotas.
For incremental changes, pass `--since 2026-11-26T00:00:00Z` with an appropriate
UTC timestamp. This includes closed issues and removes them from search indexes.
`--incremental` maintains per-repository watermarks with an overlapping change
window; truncated deltas are rejected without advancing the watermark. Explicit
`--since` is a separate mode and does not advance incremental checkpoints. Deletions and issue transfers need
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

Hybrid search uses BM25 and cosine candidates with RRF constant 60. API search
uses a fixed 1,000-wide channel window; recommendation reranking uses up to 50
eligible candidates. See [discovery UI](docs/discovery-ui.md) for paging bounds.
Scores are ranking values, not match probabilities. Ties use issue ID after
retrieval; KNN boundary ties can still select a different subset. Language, update age, unassigned and exact good-first-issue-label filters are
available in the API/UI and apply before candidate limits. Keyword search does not need the model.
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
candidates using the stored profile vector, then applies heuristic weights:
cosine 0.45, explicit skill overlap 0.25, difficulty-label match 0.15, recency
0.10 (30-day half-life), engagement/assignment availability 0.05. Cosine is
clipped to [0,1] for scoring. Difficulty is beginner only for `good first issue`,
otherwise unknown with a neutral score. Effort is unknown. Explanations are
factual templates; scores are heuristics, not calibrated success probabilities.
All candidates are scored by exact cosine, including keyword-only candidates.
Recommendations are recorded locally as history. Signed anonymous browser
sessions scope profiles, recommendations and agent evidence to their owner, with
expiry/reset and per-IP quotas. This does not verify GitHub identity. See
[sessions](docs/sessions.md); use the local-only server binding during development.

Real-model search, public GitHub profile extraction and Docker workloads have
been exercised locally. Offline tests use synthetic embeddings and mocked GitHub
data. Independent human recommendation-quality validation remains pending.
Model/dependency setup is required before profile POSTs.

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
API keys. Nebius CLI and HTTP tool calling succeeded in earlier local checks; Gemini
completion and current V2 live-provider UI success remain unverified. See the [LangGraph quickstart](https://docs.langchain.com/oss/python/langgraph/quickstart).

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
installed; mocked protocol checks and earlier live Nebius CLI/HTTP runs passed.
A successful live-provider run through the current V2 browser remains pending.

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

See [V2 container commands](docs/v2-container-memory.md) for the isolated
fake-agent workload and [memory evidence](docs/memory-results.md) for results.
The tested image uses cached CPU embeddings, one non-root worker and no extra
swap. Both caps completed the workload: 2 GiB passed with 904.63 MiB peak;
512 MiB failed the required headroom margin with memory-limit pressure.
The benchmark exercises real graph/tools/memory with fake inference and no
network. It does not verify provider transport or cloud hosting. Historical
v1 agent-disabled results are documented separately and do not override V2.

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


V2-11 local memory measurements are recorded; deployment remains deferred.
Use 2 GiB as the passing local reference. No paid hosting tier is selected.

## V2 validation and remaining work

PR #29 passed four Windows/Linux Python 3.11/3.12 foundation jobs plus Linux
Chromium and Windows Edge browser integration jobs (141 offline unit tests).
Browser CI uses synthetic vectors and controlled agent responses; real-model
container checks are separate. No retrieval-quality gain is established by CI.

- [Evaluation report and limitations](docs/evaluation-report.md): 36-pair
  AI-assisted dev, ablation and 40-pair expanded final-pool results recorded;
  independent qualified validation remains pending.
- [Memory results](docs/memory-results.md): 2 GiB offline PASS; 512 MiB headroom FAIL.
- [Release checklist](docs/final-acceptance-checklist.md): explicit open gates.
- [Deployment preparation](docs/deployment.md): hosting deferred until the end.

For local browser verification, use installed Edge with `--channel msedge` in
all three modes documented in [browser smoke checks](docs/browser-smoke.md).
Downloaded Playwright Chromium is optional locally; CI installs its own browser.
