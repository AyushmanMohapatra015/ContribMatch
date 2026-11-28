# Discovery UI and filters (V2-10)

Search and recommendation endpoints accept the same optional snapshot filters:

| Parameter | Meaning |
| --- | --- |
| `language` | Repository primary language, case insensitive, up to 60 characters |
| `max_age_days` | Issue updated within 1–3650 elapsed days, inclusive cutoff |
| `unassigned_only` | Snapshot has zero assignees |
| `good_first_issue_only` | Exact `good first issue` label, case insensitive |

Filters combine with AND and apply before channel candidate limits and the
recommendation pool cap. Language filters are user-selected repository filters;
they do not infer an issue's required language or exclude cross-language work
when no language filter is selected. Good-first labels are maintainer signals,
and unassigned snapshots do not prove work is unclaimed. An empty result is valid.
Filtering uses SQL parameters; keyword mode never requires a model load.

Filtered semantic search computes exact cosine distances across eligible local
vectors before selecting its top-k. This avoids discarding rare matches outside
the unfiltered nearest candidates, at the cost of a scan appropriate to the
current small corpus. Revisit this implementation before much larger corpora.
Unfiltered service calls retain their prior retrieval behavior and ranking
weights; no evaluation quality improvement is claimed.

The HTTP search endpoint uses a fixed 1,000-candidate window per enabled channel
and exposes at most the first 1,000 fused results through `offset` (0–999) and
`limit` (1–100). The recommendation endpoint pages its existing up-to-50 candidate
pool with `offset` (0–49) and `limit` (1–50). Both responses include `offset` and
`has_more`; search `total_results` still counts returned rows, not corpus matches.
Stable tie ordering and a fixed retrieval window prevent page overlap for an
unchanged query/corpus. A corpus sync can change subsequent pages.

The browser displays ten results per page. Apply filters to rerun the active
search or profile recommendation view from page one. New searches and profile
changes also reset the page. “Why this score?” renders the server's weighted
components as labeled meters: semantic .45, overlap .25, label-based difficulty
.15, recency .10 and engagement .05. Weights come from the ranking service and
are included in `score_weights`; unknown difficulty still uses its neutral
value. These scores and bars are heuristic signals, not qualification estimates.
Freshness and assignee badges are explicitly labeled as snapshots.

Sample buttons submit immutable skill text as a fresh profile in the caller's
session. They never reference a shared persisted profile. Loading indicators and
disabled action buttons prevent concurrent browser actions; errors restore them.

The assistant carries a returned `thread_id` in page memory, with the same
selected profile, on follow-up requests. No browser local/session storage is
used. Every send requires fresh credit acknowledgement, including follow-ups.
Changing profiles, reloading, or “New conversation” starts fresh browser
continuity. A missing/expired thread clears continuity and displays the error
without retrying a paid request. “Reset my session” calls the deletion API and
clears the visible profile/chat. It does not erase remote-provider data or old
backups. The on-page Data & Privacy notice explains local versus hosted SQLite,
session/chat retention, GitHub reads, external LLM and optional LangSmith flows.

Verification: offline API tests cover pre-filter limits, time boundaries,
pagination, scores and literal parameters. Edge desktop/mobile checks exercise
filters, page navigation, meters, sample clones, loading states and privacy/reset.
Chat-success/expiry browser checks use stubbed HTTP responses to validate browser
state and safe text rendering. Separate agent-memory tests cover real API/graph
history with a fake model. The real HTTP partial/fallback UI also passes with a
deliberately failing provider factory. No paid-provider calls were made. This
does not establish live-provider behavior or complete accessibility compliance.
