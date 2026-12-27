# T15 recommendation evaluation

For the organizer runbook, blind reviewer instructions, beginner practice-session
plan, blank templates, and decision rules, see the
[evaluation study protocol](evaluation-study-protocol.md).

## V2-01 compact development batch

The v1 AI-assisted development and held-out reports have already been inspected.
Preserve them as historical diagnostics; neither is sealed final validation.
V2 starts with **36 unjudged pairs** (three synthetic intermediate profiles,
12 candidates each). The same corpus and profiles are reused, excluding every
previously sampled skill-description/GitHub-URL pair, including unlabeled ones.
This is a fresh **development** batch, not fresh repositories, an independent
test set, or a representative random sample of open-source issues.

Preparation records the seed, model, timestamp, serialized source snapshot hash
(before evaluation profiles are added), exclusion-file hashes, candidate source
ranks and the first channel/rank selecting each candidate. Round-robin pooling
has deterministic source ordering, not uniform inclusion probabilities. It favors
the next eligible results after exclusions, so don't compare its metrics directly
with v1 or infer population gains. Scores/rankings are hidden by the labeling UI.
The snapshot and stored baseline rankings remain fixed for later comparisons.

```powershell
# Preparation already completed in the developer workspace. Do not rerun into
# the same output directory. These commands reproduce it in a NEW directory:
.\.venv\Scripts\python.exe -m contribmatch.eval.prepare --source data/contribmatch.db --output data/evaluation-v2-dev --dev-only --pool-size 12 --seed 20261128 --exclude data/evaluation-v1/judgments.json --exclude data/evaluation-v1/judgments.ai.json

# Start here if the batch already exists; q pauses and rerunning resumes:
.\.venv\Scripts\python.exe -m contribmatch.eval.label --data data/evaluation-v2-dev/judgments.json --split dev --rater-id author

# Only after all 36 ratings; missing ratings are never treated as zero:
.\.venv\Scripts\python.exe -m contribmatch.eval.run --data data/evaluation-v2-dev/judgments.json --split dev --output data/evaluation-v2-dev/dev-report.json
```

Label controls: **0–3** rate/save, **f** shows the full frozen issue text without
a network request, **s** skips without inventing a rating, **u** removes the most
recent rating made in this session and revisits it, **?** repeats the rubric,
**q** pauses. EOF/Ctrl+C also preserves accepted ratings. Progress shows completed
ratings; skipped items return on the next run. Previews prefer substantive
Summary/Description/Reproduction sections over submission checklists; use `f`
when details are insufficient. `--preview-chars 1500` increases excerpt length.
Undo is available while the prompt is active, not after the process completes.
Each accepted rating stores self-reported human source, rater ID and UTC time;
reports count provenance and leave legacy/unattributed labels explicit. The CLI
does not authenticate a rater or establish independence. Use a pseudonymous ID.

Take breaks; don't choose the same value to get through the batch. For unfamiliar
issues, expand the text, skip, or ask for rubric clarification. No labels or
quality metrics are manufactured by preparation. Back up judgments.json before
manual edits and do not run multiple labelers against the same file concurrently.
Small pools support exploratory reranking comparisons; candidate retrieval needs
a separate pooled evaluation with coverage limitations. Draw final independent
samples only after model/corpus/ranking choices are frozen. No new dependencies,
model downloads, GitHub requests, or LLM calls are required for this step.

## Scope and safeguards

Freeze the current index and five synthetic skill profiles into a separate SQLite
snapshot. The original database is not populated with evaluation profiles or
recommendation history. Preparation uses the cached local embedding model; no
LLM, GitHub or paid provider calls are made. Keep the generated folder locally
and back up judgments.json; it contains the resumable human annotations.

