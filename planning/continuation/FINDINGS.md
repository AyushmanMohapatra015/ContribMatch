# ContribMatch Continuation — Verified Findings & Epistemic Ledger

**Date:** 2026-11-28
**Baseline Commit:** `f62bf37` (`main`, clean at start)
**Status:** Revision aligned to primary-agent review (Corrections #1–#9)

---

## 1. Verified Repository Facts (Commit `f62bf37`)

All facts below were directly observed in workspace files:

1. **v1 Footprint (`docs/architecture.md`, `docs/final-acceptance-checklist.md`, `docs/release-readiness-audit.md`, `pyproject.toml`):**
   - 77 offline tests pass across Windows/Linux and Python 3.11/3.12 CI.
   - 752 open non-PR issues and 752 embeddings collected across 5 seed repositories.
   - Dependencies (`pyproject.toml`): core (`sqlite-vec==0.1.9`, `fastapi`, `uvicorn`, `httpx`, `pydantic`, `pydantic-settings`), `embeddings` (`sentence-transformers>=3,<6`), `agent` (`langgraph==1.2.24`, `langchain-google-genai>=4,<5`), `nebius` (`langgraph==1.2.24`, `langchain-openai>=1,<2`).
   - Packaged UI (`contribmatch/templates/`, `contribmatch/static/`) passed 4 Edge browser scenarios + real GitHub profile flow against rebuilt container (`bccb7b9b`).
   - `RESTRICTED_DEMO` (`contribmatch/config.py`, `contribmatch/main.py`) enforces `>=32`-char Basic auth (`demo`), sets `Cache-Control: no-store`, leaves `GET/HEAD /api/v1/health` public (aggregate-only), and forbids `AGENT_ENABLED=true`.

2. **Schema, Ownership & Profile UPSERT Behavior (`contribmatch/schema.sql`, `contribmatch/services/profile.py`, `contribmatch/api/profiles.py`, `contribmatch/api/recommend.py`):**
   - `developer_profiles` has `github_username TEXT UNIQUE` and NO `owner_session_id` column.
   - `save_profile()` executes `INSERT INTO developer_profiles ... ON CONFLICT(github_username) DO UPDATE SET ... manual_skills=excluded.manual_skills, experience_level=excluded.experience_level ... RETURNING id`. Thus two separate callers entering the same `github_username` overwrite the same row and share its `profile_id` and `manual_skills`.
   - `GET /api/v1/recommend/{profile_id}` accepts raw `profile_id` with no caller-ownership check (`release-readiness-audit.md` flags sequential enumeration).
   - `AgentTools.explain_match(issue_id, profile_id)` (`contribmatch/agent/tools.py`) accepts any positive `profile_id` directly from model tool-call arguments with no session/profile authorization check.

3. **Search, Embeddings & Heuristic Ranking (`contribmatch/schema.sql`, `contribmatch/services/{embeddings,search,recommend,profile}.py`):**
   - `MODEL = 'sentence-transformers/all-MiniLM-L6-v2'` and `DIMENSIONS = 384` are hardcoded in `embeddings.py`, matching `vec0(embedding float[384] distance_metric=cosine)` in `schema.sql`.
   - `schema.sql` indexes `searchable_issues` (`state='open' AND is_pull_request=0`), maintains FTS5 sync via triggers, and invalidates stale embeddings via `issues_vector_invalidate`, `profiles_ad`, `profiles_au`, and `repositories_vector_invalidate`.
   - `SearchService.search()` escapes user queries via `literal_query()` (`OR`-joined quoted words for FTS5), enforces uniform `model_name` across `issue_embeddings`, and fuses vector KNN + BM25 via RRF (`k=60`).
   - `recommend()` passes `profile['profile_summary'][:2000]` (which begins `"<level> developer. Public repository languages: ... Topics: ... Stated skills: ..."`) into `SearchService.search(..., mode='hybrid')`.
   - `skill_overlap` computes `len(skills & requirements) / len(skills | requirements)` where `requirements` combines `issue.labels` and `repository.language`.
   - `difficulty` checks `'good first issue'` only (`beginner` vs `unknown`); `estimated_effort` is `None`. No per-repo diversity cap exists.

4. **Evaluation Diagnostics (`data/evaluation-v1/AI-EVALUATION-REPORT.md`, `docs/evaluation.md`, `contribmatch/eval/{prepare,run}.py`):**
   - `AI-EVALUATION-REPORT.md` records 150 AI-assisted diagnostic labels across 5 synthetic profiles (30 pooled candidates each). Development split nDCG@10: `keyword` 0.370, `semantic` 0.466, `hybrid` 0.352, `personalized_before` 0.569, `personalized` 0.628, `label_only` 0.645, `random` 0.455. Held-out-profile split nDCG@10: `keyword` 0.351, `semantic` 0.391, `hybrid` 0.343, `personalized_before` 0.622, `personalized` 0.702, `label_only` 0.625, `random` 0.449.
   - **Critical evaluation limitations:** These 150 labels were AI-assisted by the system implementer (NOT independent human validation), **both dev and held-out AI reports have already been inspected**, and the user previously abandoned manual 150-pair labeling due to workload fatigue. Furthermore, `eval/run.py` measures ranking only within fixed 30-candidate pools, not full-index candidate retrieval.

5. **API, Agent, GitHub Client & Memory (`contribmatch/api/{admin,agent}.py`, `contribmatch/agent/{provider,graph,tools}.py`, `contribmatch/services/github_client.py`, `.env.example`):**
   - Ingestion (`contribmatch.ingest`) and embedding (`contribmatch.embed`) are CLI-only (`POST /api/v1/ingest` does not exist).
   - `POST /api/v1/agent/chat` enforces `extra='forbid'`, rejects `thread_id` (`memory_enabled=False`), guards per-process concurrency with `asyncio.Lock` (`429` if busy), and falls back to `recommend(..., limit=5)` on `503`.
   - `graph.py` caps tool calls at 5, `recursion_limit=15`, 30s timeout, checks URL citation origin against tool output (`unobserved_citation`), and strips raw exception text via `failure_code()`.
   - `provider.py` reads `LLM_PROVIDER` (`gemini` or `nebius`) and `LLM_MODEL` (not `GEMINI_MODEL`), sets `max_retries=0, timeout=20`, and `max_tokens=1024` for Nebius (`https://api.tokenfactory.nebius.com/v1/`). Gemini live calls failed previously with `agent_execution_failed`; `exception_type`/`exception_origin` diagnostics were added in `graph.py` (`f62bf37` prior PRs) but not yet exercised against live Gemini.
   - `GitHubClient` validates `owner/name` via `_component` (`[A-Za-z0-9_.-]+`), sets `follow_redirects=False`, 20s timeout, retries up to 2x (max automatic sleep 10s), and raises `GitHubRateLimitError` on longer waits.
   - Rebuilt Docker image (`bccb7b9b`) passed 2 GiB workload (peak ~562 MiB, warm search p95 0.517s, agent off) and restart persistence; it was **NOT retested at 512 MiB** (`docs/memory-results.md`).

---

## 2. Verified External Facts (Accessed `2026-11-28` via `search_web`)

*Note: Only `search_web` summaries (no full-page browser scraping or user account inspection) were available during this assignment. Claims requiring direct page reading or account inspection are marked **UNRESOLVED** below.*

1. **Nebius Token Factory (`https://docs.tokenfactory.nebius.com`, `https://api.tokenfactory.nebius.com/v1/models?verbose=true` — accessed `2026-11-28`):**
   - Uses an OpenAI-compatible inference API supporting function calling on select open-weight models (`Qwen/Qwen3-235B-A22B`, `openai/gpt-oss-20b`, `deepseek-ai/DeepSeek-R1-0528`, `meta-llama/Llama-3.3-70B-Instruct`; live `supported_features` queryable via `/v1/models?verbose=true`).
   - Billing docs summarized from `docs.tokenfactory.nebius.com` state Token Factory requires a bank-card billing account on onboarding, debits usage in real time, and supports manual top-ups as well as **automatic bank-card charges when balance hits zero or reaches a billing threshold** (suspending resources on failed card charges).
   - Dynamic RPM/TPM rate limits exist for throughput scaling, not financial caps.
   - **UNRESOLVED:** Whether Nebius AI Cloud `Billing -> Budgets` (which sends email alerts without hard-stopping usage) is the exact budget control the user saw for Token Factory, whether any hard financial cutoff exists in the user's Token Factory console, and the user's current balance/expiry (~$29.50 earlier).

2. **Google Gemini API Models & Billing/Credit Docs (`https://ai.google.dev/gemini-api/docs/models`, `.../models/gemini-3.8-flash`, `.../models/gemini-3.6-flash`, `.../function-calling`, `.../structured-output`, `.../billing`, `.../pricing` — accessed `2026-11-28`):**
   - Current Flash models on `ai.google.dev` include `gemini-3.8-flash` (summarized at $0.75/1M input and $3.75/1M output introductory through `2026-12-31`, rising to $1.50/$7.50 on `2027-01-01`), `gemini-3.6-flash`, and `gemini-3.5-flash-lite`, supporting function calling and structured outputs, with a no-card Free Tier (rate-limited; data may be used to improve Google products).
   - Search summaries describe Google Developer Program monthly credits (`$10/mo` bundled with paid Google AI Pro at `$19.99/mo`) requiring a Prepay Cloud Billing account with a positive cash balance.
   - **UNRESOLVED (User's Reported `$10/mo` Free Google API Credits):** Because direct full-page inspection and account console inspection are unavailable, we CANNOT verify the user's specific offer from `search_web` summaries alone. Specifically unresolved: (a) exact eligibility/program name (whether standalone free perk vs paid Google AI Pro requirement), (b) currency, (c) eligible APIs/models, (d) renewal and expiry terms, and (e) exact Prepay deposit, cutoff behavior, and whether overages automatically charge the linked payment method on the user's billing profile. **Do not treat Prepay/HTTP-402 details as verified or rely on these credits in the committed budget.**

3. **Render Hosting (`https://render.com/pricing`, `https://render.com/docs/free`, `https://render.com/docs/disks` — accessed `2026-11-28`):**
   - **Free web tier (`$0/mo`):** 512 MB RAM (~0.1 CPU), spins down after 15 min inactivity, **no persistent disk support** (ephemeral filesystem).
   - **Starter web service (`$7/mo`):** 512 MB RAM, 0.5 CPU, always-on, supports persistent disks.
   - **Standard web service (`$25/mo`):** 2 GB RAM, 1 CPU.
   - **Persistent disks:** `$0.25/GB/mo` (flat on provisioned GB; restricts attached service to 1 instance).
   - **UNRESOLVED:** Current remaining balance, expiry, and SKU eligibility (Starter vs Standard vs Persistent Disks) of the user's reported `~$50` promotional credit.

4. **LangSmith (`https://langchain.com/pricing` — accessed `2026-11-28`):**
   - Developer plan: `$0/mo`, 1 seat, 5,000 base traces/mo, 14-day retention. Plus plan: `$39/seat/mo` + LSU/overage fees.
   - **UNRESOLVED:** User's exact LangSmith tier, trace quota, and expiry.

5. **Toloka & Tandem (`https://toloka.ai` — accessed `2026-11-28`):**
   - Toloka provides prepaid self-service and vetted expert annotation workflows (with temporary fund holds on launch). Exact user tier, balance, and coding-expert filter access: **UNRESOLVED**.
   - Tandem remains **UNRESOLVED** across unrelated products (`tandem.net` vs `tandem.chat` vs perk bundles); excluded from planning.

6. **Competitor Landscape (Qualitative Context Only — accessed `2026-11-28`):**
   - OpenSauced StarSearch (`opensource.org` / Linux Foundation), GitHub semantic issue search/Copilot (`github.blog`), and PR-Agent (`/similar_issue`) already offer semantic issue discovery/search. ContribMatch's positive, evidence-based differentiation is **local-first SQLite hybrid retrieval, transparent inspectable score signals, profile-to-issue personalization, and optional multi-provider tool-grounded explanations** — without claiming exclusivity or an exhaustive market audit.

7. **Lightweight Embeddings (`https://huggingface.co`, `https://github.com/qdrant/fastembed` — accessed `2026-11-28`):**
   - `BAAI/bge-small-en-v1.5` (~33.4M params, 384d, 512 max tokens, MIT) and `Snowflake/snowflake-arctic-embed-s` (384d, 512 max tokens, Apache 2.0) run natively in FastEmbed INT8 ONNX Runtime. (Exact container memory impact on ContribMatch is a **hypothesis to measure**, not a guarantee.)

---

## 3. Testable Engineering Hypotheses (Replacing Causal Assumptions)

Causal effects of code behaviors observed in Section 1 have **not** been proven yet and must be tested via separate ablations:

- **`H1` (FTS Query Cleanup):** Removing `profile_summary` prose boilerplate so FTS5 queries only extracted skill/topic keywords improves hybrid candidate relevance over current `recommend.py`.
- **`H2` (Skill Overlap Normalization):** Replacing label-union Jaccard with skill-focused overlap (ignoring non-skill workflow labels like `needs-triage` / `bug`) improves ranking without harming multi-label issues.
- **`H3` (Repository Diversity):** Soft-capping/damping repeated repos in top-10 improves perceived diversity and match utility.
- **`H4` (Difficulty & Cross-Language Caution):** Keeping `difficulty = "unknown"` when reliable labels are missing avoids false difficulty claims (issue length, comment count, and `"help wanted"` do not establish difficulty), and **not** penalizing issues whose repo primary language differs from issue content preserves valid docs, testing, CI, and cross-language contributions.
- **`H5` (Runtime vs. Model Separation):** Testing ONNX/FastEmbed with the **same** `all-MiniLM-L6-v2` weights isolates container RAM/latency savings from embedding quality changes; testing a 512-token 384d model (`bge-small-en-v1.5`) separately measures semantic retrieval delta.
- **`H6` (Container Memory):** Actual 512 MiB / 2 GiB limits must be measured via `scripts/memory_workload.py` (never inferred from wheel sizes alone).

---

## 4. Accurate Data Flows & Untrusted Input Boundaries

- **Local Core (`AGENT_ENABLED=false`, local host):** SQLite data stays on local disk; outbound requests go only to GitHub public REST API during `POST /api/v1/profiles` (for `github_username`) or CLI ingestion.
- **Optional LLM Provider (`AGENT_ENABLED=true`):** User queries, session profile summary/skills, and retrieved GitHub issue/repo excerpts are sent to the configured provider (`nebius` or `gemini`).
- **Optional Tracing (`LANGSMITH_TRACING=true`):** Agent prompts, inputs, and tool evidence are sent to LangSmith.
- **Hosted Demo (`Render`):** Submitted profiles, signed session metadata, and multi-turn threads persist on the host's `/data` persistent disk.
- **Untrusted Input Surface:** GitHub issues, labels, `README`, and `CONTRIBUTING.md` text are untrusted external content susceptible to prompt injection or malformed links; they must be size-bounded, path-validated, delimited from system instructions, HTML-escaped in templates, and omitted from default diagnostic logs.
