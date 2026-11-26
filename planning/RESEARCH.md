# RESEARCH

*Research date: 2026-11-26*

## 1. Data Sources for Job/Issue Matching Projects

### Free Job Data APIs
- **Arbeitnow API**: Free, no auth, JSON, paginated (100/page). Fields: slug, company_name, title, description (HTML), remote, url, tags, job_types, location, created_at. EU/UK focus. Endpoint: `https://www.arbeitnow.com/api/job-board-api`. Filter: `visa_sponsorship`. *Verified via search.*
- **RemoteOK, Remotive, Jobicy**: Public JSON feeds for remote jobs. No API key needed.
- **JobSpy (python-jobspy)**: OSS Python scraper for LinkedIn, Indeed, Glassdoor, ZipRecruiter, Google Jobs. Returns pandas DataFrames. Rate-limit risk on LinkedIn (~10 pages = 429); Indeed more forgiving but uses Cloudflare. Max ~1000 results per query. Proxies recommended for volume. *Verified via GitHub/docs.*
- **TheirStack**: Commercial API with free tier for testing.

### GitHub API (for OSS issue matching)
- **Search API**: Authenticated = 30 req/min, unauthenticated = 10 req/min. Hard cap: 1,000 results per query (workaround: split by date ranges). Core API: 5,000 req/hr authenticated.
- **Data available**: Issues (title, body, labels, assignees, comments), repos (language, stars, topics), user profiles (repos, languages, contributions).
- **Free personal access token**: Sufficient for prototyping.

## 2. Existing Tools in Adjacent Spaces

### Good First Issue Finders
- **GoodFirstIssue.dev** (DeepSource): Aggregates beginner issues by language. Label-based filtering only.
- **GoodFirstIssues.org**: Tracks maintainer review turnaround. Still label-based.
- **CodeTriage**: Email subscription to open issues. No semantic matching.
- **OpenSauced**: Contribution intelligence, trending repos. Some analytics.
- **GitHub `/contribute` page**: Native, label-based.

**Gap**: ALL existing tools filter by labels and language. NONE use semantic understanding of issue descriptions, developer skill profiles, or personalized ranking. No tool explains *why* an issue is a good match.

### Job Matching / Recommender Tools
- Generic job boards use keyword matching. Some use collaborative filtering.
- Academic: ConRec, DevRec combine text + collaborative filtering for OSS task recommendation.
- No widely-used OSS tool combines semantic search + LLM agent + personalized ranking for jobs/issues.

## 3. LLM & Embedding Costs

### Google Gemini API (current, Nov 2026)
- **Free tier**: $0, rate-limited (RPM/TPM caps). Data may be used for training.
- **Paid (Flash models, e.g., Gemini 3.8 Flash)**: $0.75/1M input tokens, $3.75/1M output tokens.
- **gemini-2.0-flash**: RETIRED as of June 2026.
- **Recommendation**: Use free tier for development; switch to paid only if free tier rate limits are hit.

### Local Embeddings
- **all-MiniLM-L6-v2**: ~80MB, 384 dimensions, runs on CPU, free, no API needed. Thousands of sentences/sec on CPU. Apache 2.0 license.
- **all-MiniLM-L12-v2**: ~120MB, slightly better quality, still fast.
- **Recommendation**: all-MiniLM-L6-v2 is the standard choice for local embeddings on student hardware.

## 4. Vector Database Options

### Qdrant Cloud (Managed Free Tier)
- 0.5 vCPU, 1GB RAM, 4GB disk. ~1M vectors at 384d. No credit card. Sleeps after 1 week inactivity, deleted after 4 weeks.

### ChromaDB (Local/Embedded)
- `pip install chromadb`. Runs in-process or client/server via Docker. No limits. Free.

### SQLite + sqlite-vec + FTS5
- Zero infrastructure. Hybrid search (BM25 + vector) in a single .db file.
- RRF (Reciprocal Rank Fusion) for combining scores. ACID transactional. Triggers keep FTS/vec in sync.
- **This is very appealing**: single-file, no external services, trivial deployment, demonstrates real SQL skills.

## 5. Deployment Platforms