Each profile has a shared pool of 30 candidates, sampled round-robin from
keyword, semantic, hybrid, label/language and seeded-random retrieval. Rank each
pool with keyword, semantic, hybrid RRF, label/language, personalized before and
after the administrative-title policy, and random (20 seeds). Unmatched keyword
items are placed last by ID. Policy exclusions are placed last for evaluation
so every method ranks the same pool; production recommendations omit them.
Personalized pool ranking tests the reranker in isolation, not production's
50-candidate retrieval stage. Top-10 pool coverage is reported separately.

Three development profiles (90 judgments) and two held-out profiles (60 judgments)
are predefined. Label development first. If tuning, create a new frozen bundle
before judging held-out data; do not reuse held-out labels for tuning. This tiny,
pooled evaluation cannot establish full-index recall or population-level gains.

## Human rubric

Use skill fit, scope clarity and evidence of an achievable contribution:
0 irrelevant; 1 tangential or unclear; 2 relevant and plausibly achievable;
3 strong fit with a clear starting point. Read the full linked issue when the
preview is insufficient. Do not infer qualification from repository language
alone. The label command hides source methods, ranks and scores and saves after
each answer. q exits; rerunning resumes. All profiles assume intermediate
experience (the profile creation default); signals are synthetic, not proof of ability.

## Commands (PowerShell, repository root)

```powershell
.\.venv\Scripts\python.exe -m contribmatch.eval.prepare --source data/contribmatch.db --output data/evaluation-v1
.\.venv\Scripts\python.exe -m contribmatch.eval.label --split dev
.\.venv\Scripts\python.exe -m contribmatch.eval.run --split dev | Tee-Object data/evaluation-v1/dev-report.json
# Freeze any development decisions before proceeding:
.\.venv\Scripts\python.exe -m contribmatch.eval.label --split held_out
.\.venv\Scripts\python.exe -m contribmatch.eval.run --split held_out | Tee-Object data/evaluation-v1/held-out-report.json
```

An existing output directory is never overwritten. For a fresh experiment use
--output and matching --data arguments on label/run. Reports require complete
human labels for the requested split. Metrics are nDCG@10 (graded gains 2^label-1),
MRR@10 and Hit@5 (relevance threshold >=2), per profile and macro mean. A profile
with no relevant items receives zero; review such profiles rather than dropping
them. Random reports the mean over 20 fixed seeds.

## Roadmap regression, observed 2026-11-28

On the existing local index/profile 1, FastAPI #10370 (Roadmap) ranked first
(score about .4785). The title policy excludes exact normalized administrative
titles: Roadmap, Project Roadmap, Release Tracking, Release Checklist. It preserves
actionable titles such as Implement roadmap export API and leaves general search
unchanged. LangChain #41761 then ranked first (about .4348). Weights were not tuned.
The bounded retrieval budget is 1,000 candidates, with 50 eligible candidates
reranked in production. This conservative policy can still miss other tracking
titles or exclude an unusually actionable checklist; review human labels before
expanding it. It is an explicit product rule, not a demonstrated quality gain.

Human labeling and quality measurements are PENDING. No nDCG improvement is claimed.


## Review all questions, then enter ratings together

The optional batch mode prints every currently unrated question in the selected
split, with its full frozen body, profile, title and URL. Methods, ranks and
scores stay hidden. It accepts space- or comma-separated ratings across one or more input lines,
including one rating per line. It shows collected/total progress after each
accepted line, then prints a question-to-rating mapping for confirmation once
the required total is reached.
Only `yes` saves; `edit` starts a fresh draft list, and other confirmation input cancels.
Use 0-3 for a rating or `s` for an uncertain question to revisit later. The exact
number of entries is required across all accepted lines. Invalid or excessive
lines are rejected without discarding entries already collected. No file is
changed before confirmation. `q`/Ctrl+C before
confirmation leaves the original ratings unchanged. A unique pre-batch JSON
backup is written before the existing atomic save. Existing ratings and other
splits remain untouched. Run only one labeler per bundle; an observed file change
while reviewing aborts saving rather than overwriting it.

For AI-assisted relevance interpretation or suggested ratings:

