# Task: auditable repository-health observations

Task ID: `health-provenance-v1`. Packet is **STATIC / NOT RUNNABLE**. Draft a
patch only; do not run Python, tests, installations, network or paid services.

## Goal and non-goals

Make existing optional repository-health activity/reply claims independently
inspectable through API evidence: an observation cutoff, repository push source,
and the at-most-two issues/comments actually inspected. Cached observations must
retain their original timestamps and citations rather than looking freshly
verified. This is an additive API evidence increment within the current observer.

Do not change ranking formulas, weights, thresholds, query construction, sample
selection, request counts, caching policy, schema, UI, paid access, or the
existing deadline/cache/validation patches. No new endpoints or infrastructure.
Request approval for architectural changes instead of implementing them.

## Baseline and allowlist

MANIFEST.json describes exact snapshot hashes and dirty status. HEAD is
`28f65ba581601f7a1f8488a6e90e8ad7d553b460`, but supplied files include all
uncommitted deadline, bounded-cache and health-validation proposals. Treat
`baseline/` bytes as authoritative; diff only your new change. Preserve earlier
patches. Their publication is unverified. Deadline checks were user-reported
passing at 237 tests; later cache/health test success has not been confirmed.

Editable files only:

- `contribmatch/services/repository_health.py`
- `tests/test_repository_health.py`
- `tests/test_api.py` (scoped evidence/cache regressions; keep all earlier tests)
- `docs/reliability.md` (document additive evidence fields and snapshot limits)

Read-only: `contribmatch/services/github_client.py`,
`contribmatch/services/github_cache.py`,
`contribmatch/services/contribution_brief.py`,
`contribmatch/services/issue_activity.py`, `contribmatch/api/recommend.py`,
`pyproject.toml`. Do not widen this allowlist without requesting narrow context.
Omitted fixture/app imports mean this is not a runnable checkout.

## Current behavior and exact interfaces

`observe(repo, now)` validates public active repository identity, then reads
12 recent issue candidates and at most two unique eligible issues' first comment
pages (20 comments). It currently returns None or three fields:
`recent_push`, `sampled_issues`, `replied_within_week`.

`_valid_issue` validates canonical issue provenance, human author and age 7–90
days. `_classify_comment` returns `invalid`, `timely_member_reply`, or
`non_qualifying`, checking URL, actor, association and aware timestamps.
An assessable complete page with no timely reply is a negative sample; a valid
positive reply counts even on incomplete/malformed pages. None is not cached.
The loop currently breaks on finding a positive reply; this matters when
reporting whether the entire fetched page was assessable.

`apply_repository_health(ranked, *, cache=None)` observes at most two repos with
a four-second per-loader timeout, caches non-None observations and passes the
observation dictionary through as `item['repository_health']`. Its score/explanation
logic uses the three existing count/boolean fields. Keep those calculations.

`GET /api/v1/recommend/{profile_id}/global` returns the ranked dictionaries;
it does not filter the health dictionary. Keep its success/status behavior,
ownership, anonymous access, partial results and overload handling unchanged.
The existing cache shares public values across sessions; avoid mutating cached
objects while serializing or attaching evidence.

## Required additive observation contract

Keep existing three fields/types and append exactly:

```text
observed_at: UTC ISO timestamp
sources:
  repository_url: canonical https://github.com/{repo}
  pushed_at: verified parseable UTC timestamp or null
  issues: list (0..2) of
    issue_url: canonical URL of an actually inspected issue
    outcome: timely_member_reply | no_timely_member_reply_observed | not_assessable
    comments_coverage: complete | partial
    reply_url: canonical qualifying comment URL or null
```

`observed_at` is the supplied aware `now` converted to UTC: the sampler's
as-of cutoff, not a claim about the time all responses finished. Document this
meaning and the existing 900-second health-cache TTL. Do not refresh it on hits.
For a future or invalid push timestamp use null; `recent_push` remains governed
by the existing inclusive 90-day rule. A valid older push timestamp may be
reported even when `recent_push=false`; it is not proof of current maintenance.