### Render.com
- **Free tier**: 750 instance-hours/month. Services sleep after 15min inactivity (30-60s cold start). Free Postgres expires after 30 days.
- **Paid**: $7/mo for always-on 512MB.

### Fly.io
- **No free tier** for new accounts. Trial: 2 hours compute or 7 days. Cheapest: ~$2/mo for 256MB.

### Railway
- Similar to Render, small free allowance.

### Recommendation
- **Local Docker** for primary demo (most reliable, cheapest).
- **Render free tier** as deployment target (acceptable cold starts for portfolio demo).

## 6. Backend Framework Research

### FastAPI + LangGraph
- Well-documented pattern for production agent backends.
- FastAPI: async, Pydantic validation, OpenAPI docs auto-generated.
- LangGraph: Stateful agent execution graphs, tool calling, checkpointing, structured output.
- Alternative: LangChain (less control), plain function calling (less structure).

### Evaluation Frameworks
- **DeepEval**: pytest-native, CI/CD friendly, G-Eval for custom LLM-as-judge metrics. Best for testing.
- **Ragas**: RAG-specific metrics (context precision, recall, faithfulness, answer relevance). Synthetic test data generation.
- **Recommendation**: DeepEval for unit-test-style eval; manual rubric + small eval set for retrieval quality.

---

## 7. Candidate Project Ideas

### Idea A: "ContribMatch" — Semantic Open-Source Issue Recommender with Agent
Match developers to open-source issues using semantic search over issue descriptions + developer skill profiles. An LLM agent explains matches, assesses difficulty, and suggests preparation steps.

- **Data**: GitHub API (free, public)
- **Differentiation**: Existing tools are ALL label-based. This would be the first semantic + personalized matcher.
- **Role relevance**: Directly maps to job matching (people → work items), semantic search, embeddings, agent with tools, SQL, evaluation.
- **Risk**: GitHub API rate limits manageable for prototype scale.

### Idea B: "JobLens" — Job Posting Analyzer & Skill-Gap Agent
Ingest job postings, build semantic search, let users query with their resume/skills, rank matches, identify skill gaps, and generate personalized learning recommendations via agent.

- **Data**: Arbeitnow API (free, no auth) + JobSpy for broader coverage
- **Differentiation**: Skill-gap analysis + agent explanation. Many job boards exist but few do semantic skill matching with explanation.
- **Role relevance**: Extremely direct — literally matching people to jobs.
- **Risk**: Job data quality varies. Arbeitnow is EU-focused (acceptable for demo).

### Idea C: "DocPilot" — API Documentation Navigator Agent
Ingest API docs, build semantic search, answer developer questions, generate code snippets, validate against schema.

- **Data**: Public API docs (OpenAPI specs)
- **Differentiation**: Moderate — many doc Q&A tools exist (Mintlify, etc.)
- **Role relevance**: Partial (search yes, but no matching/ranking of people to items).
- **Risk**: Low risk but less distinctive.

### Idea D: "PaperTrail" — Research Paper Discovery & Synthesis Agent
Semantic search over arxiv papers, agent synthesizes comparisons with citations.

- **Data**: arXiv API (free, rate-limited)
- **Differentiation**: Many tools exist (Semantic Scholar, Elicit, Connected Papers).
- **Role relevance**: Search + RAG yes, but no matching/ranking of people to items. Less SQL depth.
- **Risk**: Very crowded space.

### Idea E: "RepoRadar" — Codebase Intelligence Agent
Semantic code search + agent debugging for large repos.

- **Data**: Local git repos
- **Differentiation**: Low — GitHub Copilot, Cursor, Sourcegraph all do this well.
- **Role relevance**: Partial.
- **Risk**: Very crowded, hard to differentiate.

---

## 8. Uncertainties and Unverified Claims
- Exact Gemini 3.8 Flash free tier rate limits (RPM/TPM) — need to check Google AI Studio docs
- sqlite-vec exact Python compatibility and Windows support — need to test
- Arbeitnow total volume (meta says ~500 jobs) — small but sufficient for demo; can supplement
- LangGraph latest version API stability — need to check PyPI
