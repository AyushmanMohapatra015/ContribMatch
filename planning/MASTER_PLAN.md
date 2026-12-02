# MASTER PLAN — ContribMatch

**Status: REVIEW-READY DRAFT**
**Version:** 2.0-draft
**Date:** 2026-11-28 (original v1.0: 2026-11-26)

> [!IMPORTANT]
> **v2 continuation plan appended at the end (Section 13).** Sections 1–12 are
> the original v1 plan, preserved as the implementation baseline. The v1 work
> is complete at commit `f62bf37`. The continuation plan extends the project
> for 12–15 additional working days, building on verified v1 results.
>
> See `planning/continuation/` for detailed findings, roadmap, and change summary.

---

## 1. Product Definition

### Name & Pitch
**ContribMatch** — A semantic search engine and LLM agent that matches developers to open-source issues they're qualified to solve, with personalized explanations.

### Target User
**Primary:** Intermediate developers (1–3 years experience) who want to contribute to open source but struggle to find issues that match their skills and interests across thousands of repositories.

**Current workaround:** Manually browsing GitHub's `/contribute` pages, GoodFirstIssue.dev, or searching `label:"good first issue" language:python`. These are all label-based filters — they cannot understand what an issue actually requires, whether it matches a developer's specific skills, or explain why it's a good fit.

### End-to-End User Journey
1. Developer visits ContribMatch and enters their GitHub username (or manually describes skills: "Python, FastAPI, some React, interested in developer tools").
2. System fetches their public GitHub profile: languages used, repo topics, recent commit activity.
3. System builds a skill profile embedding and presents it: "Your profile: strong in Python (FastAPI, Django), moderate TypeScript, interested in CLI tools."
4. Developer optionally adjusts: "I want to learn Rust" or "Only show issues updated in the last 30 days."
5. System runs semantic search: retrieves top-20 candidate issues from the index, scores and ranks them against the developer's profile.
6. Developer sees ranked results with match explanations: "Issue #423 in `astral-sh/ruff` — 87% match. This is a Rust linting rule implementation. Matches your Python linting experience. Difficulty: moderate. Estimated effort: 2–4 hours."
7. Developer clicks into an issue detail view. Can ask the agent questions: "What files would I need to change?" "Is this issue still unassigned?" "What prerequisite knowledge do I need?"
8. Agent uses tools (GitHub API lookup, codebase context retrieval) to answer with sourced information.

### Core Value Proposition
An open-source, self-hostable developer tool that matches skills and public
GitHub signals to open-source issues using local SQLite hybrid search,
transparent heuristic score components, and optional grounded LLM explanations.

> [!NOTE]
> **v2 positioning & data-flow correction (2026-11-28):**
> - **Retired claims:** Unsupported exclusivity claims (*"first semantic issue recommender"*, *"all competitors only use labels"*, *"no existing public tool..."*) are retired. OpenSauced StarSearch, GitHub semantic search/Copilot, and PR-Agent already offer semantic issue search.
> - **Accurate data flows:** Core search and heuristic ranking run locally on SQLite; creating a profile from a `github_username` calls GitHub's public REST API; enabling the optional agent (`AGENT_ENABLED=true`) sends queries, profile summary, and retrieved issue/repo excerpts to the configured LLM provider (`nebius` or `gemini`); optional `LANGSMITH_TRACING=true` sends traces to LangSmith; hosted deployments persist profiles/sessions/threads on the host's `/data` disk.

### Differentiation (Positive, Evidence-Based — updated 2026-11-28)
- **Local-first runnable core:** Search, indexing, profiles, and heuristic scoring run locally in a single SQLite database (`FTS5` + `sqlite-vec` + local CPU embeddings) without requiring a paid SaaS subscription or external LLM key.
- **Inspectable ranking signals:** Every personalized recommendation exposes explicit `score_components` (cosine similarity, skill overlap, difficulty match, recency, engagement) rather than opaque black-box ordering.
- **Replaceable, bounded agent layer:** When enabled, the optional LangGraph agent uses read-only tools, strict call/budget limits, untrusted-input boundaries, and citation-origin checks (`github.com` URL verification against tool evidence).

### Role Requirement Mapping

| Role Requirement | How ContribMatch Demonstrates It |
|---|---|
| LLM-powered agents with tools + context | Agent with GitHub API, search, and analysis tools; conversation memory |
| Match people to items via retrieval/ranking/personalisation | Developer profiles matched to issues via embedding similarity + reranking |
| Semantic search over changing index | Issues are constantly created/closed; hybrid search (FTS5 + vector) |
| Evaluate LLM output quality | Retrieval eval (nDCG, MRR) + recommendation quality eval (labeled rubric) |
| Ship backend features to production | FastAPI API, Docker, deployed on Render |
| SQL and table design | SQLite schema with 6+ tables, FTS5 triggers, indexed queries |
| Structured outputs | Pydantic models for all API responses and agent tool schemas |

### What It Will and Will Not Prove
**Will prove:**
- End-to-end recommender/search system design and implementation
- RAG pipeline with hybrid retrieval and reranking
- LLM agent with real tool use (not toy examples)
- SQL schema design for a real domain
- Evaluation methodology for retrieval and recommendation quality
- Production deployment patterns

**Will NOT prove:**
- Large-scale (millions of items) performance
- Real user adoption metrics (insufficient time)
- Job-domain-specific knowledge (but technique transfers 1:1)

### Feature Tiers

> [!NOTE]
> **v1 completion status (2026-11-28, commit `f62bf37`):** Essential v1 items
> shipped locally (752 issues across 5 repos, hybrid search, profiles, heuristic
> ranking, optional 4-tool LangGraph agent with Nebius support, Docker CPU image,
> 77 offline tests). Deferred to v2 in Section 13: independent human evaluation,
> periodic/incremental sync, cross-turn agent memory, UI filters, session
> isolation/rate limits, and cloud deployment.

**Essential (must ship — historical v1 scope):**
- Issue ingestion from ≥5 GitHub repos
- Developer profile from GitHub username or manual input
- Semantic + keyword hybrid search
- Ranked recommendations with match scores
- LLM agent with ≥3 tools (search, difficulty analysis, match explanation)
- Structured API responses
- SQLite schema with proper indexes
- Retrieval quality evaluation (small labeled set)
- Docker deployment
- README with architecture diagram

**Optional (ship if time permits):**
- Periodic re-indexing (simulating live data)
- Agent conversation memory across turns
- Web UI beyond basic
- Filters (language, difficulty, recency)
- Multiple embedding model comparison

**Deferred (post-deadline):**
- Webhook-based real-time ingestion
- Collaborative filtering from contribution history
- User accounts and saved profiles
- Browser extension
- Large-scale repo coverage

### Demo Narrative (2–3 minutes — historical v1 script)

> [!NOTE]
> **v2 reconciliation:** The v1 index currently contains **752** issues (not 2,000+),
> evaluation uses **150** pooled pairs (not 50) with only AI-assisted diagnostic
> labels so far, and v1 `AgentTools` does not yet include a repo file-tree tool
> (step 5 below is targeted in Section 13 as `V2-06`).

1. *"Let me show you ContribMatch. I'll enter my GitHub username."* (15s)
2. *"It analyzed my profile — it found I'm strong in Python, familiar with FastAPI and CLI tools, and I've been contributing to testing frameworks."* (20s)
3. *"Now it's searching across 2,000+ indexed issues. Watch the ranked results come back with match explanations."* (20s)
4. *"The top match is this issue in pytest — it needs someone who understands fixture scoping, which I've worked on. The agent explains exactly why."* (20s)
5. *"Let me ask the agent a follow-up: 'What files would I need to look at?' It uses the GitHub API tool to check the repo structure and answers with specific paths."* (30s)
6. *"Behind the scenes: hybrid search combines BM25 keyword matching with semantic embeddings, fused via Reciprocal Rank Fusion. The ranking uses profile-to-issue cosine similarity plus a difficulty adjustment."* (30s)
7. *"Let me show the evaluation: on a 50-issue labeled test set, semantic search improved nDCG@10 by [X]% over label-only baseline. Here's the retrieval quality dashboard."* (25s)

---

## 2. Scope and Schedule

