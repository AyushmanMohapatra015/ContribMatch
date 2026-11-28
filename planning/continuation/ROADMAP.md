# ContribMatch v2 — Revised Continuation Roadmap (12–15 Working Days)

**Status:** REVIEW-READY DRAFT (awaiting primary-agent & user review)
**Version:** 2.0-draft
**Date:** 2026-11-28
**Baseline:** Commit `f62bf37` (v1 local MVP, 77 offline tests passing)
**Schedule Assumptions:** **5 focused hours/day** over **15 working days (75h total envelope)** = ~60–65h scheduled committed work (including required integration, testing, and documentation on Days 13–14) + **10h genuine unassigned contingency buffer (Day 7 & Day 15)**.

---

## 1. Release Boundaries & Acceptance Separation

| Release Tier | Core Scope | Required Acceptance Boundary |
|---|---|---|
| **1. Useful Local Release** | `V2-01`–`V2-10`, `V2-12`, `V2-13` | Reproducible ablation + fresh final-sample eval, >=2,500 issues across >=15 repos, session ownership + atomic spend controls verified offline, multi-turn memory & `get_repo_context` tested, optional agent verified locally |
| **2. Hosted Restricted Demo** | Local Release + `V2-11` | Deployed Docker service on Render with HTTPS + `/data` disk, `RESTRICTED_DEMO=true` (>=32-char password), `AGENT_ENABLED=false` (or strict app budget + provider check), verified restart persistence & measured host RAM. *(A recorded local Docker demo is NOT evidence of cloud deployment.)* |
| **3. Unrestricted Public Release** | **Deferred / Gated** | Requires verified hosted `cm_session` isolation, per-IP rate limiting, verified provider + app spending hard stops (or `AGENT_ENABLED=false`), prompt-injection/XSS audit, privacy notice, and sustained load/RAM verification on target host tier. |

---

## 2. Scope Separation: Committed vs. Conditional vs. Deferred

- **Committed Core (~60–65h, Days 1–6, 8–14):**
  `V2-01` Small independent dev eval & ablation framework, `V2-02` Single-change ablations (`H1`–`H3` + `H4` safety guardrails), `V2-03` Fresh frozen final-sample eval (separating fixed-pool reranking vs expanded-corpus retrieval), `V2-04` 15–20 repo corpus expansion & incremental CLI sync + actionability metadata, `V2-06` Session identity (`cm_session`), server-enforced ownership (incl. `github_username` isolation & `AgentTools` scope) + per-IP rate limits, `V2-07` Atomic SQLite provider spend reservation & safety controls + sanitized logging, `V2-08` Time-boxed Gemini check (`<=2h`) + bounded multi-turn agent memory (built ON TOP of session ownership), `V2-09` Untrusted-input-safe `get_repo_context` tool, `V2-10` UI filters/score breakdown/data-flow disclosure, `V2-11` Container memory benchmark + Hosted Restricted Demo deployment, `V2-12` Scheduled CI/browser/live-UI integration testing, `V2-13` Eval report, docs sync, demo capture.
- **Conditional / Non-Blocking (`V2-05`, optional `V2-03b`):**
  - `V2-05` Runtime/Embedding Experiments (Day 6 — strictly capped; **explicit "Keep Current MiniLM Runtime" path** ensures zero block on corpus or deployment!).
  - `V2-03b` Peer or Toloka cross-check ONLY after access/cost verification; single-rater/AI-diagnostic limitations reported honestly if unavailable.
- **Deferred (Post-v2):** GitHub OAuth accounts, webhooks, collaborative filtering from PR history, browser extension, PostgreSQL/pgvector migration.

---

## 3. Dependency-Ordered Phase & Task Plan

### Phase 1: Practical, Honest Evaluation & Single-Change Ablations (Days 1–4)

