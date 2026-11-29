# Implementation log

## Foundation verification

Local runtime: Python 3.11.9, SQLite 3.45.1, sqlite-vec 0.1.9.

`scripts/verify_sqlite.py` passed using synthetic normalized 384-dimensional
vectors. It checks hybrid RRF against an independent Python calculation,
different hybrid rankings, literal FTS inputs, stable issue IDs on UPSERT,
close/delete invalidation, open-only FTS rebuild, vector replacement, and
SQLite backup integrity with working FTS and vector queries.

Observed restriction: vec0 KNN rejects multiple ORDER BY terms. Materialize
the KNN results before applying deterministic distance/ID ordering. Boundary
ties in the initial KNN candidate selection remain a separate consideration.

Subscriptions must remain removable: no provider-specific retrieval, ranking,
or database logic. LangSmith stays optional; hosting/provider decisions await
account checks. The web-agent handoff had no live browsing, so its pricing
and model recommendations are research leads rather than verified facts.

Scaffolding created; user editable installation and pip check passed. No
LLM gate, GitHub volume gate, model download, deployment, or memory benchmark
has passed yet. Full production schema is the next implementation task.

## T2: database schema and connection

Implemented schema v1, foreign-key enforcement, WAL, extension loading with
loading disabled afterwards, and atomic schema initialization. CLI initialized
`data/contribmatch.db`. Three unittest cases passed. Synthetic hybrid gate
re-ran successfully. Open-only FTS uses a matching content view for rebuilds.
Text/state changes invalidate vectors; metadata-only comment updates retain them.
Profile changes also invalidate profile vectors. Embedding ingestion must refresh
vectors when repository language/topics change; that service is not implemented.
Git is not initialized and no remote repository has been created.

## Repository preparation and database review

Prepared README, MIT LICENSE (ContribMatch contributors), CONTRIBUTING,
PR/issue templates, expanded gitignore, line endings and CI. GitHub Actions
matrix targets Windows/Linux and Python 3.11/3.12; hosted runs are pending.
README explicitly separates working foundation from planned features.

Database review fixed repository-context invalidation. Schema v2 includes a
transactional v1 migration; the existing local DB was migrated successfully.
Seven tests pass, including migration preservation, profile/repository
invalidation, and rollback consistency. Offline hybrid gate passes.
CI installs a non-editable package and initializes outside checkout to verify
SQL package resources. That clean hosted install is not yet verified locally.
No Git repository initialized, remote created, commits made or files published.

## GitHub coordination

Remote: https://github.com/AyushmanMohapatra015/ContribMatch.git (initially private).
Remote was empty when checked. Bootstrap on main, then focused feat/fix/docs
branches and pull requests. Commit and push coherent verified changes. User
runs lengthy operations. GitHub CLI authentication needs repair; Git remote
access succeeds through existing Git credentials.

## T3: GitHub REST client

Foundation CI passed on Windows/Linux, Python 3.11/3.12. Work continued on
feat/github-client. Async HTTPX client provides issue, repo and user reads;
Link pagination; PR filtering before limit; ID deduplication; incremental
state=all defaults; safe same-origin redirects; timeouts; bounded transient
and rate-limit retries. Long quota waits return retry_after rather than
retrying early. Error messages omit response bodies and credentials.

18 offline tests pass (7 database + 11 client); offline SQLite gate passes.
Live unauthenticated reads: FastAPI returned 1 open non-PR issue, VS Code
returned 100. Thus FastAPI-specific 100-issue acceptance is infeasible with
current data; the 100-issue behavior was verified on VS Code instead.
Full five-repo >=500 volume gate remains user-run via github_probe.
The restricted Windows async test process stalled; elevated offline test
run completed in under one second. No paid providers were contacted.

## T4: issue ingestion

Merged passing T3 PR #1 and started feat/issue-ingestion. User's full probe
collected 452 issues at 150/repo; higher cap is the next volume experiment.
T4 adds payload validation, batch deduplication, stable UPSERT, stale snapshot
protection, per-repo transactions, and CLI summary counters. Explicit --since
fetches all states; no automatic watermark is advanced from a capped batch.
Issue transfers are rejected pending reconciliation, not silently reassigned.
24 offline tests pass, including HTTP-to-database integration, idempotency,
closure invalidation, stale data handling, and atomic rollback. Live storage
and >=500 volume gate remain user-run. Next: T5 embeddings, then T6 search.

## T5/T6: local embeddings and hybrid retrieval

