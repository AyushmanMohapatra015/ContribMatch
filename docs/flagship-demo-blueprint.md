# Flagship demo integration blueprint

Source-backed plan to connect ContribMatch's existing backend capabilities into one coherent demo journey (`sample/own skills -> matches -> sourced starter brief -> saved first step -> optional mentor export`) using the current vanilla HTML/CSS/JS stack. No runtime code, ranking, or hosting changes occur in this task; independent human relevance ratings and student practice observations remain **pending**.

## 1. Source-backed audit of the current journey

| Journey step | Current DOM / JS (`index.html`, `app.js`) | Backend route & contract (`api/*.py`, `schemas.py`) | Existing smoke (`test_browser_smoke.py`) | Status |
| --- | --- | --- | --- | --- |
| Index health | `#index-status`; startup `request('/api/v1/health')` | `GET /api/v1/health` -> `issues_count`, `indexed_issues_count`, `index_updated_at`, `llm_available` | `run_server_self_check`, `run_browser_smoke` | **Already surfaced** |
| Profile & presets | `#profile-form` (`#username`, `#skills`, `#experience`, `#global-matches`), `[data-preset="python"\|"rust"]`, `#profile-summary` | `POST /api/v1/profiles` (`github_username`, `manual_skills`, `experience_level`) -> `ProfileResponse` (`id`, `profile_summary`, `warnings`) | `run_browser_smoke`, `run_v2_ui_smoke` | **Already surfaced** (presets submit local only; `global_only` unused) |
| Local & global search / matches | `#search-form` (`#query`, `#mode`), `#filter-form` (`#collection`, `#language`, `#max-age`, `#unassigned`, `#good-first`), `#results`, `#pagination`, `loadResults()`, `renderResults()`, `scoreBreakdown()`, `emptyResults()` | `GET /api/v1/workshops`, `GET /api/v1/search`, `GET /api/v1/search/global`, `GET /api/v1/recommend/{profile_id}`, `GET /api/v1/recommend/{profile_id}/global` (`learning_target`, `order`, `discovery_queries`, `ranking_mode`, repo-health `observed_at`/`sources`) | `run_browser_smoke`, `run_v2_ui_smoke` | **Partially surfaced** (local/global lists, meters, `incomplete` surfaced; `ranking_mode`, `discovery_queries`, `order`, `learning_target`, and repo-health provenance are API-only) |
| Lazy live starter check & brief | `startChecklist()` -> `"Check GitHub now"` button inside `.starter`; reads **only** `data.state`, `data.assignees`, `data.guide`; uses client `new Date()` and regex `firstStep()` | `GET /api/v1/search/{issue_id}/start`, `GET /api/v1/search/global/start?repo=&number=&github_id=` -> `state`, `checked_at`, `assignees`, `guide`, `activity`, `brief` (8s budget) | `run_v2_ui_smoke` (stubs `state`/`assignees`/`guide` only) | **Partially surfaced** (`checked_at`, `activity`, and full sourced `brief` are returned by API but ignored by `app.js`) |
| Saved progress, next steps, PR links, batch status & mentor export | `#shortlist` (`#saved-count`, `#milestones`, `#saved-list`), `saveButton()`, `renderSaved()`, `persistSaved()` -> **tab-only `sessionStorage` (`contribmatch.saved.v1`)** | `GET/POST /api/v1/contributions`, `PUT /{entry_id}/next-step`, `PUT /{entry_id}/submission`, `DELETE /{entry_id}`, `GET /{entry_id}/status`, `POST /status` (`<=5` IDs), `POST /export` (`PlainTextResponse`, opt-in flags, `<=5` verified lookups) | `run_v2_ui_smoke` tests `sessionStorage` only; zero UI tests for `/api/v1/contributions*` | **API-only** (server persistence, next steps, PR links, batch checks, and mentor export are completely unwired in `app.js`) |
| Optional paid assistant & session reset | `#agent-form` (`#message`, `#credit-consent`, `#agent-submit`), `#new-conversation`, `#agent-answer`, `#reset-session` | `POST /api/v1/agent/chat`, `POST /api/v1/session/reset` | `run_enabled_agent_smoke`, `run_v2_ui_smoke` | **Already surfaced** |