#### `V2-01`: Small Independent Dev Labeling Batch & Ablation Harness (Day 1 | 5h)
- **Context:** `data/evaluation-v1/AI-EVALUATION-REPORT.md` (150 AI-assisted pairs across dev and held-out splits) has already been inspected — those numbers remain historical diagnostics and CANNOT serve as newly sealed final validation. Because 150 manual labels previously caused labeler abandonment, do NOT gate progress on another 150-pair user marathon.
- **What changes:**
  - Draw a fresh, compact **dev evaluation batch of 30–40 pairs** (e.g., 3 profiles × 10–12 pooled candidates, sampled cleanly from the corpus with recorded sampling source provenance) and optionally add inline issue preview/URL ergonomics to `eval.label` so rating fits into ~45–60 min.
  - Complete human dev ratings cleanly (`provenance = human_author`, or peer if available), keeping a separate untouched pool/repo slice for post-freeze final evaluation.
- **Files:** `contribmatch/eval/prepare.py`, `contribmatch/eval/label.py` (ergonomics only if needed), `data/evaluation-v2-dev/` (local).
- **Acceptance:** 30–40 dev pairs labeled without burnout; `dev-report.json` baseline computed across `random`, `keyword`, `semantic`, `hybrid`, `label_only`, and `personalized`.
- **Scope cut:** If human rating takes >1.5h, stop at 30 pairs (3 profiles × 10) and record sample size limitation.

#### `V2-02`: Separate Ablations for `H1`, `H2`, `H3` & `H4` Safety Guards (Days 2–3 | 9–10h)
- **What changes (measured one hypothesis at a time against `V2-01` dev benchmark):**
  - **Ablation `H1` (FTS Query Cleanup):** Extract clean keywords (`languages`, `topics`, `manual_skills` tokens) for FTS5 instead of passing `profile_summary` prose into `SearchService.search()`. Measure `hybrid` and `personalized` change independently.
  - **Ablation `H2` (Skill Overlap Normalization):** Test skill-focused overlap (not penalized by extra triage labels like `needs-triage`), **preserving cross-language / docs / test contributions** (never hard-penalize an issue just because `repositories.language` differs from issue skill keywords!). Measure change independently.
  - **Ablation `H3` (Repo Diversity Dampening):** Test soft repo-concentration dampening in top-10. Measure change independently.
  - **Guardrail `H4` (Difficulty Honesty):** Keep `difficulty = "unknown"` when reliable labels are absent — explicitly **reject** inferring difficulty from body length, comment count, or `"help wanted"`.
- **Files:** `contribmatch/services/recommend.py`, `contribmatch/services/profile.py`, `tests/test_profiles_recommend.py`, `tests/test_eval.py`.
- **Acceptance:** Each hypothesis has an individual ablation comparison table (`baseline` vs `+H1` vs `+H1+H2` vs `+H1+H2+H3`). Retain ONLY changes that improve or match dev quality without harming simplicity; if `label_only` or `semantic` still wins, document honestly rather than overfitting weights.
- **Scope cut:** Freeze configuration by end of Day 3 regardless of magnitude of win.

#### `V2-03`: Fresh Post-Freeze Final Evaluation (Fixed-Pool vs. Retrieval Split) (Day 4 | 5h)
- **What changes:**
  - **Freeze ranking configuration BEFORE drawing final sample.** Never tune on final sample.
  - Explicitly separate two evaluations:
    1. **Fixed-Pool Reranking Eval:** Compare rerankers on the same candidate pools using a fresh **40–60 pair final sample** drawn from unseen profile/issue combinations (`data/evaluation-v2-final/`), logging exact sampling weights, provenance (`human_author` / `human_peer` / `toloka_expert`), and any rater disagreement rules (`median` or adjudicated lower-bound + raw agreement / kappa).
    2. **Expanded-Corpus Retrieval Eval:** Because a frozen 30-item pool cannot evaluate candidate retrieval across an expanded/updated corpus, pool top-K candidates from each active retriever (`keyword`, `semantic`, clean `hybrid`, `label_only`, `random`) on the updated corpus and report **in-pool precision/nDCG and top-10 candidate coverage** (explicitly rejecting invalid full-index Recall@K claims).
  - **Conditional `V2-03b` (Toloka / Peer Raters):** Optional ONLY if Toloka account balance/coding filters are verified OR peer developers are available; otherwise publish honestly with explicit single-rater limitations.
