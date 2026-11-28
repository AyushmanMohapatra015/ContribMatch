# Implemented architecture

```mermaid
flowchart LR
    GH[GitHub API] --> Ingest[Bounded issue ingestion]
    Ingest --> DB[(SQLite issues and repositories)]
    DB --> FTS[FTS5 keyword index]
    DB --> Embed[Cached CPU MiniLM embeddings]
    Embed --> Vec[sqlite-vec]
    FTS --> Search[Keyword / semantic / hybrid RRF]
    Vec --> Search
    Profile[Manual skills / public repository signals] --> PV[Stored profile vector]
    PV --> Rank[Heuristic personalized ranking]
    Search --> Rank
    Rank --> API[FastAPI]
    API --> UI[Packaged browser UI]
    UI --> Agent[Optional bounded LangGraph agent]
    Agent --> Tools[Read-only evidence tools]
    Tools --> Context[Bounded public GitHub root / contribution guide]
    Agent --> Provider[Optional Gemini / Nebius]
```

Storage and invalidation are defined in `contribmatch/schema.sql`; source changes
invalidate stale embeddings before reindexing. Keyword search remains available
without loading the cached embedding model. Search uses RRF; personalized ranking
adds semantic, skill/label, difficulty, recency and engagement signals. Exact
administrative titles are omitted from personalized results, not general search.

Profiles contain stated skills and public repository signals, not verified
proficiency. Scores are heuristics, not qualification probabilities. Issue data
is a snapshot. Agent memory stores six bounded session-owned messages in SQLite; tools use local IDs separately from
GitHub issue numbers. Providers are replaceable and optional. Restricted-demo
mode gates access with a shared password and disables paid agents.

See [evaluation](evaluation.md), [browser checks](browser-smoke.md),
[acceptance coverage](acceptance-workflow-tests.md), [memory evidence](memory-results.md)
and [deployment preparation](deployment.md). Human-independent quality validation
and cloud deployment remain pending.

## V2-06 session boundary

Browser profiles, recommendations and agent profile evidence are session-owned
with signed cookies and reset/expiry. Offline CLI/evaluation is an explicitly
trusted local boundary. See docs/sessions.md for schema migration and deployment
settings. Per-IP limits are process-local request quotas; persistent provider
spending reservations gate HTTP agent calls (V2-07). See
[conversation memory](agent-memory.md) for V2-08 retention and ownership. No unrestricted public release is implied.

Repository context (V2-09) is read-only, limited to public root listings and
conventional contribution guides, with a 4 KiB text cap and 15-minute cache.
All model-facing tool evidence is delimited as untrusted, and only source URL
fields establish citation provenance. See [repository context](repository-context.md).

V2-10 applies shared snapshot filters before channel candidate limits and exposes
bounded offset pagination. The UI renders server-supplied score weights, session
profile samples, page-local thread continuity and a storage/sharing notice. See
[discovery UI](discovery-ui.md) for exact windows and verification limits.
