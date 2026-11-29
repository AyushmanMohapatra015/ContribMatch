# Active implementation status — 2026-11-26

This section supersedes the original planning-only status below.

- T1: scaffolding and editable installation verified; Git/GitHub bootstrap pushed; all four foundation CI jobs passed.
- T2: schema v2 and connection layer implemented; CLI creates database; seven
  production-schema tests pass (constraints, invalidation, close/reopen/delete).
- SQLite feasibility gate: PASS with synthetic 384d vectors, reference RRF,
  FTS escaping, rebuild, vector replacement and backup checks.
- Runtime: Python 3.11.9, SQLite 3.45.1, sqlite-vec 0.1.9.
- T3: async GitHub client implemented; 18 offline tests pass in total.
- Live checks: FastAPI returned 1 open non-PR issue; VS Code returned 100.
- LLM and full five-repo GitHub volume gates: NOT RUN. Embedding model and deployment: NOT RUN.
- T3 merged after four passing PR CI jobs.
- User volume probe: 452 non-PR issues at cap 150; >=500 gate pending higher cap.
- T4 implemented and offline-tested (24 total tests); live database ingestion pending.
- T4 merged after four passing CI jobs; live ingestion output still pending.
- T5/T6 implemented on feat/embeddings-hybrid-search; 29 offline tests pass.
- Next: user installs CPU embedding dependencies, downloads model, indexes data,
  and compares keyword/semantic/hybrid search. Real-model verification pending.
- Keep subscriptions optional or behind small replaceable interfaces.
- User runs long installs/downloads/builds/ingestion and returns output.
- Original master plan remains the execution baseline; provider, evaluation,
  deployment and schedule amendments still need consolidated revision.

---

# CHECKPOINT

## Current Phase
**Phase:** PLANNING COMPLETE
**Status:** ✅ DONE
**Timestamp:** 2026-11-26T17:45+05:30

## Files and Purpose
| File | Purpose | Status |
|------|---------|--------|
| `PROJECT_BRIEF.md` | Original requirements and constraints | ✅ Complete |
| `RESEARCH.md` | Sources, candidate ideas, verified findings, uncertainties | ✅ Complete |
| `DECISIONS.md` | Decision log: project selection, tech stack, scope boundaries | ✅ Complete |
| `MASTER_PLAN.md` | The comprehensive execution plan — 12 sections, all requirements covered | ✅ FINAL |
| `CHECKPOINT.md` | This file — recovery state | ✅ Current |

## Completed Work
- [x] Created planning directory and all checkpoint files
- [x] Researched: job APIs, GitHub API, existing OSS issue tools, LLM costs, embeddings, vector DBs, deployment platforms, eval frameworks, FastAPI+LangGraph patterns
- [x] Compared 5 candidate ideas (ContribMatch, JobLens, DocPilot, PaperTrail, RepoRadar) with weighted scoring
- [x] Selected ContribMatch (weighted score 4.75) over JobLens (4.60) — decisive factor: distinctiveness
- [x] Decided tech stack: FastAPI, SQLite+FTS5+sqlite-vec, all-MiniLM-L6-v2, Gemini API, LangGraph
- [x] Defined scope boundaries (essential / optional / deferred)
- [x] Wrote complete MASTER_PLAN.md with all 12 required sections
- [x] Ran final consistency audit — plan is internally consistent and feasible
- [x] Marked MASTER_PLAN.md as FINAL

## Selected Project
**ContribMatch** — Semantic open-source issue recommender with LLM agent
- Matches developers to OSS issues using hybrid search (BM25 + embeddings + RRF) + personalized scoring
- LangGraph agent with 4 tools for analysis and explanation
- SQLite (FTS5 + sqlite-vec) for zero-infrastructure hybrid search
- FastAPI backend, Docker deployment, evaluation pipeline

## First Implementation Task
**T1: Project Scaffolding** → immediately followed by **T2: Database Schema + Connection**
- Set up repo, virtual environment, install dependencies
- Create SQLite database with all tables, FTS5, sqlite-vec, triggers
- Target: first 2–3 hours of Day 1

## Feasibility Gates (Run First on Day 1)
1. sqlite-vec + FTS5 coexistence (1h)
2. Gemini API free tier tool calling (30min)
3. GitHub API issue volume ≥500 across 5 repos (15min)

## Remaining Assumptions (Need Hands-On Verification)
- Exact Gemini model identifier (check Google AI Studio on Day 1)
- sqlite-vec + FTS5 FULL OUTER JOIN works in Python 3.12's SQLite (verify in Gate 1)
- Gemini free tier rate limits sufficient for development pace (verify in Gate 2)