**Actual gap summary:** The UI already has sample profiles, local/global search, score breakdowns, lazy live checks, and a tab-local shortlist. The real integration gaps are (1) `startChecklist()` discarding `checked_at`, `activity`, and `brief` in favor of a hardcoded client regex, and (2) `#shortlist` using `sessionStorage` instead of the existing session-owned `/api/v1/contributions*` API.

## 2. Increment 1 design: result-to-first-action integration

Stay strictly on existing vanilla JS, `index.html`, and `app.css` (no framework, build step, or design-system rewrite). Keep `#discover`, `#assistant`, and `#privacy` structure intact while upgrading two existing panels:

1. **Sourced Starter Brief inside `.starter` (lazy click only):** When the user clicks `"Check GitHub now"`, render server `checked_at`, availability status with exact warning precedence, sourced `brief` sections (workflow, prerequisites/setup reference, starting point, blockers/related PRs/claims from `activity`), and clickable validated links—falling back safely when fields are absent or partial. Keep `"Save this first step"` as an explicit click action once a brief is present.
2. **Session-backed Saved Shortlist & Opt-in Mentor Export inside `#shortlist`:** Hydrate `#shortlist` from `GET /api/v1/contributions` on page load. Map save/remove/stage (`saved` / `in_progress` / `submitted`) to `POST`/`DELETE /api/v1/contributions`, add inline next-step (`PUT /{entry_id}/next-step`) and optional PR URL (`PUT /{entry_id}/submission`) editors, add on-demand `"Check saved status"` (`POST /api/v1/contributions/status`, `<=5` selected), and add an opt-in `"Export for mentor"` drawer (`POST /api/v1/contributions/export`, all `include_*` checkboxes unchecked by default, previewed in a read-only `<textarea>` with Copy).

### Desktop (1280px) & mobile (375px) wireframes

```text
DESKTOP (2-col .workspace: 330px aside | 1fr results-area)
+-------------------------+--------------------------------------------------+
| Profile & Presets       | Search & Filters (#search-form, #filter-form)    |
| [#profile-form]         +--------------------------------------------------+
| [Find my / global]      | Saved shortlist (#shortlist, server-backed)      |
| [Try Python][Try Rust]  |  - Entry: stage | next-step | PR URL | Status    |
|                         |  - [Check selected (<=5)] [Export for mentor v]  |
|                         +--------------------------------------------------+
|                         | Issue Card (.card)                               |
|                         |  repo · #N | Title (verified link) | badges      |
|                         |  [Why this score? v] (heuristic, not prob.)      |
|                         |  [Start this issue v] (.starter)                 |
|                         |    [Check GitHub now] -> Status + checked_at     |
|                         |    Brief: setup ref, starting point, warnings    |
|                         |    [Save issue / Save next step]                 |
+-------------------------+--------------------------------------------------+

MOBILE (<=850px / 375px: single column, zero horizontal overflow)
[Profile & Presets] -> [Search & Filters] -> [Saved shortlist (collapsible)]
-> [Issue Cards stacked; .starter brief & export controls wrap full-width]
```

### Accessibility, focus, and keyboard rules

- All disclosures (`<details>`), buttons, inputs, and checkboxes remain native keyboard-operable elements with existing `:focus-visible` outline (`3px solid #76c7ff`).
- Live status updates use `role="status"` / `aria-live="polite"`; in-flight regions set `aria-busy="true"`.
- Removing a saved entry returns focus to `#saved-count` (preserving existing `app.js:151` behavior); resetting session returns focus to `#results-heading`; opening/closing export keeps focus on the trigger or export preview.
- Essential states only: idle/unverified, loading, verified-with-brief, verified-with-warnings/partial, error (retryable vs. rate-limited), and empty shortlist.
- **Effort & dependencies:** ~1–2 focused sessions (~300–450 LOC across `index.html`, `app.js`, `app.css`, and smoke tests). **Required read-only context before coding:** include `contribmatch/services/contribution_brief.py` and `contribmatch/services/issue_activity.py` in the next packet so `app.js` binds to the exact `brief` and `activity` JSON keys without guessing. UI wiring does not prove relevance or student success.

## 3. Data semantics in the UI