Merged T4 PR #2 after four successful CI jobs. Added lazy cached CPU MiniLM
encoder, normalized 384d vectors, batched idempotent indexing, and source
rechecks under a write transaction to avoid publishing stale embeddings.
Added materialized SQL BM25/cosine candidate retrieval, RRF (k=60), literal
FTS input, deterministic final ties, and keyword/semantic/hybrid CLI modes.
29 offline tests pass, including production SQL, source changes during
encoding, invalid vectors, model mismatch, and closed issue exclusion.
Real model installation/download, live indexing and relevance comparison
remain user-run. No API layer or personalized reranking is implemented yet.

## T7: FastAPI search and health

T5/T6 CI passed Windows/Linux on Python 3.11/3.12 and PR #3 was merged.
Added API factory/lifespan, Pydantic settings and response contracts, per-request
SQLite connections, query validation, health/database diagnostics, safe 503s,
and keyword/semantic/hybrid routes. Per-process search lock protects lazy model
load/inference. 35 offline tests pass including docs/OpenAPI and HTTP failure
cases. Current Starlette emits an httpx TestClient deprecation warning; tests
pass without additional dependencies. Live model/server verification pending.

## T8/T9: profiles and recommendation ranking

Added public owned-repo language/topic signals (up to 50 repos, no proficiency
claim), manual profiles, stable username UPSERT, atomic profile-vector writes,
and API routes. Reranking follows five planned weights over hybrid candidates,
with exact cosine for every candidate. Scores/components and grounded template
explanations returned; unknown difficulty/effort are not fabricated. History
is persisted. 39 offline tests pass, including Python vs Rust ranking changes,
validation, encoding failure atomicity and mocked GitHub signal extraction.
Live three-user profile checks and real embedding relevance remain pending.
Reported user 503 was explained by missing sentence-transformers dependency;
the active database also has no ingested issues. Setup commands remain user-run.

## T10: optional agent tools and graph

Verified user live outputs: 752 ingested/indexed issues and successful real model
profile/recommendation requests. T8/T9 merged after four green CI jobs.
Implemented four read-only tools, same GitHub client for live status with bounded
cache, isolated Gemini factory, bounded LangGraph model/tool loop and CLI.
Compiled graph tested with scripted models; no real provider requests made.
Five-call budget, deadline, safe partial fallback, and observed citation list are
implemented. Memory is deferred and final prose is not schema-constrained;
provider structured-output and tool-calling gate remains explicitly pending.
CI installs agent extras so graph tests cannot silently skip there.

T10 diagnostic fix: partial results now expose safe failure_codes for timeout, provider quota/auth/model/request failures, tool errors and unobserved citations. No raw exception details are returned. 46 tests pass. Actual user failure remains undiagnosed until the new output is supplied.

Further partial diagnosis: offline Gemini construction, tool binding and graph compilation pass with a placeholder key and no API requests. Failure responses now expose exception class and terminal function name, never raw exception text or paths; 46 tests pass. User live output is required to distinguish provider failure from runtime integration errors.

## Nebius adapter

Added optional ChatOpenAI factory branch using documented Token Factory URL,
explicit model/key, Chat Completions, 1024 output tokens and bounded timeout.
Google failure remains unresolved; checkpoint retained. Tests: 50 discovered,
49 pass, one protocol test skipped locally pending optional package installation.
CI installs both extras to run it. Live Nebius calls not made; no key available.

## T11 and CLI setup diagnosis

Confirmed missing langchain_openai caused generic CLI setup error before any
Nebius inference. Improved CLI dependency hints. Adapter PR #7 merged after
four green CI jobs. T11 exposes opt-in single-turn HTTP agent requests, blocks
concurrent turns, checks profiles before model construction, returns explicit
partial envelopes and local fallback. No memory claim; thread_id input rejected.
All 55 tests pass without skips after dependency became available, including
provider protocol test and API success/failure/no-spend guards. Live model/API
checks remain user-run. No inference credits consumed by assistant tests.

Live verification passed for CLI and T11. Observed generated text confused local ID 513 with GitHub #41761 and inferred difficulty from core label. Added explicit GitHub number/repo/difficulty evidence and prompt rules; regression fixture uses unequal IDs. No further paid calls made.

## T12 minimal web UI

Implemented packaged static HTML/CSS/JS at /, profiles, recommendation/search
cards and agent form. Credit consent required, disabled agent respected, no
automatic paid calls. Text-safe rendering, GitHub-only links, CSP and no CDN.
57 tests pass, node --check passes. Browser tested real keyword results and
manual profile/recommendation flow; local profile 2 created, normal history
stored. First model load was slow but completed. Agent-disabled preview used
no credits. Responsive CSS present; mobile/paid-agent browser checks pending.

## T13 reliability and edge cases

