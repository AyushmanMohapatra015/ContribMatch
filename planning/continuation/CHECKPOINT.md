# Continuation Planning Checkpoint

**Phase:** REVISION COMPLETE (REVIEW-READY DRAFT)
**Status:** Complete — awaiting primary-agent integration & user answers
**Timestamp:** 2026-11-28T16:22+05:30
**Git baseline:** `f62bf37`, `main`

## Corrections Completed
- [x] **Correction #1 (Dependency Order & Ownership):** Placed `V2-06` (signed `cm_session` cookie, `owner_session_id` isolation, removal of global `UNIQUE(github_username)` UPSERT collision, server-enforced ownership on `/profiles`, `/recommend/{id}`, `/agent/chat`, `AgentTools.explain_match`, and `agent_turns`, legacy `owner_session_id IS NULL` handling, per-IP rate limits) on Day 8 strictly BEFORE `V2-08` multi-turn memory (Day 10).
- [x] **Correction #2 (Practical, Honest Evaluation):** Preserved `evaluation-v1` (150 AI-assisted dev+held-out labels) as inspected diagnostics only; replaced 150-pair user marathon with 30–40 pair dev batch (`V2-01`) + 40–60 pair fresh post-freeze final sample (`V2-03`), separating fixed-pool reranking vs expanded-corpus retrieval evaluation.
- [x] **Correction #3 (Testable Hypotheses & Ablations):** Reframed FTS query cleanup (`H1`), overlap normalization (`H2`, preserving docs/tests/cross-language), and repo diversity (`H3`) as separate single-change ablations; enforced `H4` (`difficulty = "unknown"` unless reliable labels exist; rejected length/comments/`help wanted` proxies).
- [x] **Correction #4 (External Verification):** Added exact official URLs and `2026-11-28` access dates; distinguished Token Factory card-threshold auto-billing (`docs.tokenfactory.nebius.com`) from unresolved console budget controls; marked Google `$10/mo` credit terms/Prepay/overage behavior, Render promo eligibility, LangSmith tier, Toloka coding filters, and Tandem identity **UNRESOLVED**; retired unsupported exclusivity claims.
- [x] **Correction #5 (Realistic Spend Controls):** Replaced call quota with `V2-07` atomic SQLite pre-dispatch cost reservation (`BEGIN IMMEDIATE`), max model turns, input/output token bounds across both providers, conservative missing-usage/timeout fallback charges, restart persistence, fail-closed `429`/`503`, and explicit external-app scope limitation.
- [x] **Correction #6 (Scope, Schedule & Release Tiers):** Scheduled required integration/testing (`V2-12`) & docs (`V2-13`) on Days 13–14 as committed work; reserved Days 7 & 15 (10h total) as genuine unassigned contingency; made `V2-05` non-blocking (keep-current-MiniLM path); time-boxed Gemini (`<=2h`); separated Local Release vs Hosted Restricted Demo vs Unrestricted Public Release.
- [x] **Correction #7 (Embedding Safety):** Separated ONNX runtime parity (`all-MiniLM-L6-v2`) from model changes (`bge-small-en-v1.5`); required pre-reindex backup + full issue & profile vector rebuilds; replaced wheel-size memory claims with `scripts/memory_workload.py` measurement; clarified runtime encoder requirement (`keyword` fallback when absent).
- [x] **Correction #8 (Privacy & Context Tool):** Documented local vs GitHub vs LLM vs LangSmith vs hosted `/data` flows; specified untrusted-input bounds for `get_repo_context` (`<=4 KB`, path validation, `<untrusted_github_content>` delimiters, citation check, HTML escaping) and sanitized default logging.
- [x] **Correction #9 (Cross-Document Consistency):** Synced `MASTER_PLAN.md` (`REVIEW-READY DRAFT`), `FINDINGS.md`, `ROADMAP.md`, `CHANGE_SUMMARY.md`, and `CHECKPOINT.md`.

## Files Inspected (Complete Across Sessions)
- `planning/{MASTER_PLAN,CHECKPOINT,PROJECT_BRIEF,DECISIONS}.md`
- `docs/{architecture,final-acceptance-checklist,release-readiness-audit,evaluation,deployment,memory-results,reliability}.md`
- `README.md` (orientation), `pyproject.toml`, `requirements.txt`, `.env.example`, `Dockerfile`
- `contribmatch/{config,schema.sql,main}.py`, `contribmatch/models/schemas.py`
- `contribmatch/services/{recommend,search,profile,embeddings,ingest,github_client}.py`
- `contribmatch/agent/{provider,graph,tools}.py`, `contribmatch/api/{agent,admin,profiles,recommend,search}.py`
- `contribmatch/eval/{run,prepare}.py`, `data/evaluation-v1/AI-EVALUATION-REPORT.md`

## Unresolved Evidence / User Questions
1. Exact Google `$10/mo` credit offer, currency, eligible models, expiry, and Prepay vs overage auto-charge terms.
2. Current Nebius Token Factory balance and console spend-limit options (hard stop vs card threshold billing).
3. Render promo credit balance, expiry, and Starter/Persistent Disk eligibility.
4. User availability for compact human labeling (~45–60 min Day 1, ~1h Day 4) and optional Toloka/Tandem details if desired.

## Exact Next Action for Primary Agent
1. Review `git diff planning/MASTER_PLAN.md` and `planning/continuation/CHANGE_SUMMARY.md`.
2. Start Day 1 (`V2-01`) on a feature branch (drawing the 30–40 pair independent dev batch and running `contribmatch.eval.label`), independent of external subscription answers.

## Primary-agent implementation handoff — V2-01

Tooling implemented on feat/v2-evaluation-batch. Local 36-pair batch prepared at
 data/evaluation-v2-dev/judgments.json with both previous judgment bundles excluded.
Human labels and baseline report remain pending; follow docs/evaluation.md.
Main implementation CHECKPOINT.md records tests and delivery progress. Do not
restart planning or rerun preparation into the existing folder. Final evaluation
must follow any later model choice; restricted-demo currently forbids enabled
agent. These clarifications supersede conflicting draft schedule/options.