- **Scores are not probabilities:** Preserve explicit `"not a probability"` copy on `match_score` and `scoreBreakdown()` (`app.js:93,364`).
- **Three distinct timestamps (never conflated):** (1) Indexed snapshot `indexed_at` / `updated_at` (`"Snapshot fetched ..."`), (2) live starter/contribution check `checked_at` (rendered from server ISO timestamp, replacing client `new Date()`), and (3) cached repository-health `observed_at` (900s TTL; if surfaced later, display original `observed_at` without implying a fresh check).
- **Uncertainty is never an "available" badge:** `incomplete=true`, partial timeline/dependency coverage (`confirm_first`), unknown lock status, or `unavailable` PR/issue state must display as `"Unverified — check GitHub before starting"`, never green/available.
- **Warning precedence:** Render blocking/caution states in strict order: `closed` / `archived` / `locked` -> `blocked_by_open_issue` -> `check_existing_work` -> `confirm_first` -> `no_conflict_observed`.
- **Verified clickable sources:** Render every citation (`guide`, setup reference, starting point, blocking issue, linked PR) only via `githubLink()`, using plain user copy rather than internal field names (`no_conflict_observed`, `RRF`, `owner_session_id`).

## 4. Async state transitions and concurrency

Reuse `request(path, options)` (`app.js:13`), extending it cleanly with optional `{signal, responseType: 'json' | 'text'}` (needed because `POST /api/v1/contributions/export` returns `text/plain`) and returning `retryAfter` parsed from the `Retry-After` header.

| Condition | Transition & UI handling | Existing gap addressed |
| --- | --- | --- |
| Loading | Show `#busy` / local control spinner, disable only the active control or global `task()` group, set `aria-busy="true"`. | Preserve non-blocking per-card starter checks while preventing overlapping calls on the same issue. |
| Success / empty / partial | Render results or `emptyResults()`; when `incomplete=true` or partial brief coverage, show explicit warning banner without clearing valid items. | Surface partial brief/timeline coverage rather than silently dropping `activity`/`brief`. |
| `429` or `503` with `Retry-After` | Display safe message including server wait seconds (`Retry-After`); **never** auto-retry. | `request()` currently ignores `Retry-After` headers. |
| Safe `502` / `503` / `504` | Show server `detail` in `#notice` or card `role="status"`, keep prior verified timestamp visible with `"Refresh failed"`. | Matches `app.js:248` and `reliability.md` safe-error contract. |
| Timeout / cancellation | Existing 90s `AbortController` timeout warns server work may continue; abort superseded read requests on view switch. | `request()` currently has no external `AbortSignal` parameter. |
| Stale response (filter/profile/mode/page change) | Track a monotonic `viewRequestId` in `loadResults()` and per-URL `AbortController` for `.starter` checks; drop any response whose generation does not match. | `.starter` checks run outside `task()` and can outlive view changes. |
| Session expiry (`401`/`404`) or reset | On `reset-session`, abort all in-flight starter/contribution requests, clear local maps, and re-hydrate empty shortlist. On `401`/`404` contribution response, re-sync via `GET /api/v1/contributions` and notify user. | Currently only `agent-form` handles `401`/`404` reset (`app.js:491`). |
| Double-clicks & save failure | Guard per-URL/per-entry mutations with an in-flight `Set`; confirm against server response before updating `#shortlist` (no silent optimistic divergence—revert control and show error on `409`/`422`/`5xx`). | `contributions.py` enforces 50-entry cap (`409`) and session-ended (`409`). |

**Hard limits:** Zero automatic GitHub calls on list render (lazy click only) and zero automatic paid agent calls.

## 5. Privacy and security invariants

- **DOM & CSP safety:** Construct all untrusted issue, brief, next-step, and export text exclusively via `textContent` (`node()`), never `innerHTML`; preserve `ui.py` CSP (`default-src 'self'; script-src 'self'; base-uri 'none'; frame-ancestors 'none'`).
- **Validated external URLs:** Pass every rendered GitHub link through `githubLink()` (`https://github.com`, no credentials, `target="_blank"`, `rel="noopener noreferrer"`).
- **Session & CSRF boundary:** Rely on the existing signed `HttpOnly` session cookie and same-origin JSON API calls (`Content-Type: application/json`); do not invent authentication, user accounts, or analytics/telemetry.
- **Explicit opt-ins & truthful copy:** Keep all `ShortlistExport` flags (`include_github_status`, `include_next_steps`, `include_submission_links`, `include_submission_status`) unchecked by default, enforce the `<=5` verified lookup limit in UI before submit, preserve `#credit-consent` reset on every agent submit, never expose provider secrets, and update `#privacy` copy to reflect server-backed SQLite shortlist storage instead of tab-only `sessionStorage`.