Include one issue record for each inspected unique issue, including unassessable
pages. Preserve the existing two-comment-read cap and iteration order. Do not
add further requests to collect citations. Counts must satisfy:

- sampled_issues = number of issue records with an assessed outcome.
- replied_within_week = number with outcome timely_member_reply.
- 0 <= replied_within_week <= sampled_issues <= len(issues) <= 2.

For a positive record, `reply_url` identifies the first validated qualifying
comment in the existing response order. Scan the bounded fetched page to assess
coverage even after finding that reply, without changing its selection or score.
Coverage is complete only if `complete is True` and every row is assessable;
otherwise partial. A positive on a partial page remains positive. A negative
requires complete coverage. Unassessable records have null reply_url. Negative
means no qualifying reply observed in the inspected page, not proof of absence
across GitHub history. Do not imply a maintainer's availability or willingness.

## Security, compatibility and failure invariants

- Preserve strict metadata, canonical URL, actor and timestamp validation. Never
  expose wrong-repository/issue URLs or use raw payload-provided links unchecked.
- No comment bodies, usernames, profile text, secrets or private URLs in output
  or logging. Only minimum public citations and aggregate observations.
- No fabricated timestamps/citations for mocked or legacy three-field payloads:
  retain pass-through compatibility in apply_repository_health. Real observe
  returns the expanded contract; fixture mocks need deliberate updates only
  where a test is asserting the real observer's exact output.
- Do not change the public timestamp helper contract or introduce an import
  cycle: issue_activity imports timestamp from repository_health.
- Preserve narrow failure fallback, caller cancellation, HTTP client cleanup,
  no retries, and the bounded cache's terminal-state behavior. No catch-all.
- A cache hit performs no extra remote calls and retains the original evidence.
  Do not annotate/overwrite a shared cached dictionary with a new time.
- Missing health evidence leaves scores intact. Valid inputs retain existing
  numerical results; added citations do not count as a new ranking signal.

## Meaningful acceptance regressions

Use fixed aware clocks, existing async fixtures and controlled events; no live
requests, paid models or long sleeps. Include a real GitHubClient + MockTransport
scenario in the observer tests and an API-level global-recommendation scenario.

1. Valid metadata/issues/comments yield bounded canonical citations, correct UTC
   cutoff and push timestamp; counts agree with issue outcome records.
2. Complete negative, incomplete unknown, malformed unknown, and valid positive
   despite partial/malformed remainder have correct outcomes/coverage. A malformed
   row after a valid reply must still prevent a false complete-coverage label.
3. Multiple valid replies choose the first in response order without additional
   calls. Foreign/bot/self/late/invalid replies never become reply_url.
4. Duplicate/invalid issue rows cannot duplicate records or expand the read cap.
   A repo with no eligible issues reports an empty list, not invented samples.
5. Invalid/future/old push timestamps preserve current scoring and clearly
   distinguish unknown timestamp from a verified old timestamp.
6. Repeated API requests through the real cache retain identical observation
   time/citations without extra GitHub loads; a fresh observation after expiry
   uses a new cutoff. Use injected clocks/events, not a 900-second sleep.
7. Verify the original healthy numerical score, factors, ordering and explanations
   remain unchanged, and optional failure/closed/saturated cache still preserves
   usable recommendations. The live-brief and cache tests must be preserved.

## Deliverables and verification handoff

Return `proposal.patch` restricted to editable files and `REVIEW.md` identifying
snapshot_id/task_id, source hashes, changed symbols, rationale, assumptions,
compatibility notes and unresolved questions. State tests were not executed.
No reset/apply/publish instructions; the local assistant reviews before any
integration. Do not count source review or a dry-run as successful test execution.

Propose focused user-run checks only after review/integration:

```powershell
Set-Location -LiteralPath D:\Project_RAG_Main -ErrorAction Stop
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_repository_health.py -q
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_api.py -k health -q
```

Recommend broader checks only when new changes/results justify them. No quality,
student-outcome, production capacity or hosted-readiness improvement is proven
by this proposal. Independent reviewer ratings remain pending.
