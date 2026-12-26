# Draft task: one deadline for live starter evidence

Packet type: **STATIC source snapshot, not a runnable checkout**. Dependencies,
the app factory, fixture imports and unrelated modules are intentionally absent.
Use the supplied files to draft a patch; do not invent omitted implementations.
No Python, virtualenv, installation, test, network or paid-provider commands are
authorized for this task. Supply proposed verification commands instead.

## Goal and scope

Give `contribmatch.api.search.check_issue(repo, number, github_id)` one shared
eight-second monotonic budget for GitHub evidence retrieval. Its existing
sequential stage caps can sum to about thirteen seconds. Keep each existing
stage cap, clamped to the remaining total budget; skip optional calls when no
budget remains. Preserve known evidence and conservative readiness guidance.
This is a cooperative async/network budget, not a hard guarantee for database
lookup, synchronous processing, response serialization or event-loop scheduling.

Non-goals: website/UI, ranking/retrieval changes, human-evaluation metrics,
hosting, agents/providers, schemas/migrations, new dependencies, caching,
background jobs, parallel fetching, broad refactors, or GitHub publication.
Do not implement architectural changes; list any required change as a question
for user approval. Independent ratings and student outcomes remain pending.

## Baseline and allowed files

Baseline: `28f65ba581601f7a1f8488a6e90e8ad7d553b460` on local branch
`fix/102-live-issue-identity`. Initial tree was clean. This branch contains the
identity fix; locally known `origin/main` is still `b3c16bf`. No fresh remote
query was made, so do not assume the identity PR merged. Draft against this
exact baseline and disclose if integration should wait for publication.

`MANIFEST.json` records the baseline, role, byte count and SHA-256 of every
supplied source. Files are under `baseline/` with repository-relative paths.
The diff must use repository-relative paths, without the `baseline/` prefix.

Only these files may change:

- `contribmatch/api/search.py`
- `tests/test_api.py`
- `docs/reliability.md` (only the new live-evidence budget behavior)

Read-only context:

- `contribmatch/services/github_client.py`
- `contribmatch/services/contribution_brief.py`
- `contribmatch/services/issue_activity.py`
- `pyproject.toml`

Do not modify or add other paths. Request a narrowly justified missing excerpt
if needed. The supplied planning workflow is context, not an editable target.

## Actual architecture and interfaces

Both FastAPI GET routes delegate to the same async function:

- `/api/v1/search/{issue_id}/start`: SQLite resolves repository, number and ID
  before calling `check_issue`.
- `/api/v1/search/global/start`: query `repo`, `number`, `github_id` calls it
  directly. Keep these signatures and input validation unchanged.

`check_issue` owns one anonymous
`GitHubClient(token='', max_retries=0, max_wait=0)` async context. It currently:

1. Awaits `get_issue(repo, number)` under `LIVE_ISSUE_TIMEOUT=4`.
2. Requires exact integer ID/number, matching canonical URL (case-insensitive),
   valid state/assignees, and no `pull_request`. Mismatch returns safe `502`
   before supporting requests. Sets timezone-aware `checked_at` immediately
   after verification.
3. For an open issue, awaits `issue_blockers(repo, number)` under two seconds,
   then `issue_timeline(repo, number)` with its default three-second budget.
4. Computes `issue_activity`, `blocking_dependencies`, `identify_workflow`,
   and `availability`. When status is `no_conflict_observed`, it verifies
   `get_repository(repo)` under `LIVE_REPOSITORY_TIMEOUT=1`, then applies
   `repository_availability`.
5. Awaits `contribution_guide_url(repo)` under `LIVE_GUIDE_TIMEOUT=1`.
   If workflow is known and readiness verified, it calls `get_repo_context(repo)`
   under two seconds. Builds a sourced `brief` from completed evidence.

Successful JSON keys remain `state`, `checked_at`, `assignees`, `guide`,
`activity`, `brief`. Preserve nested field shapes and meanings.

Important existing signatures/behavior:

- `issue_blockers(repo, number) -> tuple[list, bool]`.
- `issue_timeline(repo, issue_number, *, timeout=3) -> tuple[list, bool]`.
  It fetches first/last pages within its own timeout, returns first-page events
  with `complete=False` if a later page fails/times out, and raises when no
  first-page evidence exists. Use its timeout parameter to preserve this
  partial-result behavior; a competing outer cancellation can lose that data.