## 6. Future Increment 1 allowlist and verification plan

- **Editable allowlist (5 files):** `contribmatch/templates/index.html`, `contribmatch/static/app.js`, `contribmatch/static/app.css`, `scripts/browser_smoke/test_browser_smoke.py`, `docs/reliability.md`.
- **Read-only packet inputs required:** `contribmatch/services/contribution_brief.py`, `contribmatch/services/issue_activity.py`, `contribmatch/api/search.py`, `contribmatch/api/recommend.py`, `contribmatch/api/contributions.py`, `contribmatch/api/ui.py`, `contribmatch/models/schemas.py`.
- **Existing smoke coverage (`test_browser_smoke.py`):** `run_server_self_check` (assets/health/profile/recommend/search/disabled agent), `run_browser_smoke` (desktop 1280×900 + mobile 375×812 overflow), `run_enabled_agent_smoke` (credit consent + 503 fallback), `run_v2_ui_smoke` (presets, pagination, basic start stub, `sessionStorage` shortlist, filters, XSS `<script>` chat escape, reset, global stubs).
- **Proposed new smoke scenarios (offline, mocked GitHub, zero paid calls):**
  1. Starter brief rendering: `checked_at` (server timestamp), setup/starting-point citations, warning precedence (`blocked_by_open_issue` / `confirm_first` / `closed`), and safe degradation on malformed/missing `brief` or non-GitHub URLs.
  2. Server-backed shortlist flow: save -> stage -> next step -> PR link -> reload persistence -> `POST /contributions/status` (`<=5`) -> opt-in `POST /contributions/export` (`text/plain`) -> session reset clears DB entries.
  3. Async edge cases: `429`/`503` `Retry-After` banner, `502`/`504` safe error keeping prior check, stale response discarded after filter/profile switch, double-click prevention, and `409` save-failure rollback.
  4. Accessibility & responsive: keyboard-only Tab/Enter/Space flow across card -> starter brief -> shortlist -> export, focus return on remove/reset, and zero horizontal overflow at `375×812` and `1280×900`.
- *Verification note:* No browser or API tests were executed during this blueprint task.

## 7. Deployment prerequisites (separate; hosting deferred)

Hosting stays out of Increment 1. Before any deployment, the user must decide and approve: (1) target host/runtime environment, (2) persistent SQLite volume + stable `SESSION_SECRET` + `HOSTED_MODE=true` / `COOKIE_SECURE=true` + `RESTRICTED_DEMO` access policy, and (3) cost/quota limits (anonymous vs. token GitHub quota; paid LLM agent kept disabled unless explicitly approved).

- **Verifiable offline:** Unit/integration tests, offline restart-persistence tests, and Playwright smoke suite (mocked GitHub, fake encoder).
- **Requires real hosted smoke:** HTTPS `Secure`/`HttpOnly` cookie persistence across restarts, live public GitHub reachability and rate-limit handling, and actual cold-start/memory behavior on the chosen host.

## 8. Prioritized next increments and stop condition

1. **Increment 1 (scoped above, awaiting approval):** Wire sourced starter brief (`data.brief`/`checked_at`/`activity`) and session-owned `/api/v1/contributions*` shortlist + opt-in mentor export in the existing vanilla frontend.
2. **Increment 2 (gated on human evidence):** Targeted discovery, brief, or noise-filtering improvements strictly justified by completed Track A/B/C human evaluations (`docs/evaluation-study-protocol.md`).
3. **Increment 3 (gated on user hosting approval):** Visual polish (clarifying local vs. global presets, surfacing global `ranking_mode`/repo-health provenance cleanly) and hosted demo smoke verification.

**Stop condition:** Do **not** add ranking heuristics, language quotas, or empty-body bans based on a single weak issue. Independent reviewer ratings and student practice observations remain **pending**; never generate substitute ratings.