Resolved PR #10 progress-log merge conflicts; CI started. Implemented six new
failure integration tests and malformed/excessive tool-call regression; 64 tests
pass. Search handles absent vectors without a model and reports keyword fallback
correctly. Rate-limited profiles reuse cached signals with warnings; empty
public signals ask for manual input. Safe constructor failure and busy encoder
fallback avoid raw exceptions/unbounded fallback waits. UI waits bound to 90s,
consent reset at paid submit, source timestamps shown per card. No paid retries
or calls. Reliability matrix records deferred ranking/UX checks and plan changes.

## T14 packaging checkpoint

PR #11 merged after four passing CI jobs. Added non-root CPU Docker image,
allowlisted context, localhost Compose on 8002, separate WAL-safe DB backup,
real local embedding workload and cgroup memory/state diagnostics. Compose
config validates. Docker engine was not running, so no image build or memory
measurement is claimed. User runs docs/docker-memory.md at 2GB then 512MB;
agent stays off, no credentials passed. Render deployment is still pending.
Three helper tests pass. README encoding normalized to UTF-8 for reliable edits.

Docker build follow-up: user build reached dependency installation, then failed
on files.pythonhosted.org filelock metadata (15-second read timeout), not an
observed compatibility failure. Increased pip timeout to 120 seconds/retries 5,
added BuildKit pip cache mounts and separate Torch layer. User cached rebuild
and actual memory gate remain pending. No paid provider requests involved.

Second Docker retry: CPU Torch installed successfully; isolated setuptools
bootstrap then failed with TLS EOF to pypi.org. Docker now checks the existing
setuptools>=68 backend and installs without build isolation. Offline local
wheel build (--no-deps --no-index --no-build-isolation) passed, as did Compose
validation. Actual Linux image retry/memory gate still pending; user should
run the documented short PyPI HTTPS probe before spending time on the rebuild.

Docker network diagnosis: plain container PyPI TLS handshake times out even
with IPv4 forced. Windows urllib PyPI succeeds (200), Docker example.com HTTPS
succeeds (200), DNS IPv4 results match, and both report no urllib proxy types.
This is a selective Docker-to-PyPI connectivity failure, not evidence of a
package incompatibility. Pause long builds; restart Docker Desktop/retest,
then compare a trusted alternate network before changing app dependencies.
Do not disable TLS or reset/prune Docker data. Memory gate remains pending.

Network root-cause isolation: default Trixie/OpenSSL3.5.9 PyPI handshake
fails, but TLS1.2 and P-256 diagnostics succeed with certificate validation.
Bookworm/OpenSSL3.0.22 reaches PyPI with default TLS. Selected supported
python:3.11-slim-bookworm without TLS overrides. Removed temporary MTU network.
Rebuild now passed Torch and local-package metadata stages; dependencies are
downloading normally. All 67 offline tests pass. Full build/memory still running.

## Verified Docker results — 2026-11-28

Assistant took over network/build commands at user request. Bookworm base
fix built successfully with default TLS; all 67 regressions pass. Local real
model workloads passed at 2GiB (peak814460928 bytes) and512MiB (peak417738752),
no OOM, health healthy. Warm p95 1.254s/1.437s; each run five profiles and25
warm searches, including5 concurrent. Agent disabled; no paid requests.
Stopped test containers/removed temporary network; preserved original DB,
backup and image. PR #12's source CI passed all4 jobs. docs/memory-results.md
records reproducible evidence/limits. Packaging/search memory gates achieved;
agent-inclusive memory and Render deployment remain pending. Next: evaluation
(T15) and remaining deployment decisions, rather than more blind network retries.

## T15 — evaluation infrastructure and roadmap policy

Added snapshot preparation, five synthetic profiles, 150 blind human judgments,
shared-pool baselines and guarded metrics reporting. Added exact administrative
title exclusion to personalized ranking without changing weights. Confirmed
FastAPI Roadmap moved out of profile 1 recommendations; LangChain #41761 is first.
No paid calls or fabricated labels. Human evaluation pending.

## T16 acceptance integration — 2026-11-28

PR #13 passed four CI jobs and was merged before this feature branch. Reviewed
Agent 1's four acceptance scenarios and reproduced them. Integrated tests with
whole-token fake embeddings and a fixed ranking clock; real storage/indexing/
API behavior is exercised. All 75 local tests and SQLite gate passed.
See docs/acceptance-workflow-tests.md. No production code or paid calls changed.
T15 now also has 150 local AI-assisted diagnostic judgments and reports in
data/evaluation-v1; these are not independent human validation. Remaining MVP
work: review Agent 2 audit, remaining browser checks, deployment and final docs.

## MVP readiness update — 2026-11-28