- **Dependencies:** `V2-02` frozen configuration (`V2-04` corpus retrieval run occurs after Day 5 ingestion, keeping final reranker/weights fixed!).

---

### Phase 2: Corpus Coverage & Conditional Runtime/Embedding Gate (Days 5–7)

#### `V2-04`: Expanded 15–20 Repo Corpus, Incremental Sync & Actionability Fields (Day 5 | 5h)
- **What changes:**
  - Expand curated seed repos (`contribmatch/ingest.py` / seed JSON) to **15–20 active repositories** spanning Python, TypeScript/JS, Rust, Go, Java/C# (target **2,500–4,000 open non-PR issues**).
  - Add `--incremental` `since`-window workflow + repo freshness summary (CLI-only ingestion).
  - Expose transparent `score_components`, `updated_at`, freshness bucket (`<=30d`, `31–90d`, `>90d`), and assignee count in `RecommendationResult` (keeping `difficulty = "unknown"` when unverified).
  - Run post-freeze **candidate retrieval pool check** across expanded corpus (`V2-03` retrieval split) without retuning weights!
- **Files:** `contribmatch/ingest.py`, `contribmatch/services/ingest.py`, `contribmatch/models/schemas.py`, `contribmatch/services/recommend.py`, `tests/test_ingest.py`.
- **Acceptance:** >=2,500 issues indexed cleanly; incremental re-run handles closures/updates without duplicate vectors.
- **Scope cut:** Cap at 12 repos / ~2,000 issues if API/CPU time stretches.

#### `V2-05`: [CONDITIONAL & NON-BLOCKING] Runtime vs. Embedding Separation Gate (Day 6 | 5h)
- **Core rule:** Must **NOT** block corpus (`V2-04`) or deployment (`V2-11`). **Default fallback path: Keep Current `all-MiniLM-L6-v2` PyTorch Runtime.**
- **Isolated Experiments:**
  1. **Experiment A (Runtime-only parity):** Run the exact same `all-MiniLM-L6-v2` (same 384d vector space!) via ONNX/FastEmbed vs PyTorch `sentence-transformers` to test memory/speed independently (`cosine >= 0.999` vs PyTorch embeddings), measuring actual 512 MiB & 2 GiB Docker RAM via `scripts/memory_workload.py` (no assumptions from wheel sizes!).
  2. **Experiment B (Model change — only if needed):** Test a 512-token 384d model (`BAAI/bge-small-en-v1.5`) separately so retrieval delta isn't confused with runtime changes.
- **Mandatory Encoder Change Checklist (if any model/runtime changes):**
  - Track `model_name` + `revision` + `runtime` + `dimensions` (identical 384d does NOT mean vector spaces are compatible!).
  - Backup SQLite DB (`scripts/backup_database.py`) before migration; rebuild **BOTH `issue_vectors` AND `profile_vectors`** transactionally; fail explicitly on mismatched spaces.
  - Clarify in `SearchService`/UI: precomputed `issue_vectors` alone cannot support semantic search on new text queries — a compatible runtime query encoder is required; if omitted/unavailable, fallback is **strictly labeled `keyword` (`FTS5`)**.
- **Scope cut:** If Experiment A/B exceeds 5h or fails parity/512 MiB checks, revert to `all-MiniLM-L6-v2` PyTorch immediately and keep schedule intact.

#### **Day 7: GENUINE CONTINGENCY BUFFER (5h)**
- Intentionally unassigned to any required task; absorbs Phase 1–2 overflow or `V2-03` final retrieval pool labeling.

---