## Continuation Prompt (for Implementation Phase)
```
Read the following files in order:
1. d:\Project_RAG_Main\planning\PROJECT_BRIEF.md
2. d:\Project_RAG_Main\planning\CHECKPOINT.md
3. d:\Project_RAG_Main\planning\DECISIONS.md
4. d:\Project_RAG_Main\planning\MASTER_PLAN.md

Planning is COMPLETE. The project is ContribMatch — a semantic open-source issue
recommender with LLM agent. The MASTER_PLAN.md is FINAL and contains the full
execution plan with 12 sections.

Begin implementation starting with:
1. Run the 3 feasibility gates (Section "Early Feasibility Gates" in MASTER_PLAN.md)
2. T1: Project Scaffolding
3. T2: Database Schema + Connection

Follow the day-by-day schedule in Section 2 of MASTER_PLAN.md. Refer to the task
breakdown in Section 10 for acceptance criteria and verification methods.
```

## T7 update

T5/T6 PR #3 merged after four successful CI jobs. T7 search and health API,
Pydantic configuration/contracts, lifespan initialization and Swagger implemented
on feat/search-health-api. 35 offline tests pass. User-run server/model/index
verification remains pending. Next planned work: T8 developer profiles and T9
personalized recommendation ranking after reviewing live search outputs.

## T8/T9 update

T7 PR #4 merged after four successful CI jobs. T8/T9 implemented on
feat/profiles-personalized-ranking with 39 passing offline tests. Manual and
GitHub profiles, stable username refresh, stored profile vectors, five-signal
reranking and template explanations added. User API output confirmed zero
issues; local inspection confirms sentence-transformers is not installed.
User must install/download, ingest, index, restart server, then verify real
search and profiles before claiming end-to-end completion. No LLM agent yet.

## T10 update

T8/T9 PR #5 merged after four passing CI jobs. User verified MiniLM shape
(1,384), 752 ingested issues, 752 indexed vectors, and real profile/recommendation
HTTP 200. Data-volume gate passed. FastAPI roadmap ranking first is an observed
relevance weakness to analyze during evaluation, not proof of quality.
T10 optional LangGraph graph and four read-only tools implemented. Agent package
installation became available during implementation; compiled-graph offline tests
run without provider keys. Live provider gate remains pending. CLI only; T11 API
and cross-turn memory are not implemented. Provider/model must be configured.

## Provider checkpoint / Nebius

Google live attempts returned partial, zero tools, agent_execution_failed.
Root cause is NOT established; do not call it a free-tier failure. Offline
Google construction/binding succeeds. Safe exception type/origin diagnostics
were added but user has not yet supplied that updated live output.
T10 PR #6 merged after four green CI jobs. New feat/nebius-provider isolates
Nebius ChatOpenAI construction behind existing factory. No retrieval/ranking
changes. Factory/credential tests pass; actual protocol roundtrip requires
optional package (one local test skipped until installed), and live gate needs
user key/model/balance confirmation. CI installs extras for protocol testing.
Resume: inspect Nebius PR CI, user installs nebius extra and provides model ID
(no key in chat), run offline protocol test, then one live explain_match test.

## T11 update

PR #7 adapter CI passed and was merged. Nebius live attempt stopped before
inference because langchain_openai was absent; not a quota problem. CLI setup
messages improved. Dependency became installed during this turn; 55 offline
tests pass with none skipped, including actual adapter mock HTTP roundtrip.
T11 opt-in single-turn API implemented on feat/agent-chat-api with disabled
by default behavior, per-process concurrency guard, safe failures and local
profile fallback. Memory explicitly deferred. User must restart the server in
the terminal containing provider variables and AGENT_ENABLED=true for live test.
No paid calls were made by the assistant. Live Nebius verification pending.

Live Nebius CLI completed with one explain_match call and no failure codes; T11 HTTP returned 200 success. PR #8 merged after four green CI jobs. Follow-up fix distinguishes local IDs from GitHub issue numbers and exposes unknown difficulty. Prompt compliance still requires live/evaluation verification. Next master-plan task: T12 minimal UI.

## T12 update

PR #9 four CI jobs passed. Minimal local FastAPI UI added on feat/minimal-web-ui:
profile creation, recommendation cards, search modes and credit-acknowledged
agent form. 57 offline tests pass; JavaScript syntax check passes. Browser
verified keyword search (10 real results) and manual-profile recommendations
(10 results, new local profile ID 2) using agent-disabled preview on port 8001.
No paid calls. Enabled agent UI/mobile/GitHub-username browser flows pending.
User found Nebius budget option; confirm enforcement vs alerts before relying
on it. Next: T13 reliability and remaining UI checks, then deployment/evaluation.

## T13 reliability update