PR #14 merged. Reviewed Agent 2 audit and discarded superseded/incorrect findings.
Finished Agent 1's browser harness, corrected page-error capture and shutdown,
and added opt-in Edge/Chrome channels. Server-only and all four Edge scenarios
passed locally with synthetic data and zero provider calls. Chromium binary
was missing; Edge was used successfully without another download.
Added optional RESTRICTED_DEMO shared Basic-auth gate, >=32-character secret,
paid-agent prohibition and aggregate-only unauthenticated health probe. Tests
verify protected routes and rejection paths. All 77 tests and SQLite gate pass.
Added architecture, corrected audit/checklist and deployment preparation docs.
Deployment explicitly deferred by user until the end. Remaining: actual cloud
setup, persistence verification, Docker rebuild after production changes, and
real GitHub/enabled-agent browser paths if claiming those verified. AI-assisted
quality reports remain local diagnostics, not independent human validation.

## V1 final verification — 2026-11-28

Staying on v1; v2 planning explicitly deferred. Rebuilt image bccb7b9 passed
2GiB real-model workload, no OOM, peak589299712 bytes; warm p95 .517s.
Latest image 512MiB not retested. Real GitHub profile browser flow passed
on copied DB; synthetic profile/recommendations survived container restart.
Restricted access verified in temporary network-isolated container, removed.
Extended browser runner checks enabled-agent consent and actual API partial/
fallback rendering using a failing fake provider. Zero paid calls. Live-provider
success rendering remains unverified. Deployment remains the final step.

## V2-01 implementation — 2026-11-28

Integrated reviewed continuation planning draft with a compact fresh development
workflow. Preparation preserves old defaults, supports --dev-only/--pool-size/
--seed/repeatable --exclude, and records hashes/selection sources. Created local
36-pair unlabeled bundle from current index with both v1 judgment files excluded.
Added labeling progress, substantive previews, full frozen text, skip, session
undo, per-rating provenance and interruption recovery. Reports include provenance
counts and support direct UTF-8 --output. New behavior tests cover deterministic
exclusions, unchanged source/prior artifacts, complete ranking coverage, no
fabricated labels, skip/undo/resume and interruption persistence. 82 tests and
SQLite verification passed; paid provider/model downloads not used. Human labels
and quality comparisons remain pending. Planning files are draft evidence,
not verification of external subscription terms or public-release readiness.

## V2-04 first slice: resumable freshness — 2026-11-28

At user request checkpointed evaluation instead of manufacturing ratings. Added
persisted ingestion sync state, five-minute overlap, oldest-stored-update fallback
for prior snapshots, non-PR limit lookahead, all-state deltas and fail-closed
truncation. Added local corpus status and operational documentation. Store then
checkpoint ordering allows safe retry after interruption; bootstrap caps explicit.
Actual GitHub refresh and broader corpus collection delegated as long commands;
no claims of expanded data, measured ranking gain, or full upstream reconciliation.

## V2-04 expansion configuration — 2026-11-28

Reviewed PR18 CI and verified partial live copied-corpus results. Added opt-in
15-repo corpus with 10 new choices after official API metadata checks, preserving
baseline defaults. CLI lists selections offline, validates names before opening
DB, can require a local token, and reports repos never attempted after failure.
Tests cover set semantics, malformed/duplicate inputs, parser conflicts,
non-mutating auth refusal and quota-stop summaries. Long collection/indexing
commands delegated; no live corpus expansion or quality gain claimed.

## V2-04 actionability completion — 2026-11-28

Verified expanded copied corpus gate at 15 repositories / 3,007 open vectors and
issues with persisted sync watermarks. Added additive recommendation schema/service
fields for stored issue update time, elapsed recency bucket, snapshot assignees
and comment counts; preserved ranking formula and existing score components.
No effort or difficulty inference added. Ninety offline tests and SQLite gate
passed, including exact 30/90-day boundaries, future clamp, API serialization,
assignment/comment refresh and unchanged scoring contract. Recorded coverage
limits and separation from original corpus/evaluation artifacts in corpus-sync.md.
No additional install/index/network workload required for the field addition.

## V2-05 benchmark tooling — 2026-11-28

Verified PR20 CI; implemented optional offline same-model CPU backend comparison
without production integration. Added deterministic read-only input freezing,
Torch reference weight preservation during export, artifact hashes, worker process
isolation, .999 minimum cosine checks, warm/cold timing and observed RSS reports.
Tests validate geometric parity oracle, malformed vectors, reproducible sampled
input output, source preservation and artifact tamper detection. Prepared local
57-text workload. Long dependencies/export/real runtime measurement delegated to
user; no measured performance or memory-tier claim. no-mistakes executable remains
unavailable; repository offline tests and PR CI are used instead.

## V2-05 runtime decision review — 2026-11-28