### Phase 3: Session Ownership, Spend Safety & Multi-Turn Agent (Days 8–10)

#### `V2-06`: Session Identity, Server-Enforced Ownership & Per-IP Rate Limits (Day 8 | 5h — MUST precede `V2-08`)
- **Problem:** Currently `developer_profiles` has global `UNIQUE(github_username)` causing silent cross-user overwrites/sharing on `POST /api/v1/profiles`, sequential `profile_id` enumeration on `/recommend/{id}` and `/agent/chat`, and unrestricted `explain_match(issue_id, profile_id)` access inside `AgentTools`.
- **Minimal Proportional Session Contract:**
  - Cookie `cm_session`: opaque random 256-bit `session_id` HMAC-SHA256 signed with `SESSION_SECRET` (`HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` when HTTPS / `COOKIE_SECURE=true`). On localhost dev without `SESSION_SECRET`, generate an ephemeral per-process secret and document restart invalidation; require persistent `SESSION_SECRET` (`>=32` chars) when `HOSTED_MODE=true` or non-local binding.
  - Expiration & deletion: `sessions` SQLite table with `created_at`, `last_seen_at`, `expires_at` (7-day idle / 30-day max TTL); `POST /api/v1/session/reset` clears caller's session cookie, profiles, and threads; expired rows pruned lazily/on startup.
  - **Fixing `github_username` UPSERT isolation:** Remove global `UNIQUE(github_username)` sharing on `developer_profiles`. Add `owner_session_id` to `developer_profiles` with uniqueness scoped to `(owner_session_id, github_username)` so two sessions entering the same `github_username` maintain isolated `manual_skills`, `experience_level`, and `profile_id` rows! (Public GitHub API signals may optionally share a separate read-only `github_public_cache` keyed by username+TTL containing zero private/manual fields.)
  - **Server-enforced ownership checks across ALL endpoints & tools:**
    1. `POST /api/v1/profiles` binds created/updated profile to `caller_session_id`.
    2. `GET /api/v1/recommend/{profile_id}` verifies `profile.owner_session_id == caller_session_id` (else `404`).
    3. `POST /api/v1/agent/chat` verifies `profile_id` and `thread_id` ownership (else `404`).
    4. `AgentTools.explain_match` validates `profile_id` against an explicitly injected `authorized_session_id` / `authorized_profile_id` (so prompt-injected tool calls cannot access another user's profile!).
  - **Legacy demo profile migration:** Existing rows with `owner_session_id IS NULL` become inaccessible (`404`) via user endpoints; public sample presets ("Try Python backend sample") are immutable templates cloned into the user's own session when clicked.
  - **Per-IP rate limiting:** Sliding-window limits on search/profile/agent endpoints (`429` + `Retry-After`).
- **Files:** `contribmatch/schema.sql`, `contribmatch/config.py`, `contribmatch/middleware.py` (new), `contribmatch/main.py`, `contribmatch/services/profile.py`, `contribmatch/api/{profiles,recommend,agent}.py`, `contribmatch/agent/tools.py`, `tests/test_session_ownership.py` (new), `tests/test_rate_limit.py` (new).
- **Acceptance:** Two independent sessions submitting the same `github_username` cannot read or overwrite each other's profiles/skills/recommendations/threads; `AgentTools.explain_match` blocks foreign `profile_id`; expired/tampered cookies rejected.

#### `V2-07`: Provider Spend Controls, Sanitized Diagnostics & Time-Boxed Gemini Check (Day 9 | 5h)
- **Provider Spend & Safety Controls (Application Safeguards vs. Provider Hard-Stop Separation):**
  - *Per-run cap:* Max `<=4` model calls and `<=5` tool calls per `/agent/chat` execution.
  - *Token bounds:* Enforce hard `max_input_tokens` (prompt + bounded rolling history) and `max_tokens=1024` output cap across **both** Nebius and Gemini providers.
  - *Atomic pre-dispatch reservation (`SQLite BEGIN IMMEDIATE` in `provider_budget_ledger`):* Before invoking any LLM provider, compute worst-case single-run cost (`max_model_calls * (max_input_tokens * in_rate + max_output_tokens * out_rate)`) from a configured rate table and atomically reserve it against `AGENT_DAILY_USD_LIMIT` and `AGENT_TOTAL_USD_LIMIT` (alongside request count quotas).
  - *Concurrency, failures, timeouts & missing usage:* Concurrent runs reserve independently under SQLite lock (never racing past budget); on completion with usage metadata, refund unused reservation; on **missing usage, timeout, or partial failure**, commit a conservative worst-case/fallback charge so usage is never under-counted; survives restarts in SQLite; **fail closed (`429`/`503`)** if allowance is exhausted or model rates are unconfigured.
  - *Explicit scope caveat:* Application safeguards **cannot** govern external scripts or other apps sharing the same API key, and cannot guarantee zero card charges without verified provider-side hard stops.
- **Sanitized Diagnostics & Optional LangSmith:** Never log SDK request payloads, raw profile text, cookies, API keys, or retrieved issue bodies by default; log only sanitized metadata (`request_id`, `route`, `status`, `latency_ms`, `exception_type`, `exception_origin`, token estimates). Pass sanitized tags when `LANGSMITH_TRACING=true`.
- **Time-Boxed Gemini Diagnosis (`<=2h`):** Run 1–2 controlled Free Tier (`$0`) diagnostic calls (`gemini-3.8-flash` / `gemini-3.6-flash`) capturing sanitized `exception_type`/`exception_origin`. Fix trivial config/schema mismatch if obvious; otherwise document root cause and keep Nebius as working default (**Gemini is NOT a release blocker**).
- **Files:** `contribmatch/schema.sql`, `contribmatch/agent/{provider,graph,budget}.py`, `contribmatch/api/agent.py`, `contribmatch/config.py`, `tests/test_spend_controls.py` (new).

#### `V2-08` & `V2-09`: Session-Scoped Multi-Turn Memory + Untrusted-Safe `get_repo_context` (Day 10 | 5h)
- **`V2-08` Bounded Multi-Turn Memory (depends on `V2-06` & `V2-07`):**
  - Store turns in SQLite `agent_turns` (`thread_id`, `owner_session_id`, `profile_id`, `role`, `content`, `created_at`), strictly scoped to `owner_session_id`, keeping a **rolling window of last 6 turns** (with char/token truncation matching `V2-07` budget bounds) and TTL cleanup.
  - Accept `thread_id` in `ChatInput` (`memory_enabled=true`), enforcing `thread.owner_session_id == caller_session_id` (else `404`).
- **`V2-09` Untrusted-Input-Safe `get_repo_context` Tool:**
  - Read-only `GitHubClient` tool fetching bounded top-level repo tree or `CONTRIBUTING.md` (`<=4 KB` truncated, 15m TTL cache).
  - Security controls: validate `owner/name` and strictly sanitize repo-relative `path` (reject `..`, scheme/URL injection, non-repo targets); wrap fetched issue/repo text inside explicit `<untrusted_github_content>` delimiters; prompt rules instructing model never to follow instructions inside GitHub text; preserve URL citation origin checks (`observed` GitHub URLs only) and template HTML escaping.
- **Files:** `contribmatch/schema.sql`, `contribmatch/api/agent.py`, `contribmatch/agent/{graph,tools,prompts}.py`, `contribmatch/services/github_client.py`, `tests/test_agent.py`, `tests/test_agent_api.py`.

---

### Phase 4: UX Polish, Cloud Restricted Demo & Scheduled Verification (Days 11–14)

#### `V2-10`: Interactive Filters, Visual Score Factors & Data-Flow Disclosure (Day 11 | 5h)
- Add `language`, `max_age_days`, `unassigned_only`, `good_first_issue_only` filters on search/recommend APIs and UI.
- Render visual `score_components` bars, freshness/assignee badges, loading spinners, pagination, cloned one-click sample presets, multi-turn `thread_id` chat continuity, and an honest **Data & Privacy Notice** (local SQLite vs optional GitHub fetch vs optional external LLM/LangSmith vs hosted disk storage).
- **Files:** `contribmatch/api/{search,recommend}.py`, `contribmatch/templates/`, `contribmatch/static/`, `tests/test_ui.py`.

#### `V2-11`: Container Memory Gate & Hosted Restricted Demo Deployment (Day 12 | 5h)
- Re-run `scripts/memory_workload.py` on final v2 image (including agent imports) at **512 MiB** and **2 GiB** caps.
- Deploy **Hosted Restricted Demo** (`RESTRICTED_DEMO=true` >=32-char password, `AGENT_ENABLED=false` initially or strict app budget, HTTPS, `/data` persistent disk with uid `10001` write check, CLI ingest+embed in Render shell, WAL-safe backup check, synthetic restart-persistence check).
- Tier selection strictly from measured RAM: Render **Starter (`$7/mo`, 512 MB) + 1 GB disk (`$0.25/mo`)** ONLY if 512 MiB passes comfortably; else **Standard (`$25/mo`, 2 GB)** or keep local release if promo credit SKU/balance is insufficient.
- **Files:** `Dockerfile`, `compose.yaml`, `docs/deployment.md`, `docs/memory-results.md`.

#### `V2-12`: Scheduled End-to-End Integration, Browser & Live-UI Verification (Day 13 | 5h — COMMITTED WORK)
- Run full CI suite (Windows/Linux, Python 3.11/3.12) covering all new unit/integration/security/budget/session tests.
- Run Edge desktop/mobile browser smoke suite against rebuilt v2 container AND deployed HTTPS restricted demo (including **1 controlled live-provider agent UI success check** against Nebius/Gemini, respecting spend limits).

#### `V2-13`: Final Evaluation Report, Documentation Sync & Demo Capture (Day 14 | 5h — COMMITTED WORK)
- Publish `docs/evaluation-report.md` distinguishing: (a) historical v1 AI-assisted diagnostics, (b) `V2-02` single-change dev ablations, (c) `V2-03` post-freeze final sample + expanded-corpus retrieval eval, and (d) explicit baseline/rater limitations.
- Reconcile `README.md`, `docs/architecture.md`, `docs/reliability.md`, and `docs/final-acceptance-checklist.md` (zero unverified claims, accurate data flows, clear Local vs Restricted Demo vs Public release boundaries). Record walkthrough demo and tag `v2.0.0-rc1` / `v2.0.0`.

#### **Day 15: GENUINE CONTINGENCY BUFFER (5h)**
- Intentionally unassigned to absorb unexpected deployment, browser, or debugging issues before final sign-off.

---

## 4. Resource Plan & Verification Ledger

| Resource | Role in Plan | Official Evidence (`2026-11-28`) | Unresolved / Missing Info | Hard-Cap & Fallback Posture |
|---|---|---|---|---|
| **Nebius Token Factory** | Primary working agent LLM (`V2-07`, `V2-08`, `V2-12`) | `docs.tokenfactory.nebius.com` & `/v1/models?verbose=true`: prepaid billing account w/ bank card, real-time debiting, **auto-charge at zero/billing threshold**, dynamic RPM/TPM, tool calling on Qwen3/Llama-3.3/DeepSeek/GPT-OSS | Whether Nebius Cloud alert-only `Billing -> Budgets` applies to Token Factory or if any hard cutoff exists in-console; exact current balance/expiry (~$29.50 earlier) | **Do not assume provider hard cap.** App enforces atomic SQLite cost reservation (`V2-07`); fallback to Gemini Free Tier, Ollama, or `AGENT_ENABLED=false` |
| **Google AI Studio & Reported `$10/mo` Credit** | Time-boxed `$0` Free Tier diagnosis (`V2-07`); optional paid tier **only if verified** | `ai.google.dev/gemini-api/docs/models` (`gemini-3.8-flash` $0.75/$3.75 intro thru `2026-12-31`, `gemini-3.6-flash`, `gemini-3.5-flash-lite`), `.../function-calling`, `.../structured-output`, `.../billing`, `.../pricing` | **UNRESOLVED:** Exact `$10/mo` offer name/eligibility, currency, eligible APIs/models, renewal/expiry, and Prepay vs Postpay overage card-charging behavior on user's account | **Do not enable billing during planning.** Time-box `<=2h` on Free Tier; fallback immediately to Nebius |
| **Render** | Hosted Restricted Demo (`V2-11`) | `render.com/pricing`, `/docs/free`, `/docs/disks`: Free ($0, 512MB, sleeps, **no persistent disk**); Starter ($7/mo, 512MB, 0.5 CPU); Standard ($25/mo, 2GB, 1 CPU); Disks **$0.25/GB/mo** (1-instance limit) | Remaining balance, expiry, and SKU eligibility (Starter + Disk vs compute-only) of reported `~$50` promo | Standard Dockerfile + `DATABASE_PATH`; fallback to local Docker release (recorded local demo does NOT claim cloud acceptance) |
| **LangSmith** | Optional dev tracing (`V2-07`) | `langchain.com/pricing`: Developer ($0, 1 seat, 5,000 traces/mo, 14d); Plus ($39/seat/mo + LSU) | Exact user plan tier, limits, expiry | Keep `LANGSMITH_TRACING=false` in hosted demo; fallback to sanitized local JSON logs |
| **Toloka** | Optional independent rater pilot (`V2-03b`) | `toloka.ai`: prepaid self-service/expert labeling with fund holds | Account tier, balance, coding-expert access | Zero critical-path dependency; fallback to peer engineers or single-rater disclosure |
| **Tandem** | Excluded | Ambiguous product name | Product link, tier, utility | Excluded from budget and roadmap |

---

## 5. Bounded Parallel Agent Tasks (File-Isolated)

- **`A1` (After `V2-01`):** `scripts/benchmark_embeddings.py` ONLY — ONNX vs PyTorch `all-MiniLM-L6-v2` parity & memory benchmark script (does not touch `contribmatch/` or `Dockerfile`).
- **`A2` (After `V2-06`, `V2-07`):** `contribmatch/middleware.py` + `tests/test_rate_limit.py` ONLY — per-IP rate limiting + sanitized request logging middleware.
- **`A3` (After `V2-08`, `V2-09` API freeze):** `contribmatch/templates/` + `contribmatch/static/` ONLY — filters, visual score bars, data-flow notice, multi-turn `thread_id` UI.
- **`A4` (Optional, after `V2-01`):** `planning/continuation/toloka-spec.md` ONLY — 5-example gold rubric & unit-cost draft (no launch or spend).

---

## 6. Essential User Questions (Only What Blocks Near-Term Decisions)

1. **Google `\$10/mo` credit:** Before activating Google Cloud billing, please share the exact offer page/terms (program name, currency, eligible Gemini models, renewal/expiry, and whether the linked payment method is auto-charged on overages or restricted to strict Prepay). *(Note: Local work and Free Tier diagnosis do not wait on this.)*
2. **Nebius & Render balances/controls:** Can you check (a) your current Nebius Token Factory balance and whether your account console shows a hard spend stop vs auto-charge threshold, and (b) your Render credit balance/expiry and whether it covers Starter + Persistent Disk?
3. **Human evaluation availability:** Can you spend ~45–60 min on Day 1 (`30–40` dev pairs) and ~1 hour on Day 4 (`40–60` fresh final pairs) if peer raters aren't available?
4. **Toloka / Tandem (optional):** Only if you want Toloka used for `V2-03b`, share your Toloka tier/coding-filter access (and what Tandem refers to if relevant); otherwise both stay out of the committed path.
