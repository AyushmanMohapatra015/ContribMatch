# DECISIONS

*Decision log started: 2026-11-26*

---

## D1: Project Selection

**Date:** 2026-11-26
**Status:** ACTIVE

### Weighted Comparison (1–5 scale, weight shown)

| Criterion (weight) | A: ContribMatch (OSS Issue Recommender) | B: JobLens (Job Analyzer + Skill Gap) | C: DocPilot (API Doc Agent) | D: PaperTrail (arxiv Agent) | E: RepoRadar (Code Intel) |
|---|---|---|---|---|---|
| **Usefulness to defined user** (15%) | 4 — Active OSS contributors have no semantic tool | 5 — Every job seeker needs this | 3 — Developers have alternatives | 3 — Researchers have Elicit, etc. | 2 — GitHub Copilot, Cursor exist |
| **Relevance to target role** (25%) | 5 — Matching people→work, semantic search, ranking, agent, SQL, eval | 5 — Literally matching people→jobs | 3 — Search + RAG, weak on matching | 3 — Search + RAG only | 2 — Code-focused, not matching |
| **Technical depth** (15%) | 5 — Hybrid search, embeddings, agent tools, scoring, SQL, eval pipeline | 5 — Same depth profile | 3 — Standard RAG | 3 — Standard RAG | 4 — Code parsing adds complexity |
| **Distinctiveness** (15%) | 5 — NO existing semantic OSS issue matcher; clear gap | 3 — Many job tools exist; differentiation is incremental | 2 — Crowded space | 2 — Very crowded | 1 — Extremely crowded |
| **Feasibility in 40h** (10%) | 4 — GitHub API well-documented, manageable scope | 5 — Arbeitnow API trivial to use | 4 — Needs good doc corpus | 3 — arXiv API quirks | 3 — Code parsing is hard |
| **Data availability** (10%) | 5 — GitHub API free, public, well-documented | 4 — Arbeitnow small (~500 jobs); need supplements | 4 — Public OpenAPI specs | 4 — arXiv free but rate-limited | 4 — Any git repo |
| **Demo reliability** (5%) | 4 — Depends on GitHub API (can cache) | 5 — Can pre-cache job data | 4 — Can pre-cache docs | 4 — Can pre-cache papers | 3 — Needs local repo |
| **6-12 month value** (5%) | 5 — Can grow into real OSS tool, unique positioning | 4 — Many competitors long-term | 3 — Competitors strong | 2 — Competitors dominant | 2 — Competitors dominant |

### Weighted Scores
- **A: ContribMatch = 4.75**
- **B: JobLens = 4.60**
- C: DocPilot = 3.10
- D: PaperTrail = 2.85
- E: RepoRadar = 2.30

### Decision: **Project A — ContribMatch**

### Rationale

**Why A over B:**
- Both score very high on role relevance (matching people to work items). The transfer from "matching developers to OSS issues" to "matching people to jobs" is 1:1 in technique — both need profile understanding, item embedding, semantic retrieval, scoring, and explanation.
- **Distinctiveness is the decisive factor.** ContribMatch fills a verified gap: existing tools (GoodFirstIssue.dev, CodeTriage, OpenSauced) are ALL label/language-based filters. None do semantic matching. JobLens enters a space with Indeed, LinkedIn, Glassdoor, and dozens of AI job matchers.
- ContribMatch has better long-term open-source value — it could become a genuinely useful tool in the OSS community. JobLens competes with well-funded products.
- In an interview, "I built the first semantic issue recommender for open-source contributors" is a stronger story than "I built another job matcher."
- GitHub API is more reliable and well-documented than web scraping job boards.

**What ContribMatch proves (mapped to role):**
- ✅ LLM-powered agent with tools and context memory
- ✅ Matching people to work items (direct analog to job matching)
- ✅ Semantic search over a changing index (issues are created/closed constantly)
- ✅ Evaluating LLM output quality (recommendation quality eval)
- ✅ Python backend with SQL and APIs
- ✅ Embeddings and retrieval pipeline
- ✅ Docker deployment