Reviewed live benchmark artifacts and recomputed .999 parity gate with exact
worker/report and manifest/input hash verification. Retain PyTorch: median warm
batch difference~.21%, observed ONNX peak~40% higher; noisy Torch outliers and
sequential load timings explicitly qualified. Recorded results and source hashes
without committing generated text/vector/model artifacts. No ONNX Docker trial,
production encoder change, new model, reindex or model-quality claim. Optional
V2-05 fallback exercised; final production Docker memory validation still pending.

## V2-06 session identity and ownership — 2026-11-28

Added schema v3 migration (v1/v2 supported) preserving legacy data/vectors with
transactional FK validation/rollback, session records, owner-scoped usernames and
cleanup triggers. Signed cookie lifecycle, same-origin checks, bounded IP limits,
request-scoped agent tools and owned cached-profile fallback prevent cross-user
reads/overwrites. Trusted CLI/evaluation remains unscoped; eval migrates copies only.
Adjusted acceptance tests to retain owner cookie/secret across restarts, rather
than granting new anonymous clients ownership. New HTTP/real-schema tests cover
foreign/cache/tool denial, forged cookies, idle/max expiry, reset isolation and
cleanup, quota capacity, storage errors, hosted cookies and migration preservation.
107 offline tests, four Edge browser scenarios, fake-provider consent/fallback,
SQLite and dependency gates passed. Real expanded corpus BACKUP v2->v3 preserved
counts and vector bytes; original/evaluation databases untouched. No paid calls or
new dependencies. Docs include operator-hosted flags and request-quota limitations;
public paid usage is not enabled and spending controls remain V2-07.

## V2-07 persistent provider allowance — 2026-11-28

Added schema v4 ledger, atomic pre-dispatch reservations and conservative
reconciliation, configured USD rates/day/lifetime and request quotas, four-model
turn ceiling, local input size guard and 1024-token provider output caps. The
HTTP agent now fails closed before provider construction for absent/insufficient
allowance. SQLite ledger survives restart and simultaneous workers. Agent logs
contain only request ID, state, latency, counts and sanitized exception metadata.
CLI calls and other API-key users remain outside the ledger; provider-side hard
stop and hosted validation remain required before public paid access. Added
docs/agent-spend-controls.md and offline regression tests; 113 tests pass. No
provider call, download, reindex or production database migration was made.


## V2-08 bounded conversation memory � 2026-11-28

Implemented on feat/agent-conversation-memory, stacked on PR #24 (four CI jobs
passed). Schema v5 adds session/profile-owned agent_threads and rolling
agent_turns; FK cascades delete history on session expiry/reset/profile deletion.
HTTP accepts thread_id, returns memory_enabled=true, rejects unknown/foreign/
expired/profile-mismatched threads before paid dispatch. Successful exchanges
only, six messages, 800 UTF-8 bytes/message, seven-day idle TTL; oldest exchanges
trimmed before the existing context guard. Historical citation provenance is
bounded and preserved as snapshot evidence. SQLite turn leases prevent concurrent
workers writing a thread, with stale-worker protection and crash expiry.
120 offline tests, SQLite hybrid gate, pip check and diff checks pass. No live
provider request, download, reindex, or corpus migration performed. API continuity
is ready; browser continuity belongs to V2-10. V2-01/02 human labels, Gemini live
diagnosis and deployment remain deferred. Next: V2-09 bounded read-only GitHub
repository context with strict path validation and untrusted content handling.


## V2-09 repository context tool � 2026-11-28

Implemented on feat/repository-context-tool, stacked on PR #25 (all four CI jobs
passed). Fifth read-only tool get_repo_context reads a public default-branch
root listing or CONTRIBUTING.md at root/.github/docs. Strict repository/path
allowlist, public metadata check, no redirects/download URLs/submodule target
fetches; responses streamed under a 256 KiB decompressed cap. Output text <=4 KiB,
root <=50 entries, 15-minute successful-result cache capped at 100 entries.
All tool evidence is escaped inside untrusted_github_content delimiters; only
source html_url fields authorize citations, excluding links embedded in bodies.
Context URLs are generated from validated repo/ref/path. System prompt explains
untrusted guidance and snapshot limits. Existing UI text rendering retained.
130 offline tests pass, plus SQLite gate, pip check and diff check. Anonymous
live GitHub smoke: astral-sh/ruff root 758 bytes; guide 4096 bytes (truncated).
The live check caught double decoding of gzip in the new streaming reader; fixed
and covered by compressed-response and decompressed-byte-limit regressions.
No paid-provider call, install, download, database migration or reindex required.
See docs/repository-context.md for boundaries and remaining prompt-injection
limitations. Next: V2-10 UI filters, score factors, data-flow notice and browser
thread continuity. Human evaluation and deployment remain user-deferred.


## V2-10 discovery UI and conversation continuity � 2026-11-28

