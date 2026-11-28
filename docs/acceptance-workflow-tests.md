# Acceptance Workflow Tests (T16)

Offline cross-component acceptance tests live in [tests/test_acceptance_workflow.py](../tests/test_acceptance_workflow.py). They exercise real SQLite persistence, schema triggers, ingestion, embedding indexing, hybrid/semantic/keyword search, profile creation, personalized recommendation ranking, health reporting, and opt-in agent guardrails against temporary file-backed databases.

## Scenario-to-Behavior Mapping

| Scenario | Test Method | Verified End-to-End Behavior |
|---|---|---|
| A — Usable local recommendation workflow | `test_usable_local_recommendation_workflow_end_to_end` | Multi-repo GitHub ingestion excludes pull requests and keeps closed issues unindexed; `index_issues` indexes open non-PR issues; `/api/v1/health` reports open and indexed counts with `llm_available=false`; `/api/v1/search` returns expected GitHub issue metadata and `hybrid_rrf` scoring; `POST /api/v1/profiles` creates a manual beginner profile; `/api/v1/recommend/{id}` excludes meta (`Roadmap`), closed, and PR items, ranks the beginner-labeled matching-language issue first with valid GitHub URLs and profile association; `/api/v1/agent/chat` returns `503` without constructing a provider when `agent_enabled=False`. |
| B — Source updates & close/reopen invalidation | `test_source_updates_and_close_reopen_invalidate_and_recover` | Updating an indexed issue's title/body/labels via `store_repository` immediately removes its stale vector (reflected in `indexed_issues_count` and `/api/v1/recommend`) and updates FTS5 so old terms cannot match in any mode before reindexing. Running `index_issues` restores semantic search and recommendations for the updated topic. Closing the issue removes it from `/api/v1/health`, all `/api/v1/search` modes, and `/api/v1/recommend` even across subsequent `index_issues` runs; reopening and reindexing restores full search and recommendation visibility. |
| C — Persistence across database reopen | `test_persisted_state_survives_database_reopen` | Ingested issues, `issue_vectors`, manual `developer_profiles`, `profile_vectors`, and `recommendations` history survive closing the original `TestClient` and SQLite connections, then creating fresh app and encoder instances and reopening a fresh `create_app` + `TestClient` + encoder instance against the same temporary SQLite file. |
| D — Model-upgrade incompatibility & recovery | `test_model_upgrade_incompatibility_transition_and_recovery` | Transitioning from `workflow-model-v1` to `workflow-model-v2` returns safe `503` errors on `/api/v1/search` (`hybrid`/`semantic`) while keeping `keyword` search at `200`, returns `503` on `/api/v1/recommend` for both `v1` profiles and newly created `v2` profiles before `index_issues` runs, and causes failing `/api/v1/agent/chat` fallback to return structured `503` `partial` output with `recommendations=[]` and no secret leak. Reindexing issues with `v2` restores search and `v2` profiles; refreshing an existing GitHub profile preserves its `id` and restores recommendations under `v2`. |

## Real Components Exercised vs. Faked Boundaries

- **Real production code executed:**
  - `contribmatch.database` (`connect`, `initialize`, WAL mode, SQLite `schema.sql` FTS5/vector invalidation triggers)
  - `contribmatch.services.github_client.GitHubClient` (Scenario A HTTP client parsing/PR filtering)
  - `contribmatch.services.ingest` (`ingest_repository`, `store_repository`)
  - `contribmatch.services.embeddings` (`index_issues`, `normalize`, `issue_text`, `issue_vectors`, `issue_embeddings`)
  - `contribmatch.services.search.SearchService` (`hybrid`, `semantic`, `keyword` SQL/FTS5/vec0 RRF)
  - `contribmatch.services.profile` (`save_profile`, `get_profile`, `profile_vectors`, `profile_embeddings`)
  - `contribmatch.services.recommend.recommend` (multi-signal ranking, meta-issue exclusion, history persistence)
  - `contribmatch.main.create_app` and FastAPI routes (`/api/v1/health`, `/api/v1/search`, `/api/v1/profiles`, `/api/v1/recommend/{profile_id}`, `/api/v1/agent/chat`)
- **Boundaries faked (and why):**
  - **Embedding inference (`FakeWorkflowEncoder`):** Matches complete domain tokens (so `cargo` does not match `go`) and projects them (`python`/`pytest`/`fixture`, `rust`/`cargo`, `go`/`goroutine`, `typescript`/`react`) onto deterministic orthogonal 384-d unit vectors so tests never download or load `sentence-transformers` weights.
  - **GitHub HTTP transport (`httpx.MockTransport` in Scenario A; mocked `github_signals` in Scenario D):** Prevents live GitHub network calls and rate-limit flakiness while keeping request/payload parsing real.
  - **LLM provider factory (`model_factory` in Scenarios A and D):** Asserts zero provider construction when `agent_enabled=False` and simulates a failing provider setup without spending credits.

## Commands and Actual Results

Run from `D:\Project_RAG_Main`:

1. Focused acceptance suite:
   ```powershell
   D:\Project_RAG_Main\.venv\Scripts\python.exe -m unittest discover -s tests -p test_acceptance_workflow.py -v
   ```
   Primary-agent verification after review: `Ran 4 tests in 1.109s` — `OK` (4 passed, 0 failed, 0 skipped).

2. Full offline test suite:
   ```powershell
   D:\Project_RAG_Main\.venv\Scripts\python.exe -m unittest discover -s tests -v
   ```
   Primary-agent verification after review: `Ran 75 tests in 8.093s` — `OK` (75 passed, 0 failed, 0 skipped).

## Gaps, Observations, and Checks Not Performed

- **Confirmed production defects found:** None.
- **Observed behavior noted during test design:** `SearchService.search` queries `sqlite-vec` with `k=candidate_k` (minimum 50) without a cosine distance cutoff, so on tiny corpora (`< 50` vectors) `semantic` and `hybrid` modes include orthogonal vectors (cosine distance `1.0`) behind relevant matches until an issue is closed or its vector is invalidated.
- **Checks not performed:**
  - Live `sentence-transformers/all-MiniLM-L6-v2` CPU inference and cold-start latency
  - Live GitHub REST API calls (`GITHUB_TOKEN`)
  - Live LLM provider calls (`agent_enabled=True` with Gemini/Nebius)
  - End-to-end browser UI / JavaScript interactions and T15 human relevance evaluation

## Integration review — 2026-11-28

The primary agent reproduced all four original tests, then retained their real
cross-component assertions. Reviewed changes match complete encoder tokens
instead of substrings and freeze the recommendation clock at 2026-11-28 12:00
UTC. This keeps language axes distinct and ranking independent of test date.
No production behavior was changed. The full 75-test suite and SQLite gate
passed locally. Existing CI discovers these tests automatically on Windows
and Linux, Python 3.11 and 3.12; no workflow or dependency changes are needed.
These deterministic integration tests do not establish real-model retrieval
quality, browser usability or deployment readiness.
