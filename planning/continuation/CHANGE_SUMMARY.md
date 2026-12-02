# ContribMatch `MASTER_PLAN.md` — Revision & Change Summary

**Date:** 2026-11-28
**Baseline Copy:** `planning/continuation/MASTER_PLAN.before.md` (commit `f62bf37`)
**Updated Plan:** `planning/MASTER_PLAN.md` (`Version: 2.0-draft`, `Status: REVIEW-READY DRAFT`)

---

## 1. Summary of Changes vs. `MASTER_PLAN.before.md`

1. **Header & Historical Framing:** Marked `MASTER_PLAN.md` as `REVIEW-READY DRAFT` (`2.0-draft`), preserving Sections 1–12 as the historical v1 baseline (reconciled with notes) and adding **Section 13** for the 12–15 working-day v2 continuation plan.
2. **Competitive Claims, Data Flows & Privacy Corrected (Sections 1, 9, 13.2):**
   - Retired unsupported exclusivity claims (*"first semantic issue recommender"*, *"all competitors only use labels"*, *"no existing public tool combines..."*) and grounded positive differentiation in local SQLite hybrid search, inspectable `score_components`, and replaceable tool-grounded explanations.
   - Replaced broad *"data stays local"* language with exact data flows: local core, public GitHub API lookups, optional external LLM provider (`nebius` or `gemini`), optional `LANGSMITH_TRACING`, and hosted `/data` persistence.
3. **Reconciled Historical Sections Against Verified `f62bf37` Implementation (Sections 1, 2, 5, 6, 7, 8, 9, Cost Estimate):**
   - Noted CLI-only ingestion, `schema.sql` views/triggers, single-turn `extra='forbid'` `agent/chat`, conservative `health` response, `LLM_PROVIDER`/`LLM_MODEL` env vars, actual `recommend.py` candidate limits and `difficulty` scope, inspected `AI-EVALUATION-REPORT.md` diagnostics, and Render free-tier lack of persistent disks.

---

## 2. Decisions Made in the Primary-Agent Review Revision

1. **Reordered Security/Ownership Before Multi-Turn Memory (Correction #1):**
   - Moved `V2-06` (signed `cm_session` cookie, `owner_session_id` isolation, removal of global `UNIQUE(github_username)` UPSERT collision, server-enforced ownership across `/profiles`, `/recommend/{id}`, `/agent/chat`, `AgentTools.explain_match`, and `agent_turns`, plus per-IP rate limits) to **Day 8**, strictly *before* `V2-08` multi-turn memory (**Day 10**).
2. **Reworked Evaluation to Eliminate 150-Pair Burnout & Contamination (Correction #2):**
   - Marked `evaluation-v1` (150 AI-assisted dev + held-out diagnostics) as already inspected and historical-only.
   - Replaced a second 150-pair user labeling requirement with a manageable **30–40 pair independent dev batch (`V2-01`)** and a **40–60 pair fresh post-freeze final sample (`V2-03`)**, plus explicit separation of **fixed-pool reranking** vs **expanded-corpus retrieval** evaluation and honest reporting if simpler baselines win.
3. **Reframed Observed Code Behaviors as Single-Change Ablations (Correction #3):**
   - Replaced causal assumptions with separate ablations `H1` (FTS query cleanup), `H2` (skill overlap normalization preserving cross-language/docs/test issues), and `H3` (repo diversity), while enforcing `H4` (keep `difficulty = "unknown"` when reliable labels are absent; never infer difficulty from issue length, comment count, or `"help wanted"`).
4. **Verified External URLs & Marked Unverifiable Details Unresolved (Correction #4):**
   - Added exact official URLs and `2026-11-28` access dates (`docs.tokenfactory.nebius.com`, `ai.google.dev/gemini-api/docs/*`, `render.com/pricing`, `/docs/free`, `/docs/disks`, `langchain.com/pricing`, `toloka.ai`).
   - Marked Google `$10/mo` credit eligibility/currency/Prepay/overage behavior and Token Factory console hard-cap vs Nebius Cloud alert-budget equivalence as **UNRESOLVED** (did not invent or retain unverified Prepay/HTTP-402 details as facts).
5. **Replaced Call Quota With Atomic Application Spend Ledger (Correction #5):**
   - Specified `V2-07` atomic SQLite pre-dispatch cost reservation (`BEGIN IMMEDIATE`), max model turns per run, hard input/output token bounds across both providers, conservative fallback accounting on missing usage/timeouts/errors, restart persistence, fail-closed `429`/`503`, sanitized logging, and explicit scope limitation (cannot cap other apps sharing the same key).
6. **Reconciled Schedule, Contingency & Release Tiers (Correction #6):**
   - Scheduled required integration/testing (`V2-12`) and documentation/demo (`V2-13`) on Days 13–14 as **committed work**; preserved **Day 7 (5h)** and **Day 15 (5h)** as **10h genuine unassigned contingency**.
   - Made embedding experiments (`V2-05`) non-blocking with a keep-current-MiniLM fallback, time-boxed Gemini diagnosis to `<=2h`, and separated **Local Release**, **Hosted Restricted Demo**, and **Unrestricted Public Release** acceptance gates.
7. **Completed Embedding Safety & Runtime/Model Separation (Correction #7):**
   - Separated ONNX runtime parity (`all-MiniLM-L6-v2`) from model swaps (`bge-small-en-v1.5`), mandated pre-reindex backups and full issue+profile vector rebuilds regardless of shared `384d` dimension, dropped wheel-size RAM guarantees in favor of `scripts/memory_workload.py` measurement, and clarified that semantic query search requires a runtime encoder (`FTS5` fallback labeled `keyword`).
8. **Added Untrusted-Input & Prompt-Injection Defenses (`V2-09`, Correction #8):**
   - Added strict repo/path validation, `<=4 KB` fetch caps, `<untrusted_github_content>` delimiters, citation-origin verification, HTML escaping, and sanitized default logging.

---

## 3. Unresolved Items (Tracked Without Blocking Local Progress)

1. Google `$10/mo` credit exact program, currency, eligible models, expiry, and Prepay vs overage auto-charge terms.
2. Nebius Token Factory current balance and whether a hard financial cutoff exists in the user's console (beyond card threshold billing).
3. Render promo credit balance, expiry, and Starter/Persistent Disk eligibility.
4. Optional LangSmith/Toloka tier details & Tandem product identity (excluded from critical path).