Implemented on feat/discovery-ui-filters, stacked on PR #26 (four CI jobs passed).
Shared language/max_age_days/unassigned_only/good_first_issue_only filters apply
before keyword/semantic channel candidate limits and recommendation pool cap.
Filtered vectors use exact cosine over eligible local rows; unfiltered service
retrieval and heuristic weights are retained. HTTP search uses a fixed 1000-wide
candidate window and offset paging (up to 1000 fused results); recommendation
paging covers the existing up-to-50 pool. Responses expose offset/has_more and
snapshot badges; score weights now come from the ranking service.
UI includes filter controls, ten-row pages, weighted meters, snapshot labels,
loading indicator, per-session sample clones, data/privacy notice and reset.
Browser chat carries thread_id in page memory; new/profile-changed/reloaded or
expired conversations clear continuity, with fresh credit consent on every send
and no automatic paid retries. Reset calls the real session deletion endpoint.
135 offline tests passed, SQLite gate/pip check/diff check passed. Edge desktop/
mobile baseline (four scenarios), real HTTP partial/fallback fake-provider check,
and new v2 filter/pagination/meter/loading/clone/privacy/chat/reset scenario all
passed. Chat-success/expiry browser responses are HTTP stubs; API/graph memory
has separate fake-model tests. No live-provider success or quality gain claimed.
Desktop/mobile screenshots inspected; cramped mobile header corrected. Screenshots
are ignored under data/browser-v2/. No paid request, dependency install, model
download, database migration or reindex. See docs/discovery-ui.md and browser-smoke.md.
Next: V2-11 final container memory gates; deployment remains user-deferred to the
end. V2-01/02 human labeling/quality conclusions remain deferred.


## V2-11 offline container memory harness - 2026-11-28

Prepared on feat/v2-container-memory-gate, stacked on PR #27 (all four CI jobs
passed). V2-11 is NOT complete: image build and 2 GiB/512 MiB measurements are
user-run long tasks. Deployment remains deferred to the end; no tier selected.
Added compose.memory.yaml as a separate contribmatch-memory-v2 project with no
ports/network, one CPU/worker, no extra swap, read-only benchmark scripts and
separate copied DBs. Production entry point/default agent setting unchanged.
Benchmark factory imports Gemini/Nebius integrations but injects only a local
fake chat model; real LangGraph/tool evidence, session ownership, budget ledger
and follow-up memory are exercised with real cached embeddings. Workload adds
filtered search/recommendation checks. Benchmark status marker and Docker network
checks prevent accidental dispatch to a normal paid-provider server.
Report helper retains image ID, source commit, health/OOM/cgroup evidence and
writes failures too. PASS requires full offline workload, healthy/living state,
zero OOM/swap and at least 12.5% headroom; missing evidence is UNVERIFIED.
141 offline tests, SQLite gate, pip check and diff check pass. Docker Compose
validated both cap configurations without builds/startups. no-mistakes executable
remains unavailable; normal checks and PR CI used. No live provider or image build.
Prepared fresh WAL-safe expanded-corpus copies, each 3685 stored issues:
data/v2-memory/2g-01/contribmatch.db and data/v2-memory/512m-01/contribmatch.db.
These destinations exist now; do not repeat backup into them. User commands and
limits: docs/v2-container-memory.md. Original DBs preserved. User should build
once, run 2 GiB and send report, then run 512 MiB only after 2 GiB passes. Capture
logs/diagnostics on failures; never overwrite report files or prune the caches.
Historical memory results are marked v1 only; V2 verdict pending. Live-provider
transport/tracing and hosted hardware are outside this offline gate. Human
labels/quality decisions and deployment remain deferred.


## V2-11 measurement and V2-12 integration update - 2026-11-28

PR #28: all four CI checks passed. Reviewed the user-run 2 GiB report at
`data/v2-memory/2g-01/report.json`: full offline workload PASS, 3007 open/indexed
issues, peak 948572160 bytes (904.63 MiB), 1143.37 MiB headroom, healthy, no OOM
and no extra swap. Image/source identity and timings: docs/memory-results.md.
This is fake-agent/real-embedding local evidence only. 512 MiB remains pending;
run the existing 512m-01 commands without rebuilding or overwriting reports.
Deployment remains deferred; no hosting tier chosen.

V2-12 adds Linux Chromium / Windows Edge browser CI on Python 3.12, alongside
the existing four-job unit/API matrix. The three browser modes consistently
accept --channel; default is bundled Chromium. All baseline desktop/mobile,
real API fake-provider fallback, and V2 controls/chat lifecycle checks passed
locally in Edge. CI uploads synthetic screenshots for seven days. No production
data, real model download or provider credentials are used in these jobs.
Human labels/ablations/final quality, live-provider UI success, hosted HTTPS,
512 MiB capacity and final release reconciliation remain open. No quality gain
or complete V2-11/V2-12 claim. no-mistakes executable unavailable; regular
checks and PR CI provide validation.