```powershell
.\.venv\Scripts\python.exe -m contribmatch.eval.label --data data/evaluation-v2-dev/judgments.json --split dev --rater-id author --batch --assisted
```

If judgments are made without AI assistance, omit `--assisted`. This flag is also
available in the original one-at-a-time mode. Assistance records
`judgment.source=human_ai_assisted`; the report includes this source count rather
than conflating it with human-only ratings. Human confirmation does not make an
AI-assisted label independent. Neither mode authenticates rater identity.

The current untouched 36-pair dev batch also has a local handout at
`data/evaluation-v2-dev/questions-dev.txt`. It contains the same initial numbered
unrated questions and full bodies, with no retrieval scores. Read it in an editor
and draft ratings before running batch mode. On every resumed run, compare your
draft with the printed order: numbering covers only currently unrated questions
and changes after saving/skipping. Do not apply an old full-batch answer list to
a shortened resumed batch. Keep the human rubric and original issue evidence as
the basis for each final decision. After all labels, use the existing report
command; missing/skipped labels still block metric generation.


The current compact dev bundle contains **36**, not 26, questions. If entering
one rating per line, reaching 26 leaves ten remaining; reaching 36 moves to
confirmation, and `yes` saves and exits. `q` cancels the entire unsaved draft.
After a code update, press Ctrl+C in any old labeler process and restart using
the same command so the new input behavior takes effect. Do not run two labelers.


## Fresh expanded-corpus final pool (protocol v3)

Use [expanded evaluation preparation](expanded-evaluation.md) for the separate
40-42 pair final pool. The old prepare command retains its <=1000-vector guard;
the new command copies and uses the full 3007-vector source, recording bounded
production retrieval windows rather than silently truncating the corpus.
Protocol v3 reporting preserves the ranking freeze, corpus/exclusion provenance,
fixed-pool precision and separate original/conditional retrieval diagnostics.
The real pool-generation command remains user-run until its status is reviewed.

## Global recommendations against GitHub search order

Use the same frozen public issues to compare GitHub's original order and
ContribMatch's reranking. The capture uses the first search page, with up to
30 results per synthetic beginner profile. The baseline preserves GitHub's
order among the eligible issues that both methods rank.

```powershell
.venv/Scripts/python.exe -m contribmatch.eval.prepare_global --split dev --output data/evaluation-v1/global-eval-dev.json
.venv/Scripts/python.exe -m contribmatch.eval.label --data data/evaluation-v1/global-eval-dev.json --split dev --rater-id student-01
.venv/Scripts/python.exe -m contribmatch.eval.run --data data/evaluation-v1/global-eval-dev.json --split dev
```

If `data/evaluation-v1/global-eval-dev.json` already exists, skip `prepare_global`
(it refuses to overwrite), copy the frozen file once per reviewer before running
`eval.label` (omit `--assisted`, because `global_fixed_pool` requires `source=human`),
and pass `--output <path>` to `eval.run` to write UTF-8 JSON directly.

Give the reviewer the labeler prompt, where score and rank are hidden. The
frozen JSON contains both ranking orders and should be kept separate from the
review prompts. Reviewers can use the linked issue when the excerpt lacks
context. Global reports require all ratings to be recorded as human and
attributed to a rater. Rater provenance is self-reported. Treat this as a
comparison within captured candidate pools. Student outcomes such as time
to pick an issue require a separate observation.

## Live mixed-language follow-up

The December 26 live sample showed five Python recommendations for a synthetic
beginner with Python, Rust, and pytest skills. Capture the complete first-page
results delivered to the recommendation endpoint for both queries to see what
it retrieved and which issues it surfaced. Use a new directory for each run.

```powershell
.\.venv\Scripts\python.exe -m contribmatch.eval.capture_global_live --output data/evaluation-v1/global-live-mixed-$(Get-Date -Format yyyyMMddTHHmmss)
```