- Context/repository reads and dependency/timeline methods are existing
  GitHub client operations. Do not change the shared client's implementation.
- Dependency coverage is `complete`, `partial`, `unavailable`, or `not_checked`;
  timeline coverage is `complete`, `partial`, or `unavailable`.
- Known closed/locked/blocker/assignment warnings take precedence over general
  confirmation. Missing required activity/dependency checks must not become
  `no_conflict_observed`. Missing repository verification must defer edits.
  Optional guide/root absence alone must not fabricate readiness warnings.

## Invariants and failure modes

- Preserve existing initial failures: `504` for a timed-out initial issue,
  `503` with sanitized `Retry-After` for its rate limit, `502` for failed or
  mismatched identity. No brief is returned for an unverified initial issue.
- After initial verification, evidence timeouts should return `200` with the
  verified issue state/timestamp and available evidence, using existing
  coverage/readiness vocabulary. Do not erase known blockers or related PRs.
- Use an event-loop monotonic deadline for the total budget; wall-clock UTC
  remains only for the observation timestamp. Add a patchable total-budget
  constant (suggested `LIVE_CHECK_TIMEOUT=8`). Keep existing stage constants
  and their monkeypatch compatibility.
- Do not start another GitHub operation after budget exhaustion. Prevent
  unawaited coroutines when skipping calls, negative timeouts, or fresh budgets
  between stages. Ensure client cleanup on all paths.
- Cancellation from the caller must propagate. Do not catch `BaseException`
  or swallow `asyncio.CancelledError`, spawn detached tasks, or retry.
- Preserve anonymous GitHub access, same-origin/redirect restrictions, bounded
  pagination, URL provenance checks, lock/repository checks and source labels.
- Do not alter saved progress, sessions, contribution exports, or paid access.

## Acceptance and regression scenarios

Add meaningful regressions to existing tests using the existing app fixtures,
`httpx.MockTransport`, patched small budgets and controlled async events. Avoid
eight-second sleeps and brittle exact-time comparisons on Windows.

1. A healthy open/closed issue preserves response structure and existing
   guidance. Existing identity/redirect, lock and repository tests remain valid.
2. The initial issue hangs: safe `504`, no supporting calls. A rate limit still
   preserves `Retry-After`; identity mismatch still stops before support calls.
3. Multiple individually permitted slow stages consume a single shared budget;
   request logs prove a later stage cannot obtain a fresh full budget.
4. A known blocker survives exhaustion in a later stage, keeping its citation
   and `blocked_by_open_issue`. A slow guide does not discard earlier results.
5. Timeline page one contains a related PR; the final page hangs. Preserve the
   PR with partial coverage and defer/retain the appropriate warning. Exercise
   the real `issue_timeline` implementation through the mocked transport.
6. Budget expires before dependency/timeline/repository verification: required
   missing evidence cannot produce edit guidance. No later remote calls start.
7. Budget expires before an optional guide/root: preserve verified readiness
   and available sources without inventing optional evidence.
8. Caller cancellation propagates and closes the client. No work remains
   detached. Cover both start routes where behavior could differ; the shared
   implementation should keep their semantics aligned.

Proposed first local check (user runs after patch review/integration):

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_api.py -q
```

Then, if focused results pass and review justifies it:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
```

Baseline handoff reports 231 tests previously passed before this packet. That
is historical evidence, not verification of your draft. Do not claim any new
test execution or improvement in relevance, beginner completion or hosting.

## Required returned deliverables

1. `proposal.patch`: one small unified diff against the exact allowlisted
   baseline, with tests and the scoped reliability documentation update.
2. `REVIEW.md`: rationale, touched symbols, assumptions, unresolved questions,
   compatibility notes, deadline/partial-result/cancellation reasoning and
   proposed focused commands. Explicitly state tests were not executed.
3. Identify the baseline commit/hashes used and every changed path. Flag any
   required out-of-scope dependency, architecture or paid-access request rather
   than adding it. No generated archives, replacement checkout or rewritten
   whole files; no instructions to execute returned code automatically.

The local assistant will treat all returned content as an untrusted proposal,
inspect it against the actual repository, and request user-run verification
before making any success claim. The user retains publishing control.