Validation: 141 offline tests passed; SQLite gate, pip check and git diff check
passed. Local Edge passed all three browser modes. Remote CI follows in PR.


## V2-11 measured capacity and V2-13 release evidence - 2026-11-28

PR #29 all six checks PASS (four foundation, Linux Chromium, Windows Edge).
Reviewed 512m-01 report: full workload completed, healthy, zero OOM/swap, but
headroom gate FAIL. Peak 536879104 bytes (512.008 MiB), memory.events max=12627;
no 512 MiB capacity approval. Same tested image as the 2 GiB passing run.
Keep current PyTorch runtime; 2 GiB is the passing local reference, not a hosted
capacity guarantee or paid tier selection. No new benchmark/build is needed now.

V2-13 documentation reconciles stale README implementation/ownership/sync/live
provider/memory statements, current release checklist, historical audit notice,
measured memory table and deployment caveats. docs/evaluation-report.md records
36 fresh dev pairs, 0 rated, and distinguishes fixed-pool reranking from future
expanded retrieval evaluation. Human labels/ablations/final sample remain deferred;
no metrics or independent quality gain fabricated. Hosted verification and final
demo remain open. Current V2 live-provider browser success also remains pending.

Local Playwright Chromium is optional when every smoke mode uses --channel
msedge. Cleanup command documented, not run automatically: playwright uninstall
for .venv-browser (no --all); Edge and CI browsers are unaffected. This may remove
other downloaded Playwright browser assets used by that installation too.
No runtime change, LLM request, deployment, model download or DB/label edits.


## V2-01 human evaluation resumed with batch labeling - 2026-11-29

User requested all questions first and all ratings entered at the end, with
optional AI assistance and their own final decisions. Added opt-in eval.label
--batch: full frozen unrated questions, exact-length 0-3/s list, review mapping,
yes confirmation, edit/cancel, preservation of prior ratings/other splits,
pre-save unique backup and changed-file detection. Existing sequential mode
remains. --assisted records human_ai_assisted provenance in either mode;
AI-assisted decisions are not independent human validation. No paid API needed.
Generated ignored data/evaluation-v2-dev/questions-dev.txt with all 36 currently
unrated questions; actual judgments file byte-for-byte unchanged. Numbering on
resume covers only remaining unlabeled questions; do not reuse stale numbering.
Human labeling is now resumed at user request, not completed. Quality ablations,
final sample and deployment still open. Nebius live-browser success remains
pending; earlier submitted JSON was search and ledger had zero requests.

Validation: 146 offline tests passed, including batch confirmation/cancel/invalid
input/skip/resume/backup/provenance/concurrent-change checks. CLI help, pip check
and diff checks passed. no-mistakes executable unavailable; standard PR CI used.


## Batch input correction and requested rating reset - 2026-11-29

User reported repeated prompting after 26 responses. Inspection found 36 dev
pairs and zero saved ratings. Earlier batch mode rejected individual input lines
because every line had to contain all ratings. Fixed collection across lines
(one rating per line or pasted space/comma groups), collected/total progress,
rejection of excessive/invalid lines without losing the draft, and automatic
transition to mapping confirmation at the exact total. yes saves/exits; q
cancels the unsaved draft. No arbitrary 26-question cutoff introduced.
Preserved an ignored pre-reset backup in the dev bundle. No saved ratings needed
clearing; all 36 remain unlabeled. Original corpus and historical v1 labels
untouched. Old labeler processes must be interrupted/restarted by the user.

Validation: 148 offline tests passed, including 36-entry multiline completion
and invalid/excess-line recovery regressions. No actual evaluation labels saved.


## V2-01 labels verified and V2-02 diagnostic comparison - 2026-11-29

Verified 36/36 dev labels saved (12 per profile), all human_ai_assisted. Generated
ignored data/evaluation-v2-dev/dev-report.json with the existing reporter. No
label/provenance edits. Macro nDCG@10: label_only .8255, semantic .7883,
personalized .7276, hybrid .7098, keyword .7251, random .5600. Personalized does
not win; these assistant-guided developer judgments are not independent human
validation. Original frozen corpus has 752 vectors, not the expanded 3007.

Added eval.ablate for read-only frozen-snapshot/in-memory diagnostics using
stored vectors and frozen timestamps, no downloads/providers/production changes.
Baseline replay must match the stored ranking. H2 skill coverage, H3 diversity
(.05 per prior same-repo selection), and H2+H3 produce .6929/.5791/.5617 nDCG;
do not adopt those tested variants. Current production ranking retained. H1
clean query changes candidate selection but both old/new top tens have zero
judged items for every profile; top-50 judgment overlap 1 -> 2 is not a quality
metric. H1 relevance/cumulative +H1 comparison remains unresolved. No automatic
promotion to label-only or statistical gain claim from this small assisted set.