The capture uses live anonymous GitHub search, the cached CPU embedding model,
and a temporary SQLite database. New captures write `protocol_version: 2` and a
deterministic SHA-256 `capture_id` computed over the canonical JSON encoding
(sorted keys, fixed separators `(',', ':')`, UTF-8, `allow_nan=False`) of the
complete bundle excluding `capture_id`, prefixed with a fixed domain/version
string. `capture.json` keeps both query pages in GitHub order, the IDs unique
to the Rust query, the primary-query GitHub top five, and the endpoint's full
default ordering. The union includes issues that the endpoint filters out or
never ranks within its candidate cap. Timing covers each query and the endpoint
request. A partial response or heuristic-only ranking fails the capture.

Give independent reviewers `review.txt` and a copy of the generated
`review-answers.csv`. Both files carry the packet's `capture_id`: `review.txt`
shows `Capture ID: <capture_id>` in its blind header (without exposing ranks,
scores, group memberships, or query language attribution), and
`review-answers.csv` pre-populates `capture_id` on every row, including
unanswered rows. Each unique GitHub issue gets one shuffled question, with
separate ratings for skill fit and whether the reviewer can name a feasible
first step from the evidence. Keep each reviewer's answers and evidence notes
by question number. After collecting their answers, use `review_order` in the
capture to join the ratings to issue IDs. Record uncertainty, changed issue
state, and disagreements separately.

Use one CSV per reviewer, with the same pseudonymous reviewer ID on every
answered row. Keep the `capture_id` column unchanged on every row (including
rows left blank). Enter both ratings for each answered question. For a yes or
no first-step rating, fill in `action_or_blocker` with the action or visible
blocker. Leave both ratings blank for unanswered questions. Use `?` for
uncertainty. Preserve the question numbers and use the capture that generated
the packet. Rater identity and independence remain self-reported.

After reviewers return their CSVs for a fresh protocol v2 capture, run the report
with their actual filenames (`report_global_live` writes JSON to stdout):

```powershell
$reviewFolder = 'data/evaluation-v1/global-live-mixed-<timestamp>'
.\.venv\Scripts\python.exe -m contribmatch.eval.report_global_live "$reviewFolder/capture.json" "$reviewFolder/reviewer-01.csv" "$reviewFolder/reviewer-02.csv"
```

An existing historical directory such as
`data/evaluation-v1/global-live-mixed-20261226T073818` may be legacy v1; do not
assume v2 binding or rewrite it (use `--allow-legacy-unbound` below if needed).

The report shows counts per reviewer, `protocol_version`, `capture_id`, and
`binding_status`, and keeps individual answers visible. Partial sheets are
accepted with explicit missing counts. Uncertain ratings have their own counts.
Inspect evidence and reviewer disagreements before choosing a product change.

The report also includes completeness across the full captured pool and one
comparison per pair of reviewers. Each comparison gives the number of jointly
answered questions and lists questions where either rating differs. A difference
involving `?` is included for evidence review. These are descriptive counts.
An all-complete result can still contain uncertain ratings and disagreements.
Every captured question retains its individual answers and evidence notes,
including issues outside both top-five lists and the Rust-only group.

For protocol v2 captures, reporting recomputes and verifies `capture_id` from
the canonical capture contents (never trusting the stored ID alone) and
requires a present, valid, matching `capture_id` on every CSV row before
skipping blank ratings. Capture validation rejects tampered captures, invalid
or missing digests, unknown protocol versions, duplicate issue IDs, and ranked
or baseline issues missing from the question mapping. CSV validation rejects
missing, invalid, mixed, or mismatched `capture_id` values (including on blank
rows), duplicate header columns, repeated question numbers, and extra unquoted
cells. `capture_id` provides accidental-mixup detection rather than
cryptographic authentication: anyone editing `capture.json` can recompute the
digest.

Existing protocol v1 captures are preserved without rewriting. Default
reporting rejects v1 captures with migration guidance. To summarize an existing
unbound v1 capture, pass `--allow-legacy-unbound` (or
`allow_legacy_unbound=True` in Python):