PR #10 initially had log-only conflicts and no CI; reconciled with main and
pushed 5ebf882 to trigger checks. T13 on fix/reliability-edge-cases (stacked on
UI until its checks finish). 64 tests pass; JS syntax passes. Added cached
profile warning fallback, no-public-signal handling, no-vector model-free search,
accurate fallback method, per-item snapshot timestamps, malformed-call guards,
provider construction fallback, nonblocking busy-encoder fallback and UI timeout.
See docs/reliability.md for deliberate deviations and unresolved limits.
No paid calls. Next: deployment/memory verification and evaluation; remaining
mobile/enabled-agent UI checks should accompany polish.

PR #10 subsequently passed all four CI jobs and was squash-merged. Reliability branch reconciled with main, preserving T13 additions over identical UI content.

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

## T15 update — 2026-11-28

PR #12 passed all four CI jobs and was merged. T15 tooling and roadmap regression
fix are implemented on feat/retrieval-evaluation. See docs/evaluation.md.
Next: prepare the frozen local bundle, label development then held-out pairs,
return both reports for review. T15 quality acceptance remains pending human
labels; do not claim measured gains. No provider calls required.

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

## V2-01 — compact development evaluation tooling (2026-11-28)

Reviewed continuation draft is the working direction; unresolved provider/billing
claims require applicable verification before use. V2-01 now supports dev-only
12-candidate pools, seeded sampling and skill/URL exclusions against prior v1
bundles, with source-selection provenance. Prepared data/evaluation-v2-dev:
36 unjudged pairs, cached real CPU encoder, no paid/network requests. V1 artifacts
and the working DB preserved. Human development labels/baseline report pending;
no quality improvement claimed. Label UI: previews/full text, progress, skip,
session undo, atomic per-rating save, EOF/Ctrl+C resume and rater provenance.
82 offline tests and SQLite gate passed locally. No-mistakes CLI unavailable;
normal tests/diff review and PR CI are the validation path. See docs/evaluation.md.
Next: user rates compact batch, then eval.run --data ... --output ...; measure
V2-02 changes against frozen baseline after labels, not against historical v1.
If adopting a new encoder later, final evaluation must follow that choice.
Restricted-demo still prohibits enabled agent until explicitly changed/tested.

## V2 evaluation deferred; independent freshness work — 2026-11-28

User explicitly deferred human labeling. Keep data/evaluation-v2-dev untouched;
V2-01 human baseline and measured V2-02 ablations remain pending, not complete.
Advanced independent V2-04 slice: --incremental per-repo persisted overlap windows,
closure reconciliation, truncation detection without checkpoint advancement,
and --status local counts. New bootstrap snapshots may be capped explicitly.
Added docs/corpus-sync.md with copied-DB user-run network/indexing commands.
Broader corpus expansion/actionability fields are still pending. No live refresh,
paid calls or evaluation labels performed. PR #17 has four green CI jobs; next
branch is stacked on it until parent integration. Local tests cover closure vector
invalidation, repeat sync, overflow and failed-request checkpoint preservation.

## V2-04 repository expansion — 2026-11-28

PR #18 all four CI jobs passed. User live sync successfully reconciled Ruff;
then unauthenticated quota stopped FastAPI and left three repos unattempted.
Copied DB verified locally: 969 stored, 758 open, 758 vectors; only Ruff has a
sync watermark. Embedding the successful subset was safe, but does not establish
complete refresh. Added opt-in baseline/additional/expanded sets (5/10/15),
validated repo names, offline list, auth-presence guard and unattempted counts.
Verified candidate metadata via official GitHub API; excluded disabled trackers
Django and golang/tools, added Go/Java alternatives. Actual expanded collection,
indexing and >=2,500 volume gate remain user-run and unverified. Original DB,
evaluation labels and frozen baseline untouched. Actionability fields and
expanded evaluation sampling remain pending V2-04 work. docs/corpus-sync.md has
safe token reuse and long commands. No-mistakes executable remains unavailable;
normal tests/SQLite gate and CI used instead.

## V2-04 completion — 2026-11-28

PR #19 passed all four CI jobs. Reviewed user expansion output and verified the
copied DB directly: 15 repos, 3,685 stored / 3,007 open issues, 3,007 vectors,
15 sync watermarks; no collection failures. V2-04 corpus volume/freshness workflow
and actionability API deliverables achieved for data/corpus-v2.db, not the default
v1 DB. Some bootstrap snapshots capped; no complete-backlog claim. Added required
RecommendationResult fields updated_at, freshness_bucket, assignee_count and
comments_count; retained existing score_components and weights. Recency thresholds
<=30 / <=90 days are exact elapsed-time snapshot observations. Difficulty unknown
and null effort remain conservative. Tests cover boundaries, counts and API
updates. All 90 tests and SQLite gate pass. UI presentation remains V2-10.
Evaluation V2-01 labels and V2-02 measured ablations stay explicitly deferred;
expanded-corpus evaluation preparation still needs a separate >1,000-item design.
No paid/network calls or original/evaluation DB modifications this task.