Reviewed report: data/evaluation-v2-dev/ablation-report-reviewed.json (aggregate
provenance, configuration and source hashes). Intermediate ablation-report.json
preserved. docs/evaluation-report.md contains actual baseline/ablation values and
limitations; README/checklist reconciled. Next: fresh expanded-corpus pooled
candidate evaluation preparation. Current eval.prepare rejects >1000 vectors;
extend the protocol explicitly rather than silently truncating 3007 to fit.
Final unassisted/independent validation, live-provider browser success and hosted
deployment remain open. Human dev labeling is now complete with AI assistance.

Validation: full offline suite and five targeted ablation tests passed (153
current tests, including final report-overwrite regression); pip/diff checks
passed. Original judgments hash matches the reviewed ablation report.


## V2-03 expanded final-pool protocol ready - 2026-11-29

PR #33 all six CI checks verified. Added eval.prepare_expanded for the whole
expanded index; source preflight: 3685 stored, 3007 open, 3007 compatible vectors.
Actual preparation remains a user-run model-backed command, NOT run by agent.
Separate read-only-source SQLite backup; copied snapshot migrations/profiles only.
Two historical held_out skill profiles, seven predeclared candidate sources,
union of unseen top3 per source plus fill to20 -> 40-42 fresh pairs. Exact
skills/URL exclusions cover v1 original, v1 AI, completed v2 dev (even unlabeled
prior pairs). held_out is a compatibility name, not proof of unseen profiles or
independent ratings. No existing labels/corpus changed or model reindexed.

Freeze records dev decision hash, weights, implementation/dependency hashes,
retrieval windows, corpus/source hash, seed, source ranks and query vectors.
Current production kept; H1 candidate variant experimental. Model revision is
explicitly unpinned. New report separates fixed-pool metrics from original-top10
coverage and conditional-unseen P@3; original P@10 stays null unless all10 judged.
No full-index recall, unjudged-as-zero, or final quality result claimed.
Progress/failure checkpoints and full frozen handout are generated by preparation.
Output directories never reused; preserve failed attempts and use fresh paths.
See docs/expanded-evaluation.md for the long user command and recovery protocol.

Approximate progress: ~90% implementation; ~80-85% validated release. Remaining:
real final-pool preparation/judging/report (AI provenance explicit), H1 quality
assessment without final tuning, controlled V2 live-provider browser success,
hosted billing/HTTPS/storage/restart checks (deployment deferred to end), final
demo/docs/default-branch reconciliation and optional public-repo history review.
Percentages are estimates, not measured task-completion metrics.

Validation: 158 offline tests passed, including >1000-vector handling, source
preservation, exact pair exclusions, deterministic repeat sampling, failure
checkpoints, incomplete-label rejection and unknown-original-precision reporting.
CLI help, pip check and diff checks passed. No real final pool prepared yet.


## Final assisted evaluation and controlled-test evidence reviewed - 2026-11-29

All 40 final labels saved, each human_ai_assisted; saved final-report.json equals
fresh calculation exactly. Prior exclusions/snapshot/ranking checks were verified
and implementation hashes still match. Final macro fixed-pool nDCG: personalized
.7197, hybrid .7046, semantic .6792, keyword .5938, label_only .5174, random .5292.
Original top10 coverage .3-.7; all original P@10 null, unjudged not zero.
Conditional unseen P@3 is reported separately. Dev and final scores are not a
before/after gain (different profiles/corpus/pooling). No production tuning or
independent expert-validation claim. docs/evaluation-report.md now includes both.

Dedicated live test ledger has one reconciled Nebius request, UTC timestamp
2026-11-28T16:25:55.859936+00:00; 1927 input/114 output tokens; app accounting
$0.000227 vs $0.006029 reserved. Two successful history messages. Backend success
verified, browser rendering/provider invoice not independently verified. No new
paid call. Keep the consumed one-request quota; no ledger resets for retries.
PR #34 all 6 checks verified; docs/checklist updated. No runtime/label changes.

User policy: ask for explicit per-task approval before native Computer Use or
local browser automation. User reports Computer Use disabled. Continue terminal,
file and offline checks within authorized scope; do not invoke a local validation
pipeline that could take over the desktop. GitHub CI browser jobs run on remote
runners, not this PC. Remaining: direct live-browser response evidence (prefer
existing response over another paid run), hosted billing/HTTPS/storage/restart
verification at end, final demo/default-branch and optional publication review.