```powershell
.\.venv\Scripts\python.exe -m contribmatch.eval.report_global_live --allow-legacy-unbound "$reviewFolder/capture.json" "$reviewFolder/reviewer-01.csv"
```

Explicit legacy v1 reports set `binding_status` to `legacy_unbound` and
`capture_id` to `null`. Capture identity cannot be recovered from old unbound
v1 sheets, so packet matching for legacy v1 artifacts still relies on the
organizer. `--allow-legacy-unbound` never bypasses protocol v2 integrity
failures or unknown protocol versions.

- Count clear-fit issues retrieved only by the Rust query and show their
  ContribMatch positions, including issues absent from the ranked output.
- Compare clear fit and feasible first steps among the two top-five lists.
  Show reviewer counts and missing or uncertain ratings alongside the results.
- Clear-fit issues absent from the Rust query page point to a discovery
  question only when there's independent evidence of suitable missed issues.
  Clear-fit Rust-query hits below the top five warrant investigating ranking
  and the input cap. Clear-fit issues near the top with no feasible first
  step warrant reviewing the issue evidence and starter guidance.

The GitHub baseline uses the primary query while the endpoint can use both
queries. This measures a live end-to-end difference on one profile. Keep it
separate from the frozen same-pool comparison and the workshop pilot.

### Offline diagnostic replay

To inspect how a live global capture filtered candidates, scored them, applied
repository-health adjustments, and reordered the final list for repository
diversity without making any extra GitHub, embedding, or health requests, pass
`--record-replay` during capture:

```powershell
$newCapture = "data/evaluation-v1/global-live-replay-$(Get-Date -Format yyyyMMddTHHmmss)"
.\.venv\Scripts\python.exe -m contribmatch.eval.capture_global_live --output "$newCapture" --record-replay
```

When `--record-replay` is enabled, capture writes an additional private
`replay.json` sidecar (`kind: global_live_mixed_language_replay`,
`replay_version: 1`, bound to the same `capture_id`) alongside `capture.json`.
Default captures without `--record-replay` omit `replay.json` and preserve the
exact `capture.json`, `review.txt`, and `review-answers.csv` formats. Keep both
`capture.json` and `replay.json` private and separate from blind reviewer
material (`review.txt` and `review-answers.csv` never include replay traces,
scores, ranks, or stage attribution).

Run the offline diagnostic CLI against a protocol v2 capture and its optional
sidecar:

```powershell
$reviewFolder = 'data/evaluation-v1/global-live-mixed-<timestamp>'
.\.venv\Scripts\python.exe -m contribmatch.eval.replay_global "$reviewFolder/capture.json" --replay "$reviewFolder/replay.json"
```

Pass `--output <new-path.json>` to write the diagnostic JSON to a new file
without overwriting existing files or aliasing inputs.

The diagnostic report separates:

- **Candidate admission and exclusions**: per-occurrence decisions (`accepted`,
  `excluded` with `duplicate_url`, `duplicate_id`, `duplicate_url_and_id`,
  `meta_title`, or `mirror_snippet`, and `not_examined_after_cap` for rows
  beyond the 30-candidate cap). Items after the cap are reported as unexamined,
  never hypothetically excluded.
- **Recorded GitHub primary baseline vs. same-pool GitHub response order**:
  separates multi-query/cap pool differences from reranking within the admitted
  pool.
- **Metadata-only counterfactual**: reorders the same admitted pool using the
  recorded pre-health non-cosine components and capture-time metadata weights, without
  rerunning discovery or repository health.
- **Recorded semantic base, post-health, and diversity stages**: shows recorded
  per-component score contributions, repository-health deltas, and which issues
  diversity promoted into or displaced from the top five.

Older protocol v2 captures created without `--record-replay` can still be
inspected by omitting `--replay`: `replay_global` reports
`diagnostic_status: limited_no_replay_sidecar`, lists unavailable intermediate
stages explicitly in `unavailable_stages`, and never fabricates historical semantic,
health, or diversity replay. Rank movement, overlap, language counts, and stage
deltas are structural diagnostics only; they do not prove relevance gains or
beginner success without independent human judgments.

