# Reliability behavior

All automated checks are offline; provider/GitHub failures use mocks. No LLM
credits are required for this suite.

| Condition | Behavior |
|---|---|
| Empty corpus or vector index | Semantic returns no results without loading a model; hybrid falls back to keyword retrieval and labels the method accurately. UI offers setup/broader-query guidance. |
| Invalid/unknown username | Input validation or safe 404; user can enter skills manually. |
| No usable public language/topic signals | 422 asking for manual skills; no meaningless profile is saved. Manual skills can supplement empty public signals. |
| GitHub rate limit | Honor retry interval; reuse cached public signals for an existing username with an explicit warning. Preserve existing manual skills when not replaced. No cached profile means 503 with Retry-After. |
| Live issue identity mismatch | Both start endpoints return safe 502 before requesting blockers, timeline, repository metadata or guides if the returned ID, number or canonical URL does not match. Transferred issues and renamed repositories require checking the current GitHub location. |
| Unknown issue lock status | Preserve known availability warnings; otherwise ask the contributor to confirm readiness before editing. Only explicit `locked=false` permits edit guidance. Successful issue checks include `checked_at` for when the issue response was verified. |
| Live starter evidence budget | Both start endpoints share one 8-second monotonic cooperative budget across GitHub evidence requests, clamping each stage cap (issue 4s, blockers 2s, timeline 3s, repository 1s, guide 1s, root context 2s) to the remaining budget and skipping later calls once exhausted. Initial issue timeout still returns safe 504; later timeouts return 200 with verified state/timestamp, preserved partial evidence (including first-page timeline events), and conservative readiness guidance. Caller cancellation propagates and closes the HTTP client. This cooperative async/network budget does not cap SQLite lookup, synchronous processing, serialization, or event-loop scheduling. |
| Starter timeline and dependency evidence | `issue_activity` requires the verified issue `repo` and `number`, literal `complete=True`, and a list container to report `complete` timeline coverage. Comment claims must come from a valid human actor (`User` with non-empty `login`), non-future ISO timestamp within the inclusive 30-day window, string body, and canonical ASCII HTTPS comment URL matching the verified issue (case-insensitive `repo`, positive numeric comment ID, no query/extra fragment/userinfo/port/dot-segment/escape tricks). Cross-referenced PRs and issues must have valid structure, `open`/`closed` state, positive integer `number` (rejecting `bool`), and matching canonical GitHub URLs (cross-repository PRs remain visible). `blocking_dependencies` similarly requires a list container, literal `complete=True`, and valid `open`/`closed` issue records without `pull_request` (validating closed rows too before trusting coverage). Malformed rows, invalid/future timestamps, or foreign URLs downgrade coverage to `partial` (`confirm_first`) while preserving separately verified positive warnings (`blocked_by_open_issue`, `check_existing_work`) and normalized deduplicated URLs; well-formed non-qualifying events (bots, old or ordinary comments, closed PRs, ordinary issue cross-references, irrelevant event types) do not reduce coverage. |
| Structured repository context and starter citations | `get_repo_context` returns bounded root-only `entries` (`<=50` validated `{path, type}` objects with `type` in `file`/`dir`/`link`, classifying symlinks, submodules, and external targets as `link` without exposing target URLs or bodies) alongside `<=4096`-byte untrusted display `content` and conservative `truncated` reporting; file-guide responses omit `entries`. Root paths containing slashes, backslashes, `.`/`..`, ASCII/C1 controls, DEL, or Unicode line separators (`U+2028`/`U+2029`/`U+0085`), duplicate root names, or unsafe default branches are rejected with `GitHubError` while normal Unicode filenames and slash/hash/space/Unicode branches remain usable. `build_brief` derives `starting_point` and README `setup_reference` strictly from validated structured `entries`, matching `repository`/`root_listing`/empty `path`, and canonical `https://github.com/<owner>/<repo>/tree/...` URLs—never falling back to parsing `content` when `entries` is missing (legacy context), malformed, or foreign. `contribution_guide_url` and `build_brief` require canonical same-repo `https://github.com/<owner>/<repo>/blob/...` URLs with at least two tail segments and reject host confusion, userinfo, ports, queries, fragments, control characters, traversal/dot segments, encoded slashes in the filename, or empty tails without fetching candidate URLs. |
| GitHub read cache saturation or shutdown | Each `GitHubReadCache` instance bounds admitted pending keys to `capacity` and active concurrent loads to `min(capacity, max_concurrent_loads)` (default `4`), coalescing queued and active same-key waiters while keeping valid cache hits serviceable at saturation. New keys above capacity or any call after `close()` starts raise `GitHubCacheUnavailable` without calling the loader: required global recommendations return safe 503 with `Retry-After: 1` (a local retry hint, not a GitHub quota reset), optional secondary/broadened queries keep primary results and set `incomplete=true`, and optional repository-health lookups degrade to missing observations without altering scores. `close()` is terminal and idempotent, cancelling and awaiting active and queued loads cooperatively; direct uncached searches and separate cache instances are outside per-cache bounds. |
| Optional repository-health evidence | Repository-health observations require verified public, non-archived, non-disabled repository metadata matching the requested `full_name` before reading issues or comments. Only canonical repository issue/comment URLs, assessable human/bot actors, valid timestamps, and literal `complete=True` comment pages can support activity or reply claims; malformed or mismatched metadata returns `None` without caching or rank boosts, malformed/foreign comments block negative reply conclusions while preserving separately verified timely replies, and unexpected errors or caller cancellation still propagate. Observations include additive provenance (`observed_at` as the sampler's UTC cutoff, plus `sources.repository_url`, verified UTC `sources.pushed_at` or `null`, and up to two inspected `sources.issues` records with `issue_url`, `outcome`, `comments_coverage`, and first validated `reply_url` or `null`). Cached observations (900-second TTL) retain their original `observed_at` and citations without refreshing on cache hits; `no_timely_member_reply_observed` reflects only the inspected comment page rather than full GitHub history, and a recorded `pushed_at` timestamp is not proof of current maintenance. |
| Model missing/incompatible | Safe 503; keyword search remains usable. Models are lazy-loaded, never downloaded at API startup. |
| Stale source data | Search/recommendation results carry per-issue indexed_at; UI marks snapshots older than 24 hours and links to GitHub. This is not a live status guarantee. |
| Malformed tool arguments / excessive batch | Partial result; no malformed/budget-exceeding batch executes. No automatic paid retry. |
| Provider setup/runtime failure | Safe partial 503 with local recommendations if possible; no raw credentials, exception paths or bodies returned. |
| Busy encoder during agent fallback | Skip fallback instead of waiting on a potentially abandoned inference thread. |
| Stalled browser request | Abort client wait after 90 seconds, restore controls and warn that server work may continue. No automatic retry; credit consent is consumed when submitting an agent request. |
| Concurrent paid agent turn | 429 per process; keep one worker and localhost binding. This is not an account-level dollar cap. |
| SQLite contention | SQLite busy timeout is 10 seconds; API database errors return safe 503. We do not replay an entire transaction after uncertain failure. WAL reduces contention but does not eliminate locks. |

## Deliberate plan adjustments and limits

The original planning table suggested trending fallback for absent skills,
automatic paid retries after malformed output, and fail-fast model/token network
checks on startup. Current behavior asks for explicit skills, returns safe partial
results without extra paid attempts, and permits offline startup. This preserves
keyword availability and avoids unexpected provider spending.

Rare-skill boosting, repo diversification, contribution suitability and roadmap
filtering belong to ranking evaluation; current scores are heuristic. The observed
FastAPI roadmap result is still an evaluation failure candidate. Do not describe
the recommender as validated yet.

CPU inference threads cannot be forcibly canceled by the async turn deadline.
Cold start may be slow, and ordinary search/profile inference still serializes
behind the model lock. Mobile and enabled-agent UI walkthroughs are still pending.
No authentication or multi-user spending controls exist; do not expose this
development server publicly. Nebius budget enforcement must be checked in-account.

## Release-readiness update

Administrative roadmap titles are now filtered from personalized results.
Optional RESTRICTED_DEMO gates UI/API access with a shared password and disables
paid agents. Individual-user ownership/quotas remain absent. See deployment.md
before hosting. Browser verification status is tracked in final-acceptance-checklist.md.