## V2-05 runtime tooling checkpoint — 2026-11-28

PR #20 passed all four CI jobs. Started optional runtime-only experiment on
feat/embedding-runtime-benchmarks; production encoder/Docker remain unchanged.
Added read-only frozen inputs, separate local export with artifact hashes, isolated
Torch/ONNX workers, normalized384 parity threshold .999, timings, process RSS and
version/provenance reports. Prepared 57 texts from copied expanded corpus; no
labels/index changes. docs/embedding-benchmarks.md contains isolated .venv-bench
CPU install/export/run commands delegated to user. Real exports, parity, latency,
process memory and 512MiB/2GiB container gates remain UNMEASURED. Sentence
Transformers ONNX imports Torch; cannot imply a Torch-free runtime or hosting
savings. Keep MiniLM/PyTorch unless evidence and deployment gate justify change.
V2-01 labels/V2-02 quality remain deferred; Experiment B is not started.

## V2-05 measured decision — 2026-11-28

PR #21 passed all four CI jobs. User completed isolated installation/export/run.
Verified model artifact manifest, input hash, report/worker agreement and all57
paired vectors. Parity passes (min cosine .9999999999992943). Warm medians Torch
3.1061s vs ONNX3.0994s (~.21%); process peaks586.5MiB vs821.6MiB (+40.08%).
Decision KEEP_CURRENT_PYTORCH via V2-05 explicit fallback: skip Docker integration
of this ST ONNX wrapper, no new model, no production changes. ST ONNX imports
Torch; five batches/Windows RSS cannot establish hosting or tail-latency claims.
Recorded evidence hashes/versions/limitations in docs/embedding-benchmarks.md.
V2-05 experiment/review checkpoint complete; Docker gates remain unexecuted for
ONNX, not passed. Final deployment image/corpus must still be memory-tested.
Next independent task: V2-06 session identity/ownership before any multi-turn work;
V2-01 human labels and V2-02 measured ranking remain deferred at user request.
No further long installs/benchmarks are needed now.

## V2-06 session ownership — 2026-11-28

Implemented on feat/session-profile-ownership after PR #22's four green CI jobs.
Schema v3 adds signed anonymous sessions and per-session GitHub profile uniqueness.
Web profile/cache/recommendation/agent routes and model tool arguments enforce
owner scope; legacy unowned profiles preserved for local CLI/eval but HTTP404.
Cookie forgery/expiry returns401 and clears it; rolling7-day idle/30-day max TTL,
reset cascade, secure hosted settings, same-origin mutations and bounded per-IP
request windows implemented. Limits are per-process request quotas, NOT financial
caps; V2-07 remains next. Browser API clients must keep cookies between requests.

Final local validation:107 tests, four Edge desktop/mobile scenarios, enabled-agent
consent/partial/fallback (fake provider), SQLite gate, dependency and diff checks.
Migrated a NEW real-corpus backup at data/session-v3-check/contribmatch.db, v2->v3:
15repos/3,685issues/3,007vectors/2profiles/15history rows preserved; vectors bit-identical,
FK check clean. Original corpus/default DBs and frozen evaluations untouched.
Automatic approval review initially hit a usage limit; retry after user continuation
succeeded. No paid/GitHub calls. docs/sessions.md explains migration/config/limits.

V2-06 local boundary achieved; hosted security and budget gates are still pending.
Do not repeat backup into the existing migration-check path. Older profiles are
not adopted by a new anonymous browser; create an owned profile through the API.
Production stays PyTorch; V2-01/02 labels/quality remain deferred. Next: V2-07
persistent provider budget reservations before dispatch, with conservative usage.

## V2-07 provider spending controls — 2026-11-28

Implemented on feat/provider-spend-controls, stacked on V2-06. Schema v4 creates a
persistent SQLite `provider_budget_ledger`; before constructing a paid model the
HTTP agent atomically reserves worst-case four-turn cost against UTC daily/lifetime
USD and request limits. Positive prices for the selected model and explicit
allowances are required; otherwise the agent returns 503. Insufficient allowance
returns 429. Complete runs with valid usage refund; failures, missing usage and
crashes retain the full reservation. Model turns<=4, tools<=5, output<=1024;
local input representation bounded by UTF-8 bytes, with provider serialization
uncertainty documented. Sanitized agent metadata logging added; LangSmith stays
off for browser content. No paid provider call, billing change, or reindex.
113 offline tests passed including atomic concurrency, restart, migration and API
fail-closed checks. PR #24 passed all four CI jobs. Gemini diagnostic is separately
deferred; it is not a release blocker. User-deferred eval labels/deployment remain.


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