## Bounded first-use vs. repeat global-endpoint latency measurement

To diagnose where time is spent on `GET /api/v1/recommend/{profile_id}/global`
without modifying production timing headers, caches, or ranking behavior, use
the opt-in `contribmatch.eval.measure_global_latency` CLI. It keeps one
temporary SQLite database, one fresh `EmbeddingService` instance, one
`create_app` / `TestClient` lifespan, and one synthetic global-only profile
(`Python Rust pytest`, beginner) alive across a `first_use` request and `0..2`
same-app `repeat` requests (default `2`, at most 3 serial requests total).

Recorded-input mode (offline, outbound HTTP blocked, real local CPU model):

```powershell
.\.venv\Scripts\python.exe -m contribmatch.eval.measure_global_latency `
  --capture data\evaluation-v1\live-review\capture.json `
  --output data\evaluation-v1\live-review\latency-recorded.json `
  --warm-requests 2
```

Opt-in live mode (explicit `--live` required; never runs with no arguments):

```powershell
.\.venv\Scripts\python.exe -m contribmatch.eval.measure_global_latency `
  --live `
  --output data\evaluation-v1\live-review\latency-live.json `
  --warm-requests 2
```

The harness writes a bounded, finite JSON report (`schema_version: 1`,
`kind: global_latency_measurement`) exclusively to a new file path inside an
existing parent directory (refusing existing files, symlinks, or input aliases).
Each request records raw monotonic spans with parent/child nesting and inclusive
vs. exclusive accounting:

- **Lazy model load vs. inference vs. encode overhead**: an evaluation-only
  `EmbeddingService` subclass separates `_load_model()` (lazy dependency import
  plus local `SentenceTransformer` construction) from native `model.encode(...)`
  inference and remaining normalization/wrapper overhead.
- **Discovery and repository-health cache activity**: counts actual
  `public_candidates` and `repository_health.observe` loader invocations alongside
  `GitHubReadCache.get` resolutions (`loader_ran`, `cached_value_reused`,
  `shared_inflight_load`, `served_without_loader`) without recording raw cache
  keys. Concurrent health loader spans are aggregated by interval union
  (`wall_union_ms`) rather than summed as serial wall time.
- **Unattributed residual**: computed as `endpoint_total_ms` minus the union of
  contained top-level spans (`candidate_cache_get`, `rank_public`,
  `repository_health`, `diversity`), explicitly reflecting in-process
  `TestClient`/ASGI dispatch, middleware, profile DB read, threadpool/lock wait,
  and response serialization.

Methodological boundaries:

- Measurements use in-process `TestClient` (not internet, browser, or ASGI-server
  latency) and exclude Python interpreter startup and module imports prior to
  harness invocation.
- `first_use` means a fresh in-process model object and empty process-local
  caches, not a cold OS disk/page cache.
- In `--capture` mode, `repository_health.observe` replays captured
  `repository_health` snapshots (or `None` when absent) and is labeled
  `recorded_stub_not_remote_github`; it does not measure remote GitHub health
  latency.
- Failed, HTTP error, partial-discovery (`incomplete: true`), or heuristic
  fallback requests stop remaining repeats immediately, omit the comparison
  summary, and exit nonzero after writing a safe diagnostic report.
- Up to 3 serial requests cannot support p95/p99, SLA, statistical significance,
  or relevance/usefulness claims, and first-use vs. repeat deltas may combine
  model loading and cache reuse effects.

### Separating lazy dependency import from local model construction

Inside `model_load`, the default production-backed encoder records two nested
child spans without changing runtime behavior:

- `model_dependency_import`: times the lazy
  `from sentence_transformers import SentenceTransformer` statement, including
  transitive Python imports and attribute resolution.
- `model_construction`: times `SentenceTransformer(MODEL, device='cpu', local_files_only=True)`,
  including all work performed inside the constructor (not solely file I/O).