**What it does NOT prove:**
- Job-specific domain knowledge (but technique transfers cleanly)
- Large-scale production load (but architecture demonstrates the patterns)

### Rejected Alternatives
- **B (JobLens)**: Strong but not distinctive enough. Fallback if GitHub API proves problematic.
- **C (DocPilot)**: Weak role relevance, crowded space.
- **D (PaperTrail)**: Crowded space, limited SQL depth.
- **E (RepoRadar)**: Extremely crowded, hardest to differentiate.

---

## D2: Tech Stack Selection

**Date:** 2026-11-26
**Status:** ACTIVE

### Decisions:
1. **Backend**: FastAPI — async, auto-docs, Pydantic validation, production-standard for AI backends.
   - *Alternative rejected*: Flask (lacks async, no auto-validation), Django (too heavy for this scope).

2. **Database**: SQLite + FTS5 + sqlite-vec — single-file, hybrid search, real SQL, zero infrastructure, trivially deployable.
   - *Alternative rejected*: PostgreSQL + pgvector (adds ops burden; overkill for prototype), Qdrant Cloud (external dependency, free tier sleeps/deletes).
   - *Upgrade path*: PostgreSQL + pgvector for production scale (documented as roadmap item).

3. **Embeddings**: sentence-transformers (all-MiniLM-L6-v2) — 80MB, runs on CPU, 384d, free, local.
   - *Alternative rejected*: OpenAI embeddings (costs money, adds API dependency), larger models (unnecessary for this scale).

4. **LLM**: Google Gemini API (free tier, Gemini 3.8 Flash) — structured output, tool calling, free.
   - *Fallback*: If free tier rate limits block development, use a small local model (e.g., Ollama + Phi-3) or reduce LLM calls.
   - *Alternative rejected*: OpenAI GPT-4o (costs ~$2.50-10/1M tokens, budget concern), Anthropic Claude (similar cost concern).

5. **Agent framework**: LangGraph (v1.2.24) — stateful graphs, tool calling, checkpointing, structured output. Well-documented with FastAPI integration patterns.
   - *Alternative considered*: Raw function-calling loop (simpler but loses state management and observability).

6. **Frontend**: Minimal — Jinja2 templates + HTMX, or Streamlit. NOT a React SPA.
   - *Rationale*: Backend engineer role. Minimal frontend maximizes time on backend/AI depth.

7. **Deployment**: Docker → Render.com free tier (or Fly.io ~$2/mo).
   - *Demo fallback*: Local Docker + screen recording if hosting fails.

8. **Evaluation**: DeepEval for automated LLM-as-judge + manual labeling rubric for retrieval quality.

### Assumptions
- Student laptop can run all-MiniLM-L6-v2 (80MB model, CPU inference) — very likely, need to verify.
- sqlite-vec works on Windows — verified via PyPI (pre-built wheels for win_amd64).
- Gemini free tier rate limits are sufficient for dev/demo — assumed, need to test.
- LangGraph v1.2.24 API is stable — verified on PyPI.

---

## D3: Scope Boundaries

**Date:** 2026-11-26
**Status:** ACTIVE

### Essential (must ship):
- Ingest issues from ≥3 GitHub repos via API
- Build semantic index (embeddings + FTS)
- Accept developer profile (GitHub username or manual skill input)
- Return ranked, explained recommendations
- LLM agent with tools (search issues, analyze difficulty, explain match)
- SQLite schema with real queries
- REST API with documented endpoints
- Evaluation: retrieval quality + recommendation quality on small labeled set
- Docker deployment
- README + architecture diagram

### Optional (ship if time permits):
- Periodic re-indexing (simulating changing data)
- Conversation memory in agent
- More sophisticated developer profile extraction from GitHub
- Web UI beyond minimal
- Multiple LLM provider support

### Deferred (post-deadline roadmap):
- Webhook-based real-time issue ingestion
- Collaborative filtering
- User accounts and saved preferences
- Large-scale deployment
- Chrome extension

---

*All decisions above are ACTIVE unless marked SUPERSEDED.*
