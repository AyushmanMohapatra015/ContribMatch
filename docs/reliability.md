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