Report schema version 1 preserves combined `model_load` and adds a top-level
`model_load_attribution` support summary, per-request attribution, and flat
`first_use_model_*` / `repeat_model_*` comparison timing fields. Existing stage
summaries keep their count and union/exclusive duration fields; consult the
per-request attribution status to distinguish unavailable timings from zero:

- `status`: `measured` when the default encoder loaded the model and both child
  spans succeeded; `not_loaded_this_request` on same-app repeats where the
  already-loaded model was reused (zero load operations, distinct from
  unsupported); `partial_failure` if import or construction failed; or
  `unavailable` (with `unavailable_reason: opaque_model_factory` or
  `external_encoder` and `null` substage timings) when an injected factory or
  external encoder prevents substage attribution.
- `load_overhead_ms`: remaining `model_load` exclusive duration
  (`model_load - union(child spans)`), avoiding double counting.
- `runtime_metadata.sentence_transformers_imported_before_benchmark` and
  `sentence_transformers_module_state_before_benchmark` (`not_loaded`,
  `preloaded`, or `blocked_none_entry`): inspected via `sys.modules` without
  importing or unloading modules. This is process-cache context only, not proof
  that all transitive imports or construction caches were cold.

Run recorded-input attribution in a fresh Python process (for a fresh Python
import context, not a cold OS disk/page cache) with `--warm-requests 2` and a
new output filename:

```powershell
.\.venv\Scripts\python.exe -m contribmatch.eval.measure_global_latency `
  --capture data\evaluation-v1\global-live-audit-20261226T212710981Z\capture.json `
  --output data\evaluation-v1\global-live-audit-20261226T212710981Z\latency-attribution-v1.json `
  --warm-requests 2
```

## Opt-in startup embedding preparation (`EMBEDDING_PREPARE_ON_STARTUP`)

By default, `Settings.embedding_prepare_on_startup` is `False` and `EmbeddingService`
loads its local CPU `sentence-transformers/all-MiniLM-L6-v2` model lazily on the first
semantic encode call.

When `EMBEDDING_PREPARE_ON_STARTUP=true` is set, the FastAPI lifespan awaits one
startup preparation pass on `app.state.encoder` inside `asyncio.to_thread(...)`
before yielding to serve ASGI traffic:

- **Same encoder instance, local-only CPU loading:** preparation calls
  `app.state.encoder.encode(...)` once with a fixed internal non-user string and
  validates exactly one finite nonzero 384-dimensional vector via existing normalization
  (without retaining the text or vector, touching the database, or calling GitHub).
  Subsequent request encodings reuse the already-loaded model on `app.state.encoder`.
- **Startup shifting, not speedup:** preparing on startup moves dependency import,
  local model construction, and one tiny inference from the first semantic request
  into application startup. It does not reduce total compute or prove deployment
  performance.
- **Fail-closed startup and cleanup:** if preparation fails (missing optional
  dependency, local-cache load error, or invalid vector output), startup fails with
  a fixed safe error (`EmbeddingStartupPreparationError`) and suppressed exception
  chaining after closing both `GitHubReadCache` instances.
- **Health and multi-worker notes:** `/api/v1/health` is unchanged (not reachable
  until lifespan yields, and reports actual `_model` presence rather than a separate
  readiness flag). Each ASGI worker process prepares its own model instance,
  increasing per-worker startup time and RAM; deployment startup probe budgets must
  account for this.
- **Benchmarking boundary:** `contribmatch.eval.measure_global_latency` does not
  enable `embedding_prepare_on_startup`; its recorded command measures lazy first-use
  vs. repeat behavior and should not be cited as a startup-prepared benchmark.
- **Cancellation:** cancelling lifespan startup closes the caches and prevents
  serving requests, but cannot stop an already-running model-loading thread.
  That thread may finish after lifespan cancellation; interpreter shutdown can
  wait for it. There is no enforced loading timeout or thread-kill mechanism.