> [!NOTE]
> **Historical v1 Baseline (Completed):** The 48-hour / 7-day schedule below
> governed the initial v1 build (T1–T17, merged through PR #16 at `f62bf37`).
> The one-week deadline no longer applies. See **Section 13** for the active
> 12–15 working-day v2 continuation schedule.

### Hour Budget

| Component | Estimated Hours | Notes |
|---|---|---|
| Environment setup + data ingestion | 4h | GitHub API, schema, seed data |
| Embedding pipeline + hybrid search | 5h | sentence-transformers, FTS5, sqlite-vec, RRF |
| Developer profile extraction | 3h | GitHub profile → skill embedding |
| Recommendation scoring + ranking | 4h | Cosine similarity, reranking, scoring rules |
| LLM agent + tool definitions | 6h | LangGraph, 3+ tools, structured output |
| API layer (FastAPI) | 4h | Endpoints, validation, error handling |
| Minimal UI | 3h | Jinja2 templates or Streamlit |
| Evaluation pipeline | 5h | Label 50 items, eval scripts, baseline comparison |
| Docker + deployment | 3h | Dockerfile, Render deploy, health check |
| Testing | 3h | Integration tests, failure cases |
| Documentation + demo | 3h | README, architecture diagram, demo script |
| Learning + code review | 5h | Distributed across all days |
| **Total** | **48h** | 40h committed + 8h buffer |

### Seven-Day Schedule

#### Day 1 (5–7h): Foundation + Data Pipeline
**Goal:** GitHub API ingestion working, SQLite schema created, issues stored.
- Set up repo, virtual environment, dependencies
- Implement GitHub API client with rate-limit handling
- Create SQLite schema (all tables)
- Ingest issues from 5 seed repos (target: 500–2000 issues)
- **Deliverable:** `python -m contribmatch.ingest --repos astral-sh/ruff,fastapi/fastapi,...` stores issues in SQLite
- **Acceptance gate:** ≥500 issues in DB, `SELECT count(*) FROM issues` returns correct count
- **Scope cut trigger:** If GitHub API client takes >3h, use a pre-cached JSON dump and move on

#### Day 2 (5–7h): Search + First Working Slice
**Goal:** End-to-end working slice — query issues semantically, get ranked results.
- Generate embeddings for all ingested issues (all-MiniLM-L6-v2)
- Set up FTS5 and sqlite-vec indexes
- Implement hybrid search (BM25 + vector via RRF)
- Implement basic developer profile (manual skill input → embedding)
- Implement basic scoring (cosine similarity)
- Expose `/api/v1/search` endpoint
- **Deliverable:** `curl localhost:8000/api/v1/search?skills=python,fastapi` returns ranked issues
- **Acceptance gate:** Hybrid search returns semantically relevant results (manual inspection of top-5)
- **Scope cut trigger:** If sqlite-vec has issues, fall back to in-memory numpy vector search
- **END-OF-DAY-2 CHECKPOINT:** Working end-to-end slice or project is replanned

#### Day 3 (5–7h): Developer Profiles + Recommendation Engine
**Goal:** GitHub profile → skill extraction → personalized recommendations.
- Implement GitHub profile fetcher (languages, repos, topics, recent activity)
- Build profile-to-skill-embedding pipeline
- Implement recommendation scoring (profile similarity + difficulty + recency)
- Add `/api/v1/recommend/{profile_id}` endpoint (profile created via POST /profiles first)
- **Deliverable:** Personalized recommendations for a real GitHub user
- **Acceptance gate:** Recommendations for 3 different users show meaningfully different rankings
- **Scope cut trigger:** If GitHub profile extraction is unreliable, fall back to manual skill input only

#### Day 4 (5–7h): LLM Agent + Tools
**Goal:** LangGraph agent with tools that provides explanations and answers follow-ups.
- Set up Gemini API integration with LangGraph
- Define tools: `search_issues`, `analyze_difficulty`, `explain_match`, `check_issue_status`
- Implement agent state graph with tool routing
- Add structured output for agent responses
- Expose `/api/v1/agent/chat` endpoint
- **Deliverable:** Agent can answer "Find me Python issues I can contribute to" using tools
- **Acceptance gate:** Agent successfully calls tools, returns structured response with sourced explanations
- **Scope cut trigger:** If Gemini free tier is too slow/limited, reduce to 2 tools; if LangGraph is problematic, implement a simple function-calling loop
- **Early deployment smoke test:** Docker build succeeds, `docker run` starts the app

#### Day 5 (5–7h): UI + API Polish + Integration
**Goal:** Usable interface, clean API, end-to-end integration.
- Build minimal web UI (Jinja2+HTMX or Streamlit)
- Add error handling, validation, and edge cases to all endpoints
- Handle empty results, invalid usernames, API failures
- Add health check endpoint
- Write configuration/environment variable docs
- Integrate all components end-to-end
- **Deliverable:** Complete user journey works through UI
- **Acceptance gate:** New user can go from username input to recommendations to agent chat without errors
- **Scope cut trigger:** If UI takes >3h, use Streamlit (faster) or just polish API docs (Swagger UI is auto-generated)

#### Day 6 (5–7h): Evaluation + Testing + Feature Freeze
**Goal:** Evaluation complete, tests passing, no new features after today.
- Label 50-issue evaluation dataset (30 dev, 20 held-out)
- Implement evaluation script (nDCG@10, MRR@10, Hit@5)
- Run baseline comparison (label-only vs. semantic vs. hybrid)
- Write integration tests for critical paths
- Test failure cases (API down, empty results, malformed input)
- **FEATURE FREEZE at end of day**
- **Deliverable:** Evaluation report with numbers, test suite green
- **Acceptance gate:** Evaluation script runs reproducibly, ≥3 metrics reported, baseline comparison documented
- **Scope cut trigger:** If labeling takes >2h, reduce to 30 items. If evaluation shows no improvement over baseline, document honestly and analyze why.

#### Day 7 (5–7h): Deployment + Documentation + Demo
**Goal:** Deployed, documented, demo-ready.
- Deploy to Render (or Fly.io)
- Verify clean-environment Docker build
- Write README (quick-start, architecture diagram, API docs)
- Write evaluation report
- Prepare demo script and example scenarios
- Record demo (or finalize live demo)
- Final bug fixes only
- **Deliverable:** Live URL, complete README, evaluation report, demo
- **Acceptance gate:** Fresh `git clone && docker compose up` works; demo runs without errors

#### Day 8 (buffer): Contingency + Polish
- Fix any remaining bugs
- Improve documentation
- Polish demo narrative
- Resume bullet preparation
- **This day exists only for overflow — not for new features**

### Critical Path
```
Day 1: Ingest → Day 2: Search (E2E SLICE) → Day 3: Profiles → Day 4: Agent → Day 5: UI → Day 6: Eval → Day 7: Deploy
```
The critical path runs through Days 1–2. If the end-to-end slice isn't working by end of Day 2, the project must be descoped (drop agent complexity, simplify scoring).

### Integration Points
- Day 2: Search + Database (first integration)
- Day 3: Profile + Search = Recommendations (second integration)
- Day 4: Agent + Search + Profile (third integration, highest risk)
- Day 5: UI + All backend components (final integration)

### Scope Cut Triggers (Summary)
| If... | Then... |
|---|---|
| E2E slice not working by end of Day 2 | Drop agent to simple prompt, reduce to keyword search + reranking |
| Agent tools don't work by end of Day 4 | Use simple LLM prompt with retrieved context (standard RAG) |
| Evaluation shows no improvement over baseline | Document honestly, analyze, adjust ranking weights |
| Deployment fails | Demo via local Docker + screen recording |
| UI takes too long | Use auto-generated Swagger UI as interface |

---

## 3. User Flows

### Main Interactions

**Flow 1: Profile-Based Recommendation**
1. User enters GitHub username → system fetches profile
2. System displays extracted skills with confidence → user can adjust
3. User clicks "Find Issues" → system returns top-10 ranked recommendations
4. Each result shows: issue title, repo, match score, difficulty, explanation snippet
5. User clicks a result → detail view with full explanation

**Flow 2: Skill-Based Search**
1. User types skills manually: "Python, testing, CLI tools"
2. User optionally adds constraints: "Only Rust repos" or "Updated in last 7 days"
3. System returns ranked results with explanations

**Flow 3: Agent Conversation**
1. User asks: "Find me good issues for a Python developer interested in web frameworks"
2. Agent plans: use `search_issues` tool → `analyze_difficulty` → `explain_match`
3. Agent returns structured response with top recommendations and reasoning
4. User follows up: "Tell me more about the third one"
5. Agent uses `check_issue_status` tool, returns updated info with citations

### Acceptance Criteria for Essential Features

| Feature | Acceptance Criteria |
|---|---|
| Issue ingestion | ≥500 issues from ≥5 repos stored with all fields populated |
| Hybrid search | Returns results for both keyword and semantic queries; RRF fusion working |
| Developer profile | Extracts ≥3 languages and ≥2 topics from a real GitHub user |
| Recommendations | Different users get meaningfully different rankings |
| Agent tools | Agent calls ≥2 tools per interaction; structured output validates |
| Match explanation | Each recommendation includes ≥2 sentences explaining the match |
| API responses | All responses match Pydantic schemas; errors return proper HTTP codes |

### Edge Cases and Failure States

| State | Expected Behavior |
|---|---|
| **Empty results** | "No matching issues found. Try broadening your skills or adjusting filters." + suggest popular issues |
| **Invalid GitHub username** | 404 from GitHub API → "Username not found. Please check the spelling or enter skills manually." |
| **Private profile / no public repos** | Graceful fallback: "Couldn't extract skills from your profile. Please enter them manually." |
| **GitHub API rate limit hit** | Use cached profile data if available; show warning: "GitHub API limit reached. Using cached data." |
| **LLM/Gemini API unavailable** | Return recommendations without agent explanations. Show: "AI explanations temporarily unavailable." |
| **Stale issue data** | Show `last_indexed` timestamp on results. Add "⚠ Data last updated X hours ago." |
| **Malformed agent output** | Retry once with simplified prompt; if still fails, return raw search results |
| **Very common skills (e.g., "Python")** | Boost specificity: weight rarer skills higher, diversify results across repos |
| **No skills provided** | Show popular/trending issues as fallback; prompt user to enter skills |

### First-Time User Experience
1. Landing page shows: pitch, example (animated or static), "Get Started" button
2. Two entry paths: "Enter GitHub username" or "Describe your skills"
3. Results load within 3–5 seconds (with loading indicator)
4. Each result is self-explanatory — no prior knowledge needed
5. "How it works" section explains the matching process

---

## 4. Architecture

### Architecture Diagram

```mermaid
flowchart TB
    subgraph Client["Client Layer"]
        UI["Web UI<br/>(Jinja2 + HTMX)"]
        API_DOCS["Swagger UI<br/>(auto-generated)"]
    end

    subgraph Backend["FastAPI Backend"]
        Router["API Router<br/>/api/v1/*"]
        ProfileSvc["Profile Service"]
        SearchSvc["Search Service"]
        RecommendSvc["Recommend Service"]
        AgentSvc["Agent Service<br/>(LangGraph)"]
    end

    subgraph DataLayer["Data Layer"]
        SQLite["SQLite DB<br/>(FTS5 + sqlite-vec)"]
        EmbeddingModel["Embedding Model<br/>(all-MiniLM-L6-v2)"]
    end

    subgraph External["External Services"]
        GitHubAPI["GitHub REST API"]
        GeminiAPI["Gemini API<br/>(Free Tier)"]
    end

    subgraph Tools["Agent Tools"]
        T1["search_issues"]
        T2["analyze_difficulty"]
        T3["explain_match"]
        T4["check_issue_status"]
    end

    UI --> Router
    API_DOCS --> Router
    Router --> ProfileSvc
    Router --> SearchSvc
    Router --> RecommendSvc
    Router --> AgentSvc

    ProfileSvc --> GitHubAPI
    ProfileSvc --> EmbeddingModel
    ProfileSvc --> SQLite

    SearchSvc --> SQLite
    SearchSvc --> EmbeddingModel

    RecommendSvc --> SearchSvc
    RecommendSvc --> ProfileSvc

    AgentSvc --> GeminiAPI
    AgentSvc --> T1
    AgentSvc --> T2
    AgentSvc --> T3
    AgentSvc --> T4

    T1 --> SearchSvc
    T2 --> SQLite
    T3 --> GeminiAPI
    T4 --> GitHubAPI
```

### Request Flow (Recommendation)
```
Client POST /api/v1/recommend
  → Router validates request (Pydantic)
  → ProfileService.get_or_create(github_username)
    → GitHub API fetch (or cache hit)
    → Extract languages, topics, activity
    → Generate profile embedding
    → Store in SQLite
  → RecommendService.rank(profile)
    → SearchService.hybrid_search(profile_embedding, profile_keywords)
      → FTS5 BM25 query → ranked keyword results
      → sqlite-vec KNN query → ranked semantic results
      → RRF fusion → combined ranked list
    → Score each result: cosine_sim * w1 + difficulty_match * w2 + recency * w3
    → Top-K results
  → Return RecommendationResponse (Pydantic model)
```

### Stack Selection with Rationale

| Component | Choice | Rationale | Alternative Considered |
|---|---|---|---|
| **Backend** | FastAPI 0.115+ | Async, auto-docs, Pydantic-native, production standard for AI backends | Flask (no async/validation), Django (too heavy) |
| **Database** | SQLite + FTS5 + sqlite-vec | Single-file, hybrid search, real SQL, zero ops, trivial deployment, demonstrates SQL skills | PostgreSQL+pgvector (adds ops complexity), Qdrant (external dependency) |
| **Embeddings** | all-MiniLM-L6-v2 (sentence-transformers) | 80MB, CPU, free, local, 384d, well-benchmarked | OpenAI embeddings (costs $), larger models (unnecessary) |
| **LLM** | Gemini 3.8 Flash (free tier) | Free, structured output, tool calling support | GPT-4o ($), Claude ($), local LLM (quality concerns) |
| **Agent** | LangGraph v1.2.24 | Stateful graph, tool routing, checkpointing, structured output | Raw function loop (less structure), CrewAI (less control) |
| **Frontend** | Jinja2 + HTMX | Minimal JS, server-rendered, fast to build | Streamlit (even faster but less control), React (too much frontend work) |
| **Deployment** | Docker → Render.com | Free tier, Docker support, simple | Fly.io (no free tier), Railway (similar) |

### What We Implement vs. Libraries

| Concern | We Implement | Library Provides |
|---|---|---|
| Issue ingestion + normalization | ✅ GitHub API client, data cleaning | `httpx` for HTTP |
| Embedding generation | Orchestration + batching | `sentence-transformers` model inference |
| Hybrid search + RRF | ✅ SQL queries, RRF fusion logic | `sqlite-vec` for KNN, SQLite FTS5 for BM25 |
| Profile skill extraction | ✅ Heuristic skill weighting | `httpx` for GitHub API calls |
| Recommendation scoring | ✅ Scoring formula, weight tuning | None (custom logic) |
| Agent state graph | ✅ Tool definitions, routing logic | `langgraph` for graph execution |
| API layer | ✅ Endpoint design, validation | `fastapi` for framework |

---

## 5. Data and Database Design

> [!NOTE]
> **v1 Implementation Reconciliation:** The authoritative schema is `contribmatch/schema.sql`.
> Differences vs. the v1 draft below: `issue_vectors` and `profile_vectors` specify
> `distance_metric=cosine`; `issues_fts` indexes a `searchable_issues` view (`state='open' AND is_pull_request=0`);
> invalidation triggers (`issues_vector_invalidate`, `profiles_ad`, `profiles_au`, `repositories_vector_invalidate`)
> prune stale vectors on edits; `eval_labels.relevance` enforces `CHECK(relevance BETWEEN 0 AND 3)`;
> and there is no `data/seed_issues.json` fallback file (v1 uses SQLite snapshots via `scripts/backup_database.py`).

### Data Sources

| Source | Access Method | Constraints | Expected Volume |
|---|---|---|---|
| **GitHub Issues** | REST API v3 (`GET /repos/{owner}/{repo}/issues`) | 5,000 req/hr (authenticated). Search: 30 req/min. 1,000 results/query max. | 500–2,000 issues from 5–10 repos |
| **GitHub User Profiles** | REST API v3 (`GET /users/{username}`, `/users/{username}/repos`) | Same rate limits. Public data only. | On-demand, cached |
| **Issue labels/metadata** | Included in issue response | None beyond rate limits | Included with issues |

**Provenance:** All data from GitHub's public REST API. GitHub's TOS allows automated access via their API for non-commercial purposes. Personal access token required (free).

**Fallback if GitHub API fails:**
- Pre-cache a snapshot of 1,000 issues as JSON seed file in repo
- Load from seed file if API is unreachable
- Clearly label seed data as "snapshot from [date]" in UI

**Representative sample for early validation:**
Seed repos (selected for variety and active issue flow):
1. `astral-sh/ruff` — Rust, Python tooling, many labeled issues
2. `fastapi/fastapi` — Python web framework
3. `microsoft/vscode` — TypeScript, large project
4. `pallets/flask` — Python, well-maintained
5. `langchain-ai/langchain` — Python, AI/ML

### Schema

```sql
-- Core tables
CREATE TABLE repositories (
    id INTEGER PRIMARY KEY,
    github_id INTEGER UNIQUE NOT NULL,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    full_name TEXT NOT NULL,         -- "owner/name"
    description TEXT,
    language TEXT,                    -- primary language
    topics TEXT,                      -- JSON array of topic strings
    stars INTEGER DEFAULT 0,
    updated_at TEXT,                  -- ISO 8601
    indexed_at TEXT NOT NULL          -- when we last fetched issues
);

CREATE TABLE issues (
    id INTEGER PRIMARY KEY,
    github_id INTEGER UNIQUE NOT NULL,
    repo_id INTEGER NOT NULL REFERENCES repositories(id),
    number INTEGER NOT NULL,
    title TEXT NOT NULL,
    body TEXT,                        -- markdown body, may be NULL
    state TEXT NOT NULL DEFAULT 'open',  -- 'open' or 'closed'
    labels TEXT,                      -- JSON array of label strings
    assignees TEXT,                   -- JSON array of assignee logins
    comments_count INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,         -- ISO 8601
    updated_at TEXT NOT NULL,
    closed_at TEXT,
    html_url TEXT NOT NULL,
    is_pull_request BOOLEAN DEFAULT FALSE,
    indexed_at TEXT NOT NULL,
    UNIQUE(repo_id, number)
);

CREATE TABLE issue_embeddings (
    issue_id INTEGER PRIMARY KEY REFERENCES issues(id),
    -- sqlite-vec virtual table handles the actual vector storage
    -- This table tracks embedding metadata
    model_name TEXT NOT NULL DEFAULT 'all-MiniLM-L6-v2',
    embedded_text TEXT NOT NULL,      -- the text that was embedded (for debugging)
    created_at TEXT NOT NULL
);

-- sqlite-vec virtual table (linked by rowid = issue_id)
CREATE VIRTUAL TABLE issue_vectors USING vec0(
    embedding float[384]
);

-- FTS5 for keyword search (content synced via triggers)
CREATE VIRTUAL TABLE issues_fts USING fts5(
    title,
    body,
    labels,
    content=issues,
    content_rowid=id
);

-- Triggers to keep FTS5 in sync
CREATE TRIGGER issues_ai AFTER INSERT ON issues BEGIN
    INSERT INTO issues_fts(rowid, title, body, labels)
    VALUES (new.id, new.title, new.body, new.labels);
END;

CREATE TRIGGER issues_ad AFTER DELETE ON issues BEGIN
    INSERT INTO issues_fts(issues_fts, rowid, title, body, labels)
    VALUES ('delete', old.id, old.title, old.body, old.labels);
END;

CREATE TRIGGER issues_au AFTER UPDATE ON issues BEGIN
    INSERT INTO issues_fts(issues_fts, rowid, title, body, labels)
    VALUES ('delete', old.id, old.title, old.body, old.labels);
    INSERT INTO issues_fts(rowid, title, body, labels)
    VALUES (new.id, new.title, new.body, new.labels);
END;

-- Developer profiles
CREATE TABLE developer_profiles (
    id INTEGER PRIMARY KEY,
    github_username TEXT UNIQUE,      -- NULL if manual entry
    display_name TEXT,
    languages TEXT,                    -- JSON: {"Python": 0.8, "TypeScript": 0.3, ...}
    topics TEXT,                       -- JSON array of interest topics
    experience_level TEXT,             -- 'beginner', 'intermediate', 'advanced'
    manual_skills TEXT,                -- free-text skills if no GitHub profile
    profile_summary TEXT,              -- generated summary for embedding
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE profile_embeddings (
    profile_id INTEGER PRIMARY KEY REFERENCES developer_profiles(id),
    model_name TEXT NOT NULL DEFAULT 'all-MiniLM-L6-v2',
    embedded_text TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE VIRTUAL TABLE profile_vectors USING vec0(
    embedding float[384]
);

-- Recommendations (for evaluation and history)
CREATE TABLE recommendations (
    id INTEGER PRIMARY KEY,
    profile_id INTEGER NOT NULL REFERENCES developer_profiles(id),
    issue_id INTEGER NOT NULL REFERENCES issues(id),
    score REAL NOT NULL,
    rank INTEGER NOT NULL,
    explanation TEXT,
    created_at TEXT NOT NULL
);

-- Evaluation labels (human judgments)
CREATE TABLE eval_labels (
    id INTEGER PRIMARY KEY,
    profile_id INTEGER NOT NULL REFERENCES developer_profiles(id),
    issue_id INTEGER NOT NULL REFERENCES issues(id),
    relevance INTEGER NOT NULL,       -- 0=irrelevant, 1=somewhat, 2=relevant, 3=highly relevant
    labeler TEXT NOT NULL,            -- who labeled it
    notes TEXT,
    created_at TEXT NOT NULL,
    is_held_out BOOLEAN DEFAULT FALSE,
    UNIQUE(profile_id, issue_id)
);

-- Indexes
CREATE INDEX idx_issues_repo ON issues(repo_id);
CREATE INDEX idx_issues_state ON issues(state);
CREATE INDEX idx_issues_updated ON issues(updated_at);
CREATE INDEX idx_issues_github_id ON issues(github_id);
CREATE INDEX idx_recommendations_profile ON recommendations(profile_id);
CREATE INDEX idx_eval_labels_profile ON eval_labels(profile_id);
```

### Example Critical Queries

**Hybrid search with RRF:**
```sql
WITH
vec_matches AS (
    SELECT rowid AS issue_id,
           ROW_NUMBER() OVER (ORDER BY distance ASC) AS vec_rank,
           distance
    FROM issue_vectors
    WHERE embedding MATCH :query_embedding AND k = :top_k
),
fts_matches AS (
    SELECT rowid AS issue_id,
           ROW_NUMBER() OVER (ORDER BY rank ASC) AS fts_rank
    FROM issues_fts
    WHERE issues_fts MATCH :query_text
    LIMIT :top_k
),
fused AS (
    SELECT COALESCE(v.issue_id, f.issue_id) AS issue_id,
           COALESCE(1.0 / (60 + v.vec_rank), 0.0) +
           COALESCE(1.0 / (60 + f.fts_rank), 0.0) AS rrf_score
    FROM vec_matches v
    FULL OUTER JOIN fts_matches f ON v.issue_id = f.issue_id
)
SELECT i.*, r.full_name AS repo_name, fused.rrf_score
FROM fused
JOIN issues i ON i.id = fused.issue_id
JOIN repositories r ON r.id = i.repo_id
WHERE i.state = 'open'
ORDER BY fused.rrf_score DESC
LIMIT :limit;
```

**Get developer's top languages:**
```sql
SELECT github_username, json_extract(languages, '$') AS langs
FROM developer_profiles
WHERE github_username = :username;
```

**Evaluation metrics query:**
```sql
SELECT r.profile_id,
       AVG(CASE WHEN el.relevance >= 2 THEN 1.0 ELSE 0.0 END) AS precision_at_k,
       COUNT(CASE WHEN el.relevance >= 2 THEN 1 END) AS relevant_found
FROM recommendations r
JOIN eval_labels el ON el.profile_id = r.profile_id AND el.issue_id = r.issue_id
WHERE r.rank <= :k AND el.is_held_out = TRUE
GROUP BY r.profile_id;
```

### Ingestion Pipeline
1. **Fetch**: Call GitHub API, paginate through issues (100/page)
2. **Validate**: Check required fields (title, number, html_url), skip PRs
3. **Deduplicate**: UPSERT on `github_id` — update if `updated_at` is newer
4. **Clean**: Strip HTML from body, truncate to 2000 chars for embedding
5. **Embed**: Batch encode cleaned `title + " " + body[:500]` with sentence-transformers
6. **Store**: Insert into issues table (triggers update FTS5) + insert vector into issue_vectors
7. **Track**: Update `repositories.indexed_at`

### Simulating Changing Data
- Run ingestion script on demand (or as a scheduled background task)
- Each run fetches issues `updated_at` after the last `indexed_at`
- Compare before/after index state to show how results change
- For demo: pre-prepare two snapshots (day 1 and day 3) to show index evolution

### Data Separation
- **Real source data**: Issues and profiles from GitHub API (labeled clearly in schema)
- **Synthetic fixtures**: 3–5 synthetic developer profiles for testing (marked `github_username IS NULL`)
- **Human labels**: `eval_labels` table, labeled by the developer (me), with `labeler` field

---

## 6. APIs and Component Contracts

> [!NOTE]
> **v1 Implementation Reconciliation:**
> - `POST /api/v1/ingest` is **not** exposed over HTTP; ingestion (`python -m contribmatch.ingest`) and embedding (`python -m contribmatch.embed`) are CLI-only.
> - `POST /api/v1/agent/chat` enforces `extra='forbid'` and rejects `thread_id` in v1 (`memory_enabled: false`, single-turn only; multi-turn memory is scheduled in Section 13 `V2-09`).
> - `GET /api/v1/health` returns `issues_count`, `indexed_issues_count`, `index_updated_at`, `embedding_model`, `embedding_model_loaded`, and conservatively sets `llm_available: false`.
> - Runtime config uses `LLM_PROVIDER`, `LLM_MODEL`, `GEMINI_API_KEY`, `NEBIUS_API_KEY`, `AGENT_ENABLED`, `LANGSMITH_TRACING`, `RESTRICTED_DEMO`, and `DEMO_ACCESS_PASSWORD` (see `.env.example` and `contribmatch/config.py`).

### Essential Endpoints

#### `POST /api/v1/profiles`
Create or update a developer profile.
```json
// Request
{
  "github_username": "octocat",       // optional — either this or manual_skills
  "manual_skills": "Python, FastAPI, testing",  // optional
  "experience_level": "intermediate"   // optional: beginner|intermediate|advanced
}

// Response 200
{
  "id": 1,
  "github_username": "octocat",
  "display_name": "The Octocat",
  "languages": {"Python": 0.85, "JavaScript": 0.4, "Shell": 0.15},
  "topics": ["web-framework", "api", "testing"],
  "experience_level": "intermediate",
  "profile_summary": "Intermediate developer, strong in Python (web frameworks, APIs), moderate JavaScript."
}

// Error 404
{"detail": "GitHub user 'nonexistent' not found."}

// Error 422
{"detail": "Provide either github_username or manual_skills."}
```

#### `GET /api/v1/search`
Hybrid search over issues.
```
GET /api/v1/search?q=python+testing+fixtures&limit=10&state=open
```
```json
// Response 200
{
  "query": "python testing fixtures",
  "results": [
    {
      "issue_id": 42,
      "repo": "pallets/flask",
      "number": 5301,
      "title": "Add fixture support for async test clients",
      "snippet": "We need to add proper async fixture...",
      "labels": ["enhancement", "good first issue"],
      "match_score": 0.847,
      "match_method": "hybrid_rrf",
      "html_url": "https://github.com/pallets/flask/issues/5301",
      "updated_at": "2026-11-20T10:30:00Z"
    }
  ],
  "total_results": 10,
  "search_time_ms": 45,
  "index_updated_at": "2026-11-26T10:00:00Z"
}
```

#### `GET /api/v1/recommend/{profile_id}`
Get personalized recommendations.
```
GET /api/v1/recommend/1?limit=10
```
```json
// Response 200
{
  "profile": {
    "id": 1,
    "github_username": "octocat",
    "profile_summary": "Strong Python developer..."
  },
  "recommendations": [
    {
      "rank": 1,
      "issue_id": 42,
      "repo": "pallets/flask",
      "number": 5301,
      "title": "Add fixture support for async test clients",
      "match_score": 0.912,
      "difficulty": "intermediate",
      "estimated_effort": "2-4 hours",
      "explanation": "Strong match: requires Python testing expertise (your top skill). The issue involves async fixtures, which aligns with your FastAPI experience.",
      "html_url": "https://github.com/pallets/flask/issues/5301",
      "labels": ["enhancement", "good first issue"]
    }
  ],
  "generated_at": "2026-11-26T15:30:00Z"
}

// Error 404
{"detail": "Profile 999 not found."}
```

#### `POST /api/v1/agent/chat`
Conversational agent interaction.
```json
// Request
{
  "profile_id": 1,
  "message": "Find me Python issues related to testing that I could tackle this weekend",
  "thread_id": "abc-123"   // optional, for conversation continuity
}

// Response 200
{
  "thread_id": "abc-123",
  "response": {
    "summary": "I found 5 Python testing issues that match your profile. Here are the top 3...",
    "recommendations": [...],  // same structure as recommend endpoint
    "tools_used": ["search_issues", "analyze_difficulty"],
    "citations": [
      {"source": "github", "url": "https://github.com/pallets/flask/issues/5301"}
    ]
  },
  "agent_status": "success"   // success | partial | error
}

// Error 503 (LLM unavailable)
{
  "thread_id": "abc-123",
  "response": {
    "summary": "AI assistant is temporarily unavailable. Here are search results based on your profile.",
    "recommendations": [...],
    "tools_used": [],
    "citations": []
  },
  "agent_status": "partial"
}
```

#### `GET /api/v1/health`
Health check.
```json
// Response 200
{
  "status": "healthy",
  "database": "connected",
  "issues_count": 1523,
  "index_updated_at": "2026-11-26T10:00:00Z",
  "embedding_model": "all-MiniLM-L6-v2",
  "llm_available": true
}
```

#### `POST /api/v1/ingest`
Trigger issue ingestion (admin endpoint).
```json
// Request
{
  "repos": ["astral-sh/ruff", "fastapi/fastapi"],
  "since": "2026-11-01T00:00:00Z"  // optional: only fetch issues updated after this
}

// Response 202
{
  "status": "ingestion_started",
  "repos_queued": 2,
  "message": "Ingestion will run in the background."
}
```

### Configuration / Environment Variables

| Variable | Required | Default | Description |
|---|---|---|---|
| `GITHUB_TOKEN` | Yes | — | GitHub personal access token |
| `GEMINI_API_KEY` | Yes | — | Google Gemini API key |
| `DATABASE_PATH` | No | `./data/contribmatch.db` | SQLite database file path |
| `EMBEDDING_MODEL` | No | `all-MiniLM-L6-v2` | Sentence-transformers model name |
| `LOG_LEVEL` | No | `INFO` | Logging level |
| `SEED_REPOS` | No | see defaults | Comma-separated list of repos to index |
| `MAX_ISSUES_PER_REPO` | No | `500` | Limit issues per repo during ingestion |
| `GEMINI_MODEL` | No | `gemini-3.8-flash` | Gemini model to use |

### Validation Rules
- `github_username`: 1–39 chars, alphanumeric + hyphens, must not start with hyphen
- `manual_skills`: 1–500 chars, comma-separated
- `limit`: 1–50, default 10
- `q` (search query): 1–200 chars
- `thread_id`: UUID format or auto-generated
- `experience_level`: one of `beginner`, `intermediate`, `advanced`

### Error Semantics
- `400`: Malformed request (failed Pydantic validation)
- `404`: Resource not found (profile, issue, GitHub user)
- `422`: Semantic validation failure (e.g., neither username nor skills provided)
- `429`: Rate limit (GitHub API or Gemini API)
- `500`: Internal error (unexpected)
- `503`: External dependency unavailable (GitHub API, Gemini API)

---

## 7. AI, Retrieval, and Recommendation Behavior

> [!NOTE]
> **v1 Implementation Reconciliation:**
> - `recommend()` retrieves up to `min(max(count, 50), 1000)` candidates via `SearchService`, removes exact administrative titles (`is_meta_issue`), and reranks top-50 (not top-20).
> - `issue_text()` feeds `title`, `full_name`, `language`, `topics`, `labels`, and `body` before MiniLM's 256-token truncation.
> - `difficulty` in v1 only distinguishes `'good first issue'` (`beginner`) vs `unknown`, and `estimated_effort` is `None`.
> - LangGraph runs a bounded tool-calling loop (max 5 tool calls, `recursion_limit=15`, 30s timeout) with citation-origin checking; thread memory is disabled in v1.
> - **Known v1 issue targeted in v2 (`V2-02`):** Passing `profile_summary` prose to FTS5 and using raw label-union Jaccard degraded hybrid/personalized retrieval quality.

### Retrieval Pipeline

**Baseline:** Label-only filtering (GitHub's approach) — `SELECT * FROM issues WHERE labels LIKE '%good first issue%' AND ...`

**Our approach:** Hybrid retrieval with three stages:

**Stage 1: Candidate Retrieval (Hybrid Search)**
- **BM25 (FTS5):** Keyword matching on title + body + labels. Handles exact terms, error codes, library names.
- **Semantic (sqlite-vec):** Cosine similarity between query embedding and issue embeddings. Handles conceptual matches ("issues about improving test coverage" → matches issues about testing even without the word "coverage").
- **Fusion:** Reciprocal Rank Fusion (RRF) with k=60. `score = Σ 1/(k + rank_i)` for each retrieval method.
- **Output:** Top-20 candidates.

**Stage 2: Profile-Aware Scoring**
```
final_score = (
    cosine_sim(profile_embedding, issue_embedding) * 0.45  +
    skill_overlap_score(profile_languages, issue_labels) * 0.25  +
    difficulty_match(profile_level, issue_difficulty) * 0.15  +
    recency_score(issue_updated_at) * 0.10  +
    engagement_score(issue_comments, issue_assignees) * 0.05
)
```
Where:
- `skill_overlap_score`: Jaccard-like overlap between profile languages and issue repo language + labels
- `difficulty_match`: 1.0 if aligned (beginner profile + "good first issue"), decays otherwise
- `recency_score`: exponential decay, half-life = 30 days
- `engagement_score`: prefer issues with some comments (active) but few assignees (available)

**Stage 3: LLM Explanation (optional, via agent)**
- For top-K results, the agent generates a natural-language explanation of why each issue matches.
- Grounded in the profile and issue data — not hallucinated.

### Embedding Inputs
- **Issue embedding text:** `f"{title}. {body[:500]}. Labels: {', '.join(labels)}. Language: {repo_language}"`
- **Profile embedding text:** `f"Developer skilled in {languages}. Interested in {topics}. Experience: {level}. {manual_skills}"`
- **Model:** all-MiniLM-L6-v2 (384 dimensions)
- **Batching:** Encode in batches of 64 for efficiency

### Agent Architecture

**Tools defined for the agent:**

1. **`search_issues`**
   - Args: `{"query": str, "limit": int, "language": str (optional), "difficulty": str (optional)}`
   - Returns: list of issue summaries with scores
   - Implementation: calls SearchService.hybrid_search()

2. **`analyze_difficulty`**
   - Args: `{"issue_id": int}`
   - Returns: `{"difficulty": "beginner|intermediate|advanced", "reasoning": str, "estimated_hours": str}`
   - Implementation: Heuristic based on labels, body length, comments count, linked PRs

3. **`explain_match`**
   - Args: `{"issue_id": int, "profile_id": int}`
   - Returns: `{"explanation": str, "skill_overlap": list, "match_factors": dict}`
   - Implementation: Compares profile and issue features, generates explanation

4. **`check_issue_status`**
   - Args: `{"repo": str, "issue_number": int}`
   - Returns: `{"state": str, "assignees": list, "last_updated": str, "comments_count": int}`
   - Implementation: Live GitHub API call (cached for 5 minutes)

**Agent State Graph:**
```mermaid
stateDiagram-v2
    [*] --> parse_intent
    parse_intent --> search: User wants recommendations
    parse_intent --> followup: User asks about specific issue
    parse_intent --> clarify: Intent unclear

    search --> analyze: Results found
    search --> no_results: No results

    analyze --> explain: Top results analyzed
    explain --> respond: Explanations ready

    followup --> check_status: Issue identified
    check_status --> respond: Status retrieved

    clarify --> respond: Asked for clarification
    no_results --> respond: Suggested alternatives

    respond --> [*]
```

**Stop conditions:**
- Maximum 5 tool calls per turn (prevent loops)
- Maximum 3 retries on tool failure
- 30-second total timeout per agent turn
- If LLM returns malformed output twice, return raw search results

**Memory scope:** Within a single thread_id. No cross-thread memory. Thread state stored in LangGraph's MemorySaver (in-memory, acceptable for prototype).

### Handling Failures

| Failure | Detection | Response |
|---|---|---|
| Malformed LLM output | Pydantic validation fails | Retry with simplified prompt; if fails again, return search results only |
| Tool execution error | Exception caught in ToolNode | Log error, skip tool, continue with available data |
| Unsupported claim | No citation/source for a statement | Agent prompted to cite GitHub URLs; uncited claims flagged |
| Timeout | 30s wall clock | Return partial results with status "partial" |
| Gemini API down | ConnectionError or 5xx | Fall back to search-only mode; set `agent_status: "partial"` |

### Why Agent (vs. Fixed Pipeline)
The fixed pipeline (search → rank → display) covers 80% of use cases. The agent adds value for:
- **Follow-up questions** ("What files would I need to change?" — requires GitHub API tool)
- **Flexible queries** ("Find me something easy in Rust" — natural language → structured search)
- **Explanation depth** ("Why is this a good match for me?" — requires reasoning over profile + issue)

If the agent proves infeasible, the fixed pipeline is the fallback, and it's fully functional on its own.

---

## 8. Evaluation

> [!NOTE]
> **v1 Implementation & T15 Amendment Reconciliation:**
> - Executable protocol is `docs/evaluation.md` (150 pooled pairs across 5 profiles: 90 dev / 60 held-out; 7 compared methods).
> - DeepEval is not used. `data/evaluation-v1/AI-EVALUATION-REPORT.md` records 150 AI-assisted diagnostic labels (`personalized`: 0.628 dev / 0.702 held-out vs `label_only`: 0.645 dev / 0.625 held-out vs `hybrid`: 0.352 dev / 0.343 held-out). These are diagnostic only — **independent human validation remains pending (`V2-01`, `V2-03`)**.

### Success Definition
A recommendation is successful if the developer agrees it's a relevant issue they could realistically work on, given their skills.

### Evaluation Dataset
- **Size:** 50 (issue, profile) pairs
- **Split:** 30 development / 20 held-out
- **Profiles:** 5 synthetic developer profiles with distinct skill sets:
  1. Python backend (FastAPI, Django, testing)
  2. TypeScript frontend (React, Next.js)
  3. Rust systems (CLI tools, compilers)
  4. Full-stack (Python + JS, web apps)
  5. ML/data (Python, PyTorch, pandas)
- **Issue sources:** From the 5 seed repos (diverse languages and difficulty)
- **Labeling time estimate:** ~2 hours (50 pairs × ~2.5 min each)

### Labeling Rubric

| Score | Label | Criteria | Example |
|---|---|---|---|
| 3 | Highly relevant | Issue clearly matches ≥2 of the developer's skills; appropriate difficulty; developer could start immediately | Python dev → pytest fixture issue |
| 2 | Relevant | Issue partially matches skills; might need some learning but achievable | Python dev → Flask docs improvement |
| 1 | Somewhat relevant | Tangentially related; significant learning required | Python dev → React component issue in a Python-heavy repo |
| 0 | Irrelevant | No meaningful skill overlap or wildly wrong difficulty | Python dev → Rust compiler internals issue |

### Baselines

1. **Random:** Random ordering of open issues (lower bound)
2. **Label-only:** Filter by `good first issue` label + language match (simulates existing tools)
3. **Semantic-only:** Vector similarity without keyword matching or profile scoring
4. **Hybrid (ours):** Full pipeline with RRF + profile-aware scoring

### Metrics

**Retrieval metrics (on held-out 20 pairs):**
- **nDCG@10:** Normalized Discounted Cumulative Gain at rank 10. Uses graded relevance (0–3).
- **MRR@10:** Mean Reciprocal Rank. Position of first relevant result (relevance ≥ 2).
- **Hit@5:** Fraction of queries with ≥1 relevant result in top 5.

**Important caveat on Recall@K:** We do NOT report Recall@K because our relevance judgments are incomplete — we only label 10 issues per profile, not all 500+ in the index. Claiming recall would be misleading.

**Agent outcome metrics:**
- **Task completion rate:** % of agent queries that return structured results (not errors)
- **Tool use accuracy:** % of tool calls that return valid results
- **Explanation grounding:** % of agent explanations that correctly cite issue data (manual review of 10 responses)

**Operational metrics:**
- **Search latency (p50, p95):** Measured on 50 queries, local machine (CPU spec noted)
- **Agent response time (p50, p95):** Measured on 20 queries, includes LLM latency
- **Index build time:** Time to ingest and embed 1,000 issues

### LLM-as-Judge (Supporting Evidence Only)
- Use DeepEval or Gemini to score explanation quality (coherence, relevance, groundedness)
- **Limitation documented:** LLM-as-judge scores are supplementary, not primary evidence
- Primary evaluation is human labeling

### Reproducibility
- Evaluation script: `python -m contribmatch.eval.run --split held_out`
- Configuration: pinned model version (`all-MiniLM-L6-v2`), seed repos, scoring weights
- Dataset: `eval_labels` table in SQLite (exportable to CSV)
- Latency measurement: documented hardware, 3 warm-up runs, 50 measurement runs

### If Hybrid Doesn't Beat Baseline
If hybrid search fails to outperform label-only baseline:
1. Report honestly — do not cherry-pick results
2. Analyze failure cases: are they due to poor embeddings, scoring weights, or data quality?
3. Hypothesis: label-only might win for `good first issue` specifically (labels are precise); hybrid should win for broader queries
4. Document as a learning: "Label-based filtering is surprisingly strong for well-labeled repos; semantic search adds value for unlabeled or vaguely described issues"

---

## 9. Reliability and Deployment

### Test Strategy

**Unit tests (5–8 tests):**
- Schema creation and migration
- Embedding generation and storage
- RRF fusion logic (known inputs → expected ranking)
- Profile skill extraction heuristics
- Scoring formula with known weights

**Integration tests (5–8 tests):**
- Full ingest → search → results pipeline
- Profile creation → recommendation → response
- Agent chat → tool calls → structured response
- Fallback when Gemini API key is invalid
- Fallback when GitHub API returns 403

**Edge case tests (3–5 tests):**
- Empty database → search returns helpful message
- Issue with no body → still embeddable (title only)
- Very long issue body → truncated correctly
- Concurrent requests → SQLite WAL mode handles correctly

### Failure Cases and Recovery

| Failure | Detection | Recovery |
|---|---|---|
| GitHub API 403/429 | HTTP status code | Exponential backoff, 3 retries, then use cached data |
| Gemini API timeout | 30s timeout | Return search results without agent explanation |
| SQLite locked | OperationalError | Retry after 100ms, up to 3 times (WAL mode prevents most locks) |
| Embedding model load failure | ImportError/RuntimeError | Pre-check at startup; fail fast with clear error message |
| Invalid GitHub token | 401 response | Fail fast at startup with "GITHUB_TOKEN is invalid" message |

### Observability
- **Structured logging:** Python `logging` with JSON format, includes request_id, latency, tool_calls
- **Health endpoint:** `/api/v1/health` checks DB connection, model loaded, issue count
- **Request timing:** Middleware logs p50/p95 latency per endpoint
- **Cost tracking:** Count Gemini API calls per request; log tokens used

### Security and Privacy

> [!NOTE]
> **v1/v2 reconciliation:** v1 shipped `RESTRICTED_DEMO` (shared Basic-auth password `>=32` chars forcing `AGENT_ENABLED=false`) for trusted reviewers. Public multi-user isolation (session cookies, profile/thread/tool ownership, GitHub-username isolation, rate limits, untrusted-input sanitization, and atomic spend controls) is planned in **Section 13 (`V2-06`, `V2-07`, `V2-09`)**. Never treat user-submitted manual skills, prompts, or multi-turn threads as public non-sensitive data.

- **No user authentication** (v1 prototype baseline; session ownership added in `V2-06`)
- **GitHub tokens:** Stored in environment variables, never logged or exposed in API responses
- **Gemini API key:** Same treatment
- **User data:** Only public GitHub profiles and manually entered skills. No private data.
- **Evaluation data:** Labels are developer judgments on public issues — no PII.
- **.env.example:** Provided with placeholder values, real .env in .gitignore

### Deployment Path

**Local development:**
```bash
git clone https://github.com/{user}/contribmatch.git
cd contribmatch
cp .env.example .env     # fill in GITHUB_TOKEN and GEMINI_API_KEY
pip install -r requirements.txt
python -m contribmatch.ingest --repos astral-sh/ruff,fastapi/fastapi
uvicorn contribmatch.main:app --reload
```

**Docker:**
```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')"
EXPOSE 8000
CMD ["uvicorn", "contribmatch.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

**Docker Compose** (includes health check):
```yaml
version: "3.9"
services:
  app:
    build: .
    ports:
      - "8000:8000"
    env_file: .env
    volumes:
      - ./data:/app/data
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8000/api/v1/health"]
      interval: 30s
      timeout: 10s
      retries: 3
```

**Render.com deployment (historical v1 draft — superseded by `docs/deployment.md` and Section 13 `V2-12`):**

> [!WARNING]
> **Verified 2026-11-28 (`render.com/docs/disks`):** Render's **Free tier ($0/mo) does NOT support persistent disks** and spins down after 15 minutes. Persistent SQLite requires at minimum **Render Starter ($7/mo, 512 MB RAM, 0.5 CPU) + Persistent Disk ($0.25/GB/mo)**, or **Standard ($25/mo, 2 GB RAM, 1 CPU)** if memory requires >512 MB. Rebuilt v1 peaked at ~562 MiB at 2 GiB cap and has not been retested at 512 MiB.

1. Push to GitHub
2. Connect repo in Render dashboard
3. Set environment: Docker, set env vars
4. Free tier: auto-sleeps after 15 min, cold start ~30-60s (acceptable for portfolio)

**Demo fallback if hosting fails:**
- Run locally via Docker
- Record screen capture of full demo flow
- Host recording on YouTube/Loom
- README links to both live URL (if working) and recording

### Required Accounts and Setup Friction
| Account | Required | Setup Time | Cost |
|---|---|---|---|
| GitHub account | Yes | Already have | Free |
| GitHub personal access token | Yes | 2 minutes | Free |
| Google AI Studio / Gemini API key | Yes | 5 minutes | Free (free tier) |
| Render.com account | For deployment | 5 minutes | Free tier |
| Docker Desktop | For containerization | 10 minutes (if not installed) | Free |

### Release Checklist
- [ ] All tests pass: `pytest tests/`
- [ ] Docker build succeeds: `docker build -t contribmatch .`
- [ ] Clean-environment test: `docker compose up` from fresh clone
- [ ] Health check passes: `curl localhost:8000/api/v1/health`
- [ ] Demo flow works end-to-end without errors
- [ ] No secrets in code or git history
- [ ] README is complete with quick-start instructions
- [ ] Evaluation report is generated and committed
- [ ] Architecture diagram renders correctly

---

## 10. Implementation Work Breakdown

### Repository Structure
```
contribmatch/
├── contribmatch/
│   ├── __init__.py
│   ├── main.py                  # FastAPI app, startup events
│   ├── config.py                # Settings from env vars (pydantic-settings)
│   ├── database.py              # SQLite connection, schema init
│   ├── models/
│   │   ├── __init__.py
│   │   ├── schemas.py           # Pydantic request/response models
│   │   └── db_models.py         # Database table definitions
│   ├── services/
│   │   ├── __init__.py
│   │   ├── github_client.py     # GitHub API client
│   │   ├── embedding.py         # Embedding generation + storage
│   │   ├── search.py            # Hybrid search (FTS5 + vec + RRF)
│   │   ├── profile.py           # Developer profile management
│   │   ├── recommend.py         # Recommendation scoring
│   │   └── ingest.py            # Issue ingestion pipeline
│   ├── agent/
│   │   ├── __init__.py
│   │   ├── graph.py             # LangGraph state graph
│   │   ├── tools.py             # Tool definitions
│   │   └── prompts.py           # System prompts and templates
│   ├── api/
│   │   ├── __init__.py
│   │   ├── search.py            # Search endpoints
│   │   ├── profiles.py          # Profile endpoints
│   │   ├── recommend.py         # Recommendation endpoints
│   │   ├── agent.py             # Agent chat endpoints
│   │   └── admin.py             # Ingest, health endpoints
│   └── eval/
│       ├── __init__.py
│       ├── run.py               # Evaluation runner
│       ├── metrics.py           # nDCG, MRR, Hit@K implementations
│       └── label.py             # Labeling helper script
├── templates/                   # Jinja2 HTML templates
│   ├── base.html
│   ├── index.html
│   ├── results.html
│   └── agent.html
├── tests/
│   ├── __init__.py
│   ├── test_database.py
│   ├── test_search.py
│   ├── test_recommend.py
│   ├── test_agent.py
│   └── test_api.py
├── data/
│   ├── seed_issues.json         # Fallback seed data
│   └── .gitkeep
├── docs/
│   ├── architecture.md
│   └── evaluation_report.md
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── .env.example
├── .gitignore
├── README.md
└── pyproject.toml
```

### Numbered Task Breakdown

#### T1: Project Scaffolding (Day 1, ~1h)
- **Purpose:** Set up repo, dependencies, project structure
- **Dependencies:** None
- **Files:** `pyproject.toml`, `requirements.txt`, `.env.example`, `.gitignore`, directory structure
- **Acceptance:** `pip install -r requirements.txt` succeeds; `python -c "import contribmatch"` works
- **Verification:** Run import command

#### T2: Database Schema + Connection (Day 1, ~1.5h)
- **Purpose:** Create SQLite database with all tables, FTS5, sqlite-vec
- **Dependencies:** T1
- **Files:** `contribmatch/database.py`, `contribmatch/models/db_models.py`
- **Acceptance:** `python -m contribmatch.database` creates DB file with all tables. `SELECT * FROM sqlite_master` shows all tables and triggers.
- **Verification:** Run schema creation, verify with sqlite3 CLI
- **Key logic (pseudocode for FTS5 trigger sync):**
  ```
  on_insert(issue) → insert into issues_fts(rowid, title, body, labels)
  on_delete(issue) → insert into issues_fts(issues_fts, ...) VALUES('delete', ...)
  on_update(issue) → delete old + insert new in issues_fts
  ```

#### T3: GitHub API Client (Day 1, ~1.5h)
- **Purpose:** Fetch issues and user profiles from GitHub REST API with rate-limit handling
- **Dependencies:** T1
- **Files:** `contribmatch/services/github_client.py`
- **Acceptance:** `client.get_issues("fastapi/fastapi", limit=100)` returns list of issue dicts; rate limit headers are respected
- **Verification:** Manual test with real API call; check rate limit handling with mock

#### T4: Issue Ingestion Pipeline (Day 1, ~1h)
- **Purpose:** Orchestrate fetch → validate → deduplicate → store
- **Dependencies:** T2, T3
- **Files:** `contribmatch/services/ingest.py`
- **Acceptance:** `python -m contribmatch.ingest --repos fastapi/fastapi` stores ≥100 issues
- **Verification:** `SELECT count(*) FROM issues` after ingestion
- **Can be simplified:** Skip deduplication initially (just INSERT OR REPLACE)

#### T5: Embedding Service (Day 2, ~2h)
- **Purpose:** Generate and store embeddings for issues using sentence-transformers
- **Dependencies:** T2, T4
- **Files:** `contribmatch/services/embedding.py`
- **Acceptance:** All ingested issues have embeddings; `SELECT count(*) FROM issue_vectors` matches issue count
- **Verification:** Verify embedding dimensions (384), verify cosine similarity between known-similar issues > 0.5

#### T6: Hybrid Search Implementation (Day 2, ~3h)
- **Purpose:** FTS5 + sqlite-vec + RRF fusion
- **Dependencies:** T2, T5
- **Files:** `contribmatch/services/search.py`
- **Acceptance:** `search("python testing")` returns relevant issues; results differ from keyword-only or semantic-only
- **Verification:** Compare top-5 results of keyword-only, semantic-only, and hybrid for 3 test queries
- **This is the most technically important task — spend time understanding it**

#### T7: Basic API + Config (Day 2, ~1.5h)
- **Purpose:** FastAPI app with /search and /health endpoints, Pydantic config
- **Dependencies:** T1, T6
- **Files:** `contribmatch/main.py`, `contribmatch/config.py`, `contribmatch/models/schemas.py`, `contribmatch/api/search.py`, `contribmatch/api/admin.py`
- **Acceptance:** `curl localhost:8000/api/v1/search?q=python` returns JSON; Swagger UI works at /docs
- **Verification:** Manual API test + check Swagger UI

#### T8: Developer Profile Service (Day 3, ~3h)
- **Purpose:** GitHub profile → skill extraction → embedding
- **Dependencies:** T3, T5
- **Files:** `contribmatch/services/profile.py`, `contribmatch/api/profiles.py`
- **Acceptance:** Profile for a real GitHub user shows extracted languages and topics
- **Verification:** Test with 3 known GitHub users; verify skill extraction accuracy

#### T9: Recommendation Engine (Day 3, ~3h)
- **Purpose:** Profile-aware scoring and ranking
- **Dependencies:** T6, T8
- **Files:** `contribmatch/services/recommend.py`, `contribmatch/api/recommend.py`
- **Acceptance:** Different profiles get different rankings for the same issue set
- **Verification:** Compare top-5 recommendations for Python dev vs. TypeScript dev

#### T10: Agent Tools + Graph (Day 4, ~4h)
- **Purpose:** LangGraph agent with tool definitions
- **Dependencies:** T6, T8, T9
- **Files:** `contribmatch/agent/graph.py`, `contribmatch/agent/tools.py`, `contribmatch/agent/prompts.py`
- **Acceptance:** Agent processes "Find me Python issues" → calls search_issues tool → returns structured results
- **Verification:** Test all 4 tools individually; test full agent flow with 3 different queries

#### T11: Agent API Integration (Day 4, ~2h)
- **Purpose:** Expose agent via /api/v1/agent/chat endpoint
- **Dependencies:** T7, T10
- **Files:** `contribmatch/api/agent.py`
- **Acceptance:** POST to /agent/chat returns structured response with tool_calls logged
- **Verification:** End-to-end API test

#### T12: Web UI (Day 5, ~3h)
- **Purpose:** Minimal frontend for the full user journey
- **Dependencies:** T7, T9, T11
- **Files:** `templates/*.html`
- **Acceptance:** User can enter username, see recommendations, chat with agent
- **Verification:** Manual walkthrough of full user journey
- **Can be dropped:** If time-pressured, Swagger UI is sufficient for demo

#### T13: Error Handling + Edge Cases (Day 5, ~2h)
- **Purpose:** Handle all failure states listed in Section 3
- **Dependencies:** T7, T11
- **Files:** Updates across API and service layers
- **Acceptance:** Each failure case in the table returns appropriate error response
- **Verification:** Integration tests for each failure case

#### T14: Docker + Deployment (Day 5–7, ~3h)
- **Purpose:** Containerize and deploy
- **Dependencies:** T7 (can start early for Docker; deployment needs all features)
- **Files:** `Dockerfile`, `docker-compose.yml`
- **Acceptance:** `docker compose up` starts working app; Render deployment succeeds
- **Verification:** Clean-environment Docker build; health check passes

#### T15: Evaluation Pipeline (Day 6, ~5h)
- **Purpose:** Label evaluation data, implement metrics, run comparisons
- **Dependencies:** T6, T9
- **Files:** `contribmatch/eval/*`, `docs/evaluation_report.md`
- **Acceptance:** Evaluation report with nDCG@10, MRR@10, Hit@5 for all 4 baselines
- **Verification:** Reproducible evaluation script; report committed

#### T16: Testing (Day 6, ~2h)
- **Purpose:** Unit and integration tests for critical paths
- **Dependencies:** All service tasks
- **Files:** `tests/*`
- **Acceptance:** `pytest tests/` passes
- **Verification:** CI-like run from clean state

#### T17: Documentation + Demo (Day 7, ~3h)
- **Purpose:** README, architecture diagram, demo script
- **Dependencies:** All tasks
- **Files:** `README.md`, `docs/architecture.md`, demo materials
- **Acceptance:** README has quick-start, architecture diagram, API docs, eval summary
- **Verification:** Fresh clone → README instructions → working app

### First Implementation Task
**Start with T1 (Project Scaffolding)** → immediately followed by **T2 (Database Schema)**. These two should be done in the first 2–3 hours of Day 1.

### Unresolved Decisions
- **Exact Gemini model identifier:** Need to test `gemini-3.8-flash` or check Google AI Studio for current model names. Resolve on Day 1 during setup.
- **UI framework final choice:** Jinja2+HTMX vs Streamlit. Decide on Day 5 based on remaining time. If <3h available, use Streamlit.
- **Number of seed repos:** 5 is the target; can expand to 10 if ingestion is fast. Decide on Day 1 based on API speed.

---

## 11. Learning and Interview Preparation

### Targeted Documentation Readings

| Day | Topic | Source | Time |
|---|---|---|---|
| Day 1 | SQLite FTS5 | [SQLite FTS5 docs](https://www.sqlite.org/fts5.html) — focus on MATCH syntax, rank, triggers | 20 min |
| Day 1 | sqlite-vec | [sqlite-vec README](https://github.com/asg017/sqlite-vec) — focus on vec0, MATCH, distance | 15 min |
| Day 2 | sentence-transformers | [SBERT docs](https://www.sbert.net/docs/quickstart.html) — encoding, similarity | 15 min |
| Day 2 | RRF (Reciprocal Rank Fusion) | Search for "RRF fusion" — understand the formula and why it works | 10 min |
| Day 3 | GitHub REST API | [GitHub docs](https://docs.github.com/en/rest/issues) — issues, users, rate limits | 20 min |
| Day 4 | LangGraph | [LangGraph docs](https://langchain-ai.github.io/langgraph/) — StateGraph, ToolNode, checkpointing | 30 min |
| Day 4 | Gemini API structured output | Google AI Studio docs — tool calling, structured output, function declarations | 20 min |
| Day 6 | nDCG, MRR | Wikipedia or IR textbook — understand the math behind these metrics | 15 min |

### Concepts to Understand Before Accepting Generated Code
1. **How FTS5 ranking works** — BM25 scoring, what `rank` means in FTS5 queries
2. **How sqlite-vec stores and queries vectors** — float arrays, distance functions
3. **Why RRF works** — why we can't just add BM25 and cosine scores directly (different scales)
4. **How sentence-transformers encode text** — tokenization, mean pooling, what 384d means
5. **LangGraph's execution model** — nodes, edges, state, conditional routing, how tools are called
6. **Pydantic validation** — how schemas enforce API contracts, discriminated unions for tool args
7. **FastAPI dependency injection** — how services are wired, lifespan events

### Components to Implement/Debug Personally
- [ ] The RRF fusion SQL query — write it yourself, test with known data
- [ ] The scoring formula — implement from scratch, test with edge cases
- [ ] At least 2 agent tools — write the tool function + schema yourself
- [ ] The evaluation metrics (nDCG, MRR) — implement from formulas, verify against a known example
- [ ] The GitHub API rate-limit handler — understand exponential backoff

### Daily Comprehension Questions

**Day 1:**
- What does FTS5's `rank` column represent? How is it different from `bm25()`?
- What happens if you INSERT into the issues table without the FTS5 trigger?
- How does GitHub's search API rate limit differ from the core API rate limit?

**Day 2:**
- If two issues have the same keywords but different meanings, which search method distinguishes them?
- What's the mathematical intuition behind RRF? Why k=60?
- What's the dimensionality of your embedding, and what does each dimension roughly represent?

**Day 3:**
- How do you handle a GitHub user with 50+ repos? Do you fetch all of them?
- If a user's profile says "Python 80%, JS 20%", how does that translate to an embedding?
- Why does your scoring formula weight cosine_sim at 0.45?

**Day 4:**
- In LangGraph, what happens if the agent calls a tool that raises an exception?
- How does the agent decide whether to call another tool or return a response?
- What's the difference between `bind_tools()` and `with_structured_output()`?

**Day 5:**
- What's the total latency budget for a recommendation request? Where does each millisecond go?
- How does HTMX update the page without a full reload?

**Day 6:**
- What's the difference between nDCG@10 and Precision@10?
- Why can't you report Recall@K with incomplete relevance judgments?
- If your hybrid search doesn't beat the baseline, what does that tell you?

**Day 7:**
- How does Docker layer caching affect your build time? Which layers change most often?
- What happens when Render's free tier cold-starts your container?

### Likely Interview Questions

1. **"Walk me through how a recommendation is generated."**
   → Explain: profile embedding → hybrid search (BM25 + semantic + RRF) → scoring (cosine + skill overlap + difficulty + recency) → agent explanation. Know the data flow end-to-end.

2. **"Why SQLite instead of PostgreSQL?"**
   → Single-file, zero ops, FTS5 built-in, sqlite-vec for vectors. Tradeoff: no concurrent writes at scale. Upgrade path: PostgreSQL + pgvector for production.

3. **"How do you evaluate recommendation quality?"**
   → nDCG@10 with graded relevance labels. Explain why not Recall (incomplete judgments). Explain baseline comparison. Explain LLM-as-judge limitations.

4. **"What if the LLM hallucinates an explanation?"**
   → Agent is prompted to cite specific issue data. Explanations are grounded in DB fields. Uncited claims are flagged. Fallback to template-based explanations.

5. **"How would you scale this to millions of issues?"**
   → Replace SQLite with PostgreSQL + pgvector. Add async ingestion with task queue (Celery/ARQ). Shard by language/repo. Add caching layer. Approximate NN instead of exact search.

6. **"Why RRF instead of learned fusion?"**
   → RRF is parameter-free, robust, well-studied. Learned fusion needs training data we don't have. RRF is the industry standard for combining heterogeneous ranking signals (see Elasticsearch, Vespa).

### Decision Log (for interview reference)

| Decision | Reasoning | Evidence |
|---|---|---|
| SQLite over PostgreSQL | Zero ops, hybrid search in single file, demonstrates SQL skills equally well | sqlite-vec supports vector search; FTS5 is production-quality |
| Local embeddings over API | No cost, no latency, no dependency, runs on student hardware | all-MiniLM-L6-v2 is 80MB, encodes thousands/sec on CPU |
| RRF over learned fusion | No training data for fusion weights; RRF is parameter-free and well-studied | Standard in Elasticsearch, Vespa; works well empirically |
| LangGraph over raw loop | State management, tool routing, structured output, checkpointing for free | Mature library (v1.2.24), well-documented FastAPI integration |
| Gemini over GPT-4 | Free tier, structured output support, sufficient quality for this use case | Free tier with rate limits manageable for prototype |

---

## 12. Portfolio and Long-Term Value

### README Outline

```markdown
# ContribMatch 🎯

> Semantic issue recommender for open-source contributors.
> Find issues that match YOUR skills — not just labels.

## What It Does
[2-sentence description + screenshot/gif]

## Why It Exists
[The problem: existing tools filter by labels. ContribMatch understands issues semantically.]

## Quick Start
git clone ... && cp .env.example .env && docker compose up
Open http://localhost:8000

## How It Works
[Architecture diagram]
[Brief explanation of hybrid search + agent]

## API Documentation
Available at http://localhost:8000/docs (Swagger UI)

## Evaluation Results
[Summary table: nDCG@10, MRR@10, Hit@5 for each method]
[Link to full evaluation report]

## Tech Stack
FastAPI, SQLite (FTS5 + sqlite-vec), sentence-transformers, LangGraph, Gemini API

## Configuration
[Environment variables table]

## Development
[How to run locally, run tests, run evaluation]

## Architecture
[Mermaid diagram]

## Limitations
[Honest list: scale limits, labeling bias, etc.]

## Roadmap
[Brief list of post-deadline improvements]

## License
MIT
```

### Demo Script and Example Scenarios

**Scenario 1: Python Backend Developer**
- Input: GitHub username of a known Python developer
- Expected: pytest, Flask, FastAPI issues ranked high
- Demonstrates: profile extraction, skill matching

**Scenario 2: Rust Systems Developer**
- Input: Manual skills "Rust, CLI tools, compilers"
- Expected: ruff, ripgrep-type issues ranked high
- Demonstrates: semantic search beyond labels

**Scenario 3: Agent Follow-Up**
- Input: "Find me something easy in Python that I can do this weekend"
- Follow-up: "What files would I need to change for the top result?"
- Demonstrates: multi-turn agent with tool use

### User Feedback Plan
1. **Week 1 post-launch:** Share on Twitter/X, Reddit r/opensource, r/learnprogramming (3–5 posts)
2. **Target:** 5–10 people try it and provide feedback via GitHub Issues
3. **Feedback form:** Simple Google Form linked from the app: "Was this recommendation relevant? (1–5)" + open text
4. **Metric:** ≥5 feedback responses within 2 weeks
5. **Iterate:** Fix top-reported issues, improve scoring based on feedback

### Resume Bullet Templates

> - Built **ContribMatch**, a semantic open-source issue recommender using hybrid search (BM25 + embeddings + RRF) and an LLM agent with tool use, serving personalized recommendations with match explanations
> - Designed a hybrid retrieval pipeline combining SQLite FTS5 and vector search with Reciprocal Rank Fusion, achieving [measured nDCG@10] on a [N]-issue evaluation set versus [baseline nDCG@10] for label-only filtering
> - Implemented an LLM agent (LangGraph + Gemini) with [N] tools for issue analysis, difficulty assessment, and status checking, with structured output validation and graceful fallback handling
> - Deployed a FastAPI backend with SQLite (FTS5 + sqlite-vec), Docker containerization, and automated evaluation pipeline; [N] issues indexed across [N] repositories

*Placeholders [...] to be filled with actual measured results. No invented percentages.*

### 6–12 Month Roadmap (Post-Deadline)

| Timeframe | Enhancement |
|---|---|
| Month 1 | Add 50+ repos, improve profile extraction, gather user feedback |
| Month 2 | Migrate to PostgreSQL + pgvector for scale |
| Month 3 | Add collaborative filtering (contribution history patterns) |
| Month 4 | Browser extension for GitHub (inject recommendations on issue pages) |
| Month 6 | User accounts, saved preferences, email notifications for new matches |
| Month 9 | Webhook-based real-time ingestion |
| Month 12 | Public API for other tools to integrate |

### Possible Upstream Contributions
- If we find bugs or missing features in `sqlite-vec`, `langgraph`, or `sentence-transformers`, file issues.
- **External PR acceptance must NOT block project completion.** Any contributions are bonus.

---

## Early Feasibility Gates

### Gate 1: sqlite-vec + FTS5 Hybrid Search Works
- **Assumption:** sqlite-vec and FTS5 can coexist in the same SQLite database, and RRF fusion query works.
- **Experiment:** Create a test DB with 10 items, insert embeddings, insert FTS5 data, run the RRF query.
- **Time limit:** 1 hour (beginning of Day 1)
- **Success:** RRF query returns results combining both methods; ranking differs from either method alone.
- **Fallback:** Use ChromaDB for vectors + SQLite for metadata/FTS5 (two separate stores).

### Gate 2: Gemini API Free Tier Supports Tool Calling
- **Assumption:** Gemini free tier allows structured output and tool/function calling at sufficient rate.
- **Experiment:** Send 5 tool-calling requests to Gemini API within 1 minute.
- **Time limit:** 30 minutes (Day 1 or early Day 2)
- **Success:** All 5 return structured tool call responses; no rate-limit errors.
- **Fallback:** Use Ollama with a local model (Phi-3 or Llama 3.1 8B). Quality may decrease but tools will work.

### Gate 3: GitHub API Provides Sufficient Data
- **Assumption:** 5 repos yield ≥500 open issues with enough variety for meaningful recommendations.
- **Experiment:** Count open issues for the 5 seed repos via GitHub API.
- **Time limit:** 15 minutes (beginning of Day 1)
- **Success:** Total ≥500 open issues across 5 repos.
- **Fallback:** Add more repos (up to 10) or include recently closed issues.

---

## Cost Estimate (Historical v1 Budget — Superseded by Section 13.7)

> [!NOTE]
> The table below reflects the original 7-day v1 estimate. Render's free tier
> lacks persistent disks; see **Section 13.7** for verified v2 costs and
> credit-spending controls across Nebius, Render, LangSmith, Toloka, and Google.

| Item | Cost | Notes |
|---|---|---|
| GitHub API | $0 | Free with personal access token |
| Gemini API (free tier) | $0 | Rate-limited but sufficient for dev |
| sentence-transformers | $0 | Local, open source |
| SQLite + sqlite-vec | $0 | Local, open source |
| Render.com (free tier) | $0 | 750 free hours/month |
| Docker Desktop | $0 | Free for personal use |
| Domain (optional) | $0–10 | Optional custom domain |
| **Total** | **$0–10** | Well under $25 budget |

If Gemini free tier proves insufficient, paid tier backup: ~$2–5 for development volume (thousands of calls at $0.75/1M input + $3.75/1M output tokens).

---

## Final Consistency Audit (2026-11-26)

| Check | Result |
|---|---|
| **Hours sum** | 48h total (40 committed + 8 buffer). 7 days × 5–7h = 35–49h. Tight but feasible at ~7h/day, with Day 8 as overflow. ✅ |
| **Data access** | GitHub API: free, 5,000 req/hr authenticated. 5 repos verified as having active issue flow. Fallback: pre-cached JSON. ✅ |
| **Architecture ↔ Schema ↔ API** | All endpoints reference consistent IDs (profile_id, issue_id). Schema tables match service layer. ✅ |
| **Evaluation validity** | 50 items, graded labels (0–3), nDCG/MRR/Hit metrics. Correctly avoids Recall@K (incomplete judgments). Labeling: ~2h. ✅ |
| **Role relevance** | All 7 role requirements mapped with specific demonstrations. ✅ |
| **Costs** | \$0–10 total. All free tiers verified via live research. ✅ |
| **Learning overhead** | 5h distributed + ~2.5h daily readings. Included in 48h total. ✅ |
| **Scope cuts** | Triggers defined at each day boundary. Core survives all optional cuts. ✅ |
| **Deployment** | Docker + Render free tier. Demo fallback: local Docker + recording. ✅ |
| **SQLite FULL OUTER JOIN** | Requires SQLite ≥3.39.0 (2022). Python 3.12 ships with SQLite 3.41+. ✅ |
| **Differentiation** | Verified: no existing tool does semantic skill-to-issue matching. Candid about technique overlap. ✅ |
| **Defensibility** | Builder can explain data flow, SQL, algorithms, evaluation, and failure handling per Section 11. ✅ |

**Verdict: Plan is internally consistent and feasible. No simplification needed.**

---

*This plan was reviewed and marked FINAL on 2026-11-26.*

## T15 implementation amendment — 2026-11-28

The executable evaluation protocol is docs/evaluation.md. It supersedes earlier
evaluation dataset sizing: five synthetic profiles, 30 pooled candidates each,
90 development and 60 held-out human judgments. Compare seven methods including
personalized before/after the title policy. Reports describe pool ranking, not
full-index recall. Human labels are mandatory; evaluation results remain pending.


---

## 13. v2 Continuation Plan (12–15 Working Days)

**Status:** REVIEW-READY DRAFT (awaiting primary-agent & user review; NOT FINAL APPROVED)
**Version:** 2.0-draft
**Date:** 2026-11-28
**Assumed Pace:** **5 focused hours/day** across **15 working days (75h total envelope)** = ~60–65h scheduled committed work (including required integration, testing, and documentation on Days 13–14) + **10h genuine unassigned contingency capacity (Day 7 & Day 15)**.

---

### 13.1 Verified v1 Implementation Baseline (`f62bf37`)

| Area | Implemented & Verified in v1 | Known v1 Limitations / Unverified Areas |
|---|---|---|
| **Core Tests & CI** | 77 offline tests pass; GitHub Actions covers Windows/Linux, Python 3.11/3.12 | No independent human evaluation; no live-provider UI smoke pass |
| **Corpus & Ingestion** | `GitHubClient` + CLI `ingest.py` (`752` open non-PR issues across 5 repos) | Small static snapshot; closed-issue drift; CLI-only |
| **Storage & Indexes** | `contribmatch/schema.sql`: SQLite + FTS5 (`searchable_issues` view) + `sqlite-vec` `float[384]` cosine + invalidation triggers + `scripts/backup_database.py` | 384d hardcoded in `schema.sql` & `embeddings.py`; `developer_profiles` has global `UNIQUE(github_username)` with no `owner_session_id` |
| **Embeddings & Search** | Local CPU `all-MiniLM-L6-v2` (256-token truncation); keyword, semantic, and RRF (`k=60`) hybrid search | AI diagnostic pools scored `hybrid` 0.352 dev / 0.343 held-out (below `random` 0.455 / 0.449) |
| **Profiles & Ranking** | Manual + GitHub profile extraction (`save_profile` global UPSERT on `github_username`), 5-signal heuristic reranker (`recommend.py`), admin-title filter | `profile_summary` prose enters FTS5 `OR` retrieval; Jaccard denominator includes all labels; `difficulty` checks `'good first issue'` only; no repo diversity cap; `personalized` (0.628 dev) trailed `label_only` (0.645 dev) |
| **API & Web UI** | FastAPI (`search`, `profiles`, `recommend`, `health`, single-turn `agent/chat`); packaged Jinja2/JS UI passed 4 Edge scenarios + real GitHub profile in rebuilt container | Minimal UI lacks filters, score-component bars, loading feedback, pagination; `agent/chat` forbids `thread_id` (`memory_enabled=false`); sequential `profile_id` enumeration |
| **Optional Agent** | LangGraph bounded loop (max 5 tool calls, `recursion_limit=15`, 30s timeout), 4 read-only tools (`search_issues`, `analyze_difficulty`, `explain_match`, `check_issue_status`), URL citation check, Nebius CLI/HTTP passed | `explain_match` does not verify caller ownership of `profile_id`; Gemini live calls failed (`agent_execution_failed`, undiagnosed); no repo context tool; no multi-turn memory; no atomic spend ledger |
| **Packaging & Access** | Non-root CPU Docker (`python:3.11-slim-bookworm`), rebuilt image (`bccb7b9b`) passed 2 GiB workload (~562 MiB peak, warm search p95 0.517s) & restart persistence; `RESTRICTED_DEMO` Basic auth (`>=32` chars, forces agent off) | Rebuilt image NOT retested at 512 MiB; no per-session isolation or per-IP rate limits; no cloud deployment |

---

### 13.2 Epistemic Grounding & Release Tiers

1. **Verified Repository Facts:** Summarized in `13.1` and detailed in `planning/continuation/FINDINGS.md §1`. Note on `data/evaluation-v1/AI-EVALUATION-REPORT.md`: both the dev and held-out AI-assisted diagnostic reports have **already been inspected**; they remain historical diagnostics and cannot be claimed as newly sealed final validation.
2. **Verified External Facts & Unresolved Claims (Accessed `2026-11-28` via `search_web` summaries only; full-page browsing and console checks unavailable):**
   - **Nebius Token Factory (`https://docs.tokenfactory.nebius.com`, `https://api.tokenfactory.nebius.com/v1/models?verbose=true`):** OpenAI-compatible inference supporting function calling on select models (`Qwen/Qwen3-235B-A22B`, `openai/gpt-oss-20b`, `deepseek-ai/DeepSeek-R1-0528`, `meta-llama/Llama-3.3-70B-Instruct`). Billing docs state onboarding requires a bank card, debits usage in real time, and **automatically charges the card when balance reaches zero or a billing threshold**. **UNRESOLVED:** Whether Nebius Cloud's alert-only `Billing -> Budgets` applies identically to Token Factory or if any hard cutoff exists in the user's Token Factory console, plus current remaining balance/expiry.
   - **Google Gemini API (`https://ai.google.dev/gemini-api/docs/models`, `.../gemini-3.8-flash`, `.../gemini-3.6-flash`, `.../function-calling`, `.../structured-output`, `.../billing`, `.../pricing`):** Active Flash IDs include `gemini-3.8-flash` ($0.75/1M in, $3.75/1M out intro through `2026-12-31`), `gemini-3.6-flash`, and `gemini-3.5-flash-lite`, supporting function calling and structured outputs, with a no-card rate-limited Free Tier. **UNRESOLVED (Reported `$10/mo` Free Credits):** Exact offer/program name (e.g., paid Google AI Pro vs other), currency, eligible APIs/models, renewal/expiry terms, and exact Prepay vs Postpay overage-charging behavior on the user's specific billing account cannot be verified without account/page inspection.
   - **Render (`https://render.com/pricing`, `https://render.com/docs/free`, `https://render.com/docs/disks`):** Free web tier (`$0`, 512 MB RAM, sleeps after 15 min) **does NOT support persistent disks**. Starter (`$7/mo`, 512 MB RAM, 0.5 CPU) and Standard (`$25/mo`, 2 GB RAM, 1 CPU) support Persistent Disks (`$0.25/GB/mo`, single-instance limit). **UNRESOLVED:** Remaining balance, expiry, and SKU eligibility of user's `~$50` promo credit.
   - **LangSmith (`https://langchain.com/pricing`):** Developer Free (`$0`, 1 seat, 5,000 base traces/mo, 14d retention) vs Plus (`$39/seat/mo` + LSU). Exact account tier/expiry: **UNRESOLVED**.
   - **Toloka (`https://toloka.ai`) & Tandem:** Toloka uses prepaid self-service/expert workflows with fund holds; user tier/coding-filter availability is **UNRESOLVED**. Tandem identity/utility is **UNRESOLVED** (excluded).
   - **Lightweight CPU Embeddings (`https://huggingface.co`, `https://github.com/qdrant/fastembed`):** `BAAI/bge-small-en-v1.5` and `Snowflake/snowflake-arctic-embed-s` run 384d / 512 tokens in FastEmbed INT8 ONNX. Container memory remains a **hypothesis to measure**, not a guarantee.

**Three Distinct Release Boundaries (Must Not Be Conflated):**
- **Tier 1 — Useful Local Release (`V2-01`–`V2-10`, `V2-12`, `V2-13`):** Reproducible ablation + fresh final-sample evaluation, `>=2,500` issues across `>=15` repos, server-enforced session ownership + atomic spend controls verified offline, multi-turn memory & safe `get_repo_context` tested, optional agent verified locally.
- **Tier 2 — Hosted Restricted Demo (Local Release + `V2-11`):** Live Render HTTPS service + `/data` disk, `RESTRICTED_DEMO=true` (`>=32`-char password), `AGENT_ENABLED=false` (or strict app + verified provider safety), verified restart persistence & measured host RAM. *(A recorded local Docker demo does NOT verify cloud deployment.)*
- **Tier 3 — Unrestricted Public Release (Deferred / Gated):** Requires hosted verification of `cm_session` isolation, per-IP rate limiting, verified provider + app spending hard stops (or `AGENT_ENABLED=false`), prompt-injection/XSS audit, privacy notice, and sustained target-host load/RAM verification.

---

### 13.3 Testable Hypotheses & Practical Evaluation Design

1. **Ablated Hypotheses (Causal Effects NOT Yet Proven):**
   - `H1` *(FTS Query Cleanup)*: Querying FTS5 with extracted skill/topic keywords rather than `profile_summary` prose improves `hybrid` candidate relevance.
   - `H2` *(Overlap Scoring Normalization)*: Skill-focused overlap (ignoring non-skill triage labels, **without** penalizing legitimate documentation, testing, CI, or cross-language issues where repo primary language differs) improves ranking accuracy.
   - `H3` *(Repo Diversity)*: Soft-capping repeated repos in top-10 improves recommendation diversity/utility.
   - `H4` *(Difficulty Honesty Guardrail)*: Retain `difficulty = "unknown"` when reliable labels are missing; **do not** infer difficulty from issue body length, comment count, or `"help wanted"`.
   - `H5` *(Runtime vs. Model Isolation)*: Measure ONNX vs PyTorch parity on the **same** `all-MiniLM-L6-v2` weights separately from testing a different model (`bge-small-en-v1.5`), and measure 512 MiB RAM directly.
2. **Practical, Manageable Evaluation Protocol (Fixing 150-Pair Burnout & Contamination):**
   - **Step A — Compact Dev Batch (`V2-01`, 30–40 pairs, ~45–60 min):** Fresh dev sample across 3 profiles (`10–12` candidates each) with inline preview ergonomics in `eval.label`. Avoids repeating 150-pair exhaustion.
   - **Step B — Single-Change Ablations (`V2-02`):** Measure `baseline` vs `+H1` vs `+H1+H2` vs `+H1+H2+H3` independently on the dev batch; freeze configuration at Day 3 regardless of outcome.
   - **Step C — Fresh Post-Freeze Final Sample (`V2-03`, 40–60 pairs):** Drawn *after* configuration freeze with zero tuning. Explicitly separate **Fixed-Pool Reranking Evaluation** (comparing rerankers on identical pools) from **Expanded-Corpus Candidate Retrieval Evaluation** (pooling top-K from each active retriever on the expanded index and reporting in-pool precision/nDCG and top-10 pool coverage, never false full-index Recall@K). Log sampling provenance, optional peer/Toloka cross-checks (only if verified), rater disagreement rules, and honest limitations when simpler baselines (`label_only` / `semantic`) win or single-rater provenance applies.

---

### 13.4 Security, Ownership & Realistic Spend Control Specifications

1. **Minimal Proportional Session & Ownership Architecture (`V2-06` — MUST Precede Multi-Turn Memory):**
   - **Signed Cookie Contract:** `cm_session` HTTP-only HMAC-SHA256 signed cookie containing a random 256-bit `session_id` (`SameSite=Lax`, `Path=/`, `Secure` under HTTPS / `COOKIE_SECURE=true`). Require `SESSION_SECRET` (`>=32` chars) in hosted mode; ephemeral per-process secret allowed on localhost-only dev.
   - **Lifecycle:** `sessions` SQLite table (`created_at`, `last_seen_at`, `expires_at` — 7d idle / 30d max TTL); `POST /api/v1/session/reset` deletes caller's session cookie, profiles, and threads; lazy/startup pruning of expired sessions.
   - **Fixing `github_username` UPSERT Collision:** Remove global `UNIQUE(github_username)` on `developer_profiles`. Add `owner_session_id` and scope uniqueness to `(owner_session_id, github_username)` so two sessions submitting the same `github_username` never overwrite or share `manual_skills`, `experience_level`, or `profile_id`! Public GitHub API fetches may optionally use a separate read-only `github_public_cache` (TTL-bounded, zero private fields).
   - **Server-Enforced Ownership Across ALL Paths:** `POST /api/v1/profiles` binds to caller's session; `GET /api/v1/recommend/{profile_id}` and `POST /api/v1/agent/chat` enforce `owner_session_id == caller_session_id` (else `404`); `AgentTools.explain_match` binds an explicit `authorized_session_id` / `authorized_profile_id` so prompt-injected LLM tool arguments cannot read another session's `profile_id`; `agent_turns` enforces `thread.owner_session_id == caller_session_id`.
   - **Legacy Profile Migration:** Pre-existing unowned rows (`owner_session_id IS NULL`) return `404` on user routes; demo presets are immutable templates cloned into the caller's session on click.
2. **Application Provider Spend Controls (`V2-07` — Separate from Provider Hard Stops):**
   - *Per-run & token bounds:* Max `<=4` model calls and `<=5` tool calls per run; enforce `max_input_tokens` (prompt + bounded rolling history) and `max_tokens=1024` across both Nebius and Gemini.
   - *Atomic SQLite ledger (`provider_budget_ledger`, `BEGIN IMMEDIATE`):* Before dispatch, reserve worst-case single-run USD estimate (`max_model_calls * (max_input_tokens * in_rate + max_output_tokens * out_rate)`) against `AGENT_DAILY_USD_LIMIT` / `AGENT_TOTAL_USD_LIMIT` + request quota. Reconcile exact token usage on completion; retain **conservative worst-case/fallback charge** on missing usage, timeouts, or errors; persists across restarts; **fails closed (`429`/`503`)** when allowance is exhausted or rates are unconfigured.
   - *Explicit limitation:* App controls cannot govern external tools sharing the same API key, and cannot guarantee zero card charges without verified provider-side hard caps.
   - *Sanitized diagnostics:* Never log SDK payloads, raw profiles, cookies, keys, or issue bodies by default.
3. **Embedding Change Safety (`V2-05` — Non-Blocking Conditional Gate):**
   - Separate runtime parity (`all-MiniLM-L6-v2` PyTorch vs ONNX, `cosine >= 0.999`) from model swaps (`bge-small-en-v1.5`).
   - Require `model_name` + `revision` + `runtime` + `dimensions` tracking (same `384d` != compatible space), pre-reindex SQLite backup (`scripts/backup_database.py`), transactional rebuild of **both `issue_vectors` and `profile_vectors`**, and fresh eval snapshot versioning.
   - Clarify runtime requirement: precomputed `issue_vectors` cannot execute semantic search on new query text without a compatible runtime query encoder; absent an encoder, fallback is strictly labeled `keyword` (`FTS5`).
4. **Untrusted Input Boundary for `get_repo_context` (`V2-09`):**
   - GitHub issues, `README`, and `CONTRIBUTING.md` are **untrusted input**. Strictly validate `owner/name` and repo-relative paths (reject `..` and arbitrary URLs), cap fetches (`<=4 KB`, 15m TTL), wrap external text in explicit `<untrusted_github_content>` delimiters with prompt-injection resistance instructions, verify cited `github.com` URLs against tool output, and HTML-escape rendered text.

---

### 13.5 12–15 Working-Day Continuation Roadmap (~5 Focused Hours/Day)

| Day | Task ID | Work Scope & Acceptance Summary | Type | Est. Hours |
|---|---|---|---|---|
| 1 | `V2-01` | Fresh 30–40 pair human dev batch + inline `eval.label` ergonomics + baseline `dev-report.json` | Committed | 5h |
| 2 | `V2-02` | Single-change ablations (`H1` query cleanup, `H2` overlap normalization + cross-language safety) | Committed | 5h |
| 3 | `V2-02` | `H3` repo diversity ablation, `H4` difficulty honesty guardrails, freeze ranking configuration | Committed | 4–5h |
| 4 | `V2-03` | Fresh 40–60 pair post-freeze final pool eval + optional `V2-03b` peer/Toloka cross-check (if verified) | Committed / Opt | 5h |
| 5 | `V2-04` | Expand corpus to 15–20 repos (`>=2,500` issues), incremental `--since` CLI sync, actionability fields + expanded retrieval eval | Committed | 5h |
| 6 | `V2-05` | Optional ONNX parity vs model gate + 512 MiB check (non-blocking; default keep current MiniLM PyTorch runtime) | Conditional | 5h |
| 7 | **BUFFER** | **Genuine Contingency Capacity** (absorbs Phase 1–2 overflow; zero required tasks) | **Buffer** | **5h** |
| 8 | `V2-06` | `cm_session` HMAC cookies, `owner_session_id` isolation (fixing `github_username` UPSERT collision), `AgentTools` auth, legacy migration, per-IP rate limits | Committed | 5h |
| 9 | `V2-07` | Atomic SQLite pre-dispatch spend ledger, token/turn bounds, sanitized diagnostics, optional LangSmith tags, `<=2h` Gemini diagnosis (non-blocker) | Committed | 5h |
| 10 | `V2-08`, `V2-09` | Session-scoped 6-turn `agent_turns` memory (built on `V2-06`) + untrusted-safe `get_repo_context` tool | Committed | 5h |
| 11 | `V2-10` | UI filters (`language`, `max_age_days`, `unassigned_only`, `good_first_issue_only`), `score_components` bars, cloned presets, multi-turn UI, data-flow notice | Committed | 5h |
| 12 | `V2-11` | Measure 512 MiB & 2 GiB v2 Docker memory + deploy Hosted Restricted Demo on Render (Starter `$7/mo` + `$0.25/GB` disk if 512 MiB fits, else Standard/fallback) | Committed | 5h |
| 13 | `V2-12` | **Scheduled Required Integration & Testing:** full Win/Linux Python 3.11/3.12 CI, Edge desktop/mobile smoke, 1 live-provider UI check, hosted HTTPS verification | Committed | 5h |
| 14 | `V2-13` | **Scheduled Required Docs & Demo:** `docs/evaluation-report.md` (pool vs retrieval, diagnostics vs post-freeze), docs/README reconciliation, demo capture | Committed | 5h |
| 15 | **BUFFER** | **Genuine Contingency Capacity** (unassigned integration/polish/release slack; 10h total unassigned contingency) | **Buffer** | **5h** |

---

### 13.6 Bounded Parallel Agent Tasks

- **`A1` (`scripts/benchmark_embeddings.py` ONLY, after `V2-01`):** Runtime parity (`all-MiniLM-L6-v2` PyTorch vs ONNX) & memory benchmark script without modifying `contribmatch/` or `Dockerfile`.
- **`A2` (`contribmatch/middleware.py` + `tests/test_rate_limit.py` ONLY, after `V2-06`/`V2-07`):** Sliding-window per-IP rate limiting + sanitized JSON request logging.
- **`A3` (`contribmatch/templates/` + `contribmatch/static/` ONLY, after `V2-08`/`V2-09`):** UI filters, visual score bars, data-flow notice, multi-turn `thread_id` state.
- **`A4` (`planning/continuation/toloka-spec.md` ONLY, optional after `V2-01`):** 5-example gold coding-filter rubric & unit-cost draft (no spend/launch).

---

### 13.7 Resource Plan, Cost Assumptions & Essential User Questions

*(Full verification ledger in `planning/continuation/ROADMAP.md §4` and `FINDINGS.md §2`.)*
- **Nebius Token Factory:** Verified card onboarding + automated threshold/zero-balance charges (`docs.tokenfactory.nebius.com`); budget hard-stop behavior in Token Factory console **unresolved**; protected in-app via atomic `V2-07` ledger. Fallback: Gemini Free Tier / Ollama / `AGENT_ENABLED=false`.
- **Google AI Studio & Unverified `$10/mo` Credit:** Time-box Gemini diagnosis `<=2h` on Free Tier (`$0`, no card). Do NOT enable billing until user confirms exact offer, currency, eligible models, expiry, and overage rules. Fallback: Nebius.
- **Render:** Free tier (`$0`) lacks persistent disks; Starter (`$7/mo`, 512 MB) + 1 GB disk (`$0.25/mo`) = `$7.25/mo`; Standard (`$25/mo`, 2 GB) + disk = `$25.25/mo`. Fallback: useful local Docker release (not claimed as cloud acceptance).
- **LangSmith / Toloka / Tandem:** Optional/excluded; zero critical-path dependency.

**Essential Questions for the User (Non-Blocking for Local Days 1–7):**
1. **Google `$10/mo` credit:** What are the exact offer page/terms (program name, currency, eligible Gemini models, expiry, and whether overages auto-charge the linked card vs strict Prepay)?
2. **Nebius & Render balances/controls:** What are your current Nebius Token Factory balance and console spend-limit options (hard cap vs auto-charge threshold), and your Render credit balance/expiry/SKU eligibility?
3. **Human labeling availability:** Can you spend ~45–60 min on Day 1 (`30–40` dev pairs) and ~1 hour on Day 4 (`40–60` fresh final pairs)?
4. **Toloka / Tandem (optional):** Only if you want Toloka considered for `V2-03b`, share your Toloka tier/coding-filter access (and clarify Tandem if applicable); otherwise both remain excluded from the committed path.

### V2-04 execution status — 2026-11-28

Complete for the separately maintained data/corpus-v2.db snapshot: 15 repos,
3,007 open issues and matching vectors, all sync watermarks; incremental CLI and
snapshot actionability API fields verified. See planning/CHECKPOINT.md and
docs/corpus-sync.md. Capped bootstrap coverage and deferred evaluation remain
explicit. This update does not mark earlier V2-01/V2-02 quality work complete.

### V2-05 execution decision — 2026-11-28

Measured same-model parity passed, but ST ONNX offered no material warm median
win and had higher observed process memory. Retain current PyTorch per the optional
fallback; do not integrate this backend or start an ONNX Docker trial now. See
docs/embedding-benchmarks.md for verified values and limitations. ONNX container
gates were not run; final production deployment memory checks remain required.

### V2-06 local execution status — 2026-11-28

Implemented session-scoped profile/cache/recommendation/tool access, schema3,
expiry/reset, safe hosted configuration and bounded process-local IP request
quotas. Verified107 offline tests, real-schema migration rollback/preservation,
real expanded-corpus backup migration with unchanged vectors and browser smoke.

### V2-07 local execution update — 2026-11-28

Schema v4 and HTTP agent spending allowance are implemented. SQLite reserves the
configured worst-case four-model-call cost before provider construction, limits
daily/lifetime USD and request count, and refunds only complete calls with valid
token usage. Missing/invalid usage, failures and crashes remain fully charged.
Model turns are capped at four, tools at five, generation at 1,024 tokens, and
local message representations at 12,000 UTF-8 bytes before dispatch. The latter
is not a tokenizer-accurate provider hard stop. Sanitized agent metadata logs are
in place; LangSmith content tracing and Gemini live diagnosis remain deferred.
113 offline tests passed; PR/CI state is tracked in planning/CHECKPOINT.md.
The controls do not cover agent_cli, other key users, different databases or
provider-side charges. Keep public paid agent disabled until billing and hosting
gates are verified. See docs/agent-spend-controls.md.
See docs/sessions.md and planning/CHECKPOINT.md. Hosted verification and persistent
spending controls are separate remaining gates; multi-turn memory is not started.


### V2-08 bounded conversation memory � 2026-11-28

Implemented on feat/agent-conversation-memory, stacked on PR #24 (four CI jobs
passed). Schema v5 adds session/profile-owned agent_threads and rolling
agent_turns; FK cascades delete history on session expiry/reset/profile deletion.
HTTP accepts thread_id, returns memory_enabled=true, rejects unknown/foreign/
expired/profile-mismatched threads before paid dispatch. Successful exchanges
only, six messages, 800 UTF-8 bytes/message, seven-day idle TTL; oldest exchanges
trimmed before the existing context guard. Historical citation provenance is
bounded and preserved as snapshot evidence. SQLite turn leases prevent concurrent
workers writing a thread, with stale-worker protection and crash expiry.
120 offline tests, SQLite hybrid gate, pip check and diff checks pass. No live
provider request, download, reindex, or corpus migration performed. API continuity
is ready; browser continuity belongs to V2-10. V2-01/02 human labels, Gemini live
diagnosis and deployment remain deferred. Next: V2-09 bounded read-only GitHub
repository context with strict path validation and untrusted content handling.


### V2-09 repository context tool � 2026-11-28

Implemented on feat/repository-context-tool, stacked on PR #25 (all four CI jobs
passed). Fifth read-only tool get_repo_context reads a public default-branch
root listing or CONTRIBUTING.md at root/.github/docs. Strict repository/path
allowlist, public metadata check, no redirects/download URLs/submodule target
fetches; responses streamed under a 256 KiB decompressed cap. Output text <=4 KiB,
root <=50 entries, 15-minute successful-result cache capped at 100 entries.
All tool evidence is escaped inside untrusted_github_content delimiters; only
source html_url fields authorize citations, excluding links embedded in bodies.
Context URLs are generated from validated repo/ref/path. System prompt explains
untrusted guidance and snapshot limits. Existing UI text rendering retained.
130 offline tests pass, plus SQLite gate, pip check and diff check. Anonymous
live GitHub smoke: astral-sh/ruff root 758 bytes; guide 4096 bytes (truncated).
The live check caught double decoding of gzip in the new streaming reader; fixed
and covered by compressed-response and decompressed-byte-limit regressions.
No paid-provider call, install, download, database migration or reindex required.
See docs/repository-context.md for boundaries and remaining prompt-injection
limitations. Next: V2-10 UI filters, score factors, data-flow notice and browser
thread continuity. Human evaluation and deployment remain user-deferred.


### V2-10 discovery UI and conversation continuity � 2026-11-28

Implemented on feat/discovery-ui-filters, stacked on PR #26 (four CI jobs passed).
Shared language/max_age_days/unassigned_only/good_first_issue_only filters apply
before keyword/semantic channel candidate limits and recommendation pool cap.
Filtered vectors use exact cosine over eligible local rows; unfiltered service
retrieval and heuristic weights are retained. HTTP search uses a fixed 1000-wide
candidate window and offset paging (up to 1000 fused results); recommendation
paging covers the existing up-to-50 pool. Responses expose offset/has_more and
snapshot badges; score weights now come from the ranking service.
UI includes filter controls, ten-row pages, weighted meters, snapshot labels,
loading indicator, per-session sample clones, data/privacy notice and reset.
Browser chat carries thread_id in page memory; new/profile-changed/reloaded or
expired conversations clear continuity, with fresh credit consent on every send
and no automatic paid retries. Reset calls the real session deletion endpoint.
135 offline tests passed, SQLite gate/pip check/diff check passed. Edge desktop/
mobile baseline (four scenarios), real HTTP partial/fallback fake-provider check,
and new v2 filter/pagination/meter/loading/clone/privacy/chat/reset scenario all
passed. Chat-success/expiry browser responses are HTTP stubs; API/graph memory
has separate fake-model tests. No live-provider success or quality gain claimed.
Desktop/mobile screenshots inspected; cramped mobile header corrected. Screenshots
are ignored under data/browser-v2/. No paid request, dependency install, model
download, database migration or reindex. See docs/discovery-ui.md and browser-smoke.md.
Next: V2-11 final container memory gates; deployment remains user-deferred to the
end. V2-01/02 human labeling/quality conclusions remain deferred.


### V2-11 offline container memory harness - 2026-11-28

Prepared on feat/v2-container-memory-gate, stacked on PR #27 (all four CI jobs
passed). V2-11 is NOT complete: image build and 2 GiB/512 MiB measurements are
user-run long tasks. Deployment remains deferred to the end; no tier selected.
Added compose.memory.yaml as a separate contribmatch-memory-v2 project with no
ports/network, one CPU/worker, no extra swap, read-only benchmark scripts and
separate copied DBs. Production entry point/default agent setting unchanged.
Benchmark factory imports Gemini/Nebius integrations but injects only a local
fake chat model; real LangGraph/tool evidence, session ownership, budget ledger
and follow-up memory are exercised with real cached embeddings. Workload adds
filtered search/recommendation checks. Benchmark status marker and Docker network
checks prevent accidental dispatch to a normal paid-provider server.
Report helper retains image ID, source commit, health/OOM/cgroup evidence and
writes failures too. PASS requires full offline workload, healthy/living state,
zero OOM/swap and at least 12.5% headroom; missing evidence is UNVERIFIED.
141 offline tests, SQLite gate, pip check and diff check pass. Docker Compose
validated both cap configurations without builds/startups. no-mistakes executable
remains unavailable; normal checks and PR CI used. No live provider or image build.
Prepared fresh WAL-safe expanded-corpus copies, each 3685 stored issues:
data/v2-memory/2g-01/contribmatch.db and data/v2-memory/512m-01/contribmatch.db.
These destinations exist now; do not repeat backup into them. User commands and
limits: docs/v2-container-memory.md. Original DBs preserved. User should build
once, run 2 GiB and send report, then run 512 MiB only after 2 GiB passes. Capture
logs/diagnostics on failures; never overwrite report files or prune the caches.
Historical memory results are marked v1 only; V2 verdict pending. Live-provider
transport/tracing and hosted hardware are outside this offline gate. Human
labels/quality decisions and deployment remain deferred.


## V2-11 measurement and V2-12 integration update - 2026-11-28

PR #28: all four CI checks passed. Reviewed the user-run 2 GiB report at
`data/v2-memory/2g-01/report.json`: full offline workload PASS, 3007 open/indexed
issues, peak 948572160 bytes (904.63 MiB), 1143.37 MiB headroom, healthy, no OOM
and no extra swap. Image/source identity and timings: docs/memory-results.md.
This is fake-agent/real-embedding local evidence only. 512 MiB remains pending;
run the existing 512m-01 commands without rebuilding or overwriting reports.
Deployment remains deferred; no hosting tier chosen.

V2-12 adds Linux Chromium / Windows Edge browser CI on Python 3.12, alongside
the existing four-job unit/API matrix. The three browser modes consistently
accept --channel; default is bundled Chromium. All baseline desktop/mobile,
real API fake-provider fallback, and V2 controls/chat lifecycle checks passed
locally in Edge. CI uploads synthetic screenshots for seven days. No production
data, real model download or provider credentials are used in these jobs.
Human labels/ablations/final quality, live-provider UI success, hosted HTTPS,
512 MiB capacity and final release reconciliation remain open. No quality gain
or complete V2-11/V2-12 claim. no-mistakes executable unavailable; regular
checks and PR CI provide validation.

Validation: 141 offline tests passed; SQLite gate, pip check and git diff check
passed. Local Edge passed all three browser modes. Remote CI follows in PR.


## V2-11 measured capacity and V2-13 release evidence - 2026-11-28

PR #29 all six checks PASS (four foundation, Linux Chromium, Windows Edge).
Reviewed 512m-01 report: full workload completed, healthy, zero OOM/swap, but
headroom gate FAIL. Peak 536879104 bytes (512.008 MiB), memory.events max=12627;
no 512 MiB capacity approval. Same tested image as the 2 GiB passing run.
Keep current PyTorch runtime; 2 GiB is the passing local reference, not a hosted
capacity guarantee or paid tier selection. No new benchmark/build is needed now.

V2-13 documentation reconciles stale README implementation/ownership/sync/live
provider/memory statements, current release checklist, historical audit notice,
measured memory table and deployment caveats. docs/evaluation-report.md records
36 fresh dev pairs, 0 rated, and distinguishes fixed-pool reranking from future
expanded retrieval evaluation. Human labels/ablations/final sample remain deferred;
no metrics or independent quality gain fabricated. Hosted verification and final
demo remain open. Current V2 live-provider browser success also remains pending.

Local Playwright Chromium is optional when every smoke mode uses --channel
msedge. Cleanup command documented, not run automatically: playwright uninstall
for .venv-browser (no --all); Edge and CI browsers are unaffected. This may remove
other downloaded Playwright browser assets used by that installation too.
No runtime change, LLM request, deployment, model download or DB/label edits.


## V2-01 human evaluation resumed with batch labeling - 2026-11-29

User requested all questions first and all ratings entered at the end, with
optional AI assistance and their own final decisions. Added opt-in eval.label
--batch: full frozen unrated questions, exact-length 0-3/s list, review mapping,
yes confirmation, edit/cancel, preservation of prior ratings/other splits,
pre-save unique backup and changed-file detection. Existing sequential mode
remains. --assisted records human_ai_assisted provenance in either mode;
AI-assisted decisions are not independent human validation. No paid API needed.
Generated ignored data/evaluation-v2-dev/questions-dev.txt with all 36 currently
unrated questions; actual judgments file byte-for-byte unchanged. Numbering on
resume covers only remaining unlabeled questions; do not reuse stale numbering.
Human labeling is now resumed at user request, not completed. Quality ablations,
final sample and deployment still open. Nebius live-browser success remains
pending; earlier submitted JSON was search and ledger had zero requests.

Validation: 146 offline tests passed, including batch confirmation/cancel/invalid
input/skip/resume/backup/provenance/concurrent-change checks. CLI help, pip check
and diff checks passed. no-mistakes executable unavailable; standard PR CI used.


## Batch input correction and requested rating reset - 2026-11-29

User reported repeated prompting after 26 responses. Inspection found 36 dev
pairs and zero saved ratings. Earlier batch mode rejected individual input lines
because every line had to contain all ratings. Fixed collection across lines
(one rating per line or pasted space/comma groups), collected/total progress,
rejection of excessive/invalid lines without losing the draft, and automatic
transition to mapping confirmation at the exact total. yes saves/exits; q
cancels the unsaved draft. No arbitrary 26-question cutoff introduced.
Preserved an ignored pre-reset backup in the dev bundle. No saved ratings needed
clearing; all 36 remain unlabeled. Original corpus and historical v1 labels
untouched. Old labeler processes must be interrupted/restarted by the user.

Validation: 148 offline tests passed, including 36-entry multiline completion
and invalid/excess-line recovery regressions. No actual evaluation labels saved.


## V2-01 labels verified and V2-02 diagnostic comparison - 2026-11-29

Verified 36/36 dev labels saved (12 per profile), all human_ai_assisted. Generated
ignored data/evaluation-v2-dev/dev-report.json with the existing reporter. No
label/provenance edits. Macro nDCG@10: label_only .8255, semantic .7883,
personalized .7276, hybrid .7098, keyword .7251, random .5600. Personalized does
not win; these assistant-guided developer judgments are not independent human
validation. Original frozen corpus has 752 vectors, not the expanded 3007.

Added eval.ablate for read-only frozen-snapshot/in-memory diagnostics using
stored vectors and frozen timestamps, no downloads/providers/production changes.
Baseline replay must match the stored ranking. H2 skill coverage, H3 diversity
(.05 per prior same-repo selection), and H2+H3 produce .6929/.5791/.5617 nDCG;
do not adopt those tested variants. Current production ranking retained. H1
clean query changes candidate selection but both old/new top tens have zero
judged items for every profile; top-50 judgment overlap 1 -> 2 is not a quality
metric. H1 relevance/cumulative +H1 comparison remains unresolved. No automatic
promotion to label-only or statistical gain claim from this small assisted set.

Reviewed report: data/evaluation-v2-dev/ablation-report-reviewed.json (aggregate
provenance, configuration and source hashes). Intermediate ablation-report.json
preserved. docs/evaluation-report.md contains actual baseline/ablation values and
limitations; README/checklist reconciled. Next: fresh expanded-corpus pooled
candidate evaluation preparation. Current eval.prepare rejects >1000 vectors;
extend the protocol explicitly rather than silently truncating 3007 to fit.
Final unassisted/independent validation, live-provider browser success and hosted
deployment remain open. Human dev labeling is now complete with AI assistance.

Validation: full offline suite and five targeted ablation tests passed (153
current tests, including final report-overwrite regression); pip/diff checks
passed. Original judgments hash matches the reviewed ablation report.


## V2-03 expanded final-pool protocol ready - 2026-11-29

PR #33 all six CI checks verified. Added eval.prepare_expanded for the whole
expanded index; source preflight: 3685 stored, 3007 open, 3007 compatible vectors.
Actual preparation remains a user-run model-backed command, NOT run by agent.
Separate read-only-source SQLite backup; copied snapshot migrations/profiles only.
Two historical held_out skill profiles, seven predeclared candidate sources,
union of unseen top3 per source plus fill to20 -> 40-42 fresh pairs. Exact
skills/URL exclusions cover v1 original, v1 AI, completed v2 dev (even unlabeled
prior pairs). held_out is a compatibility name, not proof of unseen profiles or
independent ratings. No existing labels/corpus changed or model reindexed.

Freeze records dev decision hash, weights, implementation/dependency hashes,
retrieval windows, corpus/source hash, seed, source ranks and query vectors.
Current production kept; H1 candidate variant experimental. Model revision is
explicitly unpinned. New report separates fixed-pool metrics from original-top10
coverage and conditional-unseen P@3; original P@10 stays null unless all10 judged.
No full-index recall, unjudged-as-zero, or final quality result claimed.
Progress/failure checkpoints and full frozen handout are generated by preparation.
Output directories never reused; preserve failed attempts and use fresh paths.
See docs/expanded-evaluation.md for the long user command and recovery protocol.

Approximate progress: ~90% implementation; ~80-85% validated release. Remaining:
real final-pool preparation/judging/report (AI provenance explicit), H1 quality
assessment without final tuning, controlled V2 live-provider browser success,
hosted billing/HTTPS/storage/restart checks (deployment deferred to end), final
demo/docs/default-branch reconciliation and optional public-repo history review.
Percentages are estimates, not measured task-completion metrics.

Validation: 158 offline tests passed, including >1000-vector handling, source
preservation, exact pair exclusions, deterministic repeat sampling, failure
checkpoints, incomplete-label rejection and unknown-original-precision reporting.
CLI help, pip check and diff checks passed. No real final pool prepared yet.


## Final assisted evaluation and controlled-test evidence reviewed - 2026-11-29

All 40 final labels saved, each human_ai_assisted; saved final-report.json equals
fresh calculation exactly. Prior exclusions/snapshot/ranking checks were verified
and implementation hashes still match. Final macro fixed-pool nDCG: personalized
.7197, hybrid .7046, semantic .6792, keyword .5938, label_only .5174, random .5292.
Original top10 coverage .3-.7; all original P@10 null, unjudged not zero.
Conditional unseen P@3 is reported separately. Dev and final scores are not a
before/after gain (different profiles/corpus/pooling). No production tuning or
independent expert-validation claim. docs/evaluation-report.md now includes both.

Dedicated live test ledger has one reconciled Nebius request, UTC timestamp
2026-11-28T16:25:55.859936+00:00; 1927 input/114 output tokens; app accounting
$0.000227 vs $0.006029 reserved. Two successful history messages. Backend success
verified, browser rendering/provider invoice not independently verified. No new
paid call. Keep the consumed one-request quota; no ledger resets for retries.
PR #34 all 6 checks verified; docs/checklist updated. No runtime/label changes.

User policy: ask for explicit per-task approval before native Computer Use or
local browser automation. User reports Computer Use disabled. Continue terminal,
file and offline checks within authorized scope; do not invoke a local validation
pipeline that could take over the desktop. GitHub CI browser jobs run on remote
runners, not this PC. Remaining: direct live-browser response evidence (prefer
existing response over another paid run), hosted billing/HTTPS/storage/restart
verification at end, final demo/default-branch and optional publication review.
